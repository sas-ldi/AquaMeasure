"""Lot H (27/11/2026) : IA visible, Fishial à la sélection, Fishial qui apprend.

H1 : l'état du modèle d'espèces est exposé (prêt, absent, en préparation,
     processeur ou carte graphique, version) ; la bibliothèque compte ses
     références.
H2 : à l'ouverture de la fiche, la classification part en arrière-plan
     (faux classifieur lent : aucune image de l'interface bloquée plus de
     100 ms) ; réponse ignorée si la sélection a changé ; un champ touché par
     la personne n'est jamais écrasé ; source et confiance dites ; les deux
     autres propositions en un clic ; Fishial absent dit une fois.
H3 : l'image d'un poisson validé rejoint la bibliothèque à l'enregistrement ;
     elle sert au poisson suivant dans une autre session ; une correction
     retire l'ancienne référence ; « Annuler » du récapitulatif retire ce que
     la session a appris.

Le vrai modèle Fishial n'est pas chargé ici : les poids ne sont pas dans la
copie de travail. Un faux classifieur et un faux extracteur le remplacent.
"""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QElapsedTimer, QTimer
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_to_coco_journey as cj  # noqa: E402
from src.controllers import data_controller  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.fish_controller import FISHIAL_ABSENT_REASON, FishController  # noqa: E402

FRAME = np.zeros((80, 100, 3), dtype=np.uint8)


class _SlowClassifier:
    """Faux Fishial : répond après `delay` secondes, ce qu'on lui a dit."""

    def __init__(self, species="Acanthurus nigrofuscus", conf=0.61, delay=0.8, top3=None):
        self.species, self.conf, self.delay = species, conf, delay
        self.top3 = top3 if top3 is not None else [
            {"species_name": species, "species_conf": conf},
            {"species_name": "Acanthurus triostegus", "species_conf": 0.21},
            {"species_name": "Zebrasoma scopas", "species_conf": 0.08},
        ]
        self.calls = []
        self.release = threading.Event()

    def __call__(self, frame, box):
        self.calls.append((frame, dict(box)))
        time.sleep(self.delay)
        return {"species_name": self.species, "species_conf": self.conf,
                "species_top3": self.top3, "gallery_match": False}


class _Base(unittest.TestCase):
    setUpClass = classmethod(cj.MeasureToCocoJourneyTest.setUpClass.__func__)
    setUp = cj.MeasureToCocoJourneyTest.setUp
    _set_env = cj.MeasureToCocoJourneyTest._set_env

    def tearDown(self):
        from src.annodb import connection

        self.assertTrue(data_controller.wait_for_workers(10.0))
        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()
        import fishial_gallery as fg

        fg.invalidate_cache()

    def _data(self, boxes=None, fish=None):
        data = DataController(self.measure, fish or cj._FishStub(boxes or [dict(self.box)]))
        data._draft_crop_source = lambda: FRAME
        return data

    def _wait(self, condition, timeout=5.0):
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QTest.qWait(10)
            if condition():
                return True
        return False


class FishialStatusTest(_Base):
    """H1 : ce que la ligne « IA » lit."""

    def test_etats_du_modele_d_especes(self):
        fish = FishController(self.measure)
        self.assertEqual(fish.fishialState, "idle")
        fish._fishial_warmup_done = True
        self.assertEqual(fish.fishialState, "warming")
        fish._on_fishial_warm(False, FISHIAL_ABSENT_REASON)
        self.assertEqual(fish.fishialState, "absent")
        self.assertFalse(fish.fishialReady)
        with patch("fishial_classify.status", return_value={"version": "v0.10.2"}), \
                patch("fishial_classify.engine_device", return_value="cuda"):
            fish._on_fishial_warm(True, "")
            self.assertEqual(fish.fishialState, "ready")
            self.assertEqual(fish.fishialVersion, "v0.10.2")
            self.assertEqual(fish.fishialDevice, "carte graphique")
        with patch("fishial_classify.engine_device", return_value="cpu"):
            self.assertEqual(fish.fishialDevice, "processeur")
        # Lot T (E12) : un échec passager n'est pas une panne, deux de suite si.
        fish._on_fishial_warm(False, "RuntimeError: CUDA out of memory")
        self.assertNotEqual(fish.fishialState, "error")
        fish._on_fishial_warm(False, "RuntimeError: CUDA out of memory")
        self.assertEqual(fish.fishialState, "error")

    def test_version_lue_dans_le_dossier_du_modele(self):
        import fishial_classify as fc

        with patch.object(fc, "default_model_dir",
                          return_value=Path("x") / "fishial_classification_v0.10.2"):
            self.assertEqual(fc.model_version(), "v0.10.2")


