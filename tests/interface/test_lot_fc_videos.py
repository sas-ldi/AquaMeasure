"""Lots F et C : un seul chemin d'ajout, brouillon, vidéos à relier, appariement.

Sur le vrai `SessionController` (par `AppController`), données isolées dans un
dossier temporaire.

- F : la mire ne devient jamais une prise en silence (un geste explicite le fait, 30/11) ; aucune commande vidéo de Mesure ne
  crée ni ne remplace une prise sans le dire ; sur refus, Mesure revient à la
  prise affichée avant ; mesurer sans session range la paire dans un brouillon.
- C : un dossier indiqué une fois relie toutes les prises d'une session dont
  le disque a changé de lettre ; un fichier d'empreinte différente n'est jamais
  relié sans confirmation ; l'appariement ne se décale plus quand un fichier
  manque au milieu d'une série.
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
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
from src.controllers.app_controller import (  # noqa: E402
    PAGE_MEASURE,
    PAGE_SESSIONS,
    AppController,
)
from src.controllers.notices import NOTICE_WARNING  # noqa: E402
from src.util import paths, take_pairing  # noqa: E402
from interface.measure_wait import wait_measure_open  # noqa: E402

FPS = 30.0
# Le vrai fil d'exécution : les tests remplacent `threading.Thread` par un
# appel direct, sauf ceux qui vérifient qu'un travail quitte le fil de l'interface.
REAL_THREAD = threading.Thread


def _write_video(path: Path, frames: int, shade: int, size: tuple[int, int] = (64, 48)) -> None:
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, size)
    assert writer.isOpened(), f"encodeur indisponible pour {path}"
    for i in range(frames):
        writer.write(np.full((size[1], size[0], 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()


def _write_calibration(directory: Path, rmse: float) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    mtx = np.array([[800.0, 0, 32], [0, 800.0, 24], [0, 0, 1]])
    np.save(directory / "mtx1.npy", mtx)
    np.save(directory / "mtx2.npy", mtx)
    np.save(directory / "dist1.npy", np.zeros(5))
    np.save(directory / "dist2.npy", np.zeros(5))
    np.save(directory / "R.npy", np.eye(3))
    np.save(directory / "T.npy", np.array([[-100.0], [0.0], [0.0]]))
    np.save(directory / "stereo_rmse.npy", np.asarray([rmse]))


class _ImmediateThread:
    def __init__(self, *, target, daemon: bool):
        self._target = target

    def start(self):
        self._target()


class LotFCBase(unittest.TestCase):
    VIDEOS = (("L1", 40), ("R1", 40), ("L2", 40), ("R2", 40), ("ML", 20), ("MR", 20))

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_fc_")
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

        # Les vidéos vivent dans un « disque » qu'un test peut renommer.
        self.disk = self.root / "disqueE"
        self.videos = {}
        for shade, (name, frames) in enumerate(self.VIDEOS):
            path = self.disk / "Mada" / "J1" / f"{name}.mp4"
            _write_video(path, frames, 25 * shade)
            self.videos[name] = str(path)
        thread = patch("src.controllers.session_controller.threading.Thread", _ImmediateThread)
        thread.start()
        self.addCleanup(thread.stop)
        # Aperçus de la fenêtre d'ajout : dans le dossier du test.
        previews = patch.object(session_module, "preview_dir", lambda: self.root / "apercus")
        previews.start()
        self.addCleanup(previews.stop)
        self.ctrl = AppController()
        self.app.processEvents()
        self.asked: list[dict] = []
        self._on_ask = self.asked.append
        self.ctrl.confirmationRequested.connect(self._on_ask)
        # Demandes d'ouverture de la fenêtre d'ajout : (mode, gauche, droite).
        self.pickers: list[tuple] = []
        self.ctrl.sessions().videoPickerRequested.connect(
            lambda mode, left, right: self.pickers.append((mode, left, right))
        )

    def tearDown(self):
        self._pump()
        # Sondes, aperçus et preuves en cours : la fermeture du contrôleur les
        # attend, la vidéo lue est rendue avant d'effacer le dossier.
        self.assertTrue(self.ctrl.sessions().shutdown(), "fils de lecture finis à la fermeture")
        # Référentiel et bilan de session se lisent en tâche de fond : leurs
        # fils rendent la base avant qu'elle soit effacée.
        self.ctrl.data().shutdown()
        # Mesure garde les vidéos ouvertes : les fermer avant d'effacer le
        # dossier temporaire (Windows refuse de supprimer un fichier ouvert).
        self.ctrl.measure().resetForNewSession()
        self.ctrl.deleteLater()
        self._pump()
        # Fermer les vidéos relance des lectures de fond (bilan, abondance)
        # après l'arrêt ci-dessus : attendues aussi avant de jeter le moteur.
        from src.controllers.data_controller import stop_workers

        self.assertTrue(stop_workers(), "fils de fond finis à la fermeture")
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

    def _pump(self, rounds: int = 6) -> None:
        for _ in range(rounds):
            self.app.processEvents()
        # Lot T (E11) : une prise s'ouvre hors du fil de l'interface.
        wait_measure_open(self.ctrl.measure())

    @property
    def sessions(self):
        return self.ctrl.sessions()

    @property
    def measure(self):
        return self.ctrl.measure()

    def _create(self, site: str = "Récif A") -> str:
        import fish_annotate as fa

        return fa.create_session(site=site, session_date="2026-11-20")["session_id"]

    def _attach(self, sid: str, left: str, right: str, **kw) -> dict:
        import fish_annotate as fa

        return fa.attach_media_pair(sid, self.videos[left], self.videos[right], **kw)

    def _select(self, sid: str) -> None:
        self.sessions.refresh()
        self.sessions.selectSession(self.sessions._sessions.index_of(sid))
        self._pump()

    def _session(self, sid: str) -> dict:
        import fish_annotate as fa

        return fa.get_session(sid)

    def _notices(self, kind: str = "") -> list[str]:
        return [text for k, text, _d in self.ctrl.recentNotices() if not kind or k == kind]

    def _answer(self, accepted: bool) -> dict:
        spec = self.asked[-1]
        self.ctrl.answerConfirmation(int(spec["token"]), accepted)
        self._pump()
        return spec

    def _name(self, path: str) -> str:
        return Path(path).name if path else ""

    def _open_take(self, pair_id: str) -> None:
        """Ouvre une prise ; attend, comme l'utilisateur, la fin d'un travail en cours."""
        end = time.time() + 10
        while not self.sessions.activateTake(pair_id):
            self.assertLess(time.time(), end, self.sessions.statusText)
            self._pump()
            time.sleep(0.05)

    def _session_with_mire(self) -> str:
        """Session en contexte calibration, mire chargée et synchronisée, sans prise."""
        sid = self._create()
        self._select(sid)
        self.assertEqual(sc.read_active()["kind"], sc.KIND_CALIBRATION)
        sc.write_videos(self.videos["ML"], self.videos["MR"])
        np.save(self.cam / "sync_frames.npy", np.asarray([2, 3], dtype=np.int64))
        self.ctrl.sync().reloadForContext()
        return sid

    def _session_with_take(self) -> tuple[str, str]:
        """Session dont la Prise 1 (L1, R1) est ouverte dans Mesure."""
        sid = self._create()
        self._attach(sid, "L1", "R1", frame_offset=0)
        self._select(sid)
        pair_id = self._session(sid)["pairs"][0]["pair_id"]
        self._open_take(pair_id)
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()
        self.assertEqual(self._name(self.measure.leftVideo), "L1.mp4")
        return sid, pair_id


class MireNeverATakeTest(LotFCBase):
    """Essai réel confirmé sur le code d'origine : en contexte calibration sans
    prise, « Charger depuis Sync » et « Recharger dernière paire » faisaient de
    ML.mp4 / MR.mp4 la Prise 1 (« Vidéo ajoutée : 1 prise dans la session »)."""

    def test_charger_depuis_sync_ne_fait_pas_de_la_mire_une_prise(self):
        sid = self._session_with_mire()
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()
        self.measure.loadVideosFromSync()
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 0)
        self.assertEqual(self.measure.leftVideo, "", "la mire ne se charge pas dans Mesure")
        self.assertIn(session_module.MIRE_NOT_A_TAKE_TEXT, self._notices(NOTICE_WARNING))
        self.assertEqual(self.asked, [], "aucune création n'est même proposée")

    def test_recharger_derniere_paire_ne_fait_pas_de_la_mire_une_prise(self):
        sid = self._session_with_mire()
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()
        self.measure.reloadActivePair()
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 0)
        self.assertEqual(self.measure.leftVideo, "")
        self.assertIn(session_module.MIRE_NOT_A_TAKE_TEXT, self._notices(NOTICE_WARNING))

    def test_mire_chargee_par_un_autre_chemin_reste_la_mire(self):
        # Ancien chemin du défaut : la paire de l'établi chargée dans Mesure
        # par un geste (`refresh` hors chargement silencieux).
        sid = self._session_with_mire()
        self.measure.refresh("", "")
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 0)
        self.assertEqual(self.measure.leftVideo, "", "Mesure ne reste pas sur la mire")
        self.assertIn(session_module.MIRE_NOT_A_TAKE_TEXT, self._notices(NOTICE_WARNING))
        self.assertEqual(self.asked, [])
        self.sessions.attachCurrentPair()
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 0)

    def test_mire_ajoutee_par_la_fenetre_d_ajout_reprend_sa_synchro(self):
        # Décision de Thomas du 30/11/2026 : la règle F9 est levée par un
        # geste explicite. La fenêtre d'ajout dit que ce sont les vidéos de
        # la mire (sans bloquer) ; l'ajout fait une prise qui reprend la
        # synchro de la mire, jamais une prise « à synchroniser ».
        sid = self._session_with_mire()
        proposal = self.sessions.proposeTakePairs([self.videos["ML"]], [self.videos["MR"]])
        self.assertIn("Vidéos de la mire", proposal[0]["warning"])
        self.assertTrue(proposal[0]["fromMire"])
        self.assertFalse(proposal[0].get("blocked", False))
        done = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        self.assertEqual(self.sessions.addTakes(proposal), 1)
        self._pump()
        self.assertEqual(done[-1][0], 1)
        session = self._session(sid)
        self.assertEqual(session["pair_count"], 1)
        self.assertEqual(session["pairs"][0]["frame_offset"], sc.timeline_offset_from_sync(2, 3))

    def test_une_seule_video_de_la_mire_reste_refusee(self):
        sid = self._session_with_mire()
        done = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        self.assertEqual(self.sessions.addTakes([{"left": self.videos["ML"], "right": self.videos["R1"]}]), 0)
        self.assertIn("est une vidéo de la mire", done[-1][1])
        self.assertEqual(self._session(sid)["pair_count"], 0)

    def test_mire_d_une_session_qui_a_deja_des_prises(self):
        sid = self._session_with_mire()
        self._attach(sid, "L1", "R1", frame_offset=0)
        self._select(sid)
        pair_id = self._session(sid)["pairs"][0]["pair_id"]
        self.assertTrue(self.sessions.activateTake(pair_id))
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()
        self.measure.refresh(self.videos["ML"], self.videos["MR"])
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 1)
        self.assertEqual(self._name(self.measure.leftVideo), "L1.mp4")


class MeasureVideoCommandsTest(LotFCBase):
    def test_choisir_une_video_ouvre_l_ajout_de_la_session(self):
        sid, _pair = self._session_with_take()
        requested = []
        self.sessions.addTakesRequested.connect(lambda: requested.append(True))
        with patch("src.controllers.measure_controller.QFileDialog.getOpenFileName") as picker:
            self.measure.pickLeftVideo()
            self._pump()
            self.measure.pickRightVideo()
            self._pump()
        picker.assert_not_called()
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
        self.assertEqual(len(requested), 2)
        self.assertEqual(self._session(sid)["pair_count"], 1)
        self.assertIn(session_module.ADD_FROM_SESSION_TEXT, self._notices())

    def test_recharger_relit_la_prise_active_sans_rien_rattacher(self):
        sid, pair_id = self._session_with_take()
        before = self._session(sid)
        self.measure.reloadActivePair()
        self._pump()
        self.measure.loadVideosFromSync()
        self._pump()
        self.assertEqual(self._name(self.measure.leftVideo), "L1.mp4")
        self.assertEqual(self._name(self.measure.rightVideo), "R1.mp4")
        after = self._session(sid)
        self.assertEqual(after["pair_count"], 1)
        self.assertEqual(after["pairs"][0]["left_media_id"], before["pairs"][0]["left_media_id"])
        self.assertEqual(after["pairs"][0]["frame_offset"], 0)
        self.assertEqual(sc.read_active()["pair_id"], pair_id)
        self.assertEqual(self.asked, [])
        self.assertIn("Prise 1 rechargée", self._notices())

    def test_paire_libre_mene_a_la_fenetre_d_ajout_sans_rien_creer(self):
        # Un seul endroit crée une prise : la fenêtre d'ajout. Une paire libre
        # chargée dans Mesure l'ouvre avec ses deux vidéos.
        sid, pair_id = self._session_with_take()
        self.measure.refresh(self.videos["L2"], self.videos["R2"])
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 1, "rien n'est créé")
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.pickers), 1)
        mode, left, right = self.pickers[-1]
        self.assertEqual((mode, self._name(left), self._name(right)), ("takes", "L2.mp4", "R2.mp4"))
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
        self.assertIn(session_module.FREE_PAIR_TEXT, self._notices())
        # Mesure montre la prise d'avant, pas la paire libre.
        self.assertEqual(self._name(self.measure.leftVideo), "L1.mp4")
        self.assertEqual(self._name(self.measure.rightVideo), "R1.mp4")
        self.assertEqual(sc.read_active()["pair_id"], pair_id)

        # Fermer la fenêtre : toujours rien. La valider : la Prise 2 existe.
        self.assertEqual(self._session(sid)["pair_count"], 1)
        proposal = self.sessions.proposeTakePairs([left], [right])
        self.assertEqual(proposal[0]["position"], 1)
        self.assertFalse(proposal[0]["blocked"])
        self.assertEqual(self.sessions.addTakes(proposal), 1)
        self._pump()
        stored = self._session(sid)
        self.assertEqual(stored["pair_count"], 2)
        self.assertEqual(self._name(stored["pairs"][1]["left_path"]), "L2.mp4")
        said = self._notices()[-1]
        self.assertIn("1 prise ajoutée à la session", said)
        # La session n'a pas encore de mire : c'est elle, l'étape suivante
        # (lot G : sans format dans le libellé).
        self.assertIn(f"Étape suivante : {session_module.IMPORT_MIRE_LABEL.lower()}", said)

    def test_paire_melangee_refusee_et_mesure_revient_a_la_prise(self):
        # Avant : la vidéo libre remplaçait celle de la prise sans rien
        # demander ; si la prise était mesurée, Mesure restait sur le mélange.
        sid, pair_id = self._session_with_take()
        before = self._session(sid)["pairs"][0]
        self.measure.refresh(self.videos["L1"], self.videos["R2"])
        self._pump()
        after = self._session(sid)
        self.assertEqual(after["pair_count"], 1)
        self.assertEqual(after["pairs"][0]["right_media_id"], before["right_media_id"])
        self.assertEqual(after["pairs"][0]["frame_offset"], 0)
        self.assertEqual(self._name(self.measure.rightVideo), "R1.mp4")
        self.assertEqual(self.asked, [])
        self.assertIn(session_module.MIXED_PAIR_TEXT, self._notices(NOTICE_WARNING))
        self.assertEqual(sc.read_active()["pair_id"], pair_id)


class SeeBeforeAddingTest(LotFCBase):
    """Fenêtre d'ajout : on voit chaque vidéo avant de valider (27/11/2026)."""

    VIDEOS = LotFCBase.VIDEOS + (("L3", 30), ("R3", 30))

    def test_chaque_ligne_dit_duree_resolution_et_frequence(self):
        self._select(self._create())
        rows = self.sessions.proposeTakePairs([self.videos["L1"]], [self.videos["R1"]])
        self.assertEqual(rows[0]["leftMeta"], "1 s · 64\u00a0×\u00a048 · 30 img/s")
        self.assertEqual(rows[0]["rightMeta"], "1 s · 64\u00a0×\u00a048 · 30 img/s")
        self.assertFalse(rows[0]["blocked"])
        self.assertEqual(rows[0]["warning"], "")
        self.assertEqual(session_module.format_fps(59.94), "59,94 img/s")

    def test_apercus_decodes_hors_du_fil_de_l_interface(self):
        self._select(self._create())
        ui_thread = threading.get_ident()
        decoded_on: list[int] = []
        real = session_module.take_thumbnails.generate_thumbnail

        def spy(*args, **kwargs):
            decoded_on.append(threading.get_ident())
            return real(*args, **kwargs)

        ready: list[tuple] = []
        self.sessions.previewReady.connect(lambda path, url, ok: ready.append((path, url, ok)))
        thread = patch("src.controllers.session_controller.threading.Thread", REAL_THREAD)
        with thread, patch.object(session_module.take_thumbnails, "generate_thumbnail", spy):
            started = time.perf_counter()
            rows = self.sessions.proposeTakePairs(
                [self.videos["L1"], self.videos["L2"]], [self.videos["R1"], self.videos["R2"]],
            )
            listed = time.perf_counter() - started
            # La fenêtre a ses lignes tout de suite, sans image encore : les
            # vidéos sont d'abord sondées hors du fil de l'interface, puis la
            # fenêtre refait sa proposition (`probesReady`) et les aperçus
            # partent à leur tour.
            self.assertEqual([r["leftPreview"] for r in rows], ["", ""])
            self.assertTrue(self.sessions.waitProbes(20))
            rows = self.sessions.proposeTakePairs(
                [self.videos["L1"], self.videos["L2"]], [self.videos["R1"], self.videos["R2"]],
            )
            self.assertEqual([r["leftPreview"] for r in rows], ["", ""])
            self.assertTrue(self.sessions.waitPreviews(20))
        end = time.time() + 5
        while len(ready) < 4 and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(len(decoded_on), 4)
        self.assertNotIn(ui_thread, decoded_on, "aucun décodage sur le fil de l'interface")
        self.assertEqual(sorted(self._name(p) for p, _u, _ok in ready),
                         ["L1.mp4", "L2.mp4", "R1.mp4", "R2.mp4"])
        self.assertTrue(all(ok and url.startswith("file:") for _p, url, ok in ready))
        self.assertLess(listed, 2.0)
        # Les images sont là : la proposition suivante les porte déjà.
        again = self.sessions.proposeTakePairs([self.videos["L1"]], [self.videos["R1"]])
        self.assertTrue(again[0]["leftPreview"].startswith("file:"))
        image = session_module.preview_path(self.videos["L1"])
        self.assertTrue(image.is_file())
        self.assertEqual(image.parent, self.root / "apercus")
        import cv2

        self.assertEqual(cv2.imread(str(image)).shape[:2], (270, 480))

    def test_fichier_de_zero_octet_refuse_avec_message(self):
        # Cas réel du 27/11/2026 : le Drive a livré une vidéo de 0 octet.
        sid = self._create()
        self._select(sid)
        empty = self.disk / "Mada" / "J1" / "GX010050.MP4"
        empty.write_bytes(b"")
        rows = self.sessions.proposeTakePairs(
            [str(empty), self.videos["L1"]], [self.videos["R2"], self.videos["R1"]],
        )
        bad = next(r for r in rows if r["leftName"] == "GX010050.MP4")
        good = next(r for r in rows if r["leftName"] == "L1.mp4")
        self.assertTrue(bad["blocked"])
        self.assertEqual(bad["blockReason"], "Vidéo illisible : GX010050.MP4")
        self.assertEqual(bad["position"], -1, "la ligne illisible ne prend pas de numéro")
        self.assertEqual(bad["leftMeta"], "")
        self.assertFalse(good["blocked"])
        self.assertEqual(good["position"], 0)
        # Même soumise telle quelle, elle est refusée, avec le message.
        done = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        self.assertEqual(self.sessions.addTakes([bad]), 0)
        self.assertEqual(done[-1][0], 0)
        self.assertIn("Vidéo illisible : « GX010050.MP4 »", done[-1][1])
        self.assertEqual(self._session(sid)["pair_count"], 0)
        # Les lignes saines s'ajoutent.
        self.assertEqual(self.sessions.addTakes([good]), 1)
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 1)

    def test_fichier_sans_index_et_codec_non_lu(self):
        self._select(self._create())
        broken = self.disk / "Mada" / "J1" / "coupee.mp4"
        broken.write_bytes(Path(self.videos["L1"]).read_bytes()[:400])
        rows = self.sessions.proposeTakePairs([str(broken)], [self.videos["R1"]])
        self.assertTrue(rows[0]["blocked"])
        self.assertIn("Vidéo illisible : coupee.mp4", rows[0]["warning"])
        # En-tête lisible mais image indécodable : dit dès que le décodage échoue.
        ready = []
        self.sessions.previewReady.connect(lambda path, url, ok: ready.append((self._name(path), ok)))
        with patch.object(session_module.take_thumbnails, "generate_thumbnail", return_value=False):
            first = self.sessions.proposeTakePairs([self.videos["L3"]], [self.videos["R3"]])
            self.sessions.waitPreviews(10)
        self._pump()
        self.assertIn(("L3.mp4", False), ready)
        self.assertFalse(first[0]["blocked"], "l'en-tête seul ne le disait pas")
        second = self.sessions.proposeTakePairs([self.videos["L3"]], [self.videos["R3"]])
        self.assertTrue(second[0]["blocked"])
        self.assertIn("Vidéo illisible", second[0]["blockReason"])

    def test_resolution_differente_dite_en_simple_note(self):
        # Lot G (12/12/2026) : gauche et droite de tailles différentes, ou une
        # autre résolution que la calibration, ne sont plus « à vérifier ».
        sid = self._create()
        self._select(sid)
        big = self.disk / "Mada" / "J1" / "R_grand.mp4"
        _write_video(big, 40, 90, size=(96, 64))
        rows = self.sessions.proposeTakePairs([self.videos["L1"]], [str(big)])
        self.assertFalse(rows[0]["toCheck"])
        self.assertFalse(rows[0]["blocked"])
        note = "Résolutions différentes : 64\u00a0×\u00a048 à gauche, 96\u00a0×\u00a064 à droite"
        self.assertEqual((rows[0]["warning"], rows[0]["notes"], rows[0]["cautions"]), (note, [note], []))
        self.assertIn("96\u00a0×\u00a064", rows[0]["rightMeta"])
        # Résolution différente de celle de la calibration de la session : rien.
        calib = sc.calibration_source_dir(sid)
        _write_calibration(calib, 0.4)
        (calib / "verify").mkdir()
        np.save(calib / "verify" / "image_sizes.npy", np.asarray([[96, 64], [96, 64]]))
        rows = self.sessions.proposeTakePairs([self.videos["L1"]], [self.videos["R1"]])
        self.assertEqual((rows[0]["toCheck"], rows[0]["warning"], rows[0]["cautions"], rows[0]["notes"]),
                         (False, "", [], []))

    def test_apres_l_ajout_vignettes_et_etape_suivante(self):
        sid = self._create()
        self._select(sid)
        _write_calibration(sc.calibration_source_dir(sid), 0.4)
        self.sessions.overviewChanged.emit()
        rows = self.sessions.proposeTakePairs(
            [self.videos["L1"], self.videos["L2"]], [self.videos["R1"], self.videos["R2"]],
        )
        with patch("src.backend.take_thumbnails.threading.Thread", REAL_THREAD):
            # Fils réels : l'ajout puis les vignettes se font hors de l'interface.
            self.assertEqual(self.sessions.addTakes(rows), 2)
            end = time.time() + 20
            while self.sessions.busy and time.time() < end:
                self.app.processEvents()
                time.sleep(0.02)
            self._pump()
            self.assertTrue(self.sessions.waitThumbnails(20))
        end = time.time() + 3
        while time.time() < end and not all(t["thumbnailUrl"] for t in self.sessions.selectedTakes):
            self.app.processEvents()
            time.sleep(0.02)
        takes = self.sessions.selectedTakes
        self.assertEqual([t["label"] for t in takes], ["Prise 1", "Prise 2"])
        self.assertTrue(all(t["thumbnailUrl"].startswith("file:") for t in takes), takes)
        self.assertEqual(self.sessions.nextStep["label"], "Synchroniser la prise 1")
        self.assertIn("Étape suivante : synchroniser la prise 1", self._notices()[-1])


