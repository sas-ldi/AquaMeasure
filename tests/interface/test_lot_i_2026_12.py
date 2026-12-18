"""Lot I (07/12/2026) : écart d'une prise rouverte, Fishial sur l'image arrêtée,
messages du suivi.

1. Une prise mesurée, fermée puis rouverte, retrouve l'écart gauche/droite de
   ses poissons mesurés (points A et B du lot H) : un poisson tracé à droite et
   non retrouvé à gauche prend cet écart, et seulement celui de la calibration
   chargée ; les écarts se lisent hors du fil de l'interface.
2. D21 : la détection de l'image arrêtée (et le premier chargement du
   détecteur) tourne dans un fil.
3. Messages du suivi : raccord à un suivi existant, position gardée montrée
   à la reprise, étendue d'une piste avec ses trous.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from interface import test_mesure_alertes_2026_11 as alertes  # noqa: E402

SHA = "sha-essai"
SHIFT = 20.0
RIGHT_BOX = (10.0, 10.0, 30.0, 30.0)


# ── 1. Écart d'une prise rouverte ──────────────────────────────────────────
class EcartDeLaPriseRouverteTest(alertes.ConfirmationEtTraceTest):
    def _save_measured_fish(self) -> None:
        from src.annodb import measurement_points as mp

        points = mp.build_points(
            raw_left=[(100.0, 200.0), (300.0, 210.0)], raw_right=[(82.0, 201.0), (281.0, 211.0)],
            rect_left=[(110.0, 200.0), (310.0, 210.0)],
            rect_right=[(110.0 - SHIFT, 200.0), (310.0 - SHIFT, 210.0)],
            left_frame_index=5, right_frame_index=5, image_size=(64, 48), length_mm=410.0,
            calibration_sha256=SHA)
        with patch.object(self.ctrl.measure(), "measure_points", return_value=dict(points)):
            self._measured(410.0, {})
        self._wait_written(410.0)

    def _reopen(self, video: str) -> None:
        """Ouvre la prise de `video` comme la personne, depuis la session."""
        pairs = self._session(self.sid)["pairs"]
        pair = next(p for p in pairs if Path(p["left_path"] or "").name == Path(video).name)
        self._open_take(pair["pair_id"])
        self.ctrl.measure().refresh()       # l'établi porte la paire de la prise active
        self._pump()
        self.assertEqual(Path(self.ctrl.measure().leftVideo).name, Path(video).name)
        self.assertTrue(self.ctrl.fish().waitOverlayData(5))

    def _draw_right(self) -> dict:
        fish = self.ctrl.fish()
        # Vue gauche unie : le poisson ne s'y retrouve pas (K8), seul l'écart
        # de la prise peut placer son cadre gauche.
        # Images de la prise de test : 64 x 48.
        left = np.full((48, 64, 3), 90, np.uint8)
        right = np.random.default_rng(7).integers(0, 255, (48, 64, 3), dtype=np.uint8)
        before = fish.lastBoxCount
        with patch.object(fish, "_rectified_now", return_value=(left, right, ("synth", 0, 1))):
            created = fish.addManualBoxFromRight(*RIGHT_BOX)
        return fish.lastBoxAtIndex(before) if created else {}

    def test_prise_fermee_puis_rouverte_garde_l_ecart_de_ses_mesures(self):
        self._save_measured_fish()
        fish = self.ctrl.fish()
        measure = self.ctrl.measure()
        with patch.object(measure, "calibration_sha256", return_value=SHA):
            self._reopen(self.videos["L2"])           # autre prise : rien à reprendre
            self.assertEqual(fish._prise_shifts, {})
            self.assertEqual(self._draw_right(), {}, "aucun repère sur la prise 2")
            self._reopen(self.videos["L1"])           # la prise mesurée, rouverte
            self.assertEqual(fish._prise_shifts, {}, "rien d'appris pendant cette ouverture")
            # La clé relue porte les x qui reconnaissent la mesure de la séance.
            self.assertEqual([key[2] for key in fish._stored_prise_shifts[SHA]],
                             [(110.0, 310.0, 110.0 - SHIFT, 310.0 - SHIFT)])
            created = self._draw_right()
        self.assertTrue(created, "l'écart relu en base place le cadre gauche")
        self.assertTrue(created["leftEstimated"])
        self.assertEqual(created["leftEstimateSource"], "prise")
        self.assertAlmostEqual(created["x1"], RIGHT_BOX[0] + SHIFT, delta=0.5)
        self.assertAlmostEqual(created["x2"], RIGHT_BOX[2] + SHIFT, delta=0.5)
        self.assertAlmostEqual(created["y1"], RIGHT_BOX[1], delta=0.5, msg="même ligne")

    def test_l_ecart_d_une_autre_calibration_ne_sert_pas(self):
        self._save_measured_fish()
        with patch.object(self.ctrl.measure(), "calibration_sha256", return_value="autre"):
            self._reopen(self.videos["L2"])
            self._reopen(self.videos["L1"])
            self.assertEqual(self._draw_right(), {})


class EcartsLusHorsDuFilTest(unittest.TestCase):
    """Une vidéo inconnue de la base se reconnaît en lisant son contenu :
    les écarts se lisent dans le fil de l'overlay, jamais sur celui de
    l'interface (même banc que `test_gels_mesure.FishOverlayOffThreadTest`)."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication

        from src.controllers import data_controller as dc
        from src.controllers.fish_controller import FishController
        from interface.test_saved_boxes_reopen import _Measure

        self.app = QApplication.instance() or QApplication([])
        for target in (patch.object(FishController, "warm_fishial", lambda *_a, **_k: None),
                       patch("src.controllers.fish_controller.worker_db_ready", return_value=True),
                       patch("fish_annotate.list_video_annotation_overlays", return_value={}),
                       patch("fish_annotate.list_grazing_intervals", return_value=[])):
            target.start()
            self.addCleanup(target.stop)
        self.measure = _Measure(Path("prise1.mp4"))
        self.fish = FishController(self.measure)
        self.addCleanup(dc.wait_for_workers)
        self.addCleanup(self.fish.waitOverlayData)

    def test_ecarts_lus_dans_le_fil_de_l_overlay(self):
        import threading
        import time

        on_main = []

        def slow(path):
            on_main.append(threading.current_thread() is threading.main_thread())
            time.sleep(0.5)     # vidéo inconnue : son contenu est lu
            return {SHA: {("mesure", "a"): SHIFT}}

        with patch("fish_annotate.measured_shifts_by_calibration", side_effect=slow):
            self.measure.leftVideo = "prise2.mp4"
            start = time.perf_counter()
            self.measure.leftVideoChanged.emit()
            blocked = time.perf_counter() - start
            self.assertTrue(self.fish.waitOverlayData(5))
        self.assertLess(blocked, 0.2, f"ouverture de la prise figée {blocked:.3f} s")
        self.assertEqual(on_main, [False])
        self.assertEqual(self.fish._stored_prise_shifts, {SHA: {("mesure", "a"): SHIFT}})


