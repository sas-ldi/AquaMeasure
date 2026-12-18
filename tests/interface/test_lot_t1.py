"""Lot T, équipe T1 (17/12/2026) : ouverture, import, mesure.

Mesure : la ligne de temps couvre tout le recouvrement des deux vidéos après
         décalage (négatif, nul, positif, flash en fin de vidéo).
E11 :    ouverture d'une prise hors du fil de l'interface ; un jeton périme
         une demande dépassée ; l'échec est dit en mots ; un lecteur déjà
         ouvert sur la même paire est gardé.
E1 :     le choix d'une vidéo part du dossier de la session et le retient.
E2 :     la ligne d'attente de l'import situe la lecture dans tout le lot.
E12 :    un échec passager de Fishial est réessayé, au plus une fois par minute.
Auto :   une longueur automatique incohérente n'est jamais proposée.
R-ERREUR : aucun message technique brut.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent, APP_ROOT.parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_to_coco_journey as cj  # noqa: E402
from measure_wait import wait_measure_open  # noqa: E402
from src.backend.measure_service import MeasureService  # noqa: E402
from src.controllers import fish_controller as fish_mod  # noqa: E402
from src.controllers import measure_controller as measure_mod  # noqa: E402
from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as session_mod  # noqa: E402
from src.controllers.fish_controller import FishController  # noqa: E402
from src.controllers.measure_controller import MeasureController  # noqa: E402
from src.util import paths  # noqa: E402
from src.util.human_errors import GENERIC_CAUSE, human_error  # noqa: E402


def _write_video(path: Path, frames: int = 12, shade: int = 30) -> str:
    import cv2

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (64, 48))
    for i in range(frames):
        writer.write(np.full((48, 64, 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()
    return str(path)


class TimelineOverlapTest(unittest.TestCase):
    """`_recompute_timeline` : seul le décalage borne ce qui se mesure."""

    def _timeline(self, left_sync, right_sync, left_fc, right_fc):
        service = MeasureService()
        service._left_sync, service._right_sync = left_sync, right_sync
        service._left_fc, service._right_fc = left_fc, right_fc
        service._recompute_timeline()
        return service

    def _assert_covers_overlap(self, service, left_fc, right_fc):
        delta = service.sync_offset()
        count = service.frame_count()
        first_l, first_r = service.left_abs_frame(0), service.right_abs_frame(0)
        last_l, last_r = service.left_abs_frame(count - 1), service.right_abs_frame(count - 1)
        self.assertEqual(first_r - first_l, delta)
        # Première image : l'une des deux vidéos commence ; dernière : l'une finit.
        self.assertEqual(min(first_l, first_r), 0)
        self.assertTrue(last_l == left_fc - 1 or last_r == right_fc - 1)
        self.assertTrue(0 <= last_l < left_fc and 0 <= last_r < right_fc)

    def test_decalage_nul(self):
        service = self._timeline(120, 120, 500, 480)
        self.assertEqual(service.frame_count(), 480)
        self._assert_covers_overlap(service, 500, 480)

    def test_decalage_positif(self):
        service = self._timeline(73, 80, 500, 500)
        self.assertEqual(service.sync_offset(), 7)
        self.assertEqual(service.frame_count(), 493)
        self._assert_covers_overlap(service, 500, 500)

    def test_decalage_negatif(self):
        service = self._timeline(73, 72, 500, 500)
        self.assertEqual(service.sync_offset(), -1)
        self.assertEqual(service.left_abs_frame(0), 1)
        self.assertEqual(service.right_abs_frame(0), 0)
        self.assertEqual(service.frame_count(), 499)
        self._assert_covers_overlap(service, 500, 500)

    def test_flash_en_fin_de_video(self):
        # Prise de 3 min de Madagascar : flash aux images 8663 / 8661 sur
        # 8730. Avant : 67 images mesurables.
        service = self._timeline(8663, 8661, 8730, 8730)
        self.assertEqual(service.frame_count(), 8728)
        self._assert_covers_overlap(service, 8730, 8730)
        # L'image du flash reste à sa place dans le fichier.
        self.assertEqual(service.left_abs_frame(service.aligned_index_from_left_abs(8663)), 8663)

    def test_videos_sans_recouvrement(self):
        self.assertEqual(self._timeline(0, 900, 500, 500).frame_count(), 0)

    def test_debut_fige_des_lignes_historiques_inchange(self):
        # Les lignes d'avant la bascule en image absolue ont été écrites avec
        # ce début-là : il ne suit pas la nouvelle ligne de temps.
        self.assertEqual(sc.timeline_offset_from_sync(8663, 8661), 8663)
        self.assertEqual(sc.timeline_offset_from_sync(0, 5), 0)


class _ControllerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_t1_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        cam = self.root / "camera_parameters"
        cam.mkdir()
        original = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: cam)
        self.addCleanup(setattr, paths, "camera_params_dir", original)
        self.ctrl = MeasureController()
        self.addCleanup(self._close)
        self.a = (_write_video(self.root / "a_g.mp4"), _write_video(self.root / "a_d.mp4"))
        self.b = (_write_video(self.root / "b_g.mp4", 20), _write_video(self.root / "b_d.mp4", 20))

    def _close(self):
        self.ctrl.resetForNewSession()
        self.ctrl.shutdown()
        self.assertTrue(self.ctrl._service.wait_closed())

    def _gate(self, held_path: str) -> threading.Event:
        """Retient l'ouverture de `held_path` jusqu'à ce que l'épreuve la libère."""
        release = threading.Event()
        real = self.ctrl._service.open_readers

        def gated(left, right):
            if left == held_path:
                release.wait(10.0)
            return real(left, right)

        self.ctrl._service.open_readers = gated
        return release


