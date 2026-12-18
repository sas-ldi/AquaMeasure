"""Lot X (17/12/2026 au soir) : cinq défauts de la page Mesure vus à l'essai.

1. Cadre de droite : le décalage se cherche sur toute la ligne (622 px sur
   1920 à l'essai, plus que les 30 % d'avant) ; un poisson mesuré prend
   l'écart de ses points A et B ; le cadre du poisson ouvert est reporté à
   droite avec la même étiquette.
3. Supprimer un suivi supprime son trajet (positions nées de lui, piste quand
   plus rien ne la porte) ; « Annuler » remet tout ; les pistes que rien ne
   porte sont retirées à l'ouverture d'une prise.
4. Le poisson n'est déclaré perdu qu'après un temps sans confirmation (une
   seconde, à la cadence de la vidéo), plus après trois contrôles manqués.
5. « Suivre » démarre partout : sans cadre du poisson, la durée s'écrit sans
   trajet ; plusieurs suivis sur le même poisson ; la même plage deux fois
   reste refusée.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from interface.test_lot_u_suivi import GRAZING, _Base  # noqa: E402
from interface.test_suivi_chaine_reelle import FISH_GONE_AFTER, START_ABS  # noqa: E402
from interface.test_suivi_rapide import fish_box, pixel_detector, render  # noqa: E402

import fish_track  # noqa: E402
from fish_track import FOLLOW_LOST, FOLLOW_SURE, SingleFishFollower  # noqa: E402
from src.annodb.connection import session_scope  # noqa: E402
from src.annodb.fish_events import STATE_BARE, STATE_NO_TRACK  # noqa: E402
from src.controllers import fish_controller as fc  # noqa: E402
from src.controllers.fish_controller import FishController, _strip_disparity  # noqa: E402

# Paire rectifiée de l'essai (image 4441, poisson 2), gardée hors du dépôt :
# dossier de `rect_l_4441.png` et `rect_r_4441.png`, donné par l'environnement.
REAL_PAIR = Path(os.environ.get("AQUAMEASURE_LOT_X_PAIR") or "absent")
REAL_BOX = {"x1": 633.0, "y1": 466.0, "x2": 753.0, "y2": 543.0}
REAL_SHIFT = 622.0


def _pair(width: int, shift: int):
    """Paire rectifiée de synthèse : la vue droite est la gauche décalée."""
    left = (np.random.default_rng(7).random((300, width, 3)) * 255).astype(np.uint8)
    return left, np.roll(left, -shift, axis=1)


class CadreDeDroiteTest(unittest.TestCase):
    """1. Le décalage se cherche sur toute la ligne."""

    def test_decalage_d_un_tiers_de_l_image_retrouve(self):
        """Casse volontaire : recherche bornée à 30 % de la largeur."""
        width, shift = 1200, 396           # 33 %
        left, right = _pair(width, shift)
        box = {"x1": 700.0, "y1": 100.0, "x2": 800.0, "y2": 170.0}
        self.assertAlmostEqual(_strip_disparity(left, right, box, to_right=True), shift, delta=1.0)
        twin = dict(box, x1=box["x1"] - shift, x2=box["x2"] - shift)
        self.assertAlmostEqual(_strip_disparity(right, left, twin, to_right=False), shift,
                               delta=1.0)

    @unittest.skipUnless((REAL_PAIR / "rect_l_4441.png").exists()
                         and (REAL_PAIR / "rect_r_4441.png").exists(),
                         "paire de l'essai absente de ce poste")
    def test_paire_de_l_essai(self):
        left = cv2.imread(str(REAL_PAIR / "rect_l_4441.png"))
        right = cv2.imread(str(REAL_PAIR / "rect_r_4441.png"))
        self.assertAlmostEqual(_strip_disparity(left, right, REAL_BOX, to_right=True),
                               REAL_SHIFT, delta=5.0)


class ReportDuPoissonOuvertTest(_Base):
    """1 et 2. Poisson mesuré : l'écart de ses points ; poisson ouvert : son
    cadre reporté à droite, la même étiquette."""

    SHIFT = 205.0

    def _measured(self, shift):
        return patch.object(FishController, "_measured_prise_shifts",
                            return_value={("mesure", self.ann_id, (1.0, 2.0, 3.0, 4.0)): shift})

    def test_poisson_mesure_prend_l_ecart_de_ses_points(self):
        """Casse volontaire : la ressemblance d'image seule (bruit : rien)."""
        noise = _pair(640, 0)[0]
        other = (np.random.default_rng(99).random(noise.shape) * 255).astype(np.uint8)
        box = {**fish_box(START_ABS), "savedAnnId": self.ann_id}
        stranger = {**fish_box(START_ABS + 40), "savedAnnId": ""}
        with self._measured(self.SHIFT), patch.object(
                self.fish, "_rectified_now", return_value=(noise, other, ("synth", 0, 1))):
            mine, theirs = self.fish._project_boxes_right([box, stranger])
        self.assertTrue(mine["stereoProjected"])
        self.assertAlmostEqual(mine["x1"], box["x1"] - self.SHIFT, delta=0.01)
        self.assertAlmostEqual(mine["x2"], box["x2"] - self.SHIFT, delta=0.01)
        self.assertFalse(theirs["stereoProjected"], "pas mesuré, pas retrouvé : pas inventé")

    def test_cadre_ouvert_reporte_a_droite_meme_etiquette(self):
        focus = self.fish.focusBox
        self.assertTrue(focus["valid"])
        with self._measured(self.SHIFT):
            right = self.fish.focusBoxRight
        self.assertTrue(right["valid"])
        self.assertEqual((right["annId"], right["label"]), (self.ann_id, focus["label"]))
        self.assertAlmostEqual(right["x1"], focus["x1"] - self.SHIFT, delta=0.01)
        self.assertAlmostEqual(right["x2"], focus["x2"] - self.SHIFT, delta=0.01)
        self.assertEqual((right["y1"], right["y2"]), (focus["y1"], focus["y2"]), "même ligne")

    def test_cadre_ouvert_retrouve_par_l_image_sinon_rien(self):
        width, shift = 640, 50
        left, right_img = _pair(width, shift)
        focus = self.fish.focusBox
        with patch.object(self.fish, "_rectified_now",
                          return_value=(left, right_img, ("synth", 0, 1))):
            right = self.fish.focusBoxRight
        self.assertTrue(right["valid"])
        self.assertAlmostEqual(right["x1"], focus["x1"] - shift, delta=1.0)
        # Sans calibration, ou hors de son image : rien à droite.
        self.assertFalse(self.fish.focusBoxRight["valid"])
        with self._measured(self.SHIFT):
            self.measure.frameIndex += 3
            self.assertFalse(self.fish.focusBoxRight["valid"])


