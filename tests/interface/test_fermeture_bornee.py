"""Fermeture bornée : calibration, synchronisation, verrou d'instance, fenêtre.

Banc en vraie fenêtre du 30/11/2026 : fermer pendant une calibration ou une
synchronisation plantait (0xC0000409, « QThread: Destroyed while thread is
still running »), et une calibration coupée pendant le calcul stéréo
laissait sur l'établi de nouvelles intrinsèques avec l'ancienne stéréo,
mélange retrouvé tel quel à la relance. Le processus pouvait aussi survivre
sans limite à sa fenêtre, et deux lancements ouvraient la même base.

Les scénarios qui peuvent tuer le processus tournent dans un processus à part.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for _path in (APP_ROOT, REPO_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import numpy as np  # noqa: E402
from PySide6.QtCore import QThread, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from src.backend import calib_service as cs  # noqa: E402
from src.backend import model_threads  # noqa: E402


def _run_child(code: str, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"QT_QPA_PLATFORM": "offscreen", "QT_FORCE_STDERR_LOGGING": "1",
                "PYTHONIOENCODING": "utf-8"})
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code), str(APP_ROOT), str(REPO_ROOT), *args],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


_CHILD_HEAD = """
import sys, time
for path in (sys.argv[1], sys.argv[2]):
    sys.path.insert(0, path)
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication
app = QApplication([])
from src.backend import model_threads
"""


class FermetureBorneeTest(unittest.TestCase):
    def test_calcul_qui_ne_s_arrete_pas_sortie_sans_plantage_apres_le_delai(self):
        # Un calcul sourd à l'arrêt (chargement de modèle, calcul stéréo) :
        # la fermeture rend la main au délai, puis sort sans le détruire.
        proc = _run_child(_CHILD_HEAD + """
class Sourd(QThread):
    def run(self):
        time.sleep(30)

w = model_threads.keep(Sourd(), label="la calibration")
w.start()
start = time.monotonic()
done = model_threads.finish_close(None, budget_s=1.0)
print("FINI", done, round(time.monotonic() - start, 1), flush=True)
model_threads.abandon(0)
""")
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, out[-2000:])
        self.assertIn("FINI False", out)
        took = float(out.split("FINI False ")[1].split()[0])
        self.assertLess(took, 3.0, "la fermeture ne dépasse pas son délai")
        self.assertNotIn("Destroyed while thread", out)
        self.assertIn("la calibration n'a pas fini", out)

    def test_calcul_qui_s_arrete_la_fermeture_rend_vite_la_main(self):
        proc = _run_child(_CHILD_HEAD + """
class Poli(QThread):
    def run(self):
        while not self.isInterruptionRequested():
            time.sleep(0.02)

