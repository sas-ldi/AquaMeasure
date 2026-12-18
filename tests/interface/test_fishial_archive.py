"""Fishial livré en archive : il se prépare seul, et ce qui manque se nomme.

Cas vécu le 29/11/2026 : `fishial_classification_v0.10.2/` vide, seule
l'archive livrée présente, et la ligne « IA » disait « Espèces : indisponible,
non installé ». Le modèle était là ; il n'avait jamais été extrait, et le
moteur réclamait en plus `albumentations`, absent, sans le dire.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import fishial_classify as fc  # noqa: E402

NAME = "fishial_classification_v0.10.2"


def _write_archive(path: Path, entries: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


class _ModelsDir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.models = Path(self._tmp.name)
        patcher = patch.object(fc, "_models_root", return_value=self.models)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        fc._messages.clear()

    def archive(self, entries=None) -> Path:
        entries = entries or {
            "model.pt": b"poids",
            "inference.py": b"# moteur",
            "info.json": b'{"image_size": [154, 434]}',
            "__MACOSX/._model.pt": b"mac",
        }
        return _write_archive(self.models / f"{NAME}.zip", entries)


class ArchiveExtractionTest(_ModelsDir):
    def test_l_archive_seule_rend_le_modele_disponible_et_non_absent(self):
        self.archive()
        (self.models / NAME).mkdir()  # dossier vide, comme sur le poste
        self.assertTrue(fc.is_available())
        state = fc.status()
        self.assertFalse(state["present"])
        self.assertTrue(state["archive"])
        self.assertEqual(state["version"], "v0.10.2")

    def test_premier_usage_extrait_l_archive_et_le_dit(self):
        self.archive()
        (self.models / NAME).mkdir()
        model_dir = fc.ensure_model_files()
        self.assertEqual(model_dir, self.models / NAME)
        self.assertEqual((model_dir / "model.pt").read_bytes(), b"poids")
        self.assertTrue((model_dir / fc.EXTRACTED_MARKER).is_file())
        self.assertFalse((model_dir / "__MACOSX").exists())
        self.assertFalse((self.models / f"{NAME}.extraction").exists())
        self.assertTrue(any("extraction" in m for m in fc.messages()))
        # L'archive livrée reste en place : rien n'est supprimé.
        self.assertTrue((self.models / f"{NAME}.zip").is_file())
        self.assertTrue(fc.status()["present"])

    def test_deuxieme_usage_ne_reextrait_pas(self):
        self.archive()
        fc.ensure_model_files()
        fc._messages.clear()
        fc.ensure_model_files()
        self.assertEqual(fc.messages(), [])

    def test_une_entree_hors_du_dossier_est_refusee(self):
        self.archive({"model.pt": b"x", "../evasion.py": b"x"})
        with self.assertRaises(ValueError):
            fc.ensure_model_files()
        self.assertFalse((self.models / "evasion.py").exists())
        self.assertFalse((self.models / NAME / "model.pt").exists())

    def test_une_archive_sans_poids_ne_laisse_rien_croire(self):
        self.archive({"inference.py": b"x"})
        with self.assertRaises(FileNotFoundError):
            fc.ensure_model_files()
        self.assertFalse((self.models / NAME / "inference.py").exists())

    def test_ni_dossier_ni_archive_reste_non_installe(self):
        self.assertFalse(fc.is_available())
        with patch.object(fc, "missing_packages", return_value=[]):
            self.assertEqual(fc.unavailable_reason(), fc.ABSENT_REASON)
        with self.assertRaises(FileNotFoundError):
            fc.ensure_model_files()


class MissingPackagesTest(_ModelsDir):
    def test_un_composant_manquant_est_nomme_au_chargement(self):
        self.archive()
        with patch.object(fc, "missing_packages", return_value=["albumentations==2.0.8"]), \
                patch.object(fc, "_engine", None):
            self.assertEqual(
                fc.unavailable_reason(),
                "Composants à installer sur ce PC : albumentations==2.0.8",
            )
            with self.assertRaises(RuntimeError) as ctx:
                fc._load_engine()
        self.assertIn("albumentations", str(ctx.exception))
        # Le chargement refusé n'a rien extrait pour rien.
        self.assertFalse((self.models / NAME / "model.pt").exists())

    def test_le_texte_absent_reste_celui_que_l_ecran_reconnait(self):
        from src.controllers.fish_controller import FISHIAL_ABSENT_REASON

        self.assertEqual(fc.ABSENT_REASON, FISHIAL_ABSENT_REASON)


if __name__ == "__main__":
    unittest.main()
