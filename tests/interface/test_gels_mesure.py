"""Chemin de la mesureuse : aucun geste ne fige l'interface plus de 200 ms.

Relecture du 29/11/2026, mesurée sur les vidéos d'essai (1920 × 1080) :
changer de prise figeait 0,7 à 3,7 s, entrer dans Mesure 3 à 10 s, le premier
affichage de Sessions 0,3 à 1 s. Ici, chaque lecture lourde est rendue lente
exprès (sonde, référentiel, bilan, décodage, base tenue) et l'on vérifie que
le fil de l'interface rend la main en moins de 200 ms, puis que le résultat
arrive et n'est posé que s'il est encore le bon.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtTest import QSignalSpy, QTest  # noqa: E402

from interface.test_lot_fc_empreintes import (  # noqa: E402
    REAL_THREAD,
    FingerprintBase,
    sc,
    session_module,
)
from interface.test_lot_fc_videos import _write_video  # noqa: E402
from src.backend import frame_reader  # noqa: E402
from src.backend.measure_service import MeasureService  # noqa: E402
from src.controllers import data_controller as dc  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.measure_controller import MeasureController  # noqa: E402
from src.util import calib_resolution  # noqa: E402

# Le résultat servi : jamais plus de 200 ms de gel.
MAX_FREEZE_S = 0.2
# Lecture lourde simulée : bien plus longue que le gel permis.
SLOW_S = 1.0


def _pump_until(condition, timeout: float = 8.0) -> bool:
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


class MeasureServiceSwitchTest(unittest.TestCase):
    """Changer de prise pendant qu'une image de l'ancienne se décode."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gels_service_")
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.videos = {}
        for shade, (name, frames) in enumerate((("L1", 30), ("R1", 30), ("L2", 20), ("R2", 20))):
            path = root / f"{name}.mp4"
            _write_video(path, frames, 40 * shade)
            self.videos[name] = str(path)
        self.service = MeasureService()
        self.service.set_videos(self.videos["L1"], self.videos["R1"])
        self.addCleanup(self.service.clear_videos)

    def test_changer_de_prise_n_attend_pas_l_image_en_cours(self):
        events = []
        real_read = frame_reader.SequentialFrameReader.read
        real_close = frame_reader.SequentialFrameReader.close
        reading = threading.Event()

        def slow_read(reader, index):
            if Path(reader.path).stem == "L1":
                reading.set()
                time.sleep(SLOW_S)          # décodage lent (vidéo de plusieurs Go)
                events.append(("lu", Path(reader.path).stem))
            return real_read(reader, index)

        def spy_close(reader):
            events.append(("fermé", Path(reader.path).stem))
            return real_close(reader)

        with patch.object(frame_reader.SequentialFrameReader, "read", slow_read), \
                patch.object(frame_reader.SequentialFrameReader, "close", spy_close):
            worker = threading.Thread(target=self.service.get_raw_pair, args=(5,), daemon=True)
            worker.start()
            self.assertTrue(reading.wait(5))
            start = time.perf_counter()
            self.service.set_videos(self.videos["L2"], self.videos["R2"])
            blocked = time.perf_counter() - start
            self.assertLess(blocked, MAX_FREEZE_S, f"changement de prise figé {blocked:.3f} s")
            # La nouvelle prise est là tout de suite.
            self.assertEqual(self.service.left_video_frame_count(), 20)
            worker.join(5)
            self.assertTrue(self.service.wait_closed(5))
        # L'ancien lecteur n'est fermé qu'après sa lecture, jamais pendant.
        self.assertLess(events.index(("lu", "L1")), events.index(("fermé", "L1")))

    def test_les_deux_videos_s_ouvrent_en_meme_temps(self):
        real_open = frame_reader.SequentialFrameReader.open
        opening = SLOW_S / 2.5      # en-tête lu sur un disque lent

        def slow_open(reader):
            time.sleep(opening)
            return real_open(reader)

        with patch.object(frame_reader.SequentialFrameReader, "open", slow_open):
            start = time.perf_counter()
            self.service.set_videos(self.videos["L2"], self.videos["R2"])
            blocked = time.perf_counter() - start
        self.assertLess(blocked, opening * 1.75, f"ouvertures l'une après l'autre ({blocked:.3f} s)")
        self.assertEqual(self.service.left_video_frame_count(), 20)
        self.assertEqual(self.service.right_video_frame_count(), 20)

    def test_fermer_la_prise_rend_les_fichiers(self):
        self.service.set_videos(self.videos["L2"], self.videos["R2"])
        self.service.clear_videos()
        # Rien n'est plus ouvert : les vidéos peuvent être effacées.
        for name in ("L1", "R1", "L2", "R2"):
            os.remove(self.videos[name])


