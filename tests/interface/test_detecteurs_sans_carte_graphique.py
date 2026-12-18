"""Détecteur par défaut sur un PC sans carte graphique, et ce que dit l'écran.

Cas vécu le 29/11/2026 : torch manquait, aucun détecteur n'était prêt, et le
registre retombait sur le premier modèle du catalogue, « AquaMeasure - modèle
maison », qui n'a aucun poids sur ce poste. La ligne « IA » disait
« Détection : AquaMeasure, indisponible » alors que d'autres poids étaient là.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for path in (APP_ROOT, REPO_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import importlib  # noqa: E402

from fish_detectors import cpu, store  # noqa: E402
from fish_detectors.backends import load_all  # noqa: E402
from fish_detectors.backends.onnx_yolo import OnnxYoloBackend  # noqa: E402
from fish_detectors.backends.sam3 import Sam3Backend  # noqa: E402
from fish_detectors.backends.ultralytics_yolo import UltralyticsBackend  # noqa: E402
from fish_detectors.registry import DetectorRegistry, _PREFERRED, _PREFERRED_CPU  # noqa: E402

load_all(store.repo_root())
# `fish_detectors.registry` désigne aussi la fonction exportée par le paquet :
# on prend le module lui-même.
registry_module = importlib.import_module("fish_detectors.registry")


class _IsolatedRegistry(unittest.TestCase):
    """Registre sur un dossier de poids vide, sans choix enregistré."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.models = self.root / "annotations" / "models"
        self.models.mkdir(parents=True)
        for target, value in (
            ("repo_root", self.root),
            ("model_search_dirs", (self.models,)),
            ("state_path", self.root / "camera_parameters" / "detectors.state.json"),
            ("user_catalog_path", self.root / "camera_parameters" / "detectors.local.json"),
            ("remote_catalog_path", self.root / "camera_parameters" / "detectors.remote.json"),
        ):
            patcher = patch.object(store, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # SAM 3 n'a pas de poids locaux : sur un poste où il serait prêt, il
        # fausserait les choix attendus ici. On le déclare indisponible.
        patcher = patch.object(
            Sam3Backend, "missing_requirements", classmethod(lambda cls: ["transformers"]),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def weights(self, *names: str) -> None:
        for name in names:
            (self.models / name).write_bytes(b"poids")

    def cpu_only(self):
        return patch.object(cpu, "cuda_possible", return_value=False)


class DefaultOnCpuTest(_IsolatedRegistry):
    def test_l_ordre_sur_processeur_commence_par_le_modele_onnx(self):
        self.assertEqual(registry_module.preferred_order(gpu=False)[0], "aquameasure-public-onnx")
        # Le poste équipé garde l'ordre du produit, Fishial en tête.
        self.assertEqual(registry_module.preferred_order(gpu=True), _PREFERRED)
        self.assertNotIn("aquameasure-public-onnx", _PREFERRED)
        self.assertEqual(_PREFERRED_CPU[0], "aquameasure-public-onnx")

    def test_pc_sans_carte_graphique_choisit_le_detecteur_rapide(self):
        self.weights("fish_detect_public.onnx", "fish_detect_public.pt", "cfd-yolov12x-1.00.pt")
        with self.cpu_only(), \
                patch.object(OnnxYoloBackend, "missing_requirements", classmethod(lambda cls: [])), \
                patch.object(UltralyticsBackend, "missing_requirements", classmethod(lambda cls: [])):
            reg = DetectorRegistry()
        self.assertEqual(reg.active_id, "aquameasure-public-onnx")
        self.assertTrue(reg.is_available())

    def test_poste_equipe_garde_l_ordre_du_produit(self):
        self.weights("fish_detect_public.onnx", "fish_detect_public.pt", "cfd-yolov12x-1.00.pt")
        with patch.object(cpu, "cuda_possible", return_value=True), \
                patch.object(OnnxYoloBackend, "missing_requirements", classmethod(lambda cls: [])), \
                patch.object(UltralyticsBackend, "missing_requirements", classmethod(lambda cls: [])):
            reg = DetectorRegistry()
        self.assertEqual(reg.active_id, "cfd-yolov12x")

    def test_sans_moteur_on_ne_retombe_jamais_sur_un_modele_sans_poids(self):
        """Le cas du poste : torch absent, poids présents."""
        self.weights("fish_detect_public.pt", "cfd-yolov12x-1.00.pt")
        with self.cpu_only(), \
                patch.object(OnnxYoloBackend, "missing_requirements", classmethod(lambda cls: ["onnxruntime"])), \
                patch.object(UltralyticsBackend, "missing_requirements", classmethod(lambda cls: ["torch"])):
            reg = DetectorRegistry()
            status = reg.status(reg.active_id)
            reason = reg.unavailable_reason()
        self.assertNotEqual(reg.active_id, "aquameasure-custom")
        self.assertTrue(status.weights_present, reg.active_id)
        self.assertEqual(reg.active_id, "aquameasure-public")
        # Ce qui manque est le moteur, et c'est ce que la raison dit.
        self.assertIn("torch", reason)

    def test_suggestion_d_un_detecteur_pret(self):
        self.weights("fish_detect_public.onnx")
        with self.cpu_only(), \
                patch.object(OnnxYoloBackend, "missing_requirements", classmethod(lambda cls: [])):
            reg = DetectorRegistry()
            self.assertEqual(reg.suggest(exclude="aquameasure-custom"), "aquameasure-public-onnx")
            self.assertEqual(reg.suggest(exclude="aquameasure-public-onnx"), "")


class FishialSurProcesseurTest(_IsolatedRegistry):
    """D21 (07/12/2026), non confirmée sur d'autres images : sur processeur,
    l'ONNX reste le choix d'office même avec les poids Fishial ; le suivi
    garde l'ONNX en contrôleur même quand Fishial est choisi."""

    FISHIAL = "fishial-detector-v26"
    FISHIAL_WEIGHTS = "detector_v26_n3/model.pt"

    def setUp(self):
        super().setUp()
        (self.models / "detector_v26_n3").mkdir()
        self.weights("fish_detect_public.onnx", "fish_detect_public.pt", self.FISHIAL_WEIGHTS)
        for backend in (OnnxYoloBackend, UltralyticsBackend):
            patcher = patch.object(backend, "missing_requirements", classmethod(lambda cls: []))
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_poids_fishial_presents_l_onnx_reste_le_choix_d_office(self):
        with self.cpu_only():
            reg = DetectorRegistry()
        self.assertTrue(reg.status(self.FISHIAL).usable)
        self.assertEqual(reg.active_id, "aquameasure-public-onnx")
        self.assertLess(_PREFERRED_CPU.index("aquameasure-public-onnx"),
                        _PREFERRED_CPU.index(self.FISHIAL))

    def test_fishial_choisi_le_suivi_garde_l_onnx(self):
        with self.cpu_only():
            reg = DetectorRegistry()
            self.assertTrue(reg.set_active(self.FISHIAL))
            self.assertEqual(reg.active_id, self.FISHIAL)
            # Sans charger aucun modèle : l'ordre des candidats seul.
            self.assertEqual(reg.follow_detector_id(), "aquameasure-public-onnx")
            self.assertEqual(reg._follow_candidates()[0].spec.id, "aquameasure-public-onnx")


class CpuThreadsTest(unittest.TestCase):
    def test_fils_bornes_et_reglables(self):
        with patch.dict(os.environ, {cpu.ENV_CPU_THREADS: ""}), \
                patch.object(cpu.os, "cpu_count", return_value=16):
            self.assertEqual(cpu.cpu_threads(), cpu.MAX_CPU_THREADS)
        with patch.dict(os.environ, {cpu.ENV_CPU_THREADS: ""}), \
                patch.object(cpu.os, "cpu_count", return_value=4):
            self.assertEqual(cpu.cpu_threads(), 1)
        with patch.dict(os.environ, {cpu.ENV_CPU_THREADS: "6"}):
            self.assertEqual(cpu.cpu_threads(), 6)

    def test_pas_de_carte_graphique_sans_pilote(self):
        with patch.object(cpu, "_nvidia_driver_present", return_value=False):
            self.assertFalse(cpu.cuda_possible())


class ScreenSaysWhatToDoTest(_IsolatedRegistry):
    """Détecteur choisi sans poids : l'écran le dit et propose un détecteur prêt."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_raison_et_proposition(self):
        from src.controllers import detector_controller as dc

        self.weights("fish_detect_public.onnx")
        with self.cpu_only(), \
                patch.object(OnnxYoloBackend, "missing_requirements", classmethod(lambda cls: [])):
            reg = DetectorRegistry()
            with patch.object(dc.fd, "registry", return_value=reg):
                controller = dc.DetectorController()
                reg._active_id = "aquameasure-custom"  # choix enregistré, poids disparus
                self.assertFalse(controller.ready)
                self.assertEqual(controller.suggestedId, "aquameasure-public-onnx")
                self.assertEqual(controller.suggestedLabel, "AquaMeasure rapide")
                self.assertIn("fichier du modèle introuvable", controller.activeReason)
                self.assertIn(dc.SUGGESTION_TEXT + "AquaMeasure rapide", controller.activeReason)
                controller.useSuggested()
                self.assertEqual(reg.active_id, "aquameasure-public-onnx")
                self.assertTrue(controller.ready)
                self.assertEqual(controller.suggestedId, "")
                self.assertEqual(controller.activeReason, "prêt")


if __name__ == "__main__":
    unittest.main()
