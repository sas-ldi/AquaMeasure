"""Aucune mesure fausse en silence (recette de bout en bout du 29/11/2026).

Faits : 92 926 mm et 590 mm enregistrés puis exportés sans un mot, avec 126 à
156 px d'écart vertical entre le point gauche et le point droit ; calibration
2704 × 1520 (archive sans taille d'image) appliquée à des vidéos 1920 × 1080
sans bandeau ; cadre tracé sur la vue droite qui ne créait rien ; fiche d'un
poisson mesuré qui disait « Tête A à placer » ; « RMSE » encore affiché ;
« non identifié » rangé parmi les NA ; total du registre à 0 après relance.

L'expert garde la main : les doutes se voient, se confirment et se tracent,
ils n'interdisent rien.
"""

from __future__ import annotations

import inspect
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from src.backend import measure_service as ms  # noqa: E402
from src.util import calib_resolution, paths  # noqa: E402

# Calibration de synthèse : deux caméras 1920 × 1080 parallèles, base 100 mm.
FOCAL = 1000.0
SIZE = (1920, 1080)


def _write_stereo_calibration(directory: Path, center=(960.0, 540.0), rmse=0.5,
                              image_sizes=None) -> None:
    mtx = np.array([[FOCAL, 0.0, center[0]], [0.0, FOCAL, center[1]], [0.0, 0.0, 1.0]])
    for name, value in (("mtx1.npy", mtx), ("mtx2.npy", mtx),
                        ("dist1.npy", np.zeros(5)), ("dist2.npy", np.zeros(5)),
                        ("R.npy", np.eye(3)), ("T.npy", np.array([[-100.0], [0.0], [0.0]])),
                        ("stereo_rmse.npy", np.asarray([rmse]))):
        np.save(directory / name, value)
    if image_sizes is not None:
        (directory / "verify").mkdir(exist_ok=True)
        np.save(directory / "verify" / "image_sizes.npy",
                np.array([list(image_sizes), list(image_sizes)]))


class CalibratedCase(unittest.TestCase):
    """Dossier de calibration isolé, lu par `paths.camera_params_dir`."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cam = Path(self._tmp.name) / "camera_parameters"
        self.cam.mkdir()
        patcher = patch.object(paths, "camera_params_dir", lambda: self.cam)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        calib_resolution._SIZE_CACHE.clear()


# ── 1. Contrôle épipolaire et vraisemblance ─────────────────────────────────
class ControleDeLaMesureTest(unittest.TestCase):
    def test_un_fort_ecart_vertical_est_dit_en_clair(self):
        check = ms.check_measurement(
            ((800, 500), (1000, 500), (750, 641), (950, 503)), 590.0,
            calibration_error_px=0.56)
        self.assertTrue(check["doubtful"])
        reason = check["reasons"][0]
        self.assertEqual((reason["code"], reason["point"], reason["index"]), ("epipolar", "A", 0))
        self.assertIn("Les points A ne désignent pas le même endroit sur les deux vues : "
                      "écart de 141 px", reason["text"])
        self.assertIn("Reprenez le point A sur la vue droite", reason["gesture"])
        self.assertEqual(len(check["reasons"]), 1, "B à 3 px : dans la tolérance")

    def test_un_pointe_soigneux_ne_declenche_rien(self):
        check = ms.check_measurement(
            ((800, 500), (1000, 500), (750, 503), (950, 496)), 400.0,
            calibration_error_px=0.56)
        self.assertFalse(check["doubtful"])
        self.assertEqual(check["reasons"], [])

    def test_la_tolerance_suit_l_erreur_de_calibration(self):
        self.assertEqual(ms.epipolar_tolerance_px(0.56), ms.EPIPOLAR_MIN_TOLERANCE_PX)
        self.assertEqual(ms.epipolar_tolerance_px(None), ms.EPIPOLAR_MIN_TOLERANCE_PX)
        self.assertEqual(ms.epipolar_tolerance_px(2.0), 10.0)

    def test_une_longueur_invraisemblable_est_signalee(self):
        check = ms.check_measurement(
            ((800, 500), (1000, 500), (750, 500), (950, 500)), 92926.0)
        codes = [r["code"] for r in check["reasons"]]
        self.assertEqual(codes, ["length"])
        self.assertIn("92 926 mm", check["reasons"][0]["text"])
        self.assertIn("plage plausible", check["reasons"][0]["text"])


class MesureSurCalibrationDeSyntheseTest(CalibratedCase):
    """Les quatre points posés à l'écran, triangulés pour de vrai."""

    def setUp(self):
        super().setUp()
        from src.controllers.measure_controller import MeasureController

        _write_stereo_calibration(self.cam, image_sizes=SIZE)
        self.measure = MeasureController()
        self.measure._service._width, self.measure._service._height = SIZE
        self.measure._frame_count = 100
        self.measure.loadCalibration()

    def _points(self, right_a_y: float) -> None:
        m = self.measure
        m.placePoint(True, 800.0, 500.0)
        m.placePoint(True, 1000.0, 500.0)
        m.placePoint(False, 750.0, right_a_y)
        m.placePoint(False, 950.0, 500.0)

    def test_ecart_vertical_de_141_px_puis_point_repris(self):
        m = self.measure
        self._points(641.0)
        self.assertGreater(m.distanceMm, 0.0)
        self.assertTrue(m.measureDoubtful)
        self.assertIn("Les points A ne désignent pas le même endroit sur les deux vues : "
                      "écart de 141 px", m.measureDoubtText)
        self.assertEqual(m.measureDoubtRightPoint, 0)
        # Le geste de la fiche : reprendre A à droite.
        m.retakeRightPoint(0)
        self.assertEqual(m.measureStep, 2)
        self.assertFalse(m.measureDoubtful, "plus de longueur, plus de doute")
        m.placePoint(False, 750.0, 502.0)
        self.assertFalse(m.measureDoubtful, m.measureDoubtText)
        # 50 px de décalage à 1000 px de focale et 100 mm de base : 2 m ;
        # 200 px à 2 m : 400 mm.
        self.assertAlmostEqual(m.distanceMm, 400.0, delta=5.0)