class AsyncOpenTest(_ControllerCase):
    def test_l_ecran_attend_puis_montre_la_prise(self):
        done = []
        self.ctrl.refresh_async(*self.a, label="Ouverture de la prise 1", on_done=done.append)
        self.assertTrue(self.ctrl.opening, "la ligne d'attente est là tout de suite")
        self.assertEqual(self.ctrl.openingText, "Ouverture de la prise 1")
        self.assertEqual(self.ctrl.frameCount, 0, "rien n'est ouvert sur le fil de l'interface")
        self.assertEqual(done, [])
        self.assertTrue(wait_measure_open(self.ctrl))
        self.assertFalse(self.ctrl.opening)
        self.assertEqual(done, [True])
        self.assertEqual(self.ctrl.frameCount, 12)
        self.assertEqual(self.ctrl.leftVideo, self.a[0])
        self.assertEqual(self.ctrl.openError, "")

    def test_demande_depassee_par_une_autre_prise_ignoree(self):
        release = self._gate(self.a[0])
        first, second = [], []
        self.ctrl.refresh_async(*self.a, on_done=first.append)
        self.ctrl.refresh_async(*self.b, on_done=second.append)
        self.assertTrue(wait_measure_open(self.ctrl))
        self.assertEqual(self.ctrl.leftVideo, self.b[0])
        release.set()
        time.sleep(0.2)
        wait_measure_open(self.ctrl)
        self.assertEqual(first, [], "le rappel d'une demande périmée n'est jamais appelé")
        self.assertEqual(second, [True])
        self.assertEqual(self.ctrl.leftVideo, self.b[0], "la prise A n'est jamais appliquée par-dessus B")
        self.assertEqual(self.ctrl.frameCount, 20)

    def test_autre_onglet_perime_l_ouverture(self):
        release = self._gate(self.a[0])
        done = []
        self.ctrl.refresh_async(*self.a, on_done=done.append)
        self.ctrl.cancelOpening()
        self.assertFalse(self.ctrl.opening)
        release.set()
        time.sleep(0.2)
        wait_measure_open(self.ctrl)
        self.assertEqual(done, [])
        self.assertEqual(self.ctrl.frameCount, 0)
        self.assertEqual(self.ctrl.leftVideo, "")
        self.assertTrue(self.ctrl._service.wait_closed(), "les lecteurs ouverts pour rien sont rendus")

    def test_chargement_direct_perime_l_ouverture(self):
        release = self._gate(self.a[0])
        done = []
        self.ctrl.refresh_async(*self.a, on_done=done.append)
        self.ctrl.refresh(*self.b)
        release.set()
        time.sleep(0.2)
        wait_measure_open(self.ctrl)
        self.assertEqual(done, [])
        self.assertEqual(self.ctrl.leftVideo, self.b[0])

    def test_meme_paire_redemandee_pendant_l_ouverture(self):
        release = self._gate(self.a[0])
        calls = []
        real = self.ctrl._service.open_readers
        self.ctrl._service.open_readers = lambda l, r: (calls.append(l), real(l, r))[1]
        first, second = [], []
        self.ctrl.refresh_async(*self.a, on_done=first.append)
        self.ctrl.refresh_async(*self.a, on_done=second.append)
        release.set()
        self.assertTrue(wait_measure_open(self.ctrl))
        self.assertEqual((first, second), ([True], [True]))
        self.assertEqual(calls, [self.a[0]], "une seule ouverture pour la même paire")

    def test_fichier_introuvable_dit_en_mots(self):
        done = []
        missing = str(self.root / "partie.mp4")
        self.ctrl.refresh_async(missing, self.a[1], on_done=done.append)
        self.assertFalse(wait_measure_open(self.ctrl))
        self.assertEqual(done, [False])
        self.assertEqual(self.ctrl.openError, "Fichier introuvable : « partie.mp4 »")
        self.assertIn("reliez-le", self.ctrl.openErrorRemedy)
        self.assertEqual(self.ctrl.frameCount, 0)

    def test_video_illisible_dite_en_mots(self):
        bad = self.root / "abimee.mp4"
        bad.write_bytes(b"pas une video" * 50)
        self.ctrl.refresh_async(str(bad), self.a[1])
        self.assertFalse(wait_measure_open(self.ctrl))
        self.assertEqual(self.ctrl.openError, "Vidéo illisible : « abimee.mp4 »")
        for raw in ("cannot open", "Error", "cv2", "Traceback"):
            self.assertNotIn(raw, self.ctrl.openError + self.ctrl.openErrorRemedy)
        # Une ouverture réussie efface la cause.
        self.ctrl.refresh_async(*self.a)
        self.assertTrue(wait_measure_open(self.ctrl))
        self.assertEqual(self.ctrl.openError, "")

    def test_lecteur_deja_ouvert_sur_la_meme_paire_garde(self):
        self.ctrl.refresh(*self.a)
        service = self.ctrl._service
        readers = (service._left_cap, service._right_cap)
        self.assertIsNotNone(readers[0])
        done = []
        self.ctrl.refresh_async(*self.a, on_done=done.append)
        self.assertFalse(self.ctrl.opening, "rien à attendre : la paire est ouverte")
        self.assertEqual(done, [True])
        self.assertIs(service._left_cap, readers[0])
        self.assertIs(service._right_cap, readers[1])
        # Un fichier remplacé au même endroit n'est pas « la même paire ».
        service._open_signature = (("autre", 1, 1), service._open_signature[1])
        self.assertFalse(service.has_pair_open(*self.a))

    def test_synchro_relue_quand_le_lecteur_est_garde(self):
        self.ctrl.refresh(*self.a)
        self.assertEqual(self.ctrl.frameCount, 12)
        np.save(str(paths.cam_param("sync_frames.npy")), np.array([5, 2]))
        self.ctrl.refresh(*self.a)
        self.assertEqual(self.ctrl._service.sync_offset(), -3)
        self.assertEqual(self.ctrl.frameCount, 9)


