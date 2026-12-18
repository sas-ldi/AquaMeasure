"""L'établi par contexte : calibration par session, synchro par prise (D1 à D4).

`camera_parameters/` porte toujours les fichiers du contexte actif ; chaque
contexte a son dossier de rangement sous `camera_parameters/sessions/`.
Retours vérifiés : R1 (la calibration d'avant ressort), R2 (renommage), R4
(plusieurs prises par session), R5 (Synchronisation garde la session
précédente), F3 à F10 de l'audit.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
FV_ROOT = REPO_ROOT / "annotations"
for candidate in (APP_ROOT, REPO_ROOT, FV_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import src  # noqa: E402

for namespace_part in (APP_ROOT / "src", FV_ROOT / "src"):
    if str(namespace_part) not in src.__path__:
        src.__path__.append(str(namespace_part))

from src.annodb.connection import init_db  # noqa: E402
from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as session_module  # noqa: E402
from src.controllers.data_controller import stop_workers  # noqa: E402
from src.controllers.app_controller import (  # noqa: E402
    PAGE_MEASURE,
    PAGE_SESSIONS,
    PAGE_SYNC,
    AppController,
)
from src.util import paths  # noqa: E402
from interface.measure_wait import wait_measure_entry, wait_measure_open  # noqa: E402

FPS = 30.0


def _write_video(path: Path, frames: int, shade: int) -> None:
    import cv2

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (64, 48))
    assert writer.isOpened(), f"encodeur indisponible pour {path}"
    for i in range(frames):
        writer.write(np.full((48, 64, 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()


def _write_calibration(directory: Path, rmse: float, seed: float = 1.0) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    mtx = np.array([[800.0 * seed, 0, 32], [0, 800.0 * seed, 24], [0, 0, 1]])
    np.save(directory / "mtx1.npy", mtx)
    np.save(directory / "mtx2.npy", mtx)
    np.save(directory / "dist1.npy", np.zeros(5))
    np.save(directory / "dist2.npy", np.zeros(5))
    np.save(directory / "R.npy", np.eye(3))
    np.save(directory / "T.npy", np.array([[-100.0 * seed], [0.0], [0.0]]))
    np.save(directory / "stereo_rmse.npy", np.asarray([rmse]))


class _ImmediateThread:
    def __init__(self, *, target, daemon: bool):
        self._target = target

    def start(self):
        self._target()


class SessionWorkbenchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="session_workbench_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.cam = self.root / "camera_parameters"
        self.cam.mkdir()
        from src.annodb.rectify import ENV_CAMERA_PARAMS

        for name, value in (
            (ENV_CAMERA_PARAMS, str(self.cam)),
            ("FISH_VISION_DB", str(self.root / "annotations.db")),
            ("AQUAMEASURE_STORAGE_CONFIG", str(self.root / "storage.json")),
            ("FISH_VISION_SETTINGS", str(self.root / "settings.json")),
        ):
            self._set_env(name, value)
        from src.annodb import storage_config

        storage_config.invalidate_cache()
        self.addCleanup(storage_config.invalidate_cache)
        orig_dir = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: self.cam)
        self.addCleanup(setattr, paths, "camera_params_dir", orig_dir)
        init_db(self.root / "annotations.db", seed=True)

        self.videos = {}
        for shade, (name, frames) in enumerate((
            ("L1", 40), ("R1", 48), ("L2", 40), ("R2", 40),
            ("L3", 30), ("R3", 30), ("ML", 20), ("MR", 20),
        )):
            path = self.root / f"{name}.mp4"
            _write_video(path, frames, 20 * shade)
            self.videos[name] = str(path)
        self.ctrl = self._new_controller()

    def tearDown(self):
        self._drop_controller(self.ctrl)
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    # ── outils ─────────────────────────────────────────────────────

    def _set_env(self, name: str, value: str) -> None:
        previous = os.environ.get(name)
        os.environ[name] = value
        if previous is None:
            self.addCleanup(os.environ.pop, name, None)
        else:
            self.addCleanup(os.environ.__setitem__, name, previous)

    def _new_controller(self) -> AppController:
        ctrl = AppController()
        self.app.processEvents()
        return ctrl

    def _drop_controller(self, ctrl: AppController) -> None:
        self.app.processEvents()
        # Fermeture comme l'application (aboutToQuit) : sondes, aperçus et
        # vignettes de la fenêtre d'ajout gardent leur vidéo ouverte le temps
        # de la lire (WinError 32 sur R3.mp4 au nettoyage d'un PC chargé,
        # 30/11/2026 : seule la fermeture de Data était rejouée ici).
        self.assertTrue(ctrl.sessions().shutdown(), "fils de lecture finis à la fermeture")
        # Les fils de fond qui tiennent la base sont arrêtés et attendus.
        ctrl.data().shutdown()
        # Mesure garde les vidéos ouvertes : les fermer avant d'effacer le
        # dossier temporaire (Windows refuse de supprimer un fichier ouvert).
        ctrl.measure().resetForNewSession()
        # Et comme l'application qui se ferme : une ouverture en vol est
        # attendue, ses lecteurs rendus (WinError 32 sur R1.mp4, 18/12/2026).
        ctrl.measure().shutdown()
        ctrl.deleteLater()
        self.app.processEvents()
        # Fermer les vidéos relance des lectures de fond (bilan de session,
        # abondance de l'image) après l'arrêt ci-dessus : on les attend aussi
        # avant de jeter le moteur et d'effacer la base. Sans cela, un fil
        # encore en lecture rendait sa connexion à un moteur jeté (WinError 32
        # sur annotations.db au nettoyage, 30/11/2026).
        self.assertTrue(stop_workers(), "fils de fond finis à la fermeture")

    @property
    def sessions(self):
        return self.ctrl.sessions()

    def _create_via_form(self, site: str, name: str = "") -> str:
        s = self.sessions
        s.formName = name
        s.formSite = site
        s.formDate = "2026-10-20"
        s.createSession()
        self.app.processEvents()
        return s.selectedId

    def _create(self, site: str) -> str:
        import fish_annotate as fa

        return fa.create_session(site=site, session_date="2026-10-20")["session_id"]

    def _attach(self, sid: str, left: str, right: str, **kw) -> dict:
        import fish_annotate as fa

        return fa.attach_media_pair(sid, self.videos[left], self.videos[right], **kw)

    def _select(self, sid: str) -> None:
        self.sessions.refresh()
        self.sessions.selectSession(self.sessions._sessions.index_of(sid))
        self.app.processEvents()

    def _pair_ids(self, sid: str) -> list[str]:
        import fish_annotate as fa

        return [p["pair_id"] for p in fa.get_session(sid)["pairs"]]

    def _bytes(self, directory: Path, names) -> dict:
        return {
            name: (directory / name).read_bytes()
            for name in names
            if (directory / name).is_file()
        }

    def _active(self) -> dict:
        return json.loads((self.cam / sc.CONTEXT_FILE).read_text(encoding="utf-8"))

    # ── création : établi vide ─────────────────────────────────────

    def test_creation_vide_l_etabli_et_les_ecrans(self):
        # État laissé par la version précédente : une paire synchronisée
        # et une calibration globales.
        (self.cam / "videos.txt").write_text(
            f"{self.videos['L1']}\n{self.videos['R1']}\n", encoding="utf-8"
        )
        np.save(self.cam / "sync_frames.npy", np.asarray([4, 9], dtype=np.int64))
        np.save(self.cam / "trim_frames.npy", np.asarray([1, 30, 2, 31], dtype=np.int64))
        _write_calibration(self.cam, 0.77)
        self._drop_controller(self.ctrl)
        self.ctrl = self._new_controller()
        sync, calib = self.ctrl.sync(), self.ctrl.calibration()
        self.assertEqual(sync.syncOffset, 5)
        self.assertGreater(calib.rmseStereo, 0)

        sid = self._create_via_form("Récif neuf", "Sortie 1")

        for name in sc.SYNC_FILES + sc.CALIB_SET:
            self.assertFalse((self.cam / name).exists(), f"{name} resté sur l'établi")
        self.assertEqual(self._active()["session_id"], sid)
        self.assertEqual(self._active()["kind"], sc.KIND_CALIBRATION)
        self.assertEqual(sync.leftVideo, "")
        self.assertEqual(sync.rightVideo, "")
        self.assertEqual(sync.syncOffset, 0)
        self.assertEqual(sync.step, 0)
        self.assertEqual(calib.leftVideo, "")
        self.assertEqual(calib.rmseStereo, -1.0)
        self.assertFalse(calib.hasSavedCalibration)
        self.assertEqual(self.ctrl.measure().leftVideo, "")
        self.assertFalse(self.ctrl.syncOk)
        self.assertFalse(self.ctrl.calibOk)
        # Rien n'est perdu : l'établi sans propriétaire est sauvegardé.
        backups = list((self.cam / "sessions").glob(f"{sc.LEGACY_BACKUP_PREFIX}*"))
        self.assertEqual(len(backups), 1)
        self.assertTrue((backups[0] / "sync_frames.npy").is_file())
        self.assertTrue((backups[0] / "mtx1.npy").is_file())
        self.assertEqual(self.sessions.nextStep["label"], session_module.IMPORT_MIRE_LABEL)
        self.assertEqual(self.sessions.activeContext["label"], "Calibration")

    def test_nouvelle_session_ne_garde_rien_de_la_precedente(self):
        first = self._create_via_form("Récif A")
        _write_calibration(self.cam, 0.42)
        (self.cam / "videos.txt").write_text(
            f"{self.videos['ML']}\n{self.videos['MR']}\n", encoding="utf-8"
        )
        np.save(self.cam / "sync_frames.npy", np.asarray([2, 3], dtype=np.int64))
        self._create_via_form("Récif B")
        for name in ("videos.txt", "sync_frames.npy", "mtx1.npy", "R.npy"):
            self.assertFalse((self.cam / name).exists(), name)
        self.assertEqual(self.ctrl.calibration().rmseStereo, -1.0)
        # La session A a tout rangé dans son dossier calibration.
        stored = sc.calibration_dir(first)
        for name in ("videos.txt", "sync_frames.npy", "mtx1.npy", "R.npy", "stereo_rmse.npy"):
            self.assertTrue((stored / name).is_file(), name)

    # ── bascules entre prises ──────────────────────────────────────

    def _two_take_session(self) -> tuple[str, str, str]:
        sid = self._create("Récif A")
        self._attach(sid, "L1", "R1", frame_offset=5)
        self._attach(sid, "L2", "R2")
        self._select(sid)
        take_a, take_b = self._pair_ids(sid)
        return sid, take_a, take_b

    def test_prise_a_b_a_restaure_exactement_a_et_garde_la_calibration(self):
        sid, take_a, take_b = self._two_take_session()
        self.assertEqual(self._active()["kind"], sc.KIND_CALIBRATION)
        _write_calibration(self.cam, 0.42)
        self.ctrl.calibration().calibrationComplete.emit()
        calib_bytes = self._bytes(self.cam, sc.CALIB_FILES)
        self.assertTrue(calib_bytes)

        self.assertTrue(self.sessions.activateTake(take_a))
        self.assertEqual(
            sc.read_videos(self.cam), (self.videos["L1"], self.videos["R1"])
        )
        np.save(self.cam / "sync_frames.npy", np.asarray([3, 10], dtype=np.int64))
        np.save(self.cam / "trim_frames.npy", np.asarray([1, 20, 2, 21], dtype=np.int64))
        np.save(self.cam / "flash_roi.npy", np.asarray([0.1] * 8))
        (self.cam / "sync_curves.png").write_bytes(b"courbes A")
        a_bytes = self._bytes(self.cam, sc.SYNC_FILES)
        self.assertEqual(len(a_bytes), len(sc.SYNC_FILES))

        self.assertTrue(self.sessions.activateTake(take_b))
        self.assertEqual(
            sc.read_videos(self.cam), (self.videos["L2"], self.videos["R2"])
        )
        for name in ("sync_frames.npy", "trim_frames.npy", "flash_roi.npy", "sync_curves.png"):
            self.assertFalse((self.cam / name).exists(), f"{name} de A visible sur B")
        self.assertEqual(self._bytes(self.cam, sc.CALIB_FILES), calib_bytes)
        self.assertEqual(self.ctrl.sync().leftVideo, self.videos["L2"])
        self.assertEqual(self.ctrl.sync().syncOffset, 0)
        # F10 : les coches « fait » suivent le contexte actif.
        self.assertFalse(self.ctrl.syncOk)
        self.assertTrue(self.ctrl.calibOk)

        self.assertTrue(self.sessions.activateTake(take_a))
        self.assertEqual(self._bytes(self.cam, sc.SYNC_FILES), a_bytes)
        self.assertEqual(self._bytes(self.cam, sc.CALIB_FILES), calib_bytes)
        self.assertEqual(self.ctrl.sync().syncOffset, 7)
        self.assertTrue(self.ctrl.syncOk)
        self.assertEqual(self.sessions.activeContext["label"], "Prise 1")
        chips = self.sessions.contextChips
        self.assertEqual([c["label"] for c in chips], ["Mire", "Prise 1", "Prise 2"])
        self.assertEqual([c["state"] for c in chips], ["done", "active", "todo"])

    def test_page_calibration_ne_prend_jamais_les_videos_de_la_prise(self):
        sid, take_a, _take_b = self._two_take_session()
        sc.write_videos(self.videos["ML"], self.videos["MR"])
        self.sessions.activateTake(take_a)
        calib = self.ctrl.calibration()
        self.assertEqual(calib.leftVideo, self.videos["ML"])
        self.ctrl.prepareCalibrationPage()
        self.assertEqual(self._active()["kind"], sc.KIND_CALIBRATION)
        self.assertEqual(calib.leftVideo, self.videos["ML"])
        self.assertEqual(sc.read_videos(self.cam), (self.videos["ML"], self.videos["MR"]))

    def test_synchro_enregistree_sur_la_prise_2_ne_touche_que_la_prise_2(self):
        import fish_annotate as fa

        sid, take_a, take_b = self._two_take_session()
        self.sessions.activateTake(take_b)
        sync = self.ctrl.sync()
        self.assertEqual(sync.leftFrameCount, 40)
        sync.applyManual(2, 7)
        pairs = {p["pair_id"]: p for p in fa.get_session(sid)["pairs"]}
        self.assertEqual(pairs[take_b]["frame_offset"], 2)
        self.assertEqual(pairs[take_a]["frame_offset"], 5)
        takes = self.sessions.selectedTakes
        # Lot G : synchronisée (R1) ; la session n'a pas de calibration, la
        # règle R3 en donne la cause (R2) au lieu de « Prête à mesurer ».
        self.assertTrue(takes[1]["synced"])
        self.assertEqual((takes[1]["state"], takes[1]["cause"]), ("todo", "pas de calibration"))
        self.assertEqual(takes[1]["statusLabel"], "Pas de calibration")
        self.assertEqual(takes[1]["offsetText"], "+5 images")
        # Rangée tout de suite : rien ne dépend d'une bascule ultérieure.
        self.assertTrue((sc.take_dir(sid, take_b) / "sync_frames.npy").is_file())

    def test_synchro_deduite_de_la_prise_precedente(self):
        import fish_annotate as fa

        sid = self._create("Récif A")
        self._attach(sid, "L1", "R1")
        self._attach(sid, "L2", "R2")
        self._select(sid)
        take_a, take_b = self._pair_ids(sid)
        sync = self.ctrl.sync()
        self.sessions.activateTake(take_a)
        self.assertFalse(sync.canDeriveOffset)
        sync.applyManual(10, 13)  # décalage +3 ; L1 = 40 images, R1 = 48
        self.sessions.activateTake(take_b)
        self.assertTrue(sync.canDeriveOffset)
        # 3 + (40 - 48) = -5 : la prise droite plus longue commence plus tard.
        self.assertEqual(sync.derivedOffsetText, "-5 images d'après la prise 1")
        sync.deriveOffsetFromPreviousTake()
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [5, 0])
        self.assertEqual(sync.syncOffset, -5)
        pairs = {p["pair_id"]: p for p in fa.get_session(sid)["pairs"]}
        self.assertEqual(pairs[take_b]["frame_offset"], 5)

    def test_video_choisie_dans_sync_remplace_celle_de_la_prise_active(self):
        # Même règle que Mesure : changer une vidéo d'une prise la remplace
        # (l'ancienne synchro ne décrit plus la paire). Les autres prises
        # ne bougent pas ; ajouter une prise passe par « Ajouter les vidéos ».
        import fish_annotate as fa

        sid, take_a, take_b = self._two_take_session()
        self.sessions.activateTake(take_b)
        sync = self.ctrl.sync()
        sync.applyManual(1, 4)
        b_stored = self._bytes(sc.take_dir(sid, take_b), sc.SYNC_FILES)
        self.sessions.activateTake(take_a)
        sync.applyManual(3, 9)
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            sync.setUserVideo(True, self.videos["L3"])
            sync.setUserVideo(False, self.videos["R3"])
            for _ in range(3):
                self.app.processEvents()
        stored = fa.get_session(sid)
        pairs = {p["pair_id"]: p for p in stored["pairs"]}
        self.assertEqual(stored["pair_count"], 2)
        self.assertEqual(Path(pairs[take_a]["left_path"]).name, "L3.mp4")
        self.assertEqual(Path(pairs[take_a]["right_path"]).name, "R3.mp4")
        self.assertIsNone(pairs[take_a]["frame_offset"])
        self.assertEqual(pairs[take_b]["frame_offset"], 1)
        self.assertEqual(self._active()["pair_id"], take_a)
        self.assertEqual(self._active()["state"], sc.STATE_READY)
        self.assertEqual(sc.read_videos(self.cam), (self.videos["L3"], self.videos["R3"]))
        self.assertFalse((self.cam / "sync_frames.npy").exists())
        self.assertEqual(self._bytes(sc.take_dir(sid, take_b), sc.SYNC_FILES), b_stored)

    def test_video_d_une_autre_session_choisie_dans_sync_est_refusee(self):
        import fish_annotate as fa

        owner = self._create("Récif B")
        self._attach(owner, "L3", "R3")
        sid, take_a, _take_b = self._two_take_session()
        self.sessions.activateTake(take_a)
        sync = self.ctrl.sync()
        sync.applyManual(3, 9)
        a_bytes = self._bytes(self.cam, sc.SYNC_FILES)
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            sync.setUserVideo(True, self.videos["L3"])
            for _ in range(3):
                self.app.processEvents()
        # La prise reste intacte en base et retrouve son établi.
        pairs = {p["pair_id"]: p for p in fa.get_session(sid)["pairs"]}
        self.assertEqual(Path(pairs[take_a]["left_path"]).name, "L1.mp4")
        self.assertEqual(self._active()["state"], sc.STATE_READY)
        self.assertEqual(self.sessions.selectedId, sid)
        self.assertEqual(self._bytes(self.cam, sc.SYNC_FILES), a_bytes)
        self.assertEqual(sync.leftVideo, self.videos["L1"])
        self.assertEqual(
            list(np.load(sc.take_dir(sid, take_a) / "sync_frames.npy")), [3, 9]
        )

    def test_videos_choisies_dans_sync_en_contexte_calibration_sont_la_mire(self):
        import fish_annotate as fa

        sid = self._create_via_form("Récif A")
        sync = self.ctrl.sync()
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            sync.setUserVideo(True, self.videos["ML"])
            sync.setUserVideo(False, self.videos["MR"])
            for _ in range(3):
                self.app.processEvents()
        self.assertEqual(fa.get_session(sid)["pair_count"], 0)
        self.assertEqual(sc.read_videos(self.cam), (self.videos["ML"], self.videos["MR"]))
        self.sessions.overviewChanged.emit()
        self.assertTrue(self.sessions.selectedCalibration["hasVideos"])
        self.assertEqual(self.sessions.selectedCalibration["leftName"], "ML.mp4")
        self.assertEqual(self.sessions.nextStep["label"], "Synchroniser la mire")

    def test_formule_de_derivation(self):
        # Droite démarrée 10 images avant la gauche : delta = +10.
        self.assertEqual(sc.derive_sync_delta(10, 1000, 1000), 10)
        # Fichier droit plus long de 5 images : la prise suivante commence
        # 5 images plus tard à droite, le décalage baisse d'autant.
        self.assertEqual(sc.derive_sync_delta(10, 1000, 1005), 5)
        self.assertEqual(sc.sync_frames_for_delta(-4), (4, 0))
        self.assertEqual(sc.sync_frames_for_delta(6), (0, 6))

    # ── calibration par session ────────────────────────────────────

    def test_calibration_reussie_rangee_et_rattachee_en_base(self):
        import fish_annotate as fa

        sid = self._create("Récif A")
        self._attach(sid, "L1", "R1")
        self._select(sid)
        self.assertEqual(fa.get_session(sid)["pairs"][0]["calibration_id"], "")
        _write_calibration(self.cam, 0.42)
        self.ctrl.calibration().calibrationComplete.emit()
        stored = fa.get_session(sid)
        self.assertTrue(stored["calibration_id"])
        self.assertEqual(stored["pairs"][0]["calibration_id"], stored["calibration_id"])
        self.assertTrue(sc.has_complete_calibration(sc.calibration_dir(sid)))
        self.assertEqual(self.sessions.selectedCalibration["rmseText"], "erreur de calibration 0,42 px")
        self.assertTrue(self.sessions.selectedCalibration["calibrated"])
        # Une prise ajoutée ensuite reçoit la calibration de SA session (F4).
        self._attach(sid, "L2", "R2")
        self.assertEqual(
            fa.get_session(sid)["pairs"][1]["calibration_id"], stored["calibration_id"]
        )

    def test_prise_rattachee_recoit_la_calibration_de_sa_session(self):
        # F4 : l'établi porte la calibration d'une AUTRE session.
        import fish_annotate as fa

        first = self._create("Récif A")
        second = self._create("Récif B")
        self._select(first)
        _write_calibration(self.cam, 0.42)
        self.ctrl.calibration().calibrationComplete.emit()
        first_calib = fa.get_session(first)["calibration_id"]
        self._select(second)
        _write_calibration(self.cam, 0.9, seed=2.0)
        self.ctrl.calibration().calibrationComplete.emit()
        self.assertNotEqual(fa.get_session(second)["calibration_id"], first_calib)
        row = self._attach(first, "L1", "R1")
        self.assertEqual(row["pairs"][0]["calibration_id"], first_calib)
        third = self._create("Récif C")
        row = self._attach(third, "L2", "R2")
        self.assertEqual(row["pairs"][0]["calibration_id"], "")

    def test_calibration_en_echec_montre_celle_qui_reste_en_place(self):
        # Lot T6 : après un échec, le panneau Résultat montre la calibration
        # remise sur l'établi (celle de la mesure), plus « Aucun résultat ».
        sid = self._create("Récif A")
        self._select(sid)
        _write_calibration(self.cam, 0.42)
        calib = self.ctrl.calibration()
        calib.calibrationComplete.emit()
        calib.reloadForContext()
        self.assertAlmostEqual(calib.rmseStereo, 0.42)
        valid = self._bytes(sc.calibration_dir(sid), sc.CALIB_FILES)

        # Lancement raté : le moteur a écrit mtx1.npy puis s'est arrêté.
        calib._r_stamp = calib._r_file_stamp()
        np.save(self.cam / "mtx1.npy", np.eye(3) * 3)
        calib._on_finished()

        self.assertAlmostEqual(calib.rmseStereo, 0.42)
        self.assertIn("non enregistrée", calib.lastRunError)
        # La calibration valide de la session n'est pas détruite et revient
        # sur l'établi à la place du mélange.
        self.assertEqual(self._bytes(sc.calibration_dir(sid), sc.CALIB_FILES), valid)
        self.assertEqual(self._bytes(self.cam, sc.CALIB_FILES), valid)

    def test_calibration_d_une_autre_session_ne_ressort_pas(self):
        first = self._create("Récif A")
        second = self._create("Récif B")
        self._select(first)
        _write_calibration(self.cam, 0.42)
        self.ctrl.calibration().calibrationComplete.emit()
        self._select(second)
        calib = self.ctrl.calibration()
        self.assertEqual(calib.rmseStereo, -1.0)
        self.assertFalse(calib.hasSavedCalibration)
        self.assertEqual(self.sessions.nextStep["kind"], "load_calibration_videos")
        self.assertTrue(self.sessions.copyCalibrationFrom(first))
        self.assertTrue(calib.hasSavedCalibration)
        self.assertAlmostEqual(calib.rmseStereo, 0.42)
        import fish_annotate as fa

        self.assertTrue(fa.get_session(second)["calibration_id"])
        self.assertEqual(self.sessions.nextStep["kind"], "add_takes")

    # ── renommage ──────────────────────────────────────────────────

    def test_renommer_se_voit_partout(self):
        import fish_annotate as fa
        import fish_db_stats as fdb

        sid = self._create("Récif A")
        row = self._attach(sid, "L1", "R1")
        self._select(sid)
        self.assertTrue(self.sessions.renameSession(sid, "  Plongée du matin  "))
        idx = self.sessions._sessions.index_of(sid)
        self.assertEqual(self.sessions._sessions.row_at(idx)["name"], "Plongée du matin")
        self.assertEqual(self.sessions.selectedName, "Plongée du matin")
        self.assertEqual(self.sessions.activeContext["sessionName"], "Plongée du matin")
        self.assertEqual(self.ctrl.data().sessionTitle, "Plongée du matin")
        self.assertEqual(fa.get_session(sid)["name"], "Plongée du matin")
        self.assertEqual(
            fdb.get_session_metadata(row["left_media_id"])["session_title"],
            "Plongée du matin",
        )
        self.assertFalse(self.sessions.renameSelected("   "))
        self.assertEqual(fa.get_session(sid)["name"], "Plongée du matin")

    # ── ajout en lot ───────────────────────────────────────────────

    def test_appariement_dans_l_ordre_naturel_et_ajout_en_lot(self):
        import fish_annotate as fa

        names = {}
        for shade, (stem, frames) in enumerate((("G_10", 120), ("G_2", 30), ("G_1", 30),
                                                ("D_1", 30), ("D_10", 30), ("D_2", 30))):
            path = self.root / f"{stem}.mp4"
            # Contenus distincts : deux fichiers identiques seraient un seul média.
            _write_video(path, frames, 160 + 15 * shade)
            names[stem] = str(path)
        sid = self._create("Récif A")
        self._select(sid)
        # Comme la fenêtre : sondes hors du fil de l'interface, puis
        # proposition refaite (`probesReady`).
        self.sessions.proposeTakePairs([names["G_10"]], [names["D_1"]])
        self.sessions.proposeTakePairs(
            [names["G_10"], names["G_2"], names["G_1"]],
            [names["D_2"], names["D_10"], names["D_1"]],
        )
        self.assertTrue(self.sessions.waitProbes(20))
        proposal = self.sessions.proposeTakePairs(
            [names["G_10"], names["G_2"], names["G_1"]],
            [names["D_2"], names["D_10"], names["D_1"]],
        )
        self.assertEqual(
            [(p["leftName"], p["rightName"]) for p in proposal],
            [("G_1.mp4", "D_1.mp4"), ("G_2.mp4", "D_2.mp4"), ("G_10.mp4", "D_10.mp4")],
        )
        self.assertEqual(proposal[0]["warning"], "")
        self.assertIn("Durées différentes", proposal[2]["warning"])
        self.assertEqual(proposal[2]["leftDurationText"], "4 s")
        # La modale affiche « Prise N » et la durée : la recette réelle du
        # 27/10/2026 montrait « Prise nan » et une colonne Durée vide.
        self.assertEqual([p["position"] for p in proposal], [0, 1, 2])
        self.assertEqual(proposal[2]["durationText"], "1 s")

        done = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            submitted = self.sessions.addTakes(proposal)
        self.assertEqual(submitted, 3)
        self.assertEqual(done[-1][0], 3, done[-1][1])
        stored = fa.get_session(sid)
        self.assertEqual([p["position"] for p in stored["pairs"]], [0, 1, 2])
        self.assertEqual(
            [Path(p["left_path"]).name for p in stored["pairs"]],
            ["G_1.mp4", "G_2.mp4", "G_10.mp4"],
        )
        self.assertEqual(
            [t["label"] for t in self.sessions.selectedTakes], ["Prise 1", "Prise 2", "Prise 3"]
        )
        self.assertEqual(self.sessions.selectedTakes[0]["durationText"], "1 s")
        self.assertEqual(self.sessions.nextStep["kind"], "load_calibration_videos")
        self.sessions.proposeTakePairs([self.videos["L3"]], [self.videos["R3"]])
        self.assertTrue(self.sessions.waitProbes(20))
        more = self.sessions.proposeTakePairs([self.videos["L3"]], [self.videos["R3"]])
        self.assertEqual(more[0]["position"], 3, "à la suite des trois prises")

        # Un média = une session : le lot entier est refusé, clairement.
        other = self._create("Récif B")
        self._select(other)
        again = self.sessions.proposeTakePairs([names["G_2"], self.videos["L3"]],
                                               [names["D_2"], self.videos["R3"]])
        self.assertTrue(any("déjà dans la session" in p["warning"] for p in again))
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            self.sessions.addTakes(again)
        self.assertEqual(done[-1][0], 0)
        self.assertIn("appartient déjà", done[-1][1])
        self.assertIn("appartient déjà", self.sessions.statusText)
        self.assertEqual(fa.get_session(other)["pair_count"], 0)

    def test_detacher_une_prise_sans_mesure_seulement(self):
        import fish_annotate as fa

        sid, take_a, take_b = self._two_take_session()
        fa.add_observation(
            self.videos["L1"], 1, {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
            source="manual", frame_ref="absolute",
        )
        self.sessions.refresh()
        self.assertFalse(self.sessions.detachTake(take_a))
        self.assertIn("ne peut pas être retirée", self.sessions.statusText)
        self.sessions.activateTake(take_b)
        self.assertTrue(self.sessions.detachTake(take_b))
        self.assertEqual(self._pair_ids(sid), [take_a])
        self.assertEqual(self._active()["kind"], sc.KIND_CALIBRATION)
        # La vidéo est à nouveau libre.
        other = self._create("Récif B")
        self.assertEqual(self._attach(other, "L2", "R2")["pair_count"], 1)

    # ── étape suivante et Mesure ───────────────────────────────────

    def test_etape_suivante_de_bout_en_bout(self):
        import fish_annotate as fa

        sid = self._create_via_form("Récif A")
        s = self.sessions
        self.assertEqual(s.nextStep["label"], session_module.IMPORT_MIRE_LABEL)
        # Règle du 27/11/2026 : la mire se choisit dans la fenêtre d'ajout de
        # la session (mode « mire »), plus dans Synchronisation.
        pickers = []
        s.videoPickerRequested.connect(lambda mode, left, right: pickers.append(mode))
        s.runNextStep()
        self.app.processEvents()
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
        self.assertEqual(pickers, ["mire"])
        sc.write_videos(self.videos["ML"], self.videos["MR"])
        s.overviewChanged.emit()
        self.assertEqual(s.nextStep["label"], "Synchroniser la mire")
        np.save(self.cam / "sync_frames.npy", np.asarray([0, 1], dtype=np.int64))
        s.overviewChanged.emit()
        self.assertEqual(s.nextStep["label"], "Calibrer")
        _write_calibration(self.cam, 0.5)
        self.ctrl.calibration().calibrationComplete.emit()
        self.assertEqual(s.nextStep["label"], session_module.IMPORT_TAKES_LABEL)
        asked = []
        s.addTakesRequested.connect(lambda: asked.append(1))
        s.runNextStep()
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
        self.assertTrue(asked)
        self._attach(sid, "L1", "R1")
        s.refresh()
        self.assertEqual(s.nextStep["label"], "Synchroniser la prise 1")
        s.runNextStep()
        self.assertEqual(self._active()["kind"], sc.KIND_TAKE)
        self.ctrl.sync().applyManual(0, 2)
        self.assertEqual(s.nextStep["label"], "Mesurer la prise 1")
        s.runNextStep()
        self.assertEqual(self.ctrl.currentPage, PAGE_MEASURE)
        wait_measure_open(self.ctrl.measure())
        self.assertEqual(self.ctrl.measure().leftVideo, str(Path(self.videos["L1"]).resolve()))
        # Les vidéos de la mire ne sont jamais devenues une prise.
        self.assertEqual(fa.get_session(sid)["pair_count"], 1)

    def test_entrer_dans_mesure_depuis_la_calibration(self):
        import fish_annotate as fa

        sid = self._create_via_form("Récif A")
        # Contexte calibration : videos.txt porte la mire.
        sc.write_videos(self.videos["ML"], self.videos["MR"])
        self.ctrl.currentPage = PAGE_MEASURE
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(self.ctrl.measure().leftVideo, "")
        self.assertEqual(fa.get_session(sid)["pair_count"], 0)
        self.assertEqual(self.sessions.selectedId, sid)
        # Avec une prise, Mesure ouvre la prise, jamais la mire (F9).
        self.ctrl.currentPage = PAGE_SESSIONS
        self._attach(sid, "L1", "R1")
        self.sessions.refresh()
        self.sessions.activateCalibration()
        self.ctrl.currentPage = PAGE_MEASURE
        # Lot T5 : l'onglet et sa ligne d'attente d'abord, la bascule vers la
        # prise ensuite ; on attend la fin de l'entrée.
        wait_measure_entry(self.ctrl)
        self.assertEqual(self._active()["kind"], sc.KIND_TAKE)
        self.assertEqual(self.ctrl.measure().leftVideo, str(Path(self.videos["L1"]).resolve()))
        self.assertEqual(fa.get_session(sid)["pair_count"], 1)

    def test_entrer_dans_mesure_ne_rebascule_pas_la_session(self):
        owner = self._create("Récif A")
        self._attach(owner, "L1", "R1")
        other = self._create("Récif B")
        self._attach(other, "L2", "R2")
        self._select(other)
        self.assertTrue(self.sessions.activateTake(self._pair_ids(other)[0]))
        # videos.txt périmé : il désigne une paire rangée dans une autre session.
        sc.write_videos(self.videos["L1"], self.videos["R1"])
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            self.ctrl.currentPage = PAGE_MEASURE
            for _ in range(3):
                self.app.processEvents()
        self.assertEqual(self.sessions.selectedId, other)

    # ── démarrage ──────────────────────────────────────────────────

    def test_demarrage_avec_active_context_ne_copie_rien(self):
        sid, take_a, _take_b = self._two_take_session()
        self.sessions.activateTake(take_a)
        np.save(self.cam / "sync_frames.npy", np.asarray([1, 2], dtype=np.int64))
        self.sessions.activateCalibration()
        self.sessions.activateTake(take_a)
        # Travail fait après le dernier rangement (pas encore rangé).
        np.save(self.cam / "sync_frames.npy", np.asarray([8, 9], dtype=np.int64))
        before = self._bytes(self.cam, sc.SYNC_FILES)
        context_before = self._active()
        self._drop_controller(self.ctrl)
        self.ctrl = self._new_controller()
        self.assertEqual(self.sessions.selectedId, sid)
        self.assertEqual(self._bytes(self.cam, sc.SYNC_FILES), before)
        self.assertEqual(self._active()["pair_id"], context_before["pair_id"])
        self.assertEqual(self.ctrl.sync().syncOffset, 1)
        self.assertFalse(list((self.cam / "sessions").glob(f"{sc.LEGACY_BACKUP_PREFIX}*")))

    def test_bascule_interrompue_terminee_au_demarrage(self):
        sid, take_a, take_b = self._two_take_session()
        self.sessions.activateTake(take_a)
        np.save(self.cam / "sync_frames.npy", np.asarray([3, 4], dtype=np.int64))
        self.sessions.activateTake(take_b)
        self._drop_controller(self.ctrl)
        # Arrêt brutal au milieu d'une bascule vers A : établi à moitié vidé.
        sc.write_active(sc.make_context(sid, sc.KIND_TAKE, take_a), state=sc.STATE_SWITCHING)
        (self.cam / "videos.txt").unlink()
        self.ctrl = self._new_controller()
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [3, 4])
        self.assertEqual(self._active()["state"], sc.STATE_READY)

    def test_migration_douce_d_une_session_existante(self):
        sid = self._create("Récif A")
        self._attach(sid, "L1", "R1")
        self._drop_controller(self.ctrl)
        # Établi de la version précédente : il décrit la prise de la session.
        (self.cam / "videos.txt").write_text(
            f"{self.videos['L1']}\n{self.videos['R1']}\n", encoding="utf-8"
        )
        np.save(self.cam / "sync_frames.npy", np.asarray([4, 9], dtype=np.int64))
        _write_calibration(self.cam, 0.6)
        self.ctrl = self._new_controller()
        self._select(sid)
        (take,) = self._pair_ids(sid)
        self.assertEqual(self._active()["pair_id"], take)
        self.assertTrue((sc.take_dir(sid, take) / "sync_frames.npy").is_file())
        self.assertTrue(sc.has_complete_calibration(sc.calibration_dir(sid)))
        self.assertTrue((self.cam / "sync_frames.npy").is_file())


if __name__ == "__main__":
    unittest.main()
