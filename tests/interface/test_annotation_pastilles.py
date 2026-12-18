"""Pastilles des captures annotées : jamais sur le libellé désigné (18/12/2026).

Posée sur le coin du cadre, la pastille cachait le début du libellé
(« pèce » pour « Espèce »). Elle se pose dehors, et loin d'un texte voisin.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
if str(DOCS) not in sys.path:
    sys.path.insert(0, str(DOCS))

import annotate_screenshots as a  # noqa: E402


def _touches(center, rect) -> bool:
    """Le disque de la pastille touche-t-il le rectangle ?"""
    cx, cy = center
    x, y, w, h = rect
    nx, ny = min(max(cx, x), x + w), min(max(cy, y), y + h)
    return (cx - nx) ** 2 + (cy - ny) ** 2 < a.R ** 2


class PastilleTest(unittest.TestCase):
    def test_pastille_hors_du_cadre(self):
        from PIL import Image

        box = (100.0, 100.0, 160.0, 40.0)
        img = Image.new("RGB", (400, 300), (20, 20, 20))
        center = a.badge_center(box, "tl", img.size, [], a.detail_of(img))
        self.assertFalse(_touches(center, box))

    def test_pastille_evite_un_texte_voisin(self):
        from PIL import Image, ImageDraw

        box = (100.0, 100.0, 160.0, 40.0)
        img = Image.new("RGB", (400, 300), (20, 20, 20))
        draw = ImageDraw.Draw(img)
        for x in range(40, 100, 4):          # « texte » au coin demandé
            draw.line([(x, 60), (x, 100)], fill=(240, 240, 240))
        center = a.badge_center(box, "tl", img.size, [], a.detail_of(img))
        self.assertFalse(_touches(center, (40, 60, 60, 40)))
        self.assertFalse(_touches(center, box))


if __name__ == "__main__":
    unittest.main()
