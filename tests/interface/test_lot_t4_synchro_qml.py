"""Lot T, équipe T4 : le lecteur et la ligne d'attente de Synchronisation.

E3 (essai Madagascar du 17/12/2026) : le lecteur vise le milieu de l'image ;
sur la frontière exacte il montrait l'image d'avant, et un décalage juste de
−1 a été corrigé en 0 à l'œil. R-ATTENTE : la détection du flash montre la
ligne d'attente commune (`ProgressLine`) et elle seule.

Ce module n'importe pas le moteur `aquameasure` (PyQt6) : le greffon
QtMultimedia de PySide6 ne se charge plus après lui.
"""

from __future__ import annotations

import math
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlExpression  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for p in (str(APP_ROOT), str(Path(__file__).resolve().parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_video_layout_qml as vl  # noqa: E402

QML = APP_ROOT / "qml"
_APP = QApplication.instance() or QApplication([])


# ── E3 : conversions image ↔ milliseconde du lecteur ───────────────────────

class ConversionsDuLecteurTest(unittest.TestCase):
    RATES = (29.97, 30.0, 59.94, 60.0)
    # Autour du flash de la mire (72, 73), de celui de la prise (8661, 8663)
    # et loin dans une vidéo d'une heure.
    FRAMES = (0, 1, 2, 29, 30, 59, 60, 71, 72, 73, 74, 999, 1000, 1001, 8661, 8663, 107999, 215999)

    @classmethod
    def setUpClass(cls):
        cls.engine = QQmlEngine()
        cls.component = QQmlComponent(
            cls.engine, QUrl.fromLocalFile(str(QML / "components" / "SyncVideoPlayer.qml")))
        while cls.component.isLoading():
            QTest.qWait(10)
        cls.player = cls.component.create()
        assert cls.player is not None, [str(e) for e in cls.component.errors()]
        cls.player.setProperty("frameCount", 1_000_000)

    @classmethod
    def tearDownClass(cls):
        cls.player.deleteLater()
        del cls.component
        del cls.engine

    def _call(self, script: str):
        expr = QQmlExpression(self.engine.contextForObject(self.player), self.player, script)
        value = expr.evaluate()
        self.assertFalse(expr.hasError(), expr.error().toString())
        return value[0] if isinstance(value, tuple) else value

    def test_une_image_se_vise_en_son_milieu(self):
        for fps in self.RATES:
            self.player.setProperty("fps", fps)
            for f in self.FRAMES:
                with self.subTest(fps=fps, frame=f):
                    ms = self._call(f"frameToMs({f})")
                    start, end = f * 1000.0 / fps, (f + 1) * 1000.0 / fps
                    self.assertEqual(ms, int(ms), "le lecteur prend des millisecondes entières")
                    # Loin des deux frontières : au moins le tiers d'une image.
                    self.assertGreater(ms - start, (end - start) / 3)
                    self.assertGreater(end - ms, (end - start) / 3)

    def test_aller_retour_exact(self):
        for fps in self.RATES:
            self.player.setProperty("fps", fps)
            for f in self.FRAMES:
                with self.subTest(fps=fps, frame=f):
                    self.assertEqual(self._call(f"msToFrame(frameToMs({f}))"), f)

    def test_les_frontieres_d_une_image_rendent_cette_image(self):
        for fps in self.RATES:
            self.player.setProperty("fps", fps)
            for f in self.FRAMES:
                start, end = f * 1000.0 / fps, (f + 1) * 1000.0 / fps
                # Début d'image rendu par le lecteur, tronqué ou arrondi à la
                # milliseconde ; dernière milliseconde entière de l'image.
                for ms in (math.floor(start), math.ceil(start), math.ceil(end) - 2):
                    with self.subTest(fps=fps, frame=f, ms=ms):
                        self.assertEqual(self._call(f"msToFrame({ms})"), f)

    def test_bornes_de_la_video(self):
        self.player.setProperty("fps", 60.0)
        self.player.setProperty("frameCount", 100)
        try:
            self.assertEqual(self._call("msToFrame(-50)"), 0)
            self.assertEqual(self._call("msToFrame(999999)"), 99)
        finally:
            self.player.setProperty("frameCount", 1_000_000)


# ── Écran : une seule forme d'attente, la ligne commune ─────────────────────

class LigneDAttenteALEcranTest(unittest.TestCase):
    report: dict = {}

    setUpClass = classmethod(lambda cls: vl.VideoLayoutQmlTest.setUpClass.__func__(cls))
    tearDownClass = classmethod(lambda cls: vl.VideoLayoutQmlTest.tearDownClass.__func__(cls))
    _window = vl.VideoLayoutQmlTest._window

    def setUp(self):
        self.controller.currentPage = 2
        self.warnings.clear()
        self.sync = self.controller.sync()

    def tearDown(self):
        self.sync._busy = False
        self.sync.busyChanged.emit()

    def _busy(self, text: str, percent: int) -> None:
        self.sync._busy = True
        self.sync.busyChanged.emit()
        self.sync._on_stage(text)
        self.sync._on_progress(percent)
        QTest.qWait(300)

    def test_la_detection_montre_la_ligne_commune_et_elle_seule(self):
        for width, height in ((1366, 768), (1920, 1080)):
            with self.subTest(width=width):
                window = self._window(vl.SYNC_QML, width, height)
                try:
                    self.assertIsNone(vl.find_visible(window, "syncProgressLine"), "au repos : rien")
                    self._busy("Recherche du flash à la fin des vidéos, caméra droite", 62)
                    line = vl.find_visible(window, "syncProgressLine")
                    self.assertIsNotNone(line)
                    self.assertEqual(line.property("text"), "Recherche du flash à la fin des vidéos, caméra droite")
                    self.assertAlmostEqual(line.property("value"), 0.62)
                    shown = {i.objectName(): str(i.property("text")) for i in vl.tree(window)
                             if i.isVisible() and i.objectName().startswith("progressLine")}
                    self.assertEqual(shown["progressLineCount"], "62 %")
                    self.assertEqual(shown["progressLineCancel"], "Annuler")
                    # Entière dans la zone des lecteurs, texte non coupé.
                    card = line.parentItem()
                    area = [i for i in vl.tree(window) if i.objectName() == "syncPlayersArea"][0]
                    box = card.mapRectToItem(area, card.boundingRect())
                    self.assertGreaterEqual(box.left(), 0)
                    self.assertLessEqual(box.right(), area.width())
                    label = [i for i in vl.tree(window) if i.objectName() == "progressLineText" and i.isVisible()][0]
                    self.assertLessEqual(label.property("implicitWidth"), label.width() + 0.5, "texte entier")
                    # Plus aucune autre barre ni pourcentage ailleurs sur la page.
                    bars = [i for i in vl.tree(window) if i.isVisible() and i.inherits("QQuickProgressBar")]
                    self.assertEqual(bars, [])
                    percents = [str(i.property("text")) for i in vl.tree(window)
                                if i.isVisible() and i.inherits("QQuickText")
                                and str(i.property("text") or "").endswith(" %")]
                    self.assertEqual(percents, ["62 %"])
                    self.assertIsNone(vl.find_visible(window, "syncStepButton"))
                    self.assertEqual([w for w in self.warnings if "Sync" in w or "ProgressLine" in w], [])
                finally:
                    self.tearDown()
                    window.close()

    def test_annuler_appelle_l_arret(self):
        window = self._window(vl.SYNC_QML, 1366, 768)
        self._busy("Recherche du flash autour du repère, caméra gauche", 10)
        button = vl.find_visible(window, "progressLineCancel")
        self.assertIsNotNone(button)
        with patch.object(self.sync._service, "cancel") as cancel:
            center = button.mapToScene(button.boundingRect().center()).toPoint()
            QTest.mouseClick(window, vl.Qt.LeftButton, vl.Qt.NoModifier, center)
            QTest.qWait(100)
        cancel.assert_called_once_with()

    def test_les_anciennes_formes_d_attente_ont_disparu(self):
        page = (QML / "pages" / "SyncPage.qml").read_text(encoding="utf-8")
        overlay = (QML / "components" / "SyncBusyOverlay.qml").read_text(encoding="utf-8")
        for gone in ("ProgressBar", "syncProgressStage", "syncProgressDetail", "Étape 1/3"):
            self.assertNotIn(gone, page)
        for gone in ("RotationAnimation", "Analyse en cours", "Gradient", '"#'):
            self.assertNotIn(gone, overlay)
        self.assertEqual(overlay.count("ProgressLine {"), 1)
        self.assertEqual(page.count("SyncBusyOverlay {"), 1)


if __name__ == "__main__":
    unittest.main()
