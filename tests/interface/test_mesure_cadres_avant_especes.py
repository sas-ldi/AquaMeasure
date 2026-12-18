"""Détection sur processeur : les cadres d'abord, les espèces ensuite (30/11/2026).

Constat de l'équipe IA : `_DetectWorker` classait les 17 poissons d'une image
(~18 s sur processeur) avant d'en montrer un seul cadre, alors que la
détection ONNX seule prend ~0,1 s. Les cadres s'affichent dès la détection ;
chaque espèce se pose ensuite sur SON cadre, sans geler l'interface, et une
réponse d'une détection périmée ne touche à rien.

Aussi : « Composants à installer sur ce PC » se lit « à installer », pas « en
panne » ; la phrase « non installé » n'existe qu'à un endroit
(`fishial_classify.ABSENT_REASON`) ; le panneau Détection IA propose
« Utiliser … » quand le détecteur choisi n'a pas ses poids.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for path in (APP_ROOT, REPO_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from src.controllers import fish_controller as fc_module  # noqa: E402


class CadresAvantEspecesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.controllers.app_controller import AppController

        self.ctrl = AppController()
        self.fish = self.ctrl.fish()
        self.measure = self.ctrl.measure()
        self.fish._fish_ia = True
        self.identity = (int(self.measure.frameIndex), int(self.measure.leftAbsFrame))
        self.fish._detect_seq = 5
        self.boxes = [
            {"x1": 10.0, "y1": 10.0, "x2": 60.0, "y2": 40.0, "conf": 0.9, "_detect_id": 0},
            {"x1": 100.0, "y1": 50.0, "x2": 160.0, "y2": 90.0, "conf": 0.8, "_detect_id": 1},
        ]

    def _species(self, index: int) -> str:
        return str(self.fish.overlayBoxes[index].get("speciesName") or "")

    def test_les_cadres_s_affichent_puis_chaque_espece_sur_son_cadre(self):
        self.fish._on_detect_ok([dict(b) for b in self.boxes], 5, self.identity)
        self.assertEqual(self.fish.lastBoxCount, 2, "cadres affichés dès la détection")
        self.assertEqual((self._species(0), self._species(1)), ("", ""))

        self.fish._on_species_ready(
            1, dict(self.boxes[1], species_name="Naso elegans", species_conf=0.7), 5, self.identity)
        QTest.qWait(fc_module.SPECIES_PUBLISH_MS + 80)
        self.assertEqual(self._species(1), "Naso elegans")
        self.assertEqual(self._species(0), "", "l'espèce va à SON cadre")

    def test_poissons_visibles_suit_l_image_et_la_detection_sans_base(self):
        """Capture B2 : « Poissons visibles (image 0) · IA 0 » sous 12 cadres,
        image 13650, vidéos ouvertes sans média en base."""
        data = self.ctrl.data()
        self.assertEqual(data.mediaId, "")
        with patch.object(type(self.measure), "leftAbsFrame", property(lambda _s: 13650)):
            self.identity = (int(self.measure.frameIndex), 13650)
            self.fish._on_detect_ok([dict(b) for b in self.boxes], 5, self.identity)
            data.refreshFrameAbundance()
        self.assertEqual(data.currentFrameIndex, 13650)
        self.assertEqual(data.frameAiCount, 2)
        self.assertFalse(data.frameCountCurrent, "rien à valider sans média en base")

    def test_espece_d_une_detection_perimee_ne_touche_a_rien(self):
        self.fish._on_detect_ok([dict(b) for b in self.boxes], 5, self.identity)
        self.fish._on_species_ready(
            0, dict(self.boxes[0], species_name="Ancienne"), 4, self.identity)
        moved = dict(self.boxes[0], x1=12.0, species_name="Cadre corrigé")
        self.fish._on_species_ready(0, moved, 5, self.identity)
        QTest.qWait(fc_module.SPECIES_PUBLISH_MS + 80)
        self.assertEqual(self._species(0), "")

    def test_composants_a_installer_ne_se_disent_pas_en_panne(self):
        import fishial_classify as fc

        self.fish._fishial_ready = False
        self.fish._fishial_reason = "Composants à installer sur ce PC : albumentations==2.0.8"
        with patch.object(fc, "missing_packages", return_value=["albumentations==2.0.8"]):
            self.assertEqual(self.fish.fishialState, "missing")
        with patch.object(fc, "missing_packages", return_value=[]):
            self.assertEqual(self.fish.fishialState, "error")
        self.fish._fishial_reason = fc.ABSENT_REASON
        self.assertEqual(self.fish.fishialState, "absent")

    def test_une_seule_phrase_non_installe(self):
        import fishial_classify as fc

        self.assertIs(fc_module.FISHIAL_ABSENT_REASON, fc.ABSENT_REASON)
        source = (APP_ROOT / "src" / "controllers" / "fish_controller.py").read_text(encoding="utf-8")
        self.assertNotIn('"modèle d\'espèces non installé', source)

    def test_panneau_detection_propose_le_detecteur_pret(self):
        qml = (APP_ROOT / "qml" / "components" / "ContextSidePanel.qml").read_text(encoding="utf-8")
        self.assertIn("Detectors.useSuggested()", qml)
        self.assertIn('qsTr("Utiliser %1").arg(Detectors.suggestedLabel)', qml)
        self.assertIn("visible: !Detectors.ready && Detectors.suggestedLabel.length > 0", qml)
        status = (APP_ROOT / "qml" / "components" / "AiStatusLine.qml").read_text(encoding="utf-8")
        # Lot U : trois lignes libellé / valeur ; l'état des espèces est la
        # valeur de la ligne « Espèces », plus une phrase entière.
        self.assertIn('name: qsTr("Espèces")', status)
        self.assertIn('return qsTr("composants à installer")', status)
        self.assertIn('qsTr("%1 : %2").arg(line.name).arg(line.value)', status)


if __name__ == "__main__":
    unittest.main()
