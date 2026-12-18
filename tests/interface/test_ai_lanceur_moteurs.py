"""Lanceur : un composant d'IA qui ne s'installe pas ne passe plus inaperçu.

Avant le 29/11/2026, `run.bat` lançait `pip install ... 2>nul` à chaque
démarrage : l'échec de l'installation de torch était jeté, et l'écran disait
seulement « indisponible ».
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "verifier_moteurs.py"
RUN_BAT = REPO / "Lancer-AquaMeasure.bat"

_spec = importlib.util.spec_from_file_location("verifier_moteurs", SCRIPT)
vm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vm)


class QuickCheckTest(unittest.TestCase):
    def test_tout_est_la_rien_n_est_reinstalle(self):
        versions = {"numpy": "2.2.6", "torch": "2.14.1+cpu"}
        self.assertEqual(vm.missing_requirements(["numpy>=1.24", "torch>=2.0"], versions), [])

    def test_absent_ou_trop_ancien_est_signale(self):
        versions = {"numpy": "1.20.0", "py-yaml": "6.0"}
        missing = vm.missing_requirements(
            ["numpy>=1.24", "torch>=2.0", "Py_YAML>=6.0"], versions,
        )
        self.assertEqual(missing, ["numpy>=1.24", "torch>=2.0"])

    def test_les_exigences_du_lanceur_couvrent_fishial(self):
        lines = vm.read_requirements(vm.REQUIREMENTS)
        names = {vm._package_name(line) for line in lines}
        for needed in ("torch", "ultralytics", "onnxruntime", "albumentations"):
            self.assertIn(needed, names)


class LauncherFlowTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.req = self.dir / "requirements.txt"
        self.log = self.dir / "logs" / "installation-moteurs.log"

    def test_controle_rapide_sans_pip_quand_tout_est_la(self):
        self.req.write_text("numpy>=1.0\n", encoding="utf-8")
        with patch.object(vm, "run_pip", side_effect=AssertionError("pip lancé pour rien")):
            code = vm.main(["--requirements", str(self.req), "--log", str(self.log), "--sans-fenetre"])
        self.assertEqual(code, 0)
        self.assertFalse(self.log.exists())

    def test_echec_d_installation_dit_quoi_et_ou(self):
        self.req.write_text("aquameasure-paquet-absent==1.0\ntorch>=999\n", encoding="utf-8")
        shown = []
        with patch.object(vm, "run_pip", return_value=1) as pip, \
                patch.object(vm, "show_window", side_effect=shown.append):
            code = vm.main(["--requirements", str(self.req), "--log", str(self.log)])
        self.assertEqual(code, 1)
        pip.assert_called_once()
        self.assertEqual(len(shown), 1)
        message = shown[0]
        self.assertIn("n'a pas pu installer : aquameasure-paquet-absent, torch", message)
        self.assertIn("détection automatique et proposition d'espèce", message)
        self.assertIn("démarre quand même", message)
        self.assertIn(str(self.log), message)
        journal = self.log.read_text(encoding="utf-8")
        self.assertIn("composants manquants", journal)
        self.assertIn(message, journal)

    def test_installation_reussie_le_note(self):
        self.req.write_text("aquameasure-paquet-absent==1.0\n", encoding="utf-8")
        calls = iter([["aquameasure-paquet-absent==1.0"], []])
        with patch.object(vm, "run_pip", return_value=0), \
                patch.object(vm, "missing_requirements", side_effect=lambda *_a, **_k: next(calls)), \
                patch.object(vm, "show_window", side_effect=AssertionError("fenêtre inutile")):
            code = vm.main(["--requirements", str(self.req), "--log", str(self.log)])
        self.assertEqual(code, 0)
        self.assertIn("Installation réussie", self.log.read_text(encoding="utf-8"))


class RunBatTest(unittest.TestCase):
    def test_run_bat_ne_jette_plus_les_erreurs_et_demarre_quand_meme(self):
        text = RUN_BAT.read_text(encoding="utf-8")
        self.assertNotIn("2>nul", text)
        self.assertIn("verifier_moteurs.py", text)
        # L'application est lancée après le contrôle, sans condition.
        check = text.index("verifier_moteurs.py")
        launch = text.index("main.py")
        self.assertLess(check, launch)
        self.assertNotIn("exit /b", text[check:launch])


if __name__ == "__main__":
    unittest.main()