class FishialAtSelectionTest(_Base):
    """H2 : arrière-plan, génération, champs touchés, source et confiance."""

    def test_classification_en_arriere_plan_sans_geler_l_interface(self):
        data = self._data()
        slow = _SlowClassifier(delay=0.8)
        data._species_classifier = slow
        gaps = []
        clock = QElapsedTimer()
        clock.start()
        last = [clock.elapsed()]

        def tick():
            now = clock.elapsed()
            gaps.append(now - last[0])
            last[0] = now

        timer = QTimer()
        timer.setInterval(10)
        timer.timeout.connect(tick)
        timer.start()
        started = time.perf_counter()
        data.selectBoxExplicit(0)
        self.assertLess(time.perf_counter() - started, 0.1)      # le clic droit rend la main
        self.assertTrue(data.draftActive)
        self.assertEqual(data.draftFishialState, "running")
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        timer.stop()
        self.assertGreater(len(gaps), 20)
        self.assertLess(max(gaps), 100, gaps)                     # aucune image bloquée > 100 ms
        self.assertIs(slow.calls[0][0], FRAME)                    # l'image rectifiée affichée
        # 61 % est sous le seuil (jeu par profil du 07/12/2026) : suggestion
        # hors du champ, à accepter d'un geste.
        self.assertEqual(data.editSpecies, "")
        self.assertEqual(data.draftFishialSuggestion, "Acanthurus nigrofuscus")
        self.assertEqual(data.draftFishialSourceText, "Proposé par Fishial · 61 %")
        alternatives = data.draftFishialAlternatives
        self.assertEqual([a["species"] for a in alternatives],
                         ["Acanthurus triostegus", "Zebrasoma scopas"])
        # Une autre proposition, en un clic.
        self.assertTrue(data.applyFishialAlternative(0))
        self.assertEqual(data.editSpecies, "Acanthurus triostegus")

    def test_reponse_ignoree_si_la_selection_a_change(self):
        boxes = [dict(self.box), {**self.box, "x1": 70.0, "x2": 95.0}]
        data = self._data(boxes)
        slow = _SlowClassifier(delay=0.5)
        data._species_classifier = slow
        data.selectBoxExplicit(0)
        data.clearSelection()                       # fiche refermée avant la réponse
        self.assertTrue(self._wait(lambda: len(slow.calls) == 1))
        QTest.qWait(700)
        self.assertEqual(data.editSpecies, "")
        self.assertFalse(data.draftActive)
        # Autre poisson choisi pendant la recherche du premier.
        # Propositions sûres (au-dessus du seuil) : chacune remplirait le champ.
        slow2 = _SlowClassifier(species="Naso elegans", conf=0.91, delay=0.6)
        data._species_classifier = slow2
        data.selectBoxExplicit(0)
        QTest.qWait(50)
        data._species_classifier = _SlowClassifier(species="Chaetodon auriga", conf=0.91, delay=0.0)
        data.selectBoxExplicit(1)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        QTest.qWait(800)                            # la réponse du premier arrive... et est jetée
        self.assertEqual(data.editSpecies, "Chaetodon auriga")

    def test_champ_touche_jamais_ecrase(self):
        data = self._data()
        # Proposition sûre (au-dessus du seuil) : elle remplirait un champ vide.
        data._species_classifier = _SlowClassifier(conf=0.91, delay=0.4)
        data.selectBoxExplicit(0)
        data.editSpecies = "Scarus ghobban"         # la personne tape pendant la recherche
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        self.assertEqual(data.editSpecies, "Scarus ghobban")
        # La proposition reste dite, elle n'est pas appliquée.
        self.assertEqual(data.draftFishialSourceText, "Proposé par Fishial · 91 %")

    def test_bibliotheque_dite_comme_source(self):
        data = self._data()
        data._species_classifier = lambda frame, box: {
            "species_name": "Zebrasoma scopas", "species_conf": 0.92,
            "species_top3": [], "gallery_match": True}
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        self.assertEqual(data.draftFishialSourceText, "Proposé par votre bibliothèque · 92 %")

    def test_fishial_absent_dit_une_fois_sans_bloquer(self):
        fish = cj._FishStub([dict(self.box)])
        fish.fishialState = "absent"
        data = self._data(fish=fish)
        calls = []
        data._species_classifier = lambda f, b: calls.append(b) or {}
        data.selectBoxExplicit(0)
        self.assertIn("Fishial non installé", data.statusText)
        self.assertTrue(data.draftActive)
        self.assertEqual(calls, [])
        data.clearSelection()
        data.selectBoxExplicit(0)
        self.assertNotIn("Fishial", data.statusText)     # une seule fois

    def test_trace_a_la_main_ne_classe_plus_dans_le_fil_de_l_interface(self):
        """Avant : `addManualBox` appelait Fishial de façon synchrone (8 s)."""
        fish = FishController(self.measure)
        with patch.object(fish, "_classify_manual_box") as classify, \
                patch("fishial_classify.classify_boxes") as classify_boxes:
            fish.addManualBox(10, 20, 60, 70)
        classify.assert_not_called()
        classify_boxes.assert_not_called()
        self.assertEqual(fish.lastBoxCount, 1)