class PoissonMesureCompteUneFoisTest(EcartsLusHorsDuFilTest):
    """Relecture de 4a41f7d : un poisson mesuré pendant la séance, relu en base
    après l'enregistrement, ne compte qu'une fois dans la médiane des écarts."""

    test_ecarts_lus_dans_le_fil_de_l_overlay = None     # même banc, autre sujet

    def test_poisson_mesure_puis_relu_en_base_compte_une_fois(self):
        fish = self.fish
        self.measure.calibration_sha256 = lambda: SHA
        fish._stored_prise_shifts_path = self.measure.leftVideo
        # Base : le poisson a (x au centième) et un autre poisson b.
        fish._stored_prise_shifts = {SHA: {
            ("mesure", "a", (110.04, 310.0, 90.04, 290.0)): SHIFT,
            ("mesure", "b", (400.0, 500.0, 360.0, 460.0)): 40.0}}
        # Séance : le même poisson a, mesuré à l'image 5 (x au dixième).
        fish._prise_shifts = {("mesure", 5, (110.0, 310.0, 90.0, 290.0)): SHIFT}
        self.assertEqual(fish._known_right_shift(), (40.0, "prise"), "a ne compte qu'une fois")
        # Un poisson mesuré et pas encore enregistré compte, lui.
        fish._prise_shifts[("mesure", 9, (600.0, 700.0, 590.0, 690.0))] = 10.0
        self.assertEqual(fish._known_right_shift(), (SHIFT, "prise"))

    def test_la_base_donne_les_x_qui_reconnaissent_la_mesure(self):
        from src.annodb import measurement_points as mp

        points = mp.build_points(
            raw_left=[(1.0, 2.0), (3.0, 4.0)], raw_right=[(1.0, 2.0), (3.0, 4.0)],
            rect_left=[(110.004, 200.0), (310.0, 210.0)], rect_right=[(90.0, 200.0), (290.0, 210.0)],
            left_frame_index=5, right_frame_index=5, image_size=(64, 48), length_mm=410.0)
        self.assertEqual(mp.rectified_xs(points), (110.0, 310.0, 90.0, 290.0))
        self.assertIsNone(mp.rectified_xs({}))


