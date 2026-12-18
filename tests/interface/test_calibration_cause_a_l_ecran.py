"""Une calibration refusée dit sa cause à l'écran (retour terrain du 07/12/2026, F4).

L'écran disait « Cause dans le journal » (trois fois) et « la session garde
sa calibration précédente » alors qu'elle n'en avait aucune. Règle : la cause
en une phrase avec le geste qui corrige ; la calibration précédente n'est
nommée que si elle existe, avec son erreur.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from src.backend.calib_service import (  # noqa: E402
    ACTION_APPLY_BOARD,
    ACTION_BOARD_SETTINGS,
    ACTION_SYNC,
    CAUSE_BOARD_FORMAT,
    CAUSE_CAMERA,
    CAUSE_FEW_PAIRS,
    CAUSE_NO_BOARD,
    CAUSE_NO_OVERLAP,
    CAUSE_STOPPED,
    CAUSE_UNKNOWN,
    CAUSE_VIEWS,
    explain_calibration_failure,
)
from src.controllers.calibration_controller import (  # noqa: E402
    CalibrationController,
    plain_live_status,
    plain_phase,
)
from src.controllers.settings_controller import SettingsController  # noqa: E402
from src.util import paths  # noqa: E402

# Messages exacts du moteur (aquameasure.py, `_calib_finish_pipeline` et scan).
STEREO = "Calibration stéréo rejetée : RMSE 18.9 px (max 12.0 px)."
RECT = "Calibration stéréo rejetée : alignement rectifié 29.5 px (max 15.0 px)."
LEFT = "Calibration gauche rejetée : RMSE 7.31 px (max 5.0 px)."
LEFT_OK_RMSE = "Calibration gauche rejetée : RMSE 0.45 px (max 5.0 px)."
FEW = ("Pas assez de paires stéréo (12 < 40). Réduisez le pas de scan ou augmentez "
       "la visibilité de la mire.\n\nTraceback (most recent call last): …")
NONE = "Aucune frame avec cible ChArUco détectée (v2). Réduisez le pas ou vérifiez la config board."
OVERLAP = "Plage commune vide après sync + rognage. Vérifiez sync_frames.npy et trim_frames.npy (onglet Sync)."
JARGON = ("RMSE", "ChArUco", "OpenCV", "frame", "In/Out", "sync_frames", "journal", chr(0x2014))


class ExplainFailureTest(unittest.TestCase):
    def test_chaque_message_du_moteur_a_sa_cause_et_son_geste(self):
        for text, cause, action in (
            (STEREO, CAUSE_VIEWS, ACTION_SYNC),
            (RECT, CAUSE_VIEWS, ACTION_SYNC),
            (LEFT, CAUSE_CAMERA, ACTION_BOARD_SETTINGS),
            (FEW, CAUSE_FEW_PAIRS, ACTION_SYNC),
            (NONE, CAUSE_NO_BOARD, ACTION_SYNC),
            (OVERLAP, CAUSE_NO_OVERLAP, ACTION_SYNC),
        ):
            with self.subTest(cause):
                why = explain_calibration_failure(text)
                self.assertEqual(why["cause"], cause)
                self.assertEqual(why["action"], action)
                self.assertTrue(why["action_label"])
                for word in JARGON:
                    self.assertNotIn(word, why["title"] + why["detail"])

    def test_les_chiffres_du_moteur_sont_dits_a_la_francaise(self):
        why = explain_calibration_failure(STEREO)
        self.assertIn("18,9 px", why["detail"])
        self.assertIn("12 px", why["detail"])
        self.assertIn("synchronisation", why["detail"])
        self.assertIn("29,5 px", explain_calibration_failure(RECT)["detail"])
        self.assertIn("12 images", explain_calibration_failure(FEW)["detail"])
        self.assertIn("40", explain_calibration_failure(FEW)["detail"])

    def test_une_camera_sous_le_seuil_ne_dit_pas_une_erreur_trop_grande(self):
        detail = explain_calibration_failure(LEFT_OK_RMSE)["detail"]
        self.assertNotIn("0,5 px sur cette caméra, au plus", detail)
        self.assertIn("Déformation", detail)

    def test_un_format_de_mire_detecte_propose_de_l_appliquer(self):
        why = explain_calibration_failure(NONE, board_suggestion="7×5")
        self.assertEqual(why["cause"], CAUSE_BOARD_FORMAT)
        self.assertEqual(why["action"], ACTION_APPLY_BOARD)
        self.assertEqual(why["action_label"], "Appliquer 7×5")

    def test_une_synchro_fausse_passe_avant_un_format_de_mire_propose(self):
        # Relecture du 07/12 : la proposition « 7×5 » cachait le refus des
        # deux vues. Les deux causes sont dites, la synchro d'abord.
        for text in (STEREO, RECT, OVERLAP):
            with self.subTest(text[:30]):
                why = explain_calibration_failure(text, board_suggestion="7×5")
                self.assertIn(why["cause"], (CAUSE_VIEWS, CAUSE_NO_OVERLAP))
                self.assertEqual(why["action"], ACTION_SYNC)
                self.assertIn("Autre cause possible", why["detail"])
                self.assertIn("7×5", why["detail"])
                self.assertLess(why["detail"].index("synchronisation") if "synchronisation" in why["detail"]
                                else why["detail"].index("caméras"), why["detail"].index("7×5"))
        # Une caméra seule mal calibrée reste d'abord une affaire de mire.
        self.assertEqual(explain_calibration_failure(LEFT, board_suggestion="7×5")["cause"],
                         CAUSE_BOARD_FORMAT)

    def test_arret_et_erreur_inconnue(self):
        self.assertEqual(explain_calibration_failure("", cancelled=True)["cause"], CAUSE_STOPPED)
        why = explain_calibration_failure("division by zero\n\nTraceback …")
        self.assertEqual(why["cause"], CAUSE_UNKNOWN)
        # Lot T, R-ERREUR : le message brut de Python reste au journal, l'écran
        # reçoit la cause et le remède du traducteur commun.
        from src.util.human_errors import GENERIC_CAUSE, GENERIC_REMEDY

        self.assertEqual((why["title"], why["detail"]), (GENERIC_CAUSE, GENERIC_REMEDY))
        self.assertNotIn("ivision by zero", why["title"] + why["detail"])
        self.assertNotIn("Traceback", why["detail"])


def _write_calibration(directory: Path, rmse: float) -> None:
    mtx = np.array([[800.0, 0, 32], [0, 800.0, 24], [0, 0, 1]])
    for name, value in (("mtx1.npy", mtx), ("mtx2.npy", mtx), ("dist1.npy", np.zeros(5)),
                        ("dist2.npy", np.zeros(5)), ("R.npy", np.eye(3)),
                        ("T.npy", np.array([[-100.0], [0.0], [0.0]])),
                        ("stereo_rmse.npy", np.asarray([rmse]))):
        np.save(directory / name, value)


class CalibrationFailureOnScreenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cam = Path(cls.tmp.name) / "camera_parameters"
        cls.cam.mkdir(parents=True)
        cls._orig = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: cls.cam)

    @classmethod
    def tearDownClass(cls):
        paths.camera_params_dir = cls._orig
        cls.tmp.cleanup()

    def setUp(self):
        for f in self.cam.iterdir():
            f.unlink()
        self.calib = CalibrationController(SettingsController())

    def _fail(self, error_text: str = "", cancelled: bool = False) -> None:
        """Fin d'un lancement sans nouveau R.npy, comme le service l'envoie."""
        self.calib._r_stamp = self.calib._r_file_stamp()
        self.calib._engine_error = ""
        if cancelled:
            self.calib._cancel_requested = True
        if error_text:
            self.calib._on_error(error_text)
        self.calib._on_finished()

    def test_sans_calibration_precedente_on_ne_parle_pas_d_elle(self):
        # Cas du jeu par profil : session neuve, synchro fausse, 18,9 px.
        self._fail(STEREO)
        shown = " ".join((self.calib.lastRunError, self.calib.lastRunTitle,
                          self.calib.lastRunDetail, self.calib.lastRunNotice))
        self.assertNotIn("journal", shown)
        self.assertNotIn("précédente", shown)
        self.assertIn("Aucune calibration n'est enregistrée", self.calib.lastRunDetail)
        # Texte que l'équipe Sessions reprend pour le message du bas.
        self.assertEqual(self.calib.lastRunNotice,
                         "Calibration refusée : les deux vues ne correspondent pas. "
                         "Aucune calibration n'est enregistrée pour l'instant.")
        self.assertEqual(self.calib.lastRunTitle,
                         "Calibration refusée : les deux vues ne correspondent pas")
        self.assertIn("18,9 px", self.calib.lastRunDetail)
        self.assertEqual(self.calib.lastRunAction, self.calib.actionSync)
        self.assertEqual(self.calib.lastRunActionLabel, "Vérifier la synchronisation")
        self.assertIn("non enregistrée", self.calib.lastRunError)

    def test_avec_une_calibration_precedente_elle_est_nommee(self):
        _write_calibration(self.cam, 0.93)
        self._fail(FEW)
        self.assertIn("La calibration précédente (erreur 0,93 px) reste celle de la mesure.",
                      self.calib.lastRunDetail)
        self.assertIn("0,93 px", self.calib.lastRunNotice)
        self.assertEqual(self.calib.lastRunTitle, "Calibration refusée : trop peu d'images de la mire")

    def test_un_arret_dit_qu_il_n_y_a_rien_d_enregistre(self):
        self._fail(cancelled=True)
        self.assertEqual(self.calib.lastRunTitle, "Calibration arrêtée")
        self.assertIn("rien n'est enregistré", self.calib.lastRunDetail)
        self.assertEqual(self.calib.lastRunAction, "")

    def test_un_nouveau_contexte_efface_la_cause(self):
        self._fail(STEREO)
        self.calib.reloadForContext("", "")
        self.assertEqual(self.calib.lastRunTitle, "")
        self.assertEqual(self.calib.lastRunError, "")

    def test_phases_du_moteur_en_mots_simples(self):
        for raw in ("Étape 1 - chargement sync / trim", "Étape 2 - scan v2 + détection ChArUco",
                    "Étape 3 - calibration intrinsèque gauche", "Étape 4 - calibration stéréo"):
            for word in JARGON + ("scan", "intrinsèque", "stéréo"):
                self.assertNotIn(word, plain_phase(raw))
        live = plain_live_status("⏳ stereoCalibrate - 12s (OpenCV calcule en silence)")
        self.assertNotIn("OpenCV", live)
        self.assertNotIn("stereoCalibrate", live)


class PagesTextTest(unittest.TestCase):
    """Les phrases fausses ou en jargon ne reviennent pas sur les deux pages."""

    QML = APP_ROOT / "qml"

    def _read(self, rel: str) -> str:
        return (self.QML / rel).read_text(encoding="utf-8")

    def test_plus_de_cause_renvoyee_au_journal(self):
        for rel in ("pages/CalibrationPage.qml", "components/CalibResultsPanel.qml",
                    "pages/SyncPage.qml", "components/ContextSidePanel.qml"):
            self.assertNotIn("Cause dans le journal", self._read(rel), rel)

    def test_echelle_de_qualite_unique_dans_le_panneau(self):
        # « sous 1 px c'est excellent » contredisait l'échelle (excellente < 0,5 px).
        self.assertNotIn("sous 1 px c'est excellent", self._read("components/ContextSidePanel.qml"))

    def test_jargon_retire_des_libelles(self):
        # Lot T : l'aperçu à part est retiré avec son libellé ; la dernière
        # image lue s'affiche à la place du lecteur, sans texte.
        self.assertFalse((self.QML / "components" / "CalibCharucoPreviewPair.qml").exists())
        self.assertNotIn("paires équiréparties pour OpenCV", self._read("pages/CalibrationPage.qml"))

    def test_la_page_calibration_montre_la_cause_et_son_geste(self):
        page = self._read("pages/CalibrationPage.qml")
        for name in ("Calib.lastRunTitle", "Calib.lastRunDetail", "calibFailureAction"):
            self.assertIn(name, page)

    def test_la_page_synchro_porte_le_bandeau_du_flash(self):
        page = self._read("pages/SyncPage.qml")
        for name in ("syncFlashBand", "Sync.flashTitle", "Sync.validateFlash()",
                     "Sync.applyManualFromCurrent()", "Sync.nextFlashProposal()",
                     "quiet: Sync.flashMissing && !Sync.flashViewsMoved"):
            self.assertIn(name, page)

    def test_la_carte_verte_et_l_en_tete_disent_l_enregistre(self):
        # Relecture du 07/12 : elles lisaient les repères, que la proposition
        # « à vérifier » déplaçait.
        # Lot S : la carte verte du panneau répétait l'en-tête, elle est
        # retirée ; l'en-tête seul dit le décalage enregistré.
        panel = self._read("components/ContextSidePanel.qml")
        self.assertNotIn("syncResultBox", panel)
        self.assertNotIn(".arg(Sync.leftPinFrame).arg(Sync.rightPinFrame)", panel)
        page = self._read("pages/SyncPage.qml")
        self.assertIn(".arg(Sync.savedLeftFrame)", page)
        self.assertNotIn(".arg(Sync.leftPinFrame)", page)


if __name__ == "__main__":
    unittest.main()
