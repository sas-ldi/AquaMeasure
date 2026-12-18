"""Lecteur de la synchronisation : barre facile a saisir, defilement fluide,
saisie d'une image ou d'un temps (retour terrain R7).

Ce que le test protege
----------------------
- la zone cliquable de la barre fait au moins 28 px de haut, et un clic hors
  de la piste visible (10 px) mais dans la zone deplace bien la lecture, a
  l'image placee sous la souris (l'ancienne zone etait decalee de 10 px) ;
- pendant un glissement, au plus une requete d'image toutes les ~60 ms, la
  derniere position gagnant, et l'image exacte part au relachement ;
- les poignees In / Out restent saisissables, mais ne volent pas un clic pose
  a cote de leur zone de prise ;
- un glissement pendant la lecture ne fait qu'une pause au debut et une
  reprise a la fin ;
- le compteur « Image N » accepte « 1204 », « 0:40.13 », « 00:40 », « 40.1s »,
  borne la valeur, Entree y va, Echap annule, et le focus revient a la page ;
- sur la page, Origine / Fin vont au debut / a la fin, Ctrl+G ouvre la saisie,
  et Espace / fleches marchent toujours.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (  # noqa: E402
    Property, QMetaObject, QObject, QPoint, QPointF, Q_ARG, Q_RETURN_ARG,
    QUrl, Qt, Signal, Slot,
)
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for candidate in (APP_ROOT, APP_ROOT.parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import main as app_main  # noqa: E402
from src.controllers.settings_controller import SettingsController  # noqa: E402
from src.controllers.sync_controller import SyncController  # noqa: E402
from src.util import paths  # noqa: E402


class _TimecodeStub(QObject):
    """Le panneau n'appelle que Sync.formatTimecode."""

    @Slot(int, float, result=str)
    def formatTimecode(self, frame, fps):
        return SyncController.formatTimecode(None, frame, fps)


class _AppStub(QObject):
    currentPageChanged = Signal()

    @Property(int, notify=currentPageChanged)
    def currentPage(self):
        return 2


TIMELINE_QML = """
import QtQuick
import QtQuick.Controls
import AquaMeasure

ApplicationWindow {
    id: win
    width: 820; height: 160
    property var seeks: []
    property var ins: []
    property int starts: 0
    property int ends: 0
    VideoTimeline {
        id: tl
        objectName: "tl"
        x: 20; y: 40
        width: 780
        totalFrames: 601
        inFrame: 100
        outFrame: 500
        pinFrame: 300
        currentFrame: 42
        fps: 30
        onSeekRequested: (f) => { win.seeks.push(f); currentFrame = f }
        onInMarkerMoved: (f) => { win.ins.push(f); inFrame = f }
        onScrubStarted: win.starts += 1
        onScrubFinished: (f) => win.ends += 1
    }
}
"""

PANEL_QML = """
import QtQuick
import QtQuick.Controls
import AquaMeasure

ApplicationWindow {
    id: win
    width: 900; height: 520
    property int cur: 0
    property bool play: false
    property int toggles: 0
    property int closes: 0
    property var seeks: []
    VideoSyncPanel {
        id: panel
        objectName: "panel"
        anchors.fill: parent
        sideLabel: "CAM G"
        videoPath: ""
        frameCount: 3000
        fps: 30
        currentFrame: win.cur
        inFrame: 0
        outFrame: 2999
        pinFrame: 0
        playing: win.play
        detectWindowS: 5
        onSeek: (f) => { win.seeks.push(f); win.cur = f }
        onTogglePlay: { win.toggles += 1; win.play = !win.play }
        onGotoClosed: win.closes += 1
    }
}
"""

PAGE_QML = """
import QtQuick
import QtQuick.Controls
import AquaMeasure

ApplicationWindow {
    width: 1366; height: 800
    SyncPage { objectName: "page"; anchors.fill: parent }
}
"""


def _call(obj, name, *args):
    return QMetaObject.invokeMethod(
        obj, name, Qt.DirectConnection, Q_RETURN_ARG("QVariant"),
        *[Q_ARG("QVariant", a) for a in args],
    )


