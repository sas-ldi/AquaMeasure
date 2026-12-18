"""Lot U (17/12/2026) : deux gestes, marquer un instant et suivre.

Les règles du cadrage `33-lot-u-mesure.md`, tenues sur les vrais contrôleurs,
le vrai fil de suivi et une base isolée (la petite vidéo de synthèse de
`test_suivi_chaine_reelle` : le poisson jaune disparaît à l'image 30).

- contrat entre contrôleurs et écran : les noms existent, les anciens noms
  ne sont que des alias ;
- R-SUIVRE : un seul geste ouvre puis arrête, la durée est écrite une fois ;
- R-DÉPART : pause d'abord, puis un cadre du poisson (le sien, son trajet,
  un cadre choisi), sinon refus et sa phrase ;
- R-DURÉE-GARDÉE : ce qui est borné est écrit, même sans trajet ;
- R-PERTE : le poisson perdu, trajet partiel et durée gardés, plus de reprise ;
- R-LECTURE : un instant se pose en lecture ; rien pendant un calcul ;
- R-FIN : la fin d'un calcul n'écrase ni une autre fiche ni une saisie ;
- DP7 : un prolongement saute par-dessus un tronçon déjà suivi ;
- S1 à S10, poisson supprimé, « Bouchée » sur M, I et O retirées, retrait
  puis « Annuler », recherche sur trois rangs.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from interface.test_suivi_chaine_reelle import (  # noqa: E402
    ABS_SHIFT,
    FISH_GONE_AFTER,
    FPS,
    FRAMES,
    START_ABS,
    _Measure,
)
from interface.test_suivi_rapide import HEIGHT, WIDTH, fish_box, pixel_detector, render  # noqa: E402

from src.annodb import event_types  # noqa: E402
from src.annodb.connection import init_db, session_scope  # noqa: E402
from src.annodb.fish_events import (  # noqa: E402
    STATE_BARE,
    STATE_COMPLETE,
    STATE_NO_TRACK,
    STATE_PARTIAL,
    trajectory_state,
)
from src.controllers import fish_controller as fc  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.fish_controller import FishController  # noqa: E402

GRAZING = "grazing"
BITE = "bite"

# Le contrat du § 7 : ce que l'écran lit, et les anciens noms gardés en alias.
FISH_CONTRACT = ("toggleFollow", "cancelGrazingAnalysis", "stopAssistedTracking", "followState",
                 "followKey", "followAnnId", "followStartFrame", "assistProgress",
                 "grazingWorkflowState", "grazingWorkflowMessage")
DATA_CONTRACT = ("markFishInstant", "handleEventKey", "selectedFishEvents", "removeFishEvent",
                 "restoreLastRemovedEvent", "taxonSearchOptions", "chooseTaxonRank")
FISH_ALIASES = ("trackFollowActive", "trackFollowStartMarked", "assistWaiting",
                "beginTrackFollow", "resumeAssistFromBox")
DATA_ALIASES = ("startFishDuration", "endFishDuration", "cancelFishDuration", "durationPending",
                "durationPendingKey", "durationPendingText", "durationKey", "setDurationKey",
                "durationStartKey", "durationEndKey", "setDurationKeys", "familyOptions",
                "genusOptions")


class _Base(unittest.TestCase):
    """Base isolée, vidéo de synthèse, vrais contrôleurs, un poisson ouvert."""

    tracking = (True, "")

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="am_lot_u_", ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "annotations.db"
        for name, value in (
            ("FISH_VISION_SETTINGS", self.root / "settings.json"),
            ("FISH_VISION_DB", self.db_path),
            ("AQUAMEASURE_STORAGE_CONFIG", self.root / "storage.json"),
        ):
            patcher = patch.dict(os.environ, {name: str(value)})
            patcher.start()
            self.addCleanup(patcher.stop)
        from src.annodb import storage_config

        storage_config.invalidate_cache()
        self.addCleanup(storage_config.invalidate_cache)
        init_db(self.db_path, seed=True)

        self.media = self.root / "prise.avi"
        writer = cv2.VideoWriter(str(self.media), cv2.VideoWriter_fourcc(*"MJPG"), FPS,
                                 (WIDTH, HEIGHT))
        self.assertTrue(writer.isOpened())
        for frame in range(FRAMES):
            writer.write(render(frame, fish_until=FISH_GONE_AFTER))
        writer.release()

        import fish_annotate as fa

        self.fa = fa
        self.ann_id = fa.add_observation(
            str(self.media), START_ABS, fish_box(START_ABS), source="manual",
            measurement_mm=180.0, frame_ref="absolute",
        )["ann_id"]
        self.measure = _Measure(self.media)
        self.measure.leftFps = FPS
        self.fish = FishController(self.measure)
        self.fish._fish_ia = False
        self.data = DataController(self.measure, self.fish)
        self.fish.set_data_controller(self.data)
        self.data.loadEventTypes()
        self._open(self.ann_id)

        probe = patch.object(FishController, "_probe_tracking", return_value=self.tracking)
        probe.start()
        self.addCleanup(probe.stop)

    def tearDown(self):
        from src.annodb import connection
        from src.controllers import data_controller

        self.fish._shutdown_tracker()
        self.assertTrue(data_controller.wait_for_workers(10.0))
        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    # -- gestes --------------------------------------------------------------

    def _open(self, ann_id: str) -> None:
        """Clic sur la ligne du registre : fiche ouverte, image du poisson."""
        self.data.refreshRegistry()
        row = next(i for i in range(self.data.registry.rowCount())
                   if self.data.registry.row_at(i).get("ann_id") == ann_id)
        self.data.focusRegistryRow(row)
        self.assertEqual(self.data.selectedAnnId, ann_id)

    def _go(self, abs_frame: int) -> None:
        """La vidéo avance jusqu'à l'image `abs_frame` (pause)."""
        self.measure.frameIndex = abs_frame - ABS_SHIFT
        self.measure.frameIndexChanged.emit()

    def _wait(self, predicate, what: str, timeout: float = 60.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail(f"{what} : {self.fish.grazingWorkflowState} / {self.fish.grazingWorkflowMessage}")

    def _tracker(self, detector=None):
        self.fish._init_tracker()
        self.assertIsNotNone(self.fish._tracker, self.fish.tracking_unavailable_message())
        self.fish._tracker._follow_detect = detector or pixel_detector
        return self.fish._tracker

    def _settle(self) -> None:
        tracker = self.fish._tracker
        if tracker is not None and tracker.isRunning() and not tracker._stop.is_set():
            self._wait(lambda: tracker.flush_now(), "écriture")

    def _b(self, key: str = GRAZING) -> bool:
        return self.fish.toggleFollow(key)

    def _follow(self, end_abs: int, start_abs: int | None = None, detector=None,
                wait: bool = True) -> None:
        """B sur l'image affichée (ou `start_abs`), avancer, B à `end_abs`."""
        if start_abs is not None:
            self._go(start_abs)
        self.assertTrue(self._b(), self.fish.grazingWorkflowMessage)
        self.assertEqual(self.fish.followState, fc.FOLLOW_OPEN)
        self._tracker(detector)
        self._go(end_abs)
        self.assertTrue(self._b(), self.fish.statusText)
        if wait:
            self._wait(lambda: not self.fish.followState, "fin du calcul")
            self._settle()

    def _choose_box(self, abs_frame: int) -> None:
        """Un cadre du poisson est là sur l'image, et la personne le choisit."""
        self._go(abs_frame)
        self.fish._replace_last_boxes([{**fish_box(abs_frame), "track_id": -1,
                                        "cls_name": "fish", "conf": 1.0}])
        self.fish.setSelectedFishIndex(0)

    @staticmethod
    def _gated(gate: threading.Event, at: int = 4):
        """Le détecteur des tests, retenu à son appel `at` jusqu'à `gate`."""
        calls = []

        def detect(roi):
            calls.append(1)
            if len(calls) == at:
                gate.wait(20)
            return pixel_detector(roi)

        return detect

    # -- lectures de la base -------------------------------------------------

    def _rows(self) -> dict:
        """Positions de chaque piste : {piste: {image: valeurs}}."""
        from src.annodb.models import TrackSample

        out: dict = {}
        with session_scope() as db:
            for s in db.query(TrackSample):
                out.setdefault(s.track_id, {})[s.frame_index] = (s.cx, s.cy, s.bbox_json, s.origin)
        return out

    def _durations(self) -> list[tuple]:
        """Durées en base, quelle que soit leur table : (table, type, début, fin)."""
        from src.annodb.fish_events import FishEvent, ensure_table
        from src.annodb.models import TemporalEvent

        with session_scope() as db:
            ensure_table(db)
            out = [("piste", e.event_type, e.frame_start, e.frame_end)
                   for e in db.query(TemporalEvent) if e.frame_end != e.frame_start]
            out += [("poisson", e.event_type, e.frame_start, e.frame_end)
                    for e in db.query(FishEvent) if e.frame_end != e.frame_start]
        return sorted(out)

    def _dump(self) -> dict:
        """Tout ce qu'un retrait ou une annulation peut toucher, valeurs comprises."""
        from sqlalchemy import inspect
        from src.annodb.fish_events import FishEvent, ensure_table
        from src.annodb.models import SpatialAnnotation, SpatialBehaviorFlag, TemporalEvent

        out = {}
        with session_scope() as db:
            ensure_table(db)
            for model in (TemporalEvent, FishEvent, SpatialBehaviorFlag):
                out[model.__tablename__] = sorted(
                    repr([(a.key, getattr(row, a.key)) for a in inspect(row).mapper.column_attrs])
                    for row in db.query(model))
            out["pistes"] = sorted((a.id, a.track_id) for a in db.query(SpatialAnnotation))
        return out

    def _fish_track(self, ann_id: str | None = None):
        return self.fa.list_observations(ann_id=ann_id or self.ann_id)[0]["track_id"]

    def _lines(self) -> list[dict]:
        self.data._reload_fish_events()
        return self.data.selectedFishEvents

    def _line(self, start: int) -> dict:
        return next(row for row in self._lines()
                    if row["scope"] == "interval" and row["frameStart"] == start)


