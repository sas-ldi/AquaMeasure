"""La fiche dit l'état réel de la mesure (recette du 29/11/2026, capture 03b).

- Poisson déjà enregistré et mesuré : « Mesuré : A et B posés sur les deux
  vues », plus « Tête A à placer / Queue B à placer ».
- Longueur douteuse : le doute en clair, le geste pour reprendre le point, et
  « Enregistrer » ne part pas sans « Garder cette longueur quand même ».
- Cadre tracé à droite, poisson non retrouvé à gauche : la fiche le dit.

Même pile que `Main.qml` (montage de `test_measure_dock_layout`).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from unittest.mock import patch

from PySide6.QtCore import QMetaObject, QObject, QPointF, Qt  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_dock_layout as dock  # noqa: E402
from src.backend import measure_service as ms  # noqa: E402


def _visible_texts(item):
    stack, out = [item], []
    while stack:
        it = stack.pop()
        if not it.isVisible():
            continue
        if it.metaObject().indexOfProperty("text") >= 0 and it.property("text"):
            out.append(str(it.property("text")))
        stack.extend(it.childItems())
    return out


class FicheEtatReelTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    setUp = dock.MeasureDockLayoutTest.setUp
    _window = dock.MeasureDockLayoutTest._window
    _eval = dock.MeasureDockLayoutTest._eval
    _reset_state = dock.MeasureDockLayoutTest._reset_state
    _raw_window = dock.MeasureDockLayoutTest._raw_window

    def _clear(self):
        data = self.controller.data()
        measure = self.controller.measure()
        data._draft_active = False
        data._draft_target = {}
        data._edit_measurement_mm = 0.0
        data._pending_measure_check = {}
        data._measure_doubt_confirmed = False
        data._selected_measure_check = {}
        getattr(data, "measureDoubtChanged", data.draftChanged).emit()
        data.editMeasurementMmChanged.emit()
        data.draftChanged.emit()
        data._selected_ann_id = ""
        data.selectedAnnIdChanged.emit()
        measure._distance_mm = 0.0
        measure._measure_check = {}
        getattr(measure, "measureCheckChanged", measure.distanceMmChanged).emit()
        measure.distanceMmChanged.emit()

    def _saved(self, mm=168.0, check=None):
        data = self.controller.data()
        data._selected_ann_id = "ann-1"
        data._edit_measurement_mm = mm
        data._saved_measurement_mm = mm
        data._selected_measure_check = dict(check or {})
        data.selectedAnnIdChanged.emit()
        data.editMeasurementMmChanged.emit()
        getattr(data, "measureDoubtChanged", data.draftChanged).emit()
        QTest.qWait(320)

    def test_poisson_enregistre_dit_mesure_et_non_a_placer(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        try:
            self._saved()
            panel = window.findChild(QQuickItem, "fishWorkflowPanel")
            texts = " ".join(_visible_texts(panel))
            self.assertNotIn("à placer", texts)
            # Lot U : la valeur seule. Plus de coche « Mesuré : A et B
            # posés… », plus de pastilles A et B une fois la longueur connue ;
            # « Mesurer à nouveau » est au menu « … » de la fiche.
            self.assertNotIn("Mesuré", texts)
            self.assertIsNone(window.findChild(QQuickItem, "savedMeasureLine"))
            value = window.findChild(QQuickItem, "draftMeasurementValue")
            self.assertTrue(value.isVisible())
            self.assertEqual(value.property("text"), "168,0")
            self.assertFalse(window.findChild(QQuickItem, "measurePointsLine").isVisible())
            more = window.findChild(QQuickItem, "fishMoreButton")
            self.assertTrue(more.isVisible())
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             more.mapToScene(QPointF(more.width() / 2, more.height() / 2)).toPoint())
            QTest.qWait(250)
            menu = window.findChild(QObject, "fishMoreMenu")
            self.assertTrue(menu.property("opened"))
            again = window.findChild(QObject, "remeasureFishLink")
            self.assertEqual(again.property("text"), "Mesurer à nouveau")
            self.assertTrue(again.property("visible"))
            QMetaObject.invokeMethod(menu, "close")
            QTest.qWait(150)
            # Une longueur gardée malgré un doute en garde la trace à l'écran.
            check = ms.check_measurement(((800, 500), (1000, 500), (750, 641), (950, 503)), 590.0)
            check.update(confirmed=True, confirmed_by="Kévine")
            self._saved(590.0, check)
            note = window.findChild(QQuickItem, "savedMeasureDoubtNote")
            self.assertTrue(note.isVisible())
            self.assertIn("malgré un doute, confirmé par Kévine", note.property("text"))
            # Lot S : une phrase à l'écran, les raisons au survol ; plus de
            # coche verte « Mesuré » à côté d'une longueur douteuse.
            self.assertNotIn("\\n", note.property("text"))
            reasons = window.findChild(QQuickItem, "savedMeasureDoubtReasons")
            self.assertTrue(reasons.isVisible())
            self.assertIn("écart de 141 px", reasons.property("text"))
            self.assertIsNone(window.findChild(QQuickItem, "savedMeasureLine"))
        finally:
            self._clear()
            window.close()

    def test_longueur_douteuse_demande_confirmation(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        data = self.controller.data()
        measure = self.controller.measure()
        saved_calls = []
        old_db = data._db_ok
        try:
            data._db_ok = True
            data.dbAvailableChanged.emit()
            data._draft_active = True
            data._draft_target = {"box_index": 0}
            data._edit_measurement_mm = 590.0
            data.editMeasurementMmChanged.emit()
            data.draftChanged.emit()
            check = ms.check_measurement(((800, 500), (1000, 500), (750, 641), (950, 503)), 590.0)
            measure._distance_mm = 590.0
            measure._measure_check = check
            measure.measureCheckChanged.emit()
            measure.distanceMmChanged.emit()
            data._pending_measure_check = check
            data._measure_doubt_confirmed = False
            getattr(data, "measureDoubtChanged", data.draftChanged).emit()
            QTest.qWait(320)
            block = window.findChild(QQuickItem, "measureDoubtBlock")
            self.assertTrue(block.isVisible())
            text = window.findChild(QQuickItem, "measureDoubtText").property("text")
            self.assertIn("Les points A ne désignent pas le même endroit sur les deux vues : "
                          "écart de 141 px", text)
            retake = window.findChild(QQuickItem, "retakeRightPointButton")
            self.assertTrue(retake.isVisible())
            self.assertEqual(retake.property("text"), "Reprendre le point A à droite")
            # « Enregistrer le poisson » ne part pas : le doute se montre.
            panel = window.findChild(QQuickItem, "fishWorkflowPanel")
            with patch.object(data, "saveDraftObservation",
                              side_effect=lambda: saved_calls.append(True)):
                QMetaObject.invokeMethod(panel, "saveFish")
                QTest.qWait(80)
                self.assertEqual(saved_calls, [], "rien d'enregistré sans confirmation")
                self.assertTrue(panel.property("doubtAsked"))
                self.assertIn("Longueur douteuse : reprenez-la ou gardez-la",
                              window.findChild(QQuickItem, "measureDoubtTitle").property("text"))
                keep = window.findChild(QQuickItem, "keepDoubtfulMeasureButton")
                self.assertTrue(keep.isVisible())
                self.assertEqual(keep.property("text"), "Garder cette longueur quand même")
                pos = keep.mapToScene(QPointF(keep.width() / 2, keep.height() / 2)).toPoint()
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
                QTest.qWait(120)
                self.assertTrue(data._measure_doubt_confirmed)
                self.assertFalse(data.measureDoubt)
                self.assertEqual(len(saved_calls), 1, "confirmé après la demande : enregistré")
        finally:
            data._db_ok = old_db
            data.dbAvailableChanged.emit()
            self._clear()
            window.close()

    def test_cadre_gauche_estime_se_dit(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        data = self.controller.data()
        fish = self.controller.fish()
        try:
            fish._overlay_boxes = [{"x1": 10.0, "y1": 10.0, "x2": 80.0, "y2": 60.0,
                                    "leftEstimated": True}]
            fish.overlayChanged.emit()
            data._draft_active = True
            data._draft_target = {"box_index": 0}
            data._selected_box_index = 0
            data.selectedBoxIndexChanged.emit()
            data.draftChanged.emit()
            QTest.qWait(200)
            note = window.findChild(QQuickItem, "leftEstimatedNote")
            self.assertTrue(note.isVisible())
            self.assertIn("non retrouvé sur la vue de gauche", note.property("text"))
        finally:
            fish._overlay_boxes = []
            fish.overlayChanged.emit()
            data._selected_box_index = -1
            data.selectedBoxIndexChanged.emit()
            self._clear()
            window.close()


if __name__ == "__main__":
    unittest.main()
