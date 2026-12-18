"""Les icônes de l'application se dessinent dès l'image suivante.

Troisième juge (30/11/2026) : coches des tuiles et icône du bandeau absentes
de la fenêtre Importer, icône de la carte « Calibration enregistrée » et du
bouton « Importer » devenu principal absentes aussi. `SessionBar.Glyph` était
une image SVG en `data:` : chaque changement de nom ou de teinte la
rechargeait, et l'icône restait vide jusqu'au tour de boucle suivant, plus
longtemps quand le fil de l'interface était occupé. Le tracé est désormais
dessiné tout de suite.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QSG_RENDER_LOOP", "basic")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtQuick import QQuickView  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import main as app_main  # noqa: E402

app_main._setup_paths()

TINTS = {"red": (0xFF, 0x00, 0x00), "blue": (0x00, 0x00, 0xFF)}


def _count(image, rgb) -> int:
    n = 0
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if abs(c.red() - rgb[0]) < 90 and abs(c.green() - rgb[1]) < 90 and abs(c.blue() - rgb[2]) < 90:
                n += 1
    return n


class GlyphImmediateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)
        cls._tmp = tempfile.TemporaryDirectory(prefix="glyph_")
        cls.qml = Path(cls._tmp.name) / "glyph.qml"
        cls.qml.write_text(
            "import QtQuick\nimport AquaMeasure\n"
            "Rectangle { width: 64; height: 64; color: \"#000000\"\n"
            " property string glyphName: \"check\"\n property color glyphTint: \"#ff0000\"\n"
            " SessionBar.Glyph { x: 8; y: 8; width: 48; height: 48; weight: 3;"
            " name: parent.glyphName; tint: parent.glyphTint }\n}\n",
            encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self.view = QQuickView()
        self.view.engine().addImportPath(str(self.qml_root))
        self.view.setSource(QUrl.fromLocalFile(str(self.qml)))
        self.assertEqual([e.toString() for e in self.view.errors()], [])
        self.view.show()

    def tearDown(self):
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()

    def test_premiere_image_deja_dessinee(self):
        # Aucun tour de boucle entre l'affichage et la capture.
        self.assertGreater(_count(self.view.grabWindow(), TINTS["red"]), 40)

    def test_changer_de_teinte_ou_de_nom_ne_vide_pas_l_icone(self):
        root = self.view.rootObject()
        self.app.processEvents()
        root.setProperty("glyphTint", "#0000ff")
        self.assertGreater(_count(self.view.grabWindow(), TINTS["blue"]), 40, "teinte changée : icône vide")
        root.setProperty("glyphName", "checkCircle")
        self.assertGreater(_count(self.view.grabWindow(), TINTS["blue"]), 80, "nom changé : icône vide")


if __name__ == "__main__":
    unittest.main()