class ContratTest(_Base):
    def test_noms_du_contrat_et_alias(self):
        for name in FISH_CONTRACT + FISH_ALIASES:
            self.assertTrue(hasattr(self.fish, name), f"Fish.{name}")
        for name in DATA_CONTRACT + DATA_ALIASES:
            self.assertTrue(hasattr(self.data, name), f"Data.{name}")
        self.assertEqual(
            (fc.FOLLOW_NONE, fc.FOLLOW_OPEN, fc.FOLLOW_COMPUTING), ("", "ouvert", "calcul"))
        self.assertEqual(self.fish.followState, "")
        self.assertEqual((self.fish.followKey, self.fish.followAnnId, self.fish.followStartFrame),
                         ("", "", -1))

    def test_les_anciens_noms_relisent_le_suivi(self):
        self.assertFalse(self.fish.trackFollowActive)
        self.assertTrue(self.data.startFishDuration(GRAZING))
        self.assertEqual(self.fish.followState, fc.FOLLOW_OPEN)
        self.assertTrue(self.fish.trackFollowActive and self.fish.trackFollowStartMarked)
        self.assertTrue(self.data.durationPending)
        self.assertEqual(self.data.durationPendingKey, GRAZING)
        self.assertEqual(self.data.durationKey, GRAZING)
        self.assertIn("Broutage depuis", self.data.durationPendingText)
        self.assertFalse(self.fish.assistWaiting)
        self.assertFalse(self.fish.resumeAssistFromBox(0))
        self.data.cancelFishDuration()
        self.assertEqual(self.fish.followState, "")
        self.assertFalse(self.data.durationPending)
        self.assertEqual(self._durations(), [])
        self.assertEqual((self.data.durationStartKey, self.data.durationEndKey), ("", ""))
        self.assertFalse(self.data.setDurationKeys("I", "O"))


