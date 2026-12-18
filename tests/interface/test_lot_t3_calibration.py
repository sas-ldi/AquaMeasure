"""Lot T, équipe T3 : règles de la page Calibration (cadrage `32-lot-t-ressenti.md`).

- E5 : l'écartement réglé est gravé avec la calibration au moment du calcul ;
  un écart de plus de 10 % est dit par la qualité globale, sans blocage, et
  jamais jugé sur le réglage global pour une calibration passée.
- E6, E7, E9 : l'aperçu montre la dernière paire lue, chaque image de son
  côté, au plus toutes les 250 ms par le temps ; la ligne d'attente dit
  « Image n / N », numérotée côté gauche.
- Disque : images de contrôle écrites une fois, en JPEG réduit, pour les
  paires retenues.
- Lancer : grisé sans synchro, avec la cause de la règle de la session.
- R-ERREUR : jamais le message brut du moteur à l'écran.
- E1 : le choix des vidéos s'ouvre sur le dossier commun et le retient.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for candidate in (REPO_ROOT, APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import numpy as np  # noqa: E402
from PySide6.QtCore import QObject  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.backend import calib_service as cs  # noqa: E402
from src.controllers import calibration_controller as cc  # noqa: E402
from src.controllers.settings_controller import CHARUCO_PRESETS, SettingsController  # noqa: E402
from src.util import human_errors, paths, session_rules  # noqa: E402

import cv2 as cv  # noqa: E402

import aquameasure as am  # noqa: E402

SCAN_PHASE = "Étape 2 - scan v2 + détection ChArUco"


def _write_calibration(directory: Path, baseline_mm: float, nominal_mm: float | None,
                       rmse: float = 0.3) -> None:
    mtx = np.array([[800.0, 0, 32], [0, 800.0, 24], [0, 0, 1]])
    for name, value in (("mtx1.npy", mtx), ("mtx2.npy", mtx), ("dist1.npy", np.zeros(5)),
                        ("dist2.npy", np.zeros(5)), ("R.npy", np.eye(3)),
                        ("T.npy", np.array([[-float(baseline_mm)], [0.0], [0.0]])),
                        ("stereo_rmse.npy", np.asarray([rmse]))):
        np.save(directory / name, value)
    meta = {"stereo_rmse": rmse, "baseline_mm": float(baseline_mm)}
    if nominal_mm is not None:
        meta["nominal_baseline_mm"] = float(nominal_mm)
    (directory / "calib_meta.json").write_text(json.dumps(meta), encoding="utf-8")


class BaselineRuleTest(unittest.TestCase):
    def test_598_mm_pour_600_regles_ne_dit_rien(self):
        self.assertEqual(session_rules.baseline_rule(598.0, 600.0), {"ok": True, "cause": ""})

    def test_ecart_de_plus_de_10_pour_cent_dit_sa_cause(self):
        rule = session_rules.baseline_rule(452.0, 600.0)
        self.assertFalse(rule["ok"])
        self.assertEqual(rule["cause"], "Écartement mesuré 452 mm, réglé 600 mm.")
        self.assertFalse(session_rules.baseline_rule(670.0, 600.0)["ok"])

    def test_la_borne_est_la_tolerance_de_la_regle(self):
        nominal = 600.0
        edge = nominal * (1 + session_rules.BASELINE_TOLERANCE)
        self.assertTrue(session_rules.baseline_rule(edge, nominal)["ok"])
        self.assertFalse(session_rules.baseline_rule(edge + 1.0, nominal)["ok"])

    def test_sans_valeur_gravee_rien_a_dire(self):
        self.assertTrue(session_rules.baseline_rule(452.0, 0.0)["ok"])
        self.assertTrue(session_rules.baseline_rule(-1.0, 600.0)["ok"])


class _App(QObject):
    """Le parent du contrôleur : les messages et le dossier de départ commun."""

    def __init__(self):
        super().__init__()
        self.notices = []
        self.start = ""
        self.remembered = []

    def notify(self, kind, text, details=""):
        self.notices.append((kind, text, details))

    def sessions(self):
        return self

    def videoStartFolder(self):  # noqa: N802 - API de SessionController
        return self.start

    def rememberVideoFolder(self, path):  # noqa: N802 - API de SessionController
        self.remembered.append(path)


class ControllerRulesTest(unittest.TestCase):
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
        self.parent = _App()
        self.settings = SettingsController()
        self.calib = cc.CalibrationController(self.settings, self.parent)
        self.started = []
        self.calib._service.run_calibration = self.started.append
        self.calib._service.is_running = lambda: False
        self.calib._file_logger.start_session = lambda header: self.cam / "calib.log"

    def _pair(self, synced: bool) -> None:
        self.calib._left, self.calib._right = "g.mp4", "d.mp4"
        self.calib._videos_from_sync = synced
        self.calib.bothVideosSelectedChanged.emit()
        self.calib.syncImportChanged.emit()

    # ── E5 ───────────────────────────────────────────────────────────────
    def test_l_ecartement_regle_part_avec_le_calcul(self):
        self.settings.stereoNominalBaselineMm = 610
        self._pair(True)
        self.calib.runCalibration()
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.started[0].nominal_baseline_mm, 610.0)

    def test_ecart_de_plus_de_10_pour_cent_averti_sans_blocage_ni_baisse_de_qualite(self):
        # Décision du 17/12/2026 : l'écart est un avertissement, la qualité
        # reste celle de l'erreur en pixels.
        _write_calibration(self.cam, 452.0, 600.0)
        self.calib._refresh_saved_state()
        self.assertEqual(self.calib.baselineWarning, "Écartement mesuré 452 mm, réglé 600 mm.")
        self.assertEqual(self.calib.overallQualityLabel, cc.RMSE_TIER_LABELS[cc.rmse_tier(0.3)])
        self.assertEqual(self.calib.overallQualityHint, cc.RMSE_TIER_HINTS[cc.rmse_tier(0.3)])
        self.assertTrue(self.calib.hasSavedCalibration, "rien n'est bloqué")

    def test_598_mm_pour_600_garde_la_qualite_de_l_erreur(self):
        _write_calibration(self.cam, 598.0, 600.0)
        self.calib._refresh_saved_state()
        self.assertEqual(self.calib.overallQualityLabel, cc.RMSE_TIER_LABELS[cc.rmse_tier(0.3)])
        self.assertNotIn("Écartement", self.calib.overallQualityHint)
        self.assertEqual(self.calib.baselineWarning, "")

    def test_une_calibration_passee_garde_sa_valeur_gravee(self):
        _write_calibration(self.cam, 598.0, 600.0)
        self.calib._refresh_saved_state()
        # Le réglage global change après coup : la calibration passée n'est
        # pas rejugée sur lui.
        self.settings.stereoNominalBaselineMm = 800
        self.calib._refresh_saved_state()
        self.assertEqual(self.calib.baselineWarning, "")

    def test_le_champ_corrige_l_ecartement_de_la_calibration_active(self):
        # Gravée à 800 pour 602,8 mm mesurés : alerte. Le champ de la page
        # montre 800 ; le régler à 600 lève l'alerte aussitôt.
        _write_calibration(self.cam, 602.8, 800.0)
        other = Path(self.tmp.name) / "calibration_2"
        other.mkdir(exist_ok=True)
        _write_calibration(other, 602.8, 800.0)
        self.calib._refresh_saved_state()
        self.assertEqual(self.calib.nominalBaselineMm, 800.0)
        self.assertEqual(self.calib.baselineWarning, "Écartement mesuré 603 mm, réglé 800 mm.")
        self.calib.setNominalBaselineMm(600)
        self.assertEqual(self.calib.nominalBaselineMm, 600.0)
        self.assertEqual(self.calib.baselineWarning, "")
        self.assertEqual(self.calib.overallQualityLabel, cc.RMSE_TIER_LABELS[cc.rmse_tier(0.3)])
        engraved = json.loads((self.cam / "calib_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(engraved["nominal_baseline_mm"], 600.0)
        self.assertEqual(engraved["baseline_mm"], 602.8, "le reste de la calibration ne change pas")
        # Une autre calibration de la session garde la sienne ; la valeur
        # réglée est retenue pour les prochaines (17/12/2026).
        kept = json.loads((other / "calib_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(kept["nominal_baseline_mm"], 800.0)
        self.assertEqual(self.settings.stereoNominalBaselineMm, 600.0)
        # Relue du disque (autre lancement) : toujours 600, toujours sans alerte.
        self.calib._refresh_saved_state()
        self.assertEqual(self.calib.nominalBaselineMm, 600.0)
        self.assertEqual(self.calib.baselineWarning, "")

    def test_sans_calibration_le_champ_regle_la_valeur_des_prochaines(self):
        self.calib.setNominalBaselineMm(620)
        self.assertEqual(self.settings.stereoNominalBaselineMm, 620.0)
        self.assertEqual(self.calib.nominalBaselineMm, 620.0)
        self.assertFalse((self.cam / "calib_meta.json").exists())

    def test_relancer_part_avec_l_ecartement_que_montre_le_champ(self):
        _write_calibration(self.cam, 602.8, 800.0)
        self.calib._refresh_saved_state()
        self.calib.setNominalBaselineMm(600)
        self.settings.stereoNominalBaselineMm = 900
        self._pair(True)
        self.calib.runCalibration()
        self.assertEqual(self.started[0].nominal_baseline_mm, 600.0)

    def test_une_calibration_sans_valeur_gravee_n_est_pas_jugee_sur_le_reglage(self):
        _write_calibration(self.cam, 452.0, None)
        self.settings.stereoNominalBaselineMm = 600
        self.calib._refresh_saved_state()
        self.assertNotIn("Écartement", self.calib.overallQualityHint)

    # ── Lancer ───────────────────────────────────────────────────────────
    def test_sans_synchro_le_lancement_est_retenu_avec_la_cause_de_la_regle(self):
        self._pair(False)
        self.assertEqual(self.calib.launchBlockReason, session_rules.MIRE_TO_SYNC_LABEL)
        self.assertEqual(self.calib.launchRemedyLabel, session_rules.REMEDY_SYNC["label"])
        self.calib.runCalibration()
        self.assertEqual(self.started, [])
        self.assertFalse(self.calib.busy)
        self.assertIn(session_rules.MIRE_TO_SYNC_LABEL, self.parent.notices[-1][1])

    def test_sans_video_la_cause_est_celle_des_videos(self):
        self.assertEqual(self.calib.launchBlockReason, session_rules.MIRE_TO_LOAD_LABEL)

    def test_mire_synchronisee_le_lancement_part_et_l_origine_le_dit(self):
        self._pair(True)
        self.calib._sync_delta = -1
        self.assertEqual(self.calib.launchBlockReason, "")
        self.assertEqual(self.calib.launchRemedyLabel, "")
        self.assertEqual(self.calib.originLabel, "Mire synchronisée · décalage -1 image")
        self.calib.runCalibration()
        self.assertEqual(len(self.started), 1)

    # ── E9 ───────────────────────────────────────────────────────────────
    def test_compteur_image_n_sur_n_pendant_l_analyse_seulement(self):
        self.assertEqual(self.calib.progressCount, "")
        self.calib._on_phase(SCAN_PHASE)
        self.calib._on_scan_position(1234, 9629)
        self.assertEqual(self.calib.progressCount, "Image 1\u00a0234 / 9\u00a0629")
        self.calib._on_scan_counts(40, 38, 37)
        self.assertEqual(self.calib.progressText,
                         "Mire vue : gauche 40 · droite 38 · 37 paires")
        self.calib._on_phase("Étape 3 - calibration intrinsèque gauche")
        self.assertEqual(self.calib.progressCount, "")
        self.assertEqual(self.calib.progressText, "Objectif de la caméra gauche")

    def test_compteur_efface_a_la_fin(self):
        self.calib._on_phase(SCAN_PHASE)
        self.calib._on_scan_position(10, 20)
        self.calib._r_stamp = self.calib._r_file_stamp()
        self.calib._on_finished()
        self.assertEqual(self.calib.progressCount, "")

    # ── Détails ──────────────────────────────────────────────────────────
    def test_focales_remplies_des_la_fin_du_calcul(self):
        self.calib._busy = True
        self.calib._r_stamp = self.calib._r_file_stamp()
        _write_calibration(self.cam, 598.0, 600.0)
        self.calib._step, self.calib._progress = 5, 100
        self.assertLess(self.calib.focalLeftPx, 0)
        self.calib._on_finished()
        self.assertEqual(self.calib.focalLeftPx, 800.0)
        self.assertEqual(self.calib.focalRightPx, 800.0)

    def test_la_mire_proposee_s_ecrit_comme_celle_des_reglages(self):
        self.calib._on_suggest_config(6, 9)
        self.assertEqual(self.calib.charucoSuggestionLabel, "9 × 6")

    def test_les_prereglages_proposes_viennent_des_reglages_sans_precis(self):
        keys = [p["key"] for p in self.calib.scanPresets]
        self.assertEqual(keys[0], "fast")
        self.assertNotIn("precise", keys)
        from src.controllers.settings_controller import CALIB_QUALITY_PRESETS

        for preset in self.calib.scanPresets:
            self.assertEqual(preset["label"], CALIB_QUALITY_PRESETS[preset["key"]]["label"])

    # ── E1 ───────────────────────────────────────────────────────────────
    def test_le_choix_des_videos_s_ouvre_sur_le_dossier_commun_et_le_retient(self):
        self.parent.start = "D:/terrain/RoseGarden"
        chosen = "D:/terrain/RoseGarden/LEFT/Runcam6_0001.MP4"
        with mock.patch.object(cc.QFileDialog, "getOpenFileName", return_value=(chosen, "")) as dialog:
            self.calib.pickLeftVideo()
            self.calib.pickRightVideo()
        for call in dialog.call_args_list:
            self.assertEqual(call.args[2], "D:/terrain/RoseGarden")
        self.assertEqual(self.parent.remembered, [chosen, chosen])
        self.assertEqual(self.calib.leftVideo, chosen)

    def test_l_archive_de_calibration_s_ouvre_sur_le_meme_dossier(self):
        self.parent.start = "D:/terrain/RoseGarden"
        with mock.patch.object(cc.QFileDialog, "getOpenFileName", return_value=("", "")) as dialog:
            self.calib.importCalibrationPackage()
        self.assertEqual(dialog.call_args.args[2], "D:/terrain/RoseGarden")
        self.assertEqual(self.parent.remembered, [])


class HumanErrorTest(unittest.TestCase):
    MEMORY = ("OpenCV(4.10.0) D:\\a\\opencv\\modules\\core\\src\\alloc.cpp:73: error: "
              "(-4:Insufficient memory) Failed to allocate 3221225472 bytes in function "
              "'cv::OutOfMemoryError'\n\nTraceback (most recent call last): …")

    def test_memoire_insuffisante_en_mots(self):
        why = cs.explain_calibration_failure(self.MEMORY)
        self.assertEqual((why["title"], why["detail"]), human_errors.human_error(self.MEMORY))
        self.assertEqual(why["title"], "Mémoire insuffisante")
        shown = f"{why['title']} {why['detail']}"
        for raw in ("alloc.cpp", "OpenCV", "Traceback", "bytes"):
            self.assertNotIn(raw, shown)

    def test_une_erreur_inconnue_ne_montre_jamais_le_message_brut(self):
        why = cs.explain_calibration_failure("division by zero\n\nTraceback …")
        self.assertEqual(why["cause"], cs.CAUSE_UNKNOWN)
        self.assertEqual((why["title"], why["detail"]),
                         (human_errors.GENERIC_CAUSE, human_errors.GENERIC_REMEDY))


class PreviewSideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_chaque_image_part_de_son_cote(self):
        worker = cs.CalibWorker(cs.CalibJobParams("g.mp4", "d.mp4", 5, 7, 39.0, 29.0,
                                                  "DICT_5X5_100", 10, 10, 1, 1))
        seen = []
        worker.previewImageReady.connect(lambda slot, image: seen.append((slot, image.width())))
        frame = np.zeros((48, 64, 3), dtype=np.uint8)
        # Le libellé ne décide plus du côté (« Probe frame » partait à droite).
        worker._on_frame_preview((frame, "Probe frame 73", am.PREVIEW_LEFT))
        worker._on_frame_preview((frame, "left", am.PREVIEW_RIGHT))
        self.assertEqual(seen, [(cs.PREVIEW_SLOT_LEFT, 64), (cs.PREVIEW_SLOT_RIGHT, 64)])


class _Clock:
    """Horloge fictive : avance d'un pas à chaque lecture."""

    def __init__(self, step_s: float):
        self.now = 0.0
        self.step = step_s

    def __call__(self) -> float:
        self.now += self.step
        return self.now