class FishialLearnsTest(_Base):
    """H3 : la bibliothèque apprend à l'enregistrement, et se défait."""

    VECTOR = np.linspace(0.1, 1.0, 16).astype(np.float32)

    def _save(self, data, species, session_id):
        import fish_annotate as fa

        data._session_id = session_id
        data.selectBoxExplicit(0)
        self._wait(lambda: data.draftFishialState != "running", 2)
        with patch("src.controllers.data_controller.threading.Thread", cj._ImmediateThread):
            data.saveFish("", "", species)
        self.assertTrue(self._wait(lambda: not data.busy))
        rows = fa.list_observations(media_path=str(self.media))
        return rows[0]["ann_id"] if rows else ""

    def _references(self):
        from src.annodb.connection import session_scope
        from src.annodb.models import TaxonReferenceEmbedding

        with session_scope() as session:
            return [(r.spatial_annotation_id, r.taxon_node_id, r.source)
                    for r in session.query(TaxonReferenceEmbedding)]

    def test_apprend_a_l_enregistrement_sert_ailleurs_se_corrige_et_s_annule(self):
        import fish_annotate as fa
        import fishial_gallery as fg

        fa.create_annotator("Apprentissage Test")
        created = fa.create_session(name="Récif Nord", site="Récif Nord", session_date="2026-11-27")
        session_a = str(created.get("id") or created.get("session_id"))
        fa.attach_media_pair(session_a, str(self.media))
        fake = lambda crop: self.VECTOR  # noqa: E731
        data = self._data()
        data._species_classifier = lambda f, b: {}
        learned = []
        with patch("fishial_gallery._resolve_embedder", return_value=fake):
            for _ in range(3):
                ann = self._save(data, "Acanthurus nigrofuscus", session_a)
                learned.append(ann)
                self.assertTrue(self._wait(lambda: len(self._references()) == len(set(learned))),
                                data.logs.fullText[-1500:])
                data.clearSelection()
                # Le poisson suivant est un autre poisson : nouvelle image.
                cj_box = {**self.box, "x1": self.box["x1"] + len(learned)}
                data._fish = cj._FishStub([cj_box])
        refs = self._references()
        self.assertEqual(len(refs), 3)
        self.assertTrue(all(source == "validated" for _a, _t, source in refs))
        # Récapitulatif de la session.
        self.assertTrue(self._wait(lambda: data.sessionLearnedImages == 3))
        self.assertEqual(data.sessionLearningText,
                         "Appris dans cette session : 3 images pour 1 espèce")
        self.assertEqual(data.fishialLibraryReferences, 3)
        # Le poisson suivant, dans une AUTRE session, est proposé par la
        # bibliothèque (3 images validées : le seuil est atteint).
        with patch("fishial_classify.embed_crop", return_value=self.VECTOR), \
                patch("fishial_classify.classify_crop", side_effect=AssertionError("Fishial non appelé")):
            fg.invalidate_cache()
            other = DataController(self.measure, cj._FishStub([dict(self.box)]))
            other._draft_crop_source = lambda: FRAME
            other._session_id = "session-B"
            other.selectBoxExplicit(0)
            self.assertTrue(self._wait(lambda: other.draftFishialState == "done"))
        self.assertEqual(other.draftFishialSource, "library")
        self.assertIn("Acanthurus nigrofuscus", other.editSpecies)
        self.assertTrue(other.draftFishialSourceText.startswith("Proposé par votre bibliothèque"))
        # Correction d'espèce sur un poisson appris : l'ancienne référence
        # part (mécanisme existant de `update_observation`), la nouvelle vient.
        with patch("fishial_gallery._resolve_embedder", return_value=fake):
            data.refreshRegistry()
            row = data._registry_index_by_ann_id(learned[0])
            data.loadRegistryRow(row)
            with patch("src.controllers.data_controller.threading.Thread", cj._ImmediateThread):
                data.saveFish("", "", "Scarus ghobban")
        refs = {a: t for a, t, _s in self._references()}
        self.assertEqual(len(refs), 3)
        nodes = {t for t in refs.values()}
        self.assertEqual(len(nodes), 2)                  # l'ancienne espèce n'y est plus pour ce poisson
        self.assertNotEqual(refs[learned[0]], refs[learned[1]])
        data.refreshLearning()
        self.assertTrue(self._wait(lambda: data.sessionLearnedSpecies == 2))
        # « Annuler » : la session A rend tout ce qu'elle avait appris.
        removed = data.undoSessionLearning()
        self.assertEqual(removed, 3)
        self.assertEqual(self._references(), [])
        self.assertTrue(self._wait(lambda: data.sessionLearnedImages == 0))
        self.assertEqual(data.sessionLearningText, "")
        self.assertTrue(data_controller.wait_for_workers(10.0))

    def test_genre_seul_n_apprend_rien(self):
        import fish_annotate as fa

        fa.create_annotator("Apprentissage Test")
        data = self._data()
        data._species_classifier = lambda f, b: {}
        with patch("fishial_gallery._resolve_embedder", return_value=lambda crop: self.VECTOR):
            data.selectBoxExplicit(0)
            with patch("src.controllers.data_controller.threading.Thread", cj._ImmediateThread):
                data.saveFish("Acanthuridae", "Acanthurus", "")
        self.assertEqual(self._references(), [])


if __name__ == "__main__":
    unittest.main()
