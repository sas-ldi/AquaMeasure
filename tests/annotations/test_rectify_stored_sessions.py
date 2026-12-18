"""Une session non active retrouve sa calibration rangée à l'export.

Depuis l'établi par contexte, `camera_parameters/` ne porte que la
calibration de la session active. Exporter une autre session ne doit pas
retomber sur des images brutes parce que l'établi a changé.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.annodb import rectify


def _write_calib(directory: Path, focal: float) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    k = np.array([[focal, 0, 960], [0, focal, 540], [0, 0, 1]], dtype=np.float64)
    np.save(directory / "mtx1.npy", k)
    np.save(directory / "mtx2.npy", k)
    np.save(directory / "dist1.npy", np.zeros(5))
    np.save(directory / "dist2.npy", np.zeros(5))
    np.save(directory / "R.npy", np.eye(3))
    np.save(directory / "T.npy", np.array([[-120.0], [0.0], [0.0]]))


class StoredSessionCalibrationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cam = Path(self._tmp.name) / "camera_parameters"
        _write_calib(self.cam, 1400.0)  # établi : session active
        _write_calib(self.cam / "sessions" / "s-autre" / "calibration", 1100.0)

    def tearDown(self):
        self._tmp.cleanup()

    def test_retrouve_la_calibration_d_une_autre_session(self):
        stored = self.cam / "sessions" / "s-autre" / "calibration"
        sha, _ = rectify._sha256_of_files(stored)
        bench = rectify.load_calibration_profile(self.cam)
        self.assertNotEqual(bench.sha256, sha)
        found = rectify.load_left_rectifier_by_sha(sha, base=self.cam, profile_name="fast_v2")
        self.assertIsNotNone(found)
        self.assertEqual(found.metadata()["calibration_sha256"], sha)

    def test_empreinte_inconnue(self):
        self.assertIsNone(rectify.load_left_rectifier_by_sha("0" * 64, base=self.cam))

    def test_sans_dossier_sessions(self):
        self.assertEqual(rectify.stored_calibration_dirs(Path(self._tmp.name) / "absent"), [])


if __name__ == "__main__":
    unittest.main()