class ImageArreteeDetecteeDansUnFilTest(EcartsLusHorsDuFilTest):
    """D21 : le premier chargement de Fishial sur processeur (3 s au banc du
    07/12) se fait dans le fil de la détection, jamais sur celui de
    l'interface."""

    test_ecarts_lus_dans_le_fil_de_l_overlay = None     # même banc, autre sujet

    def test_premier_chargement_du_detecteur_hors_du_fil(self):
        import threading
        import time

        frame = np.full((48, 64, 3), 90, np.uint8)
        self.measure.rectified_pair = lambda _index: (frame, None, None, None)
        on_main = []

        def slow_first_load(image, **_kwargs):
            on_main.append(threading.current_thread() is threading.main_thread())
            time.sleep(0.5)     # chargement du modèle, puis détection
            return [{"x1": 1.0, "y1": 1.0, "x2": 20.0, "y2": 20.0, "confidence": 0.9}]

        ready = type("Ready", (), {"is_available": lambda self: True})()
        with patch("fish_detectors.registry", return_value=ready), \
                patch("fish_detect.detect_fish", side_effect=slow_first_load), \
                patch("fishial_classify.is_available", return_value=False):
            start = time.perf_counter()
            self.fish.detectCurrentFrame()
            blocked = time.perf_counter() - start
            self.assertTrue(self.fish.busy)
            end = time.time() + 5
            while self.fish.busy and time.time() < end:
                self.app.processEvents()
                time.sleep(0.01)
        self.assertLess(blocked, 0.2, f"arrêt sur image figé {blocked:.3f} s")
        self.assertFalse(self.fish.busy)
        self.assertEqual(on_main, [False])
        self.assertEqual(self.fish.lastBoxCount, 1)


# ── 3. Messages du suivi (relecture de 8c85c8f) ──────────────────────────────
from interface.test_suivi_rapide import _WorkerCase, fish_box  # noqa: E402
from src.backend import tracking_worker as tw  # noqa: E402