class SuivreTest(_Base):
    """R-SUIVRE, R-DÉPART, R-DURÉE-GARDÉE, R-PERTE, DP7, S1, S3, S3 bis, S9, S10."""

    def test_b_avancer_b_ecrit_une_duree_sur_le_trajet(self):
        end = FISH_GONE_AFTER - 10
        self.assertTrue(self.data.handleEventKey("B", False))
        self.assertEqual(self.fish.followState, fc.FOLLOW_OPEN)
        self.assertEqual((self.fish.followKey, self.fish.followAnnId, self.fish.followStartFrame),
                         (GRAZING, self.ann_id, START_ABS))
        self._tracker()
        self._go(end)
        self.assertTrue(self.data.handleEventKey("B", False))
        self.assertEqual(self.fish.followState, fc.FOLLOW_COMPUTING)
        self._wait(lambda: not self.fish.followState, "fin du calcul")
        self._settle()

        track = self._fish_track()
        self.assertTrue(track, "trajet non rattaché au poisson")
        self.assertEqual(sorted(self._rows()[track]), list(range(START_ABS, end + 1)))
        # La durée est écrite une fois, à un seul endroit.
        self.assertEqual(self._durations(), [("piste", GRAZING, START_ABS, end)])
        line = self._line(START_ABS)
        self.assertEqual((line["state"], line["frameEnd"], line["onTrack"]),
                         (STATE_COMPLETE, end, True))
        self.assertEqual(self.fish.grazingWorkflowState, "success")

    def test_autre_type_pendant_un_suivi_refuse(self):
        other = self.data.createEventTypeQuick("Fuite", "interval")
        self.assertTrue(other)
        self.assertTrue(self._b())
        self.assertFalse(self._b(other))
        self.assertEqual(self.fish.statusText, fc.FOLLOW_ENGAGED_TEXT)
        self.assertEqual((self.fish.followState, self.fish.followKey), (fc.FOLLOW_OPEN, GRAZING))

    def test_b_en_lecture_met_en_pause_puis_ouvre(self):
        self.measure.playing = True
        self.assertTrue(self._b())
        self.assertFalse(self.measure.playing)
        self.assertEqual(self.fish.followState, fc.FOLLOW_OPEN)

    def test_depart_sans_cadre_ouvre_et_la_duree_s_ecrit_sans_trajet(self):
        # S2, décision du 17/12 au soir (lot X) : ailleurs que sur son image,
        # sans trajet ni cadre choisi, le suivi s'ouvre quand même ; à
        # l'arrêt, la durée s'écrit sans trajet (avant : refus et sa phrase).
        self.assertFalse(hasattr(fc, "FOLLOW_NO_BOX_TEXT"), "la phrase du refus est partie")
        self._go(START_ABS + 9)
        self.assertTrue(self._b())
        self.assertEqual(self.fish.followState, fc.FOLLOW_OPEN)
        self.assertNotEqual(self.fish.grazingWorkflowState, "error")
        self.assertNotIn("—", self.fish.grazingWorkflowMessage)
        self.assertEqual(self._durations(), [])
        self.fish.cancelGrazingAnalysis()
        self.assertEqual(self.fish.followState, "")
        # Son cadre d'enregistrement ne vaut que sur son image, même quand
        # l'écran ne l'a pas encore retiré (image changée en lecture) : il
        # n'amorce aucun trajet ailleurs.
        self._open(self.ann_id)
        self.assertTrue(self.fish.focusBox["valid"])
        self.measure.frameIndex = START_ABS + 9 - ABS_SHIFT
        self.assertIsNone(self.fish._follow_seed(self.ann_id, None))
        self.assertTrue(self._b())
        self._tracker()
        self.measure.frameIndex = START_ABS + 14 - ABS_SHIFT
        self.assertTrue(self._b())
        self.assertEqual(self.fish.followState, "")
        self.assertEqual(self._durations(), [("poisson", GRAZING, START_ABS + 9, START_ABS + 14)])
        self.assertEqual(self._rows(), {}, "aucun trajet inventé")

    def test_depart_sur_un_cadre_choisi_rattache_au_poisson_ouvert(self):
        # R-DÉPART cas 3 : le cadre choisi n'est pas à l'image du poisson.
        start, end = START_ABS + 7, START_ABS + 12
        self._choose_box(start)
        self._follow(end)
        track = self._fish_track()
        self.assertTrue(track)
        self.assertEqual(sorted(self._rows()[track]), list(range(start, end + 1)))
        self.assertEqual(self._durations(), [("piste", GRAZING, start, end)])

    def test_second_suivi_parti_du_trajet_sans_recalcul(self):
        # R-DÉPART cas 2 et S3 bis : plage déjà entièrement suivie.
        self._follow(START_ABS + 17)
        track = self._fish_track()
        before = self._rows()
        self._go(START_ABS + 2)
        self.assertTrue(self._b(), self.fish.grazingWorkflowMessage)
        self._go(START_ABS + 9)
        states = []
        self.fish.grazingWorkflowChanged.connect(lambda: states.append(self.fish.followState))
        self.assertTrue(self._b())
        self.assertNotIn(fc.FOLLOW_COMPUTING, states)
        self.assertEqual(self.fish.followState, "")
        self._settle()
        self.assertEqual(self._rows(), before, "une position d'avant a bougé")
        self.assertEqual(self._fish_track(), track)
        self.assertEqual(self._durations(), [("piste", GRAZING, START_ABS, START_ABS + 17),
                                             ("piste", GRAZING, START_ABS + 2, START_ABS + 9)])

    def test_second_suivi_parti_du_trajet_le_prolonge(self):
        # R-DÉPART cas 2, S10 : plus loin sur son trajet, B prolonge le trajet.
        self._follow(START_ABS + 9)
        track = self._fish_track()
        before = self._rows()[track]
        end = START_ABS + 17
        self._follow(end, start_abs=START_ABS + 6)
        rows = self._rows()
        self.assertEqual(list(rows), [track], "une seconde piste a été ouverte")
        self.assertEqual({f: rows[track][f] for f in before}, before, "position d'avant réécrite")
        self.assertEqual(sorted(rows[track]), list(range(START_ABS, end + 1)))
        self.assertEqual(self._line(START_ABS + 6)["state"], STATE_COMPLETE)

    def test_prolongement_par_dessus_un_troncon_deja_suivi(self):
        # DP7 : B avant un tronçon, fin après lui.
        first, last = START_ABS + 7, START_ABS + 12
        self._choose_box(first)
        self._follow(last)
        track = self._fish_track()
        protected = dict(self._rows()[track])
        self.assertEqual(sorted(protected), list(range(first, last + 1)))

        end = START_ABS + 20
        self._open(self.ann_id)
        self._follow(end, start_abs=START_ABS)
        rows = self._rows()
        self.assertEqual(list(rows), [track], "le prolongement a ouvert une autre piste")
        self.assertEqual(sorted(rows[track]), list(range(START_ABS, end + 1)),
                         "trajet pas d'un seul tenant")
        self.assertEqual({f: rows[track][f] for f in protected}, protected,
                         "image protégée réécrite")
        self.assertEqual(self._durations(), [("piste", GRAZING, START_ABS, end),
                                             ("piste", GRAZING, first, last)])
        line = self._line(START_ABS)
        self.assertEqual((line["state"], line["trackEndFrame"]), (STATE_COMPLETE, end))
        self.assertEqual(self.fish.grazingWorkflowState, "success", self.fish.grazingWorkflowMessage)

    def test_poisson_perdu_garde_la_duree_et_le_trajet_partiel(self):
        # R-PERTE, S10 : plus d'attente de reprise, plus de clic qui relance.
        end = FISH_GONE_AFTER + 10
        self._follow(end)
        self.assertEqual(self.fish.followState, "")
        self.assertFalse(self.fish.assistActive)
        self.assertFalse(self.fish.busy)
        track = self._fish_track()
        self.assertTrue(track, "trajet partiel non gardé")
        kept = sorted(self._rows()[track])
        self.assertEqual(kept, list(range(START_ABS, kept[-1] + 1)))
        self.assertLessEqual(kept[-1], FISH_GONE_AFTER)
        self.assertEqual(self._durations(), [("piste", GRAZING, START_ABS, end)])
        line = self._line(START_ABS)
        self.assertEqual((line["state"], line["trackEndFrame"]), (STATE_PARTIAL, kept[-1]))
        self.assertTrue(line["trackEndTime"])
        message = self.fish.grazingWorkflowMessage
        self.assertTrue(message.startswith("Poisson perdu à "), message)
        self.assertNotIn("replacez", message)
        self.assertNotIn("—", message)

        # Aucun clic sur un cadre ne relance une piste.
        generations = list(self.fish._tracker._follow_tracks)
        self._choose_box(START_ABS + 10)
        self.assertFalse(self.fish.resumeAssistFromBox(0))
        self.app.processEvents()
        self.assertEqual(self.fish.followState, "")
        self.assertEqual(list(self.fish._tracker._follow_tracks), generations)

    def test_trajet_qui_ne_demarre_pas_garde_la_duree_sans_trajet(self):
        # R-DURÉE-GARDÉE : arrêté avant la première image sûre.
        end = START_ABS + 9
        self.assertTrue(self._b())
        self._tracker()._read_frame = lambda frame, generation=0: None
        self._go(end)
        self.assertTrue(self._b())
        self._wait(lambda: not self.fish.followState, "fin du calcul")
        self._settle()
        self.assertIsNone(self._fish_track())
        self.assertEqual(self._rows(), {})
        self.assertEqual(self._durations(), [("poisson", GRAZING, START_ABS, end)])
        self.assertEqual(self._line(START_ABS)["state"], STATE_NO_TRACK)
        self.assertIn("sans trajet", self.fish.grazingWorkflowMessage)

    def test_arreter_le_calcul_garde_la_duree_et_la_partie_sure(self):
        gate = threading.Event()
        end = FISH_GONE_AFTER - 5
        self._follow(end, detector=self._gated(gate), wait=False)
        self._wait(lambda: self.fish._tracker.cached_boxes(START_ABS + 1), "images sûres")
        threading.Timer(0.2, gate.set).start()
        self.fish.stopAssistedTracking()
        self._settle()
        self.assertEqual(self.fish.followState, "")
        track = self._fish_track()
        self.assertTrue(track)
        self.assertEqual(self._durations(), [("piste", GRAZING, START_ABS, end)])
        self.assertLess(max(self._rows()[track]), end)
        self.assertEqual(self._line(START_ABS)["state"], STATE_PARTIAL)

    def test_abandonner_n_ecrit_rien_et_garde_les_instants(self):
        # S1.
        self.assertTrue(self._b())
        self._go(START_ABS + 4)
        self.assertTrue(self.data.markFishInstant(BITE))
        before = self._dump()
        self._go(START_ABS + 9)
        self.fish.cancelGrazingAnalysis()
        self.assertEqual(self.fish.followState, "")
        self.assertEqual(self._dump(), before)
        self.assertEqual(self._durations(), [])
        self.assertEqual([row["key"] for row in self._lines()], [BITE])

    def test_abandonner_pendant_le_calcul_ne_garde_rien(self):
        gate = threading.Event()
        self._follow(FISH_GONE_AFTER - 5, detector=self._gated(gate), wait=False)
        self._wait(lambda: self.fish._tracker.cached_boxes(START_ABS + 1), "images sûres")
        threading.Timer(0.2, gate.set).start()
        self.fish.cancelGrazingAnalysis()
        self._settle()
        self.assertEqual(self.fish.followState, "")
        self.assertIsNone(self._fish_track())
        self.assertEqual((self._rows(), self._durations()), ({}, []))

    def test_fin_avant_debut_et_double_appui(self):
        # S3 et S9 : deux appuis sur la même image, le suivi reste ouvert.
        self.assertTrue(self._b())
        self.assertFalse(self._b())
        self.assertEqual(self.fish.statusText, fc.FOLLOW_END_BEFORE_START_TEXT)
        self.assertEqual(self.fish.followState, fc.FOLLOW_OPEN)
        self.assertEqual(self._durations(), [])


