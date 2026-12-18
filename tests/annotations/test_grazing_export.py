"""Jeu broutage (D19), par le vrai script `scripts/export_session.py --format grazing`.

Session de démonstration sur une base et des vidéos jetables : plusieurs
prises, plusieurs poissons suivis, broutages, bouchées et types personnalisés,
un instant posé sans piste, un ancien drapeau sur un poisson suivi, une piste
trop courte, une prise dont la vidéo manque. On vérifie le contenu exact du
jeu, les négatifs (présents, reproductibles, disjoints des positifs), le
découpage (une piste d'un seul côté, aucune image voisine de part et d'autre,
validation et test avec des exemples), le LISEZ-MOI, la phrase de fin,
l'échec dit quand il n'y a aucun exemple, l'annulation et plusieurs sessions.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

from annotations import session_fixture as fx
from annotations.helpers import TempDbCase

from src.annodb import export_grazing as eg
from src.annodb.connection import init_db, session_scope
from src.annodb.fish_events import add_fish_event
from src.annodb.sessions import media_pairs as sessions_media_pairs

ROOT = Path(__file__).resolve().parents[2] / "src" / "annotations"
SCRIPT = ROOT / "scripts" / "export_session.py"
FRAMES = 200
TRACK_FRAMES = range(0, 191, 2)


def _result(output: str) -> dict:
    decoder = json.JSONDecoder()
    for index, char in enumerate(output):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(output[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and value.get("output_path"):
            return value
    raise AssertionError(output)


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


class GrazingCase(TempDbCase):
    def setUp(self):
        super().setUp()
        from src.annodb.storage_config import set_data_root

        set_data_root(self.tmp_path / "donnees")
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            self.project = fx.project(db)
            fx.event_types(db)
            self.taxa = fx.species(db, 3)

    def _run(self, out: Path, sessions: list[str], *extra: str) -> subprocess.CompletedProcess:
        cmd = [sys.executable, str(SCRIPT), "--db", str(self.db_path), "--out", str(out),
               "--format", "grazing"]
        for sid in sessions:
            cmd += ["--session", sid]
        return subprocess.run(cmd + list(extra), cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def _demo_session(self, name: str, *, takes: int = 4, missing_last: bool = True,
                      root_name: str = "vidéos d'Hélène") -> tuple[str, dict]:
        """Session de démo ; rend son identifiant et ce qu'on y a posé."""
        posed = defaultdict(list)
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / root_name, name=name, takes=takes, frames=FRAMES,
            )
            for index, pair in enumerate(pairs):
                left = pair["left"]
                a = fx.track(db, left, 10 * index + 1, TRACK_FRAMES)
                b = fx.track(db, left, 10 * index + 2, TRACK_FRAMES, box=(70, 40, 130, 90))
                fish_a = fx.fish(db, left, 10, taxon_id=self.taxa[0], length=152.0, track_id=a)
                fx.fish(db, left, 12, taxon_id=self.taxa[1], length=98.0, track_id=b)
                posed["grazing"].append(fx.event(db, a, "grazing", 20, 40))
                posed["bite"].append(fx.event(db, a, "bite", 60))
                posed["nettoyage"].append(fx.event(db, b, "nettoyage", 30))
                posed["fuite"].append(fx.event(db, b, "fuite", 70, 85))
                fx.flag(db, fish_a, "nettoyage")          # ancien drapeau sur un poisson suivi
                lone = fx.fish(db, left, 150, taxon_id=self.taxa[2], length=70.0)
                posed["lone"].append(add_fish_event(
                    db, annotation_id=lone, event_type="bite", frame_start=151, author="test").id)
                if index == 0:
                    short = fx.track(db, left, 99, [100, 101])
                    posed["short"].append(fx.event(db, short, "grazing", 100, 101))
            if missing_last:
                for side in ("left", "right"):
                    media = db.get(fx.MediaAsset, pairs[-1][side])
                    Path(media.rel_path).unlink()
        posed["pairs"] = pairs
        return sid, posed

    @staticmethod
    def _package(process: subprocess.CompletedProcess) -> tuple[dict, Path]:
        result = _result(process.stdout)
        return result, Path(result["output_path"])

    @staticmethod
    def _segments(package: Path) -> list[dict]:
        return [json.loads(line) for line in
                (package / eg.SEGMENTS_JSONL).read_text(encoding="utf-8").splitlines() if line]


