"""Un fil de modèle IA ne meurt jamais avec son contrôleur.

Plantage du 30/11/2026 (code 0xC0000409, sans trace Python) : le
préchauffage de Fishial, la détection et le suivi étaient des QThread
enfants de FishController. Détruire le contrôleur pendant qu'ils tournaient
(fin d'un test, ou fin de `main()` quand on ferme la fenêtre pendant une
détection ou avec le suivi actif) faisait appeler `qFatal` à Qt :
« QThread: Destroyed while thread is still running ».

Chaque scénario tourne dans un processus à part : s'il plante, c'est ce
processus qui meurt, et le test le dit au lieu d'emporter toute la suite.
Aucun vrai modèle n'est chargé : Fishial, le détecteur et le suivi sont
remplacés par des étapes lentes.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent

_CHILD = textwrap.dedent(r"""
    import os, sys, time, types
    from types import SimpleNamespace
    from unittest.mock import patch

    app_root, repo_root, scenario = sys.argv[1], sys.argv[2], sys.argv[3]
    for path in (app_root, repo_root):
        sys.path.insert(0, path)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

    import numpy as np
    from PySide6.QtCore import QObject
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    from src.backend.tracking_worker import TrackingWorker
    from src.controllers.fish_controller import FishController
    from src.controllers.measure_controller import MeasureController

    started = []

    def slow_classify(frame, boxes, **_kw):
        started.append(1)
        time.sleep(1.5)
        return [dict(b, species_name="Chromis viridis", species_conf=0.5) for b in boxes]

    fake_detect = types.ModuleType("fish_detect")
    fake_detect.detect_fish = lambda image, conf, classify_species: [
        {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0, "conf": 0.9, "cls_name": "fish"}]
    fake_registry = SimpleNamespace(is_available=lambda: True,
                                    active_spec=lambda: SimpleNamespace(label="faux"),
                                    unavailable_reason=lambda: "")

    def idle_dispatch(self, command):
        started.append(1)

    patches = [
        patch("fishial_classify.is_available", return_value=True),
        patch("fishial_classify.classify_boxes", side_effect=slow_classify),
        patch.dict(sys.modules, {"fish_detect": fake_detect}),
        patch("fish_detectors.registry", return_value=fake_registry),
        patch.object(MeasureController, "leftVideo", property(lambda self: "g1.mp4")),
        patch.object(MeasureController, "left_rectifier", lambda self: (lambda img: img)),
        patch.object(FishController, "_read_left_frame_at",
                     lambda self, *a: np.zeros((12, 12, 3), dtype=np.uint8)),
        patch.object(FishController, "_probe_tracking", lambda self: (True, "")),
        patch.object(TrackingWorker, "_dispatch", idle_dispatch),
    ]
    for p in patches:
        p.start()

    holder = QObject()
    fish = FishController(MeasureController(), holder)
    if scenario == "warmup":
        fish.warm_fishial()
        worker = fish._fishial_warmup
    elif scenario == "detect":
        fish.fishIaEnabled = True
        fish.detectCurrentFrame()
        worker = fish._worker
    elif scenario == "tracker":
        fish.trackingEnabled = True
        worker = fish._tracker
    else:
        raise SystemExit(f"scénario inconnu : {scenario}")
    assert worker is not None, "aucun fil lancé"
    deadline = time.monotonic() + 10
    while not started and time.monotonic() < deadline:
        QTest.qWait(10)
    assert worker.isRunning(), "le fil devait encore tourner"
    print("PARENT", worker.parent() is None, flush=True)

    # Le contrôleur disparaît pendant que le fil travaille.
    holder.deleteLater()
    QTest.qWait(100)
    print("SURVIT", worker.isRunning(), flush=True)

    from src.backend import model_threads
    print("ARRETE", model_threads.stop_all(30.0), flush=True)
""")


class ModelThreadSurvivesItsControllerTest(unittest.TestCase):
    def _run(self, scenario: str) -> str:
        with tempfile.TemporaryDirectory(prefix="model_threads_") as tmp:
            env = dict(os.environ)
            env.update({
                "QT_QPA_PLATFORM": "offscreen",
                # Le message de qFatal part sur la sortie d'erreur, lisible ici.
                "QT_FORCE_STDERR_LOGGING": "1",
                "PYTHONIOENCODING": "utf-8",
                "FISH_VISION_DB": str(Path(tmp) / "annotations.db"),
                "FISH_VISION_SETTINGS": str(Path(tmp) / "settings.json"),
                "AQUAMEASURE_STORAGE_CONFIG": str(Path(tmp) / "storage.json"),
            })
            proc = subprocess.run(
                [sys.executable, "-c", _CHILD, str(APP_ROOT), str(REPO_ROOT), scenario],
                cwd=str(REPO_ROOT), env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=180,
            )
        out = proc.stdout + proc.stderr
        # 0xC0000409 (3221226505) : fast-fail de abort() après qFatal.
        self.assertEqual(proc.returncode, 0, f"code {proc.returncode} :\n{out[-3000:]}")
        self.assertNotIn("Destroyed while thread", out)
        return proc.stdout

    def _check(self, scenario: str) -> None:
        out = self._run(scenario)
        self.assertIn("PARENT True", out, "un fil de modèle n'a pas de parent Qt")
        self.assertIn("SURVIT True", out, "le fil continue après la fin du contrôleur")
        self.assertIn("ARRETE True", out, "la fermeture l'arrête et l'attend")

    def test_prechauffage_fishial(self):
        self._check("warmup")

    def test_detection_et_especes(self):
        self._check("detect")

    def test_suivi_actif(self):
        self._check("tracker")


class StopAllTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        for path in (APP_ROOT, REPO_ROOT):
            if str(path) not in sys.path:
                sys.path.insert(0, str(path))

    def test_suivi_arrete_par_son_geste_et_attendu(self):
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
        from src.backend import model_threads
        from src.backend.tracking_worker import TrackingWorker

        worker = TrackingWorker()
        model_threads.keep(worker, stop=worker.stop)
        worker.start()
        self.assertTrue(worker.isRunning())
        # Sa boucle ne s'arrête jamais d'elle-même : seul `stop` la termine.
        self.assertFalse(worker.wait(300))
        self.assertTrue(model_threads.stop_all(10.0))
        self.assertTrue(worker.isFinished())
        self.assertEqual(model_threads.running(), 0)

    def test_signal_d_un_fil_fini_encore_livre_apres_le_menage(self):
        # Les cadres d'une détection arrivent par une lambda : le ménage du
        # registre ne doit pas détruire le fil avant que sa file soit vidée.
        from PySide6.QtCore import QThread, Signal
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        from src.backend import model_threads

        class _Once(QThread):
            done = Signal(int)

            def run(self):
                self.done.emit(7)

        received = []
        worker = _Once()
        worker.done.connect(lambda value: received.append(value))
        model_threads.keep(worker)
        worker.start()
        self.assertTrue(worker.wait(5000))
        del worker
        model_threads.keep(_Once()).start()  # ménage : le fil fini sort du registre
        for _ in range(3):
            app.processEvents()
        self.assertEqual(received, [7])
        self.assertTrue(model_threads.stop_all(5.0))


if __name__ == "__main__":
    unittest.main()
