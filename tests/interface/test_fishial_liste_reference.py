"""Propositions de l'IA et liste de référence (18/12/2026).

Un réglage des Préférences, « Limiter les propositions de l'IA aux espèces de
Madagascar », DÉSACTIVÉ par défaut : Fishial propose alors toutes ses espèces,
telles quelles. Coché, la règle `madagascar_proposal` s'applique (sur un récif
de Madagascar, la fiche proposait « Sebastes melanops » du Pacifique Nord) :
une proposition ne garde que les taxons de la liste ; une espèce hors liste
remonte à son genre ou à sa famille s'ils y sont, sinon elle est écartée ;
rien ne reste : « Fishial hésite », sans nom. La recherche manuelle garde
tout. Un seul passage, `ai_proposal`, lit le réglage.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_lot_h_fishial as h  # noqa: E402
from src.annodb import seed_madagascar  # noqa: E402
from src.annodb.seed_madagascar import ai_proposal, madagascar_proposal  # noqa: E402
from src.controllers.fish_controller import _reference_species_name  # noqa: E402


class _Limite:
    """La case cochée le temps du test, décochée ensuite."""

    def setUp(self):
        super().setUp()
        seed_madagascar.set_proposals_limited(True)
        self.addCleanup(seed_madagascar.set_proposals_limited, False)


class RegleListeReferenceTest(_Limite, unittest.TestCase):
    def test_espece_de_la_liste_gardee(self):
        self.assertEqual(madagascar_proposal("", "", "Acanthurus nigrofuscus"),
                         ("Acanthuridae", "Acanthurus", "Acanthurus nigrofuscus"))

    def test_hors_liste_remontee_au_genre_puis_a_la_famille(self):
        self.assertEqual(madagascar_proposal("", "", "Istiophorus albicans"),
                         ("Istiophoridae", "Istiophorus", ""))
        self.assertEqual(madagascar_proposal("Scaridae", "Inconnu", "Inconnu inconnu"),
                         ("Scaridae", "", ""))

    def test_hors_liste_sans_genre_ni_famille_ecartee(self):
        self.assertIsNone(madagascar_proposal("Sebastidae", "Sebastes", "Sebastes melanops"))
        self.assertIsNone(madagascar_proposal("", "", "Sebastes melanops"))

    def test_etiquette_du_cadre_suit_la_meme_regle(self):
        self.assertEqual(_reference_species_name("Sebastes melanops"), "")
        self.assertEqual(_reference_species_name("Istiophorus albicans"), "Istiophorus")
        self.assertEqual(_reference_species_name("Chromis viridis"), "Chromis viridis")


class FicheListeReferenceTest(_Limite, h._Base):
    def test_propositions_hors_liste_ecartees_ou_remontees(self):
        data = self._data()
        data._species_classifier = h._SlowClassifier(
            species="Sebastes melanops", conf=0.45, delay=0.0, top3=[
                {"species_name": "Sebastes melanops", "species_conf": 0.45},
                {"species_name": "Istiophorus albicans", "species_conf": 0.20},
                {"species_name": "Acanthurus nigrofuscus", "species_conf": 0.10},
            ])
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        # Sebastes écarté ; le marlin atlantique remonte au genre de la liste.
        self.assertIn("Istiophorus", data.draftFishialSuggestion)
        self.assertNotIn("Sebastes", data.draftFishialSuggestion)
        self.assertEqual([a["species"] for a in data.draftFishialAlternatives],
                         ["Acanthurus nigrofuscus"])
        self.assertTrue(data.acceptFishialSuggestion())
        self.assertIn("Istiophorus", data.editGenus)
        self.assertEqual(data.editSpecies, "")

    def test_rien_ne_reste_fishial_hesite_sans_proposition(self):
        data = self._data()
        data._species_classifier = h._SlowClassifier(
            species="Sebastes melanops", conf=0.9, delay=0.0, top3=[
                {"species_name": "Sebastes melanops", "species_conf": 0.9}])
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        self.assertEqual(data.draftFishialSuggestion, "")
        self.assertEqual(data.draftFishialAlternatives, [])
        self.assertTrue(data.draftFishialUnsure)
        self.assertEqual(data.editSpecies, "")          # rien prérempli malgré 90 %

    def test_espece_de_la_liste_gardee_et_preremplie(self):
        data = self._data()
        data._species_classifier = h._SlowClassifier(species="Naso elegans", conf=0.91, delay=0.0)
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        self.assertIn("Naso elegans", data.editSpecies)

    def test_bibliotheque_du_poste_non_filtree(self):
        data = self._data()
        data._species_classifier = lambda frame, box: {
            "species_name": "Sebastes melanops", "species_conf": 0.5,
            "species_top3": [], "gallery_match": True}
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        self.assertEqual(data.draftFishialSuggestion, "Sebastes melanops")


class CaseDecocheeTest(h._Base):
    """Réglage par défaut : toutes les espèces de Fishial, telles quelles."""

    def setUp(self):
        super().setUp()
        seed_madagascar.set_proposals_limited(False)

    def test_regle_brute(self):
        self.assertFalse(seed_madagascar.proposals_limited())
        self.assertEqual(ai_proposal("Sebastidae", "Sebastes", "Sebastes melanops"),
                         ("Sebastidae", "Sebastes", "Sebastes melanops"))
        self.assertEqual(_reference_species_name("Sebastes melanops"), "Sebastes melanops")
        self.assertEqual(_reference_species_name("Istiophorus albicans"), "Istiophorus albicans")

    def test_fiche_propose_toutes_les_especes(self):
        data = self._data()
        data._species_classifier = h._SlowClassifier(
            species="Sebastes melanops", conf=0.45, delay=0.0, top3=[
                {"species_name": "Sebastes melanops", "species_conf": 0.45},
                {"species_name": "Istiophorus albicans", "species_conf": 0.20},
                {"species_name": "Acanthurus nigrofuscus", "species_conf": 0.10},
            ])
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        self.assertIn("Sebastes melanops", data.draftFishialSuggestion)
        self.assertEqual([a["species"] for a in data.draftFishialAlternatives],
                         ["Istiophorus albicans", "Acanthurus nigrofuscus"])

    def test_hors_liste_sure_preremplie(self):
        data = self._data()
        data._species_classifier = h._SlowClassifier(
            species="Sebastes melanops", conf=0.9, delay=0.0, top3=[
                {"species_name": "Sebastes melanops", "species_conf": 0.9}])
        data.selectBoxExplicit(0)
        self.assertTrue(self._wait(lambda: data.draftFishialState == "done"))
        self.assertFalse(data.draftFishialUnsure)
        self.assertIn("Sebastes melanops", data.editSpecies)


class ReglagePreferencesTest(unittest.TestCase):
    """La case des Préférences : désactivée par défaut, enregistrée par le
    canal des réglages (« Enregistré »), relue au lancement suivant, et seule
    à poser la règle lue par `ai_proposal`."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.util import paths

        tmp = tempfile.TemporaryDirectory(prefix="liste_ref_")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "storage.json").write_text(json.dumps({"data_root": root.as_posix()}), encoding="utf-8")
        env = patch.dict(os.environ, {"AQUAMEASURE_STORAGE_CONFIG": str(root / "storage.json")})
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(paths.app_data_root().resolve(), root.resolve())
        self.addCleanup(seed_madagascar.set_proposals_limited, False)

    def test_desactive_par_defaut_puis_retenu_et_applique(self):
        from src.controllers.settings_controller import SettingsController

        settings = SettingsController()
        self.assertFalse(settings.proposalsLimited)
        self.assertFalse(seed_madagascar.proposals_limited())
        self.assertEqual(_reference_species_name("Sebastes melanops"), "Sebastes melanops")
        settings.setProposalsLimited(True)
        self.assertTrue(settings._saved_timer.isActive(), "le réglage dit « Enregistré »")
        self.assertEqual(_reference_species_name("Sebastes melanops"), "")
        relu = SettingsController()
        self.assertTrue(relu.proposalsLimited)
        self.assertTrue(seed_madagascar.proposals_limited())
        relu.setProposalsLimited(False)
        self.assertFalse(SettingsController().proposalsLimited)
        self.assertEqual(_reference_species_name("Sebastes melanops"), "Sebastes melanops")


class EntreeMesureParUnBoutonTest(unittest.TestCase):
    """Une prise ouverte par un bouton (bascule de contexte) relit tout ce
    qu'une entrée dans Mesure relit, référentiel des espèces compris : sans
    lui, la fiche ne reconnaissait pas l'espèce tapée (captures du 18/12)."""

    def test_bascule_vers_une_prise_relit_comme_une_entree(self):
        from types import SimpleNamespace

        from src.controllers import app_controller as ac
        from src.controllers import session_context

        entries = []
        fake = SimpleNamespace(
            _measure=SimpleNamespace(leftVideo="avant.mp4", frameCount=10),
            _sessions=SimpleNamespace(activeContextKind=lambda: session_context.KIND_TAKE),
            _current_page=ac.PAGE_MEASURE,
            _open_measure_pair=lambda on_done=None: on_done(True),
            _after_measure_entry=lambda video: entries.append(video),
        )
        ac.AppController._on_context_changed(fake)
        self.assertEqual(entries, ["avant.mp4"])


if __name__ == "__main__":
    unittest.main()
