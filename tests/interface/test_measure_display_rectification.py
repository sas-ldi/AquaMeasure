"""Pause sans recadrage : affichage « tout le champ », mesure inchangee.

Retour terrain : « en pause, le cadre se resserre et on perd le contour ».
L'image d'arret etait la rectification de mesure (alpha = 0), qui zoome pour
ne garder que des pixels valides. L'ecran montre desormais la rectification
alpha = 1 ; la mesure, les points et la detection restent en alpha = 0. Les
deux espaces sont relies par une affinite exacte par camera :
u_affichage = a * u_mesure + b. Ces tests le verifient sur les CARTES de
rectification reellement calculees, pas seulement sur la formule.

Lancement : python -m unittest tests.test_measure_display_rectification
(depuis interface, depot et annotations/src dans PYTHONPATH).
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))
if str(APP_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(APP_ROOT.parent))

import aquameasure as am  # noqa: E402
from src.backend.measure_service import MeasureService, display_frame_rects  # noqa: E402
from src.imaging.rect_mapping import RectMapping  # noqa: E402
from src.util import paths  # noqa: E402

SIZE = (1920, 1080)


def _stereo_rig():
    """Deux cameras du type de celles du terrain : grand angle, lacet 12 deg."""
    mtx1 = np.array([[1737.7, 0, 977.5], [0, 1725.2, 481.6], [0, 0, 1]])
    mtx2 = np.array([[1836.5, 0, 1140.0], [0, 1829.7, 391.9], [0, 0, 1]])
    dist1 = np.array([-0.238, 0.135, 0.0, 0.0, 0.0])
    dist2 = np.array([-0.243, 0.220, 0.0, 0.0, 0.0])
    R, _ = cv2.Rodrigues(np.array([-0.004, 0.209, 0.004]))
    T = np.array([[-779.5], [-12.6], [104.6]])
    return mtx1, dist1, mtx2, dist2, R, T


class DisplayAffineOnRealMapsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = _stereo_rig()
        cls.cache = am._ensure_stereo_display_cache(*cls.rig, SIZE, {})

    def test_la_mesure_reste_en_alpha_zero(self):
        mtx1, dist1, mtx2, dist2, R, T = self.rig
        _, _, P1, P2, _, _, _ = cv2.stereoRectify(
            mtx1, dist1, mtx2, dist2, SIZE, R, T, alpha=0)
        np.testing.assert_allclose(self.cache["P1"], P1)
        np.testing.assert_allclose(self.cache["P2"], P2)
        self.assertEqual(am.STEREO_MEASURE_ALPHA, 0)

    def test_l_affichage_montre_plus_de_champ(self):
        for key in ("disp_affine1", "disp_affine2"):
            ax, ay, _bx, _by = self.cache[key]
            self.assertLess(ax, 1.0, key)
            self.assertLess(ay, 1.0, key)

    def _check_maps(self, mx, my, dx, dy, affine):
        """Meme pixel brut lu par la carte de mesure en u et d'affichage en a*u+b."""
        ax, ay, bx, by = affine
        display = RectMapping(dx, dy, frame_size=SIZE)
        ys, xs = np.mgrid[12:SIZE[1] - 12:23, 12:SIZE[0] - 12:29]
        xs = xs.ravel().astype(np.float64) + 0.37  # sous-pixel volontaire
        ys = ys.ravel().astype(np.float64) + 0.61
        measure = RectMapping(mx, my, frame_size=SIZE)
        raw_from_measure = np.asarray(measure.map_points(list(zip(xs, ys))))
        raw_from_display = np.asarray(display.map_points(
            list(zip(ax * xs + bx, ay * ys + by))))
        err = np.hypot(*(raw_from_measure - raw_from_display).T)
        self.assertLess(float(err.max()), 0.5, f"ecart max {err.max():.4f} px")
        return float(err.max())

    def test_cartes_reelles_coincident_a_moins_d_un_demi_pixel(self):
        c = self.cache
        self._check_maps(c["map1x"], c["map1y"], c["disp_map1x"], c["disp_map1y"],
                         c["disp_affine1"])
        self._check_maps(c["map2x"], c["map2y"], c["disp_map2x"], c["disp_map2y"],
                         c["disp_affine2"])

    def test_point_brut_projete_dans_les_deux_espaces(self):
        mtx1, dist1, *_ = self.rig
        raw = np.array([[[400.0, 300.0]], [[960.0, 540.0]], [[1500.0, 800.0]]])
        u_mes = cv2.undistortPoints(raw, mtx1, dist1, R=self.cache["R1"], P=self.cache["P1"])
        u_aff = cv2.undistortPoints(raw, mtx1, dist1, R=self.cache["R1"], P=self.cache["disp_P1"])
        ax, ay, bx, by = self.cache["disp_affine1"]
        predicted = np.stack([ax * u_mes[:, 0, 0] + bx, ay * u_mes[:, 0, 1] + by], axis=1)
        err = np.hypot(*(predicted - u_aff[:, 0, :]).T)
        self.assertLess(float(err.max()), 0.5)

    def test_video_brute_posee_sur_le_cadre_d_affichage(self):
        """Pendant la lecture, un point de mesure tombe sur la video brute
        posee sur le cadre d'affichage : (brut - b) / a."""
        c = self.cache
        affine = c["disp_affine1"]
        ax, ay, bx, by = affine
        plain = RectMapping(c["map1x"], c["map1y"], frame_size=SIZE)
        posed = RectMapping(c["map1x"], c["map1y"], frame_size=SIZE, display_affine=affine)
        for x, y in ((200.5, 100.25), (960.0, 540.0), (1700.0, 1000.0)):
            rx, ry = plain.map_point(x, y)
            px, py = posed.map_point(x, y)
            self.assertAlmostEqual(px, (rx - bx) / ax, places=6)
            self.assertAlmostEqual(py, (ry - by) / ay, places=6)
        box = posed.map_box(100, 100, 300, 200)
        rbox = plain.map_box(100, 100, 300, 200)
        self.assertAlmostEqual(box[0], (rbox[0] - bx) / ax, places=6)
        self.assertAlmostEqual(box[3], (rbox[3] - by) / ay, places=6)

    def test_cadre_des_vues_englobe_le_champ_au_format_video(self):
        frames = display_frame_rects(self.cache, SIZE)
        self.assertEqual(len(frames), 2)
        (x1, y1, w1, h1), (x2, y2, w2, h2) = frames
        # Meme echelle et meme bande verticale : lignes alignees entre vues.
        self.assertAlmostEqual(y1, y2)
        self.assertAlmostEqual(h1, h2)
        self.assertAlmostEqual(w1, w2)
        self.assertAlmostEqual(w1 / h1, SIZE[0] / SIZE[1])
        for (fx, fy, fw, fh), akey, rkey in (
            (frames[0], "disp_affine1", "disp_roi1"),
            (frames[1], "disp_affine2", "disp_roi2"),
        ):
            ax, ay, bx, by = self.cache[akey]
            rx0, ry0, rx1, ry1 = self.cache[rkey]
            # Le champ redresse (en mesure) tient dans le cadre.
            self.assertLessEqual(fx, (rx0 - bx) / ax + 1e-6)
            self.assertLessEqual(fy, (ry0 - by) / ay + 1e-6)
            self.assertGreaterEqual(fx + fw, (rx1 - bx) / ax - 1e-6)
            self.assertGreaterEqual(fy + fh, (ry1 - by) / ay - 1e-6)
            # Et la zone mesurable aussi.
            self.assertLessEqual(fx, 0.0)
            self.assertGreaterEqual(fx + fw, SIZE[0])
        # Le champ redresse ne remplit pas l'image alpha = 1 : c'est pourquoi
        # la vue s'ajuste sur lui et non sur l'image entiere.
        rx0, ry0, rx1, ry1 = self.cache["disp_roi1"]
        self.assertLess((rx1 - rx0) * (ry1 - ry0), SIZE[0] * SIZE[1])

    def test_sans_calibration_rien_ne_bouge(self):
        identity = RectMapping.identity()
        self.assertTrue(identity.is_identity)
        self.assertEqual(identity.map_point(12.5, 7.0), (12.5, 7.0))