# ── 2. Calibration d'une autre résolution ──────────────────────────────────
class CalibrationAutreResolutionTest(CalibratedCase):
    def _controller(self, video_size):
        from src.controllers.measure_controller import MeasureController

        m = MeasureController()
        m._left, m._right = "g.mp4", "d.mp4"
        m._frame_count = 100
        sizes = {"g.mp4": video_size, "d.mp4": video_size}
        patcher = patch.object(calib_resolution, "video_size", lambda p: sizes.get(p))
        patcher.start()
        self.addCleanup(patcher.stop)
        return m, sizes

    # Lot G (12/12/2026) : une autre résolution que la mire n'est plus une
    # alerte, un message d'ouverture ni un doute de longueur. Il reste un texte
    # de détail (`resolutionDetail`), derrière le « i » de Mesure.

    def test_archive_sans_taille_d_image_juillet_sur_mai(self):
        # Calibration de juillet 2704 × 1520 importée d'une archive sans
        # `image_sizes.npy` : seul son centre optique la trahit.
        _write_stereo_calibration(self.cam, center=(1350.0, 765.0))
        m, _ = self._controller((1920, 1080))
        self.assertIn("2704\u00a0×\u00a01520", m.resolutionDetail)
        self.assertIn("1920\u00a0×\u00a01080", m.resolutionDetail)
        for retired in ("calibrationMismatch", "calibrationMismatchText", "resolutionWarning",
                        "resolutionWarningDetail"):
            self.assertFalse(hasattr(m, retired), retired)
        # Les mêmes vidéos avec une calibration faite à leur résolution.
        _write_stereo_calibration(self.cam, center=(977.0, 482.0))
        self.assertEqual(m.resolutionDetail, "")

    def test_l_entree_en_mesure_ne_dit_rien(self):
        _write_stereo_calibration(self.cam, center=(1350.0, 765.0))
        m, _ = self._controller((1920, 1080))
        said = []
        m.videoNotice.connect(lambda kind, text: said.append((kind, text)))
        m.loadCalibration()
        m.loadCalibration()
        self.assertEqual(said, [], "plus de message à l'ouverture de la prise")
        self.assertTrue(m.resolutionDetail)

    def test_gauche_et_droite_de_resolutions_differentes(self):
        _write_stereo_calibration(self.cam, image_sizes=SIZE)
        m, sizes = self._controller((1920, 1080))
        self.assertEqual(m.resolutionDetail, "")
        sizes["d.mp4"] = (1920, 1440)
        self.assertIn("droite 1920\u00a0×\u00a01440", m.resolutionDetail)

    def test_gauche_et_droite_de_tailles_differentes_le_calcul_n_echoue_pas(self):
        # Vérification du lot G : la rectification et la mesure se font sur la
        # taille de la vidéo gauche ; une vidéo droite plus grande ne lève rien
        # (ce n'est donc pas une cause de la règle R3, seulement un détail).
        import cv2
        import numpy as np

        from src.backend.measure_service import MeasureService

        self.assertIn("self._width = new_left.width", inspect.getsource(MeasureService.set_videos))
        map_x, map_y = np.meshgrid(np.arange(1920, dtype=np.float32), np.arange(1080, dtype=np.float32))
        other = np.zeros((1440, 1920, 3), dtype=np.uint8)
        self.assertEqual(cv2.remap(other, map_x, map_y, cv2.INTER_LINEAR).shape, (1080, 1920, 3))

    def test_la_mesure_ne_porte_plus_de_doute_pour_la_resolution(self):
        _write_stereo_calibration(self.cam, center=(1350.0, 765.0))
        m, _ = self._controller((1920, 1080))
        m._service._width, m._service._height = SIZE
        m.loadCalibration()
        m.placePoint(True, 800.0, 500.0)
        m.placePoint(True, 1000.0, 500.0)
        m.placePoint(False, 750.0, 500.0)
        m.placePoint(False, 950.0, 500.0)
        self.assertGreater(m.distanceMm, 0.0)
        codes = [r["code"] for r in m.measureCheck.get("reasons", [])]
        self.assertNotIn("calibration", codes)
        self.assertFalse(m.measureDoubtful, m.measureDoubtText)


