"""Mire ChArUco tenue dans un sens ou dans l'autre.

Retour terrain : « Mire A3 : colonnes = 7, lignes = 5, et non l'inverse ».
Le terrain tient la mire en paysage et compte 7 cases en largeur ; OpenCV
attend le sens du fichier imprime (5, 7). Saisie a l'envers, la grille ne
donne aucun coin et la sonde ne retrouvait jamais 20 x 7 (hors de sa plage
3-13 x 3-9). Le moteur essaie maintenant la grille inversee et l'adopte
pour le passage, en le disant.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for candidate in (REPO_ROOT, APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

# PySide6 avant le moteur (comme l'appli) ; la table des mires chargee ici est
# celle que le moteur lit dans sys.modules pour sa sonde.
from src.controllers.settings_controller import CHARUCO_PRESETS  # noqa: E402

import cv2 as cv  # noqa: E402
import numpy as np  # noqa: E402

import aquameasure as am  # noqa: E402

A3 = CHARUCO_PRESETS["a3"]
LONG = CHARUCO_PRESETS["long"]
DICT_ID = am.CHARUCO_DICT_MAP[A3["dict"]]

# Images extraites des vraies videos du 2026-07-09 (petite mire G/D, grande
# mire D). Trop lourdes pour le depot : testees seulement si presentes,
# dans le dossier donne par AQUAMEASURE_CHARUCO_FRAMES.
_FRAMES_DIR = os.environ.get("AQUAMEASURE_CHARUCO_FRAMES")
REAL_FRAMES = Path(_FRAMES_DIR) if _FRAMES_DIR else None


def _board_image(preset, px_per_square=90, margin=60):
    """Mire synthetique au sens du fichier imprime, dans un cadre blanc."""
    sx, sy = preset["sq"]
    board, _, _ = am._make_charuco(
        sx, sy, preset["square_mm"], preset["marker_mm"],
        am.CHARUCO_DICT_MAP[preset["dict"]])
    img = board.generateImage((sx * px_per_square, sy * px_per_square), None, 0)
    return cv.copyMakeBorder(img, margin, margin, margin, margin,
                             cv.BORDER_CONSTANT, value=255)


def _pick(gray, grid, preset):
    return am._pick_charuco_orientation(
        [gray], grid[0], grid[1], preset["square_mm"], preset["marker_mm"],
        am.CHARUCO_DICT_MAP[preset["dict"]])


class _Sig:
    def __init__(self):
        self.calls = []

    def emit(self, *args):
        self.calls.append(args)


class _Worker:
    """Le strict necessaire de CalibrationWorkerFast pour la sonde."""

    def __init__(self, grid, preset):
        self.squares_x, self.squares_y = grid
        self.square_length_mm = preset["square_mm"]
        self.marker_length_mm = preset["marker_mm"]
        self.aruco_dict_id = am.CHARUCO_DICT_MAP[preset["dict"]]
        for name in ("log", "progress", "error", "frame_preview",
                     "suggest_config", "live_status", "phase", "opencv_busy",
                     "scan_counts", "stereo_ready", "verify_ready", "finished"):
            setattr(self, name, _Sig())

    def logs(self):
        return [c[0] for c in self.log.calls]


def _write_video(path, gray, n_frames=6):
    frame = cv.cvtColor(gray, cv.COLOR_GRAY2BGR)
    h, w = frame.shape[:2]
    out = cv.VideoWriter(str(path), cv.VideoWriter_fourcc(*"MJPG"), 10, (w, h))
    for _ in range(n_frames):
        out.write(frame)
    out.release()


class OrientationChoiceTest(unittest.TestCase):
    def test_grille_juste_inchangee(self):
        gray = _board_image(A3)
        sx, sy, n_typed, n_swapped = _pick(gray, (5, 7), A3)
        self.assertEqual((sx, sy), (5, 7))
        self.assertGreaterEqual(n_typed, am.MIN_CALIB_CORNERS)
        self.assertEqual(n_swapped, 0)

    def test_petite_mire_saisie_7x5_bascule_en_5x7(self):
        sx, sy, n_typed, n_swapped = _pick(_board_image(A3), (7, 5), A3)
        self.assertEqual((sx, sy), (5, 7))
        self.assertEqual(n_typed, 0)
        self.assertGreaterEqual(n_swapped, am.MIN_CALIB_CORNERS)

    def test_grande_mire_saisie_7x20_bascule_en_20x7(self):
        sx, sy, _, _ = _pick(_board_image(LONG, px_per_square=70), (7, 20), LONG)
        self.assertEqual((sx, sy), (20, 7))

    def test_mire_7x5_paysage_du_depot_inchangee(self):
        # data/charuco_mire_7x5_50mm.png est une vraie mire 7 x 5 (fichier paysage).
        img = cv.imread(str(Path(__file__).resolve().parent / "data" / "charuco_mire_7x5_50mm.png"),
                       cv.IMREAD_GRAYSCALE)
        self.assertIsNotNone(img)
        scale = 1200 / max(img.shape)
        img = cv.resize(img, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
        img = cv.copyMakeBorder(img, 60, 60, 60, 60, cv.BORDER_CONSTANT, value=255)
        self.assertEqual(_pick(img, (7, 5), A3)[:2], (7, 5))
        self.assertEqual(_pick(img, (5, 7), A3)[:2], (7, 5))

    def test_rien_ne_bascule_sans_mire_ni_avec_mauvais_dictionnaire(self):
        blank = np.full((600, 800), 255, np.uint8)
        self.assertEqual(_pick(blank, (7, 5), A3), (7, 5, 0, 0))
        other = dict(A3, dict="DICT_4X4_50")
        self.assertEqual(_pick(_board_image(A3), (7, 5), other)[:2], (7, 5))

    def test_bascule_journalisee_et_visible(self):
        worker = _Worker((7, 5), A3)
        self.assertTrue(am._adopt_charuco_orientation(
            worker, [_board_image(A3)], "Images de test G/D"))
        self.assertEqual((worker.squares_x, worker.squares_y), (5, 7))
        message = "Mire reconnue en 5 × 7 (sens du fichier imprimé)"
        self.assertEqual(worker.live_status.calls, [(message,)])
        self.assertTrue(any(message in line for line in worker.logs()))
        self.assertNotIn("—", message)

    def test_grille_juste_ni_journal_ni_message(self):
        worker = _Worker((5, 7), A3)
        self.assertFalse(am._adopt_charuco_orientation(
            worker, [_board_image(A3)], "Images de test G/D"))
        self.assertEqual((worker.squares_x, worker.squares_y), (5, 7))
        self.assertEqual(worker.live_status.calls, [])
        self.assertEqual(worker.log.calls, [])


@unittest.skipUnless(REAL_FRAMES is not None and REAL_FRAMES.is_dir(), "images terrain absentes")
class RealFramesTest(unittest.TestCase):
    def _gray(self, name):
        img = cv.imread(str(REAL_FRAMES / name), cv.IMREAD_GRAYSCALE)
        self.assertIsNotNone(img, name)
        return img

    def test_petite_mire_deux_cameras(self):
        for name in ("A3L_best_f6244.jpg", "A3R_best_f5352.jpg"):
            gray = self._gray(name)
            self.assertEqual(_pick(gray, (5, 7), A3)[:2], (5, 7), name)
            sx, sy, n_typed, n_swapped = _pick(gray, (7, 5), A3)
            self.assertEqual((sx, sy, n_typed), (5, 7, 0), name)
            self.assertGreaterEqual(n_swapped, 20, name)

    def test_grande_mire(self):
        gray = self._gray("BIGR_best_f6560.jpg")
        self.assertEqual(_pick(gray, (20, 7), LONG)[:2], (20, 7))
        sx, sy, n_typed, n_swapped = _pick(gray, (7, 20), LONG)
        self.assertEqual((sx, sy, n_typed), (20, 7, 0))
        self.assertGreaterEqual(n_swapped, 100)


class ProbeTest(unittest.TestCase):
    """La sonde sur la premiere image de la video gauche."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _probe(self, preset, grid, px_per_square=90):
        video = Path(self.tmp.name) / "left.avi"
        _write_video(video, _board_image(preset, px_per_square))
        worker = _Worker(grid, preset)
        board, det, aruco = am._make_charuco(
            grid[0], grid[1], worker.square_length_mm,
            worker.marker_length_mm, worker.aruco_dict_id)
        ok = am._run_board_probe(
            worker, str(video), 0, grid[0], grid[1],
            worker.square_length_mm, worker.marker_length_mm,
            worker.aruco_dict_id, board, det, aruco)
        self.assertTrue(ok)
        return worker

    def test_grille_juste_inchangee(self):
        worker = self._probe(A3, (5, 7))
        self.assertEqual((worker.squares_x, worker.squares_y), (5, 7))
        self.assertEqual(worker.live_status.calls, [])
        self.assertEqual(worker.suggest_config.calls, [])

    def test_7x5_saisi_sur_mire_5x7(self):
        worker = self._probe(A3, (7, 5))
        self.assertEqual((worker.squares_x, worker.squares_y), (5, 7))
        self.assertEqual(
            worker.live_status.calls,
            [("Mire reconnue en 5 × 7 (sens du fichier imprimé)",)])
        self.assertEqual(worker.suggest_config.calls, [])

    def test_7x20_saisi_sur_grande_mire(self):
        worker = self._probe(LONG, (7, 20), px_per_square=70)
        self.assertEqual((worker.squares_x, worker.squares_y), (20, 7))
        self.assertEqual(worker.suggest_config.calls, [])

    def test_balayage_retrouve_la_grande_mire(self):
        # Ni la saisie ni son inverse : seul le balayage etendu aux mires du
        # projet retrouve 20 x 7 (hors de la plage 3-13 x 3-9).
        worker = self._probe(LONG, (8, 11), px_per_square=70)
        self.assertEqual(worker.suggest_config.calls, [(20, 7)])


