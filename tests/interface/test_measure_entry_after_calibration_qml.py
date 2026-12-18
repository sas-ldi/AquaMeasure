"""Onglet Mesure ou Données juste après la calibration : jamais la mire.

Recette du 27/10/2026 (vraie fenêtre, vraies vidéos) : session créée, mire
synchronisée et calibrée, pas encore de prise. Un clic sur l'onglet Mesure
affichait la mire et la rattachait comme « Prise 1 » : la page QML appelait
``Measure.refresh(Sync.leftVideo, Sync.rightVideo)`` avant que l'application
ne décide, hors de ``quietLoads``. Les pages passent désormais par
``App.loadMeasureFallback()`` et l'établi décide (F9).
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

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

import main as app_main  # noqa: E402
from src.annodb.connection import init_db  # noqa: E402
from src.controllers import session_context as sc  # noqa: E402
from src.controllers.app_controller import (  # noqa: E402
    PAGE_DATA,
    PAGE_MEASURE,
    PAGE_SYNC,
    PAGE_SESSIONS,
    AppController,
)
from src.imaging.frame_image_provider import FrameImageProvider  # noqa: E402
from interface.measure_wait import wait_measure_entry, wait_measure_open  # noqa: E402
from src.util import paths  # noqa: E402


class _ImmediateThread:
    """Le rattachement part d'ordinaire en tâche de fond : ici, tout de suite."""

    def __init__(self, *, target, daemon: bool):
        self._target = target

    def start(self):
        self._target()