class _IsolatedData(unittest.TestCase):
    """Contrôleur de données sur une base isolée (jamais %APPDATA%)."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])
        self._tmp = tempfile.TemporaryDirectory(prefix="gels_data_")
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        for name, value in (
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
        self.measure = MeasureController()
        self.data = DataController(self.measure, SimpleNamespace(frameCountReady=True, fishCount=3))
        self.data._db_ok = True
        self.data._media_id = "media-1"
        self.addCleanup(self._release)

    def _release(self):
        self.data.shutdown()
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()


class TaxonomyLoadTest(_IsolatedData):
    def test_entrer_dans_mesure_ne_lit_pas_le_referentiel_sur_le_fil(self):
        index = {"nodes": {}, "children": {}, "families": [],
                 "by_name": {"naso elegans": [{"rank": "species", "id": "t1"}]}}
        on_main = []

        def slow_sync(*_args, **_kwargs):
            on_main.append(threading.current_thread() is threading.main_thread())
            time.sleep(SLOW_S)      # synchronisation Fishial de la première entrée

        ready = QSignalSpy(self.data.taxonomyReadyChanged)
        with patch("fish_annotate.ensure_fishial_taxonomy_if_needed", side_effect=slow_sync) as ensure, \
                patch("fish_annotate.build_taxon_index", return_value=index) as build:
            start = time.perf_counter()
            self.data.ensureTaxonomy()
            blocked = time.perf_counter() - start
            self.assertLess(blocked, MAX_FREEZE_S, f"entrée dans Mesure figée {blocked:.3f} s")
            self.assertIsNone(self.data._taxon_index)
            # Une seconde entrée pendant la lecture n'en relance pas une autre.
            self.data.ensureTaxonomy()
            self.assertTrue(self.data.waitTaxonomy(5))
            self.assertEqual(ensure.call_count, 1)
            self.assertEqual(build.call_count, 1)
        self.assertEqual(on_main, [False], "jamais sur le fil de l'interface")
        self.assertIs(self.data._taxon_index, index)
        self.assertEqual(ready.count(), 1)

    def test_relecture_demandee_pendant_la_lecture_repart(self):
        index = {"nodes": {}, "children": {}, "families": [], "by_name": {}}
        gate = threading.Event()
        def gated_sync(*_args, **_kwargs):
            gate.wait(5)
            return 0        # rien d'ajouté : l'index de la base reste le bon

        with patch("fish_annotate.ensure_fishial_taxonomy_if_needed", side_effect=gated_sync), \
                patch("fish_annotate.build_taxon_index", return_value=index) as build:
            self.data.ensureTaxonomy()
            self.data._taxonomy_stale = True     # un enregistrement a créé un taxon
            self.data.ensureTaxonomy()
            gate.set()
            self.assertTrue(_pump_until(lambda: build.call_count == 2 and self.data._taxonomy_job is None))
        self.assertFalse(self.data._taxonomy_stale)


class SessionStatsBurstTest(_IsolatedData):
    def test_rafale_d_images_une_lecture_hors_du_fil_la_derniere_gagne(self):
        calls = []

        def slow_detail(media_id):
            calls.append((media_id, threading.current_thread() is threading.main_thread()))
            time.sleep(0.3)
            return {"species_count": len(calls), "event_total": 0}

        with patch("fish_db_stats.session_max_visible_fish", return_value=4), \
                patch("fish_db_stats.count_validated_frames", return_value=2), \
                patch("fish_db_stats.get_session_detail", side_effect=slow_detail):
            start = time.perf_counter()
            for _ in range(8):      # chaque image, chaque bascule de prise
                self.data._refresh_session_stats(wait=False)
            blocked = time.perf_counter() - start
            self.assertLess(blocked, MAX_FREEZE_S, f"rafale figée {blocked:.3f} s")
            self.assertTrue(_pump_until(lambda: "espèce" in self.data.sessionStatsSummary))
            self.assertTrue(_pump_until(lambda: not self.data._stats_running))
        self.assertLessEqual(len(calls), 2, "une lecture en vol, la dernière demande ensuite")
        self.assertFalse(any(main for _m, main in calls))
        self.assertIn("Max. vus ensemble : 4", self.data.sessionStatsSummary)
        n = len(calls)
        self.assertTrue(self.data.sessionStatsSummary.endswith(f"{n} espèce{'s' if n > 1 else ''}"),
                        self.data.sessionStatsSummary)

    def test_bilan_d_une_autre_prise_n_est_jamais_pose(self):
        gate = threading.Event()

        def gated(_media_id):
            gate.wait(5)
            return {"species_count": 9}

        with patch("fish_db_stats.session_max_visible_fish", return_value=7), \
                patch("fish_db_stats.count_validated_frames", return_value=1), \
                patch("fish_db_stats.get_session_detail", side_effect=gated):
            self.data._refresh_session_stats(wait=False)
            self.data._media_id = "media-2"      # la prise a changé pendant la lecture
            gate.set()
            self.assertTrue(_pump_until(lambda: not self.data._stats_running))
            QTest.qWait(50)
        self.assertNotIn("Max. vus ensemble : 7", self.data.sessionStatsSummary)


class FirstBlockedFrameTest(_IsolatedData):
    def test_premiere_image_d_une_base_qui_se_bloque_sous_200_ms(self):
        row = {"exists": True, "ai_count": 3, "validated": False, "manual_count": None}

        def held(*_args, **_kwargs):
            time.sleep(SLOW_S)      # la base est tenue par un autre programme

        with patch("fish_db_stats.upsert_frame_abundance_ai", side_effect=held), \
                patch("fish_db_stats.get_frame_abundance", return_value=row), \
                patch.object(self.data, "_refresh_session_stats"):
            start = time.perf_counter()
            self.data.refreshFrameAbundance()
            blocked = time.perf_counter() - start
            self.assertLess(blocked, MAX_FREEZE_S, f"première image figée {blocked:.3f} s")
            self.assertEqual(self.data.statusText, dc.DB_BUSY_TEXT)
            # Lot R : la base de nouveau libre se dit au journal, plus sur l'image.
            self.assertTrue(_pump_until(lambda: self.data.statusText == "" and self.data._logs._lines[-1:] == [dc.DB_FREE_TEXT]))


class SessionsPageProbeTest(FingerprintBase):
    def test_premier_affichage_de_sessions_ne_sonde_rien_sur_le_fil(self):
        sid, _pairs = self._two_takes()
        session_module._PROBE_CACHE.clear()
        calib_resolution._SIZE_CACHE.clear()
        on_main = []
        real_probe = session_module.probe_video

        def slow_probe(path):
            on_main.append(threading.current_thread() is threading.main_thread())
            time.sleep(SLOW_S / 2)      # en-tête d'une vidéo sur disque lent
            return real_probe(path)

        with patch("src.controllers.session_controller.threading.Thread", REAL_THREAD), \
                patch.object(session_module, "probe_video", slow_probe), \
                patch("src.backend.video_probe.probe_video", slow_probe):
            self.sessions._overview_dirty()
            start = time.perf_counter()
            takes = self.sessions.selectedTakes
            blocked = time.perf_counter() - start
            self.assertLess(blocked, MAX_FREEZE_S, f"page Sessions figée {blocked:.3f} s")
            self.assertEqual(len(takes), 2)
            self.assertTrue(self.sessions.waitProbes(20))
            self.assertTrue(_pump_until(lambda: all(t["durationText"] for t in self.sessions.selectedTakes)))
        self.assertTrue(on_main, "les vidéos ont été sondées")
        self.assertFalse(any(on_main), "aucune sonde sur le fil de l'interface")


class WorkerReleaseTest(unittest.TestCase):
    """Fin d'un fil de données : la base est rendue sans ramasse-miettes.

    Cause du WinError 32 relevé le 27/11 : `engine.dispose()` à la fin d'un
    fil remplaçait le pool pendant qu'un autre fil tenait une connexion ;
    rendue ensuite à l'ancien pool, elle restait ouverte dans un cycle que
    seul `gc.collect()` fermait (45 à 50 ms de fil bloqué, sept fois par
    changement de prise, mesuré le 29/11).
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gels_release_")
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "annotations.db"
        previous = os.environ.get("FISH_VISION_DB")
        os.environ["FISH_VISION_DB"] = str(self.db)
        if previous is None:
            self.addCleanup(os.environ.pop, "FISH_VISION_DB", None)
        else:
            self.addCleanup(os.environ.__setitem__, "FISH_VISION_DB", previous)
        from src.annodb import connection

        self.connection = connection
        connection.init_db(self.db, seed=False)
        self.addCleanup(self._forget_engine)

    def _forget_engine(self):
        connection = self.connection
        if connection._engine is not None:
            connection._engine.dispose()
        connection._engine = None
        connection._SessionLocal = None
        connection._migrated_paths.clear()

    def test_un_fil_qui_finit_pendant_qu_un_autre_lit_ne_retient_pas_la_base(self):
        import gc

        from sqlalchemy import text

        from src.annodb.connection import session_scope

        def read_one():
            with session_scope() as session:
                session.execute(text("SELECT 1")).all()

        holding = threading.Event()
        release = threading.Event()

        def long_reader():
            with session_scope() as session:
                session.execute(text("SELECT 1")).all()
                holding.set()
                release.wait(5)     # connexion tenue pendant la fin du fil

        collects = []
        # Le ramasse-miettes ne passe pas : seule une fermeture explicite
        # peut rendre le fichier.
        gc.disable()
        self.addCleanup(gc.enable)
        with patch("gc.collect", side_effect=lambda *a: collects.append(a) or 0):
            other = threading.Thread(target=long_reader, daemon=True)
            other.start()
            self.assertTrue(holding.wait(5))
            dc._start_worker(read_one).join(5)
            release.set()
            other.join(5)
            dc._start_worker(read_one).join(5)
            self.assertTrue(dc.wait_for_workers(5))
            self.connection._engine.dispose()
            # Sous Windows, une connexion restée ouverte refuse l'effacement
            # (WinError 32) ; ailleurs, aucune connexion ne doit rester à
            # l'ancien pool.
            os.remove(self.db)
        self.assertEqual(collects, [], "aucun gc.collect() en fin de fil")

    def test_moteur_jete_pendant_la_lecture_d_un_fil_ne_retient_pas_la_base(self):
        """Relance, déplacement ou changement de base pendant une lecture.

        Le moteur est jeté pendant qu'un fil tient sa connexion : elle revient
        dans le pool abandonné. Sans ramasse-miettes, le fil doit la fermer en
        sortant (WinError 32 sur `test_session_workbench`, 30/11/2026).
        """
        import gc

        from sqlalchemy import text

        from src.annodb.connection import session_scope

        holding = threading.Event()
        release = threading.Event()

        def long_reader():
            with session_scope() as session:
                session.execute(text("SELECT 1")).all()
                holding.set()
                release.wait(5)

        gc.disable()
        self.addCleanup(gc.enable)
        with patch("gc.collect", side_effect=lambda *a: 0):
            self.connection.get_engine(self.db)     # moteur en place au départ du fil
            worker = dc._start_worker(long_reader)
            self.assertTrue(holding.wait(5))
            # Fermeture comme les tests et la relance : moteur jeté, oublié.
            self.connection._engine.dispose()
            self.connection._engine = None
            self.connection._SessionLocal = None
            release.set()
            worker.join(5)
            self.assertFalse(worker.is_alive())
            os.remove(self.db)

    def test_fin_de_fil_rend_ses_connexions_au_repos(self):
        from sqlalchemy import text

        from src.annodb.connection import session_scope

        def read_one():
            with session_scope() as session:
                session.execute(text("SELECT 1")).all()

        dc._start_worker(read_one).join(5)
        self.assertTrue(dc.wait_for_workers(5))
        pool = self.connection._engine.pool
        self.assertEqual(pool.checkedin(), 0, "le fichier reste ouvert au repos")
        self.assertEqual(pool.checkedout(), 0)