class RetraitDuSuiviTest(_Base):
    """3. Un suivi retiré emporte son trajet ; « Annuler » remet tout."""

    def _tracks(self) -> list[str]:
        from src.annodb.models import Track

        with session_scope() as db:
            return sorted(t.id for t in db.query(Track))

    def _track_values(self) -> list:
        from sqlalchemy import inspect
        from src.annodb.models import Track

        with session_scope() as db:
            return sorted(repr([(a.key, getattr(t, a.key)) for a in inspect(t).mapper.column_attrs])
                          for t in db.query(Track))

    def _drawn(self) -> dict:
        """Ce que la lecture dessine : les positions de piste relues en base."""
        payload = self.fa.list_video_annotation_overlays(str(self.media))
        return payload.get("tracks") or payload.get("tracksByFrame") or {}

    def test_retrait_emporte_le_trajet_annuler_remet_tout(self):
        """Casse volontaire : `take_fish_event` ne retire que l'événement."""
        end = FISH_GONE_AFTER - 10
        self._follow(end)
        line = self._line(START_ABS)
        before = (self._dump(), self._rows(), self._track_values())
        self.assertEqual(len(self._tracks()), 1)
        self.assertTrue(self.fish._tracker.trails(end), "trajet à l'écran avant le retrait")

        self.assertTrue(self.data.removeFishEvent(line["eventId"], line["kind"]))
        self.assertEqual(self._durations(), [])
        self.assertEqual(self._tracks(), [], "la piste part avec le suivi")
        self.assertEqual(self._rows(), {}, "ses positions aussi")
        self.assertFalse(self._fish_track(), "le poisson ne porte plus de piste")
        self.assertEqual(self._lines(), [], "plus de ligne « Trajet » sur la fiche")
        # Rien dessiné : ni la mémoire d'affichage (pause), ni la base (lecture).
        self.assertEqual(self.fish._tracker.trails(end), [])
        self.assertTrue(self.fish.waitOverlayData(10))
        self.assertFalse(self._drawn())
        self.assertNotIn("détaché", self.data.statusText)

        self.assertTrue(self.data.canRestoreRemovedEvent)
        self.assertTrue(self.data.restoreLastRemovedEvent())
        self.assertEqual((self._dump(), self._rows(), self._track_values()), before)

    def test_second_suivi_du_meme_poisson_garde_ses_positions(self):
        first_end, second_start, second_end = START_ABS + 8, START_ABS + 12, START_ABS + 20
        self._follow(first_end)
        self._choose_box(second_start)
        self._follow(second_end)
        self.assertEqual(len(self._durations()), 2, "deux suivis sur le même poisson")
        track = self._fish_track()

        first = self._line(START_ABS)
        self.assertTrue(self.data.removeFishEvent(first["eventId"], first["kind"]))
        self.assertEqual(self._tracks(), [track], "le second suivi porte encore la piste")
        frames = sorted(self._rows()[track])
        self.assertTrue(set(range(second_start, second_end + 1)) <= set(frames))
        self.assertFalse(set(range(START_ABS, first_end + 1)) & set(frames),
                         "les positions du premier suivi sont parties")

    def test_croix_du_trajet_retire_la_piste(self):
        from src.annodb.models import TemporalEvent

        self._follow(FISH_GONE_AFTER - 10)
        with session_scope() as db:      # un trajet sans durée (base d'avant le lot X)
            for event in db.query(TemporalEvent):
                db.delete(event)
        bare = next(row for row in self._lines() if row["kind"] == STATE_BARE)
        before = (self._dump(), self._rows(), self._track_values())

        self.assertTrue(self.data.removeFishEvent(bare["eventId"], STATE_BARE))
        self.assertEqual((self._tracks(), self._rows()), ([], {}))
        self.assertNotIn("détaché de sa piste", self.data.statusText)
        self.assertEqual(self.data.statusText, self.data.TRAJECTORY_REMOVED_TEXT)
        self.assertTrue(self.data.restoreLastRemovedEvent())
        self.assertEqual((self._dump(), self._rows(), self._track_values()), before)

    def test_pistes_que_rien_ne_porte_retirees_a_l_ouverture(self):
        """Casse volontaire : pas de ménage à l'ouverture de la prise."""
        from src.annodb.models import SpatialAnnotation, TemporalEvent

        self._follow(FISH_GONE_AFTER - 10)
        path = str(self.media)
        # Piste portée par son poisson et son suivi : elle reste.
        self.assertEqual(FishController._purge_orphan_tracks(path), 0)
        self.assertEqual(len(self._tracks()), 1)
        with session_scope() as db:      # ce que laissait un suivi supprimé
            for event in db.query(TemporalEvent):
                db.delete(event)
            for ann in db.query(SpatialAnnotation):
                ann.track_id = None
        # Une relecture ordinaire (après une écriture, pendant un suivi) n'y
        # touche pas ; l'ouverture d'une prise, si.
        self.fish.invalidateGrazingCache()
        self.assertTrue(self.fish.waitOverlayData(10))
        self.assertEqual(len(self._tracks()), 1)
        self.fish._shutdown_tracker()
        self.measure.leftVideoChanged.emit()
        self.assertTrue(self.fish.waitOverlayData(10))
        self.assertEqual((self._tracks(), self._rows()), ([], {}))


