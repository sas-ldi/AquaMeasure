"""Lot U, équipe A : la page Mesure, ses vues et sa lecture (17/12/2026).

Retours de Thomas sur les vidéos de Madagascar, tenus ici par des invariants :

1. Une seule mise en page de 1280 à 2560 : vues côte à côte, lecture, registre
   dessous, fiche à droite. Plus de rails ni de panneaux repliables.
2. « Pouvoir bouger la colonne droite, pareil pour la section en bas » : deux
   poignées, tailles retenues (`Settings.panelWidth`), jamais réécrites par un
   changement de fenêtre.
3. E21, « quand on fait play pause, ça zoome et dézoome » : zoom, position et
   rectangle de l'image identiques avant et après lecture puis pause, à 100 %
   et à 337 %, vues liées et séparées, avec et sans redressement par la carte
   graphique ; le rectangle des vues ne dépend plus du message du bas ; Espace
   bascule la lecture d'où que soit le clavier, hors champ de texte ; pas de
   lecture pendant le calcul d'un trajet (DP9).
4. Le numéro de chaque poisson enregistré est toujours sur son cadre ; la
   loupe se range dans le coin opposé au pointeur ; le voile hors zone
   mesurable n'apparaît que pointeur hors zone.
5. Clic gauche sur un cadre : choisir. Clic dans le vide ou Échap : lâcher le
   poisson enregistré, sans poser de point.
6. La piste du poisson choisi est sur la barre de lecture, avec la bande du
   suivi ouvert ; le calcul du trajet se montre par la ligne d'attente commune
   et « Arrêter » ; plus de bandeau sur l'image, plus de reprise au clic.

Lancement : python -m unittest tests.test_lot_u_page
(depuis interface, dépôt dans PYTHONPATH).
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QObject, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for candidate in (APP_ROOT, APP_ROOT.parent, Path(__file__).resolve().parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import test_measure_dock_layout as dock  # noqa: E402
from src.backend import measure_service as ms  # noqa: E402
from src.controllers import settings_controller as settings_module  # noqa: E402
from test_video_layout_qml import CHROME  # noqa: E402

SIZES = ((1280, 720), (1366, 768), (1920, 1080), (2560, 1440))
QML = APP_ROOT / "qml"
FICHE_KEY = "measure.ficheWidth"
REGISTRY_KEY = "measure.registryHeight"

# La page dans sa coque, avec un « message du bas » de hauteur réglable : il
# raccourcit la page comme le fait la ligne de message de la fenêtre.
SHELL_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    %s
    SidePanelSplitShell {
        objectName: "shell"
        anchors.fill: parent
        collapsibleSettings: true
        Item { objectName: "content"; anchors.fill: parent }
    }
}
"""

PAGE_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { id: win; width: %d; height: %d; color: Theme.bg
    property real messageHeight: 0
    %s
    Loader {
        objectName: "pageLoader"
        anchors.top: bar.bottom; anchors.left: parent.left
        anchors.right: parent.right; anchors.bottom: parent.bottom
        anchors.bottomMargin: win.messageHeight
        sourceComponent: SidePanelSplitShell {
            collapsibleSettings: true
            MeasurePage { objectName: "measurePage"; anchors.fill: parent }
        }
    }
}
"""

VIEW_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 800; height: 600; color: "black"
    MeasureStereoView {
        objectName: "view"
        anchors.fill: parent; sideLabel: "Gauche"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 800; frameHeight: 600; fps: 25; absFrame: 0
        placementEnabled: %s; interactionEnabled: true
        rectifiedReady: true; playing: false
        %s
    }
}
"""

