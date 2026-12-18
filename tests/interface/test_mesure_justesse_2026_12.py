"""Justesse de l'écran Mesure (jeu par profil du 07/12/2026).

1. Corriger l'espèce d'un poisson enregistré la détruisait : la liste restait
   limitée au genre enregistré, NA venait en tête et Entrée le prenait ; on
   obtenait « Acantharchus, au genre seulement ». Règle : la correction cherche
   dans tout le référentiel, NA vient en dernier et ne se prend qu'au clic, un
   rang plus large que l'espèce ne s'écrit que choisi par la personne.
2. Fishial préremplissait une espèce à 56 % et la fiche disait aussitôt
   « Espèce modifiée » ; un Ctrl+Entrée rapide l'enregistrait et la
   bibliothèque l'apprenait. Règle : sous le seuil, une suggestion hors du
   champ, acceptée d'un geste ; « modifiée » ne parle que de la personne.
3. « Vidéos en grand » cachait la fiche, Ctrl+E et Ctrl+Entrée restaient muets.
4. Messages faux restés : bandeau du suivi après l'échec, message d'une autre
   prise, « Longueur douteuse, rien n'est enregistré » après la décision.
5. Prise dont la vidéo manque : la page Mesure le dit, avec le geste qui la relie.
6. Suivi sans le module `lap` : dit avant, en clair ; la recette exige une piste.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QMetaObject, QObject, QPointF, Property, Q_ARG, Qt, QUrl, Signal, Slot
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO = APP_ROOT.parent
for _path in (APP_ROOT, Path(__file__).resolve().parent, REPO):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import main as app_main  # noqa: E402
import test_lot_h_fishial as lot_h  # noqa: E402
import test_measure_dock_layout as dock  # noqa: E402
import test_mesure_un_poisson_a_la_fois as base  # noqa: E402
from sessions_ui_fake import FakeApp  # noqa: E402
from src.controllers import data_controller as dc  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.fish_controller import ASSIST_IDLE, ASSIST_RUNNING, FishController  # noqa: E402

journey = base.journey


def _tree(root):
    """Tous les éléments de la fenêtre (l'assistant de
    `test_measure_dock_layout` est parti au lot U)."""
    stack = [root.contentItem() if hasattr(root, "contentItem") else root]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.childItems())


def _type(window, text):
    for char in text:
        QTest.keyClick(window, char)
    QTest.qWait(30)


# ── 1. Corriger l'espèce d'un poisson enregistré ───────────────────────────
class _PoissonEnregistre(unittest.TestCase):
    """Un poisson enregistré « Acanthurus … », rouvert dans sa fiche."""

    setUpClass = classmethod(lambda cls: setattr(cls, "app", QApplication.instance() or QApplication([])))
    tearDown = base.UnPoissonALaFoisTest.tearDown
    _set_env = base.UnPoissonALaFoisTest._set_env

    def setUp(self):
        base._JOURNEY_SETUP(self)
        import fish_annotate as fa

        fa.create_annotator("Hélène Test")
        self.fish = base._Fish([dict(self.box)])
        self.data = DataController(base._PointsMeasure(self.media), self.fish)
        self.data._species_classifier = lambda frame, box: {}
        self.data._ensure_taxonomy_now()
        # Un poisson enregistré « Acanthurus … » (le genre faux du jeu).
        self.data.selectBoxExplicit(0)
        self.wrong = next(o for o in self.data.speciesOptions if "(Acanthurus " in o)
        self.right = next(o for o in self.data.speciesOptions if "(Ctenochaetus " in o)
        self.data.setSpeciesFilter(self.wrong)
        self._save(self.data.editFamily, self.data.editGenus, self.data.editSpecies)
        self.assertIn("Acanthurus", self._row()["genus"])
        self._reopen()

    def _save(self, family, genus, species):
        with patch("src.controllers.data_controller.threading.Thread", journey._ImmediateThread):
            self.data.saveFish(family, genus, species)

    def _row(self):
        import fish_annotate as fa

        return fa.list_observations(media_path=str(self.media))[0]

    def _reopen(self):
        self.data.clearSelection()
        self.data.refreshRegistry()
        self.data.loadRegistryRow(0)
        self.assertTrue(self.data.selectedAnnId)
        self.assertIn("Acanthurus", self.data.editGenus)


class CorrectionEspeceTest(_PoissonEnregistre):
    def test_selection_retiree_ne_reste_pas_fiche_ouverte(self):
        self.data.clearSelection()
        self.assertIn(self.data.statusText, dc.SELECTION_CLEARED_TEXTS)
        self.data.loadRegistryRow(0)
        self.assertNotIn(self.data.statusText, dc.SELECTION_CLEARED_TEXTS)

    def test_la_correction_cherche_dans_tout_le_referentiel(self):
        options = self.data.speciesOptions
        self.assertIn(self.right, options, "une espèce d'un autre genre se trouve encore")

    def test_la_correction_aligne_le_genre_et_garde_l_espece(self):
        self.data.chooseTaxonRank(2, self.right)
        self.assertIn("Ctenochaetus", self.data.editGenus, "le genre relu de la base suit l'espèce choisie")
        self._save(self.data.editFamily, self.data.editGenus, self.data.editSpecies)
        row = self._row()
        self.assertEqual(row["genus"], "Ctenochaetus", row)
        self.assertIn("Ctenochaetus", row["species"], row)

    def test_genre_seul_refuse_s_il_n_est_pas_choisi(self):
        before = self._row()
        self._save(self.data.editFamily, self.data.editGenus, "NA")
        self.assertEqual(self.data.statusText, dc.COARSE_RANK_REFUSAL[1].format(name=self.data.editGenus))
        after = self._row()
        self.assertEqual(after["species"], before["species"], "l'espèce enregistrée reste")
        self.assertFalse(after.get("species_is_na"), after)
        # Choisi explicitement dans « Préciser famille / genre » : il passe.
        self.data.chooseTaxonRank(1, self.data.editGenus)
        self._save(self.data.editFamily, self.data.editGenus, "NA")
        row = self._row()
        self.assertFalse(row.get("species"), row)
        self.assertIn("Acanthurus", row["genus"])

    def test_espece_videe_d_une_fiche_neuve_ne_garde_pas_le_genre_propose(self):
        self.data.clearSelection()
        self.data._fish = base._Fish([{**self.box, "x1": self.box["x1"] + 3}])
        self.data.selectBoxExplicit(0)
        # Proposition sûre de la machine : famille, genre et espèce.
        self.data._apply_draft_prefill("Acanthuridae", "Acanthurus", self.wrong)
        self._save("Acanthuridae", "Acanthurus", "")
        self.assertEqual(self.data.statusText, dc.COARSE_RANK_REFUSAL[1].format(name=self.data.editGenus))
        self.assertTrue(self.data.draftActive, "rien n'est écrit, la fiche reste")


# ── 2. Proposition sous le seuil : une suggestion, pas le champ ────────────
class SuggestionSousLeSeuilTest(lot_h._Base):
    def _data_with(self, conf, gallery=False, species="Echeneis naucrates"):
        data = self._data()
        data._species_classifier = lambda frame, box: {
            "species_name": species, "species_conf": conf,
            "species_top3": [], "gallery_match": gallery}
        self.learned = []
        data._learner = lambda ann_id, session_id: self.learned.append(ann_id) or {"ok": True}
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        return data

    def _save(self, data, species):
        import fish_annotate as fa

        fa.create_annotator("Hélène Test")
        with patch("src.controllers.data_controller.threading.Thread", lot_h.cj._ImmediateThread):
            data.saveFish("", "", species)
        self.assertTrue(self._wait(lambda: not data.busy))
        self.assertTrue(dc.wait_for_workers(10.0))
        QTest.qWait(50)
        return fa.list_observations(media_path=str(self.media))

    def test_le_seuil_est_au_dessus_des_propositions_vues(self):
        # 56 % (faux) et 59 % (bibliothèque) ne doivent jamais remplir le champ.
        self.assertGreater(dc.FISHIAL_PREFILL_MIN_CONF, 0.56)
        self.assertGreater(dc.LIBRARY_PREFILL_MIN_CONF, 0.59)

    def test_proposition_faible_hors_du_champ(self):
        data = self._data_with(0.56)
        self.assertEqual(data.editSpecies, "", "le champ reste vide")
        self.assertEqual(data.draftFishialSuggestion, "Echeneis naucrates")
        self.assertTrue(data.draftFishialUnsure)
        self.assertFalse(data.taxonEditedByPerson, "la machine n'est pas la personne")

    def test_ctrl_entree_rapide_n_enregistre_ni_n_apprend_l_erreur(self):
        data = self._data_with(0.56)
        rows = self._save(data, data.editSpecies)      # ce que la fiche envoie : champ vide
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0].get("species"), rows[0])
        self.assertNotEqual(rows[0].get("identification_status"), "identified")
        self.assertEqual(self.learned, [], "la bibliothèque n'apprend rien")

    def test_la_suggestion_se_prend_d_un_geste_et_s_apprend(self):
        data = self._data_with(0.56)
        self.assertTrue(data.acceptFishialSuggestion())
        self.assertEqual(data.editSpecies, "Echeneis naucrates")
        self.assertTrue(data.taxonEditedByPerson)
        self.assertEqual(data.draftFishialSuggestion, "", "acceptée, elle n'est plus suggérée")
        rows = self._save(data, data.editSpecies)
        self.assertIn("Echeneis", rows[0].get("species") or "")
        self.assertEqual(self.learned, [rows[0]["ann_id"]], "choisie par la personne : apprise")

    def test_proposition_sure_preremplit(self):
        data = self._data_with(0.91)
        self.assertEqual(data.editSpecies, "Echeneis naucrates")
        self.assertFalse(data.draftFishialUnsure)
        self.assertEqual(data.draftFishialSuggestion, "")
        self.assertFalse(data.taxonEditedByPerson)

    def test_bibliotheque_sous_son_seuil(self):
        data = self._data_with(0.59, gallery=True, species="Chromis atripectoralis")
        self.assertEqual(data.editSpecies, "")
        self.assertEqual(data.draftFishialSource, "library")
        self.assertEqual(data.draftFishialSuggestion, "Chromis atripectoralis")

    def test_espece_de_la_detection_sous_le_seuil_ne_remplit_pas(self):
        data = self._data([{**self.box, "speciesName": "Acanthurus triostegus", "speciesConf": 0.42}])
        data._species_classifier = lambda frame, box: {}
        data.selectBoxExplicit(0)
        self.assertEqual(data.editSpecies, "")
        sure = self._data([{**self.box, "speciesName": "Acanthurus triostegus", "speciesConf": 0.9}])
        sure._species_classifier = lambda frame, box: {}
        sure.selectBoxExplicit(0)
        self.assertIn("Acanthurus triostegus", sure.editSpecies)


# ── 6. Suivi : module manquant et échec ────────────────────────────────────
class SuiviModuleManquantTest(lot_h._Base):
    def test_lap_absent_le_suivi_le_dit_avant(self):
        import importlib.util

        real = importlib.util.find_spec
        fish = FishController(self.measure)
        with patch("fish_track.is_available", return_value=True), \
                patch("importlib.util.find_spec", side_effect=lambda n, *a: None if n == "lap" else real(n, *a)):
            available, reason = fish._probe_tracking()
        self.assertFalse(available)
        self.assertIn("« lap »", reason)
        self.assertIn("réinstallez AquaMeasure", reason)

    def test_echec_du_suivi_arrete_le_bandeau_et_le_dit(self):
        fish = FishController(self.measure)
        fish._set_assist(ASSIST_RUNNING, "Suivi en cours…")
        fish._active_worker_generation = 7
        fish._active_follow_generation = 7
        fish._set_grazing_workflow("tracking", "Suivi de ce poisson en cours (0 %).")
        fish._on_track_failed(7, "No module named 'lap'")
        self.assertFalse(fish.assistActive, "plus de « Suivi en cours (0 %) »")
        self.assertEqual(fish.assistState, ASSIST_IDLE)
        self.assertEqual(fish.grazingWorkflowState, "error")
        self.assertTrue(fish.grazingWorkflowMessage.startswith("Suivi impossible : "))
        self.assertIn("« lap »", fish.grazingWorkflowMessage)

    def test_suivi_perdu_dit_l_heure_de_l_image_affichee(self):
        # Suivi réel du 07/12 : « Tracking perdu (frame 17336) » sous une vue
        # qui affichait « image 17409 ». Lot U (R-PERTE) : plus d'attente de
        # reprise ; la phrase date la perte par l'heure de l'image perdue, et
        # c'est cette image que la vue affiche.
        from src.annodb.fish_events import format_clock
        from src.backend.tracking_worker import TrackingWorker, FOLLOW_LOST_MESSAGE

        fps = 25.0
        lost = int(self.measure.leftAbsFrame) + 40
        worker = TrackingWorker.__new__(TrackingWorker)
        worker._reader = type("Reader", (), {"fps": fps})()
        reason = worker._follow_message(FOLLOW_LOST_MESSAGE, lost)

        fish = FishController(self.measure)
        seeks = []
        self.measure.seekFromLeftAbsFrame = lambda frame: (
            seeks.append(int(frame)),
            setattr(self.measure, "frameIndex", self.measure.alignedIndexFromLeftAbs(int(frame))))
        self.addCleanup(lambda: delattr(self.measure, "seekFromLeftAbsFrame"))
        fish._active_follow_generation = 7
        fish._active_worker_generation = 7
        fish._set_assist(ASSIST_RUNNING, "Suivi en cours…")
        fish._set_grazing_workflow("tracking", "Suivi du poisson…")
        fish._on_follow_lost(7, lost, reason)

        shown = int(self.measure.leftAbsFrame)
        self.assertEqual(seeks, [lost])
        self.assertEqual(shown, lost, "la vue est posée sur l'image de la perte")
        self.assertNotEqual(shown, int(self.measure.frameIndex), "l'essai distingue les deux numérotations")
        message = fish.grazingWorkflowMessage
        self.assertIn(f"Poisson perdu à {format_clock(shown, fps)}", message)
        for word in ("frame", "bbox", "image "):
            self.assertNotIn(word, message)
        self.assertEqual(fish.assistState, ASSIST_IDLE, "plus d'attente de reprise")
        self.assertEqual(fish.followState, "")

    def test_lap_est_demande_partout_ou_l_on_installe(self):
        for path in (REPO.parent / "requirements.txt", REPO.parent / "packaging" / "requirements-windows-full.txt",
                     REPO / "annotations" / "requirements.txt"):
            lines = [ln.split("#")[0].strip().lower() for ln in path.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(ln.startswith("lap") for ln in lines), path)
        self.assertIn('"lap"', (REPO.parent / "packaging" / "aquameasure-windows.spec").read_text(encoding="utf-8"))

    def test_la_recette_exige_une_piste(self):
        text = (APP_ROOT / "tools" / "recette_bout_en_bout.py").read_text(encoding="utf-8")
        start = text.index('log.check(3, "suivi du poisson 2')
        call = text[start:start + 200]
        self.assertIn("track_ok", call, "le contrôle du suivi est un vrai contrôle, pas INFO")
        self.assertIn("selectedTrackDbId", text[start - 400:start])


# ── 7. Attentes : ce que le profil du 07/12 a trouvé sur le fil de l'interface ─
class AttentesTest(_PoissonEnregistre):
    """Mêmes données que la correction d'espèce (un poisson enregistré)."""

    def test_le_referentiel_n_est_pas_relu_pour_une_famille(self):
        import fish_annotate as fa

        self.data.setFamilyFilter("Acanthuridae")
        with patch.object(fa, "find_taxon_id", side_effect=AssertionError("référentiel relu")):
            self.assertTrue(self.data._family_id_for_text("Acanthuridae"))
            self.data._rebuild_taxon_option_lists()

    def test_la_triangulation_quitte_le_fil_de_l_interface(self):
        import threading

        import numpy as np
        import stereo_utils

        main = threading.get_ident()
        seen = []
        image = np.zeros((80, 100, 3), dtype=np.uint8)
        P = np.hstack([np.eye(3), np.zeros((3, 1))])
        self.data.clearSelection()
        self.data._fish = base._Fish([{**self.box, "x1": self.box["x1"] + 5}])
        self.data.selectBoxExplicit(0)
        with patch.object(self.data._measure, "rectified_pair", create=True,
                          side_effect=lambda i: (image, image, P, P)), \
                patch.object(stereo_utils, "triangulate_bbox_rect_mm",
                             side_effect=lambda *a, **k: seen.append(threading.get_ident()) or None), \
                patch.object(stereo_utils, "project_boxes_to_right_rect", side_effect=lambda b, l, r: b):
            self.data.setSpeciesFilter(self.right)
            self.data.saveFish(self.data.editFamily, self.data.editGenus, self.data.editSpecies)
            self.assertTrue(lot_h._Base._wait(self, lambda: not self.data.busy, 10))
        self.assertEqual(len(seen), 1, "la position 3D est calculée")
        self.assertNotEqual(seen[0], main, "hors du fil de l'interface")

    def test_un_seul_releve_du_registre_apres_ctrl_entree(self):
        self.data.clearSelection()
        self.data._fish = base._Fish([{**self.box, "x1": self.box["x1"] + 7}])
        self.data.selectBoxExplicit(0)
        self.data.setSpeciesFilter(self.right)
        calls = []
        real = self.data.refreshRegistry
        with patch.object(self.data, "refreshRegistry", side_effect=lambda: calls.append(1) or real()):
            self._save(self.data.editFamily, self.data.editGenus, self.data.editSpecies)
        self.assertEqual(len(calls), 1, calls)
        row = next(r for r in self._rows() if "Ctenochaetus" in str(r.get("species") or ""))
        self.assertEqual(row["identification_status"], "identified")
        self.assertEqual(self.data.selectedAnnId, row["ann_id"])

    def _rows(self):
        import fish_annotate as fa

        return fa.list_observations(media_path=str(self.media))