class RaccordDuSuiviProlongeTest(_WorkerCase):
    """a. Le raccord dit vrai : « votre cadre » seulement pour un cadre posé
    par la personne ; à une position calculée d'avant, où reprendre.
    b. Une reprise sur une image déjà en base montre la position gardée."""

    TRACK = 7

    def _prolonged(self, keyframes=(), boxes=None, frames=None):
        worker = self.make_worker()
        frames = list(range(20, 41)) if frames is None else list(frames)
        worker._apply_protect(self.TRACK, frames, "", keyframes, boxes)
        return worker

    def test_raccord_avant_un_trou_dit_de_reprendre_au_trou(self):
        """Relecture de 4a41f7d : piste 10–20 privée de 14–16, raccord à
        l'image 10 : on reprend à l'image 14, pas après l'image 20."""
        worker = self._prolonged(frames=[f for f in range(10, 21) if f not in (14, 15, 16)])
        self.follow(worker, fish_box(0), 0, 60, track_id=self.TRACK)
        _generation, frame, message = self.joined[0]
        self.assertEqual(frame, 10)
        self.assertEqual(message, tw.FOLLOW_JOINED_HOLE_MESSAGE.format(frame=10, resume=14))
        self.assertEqual(message, "Rejoint le suivi existant à l'image 10 : "
                                  "reprenez à l'image 14.")

    def test_raccord_a_une_position_calculee_dit_ou_reprendre(self):
        worker = self._prolonged()
        self.follow(worker, fish_box(0), 0, 60, track_id=self.TRACK)
        self.assertEqual(len(self.joined), 1)
        _generation, frame, message = self.joined[0]
        self.assertEqual(frame, 20)
        self.assertEqual(message, "Rejoint le suivi existant à l'image 20 : "
                                  "reprenez après l'image 40.")
        self.assertNotIn("votre cadre", message)
        self.assertNotIn("—", message)

    def test_raccord_au_cadre_pose_par_la_personne_garde_sa_phrase(self):
        worker = self._prolonged(keyframes=[20])
        self.follow(worker, fish_box(0), 0, 60, track_id=self.TRACK)
        _generation, frame, message = self.joined[0]
        self.assertEqual(frame, 20)
        self.assertTrue(message.startswith("Raccordé à votre cadre de "), message)

    def test_reprise_sur_une_image_en_base_montre_la_position_gardee(self):
        kept = fish_box(20)
        # Le cadre d'où la personne repart (celui de sa fiche) est décalé.
        seed = dict(kept, x1=kept["x1"] + 9, x2=kept["x2"] + 9, y1=kept["y1"] - 5)
        worker = self._prolonged(boxes={20: kept})
        self.follow(worker, seed, 20, 60, track_id=self.TRACK)
        shown = [box for _g, frame, box in self.progress if frame == 20]
        self.assertTrue(shown)
        for key in ("x1", "y1", "x2", "y2"):
            self.assertAlmostEqual(shown[0][key], kept[key], places=3, msg=key)
        self.assertEqual(shown[0]["origin"], tw.ORIGIN_KEYFRAME)
        self.assertNotIn(20, worker._added[self.TRACK], "position d'avant jamais réécrite")


class TrousDeLaPisteTest(EcartsLusHorsDuFilTest):
    """c. « images 3–20 » se dit avec ses trous quand la piste en a."""

    test_ecarts_lus_dans_le_fil_de_l_overlay = None     # même banc, autre sujet

    def test_l_etendue_dit_les_trous(self):
        from src.controllers.fish_controller import FishController

        holed = [f for f in range(3, 21) if f not in (8, 9, 15)]
        self.assertEqual(FishController._frames_span(list(range(3, 21))), "images 3–20")
        self.assertEqual(FishController._frames_span(holed),
                         "images 3–20, avec des trous : 15 images suivies sur 18")

    def _finish(self, frames, prolong=None) -> str:
        fish = self.fish
        fish._graze_behavior = None
        fish._graze_prolong = prolong
        fish._graze_start_abs, fish._graze_end_abs = 3, 20
        fish._assist_track_external_id = 4
        with patch.object(fish, "_link_seed_observation", return_value=("linked", "")), \
                patch.object(fish, "_track_frames", return_value=list(frames)), \
                patch.object(fish, "_fish_track_extent",
                             return_value={"ann_id": "a", "frames": list(frames)}):
            linked, _why = fish._finish_track_follow("piste-db")
        self.assertTrue(linked)
        return fish.grazingWorkflowMessage

    def test_fin_du_suivi_dit_les_trous(self):
        holed = [f for f in range(3, 21) if f not in (8, 9, 15)]
        self.assertEqual(self._finish(holed),
                         "Trajectoire · images 3–20, avec des trous : 15 images suivies sur 18"
                         " · piste #4")
        self.assertEqual(self._finish(range(3, 21)), "Trajectoire · images 3–20 · piste #4")

    def test_suivi_prolonge_dit_les_trous(self):
        holed = [f for f in range(3, 31) if f not in (21, 22)]
        message = self._finish(holed, prolong={"ann_id": "a", "frames": holed[:18]})
        self.assertEqual(message, "Trajectoire · suivi prolongé, images 3–30, avec des trous : "
                                  "26 images suivies sur 28 · piste #4")


# Seuls les tests ci-dessus : ceux de la fixture tournent dans leur module.
for _name in [n for n in dir(alertes.ConfirmationEtTraceTest) if n.startswith("test_")]:
    setattr(EcartDeLaPriseRouverteTest, _name, None)


if __name__ == "__main__":
    unittest.main()
