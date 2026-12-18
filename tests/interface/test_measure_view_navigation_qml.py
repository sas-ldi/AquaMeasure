"""Vue de mesure : cadre « tout le champ », deplacement de la vue zoomee,
vues liees et saisie « aller a » - en QML reel.

Retours terrain : « en pause le cadre se resserre », « zoom apprecie ; pouvoir
ensuite se deplacer avec les fleches », « besoin de saisir une frame ou un
temps ».

Lancement : python -m unittest tests.test_measure_view_navigation_qml
(depuis interface, depot et annotations/src dans PYTHONPATH).
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPoint, QUrl, Qt
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import main as app_main  # noqa: E402
from src.controllers.app_controller import AppController  # noqa: E402
from src.imaging.frame_image_provider import FrameImageProvider  # noqa: E402


SINGLE_VIEW = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 400; height: 300
    Item {
        id: probe
        objectName: "keyProbe"
        anchors.fill: parent
        property int arrows: 0
        Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Left || event.key === Qt.Key_Right
                    || event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
                probe.arrows += 1
                event.accepted = true
            }
        }
        MeasureStereoView {
            objectName: "navView"
            anchors.fill: parent; sideLabel: "G"; isLeft: true
            videoPath: ""; videoFrameCount: 10
            frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
            placementEnabled: false; interactionEnabled: true
            rectifiedReady: true; playing: false
            displayAffine: [1, 1, 0, 0]
        }
    }
}
"""

LINKED_VIEWS = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { id: win; width: 800; height: 300
    property bool linked: true
    MeasureStereoView {
        id: left
        objectName: "leftView"
        x: 0; width: 400; height: 300; sideLabel: "G"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: true
        rectifiedReady: true; playing: false
        linkedPeer: right; linkViews: win.linked
        displayAffine: [1, 1, 0, 0]
    }
    MeasureStereoView {
        id: right
        objectName: "rightView"
        x: 400; width: 400; height: 300; sideLabel: "D"; isLeft: false
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: true
        rectifiedReady: true; playing: false
        linkedPeer: left; linkViews: win.linked
        displayAffine: [1, 1, 0, 0]
    }
}
"""

MEASURE_PAGE = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 1400; height: 800
    MeasurePage { anchors.fill: parent }
}
"""

