"""Calibration ChArUco avec OpenCV 4 comme avec OpenCV 5.

Recette du 27/10/2026 sur les vraies vidéos de la petite mire : après 314 s
de scan, la calibration s'arrêtait sur « Vue 0: objpoints shape invalide
(6, 3) (attendu N×1×3) ». OpenCV 5 (autorisé par ``opencv-python>=4.8``)
rend ``matchImagePoints`` en N×3 / N×2 au lieu de N×1×3 / N×1×2. Le moteur
ramène désormais toutes les correspondances à la forme attendue.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for candidate in (REPO_ROOT, APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.controllers.settings_controller import CHARUCO_PRESETS  # noqa: E402

import cv2 as cv  # noqa: E402
import numpy as np  # noqa: E402

import aquameasure as am  # noqa: E402

A3 = CHARUCO_PRESETS["a3"]


def _a3_board():
    sx, sy = A3["sq"]
    return am._make_charuco(sx, sy, A3["square_mm"], A3["marker_mm"],
                            am.CHARUCO_DICT_MAP[A3["dict"]])


def _a3_frame():
    board, _, _ = _a3_board()
    sx, sy = A3["sq"]
    gray = board.generateImage((sx * 90, sy * 90), None, 0)
    gray = cv.copyMakeBorder(gray, 60, 60, 60, 60, cv.BORDER_CONSTANT, value=255)
    return cv.cvtColor(gray, cv.COLOR_GRAY2BGR)


class _FlatBoard:
    """Board dont matchImagePoints répond comme OpenCV 5 (N×3 / N×2)."""

    def matchImagePoints(self, corners, ids):
        n = len(ids)
        obj = np.column_stack([np.arange(n), np.arange(n) % 3, np.zeros(n)])
        return obj.astype(np.float32), np.asarray(corners, np.float32).reshape(-1, 2)


class CalibOpenCvShapesTest(unittest.TestCase):
    def test_forme_opencv5_ramenee_a_n_1_3(self):
        corners = np.random.default_rng(0).random((8, 1, 2)).astype(np.float32) * 100
        ids = np.arange(8, dtype=np.int32).reshape(-1, 1)
        obj, img = am._match_charuco_points(_FlatBoard(), corners, ids)
        self.assertEqual(obj.shape, (8, 1, 3))
        self.assertEqual(img.shape, (8, 1, 2))
        am._validate_calib_points([obj], [img], lambda _m: None)

    def test_entree_du_scan_acceptee_par_la_validation(self):
        board, detector, _ = _a3_board()
        cache = []
        with tempfile.TemporaryDirectory(prefix="calib_shapes_") as folder:
            entry = am._save_charuco_detection_entry(
                _a3_frame(), 0, folder, board, detector, cache)
        self.assertIsNotNone(entry, "la mire synthétique doit être détectée")
        self.assertEqual(entry["obj_pts"].shape[1:], (1, 3))
        self.assertEqual(entry["img_pts"].shape[1:], (1, 2))
        am._validate_calib_points([entry["obj_pts"]], [entry["img_pts"]],
                                  lambda _m: None)

    def test_paire_stereo_rendue_en_n_1_3(self):
        board, detector, _ = _a3_board()
        cache = []
        with tempfile.TemporaryDirectory(prefix="calib_shapes_") as folder:
            entry = am._save_charuco_detection_entry(
                _a3_frame(), 0, folder, board, detector, cache)
        result = am._stereo_points_from_pair(entry, entry, board)
        self.assertIsNotNone(result)
        self.assertEqual(result[0].shape[1:], (1, 3))


if __name__ == "__main__":
    unittest.main()
