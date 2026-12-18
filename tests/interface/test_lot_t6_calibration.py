"""Lot T, équipe T6 : la page Calibration après le juge visuel à froid.

- B2 : rien ne se recouvre, de 1280 × 720 à 2560 × 1440, panneau de gauche
  ouvert ou replié, colonne Résultat à sa largeur par défaut ou tirée au plus
  large, dans les quatre états du bandeau d'étape (calibration enregistrée,
  calcul en cours, échec avec son geste, lancement grisé sans synchro).
- La largeur tirée de la colonne Résultat est retenue (`Settings.panelWidth`).
- À sa largeur par défaut, le résultat d'une calibration enregistrée se lit
  sans défiler à 1280 × 720 et 1366 × 768.
- Après un calcul arrêté, le panneau Résultat montre la calibration qui reste
  celle de la mesure, et la cause n'est dite qu'une fois sur la page.

Même pile que `test_mise_en_page_pv5` : vraies pages, chrome, enveloppe du
panneau latéral, échelle typographique réelle.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from interface import test_video_layout_qml as vl  # isort: skip

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint, QRectF, Qt, QUrl  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from src.backend.calib_service import ACTION_SYNC  # noqa: E402
from src.util import paths  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
SIZES = ((1280, 720), (1366, 768), (1920, 1080), (2560, 1440))
SMALL_SIZES = SIZES[:2]
RESULT_KEY = "calibrationResult"
SCAN_PHASE = "Étape 2 - scan v2 + détection ChArUco"
FAILURE = {
    "headline": "Calibration refusée : les deux vues ne correspondent pas",
    "full_detail": ("L'erreur de la paire est de 18,9 px, au-delà des 12 px admis. "
                    "La calibration précédente (erreur 0,56 px) reste celle de la mesure."),
    "action": ACTION_SYNC,
    "action_label": "Vérifier la synchronisation",
    "error_text": "Calibration non enregistrée : les deux vues ne correspondent pas.",
}
# Ce que la colonne Résultat recouvrait dans les captures du juge.
GUARDED = ("calibStepButton", "calibFailureAction", "calibProgressLine", "calibBaselineBox",
           "calibPreviewLeft", "calibPreviewRight", "calibMirePlain", "calibPageInfo")


def scene_rect(item):
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


class CalibrationT6Test(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        # Le greffon QtMultimedia avant le moteur `aquameasure` (voir pv5).
        prime = QQmlComponent(cls.engine)
        prime.setData(b"import QtQuick\nimport AquaMeasure\nSyncVideoPlayer { }\n",
                      QUrl("inline:prime-multimedia.qml"))
        while prime.isLoading():
            QTest.qWait(10)
        cls._prime = prime.create()
        assert cls._prime is not None, [str(e) for e in prime.errors()]
        cls._objects.extend((prime, cls._prime))
        cam = paths.camera_params_dir()
        cam.mkdir(parents=True, exist_ok=True)
        mtx = np.array([[1731.5, 0, 960.], [0, 1731.5, 720.], [0, 0, 1.]])
        angle = np.radians(11.99)
        rot = np.array([[np.cos(angle), 0, np.sin(angle)], [0, 1, 0],
                        [-np.sin(angle), 0, np.cos(angle)]])
        for name, value in {
            "mtx1.npy": mtx, "mtx2.npy": mtx, "dist1.npy": np.zeros(5),
            "dist2.npy": np.zeros(5), "R.npy": rot,
            "T.npy": np.array([[-786.55], [0.], [0.]]),
            "stereo_rmse.npy": np.array([0.564]),
        }.items():
            np.save(cam / name, value)
        cls.controller.calibration().reloadSavedCalibration()

    @classmethod
    def tearDownClass(cls):
        vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def setUp(self):
        self.controller.currentPage = 3
        self.warnings.clear()
        self.calib = self.controller.calibration()
        self.settings = self.controller.settings()
        self.addCleanup(self._videos, self.calib._left, self.calib._right, self.calib._videos_from_sync)
        self.addCleanup(self._busy, False)
        self.addCleanup(self.calib._set_last_run, None)
        self.addCleanup(self.settings._panel_widths.pop, RESULT_KEY, None)
        self._videos("g.mp4", "d.mp4", True)

    # ── états ────────────────────────────────────────────────────────────
    def _videos(self, left, right, synced):
        self.calib._left, self.calib._right, self.calib._videos_from_sync = left, right, synced
        for signal in (self.calib.leftVideoChanged, self.calib.rightVideoChanged,
                       self.calib.bothVideosSelectedChanged, self.calib.syncImportChanged):
            signal.emit()

    def _busy(self, on):
        self.calib._busy = on
        self.calib._scan_frame = self.calib._scan_last = -1
        self.calib.busyChanged.emit()
        self.calib.progressLineChanged.emit()

    def _state(self, name):
        if name == "calcul":
            self._busy(True)
            self.calib._on_phase(SCAN_PHASE)
            self.calib._on_scan_position(1384, 9629)
        elif name == "échec":
            self.calib._set_last_run(FAILURE)
        elif name == "sans synchro":
            self._videos("g.mp4", "d.mp4", False)

    def _open(self, width, height, side_open):
        """Fenêtre à l'échelle réelle : Main.qml écrit sa largeur dans Theme."""
        window = vl.VideoLayoutQmlTest._window(self, vl.CALIB_QML, width, height)
        self.addCleanup(window.close)
        vl.VideoLayoutQmlTest._eval(self, window, f"Theme.windowWidth = {width}; true")
        self.addCleanup(vl.VideoLayoutQmlTest._eval, self, window, "Theme.windowWidth = 0; true")
        QTest.qWait(250)
        shell = window.findChild(QQuickItem, "calibShell")
        if bool(shell.property("sideCollapsed")) == side_open:
            shell.toggleSide()
            QTest.qWait(500)
        return window

    # ── règle ────────────────────────────────────────────────────────────
    def _overlaps(self, window):
        """Ce qui dépasse sous la colonne Résultat, et la colonne hors fenêtre."""
        column = vl.find_visible(window, "calibResultsColumn")
        self.assertIsNotNone(column)
        scroll = vl.find_visible(window, "calibrationScroll")
        content = [c for c in scroll.childItems() if c.inherits("QQuickFlickable")][0].property("contentItem")
        limit = scene_rect(column).left()
        out = []
        if scene_rect(column).right() > window.width() + 0.5:
            out.append(("colonne hors fenêtre", round(scene_rect(column).right())))
        if scene_rect(scroll).right() > limit + 0.5:
            out.append(("zone des aperçus", round(scene_rect(scroll).right()), round(limit)))
        for item in vl.tree(window):
            if not item.isVisible() or item.width() <= 0 or item.height() <= 0:
                continue
            if item is scroll or not scroll.isAncestorOf(item):
                continue
            # Ce qui se voit : opaque, et rogné par ses cadres à lui (la bande
            # animée de la ligne d'attente glisse sous le sien). Le rognage de
            # la zone qui défile ne compte pas : c'est lui qui cachait les
            # boutons sous la colonne.
            parent, shown, right, inside = item, True, scene_rect(item).right(), True
            while parent is not None and shown:
                shown = parent.isVisible() and parent.opacity() > 0.01
                inside = inside and parent is not content
                if inside and parent is not item and parent.property("clip"):
                    right = min(right, scene_rect(parent).right())
                parent = parent.parentItem()
            if shown and right > limit + 0.5:
                out.append((item.objectName() or str(item.property("text") or item.metaObject().className())[:30],
                            round(right), round(limit)))
        return out

    def _assert_no_overlap(self, kept):
        for width, height in SIZES:
            for side_open in (True, False):
                for state in ("enregistrée", "calcul", "échec", "sans synchro"):
                    self._busy(False)
                    self.calib._set_last_run(None)
                    self._videos("g.mp4", "d.mp4", True)
                    self._state(state)
                    if kept:
                        self.settings._panel_widths[RESULT_KEY] = kept
                    window = self._open(width, height, side_open)
                    where = f"{width}×{height}, panneau {'ouvert' if side_open else 'replié'}, {state}"
                    shown = [name for name in GUARDED if vl.find_visible(window, name) is not None]
                    self.assertIn("calibPreviewRight", shown, where)
                    self.assertEqual(self._overlaps(window), [], where)
                    window.close()

    def test_rien_ne_se_recouvre_aux_quatre_tailles(self):
        self._assert_no_overlap(0)

    def test_rien_ne_se_recouvre_colonne_resultat_tiree_au_plus_large(self):
        self._assert_no_overlap(1600)

    def test_largeur_tiree_de_la_colonne_resultat_retenue(self):
        window = self._open(1920, 1080, True)
        column = vl.find_visible(window, "calibResultsColumn")
        before = column.width()
        bounds = scene_rect(column)
        start = QPoint(int(bounds.left()) - 3, int(bounds.center().y()))
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        for dx in range(10, 91, 10):
            QTest.mouseMove(window, QPoint(start.x() - dx, start.y()))
            QTest.qWait(20)
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                           QPoint(start.x() - 90, start.y()))
        QTest.qWait(200)
        dragged = column.width()
        self.assertGreater(dragged, before + 60, "la colonne se tire")
        scale = float(vl.VideoLayoutQmlTest._eval(self, window, "Theme.uiScale"))
        self.assertAlmostEqual(self.settings.panelWidth(RESULT_KEY, 0), dragged / scale, delta=1,
                               msg="la largeur tirée est retenue, à l'échelle de référence")
        window.close()
        again = self._open(1920, 1080, True)
        self.assertAlmostEqual(vl.find_visible(again, "calibResultsColumn").width(), dragged, delta=1.5)
        # Fenêtre plus petite : la largeur retenue cède, les aperçus gardent leur place.
        small = self._open(1280, 720, True)
        self.assertEqual(self._overlaps(small), [])

    def test_resultat_enregistre_lisible_sans_defiler_a_1280_et_1366(self):
        self.assertGreaterEqual(self.calib.rmseStereo, 0)
        for width, height in SMALL_SIZES:
            for side_open in (True, False):
                window = self._open(width, height, side_open)
                column = vl.find_visible(window, "calibResultsColumn")
                bottom = scene_rect(column).bottom()
                low = [(str(item.property("text"))[:40], round(scene_rect(item).bottom()))
                       for item in vl.tree(window)
                       if item.isVisible() and item.inherits("QQuickText") and column.isAncestorOf(item)
                       and item.height() > 0 and str(item.property("text") or "")
                       and scene_rect(item).bottom() > bottom + 0.5]
                self.assertEqual(low, [], f"{width}×{height}, panneau {'ouvert' if side_open else 'replié'}")
                texts = [str(item.property("text")) for item in vl.tree(window)
                         if item.isVisible() and item.inherits("QQuickText") and column.isAncestorOf(item)]
                self.assertIn("Focale gauche / droite", texts)
                self.assertNotIn("En attente", texts)
                window.close()

    def test_calcul_arrete_le_resultat_montre_la_calibration_qui_reste(self):
        self.assertAlmostEqual(self.calib.rmseStereo, 0.564, places=3)
        self.calib._cancel_requested = True
        self.addCleanup(setattr, self.calib, "_cancel_requested", False)
        self.calib._r_stamp = self.calib._r_file_stamp()
        self._busy(True)
        self.calib._clear_live_results()
        self.calib._on_finished()
        self.assertFalse(self.calib.busy)
        self.assertEqual(self.calib.lastRunTitle, "Calibration arrêtée")
        self.assertAlmostEqual(self.calib.rmseStereo, 0.564, places=3,
                               msg="le panneau montre la calibration qui reste celle de la mesure")
        self.assertGreater(self.calib.focalLeftPx, 0)
        window = self._open(1366, 768, True)
        texts = [str(item.property("text")) for item in vl.tree(window)
                 if item.isVisible() and item.inherits("QQuickText")]
        self.assertNotIn("Aucun résultat", texts)
        self.assertNotIn("En attente", texts)
        self.assertEqual(texts.count("Calibration arrêtée"), 1)
        self.assertFalse([t for t in texts if "en haut de l'écran" in t])

    def test_etape_suivante_un_import_aucune_ligne_de_renvoi(self):
        panel = (APP_ROOT / "qml" / "components" / "CalibResultsPanel.qml").read_text(encoding="utf-8")
        self.assertFalse("calibrationNextImportHint" in panel, "la ligne de renvoi est retirée")
        self.assertFalse("en haut de l'écran" in panel, "plus de renvoi au bouton du haut")


if __name__ == "__main__":
    unittest.main()