class GrazingDatasetTest(GrazingCase):
    def test_jeu_de_demo_contenu_exact(self):
        sid, posed = self._demo_session("Récif d'Hélène")
        process = self._run(self.tmp_path / "exports é", [sid], "--allow-missing")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result, package = self._package(process)
        self.assertIn("_broutage_", package.name)
        self.assertIn("Hélène", package.name)
        segments = self._segments(package)
        positives = [s for s in segments if s["type"] == eg.KIND_POSITIVE]
        negatives = [s for s in segments if s["type"] == eg.KIND_NEGATIVE]

        # Trois prises lisibles : 5 exemples chacune (broutage, bouchée, nettoyage
        # sur la piste B, ancien drapeau rattaché à la piste A, fuite).
        by_label = defaultdict(int)
        for row in positives:
            by_label[row["etiquette"]] += 1
        self.assertEqual(dict(by_label), {"grazing": 3, "bite": 3, "nettoyage": 6, "fuite": 3})
        self.assertEqual(sorted(r["evenement_id"] for r in positives if r["etiquette"] == "grazing"),
                         sorted(posed["grazing"][:3]))
        flags = [r for r in positives if r["provenance"] == "spatial_behavior_flags"]
        self.assertEqual(len(flags), 3)
        for row in flags:
            self.assertEqual(row["image_debut"], 10)
            self.assertTrue(row["piste_db"])
        # Une bouchée : extrait d'une seconde centré sur l'instant.
        bite = next(r for r in positives if r["etiquette"] == "bite")
        self.assertEqual((bite["image_debut"], bite["image_fin"]), (60, 60))
        self.assertEqual((bite["extrait_debut"], bite["extrait_fin"]), (55, 65))
        # Chaque exemple porte espèce, longueur, poisson, et ses images avec leur cadre.
        for row in positives + negatives:
            self.assertIn(row["espece"], {"Pisces exemplum00", "Pisces exemplum01"})
            self.assertIn(row["longueur_mm"], {152.0, 98.0})
            self.assertTrue(row["poisson_id"])
            self.assertTrue(row["images"])
            for image in row["images"]:
                self.assertTrue((package / image["image"]).is_file(), image["image"])
                self.assertRegex(image["image"], rf"(^|/)(images|extraits)/{row['sous_ensemble']}/")
                self.assertEqual(len(image["bbox"]), 4)
                self.assertTrue(row["extrait_debut"] <= image["image_index"] <= row["extrait_fin"])

        self._assert_no_long_interpolation(package, positives + negatives)

        # Négatifs : en nombre comparable, sur des pistes du jeu, jamais sur un événement.
        self.assertEqual(len(negatives), len(positives))
        for neg in negatives:
            self.assertEqual(neg["etiquette"], eg.NEGATIVE_LABEL)
            for pos in positives:
                if pos["piste_db"] == neg["piste_db"]:
                    self.assertFalse(eg.overlaps((pos["extrait_debut"] - 10, pos["extrait_fin"] + 10),
                                                 (neg["extrait_debut"], neg["extrait_fin"])),
                                     (pos["segment_id"], neg["segment_id"]))
            # Ni sur l'instant posé sans piste de la même vidéo (151).
            self.assertFalse(eg.overlaps((141, 161), (neg["extrait_debut"], neg["extrait_fin"])))

        # Hors jeu : chaque raison comptée, rien de perdu en silence.
        outside = _rows(package / eg.OUTSIDE_CSV)
        reasons = defaultdict(int)
        for row in outside:
            reasons[row["raison"]] += 1
        self.assertEqual(dict(reasons), {
            eg.REASON_NO_TRACK: 4,          # l'instant posé sans piste, dans chacune des 4 prises
            eg.REASON_VIDEO_MISSING: 5,     # prise sans vidéo : 4 pointages et 1 ancien drapeau
            eg.REASON_TRACK_TOO_SHORT: 1,   # le broutage de la piste de deux images
        })
        self.assertEqual(sorted(r["evenement_id"] for r in outside if r["raison"] == eg.REASON_NO_TRACK),
                         sorted(posed["lone"]))
        tracks = _rows(package / eg.TRACKS_CSV)
        self.assertEqual(len(tracks), 9)
        self.assertEqual(sum(1 for t in tracks if t["dans_le_jeu"] == "oui"), 6)
        self.assertEqual({t["raison"] for t in tracks if t["dans_le_jeu"] == "non"},
                         {eg.REASON_TEXT[eg.REASON_VIDEO_MISSING], eg.REASON_TEXT[eg.REASON_TRACK_TOO_SHORT]})

        # Message de fin honnête : ce qu'il contient et ce qui manque.
        self.assertIn("Jeu broutage : ", result["grazing_note"])
        self.assertIn("3 broutage", result["grazing_note"])
        self.assertTrue(any("hors du jeu" in r for r in result["incomplete_reasons"]))
        self.assertIn("vidéo absente", result["incomplete"])
        self.assertIn("piste trop courte", result["incomplete"])
        self.assertIn("poisson sans piste", result["incomplete"])

        # LISEZ-MOI : contenu, comptes, mode d'emploi, en français sans cadratin.
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        for text in ("Jeu broutage", eg.SEGMENTS_JSONL, eg.SEGMENTS_CSV, eg.OUTSIDE_CSV, eg.TRACKS_CSV,
                     "coco_vid.json", "MOTChallenge", "Exemples positifs : 15", "Exemples négatifs",
                     "Entraîner un modèle de reconnaissance d'action", "graine 42", "hors_jeu.csv",
                     "Les quatre exports de session"):
            self.assertIn(text, readme)
        self.assertNotIn("—", readme)
        # Durées à la française, groupe de découpage en mots, images brutes dites.
        self.assertNotRegex(readme, r"\d\.\d+ s\b")
        self.assertIn("le bloc d'images contiguës d'une prise", readme)
        self.assertIn("Images BRUTES", readme)
        self.assertEqual(json.loads((package / eg.REPORT_NAME).read_text(encoding="utf-8"))["positives"], 15)
        segments_csv = _rows(package / eg.SEGMENTS_CSV)
        self.assertEqual(len(segments_csv), len(segments))
        self.assertTrue(all((package / r["premiere_image"]).is_file() for r in segments_csv))

    def test_decoupage_sans_fuite_ni_voisines_et_validation_avec_exemples(self):
        sid, _posed = self._demo_session("Découpage", missing_last=False)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result, package = self._package(process)
        segments = self._segments(package)
        # Une piste : un seul sous-ensemble, pour tous ses exemples et ses images.
        split_of_track = defaultdict(set)
        for row in segments:
            split_of_track[row["piste_db"]].add(row["sous_ensemble"])
            for image in row["images"]:
                self.assertRegex(image["image"], rf"(^|/)(images|extraits)/{row['sous_ensemble']}/")
        self.assertTrue(all(len(v) == 1 for v in split_of_track.values()))
        # Validation et test ont des exemples (4 prises lisibles, assez de groupes).
        for name in ("train", "val", "test"):
            self.assertTrue(any(r["sous_ensemble"] == name and r["type"] == eg.KIND_POSITIVE
                                for r in segments), name)
        self.assertNotIn("aucun exemple", result["incomplete"])
        # Aucune image d'une prise rangée dans deux sous-ensembles à moins d'une seconde.
        dataset = next((package / eg.TRACKING_DIR).iterdir())
        coco = json.loads((dataset / "coco_vid.json").read_text(encoding="utf-8"))
        with session_scope(self.db_path) as db:
            leaks = eg.neighbour_leaks(db, [
                {"media_id": i["media_id"], "frame_index": i["frame_id"], "split": i["split"]}
                for i in coco["images"] + coco["event_images"]
            ], {i["media_id"]: 10 for i in coco["images"]})
        self.assertEqual(leaks, [])
        # Reproductible : même base, mêmes négatifs, même découpage.
        again = self._run(self.tmp_path / "exports-2", [sid])
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        _r2, package2 = self._package(again)
        first = [(r["segment_id"], r["piste_db"], r["extrait_debut"], r["sous_ensemble"]) for r in segments]
        second = [(r["segment_id"], r["piste_db"], r["extrait_debut"], r["sous_ensemble"])
                  for r in self._segments(package2)]
        self.assertEqual(first, second)

    def test_une_seule_prise_continue_le_dit(self):
        sid, _posed = self._demo_session("Une prise", takes=1, missing_last=False)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result, package = self._package(process)
        # Pistes continues sur toute la prise : un seul groupe, impossible de
        # remplir validation et test sans voisines ; le paquet le dit.
        self.assertIn("aucun exemple en validation et test", result["incomplete"])
        self.assertIn("Trop peu d'exemples", result["split_warning"])
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        self.assertIn("Trop peu d'exemples", readme)

    def test_blocs_d_une_prise_separes_par_plus_que_la_garde(self):
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Blocs", takes=1, frames=300,
            )
            left = pairs[0]["left"]
            # Trois poissons suivis l'un après l'autre, séparés de 3 s.
            for k, start in enumerate((0, 100, 200)):
                track = fx.track(db, left, k + 1, range(start, start + 70, 2))
                fx.fish(db, left, start, taxon_id=self.taxa[k], length=100.0 + k, track_id=track)
                fx.event(db, track, "grazing", start + 4, start + 20)
                fx.event(db, track, "bite", start + 30)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result, package = self._package(process)
        segments = self._segments(package)
        self.assertEqual({r["sous_ensemble"] for r in segments}, {"train", "val", "test"})
        frames = sorted((i["image_index"], r["sous_ensemble"]) for r in segments for i in r["images"])
        for (f1, s1), (f2, s2) in zip(frames, frames[1:]):
            if s1 != s2:
                self.assertGreater(f2 - f1, 10, (f1, s1, f2, s2))
        self.assertEqual(result["incomplete"], "")

    def test_poissons_qui_se_suivent_de_pres_restent_du_meme_cote(self):
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Serrés", takes=1, frames=300,
            )
            left = pairs[0]["left"]
            # Quatre pistes séparées de 0,4 s seulement (garde : 1 s).
            for k, start in enumerate((0, 54, 108, 162)):
                track = fx.track(db, left, k + 1, range(start, start + 50, 2))
                fx.fish(db, left, start, taxon_id=self.taxa[k % 3], length=100.0, track_id=track)
                fx.event(db, track, "grazing", start + 4, start + 14)
                fx.event(db, track, "bite", start + 30)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result, package = self._package(process)
        dataset = next((package / eg.TRACKING_DIR).iterdir())
        coco = json.loads((dataset / "coco_vid.json").read_text(encoding="utf-8"))
        frames = sorted((i["frame_id"], i["split"]) for i in coco["images"] + coco["event_images"])
        for (f1, s1), (f2, s2) in zip(frames, frames[1:]):
            if s1 != s2:
                self.assertGreater(f2 - f1, 10, (f1, s1, f2, s2))
        # Un seul groupe possible : dit, jamais une validation faite de voisines.
        self.assertIn("aucun exemple en validation et test", result["incomplete"])

    def test_aucun_exemple_echec_dit_et_rien_garde(self):
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Vide", takes=1, frames=60,
            )
            left = pairs[0]["left"]
            fx.track(db, left, 1, range(0, 50, 2))                  # suivi, sans événement
            lone = fx.fish(db, left, 20, taxon_id=self.taxa[0], length=90.0)
            add_fish_event(db, annotation_id=lone, event_type="bite", frame_start=21, author="t")
        out = self.tmp_path / "exports"
        process = self._run(out, [sid])
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("GrazingExportError", process.stderr)
        self.assertIn("Aucun exemple", process.stderr)
        self.assertIn("1 événement hors du jeu (poisson sans piste : 1)", process.stderr)
        self.assertEqual([p for p in out.iterdir()] if out.exists() else [], [],
                         "aucun dossier, ni terminé ni temporaire")

    def test_cas_du_0712_sans_piste_dit_aucune_piste(self):
        """Suivi en échec, broutage de 2 min 47 s posé sur la fiche : échec dit, rien gardé."""
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Sans suivi", takes=1, frames=60,
            )
            left = pairs[0]["left"]
            nu = fx.fish(db, left, 5, taxon_id=self.taxa[0], length=90.0)
            add_fish_event(db, annotation_id=nu, event_type="grazing", frame_start=5,
                           frame_end=5 + 1670, author="t")
        out = self.tmp_path / "exports"
        process = self._run(out, [sid])
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("Aucune piste dans ces vidéos", process.stderr)
        self.assertIn("poisson sans piste : 1", process.stderr)
        self.assertNotIn('"output_path"', process.stdout)
        self.assertEqual(list(out.iterdir()) if out.exists() else [], [])

    def test_broutage_long_suivi_en_partie_jamais_de_cadre_invente(self):
        """2 min 47 s de broutage, suivi de 1 à 30 s puis de 160 à 168 s (décision du pilote, 07/12)."""
        frames = 1700
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "vidéos longues", name="Long broutage",
                takes=1, frames=frames,
            )
            left = pairs[0]["left"]
            holed = fx.track(db, left, 1, [*range(10, 301, 2), *range(1600, 1681, 2)], box=(20, 20, 60, 50))
            fx.fish(db, left, 10, taxon_id=self.taxa[0], length=150.0, track_id=holed)
            grazing_id = fx.event(db, holed, "grazing", 10, 1680)          # 1671 images à 10 i/s
            bite_id = fx.event(db, holed, "bite", 100)                      # dans le broutage
            sparse = fx.track(db, left, 3, [400, 401, 1300, 1301], box=(90, 60, 130, 90))
            fx.fish(db, left, 400, taxon_id=self.taxa[2], length=80.0, track_id=sparse)
            fx.event(db, sparse, "grazing", 400, 1301)                     # deux bouts de 0,2 s
            dense = fx.track(db, left, 2, range(0, 400, 2), box=(80, 40, 140, 100))
            fx.fish(db, left, 0, taxon_id=self.taxa[1], length=90.0, track_id=dense)
            fx.event(db, dense, "bite", 300)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result, package = self._package(process)
        segments = self._segments(package)
        pieces = [r for r in segments if r["evenement_id"] == grazing_id]
        self.assertEqual([(r["extrait_debut"], r["extrait_fin"], r["troncon"], r["troncons"]) for r in pieces],
                         [(10, 300, 1, 2), (1600, 1680, 2, 2)], "un exemple par tronçon suivi")
        self.assertTrue(all(r["tronque"] for r in pieces))
        self.assertEqual([len(r["images"]) for r in pieces], [30, 9], "une image par seconde du tronçon")
        # La part non suivie : comptée, listée, dite.
        outside = {r["evenement_id"]: r for r in _rows(package / eg.OUTSIDE_CSV)}
        self.assertEqual(outside[grazing_id]["raison"], eg.REASON_PARTIAL)
        self.assertEqual(outside[grazing_id]["explication"],
                         "broutage partiellement suivi : 37,2 s suivies sur 167,1 s")
        self.assertIn("1 événement suivi en partie : 37,2 s suivies sur 167,1 s", result["incomplete"])
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        self.assertIn("suivi en partie donne un exemple par tronçon suivi", readme)
        # Deux bouts de 0,2 s : aucun exemple, rien d'inventé entre eux.
        self.assertFalse(any(r["piste_externe"] == 3 for r in segments))
        # Bouchée dans le broutage : les deux exemples se nomment l'un l'autre.
        bite = next(r for r in segments if r["evenement_id"] == bite_id)
        self.assertIn(bite["segment_id"], pieces[0]["chevauche"])
        self.assertIn(pieces[0]["segment_id"], bite["chevauche"])
        self.assertEqual(len(bite["images"]), eg.MIN_IMAGES_PER_EXAMPLE)
        self.assertTrue(any(r["type"] == eg.KIND_NEGATIVE for r in segments))
        self._assert_no_long_interpolation(package, segments)
        # Densité réglable : deux images par seconde.
        again = self._run(self.tmp_path / "exports-2", [sid], "--images-par-seconde", "2")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        denser = [r for r in self._segments(self._package(again)[1]) if r["evenement_id"] == grazing_id]
        self.assertEqual([len(r["images"]) for r in denser], [59, 17])

    def _assert_no_long_interpolation(self, package: Path, segments: list[dict]) -> None:
        """Aucune image d'exemple, positif ou négatif, n'a un cadre interpolé sur plus d'1 s."""
        checked = 0
        for row in segments:
            limit = eg.frames_for(eg.MAX_SAMPLE_GAP_S, row["fps"])
            for image in row["images"]:
                self.assertTrue((package / image["image"]).is_file(), image["image"])
                if image["origine"] == eg.ORIGIN_INTERPOLATED:
                    before, after = image["entre"]
                    self.assertLessEqual(after - before, limit, (row["segment_id"], image))
                    self.assertTrue(before < image["image_index"] < after)
                    checked += 1
        self.assertGreater(checked, 0, "le cas interpolé est bien exercé")

    def test_decoupage_stratifie_broutage_partout_et_manques_dits_par_etiquette(self):
        """Broutages sur trois prises, un seul nettoyage sur deux autres (relecture du 07/12)."""
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Strates", takes=5, frames=200,
            )
            for index, pair in enumerate(pairs):
                track = fx.track(db, pair["left"], index + 1, range(0, 191, 2))
                fx.fish(db, pair["left"], 0, taxon_id=self.taxa[index % 3], length=100.0, track_id=track)
                if index < 3:
                    for start in (10, 60, 110):
                        fx.event(db, track, "grazing", start, start + 10)
                else:
                    fx.event(db, track, "nettoyage", 50)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result, package = self._package(process)
        segments = self._segments(package)
        grazing_splits = {r["sous_ensemble"] for r in segments if r["etiquette"] == "grazing"}
        self.assertEqual(grazing_splits, {"train", "val", "test"}, "du broutage dans chaque sous-ensemble")
        cleaning = {r["sous_ensemble"] for r in segments if r["etiquette"] == "nettoyage"}
        self.assertEqual(cleaning, {"train", "val"})
        self.assertIn("pas de nettoyage en test : il faut au moins 3 prises ou blocs qui en portent (2 ici)",
                      result["incomplete"])
        self.assertNotIn("pas de broutage", result["incomplete"])
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        self.assertIn("pas de nettoyage en test", readme)
        self.assertIn("Découpage stratifié par étiquette, le broutage d'abord", readme)

    def test_date_inconnue_aucun_negatif_sur_la_piste_et_etiquette_dite(self):
        from src.annodb import frame_ref
        from src.annodb.models import TemporalEvent

        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Sans date", takes=1, frames=200,
                videos=False,
            )
            left = pairs[0]["left"]
            lost = fx.track(db, left, 1, range(0, 191, 2))
            kept = fx.track(db, left, 2, range(0, 191, 2), box=(80, 40, 140, 100))
            fx.event(db, lost, "grazing", 20, 40)
            fx.event(db, kept, "grazing", 20, 40)
            undated = fx.event(db, lost, "bite", 90)
            db.get(TemporalEvent, undated).frame_ref = frame_ref.FRAME_REF_TIMELINE_LEGACY
            # Décalage de synchro perdu : ni sur la prise, ni sur la session.
            for pair in sessions_media_pairs(db, sid):
                pair.frame_offset = None
            db.get(fx.sessions_mod.CaptureSession, sid).frame_offset = None
            db.flush()
            with patch.object(frame_ref, "timeline_offset", return_value=None):
                plan = eg.plan_segments(db, [left], seed=42)
        row = next(r for r in plan.outside if r["evenement_id"] == undated)
        self.assertEqual((row["raison"], row["etiquette"], row["piste_db"]),
                         (eg.REASON_DATE_UNKNOWN, "bite", lost))
        self.assertTrue(plan.negatives)
        self.assertFalse([n for n in plan.negatives if n["piste_db"] == lost],
                         "aucun négatif sur la piste d'un poisson dont un événement a perdu sa date")

    def test_images_illisibles_comptees_et_dites(self):
        sid, _posed = self._demo_session("Illisibles", takes=3, missing_last=False)
        (self.tmp_path / "paquet").mkdir()
        with session_scope(self.db_path) as db:
            media = [m for p in sessions_media_pairs(db, sid) for m in (p.left_media_id,)]
            with patch.object(eg, "materialize_frame_image", return_value=None):
                built = eg.build_package(
                    db, self.tmp_path / "paquet", media_ids=media,
                    ratios={"train": .7, "val": .15, "test": .15}, seed=42,
                    dataset_name="illisibles", dataset_version="1.0.0",
                )
        images = built.summary["images"]
        self.assertGreater(images["removed_unreadable"], 0)
        self.assertGreater(images["examples_missing_bounds"], 0)
        reasons = " ; ".join(eg.incomplete_reasons(built.summary))
        self.assertIn(f"illisibles dans la vidéo : {images['removed_unreadable']}", reasons)
        self.assertIn("dont la première ou la dernière de", reasons)

    def test_place_comptee_avec_les_extraits_selon_la_densite(self):
        import importlib.util

        sid, _posed = self._demo_session("Place", takes=1, missing_last=False)
        spec = importlib.util.spec_from_file_location("export_session_script", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with session_scope(self.db_path) as db:
            media = [p.left_media_id for p in sessions_media_pairs(db, sid)]
            tracking = module.check_free_space(db, self.tmp_path, media, "tracking")["needed_bytes"]
            one = module.check_free_space(db, self.tmp_path, media, "grazing", 1.0)["needed_bytes"]
            five = module.check_free_space(db, self.tmp_path, media, "grazing", 5.0)["needed_bytes"]
            extra = eg.estimate_extract_frames(db, media, 5.0)
        self.assertGreater(one, tracking)
        self.assertGreater(five, one)
        self.assertGreater(sum(extra.values()), 0)

    def test_piste_sur_la_camera_droite_avec_decalage_images_de_la_bonne_video(self):
        import cv2

        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Droite", takes=1, frames=200,
            )
            for pair in sessions_media_pairs(db, sid):
                pair.frame_offset = 7
            right = pairs[0]["right"]
            track = fx.track(db, right, 1, range(0, 191, 2))
            fx.fish(db, right, 0, taxon_id=self.taxa[0], length=120.0, track_id=track)
            fx.event(db, track, "grazing", 21, 41)
            legacy = fx.event(db, track, "bite", 100)
            from src.annodb.models import TemporalEvent
            from src.annodb import frame_ref

            db.get(TemporalEvent, legacy).frame_ref = frame_ref.FRAME_REF_TIMELINE_LEGACY
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        _result_, package = self._package(process)
        segments = self._segments(package)
        grazing = next(r for r in segments if r["etiquette"] == "grazing")
        bite = next(r for r in segments if r["evenement_id"] == legacy)
        self.assertEqual((grazing["camera"], grazing["media_id"]), ("droite", right))
        # Index historique de la frise : +7 (décalage figé de la prise).
        self.assertEqual(bite["image_debut"], 107)
        for row in (grazing, bite):
            for image in row["images"]:
                self.assertIn(right, image["image"])
                pixels = cv2.imread(str(package / image["image"]))
                # Vidéo droite de la prise 1 : fond (90 + 3 × image) modulo 255.
                expected = (90 + 3 * image["image_index"]) % 255
                self.assertLessEqual(abs(int(pixels[2, 2, 0]) - expected), 6, image)

    def test_images_reparties_sur_la_duree(self):
        short = eg.sample_frames(0, 9, 10.0, 1.0)
        self.assertEqual(len(short), eg.MIN_IMAGES_PER_EXAMPLE)
        self.assertEqual((short[0], short[-1]), (0, 9))
        frames = eg.sample_frames(100, 100 + 30 * 167 - 1, 30.0, 1.0)
        self.assertEqual(len(frames), 167)
        self.assertEqual((frames[0], frames[-1]), (100, 100 + 30 * 167 - 1))
        self.assertEqual(eg.sample_frames(5, 5, 30.0, 1.0), [5])
        self.assertEqual(len(eg.sample_frames(0, 3, 30.0, 1.0)), 4, "plafonné aux images de l'extrait")

    def test_annulation_aucun_dossier_au_nom_d_export(self):
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Longue", takes=2, frames=400,
            )
            for index, pair in enumerate(pairs):
                track = fx.track(db, pair["left"], index + 1, range(0, 400))
                fx.event(db, track, "grazing", 50, 90)
        out = self.tmp_path / "exports-annule"
        cmd = [sys.executable, str(SCRIPT), "--db", str(self.db_path), "--out", str(out),
               "--session", sid, "--format", "grazing"]
        proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
        temp, killed = None, False
        deadline = time.time() + 120
        for line in proc.stdout:
            if line.startswith("DOSSIER_TEMPORAIRE "):
                temp = Path(line.split(" ", 1)[1].strip())
            if line.startswith("PROGRESSION") and "Images" in line and temp is not None:
                proc.kill()
                killed = True
                break
            if time.time() > deadline:
                break
        proc.wait(30)
        proc.stdout.close()
        self.assertTrue(killed, "export arrêté en cours d'images")
        self.assertTrue(temp.name.startswith(".") and temp.name.endswith(".en-cours"))
        finished = [p for p in out.iterdir() if not p.name.startswith(".")]
        self.assertEqual(finished, [], "aucun dossier au nom d'export terminé")

    def test_plusieurs_sessions_un_seul_jeu_decoupe_par_session(self):
        ids = [self._demo_session(f"Sortie {i}", takes=1, missing_last=False, root_name=f"v{i}")[0]
               for i in range(3)]
        process = self._run(self.tmp_path / "exports", ids)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result, package = self._package(process)
        self.assertIn("3_sessions_broutage", package.name)
        report = json.loads((package / eg.REPORT_NAME).read_text(encoding="utf-8"))
        self.assertEqual(report["split"]["grain"], "session")
        segments = self._segments(package)
        sessions_by_split = defaultdict(set)
        for row in segments:
            sessions_by_split[row["sous_ensemble"]].add(row["session"])
        self.assertEqual(set(sessions_by_split), {"train", "val", "test"})
        seen = [s for names in sessions_by_split.values() for s in names]
        self.assertEqual(len(seen), len(set(seen)), "une session dans deux sous-ensembles")
        self.assertEqual(result["incomplete"].count("aucun exemple"), 0)


class GrazingUnitTest(GrazingCase):
    def test_repartition_des_groupes_valide_et_test_avec_exemples(self):
        stats = {f"g{i}": {"images": 50, "positives": p, "negatives": p}
                 for i, p in enumerate((1, 5, 2, 0, 0, 7))}
        ratios = {"train": 0.7, "val": 0.15, "test": 0.15}
        split = eg.assign_groups(stats, ratios, 42)
        self.assertEqual(split, eg.assign_groups(stats, ratios, 42))
        with_examples = {split[g] for g, s in stats.items() if s["positives"]}
        self.assertEqual(with_examples, {"train", "val", "test"})
        self.assertEqual(set(split), set(stats))

    def test_voisines_detectees(self):
        with session_scope(self.db_path) as db:
            _sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="V", takes=1, frames=20, videos=False,
            )
            left = pairs[0]["left"]
            images = [{"media_id": left, "frame_index": 10, "split": "train"},
                      {"media_id": left, "frame_index": 15, "split": "val"},
                      {"media_id": left, "frame_index": 40, "split": "test"}]
            leaks = eg.neighbour_leaks(db, images, {left: 10})
        self.assertEqual(len(leaks), 1)
        self.assertEqual(leaks[0]["sous_ensembles"], ["train", "val"])