class VideoFolderTest(_ControllerCase):
    def test_choix_ouvert_sur_le_dossier_de_la_session_et_retenu(self):
        asked, kept = [], []
        self.ctrl.set_video_folder_hooks(lambda: "D:/terrain/RoseGarden", kept.append)

        def dialog(_parent, title, start, _filter):
            asked.append((title, start))
            return self.a[0], ""

        with patch.object(measure_mod.QFileDialog, "getOpenFileName", dialog):
            self.ctrl.pickLeftVideo()
        self.assertEqual(asked, [("Vidéo gauche", "D:/terrain/RoseGarden")])
        self.assertEqual(kept, [self.a[0]])
        self.assertEqual(self.ctrl.leftVideo, self.a[0])


class ImportTextsTest(unittest.TestCase):
    def test_octets_lus_en_mots(self):
        gib = float(1 << 30)
        self.assertEqual(session_mod.bytes_progress_text(1.2 * gib, 3.8 * gib), "1,2 / 3,8 Go")
        self.assertEqual(session_mod.bytes_progress_text(120 * (1 << 20), 850 * (1 << 20)), "120 / 850 Mo")

    def test_la_lecture_est_situee_dans_tout_le_lot(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for name, size in (("g1.mp4", 1000), ("d1.mp4", 3000)):
                path = Path(tmp) / name
                path.write_bytes(b"\0" * size)
                files.append(str(path))
            seen = []

            class _Signal:
                emit = staticmethod(lambda *args: seen.append(args))

            class _Fake:
                _importProgress = _Signal()

            report = session_mod.SessionController._import_progress_reporter(_Fake(), [tuple(files)])
            report(files[0], 1000, 1000)
            report(files[1], 3000, 3000)
        self.assertEqual(seen, [("g1", 1000.0, 4000.0), ("d1", 4000.0, 4000.0)])

    def test_deux_fichiers_de_meme_nom_departages_par_leur_dossier(self):
        seen = []

        class _Signal:
            emit = staticmethod(lambda *args: seen.append(args[0]))

        class _Fake:
            _importProgress = _Signal()

        pairs = [("G:/x/LEFT/Runcam6_0016.MP4", "G:/x/RIGHT/Runcam6_0015.MP4"),
                 ("G:/x/LEFT/Runcam6_0017.MP4", "G:/x/RIGHT/Runcam6_0016.MP4")]
        report = session_mod.SessionController._import_progress_reporter(_Fake(), pairs)
        for left, right in pairs:
            report(left, 10, 10)
            report(right, 10, 10)
        self.assertEqual(seen, ["LEFT/Runcam6_0016", "Runcam6_0015", "Runcam6_0017", "RIGHT/Runcam6_0016"])

    def test_au_plus_dix_messages_par_seconde(self):
        seen = []

        class _Signal:
            emit = staticmethod(lambda *args: seen.append(args))

        class _Fake:
            _importProgress = _Signal()

        report = session_mod.SessionController._import_progress_reporter(_Fake(), [])
        for done in range(1, 500):
            report("x.mp4", done, 1000)
        self.assertLess(len(seen), 5)
        report("x.mp4", 1000, 1000)
        self.assertEqual(seen[-1][1], 1000.0, "la fin est toujours dite")

    def test_echec_d_import_jamais_brut(self):
        from src.annodb.projects import MediaIncomplete

        self.assertEqual(
            session_mod.import_error_text(MediaIncomplete("G:/x/Runcam6_0016.MP4")),
            "Vidéo incomplète (copie ou téléchargement interrompu ?) : « Runcam6_0016.MP4 »")
        text = session_mod.import_error_text(MemoryError("alloc.cpp:73: Insufficient memory"))
        self.assertTrue(text.startswith("Mémoire insuffisante"))
        self.assertNotIn("alloc.cpp", text)
        text = session_mod.import_error_text(OSError(28, "No space left on device"))
        self.assertTrue(text.startswith("Disque plein"))

    def test_infobulle_de_calibration_sans_mot_double(self):
        tip = session_mod.CALIBRATION_TIP.format(
            label="Calibration 1", size="1920 × 1080", rmse=session_mod.format_rmse(0.42))
        self.assertEqual(tip.count("erreur"), 1)
        self.assertIn("erreur de calibration 0,42 px", tip)

    def test_regles_du_traducteur(self):
        self.assertEqual(human_error("cannot open video: G:/x.mp4")[0], "Vidéo illisible")
        self.assertEqual(human_error("FileNotFoundError: G:/x.mp4")[0], "Fichier introuvable")
        self.assertEqual(human_error("[mov] partial file")[0], "Vidéo incomplète")
        self.assertEqual(human_error("KeyError: 'x'")[0], GENERIC_CAUSE)


class _FishCase(unittest.TestCase):
    setUpClass = classmethod(cj.MeasureToCocoJourneyTest.setUpClass.__func__)
    setUp = cj.MeasureToCocoJourneyTest.setUp
    _set_env = cj.MeasureToCocoJourneyTest._set_env

    def tearDown(self):
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()


class FishialRetryTest(_FishCase):
    def test_un_echec_passager_n_est_pas_une_panne(self):
        fish = FishController(self.measure)
        fish._fishial_warmup_done = True
        fish._on_fishial_warm(False, "RuntimeError: CUDA out of memory")
        self.assertNotEqual(fish.fishialState, "error")
        self.assertFalse(fish._fishial_warmup_done, "le prochain besoin réessaie")
        self.assertFalse(fish._fishial_retry_due(), "pas dans la minute qui suit")
        fish._fishial_last_try -= fish_mod.FISHIAL_RETRY_S + 1
        self.assertTrue(fish._fishial_retry_due())

    def test_nouvel_essai_au_plus_une_fois_par_minute(self):
        fish = FishController(self.measure)
        starts = []

        class _Worker:
            class finished_ok:  # noqa: N801 - forme du signal Qt
                connect = staticmethod(lambda _slot: None)

            def start(self):
                starts.append(1)

        with patch.object(fish_mod.model_threads, "keep", lambda worker, label="": _Worker()), \
                patch.object(fish_mod, "_FishialWarmupWorker", lambda: None):
            fish.warm_fishial()
            self.assertEqual(len(starts), 1)
            fish._on_fishial_warm(False, "MemoryError")
            fish.warm_fishial()
            self.assertEqual(len(starts), 1, "pas de nouvel essai avant une minute")
            fish._fishial_last_try -= fish_mod.FISHIAL_RETRY_S + 1
            fish.warm_fishial()
            self.assertEqual(len(starts), 2)

    def test_deux_echecs_de_suite_en_panne(self):
        fish = FishController(self.measure)
        fish._on_fishial_warm(False, "MemoryError")
        fish._on_fishial_warm(False, "MemoryError")
        self.assertEqual(fish.fishialState, "error")
        self.assertEqual(fish._classify_manual_box({"x1": 0}), {"x1": 0})

    def test_un_succes_remet_le_compte_a_zero(self):
        fish = FishController(self.measure)
        fish._on_fishial_warm(False, "MemoryError")
        with patch("fishial_classify.status", return_value={"version": "v0"}), \
                patch("fishial_classify.engine_device", return_value="cpu"):
            fish._on_fishial_warm(True, "")
            self.assertEqual(fish.fishialState, "ready")
        fish._on_fishial_warm(False, "MemoryError")
        self.assertNotEqual(fish.fishialState, "error")

    def test_manque_definitif_dit_tout_de_suite(self):
        fish = FishController(self.measure)
        fish._on_fishial_warm(False, fish_mod.FISHIAL_ABSENT_REASON)
        self.assertEqual(fish.fishialState, "absent")
        self.assertEqual(fish._fishial_failures, 0)


class AutoLengthTest(_FishCase):
    def _fish(self):
        fish = FishController(self.measure)
        image = np.zeros((80, 100, 3), dtype=np.uint8)
        self.measure.rectified_pair = lambda _index: (image, image, np.eye(3, 4), np.eye(3, 4))
        fish._measure_target_box = lambda: ({"x1": 10.0, "y1": 20.0, "x2": 60.0, "y2": 70.0}, -1)
        self.set_calls = []
        self.measure.set_distance_mm = self.set_calls.append
        self.measure.applySparseBBoxMeasure = lambda *args: self.set_calls.append(args[-1])
        return fish

    def _result(self, end_a, end_b):
        length = float(np.linalg.norm(np.array(end_b) - np.array(end_a)))
        return {"length_mm": length, "end_a_mm": end_a, "end_b_mm": end_b,
                "pixel_a": (10.0, 45.0), "pixel_b": (60.0, 45.0), "score_a": 0.5, "score_b": 0.5}

    def test_appariement_incoherent_jamais_propose(self):
        fish = self._fish()
        result = self._result((-80.0, 0.0, 520.0), (150.0, 0.0, 9200.0))
        with patch("fish_sparse_measure.measure_bbox_length_mm", return_value=result):
            fish.measureSelectedBoxLength()
        self.assertEqual(self.set_calls, [], "aucune longueur posée")
        self.assertIn("Mesure automatique écartée", fish.statusText)
        self.assertIn("Placez les quatre points à la main", fish.statusText)
        self.assertNotIn("8683", fish.statusText.replace("\u202f", "").replace(" ", ""))

    def test_longueur_coherente_proposee(self):
        fish = self._fish()
        result = self._result((-100.0, 0.0, 1500.0), (120.0, 5.0, 1540.0))
        with patch("fish_sparse_measure.measure_bbox_length_mm", return_value=result):
            fish.measureSelectedBoxLength()
        self.assertEqual(len(self.set_calls), 1)
        self.assertAlmostEqual(self.set_calls[0], result["length_mm"], places=3)


if __name__ == "__main__":
    unittest.main()
