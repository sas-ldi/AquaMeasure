"""La fiche ne se laisse ni fermer par l'IA, ni dicter par Fishial (recette du 30/11/2026).

1. Une détection arrivée fiche ouverte la fermait, ses points avec
   (`fish_controller._replace_last_boxes` -> `Data.selectBoxIndex(-1)`). Règle :
   la fiche et ses points restent ; la détection remplace les cadres
   proposés, jamais le cadre du poisson en cours (tracé ou proposé).
2. Le genre proposé par Fishial filtrait la liste des espèces (« chromis » ne
   donnait plus rien, Entrée prenait « NA ») et survivait à « Enregistrer
   sans espèce ». Règle : ce que la mesureuse tape ou choisit gagne ; la
   proposition reste une proposition ; « sans espèce » enregistre sans
   espèce ni genre.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for candidate in (APP_ROOT, APP_ROOT.parent, Path(__file__).resolve().parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import test_mesure_un_poisson_a_la_fois as base  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402

journey = base.journey


# ── 1. Détection fiche ouverte ─────────────────────────────────────────────
class DetectionFicheOuverteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.controllers.app_controller import AppController

        self.ctrl = AppController()
        self.fish, self.data, self.measure = self.ctrl.fish(), self.ctrl.data(), self.ctrl.measure()
        self.measure._frame_count = 100
        self.measure._left = "clip.mp4"
        self.fish._fish_ia = True
        self.identity = (int(self.measure.frameIndex), int(self.measure.leftAbsFrame))
        self.fish._detect_seq = 3
        self.fish._on_detect_ok(self._detection(5, 0.0), 3, self.identity)

    @staticmethod
    def _detection(count: int, shift: float) -> list[dict]:
        return [{"x1": 10.0 + 50 * i + shift, "y1": 10.0, "x2": 40.0 + 50 * i + shift,
                 "y2": 30.0, "conf": 0.9, "_detect_id": i} for i in range(count)]

    def _four_points(self):
        self.measure._left_a, self.measure._left_b = QPointF(310, 320), QPointF(370, 325)
        self.measure._right_a, self.measure._right_b = QPointF(290, 320), QPointF(350, 325)
        self.measure._measure_step = 4
        self.measure.pointsChanged.emit()

    def _redetect(self, count: int, shift: float = 2.0):
        self.fish._detect_seq = 4
        self.fish._on_detect_ok(self._detection(count, shift), 4, self.identity)
        self.app.processEvents()

    def _box_of_fiche(self) -> dict:
        return self.fish.lastBoxAtIndex(self.data.selectedBoxIndex)

    def test_cadre_trace_a_la_main_la_fiche_reste_et_suit_son_cadre(self):
        self.fish.addManualBox(300.0, 300.0, 380.0, 360.0)
        self.data.selectBoxExplicit(self.fish.lastBoxCount - 1)
        self._four_points()
        self._redetect(3)
        self.assertTrue(self.data.draftActive, "la fiche reste ouverte")
        self.assertFalse(self.data.leaveAsked, "une détection ne demande rien")
        self.assertEqual(self.measure.measureStep, 4, "ses points restent")
        box = self._box_of_fiche()
        self.assertEqual((box["x1"], box["y1"], box["x2"], box["y2"]), (300.0, 300.0, 380.0, 360.0))

    def test_cadre_propose_par_l_ia_n_est_pas_remplace(self):
        self.data.selectBoxExplicit(2)                    # pointé sur un cadre de l'IA
        before = self._box_of_fiche()
        self._four_points()
        self._redetect(3)
        self.assertTrue(self.data.draftActive)
        self.assertFalse(self.data.leaveAsked)
        self.assertEqual(self.measure.measureStep, 4)
        after = self._box_of_fiche()
        self.assertEqual((after["x1"], after["x2"]), (before["x1"], before["x2"]),
                         "le cadre du poisson en cours ne bouge pas")
        self.assertEqual(self.fish.lastBoxCount, 3, "son double de la nouvelle détection n'est pas ajouté")
        self.assertGreaterEqual(self.data._draft_box_index_now(), 0)

    def test_sans_fiche_la_detection_remplace_tout(self):
        self._redetect(3)
        self.assertEqual(self.fish.lastBoxCount, 3)
        self.assertEqual(self.data.selectedBoxIndex, -1)


# ── 2. La proposition de Fishial reste une proposition ─────────────────────
class PropositionEspeceTest(unittest.TestCase):
    setUpClass = classmethod(lambda cls: setattr(cls, "app", QApplication.instance() or QApplication([])))
    tearDown = base.UnPoissonALaFoisTest.tearDown
    _set_env = base.UnPoissonALaFoisTest._set_env

    def setUp(self):
        base._JOURNEY_SETUP(self)
        import fish_annotate as fa

        fa.create_annotator("Hélène Test")
        # Fishial propose un Acanthurus, sûr de lui (au-dessus du seuil de
        # préremplissage) : famille et genre préremplis.
        self.fish = base._Fish([{**self.box, "speciesName": "Acanthurus sp.", "speciesConf": 0.9}])
        self.data = DataController(base._PointsMeasure(self.media), self.fish)
        self.data._ensure_taxonomy_now()
        self.data.selectBoxExplicit(0)
        self.assertIn("Acanthurus", self.data.editGenus)

    def _rows(self):
        import fish_annotate as fa

        return fa.list_observations(media_path=str(self.media))

    def _save(self, family, genus, species):
        with patch("src.controllers.data_controller.threading.Thread", journey._ImmediateThread):
            self.data.saveFish(family, genus, species)

    def test_le_genre_propose_ne_restreint_pas_les_especes(self):
        options = [o.lower() for o in self.data.speciesOptions]
        self.assertTrue(any("ctenochaetus" in o for o in options),
                        "une espèce d'un autre genre se trouve encore")

    def test_l_espece_choisie_gagne_et_aligne_ses_rangs(self):
        label = next(o for o in self.data.speciesOptions if "Ctenochaetus" in o)
        self.data.setSpeciesFilter(label)
        self.assertIn("Ctenochaetus", self.data.editGenus, "le genre proposé suit l'espèce choisie")
        self._save(self.data.editFamily, self.data.editGenus, self.data.editSpecies)
        row = self._rows()[0]
        self.assertEqual(row["genus"], "Ctenochaetus")
        self.assertIn("Ctenochaetus", row["species"])

    def test_un_genre_choisi_par_la_personne_reste(self):
        self.data.setGenusFilter("Naso")
        label = next(o for o in self.data.speciesOptions if "Naso" in o)
        self.data.setSpeciesFilter(label)
        self.assertIn("Naso", self.data.editGenus)

    def test_sans_espece_enregistre_sans_espece_ni_genre(self):
        self._save("", "", "")                 # « Enregistrer sans espèce » (fiche)
        row = self._rows()[0]
        self.assertFalse(row.get("species"), row)
        self.assertFalse(row.get("genus"), row)
        self.assertFalse(row.get("family"), row)

    def test_la_fiche_envoie_trois_rangs_vides_sans_espece(self):
        qml = (APP_ROOT / "qml" / "components" / "FishWorkflowPanel.qml").read_text(encoding="utf-8")
        self.assertIn('Data.saveFish("", "", "")', qml)


if __name__ == "__main__":
    unittest.main()
