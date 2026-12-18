"""Lot N (18/12/2026) : entrer dans Mesure par un bouton ne fige plus l'écran.

Relevé sur la prise de 12 min : après l'écran d'ouverture, la fenêtre se
figeait 2,5 à 3,8 s, le temps de recopier ~300 fichiers de l'établi (images
de contrôle de la calibration comprises) sur le fil de l'interface.

- la bascule ne recopie que ce qui a changé ;
- la copie tourne sur un fil à part ; pendant ce temps l'établi est « en
  transit » et rien d'autre n'y écrit (revue du 28/10/2026) ;
- un résultat d'une bascule abandonnée est ignoré (jeton) ;
- fermer pendant la copie attend sa fin ; un fichier n'est jamais posé à
  moitié ;
- fermer l'application rend les vidéos (prise ouverte ou ouverture en vol).
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from interface.test_context_chip_switch import ContextChipSwitchTest
from src.controllers import session_context as sc
from src.util import paths

BIG = sc.SAME_BY_CONTENT_MAX_BYTES + 4096
SESSION = "session-n"
TAKE = "prise-n"


def _tree(root: Path, names) -> dict:
    """Contenu de l'établi : chemin relatif -> octets."""
    found = {}
    for name in names:
        item = root / name
        if item.is_dir():
            for sub in sorted(item.rglob("*")):
                if sub.is_file():
                    found[sub.relative_to(root).as_posix()] = sub.read_bytes()
        elif item.is_file():
            found[name] = item.read_bytes()
    return found


