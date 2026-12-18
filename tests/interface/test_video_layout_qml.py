"""Place des vidéos en Mesure, Synchronisation et Calibration (retour terrain R9).

« Fenêtres vidéo trop petites », « la partie mesure est peu intuitive (vidéos
trop petites) » : on mesure ici la largeur réelle de l'image affichée, dans la
même pile que `Main.qml` (barre de menus, onglets, barre de session, enveloppe
du panneau latéral), aux trois tailles d'écran du cadrage et dans les deux
états des panneaux.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Property, QElapsedTimer, QObject, QPointF, Qt, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtGui import QFont, QFontDatabase  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent, QQmlContext, QQmlExpression, qmlContext  # noqa: E402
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
from src.controllers.sync_controller import SyncController  # noqa: E402
from src.imaging.frame_image_provider import FrameImageProvider  # noqa: E402
from sessions_ui_fake import FakeAnnotator, FakeSessions  # noqa: E402

SIZES = ((1366, 768), (1920, 1080), (2560, 1440))
# Cadrage (00-cadrage.md, ecrans.md invariant 4) et consigne de la mission.
MIN_SIDE_1366_COLLAPSED = 560
MIN_STACKED_1366_COLLAPSED = 540
MIN_1920_OPEN = 620
MIN_SHARE_1366_COLLAPSED = 0.60

# Même pile que Main.qml : la barre unique de 48 px (logo, menu, onglets,
# session), puis l'enveloppe de la page.
CHROME = """
    Rectangle { id: bar; width: parent.width; height: Theme.topBarH; color: Theme.panel
        SessionBar { embedded: true; height: parent.height
                     anchors.left: parent.left; anchors.right: parent.right
                     anchors.leftMargin: Math.round(parent.width * 0.45) }
    }
"""

MEASURE_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    %s
    Loader {
        objectName: "pageLoader"
        anchors.top: bar.bottom; anchors.left: parent.left
        anchors.right: parent.right; anchors.bottom: parent.bottom
        sourceComponent: SidePanelSplitShell {
            collapsibleSettings: true
            MeasurePage { objectName: "measurePage"; anchors.fill: parent }
        }
    }
}
"""

SYNC_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    %s
    SidePanelSplitShell {
        objectName: "syncShell"
        anchors.top: bar.bottom; anchors.left: parent.left
        anchors.right: parent.right; anchors.bottom: parent.bottom
        SyncPage { objectName: "syncPage"; anchors.fill: parent; anchors.margins: Theme.s4 }
    }
}
"""

CALIB_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    %s
    SidePanelSplitShell {
        objectName: "calibShell"
        anchors.top: bar.bottom; anchors.left: parent.left
        anchors.right: parent.right; anchors.bottom: parent.bottom
        CalibrationPage { anchors.fill: parent; anchors.margins: Theme.spaceLg }
    }
}
"""


class FakeDeriveSync(SyncController):
    """Contrôleur de synchro réel + l'API « décalage déduit » en construction."""

    deriveChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._can = False
        self._text = ""
        self.derive_calls = 0

    def set_derive(self, can: bool, text: str = "") -> None:
        self._can = bool(can)
        self._text = text
        self.deriveChanged.emit()

    @Property(bool, notify=deriveChanged)
    def canDeriveOffset(self):
        return self._can

    @Property(str, notify=deriveChanged)
    def derivedOffsetText(self):
        return self._text

    @Slot()
    def deriveOffsetFromPreviousTake(self):
        self.derive_calls += 1


def tree(window):
    out, stack = [], [window.contentItem()]
    while stack:
        item = stack.pop()
        out.append(item)
        stack.extend(item.childItems())
    return out


def find_visible(window, name):
    for item in tree(window):
        if item.objectName() == name and item.isVisible():
            return item
    return None