BAR_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 1000; height: 120; color: Theme.bg
    VideoTransportBar {
        objectName: "bar"
        width: parent.width
        frameIndex: 600; frameCount: 1001; fps: 60
        laneShown: true
        laneLabel: "N° 1"
        laneEvents: [{ id: "a", start: 100, end: 100 }, { id: "b", start: 200, end: 400 }]
        followStart: %d
        busyText: "%s"
        busyValue: 0.64
        busyCancelText: "Arrêter"
    }
}
"""


def scene_rect(item):
    p = item.mapToScene(QPointF(0, 0))
    return tuple(round(v, 2) for v in (p.x(), p.y(), item.width(), item.height()))


def center(item, fx=0.5, fy=0.5):
    return item.mapToScene(QPointF(item.width() * fx, item.height() * fy)).toPoint()


class Base(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _raw_window = dock.MeasureDockLayoutTest._raw_window
    _eval = dock.MeasureDockLayoutTest._eval

    def setUp(self):
        self.controller.currentPage = 4
        self.measure = self.controller.measure()
        self.fish = self.controller.fish()
        self.data = self.controller.data()
        self.settings = self.controller.settings()
        self.settings._panel_widths.pop(FICHE_KEY, None)
        self.settings._panel_widths.pop(REGISTRY_KEY, None)
        self.addCleanup(self._calm)

    def _calm(self):
        if self.measure.playing:
            self.measure.togglePlay()
        self.set_follow("")
        self.set_fish()

    def set_follow(self, state):
        """« », « ouvert » ou « calcul », posé sur la machine du contrôleur."""
        self.fish._graze_state = {"": "idle", "ouvert": "marked", "calcul": "tracking"}[state]
        self.fish._assist_state = "running" if state == "calcul" else "idle"
        self.fish.grazingWorkflowChanged.emit()
        self.fish.assistChanged.emit()
        QTest.qWait(60)

    def set_fish(self, ann="", draft=False, dirty=False, box=-1):
        """Poisson choisi : enregistré (`ann`), nouveau (`draft`), modifié (`dirty`)."""
        self.data._selected_ann_id = ann
        self.data._draft_active = draft
        self.data._row_dirty = dirty
        self.data._selected_box_index = box
        for signal in (self.data.selectedAnnIdChanged, self.data.draftChanged,
                       self.data.registryRowDirtyChanged, self.data.selectedBoxIndexChanged):
            signal.emit()
        QTest.qWait(60)
        self.fish._overlay_boxes = []
        self.fish.overlayChanged.emit()

    def page(self, width, height):
        window = self._raw_window(PAGE_QML % (width, height, CHROME))
        self._eval(window, "Theme.measureDockHidden = false; Theme.measureRegistryDrawerOpen = true; true")
        QTest.qWait(700)
        page = window.findChild(QQuickItem, "measurePage")
        self.assertIsNotNone(page)
        return window, page

    def find(self, window, name):
        item = window.findChild(QQuickItem, name)
        self.assertIsNotNone(item, name)
        return item

    def drag(self, window, start, delta):
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        steps = 6
        for i in range(1, steps + 1):
            QTest.mouseMove(window, QPoint(start.x() + delta.x() * i // steps,
                                           start.y() + delta.y() * i // steps))
            QTest.qWait(10)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + delta)
        QTest.qWait(350)


# ── 1 et 2. Une mise en page, deux poignées ──────────────────────────────────
class LayoutTest(Base):
    def test_la_page_ne_glisse_pas_dans_son_enveloppe(self):
        """Défaut relevé à l'assemblage : au premier « Enregistrer », toute la
        page glissait de la largeur du filet latéral. Ce filet dépendait de
        `railInContent`, que la page pose après la création de son
        enveloppe : le SplitView gardait l'ancienne épaisseur jusqu'à sa
        mise en page suivante. Casse volontaire : rendre l'épaisseur du filet
        à `railInContent`."""
        window = self._raw_window(SHELL_QML % (1366, 768, CHROME))
        QTest.qWait(400)
        shell = self.find(window, "shell")
        content = self.find(window, "content")
        stack, handle = [shell], None
        while stack and handle is None:
            current = stack.pop()
            handle = current if current.objectName() == "sidePanelHandle" else None
            stack.extend(current.childItems())
        self.assertIsNotNone(handle)

        def left_edge():
            return content.mapToItem(shell, QPointF(0, 0)).x()

        # L'enveloppe seule : son rail de 44 px, sans filet de SplitView.
        self.assertFalse(shell.property("railInContent"))
        self.assertEqual(handle.width(), 0)
        self.assertEqual(left_edge(), self._eval(window, "Theme.railWidth"))
        # La page arrive et dessine son rail elle-même : elle est au bord, tout
        # de suite, et n'en bouge plus quand le SplitView refait sa mise en page.
        shell.setProperty("railInContent", True)
        QTest.qWait(150)
        seen = [left_edge()]
        for width in (1367, 1500, 1366):
            window.setWidth(width)
            QTest.qWait(250)
            seen.append(left_edge())
        self.assertEqual(seen, [0, 0, 0, 0], "la page a glissé")
        self.assertEqual(handle.width(), 0, "aucun filet latéral dans l'enveloppe de Mesure")
        self.assertAlmostEqual(content.width(), shell.width(), delta=0.5)
        window.close()
        # Dans la page réelle : posée au bord de son enveloppe dès l'ouverture.
        window, _page = self.page(1366, 768)
        pane = self.find(window, "measurementVideoPane")
        self.assertEqual(pane.mapToScene(QPointF(0, 0)).x(), 0)
        window.close()

    def test_une_seule_mise_en_page_de_1280_a_2560(self):
        for width, height in SIZES:
            window, page = self.page(width, height)
            for gone in ("measureLeftRail", "measureRightRail", "measurementRegistryPane",
                         "measurementWorkflowPane", "measureSecondaryStrip", "measureFollowBanner"):
                self.assertIsNone(window.findChild(QQuickItem, gone), (gone, width))
            left, right = self.find(window, "leftStereoView"), self.find(window, "rightStereoView")
            rail = self.find(window, "measureFicheRail")
            registry = self.find(window, "measureDock")
            bar = self.find(window, "measureTransportLine")
            lv, rv, fr, rg, tb = (scene_rect(i) for i in (left, right, rail, registry, bar))
            scale = self._eval(window, "Theme.uiScale")
            self.assertTrue(rail.isVisible() and registry.isVisible() and bar.isVisible(), width)
            # Vues côte à côte, au format de la vidéo, au moins 320 px chacune.
            self.assertGreaterEqual(lv[2], 320 * scale - 1, (width, lv))
            self.assertAlmostEqual(lv[2] / lv[3], 16 / 9, delta=0.02)
            self.assertEqual(lv[2:], rv[2:], width)
            self.assertLessEqual(lv[0] + lv[2], rv[0] + 0.5, "les vues ne se recouvrent pas")
            # Fiche à droite sur toute la hauteur, registre sous la lecture.
            self.assertAlmostEqual(fr[0] + fr[2], width, delta=1)
            self.assertLessEqual(rv[0] + rv[2], fr[0] + 0.5, (width, rv, fr))
            self.assertLessEqual(lv[1] + lv[3], tb[1] + 0.5, width)
            self.assertLessEqual(tb[1] + tb[3], rg[1] + 0.5, width)
            self.assertAlmostEqual(rg[1] + rg[3], height, delta=1)
            self.assertGreaterEqual(rg[3], page.property("minPanel") - 1, (width, rg))
            self.assertLessEqual(rg[0] + rg[2], fr[0] + 0.5, width)
            # Largeur par défaut : resserrée sous 1560 px, pleine au-delà.
            wanted = "Theme.measureFicheRailWidth" if width >= 1560 else "Theme.measureFicheRailNarrowWidth"
            self.assertAlmostEqual(fr[2], self._eval(window, "Theme.sz(%s)" % wanted), delta=1)
            window.close()

    def test_la_poignee_de_la_fiche_tire_sa_largeur_et_la_retient(self):
        window, page = self.page(1920, 1080)
        rail = self.find(window, "measureFicheRail")
        handle = self.find(window, "measureFicheHandle")
        scale = self._eval(window, "Theme.uiScale")
        before = rail.width()
        left_before = self.find(window, "leftStereoView").width()
        self.drag(window, center(handle), QPoint(-100, 0))
        self.assertAlmostEqual(rail.width(), before + 100, delta=2)
        self.assertLess(self.find(window, "leftStereoView").width(), left_before, "les vues cèdent la place")
        self.assertEqual(self.settings.panelWidth(FICHE_KEY, 0), round(rail.width() / scale))
        # Bornes : jamais sous la largeur minimale, jamais au point de
        # laisser moins de 320 px à une vue.
        self.drag(window, center(handle), QPoint(900, 0))
        self.assertAlmostEqual(rail.width(), page.property("ficheMinWidth"), delta=1)
        self.drag(window, center(handle), QPoint(-1500, 0))
        self.assertAlmostEqual(rail.width(), page.property("ficheMaxWidth"), delta=1)
        self.assertGreaterEqual(self.find(window, "leftStereoView").width(), 320 * scale - 1)
        kept = self.settings.panelWidth(FICHE_KEY, 0)
        # La poignée commune se voit et se prend : filet et grip au repos,
        # prise de 8 px au moins.
        self.assertGreaterEqual(handle.property("grabExtent"), 8)
        for part in ("splitHandleLine", "splitHandleGrip"):
            self.assertTrue(next(c for c in handle.childItems() if c.objectName() == part).isVisible(), part)
        self.assertEqual(handle.property("tip"), "Largeur de la fiche")
        window.close()
        # Relancée, la page retrouve la largeur ; une fenêtre plus étroite la
        # borne à l'affichage sans réécrire ce qui est retenu.
        window, page = self.page(1920, 1080)
        self.assertAlmostEqual(self.find(window, "measureFicheRail").width(), kept * scale, delta=2)
        window.close()
        window, page = self.page(1280, 720)
        self.assertLessEqual(self.find(window, "measureFicheRail").width(), page.property("ficheMaxWidth") + 1)
        self.assertGreaterEqual(self.find(window, "leftStereoView").width(), 320 - 1)
        self.assertEqual(self.settings.panelWidth(FICHE_KEY, 0), kept, "valeur retenue jamais réécrite")
        # Double-clic sur la poignée : la largeur par défaut, et plus rien de retenu.
        handle = self.find(window, "measureFicheHandle")
        QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, center(handle))
        QTest.qWait(300)
        self.assertEqual(self.settings.panelWidth(FICHE_KEY, 0), 0)
        self.assertAlmostEqual(self.find(window, "measureFicheRail").width(),
                               self._eval(window, "Theme.sz(Theme.measureFicheRailNarrowWidth)"), delta=1)
        window.close()

    def test_la_poignee_du_registre_tire_sa_hauteur_et_la_retient(self):
        window, page = self.page(1920, 1080)
        registry = self.find(window, "measureDock")
        handle = self.find(window, "measureRegistryHandle")
        left = self.find(window, "leftStereoView")
        scale = self._eval(window, "Theme.uiScale")
        before, view_before = registry.height(), left.height()
        self.drag(window, center(handle), QPoint(0, -120))
        self.assertAlmostEqual(registry.height(), before + 120, delta=3)
        self.assertLess(left.height(), view_before, "les vues rétrécissent")
        self.assertAlmostEqual(left.width() / left.height(), 16 / 9, delta=0.02, msg="en gardant leur format")
        right = self.find(window, "rightStereoView")
        frame = self.find(window, "measureViewsFrame")
        gap = (frame.width() - left.width() - right.width()) / 2
        self.assertAlmostEqual(left.x(), gap - self._eval(window, "Theme.measureViewGap") / 2, delta=2,
                               msg="centrées")
        self.assertEqual(self.settings.panelWidth(REGISTRY_KEY, 0), round(registry.height() / scale))
        kept = self.settings.panelWidth(REGISTRY_KEY, 0)
        # Borne haute : les vues gardent leur hauteur minimale.
        self.drag(window, center(handle), QPoint(0, -2000))
        self.assertGreaterEqual(self.find(window, "measureViewsFrame").height(), page.property("minPanel") - 1)
        # Tiré tout en bas : le registre se replie sur sa barre, et ce repli
        # n'efface pas la hauteur retenue.
        tall = self.settings.panelWidth(REGISTRY_KEY, 0)
        self.drag(window, center(handle), QPoint(0, 2000))
        self.assertFalse(page.property("drawerOpen"))
        self.assertAlmostEqual(registry.height(), self._eval(window, "Theme.measureDrawerHeadH"), delta=2)
        self.assertEqual(self.settings.panelWidth(REGISTRY_KEY, 0), tall)
        self.assertGreater(tall, kept)
        # Tiré vers le haut, il se rouvre.
        self.drag(window, center(handle), QPoint(0, -300))
        self.assertTrue(page.property("drawerOpen"))
        self.assertGreater(registry.height(), page.property("minPanel") - 1)
        # Double-clic : la hauteur par défaut, celle que les vues laissent.
        self.assertGreaterEqual(handle.property("grabExtent"), 8)
        for part in ("splitHandleLine", "splitHandleGrip"):
            self.assertTrue(next(c for c in handle.childItems() if c.objectName() == part).isVisible(), part)
        QTest.qWait(600)
        QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, center(handle))
        QTest.qWait(500)
        self.assertEqual(self.settings.panelWidth(REGISTRY_KEY, 0), 0)
        self.assertAlmostEqual(registry.height(), before, delta=3)
        self.assertAlmostEqual(left.height(), view_before, delta=3)
        window.close()

    def test_une_taille_refusee_par_les_reglages_n_est_pas_retenue(self):
        self.assertEqual(self.settings.panelSizeMin, settings_module.PANEL_WIDTH_MIN)
        self.settings.setPanelWidth(REGISTRY_KEY, settings_module.PANEL_WIDTH_MIN - 1)
        self.assertEqual(self.settings.panelWidth(REGISTRY_KEY, 0), 0)
        self.settings.setPanelWidth(REGISTRY_KEY, settings_module.PANEL_WIDTH_MIN)
        self.assertEqual(self.settings.panelWidth(REGISTRY_KEY, 0), settings_module.PANEL_WIDTH_MIN)

    def test_videos_en_grand_masque_fiche_et_registre(self):
        window, page = self.page(1366, 768)
        left = self.find(window, "leftStereoView")
        small = left.width()
        self._eval(window, "Theme.measureDockHidden = true; true")
        QTest.qWait(600)
        self.assertFalse(self.find(window, "measureFicheRail").isVisible())
        self.assertFalse(self.find(window, "measureDock").isVisible())
        self.assertGreater(left.width(), small)
        self._eval(window, "Theme.measureDockHidden = false; true")
        QTest.qWait(600)
        self.assertAlmostEqual(left.width(), small, delta=1)
        window.close()


# ── 3. E21 : lecture et pause au même cadrage ───────────────────────────────
class PlaybackFramingTest(Base):
    def setUp(self):
        super().setUp()
        w, h = 1920, 1080
        yy, xx = np.indices((h, w), dtype=np.float32)
        cache = {"map1x": xx + 12.0, "map1y": yy + 7.0, "map2x": xx - 9.0, "map2y": yy + 4.0}
        frames = ((-136.0, -219.0, 2564.0, 1442.25), (-536.0, -219.0, 2564.0, 1442.25))
        self.warps = {True: tuple(float(i + 1) for i in range(ms.WARP_LENGTH)),
                      False: tuple(float(2 * i + 1) for i in range(ms.WARP_LENGTH))}
        service = self.measure._service
        for target, name, value in (
            (service, "playback_warp", lambda left: self.warps[bool(left)]),
            (service, "calibration_loaded", lambda: True),
            (service, "left_rect_maps", lambda: (cache["map1x"], cache["map1y"])),
            (service, "right_rect_maps", lambda: (cache["map2x"], cache["map2y"])),
            (service, "display_frame", lambda left: frames[0 if left else 1]),
            (self.measure, "_request_display", lambda index: None),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self._after)
        self.measure._invalidate_rect_mapping()

    def _after(self):
        if self.measure.playing:
            self.measure.togglePlay()
        self.measure._frames_ready = False
        self.measure.previewTickChanged.emit()

    def _ready(self):
        self.measure._frames_ready = True
        self.measure.previewTickChanged.emit()
        QTest.qWait(60)

    def _framing(self, window):
        out = {}
        for side in ("left", "right"):
            view = self.find(window, side + "StereoView")
            image = view.findChild(QQuickItem, "measureFrameImage")
            out[side] = (round(view.property("viewZoom"), 6), round(view.property("panX"), 3),
                         round(view.property("panY"), 3), scene_rect(image), scene_rect(view))
        return out

    def test_cadrage_identique_avant_et_apres_lecture_puis_pause(self):
        """Casse volontaire : un `goHome()` au changement de `playing` dans la
        vue, ou un lecteur posé ailleurs que sur l'image d'arrêt."""
        for redresse in (True, False):
            window, page = self.page(1366, 768)
            # La page pose gpuPlayback d'après le rendu ; l'essai le force.
            self.measure.gpuPlayback = redresse
            self.assertEqual(len(self.measure.leftPlaybackWarp), ms.WARP_LENGTH if redresse else 0)
            self._ready()
            left, right = self.find(window, "leftStereoView"), self.find(window, "rightStereoView")
            for zoom, linked in ((1.0, True), (3.37, True), (3.37, False)):
                page.setProperty("linkStereoViews", linked)
                left.goHome() if hasattr(left, "goHome") else self._eval(window, "true")
                self._zoom(left, zoom)
                if not linked:
                    self._zoom(right, 0.6)
                QTest.qWait(80)
                label = (redresse, zoom, linked)
                if zoom > 1:
                    self.assertEqual(left.property("zoomPercentText").replace(" ", " "), "337 %", label)
                before = self._framing(window)
                self.measure.togglePlay()
                QTest.qWait(120)
                self.assertTrue(self.measure.playing)
                during = self._framing(window)
                self.assertEqual(during, before, label)
                for view in (left, right):
                    player = view.findChild(QQuickItem, "stereoVideoPlayer")
                    image = view.findChild(QQuickItem, "measureFrameImage")
                    if redresse:
                        # La vidéo redressée occupe la place exacte de l'image d'arrêt.
                        self.assertTrue(player.isVisible(), label)
                        self.assertEqual(scene_rect(player), scene_rect(image), label)
                    else:
                        # Sans redressement : l'image d'arrêt reste à l'écran,
                        # jamais la vidéo brute posée sur un autre cadre.
                        self.assertTrue(self.measure.framePlayback, label)
                        self.assertTrue(image.isVisible(), label)
                        self.assertFalse(player.isVisible(), label)
                self.measure.togglePlay()
                self._ready()
                self.assertEqual(self._framing(window), before, label)
            page.setProperty("linkStereoViews", True)
            window.close()

    def _zoom(self, view, percent):
        from PySide6.QtCore import QMetaObject, Q_ARG

        QMetaObject.invokeMethod(view, "goHome")
        if percent != 1.0:
            QMetaObject.invokeMethod(view, "zoomAt", Q_ARG("QVariant", percent),
                                     Q_ARG("QVariant", view.width() * 0.4),
                                     Q_ARG("QVariant", view.height() * 0.55))

    def test_le_message_du_bas_ne_deplace_pas_les_vues(self):
        """Cause mesurée d'E21 le 17/12/2026 : la vue passait de 544 à 452 px
        de haut quand un message s'affichait, puis revenait à la pause.
        Casse volontaire : `stableHeight` ramené à `root.height`."""
        for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
            window, page = self.page(width, height)
            # Registre à une hauteur choisie à la main : c'est là que la
            # page, raccourcie par le message, prenait la place aux vues.
            page.setProperty("registryWanted", page.property("registryOpenHeight"))
            QTest.qWait(200)
            before = self._framing(window)
            registry = self.find(window, "measureDock")
            tall = registry.height()
            window.setProperty("messageHeight", 44)
            QTest.qWait(300)
            self.assertEqual(self._framing(window), before, (width, "message affiché"))
            self.assertAlmostEqual(registry.height(), tall - 44, delta=1, msg="le registre cède la place")
            window.setProperty("messageHeight", 0)
            QTest.qWait(300)
            self.assertEqual(self._framing(window), before, width)
            window.close()

    def test_choisir_un_poisson_ne_deplace_pas_les_vues(self):
        window, page = self.page(1366, 768)
        before = self._framing(window)
        self.data.draftChanged.emit()
        self.data.selectedAnnIdChanged.emit()
        self.data.fishEventsChanged.emit()
        QTest.qWait(200)
        self.assertEqual(self._framing(window), before)
        window.close()

    def test_lecture_image_par_image_quand_la_video_ne_peut_pas_etre_redressee(self):
        """Contrôleur : sans redressement, une prise calibrée se lit par ses
        images d'arrêt ; les repères n'ont rien à recaler et l'image reste
        prête à la pause. Casse volontaire : `_frame_play` jamais levé."""
        self.measure.gpuPlayback = False
        self.measure._frames_ready = True
        asked = []
        with patch.object(self.measure, "_request_display", asked.append):
            self.measure.togglePlay()
            self.assertTrue(self.measure.playing and self.measure.framePlayback)
            self.assertFalse(self.measure.overlay_remap_active())
            import time

            self.measure._frame_play_start = (time.perf_counter() - 1.0, 100)
            self.measure._frame_play_tick()
            fps = self.measure._service.left_fps() or 30.0
            self.assertAlmostEqual(self.measure.frameIndex, 100 + fps, delta=3)
            self.assertEqual(asked[-1], self.measure.frameIndex, "l'image d'arrêt de la position lue")
            self.measure.togglePlay()
        self.assertFalse(self.measure.playing or self.measure.framePlayback)
        self.assertTrue(self.measure._frames_ready, "l'image d'arrêt reste à l'écran à la pause")
        # Redressée : la vidéo joue, aucune lecture image par image.
        self.measure.gpuPlayback = True
        self.measure.togglePlay()
        self.assertTrue(self.measure.playing)
        self.assertFalse(self.measure.framePlayback)
        self.measure.togglePlay()

    def test_a_la_pause_les_deux_lecteurs_sont_a_la_meme_image(self):
        window, page = self.page(1366, 768)
        self.measure.gpuPlayback = True
        self.measure.togglePlay()
        QTest.qWait(60)
        # La lecture a avancé : le lecteur gauche a porté la page à l'image 1234.
        self.measure._frame_index = 1234
        self.measure.frameIndexChanged.emit()
        self.measure.togglePlay()
        QTest.qWait(120)
        for side, wanted in (("left", self.measure.leftAbsFrame), ("right", self.measure.rightAbsFrame)):
            view = self.find(window, side + "StereoView")
            player = view.findChild(QQuickItem, "stereoVideoPlayer")
            self.assertFalse(player.property("playing"), side)
            self.assertEqual(player.property("frame"), wanted, side)
        window.close()


# ── 3 bis. Espace, d'où que soit le clavier ─────────────────────────────────
class SpaceKeyTest(Base):
    def _space(self, window):
        QTest.keyClick(window, Qt.Key_Space)
        QTest.qWait(60)

    def test_espace_bascule_les_deux_lecteurs_depuis_chaque_element(self):
        """Casse volontaire : le raccourci de fenêtre « Space » désactivé."""
        window, page = self.page(1366, 768)
        window.requestActivate()
        QTest.qWait(200)
        holders = []
        for name in ("measureTransportBar", "leftStereoView", "rightStereoView", "compactRegistryPanel",
                     "fishWorkflowPanel", "bigVideosButton", "measureSettingsHeaderButton",
                     "measureCalibrationCombo", "transportPlayButton"):
            item = window.findChild(QQuickItem, name)
            if item is not None:
                holders.append(item)
        # Tout bouton natif de la page qui peut tenir le clavier.
        for item in page.findChildren(QQuickItem):
            if item.inherits("QQuickAbstractButton") and item.isVisible() and item not in holders:
                holders.append(item)
        self.assertGreaterEqual(len(holders), 6)
        left = self.find(window, "leftStereoView").findChild(QQuickItem, "stereoVideoPlayer")
        right = self.find(window, "rightStereoView").findChild(QQuickItem, "stereoVideoPlayer")
        for item in holders:
            item.forceActiveFocus()
            QTest.qWait(30)
            label = item.objectName() or item.metaObject().className()
            self.assertFalse(self.measure.playing, label)
            self._space(window)
            self.assertTrue(self.measure.playing, "Espace lance la lecture depuis " + label)
            self.assertTrue(left.property("playing") and right.property("playing"), label)
            item.forceActiveFocus()
            self._space(window)
            self.assertFalse(self.measure.playing, "Espace met en pause depuis " + label)
            self.assertFalse(left.property("playing") or right.property("playing"), label)
        window.close()

    def test_espace_dans_un_champ_de_texte_reste_un_espace(self):
        window, page = self.page(1366, 768)
        window.requestActivate()
        QTest.qWait(200)
        field = None
        for item in page.findChildren(QQuickItem):
            if item.metaObject().className().startswith("QQuickTextField") or "TextField" in item.metaObject().className():
                if item.isVisible() and item.isEnabled():
                    field = item
                    break
        self.assertIsNotNone(field, "un champ de texte visible (recherche du registre)")
        field.forceActiveFocus()
        QTest.qWait(40)
        self.assertFalse(page.property("_spaceFree"))
        for key in (Qt.Key_A, Qt.Key_Space, Qt.Key_B):
            QTest.keyClick(window, key)
        QTest.qWait(60)
        self.assertFalse(self.measure.playing)
        self.assertEqual(field.property("text"), "a b")
        field.setProperty("text", "")
        window.close()

    def test_pas_de_lecture_pendant_le_calcul_d_un_trajet(self):
        """DP9. Casse volontaire : `requestTogglePlay` sans la garde."""
        window, page = self.page(1366, 768)
        window.requestActivate()
        QTest.qWait(200)
        self.set_follow("calcul")
        if True:
            self.assertEqual(page.property("followState"), "calcul")
            self._space(window)
            self.assertFalse(self.measure.playing, "Espace ne lance pas la lecture")
            button = self.find(window, "transportPlayButton")
            self.assertFalse(button.isEnabled())
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center(button))
            QTest.qWait(60)
            self.assertFalse(self.measure.playing, "le bouton non plus")
            # La ligne d'attente commune le dit, à la place du curseur.
            line = self.find(window, "transportBusyLine")
            self.assertTrue(line.isVisible())
            self.assertIn("Calcul du trajet", line.property("text"))
            self.assertEqual(line.property("cancelText"), "Arrêter")
            self.assertFalse(self.find(window, "transportScrubSlider").isVisible())
            with patch.object(self.fish, "stopAssistedTracking") as stop:
                cancel = line.findChild(QQuickItem, "progressLineCancel")
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center(cancel))
                QTest.qWait(60)
                stop.assert_called_once()
        self.set_follow("")
        self.assertFalse(self.find(window, "transportBusyLine").isVisible())
        self._space(window)
        self.assertTrue(self.measure.playing, "le calcul fini, Espace relance")
        window.close()


# ── 4, 5. Les vues : numéro, loupe, voile, clics ─────────────────────────────
class ViewTest(Base):
    BOXES = [
        {"x1": 100, "y1": 200, "x2": 220, "y2": 280, "speciesName": "chirurgien", "savedAnnId": "a1", "trackId": -1},
        {"x1": 400, "y1": 300, "x2": 520, "y2": 380, "speciesName": "papillon", "savedAnnId": "a2", "trackId": -1},
        {"x1": 600, "y1": 100, "x2": 680, "y2": 150, "clsName": "fish", "trackId": -1},
    ]

    def view(self, placement=False, extra=""):
        self.fish._overlay_boxes = [dict(b) for b in self.BOXES]
        self.fish._focus_box = {"valid": False}
        self.fish.overlayChanged.emit()
        window = self._raw_window(VIEW_QML % ("true" if placement else "false",
                                              'fishNumbers: ({ "a1": 1, "a2": 2 })\n' + extra))
        view = window.findChild(QQuickItem, "view")
        QTest.qWait(120)
        return window, view

    def boxes(self, view):
        """Repose les cadres (un changement de poisson les fait recalculer)
        et vérifie qu'ils sont bien ceux que la vue peint."""
        self.fish._overlay_boxes = [dict(b) for b in self.BOXES]
        self.fish.overlayChanged.emit()
        QTest.qWait(80)
        shown = view.findChild(QQuickItem, "videoOverlayCanvas").property("boxes")
        shown = shown.toVariant() if hasattr(shown, "toVariant") else shown
        self.assertEqual(len(shown), len(self.BOXES))

    def labels(self, view):
        value = view.findChild(QQuickItem, "videoOverlayCanvas").property("paintedLabels")
        value = value.toVariant() if hasattr(value, "toVariant") else value
        return list(value or [])

    def test_le_numero_est_toujours_sur_le_cadre_d_un_poisson_enregistre(self):
        """E15. Casse volontaire : étiquette au survol seulement."""
        window, view = self.view()
        QTest.mouseMove(window, QPoint(790, 590))
        QTest.qWait(120)
        texts = [l["text"] for l in self.labels(view)]
        self.assertEqual(texts, ["1", "2"], "un numéro par poisson enregistré, rien sur le cadre de l'IA")
        # Au survol, le nom s'ajoute au numéro.
        QTest.mouseMove(window, QPoint(160, 240))
        QTest.qWait(150)
        texts = [l["text"] for l in self.labels(view)]
        self.assertIn("1 · chirurgien", texts)
        self.assertIn("2", texts)
        # L'étiquette reste dans la vue et hors du cadre.
        for label in self.labels(view):
            self.assertGreaterEqual(label["x"], 0)
            self.assertLessEqual(label["x"] + label["w"], view.width() + 0.5)
            self.assertGreaterEqual(label["y"], 0)
        window.close()

    def test_la_loupe_se_range_dans_le_coin_oppose_au_pointeur(self):
        """E15. Casse volontaire : la loupe posée au-dessus du pointeur."""
        self.images.set_image("measure_left", self._image())
        window, view = self.view(placement=True)
        loupe = view.findChild(QQuickItem, "pointLoupe")
        self.fish._overlay_boxes = []
        self.fish.overlayChanged.emit()
        QTest.qWait(80)
        for point, corner in ((QPoint(150, 480), (1, 0)), (QPoint(650, 120), (0, 1)),
                              (QPoint(160, 100), (1, 1)), (QPoint(640, 500), (0, 0))):
            QTest.mouseMove(window, point - QPoint(5, 5))
            QTest.mouseMove(window, point)
            QTest.qWait(150)
            self.assertTrue(loupe.isVisible(), point)
            right = loupe.x() + loupe.width() / 2 > view.width() / 2
            bottom = loupe.y() + loupe.height() / 2 > view.height() / 2
            self.assertEqual((int(right), int(bottom)), corner, (point, loupe.x(), loupe.y()))
            # Jamais sur le pointeur ni sur une étiquette.
            self.assertFalse(loupe.x() <= point.x() <= loupe.x() + loupe.width()
                             and loupe.y() <= point.y() <= loupe.y() + loupe.height())
        # Avec des poissons numérotés : jamais sur une étiquette non plus.
        self.fish._overlay_boxes = [dict(b) for b in self.BOXES]
        self.fish.overlayChanged.emit()
        QTest.qWait(80)
        self.assertEqual(len(self.labels(view)), 2)
        for point in (QPoint(150, 480), QPoint(650, 120), QPoint(640, 500), QPoint(300, 60)):
            QTest.mouseMove(window, point - QPoint(5, 5))
            QTest.mouseMove(window, point)
            QTest.qWait(150)
            self.assertTrue(loupe.isVisible(), point)
            for label in self.labels(view):
                apart = (label["x"] >= loupe.x() + loupe.width() or label["x"] + label["w"] <= loupe.x()
                         or label["y"] >= loupe.y() + loupe.height() or label["y"] + label["h"] <= loupe.y())
                self.assertTrue(apart, (point, label))
        window.close()

    def _image(self):
        from PySide6.QtGui import QImage

        image = QImage(800, 600, QImage.Format_RGB888)
        image.fill(Qt.darkCyan)
        return image

    def test_le_voile_hors_zone_mesurable_est_toujours_visible(self):
        """Lot X (décision du 17/12 au soir, qui remplace « seulement pointeur
        hors zone ») : on mesure à gauche et l'on voit tout de suite ce qui
        sort du champ de l'autre caméra. Casse volontaire : voile seulement
        quand le pointeur sort de la zone."""
        window, view = self.view(extra="displayAffine: [0.5, 0.5, 200.0, 150.0]\n"
                                       "displayFrame: [-400.0, -300.0, 1600.0, 1200.0]")
        zone = view.findChild(QQuickItem, "measurableZoneOutline")
        self.assertTrue(zone.isVisible())
        inside = QPoint(int(zone.x() + zone.width() / 2), int(zone.y() + zone.height() / 2))
        QTest.mouseMove(window, inside - QPoint(3, 3))
        QTest.mouseMove(window, inside)
        QTest.qWait(250)
        self.assertTrue(zone.property("veiled"), "pointeur dans la zone : le voile reste")
        self.assertGreater(zone.opacity(), 0.9)
        outside = QPoint(int(zone.x() / 2), int(zone.y() / 2))
        QTest.mouseMove(window, outside)
        QTest.qWait(250)
        self.assertTrue(zone.property("veiled"), "hors zone : le voile dit où l'on peut mesurer")
        self.assertGreater(zone.opacity(), 0.9)
        # Les quatre bandes couvrent ce qui entoure la zone, pas la zone.
        bands = [item for item in zone.childItems() if item.property("color") is not None]
        self.assertEqual(len(bands), 4)
        self.assertTrue(all(band.isVisible() for band in bands))
        from PySide6.QtCore import QMetaObject

        QMetaObject.invokeMethod(view, "handleEscape")
        QTest.qWait(60)
        self.assertTrue(zone.property("veiled"), "Échap ne le retire pas")
        window.close()

    def test_clic_gauche_sur_un_cadre_choisit_le_poisson(self):
        """Décision 7. Casse volontaire : `_clickWouldChoose` toujours faux."""
        window, view = self.view()
        picked = []
        with patch.object(type(self.data), "selectBoxExplicit", lambda _s, index: picked.append(index)), \
                patch.object(self.measure, "placePoint") as place:
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(460, 340))
            QTest.qWait(80)
            self.assertEqual(picked, [1], "le cadre cliqué est choisi")
            self.assertEqual(view.property("chosenBoxIndex"), 1)
            # Le clic droit reste un équivalent.
            QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, QPoint(160, 240))
            QTest.qWait(80)
            self.assertEqual(picked, [1, 0])
            place.assert_not_called()
        window.close()

    def test_clic_dans_le_vide_lache_le_poisson_enregistre_sans_poser_de_point(self):
        """E17. Casse volontaire : le clic dans le vide posé comme un point."""
        window, view = self.view(placement=True)
        placed = []
        view.pointPlaced.connect(lambda x, y: placed.append((x, y)))
        self.set_fish(ann="a1", box=0)
        self.boxes(view)
        with patch.object(type(self.data), "clearSelection") as clear:
            self.assertTrue(view.property("savedChosen"))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(300, 500))
            QTest.qWait(80)
            clear.assert_called_once()
            self.assertEqual(placed, [], "aucun point posé sur le poisson enregistré")
            # Échap fait de même.
            QTest.keyClick(window, Qt.Key_Escape)
            QTest.qWait(60)
            self.assertEqual(clear.call_count, 2)
            # Sur son propre cadre, le clic reste une pose de point (passé le
            # délai du double-clic, qui le cadrerait).
            QTest.qWait(600)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(160, 240))
            QTest.qWait(80)
            self.assertEqual(len(placed), 1)
            self.assertEqual(clear.call_count, 2)
        window.close()

    def test_poisson_nouveau_ou_modifie_le_clic_reste_un_point(self):
        window, view = self.view(placement=True)
        placed = []
        view.pointPlaced.connect(lambda x, y: placed.append((x, y)))
        picked = []
        with patch.object(type(self.data), "selectBoxExplicit", lambda _s, index: picked.append(index)), \
                patch.object(type(self.data), "clearSelection") as clear:
            for state in ({"draft": True}, {"ann": "a1", "dirty": True, "box": 0}):
                self.set_fish(**state)
                self.assertTrue(view.property("pointsOpen"), state)
            self.set_fish(draft=True)
            self.boxes(view)
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(300, 500))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(460, 340))
            QTest.qWait(80)
            self.assertEqual(len(placed), 2, "dans le vide et sur un autre cadre : deux points")
            self.assertEqual(picked, [])
            clear.assert_not_called()
        window.close()

    def test_suivi_ouvert_rien_ne_se_ferme_et_le_message_le_dit(self):
        window, view = self.view()
        self.set_follow("ouvert")
        self.set_fish(ann="a1", box=0)
        self.boxes(view)
        said = []
        with patch.object(type(self.data), "setStatusText", lambda _s, text: said.append(text)), \
                patch.object(type(self.data), "selectBoxExplicit") as pick, \
                patch.object(type(self.data), "clearSelection") as clear:
            self.assertTrue(view.property("followBusy"))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(300, 500))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(460, 340))
            QTest.keyClick(window, Qt.Key_Escape)
            QTest.qWait(80)
            clear.assert_not_called()
            pick.assert_not_called()
            self.assertEqual(said, ["Arrêtez d'abord le suivi en cours."] * 3)
        window.close()

    def test_plus_aucun_clic_sur_un_cadre_ne_relance_une_piste(self):
        """DP2 : la reprise au clic et le bandeau de suivi ont quitté l'écran."""
        view = (QML / "components" / "MeasureStereoView.qml").read_text(encoding="utf-8")
        page = (QML / "pages" / "MeasurePage.qml").read_text(encoding="utf-8")
        for gone in ("resumeAssistFromBox", "assistWaiting", "_resumeBoxGesture"):
            self.assertNotIn(gone, view, gone)
            self.assertNotIn(gone, page, gone)
        for gone in ("measureFollowBanner", "Reprendre le suivi", "Arrêter le suivi", "Interrompre l'analyse"):
            self.assertNotIn(gone, page, gone)

    def test_deux_couleurs_et_trois_tailles_dans_les_fichiers_de_la_page(self):
        """Plus de vert, de rouge ni de couleur par espèce ; 12, 14 et 20 px."""
        for name in ("pages/MeasurePage.qml", "components/MeasureStereoView.qml",
                     "components/VideoOverlayCanvas.qml", "components/VideoTransportBar.qml"):
            text = (QML / name).read_text(encoding="utf-8")
            for gone in ("Theme.ok", "Theme.danger", "speciesTint", "Theme.fzXs", "Theme.fzBase",
                         "Theme.fzLg", "Theme.fzHint", "Theme.fzRead"):
                self.assertNotIn(gone, text, (name, gone))
            # Aucun tiret cadratin dans une chaîne rendue.
            import re

            for rendered in re.findall(r'qsTr\("((?:[^"\\]|\\.)*)"', text):
                self.assertNotIn(chr(0x2014), rendered, name)