class CalibrationRelueTest(unittest.TestCase):
    """Entrer dans Mesure ne relit plus une calibration inchangée."""

    @classmethod
    def setUpClass(cls):
        import tempfile

        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cam = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_meme_calibration_pas_relue_autre_calibration_relue(self):
        import time

        import numpy as np

        from src.controllers.measure_controller import MeasureController
        from src.util import paths

        for name in paths.CALIB_REQUIRED_FILES:
            np.save(str(self.cam / name), np.eye(3))
        with patch.object(paths, "camera_params_dir", return_value=self.cam):
            measure = MeasureController()
            with patch.object(measure._service, "load_calibration",
                              wraps=measure._service.load_calibration) as load:
                measure.loadCalibration()
                measure.loadCalibration()
                self.assertEqual(load.call_count, 1, "même calibration : pas relue")
                time.sleep(0.05)
                np.save(str(self.cam / "R.npy"), np.eye(3) * 2)
                measure.loadCalibration()
                self.assertEqual(load.call_count, 2, "autre calibration : relue")


# ── 4. Messages : propres à leur prise, retirés quand l'état change ───────
class _Measure(QObject):
    leftVideoChanged = Signal()
    videoMetaChanged = Signal()

    def __init__(self):
        super().__init__()
        self._left = "prise1.mp4"
        self.sent: list[str] = []

    def set_take(self, left):
        self._left = left
        self.leftVideoChanged.emit()

    @Property(str, notify=leftVideoChanged)
    def leftVideo(self):
        return self._left

    @Property(str, notify=videoMetaChanged)
    def calibrationMismatchText(self):
        return ""

    @Slot(str, result=bool)
    def isTakeNotice(self, text):
        return text in self.sent


