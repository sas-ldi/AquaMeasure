"""Écran Mesure complet et lisible à toutes les tailles (recette du 29/11/2026).

Six constats de la recette de bout en bout, chacun gardé ici dans la même pile
que `Main.qml` :

1. la frise des événements du poisson ouvert s'affiche, même quand la bande
   sous les vues était cachée à l'ouverture de la page ;
2. le registre du tiroir ne coupe aucun chiffre (longueur, temps, image,
   numéro) et dit « Non identifiable » d'un poisson NA, « Non identifié »
   d'un poisson à identifier ;
3. à 1366 × 768, la place que les vues laissent reçoit le registre, sans
   réduire les vues, et la vue droite d'une prise 4:3 reste dans la fenêtre ;
4. la loupe × 10 disparaît dès que la vue n'attend plus de point ;
5. un suivi impossible le dit en clair à côté du geste, et « Marquer une
   durée » reste utilisable sans suivi ;
6. (outils et nettoyage : voir `tools/qml_smoke.py`,
   `tools/capture_fish_chain_panel.py` et
   `test_measure_view_navigation_qml.py`).
"""

from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

from PySide6.QtCore import QPointF
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_dock_layout as dock  # noqa: E402

FICHE_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 420; height: 1100
    FishWorkflowPanel { objectName: "fiche"; anchors.fill: parent; docked: true }
}
"""

NARROW_REGISTRY_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 720; height: 420; color: Theme.bg
    CompactRegistryPanel { anchors.fill: parent; dense: true }
}
"""