def _write_video(path: Path, frames: int, shade: int) -> None:
    import cv2

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (64, 48))
    for i in range(frames):
        writer.write(np.full((48, 64, 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()


class MeasureEntryAfterCalibrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="measure_entry_calib_")
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.cam = root / "camera_parameters"
        self.cam.mkdir()
        from src.annodb.rectify import ENV_CAMERA_PARAMS

        for name, value in (
            (ENV_CAMERA_PARAMS, str(self.cam)),
            ("FISH_VISION_DB", str(root / "annotations.db")),
            ("AQUAMEASURE_STORAGE_CONFIG", str(root / "storage.json")),
            ("FISH_VISION_SETTINGS", str(root / "settings.json")),
        ):
            previous = os.environ.get(name)
            os.environ[name] = value
            if previous is None:
                self.addCleanup(os.environ.pop, name, None)
            else:
                self.addCleanup(os.environ.__setitem__, name, previous)
        from src.annodb import storage_config

        storage_config.invalidate_cache()
        self.addCleanup(storage_config.invalidate_cache)
        orig_dir = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: self.cam)
        self.addCleanup(setattr, paths, "camera_params_dir", orig_dir)
        init_db(root / "annotations.db", seed=True)
        self.mire = (root / "mire_g.mp4", root / "mire_d.mp4")
        for shade, path in enumerate(self.mire):
            _write_video(path, 20, 40 * shade)

        self.ctrl = AppController()
        self.images = FrameImageProvider()
        self.ctrl.measure().set_image_provider(self.images)
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.qml_root))
        ctx = self.engine.rootContext()
        for name, value in (
            ("App", self.ctrl), ("Device", self.ctrl.device()), ("Sync", self.ctrl.sync()),
            ("Calib", self.ctrl.calibration()), ("Measure", self.ctrl.measure()),
            ("Settings", self.ctrl.settings()), ("Fish", self.ctrl.fish()),
            ("Detectors", self.ctrl.detectors()), ("Data", self.ctrl.data()),
            ("DbExplorer", self.ctrl.dbExplorer()), ("Sessions", self.ctrl.sessions()),
            ("Annotator", self.ctrl.annotator()), ("ProTools", self.ctrl.proTools()),
            ("Tracks", self.ctrl.tracks()), ("Pecks", self.ctrl.pecks()),
            ("Storage", self.ctrl.storage()), ("AppLogoUrl", QUrl()),
            ("AppSansFont", "Segoe UI"), ("AppMonoFont", "Consolas"),
        ):
            ctx.setContextProperty(name, value)
        component = QQmlComponent(self.engine)
        component.setData(
            b"import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
            b"Window { width: 1366; height: 800; MeasurePage { anchors.fill: parent } }\n",
            QUrl("inline:mesure.qml"))
        for _ in range(200):
            if not component.isLoading():
                break
            QTest.qWait(20)
        self.window = component.create()
        self.assertIsNotNone(self.window, [e.toString() for e in component.errors()])
        self._component = component
        self.window.show()
        QTest.qWait(50)

    def tearDown(self):
        from src.backend import model_threads

        self.window.close()
        self.ctrl.measure().resetForNewSession()
        # Ouvrir une prise lance le préchauffage de Fishial (vrai modèle quand
        # les poids sont là) : attendu ici comme à la fermeture, pour qu'aucun
        # fil d'un test ne déborde sur le suivant.
        self.assertTrue(model_threads.stop_all(120.0))
        self.window.deleteLater()
        self.ctrl.deleteLater()
        self.app.processEvents()
        from src.annodb import connection
        from src.controllers import data_controller

        # Un fil du contrôleur (synchronisation du référentiel, bilan) peut
        # encore tenir la base : arrêté et attendu comme à la fermeture de
        # l'application (WinError 32 au nettoyage, déjà vu sur cf6143b).
        data_controller.stop_workers(10.0)
        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    def _session_with_calibrated_mire(self) -> str:
        s = self.ctrl.sessions()
        s.formSite = "Récif Nord"
        s.formDate = "2026-10-27"
        s.createSession()
        self.app.processEvents()
        sync = self.ctrl.sync()
        # Vidéos choisies dans Synchronisation en contexte calibration : la mire.
        sync.setUserVideo(True, str(self.mire[0]))
        sync.setUserVideo(False, str(self.mire[1]))
        self.app.processEvents()
        self.assertEqual(sc.read_active().get("kind"), sc.KIND_CALIBRATION)
        return s.selectedId

    def _pairs(self, sid: str) -> int:
        import fish_annotate as fa

        return int(fa.get_session(sid)["pair_count"])

    def test_onglet_mesure_ne_montre_ni_ne_rattache_la_mire(self):
        sid = self._session_with_calibrated_mire()
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            self.ctrl.currentPage = PAGE_MEASURE
            wait_measure_entry(self.ctrl)
            QTest.qWait(50)
        self.assertEqual(self.ctrl.measure().leftVideo, "")
        self.assertEqual(self._pairs(sid), 0)
        self.assertEqual(self.ctrl.sessions().activeContextKind(), sc.KIND_CALIBRATION)

    def test_onglet_donnees_ne_montre_ni_ne_rattache_la_mire(self):
        sid = self._session_with_calibrated_mire()
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            self.ctrl.currentPage = PAGE_DATA
            # Ce qu'appelle DataPage.qml à l'arrivée sur l'onglet.
            self.ctrl.loadMeasureFallback()
            QTest.qWait(50)
        self.assertEqual(self.ctrl.measure().leftVideo, "")
        self.assertEqual(self._pairs(sid), 0)

    def test_avec_une_prise_mesure_l_ouvre_et_prend_le_clavier(self):
        import fish_annotate as fa

        sid = self._session_with_calibrated_mire()
        take = (Path(self._tmp.name) / "g1.mp4", Path(self._tmp.name) / "d1.mp4")
        for shade, path in enumerate(take):
            _write_video(path, 30, 100 + 40 * shade)
        self.ctrl.currentPage = PAGE_SESSIONS
        fa.attach_media_pair(sid, str(take[0]), str(take[1]))
        self.ctrl.sessions().refresh()
        self.ctrl.currentPage = PAGE_MEASURE
        wait_measure_entry(self.ctrl)
        QTest.qWait(50)
        self.assertEqual(self.ctrl.sessions().activeContextKind(), sc.KIND_TAKE)
        self.assertEqual(Path(self.ctrl.measure().leftVideo).name, take[0].name)
        self.assertEqual(self._pairs(sid), 1)
        focus = self.window.activeFocusItem()
        self.assertIsNotNone(focus, "la page Mesure doit prendre le clavier")

    # ── Finitions de la recette du 27/10/2026 ─────────────────────────

    def _find(self, name, visible_only=True):
        stack, found = [self.window.contentItem()], []
        while stack:
            item = stack.pop()
            if item.objectName() == name and (item.isVisible() or not visible_only):
                found.append(item)
            stack.extend(item.childItems())
        return found[0] if found else None

    def _texts(self):
        stack, out = [self.window.contentItem()], []
        while stack:
            item = stack.pop()
            if item.isVisible() and item.property("text"):
                out.append(str(item.property("text")))
            stack.extend(item.childItems())
        return out

    def _calibration_on_workbench(self, size) -> None:
        """Calibration factice de la session, mire filmée à `size`."""
        mtx = np.array([[800.0, 0, 32], [0, 800.0, 24], [0, 0, 1]])
        for name, value in (("mtx1.npy", mtx), ("mtx2.npy", mtx), ("dist1.npy", np.zeros(5)),
                            ("dist2.npy", np.zeros(5)), ("R.npy", np.eye(3)),
                            ("T.npy", np.array([[-100.0], [0.0], [0.0]])),
                            ("stereo_rmse.npy", np.asarray([0.5]))):
            np.save(self.cam / name, value)
        (self.cam / "verify").mkdir(exist_ok=True)
        np.save(self.cam / "verify" / "image_sizes.npy", np.array([list(size), list(size)]))

    def _session_with_one_take(self, calib_size):
        import fish_annotate as fa

        sid = self._session_with_calibrated_mire()
        self._calibration_on_workbench(calib_size)
        self.ctrl.sessions()._on_calibration_saved()
        take = (Path(self._tmp.name) / "g1.mp4", Path(self._tmp.name) / "d1.mp4")
        for shade, path in enumerate(take):
            _write_video(path, 30, 100 + 40 * shade)
        self.ctrl.currentPage = PAGE_SESSIONS
        fa.attach_media_pair(sid, str(take[0]), str(take[1]))
        self.ctrl.sessions().refresh()
        return sid

    def test_session_sans_prise_etat_vide_concu_avec_ajout_des_videos(self):
        # Recette : « Pas de vidéo - panneau gauche : Caméra G/D ou Sync ».
        self._session_with_calibrated_mire()
        self.ctrl.currentPage = PAGE_MEASURE
        wait_measure_entry(self.ctrl)
        QTest.qWait(400)
        state = self._find("measureNoTakesState")
        self.assertIsNotNone(state, "état vide conçu attendu pour une session sans prise")
        self.assertEqual(self._find("measureNoTakesTitle").property("text"),
                         "Cette session n'a pas encore de vidéos du site")
        self.assertIsNone(self._find("measureNoVideoLabel"))
        self.assertFalse([t for t in self._texts() if "panneau gauche" in t or "Caméra G/D" in t])
        # 30/11 : un seul bouton « Importer » (barre de session) ; la page
        # y renvoie, et l'étape suivante de la session est cet import.
        self.assertIsNone(self._find("measureAddTakesButton"))
        self.assertIn("« Importer »", self._find("measureNoTakesHint").property("text"))
        # Le geste lui-même (la barre) est éprouvé par test_import_window_qml.

    def test_calibration_active_ouvre_la_prise_en_entrant_dans_mesure(self):
        # Prise présente, contexte « Calibration » : entrer dans Mesure ouvre
        # la prise à mesurer, jamais deux cadres noirs ni la mire.
        self._session_with_one_take((64, 48))
        sessions = self.ctrl.sessions()
        sessions.activateCalibration()
        self.app.processEvents()
        self.assertEqual(sessions.activeContext.get("kind"), "calibration")
        self.ctrl.currentPage = PAGE_MEASURE
        wait_measure_entry(self.ctrl)
        QTest.qWait(400)
        self.assertEqual(sessions.activeContext.get("kind"), "prise")
        self.assertGreater(self.ctrl.measure().frameCount, 0)
        self.assertIsNone(self._find("measureNoTakesState"))
        self.assertIsNone(self._find("measureOpenTakeButton"))

    def test_etape_suivante_de_la_synchro_d_une_prise_mene_a_la_mesure(self):
        # Capture du 28/10 : depuis la synchro de la prise 1, le bouton
        # proposait « Passer à la calibration » et basculait sur la mire.
        self._session_with_one_take((64, 48))
        sessions = self.ctrl.sessions()
        sessions.activateTake(sessions.selectedTakes[0]["pairId"])
        QTest.qWait(600)
        self.assertEqual(sessions.activeContext.get("kind"), "prise")
        self.ctrl.currentPage = PAGE_SYNC
        QTest.qWait(200)
        self.ctrl.goToNextFromSync()
        wait_measure_entry(self.ctrl)
        self.assertEqual(self.ctrl.currentPage, PAGE_MEASURE)
        self.assertEqual(sessions.activeContext.get("kind"), "prise")
        self.assertGreater(self.ctrl.measure().frameCount, 0)

    def test_session_du_jour_passe_en_cours_au_chargement_de_la_mire(self):
        import fish_annotate as fa
        from src.annodb.sessions import is_due_to_start

        # Créée « À venir » ; charger la mire, c'est commencer la session.
        sid = self._session_with_calibrated_mire()
        self.assertEqual(fa.get_session(sid)["status"], "active")
        self.assertEqual(self.ctrl.sessions().selectedStatus, "active")
        # Une sortie préparée pour plus tard reste « À venir ».
        s = self.ctrl.sessions()
        s.formSite = "Lagon Sud"
        s.formDate = "2099-01-15"
        s.createSession()
        self.app.processEvents()
        later = s.selectedId
        sync = self.ctrl.sync()
        sync.setUserVideo(True, str(self.mire[0]))
        sync.setUserVideo(False, str(self.mire[1]))
        self.app.processEvents()
        self.assertEqual(fa.get_session(later)["status"], "planned")
        self.assertTrue(is_due_to_start("planned", "2026-10-27", today="2026-10-27"))
        self.assertTrue(is_due_to_start("planned", "2026-10-20", today="2026-10-27"))
        self.assertFalse(is_due_to_start("planned", "2026-10-28", today="2026-10-27"))
        self.assertFalse(is_due_to_start("done", "2026-10-20", today="2026-10-27"))

    def test_un_seul_compteur_d_image_en_mesure(self):
        import re

        self._session_with_one_take((64, 48))
        self.ctrl.currentPage = PAGE_MEASURE
        wait_measure_entry(self.ctrl)
        QTest.qWait(300)
        self.assertGreater(self.ctrl.measure().frameCount, 0)
        self.assertIsNotNone(self._find("transportJumpField", visible_only=False))
        doubled = [t for t in self._texts() if re.fullmatch(r"Image \d+ / \d+", t)]
        self.assertEqual(doubled, [], "le numéro d'image n'est affiché que dans la barre de transport")

    def test_resolution_differente_de_la_calibration_un_detail(self):
        # Lot G (12/12/2026) : mire calibrée en 80 × 60, prise filmée en
        # 64 × 48. La prise est prête, s'ouvre sans question ; Mesure ne garde
        # qu'un « i » qui dit les deux tailles, sans bandeau ni remède.
        self._session_with_one_take((80, 60))
        self.assertEqual(len(self.ctrl.sessions().selectedTakes), 1)
        self.assertTrue(self.ctrl.sessions().waitProbes(10))
        QTest.qWait(50)
        takes = self.ctrl.sessions().selectedTakes
        self.assertEqual(takes[0]["statusLabel"], "À synchroniser", "son état ne dépend que de la règle")
        for size in ("64\u00a0×\u00a048", "80\u00a0×\u00a060"):
            self.assertIn(size, takes[0]["resolutionDetail"])
        self.assertNotIn("calibrationMismatch", takes[0])
        self.ctrl.sessions().activateTake(takes[0]["pairId"])
        self.ctrl.currentPage = PAGE_MEASURE
        wait_measure_entry(self.ctrl)
        QTest.qWait(300)
        self.assertEqual(self.ctrl.measure().resolutionDetail, takes[0]["resolutionDetail"])
        self.assertIsNone(self._find("measureResolutionBanner"))
        self.assertIsNone(self._find("measureCalibrationRemedyLink"))
        info = self._find("measureResolutionInfo")
        self.assertIsNotNone(info, "le détail derrière le « i »")
        self.assertEqual(info.property("text"), takes[0]["resolutionDetail"])
        # Une seule calibration : pas de sélecteur.
        self.assertIsNone(self._find("measureCalibrationCombo"))
        self.assertGreater(self.ctrl.measure().frameCount, 0)

    def test_resolution_identique_sans_detail(self):
        self._session_with_one_take((64, 48))
        self.assertEqual(self.ctrl.sessions().selectedTakes[0]["resolutionDetail"], "")
        self.ctrl.currentPage = PAGE_MEASURE
        wait_measure_entry(self.ctrl)
        QTest.qWait(300)
        self.assertEqual(self.ctrl.measure().resolutionDetail, "")
        self.assertIsNone(self._find("measureResolutionInfo"))
        self.assertIsNone(self._find("measureCalibrationRow"))

    # ── Lot T (E11) : l'onglet tout de suite, la prise en tâche de fond ──

    def _take_ready_to_open(self):
        self._session_with_one_take((64, 48))
        sessions = self.ctrl.sessions()
        pair_id = sessions.selectedTakes[0]["pairId"]
        sessions.activateTake(pair_id)
        QTest.qWait(600)
        self.assertEqual(sessions.activeContext.get("kind"), "prise")
        self.assertEqual(self.ctrl.measure().frameCount, 0, "rien n'est ouvert hors de Mesure")
        return pair_id

    def test_l_onglet_s_affiche_avec_la_ligne_d_attente_puis_la_prise(self):
        import threading

        self._take_ready_to_open()
        measure = self.ctrl.measure()
        release = threading.Event()
        real = measure._service.open_readers

        def held(left, right):
            release.wait(10.0)
            return real(left, right)

        measure._service.open_readers = held
        self.ctrl.currentPage = PAGE_MEASURE
        QTest.qWait(150)
        self.assertEqual(self.ctrl.currentPage, PAGE_MEASURE, "l'onglet n'attend pas les vidéos")
        self.assertTrue(measure.opening)
        self.assertIsNotNone(self._find("measureOpeningState"))
        self.assertIn("Ouverture de la prise 1", self._texts())
        self.assertIsNone(self._find("measureNoTakesState"), "pas « Choisissez la prise » pendant l'ouverture")
        release.set()
        self.assertTrue(wait_measure_open(measure))
        QTest.qWait(100)
        self.assertIsNone(self._find("measureOpeningState"))
        self.assertIsNone(self._find("measureNoTakesState"))

    def test_echec_d_ouverture_dit_dans_l_etat_vide_et_relance_par_la_pastille(self):
        pair_id = self._take_ready_to_open()
        measure = self.ctrl.measure()
        real = measure._service.open_readers
        measure._service.open_readers = lambda left, right: {
            "left": None, "right": None, "signature": None, "error": f"cannot open video: {left}"}
        self.ctrl.currentPage = PAGE_MEASURE
        self.assertFalse(wait_measure_open(measure))
        QTest.qWait(100)
        self.assertIsNotNone(self._find("measureNoTakesState"))
        self.assertEqual(self._find("measureNoTakesTitle").property("text"), "Vidéo illisible : « g1.mp4 »")
        self.assertIn("recopiez la vidéo", self._find("measureNoTakesHint").property("text"))
        self.assertFalse(any("cannot open" in text for text in self._texts()), "aucun message technique brut")
        self.assertIsNotNone(self._find("measureOpenTakeButton"), "le geste existant relance")
        # Recliquer la pastille de la prise (déjà active) relance l'ouverture.
        measure._service.open_readers = real
        self.assertTrue(self.ctrl.sessions().activateTake(pair_id))
        self.assertTrue(wait_measure_open(measure))
        self.assertEqual(measure.openError, "")

if __name__ == "__main__":
    unittest.main()
