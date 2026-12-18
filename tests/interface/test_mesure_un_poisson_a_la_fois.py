"""Un poisson à la fois (recette de bout en bout du 29/11/2026, sur cf6143b).

Faits : on encadre le poisson 2 alors que la fiche du poisson 1 n'est pas
enregistrée (4 points posés, espèce choisie). La fiche 1 disparaît sans un
mot ; la fiche 2 hérite de ses points et affiche « 92 926,3 mm, calculée sur
vos points » alors qu'elle enregistre 0 ; les 4 clics du poisson 2 sont
ignorés ; il part « non mesuré ».

Règles :
(a) les points appartiennent à UN poisson : changer de poisson les retire ;
    posés sans poisson ouvert, ils vont au poisson qu'on encadre ensuite ;
(b) une fiche non enregistrée qui porte un travail n'est jamais jetée en
    silence : elle demande « Enregistrer / Abandonner / Annuler », et le
    geste qui attendait reprend après le choix ;
(c) la longueur de la fiche est celle des points du poisson ouvert.

Chaque ordre de gestes est joué : cadre puis points, points puis cadre,
registre pendant un brouillon, autre image ou lecture, autre prise, Échap.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for candidate in (APP_ROOT, Path(__file__).resolve().parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import test_measure_to_coco_journey as journey  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402
from src.backend import measure_service as ms  # noqa: E402

LENGTH_1 = 92926.3  # la longueur douteuse du poisson 1 de la recette
LENGTH_2 = 590.3
# Les quatre points du poisson 1 de la recette : 127 px d'écart vertical.
DOUBT = ms.check_measurement(
    ((348.4, 681.1), (504.0, 670.5), (335.9, 808.4), (480.9, 801.4)), LENGTH_1)


class _PointsMeasure(QObject):
    """Mesure réduite à ce qui compte ici : quatre points, puis la longueur."""

    frameIndexChanged = Signal()
    leftVideoChanged = Signal()
    rightVideoChanged = Signal()
    playingChanged = Signal()
    framesUpdated = Signal()
    distanceMmChanged = Signal()
    pointsChanged = Signal()

    def __init__(self, media: Path):
        super().__init__()
        self.leftVideo = str(media)
        self.rightVideo = ""
        self.frameIndex = 1
        self.frameCount = 4
        self.frameWidth = 100
        self.frameHeight = 80
        self.playing = False
        self.distanceMm = 0.0
        self.measureStep = 0
        self.check: dict = {}
        self._guard = None

    def set_leave_guard(self, guard):
        self._guard = guard

    def measure_check(self) -> dict:
        return dict(self.check) if self.distanceMm > 0 else {}

    def click(self, length_mm: float, check: dict | None = None) -> bool:
        """Un clic sur la vue ; ignoré quand les quatre points sont posés."""
        if self.measureStep >= 4:
            return False
        self.measureStep += 1
        self.pointsChanged.emit()
        if self.measureStep == 4:
            self.check = dict(check or {})
            self.distanceMm = float(length_mm)
            self.distanceMmChanged.emit()
        return True

    def four_points(self, length_mm: float, check: dict | None = None) -> int:
        return sum(self.click(length_mm, check) for _ in range(4))

    def clearPoints(self):
        self.measureStep = 0
        self.check = {}
        self.pointsChanged.emit()
        self.distanceMm = 0.0
        self.distanceMmChanged.emit()

    def go_to(self, index: int) -> bool:
        """`frameIndex = index` de la vraie Mesure : même crochet de fiche."""
        if self._guard is not None and not self._guard(lambda: self.go_to(index), "changer d'image"):
            return False
        self.frameIndex = int(index)
        self.frameIndexChanged.emit()
        return True

    def leftAbsFrameAt(self, timeline_index: int) -> int:
        return 2 + int(timeline_index)

    @property
    def leftAbsFrame(self) -> int:
        return self.leftAbsFrameAt(self.frameIndex)

    def alignedIndexFromLeftAbs(self, absolute_index: int) -> int:
        return int(absolute_index) - 2

    def overlay_remap_active(self):
        return False

    def loadCalibration(self):
        return None

    def rectified_pair(self, _frame_index: int):
        return None, None, None, None


class _Fish(journey._FishStub):
    """Contrôleur IA réduit, avec le cadrage d'une ligne du registre."""

    focusBox: dict = {}

    def focusAnnotationBox(self, *_args, **_kwargs):
        return None