class LectureEtCalculTest(_Base):
    """R-LECTURE, R-FIN."""

    def test_instant_en_lecture_date_a_l_image_affichee(self):
        self.measure.playing = True
        self.measure.frameIndex = START_ABS + 6 - ABS_SHIFT
        self.assertEqual(self.data.fishEventsBlockedReason, "")
        self.assertTrue(self.data.handleEventKey("M", False))
        self.assertTrue(self.measure.playing, "l'instant a mis la vidéo en pause")
        lines = self._lines()
        self.assertEqual([(row["key"], row["frameStart"]) for row in lines],
                         [(BITE, START_ABS + 6)])

    def test_pendant_un_calcul_aucun_geste_et_une_seule_ligne(self):
        gate = threading.Event()
        self._follow(FISH_GONE_AFTER - 5, detector=self._gated(gate), wait=False)
        self._wait(lambda: self.fish._tracker.cached_boxes(START_ABS + 1), "images sûres")
        try:
            self.assertEqual(self.fish.followState, fc.FOLLOW_COMPUTING)
            self.assertTrue(self.fish.busy)
            before = self._dump()
            status = self.data.statusText
            self.assertFalse(self.data.markFishInstant(BITE))
            self.assertTrue(self.data.handleEventKey("M", False))
            self.assertFalse(self._b())
            self.assertFalse(self.data.startFishDuration(GRAZING))
            self.assertEqual(self.fish.followState, fc.FOLLOW_COMPUTING)
            self.assertEqual(self._dump(), before)
            # Rien d'autre que la ligne d'attente ne le dit.
            self.assertEqual(self.data.statusText, status)
            self.assertEqual(self.data.fishEventsBlockedReason, "")
        finally:
            gate.set()
        self._wait(lambda: not self.fish.followState, "fin du calcul")

    def test_fin_du_calcul_n_ecrase_pas_une_autre_fiche(self):
        other = self.fa.add_observation(
            str(self.media), START_ABS, {"x1": 400.0, "y1": 60.0, "x2": 470.0, "y2": 100.0},
            source="manual", measurement_mm=90.0, frame_ref="absolute")["ann_id"]
        gate = threading.Event()
        self._follow(FISH_GONE_AFTER - 10, detector=self._gated(gate), wait=False)
        self._wait(lambda: self.fish._tracker.cached_boxes(START_ABS + 1), "images sûres")
        try:
            # La fiche d'un autre poisson, en cours de saisie.
            self._open(other)
            self.data.setSpeciesFilter("Chromis en cours de saisie")
            self.data.selectedTrackLabel = ""
            self.assertTrue(self.data.registryRowDirty)
        finally:
            gate.set()
        self._wait(lambda: not self.fish.followState, "fin du calcul")
        self._settle()

        self.assertTrue(self._fish_track(), "le trajet n'est pas allé au poisson du suivi")
        self.assertIsNone(self._fish_track(other))
        self.assertEqual(self.data.selectedAnnId, other)
        self.assertEqual(self.data.editSpecies, "Chromis en cours de saisie")
        self.assertTrue(self.data.registryRowDirty)
        self.assertEqual(self.data.selectedTrackLabel, "")
        self.assertEqual(self._durations(), [("piste", GRAZING, START_ABS, FISH_GONE_AFTER - 10)])
        self.assertEqual(self._lines(), [], "la durée d'un autre poisson est sur cette fiche")