class _Data(QObject):
    measureDoubtChanged = Signal()
    draftChanged = Signal()
    leaveAskChanged = Signal()
    selectedAnnIdChanged = Signal()

    def __init__(self):
        super().__init__()
        self._doubt = True

    def set_doubt(self, value):
        self._doubt = value
        self.measureDoubtChanged.emit()

    @Property(bool, notify=measureDoubtChanged)
    def measureDoubt(self):
        return self._doubt

    @Property(list, constant=True)
    def doubtSaveTexts(self):
        return list(dc.DOUBT_SAVE_TEXTS)

    @Property(str, constant=True)
    def unsavedFishText(self):
        return dc.UNSAVED_FISH_TEXT

    @Slot(result=bool)
    def hasUnsavedFish(self):
        return False


class MessagesVraisQmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.app = QApplication.instance() or QApplication([])
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)

    def setUp(self):
        self.app_ctx = FakeApp()
        self.app_ctx.currentPage = 4
        self.measure = _Measure()
        self.data = _Data()
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.qml_root))
        for name, value in (("App", self.app_ctx), ("Measure", self.measure), ("Data", self.data),
                            ("AppSansFont", "Segoe UI"), ("AppMonoFont", "Consolas")):
            self.engine.rootContext().setContextProperty(name, value)
        component = QQmlComponent(self.engine)
        component.setData(b"import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
                          b"Window { width: 1366; height: 712\nNoticeHost { objectName: 'host' }\n}",
                          QUrl("inline:messages-vrais.qml"))
        while component.isLoading():
            QTest.qWait(10)
        self.window = component.create()
        self.assertIsNotNone(self.window, [str(e) for e in component.errors()])
        self.component = component
        self.window.show()
        QTest.qWait(200)
        self.host = self.window.findChild(QObject, "host")

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.component.deleteLater()
        self.app.processEvents()
        self.engine.deleteLater()
        self.app.processEvents()

    def push(self, kind, text):
        QMetaObject.invokeMethod(self.host, "push", Q_ARG("QVariant", kind), Q_ARG("QVariant", text),
                                 Q_ARG("QVariant", ""))
        QTest.qWait(40)

    def shown(self):
        current = self.host.property("current")
        if current is None:
            return None
        return current.toVariant()["text"] if hasattr(current, "toVariant") else current["text"]

    def test_un_avertissement_de_prise_ne_suit_pas_sur_les_autres_pages(self):
        from src.controllers.fish_controller import NO_SHIFT_REFERENCE_TEXT as text
        self.measure.sent.append(text)
        self.push("warning", text)
        self.assertEqual(self.shown(), text)
        self.app_ctx.currentPage = 7                     # Sessions
        QTest.qWait(450)
        self.assertIsNone(self.shown(), "il part avec la page Mesure")

    def test_un_avertissement_de_prise_part_avec_elle(self):
        text = "À l'écart des poissons déjà mesurés, ce poisson sortirait de la vue de gauche"
        self.measure.sent.append(text)
        self.push("warning", text)
        self.measure.set_take("prise2.mp4")
        QTest.qWait(450)
        self.assertIsNone(self.shown())

    def test_le_doute_leve_retire_son_message(self):
        self.push("warning", dc.DOUBT_SAVE_TEXTS[0])
        self.assertEqual(self.shown(), dc.DOUBT_SAVE_TEXTS[0])
        self.data.set_doubt(False)                       # « Garder cette longueur quand même »
        QTest.qWait(450)
        self.assertIsNone(self.shown(), "« rien n'est enregistré » n'est plus vrai")

    def test_une_attention_de_la_fenetre_reste(self):
        self.push("warning", "Disque presque plein")
        self.app_ctx.currentPage = 7
        self.data.set_doubt(False)
        QTest.qWait(450)
        self.assertEqual(self.shown(), "Disque presque plein")


