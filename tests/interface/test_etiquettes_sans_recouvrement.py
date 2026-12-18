"""Juge final du 07/12/2026 : sur la vue Mesure, l'étiquette « Non identifié »
du poisson ouvert recouvrait le début de « piste 2 · poisson · tracé à la
main », celle du même cadre. Une seule étiquette par cadre, et deux
étiquettes voisines ne se recouvrent jamais (la seconde passe dessous).

Lancement : python -m unittest tests.test_etiquettes_sans_recouvrement
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QUrl  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
sys.path.insert(0, str(APP_ROOT))
import main as app_main  # noqa: E402

FOCUS = {"valid": True, "annId": "ann-1", "label": "Non identifié",
         "x1": 1049.7, "y1": 954.3, "x2": 1160.6, "y2": 1036.2}


def box(x1, y1, x2, y2, **extra):
    base = {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "trackId": -1, "conf": 0.0,
            "clsName": "fish", "speciesName": "", "manualDraw": False, "savedAnnId": ""}
    base.update(extra)
    return base


class EtiquettesSansRecouvrementTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        cls.engine = QQmlApplicationEngine()
        cls.engine.addImportPath(str(app_main._prepare_qml_module(APP_ROOT)))

    def setUp(self):
        self.component = QQmlComponent(self.engine)
        self.component.setData(b"""
            import QtQuick
            import QtQuick.Window
            import AquaMeasure
            Window {
                width: 780; height: 585; visible: true
                VideoOverlayCanvas {
                    objectName: "overlay"
                    anchors.fill: parent
                    frameWidth: 1920; frameHeight: 1440
                    viewScale: 0.4; contentOx: 0; contentOy: 0
                }
            }
        """, QUrl("inline:etiquettes.qml"))
        for _ in range(100):
            if not self.component.isLoading():
                break
            QTest.qWait(20)
        self.window = self.component.create()
        self.assertIsNotNone(self.window, [str(e) for e in self.component.errors()])
        self.overlay = self.window.findChild(QObject, "overlay")

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.component.deleteLater()
        self.app.processEvents()

    def labels(self, boxes, focus):
        self.overlay.setProperty("boxes", boxes)
        self.overlay.setProperty("focusBox", focus)
        self.overlay.setProperty("paintedLabels", [])
        for _ in range(100):
            QTest.qWait(20)
            got = self.overlay.property("paintedLabels")
            got = got.toVariant() if hasattr(got, "toVariant") else got
            if got:
                return [dict(r) for r in got]
        self.fail("aucune étiquette peinte")

    def assert_no_overlap(self, rects):
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                overlap = (a["x"] < b["x"] + b["w"] and a["x"] + a["w"] > b["x"]
                           and a["y"] < b["y"] + b["h"] and a["y"] + a["h"] > b["y"])
                self.assertFalse(overlap, f"« {a['text']} » recouvre « {b['text']} »")

    def test_poisson_ouvert_une_seule_etiquette(self):
        # Le cadre tracé à la main du poisson ouvert, et la fiche ouverte.
        same = box(FOCUS["x1"], FOCUS["y1"], FOCUS["x2"], FOCUS["y2"],
                   trackId=2, manualDraw=True, savedAnnId="ann-1")
        rects = self.labels([same], FOCUS)
        self.assertEqual([r["text"] for r in rects], ["Non identifié"])

    def test_etiquettes_voisines_l_une_sous_l_autre(self):
        # Deux cadres au même coin (un autre poisson enregistré collé au
        # poisson ouvert). Lot U : un cadre qui n'est pas encore un poisson
        # n'a plus d'étiquette ; un poisson enregistré porte son numéro.
        other = box(FOCUS["x1"] + 4, FOCUS["y1"] + 2, FOCUS["x2"] + 30, FOCUS["y2"] + 10,
                    trackId=2, manualDraw=True, savedAnnId="ann-2")
        self.overlay.setProperty("numbers", {"ann-1": 2, "ann-2": 3})
        rects = self.labels([other], FOCUS)
        self.assertEqual(sorted(r["text"] for r in rects), ["2 · Non identifié", "3"])
        self.assert_no_overlap(rects)

    def test_fiche_ouverte_seule_etiquette_nommee_des_deux_cotes(self):
        """Lot X. Casse volontaire : le cadre choisi garde son étiquette bleue
        (« 3 · Cheilopogon abei » sur le poisson 2 ouvert, essai du 17/12)."""
        self.overlay.setProperty("numbers", {"ann-1": 2, "ann-2": 3})
        # Un autre poisson enregistré au même endroit, choisi par l'écran, et
        # une proposition de l'IA choisie de même : ni l'un ni l'autre ne
        # parle à la place de la fiche.
        twin = box(FOCUS["x1"] + 12, FOCUS["y1"], FOCUS["x2"] + 12, FOCUS["y2"],
                   savedAnnId="ann-2", speciesName="Cheilopogon abei")
        proposal = box(200, 200, 300, 260, speciesName="Echeneis naucrates")
        for is_left in (True, False):
            self.overlay.setProperty("isLeft", is_left)
            for chosen in (0, 1):
                self.overlay.setProperty("selectedBoxIndex", chosen)
                rects = self.labels([dict(twin, stereoProjected=True),
                                     dict(proposal, stereoProjected=True)], FOCUS)
                strong = [r["text"] for r in rects if r["strong"]]
                self.assertEqual(strong, ["2 · Non identifié"], (is_left, chosen))
                self.assertEqual(sorted(r["text"] for r in rects), ["2 · Non identifié", "3"],
                                 (is_left, chosen))


if __name__ == "__main__":
    unittest.main()