class SortiesTest(_Base):
    """S4, S5, S6 et le retrait réversible."""

    def test_autre_prise_ecrit_la_duree_bornee_sans_trajet(self):
        # S4 : la fin est la dernière image affichée de CETTE prise.
        self.assertTrue(self._b())
        self._go(START_ABS + 9)
        self.measure.leftVideo = str(self.root / "autre.avi")
        self._go(START_ABS + 30)
        self.fish.warm_fishial = lambda *a, **k: None
        self.fish._on_videos_changed()
        self.assertEqual(self.fish.followState, "")
        self.assertEqual(self._durations(), [("poisson", GRAZING, START_ABS, START_ABS + 9)])
        message = self.fish.grazingWorkflowMessage
        self.assertTrue(message.startswith("Autre prise ouverte. "), message)
        self.assertIn("sans trajet", message)

    def test_fermeture_ecrit_la_duree_bornee_et_rien_ne_survit(self):
        # S5.
        self.assertTrue(self._b())
        self._go(START_ABS + 9)
        self.fish.shutdown()
        self.assertEqual(self._durations(), [("poisson", GRAZING, START_ABS, START_ABS + 9)])
        again = FishController(self.measure)
        self.assertEqual(again.followState, "")

    def test_suivi_ouvert_sans_avancer_puis_fermeture_n_ecrit_rien(self):
        self.assertTrue(self._b())
        self.fish.shutdown()
        self.assertEqual(self._durations(), [])

    def test_poisson_supprime_emporte_son_trajet_et_ses_durees(self):
        # S6, décision 3. Avant le lot U (sonde du 17/12 sur 550dcf3) : le
        # trajet et sa durée restaient en base et le bilan comptait encore
        # 1 événement, sans poisson.
        from src.annodb.models import SpatialAnnotation, Track

        self._follow(START_ABS + 9)
        self._go(START_ABS + 4)
        self.assertTrue(self.data.markFishInstant(BITE))
        with session_scope() as db:
            media_id = db.get(SpatialAnnotation, self.ann_id).media_id
        self.assertEqual(self.fa.media_event_overview([media_id])["total"], 2)
        self.data.deleteSelectedObservation()
        self.assertEqual(self.fa.media_event_overview([media_id])["total"], 0)
        with session_scope() as db:
            self.assertEqual(db.query(Track).count(), 0)
        self.assertEqual((self._rows(), self._durations()), ({}, []))

    def test_trajet_partage_reste_quand_un_des_deux_poissons_part(self):
        self._follow(START_ABS + 9)
        track = self._fish_track()
        twin = self.fa.add_observation(
            str(self.media), START_ABS + 5, fish_box(START_ABS + 5), source="manual",
            measurement_mm=181.0, frame_ref="absolute")["ann_id"]
        self.assertEqual(self.fa.attach_observation_to_track(twin, track), self.fa.LINK_LINKED)
        before = self._rows()
        self.fa.delete_observation(self.ann_id)
        self.assertEqual(self._rows(), before)
        self.assertEqual(self._durations(), [("piste", GRAZING, START_ABS, START_ABS + 9)])

    def test_duree_d_avant_restee_sans_poisson_encore_comptee_au_bilan(self):
        # Ce que fait le bilan sur une base d'avant : la lecture unique compte
        # la durée d'une piste qu'aucun poisson ne porte (rien n'est migré).
        from src.annodb import tracks
        from src.annodb.models import SpatialAnnotation

        with session_scope() as db:
            media_id = db.get(SpatialAnnotation, self.ann_id).media_id
            orphan = tracks.get_or_create_track(db, media_id=media_id, external_track_id=77)
            tracks.add_track_samples_bulk(
                db, track_id=orphan.id,
                rows=[(f, .5, .5, (10.0, 10.0, 50.0, 40.0)) for f in range(3, 12)])
            orphan_id = orphan.id
        self.fa.add_grazing_interval(orphan_id, 3, 11, event_type=GRAZING)
        overview = self.fa.media_event_overview([media_id])
        self.assertEqual(overview["total"], 1)
        self.assertEqual(overview["events"][0]["annotation_ids"], [])

    def test_retirer_puis_annuler_rend_la_base_identique(self):
        self._follow(START_ABS + 9)
        self._go(START_ABS + 4)
        self.assertTrue(self.data.markFishInstant(BITE))
        before = self._dump()
        for line in list(self._lines()):
            self.assertFalse(self.data.canRestoreRemovedEvent)
            self.assertTrue(self.data.removeFishEvent(line["eventId"], line["kind"]))
            self.assertNotEqual(self._dump(), before)
            self.assertTrue(self.data.canRestoreRemovedEvent)
            self.assertTrue(self.data.restoreLastRemovedEvent())
            self.assertEqual(self._dump(), before, line["label"])
            self.assertFalse(self.data.restoreLastRemovedEvent())

    def test_retirer_puis_annuler_un_instant_sans_piste(self):
        self.assertTrue(self.data.markFishInstant(BITE))
        before = self._dump()
        line = self._lines()[0]
        self.assertEqual(line["kind"], "fish")
        self.assertTrue(self.data.removeFishEvent(line["eventId"], line["kind"]))
        self.assertEqual(self._lines(), [])
        self.assertTrue(self.data.restoreLastRemovedEvent())
        self.assertEqual(self._dump(), before)

    def test_annuler_ne_vaut_que_sur_sa_fiche(self):
        other = self.fa.add_observation(
            str(self.media), START_ABS, {"x1": 400.0, "y1": 60.0, "x2": 470.0, "y2": 100.0},
            source="manual", measurement_mm=90.0, frame_ref="absolute")["ann_id"]
        self.assertTrue(self.data.markFishInstant(BITE))
        line = self._lines()[0]
        self.assertTrue(self.data.removeFishEvent(line["eventId"], line["kind"]))
        self._open(other)
        self.assertFalse(self.data.canRestoreRemovedEvent)
        self.assertFalse(self.data.restoreLastRemovedEvent())

    def test_trajet_sans_duree_a_sa_ligne_et_sa_croix_le_retire(self):
        # Donnée d'avant : un « suivi nu ». Lot X : retirer un suivi emporte
        # son trajet, le suivi nu ne naît donc plus que d'une base ancienne
        # (durée effacée, piste restée) ; sa croix retire la piste.
        from src.annodb.models import TemporalEvent

        self._follow(START_ABS + 9)
        track = self._fish_track()
        with session_scope() as db:
            for event in db.query(TemporalEvent):
                db.delete(event)
        before = (self._dump(), self._rows())

        bare = self._lines()
        self.assertEqual([(row["kind"], row["state"], row["label"]) for row in bare],
                         [(STATE_BARE, STATE_BARE, "Trajet")])
        self.assertEqual((bare[0]["frameStart"], bare[0]["frameEnd"]), (START_ABS, START_ABS + 9))
        self.assertTrue(self.data.removeFishEvent(bare[0]["eventId"], bare[0]["kind"]))
        self.assertIsNone(self._fish_track())
        self.assertEqual(self._lines(), [])
        self.assertEqual(self._rows(), {}, "la piste part avec ses positions")
        self.assertTrue(self.data.restoreLastRemovedEvent())
        self.assertEqual(self._fish_track(), track)
        self.assertEqual((self._dump(), self._rows()), before)