class MireModeTest(LotFCBase):
    """La mire se choisit dans la fenêtre d'ajout, en mode « mire »."""

    def test_etape_suivante_ouvre_la_fenetre_en_mode_mire(self):
        sid = self._create()
        self._select(sid)
        self.assertEqual(self.sessions.nextStep["kind"], "load_calibration_videos")
        self.sessions.runNextStep()
        self._pump()
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
        self.assertEqual(self.pickers, [("mire", "", "")])
        self.sessions.requestVideoPicker()   # contexte calibration : la mire
        self._pump()
        self.assertEqual(self.pickers[-1], ("mire", "", ""))

    def test_charger_la_mire(self):
        sid = self._create()
        self._select(sid)
        row = self.sessions.proposeMirePair(self.videos["ML"], self.videos["MR"])
        self.assertTrue(row["complete"])
        self.assertFalse(row["blocked"])
        self.assertEqual(row["leftMeta"], "1 s · 64\u00a0×\u00a048 · 30 img/s")
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 0, "la mire n'est pas une prise")
        self.assertEqual(sc.read_active()["kind"], sc.KIND_CALIBRATION)
        self.assertEqual(
            tuple(self._name(p) for p in sc.read_videos(sc.workbench_dir())), ("ML.mp4", "MR.mp4"),
        )
        self.assertEqual(self.sessions.selectedCalibration["leftName"], "ML.mp4")
        self.assertEqual(self.sessions.nextStep["label"], "Synchroniser la mire")
        self.assertIn("Vidéos de la mire chargées : ML.mp4 et MR.mp4", self._notices()[-1])

    def test_mire_refusee_video_d_une_prise_vide_ou_seule(self):
        sid = self._create()
        self._attach(sid, "L1", "R1")
        self._select(sid)
        row = self.sessions.proposeMirePair(self.videos["L1"], self.videos["MR"])
        self.assertTrue(row["blocked"])
        self.assertIn("déjà une vidéo d'une prise", row["blockReason"])
        self.assertFalse(self.sessions.setMireVideos(self.videos["L1"], self.videos["MR"]))
        empty = self.disk / "vide.mp4"
        empty.write_bytes(b"")
        row = self.sessions.proposeMirePair(str(empty), self.videos["MR"])
        self.assertEqual(row["blockReason"], "Vidéo illisible : vide.mp4")
        self.assertFalse(self.sessions.setMireVideos(str(empty), self.videos["MR"]))
        self.assertFalse(self.sessions.proposeMirePair(self.videos["ML"], "")["complete"])
        self.assertFalse(self.sessions.setMireVideos(self.videos["ML"], ""))
        self.assertEqual(sc.read_videos(sc.workbench_dir()), ("", ""))


