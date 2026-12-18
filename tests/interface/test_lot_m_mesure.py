"""Lot M, « mesurer facile » (27/11/2026).
Ce que le lot promet, mesuré dans les vraies pages :
- une barre unique de 48 px à la place des trois barres empilées, sans
  chevauchement à 1366 px avec beaucoup de prises, menus et raccourcis gardés ;
- en Mesure sur grand écran, des vues collées à la barre et aux bords, un
  filet entre elles, et des vidéos 4:3 sans bande noire ;
- choisir et tracer un poisson sur la vue de droite aussi ;
- un point tenu se déplace aux flèches, Ctrl+Z ou Retour arrière retire le
  dernier point, Échap ferme la fiche ;
- Z ou double-clic cadre le poisson choisi sur les deux vues ;
- molette sous le curseur, pavé tactile (deux doigts, pincement), Espace
  maintenu + glisser ;
- après l'enregistrement : message, fiche refermée, clavier rendu à la vidéo ;
- registre : recherche sans casse ni accents, ligne « en cours » ;
- loupe aux pixels nets, jamais sur le point visé.
"""

from __future__ import annotations
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QWheelEvent, QWindow  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QSignalSpy, QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
# Importé sous son nom : le chargeur ne rejoue pas ses tests. Même montage
# (contrôleurs réels, moteur QML, vidéo 1920 × 1080 simulée, 9000 images).
import test_measure_dock_layout as dock  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.fish_controller import _strip_disparity  # noqa: E402

SHIFT = 37  # décalage gauche -> droite de la paire rectifiée de synthèse
PAIR_VIEWS = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 800; height: 300; color: "black"
    MeasureStereoView {
        id: left
        objectName: "pairLeft"
        x: 0; width: 400; height: 300; sideLabel: "Gauche"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: true
        rectifiedReady: true; playing: false
        linkedPeer: right; linkViews: true
    }
    MeasureStereoView {
        id: right
        objectName: "pairRight"
        x: 400; width: 400; height: 300; sideLabel: "Droite"; isLeft: false
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: true
        rectifiedReady: true; playing: false
        linkedPeer: left; linkViews: true
    }
}
"""

ONE_VIEW = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 600; height: 400; color: "black"
    MeasureStereoView {
        objectName: "soloView"
        x: 100; y: 50; width: 400; height: 300; sideLabel: "Gauche"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 300; fps: 25; absFrame: 0
        placementEnabled: true; interactionEnabled: true
        rectifiedReady: true; playing: false
    }
}
"""


def _rect(item):
    p = item.mapToScene(QPointF(0, 0))
    return p.x(), p.y(), item.width(), item.height()


def _tree(root):
    stack = [root.contentItem() if hasattr(root, "contentItem") and not isinstance(root, QQuickItem) else root]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.childItems())


def _named(root, name, visible=True):
    return [it for it in _tree(root) if it.objectName() == name and (not visible or it.isVisible())]


def _scene_point(view, ix, iy):
    """Point d'écran d'un pixel de mesure d'une vue."""
    s = view.property("_viewScale")
    return view.mapToScene(QPointF(view.property("_contentOx") + ix * s,
                                   view.property("_contentOy") + iy * s)).toPoint()


def _type(window, text):
    """Frappes réelles, une touche par caractère (lettres et chiffres)."""
    for ch in text:
        QTest.keyClick(window, Qt.Key(ord(ch.upper())),
                       Qt.ShiftModifier if ch.isupper() else Qt.NoModifier)


def _settled(read, expected, timeout_ms=2000):
    """Valeur lue après la fin d'une transition (fondu de couleur, glissé).

    Une couleur animée (`Behavior on border.color`, 120 ms) lue après une
    attente fixe tombe parfois en cours de fondu sur une machine chargée
    (#2462ea au lieu de #2563eb, relevé le 30/11/2026). On attend donc la
    valeur cible, sans jamais l'assouplir, et l'on rend la dernière lue.
    """
    value = read()
    end = timeout_ms
    while value != expected and end > 0:
        QTest.qWait(20)
        end -= 20
        value = read()
    return value


def _js(item, script):
    expr = QQmlExpression(qmlContext(item), item, script)
    value = expr.evaluate()
    assert not expr.hasError(), expr.error().toString()
    return value[0] if isinstance(value, tuple) else value


def _stereo_pair():
    """Paire rectifiée de synthèse : la vue droite est la gauche décalée de SHIFT px."""
    rng = np.random.default_rng(7)
    left = (rng.random((300, 400, 3)) * 255).astype(np.uint8)
    right = np.roll(left, -SHIFT, axis=1)
    return left, right


class LotMMesureTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _window = dock.MeasureDockLayoutTest._window
    _eval = dock.MeasureDockLayoutTest._eval
    _reset_state = dock.MeasureDockLayoutTest._reset_state
    _raw_window = dock.MeasureDockLayoutTest._raw_window

    def setUp(self):
        self.controller.currentPage = 4
        # Le référentiel se lit hors du fil de l'interface : on attend sa fin
        # (signal), comme la personne voit les listes se remplir.
        self.assertTrue(self.controller.data().waitTaxonomy(30), "référentiel lu")
        self.warnings.clear()
        self._cleanup()

    def tearDown(self):
        self._cleanup()
        for obj in self._objects:
            if isinstance(obj, QWindow):
                obj.close()
        self.app.processEvents()

    # ── outils ───────────────────────────────────────────────────────────
    def _cleanup(self):
        data, fish, measure = self.controller.data(), self.controller.fish(), self.controller.measure()
        measure._playing = False
        measure.playingChanged.emit()
        measure.clearPoints()
        data._row_dirty = False
        data.clearSelection()
        data._registry.set_rows([])
        data.registryChanged.emit()
        fish._last_boxes = []
        fish._manual_boxes = []
        fish._manual_by_frame.clear()
        fish._auto_box_edits.clear()
        fish._publish_overlay()
        self.app.processEvents()

    def _main(self, width, height, page):
        self.controller.currentPage = page
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.qml_root / "Main.qml")))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.setProperty("visibility", 2)  # fenêtrée
        window.setWidth(width)
        window.setHeight(height)
        window.show()
        QTest.qWait(700)
        return window

    def _measure_window(self, width=1920, height=1080):
        window = self._window(width, height)
        self._reset_state(window)
        return window

    def _box(self, x1=800., y1=400., x2=1000., y2=520., species="Chaetodon auriga"):
        fish = self.controller.fish()
        fish._last_boxes = [{"x1": x1, "y1": y1, "x2": x2, "y2": y2, "track_id": -1,
                             "cls_name": "fish", "conf": 0.9, "species_name": species}]
        fish._manual_boxes = []
        fish._publish_overlay()
        self.app.processEvents()

    def _choose(self, window, view_name="leftStereoView", box=(800., 400., 1000., 520.)):
        view = window.findChild(QQuickItem, view_name)
        pos = _scene_point(view, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, pos)
        QTest.qWait(150)
        return view, pos

    # ── 1. Barre unique ──────────────────────────────────────────────────
    def test_barre_unique_de_48_px_sur_toutes_les_pages(self):
        for page in (0, 7, 1, 2, 3, 4, 5):
            window = self._main(1920, 1080, page)
            bars = _named(window, "topBar")
            self.assertEqual(len(bars), 1, page)
            self.assertAlmostEqual(bars[0].height(), 48, delta=2, msg=page)
            # Plus de barre de menus : le contenu commence sous la barre.
            self.assertIsNone(window.property("menuBar"), page)
            content_top = _js(window, "contentItem.y")
            self.assertAlmostEqual(content_top, bars[0].height(), delta=1, msg=page)
            # Le nom de la session et ses pastilles sont DANS la barre, sur
            # les pages à session seulement ; jamais une seconde barre dessous.
            strips = _named(window, "sessionBar")
            if page in (2, 3, 4):
                self.assertEqual(len(strips), 1, page)
                sx, sy, sw, sh = _rect(strips[0])
                self.assertLessEqual(sy + sh, bars[0].height() + 1, page)
            else:
                self.assertEqual(strips, [], page)
            self.assertEqual(len(_named(window, "mainMenuButton")), 1, page)
            # Lot S : cinq onglets (Sessions, Synchronisation, Calibration,
            # Mesure, Données), plus le Hub Pro en mode Pro.
            self.assertIn(len(_named(window, "mainTab")), (5, 6), page)
            window.close()

    def test_barre_sans_chevauchement_a_1366_avec_beaucoup_de_prises(self):
        sessions = self.sessions
        sessions.selectSession(0)
        sessions.activateSession() if hasattr(sessions, "activateSession") else None
        active = sessions._active_id or sessions.selectedId
        sessions._active_id = active
        detail = sessions._details[active]
        saved = list(detail["takes"])
        base = dict(saved[0]) if saved else {"pairId": "p0", "label": "Prise 1", "status": "ready"}
        detail["takes"] = [dict(base, pairId=f"p{i}", label=f"Prise {i + 1}") for i in range(14)]
        sessions.activeSessionChanged.emit()
        sessions.selectedChanged.emit()
        try:
            for width in (1366, 1280, 1920):
                window = self._main(width, 768, 4)
                bar = _named(window, "topBar")[0]
                parts = _named(window, "mainTab") + _named(window, "sessionBarName") \
                    + _named(window, "sessionBarRenameButton") + _named(window, "sessionBarAddButton") \
                    + _named(window, "topBarMachineStatus") + _named(window, "mainMenuButton")
                fold = _named(window, "sessionChipFold")
                chips = [c for c in _named(window, "sessionChip") if c.opacity() > 0 and c.isEnabled()]
                flick = _named(window, "sessionBarChips")
                # Repli en menu quand les pastilles ne tiennent pas : jamais
                # de pastille coupée.
                if fold:
                    parts += fold
                    label = [t for t in _tree(fold[0]) if t.objectName() == "sessionChipFoldLabel"][0]
                    self.assertFalse(label.property("truncated"), width)
                else:
                    self.assertTrue(flick and flick[0].property("contentWidth") <= flick[0].width() + 1, width)
                    parts += chips
                rects = sorted((_rect(p) for p in parts), key=lambda r: r[0])
                for r in rects:
                    self.assertGreaterEqual(r[0], -0.5, (width, r))
                    self.assertLessEqual(r[0] + r[2], width + 0.5, (width, r))
                    self.assertLessEqual(r[1] + r[3], bar.height() + 0.5, (width, r))
                for a, b in zip(rects, rects[1:]):
                    self.assertLessEqual(a[0] + a[2], b[0] + 0.5, (width, a, b))
                for tab in _named(window, "mainTabLabel"):
                    self.assertFalse(tab.property("truncated"), width)
                if width <= 1366:
                    self.assertEqual(len(fold), 1, width)
                    # Le bouton replié ouvre la liste de toutes les pastilles.
                    pos = fold[0].mapToScene(QPointF(fold[0].width() / 2, fold[0].height() / 2)).toPoint()
                    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
                    QTest.qWait(250)
                    menu = window.findChild(QObject, "sessionChipFoldMenu")
                    self.assertTrue(menu.property("visible"))
                    self.assertEqual(menu.property("count"), 15)  # Calibration + 14 prises
                    menu.close()
                window.close()
        finally:
            detail["takes"] = saved
            sessions.activeSessionChanged.emit()
            sessions.selectedChanged.emit()

    def test_menus_et_raccourcis_de_la_barre(self):
        window = self._main(1920, 1080, 4)
        # Lot S : « Détection & suivi » doublait le tiroir de Mesure, retiré.
        titles = [self._eval(window, f"mainMenu.menuAt({i}).title") for i in range(5)]
        self.assertEqual(titles, ["Fichier", "Édition", "Affichage", "Outils", "Aide"])
        entries = self._eval(window, """
            (function() {
                const out = []
                for (let m = 0; m < mainMenu.count; ++m) {
                    const sub = mainMenu.menuAt(m)
                    if (!sub) continue
                    for (let i = 0; i < sub.count; ++i) {
                        const it = sub.itemAt(i)
                        if (it && it.text) out.push(it.text)
                    }
                }
                return out.join("|")
            })()""")
        # Un seul chemin d'import : plus de « Charger les vidéos de la
        # Synchronisation », ni deux entrées gauche / droite qui faisaient
        # la même chose : une seule entrée ouvre l'ajout de prises.
        self.assertNotIn("Choisir la vidéo gauche…", entries)
        self.assertNotIn("Choisir la vidéo droite…", entries)
        self.assertNotIn("Charger les vidéos de la Synchronisation", entries)
        source = (APP_ROOT / "qml" / "Main.qml").read_text(encoding="utf-8")
        self.assertNotIn("Measure.pickLeftVideo", source)
        self.assertNotIn("Measure.pickRightVideo", source)
        self.assertNotIn("Measure.loadVideosFromSync", source)
        # Lot S : « Importer des prises… » doublait le bouton « Importer » de
        # la barre de session, seul chemin d'import désormais.
        self.controller.currentPage = 4
        self.assertNotIn("Importer des prises…", entries)
        self.assertNotIn("Sessions.requestAddTakes()", source)
        for text in ("Quitter", "Plein écran", "Machine (boîtier de synchronisation)…",
                     "Préférences…", "À propos d'AquaMeasure", "Mode Pro (outils d'administration)"):
            self.assertIn(text, entries)
        # Le bouton de menu ouvre le menu principal.
        button = _named(window, "mainMenuButton")[0]
        pos = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(250)
        self.assertTrue(self._eval(window, "mainMenu.visible"))
        self._eval(window, "mainMenu.close(); true")
        QTest.qWait(150)
        # Les raccourcis des menus sont portés par la fenêtre : ils marchent
        # menu fermé.
        expected = {"shortcutQuit": "Ctrl+Q", "shortcutFullScreen": "F11"}
        for name, sequence in expected.items():
            shortcut = window.findChild(QObject, name)
            self.assertIsNotNone(shortcut, name)
            self.assertTrue(bool(shortcut.property("enabled")), name)
            self.assertEqual([s if isinstance(s, str) else s.toString() for s in shortcut.property("sequences")], [sequence])
        # Lot S : la copie de la calibration (Ctrl+S) doublait « Exporter la
        # calibration… » ; l'entrée et son raccourci sont retirés.
        self.assertIsNone(window.findChild(QObject, "shortcutSaveCalibrationCopy"))
        hints = self._eval(window, """
            (function() {
                const out = []
                for (let m = 0; m < mainMenu.count; ++m) {
                    const sub = mainMenu.menuAt(m)
                    for (let i = 0; sub && i < sub.count; ++i) {
                        const it = sub.itemAt(i)
                        if (it && it.shortcutHint) out.push(it.text + "=" + it.shortcutHint)
                    }
                }
                return out.join("|")
            })()""")
        for hint in ("Quitter=Ctrl+Q", "Plein écran=F11"):
            self.assertIn(hint, hints)
        # F11, frappe réelle : plein écran, puis retour.
        window.requestActivate()
        QTest.keyClick(window, Qt.Key_F11)
        QTest.qWait(150)
        self.assertEqual(window.visibility(), QWindow.Visibility.FullScreen)
        QTest.keyClick(window, Qt.Key_F11)
        QTest.qWait(150)
        self.assertEqual(window.visibility(), QWindow.Visibility.Maximized)
        window.close()

    # ── 2. Vues bord à bord, format 4:3 ──────────────────────────────────
    def test_vues_collees_a_la_barre_et_aux_bords(self):
        window = self._measure_window()
        page = window.findChild(QQuickItem, "measurePage")
        left = window.findChild(QQuickItem, "leftStereoView")
        right = window.findChild(QQuickItem, "rightStereoView")
        rail = window.findChild(QQuickItem, "measureFicheRail")
        px, py, pw, ph = _rect(page)
        lx, ly, lw, lh = _rect(left)
        rx, ry, rw, rh = _rect(right)
        self.assertAlmostEqual(py, 48, delta=2)           # sous la barre unique
        self.assertAlmostEqual(lx, px, delta=0.5)         # bord gauche
        self.assertAlmostEqual(ly, py, delta=0.5)         # collée à la barre
        self.assertAlmostEqual(ry, py, delta=0.5)
        self.assertAlmostEqual(rx - (lx + lw), 2, delta=0.5)   # filet de 2 px
        self.assertAlmostEqual(rx + rw, _rect(rail)[0], delta=0.5)  # jusqu'au rail
        self.assertAlmostEqual(rail.width(), 360, delta=1)
        # 779 px par vue à 1920 (760 avant le lot).
        self.assertAlmostEqual(lw, (1920 - 360 - 2) / 2, delta=0.5)
        self.assertGreater(lw, 760)
        # Ni titre, ni cadre, ni angle arrondi.
        self.assertEqual(_named(window, "measureViewsHeader", visible=False), [])
        self.assertEqual(_named(window, "measureViewsBox"), [])
        self.assertEqual(left.property("radius"), 0)
        texts = [str(t.property("text")) for t in _tree(window)
                 if t.isVisible() and t.metaObject().indexOfProperty("text") >= 0]
        self.assertNotIn("Vues stéréo", texts)
        window.close()

    def test_videos_4_3_sans_bande_noire(self):
        measure = self.controller.measure()
        measure._service._height = 1440
        measure.videoMetaChanged.emit()
        try:
            for width, height in ((1920, 1080), (2560, 1440)):
                window = self._measure_window(width, height)
                page = window.findChild(QQuickItem, "measurePage")
                left = window.findChild(QQuickItem, "leftStereoView")
                right = window.findChild(QQuickItem, "rightStereoView")
                drawer = window.findChild(QQuickItem, "measureDock")
                line = window.findChild(QQuickItem, "measureTransportLine")
                # La vue a le format de la vidéo : l'image la remplit, sans bande.
                self.assertAlmostEqual(left.width() / left.height(), 4 / 3, delta=0.01, msg=width)
                # Aussi grandes que la largeur le permet, toujours sous la barre.
                self.assertAlmostEqual(left.width(), (width - 360 - 2) / 2, delta=0.5, msg=width)
                self.assertAlmostEqual(_rect(left)[1], _rect(page)[1], delta=0.5, msg=width)
                self.assertAlmostEqual(_rect(right)[1], _rect(page)[1], delta=0.5, msg=width)
                # Le tiroir prend ce qui reste, sans rien retirer aux vues.
                dx, dy, dw, dh = _rect(drawer)
                self.assertGreaterEqual(dh, 200 - 1, width)
                self.assertAlmostEqual(dy + dh, _rect(page)[1] + page.height(), delta=2, msg=width)
                self.assertGreaterEqual(dy, _rect(line)[1] + line.height(), width)
                window.close()
        finally:
            measure._service._height = 1080
            measure.videoMetaChanged.emit()

    # ── 5. Vue de droite ─────────────────────────────────────────────────
    def test_report_d_un_cadre_entre_les_vues(self):
        left, right = _stereo_pair()
        box = {"x1": 150., "y1": 100., "x2": 230., "y2": 160.}
        self.assertAlmostEqual(_strip_disparity(left, right, box, to_right=True), SHIFT, delta=1.0)
        twin = dict(box, x1=box["x1"] - SHIFT, x2=box["x2"] - SHIFT)
        self.assertAlmostEqual(_strip_disparity(right, left, twin, to_right=False), SHIFT, delta=1.0)
        # Rien qui ressemble : pas de report inventé.
        noise = (np.random.default_rng(99).random((300, 400, 3)) * 255).astype(np.uint8)
        self.assertIsNone(_strip_disparity(left, noise, box, to_right=True))

    def test_choisir_et_tracer_sur_la_vue_de_droite(self):
        fish, data, measure = self.controller.fish(), self.controller.data(), self.controller.measure()
        pair = _stereo_pair()
        with patch.object(measure, "rectified_pair", return_value=(*pair, None, None), create=True), \
                patch.object(fish, "_classify_manual_box", side_effect=lambda b: b):
            self._box(150., 100., 230., 160.)
            rights = fish.overlayBoxesRight
            self.assertEqual(len(rights), 1)
            self.assertTrue(rights[0]["stereoProjected"])
            self.assertAlmostEqual(rights[0]["x1"], 150. - SHIFT, delta=1.0)
            self.assertAlmostEqual(rights[0]["y1"], 100.)
            window = self._raw_window(PAIR_VIEWS)
            left = window.findChild(QQuickItem, "pairLeft")
            right = window.findChild(QQuickItem, "pairRight")
            # Clic droit sur le cadre reporté à droite : le même poisson.
            pos = _scene_point(right, 190. - SHIFT, 130.)
            QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, pos)
            QTest.qWait(120)
            self.assertEqual(data.selectedBoxIndex, 0)
            self.assertTrue(data.draftActive)
            self.assertEqual(left.property("_rightSelectedBoxIndex"), 0)
            for view in (left, right):
                canvas = view.findChild(QQuickItem, "videoOverlayCanvas")
                self.assertEqual(canvas.property("selectedBoxIndex"), 0)
                # Lot U : le cadre choisi est le seul en trait plein de 2 px.
                self.assertEqual(canvas.property("selectedLineWidth"), 2)
            # Clic droit dans le vide de la vue droite : plus rien de choisi.
            QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, _scene_point(right, 350., 250.))
            QTest.qWait(120)
            self.assertEqual(data.selectedBoxIndex, -1)
            self.assertEqual(left.property("_rightSelectedBoxIndex"), -1)
            # Tracer un cadre sur la vue droite crée le poisson, reporté à gauche.
            before = fish.lastBoxCount
            a, b = _scene_point(right, 250. - SHIFT, 190.), _scene_point(right, 320. - SHIFT, 250.)
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, a)
            QTest.mouseMove(window, QPoint((a.x() + b.x()) // 2, (a.y() + b.y()) // 2), 20)
            self.assertTrue(right.findChild(QQuickItem, "drawingBoxOutline").isVisible())
            QTest.mouseMove(window, b, 20)
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, b)
            QTest.qWait(120)
            self.assertEqual(fish.lastBoxCount, before + 1)
            created = fish.lastBoxAtIndex(before)
            self.assertAlmostEqual(created["x1"], 250., delta=1.5)
            self.assertAlmostEqual(created["x2"], 320., delta=1.5)
            self.assertAlmostEqual(created["y1"], 190., delta=1.5)
            self.assertTrue(created["manualDraw"])
            # Son report reste là où il a été tracé.
            twin = fish.overlayBoxesRight[before]
            self.assertTrue(twin["stereoProjected"])
            self.assertAlmostEqual(twin["x1"], 250. - SHIFT, delta=1.5)
            window.close()
        # Sans calibration : le tracé à droite est refusé, et on dit quoi faire.
        with patch.object(measure, "rectified_pair", return_value=(None, None, None, None), create=True):
            count = fish.lastBoxCount
            self.assertFalse(fish.addManualBoxFromRight(10., 10., 80., 80.))
            self.assertEqual(fish.lastBoxCount, count)
            self.assertIn("vue de gauche", fish.statusText)

    # ── 6. Pointage et clavier ───────────────────────────────────────────
    def test_fleches_sur_un_point_tenu(self):
        measure = self.controller.measure()
        window = self._measure_window()
        left = window.findChild(QQuickItem, "leftStereoView")
        measure.placePoint(True, 700., 500.)
        self.app.processEvents()
        frame = measure.frameIndex
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(left, 700., 500.))
        self.assertEqual(left.property("_selectedPointIndex"), 0)
        QTest.keyClick(window, Qt.Key_Right)
        self.assertAlmostEqual(measure.leftPointA.x(), 701.)
        QTest.keyClick(window, Qt.Key_Down, Qt.ShiftModifier)
        self.assertAlmostEqual(measure.leftPointA.y(), 510.)
        QTest.keyClick(window, Qt.Key_Left, Qt.ShiftModifier)
        self.assertAlmostEqual(measure.leftPointA.x(), 691.)
        # Les flèches n'ont pas fait défiler la vidéo.
        self.assertEqual(measure.frameIndex, frame)
        # Le clavier revenu à la page (clic sur la ligne de lecture), le
        # point tenu garde ses flèches.
        line = window.findChild(QQuickItem, "measureTransportLine")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         line.mapToScene(QPointF(line.width() * 0.6, line.height() + 3)).toPoint())
        self.assertEqual(left.property("_selectedPointIndex"), 0)
        QTest.keyClick(window, Qt.Key_Up)
        self.assertAlmostEqual(measure.leftPointA.y(), 509.)
        self.assertEqual(measure.frameIndex, frame)
        # Échap lâche le point ; les flèches reprennent le transport.
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertEqual(left.property("_selectedPointIndex"), -1)
        QTest.keyClick(window, Qt.Key_Right)
        self.assertEqual(measure.frameIndex, frame + 1)
        window.close()

    def test_ctrl_z_et_retour_arriere_retirent_le_dernier_point(self):
        measure = self.controller.measure()
        window = self._measure_window()
        measure.placePoint(True, 700., 500.)
        measure.placePoint(True, 900., 500.)
        measure.placePoint(False, 650., 500.)
        self.assertEqual(measure.measureStep, 3)
        QTest.keyClick(window, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(measure.measureStep, 2)
        self.assertLess(measure.rightPointA.x(), 0)
        self.assertAlmostEqual(measure.leftPointB.x(), 900.)
        QTest.keyClick(window, Qt.Key_Backspace)
        self.assertEqual(measure.measureStep, 1)
        self.assertLess(measure.leftPointB.x(), 0)
        self.assertAlmostEqual(measure.leftPointA.x(), 700.)
        QTest.keyClick(window, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(measure.measureStep, 0)
        # Plus rien à retirer : sans effet, sans erreur.
        QTest.keyClick(window, Qt.Key_Backspace)
        self.assertEqual(measure.measureStep, 0)
        window.close()

    def test_un_seul_point_tenu_toutes_vues_confondues(self):
        """Relecture du lot M : tenir A à gauche puis cliquer à droite.

        Avant : la flèche déplaçait encore A gauche (700 -> 701) et l'image
        n'avançait pas. Le point tenu est celui du dernier clic.
        """
        measure = self.controller.measure()
        window = self._measure_window()
        left = window.findChild(QQuickItem, "leftStereoView")
        right = window.findChild(QQuickItem, "rightStereoView")
        measure.placePoint(True, 700., 500.)
        measure.placePoint(True, 900., 500.)
        self.app.processEvents()
        frame = measure.frameIndex
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(left, 700., 500.))
        self.assertEqual(left.property("_selectedPointIndex"), 0)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(right, 300., 500.))
        self.app.processEvents()
        self.assertGreaterEqual(measure.rightPointA.x(), 0)       # A droit posé
        self.assertEqual(left.property("_selectedPointIndex"), -1)
        self.assertEqual(right.property("_selectedPointIndex"), -1)
        QTest.keyClick(window, Qt.Key_Right)
        self.assertAlmostEqual(measure.leftPointA.x(), 700.)
        self.assertEqual(measure.frameIndex, frame + 1)
        # Tenir A droit puis cliquer à gauche lâche A droit à son tour.
        measure.frameIndex = frame
        self.app.processEvents()
        if measure.rightPointA.x() < 0:
            measure.placePoint(False, 300., 500.)
        x_right = measure.rightPointA.x()
        y_right = measure.rightPointA.y()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(right, x_right, y_right))
        self.assertEqual(right.property("_selectedPointIndex"), 0)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(left, 200., 200.))
        self.assertEqual(right.property("_selectedPointIndex"), -1)
        window.close()

    def test_ctrl_z_annule_le_dernier_geste_reel(self):
        """Relecture du lot M : Ctrl+Z suivait un ordre fixe, pas le dernier geste."""
        measure = self.controller.measure()
        window = self._measure_window()
        left = window.findChild(QQuickItem, "leftStereoView")
        measure.placePoint(True, 700., 500.)
        measure.placePoint(True, 900., 500.)
        measure.placePoint(False, 650., 500.)
        measure.placePoint(False, 850., 500.)
        measure.removePoint(True, 0)
        measure.placePoint(True, 705., 500.)        # dernier geste : A gauche
        self.app.processEvents()
        QTest.keyClick(window, Qt.Key_Z, Qt.ControlModifier)
        self.assertLess(measure.leftPointA.x(), 0)               # A gauche retiré
        self.assertAlmostEqual(measure.rightPointB.x(), 850.)    # B droit intact
        QTest.keyClick(window, Qt.Key_Z, Qt.ControlModifier)     # défait le retrait
        self.assertAlmostEqual(measure.leftPointA.x(), 700.)
        self.assertAlmostEqual(measure.rightPointB.x(), 850.)
        # Un déplacement aux flèches (rafale) est un seul geste.
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(left, 900., 500.))
        self.assertEqual(left.property("_selectedPointIndex"), 1)
        QTest.keyClick(window, Qt.Key_Right)
        QTest.keyClick(window, Qt.Key_Right)
        self.assertAlmostEqual(measure.leftPointB.x(), 902.)
        QTest.qWait(450)
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.keyClick(window, Qt.Key_Z, Qt.ControlModifier)
        self.assertAlmostEqual(measure.leftPointB.x(), 900.)
        self.assertAlmostEqual(measure.rightPointB.x(), 850.)
        # Puis la pose de B droit, la plus ancienne encore à défaire après A.
        QTest.keyClick(window, Qt.Key_Backspace)
        self.assertLess(measure.rightPointB.x(), 0)
        self.assertAlmostEqual(measure.leftPointA.x(), 700.)
        # La table d'aide dit ce que fait la touche.
        help_text = _js(window.findChild(QQuickItem, "transportKeysHelp"), "text")
        self.assertIn("annuler le dernier geste sur les points", help_text)
        self.assertNotIn("retirer le dernier point posé", help_text)
        window.close()

    def test_entree_ne_choisit_que_la_ligne_en_surbrillance_ou_la_seule(self):
        """Relecture du lot M : Entrée sur « chaetodon » écrivait la première
        espèce de la liste sans prévenir. Tenu sur le champ unique de la fiche
        (lot U : le composant à part, sans appelant, est supprimé)."""
        data = self.controller.data()
        self.assertTrue(data.waitTaxonomy(30), "référentiel lu")
        self._box(species="")
        window = self._measure_window()
        window.requestActivate()
        self._choose(window)
        QTest.keyClick(window, Qt.Key_E, Qt.ControlModifier)
        field = window.findChild(QQuickItem, "speciesTaxonField")
        entry = [t for t in _tree(field) if t.objectName() == "taxonSearchInput"][0]
        self.assertTrue(entry.property("activeFocus"))
        _type(window, "chaetodon")
        QTest.qWait(200)
        self.assertGreater(field.property("suggestionCount"), 1)
        first = field.property("firstSuggestion")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(80)
        self.assertEqual(entry.property("text"), "chaetodon")      # rien d'écrit
        self.assertNotEqual(data.editSpecies, first)
        QTest.keyClick(window, Qt.Key_Down)          # première ligne en surbrillance
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(80)
        self.assertEqual(data.editSpecies, first)
        self.assertEqual(entry.property("text"), first.split(" (")[0])
        # Une seule proposition : Entrée la prend. La saisie est choisie dans
        # le référentiel pour n'en laisser qu'une.
        options = data.taxonSearchOptions
        labels = [str(row["label"]).lower() for row in options]
        only = query = ""
        for row in options:
            label = str(row["label"])
            if row["rank"] != 2 or " (" not in label or label == first:
                continue
            latin = label.split(" (")[1].rstrip(")").lower()
            if not latin.isascii():
                continue
            if sum(latin[:-1] in other for other in labels) == 1:
                only, query = label, latin[:-1]
                break
        self.assertTrue(only, "le référentiel de test a une espèce au nom latin unique")
        # Lot Y1 : le choix fait a rendu le clavier à la vidéo ; Ctrl+E y revient.
        self.assertFalse(entry.property("activeFocus"))
        QTest.keyClick(window, Qt.Key_E, Qt.ControlModifier)
        self.assertTrue(entry.property("activeFocus"))
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        _type(window, query)
        QTest.qWait(200)
        self.assertEqual(field.property("suggestionCount"), 1, query)
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(80)
        self.assertEqual(data.editSpecies, only)
        window.close()

    def test_disposition_auto_garde_la_plus_grande_vue(self):
        """Lot S : une seule disposition, côte à côte.

        Le menu Disposition est retiré : l'ancien réglage, même forcé, ne
        change ni la disposition ni la taille des vues (à 1366 px, l'empilé
        « automatique » ne montrait plus que la vue gauche).
        """
        for (width, height) in ((1920, 1080), (1920, 1300)):
            window = self._measure_window(width, height)
            frame = window.findChild(QObject, "measureViewsFrame")
            sizes = {}
            for mode in ("side", "stacked", "auto"):
                self._eval(window, f"Theme.measureViewLayout = '{mode}'; true")
                QTest.qWait(600)
                sizes[mode] = frame.property("viewW")
                self.assertFalse(bool(frame.property("shownStacked")), (width, height, mode))
            self.assertAlmostEqual(sizes["stacked"], sizes["side"], delta=2)
            self.assertAlmostEqual(sizes["auto"], sizes["side"], delta=2)
            self.assertGreater(sizes["side"], 0)
            window.close()

    def test_double_clic_de_cadrage_ne_retire_aucun_point(self):
        measure = self.controller.measure()
        box = (800., 400., 1000., 520.)
        self._box(*box)
        window = self._measure_window()
        left, _pos = self._choose(window)
        measure.placePoint(True, 700., 500.)
        measure.placePoint(True, 760., 500.)
        self.app.processEvents()
        self.assertEqual(measure.measureStep, 2)
        QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(left, 900., 460.))
        QTest.qWait(150)
        self.assertEqual(measure.measureStep, 2)
        self.assertAlmostEqual(measure.leftPointB.x(), 760.)
        window.close()

    def test_echap_ferme_la_fiche_et_plus_rien_n_est_choisi(self):
        data = self.controller.data()
        self._box()
        window = self._measure_window()
        left, pos = self._choose(window)
        self.assertTrue(data.draftActive)
        self.assertEqual(left.property("_rightSelectedBoxIndex"), 0)
        # Lot U : la croix d'en-tête remplace le lien « Fermer la fiche ».
        close = _named(window, "clearSelectionButton")[0]
        self.assertEqual(close.property("tip"), "Fermer sans enregistrer (Échap)")
        # Crayon armé : un premier Échap le désarme, le second ferme la fiche.
        left.setProperty("_manualEditArmed", 0)
        self.assertTrue(left.property("_manualEditActive"))
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertFalse(left.property("_manualEditActive"))
        self.assertTrue(data.draftActive)
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(80)
        self.assertFalse(data.draftActive)
        self.assertEqual(data.selectedBoxIndex, -1)
        self.assertEqual(left.property("_rightSelectedBoxIndex"), -1)
        # La croix de la fiche fait de même, crayon armé compris (retour
        # terrain : « là, c'est encore sélectionné »).
        self._choose(window)
        left.setProperty("_manualEditArmed", 0)
        close = _named(window, "clearSelectionButton")[0]
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         close.mapToScene(QPointF(close.width() / 2, close.height() / 2)).toPoint())
        QTest.qWait(80)
        self.assertFalse(data.draftActive)
        self.assertEqual(left.property("_rightSelectedBoxIndex"), -1)
        self.assertEqual(left.property("_manualEditArmed"), -1)
        self.assertFalse(left.findChild(QQuickItem, "editSelectedBoxButton").isVisible())
        window.close()

    # ── 3. Zoom sur le poisson choisi ────────────────────────────────────
    def _box_inside(self, view, box):
        s = view.property("_viewScale")
        x1 = view.property("_contentOx") + box[0] * s
        y1 = view.property("_contentOy") + box[1] * s
        x2 = view.property("_contentOx") + box[2] * s
        y2 = view.property("_contentOy") + box[3] * s
        return x1 >= 0 and y1 >= 0 and x2 <= view.width() and y2 <= view.height(), (x1, y1, x2, y2)

    def test_z_et_double_clic_cadrent_le_poisson_choisi(self):
        measure = self.controller.measure()
        box = (800., 400., 1000., 520.)
        self._box(*box)
        window = self._measure_window()
        left, pos = self._choose(window)
        right = window.findChild(QQuickItem, "rightStereoView")
        home = left.property("viewZoom")
        self.assertFalse(left.property("offHome"))
        QTest.keyClick(window, Qt.Key_Z)
        QTest.qWait(80)
        zoomed = left.property("viewZoom")
        self.assertGreater(zoomed, home * 1.5)
        self.assertAlmostEqual(right.property("viewZoom"), zoomed)      # les deux vues
        inside, rect = self._box_inside(left, box)
        self.assertTrue(inside, rect)
        # Avec marge : le cadre n'occupe pas toute la vue.
        self.assertLess(rect[2] - rect[0], left.width() * 0.75)
        self.assertGreater(rect[2] - rect[0], left.width() * 0.3)
        # 0 revient au cadrage d'arrivée.
        QTest.keyClick(window, Qt.Key_0)
        QTest.qWait(80)
        self.assertFalse(left.property("offHome"))
        self.assertAlmostEqual(left.property("viewZoom"), home)
        # Double-clic sur le poisson choisi : même cadrage, et aucun point
        # posé par les deux clics.
        self.assertEqual(measure.measureStep, 0)
        QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(left, 900., 460.))
        QTest.qWait(150)
        self.assertAlmostEqual(left.property("viewZoom"), zoomed, delta=0.01)
        self.assertEqual(measure.measureStep, 0)
        # Un clic simple pose toujours le point A.
        QTest.qWait(600)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _scene_point(left, 880., 450.))
        self.assertEqual(measure.measureStep, 1)
        window.close()

    # ── 4. Sélection visible ─────────────────────────────────────────────
    def test_cadre_choisi_a_la_couleur_de_l_espece_et_poignees(self):
        """Lot U : plus de couleur par espèce. Le cadre choisi est blanc, en
        trait plein de 2 px (les autres : 1 px), son étiquette est bleue ; la
        couleur ne change pas quand l'espèce est nommée."""
        data = self.controller.data()
        data._registry.set_rows([{"ann_id": "r1", "frame_index_abs": 9060, "measurement_mm": 128.0,
                                  "species": "Chaetodon auriga"}])
        data.registryChanged.emit()
        self._box()
        window = self._measure_window()
        left, pos = self._choose(window)
        canvas = left.findChild(QQuickItem, "videoOverlayCanvas")
        before = canvas.property("boxSelected").name()
        data.editSpecies = "poisson-papillon (Chaetodon auriga)"
        QTest.qWait(300)
        self.assertIsNone(canvas.property("selectedTint"))
        self.assertIsNone(canvas.property("dimOthers"))
        self.assertEqual(canvas.property("boxSelected").name(), before)
        # Blanc du jeton `measureBoxSelected` (ou le blanc du texte tant que le
        # thème du lot U n'est pas fusionné) : jamais une teinte d'espèce.
        self.assertIn(before, ("#ffffff", self._eval(window, "String(Theme.text)")))
        self.assertEqual(canvas.property("selectedLineWidth"), 2)
        self.assertEqual(canvas.property("idleLineWidth"), 1)
        labels = canvas.property("paintedLabels")
        labels = labels.toVariant() if hasattr(labels, "toVariant") else labels
        self.assertTrue([l for l in labels if l.get("strong")], "étiquette pleine du poisson choisi")
        # Poignées d'au moins 12 px à l'écran, quel que soit le zoom.
        for zoom in (1.0, 4.0, 8.0):
            left.setProperty("viewZoom", zoom)
            self.assertGreaterEqual(canvas.property("handleSize"), 12, zoom)
        window.close()

    # ── 7. Fiche : enregistrer, puis le clavier revient à la vidéo ───────
    def test_apres_l_enregistrement_le_clavier_revient_a_la_video(self):
        data, measure = self.controller.data(), self.controller.measure()
        window = self._measure_window()
        window.requestActivate()
        data._db_ok = True
        data.dbAvailableChanged.emit()
        data._selected_ann_id = "ann-lot-m"
        data.selectedAnnIdChanged.emit()
        QTest.qWait(350)
        # Lot S2 : rien à enregistrer tant que la fiche n'est pas modifiée.
        self.assertEqual(_named(window, "saveFishButton"), [])
        close = _named(window, "clearSelectionButton")[0]
        self.assertEqual(close.property("tip"), "Fermer (Échap)")
        # Ctrl+E : le clavier va au champ Espèce ; de vraies frappes.
        QTest.keyClick(window, Qt.Key_E, Qt.ControlModifier)
        field = window.findChild(QQuickItem, "speciesTaxonField")
        entry = [t for t in _tree(field) if t.objectName() == "taxonSearchInput"][0]
        self.assertTrue(entry.property("activeFocus"))
        _type(window, "naso")
        self.assertEqual(entry.property("text"), "naso")
        # Flèche bas met la première suggestion en surbrillance, Entrée la
        # prend (Entrée seule ne choisit plus à la place de la personne).
        QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(80)
        chosen = data.editSpecies
        self.assertIn("naso", chosen.lower())
        self.assertGreater(len(chosen), len("naso"))
        # Lot U : le champ montre le nom commun ; l'état tient en un mot.
        self.assertEqual(entry.property("text"), chosen.split(" (")[0])
        self.assertEqual(_named(window, "fishChangeNote"), [])
        self.assertEqual(_named(window, "fishStateText")[0].property("text"), "Modifié")
        # Fiche modifiée : la seule action pleine revient, son raccourci dedans.
        save = _named(window, "saveFishButton")
        self.assertEqual(len(save), 1)
        self.assertEqual(save[0].property("text"), "Enregistrer")
        hint = [t for t in _tree(save[0]) if t.objectName() == "saveFishShortcutHint"][0]
        self.assertIn("Ctrl+Entrée", hint.childItems()[0].property("text"))
        notices = len(self.controller.recentNotices())
        with patch.object(data, "_save_selected_row", return_value=True) as write:
            QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
            QTest.qWait(200)
            # Le genre et la famille suivent l'espèce choisie (jeu par profil
            # du 07/12/2026 : ceux relus de la base ne restent pas en travers).
            write.assert_called_once()
            family, genus, species = write.call_args.args
            self.assertEqual(species, chosen)
            self.assertEqual(genus, "Naso")
            self.assertIn("Acanthuridae", family)
        # Lot U : la fiche reste ouverte sur ce poisson (ses gestes sont
        # offerts tout de suite) et c'est sa ligne d'état qui dit la
        # réussite (tenu sur une vraie écriture par test_lot_u_fiche ; ici
        # l'écriture est simulée) ; plus de message en haut de page pour la
        # fiche ouverte.
        self.assertEqual(len(self.controller.recentNotices()), notices)
        self.assertEqual(len(_named(window, "fishStateText")), 1)
        self.assertEqual(data.selectedAnnId, "ann-lot-m")
        self.assertFalse(data.draftActive)
        self.assertEqual(_named(window, "fishWorkflowEmptyState"), [])
        self.assertEqual(len(_named(window, "fishEventsPanel")), 1)
        # Le clavier est rendu à la vidéo : Espace relance la lecture et ne
        # s'écrit pas dans le champ Espèce.
        self.assertFalse(entry.property("activeFocus"))
        text_before = entry.property("text")
        self.assertFalse(measure.playing)
        QTest.keyClick(window, Qt.Key_Space)
        self.assertTrue(measure.playing)
        self.assertEqual(entry.property("text"), text_before)
        QTest.keyClick(window, Qt.Key_Space)
        self.assertFalse(measure.playing)
        frame = measure.frameIndex
        QTest.keyClick(window, Qt.Key_Right)
        self.assertEqual(measure.frameIndex, frame + 1)
        window.close()

    def test_raccourcis_de_la_fiche_depuis_la_recherche_du_registre(self):
        """Le clavier est dans la recherche du registre : Ctrl+E et Ctrl+Entrée marchent."""
        data = self.controller.data()
        window = self._measure_window()
        window.requestActivate()
        data._db_ok = True
        data.dbAvailableChanged.emit()
        data._selected_ann_id = "ann-lot-m"
        data._edit_species = "Naso elegans"
        data.editSpeciesChanged.emit()
        data.selectedAnnIdChanged.emit()
        QTest.qWait(350)
        search = _named(window, "registrySearchField")[0]
        centre = search.mapToScene(QPointF(search.width() / 2, search.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, centre)
        self.assertTrue(search.property("activeFocus"))
        QTest.keyClick(window, Qt.Key_E, Qt.ControlModifier)
        field = window.findChild(QQuickItem, "speciesTaxonField")
        entry = [t for t in _tree(field) if t.objectName() == "taxonSearchInput"][0]
        self.assertTrue(entry.property("activeFocus"))
        self.assertEqual(search.property("text"), "")
        QTest.keyClick(window, Qt.Key_Escape)      # referme la liste de suggestions
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, centre)
        self.assertTrue(search.property("activeFocus"))
        self.assertEqual(data.selectedAnnId, "ann-lot-m")
        # Lot S2 : poisson enregistré et non modifié, le bouton plein ne
        # s'affiche pas ; le raccourci garde le même geste.
        self.assertEqual(_named(window, "saveFishButton"), [])
        self.assertTrue(window.findChild(QQuickItem, "saveFishButton").property("actionable"))
        with patch.object(data, "_save_selected_row", return_value=True) as write:
            QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
            QTest.qWait(200)
            write.assert_called_once_with("", "", "Naso elegans")
        # Lot U : la fiche reste ouverte ; le clavier revient à la vidéo.
        self.assertEqual(data.selectedAnnId, "ann-lot-m")
        self.assertFalse(search.property("activeFocus"))
        window.close()

    def test_fiche_une_action_pleine_les_autres_en_liens_et_ligne_de_changement(self):
        data, measure = self.controller.data(), self.controller.measure()
        self._box()
        window = self._measure_window()
        self._choose(window)
        fiche = window.findChild(QQuickItem, "fishWorkflowPanel")
        # Lot U : une ligne d'état unique, sous le titre (plus de ligne
        # crayon ni de badge) ; elle dit « Non enregistré », en couleur
        # d'alerte.
        self.assertEqual(_named(window, "fishChangeNote", visible=False), [])
        self.assertEqual(_named(window, "fishStateBadge", visible=False), [])
        state = _named(window, "fishStateText")[0]
        self.assertEqual(state.property("text"), "Non enregistré")
        self.assertEqual(state.property("color"), _js(fiche, "Theme.warn"))
        title = _named(window, "fishNameTitle")[0]
        self.assertEqual(title.property("text"), "Nouveau poisson")
        self.assertEqual(title.property("lineCount"), 1)
        self.assertGreaterEqual(_rect(state)[1], _rect(title)[1] + title.height() - 1)
        # Plus de sélecteur « Cadre n » dans la fiche.
        self.assertEqual(_named(fiche, "boxToAddSelector", visible=False), [])
        # Un point posé : la pastille A le dit (à gauche seulement), et le
        # menu « … » offre de l'effacer.
        self.assertEqual(_named(window, "headPointDot")[0].property("pointState"), 0)
        self.assertEqual(_named(window, "fishMoreButton"), [])
        measure.placePoint(True, 820., 460.)
        QTest.qWait(80)
        self.assertEqual(_named(window, "headPointDot")[0].property("pointState"), 1)
        self.assertEqual(_named(window, "tailPointDot")[0].property("pointState"), 0)
        self.assertEqual(state.property("text"), "Non enregistré")
        self.assertEqual(len(_named(window, "fishMoreButton")), 1)
        # Une seule action pleine ; les gestes secondaires sont des liens
        # texte sans contour, ou rangés dans le menu « … ».
        links = [it for it in _tree(fiche) if it.isVisible()
                 and it.metaObject().indexOfProperty("link") >= 0]
        for link in links:
            self.assertTrue(link.property("link"), link.property("text"))
            self.assertEqual(_js(link, "border.width"), 0, link.property("text"))
        self.assertEqual(len(_named(fiche, "saveFishButton")), 1)
        self.assertEqual(_js(_named(fiche, "saveFishButton")[0], "color"), _js(fiche, "Theme.accent"))
        # Le brouillon est une ligne « en cours » du registre, active.
        draft = _named(window, "denseRegistryDraftRow")
        self.assertEqual(len(draft), 1)
        self.assertTrue(draft[0].property("active"))
        self.assertEqual(draft[0].property("trailing"), "en cours")
        self.assertEqual(_js(draft[0], "border.width"), 1)
        self.assertEqual(_js(draft[0], "border.color").name(), "#2563eb")
        window.close()

    # ── 8. Registre ──────────────────────────────────────────────────────
    def test_recherche_du_registre_sans_casse_ni_accents(self):
        data = self.controller.data()
        data._registry.set_rows([
            {"ann_id": "r0", "frame_index_abs": 9000, "measurement_mm": 128.0, "species": "Abcdus efghus"},
            {"ann_id": "r1", "frame_index_abs": 9030, "measurement_mm": 151.0, "species": "Zebrasoma scopas"},
            {"ann_id": "r2", "frame_index_abs": 9060, "measurement_mm": 136.0, "species": "Chaetodon vagabundus"},
        ])
        data.registryChanged.emit()
        window = self._measure_window()
        registry = window.findChild(QQuickItem, "compactRegistryPanel")
        self._eval(window, "true")
        # Espèce hors référentiel : son nom commun ne vient que d'ici.
        _js(registry, 'learnCommonNames(["chétodon à filament (Abcdus efghus)"]); true')
        QTest.qWait(300)
        self.assertEqual(_js(registry, 'Theme.searchKey("  CHÉTODON À Filament ")'), "chetodon a filament")
        def shown():
            return sorted(r.property("annId") for r in _named(window, "denseRegistryRow", visible=False)
                          if r.isVisible() and r.height() > 0)
        self.assertEqual(shown(), ["r0", "r1", "r2"])
        field = _named(window, "registrySearchField")[0]
        self.assertEqual(field.property("placeholderText"), "Rechercher une espèce")
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         field.mapToScene(QPointF(field.width() / 2, field.height() / 2)).toPoint())
        self.assertTrue(field.property("activeFocus"))
        _type(window, "CHAETODON")       # nom latin, en capitales
        QTest.qWait(120)
        self.assertEqual(shown(), ["r2"])
        self.assertEqual(registry.property("matchCount"), 1)
        field.setProperty("text", "CHETODON A FIL")  # nom commun, sans accents
        QTest.qWait(120)
        self.assertEqual(shown(), ["r0"])
        field.setProperty("text", "zebrasoma SCOPAS")
        QTest.qWait(120)
        self.assertEqual(shown(), ["r1"])
        field.setProperty("text", "requin")
        QTest.qWait(120)
        self.assertEqual(shown(), [])
        empty = _named(window, "denseRegistryEmpty")
        self.assertEqual(len(empty), 1)
        # Une frappe dans la recherche ne lance pas la lecture.
        self.assertFalse(self.controller.measure().playing)
        # Le clic garde son comportement : aller au poisson.
        field.setProperty("text", "")
        QTest.qWait(120)
        row = next(r for r in _named(window, "denseRegistryRow") if r.property("annId") == "r1")
        with patch.object(data, "_focus_observation"):
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             row.mapToScene(QPointF(60, row.height() / 2)).toPoint())
            QTest.qWait(150)
        self.assertEqual(data.selectedAnnId, "r1")
        self.assertTrue(row.property("selected"))
        self.assertEqual(row.property("edgeWidth"), 1)
        # Le contour bleu arrive par un fondu de 120 ms : on lit sa fin.
        self.assertEqual(_settled(lambda: row.property("edgeColor").name(), "#2563eb"), "#2563eb")
        # Lot S : « Ouvrir les données » doublait l'onglet Données, retiré.
        self.assertFalse(_named(window, "denseOpenDataButton"))
        self.assertEqual(_js(registry, "Theme.clockText(9060, 30)"), "05:02")
        window.close()

    # ── Gestes : molette, pavé tactile, pincement, Espace + glisser ──────
    def _wheel(self, window, pos, angle=QPoint(), pixel=QPoint(), modifiers=Qt.NoModifier):
        point = QPointF(pos)
        event = QWheelEvent(point, point, pixel, angle, Qt.NoButton, modifiers, Qt.ScrollUpdate, False)
        self.app.sendEvent(window, event)
        self.app.processEvents()

    def test_molette_zoom_sous_le_curseur(self):
        window = self._raw_window(ONE_VIEW)
        view = window.findChild(QQuickItem, "soloView")
        local = QPointF(120, 80)
        pos = view.mapToScene(local).toPoint()
        before = _js(view, "JSON.stringify(imageMapping(120, 80))")
        import json
        before = json.loads(before)
        for _ in range(4):
            self._wheel(window, pos, angle=QPoint(0, 120))
        self.assertAlmostEqual(view.property("viewZoom"), 1.15 ** 4, places=3)
        after = json.loads(_js(view, "JSON.stringify(imageMapping(120, 80))"))
        # Le pixel sous le curseur n'a pas bougé : zoom centré sur le
        # curseur, pas sur le centre de la vue.
        self.assertAlmostEqual(after["ix"], before["ix"], delta=0.6)
        self.assertAlmostEqual(after["iy"], before["iy"], delta=0.6)
        centre = json.loads(_js(view, "JSON.stringify(imageMapping(200, 150))"))
        self.assertGreater(abs(centre["ix"] - 200.0), 5)
        self._wheel(window, pos, angle=QPoint(0, -120))
        self.assertAlmostEqual(view.property("viewZoom"), 1.15 ** 3, places=3)
        window.close()

    def test_pave_tactile_deux_doigts_et_pincement(self):
        window = self._raw_window(ONE_VIEW)
        view = window.findChild(QQuickItem, "soloView")
        pos = view.mapToScene(QPointF(200, 150)).toPoint()
        steps = QSignalSpy(view.frameStepRequested)
        # Vue non zoomée : le glissement horizontal fait défiler les images
        # (40 px par image), le vertical ne fait rien.
        self._wheel(window, pos, pixel=QPoint(-45, 2), angle=QPoint(-90, 4))
        self.assertEqual(steps.count(), 1)
        self.assertEqual(steps.at(0)[0], 1)
        self._wheel(window, pos, pixel=QPoint(-30, 0), angle=QPoint(-60, 0))   # 5 + 30 = 35 : pas encore
        self.assertEqual(steps.count(), 1)
        self._wheel(window, pos, pixel=QPoint(90, 0), angle=QPoint(180, 0))    # retour en arrière
        self.assertEqual(steps.at(steps.count() - 1)[0], -1)
        count = steps.count()
        self._wheel(window, pos, pixel=QPoint(0, -60), angle=QPoint(0, -117))
        self.assertEqual(steps.count(), count)
        self.assertAlmostEqual(view.property("viewZoom"), 1.0)
        self.assertEqual(view.property("panX"), 0)
        # Pincement rendu par Windows : Ctrl + molette fine = zoom sous les doigts.
        self._wheel(window, pos, angle=QPoint(0, 60), modifiers=Qt.ControlModifier)
        self.assertGreater(view.property("viewZoom"), 1.0)
        view.setProperty("viewZoom", 3.0)
        view.setProperty("panX", 0)
        view.setProperty("panY", 0)
        # Vue zoomée : deux doigts déplacent la vue au pixel près, sans
        # toucher au zoom ni faire défiler la vidéo.
        count = steps.count()
        self._wheel(window, pos, pixel=QPoint(-30, 12), angle=QPoint(-60, 24))
        self.assertAlmostEqual(view.property("panX"), -30.0)
        self.assertAlmostEqual(view.property("panY"), 12.0)
        self.assertAlmostEqual(view.property("viewZoom"), 3.0)
        self.assertEqual(steps.count(), count)
        # Sans pixels (pilote ancien) : les pas fins d'angle déplacent aussi.
        self._wheel(window, pos, angle=QPoint(20, 0))
        self.assertAlmostEqual(view.property("panX"), -20.0)
        # Pincement à deux doigts : zoom centré sous les doigts.
        view.setProperty("viewZoom", 1.0)
        QTest.qWait(30)
        device = QTest.createTouchDevice()
        centre = view.mapToScene(QPointF(120, 80)).toPoint()
        import json
        before = json.loads(_js(view, "JSON.stringify(imageMapping(120, 80))"))
        a0, b0 = centre + QPoint(-20, 0), centre + QPoint(20, 0)
        QTest.touchEvent(window, device).press(0, a0, window).press(1, b0, window).commit()
        QTest.qWait(30)
        for spread in (30, 45, 60, 80):
            QTest.touchEvent(window, device).move(0, centre + QPoint(-spread, 0), window) \
                .move(1, centre + QPoint(spread, 0), window).commit()
            QTest.qWait(30)
        QTest.touchEvent(window, device).release(0, centre + QPoint(-80, 0), window) \
            .release(1, centre + QPoint(80, 0), window).commit()
        QTest.qWait(60)
        self.assertGreater(view.property("viewZoom"), 1.5)
        after = json.loads(_js(view, "JSON.stringify(imageMapping(120, 80))"))
        self.assertAlmostEqual(after["ix"], before["ix"], delta=3.0)
        self.assertAlmostEqual(after["iy"], before["iy"], delta=3.0)
        window.close()

    def test_espace_maintenu_et_glisser_deplace_la_vue_sans_poser_de_point(self):
        measure = self.controller.measure()
        window = self._measure_window()
        window.requestActivate()
        left = window.findChild(QQuickItem, "leftStereoView")
        right = window.findChild(QQuickItem, "rightStereoView")
        left.setProperty("viewZoom", 3.0)
        QTest.qWait(60)
        start = left.mapToScene(QPointF(left.width() / 2, left.height() / 2)).toPoint()
        pan = (left.property("panX"), left.property("panY"))
        QTest.keyPress(window, Qt.Key_Space)
        self.assertTrue(left.property("panKeyHeld"))
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, start + QPoint(-25, 10), 20)
        QTest.mouseMove(window, start + QPoint(-50, 20), 20)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPoint(-50, 20))
        QTest.keyRelease(window, Qt.Key_Space)
        self.assertFalse(left.property("panKeyHeld"))
        self.assertAlmostEqual(left.property("panX"), pan[0] - 50, delta=1)
        self.assertAlmostEqual(left.property("panY"), pan[1] + 20, delta=1)
        self.assertAlmostEqual(right.property("panX"), left.property("panX"))   # vues liées
        # Ni point posé, ni cadre tracé, ni lecture lancée par ce geste.
        self.assertEqual(measure.measureStep, 0)
        self.assertEqual(self.controller.fish().lastBoxCount, 0)
        self.assertFalse(measure.playing)
        # Espace seul : lecture, puis pause.
        QTest.keyClick(window, Qt.Key_Space)
        self.assertTrue(measure.playing)
        QTest.keyClick(window, Qt.Key_Space)
        self.assertFalse(measure.playing)
        # Bouton du milieu : même déplacement.
        pan = left.property("panX")
        QTest.mousePress(window, Qt.MiddleButton, Qt.NoModifier, start)
        QTest.mouseMove(window, start + QPoint(30, 0), 20)
        QTest.mouseRelease(window, Qt.MiddleButton, Qt.NoModifier, start + QPoint(30, 0))
        self.assertAlmostEqual(left.property("panX"), pan + 30, delta=1)
        self.assertEqual(measure.measureStep, 0)
        window.close()

    # ── Loupe ────────────────────────────────────────────────────────────
    def test_loupe_pixels_nets_et_jamais_sur_le_point_vise(self):
        window = self._raw_window(ONE_VIEW)
        view = window.findChild(QQuickItem, "soloView")
        loupe = view.findChild(QQuickItem, "pointLoupe")
        image = view.findChild(QQuickItem, "pointLoupeImage")
        self.assertFalse(image.property("smooth"))
        self.assertFalse(image.property("mipmap"))
        scale = view.property("loupeScale")
        self.assertEqual(scale, int(scale))
        self.assertGreaterEqual(scale, 4)
        # Vue zoomée : la loupe reste au moins deux fois plus fine que la vue.
        view.setProperty("viewZoom", 3.0)
        self.assertGreaterEqual(view.property("loupeScale"), 2 * view.property("_viewScale") - 1e-6)
        view.setProperty("viewZoom", 1.0)
        for x in (4, 60, 200, 340, 396):
            for y in (4, 40, 150, 260, 296):
                QTest.mouseMove(window, view.mapToScene(QPointF(x, y)).toPoint())
                QTest.qWait(5)
                lx, ly = loupe.x(), loupe.y()
                inside = lx <= x <= lx + loupe.width() and ly <= y <= ly + loupe.height()
                self.assertFalse(inside, (x, y, lx, ly, loupe.width(), loupe.height()))
                # Entière dans la vue.
                self.assertGreaterEqual(lx, 0)
                self.assertGreaterEqual(ly, 0)
                self.assertLessEqual(lx + loupe.width(), view.width())
                self.assertLessEqual(ly + loupe.height(), view.height())
        window.close()

    # ── Signal public ────────────────────────────────────────────────────
    def test_signal_public_observation_ajoutee(self):
        data = self.controller.data()
        self.assertIs(DataController.observationAdded, DataController._observationAdded)
        got = []
        slot = got.append
        data.observationAdded.connect(slot)
        try:
            with patch.object(data, "refreshRegistry"):
                data._observationAdded.emit({"out": {"ann_id": "x"}, "manual": True})
                self.app.processEvents()
        finally:
            data.observationAdded.disconnect(slot)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["out"]["ann_id"], "x")


if __name__ == "__main__":
    unittest.main()
