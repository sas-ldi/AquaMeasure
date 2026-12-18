"""Cadres des poissons enregistrés après réouverture de la prise (retour terrain).

Un poisson enregistré n'avait de cadre à son image que tant que la vidéo
restait ouverte : les cadres manuels vivaient en mémoire. Rouvrir la prise
(bascule Prise 2 puis Prise 1, ou relance de l'application) le laissait au
registre sans rien à l'image, et le chercheur ne pouvait plus revoir sa mesure.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QObject, Signal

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
from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.fish_controller import FishController  # noqa: E402

# Décalage de synchro de la prise : image absolue = index de la frise + 2.
OFFSET = 2


class _Measure(QObject):
    frameIndexChanged = Signal()
    frameCountChanged = Signal()
    leftVideoChanged = Signal()
    rightVideoChanged = Signal()
    videoMetaChanged = Signal()
    playingChanged = Signal()
    framesUpdated = Signal()
    distanceMmChanged = Signal()

    def __init__(self, media: Path):
        super().__init__()
        self.leftVideo = str(media)
        self.rightVideo = ""
        self._frame_index = 1
        self.frameCount = 4
        self.frameWidth = 100
        self.frameHeight = 80
        self.playing = False
        self.distanceMm = 0.0

    @property
    def frameIndex(self) -> int:
        return self._frame_index

    @frameIndex.setter
    def frameIndex(self, value: int) -> None:
        if int(value) != self._frame_index:
            self._frame_index = int(value)
            self.frameIndexChanged.emit()

    def leftAbsFrameAt(self, timeline_index: int) -> int:
        return OFFSET + int(timeline_index)

    @property
    def leftAbsFrame(self) -> int:
        return self.leftAbsFrameAt(self._frame_index)

    def alignedIndexFromLeftAbs(self, absolute_index: int) -> int:
        return int(absolute_index) - OFFSET

    def clearPoints(self):
        self.distanceMm = 0.0

    def overlay_remap_active(self):
        return False

    def rectified_pair(self, _frame_index: int):
        return None, None, None, None

    def close(self):
        """Prise fermée (bascule vers une autre prise)."""
        self.leftVideo = ""
        self.frameCount = 0
        self.leftVideoChanged.emit()
        self.frameCountChanged.emit()

    def open(self, media: Path, frame_index: int = 0):
        """Prise rouverte : vidéo, puis frise prête (ordre de MeasureController)."""
        self.leftVideo = str(media)
        self.leftVideoChanged.emit()
        self.frameCount = 4
        self._frame_index = int(frame_index)
        self.frameCountChanged.emit()
        self.frameIndexChanged.emit()
        self.videoMetaChanged.emit()


class _ImmediateThread:
    def __init__(self, *, target, daemon: bool):
        self._target = target

    def start(self):
        self._target()


class SavedBoxesAfterReopenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="saved_boxes_reopen_")
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        self.db_path = tmp / "annotations.db"
        self._set_env("FISH_VISION_SETTINGS", str(tmp / "settings.json"))
        self._set_env("FISH_VISION_DB", str(self.db_path))
        self._set_env("AQUAMEASURE_STORAGE_CONFIG", str(tmp / "storage.json"))
        from src.annodb import storage_config

        storage_config.invalidate_cache()
        self.addCleanup(storage_config.invalidate_cache)
        init_db(self.db_path, seed=True)
        self.media = tmp / "prise1_gauche.avi"
        self.media.write_bytes(b"")
        self.other = tmp / "prise2_gauche.avi"
        self.other.write_bytes(b"")
        # Pas de modèle Fishial dans un test : le préchauffage est neutralisé.
        for name in ("warm_fishial",):
            patcher = patch.object(FishController, name, lambda *_a, **_k: None)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(FishController, "_classify_manual_box", lambda _s, box: box)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        from src.annodb import connection
        from src.controllers import data_controller

        # Bilan, référentiel et relectures de l'overlay se lisent en tâche de
        # fond : un fil encore en lecture garderait la base ouverte quand le
        # moteur est jeté (WinError 32 à l'effacement, déjà vu avant les
        # relectures hors du fil).
        self.assertTrue(data_controller.wait_for_workers(10.0))
        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    def _set_env(self, name: str, value: str):
        previous = os.environ.get(name)
        os.environ[name] = value

        def restore():
            if previous is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = previous

        self.addCleanup(restore)

    def _controllers(self, measure: _Measure):
        fish = FishController(measure)
        data = DataController(measure, fish)
        fish.set_data_controller(data)
        measure.leftVideoChanged.connect(data.loadSessionMetadata)
        data.loadSessionMetadata()
        return fish, data

    def _save_fish(self, measure, fish, data, box):
        import fish_annotate as fa

        fa.create_annotator("Test Réouverture")
        fish.addManualBox(*box)
        data.selectBoxExplicit(int(fish.lastBoxCount) - 1)
        with patch("src.controllers.data_controller.threading.Thread", _ImmediateThread):
            data.saveDraftObservation()
        rows = fa.list_observations(media_path=str(self.media))
        self.assertEqual(len(rows), 1, "le poisson doit être au registre")
        self.assertEqual(rows[0]["frame_index_abs"], OFFSET + 1)
        return rows[0]["ann_id"]

    def _boxes(self, fish) -> list[tuple]:
        return [
            (round(b["x1"]), round(b["y1"]), round(b["x2"]), round(b["y2"]))
            for b in fish.overlayBoxes
        ]

    def test_saved_box_comes_back_when_the_take_is_reopened(self):
        measure = _Measure(self.media)
        fish, data = self._controllers(measure)
        ann_id = self._save_fish(measure, fish, data, (10, 20, 60, 70))
        self.assertEqual(self._boxes(fish), [(10, 20, 60, 70)])

        # Bascule vers la prise 2, puis retour à la prise 1.
        measure.close()
        measure.open(self.other)
        data.refreshRegistry()
        self.assertEqual(self._boxes(fish), [], "aucun cadre de la prise 1 sur la prise 2")
        measure.close()
        measure.open(self.media, frame_index=0)
        data.refreshRegistry()
        self.assertEqual(self._boxes(fish), [], "le cadre reste à son image, pas ailleurs")
        measure.frameIndex = 1
        self.assertEqual(self._boxes(fish), [(10, 20, 60, 70)])
        self.assertEqual(fish.overlayBoxes[0]["savedAnnId"], ann_id)

        # Cliquer le cadre rouvre la ligne du registre, sans fiche qui la doublerait.
        data.clearSelection()
        data.selectBoxExplicit(0)
        self.assertEqual(data.selectedAnnId, ann_id)
        self.assertFalse(data.draftActive)

    def test_saved_box_comes_back_after_a_restart(self):
        measure = _Measure(self.media)
        fish, data = self._controllers(measure)
        ann_id = self._save_fish(measure, fish, data, (12, 22, 58, 68))

        # Relance : contrôleurs neufs, même base ; la frise arrive, puis le registre.
        measure2 = _Measure(self.media)
        fish2, data2 = self._controllers(measure2)
        measure2.open(self.media, frame_index=1)
        data2.refreshRegistry()
        self.assertEqual(self._boxes(fish2), [(12, 22, 58, 68)])
        self.assertEqual(fish2.overlayBoxes[0]["savedAnnId"], ann_id)
        # Passer à une autre image puis revenir ne double pas le cadre.
        measure2.frameIndex = 2
        measure2.frameIndex = 1
        data2.refreshRegistry()
        self.assertEqual(self._boxes(fish2), [(12, 22, 58, 68)])

    def test_detection_of_the_same_fish_and_deletion(self):
        import fish_annotate as fa

        measure = _Measure(self.media)
        fish, data = self._controllers(measure)
        ann_id = self._save_fish(measure, fish, data, (10, 20, 60, 70))
        measure.close()
        measure.open(self.media, frame_index=1)
        data.refreshRegistry()
        # La détection retrouve le même poisson : un seul cadre, celui du registre.
        fish._replace_last_boxes([{"x1": 10.5, "y1": 20.0, "x2": 60.0, "y2": 70.0,
                                   "track_id": 4, "cls_name": "fish", "conf": 0.8}])
        fish._publish_overlay()
        self.assertEqual(len(fish.overlayBoxes), 1)
        self.assertEqual(fish.overlayBoxes[0]["savedAnnId"], ann_id)
        # Poisson supprimé du registre : son cadre s'en va.
        fa.delete_observation(ann_id)
        data.refreshRegistry()
        self.assertEqual(self._boxes(fish), [])

    def test_just_saved_fish_carries_its_observation_without_reopening(self):
        # Le poisson qu'on vient d'enregistrer : son cadre porte tout de
        # suite l'observation (son numéro s'affiche), et le recliquer rouvre
        # sa fiche au lieu d'une fiche « Nouveau ».
        measure = _Measure(self.media)
        fish, data = self._controllers(measure)
        ann_id = self._save_fish(measure, fish, data, (10, 20, 60, 70))
        self.assertEqual(self._boxes(fish), [(10, 20, 60, 70)], "un seul cadre, pas de double")
        self.assertEqual(fish.overlayBoxes[0]["savedAnnId"], ann_id)
        data.clearSelection()
        data.selectBoxExplicit(0)
        self.assertEqual(data.selectedAnnId, ann_id)
        self.assertFalse(data.draftActive)
        # Un cadre IA devenu poisson : le cadre de l'observation le remplace.
        measure.frameIndex = 2
        fish._replace_last_boxes([{"x1": 30.0, "y1": 10.0, "x2": 80.0, "y2": 50.0,
                                   "track_id": 7, "cls_name": "fish", "conf": 0.8}])
        fish._publish_overlay()
        data.selectBoxExplicit(0)
        with patch("src.controllers.data_controller.threading.Thread", _ImmediateThread):
            data.saveDraftObservation()
        self.assertEqual(self._boxes(fish), [(30, 10, 80, 50)])
        second = fish.overlayBoxes[0]["savedAnnId"]
        self.assertTrue(second and second != ann_id)
        # Déplacé ensuite, il n'est pas reposé à son ancienne place.
        data.refreshRegistry()
        self.assertEqual(len(fish.overlayBoxes), 1)
        # Un second poisson presque au même endroit (l'un devant l'autre) :
        # son cadre porte sa propre observation, pas celle du premier.
        import fish_annotate as fa

        data.clearSelection()
        fish.addManualBox(31, 10, 81, 50)
        data.selectBoxExplicit(int(fish.lastBoxCount) - 1)
        self.assertTrue(data.draftActive)
        with patch("src.controllers.data_controller.threading.Thread", _ImmediateThread):
            data.saveDraftObservation()
        self.assertEqual(len(fa.list_observations(media_path=str(self.media))), 3)
        carried = [box["savedAnnId"] for box in fish.overlayBoxes]
        self.assertEqual(len(carried), 2)
        self.assertEqual(len(set(carried)), 2, carried)
        self.assertIn(second, carried)
        self.assertNotIn("", carried)

    def test_follow_starts_from_the_saved_box_after_leaving_and_coming_back(self):
        # R-DÉPART, cas 1 : sur l'image du poisson, son cadre d'enregistrement
        # amorce le suivi. Parti voir plus loin puis revenu aux flèches, le
        # cadre numéroté est à l'écran : le suivi ne répond pas « pas
        # encadré sur cette image ».
        measure = _Measure(self.media)
        fish, data = self._controllers(measure)
        ann_id = self._save_fish(measure, fish, data, (10, 20, 60, 70))
        self.assertEqual(data.selectedAnnId, ann_id)
        data.loadEventTypes()
        key = data.durationEventTypes[0]["key"]
        measure.frameIndex = 2
        self.assertEqual(self._boxes(fish), [])
        # Lot X (17/12 au soir) : sans cadre de ce poisson sur l'image, le
        # suivi s'ouvre quand même, sans amorce de trajet.
        self.assertTrue(fish.toggleFollow(key), fish.grazingWorkflowMessage)
        self.assertIsNone(fish._graze_seed_box, "aucun cadre de ce poisson sur cette image")
        fish.cancelGrazingAnalysis()
        self.assertEqual(fish.followState, "")
        measure.frameIndex = 1
        self.assertEqual(fish.overlayBoxes[0]["savedAnnId"], ann_id)
        self.assertTrue(fish.toggleFollow(key), fish.grazingWorkflowMessage)
        self.assertEqual((fish.followState, fish.followAnnId), ("ouvert", ann_id))
        seed = fish._graze_seed_box
        self.assertEqual((seed["x1"], seed["y1"], seed["x2"], seed["y2"]), (10, 20, 60, 70),
                         "son cadre d'enregistrement amorce le trajet")
        self.assertEqual(fish.followStartFrame, OFFSET + 1)
        fish.cancelGrazingAnalysis()
        self.assertEqual(fish.followState, "")

    def test_box_drawn_in_this_sitting_is_not_doubled_after_saving(self):
        measure = _Measure(self.media)
        fish, data = self._controllers(measure)
        self._save_fish(measure, fish, data, (10, 20, 60, 70))
        data.refreshRegistry()
        measure.frameIndex = 2
        measure.frameIndex = 1
        self.assertEqual(self._boxes(fish), [(10, 20, 60, 70)])


if __name__ == "__main__":
    unittest.main()