class PerteEnTempsTest(unittest.TestCase):
    """4. Perdu après un temps sans confirmation, pas après trois contrôles."""

    FPS = 60.0

    def _run(self, blind, *, frames: int = 150, fish_until=None, fps: float | None = None):
        """Suit le poisson ; le détecteur ne voit rien aux images `blind`."""
        now = [0]

        def detect(roi):
            return [] if now[0] in blind else pixel_detector(roi)

        follower = SingleFishFollower(detect, fps=fps or self.FPS)
        follower.start(render(0), fish_box(0))
        steps = []
        for frame in range(1, frames + 1):
            now[0] = frame
            step = follower.step(render(frame, fish_until=fish_until),
                                 force_check=frame == frames)
            steps.append((frame, step))
            if step.state == FOLLOW_LOST:
                break
        return steps

    def test_une_demi_seconde_sans_confirmation_ne_perd_pas_le_poisson(self):
        """Casse volontaire : perte au troisième contrôle manqué (0,2 s)."""
        blind = set(range(40, 70))          # 0,5 s à 60 images par seconde
        steps = self._run(blind)
        states = {frame: step.state for frame, step in steps}
        self.assertNotIn(FOLLOW_LOST, states.values())
        missed = [frame for frame, step in steps if step.missed]
        self.assertGreaterEqual(len(missed), fish_track.FOLLOW_MAX_MISSES + 1)
        self.assertTrue([f for f, s in states.items() if f >= 70 and s == FOLLOW_SURE],
                        "le suivi reprend dès que le détecteur revoit le poisson")
        # Une image que le détecteur n'a pas vue n'est jamais déclarée sûre.
        self.assertFalse([f for f in blind if states[f] == FOLLOW_SURE])

    def test_la_tolerance_est_un_temps_pas_un_nombre_d_images(self):
        for fps in (30.0, 60.0):
            follower = SingleFishFollower(pixel_detector, fps=fps)
            self.assertEqual(follower._lost_after, int(fps * fish_track.FOLLOW_LOST_AFTER_S), fps)
        # Cadence inconnue : celle par défaut, jamais zéro image de tolérance.
        self.assertEqual(SingleFishFollower(pixel_detector, fps=0)._lost_after,
                         int(fish_track.FOLLOW_DEFAULT_FPS * fish_track.FOLLOW_LOST_AFTER_S))

    def test_detecteur_aveugle_poisson_visible_attente_prolongee_puis_bornee(self):
        """Le poisson est là (motif et couleur nets) mais le détecteur ne le
        voit plus : l'attente dépasse la seconde, jamais FOLLOW_HOLD_MAX_S.
        Casse volontaire : attente sans borne tant que l'image ressemble."""
        fps = 20.0
        steps = self._run(set(range(40, 1000)), frames=150, fps=fps)
        last_frame, last = steps[-1]
        self.assertEqual(last.state, FOLLOW_LOST)
        sure = max(frame for frame, step in steps if step.state == FOLLOW_SURE)
        self.assertLess(sure, 40)
        self.assertGreater(last_frame - sure, int(fps * fish_track.FOLLOW_LOST_AFTER_S))
        self.assertLessEqual(last_frame - sure,
                             int(fps * fish_track.FOLLOW_HOLD_MAX_S) + fish_track.FOLLOW_CHECK_EVERY)
        self.assertLess(last_frame, 150, "perdu avant la fin de la plage")

    def test_poisson_parti_perdu_dans_le_temps_borne(self):
        steps = self._run(set(), fish_until=30, frames=400)
        last_frame, last = steps[-1]
        self.assertEqual(last.state, FOLLOW_LOST)
        limit = int(self.FPS * fish_track.FOLLOW_HOLD_MAX_S) + fish_track.FOLLOW_CHECK_EVERY
        self.assertLessEqual(last_frame, 30 + limit, "jamais d'attente sans fin")
        self.assertFalse([f for f, s in steps if f > 30 and s.state == FOLLOW_SURE])


