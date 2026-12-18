"""Fishial reste le socle de detection et d'identification de l'application."""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for path in (APP_ROOT, REPO_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from fish_detectors.registry import _PREFERRED  # noqa: E402
from src.backend.tracking_worker import TrackingWorker  # noqa: E402
from src.controllers.fish_controller import FishController, _DetectWorker  # noqa: E402

# Taille de `detector_v26_n3/model.pt` (archive Fishial du 07/12/2026).
FISHIAL_MODEL_BYTES = 131_193_007


class FishialDefaultPipelineTest(unittest.TestCase):
    def test_fishial_detector_is_the_first_fresh_install_choice(self):
        self.assertEqual(_PREFERRED[0], "fishial-detector-v26")

    def test_la_fiche_fishial_du_catalogue_dit_vrai(self):
        """Fiche corrigée le 07/12/2026 : YOLO26 nano, 131 Mo (et non 108),
        entrée native 640, inférence 1280 retenue ; texte en UTF-8 lisible."""
        import json

        from fish_detectors import store

        path = store.builtin_catalog_path()
        text = path.read_bytes().decode("utf-8")
        self.assertNotIn("�", text, "caractère illisible dans le catalogue")
        entry = next(e for e in json.loads(text)["detectors"] if e["id"] == "fishial-detector-v26")
        self.assertEqual(entry["size_bytes"], FISHIAL_MODEL_BYTES)
        self.assertEqual(entry["imgsz"], 1280)
        for words in ("YOLO26 nano", "640 px", "1280 px"):
            self.assertIn(words, entry["description"])
        # D21 révisée : ce que le sélecteur dit, en peu de mots.
        for words in ("plus de petits poissons", "une demi-seconde par image sur processeur"):
            self.assertIn(words, entry["description"])
        self.assertLessEqual(len(entry["description"].split()), 30)
        self.assertEqual(entry["label"], "Fishial - détection + classification")
        weights = REPO_ROOT / "annotations" / "models" / "detector_v26_n3" / "model.pt"
        for folder in store.model_search_dirs():
            candidate = Path(folder) / "detector_v26_n3" / "model.pt"
            if candidate.is_file():
                weights = candidate
                break
        if weights.is_file():
            self.assertEqual(weights.stat().st_size, entry["size_bytes"], "taille du vrai fichier")

    def test_les_deux_editions_embarquent_le_detecteur_fishial(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "prepare_release_models", REPO_ROOT.parent / "scripts" / "prepare_release_models.py")
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        # BUNDLED_FILES part dans les deux éditions, quelle que soit la liste du catalogue.
        self.assertIn("detector_v26_n3/model.pt", release.BUNDLED_FILES)
        self.assertIn("fish_detect_public.onnx", release.BUNDLED_FILES)

    def test_detection_worker_calls_the_full_detection_classification_facade(self):
        """Le second étage Fishial tourne toujours, mais APRÈS les cadres.

        Sur processeur, classer 17 poissons prenait ~18 s avant le premier
        cadre (30/11/2026) : les cadres partent dès la détection, puis
        chaque cadre reçoit son espèce, l'un après l'autre.
        """
        frame = np.zeros((20, 30, 3), dtype=np.uint8)
        detected = [{
            "x1": 1.0,
            "y1": 2.0,
            "x2": 10.0,
            "y2": 12.0,
            "cls_name": "fish",
            "conf": 0.91,
        }]
        fake_facade = types.ModuleType("fish_detect")
        calls = []

        def detect_fish(image, conf, classify_species):
            calls.append((image, conf, classify_species))
            return detected

        fake_facade.detect_fish = detect_fish
        fake_registry = SimpleNamespace(
            is_available=lambda: True,
            active_spec=lambda: SimpleNamespace(label="Fishial"),
            unavailable_reason=lambda: "",
        )
        events = []
        worker = _DetectWorker(frame, 0.37)
        worker.finished_ok.connect(lambda boxes, _image: events.append(("cadres", boxes)))
        worker.species_ready.connect(lambda index, box: events.append(("espece", index, box)))

        def classify_boxes(image, boxes):
            self.assertIs(image, frame)
            return [dict(box, species_name="Acanthurus triostegus", species_conf=0.82)
                    for box in boxes]

        with patch.dict(sys.modules, {"fish_detect": fake_facade}), patch(
            "fish_detectors.registry", return_value=fake_registry
        ), patch("fishial_classify.is_available", return_value=True), patch(
            "fishial_classify.classify_boxes", side_effect=classify_boxes
        ):
            worker.run()

        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0][0], frame)
        self.assertEqual(calls[0][1:], (0.37, False), "les cadres n'attendent pas les espèces")
        self.assertEqual([e[0] for e in events], ["cadres", "espece"])
        boxes = events[0][1]
        self.assertNotIn("species_name", boxes[0], "cadres d'abord, sans espèce")
        _kind, index, box = events[1]
        self.assertEqual(index, 0)
        self.assertEqual(box["species_name"], "Acanthurus triostegus")
        self.assertEqual(box["species_conf"], 0.82)
        self.assertEqual(box["conf"], 0.91)

    def test_qml_payload_keeps_both_detection_and_fishial_scores(self):
        # `_boxes_for_qml` calcule aussi les pictogrammes de comportement.
        # On branche la vraie methode sur le faux controleur plutot qu'un
        # bouchon : le test verifie ainsi la charge utile reellement envoyee
        # a QML, pictogrammes compris.
        fake_controller = SimpleNamespace(
            _measure=SimpleNamespace(leftAbsFrame=4),
            _grazing_intervals=lambda: [],
            _validated_track_label=lambda *_: ("", ""),
            _grazing_index={},
            _grazing_index_source=None,
        )
        fake_controller._active_interval_badges = (
            lambda *args, **kwargs: FishController._active_interval_badges(
                fake_controller, *args, **kwargs,
            )
        )
        rows = FishController._boxes_for_qml(fake_controller, [{
            "x1": 1,
            "y1": 2,
            "x2": 10,
            "y2": 12,
            "conf": 0.91,
            "cls_name": "fish",
            "species_name": "Acanthurus triostegus",
            "species_conf": 0.82,
        }])

        self.assertEqual(rows[0]["speciesName"], "Acanthurus triostegus")
        self.assertEqual(rows[0]["speciesConf"], 0.82)
        self.assertEqual(rows[0]["conf"], 0.91)

    def test_interactive_tracking_frame_requests_fishial_classification(self):
        worker = TrackingWorker()
        expected = [{"track_id": 3, "species_name": "Chromis viridis"}]
        received = []
        worker.frameTracked.connect(
            lambda generation, frame, boxes: received.append(
                (generation, frame, boxes)
            )
        )

        with patch.object(worker, "_process", return_value=expected) as process:
            worker._track_single(17, 6)

        process.assert_called_once_with(
            17,
            generation=6,
            classify_species=True,
        )
        self.assertEqual(received, [(6, 17, expected)])


if __name__ == "__main__":
    unittest.main()
