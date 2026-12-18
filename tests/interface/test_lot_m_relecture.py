"""Relecture indépendante du lot M (27/11/2026) : défauts sans moteur QML.

- point 5 : cadre de l'IA enregistré avec l'espèce vidée, le message citait
  l'espèce proposée par l'IA alors que la ligne n'est pas identifiée ;
- point 7 : le cache des décalages droite / gauche se fiait à `id()` de
  tableaux réutilisables après une recalibration.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtTest import QSignalSpy  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import main as app_main  # noqa: E402

app_main._setup_paths()

from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.fish_controller import FishController  # noqa: E402
from src.controllers.measure_controller import MeasureController  # noqa: E402


class SavedNoticeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_cadre_ia_enregistre_sans_espece_ne_cite_pas_l_ia(self):
        measure = MeasureController()
        fish = SimpleNamespace(frameCountReady=False, fishCount=0, lastBoxCount=0,
                               selectedFishIndex=-1, setSelectedFishIndex=lambda _i: None,
                               clearFocusBox=lambda: None)
        data = DataController(measure, fish)
        row = {"ann_id": "a1", "species": "Chaetodon auriga", "family": "Chaetodontidae",
               "genus": "Chaetodon", "identification_status": "unreviewed",
               "measurement_mm": 128.0}
        data._registry.set_rows([row])
        saved = QSignalSpy(data.fishSaved)
        result = {
            "out": {"ann_id": "a1", "species": "Chaetodon auriga", "measurement_mm": 128.0},
            "manual": False,
            "species": "Chaetodon auriga",
            # Fiche enregistrée avec les trois rangs vidés par la personne.
            "identification": ("", "", ""),
        }
        with patch.object(data, "refreshRegistry"), patch.object(data, "_focus_observation"), \
                patch.object(data, "refreshFishialSessionPreview"):
            data._finish_observation_added(result)
        self.assertEqual(saved.count(), 1, data.statusText)
        message = saved.at(0)[1]
        self.assertNotIn("Chaetodon", message)
        self.assertIn("non identifié", message)
        self.assertIn("128", message)


class RightShiftCacheTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_recalibration_au_meme_index_recalcule_le_decalage(self):
        measure = MeasureController()
        fish = FishController(measure)
        rng = np.random.default_rng(3)
        left = (rng.random((300, 400, 3)) * 255).astype(np.uint8)
        right = np.roll(left, -37, axis=1)
        token = {"value": 1}
        box = {"x1": 150.0, "y1": 100.0, "x2": 250.0, "y2": 180.0}
        with patch.object(measure, "rectified_pair", return_value=(left, right, None, None)), \
                patch.object(measure, "rect_mapping_token", side_effect=lambda: token["value"]):
            first = fish._project_boxes_right([dict(box)])
            self.assertTrue(first[0]["stereoProjected"])
            self.assertAlmostEqual(first[0]["x1"], 150.0 - 37, delta=1.5)
            # Recalibration : les MÊMES tableaux (même id) reçoivent une autre
            # paire, où le décalage vaut 20 px.
            left[:] = (rng.random((300, 400, 3)) * 255).astype(np.uint8)
            right[:] = np.roll(left, -20, axis=1)
            token["value"] = 2
            second = fish._project_boxes_right([dict(box)])
        self.assertTrue(second[0]["stereoProjected"])
        self.assertAlmostEqual(second[0]["x1"], 150.0 - 20, delta=1.5)

    def test_meme_contenu_meme_cle_contenu_change_cle_change(self):
        measure = MeasureController()
        fish = FishController(measure)
        left = np.zeros((64, 64, 3), dtype=np.uint8)
        right = np.zeros((64, 64, 3), dtype=np.uint8)
        with patch.object(measure, "rectified_pair", return_value=(left, right, None, None)):
            _l, _r, first = fish._rectified_now()
            _l, _r, again = fish._rectified_now()
            left[:] = 200
            _l, _r, changed = fish._rectified_now()
        self.assertEqual(first, again)
        self.assertNotEqual(first, changed)


if __name__ == "__main__":
    unittest.main()
