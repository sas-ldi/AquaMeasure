"""La synchronisation ne s'invente pas de flash (retour terrain du 07/12/2026, F3).

Sur deux copies sans flash, le plus fort front montant de chaque vidéo (du
bruit) donnait « Décalage : −18 images » en vert, et la calibration était
ensuite rejetée. Règle : la détection a un indice de confiance. Sous le seuil,
« Flash non trouvé » et rien d'écrit ; un doute est « à vérifier », rien d'écrit
avant le geste de la personne ; seul un flash sûr s'enregistre seul.

Les courbes de `data/courbes_flash` sont celles des vraies vidéos d'essai
(`mesure poisson/video`, fenêtre ± 5 s autour de l'image 0, mesurées le
07/12/2026 avec `detect_flash_frame`) et des copies sans flash du jeu par profil.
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
REPO = APP_ROOT.parent
for p in (str(APP_ROOT), str(REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)

import aquameasure  # noqa: E402
from aquameasure import (  # noqa: E402
    FLASH_LEVEL_CHECK,
    FLASH_LEVEL_MISSING,
    FLASH_LEVEL_SURE,
    assess_flash_sync,
)
from src.backend import sync_service  # noqa: E402
from src.controllers.sync_controller import SyncController  # noqa: E402
from src.util import paths  # noqa: E402

CURVES = Path(__file__).resolve().parent / "data" / "courbes_flash"


def _curves(name: str):
    z = np.load(CURVES / f"{name}.npz")
    return z["li"], z["lb"], z["ri"], z["rb"], float(z["fps"])


def _assess(name: str) -> dict:
    li, lb, ri, rb, fps = _curves(name)
    return assess_flash_sync(li, lb, ri, rb, fps, fps)


class FlashConfidenceOnRealCurvesTest(unittest.TestCase):
    def test_les_vrais_flashs_restent_surs_et_aux_memes_images(self):
        # Images trouvées par l'ancienne détection, juste sur ces quatre paires.
        for name, frames in (
            ("vrai_1_60cm_petite_mire", (74, 73)),
            ("vrai_2_60cm_grande_mire", (73, 73)),
            ("vrai_3_60cm_tous_les_tests", (73, 73)),
            ("vrai_runcam_0045_0047", (79, 76)),
        ):
            with self.subTest(name):
                v = _assess(name)
                self.assertEqual(v["level"], FLASH_LEVEL_SURE, v)
                self.assertEqual((v["left_frame"], v["right_frame"]), frames)

    def test_les_copies_sans_flash_ne_donnent_aucun_decalage(self):
        v = _assess("copie_sans_flash_mire")
        self.assertEqual(v["level"], FLASH_LEVEL_MISSING)
        self.assertIsNone(v["offset"])
        self.assertEqual(v["missing"], ["gauche", "droite"])

    def test_un_flash_noye_dans_une_scene_agitee_est_a_verifier_et_juste(self):
        # 4_80cm : l'ancienne détection prenait l'image 300 (bord de la
        # fenêtre) à gauche, soit −221 images en vert. Le flash est en 33 / 79.
        v = _assess("vrai_4_80cm_tous_les_tests")
        self.assertEqual(v["level"], FLASH_LEVEL_CHECK)
        self.assertEqual((v["left_frame"], v["right_frame"]), (33, 79))
        self.assertTrue(v["reasons"])

    def test_une_personne_qui_passe_n_est_pas_un_flash_sur(self):
        # Relecture du 07/12 : runcam 0045/0047 à ± 15 s donnait « sûr »
        # 435/420 (−15), une personne devant les caméras. Le flash (lampe
        # allumée, vu à l'œil) est en 79/76 : il est proposé d'abord.
        v = _assess("vrai_runcam_0045_0047_15s")
        self.assertEqual(v["level"], FLASH_LEVEL_CHECK, v)
        first = v["proposals"][0]
        self.assertEqual((first["left_frame"], first["right_frame"]), (79, 76))
        self.assertIn(-15, [p["offset"] for p in v["proposals"]])
        self.assertTrue(any("pas un vrai éclair" in r or "comparable" in r for r in v["reasons"]))
        # À ± 60 s, la même scène ne passe jamais au vert.
        self.assertEqual(_assess("vrai_runcam_0045_0047_60s")["level"], FLASH_LEVEL_CHECK)

    def test_un_sur_est_toujours_le_vrai_flash_a_toutes_les_fenetres(self):
        # Images du flash vérifiées sur les vraies vidéos d'essai.
        truth = {
            "vrai_1_60cm_petite_mire": (74, 73), "vrai_1_60cm_petite_mire_60s": (74, 73),
            "vrai_2_60cm_grande_mire": (73, 73), "vrai_3_60cm_tous_les_tests": (73, 73),
            "vrai_3_60cm_tous_les_tests_60s": (73, 73), "vrai_4_80cm_tous_les_tests": (33, 79),
            "vrai_4_80cm_tous_les_tests_15s": (33, 79), "vrai_runcam_0045_0047": (79, 76),
            "vrai_runcam_0045_0047_15s": (79, 76), "vrai_runcam_0045_0047_60s": (79, 76),
        }
        for name, frames in truth.items():
            with self.subTest(name):
                v = _assess(name)
                if v["level"] == FLASH_LEVEL_SURE:
                    self.assertEqual((v["left_frame"], v["right_frame"]), frames)
                    self.assertEqual(len(v["proposals"]), 1)
        # Fenêtre de 60 s : le flash de 3_60cm reste la première proposition.
        v = _assess("vrai_3_60cm_tous_les_tests_60s")
        self.assertEqual((v["proposals"][0]["left_frame"], v["proposals"][0]["right_frame"]), (73, 73))

    def test_la_prise_du_site_propose_ses_eclairs_a_verifier(self):
        # gauche.MP4 / droite.MP4 (prise de la recette) : deux éclairs brefs,
        # d'autres changements de lumière comparables à gauche.
        v = _assess("copie_prise_gd")
        self.assertEqual(v["level"], FLASH_LEVEL_CHECK)
        self.assertEqual((v["proposals"][0]["left_frame"], v["proposals"][0]["right_frame"]), (30, 44))
        self.assertGreater(len(v["proposals"]), 1)

    def test_du_bruit_seul_n_est_jamais_un_flash(self):
        rng = np.random.default_rng(7)
        idx = np.arange(601)
        for seed in range(5):
            rng = np.random.default_rng(seed)
            b = 110 + np.cumsum(rng.normal(0, 0.08, idx.size))
            v = assess_flash_sync(idx, b, idx, b[::-1].copy(), 60.0, 60.0)
            self.assertEqual(v["level"], FLASH_LEVEL_MISSING, seed)

    def test_un_front_au_bord_de_la_fenetre_n_est_pas_un_flash(self):
        idx = np.arange(301)
        b = np.full(idx.size, 100.0) + np.random.default_rng(1).normal(0, 0.05, idx.size)
        b[-1] += 20.0  # montée sur la dernière image : impossible de la voir retomber
        flash = b.copy()
        flash[100:112] += 20.0
        v = assess_flash_sync(idx, b, idx, flash, 60.0, 60.0)
        self.assertEqual(v["level"], FLASH_LEVEL_MISSING)
        self.assertEqual(v["missing"], ["gauche"])


class _Base(unittest.TestCase):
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


class SyncWorkerWritesOnlySureFlashTest(_Base):
    """Le service n'écrit `sync_frames.npy` que pour un flash sûr."""

    def _run(self, name: str):
        li, lb, ri, rb, fps = _curves(name)
        answers = iter([(0, li, lb), (0, ri, rb)])
        orig_detect, orig_fps = aquameasure.detect_flash_frame, sync_service._video_fps
        orig_bind = paths.bind_engine_root
        aquameasure.detect_flash_frame = lambda *a, **k: next(answers)
        sync_service._video_fps = lambda _p: fps
        paths.bind_engine_root = lambda: None
        got = {"verdict": None, "result": None}
        try:
            w = sync_service.SyncWorker("g.mp4", "d.mp4", 0.0, 0.0, 5.0)
            w.flashVerdict.connect(lambda v: got.__setitem__("verdict", v))
            w.syncResult.connect(lambda *a: got.__setitem__("result", a))
            w.run()
        finally:
            aquameasure.detect_flash_frame = orig_detect
            sync_service._video_fps = orig_fps
            paths.bind_engine_root = orig_bind
        return got

    def test_copie_sans_flash_rien_n_est_ecrit(self):
        got = self._run("copie_sans_flash_mire")
        self.assertFalse((self.cam / "sync_frames.npy").exists())
        self.assertIsNone(got["result"])
        self.assertEqual(got["verdict"]["level"], FLASH_LEVEL_MISSING)

    def test_flash_douteux_rien_n_est_ecrit_avant_validation(self):
        got = self._run("vrai_4_80cm_tous_les_tests")
        self.assertFalse((self.cam / "sync_frames.npy").exists())
        self.assertIsNone(got["result"])
        self.assertEqual(got["verdict"]["level"], FLASH_LEVEL_CHECK)

    def test_flash_sur_enregistre_comme_avant(self):
        got = self._run("vrai_3_60cm_tous_les_tests")
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [73, 73])
        self.assertEqual(got["result"], (73, 73, 0))