class AppRootMemoTest(unittest.TestCase):
    def test_racine_du_programme_resolue_une_seule_fois(self):
        from src.util import paths

        forget = getattr(paths.app_root, "cache_clear", lambda: None)
        forget()
        self.addCleanup(forget)
        real = Path.resolve
        calls = []

        def counting(self_path, *args, **kwargs):
            calls.append(str(self_path))
            return real(self_path, *args, **kwargs)

        with patch.object(Path, "resolve", counting):
            first = paths.app_root()
            for _ in range(20):
                self.assertEqual(paths.app_root(), first)
        self.assertEqual(len(calls), 1, "app_root relit le disque à chaque appel")

    def test_chemin_de_video_resolu_une_fois_par_chemin(self):
        """Chaque changement de prise relit le media de la vidéo gauche."""
        from contextlib import contextmanager
        from unittest.mock import MagicMock

        import fish_annotate as fa

        fa._resolved_media_path.cache_clear()
        self.addCleanup(fa._resolved_media_path.cache_clear)

        @contextmanager
        def empty_scope(*_args, **_kwargs):
            session = MagicMock()
            session.scalar.return_value = None     # projet absent : None
            yield session

        with tempfile.TemporaryDirectory(prefix="gels_resolve_") as tmp:
            video = Path(tmp) / "G.mp4"
            video.write_bytes(b"0")
            real = Path.resolve
            calls = []

            def counting(self_path, *args, **kwargs):
                if str(self_path) == str(video):
                    calls.append(str(self_path))
                return real(self_path, *args, **kwargs)

            with patch.object(Path, "resolve", counting), \
                    patch("fish_annotate._ensure_db"), \
                    patch("src.annodb.connection.session_scope", empty_scope):
                for _ in range(5):
                    self.assertIsNone(fa.resolve_media_id(str(video), create=False))
        self.assertEqual(len(calls), 1, "Path.resolve() à chaque changement de prise")