class ServiceKeepsMeasureImageForDetectionTest(unittest.TestCase):
    """La detection et la triangulation recoivent l'image de MESURE ; seul
    l'ecran recoit l'image tout le champ, et le meme objet y tombe en a*u+b."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory(prefix="measure_display_")
        root = Path(cls.tmp.name)
        cls.cam = root / "camera_parameters"
        cls.cam.mkdir()
        w, h = 320, 240
        # Petite camera a distorsion marquee et rotation : alpha 0 et 1
        # donnent alors deux cadres nettement differents.
        mtx = np.array([[260.0, 0, 160.0], [0, 260.0, 120.0], [0, 0, 1]])
        dist = np.array([-0.30, 0.09, 0.0, 0.0, 0.0])
        R, _ = cv2.Rodrigues(np.array([0.0, 0.15, 0.0]))
        T = np.array([[-120.0], [0.0], [8.0]])
        for name, arr in (("mtx1", mtx), ("mtx2", mtx), ("dist1", dist),
                          ("dist2", dist), ("R", R), ("T", T)):
            np.save(str(cls.cam / f"{name}.npy"), arr)
        np.save(str(cls.cam / "stereo_rmse.npy"), np.asarray([0.4]))
        # Video synthetique : un damier, identique sur toutes les images.
        board = np.zeros((h, w, 3), np.uint8)
        for j in range(0, h, 20):
            for i in range(0, w, 20):
                if (i // 20 + j // 20) % 2 == 0:
                    board[j:j + 20, i:i + 20] = (40, 200, 240)
        cls.videos = []
        for side in ("left", "right"):
            path = root / f"{side}.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (w, h))
            for _ in range(6):
                writer.write(board)
            writer.release()
            cls.videos.append(str(path))
        cls._orig_dir = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: cls.cam)

    @classmethod
    def tearDownClass(cls):
        paths.camera_params_dir = cls._orig_dir
        cls.tmp.cleanup()

    def test_detection_lit_la_mesure_et_l_ecran_le_champ_complet(self):
        svc = MeasureService()
        svc.set_videos(*self.videos)
        self.assertTrue(svc.load_calibration())
        rect_l, _rect_r, P1, _P2 = svc.get_rectified_pair(2)
        disp_l, disp_r = svc.get_display_pair(2)
        self.assertIsNotNone(rect_l)
        self.assertFalse(disp_l.isNull())
        cache = svc._stereo_cache()
        np.testing.assert_allclose(P1, cache["P1"])
        # L'image de mesure est bien le remap alpha 0 de la frame brute.
        raw_l, _ = svc.get_raw_pair(2)
        expected = cv2.remap(raw_l, cache["map1x"], cache["map1y"], cv2.INTER_LINEAR)
        np.testing.assert_array_equal(rect_l, expected)
        ax, ay, bx, by = svc.display_affine(True)
        self.assertLess(ax, 1.0)
        # Contenu : le pixel d'affichage en a*u+b vaut le pixel de mesure en u.
        disp = disp_l.convertToFormat(disp_l.Format.Format_RGB888)
        ptr = disp.constBits()
        arr = np.frombuffer(ptr, np.uint8, count=disp.sizeInBytes()).reshape(
            disp.height(), disp.bytesPerLine())[:, : disp.width() * 3].reshape(
            disp.height(), disp.width(), 3)[:, :, ::-1]
        src = arr.astype(np.float32)
        diffs = []
        for y in range(12, 228, 9):
            for x in range(12, 308, 9):
                u, v = ax * x + bx, ay * y + by
                pix = cv2.getRectSubPix(src, (1, 1), (u, v))[0, 0]
                diffs.append(float(np.abs(pix - rect_l[y, x].astype(np.float32)).max()))
        # Deux interpolations bilineaires successives : on tolere le flou des
        # bords de case, pas un decalage (une case sur deux fausse, ~100 en
        # moyenne).
        self.assertLess(float(np.mean(diffs)), 25.0)
        # Cache d'affichage borne et rempli.
        count, size = svc.display_cache_size()
        self.assertEqual(count, 1)
        self.assertGreater(size, 0)
        svc.clear_videos()
        self.assertEqual(svc.display_cache_size(), (0, 0))

    def test_en_lecture_l_overlay_suit_la_video_brute_posee_sur_le_cadre(self):
        from src.controllers.measure_controller import MeasureController

        ctrl = MeasureController()
        try:
            ctrl.refresh(*self.videos)
            self.assertGreater(ctrl.frameCount, 0)
            frame = ctrl.leftDisplayFrame
            self.assertEqual(len(frame), 4)
            fx, fy, fw, fh = frame
            w, h = ctrl.frameWidth, ctrl.frameHeight
            self.assertAlmostEqual(fw / fh, w / h)
            cache = ctrl._service._stereo_cache()
            ctrl._playing = True
            for x, y in ((60.0, 40.0), (160.0, 120.0), (250.5, 200.25)):
                shown = ctrl.mapRectToDisplay(True, x, y)
                raw_x, raw_y = RectMapping(cache["map1x"], cache["map1y"]).map_point(x, y)
                # Le lecteur brut occupe le cadre : pixel brut -> cadre.
                self.assertAlmostEqual(shown.x(), fx + raw_x * fw / w, places=4)
                self.assertAlmostEqual(shown.y(), fy + raw_y * fh / h, places=4)
            # A l'arret, l'image affichee est posee par l'affinite exacte :
            # aucun recalage, les coordonnees de mesure restent telles quelles.
            ctrl._playing = False
            ctrl._frames_ready = True
            p = ctrl.mapRectToDisplay(True, 60.0, 40.0)
            self.assertEqual((p.x(), p.y()), (60.0, 40.0))
        finally:
            ctrl.shutdown()

    def test_cadre_au_meme_endroit_vue_rectifiee_et_vue_brute_apres_changement_de_prise(self):
        """Juge final du 07/12/2026 : après un passage par une autre prise, les
        cadres tombaient dans les marges noires de la vue rectifiée. La vue
        relisait la pose de l'image au moment où la paire n'était pas encore
        ouverte (identité, cadre vide) et n'était plus jamais prévenue : un
        cadre en pixels de mesure était posé comme s'il était en pixels
        d'affichage. Ici, comme le QML, on relit la pose à chaque
        `displayGeometryChanged`, puis on vérifie qu'un cadre connu (pixels de
        mesure) désigne le même contenu dans l'image affichée à l'arrêt, dans
        la vidéo brute posée en lecture et dans l'image de mesure."""
        from src.controllers.measure_controller import MeasureController

        def to_array(img):
            img = img.convertToFormat(img.Format.Format_RGB888)
            arr = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes()).reshape(
                img.height(), img.bytesPerLine())[:, : img.width() * 3].reshape(
                img.height(), img.width(), 3)[:, :, ::-1]
            return arr.astype(np.float32)

        ctrl = MeasureController()
        seen: dict = {}

        def qml_reads():
            seen["affine"] = list(ctrl.leftDisplayAffine)
            seen["frame"] = list(ctrl.leftDisplayFrame)

        ctrl.displayGeometryChanged.connect(qml_reads)
        try:
            qml_reads()
            ctrl.refresh(*self.videos)
            # Changement de prise : l'écran se vide, puis la paire se rouvre
            # sous la même calibration (déjà en mémoire, pas relue).
            ctrl.resetForNewSession()
            ctrl.refresh(*self.videos)
            self.assertGreater(ctrl.frameCount, 0)
            svc = ctrl._service
            self.assertEqual(seen["affine"], list(svc.display_affine(True)),
                             "pose de l'image affichée périmée")
            self.assertEqual(seen["frame"], list(svc.display_frame(True)),
                             "cadre de la vue périmé")
            ax, ay, bx, by = seen["affine"]
            fx, fy, fw, fh = seen["frame"]
            rect_l, _r, _p1, _p2 = svc.get_rectified_pair(2)
            shown = to_array(svc.get_display_pair(2)[0])
            raw = svc.get_raw_pair(2)[0].astype(np.float32)
            w, h = ctrl.frameWidth, ctrl.frameHeight
            ctrl._playing = True
            diffs_shown, diffs_raw = [], []
            # Coins et centre d'un cadre connu, en pixels de mesure.
            for x, y in ((80.0, 60.0), (240.0, 60.0), (80.0, 180.0), (240.0, 180.0), (160.0, 120.0)):
                ref = rect_l[int(y), int(x)].astype(np.float32)
                at_stop = cv2.getRectSubPix(shown, (1, 1), (ax * x + bx, ay * y + by))[0, 0]
                diffs_shown.append(float(np.abs(at_stop - ref).max()))
                p = ctrl.mapRectToDisplay(True, x, y)
                rx, ry = (p.x() - fx) * w / fw, (p.y() - fy) * h / fh
                in_raw = cv2.getRectSubPix(raw, (1, 1), (rx, ry))[0, 0]
                diffs_raw.append(float(np.abs(in_raw - ref).max()))
            self.assertLess(float(np.mean(diffs_shown)), 25.0, diffs_shown)
            self.assertLess(float(np.mean(diffs_raw)), 25.0, diffs_raw)
        finally:
            ctrl._playing = False
            ctrl.shutdown()
            ctrl._service.clear_videos()  # Windows : vidéos libérées avant le nettoyage


if __name__ == "__main__":
    unittest.main()
