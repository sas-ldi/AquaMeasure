"""Remettre un poisson « à identifier » (29/11/2026), de l'enregistrement au bilan.

Règle : « non identifié » = à identifier plus tard (espèce vide) ;
« non identifiable » (NA) = choix explicite de l'observateur. Sur un poisson
déjà enregistré, vider les champs ne défait rien en douce (refus qui dit
quoi faire) ; le geste « Remettre à identifier » défait l'identification,
NA compris, et garde la longueur et les événements. Vrai `AppController`,
données isolées (voir `test_lot_fc_videos`).
"""

from __future__ import annotations

import unittest

from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402
from src.controllers import data_controller as data_module  # noqa: E402


def _add_fish(path: str, frame: int, length: float) -> str:
    import fish_annotate as fa

    out = fa.add_observation(
        path, frame, {"x1": 10.0, "y1": 8.0, "x2": 40.0, "y2": 30.0},
        source="manual", frame_ref="absolute", measurement_mm=length,
    )
    return out["ann_id"]


class RemettreAIdentifierTest(FingerprintBase):
    def setUp(self):
        super().setUp()
        import fish_annotate as fa

        fa.create_annotator("Observatrice Test")
        self.sid, _takes = self._two_takes()
        self.ann = _add_fish(self.videos["L1"], 5, 120.0)
        fa.add_fish_instant(self.ann, "bite", 5)
        self.data = self.ctrl.data()
        self.data._db_ok = True
        self._open()

    # ── outils ───────────────────────────────────────────────────────────
    def _open(self):
        self.data.refreshRegistry()
        idx = self.data._registry_index_by_ann_id(self.ann)
        self.assertGreaterEqual(idx, 0, "poisson absent du registre")
        self.data.loadRegistryRow(idx)
        self._pump()

    def _row(self) -> dict:
        self.data.refreshRegistry()
        idx = self.data._registry_index_by_ann_id(self.ann)
        return self.data._registry.row_at(idx)

    def _report(self) -> dict:
        self._select(self.sid)
        self.sessions.refreshReport()
        self.assertTrue(self.sessions.waitReport(20))
        return self.sessions.report

    def _fish_in_report(self, report: dict) -> dict:
        return next(f for f in report["fish"] if f["ann_id"] == self.ann)

    # ── parcours ─────────────────────────────────────────────────────────
    def test_identifie_puis_remis_a_identifier_garde_mesure_et_evenements(self):
        from src.annodb.identification import STATE_IDENTIFIED, STATE_TO_IDENTIFY
        from src.annodb.session_summary import UNIDENTIFIED_LABEL

        self.assertFalse(self.data.selectedIdentificationDecided, "rien à défaire avant")
        self.data.saveFish("Scaridae", "Scarus", "Scarus ghobban")
        self._pump()
        row = self._row()
        self.assertEqual(row["identification_status"], "identified")
        self.assertEqual(row["species"], "Scarus ghobban")
        report = self._report()
        self.assertEqual(report["species_count"], 1)
        self.assertEqual(self._fish_in_report(report)["scientific_name"], "Scarus ghobban")
        self._open()
        self.assertTrue(self.data.selectedIdentificationDecided)

        # Vider les champs n'efface rien : le refus dit les deux issues.
        self.assertFalse(self.data._save_selected_row("", "", ""))
        self.assertIn("NA si non identifiable", self.data.statusText)
        self.assertIn("Remettre à identifier", self.data.statusText)
        self.assertEqual(self._row()["identification_status"], "identified")

        # Le geste explicite.
        self._open()
        self.assertTrue(self.data.resetSelectedIdentification(), self.data.statusText)
        self._pump()
        self.assertIn("remis à identifier", self.data.statusText)
        self.assertFalse(self.data.selectedIdentificationDecided)
        self.assertEqual(self.data.editSpecies, "")
        self.assertEqual(self.data.editGenus, "")
        self.assertEqual(self.data.editFamily, "")

        # Registre : à identifier, rien d'autre n'a bougé.
        row = self._row()
        self.assertEqual(row["identification_status"], "unreviewed")
        self.assertEqual(row.get("species") or "", "")
        self.assertFalse(row["species_is_na"])
        self.assertEqual(row["reviewed_by"], "")
        self.assertAlmostEqual(row["measurement_mm"], 120.0)
        self.assertEqual([(e["key"], e["count"]) for e in row["event_tally"]], [("bite", 1)])
        self.assertEqual(self.data._registry.data(
            self.data._registry.index(self.data._registry_index_by_ann_id(self.ann)),
            self.data._registry.SpeciesRole), "-")

        # Bilan : plus d'espèce, le poisson reste mesuré avec son événement.
        report = self._report()
        self.assertEqual(report["species_count"], 0)
        # Groupes du bilan lus par leur état, jamais par leur position : le
        # poisson remis compte dans « Non identifié ».
        groups = {g["state"]: g for g in report["identification"]}
        self.assertEqual(groups[STATE_TO_IDENTIFY]["label"], UNIDENTIFIED_LABEL)
        self.assertEqual(groups[STATE_TO_IDENTIFY]["count"], 1)
        self.assertEqual(groups[STATE_IDENTIFIED]["count"], 0)
        fish = self._fish_in_report(report)
        self.assertEqual(fish["identification_state"], STATE_TO_IDENTIFY)
        # Son nom dans le bilan reste « Non identifié », même avec une
        # bouchée (le nom du comportement ne remplace jamais l'espèce).
        self.assertEqual(fish["species_label"], UNIDENTIFIED_LABEL)
        self.assertTrue(fish["measured"])
        self.assertEqual(fish["length_mm"], 120.0)
        self.assertEqual(report["event_count"], 1)

        # Déjà à identifier : le geste ne fait rien et le dit.
        self.assertFalse(self.data.resetSelectedIdentification())
        self.assertIn("déjà à identifier", self.data.statusText)

    def test_na_explicite_se_remet_aussi_a_identifier(self):
        from PySide6.QtTest import QSignalSpy

        saved = QSignalSpy(self.data.fishSaved)
        self.data.saveFish("NA", "NA", "NA")
        # La phrase de réussite dit « non identifiable », pas « non identifié ».
        self.assertEqual(saved.count(), 1, self.data.statusText)
        self.assertIn(data_module.UNIDENTIFIABLE_TEXT, saved.at(0)[1])
        self._pump()
        row = self._row()
        self.assertEqual(row["identification_status"], "unidentifiable")
        self._open()
        self.assertTrue(self.data.selectedIdentificationDecided)
        self.assertTrue(self.data.resetSelectedIdentification(), self.data.statusText)
        row = self._row()
        self.assertEqual(row["identification_status"], "unreviewed")
        self.assertFalse(row["family_is_na"])
        self.assertFalse(row["genus_is_na"])
        self.assertFalse(row["species_is_na"])
        self.assertAlmostEqual(row["measurement_mm"], 120.0)

    def test_non_identifie_tape_reste_a_identifier_et_jamais_na(self):
        """« non identifié » tapé dans un rang n'est pas NA : le rang reste vide."""
        self.assertEqual(data_module._normalize_rank_text("non identifié"), "")
        self.assertEqual(data_module._normalize_rank_text("À identifier"), "")
        self.assertEqual(data_module._normalize_rank_text("non identifiable"), data_module.NA_LABEL)
        self.assertEqual(data_module._normalize_rank_text("na"), data_module.NA_LABEL)
        self.assertFalse(data_module._is_na("non identifié"))


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    suite = unittest.TestSuite()
    names = [n for n in loader.getTestCaseNames(RemettreAIdentifierTest)
             if n in RemettreAIdentifierTest.__dict__]
    suite.addTests(RemettreAIdentifierTest(n) for n in names)
    return suite


if __name__ == "__main__":
    unittest.main()