class VideoEntryPointsInventoryTest(unittest.TestCase):
    """Inventaire : où l'utilisateur peut-il choisir une vidéo ?

    Une prise ne se crée que par `addTakes` (fenêtre d'ajout) ; la seule
    autre écriture est le brouillon d'une mesure hors session. Tout nouveau
    sélecteur de fichier doit être ajouté ici, donc être pesé.
    """

    # fichier : nombre d'appels à un sélecteur de vidéo (pick*, getOpenFileName, FileDialog).
    EXPECTED = {
        # qml/Main.qml : plus aucun sélecteur depuis 9a33e0a (registre T24) ;
        # le menu Fichier de Mesure ouvre la fenêtre d'ajout (requestAddTakes).
        "qml/components/AddTakesDialog.qml": 2,   # LA fenêtre : caméra gauche, caméra droite
        "qml/components/BehaviorLookPopup.qml": 1,   # image d'un comportement, pas une vidéo
        # qml/components/ContextSidePanel.qml : plus aucun sélecteur depuis la
        # fenêtre Importer (30/11) ; le volet dit l'origine et renvoie à Importer.
        "qml/components/DetectorManagerDialog.qml": 1,   # modèle de détection, pas une vidéo
        "qml/pages/CalibrationPage.qml": 2,
        "qml/pages/SyncPage.qml": 2,
        "src/controllers/calibration_controller.py": 2,  # mire (un sélecteur pour les deux côtés, lot T) et archive de calibration
        "src/controllers/measure_controller.py": 1,      # `_pick_video`, gauche et droite (lot T, E1)
        "src/controllers/pro_tools_controller.py": 3,    # CVAT, vidéo à relier, archive
        "src/controllers/session_controller.py": 1,      # « Relier… » d'une prise
        "src/controllers/sync_controller.py": 2,
    }

    def _sources(self):
        for folder, pattern in (("qml", "*.qml"), ("src/controllers", "*.py")):
            for path in sorted((APP_ROOT / folder).rglob(pattern)):
                if "AquaMeasure" in path.relative_to(APP_ROOT).parts:
                    continue  # copie générée de qml/
                yield path

    def test_aucun_selecteur_de_video_hors_inventaire(self):
        import re

        calls = re.compile(
            r"\.pickLeftVideo\(\)|\.pickRightVideo\(\)|QFileDialog\.getOpenFileNames?\(|^\s*FileDialog \{",
            re.MULTILINE,
        )
        found = {}
        for path in self._sources():
            count = len(calls.findall(path.read_text(encoding="utf-8")))
            if count:
                found[path.relative_to(APP_ROOT).as_posix()] = count
        self.assertEqual(found, self.EXPECTED)
        # Lot S : la ligne « Importer des prises… » du menu Fichier doublait
        # le bouton « Importer » de la barre de session, seul chemin désormais.
        main_qml = (APP_ROOT / "qml" / "Main.qml").read_text(encoding="utf-8")
        self.assertNotIn("Sessions.requestAddTakes()", main_qml)
        bar = (APP_ROOT / "qml" / "components" / "SessionBar.qml").read_text(encoding="utf-8")
        self.assertIn('onClicked: root.openImport(root.importIsNext', bar)
        self.assertIn("addTakesLoader.item.openImport(root.sessionName", bar)

    def test_une_prise_ne_se_cree_que_par_la_fenetre_d_ajout(self):
        import re

        source = (APP_ROOT / "src" / "controllers" / "session_controller.py").read_text(encoding="utf-8")
        # `fa.add_takes` : un seul appel, celui de `addTakes`.
        self.assertEqual(len(re.findall(r"fa\.add_takes\(", source)), 1)
        body = source[source.index("    def addTakes(self, pairs)"):source.index("    def _refuse_takes(")]
        self.assertIn("fa.add_takes(session_id, clean, progress=report)", body)
        # Aucun rattachement direct d'une paire.
        self.assertNotIn("fa.attach_media_pair(", source)
        # `join_loaded_pair` : depuis Mesure il ne rattache rien ; le seul
        # rattachement est le brouillon d'une mesure hors session.
        joins = re.findall(r"fa\.join_loaded_pair\(", source)
        self.assertEqual(len(joins), 2)
        self.assertIn("attach=not from_measure,", source)
        draft = source[source.index("draft = fa.ensure_draft_session()"):]
        self.assertIn("allow_replace=False,", draft[:400])
        for name in ("measure_controller.py", "pro_tools_controller.py", "data_controller.py",
                     "sync_controller.py", "calibration_controller.py", "app_controller.py"):
            other = (APP_ROOT / "src" / "controllers" / name).read_text(encoding="utf-8")
            for call in ("add_takes(", "attach_media_pair(", "join_loaded_pair("):
                self.assertNotIn(call, other, f"{name} : {call}")