class _QmlCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cam = Path(cls.tmp.name) / "camera_parameters"
        cls.cam.mkdir(parents=True)
        cls._orig_cam = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: cls.cam)
        cls.engine = QQmlApplicationEngine()
        cls.engine.addImportPath(str(cls.qml_root))
        ctx = cls.engine.rootContext()
        ctx.setContextProperty("AppSansFont", "Segoe UI")
        ctx.setContextProperty("AppMonoFont", "Consolas")

    @classmethod
    def tearDownClass(cls):
        paths.camera_params_dir = cls._orig_cam
        cls.app.processEvents()

    def _load(self, source: str, base: str = "inline.qml"):
        component = QQmlComponent(self.engine)
        component.setData(source.encode("utf-8"),
                          QUrl.fromLocalFile(str(self.qml_root / base)))
        deadline = 200
        while component.isLoading() and deadline > 0:
            QTest.qWait(10)
            deadline -= 1
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        window.show()
        QTest.qWait(80)
        self._keep = getattr(self, "_keep", []) + [component, window]
        self.addCleanup(window.close)
        return window

    def _child(self, root, name):
        item = root.findChild(QObject, name)
        self.assertIsNotNone(item, f"{name} introuvable")
        return item

    def _list(self, name):
        value = self.win.property(name)
        if hasattr(value, "toVariant"):
            value = value.toVariant()
        return [int(v) for v in (value or [])]

    _KEYS = {":": Qt.Key_Colon, ".": Qt.Key_Period, ",": Qt.Key_Comma, " ": Qt.Key_Space}

    def _type(self, text):
        for ch in text:
            if ch.isdigit():
                key = Qt.Key(Qt.Key_0.value + int(ch))
            elif ch.isalpha():
                key = Qt.Key(Qt.Key_A.value + ord(ch.lower()) - ord("a"))
            else:
                key = self._KEYS[ch]
            QTest.keyClick(self.win, key)
        QTest.qWait(10)

    def _scene_point(self, item, x, y) -> QPoint:
        p = item.mapToScene(QPointF(x, y))
        return QPoint(round(p.x()), round(p.y()))


