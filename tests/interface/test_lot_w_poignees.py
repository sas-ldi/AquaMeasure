"""Lot W : poignées dans toute l'application.

Ce que les tests gardent
------------------------
- UNE règle, UN composant : toute séparation qui se tire passe par
  `AppSplitHandle` (aucune poignée dessinée à la main, page Mesure comprise).
- Le composant : zone de prise d'au moins 8 px, filet et grip visibles au
  repos, curseur de redimensionnement (horizontal ou vertical), surbrillance
  au survol et pendant le glisser, double-clic = taille par défaut ; inactif,
  il n'est plus qu'un filet.
- Chaque séparation se tire, reste dans ses bornes, et sa largeur revient au
  lancement suivant : panneau latéral (Synchronisation, Calibration, Hub Pro),
  réglages de Mesure, colonne Résultat de Calibration, liste de Sessions.
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from src.controllers.settings_controller import SettingsController  # noqa: E402
from interface import test_video_layout_qml as vl  # noqa: E402
from interface.test_lot_t2 import IsolatedSettings, SessionsQmlBase  # noqa: E402

QML_DIR = APP_ROOT / "qml"
MIN_GRAB = 8

SPLIT_QML = """
import QtQuick
import QtQuick.Controls
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    %s
    property int resets: 0
    property bool handleActive: true
    SplitView {
        objectName: "split"
        anchors.fill: parent
        orientation: __ORIENTATION__
        handle: AppSplitHandle {
            objectName: "handle"
            orientation: __ORIENTATION__
            active: handleActive
            onResetRequested: resets += 1
        }
        Rectangle { objectName: "first"; color: Theme.panel
                    SplitView.preferredWidth: 300; SplitView.preferredHeight: 200
                    SplitView.minimumWidth: 200; SplitView.maximumWidth: 400 }
        Rectangle { color: Theme.bg; SplitView.fillWidth: true; SplitView.fillHeight: true }
    }
}
"""

FREE_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    %s
    property int resets: 0
    property int releases: 0
    property real last: 0
    AppSplitHandle {
        objectName: "handle"
        free: true
        x: 300; height: parent.height
        onMoved: function(delta) { last = delta }
        onReleased: releases += 1
        onResetRequested: resets += 1
    }
}
"""


def qml_sources():
    return [p for p in sorted(QML_DIR.rglob("*.qml")) if "AquaMeasure" not in p.relative_to(QML_DIR).parts]


