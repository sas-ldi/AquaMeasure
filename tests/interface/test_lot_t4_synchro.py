"""Lot T, équipe T4 : Synchronisation (essai Madagascar du 17/12/2026).

Flash : une lampe petite dans l'image se trouve sans cadre, par zones ; sans
rien autour du repère, la recherche va aussi au début et à la fin des vidéos.
E1 : le choix des vidéos s'ouvre sur le dossier commun. R-ERREUR : aucun
message technique à l'écran. Le lecteur (E3) et la ligne d'attente à l'écran
sont dans `test_lot_t4_synchro_qml` (le greffon QtMultimedia doit se charger
avant le moteur `aquameasure`, importé ici).

Les courbes `madagascar_*` de `data/courbes_flash` sont celles des vraies
vidéos (20260928_RoseGarden, 60 i/s, 1920 × 1440), lues sans cadre par
`detect_flash_frame(zones=True)` : mire LEFT 0001 / RIGHT 0000 (± 5 s autour
de l'image 0), prise de 3 min LEFT 0017 / RIGHT 0016 (début, puis fin).
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO = APP_ROOT.parent
for p in (str(APP_ROOT), str(Path(__file__).resolve().parent), str(REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)

import aquameasure  # noqa: E402
from aquameasure import (  # noqa: E402
    FLASH_GRID_COLS,
    FLASH_GRID_ROWS,
    FLASH_LEVEL_MISSING,
    FLASH_LEVEL_SURE,
    FLASH_ZONE_AMP_MIN,
    assess_flash_sync,
)
from src.backend import sync_service  # noqa: E402
from src.backend.sync_service import (  # noqa: E402
    SEARCH_END,
    SEARCH_PIN,
    SEARCH_START,
    SEARCH_TEXT,
    search_windows,
)
from src.controllers.sync_controller import SyncController  # noqa: E402
from src.util import paths  # noqa: E402
from src.util.human_errors import GENERIC_CAUSE, human_error_text  # noqa: E402

CURVES = Path(__file__).resolve().parent / "data" / "courbes_flash"
ZONES = FLASH_GRID_COLS * FLASH_GRID_ROWS
_APP = QApplication.instance() or QApplication([])


# ── Flash par zones : courbes fictives ──────────────────────────────────────

FPS = 60.0


def _fictive(flash_frame: int, zone: int | None, amp: float = 20.0, width: int = 12,
             n: int = 300, seed: int = 1):
    """Image entière presque plate, 48 zones bruitées ; un éclair dans une zone."""
    rng = np.random.default_rng(seed)
    idx = np.arange(n)
    zones = 100.0 + rng.normal(0.0, 0.15, (n, ZONES))
    if zone is not None:
        zones[flash_frame:flash_frame + width, zone] += amp
    # La lampe pèse 1/48 de l'image : rien de franc dans la moyenne entière,
    # où la houle et les poissons bougent davantage.
    whole = zones.mean(axis=1) + rng.normal(0.0, 0.6, n)
    return idx, whole, zones


class FlashParZonesTest(unittest.TestCase):
    def test_une_lampe_petite_se_trouve_dans_sa_zone(self):
        li, lb, lz = _fictive(73, 31, seed=1)
        ri, rb, rz = _fictive(72, 24, seed=2)
        whole = assess_flash_sync(li, lb, ri, rb, FPS, FPS)
        self.assertEqual(whole["level"], FLASH_LEVEL_MISSING, "sans zones : comme avant")
        v = assess_flash_sync(li, lb, ri, rb, FPS, FPS, lz, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_SURE, v)
        self.assertEqual((v["left_frame"], v["right_frame"], v["offset"]), (73, 72, -1))
        self.assertEqual(v["zones"], {"left": 31, "right": 24})
        np.testing.assert_array_equal(v["curves"][0], lz[:, 31])
        np.testing.assert_array_equal(v["curves"][1], rz[:, 24])

    def test_aucune_zone_franche_flash_non_trouve_comme_avant(self):
        li, lb, lz = _fictive(0, None, seed=3)
        ri, rb, rz = _fictive(0, None, seed=4)
        v = assess_flash_sync(li, lb, ri, rb, FPS, FPS, lz, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_MISSING)
        self.assertEqual(v["zones"], {"left": None, "right": None})
        self.assertEqual(v["missing"], ["gauche", "droite"])

    def test_un_eclair_d_un_seul_cote_ne_donne_rien(self):
        li, lb, lz = _fictive(73, 31, seed=5)
        ri, rb, rz = _fictive(0, None, seed=6)
        v = assess_flash_sync(li, lb, ri, rb, FPS, FPS, lz, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_MISSING)
        self.assertIsNone(v["offset"])

    def test_un_fremissement_net_mais_infime_n_est_pas_un_eclair(self):
        # Zone immobile (bruit quasi nul) : une variation d'un demi-niveau de
        # gris y est très « franche » sans être une lampe.
        amp = FLASH_ZONE_AMP_MIN / 4
        sides = []
        for frame, zone, seed in ((73, 31, 7), (72, 24, 8)):
            idx, whole, zones = _fictive(0, None, seed=seed)
            zones[:, zone] = 100.0 + np.random.default_rng(seed).normal(0.0, 0.005, len(idx))
            zones[frame:frame + 12, zone] += amp
            sides.append((idx, whole, zones))
        (li, lb, lz), (ri, rb, rz) = sides
        # La forme seule passerait : c'est bien l'amplitude qui écarte.
        self.assertTrue(any(c["shaped"] and c["frame"] == 73
                            for c in aquameasure._flash_candidates(li, lz[:, 31], FPS)))
        v = assess_flash_sync(li, lb, ri, rb, FPS, FPS, lz, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_MISSING, v)

    def test_un_flash_sur_dans_l_image_entiere_ne_passe_pas_par_les_zones(self):
        z = np.load(CURVES / "vrai_3_60cm_tous_les_tests.npz")
        li, lb, ri, rb, fps = z["li"], z["lb"], z["ri"], z["rb"], float(z["fps"])
        # Des zones qui diraient autre chose (éclair ailleurs) sont ignorées.
        _, _, lz = _fictive(150, 5, n=len(li), seed=9)
        _, _, rz = _fictive(200, 6, n=len(ri), seed=10)
        v = assess_flash_sync(li, lb, ri, rb, fps, fps, lz, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_SURE)
        self.assertEqual((v["left_frame"], v["right_frame"]), (73, 73))
        self.assertEqual(v["zones"], {"left": None, "right": None})

    def test_une_seule_vue_encadree_l_autre_est_jugee_par_zones(self):
        # Gauche encadrée : sa courbe est celle du cadre, sans zones.
        li, _, lz = _fictive(73, 31, seed=11)
        ri, rb, rz = _fictive(72, 24, seed=12)
        v = assess_flash_sync(li, lz[:, 31], ri, rb, FPS, FPS, None, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_SURE, v)
        self.assertEqual(v["zones"], {"left": None, "right": 24})
        self.assertEqual(v["offset"], -1)

    def test_la_lecture_rend_les_zones_d_une_vraie_video(self):
        import cv2

        with tempfile.TemporaryDirectory(prefix="flash_zones_") as tmp:
            path = str(Path(tmp) / "lampe.avi")
            w, h = 320, 240
            writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 30.0, (w, h))
            # Lampe dans la zone (ligne 3, colonne 7) : la dernière colonne.
            zw, zh = w // FLASH_GRID_COLS, h // FLASH_GRID_ROWS
            lamp = 3 * FLASH_GRID_COLS + 7
            for i in range(60):
                frame = np.full((h, w, 3), 90, dtype=np.uint8)
                if 20 <= i < 32:
                    frame[3 * zh:4 * zh, 7 * zw:8 * zw] = 200
                writer.write(frame)
            writer.release()
            flash, idx, b, zones = aquameasure.detect_flash_frame(path, 1.0, 5.0, zones=True)
            self.assertEqual(zones.shape, (len(idx), ZONES))
            np.testing.assert_allclose(zones.mean(axis=1), b, atol=1.0)
            self.assertEqual(int(np.argmax(zones[25] - zones[5])), lamp)
            self.assertGreater(zones[25, lamp] - zones[5, lamp], 80)
            # Ancien appel : trois valeurs, comme avant ; cadre : pas de zones.
            self.assertEqual(len(aquameasure.detect_flash_frame(path, 1.0, 5.0)), 3)
            roi = (7 / FLASH_GRID_COLS, 3 / FLASH_GRID_ROWS, 1 / FLASH_GRID_COLS, 1 / FLASH_GRID_ROWS)
            self.assertIsNone(aquameasure.detect_flash_frame(path, 1.0, 5.0, roi=roi, zones=True)[3])
            v = assess_flash_sync(idx, b, idx, b, 30.0, 30.0, zones, zones)
            self.assertEqual((v["level"], v["left_frame"], v["right_frame"]), (FLASH_LEVEL_SURE, 20, 20))


# ── Flash : les deux cas réels de Madagascar, sans cadre ────────────────────

def _real(name: str):
    """Courbes d'une vraie paire ; les zones manquent aux relevés d'avant le lot T."""
    z = np.load(CURVES / f"{name}.npz")
    lz, rz = (z[k].astype(float) if k in z else None for k in ("lz", "rz"))
    return z["li"], z["lb"].astype(float), z["ri"], z["rb"].astype(float), float(z["fps"]), lz, rz


class FlashMadagascarTest(unittest.TestCase):
    def test_mire_la_lampe_petite_est_trouvee_sans_cadre(self):
        li, lb, ri, rb, fps, lz, rz = _real("madagascar_mire_sans_cadre")
        self.assertEqual(assess_flash_sync(li, lb, ri, rb, fps, fps)["level"], FLASH_LEVEL_MISSING,
                         "l'image entière ne voit pas la lampe (l'échec de l'essai)")
        v = assess_flash_sync(li, lb, ri, rb, fps, fps, lz, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_SURE, v)
        self.assertEqual((v["left_frame"], v["right_frame"], v["offset"]), (73, 72, -1))

    def test_prise_de_3_min_rien_au_debut(self):
        li, lb, ri, rb, fps, lz, rz = _real("madagascar_prise_3min_debut")
        v = assess_flash_sync(li, lb, ri, rb, fps, fps, lz, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_MISSING, v)

    def test_prise_de_3_min_flash_a_la_fin(self):
        li, lb, ri, rb, fps, lz, rz = _real("madagascar_prise_3min_fin")
        v = assess_flash_sync(li, lb, ri, rb, fps, fps, lz, rz)
        self.assertEqual(v["level"], FLASH_LEVEL_SURE, v)
        self.assertEqual((v["left_frame"], v["right_frame"], v["offset"]), (8663, 8661, -2))

    def test_les_courbes_tracent_la_fenetre_lue(self):
        # Flash à la fin d'une vidéo de 8 730 images : la fenêtre lue occupe
        # toute la largeur (elle tenait dans les 7 % de droite).
        li, lb, ri, rb, fps, lz, rz = _real("madagascar_prise_3min_fin")
        img = aquameasure._draw_brightness_curves(li, lz[:, 31], ri, rz[:, 24], 8663, 8661)
        # Bande des courbes seules : sous les étiquettes, au-dessus des légendes.
        drawn = np.where(img[30:-25].max(axis=2) > 60)[1]
        self.assertLess(drawn.min(), img.shape[1] * 0.1)
        self.assertGreater(drawn.max(), img.shape[1] * 0.9)


# ── Où chercher : repère, début, fin ────────────────────────────────────────

class FenetresDeRechercheTest(unittest.TestCase):
    def test_repere_au_debut_la_fin_s_ajoute(self):
        self.assertEqual(search_windows(0.0, 0.0, 5.0, 145.5, 145.5),
                         [(SEARCH_PIN, 0.0, 0.0), (SEARCH_END, 140.5, 140.5)])

    def test_repere_au_milieu_debut_puis_fin(self):
        self.assertEqual([w[0] for w in search_windows(60.0, 61.0, 5.0, 145.5, 150.0)],
                         [SEARCH_PIN, SEARCH_START, SEARCH_END])
        self.assertEqual(search_windows(60.0, 61.0, 5.0, 145.5, 150.0)[2], (SEARCH_END, 140.5, 145.0))

    def test_repere_a_la_fin_seul_le_debut_s_ajoute(self):
        self.assertEqual([w[0] for w in search_windows(141.0, 141.0, 5.0, 145.5, 145.5)],
                         [SEARCH_PIN, SEARCH_START])

    def test_video_courte_ou_duree_inconnue_une_seule_lecture(self):
        self.assertEqual([w[0] for w in search_windows(0.0, 0.0, 5.0, 4.0, 4.0)], [SEARCH_PIN])
        self.assertEqual([w[0] for w in search_windows(0.0, 0.0, 5.0, 0.0, 0.0)], [SEARCH_PIN])


class _CamDir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_t4_")
        self.cam = Path(self._tmp.name)
        self._patches = [
            patch.object(paths, "camera_params_dir", lambda: self.cam),
            patch.object(paths, "cam_param", lambda name: self.cam / name),
            patch.object(paths, "ensure_camera_params_dir", lambda: None),
            patch.object(paths, "bind_engine_root", lambda: None),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self._tmp.cleanup()


class RechercheAuDebutEtALaFinTest(_CamDir):
    """Le fil de synchro : rien autour du repère, le flash de la fin sert."""

    def _run(self, by_window: dict, durations=(145.5, 145.5), fail_at=None, pin_s=0.0):
        calls, stages, got = [], [], {}

        def fake_detect(path, search_center_s=0.0, zones=False, **_kw):
            calls.append((Path(path).name, search_center_s, zones))
            where = (SEARCH_PIN if search_center_s == pin_s
                     else SEARCH_START if search_center_s == 5.0 else SEARCH_END)
            if where == fail_at:
                raise RuntimeError("Trop peu de frames dans la fenêtre")
            li, lb, ri, rb, _fps, lz, rz = _real(by_window[where])
            idx, b, grid = (li, lb, lz) if path == "g.mp4" else (ri, rb, rz)
            # Relevé sans zones : les trois valeurs d'avant le lot T.
            return (0, idx, b) if grid is None else (0, idx, b, grid)

        with patch.object(aquameasure, "detect_flash_frame", fake_detect), \
                patch.object(sync_service, "_video_fps", lambda _p: 60.0), \
                patch.object(sync_service, "_video_duration_s",
                             lambda p: durations[0] if p == "g.mp4" else durations[1]):
            w = sync_service.SyncWorker("g.mp4", "d.mp4", pin_s, pin_s, 5.0)
            w.flashVerdict.connect(lambda v: got.__setitem__("verdict", v))
            w.syncResult.connect(lambda *a: got.__setitem__("result", a))
            w.error.connect(lambda e: got.__setitem__("error", e))
            w.stage.connect(stages.append)
            w.run()
        return calls, stages, got

    def test_prise_de_3_min_le_flash_de_la_fin_est_enregistre(self):
        calls, stages, got = self._run({SEARCH_PIN: "madagascar_prise_3min_debut",
                                        SEARCH_END: "madagascar_prise_3min_fin"})
        self.assertEqual(calls, [("g.mp4", 0.0, True), ("d.mp4", 0.0, True),
                                 ("g.mp4", 140.5, True), ("d.mp4", 140.5, True)])
        self.assertEqual(stages, [f"{SEARCH_TEXT[SEARCH_PIN]}, caméra gauche",
                                  f"{SEARCH_TEXT[SEARCH_PIN]}, caméra droite",
                                  f"{SEARCH_TEXT[SEARCH_END]}, caméra gauche",
                                  f"{SEARCH_TEXT[SEARCH_END]}, caméra droite"])
        self.assertEqual(got["result"], (8663, 8661, -2))
        self.assertEqual(got["verdict"]["searched"], [SEARCH_PIN, SEARCH_END])
        self.assertNotIn("curves", got["verdict"], "le verdict envoyé à l'écran reste léger")
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [8663, 8661])

    def test_un_flash_sur_a_la_fin_l_emporte_sur_un_doute_au_debut(self):
        calls, _stages, got = self._run({SEARCH_PIN: "madagascar_prise_3min_debut",
                                         SEARCH_START: "vrai_4_80cm_tous_les_tests",
                                         SEARCH_END: "madagascar_prise_3min_fin"}, pin_s=60.0)
        self.assertEqual([c[1] for c in calls], [60.0, 60.0, 5.0, 5.0, 140.5, 140.5])
        self.assertEqual(got["verdict"]["searched"], [SEARCH_PIN, SEARCH_START, SEARCH_END])
        self.assertEqual(got["result"], (8663, 8661, -2))

    def test_sans_flash_sur_le_premier_doute_trouve_attend_la_personne(self):
        _calls, _stages, got = self._run({SEARCH_PIN: "madagascar_prise_3min_debut",
                                          SEARCH_START: "vrai_4_80cm_tous_les_tests",
                                          SEARCH_END: "madagascar_prise_3min_debut"}, pin_s=60.0)
        self.assertEqual(got["verdict"]["level"], aquameasure.FLASH_LEVEL_CHECK)
        self.assertEqual((got["verdict"]["left_frame"], got["verdict"]["right_frame"]), (33, 79))
        self.assertNotIn("result", got)
        self.assertFalse((self.cam / "sync_frames.npy").exists())

    def test_un_doute_autour_du_repere_arrete_la_recherche(self):
        calls, _stages, got = self._run({SEARCH_PIN: "vrai_4_80cm_tous_les_tests"})
        self.assertEqual(len(calls), 2, "quelque chose autour du repère : on ne lit pas la fin")
        self.assertEqual(got["verdict"]["level"], aquameasure.FLASH_LEVEL_CHECK)
        self.assertNotIn("result", got)

    def test_mire_trouvee_autour_du_repere_une_seule_lecture(self):
        calls, _stages, got = self._run({SEARCH_PIN: "madagascar_mire_sans_cadre"})
        self.assertEqual(len(calls), 2)
        self.assertEqual(got["result"], (73, 72, -1))

    def test_rien_nulle_part_flash_non_trouve_rien_d_ecrit(self):
        _calls, _stages, got = self._run({SEARCH_PIN: "madagascar_prise_3min_debut",
                                          SEARCH_END: "madagascar_prise_3min_debut"})
        self.assertNotIn("result", got)
        self.assertEqual(got["verdict"]["level"], FLASH_LEVEL_MISSING)
        self.assertEqual(got["verdict"]["searched"], [SEARCH_PIN, SEARCH_END])
        self.assertFalse((self.cam / "sync_frames.npy").exists())

    def test_fin_illisible_le_verdict_du_repere_reste(self):
        _calls, _stages, got = self._run({SEARCH_PIN: "madagascar_prise_3min_debut"}, fail_at=SEARCH_END)
        self.assertNotIn("error", got)
        self.assertEqual(got["verdict"]["level"], FLASH_LEVEL_MISSING)
        self.assertEqual(got["verdict"]["searched"], [SEARCH_PIN])

    def test_repere_illisible_l_erreur_se_dit(self):
        _calls, _stages, got = self._run({}, fail_at=SEARCH_PIN)
        self.assertIn("Trop peu de frames", got["error"])
        self.assertNotIn("verdict", got)


# ── Contrôleur : attente, annulation, erreurs, dossier de départ ───────────

class _FakeSessions:
    def __init__(self, start: str):
        self.start, self.remembered = start, []

    def videoStartFolder(self):  # noqa: N802 - même nom que le vrai
        return self.start

    def rememberVideoFolder(self, path):  # noqa: N802
        self.remembered.append(path)


class _FakeApp(QObject):
    def __init__(self, sessions=None):
        super().__init__()
        self._sessions, self.notices = sessions, []

    def sessions(self):
        return self._sessions

    def notify(self, kind, text, detail=""):
        self.notices.append((kind, text))


class ControleurTest(_CamDir):
    def setUp(self):
        super().setUp()
        self.sessions = _FakeSessions("D:/terrain/RoseGarden")
        self.app = _FakeApp(self.sessions)
        self.sync = SyncController(self.app)
        _APP.processEvents()

    def test_e1_le_choix_s_ouvre_sur_le_dossier_commun_et_le_retient(self):
        picked = "E:/autre/LEFT/Runcam6_0001.MP4"
        with patch("src.controllers.sync_controller.QFileDialog.getOpenFileName",
                   return_value=(picked, "")) as picker, \
                patch.object(self.sync, "setUserVideo") as chosen:
            self.sync.pickLeftVideo()
            self.sync.pickRightVideo()
        self.assertEqual([c.args[2] for c in picker.call_args_list], ["D:/terrain/RoseGarden"] * 2)
        self.assertEqual([c.args[1] for c in picker.call_args_list], ["Vidéo gauche", "Vidéo droite"])
        self.assertEqual(self.sessions.remembered, [picked, picked])
        self.assertEqual([c.args for c in chosen.call_args_list], [(True, picked), (False, picked)])

    def test_e1_choix_annule_rien_n_est_retenu(self):
        with patch("src.controllers.sync_controller.QFileDialog.getOpenFileName", return_value=("", "")), \
                patch.object(self.sync, "setUserVideo") as chosen:
            self.sync.pickLeftVideo()
        self.assertEqual(self.sessions.remembered, [])
        chosen.assert_not_called()

    def test_e1_sans_session_le_systeme_decide(self):
        lone = SyncController()
        with patch("src.controllers.sync_controller.QFileDialog.getOpenFileName",
                   return_value=("", "")) as picker:
            lone.pickLeftVideo()
        self.assertEqual(picker.call_args.args[2], "")

    def test_la_ligne_d_attente_dit_ce_qui_se_lit(self):
        seen = []
        self.sync.progressChanged.connect(lambda: seen.append((self.sync.progressText, self.sync.progress)))
        self.sync._service.stage.emit(f"{SEARCH_TEXT[SEARCH_END]}, caméra droite")
        self.sync._service.progress.emit(62)
        self.assertEqual(seen[-1], ("Recherche du flash à la fin des vidéos, caméra droite", 62))
        self.sync._left = self.sync._right = "x.mp4"
        with patch.object(self.sync._service, "run_sync"):
            self.sync.runDetect(0.0, 0.0, 5.0)
        self.assertEqual((self.sync.progressText, self.sync.progress), ("", 0))

    def test_annuler_arrete_la_lecture_et_rend_l_etape(self):
        self.sync._left = self.sync._right = "x.mp4"
        with patch.object(self.sync._service, "run_sync"), \
                patch.object(self.sync._service, "cancel") as cancel:
            self.sync.runDetect(0.0, 0.0, 5.0)
            self.assertTrue(self.sync.busy)
            self.assertEqual(self.sync.step, 1)
            self.sync.cancelDetect()
            cancel.assert_called_once_with()
        # Le fil s'arrête à l'image suivante et rend la main sans verdict.
        self.sync._service.finished.emit()
        self.assertFalse(self.sync.busy)
        self.assertEqual(self.sync.step, 0)

    def test_annuler_garde_la_synchro_enregistree(self):
        np.save(self.cam / "sync_frames.npy", np.array([73, 72]))
        self.sync._left = self.sync._right = "x.mp4"
        with patch.object(self.sync._service, "run_sync"):
            self.sync.runDetect(0.0, 0.0, 5.0)
        self.sync._service.finished.emit()
        self.assertEqual(self.sync.step, 2)
        self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [73, 72])

    def test_le_service_demande_l_arret_du_fil(self):
        service = sync_service.SyncService()
        service.cancel()  # sans fil : rien
        with patch.object(sync_service.SyncWorker, "start"), \
                patch.object(sync_service.SyncWorker, "isRunning", return_value=True), \
                patch.object(sync_service.SyncWorker, "requestInterruption") as stop:
            service.run_sync("g.mp4", "d.mp4", 0.0, 0.0, 5.0)
            service.cancel()
        stop.assert_called_once_with()

    def test_erreur_technique_traduite_a_l_ecran_detail_au_journal(self):
        raw = ("[!] Synchronisation : OpenCV(4.10.0) alloc.cpp:73: error: (-4:Insufficient memory) "
               "Failed to allocate 8294400 bytes in function 'cv::OutOfMemoryError'")
        left = self.cam / "g.mp4"
        left.write_bytes(b"x")
        self.sync._left = self.sync._right = str(left)
        self.sync._busy = True
        self.sync._service.error.emit(raw)
        shown = [text for _kind, text in self.app.notices]
        self.assertEqual(shown, ["Mémoire insuffisante : fermez d'autres applications puis relancez."])
        for word in ("alloc.cpp", "OpenCV", "cv::", "bytes"):
            self.assertNotIn(word, shown[0])
        self.assertIn(raw, self.sync.logs.fullText)
        self.assertFalse(self.sync.busy)

    def test_video_disparue_la_cause_est_le_fichier(self):
        self.sync._left = str(self.cam / "partie.mp4")
        self.sync._right = str(self.cam / "partie_d.mp4")
        self.sync._service.error.emit(f"[!] Synchronisation : Impossible d'ouvrir : {self.sync._left}")
        shown = [text for _kind, text in self.app.notices]
        self.assertEqual(shown, [human_error_text(FileNotFoundError("x"))])
        self.assertTrue(shown[0].startswith("Fichier introuvable"))
        self.assertNotIn(GENERIC_CAUSE, shown[0])

    def test_flash_non_trouve_dit_ou_l_on_a_cherche(self):
        missing = {"level": FLASH_LEVEL_MISSING, "is_missing": True, "is_sure": False, "is_check": False,
                   "missing": ["gauche", "droite"], "left_frame": None, "right_frame": None,
                   "offset": None, "reasons": [], "roi_sides": []}
        self.sync._on_flash_verdict(dict(missing, searched=[SEARCH_PIN, SEARCH_END]))
        self.assertTrue(self.sync.flashDetail.startswith(
            "Aucun éclair net à ± 5 s du repère, ni à la fin. Placez les deux vidéos"))
        self.sync._on_flash_verdict(dict(missing, searched=[SEARCH_PIN, SEARCH_START, SEARCH_END]))
        self.assertIn("du repère, ni au début, ni à la fin.", self.sync.flashDetail)
        self.sync._on_flash_verdict(dict(missing, searched=[SEARCH_PIN]))
        self.assertIn("du repère. Placez", self.sync.flashDetail)


if __name__ == "__main__":
    unittest.main()
