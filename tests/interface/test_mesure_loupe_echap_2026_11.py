"""Loupe : Échap la ferme, même le pointeur resté sur un point (recette finale du 29/11/2026).

Capture `02-1c2-doute` : après Échap (« lâcher le point »), le pointeur
resté sur A gardait la loupe × 10 ouverte avec « Cliquer pour sélectionner
A ». Échap la ferme désormais, sur les deux vues, jusqu'à ce que le
pointeur bouge vraiment ; un survol rejoué au même endroit ne la rouvre pas.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PySide6.QtCore import QMetaObject, QPointF
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_dock_layout as dock  # noqa: E402

VIEWS_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { id: win; width: 820; height: 300
    MeasureStereoView {
        id: left
        objectName: "leftView"
        width: 400; height: 300; sideLabel: "Gauche"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: true
        rectifiedReady: true; playing: false
        displayAffine: [1, 1, 0, 0]
        pointA: Qt.point(200, 150); pointB: Qt.point(300, 150)
        linkedPeer: right
    }
    MeasureStereoView {
        id: right
        objectName: "rightView"
        x: 420
        width: 400; height: 300; sideLabel: "Droite"; isLeft: false
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: true
        rectifiedReady: true; playing: false
        displayAffine: [1, 1, 0, 0]
        pointA: Qt.point(200, 150); pointB: Qt.point(300, 150)
        linkedPeer: left
    }
}
"""


class LoupeEchapTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _raw_window = dock.MeasureDockLayoutTest._raw_window

    def setUp(self):
        self._objects = []
        self.window = self._raw_window(VIEWS_QML)
        self.left = self.window.findChild(QQuickItem, "leftView")
        self.right = self.window.findChild(QQuickItem, "rightView")
        self.loupe = self.left.findChild(QQuickItem, "pointLoupe")
        self.hint = self.left.findChild(QQuickItem, "pointLoupeHint")

    def tearDown(self):
        for obj in reversed(self._objects):
            if hasattr(obj, "close"):
                obj.close()
            obj.deleteLater()
        QTest.qWait(10)

    def _point_a(self) -> QPointF:
        """Centre du point A à l'écran (repère de la fenêtre)."""
        s = self.left.property("_viewScale")
        ox, oy = self.left.property("_contentOx"), self.left.property("_contentOy")
        return self.left.mapToScene(QPointF(ox + 200 * s, oy + 150 * s))

    def _hover_a(self) -> QPointF:
        at = self._point_a()
        QTest.mouseMove(self.window, (at + QPointF(6, 0)).toPoint())
        QTest.qWait(30)
        QTest.mouseMove(self.window, at.toPoint())
        QTest.qWait(60)
        return at

    def test_echap_ferme_la_loupe_le_pointeur_reste_sur_a(self):
        at = self._hover_a()
        self.assertEqual(self.left.property("_hoverPointIndex"), 0, "le pointeur vise A")
        self.assertTrue(self.loupe.property("wanted"), "la loupe sert au survol de A")
        zone = self.left.findChild(QQuickItem, "measurableZoneOutline")
        # Lot X (décision du 17/12 au soir) : le voile hors zone mesurable
        # reste visible, pointeur dedans comme dehors ; Échap ne ferme que
        # la loupe.
        veiled = bool(zone.property("veiled"))
        self.assertEqual(veiled, zone.isVisible(), "le voile suit la zone, pas le pointeur")
        if zone.isVisible() and (zone.x() > 8 or zone.y() > 8):
            QTest.mouseMove(self.window, self.left.mapToScene(QPointF(zone.x() / 2, zone.y() / 2)).toPoint())
            QTest.qWait(60)
            self.assertTrue(zone.property("veiled"), "voile hors zone mesurable, pointeur hors zone")
            QMetaObject.invokeMethod(self.left, "handleEscape")
            QTest.qWait(30)
            self.assertTrue(zone.property("veiled"), "Échap ne retire pas le voile")
            at = self._hover_a()
        QMetaObject.invokeMethod(self.left, "handleEscape")
        QTest.qWait(60)
        self.assertFalse(self.loupe.property("wanted"), "Échap : plus rien à montrer")
        self.assertFalse(self.loupe.isVisible())
        self.assertFalse(self.hint.isVisible(), "plus de « Cliquer pour sélectionner A »")
        self.assertEqual(bool(zone.property("veiled")), veiled, "le voile n'a pas bougé")
        # Un survol rejoué au même endroit (la scène se redessine) ne la rouvre pas.
        QTest.mouseMove(self.window, at.toPoint())
        QTest.qWait(60)
        self.assertTrue(self.left.property("_loupeDismissed"))
        self.assertFalse(self.loupe.isVisible())

    def test_echap_ferme_aussi_la_loupe_de_l_autre_vue(self):
        QMetaObject.invokeMethod(self.right, "handleEscape")
        QTest.qWait(30)
        self.assertTrue(self.left.property("_loupeDismissed"))
        self.assertTrue(self.right.property("_loupeDismissed"))

    def test_bouger_le_pointeur_la_rend(self):
        at = self._hover_a()
        QMetaObject.invokeMethod(self.left, "handleEscape")
        QTest.qWait(30)
        QTest.mouseMove(self.window, (at + QPointF(8, 0)).toPoint())
        QTest.qWait(30)
        QTest.mouseMove(self.window, at.toPoint())
        QTest.qWait(60)
        self.assertFalse(self.left.property("_loupeDismissed"))
        self.assertEqual(self.left.property("_hoverPointIndex"), 0)
        self.assertTrue(self.loupe.property("wanted"))


if __name__ == "__main__":
    unittest.main()
