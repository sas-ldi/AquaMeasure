"""Lot U : Bilan et exports sur une session qui mêle données d'avant et d'après.

Le lot U ne migre rien (`33-lot-u-mesure.md` § 3) : une même session peut
porter les formes d'AVANT (durée sans trajet, trajet sans type, durée sur
piste, instant sans piste, ancien drapeau) et celles d'APRÈS (suivi typé,
bouchée posée pendant le suivi, trajet partiel, durée bornée puis arrêtée sans
trajet, second geste sur un poisson déjà annoté).

Invariant gardé ici, par chaque lecteur : **rien de perdu, rien de compté deux
fois**. Les dix événements posés sortent chacun une fois du compte unique, du
Bilan, de `evenements.csv`, du COCO-VID et du jeu broutage (exemple, ou ligne
de `hors_jeu.csv` avec sa raison) ; les neuf poissons sortent chacun une fois
du jeu de détection (COCO et YOLO).

Seconde partie : le poisson supprimé (décision 3 du pilote). Sa piste et les
durées de cette piste partent avec lui ; le Bilan et les exports n'en gardent
rien.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from annotations import session_fixture as fx
from annotations.helpers import TempDbCase

from src.annodb import export_grazing as eg
from src.annodb import fish_events as fe
from src.annodb import sessions as sessions_mod
from src.annodb.connection import init_db, session_scope
from src.annodb.export_session_tables import export_session_tables
from src.annodb.models import (
    CaptureSession,
    SpatialAnnotation,
    TemporalEvent,
    Track,
    TrackSample,
)
from src.annodb.session_summary import session_summary

ROOT = Path(__file__).resolve().parents[2] / "src" / "annotations"
SCRIPT = ROOT / "scripts" / "export_session.py"
FRAMES = 200
GRAZING, BITE = "grazing", "bite"

# Ce que la session mêlée contient, écrit une fois et relu par chaque test.
EVENT_TOTAL = 10
BY_TYPE = {GRAZING: 7, BITE: 3}
# Images couvertes par les sept broutages, bornes incluses.
GRAZING_FRAMES = 41 + 41 + 61 + 71 + 51 + 21 + 41
FISH_TOTAL = 9
TRACK_TOTAL = 5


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


def mixed_session(db, project_id: str, taxa: list[str], root: Path, *, videos: bool):
    """Deux prises : la première porte les formes d'avant, la seconde celles d'après.

    Rend l'identifiant de la session, ses prises, et chaque objet posé par son
    nom (`fish`, `tracks`, `events`).
    """
    sid, pairs = fx.session_with_takes(
        db, project_id, root, name="Mêlée", takes=2, frames=FRAMES, videos=videos,
    )
    before, after = pairs[0]["left"], pairs[1]["left"]
    fish, tracks, events = {}, {}, {}

    def fish_event(name: str, key: str, start: int, end: int | None = None) -> str:
        return fe.add_fish_event(db, annotation_id=fish[name], event_type=key,
                                 frame_start=start, frame_end=end, author="test").id

    # ── AVANT le lot ──────────────────────────────────────────────────────
    # Durée sans trajet : bornée par I et O, jamais suivie.
    fish["duree_nue"] = fx.fish(db, before, 20, taxon_id=taxa[0], length=120.0)
    events["duree_nue"] = fish_event("duree_nue", GRAZING, 20, 60)
    # Trajet sans type (« suivi nu ») : une piste, aucun événement.
    tracks["trajet_nu"] = fx.track(db, before, 1, range(100, 199, 2))
    fish["trajet_nu"] = fx.fish(db, before, 100, taxon_id=taxa[1], length=95.0,
                                track_id=tracks["trajet_nu"])
    # Durée avec trajet : sur la piste du poisson.
    tracks["duree_suivie"] = fx.track(db, before, 2, range(0, 121, 2), box=(70, 40, 130, 90))
    fish["duree_suivie"] = fx.fish(db, before, 0, taxon_id=taxa[0], length=150.0,
                                   track_id=tracks["duree_suivie"])
    events["duree_suivie"] = fx.event(db, tracks["duree_suivie"], GRAZING, 30, 70)
    # Instant sans piste, et ancien drapeau sans date.
    fish["instant_nu"] = fx.fish(db, before, 70, taxon_id=taxa[2], length=70.0)
    events["instant_nu"] = fish_event("instant_nu", BITE, 70)
    fish["drapeau"] = fx.fish(db, before, 75, taxon_id=taxa[2], length=72.0)
    fx.flag(db, fish["drapeau"], BITE)
    events["drapeau"] = f"flag:{fish['drapeau']}:{BITE}"

    # ── APRÈS le lot ──────────────────────────────────────────────────────
    # Suivi typé : la durée est écrite sur la piste, sur toute son étendue. La
    # bouchée posée pendant le suivi ouvert (avant le calcul du trajet) est
    # restée sur la fiche : le poisson n'avait pas encore de piste.
    tracks["suivi_type"] = fx.track(db, after, 11, range(100, 161, 2))
    fish["suivi_type"] = fx.fish(db, after, 100, taxon_id=taxa[0], length=140.0,
                                 track_id=tracks["suivi_type"])
    events["suivi_type"] = fx.event(db, tracks["suivi_type"], GRAZING, 100, 160)
    events["bouchee_pendant"] = fish_event("suivi_type", BITE, 130)
    # Trajet partiel : poisson perdu à l'image 80, durée bornée jusqu'à 110.
    tracks["partiel"] = fx.track(db, after, 12, range(40, 81, 2), box=(70, 40, 130, 90))
    fish["partiel"] = fx.fish(db, after, 40, taxon_id=taxa[1], length=101.0,
                              track_id=tracks["partiel"])
    events["partiel"] = fx.event(db, tracks["partiel"], GRAZING, 40, 110)
    # Durée bornée puis arrêtée sans trajet (suivi indisponible ou échoué).
    fish["sans_trajet"] = fx.fish(db, after, 120, taxon_id=taxa[2], length=64.0)
    events["sans_trajet"] = fish_event("sans_trajet", GRAZING, 120, 170)
    # Poisson annoté avant (durée sans trajet), puis suivi après le lot.
    fish["deux_epoques"] = fx.fish(db, after, 60, taxon_id=taxa[1], length=88.0)
    events["ancienne_duree"] = fish_event("deux_epoques", GRAZING, 10, 30)
    tracks["deux_epoques"] = fx.track(db, after, 13, range(60, 101, 2), box=(20, 70, 60, 110))
    db.get(SpatialAnnotation, fish["deux_epoques"]).track_id = tracks["deux_epoques"]
    events["nouveau_suivi"] = fx.event(db, tracks["deux_epoques"], GRAZING, 60, 100)
    db.flush()
    return sid, pairs, {"fish": fish, "tracks": tracks, "events": events}


class MixedCase(TempDbCase):
    VIDEOS = False

    def setUp(self):
        super().setUp()
        from src.annodb.storage_config import set_data_root

        set_data_root(self.tmp_path / "donnees")
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            self.project = fx.project(db)
            fx.event_types(db)
            self.taxa = fx.species(db, 3)
            self.sid, self.pairs, self.posed = mixed_session(
                db, self.project, self.taxa, self.tmp_path / "vidéos", videos=self.VIDEOS,
            )
        self.fish, self.tracks, self.events = (
            self.posed["fish"], self.posed["tracks"], self.posed["events"])
        self.media_ids = [pair[side] for pair in self.pairs for side in ("left", "right")]

    def _fixture_is_what_the_header_says(self):
        self.assertEqual(len(self.events), EVENT_TOTAL)
        self.assertEqual(len(self.fish), FISH_TOTAL)
        self.assertEqual(len(self.tracks), TRACK_TOTAL)


class MixedCountAndReportTest(MixedCase):
    def test_compte_unique_chaque_evenement_une_fois(self):
        self._fixture_is_what_the_header_says()
        with session_scope(self.db_path) as db:
            whole = fe.count_events(db, media_ids=self.media_ids, fps=fx.VIDEO_FPS)
            per_fish = {name: fe.count_events(db, annotation_ids=[ann])["total"]
                        for name, ann in self.fish.items()}
        ids = [event["id"] for event in whole["events"]]
        self.assertEqual(sorted(ids), sorted(self.events.values()), "rien de perdu, rien en double")
        self.assertEqual(whole["total"], EVENT_TOTAL)
        tally = {row["key"]: row for row in whole["tally"]}
        self.assertEqual({key: row["count"] for key, row in tally.items()}, BY_TYPE)
        self.assertEqual(tally[GRAZING]["frames"], GRAZING_FRAMES)
        # Chaque poisson porte ses événements, et la somme redonne le total :
        # aucune piste n'est partagée, donc aucun événement n'est vu deux fois.
        self.assertEqual(per_fish, {
            "duree_nue": 1, "trajet_nu": 0, "duree_suivie": 1, "instant_nu": 1, "drapeau": 1,
            "suivi_type": 2, "partiel": 1, "sans_trajet": 1, "deux_epoques": 2,
        })
        self.assertEqual(sum(per_fish.values()), EVENT_TOTAL)

    def test_bilan_de_session_memes_nombres(self):
        with session_scope(self.db_path) as db:
            report = session_summary(db, self.sid)
        self.assertEqual(report["fish_count"], FISH_TOTAL)
        self.assertEqual(report["track_count"], TRACK_TOTAL)
        self.assertEqual(report["event_count"], EVENT_TOTAL)
        self.assertEqual(report["dated_event_count"] + report["flag_event_count"], EVENT_TOTAL)
        self.assertEqual(report["dated_event_count"], 4, "les quatre durées écrites sur une piste")
        types = {row["key"]: row for row in report["event_types"]}
        self.assertEqual({key: row["count"] for key, row in types.items()}, BY_TYPE)
        self.assertEqual(types[GRAZING]["duration_s"], round(GRAZING_FRAMES / fx.VIDEO_FPS, 1))
        self.assertIsNone(types[BITE]["duration_s"])
        # Par prise : avant = 4 (durée nue, durée suivie, instant, drapeau), après = 6.
        self.assertEqual([take["event_count"] for take in report["takes"]], [4, 6])
        self.assertEqual([take["fish_count"] for take in report["takes"]], [5, 4])
        # Par poisson : la liste du Bilan redonne le total, sans doublon.
        by_fish = {row["ann_id"]: row["event_count"] for row in report["fish"]}
        self.assertEqual(len(by_fish), FISH_TOTAL)
        self.assertEqual(sum(by_fish.values()), EVENT_TOTAL)
        self.assertEqual(by_fish[self.fish["suivi_type"]], 2)
        self.assertEqual(by_fish[self.fish["deux_epoques"]], 2)
        self.assertEqual(by_fish[self.fish["trajet_nu"]], 0)
        # Par espèce : même somme.
        self.assertEqual(sum(row["event_count"] for row in report["species"]), EVENT_TOTAL)

    def test_csv_de_session_chaque_evenement_une_ligne(self):
        output = self.tmp_path / "tables"
        with session_scope(self.db_path) as db:
            capture = db.get(CaptureSession, self.sid)
            preview = sessions_mod.session_as_dict(db, capture)
            media = [
                {**pair[role], "pair_number": pair["position"] + 1,
                 "role": "gauche" if role == "left" else "droite"}
                for pair in preview["pairs"] for role in ("left", "right")
            ]
            result = export_session_tables(db, capture, preview, media, output)
        events = _rows(output / "evenements.csv")
        self.assertEqual(sorted(row["event_id"] for row in events), sorted(
            self.events[name] if name != "drapeau"
            else f"observation:{self.fish['drapeau']}:{BITE}" for name in self.events
        ))
        self.assertEqual(result["event_count"], EVENT_TOTAL)
        self.assertEqual(Counter(row["source_table"] for row in events), {
            "temporal_events": 4, "fish_events": 5, "spatial_behavior_flags": 1,
        })
        self.assertEqual(Counter(row["event_type"] for row in events), BY_TYPE)
        by_id = {row["event_id"]: row for row in events}
        # Durée sans trajet (avant comme après) : datée, avec son poisson, sans piste.
        for name in ("duree_nue", "sans_trajet"):
            row = by_id[self.events[name]]
            self.assertEqual((row["annotation_id"], row["track_id"]), (self.fish[name], ""))
            self.assertEqual(row["scope"], "interval")
        self.assertEqual(by_id[self.events["sans_trajet"]]["duration_frames"], "51")
        # Trajet partiel : la durée bornée est entière (71 images), pas rognée au trajet.
        partial = by_id[self.events["partiel"]]
        self.assertEqual((partial["frame_start"], partial["frame_end"], partial["duration_frames"]),
                         ("40", "110", "71"))
        # Bouchée posée pendant le suivi : restée sur la fiche, rattachée à la piste du poisson.
        bite = by_id[self.events["bouchee_pendant"]]
        self.assertEqual((bite["source_table"], bite["track_id"]),
                         ("fish_events", self.tracks["suivi_type"]))
        # Poissons et pistes : une ligne chacun ; le trajet sans type y est.
        self.assertEqual(len(_rows(output / "session.csv")), FISH_TOTAL)
        tracks = {row["track_id"]: row for row in _rows(output / "pistes.csv")}
        self.assertEqual(sorted(tracks), sorted(self.tracks.values()))
        self.assertEqual(tracks[self.tracks["trajet_nu"]]["linked_observation_count"], "1")


class MixedGrazingPlanTest(MixedCase):
    def _plan(self) -> eg.GrazingPlan:
        with session_scope(self.db_path) as db:
            return eg.plan_segments(db, self.media_ids)

    def test_chaque_evenement_est_un_exemple_ou_une_ligne_hors_jeu(self):
        plan = self._plan()
        positives = Counter(row["evenement_id"] for row in plan.positives)
        self.assertEqual(set(positives.values()), {1}, "un exemple par événement")
        lost = Counter(row["evenement_id"] for row in plan.outside
                       if row["raison"] not in eg.NOT_A_LOSS)
        self.assertEqual(set(lost.values()), {1})
        self.assertFalse(set(positives) & set(lost), "jamais dans le jeu ET hors jeu")
        self.assertEqual(sorted(set(positives) | set(lost)), sorted(self.events.values()))

        names = {event_id: name for name, event_id in self.events.items()}
        self.assertEqual(sorted(names[i] for i in positives), sorted(
            ["duree_suivie", "suivi_type", "bouchee_pendant", "partiel", "nouveau_suivi"]))
        reasons = {names[row["evenement_id"]]: row["raison"] for row in plan.outside
                   if row["raison"] not in eg.NOT_A_LOSS}
        self.assertEqual(reasons, {
            # § 3 : une durée sans trajet, d'avant ou d'après, reste « poisson sans piste ».
            "duree_nue": eg.REASON_NO_TRACK, "sans_trajet": eg.REASON_NO_TRACK,
            "instant_nu": eg.REASON_NO_TRACK, "drapeau": eg.REASON_NO_TRACK,
            # L'ancienne durée d'un poisson suivi depuis : sa piste ne la couvre pas.
            "ancienne_duree": eg.REASON_NOT_COVERING,
        })

    def test_trajet_partiel_exemple_rogne_et_dit(self):
        plan = self._plan()
        segment = next(row for row in plan.positives
                       if row["evenement_id"] == self.events["partiel"])
        self.assertEqual((segment["image_debut"], segment["image_fin"]), (40, 110))
        self.assertEqual((segment["extrait_debut"], segment["extrait_fin"]), (40, 80))
        partial = [row for row in plan.outside if row["raison"] == eg.REASON_PARTIAL]
        self.assertEqual([row["evenement_id"] for row in partial], [self.events["partiel"]])
        self.assertEqual((partial[0]["secondes_suivies"], partial[0]["secondes_totales"]), (4.1, 7.1))

    def test_bouchee_posee_pendant_le_suivi_rejoint_la_piste(self):
        plan = self._plan()
        bite = next(row for row in plan.positives
                    if row["evenement_id"] == self.events["bouchee_pendant"])
        self.assertEqual(bite["piste_db"], self.tracks["suivi_type"])
        self.assertEqual(bite["provenance"], "fish_events")
        self.assertEqual((bite["image_debut"], bite["image_fin"]), (130, 130))

    def test_trajet_sans_type_fournit_les_negatifs(self):
        plan = self._plan()
        self.assertTrue(plan.negatives, "le suivi nu reste un réservoir d'exemples négatifs")
        self.assertEqual({row["piste_db"] for row in plan.negatives}, {self.tracks["trajet_nu"]})
        for negative in plan.negatives:
            for positive in plan.positives:
                if positive["piste_db"] == negative["piste_db"]:
                    self.fail("la piste sans type ne porte aucun événement")


class MixedPackagesTest(MixedCase):
    """Par le vrai script d'export, sur de vraies petites vidéos."""

    VIDEOS = True

    def _run(self, fmt: str) -> Path:
        cmd = [sys.executable, str(SCRIPT), "--db", str(self.db_path),
               "--out", str(self.tmp_path / f"exports-{fmt}"), "--session", self.sid,
               "--format", fmt]
        process = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                 encoding="utf-8", errors="replace")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        return Path(_result(process.stdout)["output_path"])

    def test_paquet_csv(self):
        package = self._run("csv")
        events = _rows(next(package.rglob("evenements.csv")))
        self.assertEqual(len(events), EVENT_TOTAL)
        self.assertEqual(len({row["event_id"] for row in events}), EVENT_TOTAL)
        self.assertEqual(Counter(row["event_type"] for row in events), BY_TYPE)
        self.assertEqual(len(_rows(next(package.rglob("session.csv")))), FISH_TOTAL)
        self.assertEqual(len(_rows(next(package.rglob("pistes.csv")))), TRACK_TOTAL)

    def test_jeu_broutage_et_hors_jeu(self):
        package = self._run(eg.FORMAT_GRAZING)
        segments = [json.loads(line) for line in
                    (package / eg.SEGMENTS_JSONL).read_text(encoding="utf-8").splitlines() if line]
        positives = [row for row in segments if row["type"] == eg.KIND_POSITIVE]
        self.assertEqual(Counter(row["etiquette"] for row in positives), {GRAZING: 4, BITE: 1})
        outside = _rows(package / eg.OUTSIDE_CSV)
        self.assertEqual(Counter(row["raison"] for row in outside), {
            eg.REASON_NO_TRACK: 4, eg.REASON_NOT_COVERING: 1, eg.REASON_PARTIAL: 1,
        })
        lost = {row["evenement_id"] for row in outside if row["raison"] not in eg.NOT_A_LOSS}
        kept = {row["evenement_id"] for row in positives}
        self.assertFalse(kept & lost)
        self.assertEqual(sorted(kept | lost), sorted(self.events.values()))
        tracks = _rows(package / eg.TRACKS_CSV)
        self.assertEqual(len(tracks), TRACK_TOTAL)
        self.assertTrue(all(row["dans_le_jeu"] == "oui" for row in tracks))

    def test_coco_vid_chaque_evenement_une_fois(self):
        package = self._run("tracking")
        dataset = next(p.parent for p in (package / "tracking").rglob("manifest.json"))
        payload = json.loads((dataset / "coco_vid.json").read_text(encoding="utf-8"))
        ids = [event["id"] for event in payload["events"]]
        self.assertEqual(sorted(ids), sorted(self.events.values()))
        self.assertEqual(Counter(event["event_type"] for event in payload["events"]), BY_TYPE)
        self.assertEqual(Counter(event["form"] for event in payload["events"]),
                         {"date_sur_piste": 4, "drapeau_de_fiche": 6})
        # Les cinq pistes sortent, le trajet sans type compris.
        self.assertEqual(len({ann["instance_id"] for ann in payload["annotations"]}), TRACK_TOTAL)
        lines = (dataset / "track_events.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), EVENT_TOTAL)

    def test_detection_coco_et_yolo_chaque_poisson_une_fois(self):
        package = self._run("coco")
        dataset = next(p.parent for p in (package / "coco").rglob("manifest.json"))
        coco = json.loads((dataset / "instances_species.json").read_text(encoding="utf-8"))
        self.assertEqual(len(coco["annotations"]), FISH_TOTAL)
        meta = json.loads((dataset / "annotations_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(row["annotation_id"] for row in meta["annotations"]),
                         sorted(self.fish.values()))
        labels = [line for path in (dataset / "yolo").rglob("*.txt")
                  for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(labels), FISH_TOTAL)


class DeletedFishTest(MixedCase):
    """Décision 3 du pilote (lot U, S6), tenue par `fish_annotate.delete_observation` :
    un poisson supprimé emporte ce qui n'existe que par lui, sa piste et les
    durées de cette piste comprises. Le Bilan et les exports n'en gardent
    rien (avant le lot, la piste et ses durées restaient en base, comptées
    par la tuile et « Par prise », absentes de la liste des poissons).
    """

    def _delete(self, name: str) -> None:
        """La suppression de production ; seule la galerie n'est pas rechargée."""
        import fish_annotate as fa

        with patch("fishial_gallery.rebuild_centroids"):
            fa.delete_observation(self.fish[name])

    def test_poisson_suivi_supprime_sa_piste_et_ses_durees_partent(self):
        self._delete("suivi_type")
        with session_scope(self.db_path) as db:
            self.assertIsNone(db.get(Track, self.tracks["suivi_type"]), "la piste part avec le poisson")
            self.assertIsNone(db.get(TemporalEvent, self.events["suivi_type"]),
                              "la durée de la piste part avec lui")
            self.assertEqual(db.query(TrackSample).filter_by(
                track_id=self.tracks["suivi_type"]).count(), 0)
            report = session_summary(db, self.sid)
            whole = fe.count_events(db, media_ids=self.media_ids)
        # Sa bouchée et sa durée sont parties : deux événements de moins.
        self.assertEqual(report["fish_count"], FISH_TOTAL - 1)
        self.assertEqual(report["event_count"], EVENT_TOTAL - 2)
        self.assertNotIn(self.events["suivi_type"], [event["id"] for event in whole["events"]])
        self.assertFalse([e for e in whole["events"] if not e["annotation_ids"]],
                         "aucun événement compté sans poisson")
        # Le Bilan ne se contredit plus : tuile, « Par prise », liste des
        # poissons et tableau des espèces disent le même nombre.
        self.assertEqual(report["track_count"], TRACK_TOTAL - 1)
        self.assertEqual(report["takes"][1]["event_count"], 4)
        self.assertEqual(sum(row["event_count"] for row in report["fish"]), EVENT_TOTAL - 2)
        self.assertEqual(sum(row["event_count"] for row in report["species"]), EVENT_TOTAL - 2)
        types = {row["key"]: row["count"] for row in report["event_types"]}
        self.assertEqual(types, {GRAZING: 6, BITE: 2})

    def test_poisson_suivi_supprime_sort_du_jeu_broutage(self):
        self._delete("suivi_type")
        with session_scope(self.db_path) as db:
            plan = eg.plan_segments(db, self.media_ids)
        self.assertFalse([row for row in plan.positives
                          if row["evenement_id"] == self.events["suivi_type"]],
                         "plus d'exemple positif d'un poisson qui n'existe plus")
        self.assertFalse([row for row in plan.positives if not row["poisson_id"]])
        self.assertNotIn(self.tracks["suivi_type"], plan.tracks)

    def test_piste_partagee_reste_entiere_quand_un_de_ses_poissons_part(self):
        # Un trajet que porte encore un autre poisson n'est pas emporté.
        with session_scope(self.db_path) as db:
            twin = fx.fish(db, self.pairs[1]["left"], 150, taxon_id=self.taxa[0], length=141.0,
                           track_id=self.tracks["suivi_type"])
        self._delete("suivi_type")
        with session_scope(self.db_path) as db:
            self.assertIsNotNone(db.get(Track, self.tracks["suivi_type"]))
            self.assertIsNotNone(db.get(TemporalEvent, self.events["suivi_type"]))
            self.assertIsNotNone(db.get(SpatialAnnotation, twin))

    def test_poisson_sans_piste_supprime_ne_laisse_rien(self):
        self._delete("sans_trajet")
        with session_scope(self.db_path) as db:
            report = session_summary(db, self.sid)
            plan = eg.plan_segments(db, self.media_ids)
        self.assertEqual(report["event_count"], EVENT_TOTAL - 1)
        self.assertEqual(sum(row["event_count"] for row in report["fish"]), EVENT_TOTAL - 1)
        self.assertNotIn(self.events["sans_trajet"],
                         [row["evenement_id"] for row in plan.outside])


if __name__ == "__main__":
    import unittest

    unittest.main()