class ThrottleTest(unittest.TestCase):
    def test_au_plus_un_passage_par_intervalle(self):
        clock = _Clock(0.1)
        gate = am._Throttle(am.CALIB_PREVIEW_INTERVAL_S, clock)
        passed = [gate.due() for _ in range(10)]
        # 0,1 s entre deux lectures, 0,25 s d'intervalle : une sur trois.
        self.assertEqual(passed, [True, False, False, True, False, False, True, False, False, True])

    def test_l_intervalle_est_de_250_ms(self):
        self.assertEqual(am.CALIB_PREVIEW_INTERVAL_S, 0.25)


class ScanPreviewTest(unittest.TestCase):
    """Analyse réelle de deux petites vidéos d'une mire dessinée."""

    FRAMES = 24

    @classmethod
    def setUpClass(cls):
        preset = CHARUCO_PRESETS["a3"]
        cls.preset = preset
        cls.dict_id = am.CHARUCO_DICT_MAP[preset["dict"]]
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.board, cls.detector, cls.aruco = am._make_charuco(
            *preset["sq"], preset["square_mm"], preset["marker_mm"], cls.dict_id)
        gray = cls.board.generateImage((400, 560), marginSize=20)
        frame = cv.cvtColor(gray, cv.COLOR_GRAY2BGR)
        cls.videos = []
        for name in ("left.avi", "right.avi"):
            out = cv.VideoWriter(str(root / name), cv.VideoWriter_fourcc(*"MJPG"), 10, (400, 560))
            for _ in range(cls.FRAMES):
                out.write(frame)
            out.release()
            cls.videos.append(str(root / name))
        cls.root = root

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _scan(self, clock_step: float, delta: int = 0):
        tmp_l, tmp_r = self.root / f"l{clock_step}", self.root / f"r{clock_step}"
        tmp_l.mkdir(exist_ok=True)
        tmp_r.mkdir(exist_ok=True)
        previews, positions, pairs = [], [], []
        t1 = self.FRAMES - 1 - abs(delta)
        am._scan_stereo_coupled_v2(
            self.videos[0], self.videos[1], 0, t1, delta,
            self.board, self.detector, self.aruco,
            str(tmp_l), str(tmp_r), [], [], pairs,
            scan_stride_idle=1, dense_window=1, dense_stride=1,
            cancelled_fn=lambda: False, log_fn=lambda _t: None,
            progress_fn=lambda _p: None,
            frame_preview_fn=previews.append,
            scan_position_fn=lambda frame, last: positions.append((frame, last)),
            preview_clock=_Clock(clock_step))
        return previews, positions, pairs, t1

    def test_apercu_par_le_temps_chaque_image_de_son_cote(self):
        # 0,1 s par image lue, 0,25 s d'intervalle : une paire toutes les
        # trois images, jamais « toutes les 40 paires ».
        previews, positions, pairs, t1 = self._scan(0.1)
        self.assertGreater(len(pairs), 0, "la mire dessinée est vue des deux côtés")
        sides = [p[2] for p in previews]
        self.assertEqual(len(previews), 2 * len(range(0, self.FRAMES, 3)))
        self.assertEqual(sides[0::2], [am.PREVIEW_LEFT] * (len(previews) // 2))
        self.assertEqual(sides[1::2], [am.PREVIEW_RIGHT] * (len(previews) // 2))
        self.assertEqual({p[1] for p in previews}, {"Caméra gauche", "Caméra droite"})
        self.assertNotIn("Probe", " ".join(p[1] for p in previews))
        # Numérotée côté gauche, sur la dernière image de la fenêtre.
        self.assertEqual(positions[0], (0, t1))
        self.assertEqual(positions[-1], (t1, t1))
        self.assertTrue(all(last == t1 for _f, last in positions))

    def test_une_analyse_plus_rapide_que_l_intervalle_ne_noie_pas_l_ecran(self):
        previews, positions, _pairs, t1 = self._scan(0.001)
        self.assertEqual(len(previews), 2, "une seule paire tant que 250 ms ne sont pas passées")
        self.assertEqual(positions[-1], (t1, t1), "la fin est toujours dite")

    def test_fenetre_bornee_par_la_plus_courte_apres_decalage(self):
        # Droite décalée d'une image : la gauche s'arrête une image plus tôt.
        _previews, positions, _pairs, t1 = self._scan(0.1, delta=1)
        self.assertEqual(t1, self.FRAMES - 2)
        self.assertEqual(positions[-1], (t1, t1))

    def test_apercu_reduit_sans_nouvelle_detection(self):
        frame = np.zeros((1500, 2000, 3), dtype=np.uint8)
        with mock.patch.object(am, "_detect_charuco_fast", side_effect=AssertionError("détection relancée")):
            out = am._calib_preview_image(frame)
        self.assertEqual(out.shape[1], am.CALIB_PREVIEW_MAX_WIDTH)
        self.assertEqual(out.shape[0], 720)


class VerifyImagesTest(unittest.TestCase):
    def test_une_fois_en_jpeg_reduit_pour_les_paires_retenues(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            verify = root / "verify"
            verify.mkdir()
            # Restes d'un calcul précédent : PNG pleine taille.
            (verify / "left_0000.png").write_bytes(b"ancienne")
            (verify / "right_0007.png").write_bytes(b"ancienne")
            np.save(verify / "image_sizes.npy", np.array([[2000, 1500], [2000, 1500]]))
            rng = np.random.default_rng(1)
            corners = np.array([[[100.0, 100.0]], [[1900.0, 1400.0]]], dtype=np.float32)
            ids = np.array([[0], [1]], dtype=np.int32)
            pairs = []
            for i in range(2):
                pair = []
                for side in ("l", "r"):
                    path = root / f"{side}{i}.jpg"
                    cv.imwrite(str(path), rng.integers(0, 255, (1500, 2000, 3), dtype=np.uint8))
                    pair.append({"path": str(path), "corners": corners, "ids": ids})
                pairs.append(tuple(pair))
            written = am._write_verify_images(str(verify), pairs)
            names = sorted(p.name for p in verify.iterdir())
            self.assertEqual(written, 4)
            self.assertEqual(names, ["image_sizes.npy", "left_0000.jpg", "left_0001.jpg",
                                     "right_0000.jpg", "right_0001.jpg"])
            for name in names[1:]:
                image = cv.imread(str(verify / name))
                self.assertEqual(image.shape[1], am.VERIFY_IMAGE_MAX_WIDTH)
                # Un PNG de cette taille dépasse le Mo même réduit.
                self.assertLess((verify / name).stat().st_size, 1_000_000)


class EngineBaselineLogTest(unittest.TestCase):
    R, T = np.eye(3), np.array([[-598.0], [0.0], [0.0]])

    def test_le_journal_du_calcul_actif_cite_l_ecartement_regle(self):
        text, baseline, _tag = am._stereo_extrinsics_summary(self.R, self.T, nominal_mm=600.0)
        head = text.splitlines()[0]
        self.assertEqual(baseline, 598.0)
        self.assertIn("598.0 mm", head)
        self.assertIn("réglé 600 mm", head)
        self.assertNotIn("attendu", head)
        self.assertNotIn("800", head)
        self.assertNotIn("?", head, "598 mm n'est plus hors plage")

    def _finish(self, nominal_mm: float) -> dict:
        """Fin du calcul actif sur des résultats posés, dans un dossier à part."""

        class _Sig:
            def emit(self, *_args):
                pass

        worker = am.CalibrationWorkerFast.__new__(am.CalibrationWorkerFast)
        for name in ("log", "progress", "error", "phase", "live_status", "opencv_busy",
                     "stereo_ready", "verify_ready"):
            setattr(worker, name, _Sig())
        worker._cancelled = False
        worker.left_video, worker.right_video = "g.mp4", "d.mp4"
        worker.nominal_baseline_mm = nominal_mm
        mtx, dist = np.array([[800.0, 0, 32], [0, 800.0, 24], [0, 0, 1]]), np.zeros(5)
        mono = (mtx, dist, 0.3, [], [], [], (64, 48))
        pairs = [({}, {})] * am.MIN_STEREO_PAIRS
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(am, "_APP_ROOT", tmp), \
                mock.patch.object(am, "calibrate_charuco", return_value=mono), \
                mock.patch.object(am, "_mono_calib_ok", return_value=True), \
                mock.patch.object(am, "stereo_calibrate_charuco_paired",
                                  return_value=(self.R, self.T, np.eye(3), 0.4, 0.5)), \
                mock.patch.object(am, "_write_verify_images", return_value=0) as verify:
            # Le dossier existe déjà quand le calcul arrive ici (créé au lancement).
            (Path(tmp) / "camera_parameters").mkdir()
            am._calib_finish_pipeline(
                worker, am.CALIB_PROFILE_CLASSIC, [], [], pairs, [], [], [],
                None, None, {}, am.MIN_STEREO_PAIRS)
            meta = json.loads((Path(tmp) / "camera_parameters" / "calib_meta.json")
                              .read_text(encoding="utf-8"))
            # Images de contrôle : une seule passe, sur les paires du calcul.
            verify.assert_called_once()
            self.assertIs(verify.call_args.args[1], pairs)
        return meta

    def test_le_moteur_grave_l_ecartement_avec_la_calibration(self):
        meta = self._finish(600.0)
        self.assertEqual(meta["nominal_baseline_mm"], 600.0)
        self.assertEqual(meta["baseline_mm"], 598.0)

    def test_sans_ecartement_regle_rien_n_est_grave(self):
        self.assertNotIn("nominal_baseline_mm", self._finish(0.0))


if __name__ == "__main__":
    unittest.main()
