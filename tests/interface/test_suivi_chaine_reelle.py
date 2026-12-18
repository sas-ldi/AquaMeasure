"""Suivi d'un poisson de bout en bout, sans faux (relecture du 07/12/2026,
revu au lot U du 17/12/2026 : un seul geste, plus d'attente de reprise).

Une petite vidéo de synthèse écrite sur disque (le poisson jaune de
`test_suivi_rapide`, qui disparaît à l'image 30), le vrai `FishController`,
le vrai `TrackingWorker` dans son fil, le vrai moteur de suivi, la vraie base
isolée. Seul le détecteur est celui des tests (il voit les pixels de la
fenêtre qu'on lui donne), et la disponibilité du suivi est posée.

- Suivre puis arrêter : la piste est écrite, rattachée au poisson du
  registre, puis passe dans le COCO-VID et le jeu broutage ;
- poisson perdu : le calcul s'arrête, la partie sûre est écrite et rattachée,
  la durée bornée aussi ; aucun cadre ne relance la piste ;
- « Abandonner » pendant le calcul : rien du passage ne reste, en base non
  plus ;
- fermeture de la fenêtre pendant le calcul : comme « Arrêter » ; sans
  poisson, rien n'est gardé ;
- échec du suivi en plein passage : comme « Arrêter », dit tel quel ;
- nouveau suivi puis « Abandonner » après un passage réussi : la piste déjà
  rattachée au poisson reste entière ;
- une seule sortie de passage : poisson perdu, lecture lancée, autre prise
  ouverte, échec d'écriture en base passent par elle comme la fin,
  « Arrêter », l'échec du suivi, la fermeture et « Abandonner » ; après
  chacune, aucune piste écrite par le passage ne reste sans poisson, et la
  durée bornée est écrite dès que la sortie garde et qu'un poisson la reçoit ;
- le menu « Interrompre l'analyse en cours » passe par la même sortie ;
- un suivi sur un poisson déjà suivi prolonge sa piste : les positions
  d'avant ne bougent pas, le calcul saute par-dessus, « Abandonner » ne
  retire que les ajouts.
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

from interface.test_measure_to_coco_journey import _MeasureStub  # noqa: E402
from interface.test_suivi_rapide import (  # noqa: E402
    HEIGHT,
    WIDTH,
    fish_box,
    pixel_detector,
    render,
)

import fish_track  # noqa: E402

from src.annodb.connection import init_db, session_scope  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.fish_controller import FishController  # noqa: E402

FRAMES = 46
FISH_GONE_AFTER = 30
# `_MeasureStub` : image absolue = index de la frise + 2.
ABS_SHIFT = 2
START_ABS = 3
FPS = 10.0


class _Measure(_MeasureStub):
    """La frise de test, avec ce que le vrai suivi demande en plus."""

    def __init__(self, media: Path):
        super().__init__(media)
        self.frameCount = FRAMES - ABS_SHIFT
        self.frameWidth, self.frameHeight = WIDTH, HEIGHT

    def left_rectifier(self):
        return None

    def seekFromLeftAbsFrame(self, absolute_index: int):
        self.frameIndex = int(absolute_index) - ABS_SHIFT
        self.frameIndexChanged.emit()

    def togglePlay(self):
        self.playing = not self.playing


class RealFollowChainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="am_suivi_reel_", ignore_cleanup_errors=True)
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

        self.ann_id = fa.add_observation(
            str(self.media), START_ABS, fish_box(START_ABS), source="manual",
            measurement_mm=180.0, frame_ref="absolute",
        )["ann_id"]
        self.measure = _Measure(self.media)
        self.fish = FishController(self.measure)
        # Ce module joue le suivi, pas la détection automatique : sans quoi
        # chaque image posée lance le vrai détecteur dans un fil branché sur
        # une lambda qui retient le contrôleur, et ce fil peut finir après le
        # test, contrôleur détruit (accès mémoire invalide, une fois sur trois).
        self.fish._fish_ia = False
        self.data = DataController(self.measure, self.fish)
        self.fish.set_data_controller(self.data)
        self.data.loadEventTypes()
        self.data.refreshRegistry()
        row = next(i for i in range(self.data.registry.rowCount())
                   if self.data.registry.row_at(i).get("ann_id") == self.ann_id)
        self.data.focusRegistryRow(row)
        self.assertTrue(self.fish.focusBox["valid"])

        probe = patch.object(FishController, "_probe_tracking", return_value=(True, ""))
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

    # -- parcours ------------------------------------------------------------

    def _wait(self, predicate, what: str, timeout: float = 60.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail(f"{what} : {self.fish.grazingWorkflowState} / {self.fish.grazingWorkflowMessage}")

    def _follow(self, end_abs: int, behavior: str = "grazing", detector=None) -> None:
        """Le geste sur le poisson du registre, puis le même à `end_abs`."""
        self.measure.frameIndex = START_ABS - ABS_SHIFT
        self.assertTrue(self.fish.toggleFollow(behavior), self.fish.grazingWorkflowMessage)
        self.assertEqual(self.fish.grazingWorkflowState, "marked")
        self.fish._init_tracker()
        self.assertIsNotNone(self.fish._tracker, self.fish.tracking_unavailable_message())
        self.fish._tracker._follow_detect = detector or pixel_detector
        self.measure.frameIndex = end_abs - ABS_SHIFT
        self.assertTrue(self.fish.toggleFollow(behavior), self.fish.statusText)

    @staticmethod
    def _gated_detector(gate: threading.Event, at: int = 4):
        """Le détecteur des tests, retenu à son appel `at` jusqu'à `gate`."""
        calls = []

        def detect(roi):
            calls.append(1)
            if len(calls) == at:
                gate.wait(10)
            return pixel_detector(roi)

        return detect

    def _computing(self, end_abs: int = FISH_GONE_AFTER - 5) -> threading.Event:
        """Un calcul en cours, des images sûres déjà gardées, le fil retenu
        sur une image. Rend ce qui le relâche."""
        gate = threading.Event()
        self._follow(end_abs, detector=self._gated_detector(gate))
        self._wait(lambda: self.fish._tracker.cached_boxes(START_ABS + 1), "images sûres")
        self.assertEqual(self.fish.followState, "calcul")
        return gate

    @staticmethod
    def _release_soon(gate: threading.Event) -> None:
        """Le fil lâche son image peu après la demande d'arrêt."""
        threading.Timer(0.2, gate.set).start()

    def _lost(self) -> None:
        """Le poisson disparaît en plein calcul : le passage se clôt seul."""
        self._follow(FISH_GONE_AFTER + 10)
        self._wait(lambda: not self.fish.followState, "perte attendue")
        self.assertFalse(self.fish.assistWaiting)
        self.assertTrue(self.fish.grazingWorkflowMessage.startswith("Poisson perdu à "),
                        self.fish.grazingWorkflowMessage)

    def _durations(self) -> list[tuple]:
        """Durées en base, sur piste ou sur poisson : (table, début, fin)."""
        from src.annodb.fish_events import FishEvent, ensure_table
        from src.annodb.models import TemporalEvent

        with session_scope() as db:
            ensure_table(db)
            return sorted(
                [("piste", e.frame_start, e.frame_end) for e in db.query(TemporalEvent)]
                + [("poisson", e.frame_start, e.frame_end) for e in db.query(FishEvent)])

    def _samples(self) -> dict[str, list[int]]:
        from src.annodb.models import Track, TrackSample

        with session_scope() as db:
            return {
                track.id: sorted(s.frame_index for s in db.query(TrackSample)
                                 .filter(TrackSample.track_id == track.id))
                for track in db.query(Track)
            }

    def _fish_track(self):
        import fish_annotate as fa

        return fa.list_observations(ann_id=self.ann_id)[0]["track_id"]

    # -- tests ---------------------------------------------------------------

    def test_suivi_ecrit_rattache_puis_coco_vid_et_jeu_broutage(self):
        end = FISH_GONE_AFTER - 5
        self._follow(end, behavior="grazing")
        self._wait(lambda: self.fish.grazingWorkflowState == "success", "suivi au bout")
        self._wait(lambda: self.fish._tracker.flush_now(), "écriture")

        track = self._fish_track()
        self.assertTrue(track, "piste non rattachée au poisson du registre")
        samples = self._samples()
        self.assertEqual(samples[track], list(range(START_ABS, end + 1)))

        from src.annodb import export_grazing as eg
        from src.annodb.models import SpatialAnnotation

        with session_scope() as db:
            media_id = db.get(SpatialAnnotation, self.ann_id).media_id
            out = self.root / "paquet"
            out.mkdir()
            built = eg.build_package(
                db, out, media_ids=[media_id], ratios={"train": .7, "val": .15, "test": .15},
                seed=42, dataset_name="suivi-reel", dataset_version="1.0.0",
            )
        segments = [json.loads(line) for line in
                    (out / "segments.jsonl").read_text(encoding="utf-8").splitlines() if line]
        grazing = [r for r in segments if r["etiquette"] == "grazing"]
        self.assertEqual(len(grazing), 1, segments)
        self.assertEqual(grazing[0]["piste_db"], track)
        self.assertEqual((grazing[0]["image_debut"], grazing[0]["image_fin"]), (START_ABS, end))
        self.assertTrue(grazing[0]["images"], "exemple de broutage sans image")
        self.assertEqual(built.summary["images"]["removed_unreadable"], 0)

        coco_files = list(out.rglob("coco_vid.json"))
        self.assertEqual(len(coco_files), 1)
        coco = json.loads(coco_files[0].read_text(encoding="utf-8"))
        self.assertEqual(len(coco["tracks"]), 1)
        frames = sorted(img["frame_id"] for img in coco["images"])
        self.assertTrue(frames, "aucune image de piste dans le COCO-VID")
        self.assertGreaterEqual(min(frames), START_ABS)
        self.assertLessEqual(max(frames), end)
        for ann in coco["annotations"]:
            image = next(i for i in coco["images"] if i["id"] == ann["image_id"])
            x, y, w, h = ann["bbox"]
            box = {"x1": x, "y1": y, "x2": x + w, "y2": y + h}
            self.assertGreater(fish_track.box_iou(box, fish_box(image["frame_id"])), 0.6,
                               image["frame_id"])

    def test_poisson_perdu_ecrit_et_rattache_la_partie_sure(self):
        self._lost()

        self.assertEqual(self.fish.grazingWorkflowState, "warning", self.fish.grazingWorkflowMessage)
        track = self._fish_track()
        self.assertTrue(track)
        kept = self._samples()[track]
        self.assertEqual(kept, list(range(START_ABS, kept[-1] + 1)))
        self.assertLessEqual(kept[-1], FISH_GONE_AFTER)
        self.assertGreater(len(kept), 15)
        self.assertEqual(self._durations(), [("piste", START_ABS, FISH_GONE_AFTER + 10)])
        message = self.fish.grazingWorkflowMessage
        self.assertIn(f"Partie sûre gardée : Broutage · images {START_ABS}–{kept[-1]}", message)
        self.assertIn(f"suivi arrêté avant l'image {FISH_GONE_AFTER + 10}", message)

    def test_aucun_cadre_ne_relance_la_piste_apres_une_perte(self):
        # Lot U (DP2) : la reprise au clic sur un cadre a disparu (elle était
        # tenue ici par quatre tests de reprise, remplacés par celui-ci).
        self._lost()
        before = self._samples()
        self.measure.seekFromLeftAbsFrame(START_ABS + 10)
        self.fish._replace_last_boxes(
            list(self.fish._tracker.cached_boxes(START_ABS + 10) or []))
        self.assertTrue(self.fish._combined_boxes(), "aucun cadre à cliquer")
        self.assertFalse(self.fish.resumeAssistFromBox(0))
        self.fish.setSelectedFishIndex(0)
        self.app.processEvents()
        self.assertFalse(self.fish.trackFollowActive)
        self.assertFalse(self.fish.busy)
        self._wait(lambda: self.fish._tracker.flush_now(), "écriture")
        self.assertEqual(self._samples(), before)

    def test_image_illisible_dite_telle_quelle(self):
        # Relecture : la phrase du suivi (« Image illisible à … ») était
        # remplacée par « Suivi perdu à l'image N ».
        self.measure.frameIndex = START_ABS - ABS_SHIFT
        self.assertTrue(self.fish.toggleFollow("grazing"))
        self.fish._init_tracker()
        self.fish._tracker._follow_detect = pixel_detector
        self.fish._tracker._read_frame = lambda frame, generation=0: None
        self.measure.frameIndex = FISH_GONE_AFTER - ABS_SHIFT
        self.assertTrue(self.fish.toggleFollow("grazing"))
        self._wait(lambda: not self.fish.followState, "image illisible")
        message = self.fish.grazingWorkflowMessage
        self.assertTrue(message.startswith("Image illisible à "), message)
        # Rien de suivi : la durée bornée reste, et la phrase le dit.
        self.assertTrue(message.endswith(
            f"Broutage · images {START_ABS}–{FISH_GONE_AFTER} · sans trajet."), message)
        self.assertEqual(self._durations(), [("poisson", START_ABS, FISH_GONE_AFTER)])

    def test_abandonner_pendant_le_calcul_ne_laisse_rien_en_base(self):
        gate = self._computing()
        self._release_soon(gate)
        self.fish.cancelGrazingAnalysis()
        self._wait(lambda: self.fish._tracker.flush_now(), "écriture")

        self.assertEqual(self.fish.grazingWorkflowState, "idle")
        self.assertEqual(self.fish.grazingWorkflowMessage, "Suivi abandonné : rien n'est gardé.")
        self.assertIsNone(self._fish_track())
        self.assertEqual(self._samples(), {}, "une piste du passage abandonné est restée en base")
        self.assertEqual(self._durations(), [])
        self.assertEqual(self.fish.lastBoxCount, 0)
        self.assertEqual(self.fish._tracker._frame_tracks, {})

    def test_fermeture_pendant_le_suivi_rattache_la_partie_sure(self):
        gate = self._computing()
        self._release_soon(gate)
        self.fish.shutdown()
        self._settle()

        track = self._fish_track()
        self.assertTrue(track, "partie sûre écrite sans poisson à la fermeture")
        samples = self._samples()
        self.assertEqual(list(samples), [track])
        self.assertEqual(samples[track], list(range(START_ABS, samples[track][-1] + 1)))
        self.assertGreater(len(samples[track]), 1)
        self.assertEqual(self._durations(), [("piste", START_ABS, FISH_GONE_AFTER - 5)])

    def test_fermeture_sans_poisson_ne_laisse_rien(self):
        import fish_annotate as fa

        gate = self._computing()
        fa.delete_observation(self.ann_id)
        self._release_soon(gate)
        self.fish.shutdown()
        self._settle()

        self.assertEqual(self._samples(), {}, "piste rattachée à aucun poisson gardée")
        self.assertEqual(self._durations(), [])


    # -- contre-relecture du 07/12 -------------------------------------------

    def _passage_reussi(self) -> tuple[str, list[int]]:
        """Un passage va jusqu'à « Fin » et se rattache au poisson."""
        end = FISH_GONE_AFTER - 10
        self._follow(end, behavior="grazing")
        self._wait(lambda: self.fish.grazingWorkflowState == "success", "suivi au bout")
        self._wait(lambda: self.fish._tracker.flush_now(), "écriture")
        track = self._fish_track()
        self.assertTrue(track)
        samples = self._samples()[track]
        self.assertEqual(samples, list(range(START_ABS, end + 1)))
        self.data.refreshRegistry()
        row = next(i for i in range(self.data.registry.rowCount())
                   if self.data.registry.row_at(i).get("ann_id") == self.ann_id)
        self.data.focusRegistryRow(row)
        return track, samples

    def _abandonner_garde_la_piste(self, start_abs: int) -> None:
        track, samples = self._passage_reussi()
        durations = self._durations()
        self.measure.frameIndex = start_abs - ABS_SHIFT
        self.measure.frameIndexChanged.emit()
        if start_abs == START_ABS:
            self.data.focusSelectedObservation()
        self.assertTrue(self.fish.toggleFollow("grazing"), self.fish.grazingWorkflowMessage)
        self.assertEqual(self.fish.grazingWorkflowState, "marked")
        self.fish.cancelGrazingAnalysis()
        self._wait(lambda: self.fish._tracker.flush_now(), "écriture")
        self.assertEqual(self._fish_track(), track)
        self.assertEqual(self._samples().get(track), samples,
                         "« Abandonner » a vidé la piste d'un passage précédent")
        self.assertEqual(self._durations(), durations)
        # Le poisson a déjà sa piste : un nouveau suivi la prolonge,
        # « Abandonner » dit qu'elle reste telle quelle.
        self.assertEqual(self.fish.grazingWorkflowMessage,
                         f"Suivi abandonné : le suivi existant (images {samples[0]}–"
                         f"{samples[-1]}) reste tel quel.")

    def test_debut_sur_son_image_puis_abandonner_garde_le_passage_precedent(self):
        self._abandonner_garde_la_piste(START_ABS)

    def test_debut_sur_son_trajet_puis_abandonner_garde_le_passage_precedent(self):
        # Parti de la position de son trajet, ailleurs que sur son image.
        self._abandonner_garde_la_piste(START_ABS + 2)

    @staticmethod
    def _failing_detector(after: int, gate: threading.Event | None = None):
        """Le détecteur des tests, qui plante à partir de son appel `after`."""
        calls = []

        def detect(roi):
            calls.append(1)
            if len(calls) > after:
                if gate is not None:
                    gate.wait(10)
                raise RuntimeError("moteur en panne")
            return pixel_detector(roi)

        return detect

    def test_echec_en_plein_passage_rattache_la_partie_sure_et_le_dit(self):
        self._follow(FISH_GONE_AFTER - 5, detector=self._failing_detector(3))
        self._wait(lambda: self.fish.grazingWorkflowState not in ("tracking", "marked"), "échec")

        self.assertEqual(self.fish.grazingWorkflowState, "warning")
        track = self._fish_track()
        self.assertTrue(track, "partie sûre laissée dans une piste orpheline")
        samples = self._samples()
        self.assertEqual(list(samples), [track])
        kept = samples[track]
        self.assertEqual(kept, list(range(START_ABS, kept[-1] + 1)))
        self.assertGreater(len(kept), 1)
        message = self.fish.grazingWorkflowMessage
        self.assertTrue(message.startswith(
            f"Suivi impossible : moteur en panne. Partie sûre gardée : Broutage · images "
            f"{START_ABS}–{kept[-1]} · piste #"), message)
        self.assertNotIn("—", message)

    def test_echec_en_plein_passage_sans_poisson_ne_laisse_rien(self):
        import fish_annotate as fa

        gate = threading.Event()
        self._follow(FISH_GONE_AFTER - 5, detector=self._failing_detector(3, gate))
        self._wait(lambda: self.fish._tracker.cached_boxes(START_ABS + 1), "premières images sûres")
        fa.delete_observation(self.ann_id)
        gate.set()
        self._wait(lambda: self.fish.grazingWorkflowState not in ("tracking", "marked"), "échec")
        self._wait(lambda: self.fish._tracker.flush_now(), "écriture")

        self.assertEqual(self.fish.grazingWorkflowState, "error")
        self.assertEqual(self.fish.grazingWorkflowMessage,
                         "Suivi impossible : moteur en panne. Piste non rattachée au poisson. "
                         "Le poisson du registre n'a pas pu être rattaché à cette piste. "
                         "Rien n'a été gardé.")
        self.assertEqual(self._samples(), {}, "piste rattachée à aucun poisson gardée")


    # -- une seule sortie de passage (contre-relecture de bf6c427) -----------

    def _orphans(self) -> list[str]:
        """Pistes écrites en base qu'aucun poisson du registre ne porte."""
        from src.annodb.models import SpatialAnnotation

        with session_scope() as db:
            owned = {a.track_id for a in db.query(SpatialAnnotation) if a.track_id}
        return sorted(t for t, frames in self._samples().items() if frames and t not in owned)

    def _settle(self) -> None:
        """Attend que le fil ait tout écrit ou retiré (ou se soit arrêté)."""
        tracker = self.fish._tracker
        if tracker is None:
            return
        if tracker.isRunning() and not tracker._stop.is_set():
            self._wait(lambda: tracker.flush_now(), "écriture")
        else:
            self.assertTrue(tracker.wait(10000), "fil du suivi jamais arrêté")

    def _play(self) -> None:
        self.measure.playing = True
        self.measure.playingChanged.emit()
        self.measure.playing = False
        self.measure.playingChanged.emit()

    def _other_take(self) -> None:
        self.fish.warm_fishial = lambda *a, **k: None
        self.fish._on_videos_changed()

    def _write_failure(self) -> threading.Event:
        """La base refuse d'écrire pendant le calcul. Rend l'interrupteur
        qui la rouvre."""
        self.measure.frameIndex = START_ABS - ABS_SHIFT
        self.assertTrue(self.fish.toggleFollow("grazing"))
        self.fish._init_tracker()
        tracker = self.fish._tracker
        tracker._follow_detect = pixel_detector
        real_write = tracker._write_rows
        disk_full = threading.Event()
        disk_full.set()

        def write(rows):
            if rows and disk_full.is_set():
                raise OSError("disque plein")
            return real_write(rows)

        tracker._write_rows = write
        self.measure.frameIndex = FISH_GONE_AFTER - 5 - ABS_SHIFT
        self.assertTrue(self.fish.toggleFollow("grazing"))
        self._wait(lambda: self.fish.grazingWorkflowState not in ("tracking", "marked"),
                   "échec d'écriture")
        return disk_full

    def test_lecture_pendant_le_calcul_rattache_la_partie_sure(self):
        # Relecture (repro_play.py) : « Analyse annulée par la lecture. »
        # laissait 25 positions en base sans poisson.
        gate = self._computing()
        self._release_soon(gate)
        self._play()
        self._settle()

        self.assertFalse(self.fish.trackFollowActive)
        self.assertEqual(self.fish.grazingWorkflowState, "warning")
        track = self._fish_track()
        self.assertTrue(track, "partie sûre laissée sans poisson par la lecture")
        kept = self._samples()[track]
        self.assertEqual(kept, list(range(START_ABS, kept[-1] + 1)))
        self.assertTrue(self.fish.grazingWorkflowMessage.startswith(
            f"Lecture lancée. Partie sûre gardée : Broutage · images {START_ABS}–{kept[-1]}"),
            self.fish.grazingWorkflowMessage)
        self.assertEqual(self._orphans(), [])

    def test_autre_prise_pendant_le_calcul_clot_le_passage(self):
        # Relecture (repro_video.py) : le fil s'arrêtait sans clore le
        # passage, et « Annuler » disait « aucune piste enregistrée » sur 25
        # positions restées sans poisson.
        gate = self._computing()
        self._release_soon(gate)
        self._other_take()
        self._settle()

        self.assertFalse(self.fish.trackFollowActive)
        track = self._fish_track()
        self.assertTrue(track, "partie sûre laissée sans poisson par l'autre prise")
        kept = self._samples()[track]
        self.assertTrue(self.fish.grazingWorkflowMessage.startswith(
            f"Autre prise ouverte. Partie sûre gardée : Broutage · images {START_ABS}–{kept[-1]}"),
            self.fish.grazingWorkflowMessage)
        durations = self._durations()
        self.fish.cancelGrazingAnalysis()
        self.assertEqual(self._samples().get(track), kept, "« Abandonner » a touché un passage clos")
        self.assertEqual(self._durations(), durations)
        self.assertEqual(self._orphans(), [])

    def test_ecriture_impossible_retire_le_passage_et_le_dit(self):
        disk_full = self._write_failure()

        self.assertEqual(self.fish.grazingWorkflowState, "error")
        self.assertEqual(self.fish.grazingWorkflowMessage,
                         "Écriture en base impossible : disque plein. Rien n'a été gardé.")
        self._settle()
        self.assertEqual(self._samples(), {}, "ce que le passage avait écrit est resté")
        # La base revient : les écritures abandonnées ne reviennent jamais.
        disk_full.clear()
        self._settle()
        self.assertEqual(self._samples(), {}, "lignes en attente réécrites plus tard")
        self.assertIsNone(self._fish_track())

    # -- contre-relecture de daf8b05 ------------------------------------------

    def test_menu_interrompre_pendant_un_passage_rattache_la_partie_sure(self):
        # Relecture (repro_interrompre.py) : le menu arrêtait le fil sans clore
        # le passage ; « en cours » restait affiché et la partie sûre partait
        # à l'export sans poisson.
        gate = self._computing()
        self._release_soon(gate)
        self.fish.cancelTracking()
        self._settle()

        self.assertFalse(self.fish.trackFollowActive)
        self.assertFalse(self.fish.busy)
        self.assertFalse(self.fish.assistActive)
        self.assertEqual(self.fish.grazingWorkflowState, "warning")
        track = self._fish_track()
        self.assertTrue(track, "partie sûre laissée sans poisson par le menu")
        kept = self._samples()[track]
        self.assertEqual(kept, list(range(START_ABS, kept[-1] + 1)))
        self.assertTrue(self.fish.grazingWorkflowMessage.startswith(
            f"Analyse interrompue. Partie sûre gardée : Broutage · images {START_ABS}–{kept[-1]}"),
            self.fish.grazingWorkflowMessage)
        self.assertEqual(self._orphans(), [])

    def test_fil_de_detection_ne_retient_pas_le_controleur(self):
        # Relecture : les lambdas du fil de détection retenaient le contrôleur,
        # appelé ensuite détruit (accès mémoire invalide).
        import shiboken6

        calls = []
        self.fish._probe_slot = lambda *args: calls.append(args)
        slot = self.fish._weak_slot("_probe_slot", 1, "image")
        slot("cadres", "pixels")
        self.assertEqual(calls, [("cadres", "image")])

        def holds(obj, depth=3):
            """`obj` retient-il le contrôleur (fermetures, défauts, tuples) ?"""
            if obj is self.fish:
                return True
            if depth == 0:
                return False
            inner = list(obj) if isinstance(obj, (tuple, list)) else []
            if callable(obj) and hasattr(obj, "__closure__"):
                inner += [cell.cell_contents for cell in obj.__closure__ or ()]
                inner += list(obj.__defaults__ or ())
            return any(holds(item, depth - 1) for item in inner)

        self.assertFalse(holds(slot), "contrôleur retenu par le fil de détection")

        other = FishController(self.measure)
        late = other._weak_slot("_set_status", 0, "détection finie")
        shiboken6.delete(other)
        self.assertIsNone(late())

    def _rows(self, track: str) -> dict[int, tuple]:
        """Positions de la piste en base, valeurs comprises."""
        from src.annodb.models import TrackSample

        with session_scope() as db:
            return {s.frame_index: (s.cx, s.cy, s.bbox_json, s.origin)
                    for s in db.query(TrackSample).filter(TrackSample.track_id == track)}

    def _prolong(self, end_abs: int, detector=None) -> tuple[str, dict[int, tuple]]:
        """Un passage réussi (images 3 à 20), puis un suivi du même poisson
        de son image à `end_abs` : le calcul saute par-dessus la piste
        existante et repart de sa dernière image (lot U, DP7). Rend la piste
        et ses positions d'avant."""
        track, samples = self._passage_reussi()
        before = self._rows(track)
        self.assertEqual(sorted(before), samples)
        self._follow(end_abs, detector=detector)
        # Le fil connaît les cadres posés par la personne et la position
        # gardée de chaque image, relus en base par le contrôleur.
        worker, external = self.fish._tracker, int(self.fish._assist_track_external_id)
        self._wait(lambda: worker._protected_boxes.get(external), "protection")
        self.assertEqual(sorted(worker._protected_keyframes[external]),
                         sorted(f for f, row in before.items() if row[3] == "keyframe"))
        self.assertEqual(sorted(worker._protected_boxes[external]), sorted(before))
        return track, before

    def _check_prolonged(self, track: str, before: dict[int, tuple], keeps: bool) -> list[int]:
        """Invariant du prolongement : une seule piste, au poisson ; positions
        d'avant identiques ; ajouts gardés seulement si la sortie garde."""
        self._settle()
        message = self.fish.grazingWorkflowMessage
        self.assertFalse(self.fish.trackFollowActive)
        self.assertEqual(self._fish_track(), track, message)
        self.assertEqual(list(self._samples()), [track], message)
        self.assertEqual(self._orphans(), [], message)
        rows = self._rows(track)
        self.assertEqual({f: rows.get(f) for f in before}, before, "position d'avant réécrite")
        added = sorted(set(rows) - set(before))
        if keeps:
            self.assertTrue(added, message)
            self.assertEqual(added, list(range(max(before) + 1, added[-1] + 1)))
        else:
            self.assertEqual(added, [], message)
        self.assertNotIn("—", message)
        return added

    def test_suivi_sur_un_poisson_deja_suivi_prolonge_sa_piste(self):
        # Relecture (repro_conflit.py) : tout le passage était calculé puis
        # jeté à la fin (« appartient déjà à une autre piste… Rien n'a été
        # gardé. »).
        end = FISH_GONE_AFTER - 5
        track, before = self._prolong(end)
        self._wait(lambda: self.fish.grazingWorkflowState == "success", "prolongement au bout")

        added = self._check_prolonged(track, before, keeps=True)
        self.assertEqual(added[-1], end)
        self.assertEqual(self.fish.grazingWorkflowMessage,
                         f"Broutage · suivi prolongé, images {START_ABS}–{end} · piste #"
                         f"{self.fish._assist_track_external_id}")
        self.assertEqual(self._durations(), [("piste", START_ABS, FISH_GONE_AFTER - 10),
                                             ("piste", START_ABS, end)])

    def test_prolongement_arrete_sans_ajout_garde_la_duree_et_le_dit(self):
        # Le fil est retenu sur sa première image neuve : rien n'est ajouté.
        gate = threading.Event()
        end = FISH_GONE_AFTER - 5
        track, before = self._prolong(end, detector=self._gated_detector(gate, at=1))
        self._wait(lambda: self.fish._assist_cursor >= max(before), "saut du tronçon")
        self._release_soon(gate)
        self.fish.stopAssistedTracking()

        self._check_prolonged(track, before, keeps=False)
        self.assertEqual(self.fish.grazingWorkflowState, "warning")
        self.assertEqual(self.fish.grazingWorkflowMessage,
                         f"Broutage · images {START_ABS}–{end} · rien n'a été ajouté au suivi "
                         f"existant (images {min(before)}–{max(before)}).")
        self.assertEqual(self._durations(), [("piste", START_ABS, FISH_GONE_AFTER - 10),
                                             ("piste", START_ABS, end)])

    def _prolong_exit(self, name: str) -> None:
        gate = threading.Event()
        detector = {"echec": self._failing_detector(1), "perte": None}.get(
            name, self._gated_detector(gate))
        track, before = self._prolong(FISH_GONE_AFTER + 10, detector=detector)
        if name in ("echec", "perte"):
            self._wait(lambda: self.fish.grazingWorkflowState not in ("tracking", "marked"), name)
        else:
            self._wait(lambda: self.fish._tracker.cached_boxes(max(before) + 1), "ajouts")
            self._release_soon(gate)
            if name == "arreter":
                self.fish.stopAssistedTracking()
            else:
                self.fish.cancelGrazingAnalysis()
        added = self._check_prolonged(track, before, keeps=name != "abandonner")
        message = self.fish.grazingWorkflowMessage
        span = f"images {min(before)}–{added[-1] if added else max(before)}"
        if name == "abandonner":
            self.assertEqual(self.fish.grazingWorkflowState, "idle")
            self.assertEqual(message, f"Suivi abandonné : le suivi existant (images "
                                      f"{min(before)}–{max(before)}) reste tel quel.")
            self.assertEqual(len(self._durations()), 1)
            return
        self.assertEqual(len(self._durations()), 2, "durée bornée non écrite")
        if name == "arreter":
            self.assertEqual(self.fish.grazingWorkflowState, "success", message)
            self.assertTrue(message.startswith(f"Broutage · suivi prolongé, {span}"), message)
        else:
            cause = "Suivi impossible : moteur en panne" if name == "echec" else "Poisson perdu à "
            self.assertEqual(self.fish.grazingWorkflowState, "warning", message)
            self.assertTrue(message.startswith(cause), message)
            self.assertIn(f"Partie sûre gardée : Broutage · suivi prolongé, {span}", message)

    # Chaque sortie, puis l'invariant. `keeps` : la partie sûre peut rester.
    _EXITS = {
        "fin": True, "perte": True, "arreter": True, "echec": True, "lecture": True,
        "prise": True, "fermeture": True, "interrompre": True, "abandonner": False,
        "ecriture": False,
    }
    # Sorties d'un suivi prolongé, poisson présent.
    _PROLONG_EXITS = ("abandonner", "arreter", "echec", "perte")

    def _run_exit(self, name: str, with_fish: bool) -> None:
        import fish_annotate as fa

        def drop_fish():
            if not with_fish:
                fa.delete_observation(self.ann_id)

        if name == "ecriture":
            disk_full = self._write_failure()
            drop_fish()
            disk_full.clear()
            return
        if name in ("fin", "echec", "perte"):
            gate = threading.Event()
            detector = (self._failing_detector(3, gate) if name == "echec"
                        else self._gated_detector(gate))
            self._follow(FISH_GONE_AFTER + (10 if name == "perte" else -5), detector=detector)
            self._wait(lambda: self.fish._tracker.cached_boxes(START_ABS + 1), "images sûres")
            drop_fish()
            gate.set()
            self._wait(lambda: self.fish.grazingWorkflowState not in ("tracking", "marked"),
                       f"sortie {name}")
            return
        gate = self._computing()
        drop_fish()
        self._release_soon(gate)
        if name == "arreter":
            self.fish.stopAssistedTracking()
        elif name == "lecture":
            self._play()
        elif name == "prise":
            self._other_take()
        elif name == "fermeture":
            self.fish.shutdown()
        elif name == "interrompre":
            self.fish.cancelTracking()
        elif name == "abandonner":
            self.fish.cancelGrazingAnalysis()

    def _check_invariant(self, name: str, with_fish: bool) -> None:
        """Invariant : après n'importe quelle sortie, aucune piste écrite par
        le passage ne reste sans poisson ; la partie sûre reste seulement si
        la sortie la garde et qu'un poisson la reçoit, et la durée bornée
        est alors écrite, une seule fois."""
        self._run_exit(name, with_fish)
        self._settle()
        message = self.fish.grazingWorkflowMessage
        self.assertFalse(self.fish.trackFollowActive)
        self.assertEqual(self._orphans(), [], message)
        if self._EXITS[name] and with_fish:
            self.assertTrue(self._fish_track(), message)
            self.assertEqual(len(self._durations()), 1, message)
        else:
            self.assertEqual(self._samples(), {}, message)
            self.assertEqual(self._durations(), [], message)
        self.assertTrue(message)
        self.assertNotIn("—", message)


def _invariant_test(name: str, with_fish: bool):
    def test(self):
        self._check_invariant(name, with_fish)
    return test


# Un test par sortie et par cas (poisson présent ou supprimé), chacun sur une
# base et un contrôleur neufs.
for _name in RealFollowChainTest._EXITS:
    for _with_fish in (True, False):
        setattr(RealFollowChainTest,
                f"test_invariant_{_name}_{'avec' if _with_fish else 'sans'}_poisson",
                _invariant_test(_name, _with_fish))


def _prolong_test(name: str):
    def test(self):
        self._prolong_exit(name)
    return test


for _name in RealFollowChainTest._PROLONG_EXITS:
    setattr(RealFollowChainTest, f"test_invariant_prolongement_{_name}",
            _prolong_test(_name))


if __name__ == "__main__":
    unittest.main()