class SyncControllerFlashStatesTest(_Base):
    def setUp(self):
        super().setUp()
        self.sync = SyncController()
        self.sync._left, self.sync._right = "g.mp4", "d.mp4"
        self.sync._left_fc = self.sync._right_fc = 600
        self.sync._left_out = self.sync._right_out = 599
        self.sync._left_cur = self.sync._right_cur = 0
        self.applied = []
        self.sync.syncApplied.connect(lambda l, r: self.applied.append((l, r)))

    def test_flash_non_trouve_est_dit_sans_decalage_ni_vert(self):
        self.sync._on_flash_verdict(_assess("copie_sans_flash_mire"))
        self.assertTrue(self.sync.flashMissing)
        self.assertEqual(self.sync.flashTitle, "Flash non trouvé")
        self.assertIn("calez-les", self.sync.flashDetail)
        self.assertNotIn("reste en place", self.sync.flashDetail)
        # Étape « Résultat » jamais atteinte : pas de carte verte.
        self.assertLess(self.sync.step, 2)
        self.assertEqual(self.applied, [])

    def test_le_geste_manuel_sort_de_l_etat_introuvable(self):
        self.sync._on_flash_verdict(_assess("copie_sans_flash_mire"))
        self.sync.applyManualFromCurrent()  # vraies copies : même image clé, décalage 0
        self.assertFalse(self.sync.flashMissing)
        self.assertEqual(self.sync.syncOffset, 0)
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [0, 0])
        self.assertEqual(len(self.applied), 1)

    def test_flash_a_verifier_montre_les_deux_images_puis_se_valide(self):
        self.sync._on_flash_verdict(_assess("vrai_4_80cm_tous_les_tests"))
        self.assertTrue(self.sync.flashNeedsCheck)
        self.assertIn("à vérifier", self.sync.flashTitle)
        self.assertIn("+46 images", self.sync.flashTitle)
        self.assertEqual((self.sync.leftCurrentFrame, self.sync.rightCurrentFrame), (33, 79))
        self.assertTrue(self.sync.flashReasons)
        self.assertLess(self.sync.step, 2)
        self.assertEqual(self.applied, [])
        self.sync.validateFlash()
        self.assertFalse(self.sync.flashNeedsCheck)
        self.assertEqual(self.sync.step, 2)
        self.assertEqual(self.sync.syncOffset, 46)
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [33, 79])
        self.assertEqual(len(self.applied), 1)

    def test_un_doute_garde_la_synchro_deja_enregistree(self):
        self.sync.applyManual(10, 13)
        self.sync._on_flash_verdict(_assess("copie_sans_flash_mire"))
        self.assertEqual(self.sync.step, 2)
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [10, 13])
        self.assertIn("La synchro enregistrée (+3 images) reste en place.", self.sync.flashDetail)

    def test_a_verifier_sur_une_synchro_enregistree_ne_melange_rien(self):
        # Relecture du 07/12 : la carte verte disait « 3 images » avec les
        # images de la proposition (33 / 79).
        self.sync.applyManual(10, 13)
        self.sync._on_flash_verdict(_assess("vrai_4_80cm_tous_les_tests"))
        self.assertTrue(self.sync.flashNeedsCheck)
        self.assertEqual(self.sync.syncOffset, 3)
        self.assertEqual((self.sync.savedLeftFrame, self.sync.savedRightFrame), (10, 13))
        self.assertEqual((self.sync.leftPinFrame, self.sync.rightPinFrame), (10, 13))
        self.assertEqual((self.sync.flashLeftFrame, self.sync.flashRightFrame), (33, 79))
        self.assertEqual((self.sync.leftCurrentFrame, self.sync.rightCurrentFrame), (33, 79))
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [10, 13])

    def test_le_decalage_affiche_du_panneau_suit_les_lecteurs(self):
        # Capture du 07/12 : « décalage de −66 images à l'écran » pour −3 :
        # le signal ne partait que quand l'état « déplacé » changeait.
        self.sync.applyManual(10, 13)
        seen = []
        self.sync.syncDirtyChanged.connect(lambda: seen.append(self.sync.pendingSyncOffset))
        self.sync.seekLeft(20)
        self.sync.seekRight(30)
        self.sync.seekRight(17)
        self.assertTrue(self.sync.syncDirty)
        self.assertEqual(seen[-1], -3)

    def test_valider_enregistre_les_images_affichees_si_deplacees(self):
        self.sync._on_flash_verdict(_assess("vrai_4_80cm_tous_les_tests"))
        self.assertFalse(self.sync.flashViewsMoved)
        self.sync.seekLeft(35)
        self.assertTrue(self.sync.flashViewsMoved)
        self.assertIn("décalage affiché (+44 images)", self.sync.flashDetail)
        self.sync.validateFlash()
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [35, 79])
        self.assertEqual(self.sync.syncOffset, 44)

    def test_les_propositions_se_parcourent(self):
        self.sync._on_flash_verdict(_assess("vrai_runcam_0045_0047_15s"))
        n = self.sync.flashProposalCount
        self.assertGreater(n, 1)
        self.assertEqual((self.sync.leftCurrentFrame, self.sync.rightCurrentFrame), (79, 76))
        self.sync.nextFlashProposal()
        self.assertEqual(self.sync.flashProposalIndex, 1)
        self.assertEqual((self.sync.leftCurrentFrame, self.sync.rightCurrentFrame),
                         (self.sync.flashLeftFrame, self.sync.flashRightFrame))
        self.assertFalse(self.sync.flashViewsMoved)
        self.assertIn(f"Proposition 2 sur {n}", self.sync.flashDetail)

    def test_flash_introuvable_les_vues_doivent_bouger_avant_le_calage(self):
        self.sync._on_flash_verdict(_assess("copie_sans_flash_mire"))
        self.assertFalse(self.sync.flashViewsMoved)
        self.sync.seekLeft(12)
        self.sync.seekRight(12)
        self.assertTrue(self.sync.flashViewsMoved)
        self.assertIn("Vidéos déplacées", self.sync.flashDetail)

    def test_nouvelle_detection_ou_contexte_efface_le_verdict(self):
        self.sync._on_flash_verdict(_assess("copie_sans_flash_mire"))
        self.sync._reset_state()
        self.assertEqual(self.sync.flashState, "")