class TimelineGrabTest(_QmlCase):
    def setUp(self):
        self.win = self._load(TIMELINE_QML)
        self.tl = self._child(self.win, "tl")
        self.track = self._child(self.win, "timelineTrack")
        self.area = self._child(self.win, "timelineScrubArea")

    def _frame_x(self, frame) -> float:
        return self.track.width() * frame / 600.0

    def test_zone_cliquable_d_au_moins_28_px(self):
        self.assertGreaterEqual(self.area.height(), 28)
        self.assertGreaterEqual(self.track.height(), 8)
        self.assertLessEqual(self.track.height(), 12)
        knob = self._child(self.win, "timelinePlayheadKnob")
        self.assertGreaterEqual(knob.width(), 14)

    def test_clic_hors_piste_dans_la_zone_va_a_l_image_sous_la_souris(self):
        # 13 px sous le centre : hors de la piste visible, dans la zone.
        for dy in (13, -13):
            pos = self._scene_point(self.track, self._frame_x(520),
                                    self.track.height() / 2 + dy)
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(20)
            seeks = self._list("seeks")
            self.assertTrue(seeks, f"le clic a {dy} px du centre n'a rien demande")
            self.assertLessEqual(abs(seeks[-1] - 520), 1, seeks)
            self.win.setProperty("seeks", [])

    def test_le_survol_annonce_l_image_et_le_temps(self):
        # 450 = bord de la fenetre du flash : la bulle reste visible au-dessus
        # d'une poignee.
        QTest.mouseMove(self.win, self._scene_point(self.track, self._frame_x(440), 2))
        QTest.qWait(20)
        QTest.mouseMove(self.win, self._scene_point(self.track, self._frame_x(450), 2))
        QTest.qWait(40)
        hover = self.tl.property("hoverFrame")
        self.assertLessEqual(abs(hover - 450), 1)
        tip = self._child(self.win, "timelineHoverTip")
        self.assertTrue(tip.property("shown"))

    def test_glissement_limite_les_requetes_et_finit_exact(self):
        self.win.setProperty("seeks", [])
        _call(self.tl, "_beginScrub", 0)
        started = time.monotonic()
        for frame in range(1, 121):
            _call(self.tl, "_scrubMove", frame)
            QTest.qWait(4)
        elapsed_ms = (time.monotonic() - started) * 1000.0
        _call(self.tl, "_endScrub", 120)
        QTest.qWait(100)
        seeks = self._list("seeks")
        interval = self.tl.property("seekIntervalMs")
        budget = int(elapsed_ms / interval) + 3
        self.assertLessEqual(len(seeks), budget,
                             f"{len(seeks)} requetes en {elapsed_ms:.0f} ms")
        self.assertLess(len(seeks), 60, "une requete par pixel parcouru")
        self.assertEqual(seeks[-1], 120, "l'image du relachement n'est pas exacte")
        self.assertEqual(seeks[0], 0, "le premier appui doit repondre tout de suite")
        self.assertEqual(self.win.property("starts"), 1)
        self.assertEqual(self.win.property("ends"), 1)
        self.assertFalse(self.tl.property("scrubbing"))

    def test_glissement_souris_reel(self):
        self.win.setProperty("seeks", [])
        y = self.track.height() / 2
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier,
                         self._scene_point(self.track, self._frame_x(200), y))
        for frame in range(200, 401, 2):
            QTest.mouseMove(self.win, self._scene_point(self.track, self._frame_x(frame), y))
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier,
                           self._scene_point(self.track, self._frame_x(400), y))
        QTest.qWait(100)
        seeks = self._list("seeks")
        self.assertLess(len(seeks), 20, seeks)
        self.assertLessEqual(abs(seeks[-1] - 400), 1, seeks)

    def test_la_poignee_in_reste_deplacable(self):
        handle = self._child(self.win, "timelineInHandle")
        y = handle.height() / 2
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier,
                         self._scene_point(handle, handle.width() / 2, y))
        QTest.mouseMove(self.win, self._scene_point(self.track, self._frame_x(140), 5))
        QTest.mouseMove(self.win, self._scene_point(self.track, self._frame_x(160), 5))
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier,
                           self._scene_point(self.track, self._frame_x(160), 5))
        QTest.qWait(60)
        ins = self._list("ins")
        self.assertTrue(ins, "la poignee In n'a pas ete saisie")
        self.assertLessEqual(abs(ins[-1] - 160), 1)
        # La vue revient a l'image d'avant la poignee.
        self.assertEqual(self.tl.property("currentFrame"), 42)

    def test_la_poignee_ne_vole_pas_le_clic_a_cote(self):
        handle = self._child(self.win, "timelineInHandle")
        self.assertLessEqual(handle.width(), 12)
        # 9 px a droite du centre de la poignee In : hors de sa zone de prise.
        x = self._frame_x(100) + 9
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier,
                         self._scene_point(self.track, x, self.track.height() / 2))
        QTest.qWait(30)
        self.assertEqual(self._list("ins"), [])
        seeks = self._list("seeks")
        self.assertTrue(seeks)
        self.assertGreater(seeks[-1], 100)

    def test_temps_affiche_comme_le_compteur(self):
        for fps in (25.0, 29.97, 30.0, 59.94):
            self.tl.setProperty("fps", fps)
            for frame in (0, 1, 299, 1204, 1799, 35999):
                self.assertEqual(
                    _call(self.tl, "formatTime", frame),
                    SyncController.formatTimecode(None, frame, fps),
                    (fps, frame),
                )


