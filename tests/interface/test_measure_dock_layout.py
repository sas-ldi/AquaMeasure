"""Mesure sur grand écran : fiche et registre sous les vidéos (verdict PV du 28/10).

Le juge : « un tiers de mon écran est noir » (vidéos à 45 % de la hauteur à
1920 et 2560), « je ne vois pas comment mesurer » (panneaux repliés, aucune
action principale), coins noirs et trait gris parasite, étiquettes à chasse
fixe minuscules, passage côte à côte / empilées qui clignote.

On vérifie ici, dans la même pile que `Main.qml` :
- l'agencement choisi selon la taille (lot S2 : rail de la fiche et tiroir du
  registre dès 1366 × 768, fiche resserrée sous 1560 px ; panneaux latéraux
  seulement plus étroit, 1280 × 720 ; avant le lot S2 : 1366 en rails, 1920 et
  2560 × 1440 : dock bas) ;
- fiche et registre visibles sans défiler, état vide qui dit le geste,
  « Enregistrer le poisson » visible sans défiler quand un poisson est choisi ;
- les repères colorés de la barre de lecture ;
- les étiquettes des vues, sans « rect. », dans la police de l'interface ;
- la transition de disposition et l'apparition du dock, sans opacité nulle ;
- le cadrage d'arrivée sans coins noirs (Python et vue).
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QElapsedTimer, QObject, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QFont, QFontDatabase  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent, QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import main as app_main  # noqa: E402

app_main._setup_paths()

from src.controllers.app_controller import AppController  # noqa: E402
from src.controllers.fish_controller import FishController  # noqa: E402
from src.imaging.frame_image_provider import FrameImageProvider  # noqa: E402
from sessions_ui_fake import FakeAnnotator, FakeSessions  # noqa: E402
from test_video_layout_qml import CHROME, MEASURE_QML, find_visible  # noqa: E402

DOCK_SIZES = ((1920, 1080), (2560, 1440))


def _rect(item, window):
    p = item.mapToScene(QPointF(0, 0))
    return p.x(), p.y(), item.width(), item.height()


SINGLE_HOME_VIEW = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 800; height: 300
    MeasureStereoView {
        id: left
        objectName: "homeLeft"
        x: 0; width: 400; height: 225; sideLabel: "Gauche"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 225; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: true
        rectifiedReady: true; playing: false
        linkedPeer: right; linkViews: true
        displayAffine: [0.5, 0.5, 100.0, 56.25]
        displayFrame: [-200.0, -112.5, 800.0, 450.0]
        homeRect: [-100.0, -50.0, 600.0, 337.5]
    }
    MeasureStereoView {
        id: right
        objectName: "homeRight"
        x: 400; width: 400; height: 225; sideLabel: "Droite"; isLeft: false
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 225; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: true
        rectifiedReady: true; playing: false
        linkedPeer: left; linkViews: true
        displayAffine: [0.5, 0.5, 100.0, 56.25]
        displayFrame: [-200.0, -112.5, 800.0, 450.0]
        homeRect: [-100.0, -50.0, 600.0, 337.5]
    }
}
"""


class MeasureDockLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        for filename in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "consola.ttf"):
            font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
            if font_path.exists():
                QFontDatabase.addApplicationFont(str(font_path))
        cls.app.setFont(QFont("Segoe UI"))
        cls._tmp = tempfile.TemporaryDirectory(prefix="measure_dock_")
        root = Path(cls._tmp.name)
        (root / "storage.json").write_text('{"data_root": "%s"}' % root.as_posix(), encoding="utf-8")
        cls.env = patch.dict(os.environ, {
            "FISH_VISION_DB": str(root / "annotations.db"),
            "FISH_VISION_SETTINGS": str(root / "settings.json"),
            "AQUAMEASURE_STORAGE_CONFIG": str(root / "storage.json"),
        })
        cls.env.start()
        cls.patches = [patch.object(FishController, "warm_fishial"),
                       patch.object(FishController, "_schedule_auto_detect")]
        for p in cls.patches:
            p.start()

        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)
        cls.controller = AppController()
        cls.images = FrameImageProvider()
        for part in (cls.controller.sync(), cls.controller.calibration(), cls.controller.measure()):
            part.set_image_provider(cls.images)
        cls.sessions = FakeSessions()
        cls.engine = QQmlApplicationEngine()
        cls.engine.addImportPath(str(cls.qml_root))
        cls.engine.addImageProvider("frames", cls.images)
        cls.warnings = []
        cls.engine.warnings.connect(lambda errs: cls.warnings.extend(str(e) for e in errs))
        ctx = cls.engine.rootContext()
        for name, value in (
            ("App", cls.controller), ("Device", cls.controller.device()),
            ("Sync", cls.controller.sync()), ("Calib", cls.controller.calibration()),
            ("Measure", cls.controller.measure()), ("Settings", cls.controller.settings()),
            ("Fish", cls.controller.fish()), ("Detectors", cls.controller.detectors()),
            ("Data", cls.controller.data()), ("DbExplorer", cls.controller.dbExplorer()),
            ("Sessions", cls.sessions), ("Annotator", FakeAnnotator()),
            ("ProTools", cls.controller.proTools()), ("Tracks", cls.controller.tracks()),
            ("Pecks", cls.controller.pecks()), ("Storage", cls.controller.storage()),
            ("AppLogoUrl", QUrl()), ("AppSansFont", "Segoe UI"), ("AppMonoFont", "Consolas"),
        ):
            ctx.setContextProperty(name, value)
        cls._objects = []

        measure = cls.controller.measure()
        measure._service._width = 1920
        measure._service._height = 1080
        measure._service._total_frames = 9000
        measure._service._left_start = 0
        measure.videoMetaChanged.emit()
        measure._frame_count = 9000
        measure.frameCountChanged.emit()
        measure.numberingChanged.emit()

    @classmethod
    def tearDownClass(cls):
        for obj in reversed(cls._objects):
            if hasattr(obj, "close"):
                obj.close()
            obj.deleteLater()
        cls.app.processEvents()
        del cls.engine
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()
        for p in cls.patches:
            p.stop()
        cls.env.stop()

    def setUp(self):
        self.controller.currentPage = 4
        self.warnings.clear()

    # ── outils ───────────────────────────────────────────────────────────
    def _window(self, width, height, template=None):
        component = QQmlComponent(self.engine)
        source = (template or MEASURE_QML) % (width, height, CHROME)
        component.setData(source.encode("utf-8"), QUrl("inline:measure-dock.qml"))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.show()
        QTest.qWait(500)  # le dock et les vues sont posés, animations finies
        return window

    def _eval(self, window, script):
        expr = QQmlExpression(qmlContext(window), window, script)
        value = expr.evaluate()
        self.assertFalse(expr.hasError(), expr.error().toString() if expr.hasError() else "")
        return value[0] if isinstance(value, tuple) else value

    def _reset_state(self, window):
        self._eval(window, "Theme.measureWorkPanelState = -1; Theme.measureRegistryPanelState = -1; "
                           "Theme.measureDockHidden = false; Theme.measureRegistryDrawerOpen = true; "
                           "Theme.measureViewLayout = 'auto'; true")
        QTest.qWait(400)

    @staticmethod
    def _inside(rect, outer, slack=1.0):
        x, y, w, h = rect
        ox, oy, ow, oh = outer
        return x >= ox - slack and y >= oy - slack and x + w <= ox + ow + slack and y + h <= oy + oh + slack

    # ── agencement ───────────────────────────────────────────────────────
    def test_agencement_selon_la_hauteur(self):
        """Lot U : une seule mise en page de 1280 à 2560 (fiche à droite,
        registre sous les vues). Les rails de 44 px, les panneaux repliables
        et le second mode sous 1340 px ont disparu."""
        for width, height in ((1280, 720), (1366, 768), (1440, 900), (1920, 1080), (2560, 1440)):
            window = self._window(width, height)
            self._reset_state(window)
            page = window.findChild(QQuickItem, "measurePage")
            self.assertTrue(page.property("dockMode"), (width, height))
            for gone in ("measureLeftRail", "measureRightRail", "measurementRegistryPane",
                         "measurementWorkflowPane", "measureRegistryRailButton", "measureWorkRailButton"):
                self.assertIsNone(window.findChild(QQuickItem, gone), (gone, width))
            dock_item = window.findChild(QQuickItem, "measureDock")
            fiche = window.findChild(QQuickItem, "fishWorkflowPanel")
            registry = window.findChild(QQuickItem, "compactRegistryPanel")
            self.assertTrue(fiche.property("docked"))
            self.assertTrue(dock_item.isVisible(), (width, height))
            self.assertTrue(registry.property("dense"))
            # Une seule fiche (à droite) et un seul registre (dessous) : D13.
            self.assertEqual(len(window.findChildren(QObject, "saveFishButton")), 1)
            self.assertEqual(len(window.findChildren(QObject, "compactRegistryPanel")), 1)
            self.assertEqual(fiche.parentItem().objectName(), "measureFicheRailSlot")
            self.assertEqual(registry.parentItem().objectName(), "measureDockRegistry")
            rail = window.findChild(QQuickItem, "measureFicheRail")
            # Fiche resserrée sous 1560 px ; D13 (360 px de référence) au-delà.
            wanted = "Theme.measureFicheRailWidth" if width >= 1560 else "Theme.measureFicheRailNarrowWidth"
            self.assertAlmostEqual(rail.width(), self._eval(window, "Theme.sz(%s)" % wanted), delta=1)
            left = window.findChild(QQuickItem, "leftStereoView")
            right = window.findChild(QQuickItem, "rightStereoView")
            gap = self._eval(window, "Theme.measureViewGap")
            for view in (left, right):
                # Vue au format de la vidéo : l'image la remplit, sans bande.
                self.assertGreaterEqual(view.width(), 500 if width < 1366 else 559, (width, height, view.objectName()))
                # Les deux vues prennent toute la largeur que la fiche laisse.
                self.assertGreaterEqual(view.width(), (width - rail.width() - gap) / 2 - 1,
                                        (width, height, view.objectName()))
                self.assertAlmostEqual(view.width() / view.height(), 16 / 9, delta=0.02)
            self.assertLessEqual(right.mapToScene(QPointF(right.width(), 0)).x(), width - rail.width() + 1)
            # Le bouton des réglages est dans la ligne de lecture.
            self.assertIsNotNone(find_visible(window, "measureSettingsHeaderButton"))
            window.close()

    def test_videos_et_dock_occupent_l_ecran(self):
        """Rail à droite, tiroir collé au bas de la page et sous la ligne de lecture.

        D16 : le plafond de 35 % de D13 est levé. Le tiroir remplit toute la
        hauteur que les vues, limitées par la largeur, laissent libre.
        """
        for width, height in DOCK_SIZES:
            window = self._window(width, height)
            self._reset_state(window)
            page = window.findChild(QQuickItem, "measurePage")
            left = window.findChild(QQuickItem, "leftStereoView")
            right = window.findChild(QQuickItem, "rightStereoView")
            dock = window.findChild(QQuickItem, "measureDock")
            rail = window.findChild(QQuickItem, "measureFicheRail")
            px, py, pw, ph = _rect(page, window)
            dx, dy, dw, dh = _rect(dock, window)
            rx, ry, rw, rh = _rect(rail, window)
            # Tiroir ouvert : au moins 200 px, collé en bas, et il remplit
            # toute la hauteur libre : il commence juste sous la ligne de
            # lecture (un espacement), sans bande vide entre les deux.
            line = window.findChild(QQuickItem, "measureTransportLine")
            lx, ly, lw, lh = _rect(line, window)
            self.assertGreaterEqual(dh, 200 - 1, width)
            self.assertAlmostEqual(dy + dh, py + ph, delta=2)
            # Entre les deux, la poignée commune : un filet, une prise d'au
            # moins 8 px qui déborde de part et d'autre.
            handle = window.findChild(QQuickItem, "measureRegistryHandle")
            self.assertAlmostEqual(dy, ly + lh + handle.height(), delta=1, msg=width)
            self.assertEqual(handle.height(), self._eval(window, "Theme.splitHandleLine"))
            self.assertGreaterEqual(handle.property("grabExtent"), 8)
            # Les vues, limitées par la largeur, gardent leur taille pleine :
            # le tiroir ne leur prend rien.
            ratio = left.width() / left.height()
            self.assertAlmostEqual(ratio, 16 / 9, delta=0.02, msg=width)
            self.assertAlmostEqual(left.width() + right.width() + 2 + rw, pw, delta=2, msg=width)
            # Rail sur toute la hauteur, à droite ; vidéos + rail = la largeur.
            self.assertAlmostEqual(rx + rw, px + pw, delta=2)
            self.assertAlmostEqual(rh, ph, delta=2)
            self.assertGreaterEqual((left.width() + right.width() + rw) / width, 0.95, width)
            # Le tiroir ne déborde pas sous le rail.
            self.assertLessEqual(dx + dw, rx + 1)
            window.close()

    def test_tiroir_se_replie_et_se_rouvre(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        page = window.findChild(QQuickItem, "measurePage")
        dock = window.findChild(QQuickItem, "measureDock")
        table = window.findChild(QQuickItem, "denseRegistryTable")
        toggle = window.findChild(QQuickItem, "registryDrawerToggle")
        left = window.findChild(QQuickItem, "leftStereoView")
        open_h, open_w = dock.height(), left.width()
        self.assertTrue(toggle.isVisible())
        from PySide6.QtCore import QMetaObject
        QMetaObject.invokeMethod(page, "toggleRegistryDrawer")
        clock = QElapsedTimer()
        clock.start()
        heights = []
        while clock.elapsed() < 400:
            QTest.qWait(15)
            heights.append(dock.height())
        # Il glisse (pas d'un coup) jusqu'à sa barre (44 px, jeton du lot U).
        head = self._eval(window, "Theme.measureDrawerHeadH")
        self.assertEqual(head, 44)
        self.assertTrue(any(head + 4 < h < open_h - 4 for h in heights), heights[:10])
        self.assertAlmostEqual(dock.height(), head, delta=1)
        self.assertFalse(table.isVisible())
        # Les vues, limitées par la largeur, ne rétrécissent pas.
        self.assertGreaterEqual(left.width(), open_w - 1)
        QMetaObject.invokeMethod(page, "toggleRegistryDrawer")
        QTest.qWait(400)
        self.assertAlmostEqual(dock.height(), open_h, delta=1)
        self.assertTrue(table.isVisible())
        window.close()

    def test_fiche_et_registre_visibles_sans_defiler(self):
        data = self.controller.data()
        for width, height in DOCK_SIZES:
            window = self._window(width, height)
            self._reset_state(window)
            win_rect = (0, 0, width, height)
            fiche = window.findChild(QQuickItem, "fishWorkflowPanel")
            table = window.findChild(QQuickItem, "denseRegistryTable")
            self.assertTrue(fiche.isVisible())
            self.assertTrue(table.isVisible())
            self.assertTrue(self._inside(_rect(fiche, window), win_rect), width)
            self.assertTrue(self._inside(_rect(table, window), win_rect), width)
            # Rien de choisi : l'état vide dit le geste, en clair.
            empty = window.findChild(QQuickItem, "fishWorkflowEmptyState")
            self.assertTrue(empty.isVisible())
            steps = window.findChild(QQuickItem, "fishGuideSteps")
            guide = " ".join(str(t.property("text")) for t in steps.findChildren(QQuickItem)
                             if t.metaObject().indexOfProperty("text") >= 0)
            # Lot R : trois titres, sans les phrases.
            self.assertEqual(guide, "1 Choisissez le poisson 2 Posez la tête (A) et la queue (B) "
                                    "3 Nommez l'espèce et enregistrez")
            self.assertNotIn("de gauche", guide)
            self.assertTrue(self._inside(_rect(empty, window), _rect(fiche, window)))
            # Un poisson choisi : « Enregistrer » (lot U) visible sans
            # défiler : au pied de la fiche, sous la zone qui défile (il ne
            # part jamais avec elle).
            data._draft_active = True
            data.draftChanged.emit()
            QTest.qWait(120)
            try:
                save = window.findChild(QQuickItem, "saveFishButton")
                flick = window.findChild(QQuickItem, "fishWorkflowFlick")
                self.assertTrue(save.isVisible())
                self.assertEqual(save.property("text"), "Enregistrer")
                self.assertFalse(empty.isVisible())
                self.assertAlmostEqual(flick.property("contentY"), 0.0)
                self.assertTrue(self._inside(_rect(save, window), _rect(fiche, window)),
                                (width, _rect(save, window), _rect(fiche, window)))
                fx, fy, fw, fh = _rect(flick, window)
                self.assertGreaterEqual(_rect(save, window)[1], fy + fh - 1,
                                        (width, _rect(save, window), _rect(flick, window)))
                self.assertTrue(self._inside(_rect(save, window), win_rect))
            finally:
                data._draft_active = False
                data.draftChanged.emit()
                QTest.qWait(50)
            window.close()

    # ── barre de lecture ─────────────────────────────────────────────────
    def test_reperes_des_poissons_mesures_sur_la_barre(self):
        data = self.controller.data()
        old_media = data._media_id
        data._media_id = "media-gauche"
        data.mediaIdChanged.emit()
        rows = [
            {"ann_id": "a1", "media_id": "media-gauche", "frame_index_abs": 900, "measurement_mm": 168.0,
             "species": "Chaetodon auriga"},
            {"ann_id": "a2", "media_id": "media-gauche", "frame_index_abs": 4500, "measurement_mm": None,
             "species": "Acanthurus triostegus"},
            # Autre prise de la session : pas de repère sur ces vidéos.
            {"ann_id": "a3", "media_id": "autre-prise", "frame_index_abs": 2000, "measurement_mm": 150.0},
        ]
        data._registry.set_rows(rows)
        data.registryChanged.emit()
        try:
            window = self._window(1920, 1080)
            self._reset_state(window)
            layer = window.findChild(QQuickItem, "transportMarkers")
            self.assertIsNotNone(layer)
            self.assertEqual(layer.property("count"), 2)
            slider = window.findChild(QQuickItem, "transportScrubSlider")
            pad = slider.property("leftPadding")
            handle = slider.property("handle")
            span = slider.property("availableWidth") - handle.width()
            markers = sorted((item for item in layer.childItems() if item.objectName() == "transportMarker"),
                             key=lambda item: item.x())
            self.assertEqual(len(markers), 2)
            for item, frame in zip(markers, (900, 4500)):
                center = item.x() + item.width() / 2
                self.assertAlmostEqual(center, pad + handle.width() / 2 + frame / 8999 * span, delta=1.0)
            # Lot U : plus de vert ni d'ambre, un repère gris par poisson (le
            # poisson choisi en bleu).
            dim = self._eval(window, "String(Theme.textDim)")
            self.assertEqual(markers[0].property("color").name(), dim)
            self.assertEqual(markers[1].property("color").name(), dim)
            # Le repère sort de la rainure : on le voit de part et d'autre.
            self.assertGreaterEqual(markers[0].height(), 12)
            window.close()
        finally:
            data._registry.set_rows([])
            data.registryChanged.emit()
            data._media_id = old_media
            data.mediaIdChanged.emit()

    def test_raccourcis_lisibles_et_aide_complete(self):
        window = self._window(1920, 1080)
        # La ligne permanente de raccourcis a laissé la place aux vidéos :
        # la table complète est dans la pastille « i » de la ligne de lecture.
        self.assertIsNone(window.findChild(QObject, "transportKeysHint"))
        helper = window.findChild(QQuickItem, "transportKeysHelp")
        self.assertTrue(helper.isVisible())
        line = window.findChild(QQuickItem, "measureTransportLine")
        self.assertIs(helper.parentItem(), line)
        text = helper.property("text")
        for shortcut in ("Espace", "Ctrl+G", "Ctrl+Maj+F", "Ctrl+Entrée", "Ctrl+E", "Ctrl+Z",
                         "Retour arrière", "Échap", "Z ou double-clic", "Maj : 10", "F11",
                         "pincement", "Espace maintenu + glisser", "Deux doigts"):
            self.assertIn(shortcut, text)
        window.close()

    # ── vues ─────────────────────────────────────────────────────────────
    def test_etiquettes_des_vues_sans_rect_dans_la_police_de_l_interface(self):
        window = self._window(1920, 1080)
        for name, side in (("leftStereoView", "Gauche"), ("rightStereoView", "Droite")):
            view = window.findChild(QQuickItem, name)
            view.setProperty("rectifiedReady", True)
            self.app.processEvents()
            label = view.findChild(QObject, "viewSideLabel")
            self.assertEqual(label.property("text"), side)
            self.assertNotIn("rect", label.property("text"))
            self.assertEqual(label.property("font").family(), "Segoe UI")
            self.assertGreaterEqual(label.property("font").pixelSize(), 14)
            # Lot U : « img/s · image N » a quitté la vue, la barre de
            # lecture le dit déjà.
            self.assertIsNone(view.findChild(QObject, "viewMetaLabel"))
        window.close()

    def test_transition_de_disposition_sans_fondu(self):
        window = self._window(2560, 1440)
        self._reset_state(window)
        host = window.findChild(QQuickItem, "measureViewsHost")
        left = window.findChild(QQuickItem, "leftStereoView")
        right = window.findChild(QQuickItem, "rightStereoView")
        frame = window.findChild(QQuickItem, "measureViewsFrame")
        start = (right.x(), right.y())
        # Lot S : plus de changement de disposition. L'ancien réglage, même
        # forcé, ne déplace aucune vue et ne fait rien clignoter.
        self._eval(window, "Theme.measureViewLayout = 'stacked'; true")
        end = (frame.property("rightX"), frame.property("leftY"))
        clock = QElapsedTimer()
        clock.start()
        samples = []
        while clock.elapsed() < 400:
            QTest.qWait(15)
            samples.append((clock.elapsed(), host.opacity(), left.opacity(), right.opacity(),
                            right.x(), right.y()))
        self.assertTrue(all(min(s[1:4]) >= 0.999 for s in samples), "aucune opacité ne descend")
        self.assertAlmostEqual(end[0], start[0], delta=1)
        self.assertAlmostEqual(end[1], start[1], delta=1)
        self.assertTrue(all(abs(s[4] - start[0]) <= 1 and abs(s[5] - start[1]) <= 1 for s in samples),
                        "la vue droite ne bouge pas")
        self.assertAlmostEqual(left.y(), right.y(), delta=1)
        self._reset_state(window)
        window.close()

    def test_le_dock_apparait_en_glisse_et_fondu(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        page = window.findChild(QQuickItem, "measurePage")
        dock = window.findChild(QQuickItem, "measureDock")
        content = dock
        left = window.findChild(QQuickItem, "leftStereoView")
        self._eval(window, "Theme.measureDockHidden = true; true")
        QTest.qWait(400)
        self.assertFalse(dock.isVisible())
        big_width = left.width()
        from PySide6.QtCore import QMetaObject
        QMetaObject.invokeMethod(page, "toggleBigVideos")
        clock = QElapsedTimer()
        clock.start()
        samples = []
        while clock.elapsed() < 420:
            QTest.qWait(15)
            samples.append((clock.elapsed(), content.opacity(), left.width()))
        self.assertTrue(dock.isVisible())
        early = [s for s in samples if 30 <= s[0] <= 150]
        self.assertTrue(any(0.02 < s[1] < 0.98 for s in early), samples[:8])
        self.assertAlmostEqual(samples[-1][1], 1.0, delta=1e-3)
        # Les vues rétrécissent en glissant, pas d'un coup.
        final_width = left.width()
        self.assertLess(final_width, big_width)
        self.assertTrue(any(final_width + 2 < s[2] < big_width - 2 for s in early), samples[:8])
        window.close()

    def _raw_window(self, source):
        component = QQmlComponent(self.engine)
        component.setData(source.encode("utf-8"), QUrl("inline:measure-home.qml"))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.show()
        QTest.qWait(80)
        return window

    def test_la_vue_s_ouvre_sur_le_cadrage_et_le_zoom_arriere_rend_tout_le_champ(self):
        window = self._raw_window(SINGLE_HOME_VIEW)
        view = window.findChild(QObject, "homeLeft")
        peer = window.findChild(QObject, "homeRight")
        # Cadre 800 mesure-px dans 400 px : échelle 0,5 ; cadrage 600 px de
        # large -> zoom 800/600, centré sur le centre du cadrage (200, 118,75).
        self.assertAlmostEqual(view.property("homeZoom"), 800 / 600)
        self.assertAlmostEqual(view.property("viewZoom"), 800 / 600)
        scale = view.property("_viewScale")
        self.assertAlmostEqual(view.property("_contentOx") + 200.0 * scale, 200.0, delta=0.01)
        self.assertAlmostEqual(view.property("_contentOy") + 118.75 * scale, 112.5, delta=0.01)
        label = view.findChild(QObject, "viewZoomLabel")
        self.assertEqual(label.property("text"), "100\u202f%")
        # Le contour d'un pixel a disparu : la zone mesurable n'est plus
        # qu'un voile, toujours visible (lot X, décision du 17/12 au soir).
        zone = view.findChild(QQuickItem, "measurableZoneOutline")
        self.assertTrue(zone.property("visible"))
        self.assertIsNone(zone.property("border"))
        QTest.mouseMove(window, QPoint(790, 290))  # hors des deux vues
        QTest.qWait(250)
        self.assertAlmostEqual(zone.opacity(), 1.0)
        # Sur le cadrage d'arrivée, pas de contrôle de zoom affiché pour rien.
        control = view.findChild(QQuickItem, "viewZoomControl")
        self.assertFalse(control.property("wanted"))
        # Lot X : le voile reste, pointeur hors zone comme dedans.
        QTest.mouseMove(window, QPoint(12, 12))  # sur la vue, hors zone
        QTest.qWait(250)
        self.assertAlmostEqual(zone.opacity(), 1.0)
        QTest.mouseMove(window, QPoint(200, 110))  # dans la zone
        QTest.qWait(250)
        self.assertAlmostEqual(zone.opacity(), 1.0)
        # Zoom arrière : on retrouve tout le champ (zoom 1), la vue sœur suit.
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(200, 110))
        for _ in range(3):
            QTest.keyClick(window, Qt.Key_Minus)
        self.assertAlmostEqual(view.property("viewZoom"), 1.0)
        self.assertAlmostEqual(peer.property("viewZoom"), 1.0)
        # 0 : retour au cadrage, sur les deux vues.
        QTest.keyClick(window, Qt.Key_0)
        self.assertAlmostEqual(view.property("viewZoom"), 800 / 600)
        self.assertAlmostEqual(peer.property("viewZoom"), 800 / 600)
        self.assertAlmostEqual(peer.property("panX"), view.property("panX"))
        # La vue suit son cadrage quand elle change de taille.
        view.setProperty("width", 320.0)
        view.setProperty("height", 180.0)
        self.app.processEvents()
        scale = view.property("_viewScale")
        self.assertAlmostEqual(view.property("_contentOx") + 200.0 * scale, 160.0, delta=0.01)
        window.close()

    # ── registre ─────────────────────────────────────────────────────────
    def test_ligne_choisie_du_registre_marquee_par_deux_signes(self):
        data = self.controller.data()
        data._registry.set_rows([
            {"ann_id": "r1", "frame_index_abs": 10330, "measurement_mm": 168.0, "species": "Chaetodon auriga"},
            {"ann_id": "r2", "frame_index_abs": 9842, "measurement_mm": 214.0, "species": "Acanthurus triostegus"},
        ])
        data.registryChanged.emit()
        data._selected_ann_id = "r1"
        data.selectedAnnIdChanged.emit()
        try:
            window = self._window(1920, 1080)
            self._reset_state(window)
            QTest.qWait(250)
            rows = {}
            stack = [window.contentItem()]
            while stack:
                item = stack.pop()
                if item.objectName() == "denseRegistryRow":
                    rows[item.property("annId")] = item
                stack.extend(item.childItems())
            self.assertEqual(set(rows), {"r1", "r2"})
            chosen, other = rows["r1"], rows["r2"]
            self.assertTrue(chosen.property("selected"))
            self.assertNotEqual(chosen.property("color"), other.property("color"))
            # Fond bleu de la ligne choisie (jeton `accentRow` du lot U) et
            # contour complet d'un pixel (pas un rebord sur un seul côté).
            self.assertEqual(chosen.property("color").name(), "#1d3766")
            self.assertEqual(self._eval(window, "Theme.accentRow").name(), "#1d3766")
            self.assertEqual(chosen.property("edgeColor").name(), "#2563eb")
            self.assertEqual(chosen.property("edgeWidth"), 1)
            self.assertEqual(other.property("edgeColor").alpha(), 0)
            self.assertGreaterEqual(chosen.height(), 32)
            window.close()
        finally:
            data._selected_ann_id = ""
            data.selectedAnnIdChanged.emit()
            data._registry.set_rows([])
            data.registryChanged.emit()



if __name__ == "__main__":
    unittest.main()