# ── 1 et 2 (écran), 3, 5 : la fiche et la page Mesure ──────────────────────
class FicheEtPageQmlTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    setUp = dock.MeasureDockLayoutTest.setUp
    _window = dock.MeasureDockLayoutTest._window
    _eval = dock.MeasureDockLayoutTest._eval
    _reset_state = dock.MeasureDockLayoutTest._reset_state

    def _draft(self, on=True):
        data = self.controller.data()
        data._draft_active = on
        data._draft_target = {"box_index": 0} if on else {}
        if not on:
            data._edit_species = ""
            data.editSpeciesChanged.emit()
            data._reset_taxon_touched()
        data.draftChanged.emit()
        QTest.qWait(450)

    def test_videos_en_grand_un_poisson_choisi_montre_sa_fiche(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        page = window.findChild(QQuickItem, "measurePage")
        fiche = window.findChild(QQuickItem, "fishWorkflowPanel")
        try:
            self.assertTrue(page.property("dockMode"))
            self._eval(window, "Theme.measureDockHidden = true; true")
            QTest.qWait(450)
            self.assertFalse(page.property("dockShown"))
            self.assertTrue(page.property("videosLarge"))
            self._draft(True)
            self.assertTrue(page.property("dockShown"), "la fiche entre")
            self.assertTrue(fiche.isVisible())
            self.assertGreater(window.findChild(QQuickItem, "measureFicheRail").width(), 300)
            self.assertFalse(page.property("drawerLive"), "le tiroir du registre reste masqué")
            self.assertTrue(page.property("videosLarge"), "le choix de la personne reste")
            # Ctrl+Maj+F fiche ouverte : le tiroir revient, la fiche reste ;
            # de nouveau : le tiroir repart, la fiche reste encore.
            QMetaObject.invokeMethod(page, "toggleBigVideos")
            QTest.qWait(450)
            self.assertTrue(page.property("drawerLive"))
            self.assertAlmostEqual(page.property("dockDrawerFactor"), 1.0, delta=0.01)
            QMetaObject.invokeMethod(page, "toggleBigVideos")
            QTest.qWait(450)
            self.assertTrue(page.property("dockShown"))
            self.assertFalse(page.property("drawerLive"))
            self._draft(False)
            self.assertFalse(page.property("dockShown"), "fiche fermée : tout redevient grand")
        finally:
            self._draft(False)
            self._eval(window, "Theme.measureDockHidden = false; true")
            window.close()

    def test_raccourcis_sans_poisson_disent_pourquoi(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        said = []
        self.controller.notified.connect(lambda kind, text, _d: said.append(text))
        try:
            self._eval(window, "Theme.measureDockHidden = true; true")
            QTest.qWait(400)
            window.requestActivate()
            QTest.qWait(80)
            QTest.keyClick(window, Qt.Key_E, Qt.ControlModifier)
            QTest.qWait(80)
            QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
            QTest.qWait(80)
            self.assertEqual(len([t for t in said if "Choisissez d'abord un poisson" in t]), 2, said)
        finally:
            self._eval(window, "Theme.measureDockHidden = false; true")
            window.close()

    def test_espece_modifiee_ne_parle_que_de_la_personne(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        data = self.controller.data()
        # Lot U : la phrase « Espèce modifiée » est retirée ; la règle vit
        # dans l'état de la fiche (`lastChange`), lu par la ligne d'état.
        panel = window.findChild(QQuickItem, "fishWorkflowPanel")
        self.assertIsNone(window.findChild(QQuickItem, "fishChangeNote"))
        try:
            self._draft(True)
            data._species_options = ["NA", "Echeneis naucrates", "Chromis viridis"]
            data.speciesOptionsChanged.emit()
            data._apply_draft_prefill("Echeneidae", "Echeneis", "Echeneis naucrates")   # la machine
            data.draftChanged.emit()
            QTest.qWait(300)
            self.assertEqual(panel.property("lastChange"), "")
            data.setSpeciesFilter("Chromis viridis")                                     # la personne
            QTest.qWait(300)
            self.assertEqual(panel.property("lastChange"), "species")
        finally:
            self._draft(False)
            window.close()

    def _species_entry(self, window):
        """Le champ unique de la fiche (lot U), clavier dedans."""
        field = window.findChild(QQuickItem, "speciesTaxonField")
        entry = next(t for t in _tree(window) if t.objectName() == "taxonSearchInput")
        window.requestActivate()
        entry.forceActiveFocus()
        QTest.qWait(80)
        self.assertTrue(entry.property("activeFocus"))
        return field, entry

    def test_na_en_dernier_et_jamais_pris_par_entree(self):
        data = self.controller.data()
        self.assertTrue(data.waitTaxonomy(30), "référentiel lu")
        window = self._window(1366, 768)
        self._reset_state(window)
        self._draft(True)
        try:
            field, entry = self._species_entry(window)
            # « Non identifiable » (NA) n'est pas une ligne de la liste : il
            # la ferme, en pied, jamais en tête.
            listed = [str(o["text"]) for o in field.property("filteredOptions").toVariant()] \
                if hasattr(field.property("filteredOptions"), "toVariant") \
                else [str(o["text"]) for o in field.property("filteredOptions")]
            self.assertTrue(listed)
            self.assertNotIn(data.naLabel, listed)
            pinned = next(t for t in _tree(window) if t.objectName() == "taxonPinnedOption")
            rows = [t for t in _tree(window) if t.objectName() == "taxonOption" and t.isVisible()]
            self.assertTrue(rows and pinned.isVisible())
            foot = pinned.mapToScene(QPointF(0, 0)).y()
            self.assertTrue(all(row.mapToScene(QPointF(0, row.height())).y() <= foot + 0.5 for row in rows),
                            "NA en dernier")
            _type(window, "zzz")                         # rien ne correspond : il ne reste que NA
            QTest.qWait(120)
            self.assertEqual(field.property("suggestionCount"), 0)
            QTest.keyClick(window, Qt.Key_Down)
            QTest.keyClick(window, Qt.Key_Return)
            QTest.qWait(80)
            self.assertNotEqual(data.editSpecies, data.naLabel, "ni ↓ ni Entrée ne prennent NA")
            self.assertEqual(entry.property("text"), "zzz")
            QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
            _type(window, "chromis")
            QTest.qWait(150)
            first = field.property("firstSuggestion")
            self.assertIn("chromis", first.lower())
            QTest.keyClick(window, Qt.Key_Down)
            QTest.keyClick(window, Qt.Key_Return)
            QTest.qWait(80)
            self.assertEqual(data.editSpecies, first)
        finally:
            self._draft(False)
            window.close()

    def test_entree_dans_le_champ_vide_prend_la_suggestion(self):
        data = self.controller.data()
        self.assertTrue(data.waitTaxonomy(30), "référentiel lu")
        window = self._window(1366, 768)
        self._reset_state(window)
        self._draft(True)
        # Proposition sous le seuil : hors du champ, qui reste vide.
        data._draft_fishial = {"species": "Live sharksucker (Echeneis naucrates)", "source": "fishial",
                               "confidence": 0.41, "applied": False, "alternatives": []}
        data._draft_fishial_state = "done"
        data.draftChanged.emit()
        QTest.qWait(200)
        try:
            self.assertIn("Echeneis naucrates", data.draftFishialSuggestion)
            self.assertEqual(data.editSpecies, "")
            field, entry = self._species_entry(window)
            self.assertEqual(entry.property("text"), "")
            self.assertEqual(field.property("suggestedOption"), "Live sharksucker")
            QTest.keyClick(window, Qt.Key_Return)
            QTest.qWait(150)
            self.assertIn("Echeneis naucrates", data.editSpecies, "Entrée prend la proposition")
            self.assertTrue(data.taxonEditedByPerson)
        finally:
            data._draft_fishial = {}
            data._draft_fishial_state = ""
            self._draft(False)
            window.close()

    def test_video_introuvable_la_page_le_dit_et_propose_de_la_relier(self):
        measure = self.controller.measure()
        sessions = self.sessions
        sid = sessions.selectedId
        detail = sessions._details[sid]
        take = detail["takes"][0]
        saved_take, saved_active = dict(take), dict(detail.get("active") or {})
        saved_frames = measure._frame_count
        try:
            take.update(status="missing", statusLabel="Vidéo introuvable", missingSides=["left"],
                        leftAvailable=False)
            detail["active"] = {"kind": "take", "pairId": take["pairId"], "label": take["label"],
                                "loading": False}
            sessions.set_active(sid)
            sessions.selectedChanged.emit()
            measure._frame_count = 0
            measure.frameCountChanged.emit()
            window = self._window(1920, 1080)
            title = window.findChild(QQuickItem, "measureNoTakesTitle")
            hint = window.findChild(QQuickItem, "measureNoTakesHint")
            button = window.findChild(QQuickItem, "measureOpenTakeButton")
            self.assertTrue(title.isVisible())
            self.assertEqual(title.property("text"), "Vidéo introuvable")
            self.assertIn(take["leftName"], hint.property("text"))
            self.assertEqual(button.property("text"), "Indiquer le dossier des vidéos")
            sessions.calls.clear()
            QMetaObject.invokeMethod(button, "clicked")
            QTest.qWait(50)
            self.assertIn(("relinkFromFolder",), sessions.calls)
            window.close()
        finally:
            take.clear()
            take.update(saved_take)
            detail["active"] = saved_active
            sessions.selectedChanged.emit()
            sessions.activeSessionChanged.emit()
            measure._frame_count = saved_frames
            measure.frameCountChanged.emit()


# ── Revue du 07/12/2026 : écriture en arrière-plan, valeurs figées au geste ─
class EcritureEnArrierePlanTest(_PoissonEnregistre):
    """Le vrai fil d'écriture (aucune exécution immédiate), retenu le temps
    qu'on enchaîne sur un autre poisson."""

    def _two_fish(self):
        self.data.clearSelection()
        a = {**self.box, "x1": self.box["x1"] + 9}
        b = {**self.box, "x1": self.box["x1"] + 40, "x2": self.box["x2"] + 40}
        self.data._fish = base._Fish([a, b])

    def _held_save(self):
        """Ctrl+Entrée sur la fiche ouverte ; l'écriture attend `release`."""
        import threading

        release = threading.Event()
        real = self.data._db_add_observation

        def slow(payload):
            release.wait(10)
            return real(payload)

        patcher = patch.object(self.data, "_db_add_observation", side_effect=slow)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.data.saveFish(self.data.editFamily, self.data.editGenus, self.data.editSpecies)
        self.assertTrue(self.data.busy, "l'écriture tourne en arrière-plan")
        return release

    def _rows(self):
        import fish_annotate as fa

        return fa.list_observations(media_path=str(self.media))

    def test_le_poisson_suivant_ne_reprend_rien_du_precedent(self):
        self._two_fish()
        self.data.selectBoxExplicit(0)
        self.data.setSpeciesFilter(self.right)
        release = self._held_save()
        # Poisson B ouvert pendant que A s'écrit : aucune question, A n'est
        # pas « à abandonner ».
        self.data.selectBoxExplicit(1)
        self.assertFalse(self.data.leaveAsked, "pas de « Abandonner ? » pour un poisson qui s'écrit")
        self.assertTrue(self.data.draftActive)
        self.assertEqual(self.data._draft_target.get("box_index"), 1)
        self.data._edit_measurement_mm = 999.0
        self.data.editMeasurementMmChanged.emit()
        release.set()
        self.assertTrue(lot_h._Base._wait(self, lambda: not self.data.busy, 10))
        rows = [r for r in self._rows() if "Ctenochaetus" in str(r.get("species") or "")]
        self.assertEqual(len(rows), 1, self._rows())
        self.assertIsNone(rows[0].get("measurement_mm"), "la longueur de B n'est pas écrite sur A")
        self.assertEqual(rows[0]["identification_status"], "identified")
        # La fiche de B reste ouverte, avec sa longueur.
        self.assertTrue(self.data.draftActive)
        self.assertEqual(self.data._draft_target.get("box_index"), 1)
        self.assertAlmostEqual(self.data.editMeasurementMm, 999.0)
        self.assertEqual(self.data.selectedAnnId, "")

    def test_deux_poissons_enchaines_gardent_chacun_leur_espece(self):
        self._two_fish()
        other = next(o for o in self.data.speciesOptions if "(Naso " in o)
        self.data.selectBoxExplicit(0)
        self.data.setSpeciesFilter(self.right)
        release = self._held_save()
        self.data.selectBoxExplicit(1)
        self.data.setSpeciesFilter(other)
        release.set()
        self.assertTrue(lot_h._Base._wait(self, lambda: not self.data.busy, 10))
        self.assertTrue(self.data.draftActive, "la fiche de B est restée ouverte")
        self.assertIn("Naso", self.data.editSpecies, "l'espèce de B n'a pas été remplacée par celle de A")
        self.data.saveFish(self.data.editFamily, self.data.editGenus, self.data.editSpecies)
        self.assertTrue(lot_h._Base._wait(self, lambda: not self.data.busy, 10))
        species = sorted(str(r.get("species") or "") for r in self._rows())
        self.assertTrue(any("Ctenochaetus" in s for s in species), species)
        self.assertTrue(any("Naso" in s for s in species), species)
        self.assertEqual(len(self._rows()), 3, "A, B et le poisson de départ, sans doublon")


# ── Revue : une seule règle pour toute proposition de la machine ───────────
class UneSeuleRegleTest(lot_h._Base):
    def test_la_regle(self):
        self.assertTrue(dc.proposal_goes_in_field(dc.PROPOSAL_PERSON, 0.0))
        for source in (dc.PROPOSAL_FISHIAL, dc.PROPOSAL_LIBRARY, dc.PROPOSAL_DETECTOR):
            self.assertFalse(dc.proposal_goes_in_field(source, 0.56), source)
            self.assertTrue(dc.proposal_goes_in_field(source, 0.95), source)

    def _detector_draft(self, conf):
        data = self._data([{**self.box, "clsName": "Scaridae", "conf": conf}])
        data._species_classifier = lambda frame, box: {}
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState != "running"))
        return data

    def test_classe_du_detecteur_sous_le_seuil_reste_une_suggestion(self):
        data = self._detector_draft(0.5)
        self.assertEqual((data.editFamily, data.editGenus, data.editSpecies), ("", "", ""))
        self.assertIn("Scaridae", data.draftFishialSuggestion)
        self.assertEqual(data.draftFishialSource, dc.PROPOSAL_DETECTOR)
        self.assertTrue(data.acceptFishialSuggestion())
        self.assertIn("Scaridae", data.editFamily)
        self.assertTrue(data.taxonEditedByPerson)
        self.assertEqual(data._coarse_rank_refusal(data.editFamily, "", ""), "",
                         "acceptée, la famille est choisie par la personne")

    def test_classe_du_detecteur_sure_remplit(self):
        data = self._detector_draft(0.95)
        self.assertIn("Scaridae", data.editFamily)

    def test_galerie_sous_le_seuil_n_ecrit_pas_d_espece(self):
        data = self._data()
        image = np.zeros((80, 100, 3), dtype=np.uint8)
        for conf, expected in ((0.6, ""), (0.92, "Chromis viridis")):
            raw = {"x1": 10.0, "y1": 20.0, "x2": 60.0, "y2": 70.0,
                   "_deferred": {"crop_source": image, "stereo": None, "gallery": True}}
            with patch("fishial_gallery.classify_with_gallery", return_value={
                    "species_name": "Chromis viridis", "species_conf": conf,
                    "taxon_node_id": "t-chromis", "gallery_match": True}):
                data._complete_enrichment(raw)
            self.assertEqual(raw.get("species_name", ""), expected, conf)

    def test_clic_droit_sans_fiche_ne_remplit_pas_sous_le_seuil(self):
        import fish_annotate as fa

        fa.create_annotator("Hélène Test")
        fish = lot_h.cj._FishStub([{**self.box, "speciesName": "Acanthurus triostegus", "speciesConf": 0.42}])
        fish.isManualBoxIndex = lambda index: False      # cadre de l'IA
        data = self._data(fish=fish)
        with patch("src.controllers.data_controller.threading.Thread", lot_h.cj._ImmediateThread):
            data.addObservationAtBoxIndex(0)
        self.assertTrue(self._wait(lambda: not data.busy))
        self.assertEqual(data.editSpecies, "", "la proposition faible n'entre pas dans le champ")
        self.assertIn("trop peu sûre", data.statusText)


# ── Revue : un refus reste jusqu'à ce qu'on le ferme ───────────────────────
class RefusResteTest(unittest.TestCase):
    setUpClass = classmethod(MessagesVraisQmlTest.setUpClass.__func__)
    setUp = MessagesVraisQmlTest.setUp
    tearDown = MessagesVraisQmlTest.tearDown
    push = MessagesVraisQmlTest.push
    shown = MessagesVraisQmlTest.shown

    def test_un_refus_de_la_prise_ne_part_pas_seul(self):
        self.host.setProperty("autoHideMs", 300)
        text = dc.COARSE_RANK_REFUSAL[1].format(name="Chromis")
        self.measure.sent.append(text)
        self.push("warning", text)
        QTest.qWait(800)
        self.assertEqual(self.shown(), text, "un refus attend qu'on le ferme")
        self.push("info", "Image suivante")
        QTest.qWait(100)
        self.assertEqual(self.shown(), text, "une information ne le chasse pas")


# ── Revue : autre paire sous la même calibration ───────────────────────────
class AutrePaireMemeCalibrationTest(unittest.TestCase):
    setUpClass = classmethod(CalibrationRelueTest.setUpClass.__func__)
    tearDownClass = classmethod(CalibrationRelueTest.tearDownClass.__func__)

    def test_controles_et_image_suivent_la_paire(self):
        import numpy as np

        from src.controllers.measure_controller import MeasureController
        from src.util import paths

        for name in paths.CALIB_REQUIRED_FILES:
            np.save(str(self.cam / name), np.eye(3))
        with patch.object(paths, "camera_params_dir", return_value=self.cam):
            measure = MeasureController()
            measure.loadCalibration()
            with patch.object(measure, "_update_measure_check") as check, \
                    patch.object(measure, "_refresh_frames") as frames, \
                    patch.object(measure._service, "load_calibration") as load:
                measure.loadCalibration()
            load.assert_not_called()
            check.assert_called_once()
            frames.assert_called_once()


# ── Revue : la page Mesure reste chargée derrière les autres onglets ───────
class PageMesureGardeeTest(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        import test_video_layout_qml as vl

        cls.vl = vl
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        cls.qml_main = vl.APP_ROOT / "qml" / "Main.qml"

    @classmethod
    def tearDownClass(cls):
        cls.vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def _main(self):
        self.controller.currentPage = 4
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.qml_main)))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.setProperty("visibility", 2)
        window.setWidth(1920)
        window.setHeight(1080)
        window.show()
        QTest.qWait(600)
        return window

    def test_page_gardee_et_etat_juste_apres_changement_de_prise(self):
        window = self._main()
        loader = window.findChild(QObject, "measurePageLoader")
        page = loader.property("item")
        self.assertIsNotNone(page)
        left = window.findChild(QQuickItem, "leftStereoView")
        data, measure = self.controller.data(), self.controller.measure()
        left.setProperty("viewZoom", 3.0)
        left.setProperty("_atHome", False)
        data._draft_active = True
        data._draft_target = {"box_index": 0}
        data.draftChanged.emit()
        QTest.qWait(200)
        # Sessions, puis une autre prise ouverte pendant que Mesure est cachée.
        self.controller.currentPage = 7
        QTest.qWait(300)
        self.assertIs(loader.property("item"), page, "la page n'est pas recréée")
        measure._left = str(Path(measure._left or "x.mp4").with_name("autre-prise.mp4"))
        measure.leftVideoChanged.emit()
        QTest.qWait(200)
        self.controller.currentPage = 4
        QTest.qWait(400)
        self.assertIs(loader.property("item"), page)
        self.assertTrue(left.property("_atHome"), "l'autre prise repart du cadrage d'arrivée")
        self.assertFalse(data.draftActive, "la fiche de l'ancienne prise est fermée")
        fiche = window.findChild(QQuickItem, "fishWorkflowPanel")
        self.assertFalse(fiche.property("hasFish"))
        window.close()