class NoSessionNoImportTest(LotFCBase):
    """Tour des pages du 27/11/2026 : sans session, des vidéos importées
    s'affichaient puis disparaissaient à la création de la session."""

    def setUp(self):
        super().setUp()
        self.new_session: list[int] = []
        self.sessions.newSessionRequested.connect(lambda: self.new_session.append(1))

    def test_mesure_sans_session_mene_a_nouvelle_session(self):
        import fish_annotate as fa

        sc.write_videos(self.videos["L1"], self.videos["R1"])
        self.ctrl.currentPage = PAGE_MEASURE
        self.measure.resetForNewSession()
        with patch("src.controllers.measure_controller.QFileDialog.getOpenFileName") as picker:
            self.measure.pickLeftVideo()
            self.measure.pickRightVideo()
            self.measure.loadVideosFromSync()
            self._pump()
        picker.assert_not_called()
        self.assertEqual(self.measure.leftVideo, "", "aucune vidéo chargée sans session")
        self.assertEqual(len(self.new_session), 3)
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
        self.assertIn(session_module.NO_SESSION_TEXT, self._notices())
        self.assertEqual(fa.list_sessions_v2(), [])

    def test_synchronisation_sans_session_ne_charge_rien(self):
        sync = self.ctrl.sync()
        sync.setUserVideo(True, self.videos["L1"])
        sync.setUserVideo(False, self.videos["R1"])
        self._pump()
        self.assertEqual((sync.leftVideo, sync.rightVideo), ("", ""))
        self.assertEqual(sc.read_videos(sc.workbench_dir()), ("", ""))
        self.assertEqual(len(self.new_session), 2)
        self.assertFalse(self.sessions.busy, "créer la session juste après n'est pas refusé")
        self.sessions.requestMireVideos()
        self.sessions.requestVideoPicker()
        self._pump()
        self.assertEqual(self.pickers, [], "aucune fenêtre d'ajout sans session")
        self.assertEqual(len(self.new_session), 4)

    def test_dans_une_prise_choisir_une_video_ne_remplace_rien(self):
        # Vu à l'écran : Mesure › Fichier › « Choisir la vidéo gauche… » avait
        # remplacé la vidéo gauche de la Prise 1 par une vidéo de mire.
        sid, pair_id = self._session_with_take()
        before = self._session(sid)["pairs"][0]
        with patch(
            "src.controllers.measure_controller.QFileDialog.getOpenFileName",
            return_value=(self.videos["ML"], ""),
        ) as picker:
            self.measure.pickLeftVideo()
            self._pump()
        picker.assert_not_called()
        after = self._session(sid)["pairs"][0]
        self.assertEqual(after["left_media_id"], before["left_media_id"])
        self.assertEqual(self._name(after["left_path"]), "L1.mp4")
        self.assertFalse(any("remplacée" in text for text in self._notices()))
        # « Charger les vidéos de la Synchronisation » : la prise est relue, et c'est dit.
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()
        self.measure.loadVideosFromSync()
        self._pump()
        self.assertIn("Prise 1 rechargée", self._notices())
        self.assertEqual(sc.read_active()["pair_id"], pair_id)