def _track_rows(external_id: int) -> tuple[list[dict], list[dict]]:
    rows = [{"track_id": f"piste-{external_id}", "external_track_id": external_id,
             "first_frame": 1, "last_frame": 9, "sample_count": 4, "taxon": ""}]
    return rows, []


class PeckRefreshOffThreadTest(unittest.TestCase):
    """Pistes et marqueurs relus hors du fil à chaque changement de prise."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication

        from src.controllers.peck_controller import PeckController
        from interface.test_peck_markers import _DataStub, _FishStub, _MeasureStub

        self.app = QApplication.instance() or QApplication([])
        self.measure = _MeasureStub(Path("prise1.mp4"))
        self.data = _DataStub("media-1")
        self.pecks = PeckController(self.measure, self.data, _FishStub())
        self.addCleanup(dc.wait_for_workers)
        self.addCleanup(self.pecks.waitRefreshed)
        types = patch.object(PeckController, "_read_point_types",
                             staticmethod(lambda: [{"key": "bite", "label": "Bouchée"}]))
        types.start()
        self.addCleanup(types.stop)
        base = patch.object(PeckController, "_find_db_path", staticmethod(lambda: Path(__file__)))
        base.start()
        self.addCleanup(base.stop)

    def test_changer_de_prise_ne_lit_pas_les_pistes_sur_le_fil(self):
        on_main = []

        def slow_tracks(_self, media_id, path):
            on_main.append(threading.current_thread() is threading.main_thread())
            time.sleep(SLOW_S)      # base tenue, disque lent
            return _track_rows(3)

        with patch.object(type(self.pecks), "_read_tracks", slow_tracks):
            start = time.perf_counter()
            self.pecks.refreshLater()
            blocked = time.perf_counter() - start
            self.assertLess(blocked, MAX_FREEZE_S, f"changement de prise figé {blocked:.3f} s")
            self.assertEqual(self.pecks.trackCount, 0)
            self.assertTrue(_pump_until(lambda: self.pecks.trackCount == 1))
        self.assertEqual(on_main, [False], "jamais sur le fil de l'interface")
        self.assertEqual(self.pecks.tracks[0]["label"], "Piste #3")
        self.assertTrue(self.pecks.hasPointType)

    def test_lecture_perimee_jamais_posee(self):
        gate = threading.Event()
        calls = []

        def gated_tracks(_self, media_id, path):
            calls.append(media_id)
            if len(calls) == 1:
                gate.wait(5)
                return _track_rows(1)      # lue avant l'écriture
            return _track_rows(2)

        with patch.object(type(self.pecks), "_read_tracks", gated_tracks):
            self.pecks.refreshLater()
            self.assertTrue(_pump_until(lambda: len(calls) == 1))
            self.pecks._reload_tracks()        # un geste relit tout de suite
            self.assertEqual(self.pecks.tracks[0]["label"], "Piste #2")
            gate.set()
            self.assertTrue(self.pecks.waitRefreshed(5))
            QTest.qWait(50)
        self.assertEqual(self.pecks.tracks[0]["label"], "Piste #2")

    def test_une_lecture_qui_plante_ne_bloque_pas_les_suivantes(self):
        calls = []

        def flaky(_self, request):
            calls.append(request["path"])
            if len(calls) == 1:
                raise RuntimeError("base illisible")
            return {**request, "types": [], "tracks": _track_rows(4)}

        with patch.object(type(self.pecks), "_read_snapshot", flaky):
            self.pecks.refreshLater()
            self.assertTrue(self.pecks.waitRefreshed(5))
            self._pump()
            self.pecks.refreshLater()
            self.assertTrue(_pump_until(lambda: self.pecks.trackCount == 1, 5))
        self.assertEqual(len(calls), 2)

    def _pump(self):
        for _ in range(5):
            QCoreApplication.processEvents()

    def test_pistes_d_une_autre_prise_jamais_posees(self):
        gate = threading.Event()

        def gated_tracks(_self, media_id, path):
            gate.wait(5)
            return _track_rows(5)

        with patch.object(type(self.pecks), "_read_tracks", gated_tracks):
            self.pecks.refreshLater()
            self.measure.leftVideo = "prise2.mp4"     # la prise a changé
            self.measure.leftVideoChanged.emit()
            gate.set()
            self.assertTrue(self.pecks.waitRefreshed(5))
            QTest.qWait(50)
        self.assertEqual(self.pecks.trackCount, 0)


def _overlay_payload(name: str) -> dict:
    return {"trackIdentifications": [{"trackDbId": "db-1", "trackId": 7, "name": name}],
            "trackSamples": [], "instantAnnotations": []}


class FishOverlayOffThreadTest(unittest.TestCase):
    """Annotations, intervalles et image de détection lus hors du fil."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication

        from src.controllers.fish_controller import FishController
        from interface.test_saved_boxes_reopen import _Measure

        self.app = QApplication.instance() or QApplication([])
        warm = patch.object(FishController, "warm_fishial", lambda *_a, **_k: None)
        warm.start()
        self.addCleanup(warm.stop)
        # Lectures simulées : la base de ce test n'a pas besoin d'exister.
        ready = patch("src.controllers.fish_controller.worker_db_ready", return_value=True)
        ready.start()
        self.addCleanup(ready.stop)
        self.measure = _Measure(Path("prise1.mp4"))
        self.fish = FishController(self.measure)
        self.addCleanup(dc.wait_for_workers)
        self.addCleanup(self.fish.waitOverlayData)

    def _name(self) -> str:
        box = {"db_track_id": "db-1", "track_id": 7}
        return self.fish._boxes_for_qml([box])[0]["speciesName"]

    def _open(self, path: str) -> float:
        self.measure.leftVideo = path
        start = time.perf_counter()
        self.measure.leftVideoChanged.emit()
        return time.perf_counter() - start

    def test_changer_de_prise_ne_lit_pas_l_overlay_sur_le_fil(self):
        on_main = []
        published = QSignalSpy(self.fish.overlayChanged)

        def slow(path):
            on_main.append(threading.current_thread() is threading.main_thread())
            time.sleep(SLOW_S)      # des milliers d'échantillons de piste
            return _overlay_payload("Naso elegans")

        with patch("fish_annotate.list_video_annotation_overlays", side_effect=slow), \
                patch("fish_annotate.list_grazing_intervals", return_value=[]):
            blocked = self._open("prise2.mp4")
            self.assertLess(blocked, MAX_FREEZE_S, f"changement de prise figé {blocked:.3f} s")
            shown = published.count()
            self.assertTrue(_pump_until(lambda: published.count() > shown))
            self.assertEqual(self._name(), "Naso elegans")
        self.assertEqual(on_main, [False], "jamais sur le fil de l'interface")

    def test_overlay_d_une_autre_prise_jamais_pose(self):
        gate = threading.Event()

        def by_path(path):
            if path == "prise2.mp4":
                gate.wait(5)
                return _overlay_payload("prise 2")
            return _overlay_payload("prise 3")

        with patch("fish_annotate.list_video_annotation_overlays", side_effect=by_path), \
                patch("fish_annotate.list_grazing_intervals", return_value=[]):
            self._open("prise2.mp4")
            self._open("prise3.mp4")        # on repart avant la fin de la lecture
            gate.set()
            self.assertTrue(self.fish.waitOverlayData(5))
            QTest.qWait(50)
            self.assertEqual(self._name(), "prise 3")
            self.assertEqual(self.fish._annotation_overlay_cache_path, "prise3.mp4")

    def test_apres_une_ecriture_qui_lit_l_index_le_recoit_a_jour(self):
        names = iter(["avant", "après"])

        def read(path):
            time.sleep(0.3)
            return _overlay_payload(next(names))

        with patch("fish_annotate.list_video_annotation_overlays", side_effect=read), \
                patch("fish_annotate.list_grazing_intervals", return_value=[]):
            self._open("prise2.mp4")
            self.assertEqual(self._name(), "avant")
            start = time.perf_counter()
            self.fish.invalidateGrazingCache()      # un poisson vient d'être identifié
            blocked = time.perf_counter() - start
            self.assertLess(blocked, MAX_FREEZE_S, f"écriture figée {blocked:.3f} s")
            self.assertEqual(self._name(), "après")

    def test_republier_le_meme_overlay_ne_reecrit_pas_le_comptage(self):
        """Chaque notification fait écrire le comptage de l'image par Data."""
        counts = QSignalSpy(self.fish.fishCountChanged)
        with patch("fish_annotate.list_video_annotation_overlays",
                   return_value=_overlay_payload("Naso")), \
                patch("fish_annotate.list_grazing_intervals", return_value=[]):
            self._open("prise2.mp4")
            self.assertTrue(self.fish.waitOverlayData(5))
            self._pump_events()
            after_open = counts.count()
            for _ in range(5):          # registre, intervalles, calibration...
                self.fish.refreshOverlay()
            self.assertEqual(counts.count(), after_open)
            self.measure.frameIndex = 3     # autre image : Data doit l'écrire
            self.assertEqual(counts.count(), after_open + 1)

    def test_sans_repere_ponctuel_aucune_carte_construite_sur_le_fil(self):
        """Juste après un changement de prise, l'image n'est pas prête : les
        cartes de rectification se construisaient pour recaler... rien."""
        built = []
        self.measure.overlay_remap_active = lambda: True

        def rect_mapping(_left=True):
            built.append(threading.current_thread() is threading.main_thread())
            raise AssertionError("cartes construites")

        self.measure.rect_mapping = rect_mapping
        with patch("fish_annotate.list_video_annotation_overlays",
                   return_value=_overlay_payload("Naso")), \
                patch("fish_annotate.list_grazing_intervals", return_value=[]):
            self._open("prise2.mp4")
            self.assertTrue(self.fish.waitOverlayData(5))
            self.fish.refreshOverlay()
        self.assertEqual(built, [])

    def test_une_lecture_qui_plante_ne_bloque_pas_les_suivantes(self):
        from src.controllers.fish_controller import FishController

        real = FishController._read_overlay_data
        calls = []

        def flaky(gen, path):
            calls.append(path)
            if len(calls) == 1:
                raise RuntimeError("index illisible")
            return real(gen, path)

        with patch.object(FishController, "_read_overlay_data", staticmethod(flaky)), \
                patch("fish_annotate.list_video_annotation_overlays",
                      return_value=_overlay_payload("Naso")), \
                patch("fish_annotate.list_grazing_intervals", return_value=[]):
            self._open("prise2.mp4")
            self.assertTrue(self.fish.waitOverlayData(5))
            self._open("prise3.mp4")
            start = time.perf_counter()
            self.assertEqual(self._name(), "Naso")
            self.assertLess(time.perf_counter() - start, 1.0, "lecteur resté bloqué")

    def _pump_events(self):
        for _ in range(5):
            QCoreApplication.processEvents()

    def test_detection_ne_decode_pas_l_image_sur_le_fil(self):
        from src.controllers import fish_controller as fc

        decoded_on = []

        def slow_pair(_index):
            decoded_on.append(threading.current_thread() is threading.main_thread())
            time.sleep(SLOW_S)      # image de 1920 x 1080 à décoder et rectifier
            return None, None, None, None

        self.measure.rectified_pair = slow_pair
        self.measure.leftVideo = str(Path(tempfile.gettempdir()) / "absente.mp4")
        start = time.perf_counter()
        self.fish.detectCurrentFrame()
        blocked = time.perf_counter() - start
        self.assertLess(blocked, MAX_FREEZE_S, f"arrêt sur image figé {blocked:.3f} s")
        self.assertTrue(self.fish.busy)
        self.assertTrue(_pump_until(lambda: not self.fish.busy))
        self.assertEqual(decoded_on, [False], "image décodée hors du fil")
        self.assertEqual(self.fish.statusText, fc.NO_FRAME_TEXT)


