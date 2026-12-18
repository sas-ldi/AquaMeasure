"""Jeux d'entraînement d'une ou plusieurs sessions (lot X).

Par le vrai script `scripts/export_session.py`, sur une base et des vidéos
jetables : découpage qui ne laisse jamais validation ni test vides (plusieurs
prises, une seule prise), classes, images présentes et lisibles, `data.yaml`
valide, COCO-VID avec les événements posés sans piste, annulation sans
dossier à moitié écrit, plusieurs sessions fusionnées, place libre.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

from annotations import session_fixture as fx
from annotations.helpers import TempDbCase

from src.annodb import export_core
from src.annodb.connection import init_db, session_scope

ROOT = Path(__file__).resolve().parents[2] / "src" / "annotations"
SCRIPT = ROOT / "scripts" / "export_session.py"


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


class TrainingExportCase(TempDbCase):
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
        cmd = [sys.executable, str(SCRIPT), "--db", str(self.db_path), "--out", str(out)]
        for sid in sessions:
            cmd += ["--session", sid]
        return subprocess.run(cmd + list(extra), cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def _session(self, name: str, takes: int, frames_per_take: int, *, frames: int = 60,
                 unidentified_every: int = 0) -> tuple[str, list[dict]]:
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name=name, takes=takes, frames=frames,
            )
            n = 0
            for pair in pairs:
                step = max(1, (frames - 2) // frames_per_take)
                for k in range(frames_per_take):
                    ident = not (unidentified_every and n % unidentified_every == unidentified_every - 1)
                    fx.fish(db, pair["left"], 1 + k * step, taxon_id=self.taxa[n % 3],
                            length=100.0 + n, identified=ident)
                    n += 1
        return sid, pairs

    @staticmethod
    def _dataset(package: Path, sub: str) -> Path:
        return next(p.parent for p in (package / sub).rglob("manifest.json"))


class DetectionSetTest(TrainingExportCase):
    def _check_detection(self, package: Path) -> dict:
        import cv2
        import yaml

        dataset = self._dataset(package, "coco")
        splits = json.loads((dataset / "splits.json").read_text(encoding="utf-8"))
        composition = splits["composition"]
        for name in ("train", "val", "test"):
            self.assertGreater(composition[name]["images"], 0, f"{name} vide : {splits.get('decision')}")
        # Aucun groupe dans deux sous-ensembles.
        seen = {}
        for split, groups in splits["group_ids"].items():
            for group in groups:
                self.assertNotIn(group, seen, f"{group} dans {seen.get(group)} et {split}")
                seen[group] = split
        self.assertEqual(splits["decision"]["seed"], 42)
        self.assertAlmostEqual(splits["decision"]["ratios"]["train"], 0.70)
        # Images présentes et lisibles.
        coco = json.loads((dataset / "instances_species.json").read_text(encoding="utf-8"))
        self.assertTrue(coco["images"])
        for image in coco["images"]:
            path = dataset / "images" / image["file_name"]
            self.assertTrue(path.is_file(), path)
            self.assertIsNotNone(cv2.imread(str(path)), path)
        # Classes : les espèces validées seulement.
        names = {c["name"] for c in coco["categories"]}
        self.assertEqual(names & {"Pisces exemplum00", "Pisces exemplum01", "Pisces exemplum02"},
                         {"Pisces exemplum00", "Pisces exemplum01", "Pisces exemplum02"})
        # data.yaml valide, chemins existants, mêmes classes.
        data_yaml = dataset / "yolo" / "data.yaml"
        data = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))
        for key in ("train", "val", "test"):
            folder = data_yaml.parent / data[key]
            self.assertTrue(folder.is_dir(), folder)
            self.assertTrue(any(folder.glob("*.jpg")), f"YOLO {key} vide")
        self.assertEqual(sorted(data["names"].values()), sorted(
            c["name"] for c in coco["categories"] if c["name"] in names and not c.get("ignore")
        )[: len(data["names"])])
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        for text in ("Classes", "validation", "yolo detect train", "data.yaml",
                     "Les quatre exports de session", "instances_fish.json", "Unité de découpage"):
            self.assertIn(text, readme)
        self.assertNotIn("—", readme)
        # Le LISEZ-MOI ne promet pas des images corrigées quand elles sortent brutes.
        report = json.loads((dataset / "export_report.json").read_text(encoding="utf-8"))
        spaces = (report.get("coordinate_frame") or {}).get("image_space_counts") or {}
        from src.annodb.rectify import IMAGE_SPACE_RAW

        if spaces and set(spaces) == {IMAGE_SPACE_RAW}:
            self.assertIn("Images BRUTES", readme)
            self.assertNotIn("corrigées par la calibration", readme)
        return splits

    def test_plusieurs_prises_validation_et_test_non_vides(self):
        sid, _pairs = self._session("Trois prises", takes=3, frames_per_take=8)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result = _result(process.stdout)
        package = Path(result["output_path"])
        splits = self._check_detection(package)
        self.assertEqual(splits["decision"]["grain"], "block", "3 prises : trop peu pour le grain prise")
        self.assertTrue(all(result["split_images"][k] > 0 for k in ("train", "val", "test")))
        self.assertIn("PROGRESSION 100", process.stdout)

    def test_une_seule_prise_blocs_contigus(self):
        sid, pairs = self._session("Une prise", takes=1, frames_per_take=30)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        package = Path(_result(process.stdout)["output_path"])
        splits = self._check_detection(package)
        # Chaque bloc est un intervalle d'images contiguës, sans chevauchement.
        dataset = self._dataset(package, "coco")
        meta = json.loads((dataset / "annotations_meta.json").read_text(encoding="utf-8"))
        block_of_frame = {row["frame_index"]: row["group"] for row in meta["annotations"]}
        spans = {}
        for frame, block in block_of_frame.items():
            low, high = spans.get(block, (frame, frame))
            spans[block] = (min(low, frame), max(high, frame))
        ordered = sorted(spans.values())
        for (a_low, a_high), (b_low, _b_high) in zip(ordered, ordered[1:]):
            self.assertLess(a_high, b_low, "deux blocs se chevauchent")
        self.assertGreaterEqual(len(spans), 3)

    def test_trop_peu_d_images_le_dit(self):
        sid, _pairs = self._session("Deux images", takes=1, frames_per_take=2)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result = _result(process.stdout)
        self.assertIn("Trop peu d'images", result["split_warning"])
        readme = (Path(result["output_path"]) / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        self.assertIn("Trop peu d'images", readme)

    def test_poissons_non_valides_jamais_en_validation_ni_test(self):
        sid, _pairs = self._session("Mixte", takes=2, frames_per_take=15, unidentified_every=4)
        process = self._run(self.tmp_path / "exports", [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        package = Path(_result(process.stdout)["output_path"])
        dataset = self._dataset(package, "coco")
        splits = json.loads((dataset / "splits.json").read_text(encoding="utf-8"))
        for name in ("val", "test"):
            self.assertEqual(splits["composition"][name]["ignored_annotations"], 0)
            self.assertGreater(splits["composition"][name]["images"], 0)

    def test_plusieurs_sessions_un_seul_jeu_decoupe_par_session(self):
        ids = [self._session(f"Sortie {i}", takes=1, frames_per_take=4)[0] for i in range(4)]
        process = self._run(self.tmp_path / "exports", ids)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result = _result(process.stdout)
        package = Path(result["output_path"])
        self.assertIn("4_sessions", package.name)
        dataset = self._dataset(package, "coco")
        splits = json.loads((dataset / "splits.json").read_text(encoding="utf-8"))
        self.assertEqual(splits["decision"]["grain"], "session")
        self.assertTrue(all(g.startswith("session:") for g in splits["groups"]))
        per_split = {name: set(splits["session_ids"][name]) for name in ("train", "val", "test")}
        self.assertTrue(all(per_split.values()))
        self.assertFalse(per_split["train"] & per_split["val"] or per_split["train"] & per_split["test"])
        summary = json.loads((package / "session.json").read_text(encoding="utf-8"))
        self.assertEqual(len(summary["sessions"]), 4)

    def test_annulation_aucun_dossier_au_nom_d_export(self):
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Longue", takes=2, frames=400,
            )
            for pair in pairs:
                for k in range(0, 400, 2):
                    fx.fish(db, pair["left"], k, taxon_id=self.taxa[k % 3], length=120.0)
        out = self.tmp_path / "exports-annule"
        cmd = [sys.executable, str(SCRIPT), "--db", str(self.db_path), "--out", str(out), "--session", sid]
        proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
        temp = None
        killed = False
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
        self.assertTrue(killed, "export arrêté en cours d'images")
        self.assertTrue(temp.name.startswith(".") and temp.name.endswith(".en-cours"))
        finished = [p for p in out.iterdir() if not p.name.startswith(".")]
        self.assertEqual(finished, [], "aucun dossier au nom d'export terminé")

    def test_place_insuffisante_rien_n_est_ecrit(self):
        sid, _pairs = self._session("Place", takes=1, frames_per_take=3)
        with session_scope(self.db_path) as db:
            import importlib.util

            spec = importlib.util.spec_from_file_location("export_session_script", SCRIPT)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            full = type("U", (), {"free": 1024})()
            with patch.object(module.shutil, "disk_usage", return_value=full):
                with self.assertRaises(OSError) as caught:
                    module.check_free_space(db, self.tmp_path / "plein", [], "coco")
                # Une session avec des images : il faut plus que 1 Ko.
                media = [p["left"] for p in _pairs]
                with self.assertRaises(OSError):
                    module.check_free_space(db, self.tmp_path / "plein", media, "coco")
        self.assertIn("Place insuffisante", str(caught.exception))
        self.assertFalse(any((self.tmp_path / "plein").glob("session_*")))


class TrackingSetTest(TrainingExportCase):
    def test_coco_vid_porte_pistes_et_evenements_sans_piste(self):
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Suivi", takes=2, frames=60,
            )
            for index, pair in enumerate(pairs):
                for t in range(3):
                    start = 2 + t * 18
                    track = fx.track(db, pair["left"], 10 * index + t, range(start, start + 12, 2))
                    fx.fish(db, pair["left"], start, taxon_id=self.taxa[t], length=150.0, track_id=track)
                    fx.event(db, track, "bite", start + 2)
                    fx.event(db, track, "fuite", start + 4, start + 9)
            # Poisson sans piste avec un événement de fiche (type personnalisé).
            lone = fx.fish(db, pairs[0]["left"], 57, taxon_id=self.taxa[1], length=99.0)
            fx.flag(db, lone, "nettoyage")
        process = self._run(self.tmp_path / "exports", [sid], "--format", "tracking")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        package = Path(_result(process.stdout)["output_path"])
        dataset = self._dataset(package, "tracking")
        payload = json.loads((dataset / "coco_vid.json").read_text(encoding="utf-8"))
        forms = {e.get("form") for e in payload["events"]}
        self.assertEqual(forms, {"date_sur_piste", "drapeau_de_fiche"})
        fiche = [e for e in payload["events"] if e["form"] == "drapeau_de_fiche"]
        self.assertEqual(len(fiche), 1)
        self.assertEqual(fiche[0]["spatial_annotation_id"], lone)
        self.assertIsNone(fiche[0]["track_id"])
        self.assertEqual(fiche[0]["frame_index"], 57)
        self.assertEqual(fiche[0]["event_type"], "nettoyage")
        self.assertTrue(fiche[0]["fish_bbox"])
        image = dataset / fiche[0]["start_image_file_name"]
        self.assertTrue(image.is_file(), image)
        lines = (dataset / "track_events.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), len(payload["events"]))
        self.assertEqual(len(payload["events"]), 13)
        splits = json.loads((dataset / "splits.json").read_text(encoding="utf-8"))
        for name in ("train", "val", "test"):
            self.assertGreater(splits["composition"][name]["images"], 0, splits.get("decision"))
        # Une piste n'est jamais coupée entre deux sous-ensembles.
        split_of_track = {}
        image_split = {img["id"]: img["split"] for img in payload["images"]}
        for ann in payload["annotations"]:
            split = image_split[ann["image_id"]]
            self.assertEqual(split_of_track.setdefault(ann["instance_id"], split), split)
        self.assertTrue(any(dataset.joinpath("mot").rglob("gt.txt")))
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        self.assertIn("drapeau_de_fiche", readme)

    def test_evenements_de_fiche_sortent_une_seule_fois_et_provenance_dite(self):
        """Relecture du 29/11 : un drapeau sortait deux fois (`flag:` et `fiche:`).

        Une seule lecture (celle de la fiche et de la frise) : chaque
        événement sort une fois, avec l'identifiant de la fiche, et le
        rapport dit les tables d'où il vient.
        """
        from src.annodb.fish_events import add_fish_event

        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Unique", takes=2, frames=60,
            )
            left = pairs[0]["left"]
            track = fx.track(db, left, 1, range(2, 20, 2))
            suivi = fx.fish(db, left, 4, taxon_id=self.taxa[0], length=150.0, track_id=track)
            fx.event(db, track, "bite", 6)
            fx.flag(db, suivi, "nettoyage")          # drapeau sur un poisson suivi
            ancien = fx.fish(db, left, 40, taxon_id=self.taxa[1], length=99.0)
            fx.flag(db, ancien, "nettoyage")         # ancien drapeau, sans piste
            nu = fx.fish(db, pairs[1]["left"], 30, taxon_id=self.taxa[2], length=80.0)
            bouchee = add_fish_event(db, annotation_id=nu, event_type="bite", frame_start=33,
                                     author="test").id
        process = self._run(self.tmp_path / "exports", [sid], "--format", "tracking")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        package = Path(_result(process.stdout)["output_path"])
        dataset = self._dataset(package, "tracking")
        payload = json.loads((dataset / "coco_vid.json").read_text(encoding="utf-8"))
        events = payload["events"]
        ids = [e["id"] for e in events]
        self.assertEqual(len(ids), len(set(ids)), "aucun événement en double")
        self.assertEqual(len(events), 4, ids)
        self.assertFalse([i for i in ids if i.startswith("fiche:")], "un seul format d'identifiant")
        fiche = {e["id"]: e for e in events if e["form"] == "drapeau_de_fiche"}
        self.assertEqual(set(fiche), {f"flag:{suivi}:nettoyage", f"flag:{ancien}:nettoyage", bouchee})
        on_track = fiche[f"flag:{suivi}:nettoyage"]
        self.assertIsNotNone(on_track["track_id"], "le poisson suivi nomme sa piste")
        self.assertEqual(on_track["track_db_id"], track)
        self.assertIsNone(fiche[f"flag:{ancien}:nettoyage"]["track_id"])
        self.assertEqual(fiche[bouchee]["frame_index"], 33)
        self.assertEqual(fiche[bouchee]["spatial_annotation_id"], nu)
        for row in fiche.values():
            self.assertTrue(row["fish_bbox"], row["id"])
            self.assertTrue(row["measurement_mm"], row["id"])
        lines = (dataset / "track_events.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(sorted(json.loads(line)["id"] for line in lines), sorted(ids))
        # Le rapport dit la vraie provenance.
        report = json.loads((dataset / "export_report.json").read_text(encoding="utf-8"))["events"]
        self.assertIn("fish_events", report["source_table"])
        self.assertIn("spatial_behavior_flags", report["source_table"])
        self.assertEqual(report["by_source_table"], {
            "fish_events": 1, "spatial_behavior_flags": 2, "temporal_events": 1,
        })
        self.assertEqual(report["count"], 4)

    def test_lisez_moi_dit_le_contenu_la_provenance_et_l_unite_de_decoupage(self):
        """Le chercheur sait ce que contient chaque export, et d'où viennent les événements."""
        import csv
        from collections import Counter

        from src.annodb.export_behavior import EVENT_SOURCE_TABLES, SPLIT_UNIT
        from src.annodb.fish_events import add_fish_event

        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Lisible", takes=2, frames=60,
            )
            for index, pair in enumerate(pairs):
                track = fx.track(db, pair["left"], index, range(2, 30, 2))
                fx.fish(db, pair["left"], 4, taxon_id=self.taxa[index], length=150.0, track_id=track)
                fx.event(db, track, "bite", 6)
                fx.event(db, track, "fuite", 10, 16)
            ancien = fx.fish(db, pairs[0]["left"], 45, taxon_id=self.taxa[1], length=99.0)
            fx.flag(db, ancien, "nettoyage")
            nu = fx.fish(db, pairs[1]["left"], 50, taxon_id=self.taxa[2], length=80.0)
            add_fish_event(db, annotation_id=nu, event_type="bite", frame_start=52, author="test")

        overview = ("Les quatre exports de session", "Tableaux CSV", "COCO avec images", "YOLO", "Jeu broutage",
                    "COCO-VID", "sans piste")
        tracking = self._run(self.tmp_path / "exports", [sid], "--format", "tracking")
        self.assertEqual(tracking.returncode, 0, tracking.stdout + tracking.stderr)
        package = Path(_result(tracking.stdout)["output_path"])
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        report = json.loads((self._dataset(package, "tracking") / "export_report.json")
                            .read_text(encoding="utf-8"))["events"]
        for text in overview + ("track_events.jsonl", "coco_vid.json", "event_images/",
                                "Chaque image du paquet appartient à un seul sous-ensemble",
                                "Unité de découpage"):
            self.assertIn(text, readme)
        self.assertEqual(set(report["by_source_table"]), set(EVENT_SOURCE_TABLES))
        for table in EVENT_SOURCE_TABLES:
            self.assertIn(f"- {table} ({report['by_source_table'][table]}) :", readme)
        # La valeur historique de `splits.unit` est gardée, et expliquée.
        self.assertIn(f'unit = "{SPLIT_UNIT}"', readme)
        self.assertIn("l'unité réelle est l'événement daté", readme)
        self.assertNotIn("—", readme)

        tables = self._run(self.tmp_path / "exports", [sid], "--format", "csv")
        self.assertEqual(tables.returncode, 0, tables.stdout + tables.stderr)
        package = Path(_result(tables.stdout)["output_path"])
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        with (package / "evenements.csv").open(encoding="utf-8-sig", newline="") as handle:
            written = Counter(row["source_table"] for row in csv.DictReader(handle))
        self.assertEqual(set(written), set(EVENT_SOURCE_TABLES))
        for text in overview + ("evenements.csv", "Pas de découpage"):
            self.assertIn(text, readme)
        for table in EVENT_SOURCE_TABLES:
            self.assertIn(f"- {table} ({written[table]}) :", readme)
        self.assertNotIn("—", readme)

    def test_sans_piste_ni_evenement_refuse_clairement(self):
        sid, _pairs = self._session("Vide", takes=1, frames_per_take=3)
        process = self._run(self.tmp_path / "exports", [sid], "--format", "tracking")
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("Ni piste ni événement", process.stdout + process.stderr)