class PanelGotoTest(_QmlCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stub = _TimecodeStub()
        cls.engine.rootContext().setContextProperty("Sync", cls.stub)

    def setUp(self):
        self.win = self._load(PANEL_QML)
        self.panel = self._child(self.win, "panel")
        self.input = self._child(self.win, "frameGotoInput")

    def _parse(self, text, fps=30.0, count=3000):
        return _call(self.panel, "parseGoto", text, fps, count)

    def test_formats_acceptes(self):
        self.assertEqual(self._parse("1204"), 1204)
        self.assertEqual(self._parse(" 1204 "), 1204)
        self.assertEqual(self._parse("0:40.13"), 1204)
        self.assertEqual(self._parse("00:40"), 1200)
        self.assertEqual(self._parse("40.1s"), 1203)
        self.assertEqual(self._parse("40,1 s"), 1203)
        self.assertEqual(self._parse("0:40,13"), 1204)
        self.assertEqual(self._parse("1:02:03.5", 30, 200000), 111705)
        self.assertEqual(self._parse("12.5", 25), 313)

    def test_formats_refuses(self):
        for text in ("", "abc", "-5", "1:75", "12:", "1e3", "0x10", "1:2:3:4"):
            self.assertEqual(self._parse(text), -1, text)
        self.assertEqual(self._parse("10", 30, 0), -1)

    def test_bornes(self):
        self.assertEqual(self._parse("99999"), 2999)
        self.assertEqual(self._parse("9:59:59"), 2999)
        self.assertEqual(self._parse("0"), 0)
        self.assertEqual(self._parse("0s"), 0)

    def test_le_temps_affiche_se_retape_tel_quel(self):
        for fps in (25.0, 29.97, 30.0, 59.94, 60.0):
            for frame in (0, 1, 7, 299, 1204, 2999):
                shown = SyncController.formatTimecode(None, frame, fps)
                self.assertEqual(self._parse(shown, fps), frame, (fps, frame, shown))

    def test_libelle_image_et_non_frame(self):
        label = self._child(self.win, "frameGotoLabel")
        texts = [c.property("text") for c in label.childItems()]
        self.assertIn("Image", texts)
        self.assertNotIn("Frame", " ".join(str(t) for t in texts))

    def test_entree_va_a_la_position_et_rend_le_focus(self):
        _call(self.panel, "beginGoto")
        QTest.qWait(30)
        self.assertTrue(self.panel.property("gotoEditing"))
        self.assertTrue(self.input.hasActiveFocus())
        self.input.setProperty("text", "")
        self._type("0:40.13")
        QTest.keyClick(self.win, Qt.Key_Return)
        QTest.qWait(30)
        self.assertEqual(self._list("seeks")[-1], 1204)
        self.assertFalse(self.panel.property("gotoEditing"))
        self.assertFalse(self.input.hasActiveFocus())
        self.assertEqual(self.win.property("closes"), 1)

    def test_echap_annule(self):
        _call(self.panel, "beginGoto")
        QTest.qWait(30)
        self._type("777")
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(30)
        self.assertEqual(self._list("seeks"), [])
        self.assertFalse(self.panel.property("gotoEditing"))
        self.assertEqual(self.win.property("closes"), 1)

    def test_saisie_invalide_reste_ouverte(self):
        _call(self.panel, "beginGoto")
        QTest.qWait(30)
        self._type("abc")
        QTest.keyClick(self.win, Qt.Key_Return)
        QTest.qWait(30)
        self.assertTrue(self.panel.property("gotoEditing"))
        self.assertEqual(self._list("seeks"), [])
        self.assertTrue(self._child(self.win, "frameGotoTip").property("shown"),
                        "une saisie refusee doit dire pourquoi")

    def test_hors_edition_le_champ_ne_prend_pas_le_clavier(self):
        self.assertFalse(self.input.hasActiveFocus())
        self.assertFalse(self.input.isVisible())

    def test_clic_sur_le_compteur_ouvre_la_saisie(self):
        field = self._child(self.win, "frameGotoField")
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier,
                         self._scene_point(field, field.width() / 2, field.height() / 2))
        QTest.qWait(30)
        self.assertTrue(self.panel.property("gotoEditing"))

    def test_glisser_en_lecture_une_pause_une_reprise(self):
        self.win.setProperty("play", True)
        QTest.qWait(20)
        tl = self._child(self.win, "syncTimeline")
        _call(tl, "_beginScrub", 100)
        self.assertEqual(self.win.property("toggles"), 1)
        self.assertFalse(self.win.property("play"))
        for frame in range(101, 160):
            _call(tl, "_scrubMove", frame)
            QTest.qWait(2)
        self.assertEqual(self.win.property("toggles"), 1,
                         "pause / lecture repetes pendant le glissement")
        _call(tl, "_endScrub", 160)
        self.assertEqual(self.win.property("toggles"), 2)
        self.assertTrue(self.win.property("play"), "la lecture n'a pas repris")
        self.assertEqual(self._list("seeks")[-1], 160)

    def test_glisser_a_l_arret_ne_lance_pas_la_lecture(self):
        tl = self._child(self.win, "syncTimeline")
        _call(tl, "_beginScrub", 100)
        _call(tl, "_endScrub", 140)
        self.assertEqual(self.win.property("toggles"), 0)
        self.assertFalse(self.win.property("play"))