def center(item, dx=0, dy=0):
    """Pixel du milieu de l'élément (celui du filet pour une poignée), décalé."""
    origin = item.mapToScene(QPointF(0, 0))
    return QPoint(int(origin.x() + item.width() // 2) + dx, int(origin.y() + item.height() // 2) + dy)


def drag(window, start, delta, steps=4):
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
    for i in range(1, steps + 1):
        QTest.mouseMove(window, start + QPoint(delta.x() * i // steps, delta.y() * i // steps))
        QTest.qWait(25)
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + delta)
    QTest.qWait(120)


def double_click(window, pos):
    QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, pos)
    QTest.qWait(150)


def hover(window, pos):
    QTest.mouseMove(window, pos + QPoint(40, 40))
    QTest.qWait(40)
    QTest.mouseMove(window, pos)
    QTest.qWait(200)


def child(item, name):
    return next(c for c in item.childItems() if c.objectName() == name)


class OneRuleSourceTest(unittest.TestCase):
    """Une règle, un composant : rien ne se dessine sa propre poignée."""

    def test_toute_poignee_est_appsplithandle(self):
        for path in qml_sources():
            text = path.read_text(encoding="utf-8")
            if path.name != "AppSplitHandle.qml":
                self.assertNotRegex(text, r"Qt\.Split[HV]Cursor", f"{path.name} : curseur de séparation fait main")
                self.assertNotRegex(text, r"SplitHandle\.(pressed|hovered)", f"{path.name} : poignée faite main")
            text = "\n".join(line.split("//")[0] for line in text.splitlines())
            for match in re.finditer(r"\bhandle:\s*(\w+)", text):
                self.assertEqual(match.group(1), "AppSplitHandle", f"{path.name} : {match.group(0)}")
            self.assertEqual(len(re.findall(r"^\s*SplitView\s*\{", text, re.M)),
                             len(re.findall(r"\bhandle:\s*AppSplitHandle\b", text)),
                             f"{path.name} : un SplitView sans la poignée commune")

    def test_aucune_valeur_en_dur_dans_le_composant(self):
        text = (QML_DIR / "components" / "AppSplitHandle.qml").read_text(encoding="utf-8")
        code = "\n".join(line.split("//")[0] for line in text.splitlines())
        self.assertNotRegex(code, r"#[0-9a-fA-F]{6}", "couleurs par le thème")
        self.assertNotIn("—", text)


class SplitHandleComponentTest(unittest.TestCase):
    report: dict = {}
    setUpClass = classmethod(vl.VideoLayoutQmlTest.setUpClass.__func__)
    tearDownClass = classmethod(vl.VideoLayoutQmlTest.tearDownClass.__func__)
    _window = vl.VideoLayoutQmlTest._window
    _eval = vl.VideoLayoutQmlTest._eval

    def setUp(self):
        self.warnings.clear()

    def split(self, orientation="Qt.Horizontal"):
        window = self._window(SPLIT_QML.replace("__ORIENTATION__", orientation), 900, 600)
        self.addCleanup(window.close)
        return window, vl.find_visible(window, "handle"), vl.find_visible(window, "first")

    def test_repos_filet_et_grip_visibles(self):
        window, handle, _first = self.split()
        line, grip = child(handle, "splitHandleLine"), child(handle, "splitHandleGrip")
        self.assertTrue(line.isVisible() and grip.isVisible())
        self.assertGreaterEqual(line.width(), 1)
        self.assertGreaterEqual(grip.height(), 24)
        border = QColor(self._eval(window, "Theme.border"))
        panel = QColor(self._eval(window, "Theme.panel"))
        for item in (line, grip):
            color = QColor(item.property("color"))
            self.assertGreater(color.lightness(), border.lightness(), "plus clair que les bordures")
            self.assertGreater(color.lightness(), panel.lightness())
        self.assertGreater(QColor(grip.property("color")).lightness(), QColor(line.property("color")).lightness())
        self.assertEqual(self.warnings, [])

    def test_zone_de_prise_d_au_moins_huit_pixels(self):
        window, handle, first = self.split()
        zone = child(handle, "splitHandleGrabZone")
        self.assertGreaterEqual(zone.width(), MIN_GRAB)
        for side in (-(MIN_GRAB // 2), MIN_GRAB // 2):
            before = first.width()
            drag(window, center(handle, side), QPoint(40, 0))
            self.assertAlmostEqual(first.width(), before + 40, delta=2, msg=f"appui à {side} px du filet")
        # Un pas plus loin, on n'est plus sur la poignée.
        before = first.width()
        drag(window, center(handle, MIN_GRAB), QPoint(40, 0))
        self.assertEqual(first.width(), before)

    def test_bornes_du_splitview_respectees(self):
        window, handle, first = self.split()
        drag(window, center(handle), QPoint(400, 0))
        self.assertEqual(round(first.width()), 400)
        drag(window, center(handle), QPoint(-700, 0))
        self.assertEqual(round(first.width()), 200)

    def test_survol_et_glisser_surbrillance_et_curseur(self):
        window, handle, _first = self.split()
        line = child(handle, "splitHandleLine")
        rest_color, rest_width = QColor(line.property("color")), line.width()
        accent = QColor(self._eval(window, "Theme.accent"))
        self.assertEqual(handle.property("cursorShape"), Qt.CursorShape.SplitHCursor.value)
        hover(window, center(handle))
        self.assertTrue(handle.property("hovered"))
        self.assertEqual(window.cursor().shape(), Qt.CursorShape.SplitHCursor)
        self.assertEqual(QColor(line.property("color")), accent)
        self.assertGreater(line.width(), rest_width)
        self.assertEqual(QColor(child(handle, "splitHandleGrip").property("color")), accent)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, center(handle))
        QTest.qWait(30)
        self.assertTrue(handle.property("pressed"))
        self.assertTrue(handle.property("lit"))
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, center(handle))
        hover(window, center(handle, 120))
        self.assertFalse(handle.property("hovered"))
        self.assertEqual(QColor(line.property("color")), rest_color)
        self.assertNotEqual(window.cursor().shape(), Qt.CursorShape.SplitHCursor)

    def test_vertical_curseur_et_glisser(self):
        window, handle, first = self.split("Qt.Vertical")
        self.assertGreater(handle.width(), handle.height())
        hover(window, center(handle))
        self.assertEqual(window.cursor().shape(), Qt.CursorShape.SplitVCursor)
        before = first.height()
        drag(window, center(handle, 0, MIN_GRAB // 2), QPoint(0, 50))
        self.assertAlmostEqual(first.height(), before + 50, delta=2)
        grip = child(handle, "splitHandleGrip")
        self.assertGreater(grip.width(), grip.height())

    def test_double_clic_demande_la_taille_par_defaut(self):
        window, handle, first = self.split()
        double_click(window, center(handle))
        self.assertEqual(window.property("resets"), 1)
        # Tirer, relâcher, reprendre ailleurs : ce n'est pas un double-clic.
        QTest.qWait(600)
        drag(window, center(handle), QPoint(50, 0), steps=1)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center(handle))
        QTest.qWait(60)
        self.assertEqual(window.property("resets"), 1)

    def test_inactif_simple_filet(self):
        window, handle, _first = self.split()
        self._eval(window, "handleActive = false; true")
        QTest.qWait(50)
        self.assertFalse(child(handle, "splitHandleGrip").isVisible())
        hover(window, center(handle))
        self.assertFalse(handle.property("hovered"))
        self.assertEqual(QColor(child(handle, "splitHandleLine").property("color")),
                         QColor(self._eval(window, "Theme.border")))
        double_click(window, center(handle))
        self.assertEqual(window.property("resets"), 0)

    def test_hors_splitview_la_poignee_suit_le_pointeur(self):
        window = self._window(FREE_QML, 900, 600)
        self.addCleanup(window.close)
        handle = vl.find_visible(window, "handle")
        hover(window, center(handle, MIN_GRAB // 2))
        self.assertTrue(handle.property("hovered"))
        self.assertEqual(window.cursor().shape(), Qt.CursorShape.SplitHCursor)
        drag(window, center(handle, -(MIN_GRAB // 2)), QPoint(70, 0))
        self.assertEqual(window.property("last"), 70)
        self.assertEqual(window.property("releases"), 1)
        double_click(window, center(handle))
        self.assertEqual(window.property("resets"), 1)
        self.assertEqual(self.warnings, [])


class ShellHandleTest(unittest.TestCase):
    """Panneau latéral de Synchronisation, Calibration et Hub Pro ; réglages de Mesure."""

    report: dict = {}
    setUpClass = classmethod(vl.VideoLayoutQmlTest.setUpClass.__func__)
    tearDownClass = classmethod(vl.VideoLayoutQmlTest.tearDownClass.__func__)
    _window = vl.VideoLayoutQmlTest._window
    _eval = vl.VideoLayoutQmlTest._eval
    _panels = vl.VideoLayoutQmlTest._panels

    KEYED = vl.SYNC_QML.replace('objectName: "syncShell"', 'objectName: "syncShell"; sizeKey: "essaiW"')
    CALIB = vl.CALIB_QML.replace('objectName: "calibShell"', 'objectName: "calibShell"; sizeKey: "essaiW"')
    DRAWER_KEY = "measureSettings"

    def setUp(self):
        self.controller.currentPage = 2
        self.warnings.clear()
        self.settings = self.controller.settings()
        for key in ("essaiW", self.DRAWER_KEY):
            self.settings._panel_widths.pop(key, None)
            self.addCleanup(self.settings._panel_widths.pop, key, None)

    def open(self, template, width, height):
        window = self._window(template, width, height)
        self.addCleanup(window.close)
        return window, window.findChild(QQuickItem, "sidePanelHost"), vl.find_visible(window, "sidePanelHandle")

    def test_synchro_se_tire_revient_et_double_clic(self):
        for width, height in ((1366, 768), (1920, 1080)):
            self.settings._panel_widths.pop("essaiW", None)
            window, host, handle = self.open(self.KEYED, width, height)
            default = round(host.width())
            self.assertTrue(handle.property("active"))
            self.assertTrue(child(handle, "splitHandleGrip").isVisible())
            hover(window, center(handle))
            self.assertEqual(window.cursor().shape(), Qt.CursorShape.SplitHCursor, width)
            drag(window, center(handle), QPoint(70, 0))
            self.assertAlmostEqual(host.width(), default + 70, delta=2)
            self.assertAlmostEqual(self.settings.panelWidth("essaiW", 0), default + 70, delta=2)
            window.close()
            window, host, handle = self.open(self.KEYED, width, height)
            self.assertAlmostEqual(host.width(), default + 70, delta=2, msg="largeur revenue après relance")
            double_click(window, center(handle))
            self.assertEqual(round(host.width()), default, "double-clic : largeur par défaut")
            self.assertEqual(self.settings.panelWidth("essaiW", 0), 0, "plus rien de retenu")
            window.close()

    def test_synchro_bornes(self):
        window, host, handle = self.open(self.KEYED, 1366, 768)
        shell = window.findChild(QQuickItem, "syncShell")
        drag(window, center(handle), QPoint(700, 0))
        self.assertEqual(round(host.width()), shell.property("sideMaximumWidth"))
        drag(window, center(handle), QPoint(-700, 0))
        self.assertEqual(round(host.width()), shell.property("sideMinimumWidth"))

    def test_panneau_replie_la_poignee_n_est_plus_qu_un_filet(self):
        window, host, handle = self.open(self.KEYED, 1366, 768)
        shell = window.findChild(QQuickItem, "syncShell")
        QMetaObject.invokeMethod(shell, "toggleSide")
        QTest.qWait(450)
        self.assertEqual(round(host.width()), 44)
        self.assertFalse(handle.property("active"))
        self.assertFalse(child(handle, "splitHandleGrip").isVisible())
        hover(window, center(handle))
        self.assertNotEqual(window.cursor().shape(), Qt.CursorShape.SplitHCursor)
        double_click(window, center(handle, 2))
        QTest.qWait(450)
        self.assertEqual(self.settings.panelWidth("essaiW", 0), 0)

    def test_calibration_le_panneau_ne_pousse_pas_les_apercus_sous_le_resultat(self):
        self.controller.currentPage = 3
        self.settings.setPanelWidth("essaiW", 420)
        window, host, handle = self.open(self.CALIB, 1280, 720)
        shell = window.findChild(QQuickItem, "calibShell")
        page = shell.property("contentPage")
        need = page.property("shellMinimumWidth")
        self.assertGreater(need, 800)
        drag(window, center(handle), QPoint(600, 0))
        self.assertGreaterEqual(window.width() - host.width() - handle.width(), need)
        self.assertGreaterEqual(page.width(), page.property("contentMinWidth") + page.property("resultsMinWidth"))
        self.assertGreaterEqual(round(host.width()), shell.property("sideMinimumWidth"))

    # ── Mesure : le tiroir des réglages ──────────────────────────────────
    def open_drawer(self, width, height):
        self.controller.currentPage = 4
        window = self._window(vl.MEASURE_QML, width, height)
        self.addCleanup(window.close)
        shell = window.findChild(QQuickItem, "pageLoader").property("item")
        QMetaObject.invokeMethod(shell, "toggleSettings")
        QTest.qWait(300)
        drawer = window.findChild(QObject, "measurementSettingsDrawer")
        self.assertTrue(drawer.property("opened"))
        return window, shell, drawer, vl.find_visible(window, "measurementSettingsHandle")

    def test_mesure_rail_sans_poignee_tiroir_des_reglages_tire(self):
        for width, height in ((1366, 768), (1920, 1080)):
            self.settings._panel_widths.pop(self.DRAWER_KEY, None)
            window, shell, drawer, handle = self.open_drawer(width, height)
            # Le rail de Mesure a une largeur imposée : pas de poignée là.
            side = vl.find_visible(window, "sidePanelHandle")
            self.assertTrue(side is None or not side.property("active"))
            default = shell.property("drawerWidth")
            self.assertIsNotNone(handle, "poignée sur le bord droit du tiroir ouvert")
            zone = child(handle, "splitHandleGrabZone")
            self.assertGreaterEqual(zone.width(), MIN_GRAB)
            for dx in (-(MIN_GRAB // 2), MIN_GRAB // 2):
                hover(window, center(handle, dx))
                self.assertTrue(handle.property("hovered"), f"{width} : à {dx} px du filet")
            drag(window, center(handle, MIN_GRAB // 2), QPoint(60, 0))
            self.assertTrue(drawer.property("opened"), "tirer la poignée ne ferme pas le tiroir")
            self.assertEqual(shell.property("drawerWidth"), default + 60)
            scale = float(self._eval(window, "Theme.uiScale"))
            self.assertAlmostEqual(self.settings.panelWidth(self.DRAWER_KEY, 0), (default + 60) / scale, delta=1)
            # Bornes : la barre de lecture garde sa largeur utile, les réglages la leur.
            drag(window, center(handle), QPoint(900, 0))
            self.assertEqual(shell.property("drawerWidth"), shell.property("drawerMaximumWidth"))
            self.assertGreaterEqual(window.width() - shell.property("drawerX") - shell.property("drawerWidth"),
                                    int(self._eval(window, "Theme.measureTransportMinW")))
            drag(window, center(handle), QPoint(-900, 0))
            self.assertEqual(shell.property("drawerWidth"), shell.property("drawerMinimumWidth"))
            drag(window, center(handle), QPoint(40, 0))
            kept = shell.property("drawerWidth")
            window.close()
            window, shell, drawer, handle = self.open_drawer(width, height)
            self.assertEqual(shell.property("drawerWidth"), kept, "largeur revenue après relance")
            double_click(window, center(handle))
            self.assertEqual(shell.property("drawerWidth"), default)
            self.assertEqual(self.settings.panelWidth(self.DRAWER_KEY, 0), 0)
            self.assertTrue(drawer.property("opened"))
            QMetaObject.invokeMethod(drawer, "close")
            QTest.qWait(100)
            self._panels(window, -1)
            window.close()


from interface import test_lot_t6_calibration as t6c  # noqa: E402


class CalibrationResultHandleTest(unittest.TestCase):
    """Colonne Résultat : tirée et retenue (lot T6), ici la poignée commune."""

    report: dict = {}
    setUpClass = classmethod(t6c.CalibrationT6Test.setUpClass.__func__)
    tearDownClass = classmethod(t6c.CalibrationT6Test.tearDownClass.__func__)
    setUp = t6c.CalibrationT6Test.setUp
    _videos = t6c.CalibrationT6Test._videos
    _busy = t6c.CalibrationT6Test._busy
    _open = t6c.CalibrationT6Test._open
    _window = vl.VideoLayoutQmlTest._window

    def test_poignee_commune_survol_tirer_double_clic(self):
        for width, height in ((1366, 768), (1920, 1080)):
            self.settings._panel_widths.pop(t6c.RESULT_KEY, None)
            window = self._open(width, height, True)
            column = vl.find_visible(window, "calibResultsColumn")
            handle = vl.find_visible(window, "calibResultsHandle")
            self.assertIsNotNone(handle)
            self.assertTrue(child(handle, "splitHandleGrip").isVisible())
            self.assertAlmostEqual(handle.mapToScene(QPointF(handle.width(), 0)).x(),
                                   column.mapToScene(QPointF(0, 0)).x(), delta=1)
            hover(window, center(handle, MIN_GRAB // 2))
            self.assertTrue(handle.property("hovered"))
            self.assertEqual(window.cursor().shape(), Qt.CursorShape.SplitHCursor)
            default = column.width()
            drag(window, center(handle), QPoint(-60, 0))
            self.assertGreater(column.width(), default + 40)
            self.assertGreater(self.settings.panelWidth(t6c.RESULT_KEY, 0), 0)
            double_click(window, center(handle))
            self.assertAlmostEqual(column.width(), default, delta=1, msg="double-clic : largeur automatique")
            self.assertEqual(self.settings.panelWidth(t6c.RESULT_KEY, 0), 0)
            # Bornes : les aperçus gardent leur largeur utile.
            drag(window, center(handle), QPoint(-900, 0))
            page = window.findChild(QQuickItem, "calibShell").property("contentPage")
            self.assertLessEqual(column.width(), page.property("resultsMaxWidth") + 1)
            scroll = vl.find_visible(window, "calibrationScroll")
            self.assertGreaterEqual(scroll.width(), page.property("contentMinWidth") - 1)
            drag(window, center(handle), QPoint(900, 0))
            self.assertAlmostEqual(column.width(), page.property("resultsMinWidth"), delta=1)
            window.close()


class SessionsHandleTest(IsolatedSettings, SessionsQmlBase):
    """Sessions : la liste et la session voisine."""

    def setUp(self):
        super().setUp()
        self.start_settings()
        self.settings = SettingsController()
        self.engine.rootContext().setContextProperty("Settings", self.settings)

    def tearDown(self):
        super().tearDown()
        self.stop_settings()

    def page(self, width, height):
        window = self.create("SessionsPage { objectName: 'page'; anchors.fill: parent }", width, height)
        return window, window.findChild(QQuickItem, "page"), self.one(window, "sessionsListHandle")

    def test_poignee_commune_survol_tirer_bornes_double_clic(self):
        for width, height in ((1366, 712), (1920, 1024)):
            self.settings.clearPanelWidth("sessions")
            window, page, handle = self.page(width, height)
            self.assertTrue(child(handle, "splitHandleGrip").isVisible())
            self.assertGreaterEqual(child(handle, "splitHandleGrabZone").width(), MIN_GRAB)
            default = page.property("listWidth")
            at = center(handle, 0, 200 - int(handle.height()) // 2)
            hover(window, at + QPoint(MIN_GRAB // 2, 0))
            self.assertTrue(handle.property("hovered"))
            self.assertEqual(window.cursor().shape(), Qt.CursorShape.SplitHCursor)
            room = page.property("listMaxWidth") - default
            drag(window, at, QPoint(1200, 0))
            self.assertEqual(page.property("listWidth"), page.property("listMaxWidth"))
            self.assertGreaterEqual(page.width() - page.property("listWidth"), page.property("detailMinWidth"))
            at = center(handle, 0, 200 - int(handle.height()) // 2)
            drag(window, at, QPoint(-1500, 0))
            self.assertEqual(page.property("listWidth"), page.property("listMinWidth"))
            if room > 0:
                at = center(handle, 0, 200 - int(handle.height()) // 2)
                drag(window, at, QPoint(min(room, 30), 0))
                self.assertGreater(self.settings.panelWidth("sessions", 0), 0)
            at = center(handle, 0, 200 - int(handle.height()) // 2)
            double_click(window, at)
            self.assertEqual(page.property("listWidth"), default, "double-clic : largeur automatique")
            self.assertEqual(self.settings.panelWidth("sessions", 0), 0)
            self.assertEqual(SettingsController().panelWidth("sessions", 0), 0, "oubli écrit sur le disque")
            window.close()


class ClearPanelWidthTest(IsolatedSettings, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.start_settings()

    def tearDown(self):
        self.stop_settings()

    def test_largeur_oubliee_au_lancement_suivant(self):
        settings = SettingsController()
        heard = self.listen(settings)
        settings.setPanelWidth("sync", 340)
        settings.setPanelWidth("sessions", 420)
        settings.clearPanelWidth("sync")
        settings.clearPanelWidth("inconnue")
        again = SettingsController()
        self.assertEqual(again.panelWidth("sync", 260), 260)
        self.assertEqual(again.panelWidth("sessions", 0), 420, "les autres pages gardent la leur")
        self.assertEqual(heard, [], "une taille n'est pas un réglage : aucun message")


if __name__ == "__main__":
    unittest.main()