class LateReadNeverRecreatesDbTest(unittest.TestCase):
    """Relecture partie juste avant la fermeture (ou la fin d'un test qui
    efface sa base) : elle recréait base et dossier, qui ne s'effaçaient plus
    (WinError 145 et 32 relevés sur les tests de sessions)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gels_late_")
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "efface" / "annotations.db"
        previous = os.environ.get("FISH_VISION_DB")
        os.environ["FISH_VISION_DB"] = str(self.db)
        if previous is None:
            self.addCleanup(os.environ.pop, "FISH_VISION_DB", None)
        else:
            self.addCleanup(os.environ.__setitem__, "FISH_VISION_DB", previous)

    def test_relecture_de_l_overlay(self):
        from src.controllers.fish_controller import FishController

        with patch("fish_annotate.list_video_annotation_overlays") as read, \
                patch("fish_annotate.list_grazing_intervals") as intervals:
            result = FishController._read_overlay_data(1, "prise.mp4")
        read.assert_not_called()
        intervals.assert_not_called()
        self.assertEqual(result["grazing"], [])
        self.assertFalse(self.db.parent.exists(), "dossier de la base recréé")

    def test_relecture_des_bouchees(self):
        from PySide6.QtWidgets import QApplication

        from src.controllers.peck_controller import PeckController
        from interface.test_peck_markers import _DataStub, _FishStub, _MeasureStub

        self.app = QApplication.instance() or QApplication([])
        pecks = PeckController(_MeasureStub(Path("p.mp4")), _DataStub("m"), _FishStub())
        request = {"gens": dict(pecks._read_gens), "media": "m", "path": "p.mp4",
                   "selected": "piste"}
        with patch("fish_annotate.list_point_event_types") as types, \
                patch("fish_annotate.list_behavior_points") as points:
            result = pecks._read_snapshot(request)
        types.assert_not_called()
        points.assert_not_called()
        self.assertIsNone(result["tracks"])
        self.assertFalse(self.db.parent.exists(), "dossier de la base recréé")

    def test_sans_video_aucun_fil(self):
        from PySide6.QtWidgets import QApplication

        from src.controllers.peck_controller import PeckController
        from interface.test_peck_markers import _DataStub, _FishStub, _MeasureStub

        self.app = QApplication.instance() or QApplication([])
        pecks = PeckController(_MeasureStub(Path("p.mp4")), _DataStub(""), _FishStub())
        with patch("src.controllers.data_controller._start_worker") as start:
            pecks.refreshLater()        # prise fermée : media vide
        start.assert_not_called()


class SwitchReadsOnceTest(FingerprintBase):
    def test_changer_de_prise_relit_la_session_une_seule_fois(self):
        """Relevé du 29/11 : trois lectures (~370 ms) par changement de prise."""
        import fish_annotate as fa

        from src.controllers.app_controller import PAGE_MEASURE

        _sid, (first, second) = self._two_takes()
        self._open_take(first)
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()
        self.assertEqual(self._name(self.measure.leftVideo), "L1.mp4")
        for target, name in ((second, "L2.mp4"), (first, "L1.mp4")):
            with patch("fish_annotate.find_session_for_media",
                       wraps=fa.find_session_for_media) as reads:
                self.assertTrue(self.sessions.requestContext(sc.KIND_TAKE, target))
                self.assertTrue(self.sessions.waitContextLoaded(10))
                self._pump()
            self.assertEqual(self._name(self.measure.leftVideo), name)
            self.assertEqual(reads.call_count, 1, f"session relue {reads.call_count} fois")
            self.assertTrue(self.ctrl.data().sessionTitle or self.ctrl.data().sessionSite)


class VerificationLeftSessionTest(FingerprintBase):
    def test_session_changee_pendant_la_verification_le_dit(self):
        import fish_annotate as fa

        sid, (first, second) = self._two_takes()
        self._open_take(first)
        path = self.videos["L2"]
        st = os.stat(path)
        os.utime(path, (st.st_atime, st.st_mtime + 60))   # date changée : relecture
        gate = threading.Event()
        real_verify = fa.verify_take_media

        def gated(pair_id, **kwargs):
            gate.wait(10)
            return real_verify(pair_id, **kwargs)

        with patch("src.controllers.session_controller.threading.Thread", REAL_THREAD), \
                patch("fish_annotate.verify_take_media", side_effect=gated):
            self.assertFalse(self.sessions.activateTake(second))
            self.assertEqual(self.sessions.checkingPairId, second)
            name = self.sessions.selectedName
            self.assertTrue(name)
            # La sélection change par un autre chemin pendant la lecture
            # (session effacée ailleurs, liste rechargée).
            self.sessions._clear_selection()
            gate.set()
            self.assertTrue(self.sessions.waitTakeVerified(20))
            self._pump()
        self.assertNotEqual(sc.read_active().get("pair_id"), second, "la prise ne s'ouvre pas")
        expected = session_module.TAKE_VERIFY_LEFT_TEXT.format(label="Prise 2", session=name)
        self.assertIn(expected, self._notices())
        self.assertEqual(self.sessions.statusText, expected)


if __name__ == "__main__":
    unittest.main()