# ── 1 c. Confirmation explicite et trace du doute ─────────────────────────
from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402

def _doubt() -> dict:
    return ms.check_measurement(((800, 500), (1000, 500), (750, 641), (950, 503)), 590.0,
                                calibration_error_px=0.56)


class ConfirmationEtTraceTest(FingerprintBase):
    def setUp(self):
        super().setUp()
        import fish_annotate as fa

        fa.create_annotator("Mesureuse Test")
        self.sid, _takes = self._two_takes()
        self.ann = fa.add_observation(
            self.videos["L1"], 5, {"x1": 10.0, "y1": 8.0, "x2": 40.0, "y2": 30.0},
            source="manual", frame_ref="absolute", measurement_mm=120.0)["ann_id"]
        self.data = self.ctrl.data()
        self.data._db_ok = True
        self._open()

    def _open(self):
        self.data.refreshRegistry()
        idx = self.data._registry_index_by_ann_id(self.ann)
        self.assertGreaterEqual(idx, 0)
        self.data.loadRegistryRow(idx)
        self._pump()

    def _row(self) -> dict:
        self.data.refreshRegistry()
        return self.data._registry.row_at(self.data._registry_index_by_ann_id(self.ann))

    def _measured(self, mm: float, check: dict) -> None:
        measure = self.ctrl.measure()
        measure._distance_mm = mm
        with patch.object(self.data, "_current_stereo_target",
                          return_value={"ann_id": self.ann, "video": self.videos["L1"]}), \
                patch.object(measure, "measure_check", return_value=dict(check)):
            self.data.onStereoMeasureChanged()
        self._pump()

    def _wait_written(self, mm: float) -> dict:
        for _ in range(100):
            self._pump()
            row = self._row()
            if abs(float(row.get("measurement_mm") or 0) - mm) < 0.05:
                return row
        self.fail(f"longueur {mm} jamais écrite")

    def test_longueur_douteuse_confirmee_puis_remplacee(self):
        self._measured(590.0, _doubt())
        self.assertTrue(self.data.measureDoubt)
        self.assertIn("écart de 141 px", self.data.measureDoubtText)
        # Rien n'est écrit en silence, ni par la mesure, ni par « Enregistrer ».
        self.assertAlmostEqual(self._row()["measurement_mm"], 120.0)
        self.data.saveFish("Scaridae", "Scarus", "Scarus ghobban")
        self._pump()
        self.assertIn("Longueur douteuse", self.data.statusText)
        row = self._row()
        self.assertAlmostEqual(row["measurement_mm"], 120.0)
        self.assertNotEqual(row["identification_status"], "identified")

        # Confirmation explicite : la longueur part avec son doute.
        self.assertTrue(self.data.confirmMeasureDoubt())
        row = self._wait_written(590.0)
        trace = row["measurement_check"]
        self.assertTrue(trace["doubtful"])
        self.assertTrue(trace["confirmed"])
        self.assertEqual(trace["confirmed_by"], "Mesureuse Test")
        self.assertEqual(trace["reasons"][0]["code"], "epipolar")
        self._open()
        self.assertIn("malgré un doute", self.data.selectedMeasureDoubtText)
        self.assertIn("écart de 141 px", self.data.selectedMeasureDoubtText)

        # Remesuré proprement : l'ancienne trace s'efface.
        self._measured(410.0, {})
        self.assertFalse(self.data.measureDoubt)
        row = self._wait_written(410.0)
        self.assertEqual(row["measurement_check"], {})
        self._open()
        self.assertEqual(self.data.selectedMeasureDoubtText, "")