w = model_threads.keep(Poli(), label="la synchronisation")
w.start()
start = time.monotonic()
model_threads.request_stop()
done = model_threads.finish_close(None)
print("FINI", done, round(time.monotonic() - start, 1), flush=True)
""")
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, out[-2000:])
        self.assertIn("FINI True", out)
        self.assertLess(float(out.split("FINI True ")[1].split()[0]), 2.0)

    def test_textes_de_la_fenetre(self):
        title, detail = model_threads.notice_text(["la détection"])
        self.assertEqual(title, "Fermeture : arrêt de la détection en cours…")
        self.assertEqual(detail, "AquaMeasure se ferme dès que c'est fini.")
        title, _ = model_threads.notice_text(["le chargement du modèle d'espèces"])
        self.assertEqual(title, "Fermeture : arrêt du chargement du modèle d'espèces en cours…")
        title, _ = model_threads.notice_text(["l'analyse d'un modèle"])
        self.assertEqual(title, "Fermeture : arrêt de l'analyse d'un modèle en cours…")
        title, detail = model_threads.notice_text(["la calibration", "la détection"])
        self.assertIn("la calibration", title)
        self.assertEqual(detail, "La calibration interrompue n'est pas enregistrée : "
                                 "la précédente reste en place.")

    def test_le_delai_est_justifie(self):
        # 2 fois le chargement à froid de Fishial mesuré (7,75 s), arrondi.
        self.assertEqual(model_threads.CLOSE_WAIT_S, 15.0)


class FenetreFermetureTest(unittest.TestCase):
    def test_la_fenetre_dit_ce_qui_s_arrete_et_le_temps_restant(self):
        import main as app_main
        from PySide6.QtQml import QQmlApplicationEngine

        qml_root = app_main._prepare_qml_module(APP_ROOT)
        engine = QQmlApplicationEngine()
        engine.addImportPath(str(qml_root))
        notice = model_threads.make_notice(engine)
        self.assertIsNotNone(notice)
        title, detail = model_threads.notice_text(["la détection"])
        notice.setProperty("heading", title)
        notice.setProperty("detail", detail)
        notice.setProperty("elapsedMs", 6200.0)
        notice.setProperty("visible", True)
        _APP.processEvents()

        def text(name):
            from PySide6.QtCore import QObject

            return notice.findChild(QObject, name).property("text")
        self.assertEqual(text("closingNoticeTitle"), "Fermeture : arrêt de la détection en cours…")
        self.assertEqual(text("closingNoticeDetail"), "AquaMeasure se ferme dès que c'est fini.")
        self.assertEqual(text("closingNoticeSeconds"), "9 s au plus")
        notice.setProperty("visible", False)
        notice.deleteLater()


class _FakeEngineWorker(cs.CalibWorker):
    """Le moteur écrit l'étape gauche, puis s'arrête (ou va au bout)."""

    complete = False

    def _run_engine(self):
        cam = Path(os.environ["AM_TEST_CAM"])
        np.save(cam / "mtx1.npy", np.eye(3) * 2)
        np.save(cam / "dist1.npy", np.ones(5))
        if self.complete:
            for name in ("mtx2.npy", "R.npy", "T.npy"):
                np.save(cam / name, np.eye(3) * 3)
            self._on_verify_ready({})


def _params():
    return cs.CalibJobParams("g.mp4", "d.mp4", 5, 7, 39.0, 29.0, "DICT_5X5_100", 10, 10, 1, 1)


class CalibrationInterrompueTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="calib_protegee_")
        self.addCleanup(self._tmp.cleanup)
        self.cam = Path(self._tmp.name) / "camera_parameters"
        self.cam.mkdir()
        os.environ["AM_TEST_CAM"] = str(self.cam)
        self.addCleanup(os.environ.pop, "AM_TEST_CAM", None)
        from src.util import paths

        p = patch.object(paths, "camera_params_dir", lambda: self.cam)
        p.start()
        self.addCleanup(p.stop)
        self.old = {"mtx1.npy": np.eye(3), "dist1.npy": np.zeros(5), "mtx2.npy": np.eye(3),
                    "R.npy": np.eye(3), "T.npy": np.array([[-100.0], [0], [0]])}
        for name, value in self.old.items():
            np.save(self.cam / name, value)
        (self.cam / "verify").mkdir()
        (self.cam / "verify" / "left_0000.png").write_bytes(b"ancienne")

    def _assert_old_calibration(self):
        for name, value in self.old.items():
            np.testing.assert_array_equal(np.load(self.cam / name), value, err_msg=name)
        self.assertEqual((self.cam / "verify" / "left_0000.png").read_bytes(), b"ancienne")
        self.assertFalse((self.cam / cs.MARKER_FILE).exists())
        self.assertFalse((self.cam / cs.SNAPSHOT_DIR).exists())

    def test_arretee_apres_la_camera_gauche_rien_n_est_enregistre(self):
        worker = _FakeEngineWorker(_params())
        seen_at_end = []
        # La session remet sa calibration rangée à la fin : jamais pendant
        # que le service remet l'établi. Le signal part une fois, après.
        worker.finished_ok.connect(
            lambda: seen_at_end.append(np.load(self.cam / "mtx1.npy").tolist()))
        worker.cancel()
        worker.run()
        self.assertTrue(worker.restored)
        self._assert_old_calibration()
        self.assertEqual(seen_at_end, [np.eye(3).tolist()])

    def test_menee_au_bout_ses_fichiers_restent(self):
        worker = _FakeEngineWorker(_params())
        worker.complete = True
        worker.run()
        self.assertFalse(worker.restored)
        np.testing.assert_array_equal(np.load(self.cam / "mtx1.npy"), np.eye(3) * 2)
        np.testing.assert_array_equal(np.load(self.cam / "R.npy"), np.eye(3) * 3)
        self.assertFalse((self.cam / cs.MARKER_FILE).exists())
        self.assertFalse((self.cam / cs.SNAPSHOT_DIR).exists())

    def test_arret_pendant_le_calcul_stereo_qui_finit_quand_meme_garde_le_resultat(self):
        # Relecture : le calcul stéréo ne s'interrompt pas ; s'il va au bout,
        # le moteur écrit tout et l'écran dit « terminée », la session la
        # range. Annuler à ce moment ne doit pas remettre l'ancien établi
        # sous une calibration annoncée comme enregistrée.
        worker = _FakeEngineWorker(_params())
        worker.complete = True
        worker.cancel()
        worker.run()
        self.assertFalse(worker.restored)
        np.testing.assert_array_equal(np.load(self.cam / "R.npy"), np.eye(3) * 3)
        self.assertFalse((self.cam / cs.MARKER_FILE).exists())

    def test_coupee_sans_fin_la_relance_remet_l_etabli(self):
        # Sortie forcée au délai de fermeture, ou coupure de courant : le
        # repère reste, le service suivant remet la calibration d'avant.
        cs.begin_protected_run()
        np.save(self.cam / "mtx1.npy", np.eye(3) * 7)   # écrit, puis plus rien
        (self.cam / "verify" / "left_0000.png").write_bytes(b"nouvelle")
        (self.cam / "F.npy").write_bytes(b"partiel")    # absent avant : retiré
        service = cs.CalibService()
        self.assertTrue(service.recovered_at_start)
        self._assert_old_calibration()
        self.assertFalse((self.cam / "F.npy").exists())

    def test_premiere_calibration_coupee_laisse_l_etabli_vide(self):
        for name in list(self.old) + ["verify"]:
            target = self.cam / name
            if target.is_dir():
                import shutil

                shutil.rmtree(target)
            else:
                target.unlink()
        cs.begin_protected_run()
        np.save(self.cam / "mtx1.npy", np.eye(3))
        self.assertTrue(cs.recover_interrupted_run())
        self.assertFalse((self.cam / "mtx1.npy").exists())

    def test_le_worker_n_a_pas_de_parent_et_est_inscrit(self):
        service = cs.CalibService()
        with patch.object(cs.CalibWorker, "start"):
            service.run_calibration(_params())
        worker = service._worker
        self.assertIsNone(worker.parent())
        self.assertIn("la calibration", [label for w, _s, label in model_threads._threads
                                         if w is worker])
        cs.end_protected_run(False)


class SynchronisationInterrompueTest(unittest.TestCase):
    def test_arret_a_l_image_suivante_sans_rien_ecrire(self):
        from src.backend import sync_service as ss
        from src.util import paths

        with tempfile.TemporaryDirectory(prefix="sync_arret_") as tmp:
            cam = Path(tmp)
            seen = []

            def fake_flash(video, progress_fn=None, **_kw):
                for i in range(1000):
                    progress_fn(5 + i % 40)
                    seen.append(i)
                    if i == 3:
                        worker.requestInterruption()
                return 10, [0, 1, 2], [0.0, 1.0, 2.0]

            fake_engine = type(sys)("aquameasure")
            fake_engine.detect_flash_frame = fake_flash
            fake_engine._draw_brightness_curves = lambda *a: None
            worker = ss.SyncWorker("g.mp4", "d.mp4", 1.0, 1.0, 5.0)
            logs = []
            worker.logLine.connect(logs.append)
            with patch.dict(sys.modules, {"aquameasure": fake_engine}), \
                    patch.object(paths, "camera_params_dir", lambda: cam), \
                    patch.object(paths, "cam_param", lambda name: cam / name), \
                    patch.object(paths, "bind_engine_root", lambda: None, create=True):
                # Dans un vrai fil : `isInterruptionRequested` ne vaut que là.
                worker.start()
                self.assertTrue(worker.wait(10000))
            for _ in range(5):
                _APP.processEvents()
            self.assertEqual(len(seen), 4, "arrêt à l'image qui suit la demande")
            self.assertFalse((cam / "sync_frames.npy").exists())
            self.assertIn("Synchronisation arrêtée : rien n'est enregistré.", logs)

    def test_le_worker_est_inscrit_sans_parent(self):
        from src.backend import sync_service as ss

        service = ss.SyncService()
        with patch.object(ss.SyncWorker, "start"):
            service.run_sync("g.mp4", "d.mp4", 1.0, 1.0, 5.0)
        self.assertIsNone(service._worker.parent())
        self.assertIn("la synchronisation", [label for w, _s, label in model_threads._threads
                                             if w is service._worker])


class VerrouInstanceTest(unittest.TestCase):
    def test_une_seule_instance_et_la_fermeture_se_voit(self):
        from src.util.instance_lock import InstanceLock

        with tempfile.TemporaryDirectory(prefix="verrou_") as tmp:
            lock = Path(tmp) / "base.db.aquameasure.lock"
            holder = subprocess.Popen(
                [sys.executable, "-c", textwrap.dedent("""
                    import sys, time
                    sys.path.insert(0, sys.argv[1])
                    from src.util.instance_lock import InstanceLock
                    lock = InstanceLock(sys.argv[2])
                    assert lock.try_lock()
                    print("TENU", flush=True)
                    sys.stdin.readline()
                    lock.mark_closing()
                    print("FERME", flush=True)
                    sys.stdin.readline()
                """), str(APP_ROOT), str(lock)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            )
            try:
                self.assertEqual(holder.stdout.readline().strip(), "TENU")
                other = InstanceLock(lock)
                self.assertFalse(other.try_lock(), "seconde instance refusée")
                self.assertFalse(other.owner_closing())
                holder.stdin.write("\n")
                holder.stdin.flush()
                self.assertEqual(holder.stdout.readline().strip(), "FERME")
                self.assertTrue(other.owner_closing(), "la relance voit la fermeture")
                holder.stdin.write("\n")
                holder.stdin.flush()
                holder.wait(20)
                # Processus parti sans rendre le verrou : périmé, repris.
                deadline = time.monotonic() + 10
                got = False
                while time.monotonic() < deadline and not got:
                    got = other.try_lock(200)
                self.assertTrue(got)
                other.unlock()
            finally:
                if holder.poll() is None:
                    holder.kill()
                holder.stdin.close()
                holder.stdout.close()


if __name__ == "__main__":
    unittest.main()