class ScreenNeverLoadsEngineTest(unittest.TestCase):
    """Lire l'état du flash ne charge pas le moteur (qui charge PyQt6).

    Première version du lot : les propriétés importaient `aquameasure` ;
    lues par le QML au chargement de la fenêtre, elles chargeaient PyQt6, et
    ses bibliothèques Qt cassaient les greffons de PySide6 (icônes SVG non
    décodées, « QtQuick.Dialogs » introuvable dans test_lot_m_mesure).
    """

    def test_les_proprietes_du_flash_ne_chargent_pas_pyqt6(self):
        import subprocess

        code = (
            "import os, sys\n"
            "os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')\n"
            "from PySide6.QtWidgets import QApplication\n"
            "app = QApplication([])\n"
            "from src.controllers.sync_controller import SyncController\n"
            "s = SyncController()\n"
            "s._on_flash_verdict({'level': 'x', 'is_missing': True, 'missing': ['droite']})\n"
            "_ = (s.flashState, s.flashNeedsCheck, s.flashMissing, s.flashTitle, s.flashDetail,\n"
            "     s.flashReasons, s.flashLeftFrame, s.flashRightFrame)\n"
            "s.validateFlash()\n"
            "print('PyQt6' in sys.modules, 'aquameasure' in sys.modules)\n"
        )
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(APP_ROOT), str(REPO))))
        out = subprocess.run([sys.executable, "-c", code], cwd=str(APP_ROOT), env=env,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip().splitlines()[-1], "False False", out.stderr)


if __name__ == "__main__":
    unittest.main()
