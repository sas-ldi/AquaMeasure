"""Test « environnement » : des poids sur ce poste doivent donner une IA qui marche.

Ce test ne simule rien. Il regarde les poids réellement présents sur le poste
et l'environnement Python réellement installé, puis fait tourner la détection
par défaut et Fishial sur une image. Il échoue quand des poids sont là mais
que l'IA reste muette : c'est exactement la panne du 29/11/2026 (torch absent,
archive Fishial jamais extraite, `albumentations` manquant) qu'aucun test ne
voyait.

Il n'est sauté que pour une raison écrite : torch absent (édition sans IA),
ou aucun poids sur ce poste (copie de travail sans `annotations/models`).
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for path in (APP_ROOT, REPO_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

TORCH_ABSENT = (
    "torch absent de cet environnement Python : détection PyTorch et Fishial "
    "ne peuvent pas tourner ici (lancez interface/scripts/run.bat, "
    "qui l'installe et dit ce qui a échoué)"
)


def _torch_missing() -> bool:
    return importlib.util.find_spec("torch") is None


def _frame() -> np.ndarray:
    """Image synthétique : le test vérifie que la chaîne tourne, pas ce
    qu'elle trouve (les résultats sur la vidéo du client sont dans
    docs/DETECTEURS.md, section « PC sans carte graphique »)."""
    rng = np.random.default_rng(7)
    return rng.integers(0, 255, size=(720, 1280, 3), dtype=np.uint8)


class DetectionEnvironmentTest(unittest.TestCase):
    def test_des_poids_presents_donnent_une_detection_qui_tourne(self):
        from fish_detectors import store
        from fish_detectors.registry import DetectorRegistry

        with tempfile.TemporaryDirectory() as tmp, patch.object(
            store, "state_path", return_value=Path(tmp) / "detectors.state.json",
        ):
            # Registre neuf, sans choix enregistré : le défaut d'une installation.
            reg = DetectorRegistry()
            with_weights = [
                spec.id for spec in reg.specs()
                if reg.status(spec.id).weights is not None
            ]
            if not with_weights:
                self.skipTest("aucun poids de détecteur sur ce poste (annotations/models vide)")
            usable = [i for i in with_weights if reg.status(i).usable]
            if not usable and _torch_missing():
                self.skipTest(TORCH_ABSENT)
            active = reg.active_id
            status = reg.status(active)
            self.assertTrue(
                status.usable,
                f"poids présents ({', '.join(with_weights)}) mais détecteur par défaut "
                f"« {active} » indisponible : {status.reason()}",
            )
            start = time.perf_counter()
            boxes = reg.detect(_frame(), detector_id=active)
            elapsed = time.perf_counter() - start
            self.assertIsInstance(boxes, list)
            print(f"\n[environnement] détecteur par défaut {active} : "
                  f"{elapsed:.2f} s au premier appel", file=sys.stderr)


class FishialEnvironmentTest(unittest.TestCase):
    def test_un_modele_fishial_present_propose_une_espece(self):
        import fishial_classify as fc

        model_there = (fc.default_model_dir() / "model.pt").is_file()
        if not model_there and fc.archive_path() is None:
            self.skipTest("modèle Fishial absent de ce poste (ni dossier ni archive)")
        if _torch_missing():
            self.skipTest(TORCH_ABSENT)
        self.assertEqual(
            fc.unavailable_reason(), "",
            "modèle Fishial présent mais moteur incomplet",
        )
        self.assertTrue(fc.is_available())
        crop = _frame()[200:360, 300:700]
        start = time.perf_counter()
        result = fc.classify_crop(crop)
        elapsed = time.perf_counter() - start
        self.assertTrue(result.get("species_name"), f"aucune espèce proposée : {result}")
        self.assertIn(fc.engine_device(), ("cpu", "cuda"))
        print(f"\n[environnement] Fishial sur {fc.engine_device()} : "
              f"{elapsed:.1f} s pour la première proposition", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
