"""Barre de transport de Mesure : saisie « aller a » et glissement fluide.

Retour terrain : « lecture peu fluide, barre de defilement difficile, besoin
de saisir une frame ou un temps ». Chaque deplacement du curseur relisait et
rectifiait deux images 1080p dans le fil de l'interface (50 a 150 ms) et
relancait comptages SQLite et detection. Pendant un glissement, le controleur
ne demande plus qu'une image par fenetre de 60 ms, dans un fil de travail, et
ne touche a la frame courante qu'au relachement.

Lancement : python -m unittest tests.test_measure_scrub_and_jump
(depuis interface, depot et annotations/src dans PYTHONPATH).
"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from src.controllers import measure_controller as mc  # noqa: E402
from src.controllers.measure_controller import MeasureController, parse_jump_text  # noqa: E402
from src.imaging.frame_image_provider import FrameImageProvider  # noqa: E402


class ParseJumpTextTest(unittest.TestCase):
    def test_formats_acceptes(self):
        fps = 30.0
        self.assertEqual(parse_jump_text("10330", fps), 10330)
        self.assertEqual(parse_jump_text(" 10 330 ", fps), 10330)
        self.assertEqual(parse_jump_text("Image 10330", fps), 10330)
        self.assertEqual(parse_jump_text("5:44.33", fps), round(344.33 * 30))
        self.assertEqual(parse_jump_text("05:44", fps), 344 * 30)
        self.assertEqual(parse_jump_text("344.3s", fps), round(344.3 * 30))
        self.assertEqual(parse_jump_text("344,3 s", fps), round(344.3 * 30))
        self.assertEqual(parse_jump_text("1:02:03.5", fps), round(3723.5 * 30))
        self.assertEqual(parse_jump_text("0", fps), 0)

    def test_cadence_reelle(self):
        self.assertEqual(parse_jump_text("10s", 25.0), 250)
        self.assertEqual(parse_jump_text("0:01", 59.94), 60)

    def test_saisies_refusees(self):
        for text in ("", "   ", "abc", "5:61", "1:75:00", "-3", "12..5s", "5:", ":30", "3e4"):
            self.assertIsNone(parse_jump_text(text, 30.0), text)


class _FakeService:
    """Service minimal : timeline, cadence, et decodage compte et horodate."""

    def __init__(self, left_start=73, total=24242, fps=30.0, decode_s=0.004):
        self._left_start = left_start
        self._total = total
        self._fps = fps
        self._decode_s = decode_s
        self.calls: list[tuple[float, int]] = []
        self._lock = threading.Lock()
        self.image = QImage(8, 6, QImage.Format.Format_RGB888)
        self.image.fill(0)

    # API utilisee par le controleur
    def calibration_loaded(self):
        return True

    def clear_videos(self):
        """Fermeture : le vrai service rend ses lecteurs (lot N)."""

    def left_fps(self):
        return self._fps

    def left_abs_frame(self, index):
        return self._left_start + max(0, index)

    def aligned_index_from_left_abs(self, abs_frame):
        return max(0, min(self._total - 1, int(abs_frame) - self._left_start))

    def get_display_pair(self, index):
        with self._lock:
            self.calls.append((time.perf_counter(), int(index)))
        time.sleep(self._decode_s)
        return self.image, self.image


class JumpTargetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.ctrl = MeasureController()
        self.ctrl._service = _FakeService(left_start=73, total=24242)
        self.ctrl._frame_count = 24242

    def tearDown(self):
        self.ctrl.shutdown()

    def test_numerotation_du_fichier_gauche_a_partir_de_zero(self):
        # Image 10330 du fichier gauche = index 10330 - 73 de la timeline.
        self.assertEqual(self.ctrl.jumpTargetIndex("10330"), 10330 - 73)
        self.assertEqual(self.ctrl.firstLeftAbsFrame, 73)
        self.assertEqual(self.ctrl.lastLeftAbsFrame, 73 + 24242 - 1)
        self.ctrl._frame_index = 10330 - 73
        self.assertEqual(self.ctrl.scrubLeftAbsFrame, 10330)

    def test_temps_du_fichier_gauche(self):
        self.assertEqual(self.ctrl.jumpTargetIndex("5:44.33"), round(344.33 * 30) - 73)

    def test_valeurs_bornees(self):
        self.assertEqual(self.ctrl.jumpTargetIndex("0"), 0)
        self.assertEqual(self.ctrl.jumpTargetIndex("999999"), 24242 - 1)
        self.assertEqual(self.ctrl.jumpTargetIndex("99:00:00"), 24242 - 1)

    def test_illisible_ou_sans_video(self):
        self.assertEqual(self.ctrl.jumpTargetIndex("n'importe"), -1)
        self.ctrl._frame_count = 0
        self.assertEqual(self.ctrl.jumpTargetIndex("10"), -1)


class ScrubThrottleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.ctrl = MeasureController()
        self.service = _FakeService(left_start=0, total=5000)
        self.ctrl._service = self.service
        self.ctrl.set_image_provider(FrameImageProvider())
        self.ctrl._frame_count = 5000
        self.ctrl._frame_index = 100
        self.frame_changes = 0
        self.frames_updated = []
        self.ctrl.frameIndexChanged.connect(self._count_frame_change)
        self.ctrl.framesUpdated.connect(
            lambda: self.frames_updated.append(self.ctrl.displayedFrameIndex))

    def tearDown(self):
        self.ctrl.shutdown()

    def _count_frame_change(self):
        self.frame_changes += 1

    def _pump(self, seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            QCoreApplication.processEvents()
            time.sleep(0.002)

    def _drag(self, positions, every_s=0.005):
        self.ctrl.beginScrub()
        for pos in positions:
            self.ctrl.scrubTo(pos)
            self._pump(every_s)

    def test_au_plus_une_image_par_fenetre_de_60_ms(self):
        positions = list(range(101, 101 + 120 * 7, 7))  # ~0,8 s de geste
        t0 = time.perf_counter()
        self._drag(positions)
        duration = time.perf_counter() - t0
        calls = list(self.service.calls)
        self.assertGreater(len(calls), 3, "le glissement n'a rien affiche")
        budget = int(duration * 1000 / mc.SCRUB_INTERVAL_MS) + 2
        self.assertLessEqual(len(calls), budget, f"{len(calls)} lectures en {duration:.2f} s")
        gaps = [b[0] - a[0] for a, b in zip(calls, calls[1:])]
        # Tolerance d'horloge de 5 ms sur la fenetre de 60 ms.
        self.assertGreaterEqual(min(gaps) * 1000, mc.SCRUB_INTERVAL_MS - 5, gaps)
        # Aucune lecture d'une position deja depassee : la derniere gagne.
        read = [index for _, index in calls]
        self.assertEqual(read, sorted(read))
        # La frame courante n'a pas bouge : ni SQLite, ni detection.
        self.assertEqual(self.frame_changes, 0)
        self.assertEqual(self.ctrl.frameIndex, 100)
        self.assertTrue(self.ctrl.scrubbing)
        self.assertEqual(self.frames_updated, [], "travail par image pendant le glissement")

    def test_le_relachement_lit_l_image_exacte(self):
        positions = list(range(101, 101 + 40 * 11, 11))
        self._drag(positions)
        last = positions[-1]
        self.ctrl.endScrub(last)
        self._pump(0.4)
        self.assertFalse(self.ctrl.scrubbing)
        self.assertEqual(self.ctrl.frameIndex, last)
        self.assertEqual(self.frame_changes, 1, "une seule mise a jour de la frame courante")
        self.assertEqual(self.service.calls[-1][1], last)
        self.assertEqual(self.ctrl.displayedFrameIndex, last)
        self.assertEqual(self.frames_updated, [last])

    def test_hors_glissement_les_fleches_ne_sont_pas_retenues(self):
        for index in (200, 201, 202):
            self.ctrl.frameIndex = index
            self._pump(0.03)
        end = time.perf_counter() + 1.0
        while self.ctrl.displayedFrameIndex != 202 and time.perf_counter() < end:
            self._pump(0.01)
        self.assertEqual([i for _, i in self.service.calls][-1], 202)
        self.assertEqual(self.ctrl.displayedFrameIndex, 202)
        # Hors glissement, aucune attente imposee entre deux images.
        self.assertEqual(sorted({i for _, i in self.service.calls}), [200, 201, 202])

    def test_la_lecture_ne_decode_rien(self):
        self.ctrl._playing = True
        self.ctrl.frameIndex = 300
        self._pump(0.1)
        self.assertEqual(self.service.calls, [])


if __name__ == "__main__":
    unittest.main()
