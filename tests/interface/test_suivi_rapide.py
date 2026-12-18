"""Suivi d'un poisson rapide et fiable sur processeur (décembre 2026).

Trois garanties, jouées sur une petite vidéo de synthèse (un poisson jaune sur
un fond bleu bruité, un voisin gris) et un détecteur qui voit vraiment les
pixels de la fenêtre qu'on lui donne :

- décrochage : quand le poisson disparaît ou qu'un voisin d'une autre couleur
  prend sa place, le suivi s'arrête net, ne garde que les images confirmées
  et le dit (« Poisson perdu à … : replacez le cadre pour continuer. ») ;
- changement de poisson : une couleur qui dérive lentement, un saut vers un
  jumeau, deux poissons semblables côte à côte ne donnent jamais une image
  sûre sur l'autre poisson (le dernier cas arrête le suivi et le dit) ; une
  image où le détecteur ne voit pas de poisson n'est jamais gardée ;
- reprise par image clé : replacer le cadre sur une image remplace la piste
  à partir de là, jusqu'à l'image clé suivante, jamais avant ni après : le
  passage s'y raccorde et le dit ; en base aussi ;
- annulation : le suivi s'arrête à l'image près, sans rien écrire d'incertain,
  et la demande ne bloque jamais le fil de l'interface.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
FV_ROOT = REPO_ROOT / "annotations"
for candidate in (APP_ROOT, REPO_ROOT, FV_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import src  # noqa: E402

for namespace_part in (APP_ROOT / "src", FV_ROOT / "src"):
    if str(namespace_part) not in src.__path__:
        src.__path__.append(str(namespace_part))

import fish_track  # noqa: E402
from fish_track import (  # noqa: E402
    FOLLOW_AMBIGUOUS,
    FOLLOW_LOST,
    FOLLOW_PENDING,
    FOLLOW_SURE,
    SingleFishFollower,
)
from src.backend import tracking_worker as tw  # noqa: E402
from src.backend.tracking_worker import TrackingWorker  # noqa: E402
try:  # lancé par unittest depuis interface, ou importé depuis tests/
    from interface.test_detecteurs_sans_carte_graphique import _IsolatedRegistry  # noqa: E402
except ImportError:  # `tests` de annotations passé devant
    from test_detecteurs_sans_carte_graphique import _IsolatedRegistry  # noqa: E402

WIDTH, HEIGHT = 640, 480
BACKGROUND = (110, 60, 20)      # bleu sombre (BGR)
YELLOW = (40, 220, 235)
GREY = (170, 170, 170)
FISH_W, FISH_H = 60, 30
SPEED = 3                       # pixels par image


def fish_box(frame: int) -> dict:
    x1 = 80 + SPEED * frame
    return {"x1": float(x1), "y1": 200.0, "x2": float(x1 + FISH_W), "y2": 230.0}


def render(frame: int, *, fish_until: int | None = None,
           neighbour: tuple[int, dict] | None = None,
           neighbour_color: tuple[int, int, int] = GREY) -> np.ndarray:
    """Image `frame` : fond bruité, poisson jaune (jusqu'à `fish_until`),
    voisin gris posé par-dessus à partir de `neighbour[0]`."""
    rng = np.random.default_rng(1000 + frame)
    img = np.empty((HEIGHT, WIDTH, 3), np.uint8)
    img[:] = BACKGROUND
    noise = rng.integers(-12, 12, size=img.shape, dtype=np.int16)
    img = np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    if fish_until is None or frame <= fish_until:
        b = fish_box(frame)
        center = (int((b["x1"] + b["x2"]) / 2), int((b["y1"] + b["y2"]) / 2))
        cv2.ellipse(img, center, (FISH_W // 2, FISH_H // 2), 0, 0, 360, YELLOW, -1)
        cv2.circle(img, (int(b["x2"]) - 10, center[1] - 4), 3, (0, 0, 0), -1)
    if neighbour is not None and frame >= neighbour[0]:
        b = neighbour[1]
        center = (int((b["x1"] + b["x2"]) / 2), int((b["y1"] + b["y2"]) / 2))
        cv2.ellipse(img, center, (int(b["x2"] - b["x1"]) // 2, int(b["y2"] - b["y1"]) // 2),
                    0, 0, 360, neighbour_color, -1)
    return img


def pixel_detector(roi: np.ndarray) -> list[dict]:
    """Détecteur de test : tout ce qui tranche sur le fond est un poisson."""
    diff = np.abs(roi.astype(np.int16) - np.array(BACKGROUND, np.int16)).max(axis=2)
    mask = (diff > 60).astype(np.uint8)
    count, _labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    out = []
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        if area < 50:
            continue
        out.append({"x1": float(x), "y1": float(y), "x2": float(x + w),
                    "y2": float(y + h), "conf": 0.9})
    return out


MAGENTA = (200, 40, 220)


def shifted(box: dict, dy: float) -> dict:
    return {**box, "y1": box["y1"] + dy, "y2": box["y2"] + dy}


def render_hidden(frame: int, hidden) -> np.ndarray:
    """Le poisson jaune, absent des images `hidden` (masqué, hors champ)."""
    return render(frame, fish_until=-1 if frame in hidden else None)


def render_drift(frame: int, frames: int) -> np.ndarray:
    """Le poisson jaune devient magenta par l'arrière, un peu à chaque image,
    jusqu'à l'être entièrement à l'image `frames` : entre deux contrôles, la
    couleur ne change presque pas."""
    img = render(frame)
    b = fish_box(frame)
    mask = np.zeros(img.shape[:2], np.uint8)
    center = (int((b["x1"] + b["x2"]) / 2), int((b["y1"] + b["y2"]) / 2))
    cv2.ellipse(mask, center, (FISH_W // 2, FISH_H // 2), 0, 0, 360, 255, -1)
    mask[:, int(b["x1"] + min(1.0, frame / frames) * FISH_W):] = 0
    img[mask > 0] = MAGENTA
    return img


def run_follower(frames: int, **scene) -> list:
    follower = SingleFishFollower(pixel_detector)
    follower.start(render(0, **scene), fish_box(0))
    steps = []
    for frame in range(1, frames + 1):
        step = follower.step(render(frame, **scene), force_check=frame == frames)
        steps.append((frame, step))
        if step.state == FOLLOW_LOST:
            break
    return steps


class FollowerTest(unittest.TestCase):
    """Le moteur seul : suit, confirme, et décroche sans jamais mentir."""

    def test_suit_le_poisson_et_confirme_regulierement(self):
        steps = run_follower(60)
        states = [s.state for _f, s in steps]
        self.assertNotIn(FOLLOW_LOST, states)
        self.assertGreaterEqual(states.count(FOLLOW_SURE), 60 // fish_track.FOLLOW_CHECK_EVERY)
        for frame, step in steps:
            self.assertGreater(fish_track.box_iou(step.box, fish_box(frame)), 0.6, frame)

    def test_poisson_disparu_suivi_arrete_net(self):
        steps = run_follower(80, fish_until=30)
        last_frame, last = steps[-1]
        self.assertEqual(last.state, FOLLOW_LOST)
        # Arrêt borné en temps (lot X, 17/12/2026) : FOLLOW_LOST_AFTER_S sans
        # confirmation à la cadence de la vidéo, et jamais moins que
        # FOLLOW_MAX_MISSES contrôles manqués ; le fond n'a rien du poisson,
        # l'attente ne se prolonge pas.
        budget = max(fish_track.FOLLOW_MAX_MISSES * fish_track.FOLLOW_CHECK_EVERY,
                     int(fish_track.FOLLOW_DEFAULT_FPS * fish_track.FOLLOW_LOST_AFTER_S))
        self.assertLessEqual(last_frame, 31 + budget)
        # Aucune image après la disparition n'est jamais déclarée sûre.
        self.assertFalse([f for f, s in steps if f > 30 and s.state == FOLLOW_SURE])

    def _swap(self, color, scale):
        """Le jaune disparaît à l'image 30 ; un autre poisson (couleur, taille
        × `scale`) apparaît centré exactement à sa place. Rend les images
        déclarées sûres après 30, et l'image de perte."""
        def other(frame):
            b = fish_box(frame)
            cx, cy = (b["x1"] + b["x2"]) / 2, (b["y1"] + b["y2"]) / 2
            hw, hh = FISH_W * scale / 2, FISH_H * scale / 2
            return {"x1": cx - hw, "y1": cy - hh, "x2": cx + hw, "y2": cy + hh}

        follower = SingleFishFollower(pixel_detector)
        follower.start(render(0), fish_box(0))
        sure_after, lost_at = [], None
        for frame in range(1, 80):
            img = render(frame, fish_until=30, neighbour=(31, other(frame)),
                         neighbour_color=color)
            step = follower.step(img)
            if frame > 30 and step.state == FOLLOW_SURE:
                sure_after.append(frame)
            if step.state == FOLLOW_LOST:
                lost_at = frame
                break
        return sure_after, lost_at

    def test_voisin_gris_ne_prend_jamais_la_place_du_poisson_jaune(self):
        sure_after, lost_at = self._swap(GREY, 1.0)
        self.assertEqual(sure_after, [], "le voisin gris a été confirmé à la place du poisson")
        self.assertIsNotNone(lost_at)

    def test_voisin_bien_plus_gros_ne_prend_jamais_sa_place(self):
        # Même couleur, 1,6 fois plus grand : il recouvre le cadre (IoU 0,39)
        # mais ce n'est pas le même poisson.
        sure_after, lost_at = self._swap(YELLOW, 1.6)
        self.assertEqual(sure_after, [], "un poisson deux fois plus gros a pris sa place")
        self.assertIsNotNone(lost_at)

    def test_couleur_qui_derive_lentement_jamais_suivie_jusqu_au_bout(self):
        # Relecture du 07/12 (a) : comparer à la seule dernière confirmation
        # suivait la dérive jusqu'à un poisson magenta. Le cadre posé reste la
        # référence : le suivi s'arrête avant que les quatre cinquièmes du
        # poisson aient changé (un vrai poisson qui tourne s'écarte déjà
        # beaucoup de son image clé, voir FOLLOW_REFERENCE_MIN).
        frames = 120
        follower = SingleFishFollower(pixel_detector)
        follower.start(render_drift(0, frames), fish_box(0))
        last_sure, state = 0, None
        for frame in range(1, frames + 1):
            step = follower.step(render_drift(frame, frames))
            state = step.state
            if state == FOLLOW_SURE:
                last_sure = frame
            if state == FOLLOW_LOST:
                break
        self.assertEqual(state, FOLLOW_LOST, "suivi jusqu'à un poisson devenu magenta")
        self.assertLess(last_sure, frames * 4 // 5)

    def test_taille_qui_derive_lentement_reste_bornee_par_le_cadre_pose(self):
        # Relecture (a), la taille : le poisson grossit un peu à chaque image
        # (2,2 fois plus long au bout). Chaque contrôle ressemble au précédent ;
        # le cadre posé, lui, borne la taille d'un cadre confirmé à
        # FOLLOW_REFERENCE_SIZE_RATIO.
        frames = 120

        def grown(frame):
            scale = 1.0 + 1.2 * frame / frames
            b = fish_box(frame)
            cx, cy = (b["x1"] + b["x2"]) / 2, (b["y1"] + b["y2"]) / 2
            hw, hh = FISH_W * scale / 2, FISH_H * scale / 2
            return {"x1": cx - hw, "y1": cy - hh, "x2": cx + hw, "y2": cy + hh}

        def scene(frame):
            img = render(frame, fish_until=-1)
            b = grown(frame)
            center = (int((b["x1"] + b["x2"]) / 2), int((b["y1"] + b["y2"]) / 2))
            axes = (int((b["x2"] - b["x1"]) / 2), int((b["y2"] - b["y1"]) / 2))
            cv2.ellipse(img, center, axes, 0, 0, 360, YELLOW, -1)
            return img

        follower = SingleFishFollower(pixel_detector)
        follower.start(scene(0), grown(0))
        posed = fish_track._area(grown(0))
        limit = 1.0 / fish_track.FOLLOW_REFERENCE_SIZE_RATIO
        sizes = []
        for frame in range(1, frames + 1):
            step = follower.step(scene(frame))
            if step.state == FOLLOW_SURE:
                sizes.append(fish_track._area(step.box) / posed)
            if step.state == FOLLOW_LOST:
                break
        self.assertTrue(sizes, "le poisson n'a jamais été suivi")
        # Un cadre confirmé ne prend jamais une taille hors de la borne du
        # cadre posé (sans elle : 4,8 fois le cadre posé au bout).
        self.assertLessEqual(max(sizes), limit + 1e-6)

    def test_saut_vers_un_jumeau_compte_comme_controle_manque(self):
        # Relecture (b) : le jaune s'efface à 30, un jumeau identique apparaît
        # 40 px plus bas. Le motif y saute ; le mouvement récent (3 px par
        # image) ne le permet pas : contrôle manqué, jamais sûr sur le jumeau.
        follower = SingleFishFollower(pixel_detector)
        follower.start(render(0), fish_box(0))
        sure_after, state = [], None
        for frame in range(1, 80):
            img = render(frame, fish_until=30, neighbour=(31, shifted(fish_box(frame), 40)),
                         neighbour_color=YELLOW)
            step = follower.step(img)
            state = step.state
            if frame > 30 and state == FOLLOW_SURE:
                sure_after.append(frame)
            if state == FOLLOW_LOST:
                break
        self.assertEqual(sure_after, [], "le suivi a sauté sur le jumeau")
        self.assertEqual(state, FOLLOW_LOST)

    def test_deux_poissons_semblables_proches_le_suivi_ne_choisit_pas(self):
        # Relecture (c) : un jumeau nage à 60 px du poisson suivi. Le premier
        # contrôle s'arrête sur « ambigu », sans position.
        def scene(frame):
            return render(frame, neighbour=(0, shifted(fish_box(frame), 60)),
                          neighbour_color=YELLOW)

        follower = SingleFishFollower(pixel_detector)
        follower.start(scene(0), fish_box(0))
        steps = []
        for frame in range(1, 40):
            step = follower.step(scene(frame))
            steps.append(step)
            if step.state != FOLLOW_PENDING:
                break
        self.assertEqual(steps[-1].state, FOLLOW_AMBIGUOUS)
        self.assertIsNone(steps[-1].box)
        self.assertNotIn(FOLLOW_SURE, [s.state for s in steps])

    def test_deux_jaunes_qui_se_croisent_jamais_sur_l_autre(self):
        # Relecture, cas C : un jaune vient en sens inverse, 5 px plus bas.
        def other(frame):
            x1 = 80 + 3 * 80 - 3 * frame + 60
            return {"x1": float(x1), "y1": 205.0, "x2": float(x1 + 60), "y2": 235.0}

        def scene(frame):
            return render(frame, neighbour=(0, other(frame)), neighbour_color=YELLOW)

        follower = SingleFishFollower(pixel_detector)
        follower.start(scene(0), fish_box(0))
        on_other = []
        for frame in range(1, 90):
            step = follower.step(scene(frame))
            if step.state == FOLLOW_SURE and (fish_track.box_iou(step.box, other(frame))
                                              > fish_track.box_iou(step.box, fish_box(frame))):
                on_other.append(frame)
            if step.state in (FOLLOW_LOST, FOLLOW_AMBIGUOUS):
                break
        self.assertEqual(on_other, [])

    def test_image_sans_poisson_controlee_et_manquee(self):
        # Relecture (exp6) : le poisson manque une ou deux images entre deux
        # contrôles. Ces images sont contrôlées et marquées manquées : rien ne
        # pourra les rendre sûres, même si le poisson revient ensuite.
        for hidden in (range(31, 32), range(31, 33)):
            follower = SingleFishFollower(pixel_detector)
            follower.start(render_hidden(0, hidden), fish_box(0))
            for frame in range(1, 40):
                step = follower.step(render_hidden(frame, hidden))
                if frame in hidden:
                    self.assertTrue(step.checked and step.missed, (hidden, frame))
                    self.assertNotEqual(step.state, FOLLOW_SURE)

    def test_position_non_confirmee_reste_en_attente(self):
        follower = SingleFishFollower(pixel_detector, check_every=5)
        follower.start(render(0), fish_box(0))
        self.assertEqual(follower.step(render(1)).state, FOLLOW_PENDING)


class _WorkerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_worker(self, **scene) -> TrackingWorker:
        worker = TrackingWorker()
        self.scene = dict(scene)
        worker._read_frame = lambda frame, generation=0: render(int(frame), **self.scene)
        worker._follow_detect = pixel_detector
        self.progress, self.lost, self.finished, self.joined = [], [], [], []
        worker.followProgress.connect(lambda g, f, b: self.progress.append((g, f, b)))
        worker.followLost.connect(lambda g, f, m: self.lost.append((g, f, m)))
        worker.followFinished.connect(lambda g, n, last: self.finished.append((g, n, last)))
        worker.followJoined.connect(lambda g, f, m: self.joined.append((g, f, m)))
        return worker

    def follow(self, worker, box, start, end, track_id=None, generation=1):
        worker._follow_track(box, start, end, track_id, generation, threading.Event())


class WorkerLossTest(_WorkerCase):
    def test_decrochage_dit_ou_et_ne_garde_que_le_sur(self):
        worker = self.make_worker(fish_until=40)
        self.follow(worker, fish_box(0), 0, 200)

        self.assertEqual(self.finished, [])
        self.assertEqual(len(self.lost), 1)
        _g, lost_frame, message = self.lost[0]
        self.assertTrue(message.startswith("Poisson perdu à "), message)
        # Lot U : plus aucun cadre ne relance le trajet, la phrase ne le promet plus.
        self.assertTrue(message.endswith(": le trajet s'arrête là."), message)
        self.assertNotIn("replacez", message)
        self.assertNotIn("—", message)
        kept = sorted(worker._frame_tracks)
        # Tout ce qui est gardé est contigu, finit juste avant l'image signalée,
        # et ne dépasse pas la disparition du poisson.
        self.assertEqual(kept, list(range(0, lost_frame)))
        self.assertLessEqual(max(kept), 40)
        self.assertGreater(len(kept), 30)
        for frame in kept:
            box = worker._frame_tracks[frame][0]
            self.assertGreater(fish_track.box_iou(box, fish_box(frame)), 0.6, frame)
        # Le dernier déplacement montré à l'interface est une image sûre.
        self.assertEqual(self.progress[-1][1], max(kept))

    def test_heure_du_message_vient_de_format_clock(self):
        from src.annodb.fish_events import format_clock

        worker = self.make_worker()

        class _Reader:
            fps = 60.0
            width = WIDTH
            height = HEIGHT

        worker._reader = _Reader()
        self.assertEqual(
            worker._follow_message(tw.FOLLOW_LOST_MESSAGE, 744),
            f"Poisson perdu à {format_clock(744, 60.0)} : le trajet s'arrête là.",
        )

    def test_images_sans_poisson_jamais_gardees(self):
        # Relecture (exp6) : les images où le poisson manque, entre deux
        # contrôles, ne sont ni affichées ni écrites, même retrouvé ensuite.
        for hidden in (range(31, 32), range(31, 33)):
            worker = self.make_worker()
            worker._read_frame = (
                lambda frame, generation=0, hidden=hidden: render_hidden(int(frame), hidden))
            self.follow(worker, fish_box(0), 0, 60)
            kept = set(worker._frame_tracks)
            self.assertFalse(kept & set(hidden), (hidden, sorted(kept)))
            # Le poisson revenu est retrouvé : le suivi va au bout.
            self.assertIn(60, kept)

    def test_deux_poissons_semblables_le_dit_et_attend(self):
        worker = self.make_worker(neighbour=(0, shifted(fish_box(0), 60)),
                                  neighbour_color=YELLOW)
        worker._read_frame = lambda frame, generation=0: render(
            int(frame), neighbour=(0, shifted(fish_box(int(frame)), 60)),
            neighbour_color=YELLOW)
        self.follow(worker, fish_box(0), 0, 60)
        self.assertEqual(self.finished, [])
        self.assertEqual(len(self.lost), 1)
        self.assertEqual(self.lost[0][2], worker._follow_message(tw.FOLLOW_TWINS_MESSAGE, 1))
        self.assertNotIn("confirmez", self.lost[0][2])
        self.assertEqual(sorted(worker._frame_tracks), [0])

    def test_image_de_depart_illisible_le_dit(self):
        worker = self.make_worker()
        worker._read_frame = lambda frame, generation=0: None
        self.follow(worker, fish_box(0), 5, 50)
        self.assertEqual(self.lost[0][1], 5)
        self.assertTrue(self.lost[0][2].startswith("Image illisible à "))
        self.assertEqual(worker._frame_tracks, {})


class WorkerKeyframeTest(_WorkerCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="am_suivi_", ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)

    def test_reprise_remplace_a_partir_de_l_image_cle_seulement(self):
        worker = self.make_worker()
        self.follow(worker, fish_box(0), 0, 60)
        track = self.progress[-1][2]["track_id"]
        before = {f: dict(worker._frame_tracks[f][0]) for f in range(0, 20)}
        self.assertEqual(before[0]["origin"], tw.ORIGIN_KEYFRAME)

        # La personne replace le cadre à l'image 20, décalé de 4 px : la
        # piste repart de là.
        replaced = dict(fish_box(20))
        replaced["x1"] += 4
        replaced["x2"] += 4
        self.follow(worker, replaced, 20, 40, track_id=track, generation=2)

        for frame in range(0, 20):
            self.assertEqual(worker._frame_tracks[frame][0], before[frame], frame)
        self.assertEqual(worker._frame_tracks[20][0]["x1"], replaced["x1"])
        self.assertEqual(worker._frame_tracks[20][0]["origin"], tw.ORIGIN_KEYFRAME)
        # Les images 41..60 de l'ancien calcul suivaient l'image fausse : parties.
        self.assertFalse([f for f in worker._frame_tracks if f > 40])

    def test_reprise_s_arrete_a_l_image_cle_suivante(self):
        worker = self.make_worker()
        self.follow(worker, fish_box(0), 0, 30)
        track = self.progress[-1][2]["track_id"]
        self.follow(worker, fish_box(30), 30, 60, track_id=track, generation=2)
        after_30 = {f: dict(worker._frame_tracks[f][0]) for f in range(30, 61)}

        # Correction plus tôt, à l'image 10, avec la fin du suivi (60) comme
        # le contrôleur la donne : seules 10..29 sont recalculées, le passage
        # s'arrête sur l'image clé 30 et le dit ; 30 et ce qui la suit restent.
        self.follow(worker, fish_box(10), 10, 60, track_id=track, generation=3)
        for frame in range(30, 61):
            self.assertEqual(worker._frame_tracks[frame][0], after_30[frame], frame)
        self.assertEqual(sorted(worker._keyframes[track]), [0, 10, 30])
        self.assertEqual([f for g, f, _b in self.progress if g == 3 and f >= 30], [])
        self.assertEqual([g for g, *_ in self.finished], [1, 2])
        self.assertEqual(len(self.joined), 1)
        generation, key_frame, message = self.joined[0]
        self.assertEqual((generation, key_frame), (3, 30))
        self.assertTrue(message.startswith("Raccordé à votre cadre de "), message)
        self.assertNotIn("—", message)
        # « Arrêter » ensuite garde la piste jusqu'au bout de ce qui suit.
        self.assertEqual(worker.follow_track(3), (track, 60))

    def test_raccord_sur_une_suite_trouee_annonce_la_vraie_derniere_image(self):
        # Relecture du 07/12 : la suite de l'image clé avait un trou (poisson
        # caché 45..46) ; « Arrêter » coupait la fin gardée au trou et
        # annonçait une dernière image trop tôt.
        worker = self.make_worker()
        worker._read_frame = (
            lambda frame, generation=0: render_hidden(int(frame), range(45, 47)))
        self.follow(worker, fish_box(0), 0, 30)
        track = self.progress[-1][2]["track_id"]
        self.follow(worker, fish_box(30), 30, 60, track_id=track, generation=2)
        kept = sorted(f for f in worker._frame_tracks if f >= 30)
        self.assertNotIn(45, kept)
        self.assertEqual(kept[-1], 60)

        self.follow(worker, fish_box(10), 10, 60, track_id=track, generation=3)
        self.assertEqual([(g, f) for g, f, _m in self.joined], [(3, 30)])
        self.assertEqual(worker.follow_track(3), (track, 60))
        self.assertEqual(worker._follow_tracks[3], (track, 60))

    def test_retour_avant_une_image_cle_ne_reecrit_rien_apres_elle_en_base(self):
        # Relecture du 07/12 (exp1-A, exp5) : image clé posée à 30, décalée de
        # 6 px ; retour à 10 avec la fin à 60, et cette fois un jumeau prend
        # la place du poisson à 31 et descend. Avant : 31..60 réécrites sur le
        # jumeau et l'image 30 redevenue « auto ».
        from sqlalchemy import select

        from src.annodb.connection import ensure_schema, session_scope
        from src.annodb.models import Track, TrackSample

        db = Path(self.tmp.name) / "annotations.db"
        video = Path(self.tmp.name) / "prise.mp4"
        video.write_bytes(b"\0" * 64)
        ensure_schema(db)
        worker = self.make_worker()
        worker._db_path, worker._persist_db, worker._video_path = db, True, str(video)

        def samples(track):
            with session_scope(db) as session:
                tid = session.scalar(select(Track.id).where(Track.external_track_id == track))
                return {s.frame_index: (s.origin, s.bbox_json) for s in session.scalars(
                    select(TrackSample).where(TrackSample.track_id == tid))}

        self.follow(worker, fish_box(0), 0, 60)
        track = self.progress[-1][2]["track_id"]
        self.follow(worker, shifted(fish_box(30), 6), 30, 60, track_id=track, generation=2)
        shown = {f: dict(worker._frame_tracks[f][0]) for f in range(30, 61)}
        stored = samples(track)
        self.assertEqual(shown[30]["origin"], tw.ORIGIN_KEYFRAME)

        def twin(frame):
            return shifted(fish_box(frame), 2 * (frame - 31))

        worker._read_frame = lambda frame, generation=0: render(
            int(frame), fish_until=30, neighbour=(31, twin(int(frame))), neighbour_color=YELLOW)
        self.follow(worker, fish_box(10), 10, 60, track_id=track, generation=3)

        after = samples(track)
        for frame in range(30, 61):
            self.assertEqual(worker._frame_tracks[frame][0], shown[frame], frame)
            self.assertEqual(after[frame], stored[frame], frame)
        self.assertEqual(after[30][0], tw.ORIGIN_KEYFRAME)
        self.assertEqual(after[10][0], tw.ORIGIN_KEYFRAME)
        self.assertEqual([j[:2] for j in self.joined], [(3, 30)])
        self.assertNotIn(3, [g for g, *_ in self.finished])

    def test_reprise_en_base_garde_avant_et_images_cles(self):
        from sqlalchemy import select

        from src.annodb.connection import ensure_schema, session_scope
        from src.annodb.models import Track, TrackSample

        db = Path(self.tmp.name) / "annotations.db"
        video = Path(self.tmp.name) / "prise.mp4"
        video.write_bytes(b"\0" * 64)
        ensure_schema(db)
        worker = self.make_worker()
        worker._db_path = db
        worker._persist_db = True
        worker._video_path = str(video)

        self.follow(worker, fish_box(0), 0, 60)
        track = self.progress[-1][2]["track_id"]

        def samples():
            with session_scope(db) as session:
                tid = session.scalar(select(Track.id).where(Track.external_track_id == track))
                return {s.frame_index: (s.origin, s.bbox_json) for s in session.scalars(
                    select(TrackSample).where(TrackSample.track_id == tid))}

        first = samples()
        self.assertEqual(sorted(first), list(range(0, 61)))
        self.assertEqual(first[0][0], tw.ORIGIN_KEYFRAME)

        # Reprise à 20, et cette fois le poisson disparaît à 35 : en base, les
        # positions 36..60 de l'ancien calcul ne doivent pas survivre.
        self.scene = {"fish_until": 35}
        self.follow(worker, fish_box(20), 20, 60, track_id=track, generation=2)
        second = samples()
        for frame in range(0, 20):
            self.assertEqual(second[frame], first[frame], frame)
        self.assertEqual(second[20][0], tw.ORIGIN_KEYFRAME)
        self.assertFalse([f for f in second if f > 36], sorted(second))
        with session_scope(db) as session:
            row = session.scalar(select(Track).where(Track.external_track_id == track))
            self.assertEqual(row.last_frame, max(second))

    def test_nouveau_poisson_ne_reprend_jamais_un_numero_en_base(self):
        from src.annodb.connection import ensure_schema

        db = Path(self.tmp.name) / "annotations.db"
        video = Path(self.tmp.name) / "prise.mp4"
        video.write_bytes(b"\0" * 64)
        ensure_schema(db)
        first = self.make_worker()
        first._db_path, first._persist_db, first._video_path = db, True, str(video)
        self.follow(first, fish_box(0), 0, 10)
        used = self.progress[-1][2]["track_id"]

        # Nouvelle instance (redémarrage) : le compteur repart de zéro.
        again = self.make_worker()
        again._db_path, again._persist_db, again._video_path = db, True, str(video)
        self.follow(again, fish_box(0), 0, 10)
        self.assertGreater(self.progress[-1][2]["track_id"], used)


class WorkerAnnulerTest(_WorkerCase):
    """« Annuler » ne garde rien du passage, en base comme à l'écran ; un
    autre poisson suivi avant reste intact."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="am_annuler_", ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)

    def test_annuler_retire_le_passage_entier_images_cles_comprises(self):
        from sqlalchemy import select

        from src.annodb.connection import ensure_schema, session_scope
        from src.annodb.models import Track, TrackSample

        db = Path(self.tmp.name) / "annotations.db"
        video = Path(self.tmp.name) / "prise.mp4"
        video.write_bytes(b"\0" * 64)
        ensure_schema(db)
        worker = self.make_worker()
        worker._db_path, worker._persist_db, worker._video_path = db, True, str(video)

        self.follow(worker, fish_box(0), 0, 20, generation=1)
        other = self.progress[-1][2]["track_id"]
        # Le passage annulé : un suivi, puis une reprise par image clé.
        self.follow(worker, fish_box(30), 30, 60, generation=2)
        track = self.progress[-1][2]["track_id"]
        self.follow(worker, fish_box(40), 40, 60, track_id=track, generation=3)
        self.assertEqual(worker.follow_track(3), (track, 60))

        worker._drop_follow(3, 9)

        self.assertIsNone(worker.follow_track(2))
        self.assertIsNone(worker.follow_track(3))
        self.assertNotIn(track, worker._keyframes)
        shown = {b["track_id"] for boxes in worker._frame_tracks.values() for b in boxes}
        self.assertEqual(shown, {other})
        with session_scope(db) as session:
            ids = {t.external_track_id: t.id for t in session.scalars(select(Track))}
            self.assertEqual(set(ids), {other})
            frames = sorted(s.frame_index for s in session.scalars(select(TrackSample)))
        self.assertEqual(frames, list(range(0, 21)))

    def _first_pass(self, worker):
        """Premier suivi du passage : le poisson disparaît à 35, la partie
        sûre (0..34 au plus) est gardée et écrite."""
        self.scene = {"fish_until": 35}
        self.follow(worker, fish_box(0), 0, 60, generation=1)
        self.assertEqual(len(self.lost), 1)
        track = self.progress[-1][2]["track_id"]
        last = max(worker._frame_tracks)
        self.assertLessEqual(last, 35)
        self.assertGreater(last, 20)
        return track, last

    def _db_worker(self):
        from src.annodb.connection import ensure_schema

        db = Path(self.tmp.name) / f"annotations_{len(os.listdir(self.tmp.name))}.db"
        video = Path(self.tmp.name) / "prise.mp4"
        video.write_bytes(b"\0" * 64)
        ensure_schema(db)
        worker = self.make_worker()
        worker._db_path, worker._persist_db, worker._video_path = db, True, str(video)
        return worker, db

    def _db_samples(self, db):
        from sqlalchemy import select

        from src.annodb.connection import session_scope
        from src.annodb.models import Track, TrackSample

        with session_scope(db) as session:
            tracks = list(session.scalars(select(Track)))
            return len(tracks), len(list(session.scalars(select(TrackSample))))

    def _resume_without_start(self, worker, track, how):
        """Reprise à 40 qui ne démarre pas : annulée aussitôt après le clic,
        ou partie d'une image illisible."""
        if how == "annulée aussitôt":
            token = threading.Event()
            token.set()
            worker._follow_track(fish_box(40), 40, 60, track, 2, token)
        else:
            worker._read_frame = lambda frame, generation=0: None
            self.follow(worker, fish_box(40), 40, 60, track_id=track, generation=2)

    def test_reprise_qui_ne_demarre_pas_annuler_ne_laisse_rien(self):
        # Relecture du 07/12 (repro_annuler.py) : les 33 images du premier
        # suivi restaient à l'écran et en base alors que le message disait
        # « aucune piste enregistrée ».
        for how in ("annulée aussitôt", "image illisible"):
            with self.subTest(how):
                worker, db = self._db_worker()
                track, last = self._first_pass(worker)
                self.assertEqual(self._db_samples(db), (1, last + 1))
                self._resume_without_start(worker, track, how)
                self.assertEqual(worker.follow_track(2), (track, last))

                worker._drop_follow(2, 9)

                self.assertEqual(worker._frame_tracks, {})
                self.assertNotIn(track, worker._keyframes)
                self.assertIsNone(worker.follow_track(1))
                self.assertIsNone(worker.follow_track(2))
                self.assertEqual(self._db_samples(db), (0, 0))

    def test_reprise_qui_ne_demarre_pas_arreter_garde_la_partie_sure(self):
        for how in ("annulée aussitôt", "image illisible"):
            with self.subTest(how):
                worker, db = self._db_worker()
                track, last = self._first_pass(worker)
                self._resume_without_start(worker, track, how)
                # « Arrêter » rattache toute la partie sûre du passage.
                self.assertEqual(worker.follow_track(2), (track, last))
                self.assertEqual(sorted(worker._frame_tracks), list(range(0, last + 1)))
                self.assertEqual(self._db_samples(db), (1, last + 1))


class UnreadableFollowModelTest(_IsolatedRegistry):
    """Relecture du 07/12 : un ONNX abîmé faisait dire « suivi disponible »
    puis échouait au premier suivi. Il est chargé pour de vrai une fois ; le
    modèle suivant prend la place ; sinon le suivi est indisponible, dit
    sans chemin ni code."""

    def _registry(self, *, pt_loads: bool = False, onnx_session=None):
        from fish_detectors import cpu
        from fish_detectors.backends.onnx_yolo import OnnxYoloBackend
        from fish_detectors.backends.ultralytics_yolo import UltralyticsBackend
        from fish_detectors.registry import DetectorRegistry

        self.onnx_loads = []
        real_load = OnnxYoloBackend.load

        def counted(backend):
            self.onnx_loads.append(backend.weights)
            if onnx_session is not None:
                # Le fichier se charge ; c'est la session qui plante ensuite.
                backend._session = onnx_session
                backend._input = onnx_session.get_inputs()[0]
                backend._size, backend._names = 64, {0: "fish"}
                return None
            return real_load(backend)

        for target, name, value in (
            (cpu, "cuda_possible", lambda *a, **k: False),
            (OnnxYoloBackend, "missing_requirements", classmethod(lambda cls: [])),
            (UltralyticsBackend, "missing_requirements", classmethod(lambda cls: [])),
            (OnnxYoloBackend, "load", counted),
            (UltralyticsBackend, "load", (lambda backend: None) if pt_loads
             else UltralyticsBackend.load),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return DetectorRegistry()

    def test_onnx_abime_suivi_indisponible_dit_sans_chemin(self):
        from fish_detectors.registry import FOLLOW_UNREADABLE_REASON, FollowDetectorUnreadable

        import fish_detectors

        self.weights("fish_detect_public.onnx")
        reg = self._registry()
        # Le bouton du suivi ne se dit plus disponible sur un fichier abîmé.
        with patch.object(fish_detectors, "registry", lambda: reg):
            self.assertFalse(fish_track.is_available())
            self.assertEqual(fish_track.unavailable_reason(), FOLLOW_UNREADABLE_REASON)
        self.assertEqual(reg.follow_detector_id(verify=True), "")
        self.assertEqual(reg.follow_detector_id(verify=True), "")
        self.assertEqual(len(self.onnx_loads), 1, "chargement réel essayé une seule fois")
        self.assertEqual(reg.follow_unavailable_reason(), FOLLOW_UNREADABLE_REASON)
        with self.assertRaises(FollowDetectorUnreadable) as raised:
            reg.follow_detector()
        self.assertEqual(len(self.onnx_loads), 1)
        said = f"Suivi indisponible : {raised.exception}."
        self.assertEqual(
            said, "Suivi indisponible : le modèle de contrôle est illisible. Réinstallez les modèles.")
        for leak in ("\\", "/", ".onnx", "models", "Error", "0x"):
            self.assertNotIn(leak, said)

    def test_onnx_abime_le_modele_suivant_prend_la_place(self):
        self.weights("fish_detect_public.onnx", "fish_detect_public.pt")
        reg = self._registry(pt_loads=True)
        self.assertEqual(reg.follow_detector_id(verify=True), "aquameasure-public")
        _backend, spec = reg.follow_detector()
        self.assertEqual(spec.id, "aquameasure-public")
        self.assertEqual(len(self.onnx_loads), 1)
        self.assertEqual(reg.follow_unavailable_reason(), "")

    def _crashing_follow(self, *, pt_loads: bool, transient: bool = False):
        """Vrai fil de suivi, ONNX qui se charge puis plante à chaque image
        (`transient` : une seule fois, puis il voit le poisson)."""
        import fish_detectors
        from fish_detectors.backends.onnx_yolo import OnnxYoloBackend
        from fish_detectors.backends.ultralytics_yolo import UltralyticsBackend

        class _CrashingSession:
            runs = 0

            def get_inputs(self):
                return [SimpleNamespace(name="images", shape=[1, 3, 64, 64])]

            def run(self, *_args, **_kwargs):
                type(self).runs += 1
                raise RuntimeError(
                    "[ONNXRuntimeError] : 6 : RUNTIME_EXCEPTION : Non-zero status "
                    "code returned while running Conv node. Name:'/model.0/conv/Conv'")

        session = _CrashingSession()
        self.weights("fish_detect_public.onnx", *(("fish_detect_public.pt",) if pt_loads else ()))
        reg = self._registry(pt_loads=pt_loads, onnx_session=session)
        self.fallback_calls = 0

        def fallback(_self, bgr, _conf):
            self.fallback_calls += 1
            return pixel_detector(bgr)

        real_detect = OnnxYoloBackend.detect

        def once(backend, bgr, conf):
            if type(session).runs == 0:
                return real_detect(backend, bgr, conf)
            return pixel_detector(bgr)

        patches = [(fish_detectors, "registry", lambda: reg),
                   (UltralyticsBackend, "detect", fallback)]
        if transient:
            patches.append((OnnxYoloBackend, "detect", once))
        for target, name, value in patches:
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        app = QApplication.instance() or QApplication([])
        worker = TrackingWorker()
        worker._read_frame = lambda frame, generation=0: render(int(frame))
        failed, finished = [], []
        worker.failed.connect(lambda g, m: failed.append((g, m)))
        worker.followFinished.connect(lambda g, n, last: finished.append((g, last)))
        worker.start()
        self.addCleanup(worker.wait, 10000)
        self.addCleanup(worker.stop)
        generation = worker.request_follow(fish_box(0), 0, 30)
        deadline = time.monotonic() + 60
        while not (failed or finished) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        return generation, failed, finished, session, reg

    def test_onnx_qui_plante_a_l_inference_meme_phrase_simple(self):
        from fish_detectors.registry import FOLLOW_UNREADABLE_REASON

        generation, failed, finished, session, reg = self._crashing_follow(pt_loads=False)
        self.assertEqual(finished, [])
        self.assertEqual(failed, [(generation, FOLLOW_UNREADABLE_REASON)])
        # Retenté une fois sur la même image, écarté au deuxième échec de suite.
        self.assertEqual(type(session).runs, 2)
        self.assertEqual(reg.follow_unavailable_reason(), FOLLOW_UNREADABLE_REASON)
        self.assertEqual(reg.follow_detector_id(verify=True), "")

    def test_onnx_qui_plante_a_l_inference_le_modele_suivant_prend_la_place(self):
        generation, failed, finished, session, reg = self._crashing_follow(pt_loads=True)
        self.assertEqual(failed, [])
        self.assertEqual(finished, [(generation, 30)])
        self.assertEqual(type(session).runs, 2)
        self.assertGreater(self.fallback_calls, 0)
        self.assertEqual(reg.follow_detector_id(), "aquameasure-public")

    def test_exception_passagere_aucun_repli(self):
        # Contre-relecture du 07/12 : une seule exception écartait le modèle
        # pour toute la session. Retentée sur la même image, elle passe.
        generation, failed, finished, session, reg = self._crashing_follow(
            pt_loads=True, transient=True)
        self.assertEqual(failed, [])
        self.assertEqual(finished, [(generation, 30)])
        self.assertEqual(type(session).runs, 1)
        self.assertEqual(self.fallback_calls, 0, "repli sur le modèle suivant")
        self.assertEqual(reg.follow_detector_id(), "aquameasure-public-onnx")

    def test_le_controleur_le_dit_dans_la_fiche(self):
        from fish_detectors.registry import FOLLOW_UNREADABLE_REASON
        from src.controllers.fish_controller import FishController
        from interface.test_measure_to_coco_journey import _MeasureStub

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        fish = FishController(_MeasureStub(Path(self.root) / "prise.avi"))
        fish._active_worker_generation = 4
        fish._graze_state = "tracking"
        fish._on_track_failed(4, FOLLOW_UNREADABLE_REASON)
        expected = "Suivi indisponible : le modèle de contrôle est illisible. Réinstallez les modèles."
        self.assertEqual(fish.grazingWorkflowMessage, expected)
        self.assertEqual(fish.tracking_unavailable_message(), expected)
        self.assertFalse(fish.trackingAvailable)


class WorkerCancelTest(_WorkerCase):
    def test_annulation_a_l_image_pres_sans_rien_d_incertain(self):
        worker = self.make_worker()
        worker._persist_db = True
        queued = []
        worker._queue_persist = lambda frame, boxes, *a, **k: queued.append(frame)
        worker._flush_pending = lambda generation=None: None
        slow = pixel_detector

        def slow_detector(roi):
            time.sleep(0.002)
            return slow(roi)

        worker._follow_detect = slow_detector
        token = threading.Event()
        runner = threading.Thread(
            target=worker._follow_track, args=(fish_box(0), 0, 100000, None, 1, token),
        )
        runner.start()
        deadline = time.monotonic() + 5.0
        while len(worker._frame_tracks) < 20 and time.monotonic() < deadline:
            time.sleep(0.005)
        cancelled_at = time.monotonic()
        token.set()
        runner.join(2.0)
        self.assertFalse(runner.is_alive())
        self.assertLess(time.monotonic() - cancelled_at, 0.5)
        self.assertEqual(self.lost, [])
        self.assertEqual(self.finished, [])
        # Rien d'écrit qui n'ait été affiché comme sûr.
        self.assertEqual(sorted(queued), sorted(worker._frame_tracks))

    def test_demande_et_annulation_ne_bloquent_pas_l_interface(self):
        worker = self.make_worker()
        worker.start()
        self.addCleanup(lambda: (worker.stop(), worker.wait(3000)))
        t0 = time.perf_counter()
        worker.request_follow(fish_box(0), 0, 100000)
        self.assertLess(time.perf_counter() - t0, 0.05)
        deadline = time.monotonic() + 5.0
        while len(worker._frame_tracks) < 10 and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertGreaterEqual(len(worker._frame_tracks), 10)
        t0 = time.perf_counter()
        worker.cancel()
        self.assertLess(time.perf_counter() - t0, 0.05)
        count = len(worker._frame_tracks)
        time.sleep(0.3)
        self.assertLessEqual(len(worker._frame_tracks) - count, 2)


if __name__ == "__main__":
    unittest.main()