# ── 3. Cadre tracé sur la vue droite ───────────────────────────────────────
class CadreTraceADroiteTest(CalibratedCase):
    def setUp(self):
        super().setUp()
        from src.controllers.app_controller import AppController

        self.ctrl = AppController()
        self.fish = self.ctrl.fish()
        self.measure = self.ctrl.measure()
        rng = np.random.default_rng(7)
        # Vue gauche floue (fond uni), vue droite texturée : le poisson ne se
        # retrouve pas à gauche (K8, « bien visible à droite, moins à gauche »).
        self.left_img = np.full((300, 400, 3), 90, np.uint8)
        self.right_img = rng.integers(0, 255, (300, 400, 3), dtype=np.uint8)

    def _rectified(self):
        return self.left_img, self.right_img, ("synth", 0, 1, "a", "b")

    def test_le_poisson_est_cree_avec_son_cadre_droit_et_la_fiche_le_dit(self):
        said = []
        self.measure.videoNotice.connect(lambda kind, text: said.append(text))
        # Un poisson déjà mesuré sur la prise donne l'écart entre les vues
        # (sans aucun repère, rien n'est créé : test_mesure_cadre_droit_estime).
        self.measure.applySparseBBoxMeasure(240.0, 100.0, 300.0, 104.0,
                                            200.0, 100.0, 260.0, 104.0, 150.0)
        before = self.fish.lastBoxCount
        with patch.object(self.fish, "_rectified_now", side_effect=self._rectified):
            self.assertTrue(self.fish.addManualBoxFromRight(100.0, 80.0, 180.0, 140.0))
            self.assertEqual(self.fish.lastBoxCount, before + 1)
            created = self.fish.lastBoxAtIndex(before)
            self.assertTrue(created["leftEstimated"])
            twin = self.fish.overlayBoxesRight[before]
            self.assertTrue(twin["stereoProjected"], "le cadre droit reste là où il a été tracé")
            self.assertAlmostEqual(twin["x1"], 100.0, delta=0.5)
        self.assertIn("non retrouvé sur la vue de gauche", self.fish.statusText)

    def test_sans_calibration_le_refus_se_dit_a_l_ecran(self):
        said = []
        self.measure.videoNotice.connect(lambda kind, text: said.append(text))
        with patch.object(self.fish, "_rectified_now", return_value=(None, None, None)):
            self.assertFalse(self.fish.addManualBoxFromRight(10.0, 10.0, 80.0, 80.0))
        self.assertTrue(said and "vue de gauche" in said[-1], said)


# ── 5. Restes ──────────────────────────────────────────────────────────────
class RestesTest(CalibratedCase):
    def test_le_resume_de_calibration_dit_erreur_de_calibration(self):
        _write_stereo_calibration(self.cam, rmse=0.564)
        summary = paths.calibration_summary()
        self.assertIn("Erreur de calibration : 0,56 px", summary)
        self.assertNotIn("RMSE", summary)

    def test_non_identifie_n_est_pas_na(self):
        import fish_annotate as fa
        from src.controllers import data_controller as dc

        self.assertFalse(fa.is_na_label("non identifié"))
        self.assertFalse(fa.is_na_label("Non identifie"))
        self.assertTrue(fa.is_na_label("non identifiable"))
        self.assertEqual(fa.parse_taxon_label("non identifié"), "")
        # Une seule règle : les deux listes disent la même chose.
        self.assertEqual(fa.NA_TOKENS, dc._NA_TOKENS)
        self.assertEqual(fa.TO_IDENTIFY_TOKENS, dc._TO_IDENTIFY_TOKENS)


class TotalDuRegistreApresRelanceTest(FingerprintBase):
    def test_le_total_suit_le_registre_sans_passer_par_donnees(self):
        import fish_annotate as fa

        sid, _takes = self._two_takes()
        for frame in (1, 2, 3):
            fa.add_observation(self.videos["L1"], frame,
                               {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
                               source="manual", frame_ref="absolute")
        data = self.ctrl.data()
        data._db_ok = True
        # Relance : nouveau contrôleur, page Mesure seulement (jamais Données).
        data._registry_total = 0
        data.refreshRegistry()
        self.assertEqual(data.registryTotalCount, 3)


if __name__ == "__main__":
    unittest.main()
