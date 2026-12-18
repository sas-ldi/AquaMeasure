"""Cadrage d'arrivée de la vue de mesure, sans coins noirs (verdict PV du 28/10).

En pause, l'image « tout le champ » (D6) montre les coins noirs de la
rectification (~20 % du cadre). La vue s'ouvre désormais sur le plus grand
rectangle au format de la vidéo où les DEUX caméras ont des pixels filmés ;
le zoom arrière rend tout le champ. On le vérifie sur les CARTES de
rectification réellement calculées, avec la caméra de terrain des tests de
`test_measure_display_rectification`.

Module séparé : `aquameasure` charge l'ancienne interface PyQt6, incompatible
avec le greffon QtMultimedia des tests QML de la page.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402, F401  (Qt avant OpenCV)

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent, APP_ROOT.parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import aquameasure as am  # noqa: E402
from src.backend.measure_service import display_frame_rects, display_home_rects  # noqa: E402
from test_measure_display_rectification import SIZE, _stereo_rig  # noqa: E402


class HomeFramingTest(unittest.TestCase):
    """Le cadrage d'arrivée : pixels filmés seulement, mêmes pour les deux vues."""

    @classmethod
    def setUpClass(cls):
        cls.cache = am._ensure_stereo_display_cache(*_stereo_rig(), SIZE, {})
        cls.homes = display_home_rects(cls.cache, SIZE)
        cls.frames = display_frame_rects(cls.cache, SIZE)

    def test_le_cadrage_ne_montre_que_des_pixels_filmes(self):
        self.assertIsNotNone(self.homes)
        w, h = SIZE
        for (x, y, cw, ch), affine_key, mx, my in zip(
                self.homes, ("disp_affine1", "disp_affine2"),
                ("disp_map1x", "disp_map2x"), ("disp_map1y", "disp_map2y")):
            self.assertAlmostEqual(cw / ch, w / h, places=6)
            ax, ay, bx, by = self.cache[affine_key]
            # Coins et bords du cadrage, en pixels d'affichage : la carte de
            # rectification y lit un pixel de l'image brute (pas du noir).
            us = np.linspace(x, x + cw, 41) * ax + bx
            vs = np.linspace(y, y + ch, 41) * ay + by
            border = [(u, vs[0]) for u in us] + [(u, vs[-1]) for u in us] \
                + [(us[0], v) for v in vs] + [(us[-1], v) for v in vs]
            for u, v in border:
                ui = int(np.clip(round(u), 0, w - 1))
                vi = int(np.clip(round(v), 0, h - 1))
                sx = float(self.cache[mx][vi, ui])
                sy = float(self.cache[my][vi, ui])
                self.assertTrue(-2 <= sx <= w + 1 and -2 <= sy <= h + 1, (affine_key, u, v, sx, sy))

    def test_meme_place_relative_dans_les_deux_vues_et_vraiment_plus_serre(self):
        (hx1, hy1, hw1, hh1), (hx2, hy2, hw2, hh2) = self.homes
        (fx1, fy1, fw1, fh1), (fx2, fy2, fw2, fh2) = self.frames
        self.assertAlmostEqual(hw1, hw2)
        self.assertAlmostEqual(hy1, hy2)
        self.assertAlmostEqual((hx1 + hw1 / 2) - (fx1 + fw1 / 2), (hx2 + hw2 / 2) - (fx2 + fw2 / 2), places=6)
        self.assertLess(hw1, 0.98 * fw1)
        self.assertGreater(hw1, 0.45 * fw1)


if __name__ == "__main__":
    unittest.main()
