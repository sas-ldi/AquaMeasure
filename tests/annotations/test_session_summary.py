"""Bilan d'une session (lot I) : une seule source pour tous les chiffres.

Session vide, une prise, plusieurs prises, types d'événements personnalisés,
histogramme ; et les mêmes compteurs que la fiche du poisson et que la liste
des sessions.
"""

from __future__ import annotations

import sys
import unittest

from annotations import session_fixture as fx
from annotations.helpers import TempDbCase

from src.annodb import session_summary as ss
from src.annodb import sessions as sessions_mod
from src.annodb.connection import init_db, session_scope


class SessionSummaryTest(TempDbCase):
    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            self.project = fx.project(db)
            fx.event_types(db)
            self.taxa = fx.species(db, 4)

    def _summary(self, session_id: str) -> dict:
        with session_scope(self.db_path) as db:
            return ss.session_summary(db, session_id)

    def test_session_vide(self):
        with session_scope(self.db_path) as db:
            sid = sessions_mod.create_session(
                db, name="Vide", site="Récif", session_date="2026-11-20",
            ).id
        summary = self._summary(sid)
        for key in ("fish_count", "species_count", "measured_count", "event_count",
                    "take_count", "measured_take_count", "track_count"):
            self.assertEqual(summary[key], 0, key)
        self.assertIsNone(summary["median_length_mm"])
        self.assertEqual(summary["species"], [])
        self.assertEqual(summary["histogram"]["bins"], [])
        self.assertEqual(summary["fish"], [])
        self.assertEqual(self._summary("inconnue")["fish_count"], 0)

    def test_une_prise(self):
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path, name="Une prise", takes=1, videos=False,
            )
            left = pairs[0]["left"]
            a = fx.fish(db, left, 12, taxon_id=self.taxa[0], length=120.0)
            fx.fish(db, left, 30, taxon_id=self.taxa[0], length=180.0)
            fx.fish(db, left, 31, taxon_id=self.taxa[1], length=None)
            fx.fish(db, left, 40, taxon_id=None, length=95.0, identified=False)
            fx.flag(db, a, "bite")
        summary = self._summary(sid)
        self.assertEqual(summary["fish_count"], 4)
        self.assertEqual(summary["species_count"], 2)
        self.assertEqual(summary["measured_count"], 3)
        self.assertEqual(summary["median_length_mm"], 120.0)
        self.assertEqual(summary["event_count"], 1)
        self.assertEqual((summary["take_count"], summary["measured_take_count"]), (1, 1))
        first = summary["species"][0]
        self.assertEqual((first["taxon_id"], first["count"]), (self.taxa[0], 2))
        self.assertEqual((first["min_length_mm"], first["max_length_mm"]), (120.0, 180.0))
        self.assertEqual(first["mean_length_mm"], 150.0)
        self.assertEqual(first["event_count"], 1)
        self.assertEqual(summary["species"][-1]["label"], ss.UNIDENTIFIED_LABEL)
        fish_a = next(row for row in summary["fish"] if row["ann_id"] == a)
        self.assertEqual(fish_a["take_label"], "Prise 1")
        self.assertEqual(fish_a["frame_abs"], 12)
        self.assertEqual(fish_a["time_text"], "00:01")
        self.assertEqual(fish_a["events_text"], "Bouchée")
        self.assertEqual(fish_a["pair_id"], pairs[0]["pair_id"])

    def test_plusieurs_prises_et_types_personnalises(self):
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path, name="Trois prises", takes=3, videos=False,
            )
            t1 = fx.track(db, pairs[0]["left"], 1, range(0, 20))
            f1 = fx.fish(db, pairs[0]["left"], 5, taxon_id=self.taxa[0], length=200.0, track_id=t1)
            # Deux fiches sur la même piste : ses événements comptent une fois.
            fx.fish(db, pairs[0]["left"], 15, taxon_id=self.taxa[0], length=210.0, track_id=t1)
            fx.event(db, t1, "bite", 6)
            fx.event(db, t1, "bite", 8)
            fx.event(db, t1, "fuite", 10, 19)          # personnalisé, 10 images = 1 s
            f2 = fx.fish(db, pairs[1]["left"], 3, taxon_id=self.taxa[1], length=90.0)
            fx.flag(db, f2, "nettoyage")               # personnalisé, sans piste
            fx.flag(db, f2, "bite")
            # Prise 3 : rien.
        summary = self._summary(sid)
        self.assertEqual(summary["event_count"], 5)
        self.assertEqual((summary["dated_event_count"], summary["flag_event_count"]), (3, 2))
        by_key = {row["key"]: row for row in summary["event_types"]}
        self.assertEqual(by_key["bite"]["count"], 3)
        self.assertFalse(by_key["bite"]["custom"])
        self.assertTrue(by_key["fuite"]["custom"])
        self.assertTrue(by_key["nettoyage"]["custom"])
        self.assertEqual(by_key["fuite"]["duration_s"], 1.0)
        self.assertIsNone(by_key["bite"]["duration_s"])
        takes = summary["takes"]
        self.assertEqual([t["fish_count"] for t in takes], [2, 1, 0])
        self.assertEqual([t["event_count"] for t in takes], [3, 2, 0])
        self.assertEqual([t["measured"] for t in takes], [True, True, False])
        self.assertEqual(summary["measured_take_count"], 2)
        species = {row["taxon_id"]: row for row in summary["species"]}
        self.assertEqual(species[self.taxa[0]]["event_count"], 3, "piste comptée une fois")
        self.assertEqual(species[self.taxa[1]]["event_count"], 2)
        fish = {row["ann_id"]: row for row in summary["fish"]}
        self.assertEqual(fish[f1]["event_count"], 3)
        self.assertIn("Bouchée × 2", fish[f1]["events_text"])
        self.assertEqual(fish[f2]["take_label"], "Prise 2")

    def test_memes_compteurs_que_la_fiche_et_la_liste(self):
        repo = ss.__file__
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path, name="Fiche", takes=2, videos=False,
            )
            t1 = fx.track(db, pairs[0]["left"], 4, range(0, 10))
            f1 = fx.fish(db, pairs[0]["left"], 2, taxon_id=self.taxa[2], length=150.0, track_id=t1)
            fx.event(db, t1, "grazing", 1, 8)
            fx.event(db, t1, "bite", 3)
            fx.flag(db, f1, "nettoyage")
            row = sessions_mod.session_as_dict(db, db.get(sessions_mod.CaptureSession, sid))
        summary = self._summary(sid)
        # La liste des sessions lit la même source.
        self.assertEqual(row["event_count"], summary["event_count"])
        self.assertEqual(row["observation_count"], summary["fish_count"])
        self.assertEqual(row["measurement_count"], summary["measured_count"])
        self.assertEqual(
            [(r["taxon_id"], r["count"]) for r in row["species_summary"]],
            [(r["taxon_id"], r["count"]) for r in summary["species"] if r["validated"]],
        )
        # La fiche du poisson (registre) : piste + drapeaux.
        from pathlib import Path

        root = Path(repo).resolve().parents[3]
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        import fish_annotate

        with session_scope(self.db_path) as db:
            from src.annodb.models import Project

            project_name = db.get(Project, self.project).name
        fiche = fish_annotate.list_observations(capture_session_id=sid, project=project_name)
        self.assertEqual(len(fiche), 1)
        fiche_counts = {}
        for obs in fiche:
            n = sum(int(e["count"]) for e in obs["track_events"]) + len(obs["behaviors"])
            fiche_counts[obs["ann_id"]] = n
        bilan_counts = {r["ann_id"]: r["event_count"] for r in summary["fish"]}
        for ann_id, count in fiche_counts.items():
            self.assertEqual(bilan_counts[ann_id], count)

    def test_bouchee_sans_suivi_meme_nombre_partout(self):
        """Relecture du 29/11 : fiche 1, registre 1, bilan 0, liste 0.

        Le bilan et la liste des sessions passent maintenant par la fonction
        unique `fish_events.count_events` : une bouchée posée sur un poisson
        sans piste compte partout, et une durée garde sa longueur.
        """
        from src.annodb import fish_events

        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path, name="Sans suivi", takes=2, videos=False,
            )
            nu = fx.fish(db, pairs[1]["left"], 20, taxon_id=self.taxa[0], length=110.0)
            fish_events.add_fish_event(db, annotation_id=nu, event_type="bite",
                                       frame_start=22, author="test")
            fish_events.add_fish_event(db, annotation_id=nu, event_type="fuite",
                                       frame_start=30, frame_end=39, author="test")
            ancien = fx.fish(db, pairs[0]["left"], 5, taxon_id=self.taxa[1], length=90.0)
            fx.flag(db, ancien, "bite")
            media = sessions_mod.session_media_ids(db, sid)
            unique = fish_events.count_events(db, media_ids=media)["total"]
            fiche = fish_events.count_events(db, annotation_ids=[nu])["total"]
            row = sessions_mod.session_as_dict(db, db.get(sessions_mod.CaptureSession, sid))
        summary = self._summary(sid)
        self.assertEqual(fiche, 2)
        self.assertEqual(unique, 3)
        self.assertEqual(summary["event_count"], unique, "bilan = fonction unique")
        self.assertEqual(row["event_count"], unique, "liste des sessions = fonction unique")
        fish = {r["ann_id"]: r for r in summary["fish"]}
        self.assertEqual(fish[nu]["event_count"], fiche, "ligne du bilan = fiche")
        self.assertEqual(fish[ancien]["event_count"], 1)
        self.assertEqual([t["event_count"] for t in summary["takes"]], [1, 2])
        by_key = {r["key"]: r for r in summary["event_types"]}
        self.assertEqual(by_key["bite"]["count"], 2)
        self.assertEqual(by_key["fuite"]["duration_s"], 1.0, "10 images à 10 i/s")
        species = {r["taxon_id"]: r for r in summary["species"]}
        self.assertEqual(species[self.taxa[0]]["event_count"], 2)
        self.assertEqual((summary["dated_event_count"], summary["flag_event_count"]), (0, 3))

    def test_histogramme(self):
        hist = ss.length_histogram([120, 130, 180, 260, 410])
        self.assertEqual(hist["bin_mm"], 50)
        self.assertEqual(hist["bins"][0]["start"], 100)
        self.assertEqual(hist["bins"][-1]["end"], 450)
        self.assertEqual(sum(b["count"] for b in hist["bins"]), 5)
        self.assertEqual(len(hist["bins"]), 7, "classes vides gardées : pas de trou")
        # Petits poissons resserrés : la classe s'adapte.
        narrow = ss.length_histogram([31, 35, 42, 47, 55, 58, 63])
        self.assertLess(narrow["bin_mm"], 50)
        self.assertGreaterEqual(len(narrow["bins"]), ss.MIN_BINS - 1)
        self.assertEqual(sum(b["count"] for b in narrow["bins"]), 7)
        self.assertEqual(ss.length_histogram([])["bins"], [])

    def test_couleur_d_espece_stable(self):
        self.assertEqual(ss.species_color("abc"), ss.species_color("abc"))
        self.assertEqual(ss.species_color(""), ss.UNIDENTIFIED_COLOR)


if __name__ == "__main__":
    unittest.main()