class SuiviIndisponibleTest(_Base):
    """S7 : le poste ne peut pas calculer de trajet."""

    tracking = (False, "modèle de suivi absent")

    def test_b_borne_quand_meme_et_la_duree_s_ecrit_sans_trajet(self):
        self.assertFalse(self.fish.trackingAvailable)
        self.assertTrue(self._b())
        self._go(START_ABS + 9)
        states = []
        self.fish.grazingWorkflowChanged.connect(lambda: states.append(self.fish.followState))
        self.assertTrue(self._b())
        self.assertNotIn(fc.FOLLOW_COMPUTING, states)
        self.assertEqual(self.fish.followState, "")
        self.assertEqual(self._durations(), [("poisson", GRAZING, START_ABS, START_ABS + 9)])
        self.assertEqual(self._line(START_ABS)["state"], STATE_NO_TRACK)
        message = self.fish.grazingWorkflowMessage
        self.assertTrue(message.startswith(self.fish.trackingUnavailableText.rstrip(".")), message)
        self.assertIn("sans trajet", message)


class TouchesTest(_Base):
    """« Bouchée » sur M, I et O retirées, rien sans poisson."""

    def _shortcuts(self) -> dict:
        from src.annodb.models import EventType

        with session_scope() as db:
            return {row.key: (row.shortcut or "") for row in db.query(EventType)}

    def _set(self, key: str, shortcut):
        from src.annodb.models import EventType

        with session_scope() as db:
            row = db.query(EventType).filter(EventType.key == key).one()
            row.shortcut = shortcut
            event_types.ensure_builtin_types(db)

    def test_base_neuve_bouchee_sur_m(self):
        self.assertEqual(self._shortcuts()[BITE], event_types.BITE_SHORTCUT)
        self.assertEqual(event_types.BITE_SHORTCUT, "M")

    def test_base_existante_sans_touche_recoit_m(self):
        self._set(BITE, None)
        self.assertEqual(self._shortcuts()[BITE], "M")

    def test_touche_choisie_jamais_ecrasee(self):
        self._set(BITE, "X")
        self.assertEqual(self._shortcuts()[BITE], "X")

    def test_m_deja_prise_par_un_autre_type_reste_a_lui(self):
        self._set(BITE, None)
        with session_scope() as db:
            other = event_types.create_event_type(db, label="Morsure", scope="instant",
                                                  shortcut="M")
            other_key = other.key
            db.query(event_types.EventType).filter(
                event_types.EventType.key == BITE).one().shortcut = None
            event_types.ensure_builtin_types(db)
        shortcuts = self._shortcuts()
        self.assertEqual((shortcuts[BITE], shortcuts[other_key]), ("", "M"))

    def test_i_et_o_ne_sont_plus_des_gestes(self):
        for letter in ("I", "O"):
            self.assertFalse(self.data.handleEventKey(letter, False), letter)
        self.assertEqual(self.fish.followState, "")
        self.assertEqual(self._dump()["temporal_events"], [])

    def test_anciennes_cles_du_fichier_de_reglages_ignorees(self):
        from src.annodb import app_settings

        path = Path(os.environ["FISH_VISION_SETTINGS"])
        path.write_text(json.dumps({"event_duration_start_key": "K", "event_duration_end_key": "L",
                                    "fishial_min_refs": 4}), encoding="utf-8")
        loaded = app_settings.load_settings()
        self.assertEqual(loaded["fishial_min_refs"], 4)
        self.assertNotIn("event_duration_start_key", loaded)
        self.assertNotIn("event_duration_end_key", loaded)

    def test_aucune_lettre_ne_pose_rien_sans_poisson(self):
        self.data._clear_selected_row()
        before = self._dump()
        for letter in ("M", "B"):
            self.assertTrue(self.data.handleEventKey(letter, False))
            self.assertEqual(self.data.statusText, self.data.NO_FISH_TEXT)
        # La raison dite est la bonne, pas celle d'un cadre manquant.
        self.assertEqual(self.fish.statusText, self.data.NO_FISH_TEXT)
        self.assertNotEqual(self.fish.grazingWorkflowState, "error")
        self.assertEqual(self.fish.followState, "")
        self.assertEqual(self._dump(), before)


