"""Lot T5 : retours du 17/12/2026 sur les vraies vidéos de Madagascar.

1. « Quand on fait play pause, ça zoome et dézoome » : en lecture la vidéo
   brute était posée sur le cadre de l'image d'arrêt redressée ; avec la
   distorsion des caméras du terrain, un même point bougeait de 5 à 8 % de la
   largeur de la vue. La lecture est maintenant redressée par la carte
   graphique avec le calcul de l'image d'arrêt : même cadrage, au pixel.
2. « J'ai vu le chargement, mais au bout de 10 secondes de lag » : la ligne
   d'attente s'affiche d'abord, le travail lourd (construction de la page,
   copie de l'établi) ensuite.
3. La loupe ne couvre jamais le cadre visé ni son étiquette.
4. Les panneaux de Mesure prennent leur place sans mouvement à l'ouverture,
   et leur largeur est retenue.

Le calcul du redressement et le rendu du vrai shader sont vérifiés dans
`test_lot_t5_redressement` (le moteur ne se charge pas avec les modules QML).

Lancement : python -m unittest tests.test_lot_t5
(depuis interface, dépôt dans PYTHONPATH).
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QObject, QPointF, QUrl  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for candidate in (APP_ROOT, APP_ROOT.parent, Path(__file__).resolve().parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import test_measure_dock_layout as dock  # noqa: E402
from src.backend import measure_service as ms  # noqa: E402
from src.controllers import session_controller as sessions_module  # noqa: E402



# ── 1 ter. Contrôleur : repères sans recalage quand la lecture est redressée
class PlaybackControllerTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _raw_window = dock.MeasureDockLayoutTest._raw_window

    SIZE = (1920, 1080)

    def setUp(self):
        self.measure = self.controller.measure()
        # Cartes non triviales (le moteur ne se charge pas avec les modules
        # QML) : n'importe quel recalage qui n'est pas l'identité convient.
        w, h = self.SIZE
        yy, xx = np.indices((h, w), dtype=np.float32)
        cache = {"map1x": xx + 12.0, "map1y": yy + 7.0, "map2x": xx - 9.0, "map2y": yy + 4.0}
        frames = ((-136.0, -219.0, 2564.0, 1442.25), (-536.0, -219.0, 2564.0, 1442.25))
        warps = {True: tuple(float(i + 1) for i in range(ms.WARP_LENGTH)),
                 False: tuple(float(2 * i + 1) for i in range(ms.WARP_LENGTH))}
        self.warps = dict(warps)
        service = self.measure._service
        for name, value in (
            ("playback_warp", lambda left: self.warps[bool(left)]),
            ("calibration_loaded", lambda: True),
            ("left_rect_maps", lambda: (cache["map1x"], cache["map1y"])),
            ("right_rect_maps", lambda: (cache["map2x"], cache["map2y"])),
            ("display_frame", lambda left: frames[0 if left else 1]),
        ):
            patcher = patch.object(service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(setattr, self.measure, "gpuPlayback", False)
        self.addCleanup(setattr, self.measure, "_playing", False)
        self.measure.gpuPlayback = False
        self.measure._invalidate_rect_mapping()

    def test_rendu_logiciel_l_ancienne_lecture_et_son_recalage(self):
        self.assertEqual(self.measure.leftPlaybackWarp, [])
        self.assertFalse(self.measure.playback_rectified())
        self.assertFalse(self.measure.rect_mapping(True).is_identity)
        self.measure._playing = True
        self.assertTrue(self.measure.overlay_remap_active())

    def test_lecture_redressee_les_reperes_restent_dans_le_repere_de_mesure(self):
        token = self.measure.rect_mapping_token()
        self.measure.gpuPlayback = True
        self.assertNotEqual(self.measure.rect_mapping_token(), token, "repères à recalculer")
        self.assertEqual(self.measure.leftPlaybackWarp, list(self.warps[True]))
        self.assertEqual(self.measure.rightPlaybackWarp, list(self.warps[False]))
        self.assertTrue(self.measure.rect_mapping(True).is_identity)
        self.assertTrue(self.measure.rect_mapping(False).is_identity)
        self.measure._playing = True
        self.assertFalse(self.measure.overlay_remap_active())
        point = self.measure.mapRectToDisplay(True, 400.0, 300.0)
        self.assertEqual((point.x(), point.y()), (400.0, 300.0))

    def test_une_camera_hors_modele_et_les_deux_vues_gardent_l_ancienne_lecture(self):
        self.warps[False] = None
        self.measure.gpuPlayback = True
        self.assertEqual(self.measure.leftPlaybackWarp, [])
        self.assertEqual(self.measure.rightPlaybackWarp, [])
        self.assertFalse(self.measure.rect_mapping(True).is_identity)

    VIEW = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 800; height: 600; color: "black"
    MeasureStereoView {
        objectName: "warpView"
        anchors.fill: parent; sideLabel: "Gauche"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 1920; frameHeight: 1080; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: false
        rectifiedReady: true; playing: true
        displayAffine: [0.68, 0.68, 316, 228]
        displayFrame: [-136, -219, 2564, 1442]
        playbackWarp: %s
    }
}
"""

    def _geometry(self, item):
        return tuple(round(float(item.property(k)), 3) for k in ("x", "y", "width", "height"))

    def test_le_lecteur_prend_la_place_de_l_image_d_arret(self):
        window = self._raw_window(self.VIEW % json.dumps(list(self.warps[True])))
        view = window.findChild(QQuickItem, "warpView")
        player = view.findChild(QQuickItem, "stereoVideoPlayer")
        image = view.findChild(QQuickItem, "measureFrameImage")
        self.assertTrue(view.property("playbackRectified"))
        self.assertEqual(self._geometry(player), self._geometry(image))
        for zoom, pan in ((3.0, 40.0), (1.0, 0.0)):
            view.setProperty("viewZoom", zoom)
            view.setProperty("panX", pan)
            QTest.qWait(20)
            self.assertEqual(self._geometry(player), self._geometry(image), f"zoom {zoom}")
        window.close()

    def test_sans_redressement_le_lecteur_reste_sur_le_cadre_de_la_vue(self):
        window = self._raw_window(self.VIEW % "[]")
        view = window.findChild(QQuickItem, "warpView")
        player = view.findChild(QQuickItem, "stereoVideoPlayer")
        self.assertFalse(view.property("playbackRectified"))
        scale = view.property("_viewScale")
        self.assertAlmostEqual(player.width(), 2564 * scale, places=2)
        self.assertAlmostEqual(player.x(), view.property("_extentX"), places=2)
        window.close()

    # ── 3. La loupe ne couvre ni le cadre visé ni son étiquette ─────────
    LOUPE_VIEW = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 800; height: 600; color: "black"
    MeasureStereoView {
        objectName: "loupeView"
        anchors.fill: parent; sideLabel: "Gauche"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 800; frameHeight: 600; fps: 25; absFrame: 0
        placementEnabled: true; interactionEnabled: true
        rectifiedReady: true; playing: false
        fishNumbers: ({ "poisson-7": 7 })
    }
}
"""

    @staticmethod
    def _overlap(a, b) -> bool:
        return a[0] < b[0] + b[2] and a[0] + a[2] > b[0] and a[1] < b[1] + b[3] and a[1] + a[3] > b[1]

    def test_la_loupe_ne_couvre_ni_le_cadre_vise_ni_son_etiquette(self):
        from PySide6.QtGui import QImage

        frame = QImage(800, 600, QImage.Format.Format_RGB888)
        frame.fill(0x204060)
        self.images.set_image("measure_left", frame)
        fish = self.controller.fish()
        before = list(fish._overlay_boxes)
        self.addCleanup(lambda: (setattr(fish, "_overlay_boxes", before), fish.overlayChanged.emit()))
        window = self._raw_window(self.LOUPE_VIEW)
        view = window.findChild(QQuickItem, "loupeView")
        loupe = view.findChild(QQuickItem, "pointLoupe")
        overlay = view.findChild(QQuickItem, "videoOverlayCanvas")
        scale, ox, oy = (view.property(k) for k in ("_viewScale", "_contentOx", "_contentOy"))
        # Cadres donnés à l'écran (x, y, largeur, hauteur), posés en pixels de mesure.
        for on_screen in ((300, 250, 200, 100), (40, 60, 220, 140), (560, 330, 220, 180), (250, 90, 310, 100)):
            sx, sy, sw, sh = on_screen
            fish._overlay_boxes = [{"x1": (sx - ox) / scale, "y1": (sy - oy) / scale,
                                    "x2": (sx + sw - ox) / scale, "y2": (sy + sh - oy) / scale,
                                    "speciesName": "Sebastes melanops",
                                    # Lot U : un poisson enregistré porte
                                    # toujours son numéro sur son cadre.
                                    "savedAnnId": "poisson-7",
                                    "identificationSource": "fishial", "trackId": 7}]
            fish.overlayChanged.emit()
            x, y = sx + sw / 2, sy + sh / 2
            QTest.mouseMove(window, view.mapToScene(QPointF(x - 3, y - 3)).toPoint())
            QTest.mouseMove(window, view.mapToScene(QPointF(x, y)).toPoint())
            QTest.qWait(150)
            self.assertTrue(loupe.isVisible(), on_screen)
            rect = (loupe.x(), loupe.y(), loupe.width(), loupe.height())
            self.assertFalse(self._overlap(rect, on_screen), f"loupe {rect} sur le cadre {on_screen}")
            labels = overlay.property("paintedLabels")
            labels = labels.toVariant() if hasattr(labels, "toVariant") else labels
            self.assertTrue(labels, "l'étiquette du cadre est peinte")
            for label in labels:
                lrect = (label["x"], label["y"], label["w"], label["h"])
                self.assertFalse(self._overlap(rect, lrect), f"loupe {rect} sur l'étiquette {label}")
            # Entière dans la vue, jamais sur le point visé.
            self.assertGreaterEqual(rect[0], 0)
            self.assertGreaterEqual(rect[1], 0)
            self.assertLessEqual(rect[0] + rect[2], view.width())
            self.assertLessEqual(rect[1] + rect[3], view.height())
            self.assertFalse(self._overlap(rect, (x, y, 0.01, 0.01)))
        window.close()


# ── 2 et 4. La ligne d'attente d'abord ; panneaux posés sans mouvement ─────
class MeasureEntryOrderTest(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        import test_video_layout_qml as vl

        cls.vl = vl
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        cls.qml_main = vl.APP_ROOT / "qml" / "Main.qml"

    @classmethod
    def tearDownClass(cls):
        cls.vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def _main(self, page: int, width: int = 1920, height: int = 1080):
        self.controller.currentPage = page
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.qml_main)))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.setProperty("visibility", 2)
        window.setWidth(width)
        window.setHeight(height)
        window.show()
        QTest.qWait(400)
        return window

    def test_premiere_visite_la_ligne_d_attente_avant_la_page(self):
        window = self._main(3)
        loader = window.findChild(QObject, "measurePageLoader")
        waiting = window.findChild(QQuickItem, "measurePageOpening")
        self.assertIsNone(loader.property("item"))
        self.assertFalse(waiting.isVisible())
        self.controller.currentPage = 4
        # Le clic rend la main : la ligne d'attente est là, la page (0,4 à 1 s
        # de construction) n'est pas encore construite.
        self.assertTrue(waiting.isVisible(), "ligne d'attente dès le clic")
        self.assertIsNone(loader.property("item"), "page construite avant tout affichage")
        line = waiting.findChild(QQuickItem, "progressLineText")
        self.assertTrue(str(line.property("text")).strip())
        for _ in range(200):
            if loader.property("item") is not None:
                break
            QTest.qWait(10)
        self.assertIsNotNone(loader.property("item"), "page construite après l'affichage")
        self.assertFalse(waiting.isVisible())
        # Visites suivantes : la page est gardée, plus d'attente.
        self.controller.currentPage = 3
        self.controller.currentPage = 4
        self.assertFalse(waiting.isVisible())
        self.assertIsNotNone(loader.property("item"))

    def test_a_l_ouverture_les_panneaux_sont_poses_sans_mouvement(self):
        window = self._main(3, 1366, 768)
        loader = window.findChild(QObject, "measurePageLoader")
        self.controller.currentPage = 4
        for _ in range(200):
            if loader.property("item") is not None:
                break
            QTest.qWait(10)
        # Dès la première image de la page : fiche et registre en place, à
        # leur taille finale (le panneau de la fiche s'ouvrait à 280 px puis
        # se refermait en 240 ms, bande vide à droite tant que l'écran
        # chargeait). Lot U : une seule mise en page, plus de panneau latéral.
        self.assertIsNone(window.findChild(QQuickItem, "measurementWorkflowPane"))
        rail = window.findChild(QQuickItem, "measureFicheRail")
        video = window.findChild(QQuickItem, "measurementVideoPane")
        dock_item = window.findChild(QQuickItem, "measureDock")
        left = window.findChild(QQuickItem, "leftStereoView")
        QTest.qWait(1)
        first = (rail.width(), video.width(), dock_item.height(), left.width(), left.height())
        QTest.qWait(600)
        self.assertEqual((rail.width(), video.width(), dock_item.height(), left.width(), left.height()), first,
                         "aucun mouvement après l'ouverture")
        self.assertGreater(rail.width(), 0.0)
        self.assertAlmostEqual(left.width() * 2 + rail.width(), video.width(), delta=4.0)


class LoadingPaintedFirstTest(unittest.TestCase):
    """La bascule d'établi attend l'affichage réel de l'état « chargement »."""

    class _Window(QObject):
        from PySide6.QtCore import Signal as _Signal

        frameSwapped = _Signal()

        def __init__(self):
            super().__init__()
            self.updates = 0

        def isExposed(self):
            return True

        def requestUpdate(self):
            self.updates += 1

    def _controller(self):
        ctrl = sessions_module.SessionController.__new__(sessions_module.SessionController)
        QObject.__init__(ctrl)
        ctrl._paint_gen = 0
        ctrl._paint_work = None
        ctrl._paint_frames = 0
        ctrl._paint_window = None
        return ctrl

    def setUp(self):
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])

    def test_le_travail_attend_deux_images_presentees(self):
        ctrl, window, done = self._controller(), self._Window(), []
        with patch.object(sessions_module, "_exposed_quick_window", lambda: window):
            ctrl._after_loading_painted(lambda: done.append(True))
        self.assertEqual(window.updates, 1, "une image est demandée")
        # Un délai fixe (40 ms) ne déclenche plus rien : seules les images comptent.
        QTest.qWait(sessions_module.LOADING_FIRST_PAINT_MS * 3)
        self.assertEqual(done, [], "travail parti avant l'affichage")
        window.frameSwapped.emit()
        self.assertEqual(done, [], "la première image peut dater d'avant le changement")
        window.frameSwapped.emit()
        self.assertEqual(done, [True])
        window.frameSwapped.emit()
        self.assertEqual(done, [True], "une seule fois")

    def test_sans_fenetre_le_delai_fixe_reste_la_regle(self):
        ctrl, done = self._controller(), []
        with patch.object(sessions_module, "_exposed_quick_window", lambda: None):
            ctrl._after_loading_painted(lambda: done.append(True))
        self.assertEqual(done, [])
        QTest.qWait(sessions_module.LOADING_FIRST_PAINT_MS * 4)
        self.assertEqual(done, [True])

    def test_fenetre_muette_le_travail_part_au_delai_de_garde(self):
        ctrl, window, done = self._controller(), self._Window(), []
        with patch.object(sessions_module, "_exposed_quick_window", lambda: window):
            ctrl._after_loading_painted(lambda: done.append(True))
        QTest.qWait(sessions_module.LOADING_PAINT_TIMEOUT_MS + 200)
        self.assertEqual(done, [True])


if __name__ == "__main__":
    unittest.main()
