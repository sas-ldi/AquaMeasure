"""Lot T, équipe T3 : la page Calibration à l'écran (cadrage `32-lot-t-ressenti.md`).

- Lancer : grisé sans synchro, la cause et son geste sur le bandeau (règle de
  la session).
- E8 : l'origine des images en tête de leur zone.
- R-ATTENTE, E6, E9 : pendant le calcul, la ligne d'attente commune (« Image
  n / N »), une seule annulation, une seule erreur en pixels, la dernière
  image lue de chaque côté à la place du lecteur.
- Fenêtre des paramètres : les préréglages, rien d'autre.

À part de `test_lot_t3_calibration` : le moteur (`aquameasure`) et le lecteur
vidéo de Qt ne se chargent pas dans le même processus de test.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for candidate in (APP_ROOT, Path(__file__).resolve().parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from PySide6.QtCore import QPointF  # noqa: E402

import test_video_layout_qml as vl  # noqa: E402
from src.backend import calib_service as cs  # noqa: E402
from src.util import paths, session_rules  # noqa: E402

SCAN_PHASE = "Étape 2 - scan v2 + détection ChArUco"


class CalibrationPageQmlTest(unittest.TestCase):
    """La page elle-même : cause du lancement grisé, ligne d'attente, aperçu vivant."""

    report: dict = {}

    @classmethod
    def setUpClass(cls):
        cls.vl = vl
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        cls.vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def setUp(self):
        self.controller.currentPage = 3
        self.warnings.clear()
        self.calib = self.controller.calibration()
        for name in ("videos.txt", "sync_frames.npy"):
            paths.cam_param(name).unlink(missing_ok=True)
        saved = (self.calib._left, self.calib._right, self.calib._videos_from_sync)
        self.addCleanup(self._state, *saved)
        self.addCleanup(self._busy, False)

    def _state(self, left, right, synced):
        self.calib._left, self.calib._right, self.calib._videos_from_sync = left, right, synced
        for signal in (self.calib.leftVideoChanged, self.calib.rightVideoChanged,
                       self.calib.bothVideosSelectedChanged, self.calib.syncImportChanged):
            signal.emit()

    def _busy(self, on):
        self.calib._busy = on
        self.calib._scan_frame = self.calib._scan_last = -1
        self.calib.busyChanged.emit()
        self.calib.progressLineChanged.emit()

    def _open(self, width=1366, height=768):
        window = self.vl.VideoLayoutQmlTest._window(self, self.vl.CALIB_QML, width, height)
        self.addCleanup(window.close)
        return window

    def _shown(self, window, name):
        return self.vl.find_visible(window, name)

    def _texts(self, window):
        out = []
        for item in self.vl.tree(window):
            text = str(item.property("text") or "") if item.inherits("QQuickText") else ""
            parent, visible = item, True
            while parent is not None and visible:
                visible = parent.isVisible()
                parent = parent.parentItem()
            if text and visible:
                out.append(text)
        return out

    def test_sans_synchro_lancer_est_grise_avec_la_cause_et_son_geste(self):
        self._state("g.mp4", "d.mp4", False)
        window = self._open()
        step = self._shown(window, "calibStepButton")
        self.assertFalse(step.property("actionable"))
        self.assertEqual(step.property("disabledReason"), session_rules.MIRE_TO_SYNC_LABEL)
        self.assertEqual(self._shown(window, "calibStepTitle").property("text"),
                         session_rules.MIRE_TO_SYNC_LABEL)
        action = self._shown(window, "calibFailureAction")
        self.assertIsNotNone(action, "le geste qui lève la cause est sur le bandeau")
        self.assertEqual(action.property("text"), session_rules.REMEDY_SYNC["label"])
        self.assertIsNone(self._shown(window, "calibOriginLine"))

    def test_mire_synchronisee_lancer_est_possible_et_l_origine_est_en_tete(self):
        self._state("g.mp4", "d.mp4", True)
        window = self._open()
        self.assertTrue(self._shown(window, "calibStepButton").property("actionable"))
        self.assertIsNone(self._shown(window, "calibFailureAction"))
        origin = self._shown(window, "calibOriginLine")
        self.assertIsNotNone(origin)
        left = self._shown(window, "calibPreviewLeft")
        self.assertLess(origin.mapToScene(QPointF(0, 0)).y(), left.mapToScene(QPointF(0, 0)).y())
        self.assertIn(self.calib.originLabel, self._texts(window))

    def test_pendant_le_calcul_une_ligne_d_attente_une_annulation_une_erreur(self):
        self._state("g.mp4", "d.mp4", True)
        self._busy(True)
        self.calib._on_phase(SCAN_PHASE)
        self.calib._on_scan_position(1234, 9629)
        window = self._open()
        line = self._shown(window, "calibProgressLine")
        self.assertIsNotNone(line)
        self.assertEqual(line.property("count"), "Image 1\u00a0234 / 9\u00a0629")
        self.assertTrue(line.property("cancelable"))
        texts = self._texts(window)
        self.assertEqual(texts.count("Annuler"), 1, "une seule annulation pendant le calcul")
        self.assertEqual(len([t for t in texts if t.startswith("Erreur de calibration, en pixels")]), 1,
                         "une seule erreur en pixels")
        self.assertIsNone(self._shown(window, "calibStepButton"))
        # La dernière image lue remplace le lecteur, de chaque côté, à sa place.
        for name, slot in (("calibPreviewLeft", cs.PREVIEW_SLOT_LEFT),
                           ("calibPreviewRight", cs.PREVIEW_SLOT_RIGHT)):
            live = self._shown(window, name + "Live")
            self.assertIsNotNone(live, name)
            self.assertIn(f"image://frames/{slot}?", str(live.property("source").toString()))
            frame = self._shown(window, name)
            self.assertAlmostEqual(live.width(), frame.width(), delta=1)

    def test_fenetre_des_parametres_deux_prereglages_rien_d_autre(self):
        source = (APP_ROOT / "qml" / "components" / "CalibScanSettingsDialog.qml").read_text(encoding="utf-8")
        self.assertIn("model: Calib.scanPresets", source)
        for retired in ("calibrationDensity", "calibrationBaseline", "calibrationMinCorners",
                        "calibrationScanStride", "calibrationDenseStride", "stereoNominalBaselineMm",
                        "instants à analyser", "calibrationSettingsClose\"", "> 9000"):
            self.assertNotIn(retired, source, retired)
        self.assertIn("Calib.longSequenceSeconds", source, "séquence longue jugée en secondes")
        page = (APP_ROOT / "qml" / "pages" / "CalibrationPage.qml").read_text(encoding="utf-8")
        self.assertIn("Calib.setNominalBaselineMm(value)", page,
                      "l'écartement se règle sur la page, avec la mire")
        self.assertFalse((APP_ROOT / "qml" / "components" / "CalibProgressPanel.qml").exists(),
                         "la progression passe par ProgressLine")


if __name__ == "__main__":
    unittest.main()