class SuivrePartoutTest(_Base):
    """5. B démarre partout ; plusieurs suivis sur le même poisson."""

    def test_b_sans_cadre_ouvre_puis_ecrit_la_duree_sans_trajet(self):
        """Casse volontaire : départ refusé sans cadre du poisson."""
        start, end = START_ABS + 9, START_ABS + 15
        self._go(start)                    # ailleurs que sur son image, aucun cadre
        self.assertIsNone(self.fish._follow_seed(self.ann_id, None))
        self.assertTrue(self._b(), self.fish.grazingWorkflowMessage)
        self.assertEqual(self.fish.followState, fc.FOLLOW_OPEN)
        self.assertEqual(self._durations(), [])
        self._go(end)
        self.assertTrue(self._b(), self.fish.statusText)
        self.assertEqual(self.fish.followState, "")
        self.assertEqual(self._durations(), [("poisson", GRAZING, start, end)])
        self.assertEqual(self._line(start)["state"], STATE_NO_TRACK)
        self.assertNotEqual(self.fish.grazingWorkflowState, "error")

    def test_plusieurs_suivis_sur_le_meme_poisson(self):
        spans = [(START_ABS + 9, START_ABS + 12), (START_ABS + 14, START_ABS + 20)]
        for start, end in spans:
            self._go(start)
            self.assertTrue(self._b(), self.fish.grazingWorkflowMessage)
            self._go(end)
            self.assertTrue(self._b(), self.fish.statusText)
        self.assertEqual(self._durations(), [("poisson", GRAZING, *span) for span in spans])
        # La même plage deux fois reste refusée.
        start, end = spans[0]
        self._go(start)
        self.assertTrue(self._b())
        self._go(end)
        self.assertFalse(self._b())
        self.assertIn("déjà marqué", self.fish.statusText)
        self.fish.cancelGrazingAnalysis()
        self.assertEqual(len(self._durations()), 2)

    def test_la_bulle_du_plus_dit_nouveau_type_d_evenement(self):
        panel = (Path(__file__).resolve().parents[2] / "src" / "interface" / "qml" / "components"
                 / "FishEventsPanel.qml").read_text(encoding="utf-8")
        self.assertEqual(panel.count('tip: qsTr("Nouveau type d\'événement")'), 2)
        self.assertNotIn('qsTr("Nouveau type")', panel)


if __name__ == "__main__":
    unittest.main()