# Montage de la base isolée du parcours Mesure -> COCO (sans reprendre ses
# tests : la classe n'est pas exposée au chargeur).
_JOURNEY_SETUP = journey.MeasureToCocoJourneyTest.setUp
_JOURNEY_SET_ENV = journey.MeasureToCocoJourneyTest._set_env


class UnPoissonALaFoisTest(unittest.TestCase):
    """Même base isolée que le parcours Mesure -> COCO (montage repris)."""

    _set_env = _JOURNEY_SET_ENV

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import QCoreApplication

        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        _JOURNEY_SETUP(self)
        self.measure = _PointsMeasure(self.media)
        self.box2 = {**self.box, "x1": 65.0, "x2": 95.0}
        self.fish = _Fish([self.box])

    def tearDown(self):
        from src.annodb import connection
        from src.controllers import data_controller

        self.assertTrue(data_controller.wait_for_workers(10.0),
                        "un fil du contrôleur n'a pas rendu la base")
        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    def _data(self) -> DataController:
        import fish_annotate as fa

        fa.create_annotator("Hélène Test")
        data = DataController(self.measure, self.fish)
        # Câblage de l'application (AppController) : la longueur suit les points.
        self.measure.distanceMmChanged.connect(data.onStereoMeasureChanged)
        return data

    def _rows(self):
        import fish_annotate as fa

        return fa.list_observations(media_path=str(self.media))

    def _save(self, data: DataController):
        """« Enregistrer le poisson », puis la fiche se referme (page Mesure)."""
        with patch("src.controllers.data_controller.threading.Thread", journey._ImmediateThread):
            if data.draftActive:
                data.saveDraftObservation()
            else:
                data.saveFish(data.editFamily, data.editGenus, data.editSpecies)
        data.clearSelection()

    def _fish1_with_work(self) -> DataController:
        """Recette : cadre 1, quatre points (longueur douteuse), espèce."""
        data = self._data()
        data.selectBoxExplicit(0)
        self.assertEqual(self.measure.four_points(LENGTH_1, DOUBT), 4)
        data.setGenusFilter("Ctenochaetus")
        data.setSpeciesFilter("Ctenochaetus sp.")
        self.assertAlmostEqual(data.editMeasurementMm, LENGTH_1)
        self.assertTrue(data.measureDoubt)
        return data

    # ── Le cas de la recette, de bout en bout ──────────────────────────────
    def test_cadre_2_pendant_la_fiche_1_ne_perd_rien_ni_ne_melange_les_points(self):
        data = self._fish1_with_work()
        # Le poisson 2 est encadré (cadre tracé, puis sa fiche demandée).
        self.fish._boxes.append(self.box2)
        data.selectBoxExplicit(1)

        # La fiche 1 est toujours là, avec ses points, sa longueur, son espèce.
        self.assertTrue(data.draftActive)
        self.assertEqual(data.selectedBoxIndex, 0)
        self.assertEqual(data.editSpecies, "Ctenochaetus sp.")
        self.assertAlmostEqual(data.editMeasurementMm, LENGTH_1)
        self.assertEqual(self.measure.measureStep, 4)
        # Et elle demande quoi faire, en disant ce qui serait perdu.
        self.assertTrue(data.leaveAsked)
        self.assertIn("ses points", data.leaveAskText)
        self.assertIn("son espèce", data.leaveAskText)
        self.assertIn("avant d'ouvrir l'autre poisson", data.leaveAskText)
        self.assertNotIn("de ouvrir", data.leaveAskText)
        self.assertIn("non enregistré", data.statusText)
        self.assertEqual(self._rows(), [], "rien n'est écrit en silence")

        # « Enregistrer » : le doute se tranche (garder), puis le poisson part.
        self.assertTrue(data.confirmMeasureDoubt())
        self._save(data)
        rows = self._rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["species"], "Ctenochaetus sp.")
        self.assertAlmostEqual(rows[0]["measurement_mm"], LENGTH_1)

        # Le geste qui attendait reprend : la fiche du poisson 2 s'ouvre, vide.
        self.assertFalse(data.leaveAsked)
        self.assertTrue(data.draftActive)
        self.assertEqual(data.selectedBoxIndex, 1)
        self.assertEqual(data.editSpecies, "")
        self.assertEqual(data.editMeasurementMm, 0.0)
        self.assertEqual(self.measure.measureStep, 0, "les points du poisson 1 sont partis avec lui")
        self.assertEqual(self.measure.distanceMm, 0.0, "la fiche 2 ne montre aucune longueur")

        # Les quatre clics du poisson 2 comptent, et sa longueur est la sienne.
        self.assertEqual(self.measure.four_points(LENGTH_2), 4)
        self.assertAlmostEqual(data.editMeasurementMm, LENGTH_2)
        self._save(data)
        rows = sorted(self._rows(), key=lambda r: r["measurement_mm"] or 0)
        self.assertEqual(len(rows), 2)
        self.assertAlmostEqual(rows[0]["measurement_mm"], LENGTH_2)
        self.assertAlmostEqual(rows[1]["measurement_mm"], LENGTH_1)
        # Le registre montre les deux poissons, chacun avec sa longueur.
        data.refreshRegistry()
        shown = sorted(
            float(data._registry.row_at(i).get("measurement_mm") or 0)
            for i in range(data._registry.rowCount())
        )
        self.assertEqual(len(shown), 2)
        self.assertAlmostEqual(shown[0], LENGTH_2)
        self.assertAlmostEqual(shown[1], LENGTH_1)

    def test_abandonner_ouvre_le_poisson_2_sans_les_points_du_1(self):
        data = self._fish1_with_work()
        self.fish._boxes.append(self.box2)
        data.selectBoxExplicit(1)
        self.assertTrue(data.leaveAsked)

        data.leaveDiscard()

        self.assertEqual(self._rows(), [])
        self.assertTrue(data.draftActive)
        self.assertEqual(data.selectedBoxIndex, 1)
        self.assertEqual(data.editSpecies, "")
        self.assertEqual(self.measure.measureStep, 0)
        self.assertEqual(data.editMeasurementMm, 0.0)

    def test_annuler_garde_le_poisson_1_intact(self):
        data = self._fish1_with_work()
        self.fish._boxes.append(self.box2)
        data.selectBoxExplicit(1)

        data.leaveCancel()

        self.assertFalse(data.leaveAsked)
        self.assertTrue(data.draftActive)
        self.assertEqual(data.selectedBoxIndex, 0)
        self.assertEqual(self.fish.selectedFishIndex, 0, "la vue remontre le cadre de la fiche")
        self.assertEqual(self.measure.measureStep, 4)
        self.assertAlmostEqual(data.editMeasurementMm, LENGTH_1)
        self.assertEqual(data.editSpecies, "Ctenochaetus sp.")

    def test_fiche_sans_travail_se_quitte_sans_question(self):
        """200 poissons par jour : choisir un autre cadre reste un seul clic."""
        data = self._data()
        self.fish._boxes.append(self.box2)
        data.selectBoxExplicit(0)
        data.selectBoxExplicit(1)
        self.assertFalse(data.leaveAsked)
        self.assertTrue(data.draftActive)
        self.assertEqual(data.selectedBoxIndex, 1)

    # ── Les autres ordres de gestes ────────────────────────────────────────
    def test_points_puis_cadre_la_fiche_prend_ces_points(self):
        data = self._data()
        self.assertEqual(self.measure.four_points(151.0), 4)
        self.assertEqual(data.editMeasurementMm, 0.0)

        data.selectBoxExplicit(0)

        self.assertEqual(self.measure.measureStep, 4)
        self.assertAlmostEqual(data.editMeasurementMm, 151.0,
                               msg="la fiche montre ET enregistre la longueur de ces points")
        self._save(data)
        self.assertAlmostEqual(self._rows()[0]["measurement_mm"], 151.0)

    def test_clic_sur_un_cadre_gauche_pendant_la_fiche(self):
        """Clic gauche sur un autre cadre ou clic droit dans le vide."""
        data = self._fish1_with_work()
        self.fish._boxes.append(self.box2)
        for index in (1, -1):
            data.selectBoxIndex(index)
            self.assertTrue(data.leaveAsked, index)
            self.assertTrue(data.draftActive, index)
            self.assertEqual(data.selectedBoxIndex, 0, index)
            data.leaveCancel()

    def test_registre_pendant_un_brouillon(self):
        data = self._data()
        self.fish._boxes.append(self.box2)
        data.selectBoxExplicit(1)
        self._save(data)
        data.refreshRegistry()
        saved_id = self._rows()[0]["ann_id"]
        data.selectBoxExplicit(0)
        self.measure.four_points(LENGTH_2)
        data.setSpeciesFilter("Ctenochaetus sp.")

        data.focusObservationById(saved_id)

        self.assertTrue(data.leaveAsked)
        self.assertTrue(data.draftActive)
        self.assertEqual(data.selectedAnnId, "")
        data.leaveDiscard()
        self.assertEqual(data.selectedAnnId, saved_id)
        self.assertFalse(data.draftActive)
        self.assertEqual(self.measure.measureStep, 0, "ses points ne passent pas au poisson enregistré")
        self.assertEqual(len(self._rows()), 1)

    def test_autre_image_ou_lecture_pendant_un_brouillon(self):
        data = self._fish1_with_work()
        self.assertFalse(self.measure.go_to(2))
        self.assertEqual(self.measure.frameIndex, 1)
        self.assertTrue(data.leaveAsked)
        self.assertTrue(data.draftActive)
        self.assertIn("avant de changer d'image", data.leaveAskText)

        data.leaveDiscard()

        self.assertEqual(self.measure.frameIndex, 2, "le geste attendu reprend")
        self.assertFalse(data.draftActive)
        self.assertEqual(self.measure.measureStep, 0)
        self.assertEqual(self._rows(), [])

    def test_autre_prise_pendant_un_brouillon(self):
        from src.controllers.session_controller import SessionController

        data = self._fish1_with_work()
        session = SimpleNamespace(_data=data)
        reason = SessionController._fish_in_progress(session)
        self.assertIn("pas enregistré", reason)
        # Huitième retour : la phrase que la file des messages reconnaît, et
        # retire dès que plus rien n'attend.
        self.assertEqual(reason, data.unsavedFishText)
        self.assertTrue(data.hasUnsavedFish())
        self.assertTrue(data.leaveAsked)
        self.assertTrue(data.draftActive, "la prise ne change pas, la fiche reste")

        data.leaveDiscard()
        self.assertFalse(data.hasUnsavedFish())
        self.assertEqual(SessionController._fish_in_progress(session), "")

    def test_echap_demande_puis_annule_et_le_lien_ferme(self):
        data = self._fish1_with_work()
        data.clearSelection()           # Échap
        self.assertTrue(data.leaveAsked)
        self.assertTrue(data.draftActive)
        data.clearSelection()           # Échap sur la question : elle se ferme
        self.assertFalse(data.leaveAsked)
        self.assertTrue(data.draftActive)
        self.assertAlmostEqual(data.editMeasurementMm, LENGTH_1)

        data.abandonFiche()             # « Fermer la fiche sans enregistrer »
        self.assertFalse(data.draftActive)
        self.assertEqual(self.measure.measureStep, 0)
        self.assertEqual(self._rows(), [])

    def test_ligne_enregistree_modifiee_demande_aussi(self):
        data = self._data()
        self.fish._boxes.append(self.box2)
        data.selectBoxExplicit(0)
        self._save(data)
        data.refreshRegistry()
        saved_id = self._rows()[0]["ann_id"]
        data.focusObservationById(saved_id)
        data.setFamilyFilter("Acanthuridae")
        self.assertTrue(data.registryRowDirty)

        data.selectBoxExplicit(1)

        self.assertTrue(data.leaveAsked)
        self.assertEqual(data.selectedAnnId, saved_id)
        self.assertIn("identification modifiée", data.leaveAskText)
        self._save(data)
        self.assertEqual(self._rows()[0]["family"], "Acanthuridae")
        self.assertTrue(data.draftActive, "le cadre demandé s'ouvre après l'enregistrement")
        self.assertEqual(data.selectedBoxIndex, 1)


if __name__ == "__main__":
    unittest.main()
