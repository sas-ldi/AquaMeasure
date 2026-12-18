"""Barre du haut : rien ne se chevauche, à toutes les largeurs (septième juge).

À 1366 px, sur Calibration, le bouton « Importer » touchait le point d'état et
le mot « Déconnectée ». Une seule règle de place pour toute la barre, sur sa
largeur réelle (Main.qml, `topBar.barStage`) : d'abord le nom de session part,
puis le mot d'état (le point reste), puis les pastilles neutres vont dans le
menu. « Importer » reste visible (lot G : plus de pastille « en problème »).

Vraie fenêtre `Main.qml`, vrai `AppController`, fausses sessions (une session
active).
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_video_layout_qml as vl  # noqa: E402
from PySide6.QtCore import QPointF, QUrl  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

WIDTHS = ((1366, 768), (1440, 900), (1920, 1080), (2560, 1440))
PAGES = {"Sessions": 7, "Calibration": 3, "Mesure": 4}
# Éléments de la barre du haut, de gauche à droite.
BAR_ITEMS = ("topBarLogo", "mainMenuButton", "mainTabStrip", "sessionBarName",
             "sessionChip", "sessionChipFold", "sessionProblemChip", "sessionBarAddButton",
             "topBarMachineDot", "topBarMachineWord")
TOLERANCE = 0.5


def shown(item):
    while item is not None:
        if not item.isVisible() or item.opacity() < 0.5:
            return False
        item = item.parentItem()
    return True


class TopBarRoomTest(unittest.TestCase):
    report: dict = {}
    @classmethod
    def setUpClass(cls):
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        cls.qml_main = vl.APP_ROOT / "qml" / "Main.qml"
        # Conditions de l'application (septième juge à froid) : IBM Plex
        # livrée et le logo, plus larges que la police système seule.
        import main as app_main

        app_main._load_bundled_fonts(vl.APP_ROOT / "resources" / "fonts")
        logo = vl.APP_ROOT / "resources" / "logo_ird.png"
        cls.engine.rootContext().setContextProperty("AppLogoUrl", QUrl.fromLocalFile(str(logo)))
        sessions = cls.sessions
        sessions._with_active = True
        sessions.selectSession(sessions.row("s-recif"))
        sessions.set_active("s-recif")
        sessions.selectedChanged.emit()
        sessions.activeSessionChanged.emit()
        # Lot S3 : le voyant de la machine n'existe que connectée (ou en
        # erreur). La règle de place se juge dans ce cas, le plus serré.
        device = cls.controller.device()
        device._connected = True
        device.connectedChanged.emit()

    @classmethod
    def tearDownClass(cls):
        device = cls.controller.device()
        device._connected = False
        device.connectedChanged.emit()
        vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def main_window(self, page, width, height):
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
        QTest.qWait(600)
        return window

    def bar_boxes(self, window):
        bar = next(i for i in vl.tree(window) if i.objectName() == "topBar")
        boxes = []
        for item in vl.tree(window):
            if item.objectName() not in BAR_ITEMS or not shown(item) or item.width() <= 0:
                continue
            top_left = item.mapToItem(bar, QPointF(0, 0))
            boxes.append((item.objectName(), top_left.x(), top_left.x() + item.width()))
        return bar, sorted(boxes, key=lambda b: b[1])

    def test_rien_ne_se_chevauche_a_aucune_largeur(self):
        for page_name, page in PAGES.items():
            for width, height in WIDTHS:
                with self.subTest(page=page_name, width=width):
                    window = self.main_window(page, width, height)
                    bar, boxes = self.bar_boxes(window)
                    names = [b[0] for b in boxes]
                    for (a, _ax, a_right), (b, b_left, _bx) in zip(boxes, boxes[1:]):
                        self.assertLessEqual(a_right, b_left + TOLERANCE,
                                             f"{a} chevauche {b} ({page_name}, {width} px) : {boxes}")
                    self.assertLessEqual(boxes[-1][2], bar.width() + TOLERANCE, boxes)
                    self.assertIn("topBarMachineDot", names, "le point d'état reste")
                    if page_name != "Sessions":
                        # « Importer » reste visible, avec les pastilles ou leur
                        # menu replié. Lot G : plus de pastille ambre « en problème ».
                        self.assertIn("sessionBarAddButton", names, boxes)
                        self.assertNotIn("sessionProblemChip", names, boxes)
                        chips = [b for b in boxes if b[0] == "sessionChip"]
                        self.assertTrue("sessionChipFold" in names or len(chips) >= 5, boxes)
                    window.close()
                    QTest.qWait(50)

    def test_ordre_de_repli(self):
        """Le nom part avant le mot d'état, qui part avant les pastilles."""
        stages = []
        for width, height in WIDTHS:
            window = self.main_window(PAGES["Calibration"], width, height)
            bar = next(i for i in vl.tree(window) if i.objectName() == "topBar")
            stages.append(int(bar.property("barStage")))
            names = [b[0] for b in self.bar_boxes(window)[1]]
            stage = stages[-1]
            self.assertEqual("sessionBarName" in names, stage == 0, (width, stage, names))
            self.assertEqual("topBarMachineWord" in names, stage < 2, (width, stage, names))
            self.assertEqual("sessionChipFold" in names, stage >= 3, (width, stage, names))
            window.close()
            QTest.qWait(50)
        self.assertEqual(stages, sorted(stages, reverse=True), "plus large, moins replié")

    def test_libelle_long_et_sync_ok(self):
        """Septième juge à froid (juge8, 01i3 à 1366 px) : « Importer la mire
        1920 × 1080 » passait sous « ● Sync OK », le point recouvrait un
        chiffre. La règle compte la vraie largeur du bouton ; s'il le faut,
        il dit « Importer la mire » (format en infobulle). Lot S3 : « Sync
        OK » est retiré de la barre (la coche de l'onglet le dit)."""
        from src.controllers.session_controller import IMPORT_MIRE_LABEL, SessionController

        detail = self.sessions._details["s-recif"]
        saved = dict(detail["next"])
        # Lot G : le libellé long est celui de l'étape, le court le remède de
        # la règle (`_with_import_flag`) ; plus de format dans le bouton.
        detail["next"] = SessionController._with_import_flag(
            {"label": IMPORT_MIRE_LABEL, "kind": "load_calibration_videos"})
        long_label, short_label = detail["next"]["label"], detail["next"]["shortLabel"]
        self.assertEqual((long_label, short_label), ("Importer la vidéo de la mire", "Importer la mire"))
        self.addCleanup(lambda: detail.__setitem__("next", saved))
        with patch("src.util.paths.sync_exists", return_value=True), \
                patch("src.util.paths.calibration_exists", return_value=True):
            self.controller.projectStateChanged.emit()
            self.sessions.selectedChanged.emit()
            # La plus petite fenêtre permise (minimumWidth de Main.qml).
            first = self.main_window(PAGES["Calibration"], *WIDTHS[0])
            smallest = (int(first.property("minimumWidth")), int(first.property("minimumHeight")))
            first.close()
            for page_name, page in PAGES.items():
                if page_name == "Sessions":
                    continue
                for width, height in (smallest,) + WIDTHS:
                    with self.subTest(page=page_name, width=width):
                        window = self.main_window(page, width, height)
                        bar, boxes = self.bar_boxes(window)
                        names = [b[0] for b in boxes]
                        self.assertNotIn("topBarSyncStatus", names)
                        self.assertIn("topBarMachineDot", names, "le point de la machine reste")
                        for (a, _ax, a_right), (b, b_left, _bx) in zip(boxes, boxes[1:]):
                            self.assertLessEqual(a_right, b_left + TOLERANCE,
                                                 f"{a} chevauche {b} ({page_name}, {width} px) : {boxes}")
                        self.assertLessEqual(boxes[-1][2], bar.width() + TOLERANCE, boxes)
                        button = next(i for i in vl.tree(window) if i.objectName() == "sessionBarAddButton")
                        text = str(button.property("text"))
                        self.assertIn(text, (long_label, short_label))
                        if width >= 1920:
                            self.assertEqual(text, long_label, "la place ne manque pas : le libellé entier")
                        stack, label = [button], None
                        while stack and label is None:
                            item = stack.pop()
                            if item is not button and item.property("text") == text \
                                    and item.property("truncated") is not None:
                                label = item
                            stack.extend(item.childItems())
                        self.assertIsNotNone(label)
                        self.assertFalse(label.property("truncated"), f"jamais d'ellipse : {text}")
                        window.close()
                        QTest.qWait(50)
            self.controller.projectStateChanged.emit()


if __name__ == "__main__":
    unittest.main()