class SyncPageKeysTest(_QmlCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sync = SyncController()
        cls.settings = SettingsController()
        cls.app_stub = _AppStub()
        ctx = cls.engine.rootContext()
        ctx.setContextProperty("Sync", cls.sync)
        ctx.setContextProperty("Settings", cls.settings)
        ctx.setContextProperty("App", cls.app_stub)

    def setUp(self):
        QTest.qWait(20)
        s = self.sync
        s._left = str(self.cam / "absente_g.mp4")
        s._right = str(self.cam / "absente_d.mp4")
        s._left_fc = s._right_fc = 600
        s._left_out = s._right_out = 599
        s._left_cur = s._right_cur = 250
        s._left_playing = s._right_playing = False
        for name in ("leftVideoChanged", "rightVideoChanged", "leftMetaChanged",
                     "rightMetaChanged", "leftCurrentFrameChanged",
                     "rightCurrentFrameChanged", "leftOutFrameChanged",
                     "rightOutFrameChanged", "leftPlayingChanged", "rightPlayingChanged",
                     "bothVideosSelectedChanged"):
            getattr(s, name).emit()
        self.assertTrue(s.bothVideosSelected)
        self.win = self._load(PAGE_QML, "page.qml")
        self.page = self._child(self.win, "page")
        QTest.qWait(30)

    def _key(self, key, mod=Qt.NoModifier):
        QTest.keyClick(self.win, key, mod)
        QTest.qWait(20)

    def test_origine_et_fin(self):
        self._key(Qt.Key_End)
        self.assertEqual(self.sync.leftCurrentFrame, 599)
        self._key(Qt.Key_Home)
        self.assertEqual(self.sync.leftCurrentFrame, 0)

    def test_les_fleches_marchent_toujours(self):
        self._key(Qt.Key_Right)
        self.assertEqual(self.sync.leftCurrentFrame, 251)
        self._key(Qt.Key_Left)
        self.assertEqual(self.sync.leftCurrentFrame, 250)

    def test_espace_lance_la_lecture(self):
        self._key(Qt.Key_Space)
        self.assertTrue(self.sync.leftPlaying)
        self._key(Qt.Key_Space)
        self.assertFalse(self.sync.leftPlaying)

    def test_ctrl_g_puis_entree_rend_les_raccourcis(self):
        self._key(Qt.Key_G, Qt.ControlModifier)
        panels = [p for p in self.win.findChildren(QObject)
                  if p.property("gotoEditing") is not None and p.property("sideLabel")]
        editing = [p for p in panels if p.property("gotoEditing")]
        self.assertEqual(len(editing), 1, "Ctrl+G doit ouvrir la saisie du lecteur actif")
        self._type("0:10")
        self._key(Qt.Key_Return)
        self.assertEqual(self.sync.leftCurrentFrame, 300)
        self.assertFalse(editing[0].property("gotoEditing"))
        # Le clavier est rendu a la page : la fleche avance d'une image.
        self._key(Qt.Key_Right)
        self.assertEqual(self.sync.leftCurrentFrame, 301)


if __name__ == "__main__":
    unittest.main()
