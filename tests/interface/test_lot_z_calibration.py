"""Lot Z (17/12/2026) : deux retouches de la page Calibration.

- La ligne d'attente dit, pendant la lecture des vidéos, combien de fois la
  mire est vue par caméra et par paire, le temps passé, et le temps de lecture
  restant quand le rythme mesuré le permet.
- L'écart d'écartement est un avertissement orange du résultat : il ne fait
  pas baisser la qualité. La valeur réglée dans le champ est retenue pour les
  prochaines calibrations.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for candidate in (REPO_ROOT, APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.controllers import calibration_controller as cc  # noqa: E402
from src.controllers import session_context  # noqa: E402
from src.controllers.settings_controller import SettingsController  # noqa: E402
from src.util import paths, session_rules  # noqa: E402
from src.util.wording import duration_text  # noqa: E402

from interface.test_lot_t3_calibration import SCAN_PHASE, _App, _write_calibration  # noqa: E402

NBSP = "\u00a0"


class DurationTextTest(unittest.TestCase):
    def test_secondes_minutes_heures(self):
        self.assertEqual(duration_text(0), "0 s")
        self.assertEqual(duration_text(45.4), "45 s")
        self.assertEqual(duration_text(130), "2 min 10 s")
        self.assertEqual(duration_text(125), "2 min 05 s")
        self.assertEqual(duration_text(3900), "1 h 05 min")
        self.assertEqual(duration_text(-3), "0 s")


class LotZTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cam = Path(cls.tmp.name) / "camera_parameters"
        cls.cam.mkdir(parents=True)
        cls._orig = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: cls.cam)

    @classmethod
    def tearDownClass(cls):
        paths.camera_params_dir = cls._orig
        cls.tmp.cleanup()

    def setUp(self):
        for f in self.cam.iterdir():
            f.unlink()
        self.settings = SettingsController()
        self.parent = _App()
        self.calib = cc.CalibrationController(self.settings, self.parent)
        self.started = []
        self.calib._service.run_calibration = self.started.append
        self.calib._service.is_running = lambda: False
        self.calib._file_logger.start_session = lambda header: self.cam / "calib.log"
        self.now = 1000.0
        self.calib._clock = lambda: self.now

    def _run(self):
        self.calib._left, self.calib._right = "g.mp4", "d.mp4"
        self.calib._videos_from_sync = True
        self.calib.bothVideosSelectedChanged.emit()
        self.calib.syncImportChanged.emit()
        self.calib.runCalibration()
        self.assertEqual(len(self.started), 1)

    # ── Ligne d'attente ──────────────────────────────────────────────────
    def test_mire_vue_par_camera_par_paire_et_temps_passe(self):
        self._run()
        self.calib._on_phase(SCAN_PHASE)
        self.now += 2
        self.calib._on_scan_position(8000, 9629)
        self.assertEqual(self.calib.progressText, "Recherche de la mire dans les vidéos · 2 s")
        self.now += 128
        seen = []
        self.calib.progressLineChanged.connect(lambda: seen.append(self.calib.progressText))
        self.calib._on_scan_counts(1320, 1298, 1287)
        self.assertTrue(seen, "la ligne suit les compteurs")
        text = self.calib.progressText
        self.assertTrue(text.startswith(
            f"Mire vue : gauche 1{NBSP}320 · droite 1{NBSP}298 · 1{NBSP}287 paires · 2 min 10 s"), text)
        self.assertNotIn("\u2014", text)

    def test_une_seule_paire_au_singulier(self):
        self._run()
        self.calib._on_phase(SCAN_PHASE)
        self.calib._on_scan_position(10, 100)
        self.calib._on_scan_counts(3, 1, 1)
        self.assertIn("gauche 3 · droite 1 · 1 paire ·", self.calib.progressText)

    def test_temps_restant_seulement_quand_le_rythme_est_mesure(self):
        self._run()
        self.calib._on_phase(SCAN_PHASE)
        self.calib._on_scan_position(0, 1000)
        self.calib._on_scan_counts(5, 5, 5)
        # Trop tôt : pas assez de temps.
        self.now += cc.ETA_MIN_SECONDS - 1
        self.calib._on_scan_position(500, 1000)
        self.assertNotIn("reste", self.calib.progressText)
        # Assez de temps mais trop peu d'images lues.
        self.now += 10
        self.calib._on_scan_position(int(cc.ETA_MIN_SHARE * 1000) - 1, 1000)
        self.assertNotIn("reste", self.calib.progressText)
        # 250 images en 20 s (depuis la première lue) : 750 restantes = 60 s.
        self.now = 1020.0
        self.calib._on_scan_position(250, 1000)
        self.assertTrue(self.calib.progressText.endswith("· 20 s · reste environ 1 min 00 s"),
                        self.calib.progressText)

    def test_hors_lecture_la_phase_et_le_temps_passe(self):
        self._run()
        self.calib._on_phase(SCAN_PHASE)
        self.calib._on_scan_position(10, 100)
        self.calib._on_scan_counts(3, 3, 3)
        self.calib._on_phase("Étape 3 - calibration intrinsèque gauche")
        self.now += 75
        seen = []
        self.calib.progressLineChanged.connect(lambda: seen.append(self.calib.progressText))
        self.assertTrue(self.calib._elapsed_timer.isActive())
        self.calib._on_elapsed_tick()
        self.assertEqual(seen, ["Objectif de la caméra gauche · 1 min 15 s"])

    def test_le_temps_s_arrete_avec_le_calcul(self):
        self._run()
        self.calib._busy = False
        self.calib._on_elapsed_tick()
        self.assertFalse(self.calib._elapsed_timer.isActive())
        self.calib._on_phase("Étape 3 - calibration intrinsèque gauche")
        self.assertEqual(self.calib.progressText, "Objectif de la caméra gauche")

    # ── Écartement ───────────────────────────────────────────────────────
    def test_ecart_d_ecartement_avertit_sans_baisser_la_qualite(self):
        _write_calibration(self.cam, 602.8, 800.0)
        self.calib._refresh_saved_state()
        tier = cc.rmse_tier(0.3)
        self.assertEqual(self.calib.baselineWarning, "Écartement mesuré 603 mm, réglé 800 mm.")
        self.assertEqual(self.calib.overallQualityLabel, cc.RMSE_TIER_LABELS[tier])
        self.assertEqual(self.calib.overallQualityColor, cc.RMSE_TIER_COLORS[tier])
        self.assertEqual(self.calib.overallQualityHint, cc.RMSE_TIER_HINTS[tier])

    def test_l_avertissement_se_releve_quand_le_champ_est_corrige(self):
        _write_calibration(self.cam, 602.8, 800.0)
        self.calib._refresh_saved_state()
        seen = []
        self.calib.overallQualityChanged.connect(lambda: seen.append(self.calib.baselineWarning))
        self.calib.setNominalBaselineMm(600)
        self.assertEqual(seen[-1:], [""])

    def test_la_derniere_valeur_reglee_est_celle_des_prochaines_calibrations(self):
        _write_calibration(self.cam, 602.8, 800.0)
        self.calib._refresh_saved_state()
        self.calib.setNominalBaselineMm(600)
        # Nouvelle session sans calibration : le champ montre 600, pas 800.
        for name in session_context.CALIB_FILES:
            (self.cam / name).unlink(missing_ok=True)
        self.assertFalse(paths.calibration_exists())
        fresh = cc.CalibrationController(self.settings, self.parent)
        self.assertEqual(fresh.nominalBaselineMm, 600.0)
        # Et au prochain lancement du logiciel.
        self.assertEqual(SettingsController().stereoNominalBaselineMm, 600.0)

    def test_l_avertissement_est_orange_dans_le_resultat(self):
        qml = (APP_ROOT / "qml" / "components" / "CalibResultsPanel.qml").read_text(encoding="utf-8")
        start = qml.index('objectName: "calibBaselineWarningRow"')
        block = qml[start:qml.index("// Après la calibration", start)]
        self.assertIn("text: Calib.baselineWarning", block)
        self.assertIn("color: Theme.warn", block)
        self.assertIn("tint: Theme.warn", block)
        self.assertNotIn("Theme.danger", block)
        self.assertNotIn("Button", block, "un avertissement, pas un geste")
        self.assertEqual(session_rules.baseline_rule(602.8, 800.0)["cause"], self.calib_warning_text())

    @staticmethod
    def calib_warning_text() -> str:
        return "Écartement mesuré 603 mm, réglé 800 mm."


if __name__ == "__main__":
    unittest.main()