class IncrementalCopyTest(unittest.TestCase):
    """`session_context` seul : des fichiers, pas d'interface."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_n_etabli_")
        self.addCleanup(self._tmp.cleanup)
        self.cam = Path(self._tmp.name) / "camera_parameters"
        self.cam.mkdir()
        original = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: self.cam)
        self.addCleanup(setattr, paths, "camera_params_dir", original)
        self.calibration = sc.make_context(SESSION, sc.KIND_CALIBRATION)
        self.take = sc.make_context(SESSION, sc.KIND_TAKE, TAKE)
        # Établi de la mire : synchro, calibration complète, images de contrôle.
        (self.cam / "videos.txt").write_text("mire-g.mp4\nmire-d.mp4\n", encoding="utf-8")
        np.save(self.cam / "sync_frames.npy", np.asarray([3, 4], dtype=np.int64))
        for i, name in enumerate(paths.CALIB_REQUIRED_FILES):
            np.save(self.cam / name, np.full((3, 3), float(i)))
        (self.cam / "verify").mkdir()
        for i in range(4):
            (self.cam / "verify" / f"controle_{i}.png").write_bytes(bytes([i]) * BIG)
        sc.write_active(self.calibration)
        sc.store(self.calibration)
        # Une prise déjà rangée, avec sa propre synchro.
        take_dir = sc.take_dir(SESSION, TAKE)
        take_dir.mkdir(parents=True)
        (take_dir / "videos.txt").write_text("prise-g.mp4\nprise-d.mp4\n", encoding="utf-8")
        np.save(take_dir / "sync_frames.npy", np.asarray([7, 9], dtype=np.int64))

    def _copies(self):
        """Compte les fichiers réellement copiés pendant le bloc."""
        real = shutil.copy2
        done: list[str] = []

        def counting(src, dst, *args, **kwargs):
            done.append(Path(src).name)
            return real(src, dst, *args, **kwargs)

        return patch.object(shutil, "copy2", side_effect=counting), done

    def test_ranger_un_etabli_inchange_ne_recopie_rien(self):
        spy, done = self._copies()
        with spy:
            sc.store(self.calibration)
        self.assertEqual(done, [], "l'établi rangé à l'identique a été recopié")

    def test_un_fichier_change_est_bien_range(self):
        stored = sc.calibration_dir(SESSION)
        # Petit fichier : même taille, autre contenu.
        np.save(self.cam / "sync_frames.npy", np.asarray([5, 6], dtype=np.int64))
        # Gros fichier : même taille, autre contenu, date plus récente.
        image = self.cam / "verify" / "controle_2.png"
        image.write_bytes(b"\x09" * BIG)
        later = time.time() + 5
        os.utime(image, (later, later))
        sc.store(self.calibration)
        self.assertEqual(np.load(stored / "sync_frames.npy").tolist(), [5, 6])
        self.assertEqual((stored / "verify" / "controle_2.png").read_bytes(), b"\x09" * BIG)
        self.assertEqual(_tree(stored, sc.WORKBENCH_SET), _tree(self.cam, sc.WORKBENCH_SET))

    def test_petit_fichier_de_meme_date_est_compare_par_son_contenu(self):
        a, b = self.cam / "a.npy", self.cam / "b.npy"
        a.write_bytes(b"12345678")
        b.write_bytes(b"12345679")
        stamp = time.time()
        os.utime(a, (stamp, stamp))
        os.utime(b, (stamp, stamp))
        self.assertFalse(sc._same_file(a, b))
        b.write_bytes(b"12345678")
        os.utime(b, (stamp + 60, stamp + 60))
        self.assertTrue(sc._same_file(a, b), "même contenu : la date ne compte pas")

    def test_mire_vers_prise_ne_recopie_que_la_synchro(self):
        spy, done = self._copies()
        with spy:
            report = sc.switch(self.take)
        self.assertEqual(sorted(done), ["sync_frames.npy", "videos.txt"],
                         "la calibration, inchangée, a été recopiée")
        self.assertEqual(report["copied"], 2)
        self.assertEqual(sc.read_active()["state"], sc.STATE_READY)
        # Même établi qu'en le vidant puis en le rechargeant en entier.
        incremental = _tree(self.cam, sc.WORKBENCH_SET)
        sc.clear_workbench()
        sc.load(self.take)
        self.assertEqual(incremental, _tree(self.cam, sc.WORKBENCH_SET))
        self.assertEqual(sc.read_videos(self.cam), ("prise-g.mp4", "prise-d.mp4"))

    def test_ce_qui_n_est_plus_dans_le_contexte_quitte_l_etabli(self):
        (self.cam / "trim_frames.npy").write_bytes(b"fenetre de la mire")
        (self.cam / "verify" / "ancienne.png").write_bytes(b"x")
        sc.store(self.calibration)
        (sc.calibration_dir(SESSION) / "verify" / "ancienne.png").unlink()
        sc.switch(self.take, store_outgoing=False)
        self.assertFalse((self.cam / "trim_frames.npy").exists(),
                         "la fenêtre de la mire est restée sur l'établi de la prise")
        self.assertFalse((self.cam / "verify" / "ancienne.png").exists())

    def test_une_copie_coupee_ne_laisse_aucun_fichier_a_moitie(self):
        before = (self.cam / "videos.txt").read_bytes()
        real = shutil.copy2

        def cut(src, dst, *args, **kwargs):
            if Path(src).name == "videos.txt":
                Path(dst).write_bytes(Path(src).read_bytes()[:5])  # coupée en route
                raise OSError("disque retiré")
            return real(src, dst, *args, **kwargs)

        with patch.object(shutil, "copy2", side_effect=cut):
            with self.assertRaises(OSError):
                sc.switch(self.take)
        self.assertEqual((self.cam / "videos.txt").read_bytes(), before,
                         "videos.txt de l'établi a été écrit à moitié")
        self.assertEqual(sc.read_active()["state"], sc.STATE_SWITCHING)
        # Au démarrage suivant, la bascule interrompue est terminée.
        sc.recover()
        self.assertEqual(sc.read_active()["state"], sc.STATE_READY)
        self.assertEqual(sc.read_videos(self.cam), ("prise-g.mp4", "prise-d.mp4"))
        self.assertEqual(
            [p.name for p in self.cam.iterdir() if p.name.endswith(sc.PART_SUFFIX)], [])


class _Base(ContextChipSwitchTest):
    # Même mise en place (deux prises, vidéos factices), sans rejouer ici les
    # tests du module voisin.
    for _name in [n for n in dir(ContextChipSwitchTest) if n.startswith("test_")]:
        locals()[_name] = None


class SwitchOffThreadTest(_Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(sc.set_transit, False)
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)
        self.entered = threading.Event()
        self.copy_threads: list[int] = []
        real = sc.switch

        def held(*args, **kwargs):
            self.copy_threads.append(threading.get_ident())
            self.entered.set()
            self.gate.wait(10)
            return real(*args, **kwargs)

        patcher = patch.object(sc, "switch", side_effect=held)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        # Même après un échec : la copie retenue finit ici, dans le dossier du
        # test, jamais plus tard dans le vrai dossier de données.
        self.gate.set()
        super().tearDown()

    def _until(self, condition, timeout: float = 10.0) -> bool:
        end = time.perf_counter() + timeout
        while not condition() and time.perf_counter() < end:
            self.app.processEvents()
            time.sleep(0.005)
        return bool(condition())

    def _click_and_hold(self) -> None:
        self.assertTrue(self._click("Prise 2"))
        self.assertTrue(self._until(self.entered.is_set), "la copie n'a jamais commencé")

    def test_la_copie_tourne_hors_du_fil_de_l_interface(self):
        from PySide6.QtCore import QTimer

        S = self.sessions
        self._click_and_hold()
        self.assertNotEqual(self.copy_threads, [threading.get_ident()],
                            "l'établi est copié sur le fil de l'interface")
        # La copie est retenue : l'interface, elle, tourne toujours.
        ticks: list[int] = []
        QTimer.singleShot(0, lambda: ticks.append(1))
        self.assertTrue(self._until(lambda: bool(ticks)), "le fil de l'interface est retenu")
        self.assertTrue(S.contextLoading)
        self.assertTrue(sc.in_transit())
        self.gate.set()
        self._assert_coherent("Prise 2", self.videos["L2"], self.videos["R2"])
        self.assertFalse(sc.in_transit())

    def test_rien_ne_s_ecrit_sur_l_etabli_pendant_la_copie(self):
        S, sync = self.sessions, self.ctrl.sync()
        notices: list[tuple[str, str]] = []
        self.ctrl.notified.connect(lambda kind, text, _details: notices.append((kind, text)))
        self._click_and_hold()
        before = _tree(self.cam, sc.WORKBENCH_SET)
        # Synchronisation montre encore la prise 1 : une poignée, une synchro.
        sync._left_in, sync._left_out, sync._right_in, sync._right_out = 5, 25, 6, 26
        sync.saveTrim()
        sync.applyManual(4, 9)
        self.assertEqual(_tree(self.cam, sc.WORKBENCH_SET), before,
                         "l'établi a été écrit pendant sa copie")
        self.assertIn(sc.BUSY_SWITCH_TEXT, [text for _kind, text in notices])
        self.gate.set()
        self.assertTrue(S.waitContextLoaded(10))
        self.app.processEvents()
        for take in (self.take_1, self.take_2):
            folder = sc.take_dir(self.sid, take)
            self.assertFalse((folder / "trim_frames.npy").exists(), f"In/Out rangés dans {take}")
            self.assertNotEqual(sc.read_sync_frames(folder), (4, 9))
        self.assertEqual(sc.read_sync_frames(sc.take_dir(self.sid, self.take_1)), (2, 5))

    def test_la_calibration_ne_se_lance_pas_pendant_la_copie(self):
        # Depuis la mire : sans la garde, calibrer pendant que l'établi part
        # vers la prise écrirait la calibration dans la prise.
        self.gate.set()
        self.assertTrue(self.sessions.activateCalibration())
        self.gate.clear()
        self.entered.clear()
        self._click_and_hold()
        self.assertFalse(self.sessions._ensure_calibration_context())
        self.gate.set()
        self.assertTrue(self.sessions.waitContextLoaded(10))

    def test_le_resultat_d_une_bascule_abandonnee_est_ignore(self):
        S = self.sessions
        self._click_and_hold()
        stale = {"token": S._switch_token - 1, "report": {},
                 "target": sc.make_context(self.sid, sc.KIND_TAKE, self.take_1)}
        S._on_switch_files_done(stale)
        self.app.processEvents()
        self.assertTrue(S.contextLoading, "un résultat périmé a terminé la bascule en cours")
        self.assertTrue(sc.in_transit())
        self.assertEqual(S.activeContext["label"], "Prise 2")
        self.gate.set()
        self._assert_coherent("Prise 2", self.videos["L2"], self.videos["R2"])

    def test_fermer_pendant_la_copie_attend_sa_fin(self):
        S = self.sessions
        self._click_and_hold()
        threading.Timer(0.3, self.gate.set).start()
        self.assertTrue(S.shutdown(), "la fermeture n'a pas attendu la copie")
        active = json.loads((self.cam / sc.CONTEXT_FILE).read_text(encoding="utf-8"))
        self.assertEqual((active["pair_id"], active["state"]), (self.take_2, sc.STATE_READY))
        self.assertEqual(sc.read_videos(self.cam), (self.videos["L2"], self.videos["R2"]))
        self.assertFalse(sc.in_transit())
        # Le résultat, arrivé après la fermeture, ne relance rien.
        self.app.processEvents()
        S._switching = False  # le contrôleur est fermé : rien à attendre au nettoyage


class ReadersReleasedTest(_Base):
    """Fermer l'application rend les vidéos (Windows refuse de déplacer un
    fichier ouvert : c'est ce que voit qui range ses vidéos après coup)."""

    def _assert_free(self, *names: str) -> None:
        for name in names:
            path = Path(self.videos[name])
            moved = path.with_name(f"{path.stem}-deplacee{path.suffix}")
            try:
                os.rename(path, moved)
            except PermissionError:
                self.fail(f"{path.name} est restée ouverte après la fermeture")
            os.rename(moved, path)

    def test_fermer_rend_la_prise_ouverte(self):
        measure = self.ctrl.measure()
        self.assertGreater(measure.frameCount, 0)
        measure.shutdown()
        self._assert_free("L1", "R1")

    def test_fermer_pendant_une_ouverture_rend_ses_videos(self):
        measure = self.ctrl.measure()
        measure.resetForNewSession()
        service = measure._service
        real = service.open_readers
        opened = threading.Event()

        def slow(left, right):
            result = real(left, right)
            opened.set()
            time.sleep(0.2)  # les lecteurs sont ouverts, pas encore remis
            return result

        with patch.object(service, "open_readers", side_effect=slow):
            measure.refresh_async(self.videos["L1"], self.videos["R1"])
            self.assertTrue(opened.wait(10), "l'ouverture n'a jamais commencé")
            measure.shutdown()
        self._assert_free("L1", "R1")

    def test_une_ouverture_perimee_rend_ses_videos(self):
        measure = self.ctrl.measure()
        measure.resetForNewSession()
        service = measure._service
        real = service.open_readers
        opened = threading.Event()
        release = threading.Event()
        kept: list[dict] = []  # tenus ici : seul un `close()` rend les fichiers

        def slow(left, right):
            result = real(left, right)
            kept.append(result)
            opened.set()
            release.wait(10)
            return result

        with patch.object(service, "open_readers", side_effect=slow):
            measure.refresh_async(self.videos["L1"], self.videos["R1"])
            self.assertTrue(opened.wait(10), "l'ouverture n'a jamais commencé")
            measure.cancelOpening()  # autre onglet : la demande est périmée
            opener = measure._open_thread
            release.set()
            opener.join(10)
        self.assertEqual([kept[0][side].is_open for side in ("left", "right")], [False, False])
        self._assert_free("L1", "R1")


del ContextChipSwitchTest
del _Base

if __name__ == "__main__":
    unittest.main()
