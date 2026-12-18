"""Cadre tracé à droite, poisson non retrouvé à gauche (recette du 29/11/2026).

Fait : le cadre gauche « estimé » reprenait les coordonnées du cadre droit
(1592, 1046, 1729, 1117), donc à côté du poisson sur la vue gauche.

Règle : sans correspondance trouvée sur la ligne épipolaire rectifiée, le
cadre gauche prend le décalage médian des poissons de cette image, sinon des
poissons déjà mesurés de la prise ; il reste dit « estimé », avec sa source,
et se corrige au crayon. Sans aucun repère, la fiche le dit autrement.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for candidate in (APP_ROOT, Path(__file__).resolve().parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import test_mesure_alertes_2026_11 as alertes  # noqa: E402


class CadreGaucheEstimeTest(unittest.TestCase):
    setUpClass = classmethod(alertes.CalibratedCase.setUpClass.__func__)
    setUp_calibration = alertes.CalibratedCase.setUp

    def setUp(self):
        self.setUp_calibration()
        from src.controllers.app_controller import AppController

        self.ctrl = AppController()
        self.fish = self.ctrl.fish()
        self.measure = self.ctrl.measure()
        rng = np.random.default_rng(7)
        # Vue gauche sans texture : rien ne s'y retrouve (K8).
        self.left_img = np.full((300, 400, 3), 90, np.uint8)
        self.right_img = rng.integers(0, 255, (300, 400, 3), dtype=np.uint8)

    def _rectified(self):
        return self.left_img, self.right_img, ("synth", 0, 1, "a", "b")

    def _measured_fish(self, shift: float, length_mm: float = 150.0):
        """Un poisson mesuré sur la prise : A et B, décalés de `shift` px."""
        self.measure.applySparseBBoxMeasure(
            200.0 + shift, 100.0, 260.0 + shift, 104.0,
            200.0, 100.0, 260.0, 104.0, length_mm)

    def _draw_right(self, box=(100.0, 80.0, 180.0, 140.0), created=True) -> dict:
        before = self.fish.lastBoxCount
        with patch.object(self.fish, "_rectified_now", side_effect=self._rectified):
            self.assertEqual(self.fish.addManualBoxFromRight(*box), created)
        if not created:
            self.assertEqual(self.fish.lastBoxCount, before, "aucun cadre posé")
            return {}
        return self.fish.lastBoxAtIndex(before)

    def test_decalage_median_des_poissons_mesures_de_la_prise(self):
        for shift in (38.0, 40.0, 90.0):
            self._measured_fish(shift)
        created = self._draw_right()
        self.assertTrue(created["leftEstimated"])
        self.assertEqual(created["leftEstimateSource"], "prise")
        self.assertAlmostEqual(created["x1"], 140.0, delta=0.5, msg="100 + médiane 40")
        self.assertAlmostEqual(created["x2"], 220.0, delta=0.5)
        self.assertAlmostEqual(created["y1"], 80.0, delta=0.5, msg="même ligne (vues rectifiées)")
        self.assertIn("estimé", self.fish.statusText)

    def test_cadre_sans_texture_ne_donne_aucun_decalage(self):
        """Un poisson tracé à gauche sur une zone unie ne fausse pas l'estimation.

        OpenCV dit un motif uni « ressemblant à 100 % » partout : le
        décalage de toute la bande (530 px au banc) passait pour un repère
        de l'image et le cadre du poisson suivant partait à 1430 px.
        """
        from src.controllers.fish_controller import _strip_disparity

        self.assertIsNone(_strip_disparity(
            self.left_img, self.right_img,
            {"x1": 200.0, "y1": 80.0, "x2": 280.0, "y2": 140.0}, to_right=True))
        self._measured_fish(40.0)
        with patch.object(self.fish, "_rectified_now", side_effect=self._rectified):
            self.fish.addManualBox(200.0, 80.0, 280.0, 140.0)   # projeté à droite
        created = self._draw_right()
        self.assertEqual(created["leftEstimateSource"], "prise")
        self.assertAlmostEqual(created["x1"], 140.0, delta=0.5, msg="droite 100 + écart 40")

    def test_sans_repere_aucun_cadre_le_message_seul(self):
        """Ni à la même place qu'à droite, ni au coin : rien, et on le dit."""
        said = []
        self.measure.videoNotice.connect(lambda kind, text: said.append(text))
        self._draw_right(created=False)
        self.assertTrue(said and "tracez son cadre sur la vue de gauche" in said[-1], said)

    def test_cadre_qui_sortirait_de_la_vue_gauche_n_est_pas_ecrase_au_bord(self):
        """Image de 400 px : 300 + 120 sort de la vue, le bord ne le désigne pas."""
        self._measured_fish(120.0)
        said = []
        self.measure.videoNotice.connect(lambda kind, text: said.append(text))
        self._draw_right((300.0, 80.0, 380.0, 140.0), created=False)
        self.assertTrue(said and "sortirait de la vue de gauche" in said[-1], said)

    def test_autre_prise_oublie_les_decalages(self):
        self._measured_fish(40.0)
        self.fish._on_videos_changed()
        self._draw_right(created=False)


if __name__ == "__main__":
    unittest.main()