class EventImagesSplitTest(TrainingExportCase):
    """Rapport « export fiable » du 29/11 : les images rangées dans
    `event_images/` n'appartenaient à aucun sous-ensemble.

    Cinq sessions (grain session) : trois suivies, dont les événements
    tombent entre les images échantillonnées, et deux sans aucune piste, avec
    seulement des événements posés sur des poissons. Chaque image du paquet
    doit avoir un seul sous-ensemble, une vidéo jamais deux, et le LISEZ-MOI
    doit compter juste.
    """

    def _fixture(self) -> dict:
        from src.annodb.fish_events import add_fish_event

        ids: dict = {"track_events": [], "fish_events": [], "media_without_track": set()}
        with session_scope(self.db_path) as db:
            for s in range(5):
                sid, pairs = fx.session_with_takes(
                    db, self.project, self.tmp_path / "videos", name=f"Sortie {s}", takes=1, frames=60,
                )
                ids.setdefault("sessions", []).append(sid)
                left = pairs[0]["left"]
                if s < 3:
                    for t in range(3):
                        start = 2 + t * 18
                        track = fx.track(db, left, 10 * s + t, range(start, start + 12, 2))
                        fx.fish(db, left, start, taxon_id=self.taxa[t], length=150.0, track_id=track)
                        # Instants impairs : jamais une image échantillonnée.
                        ids["track_events"].append(fx.event(db, track, "bite", start + 3))
                        ids["track_events"].append(fx.event(db, track, "fuite", start + 1, start + 7))
                    lone = fx.fish(db, left, 57, taxon_id=self.taxa[1], length=99.0)
                    ids["fish_events"].append(add_fish_event(
                        db, annotation_id=lone, event_type="bite", frame_start=59, author="test").id)
                else:
                    ids["media_without_track"].add(left)
                    for k, frame in enumerate((11, 31)):
                        nu = fx.fish(db, left, frame, taxon_id=self.taxa[k], length=80.0 + k)
                        ids["fish_events"].append(add_fish_event(
                            db, annotation_id=nu, event_type="fuite", frame_start=frame + 1,
                            frame_end=frame + 3, author="test").id)
                    ancien = fx.fish(db, left, 45, taxon_id=self.taxa[2], length=70.0)
                    fx.flag(db, ancien, "nettoyage")
        return ids

    def _export(self, ids: dict) -> tuple[Path, Path, dict]:
        process = self._run(self.tmp_path / "exports", ids["sessions"], "--format", "tracking")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result = _result(process.stdout)
        package = Path(result["output_path"])
        return package, self._dataset(package, "tracking"), result

    def test_chaque_image_d_evenement_a_un_seul_sous_ensemble_et_aucune_video_n_est_coupee(self):
        ids = self._fixture()
        package, dataset, result = self._export(ids)
        payload = json.loads((dataset / "coco_vid.json").read_text(encoding="utf-8"))
        splits = json.loads((dataset / "splits.json").read_text(encoding="utf-8"))
        self.assertEqual(splits["decision"]["grain"], "session", splits["decision"])
        names = set(export_core.SPLIT_NAMES)

        # Aucune image orpheline : tout JPEG hors de mot/ est dans images/<split>/
        # ou event_images/<split>/, et référencé une seule fois dans coco_vid.json.
        referenced = [f"images/{img['file_name']}" for img in payload["images"]]
        referenced += [img["file_name"] for img in payload[export_core.EVENT_IMAGES_KEY]]
        self.assertEqual(len(referenced), len(set(referenced)), "une image référencée deux fois")
        on_disk = sorted(p.relative_to(dataset).as_posix() for p in dataset.rglob("*.jpg")
                         if p.relative_to(dataset).parts[0] != "mot")
        self.assertEqual(on_disk, sorted(referenced))
        split_of_file = {}
        for rel in on_disk:
            top, split, _name = rel.split("/")
            self.assertIn(top, ("images", export_core.EVENT_IMAGES_DIR), rel)
            self.assertIn(split, names, f"{rel} n'appartient à aucun sous-ensemble")
            split_of_file[rel] = split
        for img in payload[export_core.EVENT_IMAGES_KEY]:
            self.assertEqual(img["split"], split_of_file[img["file_name"]], img)
        self.assertGreater(len(payload[export_core.EVENT_IMAGES_KEY]), 0)

        # Aucune vidéo coupée entre deux sous-ensembles, images d'événement comprises.
        split_of_media: dict = {}
        for img in payload["images"] + payload[export_core.EVENT_IMAGES_KEY]:
            split_of_media.setdefault(img["media_id"], set()).add(img["split"])
        for media_id, found in split_of_media.items():
            self.assertEqual(len(found), 1, f"vidéo {media_id} coupée : {found}")
        self.assertTrue(ids["media_without_track"] <= set(split_of_media),
                        "les vidéos sans piste ont leurs images d'événement")
        groups: dict = {}
        for split, listed in splits["group_ids"].items():
            for group in listed:
                self.assertNotIn(group, groups, f"{group} dans {groups.get(group)} et {split}")
                groups[group] = split

        # Chaque événement, sur piste ou sans piste, porte le sous-ensemble de ses images.
        events = {e["id"]: e for e in payload["events"]}
        self.assertTrue(set(ids["track_events"]) | set(ids["fish_events"]) <= set(events))
        event_image = {img["id"]: img for img in payload[export_core.EVENT_IMAGES_KEY]}
        for event in events.values():
            self.assertIn(event["split"], names, event)
            for side in ("start", "end"):
                rel = event[f"{side}_image_file_name"]
                self.assertEqual(split_of_file[rel], event["split"], event)
                extra = event[f"{side}_event_image_id"]
                if extra is not None:
                    self.assertEqual(event_image[extra]["file_name"], rel)
                    self.assertIn(event["id"], event_image[extra]["event_ids"])
            self.assertEqual(split_of_media[event["media_id"]], {event["split"]}, event)
        lines = [json.loads(line) for line in
                 (dataset / "track_events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual({row["id"]: row["split"] for row in lines},
                         {key: row["split"] for key, row in events.items()})

        # Comptes du LISEZ-MOI et de session.json : ceux du disque et de coco_vid.json.
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        summary = json.loads((package / "session.json").read_text(encoding="utf-8"))
        labels = {"train": "entraînement", "val": "validation", "test": "test"}
        for split in export_core.SPLIT_NAMES:
            track_images = sum(1 for img in payload["images"] if img["split"] == split)
            boxes = sum(1 for ann in payload["annotations"]
                        if next(i for i in payload["images"] if i["id"] == ann["image_id"])["split"] == split)
            extra = sum(1 for rel, s in split_of_file.items()
                        if s == split and rel.startswith(export_core.EVENT_IMAGES_DIR))
            count = sum(1 for e in events.values() if e["split"] == split)
            self.assertIn(
                f"  {labels[split]} ({split}) : {track_images} image(s) de piste, {boxes} cadre(s), "
                f"{extra} image(s) d'événement, {count} événement(s)", readme,
            )
            self.assertEqual(summary["split"]["events"][split], count)
            self.assertEqual(summary["split"]["event_images"][split], extra)
            self.assertGreater(track_images, 0, f"{split} sans image de piste")
            self.assertGreater(count, 0, f"{split} sans événement")
        self.assertEqual(summary["split"]["event_rule"], export_core.EVENT_SPLIT_RULE)
        self.assertEqual(result["incomplete"], "", "trois sous-ensembles remplis")
        self.assertNotIn("n'appartient à aucun sous-ensemble", readme)
        self.assertIn(f"{export_core.EVENT_IMAGES_DIR}/<sous-ensemble>/", readme)
        self.assertNotIn("—", readme)

    def test_jeu_sans_piste_decoupe_et_sous_ensemble_vide_dit_incomplet(self):
        """Seulement des événements posés sur des poissons : découpés quand même."""
        from src.annodb.fish_events import add_fish_event

        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name="Sans piste", takes=2, frames=60,
            )
            for index, pair in enumerate(pairs):
                nu = fx.fish(db, pair["left"], 10, taxon_id=self.taxa[index], length=90.0)
                add_fish_event(db, annotation_id=nu, event_type="bite", frame_start=12, author="test")
        package, dataset, result = self._export({"sessions": [sid]})
        payload = json.loads((dataset / "coco_vid.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["images"], [])
        extra = payload[export_core.EVENT_IMAGES_KEY]
        self.assertEqual(len(extra), 2)
        for img in extra:
            self.assertTrue(img["file_name"].startswith(f"{export_core.EVENT_IMAGES_DIR}/{img['split']}/"))
            self.assertTrue((dataset / img["file_name"]).is_file())
        for event in payload["events"]:
            self.assertIn(event["split"], export_core.SPLIT_NAMES)
        # Deux images ne remplissent pas trois sous-ensembles : le paquet le dit.
        self.assertTrue(result["incomplete"].startswith("Export incomplet"), result)
        self.assertIn("Aucune piste dans ces vidéos", result["tracking_note"])
        self.assertNotIn("sans découpage", result["tracking_note"])


class GrainUnitTest(TrainingExportCase):
    def test_remplissage_ne_prend_jamais_un_groupe_non_identifie(self):
        frames = [
            export_core.ExportFrame(media_id="m", frame_index=i, media_type="video") for i in range(4)
        ]
        groups = {f.key: f"g{i}" for i, f in enumerate(frames)}
        plan = export_core.plan_splits(
            frames, groups, split_by="block", seed=42, ratios=export_core.DEFAULT_RATIOS,
            classes_of_group={}, class_weight={}, na_groups={"g0", "g1", "g2"}, fill_empty=True,
        )
        self.assertEqual({plan.split_of_group[g] for g in ("g0", "g1", "g2")}, {"train"})

    def test_coupes_jamais_au_milieu_d_une_piste(self):
        # Piste des images 5 à 55 : l'écart 10-50 est dedans, jamais coupé.
        cuts = export_core._cuts([0, 10, 50, 60, 100], 3, [(5, 55)])
        self.assertNotIn(1, cuts)
        self.assertEqual(len(cuts), 2)
        self.assertIn(3, cuts, "le plus grand écart permis (60-100) est coupé")

    def test_un_intervalle_d_evenement_n_est_jamais_coupe_entre_deux_blocs(self):
        # Durée posée sur un poisson sans piste (10 à 90), puis un instant à 200.
        events = [{"media_id": "m", "frame_start": 10, "frame_end": 90, "track_id": None},
                  {"media_id": "m", "frame_start": 200, "frame_end": 200, "track_id": None}]
        frames, spans = export_core._event_frames_to_plan(events, [], {})
        self.assertEqual(sorted(f.frame_index for f in frames.values()), [10, 90, 200])
        with session_scope(self.db_path) as db:
            groups = export_core.block_groups(db, list(frames.values()), spans_by_media=spans, target=3)
        self.assertEqual(groups["m_10"], groups["m_90"], "les deux bornes dans le même bloc")
        self.assertNotEqual(groups["m_90"], groups["m_200"])


if __name__ == "__main__":
    import unittest

    unittest.main()