# ── 6. Piste du poisson et bande du suivi sur la barre de lecture ───────────
class LaneTest(Base):
    def test_piste_et_bande_du_suivi_a_l_echelle_du_curseur(self):
        """Casse volontaire : la bande calée sur un autre repère que le rail."""
        window = self._raw_window(BAR_QML % (300, ""))
        QTest.qWait(120)
        bar = window.findChild(QQuickItem, "bar")
        slider = bar.findChild(QQuickItem, "transportScrubSlider")
        lane = bar.findChild(QQuickItem, "transportLane")
        self.assertTrue(lane.isVisible())
        events = [i for i in lane.childItems() if i.objectName() == "transportLaneEvent"]
        self.assertEqual(len(events), 2)
        handle = slider.property("handle")
        # Position d'une image sur le rail : celle de la poignée du curseur.
        def x_of(frame):
            span = slider.property("availableWidth") - handle.width()
            return slider.property("leftPadding") + handle.width() / 2 + frame / 1000 * span
        self.assertAlmostEqual(handle.x() + handle.width() / 2, x_of(600), delta=1.5)
        instant = next(e for e in events if not e.property("span"))
        span = next(e for e in events if e.property("span"))
        self.assertAlmostEqual(instant.x() + instant.width() / 2, x_of(100), delta=1)
        self.assertAlmostEqual(span.x(), x_of(200), delta=1)
        self.assertAlmostEqual(span.x() + span.width(), x_of(400), delta=1)
        # Suivi ouvert à l'image 300 : la bande va du départ au curseur, sur
        # la piste et sur le rail.
        for name in ("transportFollowBand", "transportFollowRail"):
            band = bar.findChild(QQuickItem, name)
            self.assertTrue(band.isVisible(), name)
            self.assertAlmostEqual(band.x(), x_of(300), delta=1, msg=name)
            self.assertAlmostEqual(band.x() + band.width(), x_of(600), delta=1, msg=name)
        label = bar.findChild(QQuickItem, "transportLaneLabel")
        self.assertIn("N° 1", label.property("text"))
        # La piste ne recouvre pas le rail : elle est au-dessus.
        self.assertLessEqual(lane.y() + lane.height(), handle.y() + 0.5)
        # Un clic sur un événement y mène.
        got = []
        bar.laneEventActivated.connect(lambda event_id, frame: got.append((event_id, frame)))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, center(span))
        QTest.qWait(60)
        self.assertEqual(got, [("b", 200)])
        window.close()

    def test_sans_suivi_pas_de_bande(self):
        window = self._raw_window(BAR_QML % (-1, ""))
        QTest.qWait(100)
        bar = window.findChild(QQuickItem, "bar")
        self.assertFalse(bar.findChild(QQuickItem, "transportFollowBand").isVisible())
        self.assertFalse(bar.findChild(QQuickItem, "transportFollowRail").isVisible())
        window.close()

    def test_calcul_la_ligne_d_attente_remplace_le_curseur(self):
        window = self._raw_window(BAR_QML % (-1, "Calcul du trajet du poisson 1"))
        QTest.qWait(100)
        bar = window.findChild(QQuickItem, "bar")
        line = bar.findChild(QQuickItem, "transportBusyLine")
        self.assertTrue(line.isVisible())
        self.assertEqual(line.findChild(QQuickItem, "progressLineCount").property("text"), "64 %")
        self.assertEqual(line.findChild(QQuickItem, "progressLineCancel").property("text"), "Arrêter")
        self.assertFalse(bar.findChild(QQuickItem, "transportScrubSlider").isVisible())
        self.assertFalse(bar.findChild(QQuickItem, "transportPlayButton").isEnabled())
        window.close()


if __name__ == "__main__":
    unittest.main()