# ── Revue : cadre à droite sur une prise rouverte ──────────────────────────
import test_mesure_cadre_droit_estime as cadre_droit  # noqa: E402


class PriseRouverteCadreADroiteTest(unittest.TestCase):
    """Prise rouverte avec deux poissons mesurés, cadre tracé seulement à
    droite, poisson non retrouvé à gauche. Les points A et B d'une mesure ne
    sont pas en base (seules la longueur et la trace du doute le sont) : rien
    ne redonne l'écart entre les vues, le cadre n'est pas posé, et le message
    ne prétend pas qu'aucun poisson n'est mesuré."""

    _base = cadre_droit.CadreGaucheEstimeTest
    setUpClass = _base.setUpClass
    setUp_calibration = _base.setUp_calibration
    setUp = _base.setUp
    _rectified = _base._rectified
    _measured_fish = _base._measured_fish
    _draw_right = _base._draw_right

    def test_le_message_dit_vrai_apres_reouverture(self):
        from src.controllers import fish_controller as fc
        from src.controllers.app_controller import AppController

        self._measured_fish(38.0)
        self._measured_fish(40.0)
        # Réouverture : un nouveau lancement, la mémoire de la prise est vide.
        self.ctrl = AppController()
        self.fish = self.ctrl.fish()
        self.measure = self.ctrl.measure()
        said = []
        self.measure.videoNotice.connect(lambda kind, text: said.append(text))
        self._draw_right(created=False)
        self.assertTrue(said, "le refus se dit")
        self.assertEqual(said[-1], fc.NO_SHIFT_REFERENCE_TEXT)
        self.assertNotIn("aucun poisson mesuré", said[-1].lower(),
                         "le registre compte deux poissons mesurés sur cette prise")


if __name__ == "__main__":
    unittest.main()
