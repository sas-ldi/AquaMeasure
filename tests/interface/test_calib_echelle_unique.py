"""Page Calibration : une seule échelle, un seul mot (recette finale du 29/11/2026).

Capture `01d-calibration` : « Qualité globale : Excellente » pour 0,564 px,
quand la légende de la même page classe « bonne » une erreur entre 0,5 et
1 px et que la pastille de la ligne disait « Bon ». La qualité globale avait
sa propre échelle (moins de 1 px = excellente). Désormais la globale, les
pastilles et la légende lisent les mêmes paliers et disent le même mot.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from src.controllers import calibration_controller as cc  # noqa: E402

RECETTE_PX = 0.564


class EchelleUniqueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _controller(self):
        from src.controllers.settings_controller import SettingsController

        return cc.CalibrationController(SettingsController())

    def _overall(self, c, stereo, left=-1.0, right=-1.0):
        c._rmse_stereo, c._rmse_left, c._rmse_right = stereo, left, right
        c._update_overall_quality()
        return c.overallQualityLabel

    def test_0_564_px_est_bonne_partout(self):
        c = self._controller()
        self.assertEqual(self._overall(c, RECETTE_PX), "Bonne")
        self.assertEqual(c.rmseQualityLabel(RECETTE_PX), "Bonne")

    def test_la_globale_dit_le_mot_de_la_ligne_la_plus_faible(self):
        c = self._controller()
        for value in (0.2, 0.49, 0.5, 0.564, 0.99, 1.0, 1.5, 1.99, 2.0, 4.0, 12.0):
            with self.subTest(px=value):
                self.assertEqual(self._overall(c, value), c.rmseQualityLabel(value))
                self.assertEqual(c.overallQualityColor, c.rmseQualityColor(value))
        # La plus forte erreur des trois l'emporte.
        self.assertEqual(self._overall(c, 0.3, left=1.4, right=0.4), c.rmseQualityLabel(1.4))

    def test_la_legende_est_retiree_les_paliers_restent(self):
        # Lot R : plus de légende « Qualité de l'erreur… » ; chaque ligne dit
        # déjà son mot, sur les mêmes paliers.
        c = self._controller()
        self.assertFalse(hasattr(c, "rmseQualityScaleText"))
        words = [c.rmseQualityLabel(limit - 0.01) for limit in reversed(cc.RMSE_TIER_LIMITS_PX)]
        self.assertEqual(words + [c.rmseQualityLabel(cc.RMSE_TIER_LIMITS_PX[0])],
                         ["Excellente", "Bonne", "Moyenne", "Faible"])

    def test_sans_mesure_rien_n_est_dit(self):
        c = self._controller()
        self.assertEqual(self._overall(c, -1.0), "")
        self.assertEqual(c.overallQualityTier, 0)


if __name__ == "__main__":
    unittest.main()