# La page comme dans Main.qml : sous un chargeur, qui est une portée de
# focus. Un élément caché de la page (le champ Espèce d'une fiche refermée)
# peut y reprendre le focus : le clavier échoit alors au chargeur.
MEASURE_PAGE_IN_LOADER = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 1400; height: 800
    Loader {
        objectName: "pageLoader"
        anchors.fill: parent
        focus: true
        sourceComponent: Component { MeasurePage { objectName: "measurePage" } }
    }
}
"""

FIELD = b"""
import QtQuick
TextInput { objectName: "speciesField"; width: 100; height: 20 }
"""


class MeasureViewNavigationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        cls._tmp = tempfile.TemporaryDirectory(prefix="measure_nav_")
        cls._old = {k: os.environ.get(k) for k in ("FISH_VISION_DB", "AQUAMEASURE_STORAGE_CONFIG")}
        tmp = Path(cls._tmp.name)
        os.environ["FISH_VISION_DB"] = str(tmp / "annotations.db")
        os.environ["AQUAMEASURE_STORAGE_CONFIG"] = str(tmp / "storage.json")
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)
        cls.controller = AppController()
        cls.images = FrameImageProvider()
        cls.controller.measure().set_image_provider(cls.images)
        cls.engine = QQmlApplicationEngine()
        cls.engine.addImportPath(str(cls.qml_root))
        cls.engine.addImageProvider("frames", cls.images)
        ctx = cls.engine.rootContext()
        for name, value in (
            ("App", cls.controller),
            ("Device", cls.controller.device()),
            ("Sync", cls.controller.sync()),
            ("Calib", cls.controller.calibration()),
            ("Measure", cls.controller.measure()),
            ("Settings", cls.controller.settings()),
            ("Fish", cls.controller.fish()),
            ("Detectors", cls.controller.detectors()),
            ("Data", cls.controller.data()),
            ("DbExplorer", cls.controller.dbExplorer()),
            ("Sessions", cls.controller.sessions()),
            ("Annotator", cls.controller.annotator()),
            ("ProTools", cls.controller.proTools()),
            ("Tracks", cls.controller.tracks()),
            ("Pecks", cls.controller.pecks()),
            ("Storage", cls.controller.storage()),
            ("AppLogoUrl", QUrl()),
            ("AppSansFont", "Segoe UI"),
            ("AppMonoFont", "Consolas"),
        ):
            ctx.setContextProperty(name, value)
        cls._objects = []

    @classmethod
    def tearDownClass(cls):
        for obj in reversed(cls._objects):
            if hasattr(obj, "close"):
                obj.close()
            obj.deleteLater()
        cls.app.processEvents()
        cls.controller.measure().shutdown()
        from src.controllers import data_controller

        # Dernière relecture en vol avant de jeter le moteur et la base.
        data_controller.wait_for_workers(10.0)
        del cls.engine
        del cls.controller
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()
        for key, value in cls._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        cls._tmp.cleanup()

    def tearDown(self):
        from src.controllers import data_controller

        # La page Mesure relit bilan, référentiel et cadres en tâche de fond :
        # un fil encore en lecture garde la base ouverte, et l'effacement du
        # dossier temporaire échouait (WinError 32), comme dans
        # test_saved_boxes_reopen.
        self.assertTrue(data_controller.wait_for_workers(10.0))

    _KEYS = {":": Qt.Key_Colon, ".": Qt.Key_Period, " ": Qt.Key_Space}

    def _type(self, window, text):
        for ch in text:
            if ch.isdigit():
                key = Qt.Key(Qt.Key_0.value + int(ch))
            elif ch.isalpha():
                key = Qt.Key(Qt.Key_A.value + ord(ch.upper()) - ord("A"))
            else:
                key = self._KEYS[ch]
            QTest.keyClick(window, key)

    def _window(self, source):
        component = QQmlComponent(self.engine)
        component.setData(source.encode("utf-8"), QUrl("inline:nav.qml"))
        deadline = 100
        while component.isLoading() and deadline > 0:
            QTest.qWait(20)
            deadline -= 1
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.show()
        QTest.qWait(80)
        return window

    # ── Cadre tout le champ ───────────────────────────────────────────

    def test_le_cadre_ajuste_couvre_tout_le_champ_et_la_lecture_aussi(self):
        window = self._window(SINGLE_VIEW)
        view = window.findChild(QObject, "navView")
        image = view.findChild(QObject, "measureFrameImage")
        player = view.findChild(QObject, "stereoVideoPlayer")
        # Affichage = moitie de la mesure, decale : l'image complete fait
        # 800 x 600 pixels de mesure, de (-200, -150) a (600, 450).
        view.setProperty("displayAffine", [0.5, 0.5, 100.0, 75.0])
        view.setProperty("displayFrame", [])
        self.app.processEvents()
        # Sans cadre fourni, la vue s'ajuste sur l'image complete.
        self.assertAlmostEqual(view.property("_fitScale"), 0.5)
        for playing in (False, True, False):
            view.setProperty("playing", playing)
            self.app.processEvents()
            for item in (image, player):
                self.assertAlmostEqual(item.property("x"), 0.0)
                self.assertAlmostEqual(item.property("y"), 0.0)
                self.assertAlmostEqual(item.property("width"), 400.0)
                self.assertAlmostEqual(item.property("height"), 300.0)
        # Le repere de mesure, lui, n'a pas change d'unite : le pixel de
        # mesure (0, 0) est au quart de la vue.
        self.assertAlmostEqual(view.property("_contentOx"), 100.0)
        self.assertAlmostEqual(view.property("_contentOy"), 75.0)
        outline = view.findChild(QObject, "measurableZoneOutline")
        self.assertTrue(outline.property("visible"))
        self.assertAlmostEqual(outline.property("width"), 200.0)

        # Avec le cadre du champ redresse (600 x 450 en mesure, depuis
        # (-100, -75)) : l'ajustement remplit ce cadre, le lecteur brut s'y
        # pose en lecture comme a l'arret, l'image garde sa pose exacte.
        view.setProperty("displayFrame", [-100.0, -75.0, 600.0, 450.0])
        self.app.processEvents()
        scale = 400.0 / 600.0
        self.assertAlmostEqual(view.property("_fitScale"), scale)
        for playing in (False, True, False):
            view.setProperty("playing", playing)
            self.app.processEvents()
            self.assertAlmostEqual(player.property("x"), 0.0)
            self.assertAlmostEqual(player.property("width"), 400.0)
            self.assertAlmostEqual(player.property("height"), 300.0)
        self.assertAlmostEqual(view.property("_contentOx"), 100.0 * scale)
        self.assertAlmostEqual(image.property("x"), 100.0 * scale - 200.0 * scale)
        self.assertAlmostEqual(image.property("width"), 800.0 * scale)
        # Le pixel de mesure (0, 0) reste sous le pixel d'affichage (100, 75).
        self.assertAlmostEqual(
            image.property("x") + 100.0 * image.property("width") / 400.0,
            view.property("_contentOx"))

    # ── Deplacement clavier de la vue zoomee ─────────────────────────

    def test_maj_fleches_deplacent_la_vue_zoomee_dans_ses_bornes(self):
        window = self._window(SINGLE_VIEW)
        view = window.findChild(QObject, "navView")
        probe = window.findChild(QObject, "keyProbe")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(200, 150))
        # Vue ajustee : rien a deplacer, les fleches vont au transport.
        QTest.keyClick(window, Qt.Key_Right, Qt.ShiftModifier)
        self.assertEqual(probe.property("arrows"), 1)
        self.assertEqual(view.property("panX"), 0)

        view.setProperty("viewZoom", 4.0)
        self.app.processEvents()
        QTest.keyClick(window, Qt.Key_Right, Qt.ShiftModifier)
        self.assertAlmostEqual(view.property("panX"), -40.0)  # 10 % de 400
        QTest.keyClick(window, Qt.Key_Down)  # haut / bas sans Maj : la vue
        self.assertAlmostEqual(view.property("panY"), -30.0)
        for _ in range(30):
            QTest.keyClick(window, Qt.Key_Right, Qt.ShiftModifier)
        # clampPan : l'image 1600 px ne sort pas de la vue 400 px.
        self.assertAlmostEqual(view.property("panX"), -600.0)
        for _ in range(30):
            QTest.keyClick(window, Qt.Key_Up, Qt.ShiftModifier)
        self.assertAlmostEqual(view.property("panY"), 450.0)
        # Gauche / droite sans Maj : toujours image precedente / suivante.
        before = probe.property("arrows")
        QTest.keyClick(window, Qt.Key_Left)
        self.assertEqual(probe.property("arrows"), before + 1)

    def test_plus_moins_zero_et_bouton_du_milieu(self):
        window = self._window(SINGLE_VIEW)
        view = window.findChild(QObject, "navView")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(200, 150))
        QTest.keyClick(window, Qt.Key_Plus)
        self.assertAlmostEqual(view.property("viewZoom"), 1.25)
        QTest.keyClick(window, Qt.Key_Plus)
        QTest.keyClick(window, Qt.Key_Minus)
        self.assertAlmostEqual(view.property("viewZoom"), 1.25)
        view.setProperty("viewZoom", 4.0)
        self.app.processEvents()
        QTest.mousePress(window, Qt.MiddleButton, Qt.NoModifier, QPoint(200, 150))
        QTest.mouseMove(window, QPoint(260, 120))
        QTest.mouseMove(window, QPoint(300, 100))
        QTest.mouseRelease(window, Qt.MiddleButton, Qt.NoModifier, QPoint(300, 100))
        self.assertAlmostEqual(view.property("panX"), 100.0)
        self.assertAlmostEqual(view.property("panY"), -50.0)
        QTest.keyClick(window, Qt.Key_0)
        self.assertAlmostEqual(view.property("viewZoom"), 1.0)
        self.assertEqual(view.property("panX"), 0)

    def test_le_controle_flottant_apparait_quand_la_vue_est_zoomee(self):
        window = self._window(SINGLE_VIEW)
        view = window.findChild(QObject, "navView")
        control = view.findChild(QObject, "viewZoomControl")
        view.setProperty("viewZoom", 2.0)
        QTest.qWait(260)  # fondu de 180 ms
        self.assertTrue(control.property("wanted"))
        self.assertAlmostEqual(control.property("opacity"), 1.0)
        label = view.findChild(QObject, "viewZoomLabel")
        self.assertEqual(label.property("text"), "200 %")
        # Vue ajustee et souris hors de la vue : le controle disparait en
        # fondu (verdict PV n° 4 : « controles de zoom poses sur l'image »).
        # Il revient au survol ou des que la vue quitte son cadrage.
        view.setProperty("viewZoom", 1.0)
        QTest.mouseMove(window, QPoint(600, 600))
        QTest.qWait(260)
        self.assertFalse(control.property("wanted"))
        self.assertAlmostEqual(control.property("opacity"), 0.0)
        self.assertFalse(control.property("visible"))

    # ── Vues liees ────────────────────────────────────────────────────

    def test_les_vues_liees_partagent_zoom_et_deplacement(self):
        window = self._window(LINKED_VIEWS)
        left = window.findChild(QObject, "leftView")
        right = window.findChild(QObject, "rightView")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(200, 150))
        QTest.keyClick(window, Qt.Key_Plus)
        QTest.keyClick(window, Qt.Key_Plus)
        QTest.keyClick(window, Qt.Key_Down, Qt.ShiftModifier)
        self.assertAlmostEqual(right.property("viewZoom"), left.property("viewZoom"))
        self.assertAlmostEqual(right.property("panY"), left.property("panY"))
        self.assertNotEqual(left.property("panY"), 0)
        # Deliees : la vue droite ne suit plus.
        window.setProperty("linked", False)
        before = right.property("viewZoom")
        QTest.keyClick(window, Qt.Key_Plus)
        self.assertAlmostEqual(right.property("viewZoom"), before)
        self.assertGreater(left.property("viewZoom"), before)

    # ── Aller a une image ou a un temps ──────────────────────────────

    def _prepare_page(self):
        measure = self.controller.measure()
        measure._service._left_start = 0
        measure._service._total_frames = 500
        measure._service._left_fps = 25.0
        measure._frame_count = 500
        measure._frame_index = 5
        measure._playing = False
        measure.frameCountChanged.emit()
        measure.frameIndexChanged.emit()
        self.controller.currentPage = 4
        window = self._window(MEASURE_PAGE)
        return measure, window

    def test_ctrl_g_puis_entree_va_a_l_image_et_rend_le_clavier(self):
        measure, window = self._prepare_page()
        field = window.findChild(QObject, "transportJumpField")
        self.assertFalse(field.property("visible"))
        # Hors saisie, le compteur ne prend pas les touches de la page.
        QTest.keyClick(window, Qt.Key_Right)
        self.assertEqual(measure.frameIndex, 6)
        QTest.keyClick(window, Qt.Key_G, Qt.ControlModifier)
        self.assertTrue(field.property("visible"))
        self.assertTrue(field.property("activeFocus"))
        self._type(window, "0:10")  # 10 s a 25 img/s
        QTest.keyClick(window, Qt.Key_Return)
        self.assertEqual(measure.frameIndex, 250)
        self.assertFalse(field.property("visible"))
        # Le focus est rendu a la page : les fleches defilent de nouveau.
        QTest.keyClick(window, Qt.Key_Right)
        self.assertEqual(measure.frameIndex, 251)

    def test_echap_annule_et_une_saisie_fausse_reste_ouverte(self):
        measure, window = self._prepare_page()
        field = window.findChild(QObject, "transportJumpField")
        QTest.keyClick(window, Qt.Key_G, Qt.ControlModifier)
        self._type(window, "abc")
        QTest.keyClick(window, Qt.Key_Return)
        self.assertTrue(field.property("visible"))
        self.assertTrue(field.property("invalid"))
        self.assertEqual(measure.frameIndex, 5)
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertFalse(field.property("visible"))
        self.assertEqual(measure.frameIndex, 5)
        QTest.keyClick(window, Qt.Key_Left)
        self.assertEqual(measure.frameIndex, 4)
        # Bornes : au-dela de la fin, la derniere image.
        QTest.keyClick(window, Qt.Key_G, Qt.ControlModifier)
        self._type(window, "99999")
        QTest.keyClick(window, Qt.Key_Enter)
        self.assertEqual(measure.frameIndex, 499)

    def test_clavier_rendu_a_la_page_quand_un_champ_cache_le_prend(self):
        """Recette finale du 30/11/2026 : espèce tapée, « Enregistrer sans
        espèce », pastille d'une autre prise, « Mesurer quand même » ; le
        champ Espèce de la fiche refermée (caché) reprenait le focus de la
        portée, le clavier restait au chargeur de la page et Ctrl+G, Espace,
        les flèches ne faisaient plus rien."""
        measure = self.controller.measure()
        measure._service._left_start = 0
        measure._service._total_frames = 500
        measure._service._left_fps = 25.0
        measure._frame_count = 500
        measure._frame_index = 5
        measure._playing = False
        measure.frameCountChanged.emit()
        measure.frameIndexChanged.emit()
        self.controller.currentPage = 4
        window = self._window(MEASURE_PAGE_IN_LOADER)
        window.requestActivate()
        QTest.qWait(150)
        loader = window.findChild(QObject, "pageLoader")
        page = loader.property("item")
        transport = next(c for c in page.childItems() if c.metaObject().className() == "QQuickFocusScope")
        self.assertTrue(transport.hasActiveFocus())
        # Le transport perd le focus de sa portée (à la recette : le champ
        # Espèce caché le lui prend) : le clavier échoit au chargeur.
        transport.setFocus(False)
        QTest.qWait(150)
        focus = window.activeFocusItem()
        self.assertIsNotNone(focus)
        self.assertNotEqual(focus.objectName(), "pageLoader",
                            "le clavier est resté au chargeur de la page")
        self.assertTrue(transport.hasActiveFocus())
        field = window.findChild(QObject, "transportJumpField")
        QTest.keyClick(window, Qt.Key_G, Qt.ControlModifier)
        self.assertTrue(field.property("visible"), "Ctrl+G sans effet")
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.keyClick(window, Qt.Key_Right)
        self.assertEqual(measure.frameIndex, 6)

    def test_un_champ_visible_garde_le_clavier(self):
        """Le retour du clavier au transport ne prend jamais la main à un
        champ de saisie visible (registre, espèce, fiche)."""
        measure, window = self._prepare_page()
        window.requestActivate()
        QTest.qWait(150)
        component = QQmlComponent(self.engine)
        component.setData(FIELD, QUrl("inline:champ.qml"))
        shown = component.create()
        self._objects.extend((component, shown))
        shown.setParentItem(window.contentItem())
        shown.forceActiveFocus()
        measure.frameCountChanged.emit()
        QTest.qWait(150)
        self.assertEqual(window.activeFocusItem().objectName(), "speciesField")

    def test_le_compteur_s_ouvre_au_clic(self):
        measure, window = self._prepare_page()
        counter = window.findChild(QObject, "transportFrameCounter")
        field = window.findChild(QObject, "transportJumpField")
        label = window.findChild(QObject, "transportFrameLabel")
        # Lot S : registre et fiche ouverts par défaut, la barre de lecture
        # est plus étroite ; sous 760 px elle écrit le numéro sans « Image »
        # (règle de VideoTransportBar, inchangée).
        bar = window.findChild(QObject, "measureTransportBar")
        expected = "Image 5" if bar.property("width") >= 760 else "5  "
        self.assertTrue(label.property("text").startswith(expected), label.property("text"))
        pos = counter.mapToScene(counter.boundingRect().center()).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        self.assertTrue(field.property("visible"))
        self.assertEqual(field.property("text"), "5")


if __name__ == "__main__":
    unittest.main()