class VideoLayoutQmlTest(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        for filename in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "consola.ttf"):
            font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
            if font_path.exists():
                QFontDatabase.addApplicationFont(str(font_path))
        cls.app.setFont(QFont("Segoe UI"))
        cls._tmp = tempfile.TemporaryDirectory(prefix="video_layout_")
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
        measure.videoMetaChanged.emit()
        # Vidéo chargée : bande de comptage et aide clavier visibles, comme
        # en usage réel (elles prennent de la hauteur aux vues).
        measure._frame_count = 9000
        measure.frameCountChanged.emit()

    @classmethod
    def tearDownClass(cls):
        for obj in reversed(cls._objects):
            if hasattr(obj, "close"):
                obj.close()
            obj.deleteLater()
        cls.app.processEvents()
        if cls.report:
            print("\nLargeur d'image affichée (px), par vue :", flush=True)
            for key in sorted(cls.report):
                print(f"  {key}: {cls.report[key]}", flush=True)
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
    def _window(self, template, width, height, context=None):
        component = QQmlComponent(self.engine)
        component.setData((template % (width, height, CHROME)).encode("utf-8"),
                          QUrl("inline:video-layout.qml"))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create(context) if context is not None else component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.show()
        QTest.qWait(150)
        return window

    def _eval(self, window, script):
        expr = QQmlExpression(qmlContext(window), window, script)
        value = expr.evaluate()
        self.assertFalse(expr.hasError(), expr.error().toString() if expr.hasError() else "")
        return value[0] if isinstance(value, tuple) else value

    def _panels(self, window, state):
        """-1 = règle par défaut, 0 = ouverts, 1 = repliés. Lot U : la fiche
        et le registre ne se replient plus qu'ensemble (« vidéos en grand »)."""
        hidden = "true" if state == 1 else "false"
        self._eval(window, f"Theme.measureDockHidden = {hidden}; "
                           "Theme.measureRegistryDrawerOpen = true; true")
        QTest.qWait(450)

    @staticmethod
    def _shown_width(view):
        return view.property("_fitScale") * view.property("_extW")

    def _views(self, window):
        left = window.findChild(QQuickItem, "leftStereoView")
        right = window.findChild(QQuickItem, "rightStereoView")
        frame = window.findChild(QQuickItem, "measureViewsFrame")
        self.assertIsNotNone(left)
        self.assertIsNotNone(right)
        return left, right, frame

    def _expected_layout(self, frame, dock):
        """Largeur attendue d'une vue. Lot U : une seule mise en page, vues
        côte à côte au format de la vidéo, bornées par la largeur ou par la
        hauteur que le registre leur laisse."""
        gap = frame.property("gap")
        ratio = 1920 / 1080
        return min((frame.width() - gap) / 2, frame.height() * ratio)

    # ── Mesure ───────────────────────────────────────────────────────────
    def test_mesure_largeur_des_vues_aux_trois_tailles(self):
        self._eval_reset_layout()
        shown = {}
        for width, height in SIZES:
            window = self._window(MEASURE_QML, width, height)
            page = window.findChild(QQuickItem, "measurePage")
            for state, label in ((1, "replies"), (0, "ouverts")):
                self._panels(window, state)
                left, right, frame = self._views(window)
                lw, rw = self._shown_width(left), self._shown_width(right)
                # Lot S : plus de disposition empilée ; la vue droite est
                # toujours à côté de la gauche (elle manquait à 1366 px).
                self.assertAlmostEqual(left.y(), right.y(), delta=1)
                self.assertGreaterEqual(right.x(), left.x() + left.width() - 1)
                self.assertGreater(right.width(), 0)
                self.assertAlmostEqual(lw, rw, delta=1)
                # L'image prend toute la largeur de sa vue.
                self.assertAlmostEqual(lw, left.width(), delta=1)
                shown[(width, label)] = lw
                self.report[f"mesure {width}x{height} panneaux {label}"] = f"{lw:.0f} (côte à côte)"
                expected = self._expected_layout(frame, bool(page.property("dockMode")))
                self.assertAlmostEqual(lw, expected, delta=expected * 0.05)
                self.assertTrue(page.property("dockMode"), "une seule mise en page")
            window.close()

        small = shown[(1366, "replies")]
        self.assertGreaterEqual(small, MIN_SIDE_1366_COLLAPSED)
        # Contrat visuel : les deux vidéos ≥ 60 % de la largeur à 1366 px.
        self.assertGreaterEqual(2 * small, MIN_SHARE_1366_COLLAPSED * 1366)
        self.assertGreaterEqual(shown[(1920, "ouverts")], MIN_1920_OPEN)
        self.assertGreater(shown[(2560, "ouverts")], shown[(1920, "ouverts")])
        self.assertGreater(shown[(2560, "replies")], shown[(1920, "replies")])
        self.assertGreater(shown[(1920, "replies")], shown[(1366, "replies")])

    def _eval_reset_layout(self):
        window = self._window(MEASURE_QML, 800, 600)
        self._eval(window, "Theme.measureViewLayout = 'auto'; true")
        window.close()

    def test_disposition_auto_prend_la_plus_grande_image(self):
        # Lot S : une seule disposition, côte à côte, à toutes les tailles
        # (à 1366 px, l'empilé « automatique » ne montrait que la vue gauche).
        self._eval_reset_layout()
        for width, height, state in ((1366, 768, 0), (1366, 768, 1), (1280, 1024, 0),
                                     (1920, 1080, 0), (1600, 1200, 0)):
            window = self._window(MEASURE_QML, width, height)
            self._panels(window, state)
            left, right, frame = self._views(window)
            self.assertGreater(left.width(), 0)
            self.assertGreater(right.width(), 0)
            self.assertAlmostEqual(left.y(), right.y(), delta=1)
            self.assertGreaterEqual(right.x(), left.x() + left.width() - 1)
            # La vue droite est entière dans le cadre des vues.
            self.assertLessEqual(right.x() + right.width(), frame.width() + 1, (width, height, state))
            self.assertLessEqual(right.y() + right.height(), frame.height() + 1, (width, height, state))
            window.close()

    def test_disposition_manuelle_et_fondu(self):
        # Lot S : le menu Disposition est retiré ; l'ancien réglage, même
        # forcé, ne change plus rien.
        self._eval_reset_layout()
        window = self._window(MEASURE_QML, 1920, 1080)
        self._panels(window, 0)
        left, right, frame = self._views(window)
        host = window.findChild(QQuickItem, "measureViewsHost")
        self.assertIsNone(window.findChild(QObject, "measureLayoutMenu"))
        self.assertIsNone(window.findChild(QObject, "measureLayoutButton"))
        side_y = right.y()
        self._eval(window, "Theme.measureViewLayout = 'stacked'; true")
        QTest.qWait(350)
        self.assertAlmostEqual(host.opacity(), 1.0, delta=1e-3)
        self.assertAlmostEqual(left.y(), right.y(), delta=1)
        self.assertAlmostEqual(right.y(), side_y, delta=1)
        self._eval(window, "Theme.measureViewLayout = 'auto'; true")
        window.close()

    def test_regle_par_defaut_sous_1600_px(self):
        # Lot U : une seule mise en page à toutes les largeurs, fenêtre basse
        # comprise (680 px) : fiche à droite, registre sous les vues, visibles
        # d'emblée. Plus de rail à cliquer pour retrouver le registre.
        for width in (1366, 1599, 1600, 1920):
            window = self._window(MEASURE_QML, width, 680)
            self._panels(window, -1)
            page = window.findChild(QQuickItem, "measurePage")
            self.assertTrue(page.property("dockMode"), width)
            for gone in ("measurementWorkflowPane", "measurementRegistryPane", "measureRegistryRailButton",
                         "measureLeftRail", "measureRightRail"):
                self.assertIsNone(window.findChild(QQuickItem, gone), (width, gone))
            rail = find_visible(window, "measureFicheRail")
            registry = find_visible(window, "measureDock")
            self.assertIsNotNone(rail, width)
            self.assertIsNotNone(registry, width)
            self.assertGreaterEqual(rail.width(), 240, width)
            self.assertGreaterEqual(registry.height(), page.property("minPanel") - 1, width)
            left, right, frame = self._views(window)
            self.assertGreaterEqual(left.width(), 320, width)
            self.assertAlmostEqual(left.width() / left.height(), 16 / 9, delta=0.02)
            window.close()

    def test_raccourci_rails_et_etat_memorise(self):
        # « Vidéos en grand » (Ctrl+Maj+F) masque la fiche et le registre, à
        # toutes les tailles ; fenêtre large mais basse ici : 1920 × 680.
        window = self._window(MEASURE_QML, 1920, 680)
        self._panels(window, -1)
        page = window.findChild(QQuickItem, "measurePage")
        rail = window.findChild(QQuickItem, "measureFicheRail")
        registry = window.findChild(QQuickItem, "measureDock")
        self.assertTrue(rail.isVisible() and registry.isVisible())
        window.requestActivate()
        QTest.qWait(50)
        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier | Qt.ShiftModifier)
        QTest.qWait(450)
        self.assertTrue(page.property("videosLarge"))
        self.assertFalse(rail.isVisible())
        self.assertFalse(registry.isVisible())

        # La page Mesure est rechargée à chaque retour sur l'onglet : l'état
        # « en grand » doit survivre au rechargement.
        loader = window.findChild(QObject, "pageLoader")
        loader.setProperty("active", False)
        QTest.qWait(50)
        loader.setProperty("active", True)
        QTest.qWait(200)
        page = window.findChild(QQuickItem, "measurePage")
        self.assertTrue(page.property("videosLarge"))
        self.assertFalse(window.findChild(QQuickItem, "measureFicheRail").isVisible())

        # Le bouton visible « Vidéos en grand » fait la même chose que
        # Ctrl+Maj+F : il rend la fiche et le registre, puis les masque.
        big = find_visible(window, "bigVideosButton")
        pos = big.mapToScene(QPointF(big.width() / 2, big.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(450)
        self.assertFalse(page.property("videosLarge"))
        self.assertTrue(window.findChild(QQuickItem, "measureFicheRail").isVisible())
        self.assertTrue(window.findChild(QQuickItem, "measureDock").isVisible())
        big = find_visible(window, "bigVideosButton")
        pos = big.mapToScene(QPointF(big.width() / 2, big.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(450)
        self.assertTrue(page.property("videosLarge"))
        self._panels(window, -1)
        window.close()

    def test_repli_des_panneaux_anime(self):
        # « Vidéos en grand » : la fiche se retire en glissant, pas d'un coup.
        window = self._window(MEASURE_QML, 1920, 680)
        self._panels(window, 0)
        work = window.findChild(QQuickItem, "measureFicheRail")
        page = window.findChild(QQuickItem, "measurePage")
        open_width = work.width()
        self.assertGreater(open_width, 200)
        from PySide6.QtCore import QMetaObject
        clock = QElapsedTimer()
        QMetaObject.invokeMethod(page, "toggleBigVideos")
        clock.start()
        # Largeurs relevées jusqu'au repli complet, sans heure fixe : sous
        # charge, l'animation démarre plus tard (280 relevé à 110 ms sur 280).
        widths = [work.width()]
        while widths[-1] >= 1 and clock.elapsed() < 5000:
            QTest.qWait(5)
            widths.append(work.width())
        middles = [w for w in widths if 0 < w < open_width]
        self.assertTrue(middles, f"le repli doit être animé, pas instantané : {widths}")
        self.assertEqual(widths, sorted(widths, reverse=True), "le panneau ne se rouvre pas")
        self.assertLess(work.width(), 1)
        self._panels(window, -1)
        window.close()

    def test_poste_de_travail_garde_les_commandes_et_les_bandes_compactes(self):
        # Lot U : à 1280 × 720 comme ailleurs, fiche à droite et registre
        # dessous ; plus de bande secondaire sous les vues (le comptage est
        # dans la barre du registre, la frise sur la barre de lecture).
        window = self._window(MEASURE_QML, 1280, 720)
        self.assertTrue(window.findChild(QQuickItem, "measurePage").property("dockMode"))
        self._panels(window, 0)
        self.assertIsNone(window.findChild(QQuickItem, "measureSecondaryStrip"))
        self.assertIsNone(window.findChild(QQuickItem, "measurePeckStrip"))
        self.assertIsNone(window.findChild(QQuickItem, "measureFollowBanner"))
        # Plus d'en-tête au-dessus des vues : « vidéos en grand » et l'aide
        # des raccourcis sont sur la ligne de lecture.
        self.assertIsNone(window.findChild(QQuickItem, "measureViewsHeader"))
        self.assertIsNone(window.findChild(QQuickItem, "transportKeysHint"))
        line = window.findChild(QQuickItem, "measureTransportLine")
        self.assertLessEqual(line.height(), self._eval(window, "Theme.sz(60)"))
        for name in ("measureTransportBar", "transportKeysHelp", "bigVideosButton", "transportLane",
                     "measureStatusChip", "saveFishButton", "compactRegistryPanel",
                     "measureFicheHandle", "measureRegistryHandle"):
            self.assertEqual(len(window.findChildren(QObject, name)), 1, name)
        # Lot S : le bouton de disposition est retiré.
        self.assertIsNone(window.findChild(QQuickItem, "measureLayoutButton"))
        for name in ("bigVideosButton",):
            button = window.findChild(QQuickItem, name)
            self.assertIs(button.parentItem(), line, name)
            self.assertGreater(len(button.property("tip")), 0, name)
        # Les réglages de la session s'ouvrent depuis la ligne de lecture ; le
        # tiroir pousse la vidéo, il ne la recouvre pas.
        self.assertIsNone(find_visible(window, "measurementSettingsToggle"))
        self.assertIsNone(window.findChild(QQuickItem, "measureSettingsRailButton"))
        settings = find_visible(window, "measureSettingsHeaderButton")
        self.assertIsNotNone(settings)
        self.assertIs(settings.parentItem(), line)
        pos = settings.mapToScene(QPointF(settings.width() / 2, settings.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(400)
        drawer = window.findChild(QObject, "measurementSettingsDrawer")
        self.assertTrue(drawer.property("opened"))
        left = window.findChild(QQuickItem, "leftStereoView")
        # Le bord visible du tiroir : sa largeur moins la marge transparente
        # où déborde la prise de sa poignée (lot W).
        edge = drawer.property("x") + drawer.property("width") - drawer.property("rightInset")
        self.assertGreater(drawer.property("width") - drawer.property("rightInset"), 200)
        self.assertGreaterEqual(left.mapToScene(QPointF(0, 0)).x(), edge - 1)
        from PySide6.QtCore import QMetaObject
        QMetaObject.invokeMethod(drawer, "close")
        QTest.qWait(100)
        self._panels(window, -1)
        window.close()

    # ── Synchronisation ──────────────────────────────────────────────────
    def _sync_context(self, sync, sessions=None):
        ctx = QQmlContext(self.engine.rootContext())
        ctx.setContextProperty("Sync", sync)
        if sessions is not None:
            ctx.setContextProperty("Sessions", sessions)
        self._objects.append(ctx)
        return ctx

    def test_bandeau_de_perte_du_suivi_lisible_a_1366_et_1920(self):
        """Lot U (DP1, DP2) : le bandeau de suivi a quitté l'image, avec ses
        boutons « Reprendre le suivi », « Arrêter le suivi » et « Interrompre
        l'analyse ». Un poisson perdu n'attend plus de reprise : aucun de ces
        messages n'ouvre de bandeau, à 1366 comme à 1920."""
        from src.backend.tracking_worker import FOLLOW_LOST_MESSAGE, FOLLOW_TWINS_MESSAGE
        for message in (FOLLOW_LOST_MESSAGE.format(clock="04:53,65"), FOLLOW_TWINS_MESSAGE):
            with self.subTest(message=message):
                self._no_follow_banner(message)

    def _no_follow_banner(self, message):
        from src.controllers.fish_controller import ASSIST_IDLE, ASSIST_WAITING
        fish = self.controller.fish()
        fish._set_assist(ASSIST_WAITING, message)
        try:
            for width, height in ((1366, 768), (1920, 1080)):
                window = self._window(MEASURE_QML, width, height)
                self._panels(window, 0)
                self.assertIsNone(window.findChild(QQuickItem, "measureFollowBanner"), width)
                frame = window.findChild(QQuickItem, "measureViewsFrame")
                texts = [str(it.property("text")) for it in frame.findChildren(QQuickItem)
                         if it.isVisible() and it.property("text")]
                for gone in ("Reprendre le suivi", "Arrêter le suivi", "Interrompre l'analyse"):
                    self.assertNotIn(gone, texts, (width, gone))
                self._panels(window, -1)
                window.close()
        finally:
            fish._set_assist(ASSIST_IDLE, "")

    def _video_width(self, window, name):
        panel = window.findChild(QQuickItem, name)
        self.assertIsNotNone(panel, name)
        video = panel.childItems()[0]
        for child in panel.childItems():
            if child.inherits("QQuickRectangle") and child.height() > 100:
                video = child
                break
        return min(video.width(), video.height() * 16 / 9), video

    def test_synchro_panneau_repliable_et_videos_plus_grandes(self):
        self.controller.currentPage = 2
        for width, height in SIZES:
            window = self._window(SYNC_QML, width, height)
            shell = window.findChild(QQuickItem, "syncShell")
            toggle = find_visible(window, "syncSidePanelToggle")
            self.assertIsNotNone(toggle)
            opened, video = self._video_width(window, "syncLeftPanel")
            open_side = window.findChild(QQuickItem, "sidePanelHost").width()
            self.assertGreaterEqual(open_side, 260)
            # Cadre au format de la vidéo : plus de boîte noire en portrait.
            self.assertLessEqual(video.height(), video.width() * 9 / 16 + 2)
            pos = toggle.mapToScene(QPointF(toggle.width() / 2, toggle.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(450)
            self.assertTrue(shell.property("sideCollapsed"))
            host = window.findChild(QQuickItem, "sidePanelHost")
            self.assertEqual(round(host.width()), 44)
            collapsed, _video = self._video_width(window, "syncLeftPanel")
            # Chaque vidéo récupère la moitié de la largeur rendue par le panneau.
            self.assertGreaterEqual(collapsed, opened + (open_side - 44) / 2 - 4)
            self.report[f"synchro {width}x{height}"] = f"ouvert {opened:.0f} · replié {collapsed:.0f}"
            # Tout le rail rouvre le panneau.
            rail = find_visible(window, "sidePanelRail")
            pos = rail.mapToScene(QPointF(rail.width() / 2, rail.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(450)
            self.assertFalse(shell.property("sideCollapsed"))
            self.assertGreaterEqual(host.width(), 220)
            window.close()

    def test_repli_du_panneau_de_synchro_anime(self):
        self.controller.currentPage = 2
        window = self._window(SYNC_QML, 1366, 768)
        shell = window.findChild(QQuickItem, "syncShell")
        host = window.findChild(QQuickItem, "sidePanelHost")
        open_width = host.width()
        from PySide6.QtCore import QMetaObject
        clock = QElapsedTimer()
        QMetaObject.invokeMethod(shell, "toggleSide")
        clock.start()
        while clock.elapsed() < 110:
            QTest.qWait(5)
        middle = host.width()
        self.assertGreater(middle, 44 + 1, "le repli doit être animé, pas instantané")
        self.assertLess(middle, open_width - 1)
        QTest.qWait(400)
        self.assertEqual(round(host.width()), 44)
        window.close()

    def test_synchro_panneau_replie_a_l_arrivee_quand_les_videos_sont_choisies(self):
        self.controller.currentPage = 2
        sync = self.controller.sync()
        saved = (sync._left, sync._right, sync._left_fc, sync._right_fc)
        sync._left, sync._right = "absente_g.mp4", "absente_d.mp4"
        sync._left_fc = sync._right_fc = 600
        for name in ("leftVideoChanged", "rightVideoChanged", "leftMetaChanged",
                     "rightMetaChanged", "bothVideosSelectedChanged"):
            getattr(sync, name).emit()
        try:
            self.assertTrue(sync.bothVideosSelected)
            for width, collapsed in ((1366, True), (1920, False)):
                window = self._window(SYNC_QML, width, 900)
                shell = window.findChild(QQuickItem, "syncShell")
                self.assertEqual(shell.property("sideCollapsed"), collapsed, width)
                window.close()
            # Le choix de l'utilisateur l'emporte ensuite sur la proposition.
            window = self._window(SYNC_QML, 1366, 768)
            shell = window.findChild(QQuickItem, "syncShell")
            from PySide6.QtCore import QMetaObject
            QMetaObject.invokeMethod(shell, "openSide")
            QTest.qWait(400)
            self.controller.currentPage = 3
            self.controller.currentPage = 2
            QTest.qWait(50)
            self.assertFalse(shell.property("sideCollapsed"))
            window.close()
        finally:
            sync._left, sync._right, sync._left_fc, sync._right_fc = saved
            for name in ("leftVideoChanged", "rightVideoChanged", "leftMetaChanged",
                         "rightMetaChanged", "bothVideosSelectedChanged"):
                getattr(sync, name).emit()

    def test_section_videos_ouverte_tant_qu_aucune_paire_n_est_choisie(self):
        # Recette du 27/10/2026 : à l'arrivée sur une synchro vide, la page
        # disait « via le panneau de gauche » mais la section Vidéos était
        # repliée parmi quatre autres.
        self.controller.currentPage = 2
        sync = self.controller.sync()
        self.assertFalse(sync.bothVideosSelected)
        window = self._window(SYNC_QML, 1366, 768)
        section = find_visible(window, "syncVideosSection")
        self.assertIsNotNone(section)
        self.assertTrue(section.property("expanded"))
        window.close()
        saved = (sync._left, sync._right)
        sync._left, sync._right = "g.mp4", "d.mp4"
        sync.bothVideosSelectedChanged.emit()
        try:
            window = self._window(SYNC_QML, 1920, 1080)
            section = find_visible(window, "syncVideosSection")
            self.assertFalse(section.property("expanded"))
            window.close()
        finally:
            sync._left, sync._right = saved
            sync.bothVideosSelectedChanged.emit()

    def test_encart_decalage_visible_seulement_si_l_api_le_dit(self):
        self.controller.currentPage = 2
        # API absente (contrôleur actuel) : aucun encart, aucune erreur.
        window = self._window(SYNC_QML, 1366, 768)
        self.assertIsNone(find_visible(window, "deriveOffsetCard"))
        window.close()

        fake = FakeDeriveSync()
        ctx = self._sync_context(fake)
        window = self._window(SYNC_QML, 1366, 768, ctx)
        self.assertIsNone(find_visible(window, "deriveOffsetCard"))
        fake.set_derive(True, "Prise 2 : +37 images")
        QTest.qWait(100)
        card = find_visible(window, "deriveOffsetCard")
        self.assertIsNotNone(card)
        label = find_visible(window, "derivedOffsetLabel")
        self.assertEqual(label.property("text"), "Prise 2 : +37 images")
        texts = [i.property("text") for i in tree(window) if i.isVisible() and i.property("text")]
        self.assertIn("Seulement si les deux prises se suivent sans coupure (fichiers horaires "
                      "d'un même enregistrement) : le décalage se déduit alors des durées.", texts)
        # En tête du panneau : au-dessus des sections de la page.
        shell = window.findChild(QQuickItem, "syncShell")
        top = card.mapToItem(shell, QPointF(0, 0)).y()
        self.assertLess(top, 20)
        button = find_visible(window, "applyDerivedOffsetButton")
        pos = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(50)
        self.assertEqual(fake.derive_calls, 1)
        # Panneau replié : le rail signale l'encart.
        from PySide6.QtCore import QMetaObject
        QMetaObject.invokeMethod(shell, "toggleSide")
        QTest.qWait(450)
        self.assertIsNotNone(find_visible(window, "sidePanelAttentionDot"))
        fake.set_derive(False)
        QTest.qWait(50)
        self.assertIsNone(find_visible(window, "sidePanelAttentionDot"))
        QMetaObject.invokeMethod(shell, "openSide")
        QTest.qWait(450)
        self.assertIsNone(find_visible(window, "deriveOffsetCard"))
        window.close()

    def test_synchro_parle_en_images_et_le_bouton_manuel_tient(self):
        # Recette du 27/10/2026 : « Δ 14 frames », « Flash G : frame 0 » et
        # « Appliquer sync (frames courant… » tronqué dans le panneau.
        import re

        from PySide6.QtCore import QMetaObject

        self.controller.currentPage = 2
        sync = self.controller.sync()
        saved = (sync._left, sync._right, sync._step, sync._sync_offset, sync._saved_frames)
        sync._left, sync._right = "g.mp4", "d.mp4"
        sync.bothVideosSelectedChanged.emit()
        sync._sync_offset = 14
        # Synchro enregistrée : la carte verte lit ses images (relecture du
        # 07/12 : elle lisait les repères, qu'une proposition déplaçait).
        sync._saved_frames = (100, 114)
        sync.syncOffsetChanged.emit()
        sync._step = 2
        sync.stepChanged.emit()
        try:
            for width, height in ((1366, 768), (1920, 1080)):
                window = self._window(SYNC_QML, width, height)
                shell = window.findChild(QQuickItem, "syncShell")
                QMetaObject.invokeMethod(shell, "openSide")
                window.findChild(QQuickItem, "syncManualSection").setProperty("expanded", True)
                QTest.qWait(450)
                button = find_visible(window, "applyManualSyncButton")
                self.assertIsNotNone(button, width)
                self.assertEqual(button.property("text"), "Caler sur les images affichées")
                label = [c for c in button.childItems() if c.inherits("QQuickText")][0]
                self.assertFalse(label.property("truncated"), f"libellé tronqué à {width} px")
                texts = [str(i.property("text")) for i in tree(window) if i.property("text")]
                jargon = [t for t in texts if re.search(r"\bframes?\b|\bfr\b", t, re.IGNORECASE)]
                self.assertEqual(jargon, [], width)
                # 29/11 : « Δ » et « G / D » remplacés par des mots (P13).
                # 07/12 (équipe H) : une seule convention, le signe et le sens
                # partout (la carte verte disait « 14 images », l'en-tête « +14 »).
                # Lot S : la carte verte du panneau répétait l'en-tête, elle
                # est retirée. L'en-tête dit seul le décalage, son sens et
                # les images enregistrées (jamais les repères).
                summary = window.findChild(QQuickItem, "syncOffsetSummary").property("text")
                self.assertIn("Décalage : +14 images (la droite est en retard de 14 images)", summary)
                self.assertIn("gauche image 100, droite image 114", summary)
                self.assertEqual([t for t in texts if t.startswith("Décalage :")], [summary],
                                 "le décalage enregistré est dit une seule fois")
                self.assertFalse([t for t in texts if "Δ" in t], width)
                window.close()
        finally:
            sync._left, sync._right, sync._step, sync._sync_offset, sync._saved_frames = saved
            sync.bothVideosSelectedChanged.emit()
            sync.stepChanged.emit()
            sync.syncOffsetChanged.emit()

    def test_titre_de_synchro_suit_le_contexte(self):
        self.controller.currentPage = 2
        sessions = FakeSessions()
        ctx = self._sync_context(self.controller.sync(), sessions)
        window = self._window(SYNC_QML, 1366, 768, ctx)
        title = window.findChild(QQuickItem, "syncPageTitle")
        self.assertEqual(title.property("text"), "Synchroniser la prise 3")
        sessions.set_active("s-lagon")
        QTest.qWait(50)
        self.assertEqual(title.property("text"), "Synchroniser la mire")
        window.close()

        ctx = self._sync_context(self.controller.sync(), QObject())
        window = self._window(SYNC_QML, 1366, 768, ctx)
        title = window.findChild(QQuickItem, "syncPageTitle")
        self.assertEqual(title.property("text"), "Synchroniser les vidéos")
        window.close()

    def test_courbes_de_luminosite_repliees_par_defaut(self):
        self.controller.currentPage = 2
        sync = self.controller.sync()
        sync._step = 4
        sync.stepChanged.emit()
        # Lot S3 : le panneau n'existe que s'il a des courbes à montrer.
        sync._curves_available = True
        sync.curvesChanged.emit()
        self.addCleanup(lambda: (setattr(sync, "_curves_available", False), sync.curvesChanged.emit()))
        window = self._window(SYNC_QML, 1366, 768)
        panel = find_visible(window, "brightnessCurvesPanel")
        self.assertIsNotNone(panel)
        self.assertFalse(panel.property("expanded"))
        self.assertLessEqual(panel.height(), 44)
        toggle = find_visible(window, "brightnessCurvesToggle")
        pos = toggle.mapToScene(QPointF(toggle.width() / 2, toggle.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(300)
        self.assertTrue(panel.property("expanded"))
        self.assertGreater(panel.height(), 140)
        sync._step = 0
        sync.stepChanged.emit()
        window.close()

    # ── Calibration ──────────────────────────────────────────────────────
    def test_calibration_apercus_au_moins_deux_fois_plus_larges(self):
        self.controller.currentPage = 3
        widths = {}
        for width, height in SIZES:
            window = self._window(CALIB_QML, width, height)
            preview = window.findChild(QQuickItem, "calibPreviewLeft")
            right = window.findChild(QQuickItem, "calibPreviewRight")
            self.assertIsNotNone(preview)
            widths[width] = preview.width()
            # Deux fois l'ancienne largeur (255 px) dès 1920 px. À 1366 px,
            # panneau de gauche ouvert, le lot T tranche : le résultat reste à
            # côté et tout se voit sans défiler, les aperçus prennent le reste.
            self.assertGreaterEqual(preview.width(), 2 * 255 if width >= 1920 else 360, width)
            self.assertAlmostEqual(preview.width(), right.width(), delta=1)
            # Lot T : le résultat reste à côté à toutes les largeurs (plus de
            # bandeau sous les aperçus), et l'aperçu garde le vrai format des
            # vidéos (4/3 pour les caméras du montage), plus de 16/9 forcé.
            self.assertIsNone(window.findChild(QQuickItem, "calibResultsBand"))
            column = window.findChild(QQuickItem, "calibResultsColumn")
            self.assertTrue(column.isVisible(), width)
            aspect = self.controller.calibration().videoAspect
            self.assertAlmostEqual(aspect, 4 / 3, places=3)
            self.assertAlmostEqual(preview.width() / preview.height(), aspect, delta=0.01)
            bottom = preview.mapToScene(QPointF(0, preview.height())).y()
            self.assertLessEqual(bottom, height + 0.5, f"aperçu entier sans défiler à {width} px")
            self.report[f"calibration {width}x{height}"] = (
                f"{preview.width():.0f} x {preview.height():.0f} (résultats à droite)")
            window.close()
        self.assertGreater(widths[1920], widths[1366])
        self.assertGreater(widths[2560], widths[1920])

    def test_calibration_chemin_de_la_video_sur_une_ligne(self):
        # Recette du 27/10/2026 : le chemin réel de la mire s'étalait sur
        # trois lignes au-dessus de chaque aperçu.
        self.controller.currentPage = 3
        calib = self.controller.calibration()
        saved = calib._left
        calib._left = ("C:/Users/utilisateur/Documents/Projet ARMS Resilience - terrain Madagascar/"
                       "campagne de mesure poisson/video/2026-07-09/"
                       "1_60cm_4deg_petite_mire/LEFT_Runcam6_0004.MP4")
        calib.leftVideoChanged.emit()
        try:
            window = self._window(CALIB_QML, 1366, 768)
            # Lot R : « Détails techniques » est retiré ; la page ne montre
            # que le nom du fichier, sur une ligne, jamais son chemin.
            self.assertIsNone(window.findChild(QQuickItem, "calibPreviewLeftPath"))
            self.assertIsNone(window.findChild(QQuickItem, "calibTechDetailsToggle"))
            label = find_visible(window, "calibPreviewLeftName")
            self.assertIsNotNone(label)
            self.assertEqual(label.property("text"), "LEFT_Runcam6_0004.MP4")
            self.assertEqual(label.property("lineCount"), 1)
            window.close()
        finally:
            calib._left = saved
            calib.leftVideoChanged.emit()

    def test_calibration_a_1366_resultat_a_cote_bouton_d_etape_visible(self):
        # Recette du 27/10/2026 puis lot T : à 1366 px le résultat passait
        # sous les aperçus, le bouton d'étape suivante sous la ligne de
        # flottaison. Il reste à côté, bouton visible sans défiler.
        self.controller.currentPage = 3
        window = self._window(CALIB_QML, 1366, 768)
        self.assertIsNone(window.findChild(QQuickItem, "calibResultsBand"))
        column = window.findChild(QQuickItem, "calibResultsColumn")
        self.assertTrue(column.isVisible(), "à 1366 px les résultats restent à côté")
        button = find_visible(window, "calibrationGoToMeasureButton")
        self.assertIsNotNone(button)
        bottom = button.mapToScene(QPointF(0, button.height())).y()
        self.assertLessEqual(bottom, 768, "le bouton d'étape suivante au-dessus de la ligne de flottaison")
        preview = window.findChild(QQuickItem, "calibPreviewLeft")
        self.assertLess(preview.mapToScene(QPointF(preview.width(), 0)).x(),
                        column.mapToScene(QPointF(0, 0)).x(), "les aperçus à gauche du résultat")
        window.close()


if __name__ == "__main__":
    unittest.main()