LOUPE_VIEW_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { id: win; width: 400; height: 300
    property bool waiting: true
    MeasureStereoView {
        objectName: "loupeView"
        width: 400; height: 300; sideLabel: "Droite"; isLeft: false
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
        placementEnabled: win.waiting; interactionEnabled: true
        rectifiedReady: true; playing: false
        displayAffine: [1, 1, 0, 0]
    }
}
"""

SAME_TAKE = "media-mesure-a"
OTHER_TAKE = "media-mesure-b"


def _tree(root):
    stack = [root.contentItem() if not isinstance(root, QQuickItem) else root]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.childItems())


def _named(root, name, visible=True):
    return [it for it in _tree(root) if it.objectName() == name and (not visible or it.isVisible())]


class MesureEcranCompletTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _window = dock.MeasureDockLayoutTest._window
    _raw_window = dock.MeasureDockLayoutTest._raw_window
    _eval = dock.MeasureDockLayoutTest._eval
    _reset_state = dock.MeasureDockLayoutTest._reset_state

    def setUp(self):
        self.controller.currentPage = 4
        self.warnings.clear()
        self.data = self.controller.data()
        self.measure = self.controller.measure()
        self.data.clearSelection()
        self._frames(1920, 1080)

    def tearDown(self):
        self.data.cancelFishDuration()
        self.data.clearSelection()
        self.controller.fish()._set_grazing_workflow("idle", "")
        self._frames(1920, 1080)
        self.app.processEvents()

    # ── outils ───────────────────────────────────────────────────────────
    def _frames(self, width, height):
        service = self.measure._service
        if (service._width, service._height) != (width, height):
            service._width = width
            service._height = height
            self.measure.videoMetaChanged.emit()

    def _fish_with_events(self):
        """Un poisson enregistré, ouvert, avec deux bouchées datées."""
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.models import MediaAsset, SpatialAnnotation
        from src.annodb.projects import get_or_create_project

        media_id = "media-frise-" + uuid.uuid4().hex[:8]
        ann_id = "fish-" + uuid.uuid4().hex[:8]
        fa._ensure_db()
        with session_scope() as session:
            project = get_or_create_project(session, fa.REGISTRY_PROJECT)
            session.flush()
            session.add(MediaAsset(id=media_id, project_id=project.id, media_type="video",
                                   rel_path=f"{media_id}.mp4", width=1920, height=1080,
                                   fps=30.0, frame_count=9000))
            session.flush()
            session.add(SpatialAnnotation(
                id=ann_id, media_id=media_id, frame_index=100, frame_ref="absolute",
                geom_type="bbox", source="manual",
                geometry_json='{"x1": 800, "y1": 400, "x2": 1000, "y2": 520, "units": "px"}',
            ))
        self.data._media_id = media_id
        self.data.loadEventTypes()
        self.data.refreshRegistry()
        row = next(i for i in range(self.data._registry.rowCount())
                   if self.data._registry.row_at(i)["ann_id"] == ann_id)
        self.data.loadRegistryRow(row)
        self.app.processEvents()
        for frame in (120, 300):
            self.measure.frameIndex = self.measure.alignedIndexFromLeftAbs(frame)
            self.app.processEvents()
            self.assertTrue(self.data.markFishInstant("bite"), self.data.statusText)
        self.assertEqual(self.data.selectedFishEventTotal, 2)
        return ann_id

    def _dense_rows(self):
        """Registre dense : longueurs de 5 chiffres, NA, à identifier, autre prise."""
        self.data._media_id = SAME_TAKE
        self.data.mediaIdChanged.emit()
        rows = []
        specs = [
            ("Chromis atripectoralis", 92926.3, SAME_TAKE, 13650),
            ("Acanthurus polyzona", 554.1, OTHER_TAKE, 16740),
            ("", 590.3, SAME_TAKE, 13650),          # à identifier
            ("", 151.0, SAME_TAKE, 21004),          # NA : non identifiable
            ("Naso unicornis", 0.0, SAME_TAKE, 4410),
            ("", 212.4, SAME_TAKE, 5100),           # genre seul : Chromis
            ("", 98.0, SAME_TAKE, 5200),            # famille seule : Acanthuridae
        ]
        higher = {5: {"genus": "Chromis", "family": "Pomacentridae"},
                  6: {"family": "Acanthuridae"}}
        for i, (species, mm, media, frame) in enumerate(specs):
            row = {"ann_id": f"dense-{i}", "frame_index_abs": frame, "media_id": media,
                   "measurement_mm": mm or None, "species": species, "event_tally": []}
            row.update(higher.get(i, {}))
            if i == 3:
                row["identification_status"] = "unidentifiable"
            rows.append(row)
        self.data._registry.set_rows(rows)
        self.data.registryChanged.emit()
        QTest.qWait(200)

    def _assert_numbers_whole(self, window, where):
        cells = 0
        for name in ("denseRegistryNumber", "denseRegistryLength", "denseRegistryFramePill",
                     "denseRegistryFrame"):
            for text in _named(window, name):
                if not text.property("text"):
                    continue
                cells += 1
                self.assertFalse(text.property("truncated"),
                                 f"{where} : « {text.property('text')} » coupé ({name})")
                self.assertLessEqual(text.property("implicitWidth"), text.width() + 0.5,
                                     f"{where} : « {text.property('text')} » déborde ({name})")
        self.assertGreater(cells, 0, where)
        heads = _named(window, "denseRegistryColumns")
        self.assertTrue(heads, where)
        for text in _tree(heads[0]):
            if text.metaObject().className().startswith("QQuickText") and text.isVisible():
                self.assertFalse(text.property("truncated"), f"{where} : en-tête « {text.property('text')} » coupé")
        return cells

    # ── 1. Frise du poisson ouvert ───────────────────────────────────────
    def test_frise_du_poisson_ouvert_apparait_meme_bande_cachee_au_depart(self):
        """Lot U : la frise du poisson choisi est fusionnée sur la barre de
        lecture (piste au-dessus du curseur). Vide à l'ouverture (aucune
        image encore), elle doit venir dès qu'un poisson daté est choisi, et
        son arrivée ne déplace pas les vues."""
        saved = self.measure._frame_count
        self.measure._frame_count = 0
        self.measure.frameCountChanged.emit()
        try:
            window = self._window(1920, 1080)
            self._reset_state(window)
            self.assertIsNone(window.findChild(QQuickItem, "measureSecondaryStrip"))
            lane = window.findChild(QQuickItem, "transportLane")
            self.assertFalse(lane.isVisible())        # rien à montrer sans image
            self.measure._frame_count = saved
            self.measure.frameCountChanged.emit()
            QTest.qWait(200)
            right = window.findChild(QQuickItem, "rightStereoView")
            before = (round(right.x()), round(right.y()), round(right.width()), round(right.height()))
            self._fish_with_events()
            QTest.qWait(300)
            self.assertTrue(lane.isVisible(), "piste du poisson choisi")
            self.assertEqual(lane.property("count"), 2)
            page = window.findChild(QQuickItem, "measurePage")
            self.assertEqual(len(page.property("laneEvents").toVariant()
                                 if hasattr(page.property("laneEvents"), "toVariant")
                                 else page.property("laneEvents")), 2)
            self.assertEqual((round(right.x()), round(right.y()), round(right.width()), round(right.height())),
                             before, "choisir un poisson ne déplace pas les vues")
            # 1366 × 768 : la piste garde toute la largeur du curseur.
            window.setWidth(1366)
            window.setHeight(768)
            QTest.qWait(600)
            self.assertTrue(lane.isVisible(), "piste à 1366")
            slider = window.findChild(QQuickItem, "transportScrubSlider")
            self.assertAlmostEqual(lane.width(), slider.width(), delta=1)
            self.assertGreaterEqual(lane.width(), self._eval(window, "Theme.measureFishStripMinW"), "piste à 1366")
            corner = right.mapToScene(QPointF(right.width(), right.height()))
            self.assertLessEqual(corner.y(), window.height())
            # Rien ne bat : vues et registre restent en place.
            states = set()
            for _ in range(6):
                QTest.qWait(150)
                states.add((round(right.width()), round(right.y()), round(page.property("drawerHeight"))))
            self.assertEqual(len(states), 1, states)
            # Fiche refermée : la piste se vide.
            self.data.clearSelection()
            QTest.qWait(100)
            self.assertEqual(lane.property("count"), 0)
        finally:
            self.measure._frame_count = saved
            self.measure.frameCountChanged.emit()
        window.close()

    # ── 2. Registre : chiffres entiers, mots justes ──────────────────────
    def test_registre_chiffres_entiers_et_mots_d_un_poisson_sans_espece(self):
        self.measure._service._left_fps = 30.0
        self.measure.videoMetaChanged.emit()
        window = None
        try:
            for width, height in ((1280, 720), (1366, 768), (1600, 900), (1920, 1080), (2560, 1440)):
                window = self._window(width, height)
                # Le texte grandit avec la fenêtre, comme dans Main.qml : à
                # 2560 la recette lisait « 151,0 … » dans 104 px fixes.
                self._eval(window, f"Theme.windowWidth = {width}; true")
                self._reset_state(window)
                self._dense_rows()
                QTest.qWait(300)
                where = f"{width}x{height}"
                registry = window.findChild(QQuickItem, "compactRegistryPanel")
                page = window.findChild(QQuickItem, "measurePage")
                # Lot U : une seule mise en page, 1280 × 720 compris.
                self.assertTrue(page.property("dockMode"), where)
                if not page.property("dockMode"):
                    # Lot S : sous le seuil du rail (lot S2 : 1340 px), le
                    # registre est à gauche des vues, en cartes ; mêmes mots,
                    # mêmes chiffres. Replié par défaut : on l'ouvre.
                    self._eval(window, "Theme.measureRegistryPanelState = 0; true")
                    QTest.qWait(400)
                    self.assertFalse(registry.property("dense"), f"{where} : registre en cartes")
                    self.assertGreaterEqual(
                        window.findChild(QQuickItem, "measurementRegistryPane").width(), 239, where)
                    shown = [str(t.property("text")).replace("\u00a0", " ").replace("\u202f", " ")
                             for t in _tree(registry) if t.isVisible() and t.property("text")]
                    self.assertTrue([t for t in shown if "92 926,3 mm" in t], (where, shown))
                    self.assertIn("Non identifié", shown, where)
                    self.assertIn("Non identifiable", shown, where)
                    self.assertNotIn("Poisson non identifié", shown, where)
                    window.close()
                    continue
                self.assertTrue(registry.property("dense"), f"{where} : registre en tableau")
                self._assert_numbers_whole(window, where)
                lengths = [t.property("text") for t in _named(window, "denseRegistryLength")]
                self.assertIn("92 926,3 mm", lengths, where)
                names = [t.property("text") for t in _named(window, "denseRegistryName")]
                self.assertIn("Non identifié", names, where)
                self.assertIn("Non identifiable", names, where)
                self.assertNotIn("Poisson non identifié", names, where)
                # Identifié au genre ou à la famille : son nom latin et le
                # rang retenu dans la colonne Nom latin, comme le bilan
                # (identification_state). Lot U : plus de couleur par espèce,
                # aucune pastille ; le poisson sans espèce se lit en gris.
                self.assertFalse(_named(window, "denseRegistrySwatch", visible=False), where)
                notes = [t.property("text") for t in _named(window, "denseRegistryRankNote")]
                self.assertIn("au genre seulement", notes, where)
                self.assertIn("à la famille seulement", notes, where)
                # Lot X2 : le nom latin vit toujours dans sa colonne ; sans
                # nom commun, « Espèce » reste vide et le nom latin porte la
                # couleur du texte.
                latins = []
                for row in _named(window, "denseRegistryRow"):
                    name = next(t for t in _tree(row) if t.objectName() == "denseRegistryName")
                    latin = next(t for t in _tree(row) if t.objectName() == "denseRegistryLatin")
                    latins.append(latin.property("text"))
                    if latin.property("text") in ("Chromis", "Acanthuridae"):
                        self.assertEqual(name.property("text"), "", where)
                        self.assertEqual(latin.property("color"), self._eval(window, "Theme.text"), where)
                        self.assertTrue(latin.property("font").italic(), where)
                    if name.property("text") in ("Non identifié", "Non identifiable"):
                        self.assertEqual(name.property("color"), self._eval(window, "Theme.textMuted"), where)
                        self.assertFalse(name.property("font").italic(), where)
                        self.assertEqual(latin.property("text"), "", where)
                self.assertIn("Chromis", latins, where)
                self.assertIn("Acanthuridae", latins, where)
                times = [t.property("text") for t in _named(window, "denseRegistryFramePill")]
                self.assertIn("07:35", times, where)
                # Lot U : plus de colonne « Image ». Le poisson d'une autre
                # prise (cadence inconnue ici) garde son numéro d'image, en
                # entier ; ceux de cette prise, leur heure.
                self.assertEqual([t for t in times if t.startswith("image")], ["image 16740"], where)
                self.assertNotIn("autre prise", times, where)
                self.assertFalse(_named(window, "denseRegistryFrame", visible=False), where)
                window.close()
            # Tableau étroit : même règle, le numéro d'image en entier.
            self._eval(window, "Theme.windowWidth = 0; true")
            window = self._raw_window(NARROW_REGISTRY_QML)
            self._dense_rows()
            QTest.qWait(300)
            self._assert_numbers_whole(window, "tableau étroit")
            self.assertFalse(_named(window, "denseRegistryFrame"))
            times = [t.property("text") for t in _named(window, "denseRegistryFramePill")]
            self.assertIn("image 16740", times)
            window.close()
        finally:
            if window is not None:
                self._eval(window, "Theme.windowWidth = 0; true")
            self.measure._service._left_fps = 0.0
            self.measure.videoMetaChanged.emit()

    # ── 3. 1366 × 768 : la place libre reçoit le registre ────────────────
    def _view_widths(self, window):
        left = window.findChild(QQuickItem, "leftStereoView")
        right = window.findChild(QQuickItem, "rightStereoView")
        return left.width(), right

    def test_1366_le_registre_prend_la_place_libre_sans_reduire_les_vues(self):
        """Lot S2 : à 1366 × 768, fiche en rail resserré (240 px), registre en
        tiroir sous les vues. Chaque vue garde au moins 560 px d'image, au
        format de la vidéo (aucune bande) ; le tiroir ouvert ne leur prend
        rien : il occupe la hauteur qu'elles laissent (4:3 : quelques lignes)."""
        for ratio, (fw, fh) in (("16:9", (1920, 1080)), ("4:3", (1440, 1080))):
            self._frames(fw, fh)
            window = self._window(1366, 768)
            self._reset_state(window)
            QTest.qWait(500)
            where = ratio
            page = window.findChild(QQuickItem, "measurePage")
            left = window.findChild(QQuickItem, "leftStereoView")
            right = window.findChild(QQuickItem, "rightStereoView")
            rail = window.findChild(QQuickItem, "measureFicheRail")
            dock_item = window.findChild(QQuickItem, "measureDock")
            registry = window.findChild(QQuickItem, "compactRegistryPanel")
            self.assertTrue(page.property("dockMode"), where)
            narrow = self._eval(window, "Theme.sz(Theme.measureFicheRailNarrowWidth)")
            head = self._eval(window, "Theme.measureDrawerHeadH")
            row_h = self._eval(window, "Theme.measureRegistryRowH")
            self.assertEqual((narrow, head, row_h), (240, 44, 36))
            self.assertAlmostEqual(rail.width(), narrow, delta=1, msg=where)
            self.assertTrue(page.property("drawerOpen"), where)
            self.assertTrue(dock_item.isVisible(), where)
            self.assertTrue(registry.property("dense"), where)
            self.assertFalse(registry.property("collapsed"), where)
            shown_w = left.width()
            for view in (left, right):
                self.assertGreaterEqual(view.width(), 560, (where, view.objectName()))
                self.assertAlmostEqual(view.width() / view.height(), fw / fh, delta=0.02, msg=where)
            self.assertAlmostEqual(left.width(), right.width(), delta=1, msg=where)
            self.assertAlmostEqual(left.y(), right.y(), delta=1, msg=where)
            self.assertGreaterEqual(right.x(), left.x() + left.width() - 1, where)
            # Ouvert, le tiroir a au moins sa barre et une ligne ; en 16:9, la
            # hauteur d'un vrai tableau.
            self.assertGreaterEqual(dock_item.height(), head + row_h, where)
            if ratio == "16:9":
                self.assertGreaterEqual(dock_item.height(), 200, where)
            # Il ne prend rien aux vues : replié, elles gardent leur taille.
            self._eval(window, "Theme.measureRegistryDrawerOpen = false; true")
            QTest.qWait(500)
            self.assertAlmostEqual(left.width(), shown_w, delta=1, msg=where)
            self.assertAlmostEqual(dock_item.height(), head, delta=1, msg=where)
            self._eval(window, "Theme.measureRegistryDrawerOpen = true; true")
            QTest.qWait(500)
            self.assertAlmostEqual(left.width(), shown_w, delta=1, msg=where)
            # La vue droite et le tiroir restent entiers dans la fenêtre,
            # le tiroir sous les vues.
            corner = right.mapToScene(QPointF(right.width(), right.height()))
            self.assertLessEqual(corner.x(), window.width() - rail.width() + 0.5, where)
            bottom = dock_item.mapToScene(QPointF(0, dock_item.height())).y()
            # Au pixel près : la hauteur des vues au format 16:9 est fractionnaire.
            self.assertLessEqual(bottom, window.height() + 1, where)
            self.assertGreaterEqual(dock_item.mapToScene(QPointF(0, 0)).y(), corner.y() - 0.5, where)
            window.close()
        self.assertEqual([w for w in self.warnings if "loop" in w.lower()], [])

    # ── 3 bis. 1600 × 900 : rien ne passe sous le rail de la fiche ───────
    def test_1600_la_colonne_des_vues_ne_deborde_pas_sous_la_fiche(self):
        """Vraie fenêtre du 29/11 : la ligne de lecture (avec la ligne IA)
        demandait 46 px de plus que la colonne ; la mise en page étirait
        toute la colonne, vues comprises, sous le rail de la fiche."""
        for width, height in ((1600, 900), (1920, 1080), (2560, 1440)):
            window = self._window(width, height)
            self._eval(window, f"Theme.windowWidth = {width}; true")
            self._reset_state(window)
            QTest.qWait(400)
            where = f"{width}x{height}"
            rail = window.findChild(QQuickItem, "measureFicheRail")
            rail_x = rail.mapToScene(QPointF(0, 0)).x()
            line = window.findChild(QQuickItem, "measureTransportLine")
            line_right = line.mapToScene(QPointF(line.width(), 0)).x()
            self.assertLessEqual(line_right, rail_x + 0.5, where)
            # Ce que demande la ligne tient dans ce qu'elle a.
            self.assertLessEqual(line.property("implicitWidth"), line.width() + 0.5, where)
            right = window.findChild(QQuickItem, "rightStereoView")
            self.assertLessEqual(right.mapToScene(QPointF(right.width(), 0)).x(), rail_x + 0.5, where)
            self._eval(window, "Theme.windowWidth = 0; true")
            window.close()

    # ── 4. Loupe ─────────────────────────────────────────────────────────
    def test_loupe_cachee_des_que_la_vue_n_attend_plus_de_point(self):
        window = self._raw_window(LOUPE_VIEW_QML)
        view = window.findChild(QQuickItem, "loupeView")
        loupe = view.findChild(QQuickItem, "pointLoupe")
        QTest.mouseMove(window, view.mapToScene(QPointF(200, 200)).toPoint())
        QTest.qWait(30)
        self.assertTrue(loupe.property("wanted"), "un point reste à poser : la loupe sert")
        # Dernier point posé : la vue n'attend plus rien, le curseur est
        # toujours dessus, le pavé × 10 s'en va.
        window.setProperty("waiting", False)
        QTest.qWait(30)
        self.assertFalse(loupe.property("wanted"))
        self.assertFalse(loupe.isVisible())
        window.close()

    # ── 5. Suivi impossible : dit en clair, durée indépendante ───────────
    def test_suivi_impossible_dit_en_clair_et_gestes_toujours_offerts(self):
        # Lot U (S7) : le poste ne peut pas calculer de trajet. La cause se
        # lit sous « Suivre », par la phrase du contrôleur, et rien n'est
        # grisé : la puce borne quand même (la durée s'écrira sans trajet).
        self._fish_with_events()
        window = self._raw_window(FICHE_QML)
        QTest.qWait(200)
        fish = self.controller.fish()
        self.addCleanup(fish.refreshTrackingAvailability)
        # Suivi impossible sur ce poste : dit dès l'ouverture, avant « Fin ».
        fish._set_tracking_availability(False, fish.TRACKING_NO_MODEL_REASON)
        QTest.qWait(50)
        follow = _named(window, "gestureFollow")[0]
        details = [t for t in _tree(follow) if t.objectName() == "followAlert" and t.isVisible()]
        self.assertEqual(len(details), 1)
        text = details[0].property("text")
        self.assertEqual(text, "Suivi indisponible : aucun modèle de détection YOLO installé.")
        self.assertEqual(text, fish.trackingUnavailableText, "une seule source : le contrôleur")
        self.assertNotIn("Tracking", text)          # le mot technique reste dans le journal
        # Aucun geste ne dépend du calcul du trajet (T10) : la puce du suivi
        # et celles des instants restent offertes.
        chip = _named(window, "followChip_grazing")[0]
        self.assertTrue(chip.property("actionable"), "le suivi borne quand même")
        instants = [it for it in _tree(window) if it.objectName().startswith("instantChip_")]
        self.assertTrue(instants and all(it.property("actionable") for it in instants))
        self.assertEqual(_named(window, "durationStartChip", visible=False), [])
        fish._set_tracking_availability(True, "")
        QTest.qWait(50)
        self.assertEqual([t for t in _tree(follow) if t.objectName() == "followAlert" and t.isVisible()], [])
        # Une erreur propre à un poisson ne suit pas la fiche suivante.
        fish._set_grazing_workflow("error", "Aucune piste produite : recommencez le suivi.")
        QTest.qWait(30)
        self.assertTrue(details[0].isVisible())
        self.assertIn("Aucune piste produite", details[0].property("text"))
        self.data.clearSelection()
        QTest.qWait(30)
        panel = _named(window, "fishEventsPanel", visible=False)[0]
        self.assertFalse(panel.property("followFailed"))
        window.close()


if __name__ == "__main__":
    unittest.main()
