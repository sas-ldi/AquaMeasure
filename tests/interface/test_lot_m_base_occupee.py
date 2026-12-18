"""Base tenue par un autre programme, référentiel relu sans cesse (lot M).

Chasse aux pannes du 27/11/2026 : la fenêtre gelait 36 s, sans message, quand
la base était tenue par un autre programme (écriture du comptage d'une image
sur le fil de l'interface), et plusieurs secondes à chaque entrée dans Mesure
(référentiel d'espèces relu à chaque fois).
"""

from __future__ import annotations

import os
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtTest import QSignalSpy, QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import main as app_main  # noqa: E402

app_main._setup_paths()

from src.controllers import data_controller as dc  # noqa: E402
from src.controllers.data_controller import DataController  # noqa: E402
from src.controllers.measure_controller import MeasureController  # noqa: E402

ROW = {"exists": True, "ai_count": 3, "validated": False, "manual_count": None}


class BaseOccupeeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.measure = MeasureController()
        self.data = DataController(self.measure, SimpleNamespace(frameCountReady=True, fishCount=3))
        self.data._db_ok = True
        self.data._media_id = "media-1"

    def _wait(self, condition, timeout=6.0):
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QTest.qWait(20)
            if condition():
                return True
        return False

    def test_base_libre_comptage_pose_tout_de_suite(self):
        busy = QSignalSpy(self.data.databaseBusyChanged)
        with patch("fish_db_stats.upsert_frame_abundance_ai") as write, \
                patch("fish_db_stats.get_frame_abundance", return_value=dict(ROW, ai_count=5)), \
                patch.object(self.data, "_refresh_session_stats"):
            self.data.refreshFrameAbundance()
            write.assert_called_once()
            self.assertEqual(write.call_args.args[:3], ("media-1", 0, 3))
        self.assertEqual(self.data.frameAiCount, 5)       # relu en base, comme avant
        self.assertEqual(busy.count(), 0)
        self.assertNotEqual(self.data.statusText, dc.DB_BUSY_TEXT)

    def test_base_occupee_l_interface_ne_gele_pas_et_rien_n_est_perdu(self):
        busy = QSignalSpy(self.data.databaseBusyChanged)
        written = []

        def slow_write(media, frame, count, **_kwargs):
            time.sleep(1.2)     # la base est tenue par un autre programme
            written.append((media, frame, count))

        with patch("fish_db_stats.upsert_frame_abundance_ai", side_effect=slow_write), \
                patch("fish_db_stats.get_frame_abundance", return_value=dict(ROW)), \
                patch.object(self.data, "_refresh_session_stats"):
            start = time.perf_counter()
            self.data.refreshFrameAbundance()
            blocked = time.perf_counter() - start
            # L'interface reprend la main en 200 ms environ, pas en 30 s.
            self.assertLess(blocked, 0.45, blocked)
            self.assertGreaterEqual(blocked, dc.DB_UI_WAIT_S - 0.05)
            self.assertEqual(self.data.statusText,
                             "Base occupée par un autre programme : comptage en attente, "
                             "l'enregistrement sera réessayé")
            self.assertEqual(busy.count(), 1)
            self.assertTrue(busy.at(0)[0])
            self.assertEqual(self.data.frameAiCount, 3)   # le comptage de l'IA, en attendant
            self.assertEqual(written, [])
            # Une seconde demande pendant l'attente ne gèle pas non plus.
            start = time.perf_counter()
            self.data.refreshFrameAbundance()
            self.assertLess(time.perf_counter() - start, 0.45)
            # La base se libère : l'écriture passe, on le dit.
            self.assertTrue(self._wait(lambda: len(written) >= 2 and busy.count() >= 2))
        self.assertEqual(written[0], ("media-1", 0, 3))
        self.assertFalse(busy.at(busy.count() - 1)[0])
        # Lot R : la base de nouveau libre se dit au journal, plus sur l'image.
        self.assertEqual(self.data.statusText, "")
        self.assertEqual(self.data._logs._lines[-1], dc.DB_FREE_TEXT)

    def test_base_verrouillee_l_ecriture_est_reessayee(self):
        calls = []

        def locked_then_free(media, frame, count, **_kwargs):
            calls.append((media, frame, count))
            if len(calls) < 3:
                time.sleep(0.25)
                raise RuntimeError("(sqlite3.OperationalError) database is locked")

        with patch.object(dc, "DB_BUSY_RETRY_S", 0.05), \
                patch("fish_db_stats.upsert_frame_abundance_ai", side_effect=locked_then_free), \
                patch("fish_db_stats.get_frame_abundance", return_value=dict(ROW)), \
                patch.object(self.data, "_refresh_session_stats"):
            start = time.perf_counter()
            self.data.refreshFrameAbundance()
            self.assertLess(time.perf_counter() - start, 0.45)
            self.assertEqual(self.data.statusText, dc.DB_BUSY_TEXT)
            self.assertTrue(self._wait(lambda: self.data.statusText == "" and self.data._logs._lines[-1:] == [dc.DB_FREE_TEXT]))
        # La même écriture, trois fois : rien de perdu, rien d'inventé.
        self.assertEqual(calls, [("media-1", 0, 3)] * 3)
        self.assertEqual(self.data.frameAiCount, 3)

    def test_base_occupee_trois_images_aucune_perte_et_aucune_attente(self):
        """Relecture du lot M : N, N+1, N+2 base occupée perdait N+1.

        Une seule place d'attente : N+2 remplaçait N+1. Et chaque image
        avancée attendait encore 200 ms sur le fil de l'interface.
        """
        written = []
        frames = iter((10, 11, 12))
        shown = SimpleNamespace(playing=False, leftAbsFrame=next(frames))
        self.data._measure = shown

        def slow_write(media, frame, count, **_kwargs):
            time.sleep(0.6)
            written.append(frame)

        with patch("fish_db_stats.upsert_frame_abundance_ai", side_effect=slow_write),                 patch("fish_db_stats.get_frame_abundance", return_value=dict(ROW)),                 patch.object(self.data, "_refresh_session_stats"):
            self.data.refreshFrameAbundance()           # N : la base tient
            self.assertEqual(self.data.statusText, dc.DB_BUSY_TEXT)
            for frame in frames:                        # N+1, N+2
                shown.leftAbsFrame = frame
                start = time.perf_counter()
                self.data.refreshFrameAbundance()
                # Plus aucune attente sur le fil de l'interface.
                self.assertLess(time.perf_counter() - start, 0.1)
            self.assertTrue(self._wait(lambda: len(written) == 3, timeout=8))
            self.assertTrue(self._wait(lambda: self.data.statusText == "" and self.data._logs._lines[-1:] == [dc.DB_FREE_TEXT]))
        self.assertEqual(written, [10, 11, 12])

    def test_echec_d_ecriture_dit_echec_pas_enregistre(self):
        def broken(media, frame, count, **_kwargs):
            time.sleep(0.4)
            raise RuntimeError("disque plein")

        with patch("fish_db_stats.upsert_frame_abundance_ai", side_effect=broken),                 patch("fish_db_stats.get_frame_abundance", return_value=dict(ROW)),                 patch.object(self.data, "_refresh_session_stats"):
            self.data.refreshFrameAbundance()
            self.assertTrue(self._wait(lambda: "non enregistré" in self.data.statusText))
        self.assertNotIn(dc.DB_FREE_TEXT, self.data._logs._lines)
        self.assertIn("disque plein", self.data.statusText)
        self.assertIn("image 0", self.data.statusText)

    def test_referentiel_lu_une_seule_fois(self):
        index = {"nodes": {}, "by_name": {"naso elegans": [{"rank": "species", "id": "t1"}]}}
        with patch("fish_annotate.ensure_fishial_taxonomy_if_needed") as ensure, \
                patch("fish_annotate.build_taxon_index", return_value=index) as build:
            self.data.ensureTaxonomy()
            self.data.ensureTaxonomy()      # chaque entrée dans Mesure
            # L'entrée dans Mesure n'attend pas la lecture : elle arrive par
            # la boucle d'événements.
            self.assertTrue(self.data.waitTaxonomy(5))
            self.data.ensureTaxonomy()
            self.assertEqual(build.call_count, 1)
            self.assertEqual(ensure.call_count, 1)
            # Relu quand un enregistrement a pu créer un taxon.
            self.data._taxonomy_stale = True
            self.data.ensureTaxonomy()
            self.assertTrue(self.data.waitTaxonomy(5))
            self.assertEqual(build.call_count, 2)
            self.assertFalse(self.data._taxonomy_stale)

    def test_suivi_en_cours_aucune_attente_de_la_base_par_image(self):
        """Juge du 07/12/2026 : gels de 200 à 390 ms pendant « Fin du suivi ».

        Le suiveur avance l'image dix fois par seconde en écrivant ses cadres ;
        l'interface attendait la base à chaque image. Pendant le suivi, rien
        n'est demandé à la base ; l'image atteinte est comptée à la fin.
        """
        fish = _FollowingFish()
        data = DataController(self.measure, fish)
        data._db_ok = True
        data._media_id = "media-1"
        with patch("fish_db_stats.upsert_frame_abundance_ai") as write, \
                patch("fish_db_stats.get_frame_abundance", return_value=dict(ROW)) as read, \
                patch.object(data, "_refresh_session_stats"):
            fish.set_following(True)
            for _ in range(5):
                data.refreshFrameAbundance()
            self.assertEqual((write.call_count, read.call_count), (0, 0))
            fish.set_following(False)
            self.assertTrue(self._wait(lambda: read.call_count == 1))
            write.assert_called_once()


class _FollowingFish(QObject):
    followingChanged = Signal()
    frameCountReady = True
    fishCount = 3

    def __init__(self):
        super().__init__()
        self.following = False

    def set_following(self, value: bool) -> None:
        self.following = value
        self.followingChanged.emit()


if __name__ == "__main__":
    unittest.main()