class WorkerStartTest(unittest.TestCase):
    """Le scan recoit la grille adoptee, verifiee sur les deux cameras."""

    def _run(self, grid, sample_frames=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        _write_video(root / "left.avi", _board_image(A3))
        _write_video(root / "right.avi", _board_image(A3))
        worker = am.CalibrationWorkerFast.__new__(am.CalibrationWorkerFast)
        fake = _Worker(grid, A3)
        for name in ("log", "progress", "error", "frame_preview",
                     "suggest_config", "live_status", "phase", "opencv_busy",
                     "scan_counts", "stereo_ready", "verify_ready", "finished"):
            setattr(worker, name, getattr(fake, name))
        worker._cancelled = False
        worker.left_video = str(root / "left.avi")
        worker.right_video = str(root / "right.avi")
        worker.squares_x, worker.squares_y = grid
        worker.square_length_mm = A3["square_mm"]
        worker.marker_length_mm = A3["marker_mm"]
        worker.aruco_dict_id = DICT_ID
        seen = {}

        class _Stop(Exception):
            pass

        def scan(left, right, t0, t1, delta, board, *args, **kwargs):
            seen["board"] = tuple(board.getChessboardSize())
            raise _Stop()

        timeline = {"left_sync": 0, "right_sync": 0, "sync_delta": 0,
                    "t_start": 0, "t_end": 5, "available": 6}
        frames = (am._charuco_orientation_frames if sample_frames
                  else (lambda *a, **k: []))
        with mock.patch.object(am, "_load_calib_timeline", return_value=timeline), \
                mock.patch.object(am, "_scan_stereo_coupled_v2", side_effect=scan), \
                mock.patch.object(am, "_charuco_orientation_frames", side_effect=frames), \
                mock.patch.object(am, "calib_profile_dir", return_value=str(root / "out")), \
                mock.patch.object(am.tempfile, "gettempdir", return_value=str(root)):
            worker.run()
        return worker, fake, seen

    def test_bascule_par_la_sonde_seule_le_scan_recoit_5x7(self):
        # Images de test sans mire : seule la sonde voit l'inversion, et
        # le board passe au scan doit etre reconstruit.
        worker, fake, seen = self._run((7, 5), sample_frames=False)
        self.assertEqual(seen["board"], (5, 7))
        self.assertTrue(any("Sonde" in line for line in fake.logs()))

    def test_7x5_saisi_le_scan_recoit_5x7(self):
        worker, fake, seen = self._run((7, 5))
        self.assertEqual(seen["board"], (5, 7))
        self.assertEqual((worker.squares_x, worker.squares_y), (5, 7))
        self.assertIn(("Mire reconnue en 5 × 7 (sens du fichier imprimé)",),
                      fake.live_status.calls)
        self.assertTrue(any("Images de test G/D" in line for line in fake.logs()))

    def test_5x7_saisi_rien_ne_change(self):
        worker, fake, seen = self._run((5, 7))
        self.assertEqual(seen["board"], (5, 7))
        self.assertEqual(fake.live_status.calls, [])
        self.assertFalse(any("Mire reconnue" in line for line in fake.logs()))


if __name__ == "__main__":
    unittest.main()
