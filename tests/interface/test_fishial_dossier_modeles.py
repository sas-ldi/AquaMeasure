"""Fishial lit le même dossier de modèles que les détecteurs (30/11/2026).

`AQUAMEASURE_MODELS_DIR` (fish_detectors.store.ENV_MODELS_DIR) menait la
détection aux poids d'un autre dossier, pas Fishial : une copie du dépôt
sans poids disait « Détection : prête » et « Espèces : non installé ».
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import fishial_classify as fc  # noqa: E402
from fish_detectors.store import ENV_MODELS_DIR  # noqa: E402


class DossierDesModelesTest(unittest.TestCase):
    def test_le_dossier_des_detecteurs_porte_aussi_fishial(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "fishial_classification_v0.10.2"
            model.mkdir()
            (model / "model.pt").write_bytes(b"0")
            with patch.dict(os.environ, {ENV_MODELS_DIR: tmp}):
                self.assertEqual(fc.default_model_dir(), model)

    def test_archive_seule_dans_ce_dossier(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "fishial_classification_v0.10.2.zip"
            archive.write_bytes(b"PK")
            with patch.dict(os.environ, {ENV_MODELS_DIR: tmp}):
                self.assertEqual(fc.archive_path(), archive)

    def test_un_dossier_sans_fishial_ne_masque_pas_celui_du_depot(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fish_detect_public.onnx").write_bytes(b"0")
            with patch.dict(os.environ, {ENV_MODELS_DIR: tmp}):
                self.assertEqual(fc._models_root(), REPO_ROOT / "annotations" / "models")


if __name__ == "__main__":
    unittest.main()