class WordingTest(unittest.TestCase):
    """« Début/Fin » et « erreur de calibration (px) », pas « In/Out » ni « RMSE »."""

    def test_erreur_de_calibration(self):
        self.assertEqual(session_module.format_rmse(0.42), "erreur de calibration 0,42 px")
        self.assertEqual(session_module.format_rmse(-1), "")

    def test_ecrans_sans_rmse_ni_in_out(self):
        import re

        shown = re.compile(r'qsTr\("([^"]*)"')
        for name in ("pages/SessionsPage.qml", "components/AddTakesDialog.qml",
                     "components/ContextSidePanel.qml"):
            source = (APP_ROOT / "qml" / name).read_text(encoding="utf-8")
            for text in shown.findall(source):
                self.assertNotRegex(text, r"RMSE|In ?/ ?Out", f"{name} : {text}")
                self.assertNotIn(chr(0x2014), text, name)


class DraftSessionTest(LotFCBase):
    def _added_signal(self):
        data = self.ctrl.data()
        for name in session_module.OBSERVATION_SIGNALS:
            signal = getattr(data, name, None)
            if signal is not None:
                return signal
        self.fail("DataController n'expose plus de signal d'ajout d'observation")

    def _record_fish(self, left: str) -> None:
        """Un poisson est enregistré sur la vidéo gauche, comme le fait Mesure."""
        import fish_annotate as fa

        out = fa.add_observation(
            self.videos[left], 1, {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
            source="manual", frame_ref="absolute",
        )
        self._added_signal().emit({"out": dict(out or {}), "manual": True})
        self._pump()

    def test_mesurer_sans_session_cree_le_brouillon_une_seule_fois(self):
        import fish_annotate as fa

        # État d'une application sans session : la paire synchronisée et la
        # calibration sur l'établi, chargées par le repli historique.
        sc.write_videos(self.videos["L1"], self.videos["R1"])
        np.save(self.cam / "sync_frames.npy", np.asarray([4, 9], dtype=np.int64))
        _write_calibration(self.cam, 0.61)
        self.ctrl.currentPage = PAGE_MEASURE
        self.measure.refresh(self.videos["L1"], self.videos["R1"])
        self._pump()
        self.assertEqual(self.sessions.selectedId, "")
        self.assertEqual(fa.list_sessions_v2(), [], "charger une paire ne crée rien")

        self._record_fish("L1")

        rows = fa.list_sessions_v2()
        self.assertEqual(len(rows), 1)
        draft = self._session(rows[0]["session_id"])
        self.assertEqual(draft["name"], f"Brouillon du {datetime.now():%d/%m/%Y}")
        self.assertEqual(draft["status"], "active")
        self.assertEqual(draft["pair_count"], 1)
        self.assertEqual(self._name(draft["pairs"][0]["left_path"]), "L1.mp4")
        self.assertEqual(rows[0]["observation_count"], 1, "le poisson est dans le brouillon")
        # La session s'ouvre sur cette prise, avec sa synchro et sa calibration.
        self.assertEqual(self.sessions.selectedId, draft["session_id"])
        active = sc.read_active()
        self.assertEqual(active["kind"], sc.KIND_TAKE)
        self.assertEqual(active["pair_id"], draft["pairs"][0]["pair_id"])
        self.assertEqual(sc.read_sync_frames(sc.workbench_dir()), (4, 9))
        self.assertTrue(sc.has_complete_calibration(sc.calibration_dir(draft["session_id"])))
        self.assertEqual(self._name(self.measure.leftVideo), "L1.mp4")
        said = [text for text in self._notices() if "Brouillon du" in text]
        self.assertTrue(said and "Prise 1" in said[-1], self._notices())

        # Un second poisson ne crée pas un second brouillon.
        self._record_fish("L1")
        self.assertEqual(len(fa.list_sessions_v2()), 1)
        self.assertEqual(self._session(draft["session_id"])["pair_count"], 1)

    def test_deuxieme_paire_du_jour_rejoint_le_meme_brouillon(self):
        import fish_annotate as fa

        self.ctrl.currentPage = PAGE_MEASURE
        self.measure.refresh(self.videos["L1"], self.videos["R1"])
        self._pump()
        self._record_fish("L1")
        draft_id = self.sessions.selectedId
        self.assertTrue(draft_id)
        # L'utilisateur referme la session, puis mesure une autre paire.
        self.sessions._release_workbench(draft_id)
        self.sessions._clear_selection()
        self._pump()
        self.measure.refresh(self.videos["L2"], self.videos["R2"])
        self._pump()
        self.assertEqual(self.sessions.selectedId, "")
        self._record_fish("L2")
        self.assertEqual(len(fa.list_sessions_v2()), 1)
        self.assertEqual(self._session(draft_id)["pair_count"], 2)
        self.assertEqual(self.sessions.selectedId, draft_id)

    def test_paire_deja_rangee_ouvre_sa_session_sans_brouillon(self):
        import fish_annotate as fa

        sid = self._create("Récif B")
        self._attach(sid, "L1", "R1")
        self.sessions.refresh()
        self.measure._left, self.measure._right = self.videos["L1"], self.videos["R1"]
        self._record_fish("L1")
        self.assertEqual(len(fa.list_sessions_v2()), 1)
        self.assertEqual(self.sessions.selectedId, sid)

    def test_avec_une_session_ouverte_aucun_brouillon(self):
        import fish_annotate as fa

        self._session_with_take()
        self._record_fish("L1")
        self.assertEqual(len(fa.list_sessions_v2()), 1)


class RelinkTest(LotFCBase):
    def _moved_session(self) -> tuple[str, Path]:
        """Deux prises et une mire, puis le « disque » change de lettre."""
        sid = self._session_with_mire()
        self._attach(sid, "L1", "R1", frame_offset=0)
        self._attach(sid, "L2", "R2", frame_offset=0)
        self._select(sid)
        take_ids = [p["pair_id"] for p in self._session(sid)["pairs"]]
        # Chaque prise a son établi rangé (videos.txt) : ouvrir, puis revenir.
        for pair_id in take_ids:
            self._open_take(pair_id)
        end = time.time() + 10
        while not self.sessions.activateCalibration():
            self.assertLess(time.time(), end, self.sessions.statusText)
            self._pump()
            time.sleep(0.05)
        self.assertEqual(self.sessions.missingCount, 0)
        self.assertEqual(Path(self.sessions.mediaFolder), self.disk / "Mada" / "J1")
        moved = self.root / "disqueF"
        os.rename(self.disk, moved)
        self.sessions.refresh()
        self._pump()
        return sid, moved

    def test_un_dossier_repare_toutes_les_prises(self):
        sid, moved = self._moved_session()
        self.assertEqual(self.sessions.missingCount, 4)
        self.assertEqual(
            self.sessions.missingText,
            "4 vidéos introuvables : le disque a peut-être changé de lettre.",
        )
        self.assertEqual(self.sessions.selectedCalibration["missingCount"], 2)
        self.assertEqual(
            [take["missingSides"] for take in self.sessions.selectedTakes],
            [["left", "right"], ["left", "right"]],
        )
        step = self.sessions.nextStep
        self.assertEqual(step["kind"], session_module.STEP_RELINK)
        self.assertEqual(step["label"], "Indiquer le dossier des vidéos")

        busy = []
        self.sessions.relinkChanged.connect(lambda: busy.append(self.sessions.relinkBusy))
        self.assertTrue(self.sessions.relinkFolder(str(moved)))
        self._pump()

        self.assertIn(True, busy)
        self.assertFalse(self.sessions.relinkBusy)
        self.assertEqual(self.sessions.missingCount, 0)
        stored = self._session(sid)
        target = moved / "Mada" / "J1"
        for pair, (left, right) in zip(stored["pairs"], (("L1", "R1"), ("L2", "R2"))):
            self.assertEqual(Path(pair["left_path"]), target / f"{left}.mp4")
            self.assertEqual(Path(pair["right_path"]), target / f"{right}.mp4")
            self.assertTrue(pair["left_available"] and pair["right_available"])
            # L'établi rangé de la prise suit : sinon il serait refusé au rangement.
            take_dir = sc.take_dir(sid, pair["pair_id"])
            self.assertEqual(
                tuple(Path(p) for p in sc.read_videos(take_dir)),
                (target / f"{left}.mp4", target / f"{right}.mp4"),
            )
        self.assertEqual(Path(stored["media_folder"]), target)
        # La mire aussi, retrouvée par son nom.
        self.assertEqual(self.sessions.selectedCalibration["missingCount"], 0)
        self.assertEqual(
            tuple(Path(p) for p in sc.read_videos(sc.workbench_dir())),
            (target / "ML.mp4", target / "MR.mp4"),
        )
        self.assertTrue(any("6 vidéos reliées" in text for text in self._notices()), self._notices())
        self.assertEqual(self.asked, [], "empreintes identiques : rien à confirmer")
        self.assertNotEqual(self.sessions.nextStep["kind"], session_module.STEP_RELINK)

    def test_prise_reliee_se_rouvre_dans_mesure(self):
        sid, moved = self._moved_session()
        self.sessions.relinkFolder(str(moved))
        self._pump()
        pair_id = self._session(sid)["pairs"][0]["pair_id"]
        self.assertTrue(self.sessions.activateTake(pair_id))
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()
        self.assertEqual(Path(self.measure.leftVideo), moved / "Mada" / "J1" / "L1.mp4")
        self.assertGreater(self.measure.frameCount, 0)

    def test_fichier_d_empreinte_differente_jamais_relie_sans_confirmation(self):
        sid, moved = self._moved_session()
        # Sur le nouveau disque, L2.mp4 n'est plus le même enregistrement.
        impostor = moved / "Mada" / "J1" / "L2.mp4"
        old_sha = self._session(sid)["pairs"][1]["left"]["sha256"]
        _write_video(impostor, 55, 200)
        self.sessions.relinkFolder(str(moved))
        self._pump()

        stored = self._session(sid)
        self.assertFalse(stored["pairs"][1]["left_available"], "le faux L2 n'est pas relié")
        self.assertEqual(stored["pairs"][1]["left"]["sha256"], old_sha)
        self.assertEqual(self.sessions.missingCount, 1)
        self.assertEqual(len(self.asked), 1)
        spec = self.asked[-1]
        self.assertEqual(spec["title"], "Relier quand même cette vidéo ?")
        self.assertTrue(spec["destructive"])
        self.assertIn("Prise 2, vidéo gauche : L2.mp4", spec["facts"][0])

        # Refus : rien ne bouge.
        self._answer(False)
        self.assertEqual(self.sessions.missingCount, 1)
        # Seul un oui explicite relie ce fichier.
        self.sessions.relinkFolder(str(moved))
        self._pump()
        self._answer(True)
        stored = self._session(sid)
        self.assertEqual(Path(stored["pairs"][1]["left_path"]), impostor)
        self.assertNotEqual(stored["pairs"][1]["left"]["sha256"], old_sha)
        self.assertEqual(self.sessions.missingCount, 0)

    def test_sans_fenetre_pour_confirmer_le_fichier_different_reste_de_cote(self):
        sid, moved = self._moved_session()
        _write_video(moved / "Mada" / "J1" / "L2.mp4", 55, 200)
        self.ctrl.confirmationRequested.disconnect(self._on_ask)
        self.sessions.relinkFolder(str(moved))
        self._pump()
        self.assertFalse(self._session(sid)["pairs"][1]["left_available"])
        self.assertEqual(self.sessions.missingCount, 1)

    def test_relier_une_seule_prise_et_fichier_renomme(self):
        sid, moved = self._moved_session()
        pairs = self._session(sid)["pairs"]
        renamed = moved / "ailleurs" / "GOPR0042.mp4"
        renamed.parent.mkdir()
        os.rename(moved / "Mada" / "J1" / "L1.mp4", renamed)

        with patch(
            "PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=(str(renamed), ""),
        ):
            self.sessions.relinkTake(pairs[0]["pair_id"], "left")
        self._pump()
        stored = self._session(sid)
        self.assertEqual(Path(stored["pairs"][0]["left_path"]), renamed)
        self.assertEqual(stored["pairs"][0]["left"]["sha256"], pairs[0]["left"]["sha256"])
        self.assertEqual(self.sessions.missingCount, 3, "les autres vidéos ne sont pas touchées")
        self.assertEqual(self.asked, [])

        # Un mauvais fichier choisi à la main : refus, puis confirmation explicite.
        wrong = moved / "Mada" / "J1" / "R2.mp4"
        self.assertFalse(self.sessions.relinkTakeFile(pairs[0]["pair_id"], "right", ""))
        self.sessions.relinkTakeFile(pairs[0]["pair_id"], "right", str(wrong))
        self._pump()
        self.assertFalse(self._session(sid)["pairs"][0]["right_available"])
        self.assertEqual(len(self.asked), 1)
        self.assertIn("R1.mp4", self.asked[-1]["title"])
        self._answer(False)
        self.assertFalse(self._session(sid)["pairs"][0]["right_available"])

    def test_dossier_sans_les_videos_le_dit(self):
        _sid, _moved = self._moved_session()
        empty = self.root / "vide"
        empty.mkdir()
        self.sessions.relinkFolder(str(empty))
        self._pump()
        self.assertEqual(self.sessions.missingCount, 4)
        self.assertTrue(
            any("introuvables dans ce dossier" in text for text in self._notices(NOTICE_WARNING)),
            self._notices(),
        )


class PairingTest(LotFCBase):
    VIDEOS = (("ML", 20), ("MR", 20))

    def _series(self, starts: dict[str, float]) -> dict[str, str]:
        """Vidéos de 2 s dont la date de fichier dit quand elles ont été filmées."""
        base = time.time() - 86400
        out = {}
        for shade, (name, start) in enumerate(starts.items()):
            path = self.root / "serie" / f"{name}.mp4"
            _write_video(path, 60, 11 * shade)
            end = base + start + 2.0
            os.utime(path, (end, end))
            out[name] = str(path)
        return out

    def test_fichier_manquant_au_milieu_ne_decale_plus_les_paires(self):
        # G002 n'existe pas (caméra gauche arrêtée) ; durées toutes égales.
        # L'horloge de la caméra droite avance de 7 s sur la gauche.
        files = self._series({
            "G001": 0, "G003": 600, "D001": 7, "D002": 307, "D003": 607,
        })
        self._select(self._create())
        rows = self.sessions.proposeTakePairs(
            [files["G001"], files["G003"]], [files["D001"], files["D002"], files["D003"]],
        )
        self.assertEqual(
            [(r["leftName"], r["rightName"]) for r in rows],
            [("G001.mp4", "D001.mp4"), ("", "D002.mp4"), ("G003.mp4", "D003.mp4")],
        )
        self.assertEqual([r["position"] for r in rows], [0, -1, 1])
        self.assertEqual({r["pairing"] for r in rows}, {take_pairing.METHOD_TIME})
        self.assertIn("date des fichiers", rows[0]["pairingNote"])
        self.assertFalse(rows[0]["toCheck"] or rows[2]["toCheck"])
        self.assertIn("restera de côté", rows[1]["warning"])

    def test_sans_heure_fiable_le_rang_est_garde_et_dit(self):
        # Fichiers recopiés : toutes les dates sont celles de la copie.
        files = self._series({"G001": 0, "G003": 0, "D001": 0, "D002": 0, "D003": 0})
        self._select(self._create())
        rows = self.sessions.proposeTakePairs(
            [files["G001"], files["G003"]], [files["D001"], files["D002"], files["D003"]],
        )
        self.assertEqual({r["pairing"] for r in rows}, {take_pairing.METHOD_RANK})
        # La paire douteuse (G003 avec D002) n'est jamais proposée en silence.
        suspect = next(r for r in rows if r["leftName"] == "G003.mp4")
        self.assertTrue(suspect["toCheck"])
        self.assertEqual(suspect["warning"], session_module.PAIRING_UNEVEN_WARNING)
        self.assertIn("ordre des noms", rows[0]["pairingNote"])
        self.assertIn(session_module.PAIRING_UNEVEN_NOTE, rows[0]["pairingNote"])

    def test_series_completes_par_rang_sans_alerte(self):
        files = self._series({"G001": 0, "G002": 0, "D001": 0, "D002": 0})
        self._select(self._create())
        rows = self.sessions.proposeTakePairs(
            [files["G001"], files["G002"]], [files["D001"], files["D002"]],
        )
        self.assertEqual(
            [(r["leftName"], r["rightName"]) for r in rows],
            [("G001.mp4", "D001.mp4"), ("G002.mp4", "D002.mp4")],
        )
        self.assertFalse(any(r["toCheck"] for r in rows))

    def test_numeros_decales_entre_cameras(self):
        # Cas terrain 8 : LEFT_0010 va avec RIGHT_0008.
        files = self._series({
            "LEFT_0010": 0, "LEFT_0011": 300, "RIGHT_0008": 2, "RIGHT_0009": 303,
        })
        self._select(self._create())
        rows = self.sessions.proposeTakePairs(
            [files["LEFT_0010"], files["LEFT_0011"]], [files["RIGHT_0009"], files["RIGHT_0008"]],
        )
        self.assertEqual(
            [(r["leftName"], r["rightName"]) for r in rows],
            [("LEFT_0010.mp4", "RIGHT_0008.mp4"), ("LEFT_0011.mp4", "RIGHT_0009.mp4")],
        )


class TakePairingUnitTest(unittest.TestCase):
    def _clips(self, starts, duration=600.0, source=take_pairing.SOURCE_FILE):
        return [take_pairing.Clip(f"v{i}", duration, float(s), source) for i, s in enumerate(starts)]

    def test_trou_au_milieu(self):
        result = take_pairing.pair_clips(
            self._clips([0, 1400]), self._clips([3605, 4305, 5005]),
        )
        self.assertEqual(result.method, take_pairing.METHOD_TIME)
        self.assertEqual(result.pairs, [(0, 0), (None, 1), (1, 2)])

    def test_fichier_manquant_en_bout_de_serie_est_indecidable(self):
        # Horloges décalées d'une heure, vidéos enchaînées : rien ne dit si
        # la caméra gauche a manqué la première ou la dernière vidéo.
        result = take_pairing.pair_clips(
            self._clips([0, 600]), self._clips([3600, 4200, 4800]),
        )
        self.assertEqual(result.method, take_pairing.METHOD_RANK)
        self.assertEqual(result.reason, take_pairing.REASON_AMBIGUOUS)

    def test_horloges_presque_a_l_heure_departagent(self):
        result = take_pairing.pair_clips(
            self._clips([0, 600]), self._clips([5, 605, 1205]),
        )
        self.assertEqual(result.method, take_pairing.METHOD_TIME)
        self.assertEqual(result.pairs, [(0, 0), (1, 1), (None, 2)])

    def test_videos_qui_se_chevauchent_sur_une_camera(self):
        result = take_pairing.pair_clips(
            self._clips([0, 10]), self._clips([0, 10, 20]),
        )
        self.assertEqual(result.reason, take_pairing.REASON_OVERLAP)

    def test_heure_illisible(self):
        lefts = [take_pairing.Clip("a", 600.0, None, take_pairing.SOURCE_FILE),
                 take_pairing.Clip("b", 600.0, 700.0, take_pairing.SOURCE_FILE)]
        result = take_pairing.pair_clips(lefts, self._clips([0, 700]))
        self.assertEqual(result.reason, take_pairing.REASON_UNREADABLE)
        self.assertEqual(result.pairs, [(0, 0), (1, 1)])

    def test_heure_de_creation_lue_dans_le_conteneur(self):
        with tempfile.TemporaryDirectory(prefix="lot_fc_mvhd_") as folder:
            path = Path(folder) / "GX010042.MP4"
            stamp = 1795000000  # novembre 2026
            mvhd = struct.pack(">I4s", 108, b"mvhd") + bytes(4) + struct.pack(
                ">I", stamp + take_pairing._MP4_EPOCH_SHIFT
            ) + bytes(92)
            moov = struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd
            ftyp = struct.pack(">I4s", 16, b"ftyp") + b"mp42" + bytes(4)
            mdat = struct.pack(">I4s", 8 + 32, b"mdat") + bytes(32)
            path.write_bytes(ftyp + mdat + moov)
            self.assertEqual(take_pairing.container_start(str(path)), float(stamp))
            # Horloge jamais réglée (1904) : l'heure du conteneur ne vaut rien.
            unset = Path(folder) / "unset.mp4"
            unset.write_bytes(ftyp + struct.pack(">I4s", 8 + len(mvhd), b"moov")
                              + struct.pack(">I4s", 108, b"mvhd") + bytes(100))
            self.assertIsNone(take_pairing.container_start(str(unset)))
            self.assertIsNone(take_pairing.container_start(str(Path(folder) / "absent.mp4")))


if __name__ == "__main__":
    unittest.main()