class TrajetEtTaxonomieTest(_Base):
    def test_etat_du_trajet_d_une_duree(self):
        frames = list(range(10, 21))
        self.assertEqual(trajectory_state(frames, 10, 20), (STATE_COMPLETE, 20))
        self.assertEqual(trajectory_state(frames, 10, 40), (STATE_PARTIAL, 20))
        self.assertEqual(trajectory_state(frames, 30, 40), (STATE_NO_TRACK, None))
        self.assertEqual(trajectory_state([], 10, 20), (STATE_NO_TRACK, None))
        # Un trou toléré ne coupe pas ; un trou plus large arrête le trajet.
        holed = [10, 11, 12, 15, 16, 20]
        self.assertEqual(trajectory_state(holed, 10, 20, max_gap=4), (STATE_COMPLETE, 20))
        self.assertEqual(trajectory_state(holed, 10, 20, max_gap=2), (STATE_PARTIAL, 12))

    def test_recherche_sur_les_trois_rangs(self):
        self.data.ensureTaxonomy()
        self.assertTrue(self.data.waitTaxonomy())
        options = self.data.taxonSearchOptions
        self.assertEqual({row["rank"] for row in options}, {0, 1, 2})
        self.assertIs(self.data.taxonSearchOptions, options, "liste refaite à chaque lecture")
        species = next(row for row in options if row["rank"] == 2 and " › " in row["path"])
        family = species["path"].split(" › ")[0]
        self.assertTrue(any(row["rank"] == 0 and family in row["label"] for row in options))
        self.assertNotIn("—", "".join(row["path"] for row in options))
        # Famille et genre se remplissent d'eux-mêmes au choix de l'espèce.
        self.data.chooseTaxonRank(2, species["label"])
        self.assertIn(family, self.data.editFamily)
        self.assertTrue(self.data.editGenus)


if __name__ == "__main__":
    unittest.main()
