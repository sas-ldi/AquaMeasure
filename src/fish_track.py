"""Tracking poissons ByteTrack.

`is_available()` sert à l'application PySide6 (bouton « Suivi automatique »
grisé sans modèle utilisable) ; `VideoTracker` reste le tracker incrémental de
l'ancienne interface PyQt6 et de `track_video()`.

**Ce module n'écrit plus en base** (phase 7). `VideoTracker` persistait
autrefois chaque frame dans `spatial_annotations` / `track_samples` via
`src.track_store.TrackStore`, ouvrant une session SQLAlchemy *par frame*, en
parallèle du `TrackingWorker` de l'application PySide6 qui, lui, écrit par
lots dans un fil dédié. Deux chemins d'écriture concurrents sur le même
fichier SQLite, dont un seul était utilisé par l'application : le second est
supprimé plutôt que dupliqué. Le suivi persistant, c'est
`interface/src/backend/tracking_worker.py`, et lui seul.

`src/track_store.py` reste en place : il sert au script d'inférence en ligne
de commande `annotations/scripts/infer_track_count.py`, qui ouvre sa propre
session et n'entre jamais en concurrence avec l'application.

`SingleFishFollower` (décembre 2026) suit UN poisson désigné par la personne,
sur processeur, à plusieurs dizaines d'images par seconde. Mesures et choix :
`design/retours-terrain-2026-10/24-suivi-rapide.md`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np


def is_available() -> bool:
    """Vrai si « Suivre le poisson » peut tourner sur ce poste.

    Le suivi d'un poisson n'exige plus un modèle Ultralytics : un petit
    détecteur de contrôle (ONNX compris) suffit, voir `follow_detector`. Il
    est chargé pour de vrai une fois (résultat gardé) : un fichier abîmé ne
    fait plus dire « oui » pour échouer ensuite.
    """
    import fish_detectors as fd

    return bool(fd.registry().follow_detector_id(verify=True))


def unavailable_reason() -> str:
    """Raison affichable quand des modèles sont là mais qu'aucun ne se
    charge ; vide sinon (aucun modèle : raison de l'appelant)."""
    import fish_detectors as fd

    return fd.registry().follow_unavailable_reason()


# ── Suivi d'un seul poisson ────────────────────────────────────────────────
#
# Le poisson est suivi image par image par corrélation (le motif du poisson,
# cherché autour de sa position prévue : environ 1 ms), et un petit détecteur
# confirme toutes les FOLLOW_CHECK_EVERY images qu'il y a bien un poisson à
# cet endroit, en ne regardant qu'une fenêtre autour de lui. Les positions
# entre deux confirmations ne deviennent sûres qu'à la confirmation suivante :
# quand le détecteur ne retrouve plus le poisson pendant FOLLOW_LOST_AFTER_S
# (un temps, pas un nombre d'images : à 60 images par seconde, trois contrôles
# manqués ne font que 0,2 s), le suivi s'arrête et rend la dernière image
# sûre. Tant que le motif suivi et sa couleur restent ceux du poisson
# (FOLLOW_HOLD_NCC, FOLLOW_HOLD_APPEARANCE), l'attente se prolonge jusqu'à
# FOLLOW_HOLD_MAX_S : le détecteur le manque (poisson de biais, à demi caché)
# mais il est là. Pas au-delà : sur un petit poisson, le cadre est surtout de
# l'eau, et de l'eau ressemble toujours à de l'eau (essai du 17/12/2026).
#
# Ce qui est garanti : une image n'est sûre que si un contrôle réussi la suit
# sans qu'aucun contrôle manqué ne la sépare de la précédente image sûre ; le
# poisson confirmé a la couleur et la taille du cadre posé ET de la dernière
# confirmation (avec un écart plus large toléré vis-à-vis du cadre posé, voir
# FOLLOW_REFERENCE_MIN et FOLLOW_REFERENCE_SIZE_RATIO) ; un saut plus grand
# que le mouvement récent compte comme un
# contrôle manqué ; deux poissons semblables et proches arrêtent le suivi.
# Ce qui ne l'est pas : un poisson de même couleur et de même taille qui prend
# exactement la place du poisson suivi, sans saut et sans être vu en même
# temps que lui, se confond avec un virage (rien dans l'image ne les sépare).

# Une confirmation par le détecteur toutes les N images.
FOLLOW_CHECK_EVERY = 4
# Échecs de confirmation consécutifs, au moins, avant de déclarer le poisson
# perdu.
FOLLOW_MAX_MISSES = 3
# Temps sans confirmation, au moins, avant de le déclarer perdu ; cadence
# supposée quand la vidéo ne dit pas la sienne.
FOLLOW_LOST_AFTER_S = 1.0
FOLLOW_DEFAULT_FPS = 30.0
# Corrélation du motif et ressemblance de couleur au-dessus desquelles un
# contrôle manqué ne vaut pas perte : le poisson est toujours sous le cadre.
FOLLOW_HOLD_NCC = 0.75
FOLLOW_HOLD_APPEARANCE = 0.8
# Attente la plus longue dans ce cas, sans aucune confirmation.
FOLLOW_HOLD_MAX_S = 3.0
# Recouvrement minimal entre la position suivie et une détection.
FOLLOW_CONFIRM_IOU = 0.3
# Deux poissons distincts recouvrent presque autant la position suivie : on ne
# choisit pas au hasard, la confirmation échoue.
FOLLOW_AMBIGUOUS_RATIO = 0.75
FOLLOW_DISTINCT_IOU = 0.5
# Taille d'une détection qui confirme, rapportée au cadre suivi : un poisson
# ne double ni ne fond de moitié en quelques images. Plus petit, c'est un
# voisin qui passe devant (ou un morceau du poisson, voir plus bas).
FOLLOW_SIZE_RATIO = 0.5
# ... et rapportée au cadre posé (image clé) : plus large, un poisson à
# moitié caché derrière un voisin ne montre que 40 % de son cadre posé
# (recette du 07/12, chirurgien derrière la demoiselle grise, image 17468).
# Une taille qui dérive lentement ne mène pas pour autant à un autre poisson.
FOLLOW_REFERENCE_SIZE_RATIO = 0.3
# Part d'une détection qui doit tomber dans le cadre pour en être un morceau.
FOLLOW_PART_INSIDE = 0.7
# ... et couvrir au moins cette part du cadre : un petit poisson qui passe
# devant ne confirme rien.
FOLLOW_PART_MIN_AREA = 0.2
# ... et le motif du poisson doit encore s'y lire (corrélation) : un morceau
# seul, sur un motif qui ne ressemble plus, ne confirme rien.
FOLLOW_PART_NCC = 0.4
# Corrélation sous laquelle on demande tout de suite au détecteur.
FOLLOW_NCC_DOUBT = 0.55
# Motif ramené à ce côté au plus (vitesse et tolérance au flou).
FOLLOW_TEMPLATE_SIDE = 64
# Zone de recherche autour de la position prévue, en tailles de poisson.
FOLLOW_SEARCH_MARGIN = 0.6
# Fenêtre donnée au détecteur : FOLLOW_ROI_SCALE fois le poisson, au moins
# FOLLOW_ROI_MIN pixels de côté. Le petit détecteur voit l'image entière à
# 640 px : une fenêtre de 320 px, agrandie deux fois, lui montre des poissons
# à une échelle qu'il ne connaît pas (le chirurgien jaune n'y était plus vu).
# Mesure du 07/12 : 320 px, 33 images avant décrochage ; 640, 81 ; 960, tout.
FOLLOW_ROI_SCALE = 3.0
FOLLOW_ROI_MIN = 960
# Lissage de la vitesse prévue.
FOLLOW_VELOCITY_KEEP = 0.6
# Ressemblance de couleur (histogramme teinte × saturation du cœur du cadre,
# 1 = identique) sous laquelle ce n'est plus le même poisson : un voisin gris
# qui passe devant un chirurgien jaune ne doit jamais prendre sa place.
FOLLOW_APPEARANCE_MIN = 0.5
# Ressemblance au cadre posé (image clé) sous laquelle ce n'est plus le même
# poisson, même si chaque confirmation ressemble à la précédente : une couleur
# qui dérive lentement ne mène pas à un autre poisson. Plus basse que
# FOLLOW_APPEARANCE_MIN : un vrai poisson qui tourne ou passe à l'ombre
# s'écarte de son image clé (mesure du 07/12 sur zeb / gros / sombre : 0,20 /
# 0,39 / 0,24 au plus bas, sur le bon poisson).
FOLLOW_REFERENCE_MIN = 0.15
# Cœur du cadre retenu pour la couleur (le bord est surtout du fond).
FOLLOW_APPEARANCE_CORE = 0.6
FOLLOW_HIST_BINS = (18, 16)
# Continuité : d'une image à l'autre, le poisson ne s'écarte de sa position
# prévue que de FOLLOW_JUMP_SIZE fois sa taille, plus FOLLOW_JUMP_SPEED fois
# son déplacement récent. Au-delà, c'est un saut (vers un voisin) : contrôle
# manqué, la position prévue est gardée.
FOLLOW_JUMP_SIZE = 0.25
FOLLOW_JUMP_SPEED = 1.0
# Ambiguïté : un deuxième poisson de même taille et de même couleur, dont le
# centre est à moins de FOLLOW_TWIN_DISTANCE tailles du poisson confirmé, et
# qui ne le recouvre pas (sinon c'est le même) : le suivi ne choisit pas.
# 1,2 taille : le jumeau entre dans la zone où la corrélation cherche
# (FOLLOW_SEARCH_MARGIN autour du cadre). Plus loin, il ne peut pas prendre la
# place sans un saut, que la garde de continuité arrête. Mesure du 07/12 sur
# la demoiselle sombre (deux demoiselles sombres à 1,4 puis 0,4 taille) :
# 2 tailles, arrêt à 201 images ; 1,2 taille, à 265.
FOLLOW_TWIN_DISTANCE = 1.2

FOLLOW_SURE = "sure"
FOLLOW_PENDING = "pending"
FOLLOW_LOST = "lost"
FOLLOW_AMBIGUOUS = "ambiguous"


def box_iou(a: dict, b: dict) -> float:
    ix1, iy1 = max(a["x1"], b["x1"]), max(a["y1"], b["y1"])
    ix2, iy2 = min(a["x2"], b["x2"]), min(a["y2"], b["y2"])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    area_a = (a["x2"] - a["x1"]) * (a["y2"] - a["y1"])
    area_b = (b["x2"] - b["x1"]) * (b["y2"] - b["y1"])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


@dataclass
class FollowStep:
    """Ce que le suivi sait d'une image.

    `state` : FOLLOW_SURE (confirmé par le détecteur : cette image et les
    précédentes en attente deviennent sûres), FOLLOW_PENDING (position
    estimée, à confirmer), FOLLOW_LOST (poisson perdu : tout ce qui suit la
    dernière image sûre est à jeter) ou FOLLOW_AMBIGUOUS (deux poissons
    semblables : même chose, et la personne confirme le cadre).
    `missed` : le contrôle de cette image a échoué (aucun poisson qui
    convienne, ou saut) ; ni elle ni celles en attente avant elle ne seront
    jamais sûres.
    """

    state: str
    box: dict | None
    score: float = 0.0
    checked: bool = False
    missed: bool = False


class SingleFishFollower:
    """Suit un poisson à partir du cadre posé par la personne.

    `detect(bgr)` rend les poissons d'une image (dictionnaires x1, y1, x2,
    y2, conf), en coordonnées de cette image : on ne lui passe qu'une fenêtre
    autour du poisson suivi.
    """

    def __init__(
        self,
        detect: Callable[[np.ndarray], list[dict[str, Any]]],
        *,
        check_every: int = FOLLOW_CHECK_EVERY,
        max_misses: int = FOLLOW_MAX_MISSES,
        fps: float = FOLLOW_DEFAULT_FPS,
    ):
        self._detect = detect
        self._check_every = max(1, int(check_every))
        self._max_misses = max(1, int(max_misses))
        fps = float(fps) if fps and float(fps) > 0 else FOLLOW_DEFAULT_FPS
        # Images sans confirmation tolérées : le temps, à la cadence de la vidéo.
        self._lost_after = max(self._max_misses * self._check_every,
                               int(round(fps * FOLLOW_LOST_AFTER_S)))
        self._hold_until = max(self._lost_after, int(round(fps * FOLLOW_HOLD_MAX_S)))
        self._unsure = 0
        self._box: dict | None = None
        self._template: np.ndarray | None = None
        self._scale = 1.0
        self._velocity = (0.0, 0.0)
        self._since_check = 0
        self._misses = 0
        self._reference: np.ndarray | None = None
        self._recent: np.ndarray | None = None
        self._reference_box: dict | None = None
        self.detections = 0
        self.last_similarity = 1.0

    @property
    def box(self) -> dict | None:
        return dict(self._box) if self._box else None

    def start(self, bgr: np.ndarray, box: dict) -> None:
        """Image clé : le cadre posé par la personne fait foi."""
        height, width = bgr.shape[:2]
        self._box = _clip_box(box, width, height)
        self._velocity = (0.0, 0.0)
        self._since_check = 0
        self._misses = 0
        self._unsure = 0
        self._set_template(_gray(bgr))
        # La couleur de l'image clé reste la référence de tout le trajet :
        # elle vient de la personne, pas d'une estimation.
        self._reference = _appearance(bgr, self._box)
        self._recent = self._reference
        self._reference_box = dict(self._box)

    def step(self, bgr: np.ndarray, *, force_check: bool = False) -> FollowStep:
        if self._box is None or self._template is None:
            raise RuntimeError("Suivi non amorcé : posez d'abord le cadre")
        gray = _gray(bgr)
        height, width = gray.shape[:2]
        previous = self._box
        predicted = _shift(previous, *self._velocity)
        moved, score = self._correlate(gray, predicted)
        self._unsure += 1
        if self._jumped(previous, predicted, moved):
            # Saut : on ne suit pas le motif là où il a sauté.
            self._box = _clip_box(predicted, width, height)
            self._since_check = 0
            return self._missed(score, force_check)
        cx0, cy0 = _center(previous)
        cx1, cy1 = _center(moved)
        keep = FOLLOW_VELOCITY_KEEP
        self._velocity = (
            keep * self._velocity[0] + (1.0 - keep) * (cx1 - cx0),
            keep * self._velocity[1] + (1.0 - keep) * (cy1 - cy0),
        )
        self._box = _clip_box(moved, width, height)
        self._since_check += 1
        similarity = self._similarity(_appearance(bgr, self._box))
        self.last_similarity = similarity

        if not (force_check or self._since_check >= self._check_every
                or score < FOLLOW_NCC_DOUBT
                or similarity < FOLLOW_APPEARANCE_MIN):
            return FollowStep(FOLLOW_PENDING, dict(self._box), score)

        self._since_check = 0
        confirmed = self._confirm(bgr, self._box, score)
        if confirmed is _AMBIGUOUS:
            return FollowStep(FOLLOW_AMBIGUOUS, None, score, checked=True, missed=True)
        if confirmed is not None:
            self._misses = 0
            self._unsure = 0
            self._box, self._recent = confirmed
            self._set_template(gray)
            return FollowStep(FOLLOW_SURE, dict(self._box), score, checked=True)
        held = score >= FOLLOW_HOLD_NCC and similarity >= FOLLOW_HOLD_APPEARANCE
        return self._missed(score, force_check, held=held)

    # -- interne ---------------------------------------------------------

    def _missed(self, score: float, force_check: bool, *, held: bool = False) -> FollowStep:
        """Contrôle manqué : cette image n'est pas sûre, ni celles d'avant.

        Perdu après assez de contrôles manqués ET assez de temps sans
        confirmation ; l'attente se prolonge, bornée, quand le motif et la
        couleur du poisson sont encore nettement sous le cadre (`held`)."""
        self._misses += 1
        gone = (self._misses >= self._max_misses and self._unsure >= self._lost_after
                and not (held and self._unsure < self._hold_until))
        # Une dernière image non confirmée ne peut pas rester en attente : il
        # n'y aura pas de confirmation suivante pour la rattraper.
        if gone or force_check:
            return FollowStep(FOLLOW_LOST, None, score, checked=True, missed=True)
        return FollowStep(FOLLOW_PENDING, dict(self._box), score, checked=True, missed=True)

    def _jumped(self, previous: dict, predicted: dict, moved: dict) -> bool:
        """Le motif s'écarte de la position prévue plus que le mouvement
        récent ne le permet."""
        size = max(previous["x2"] - previous["x1"], previous["y2"] - previous["y1"])
        speed = float(np.hypot(*self._velocity))
        (px, py), (mx, my) = _center(predicted), _center(moved)
        allowed = FOLLOW_JUMP_SIZE * size + FOLLOW_JUMP_SPEED * speed
        return float(np.hypot(mx - px, my - py)) > allowed

    def _set_template(self, gray: np.ndarray) -> None:
        box = self._box
        x1, y1, x2, y2 = (int(round(box[k])) for k in ("x1", "y1", "x2", "y2"))
        crop = gray[y1:y2, x1:x2]
        side = max(crop.shape[:2]) if crop.size else 1
        self._scale = max(1.0, side / float(FOLLOW_TEMPLATE_SIDE))
        self._template = _resize(crop, self._scale) if crop.size else None

    def _correlate(self, gray: np.ndarray, predicted: dict) -> tuple[dict, float]:
        import cv2

        template = self._template
        if template is None or template.size == 0:
            return predicted, 0.0
        height, width = gray.shape[:2]
        bw = predicted["x2"] - predicted["x1"]
        bh = predicted["y2"] - predicted["y1"]
        margin = FOLLOW_SEARCH_MARGIN * max(bw, bh) + 8.0
        wx1 = int(max(0, predicted["x1"] - margin))
        wy1 = int(max(0, predicted["y1"] - margin))
        wx2 = int(min(width, predicted["x2"] + margin))
        wy2 = int(min(height, predicted["y2"] + margin))
        window = _resize(gray[wy1:wy2, wx1:wx2], self._scale)
        th, tw = template.shape[:2]
        if window.shape[0] < th or window.shape[1] < tw:
            return predicted, 0.0
        result = cv2.matchTemplate(window, template, cv2.TM_CCOEFF_NORMED)
        _min, best, _minloc, (bx, by) = cv2.minMaxLoc(result)
        x1 = wx1 + bx * self._scale
        y1 = wy1 + by * self._scale
        return {"x1": x1, "y1": y1, "x2": x1 + bw, "y2": y1 + bh}, float(best)

    def _similarity(self, hist: np.ndarray | None) -> float:
        """Ressemblance à la dernière confirmation, nulle si la couleur s'est
        trop écartée du cadre posé (image clé) : comparer à la seule dernière
        confirmation suivait une dérive lente vers un autre poisson."""
        if hist is None or self._reference is None:
            return 0.0
        if _hist_similarity(hist, self._reference) < FOLLOW_REFERENCE_MIN:
            return 0.0
        return _hist_similarity(hist, self._recent)

    def _fits(self, det: dict, box: dict) -> bool:
        """Même taille que le cadre suivi, et taille compatible avec le
        cadre posé."""
        return _same_size(det, box) and _same_size(
            det, self._reference_box or box, FOLLOW_REFERENCE_SIZE_RATIO)

    def _twin_near(self, bgr: np.ndarray, best: dict, candidates: list[dict]) -> bool:
        """Un autre poisson semblable (taille, couleur) et proche de `best`."""
        size = max(best["x2"] - best["x1"], best["y2"] - best["y1"])
        bx, by = _center(best)
        for other in candidates:
            # Jumeau : même taille au sens strict, vis-à-vis du poisson
            # confirmé ET du cadre posé (la borne large du cadre posé sert aux
            # poissons à moitié cachés, pas à reconnaître un deuxième poisson).
            if (box_iou(other, best) >= FOLLOW_DISTINCT_IOU or not _same_size(other, best)
                    or not _same_size(other, self._reference_box or best)):
                continue
            ox, oy = _center(other)
            if float(np.hypot(ox - bx, oy - by)) > FOLLOW_TWIN_DISTANCE * size:
                continue
            if self._similarity(_appearance(bgr, other)) >= FOLLOW_APPEARANCE_MIN:
                return True
        return False

    def _confirm(
        self, bgr: np.ndarray, box: dict, score: float,
    ) -> tuple[dict, np.ndarray] | None:
        """Position confirmée et sa couleur, ou None si rien de sûr."""
        height, width = bgr.shape[:2]
        bw, bh = box["x2"] - box["x1"], box["y2"] - box["y1"]
        side = int(min(max(FOLLOW_ROI_SCALE * max(bw, bh), FOLLOW_ROI_MIN),
                       width, height))
        cx, cy = _center(box)
        rx1 = int(min(max(0, cx - side / 2), width - side))
        ry1 = int(min(max(0, cy - side / 2), height - side))
        roi = bgr[ry1:ry1 + side, rx1:rx1 + side]
        self.detections += 1
        found, parts, seen = [], 0, []
        for det in self._detect(roi) or ():
            shifted = _clip_box({
                "x1": float(det["x1"]) + rx1, "y1": float(det["y1"]) + ry1,
                "x2": float(det["x2"]) + rx1, "y2": float(det["y2"]) + ry1,
                "conf": float(det.get("conf", 0.0) or 0.0),
            }, width, height)
            seen.append(shifted)
            overlap = box_iou(shifted, box)
            if overlap >= FOLLOW_CONFIRM_IOU and self._fits(shifted, box):
                found.append((overlap, shifted))
            elif _is_part_of(shifted, box):
                parts += 1
        if not found:
            # Un grand poisson est parfois vu en morceaux par un petit
            # détecteur : un morceau logé dans le cadre confirme la position,
            # sans en changer la taille, si le motif du poisson s'y lit encore
            # et que la couleur est toujours la sienne.
            if not parts or score < FOLLOW_PART_NCC:
                return None
            kept = _clip_box(box, width, height)
            hist = _appearance(bgr, kept)
            if self._similarity(hist) < FOLLOW_APPEARANCE_MIN:
                return None
            if self._twin_near(bgr, kept, seen):
                return _AMBIGUOUS
            return kept, hist
        found.sort(key=lambda item: item[0], reverse=True)
        best_iou, best = found[0]
        for other_iou, other in found[1:]:
            if (other_iou >= FOLLOW_AMBIGUOUS_RATIO * best_iou
                    and box_iou(best, other) < FOLLOW_DISTINCT_IOU):
                return None
        hist = _appearance(bgr, best)
        if self._similarity(hist) < FOLLOW_APPEARANCE_MIN:
            return None
        if self._twin_near(bgr, best, seen):
            return _AMBIGUOUS
        return best, hist


# Rendu par `_confirm` quand deux poissons semblables se disputent le cadre.
_AMBIGUOUS = object()


def _area(box: dict) -> float:
    return max(0.0, box["x2"] - box["x1"]) * max(0.0, box["y2"] - box["y1"])


def _same_size(det: dict, box: dict, limit: float = FOLLOW_SIZE_RATIO) -> bool:
    ref = _area(box)
    if ref <= 0:
        return False
    ratio = _area(det) / ref
    return limit <= ratio <= 1.0 / limit


def _is_part_of(det: dict, box: dict) -> bool:
    """Détection logée dans le cadre suivi : centre dedans, surtout dedans."""
    cx, cy = _center(det)
    if not (box["x1"] <= cx <= box["x2"] and box["y1"] <= cy <= box["y2"]):
        return False
    ix1, iy1 = max(det["x1"], box["x1"]), max(det["y1"], box["y1"])
    ix2, iy2 = min(det["x2"], box["x2"]), min(det["y2"], box["y2"])
    if ix2 <= ix1 or iy2 <= iy1:
        return False
    area = (det["x2"] - det["x1"]) * (det["y2"] - det["y1"])
    box_area = (box["x2"] - box["x1"]) * (box["y2"] - box["y1"])
    if area <= 0 or area < FOLLOW_PART_MIN_AREA * box_area:
        return False
    return (ix2 - ix1) * (iy2 - iy1) / area >= FOLLOW_PART_INSIDE


def _appearance(bgr: np.ndarray, box: dict) -> np.ndarray | None:
    """Histogramme teinte × saturation du cœur du cadre, normalisé."""
    import cv2

    if bgr.ndim != 3:
        return None
    bw, bh = box["x2"] - box["x1"], box["y2"] - box["y1"]
    pad_x = bw * (1.0 - FOLLOW_APPEARANCE_CORE) * 0.5
    pad_y = bh * (1.0 - FOLLOW_APPEARANCE_CORE) * 0.5
    x1, x2 = int(box["x1"] + pad_x), int(round(box["x2"] - pad_x))
    y1, y2 = int(box["y1"] + pad_y), int(round(box["y2"] - pad_y))
    crop = bgr[max(0, y1):max(0, y2), max(0, x1):max(0, x2)]
    if crop.size == 0:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, list(FOLLOW_HIST_BINS), [0, 180, 0, 256])
    return cv2.normalize(hist, hist, 1.0, 0.0, cv2.NORM_L1)


def _hist_similarity(a: np.ndarray | None, b: np.ndarray | None) -> float:
    import cv2

    if a is None or b is None:
        return 0.0
    return 1.0 - float(cv2.compareHist(a, b, cv2.HISTCMP_BHATTACHARYYA))


def _gray(bgr: np.ndarray) -> np.ndarray:
    import cv2

    if bgr.ndim == 2:
        return bgr
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)


def _resize(img: np.ndarray, scale: float) -> np.ndarray:
    import cv2

    if scale <= 1.0 or img.size == 0:
        return img
    h, w = img.shape[:2]
    size = (max(1, int(round(w / scale))), max(1, int(round(h / scale))))
    return cv2.resize(img, size, interpolation=cv2.INTER_AREA)


def _center(box: dict) -> tuple[float, float]:
    return (box["x1"] + box["x2"]) * 0.5, (box["y1"] + box["y2"]) * 0.5


def _shift(box: dict, dx: float, dy: float) -> dict:
    return {"x1": box["x1"] + dx, "y1": box["y1"] + dy,
            "x2": box["x2"] + dx, "y2": box["y2"] + dy}


def _clip_box(box: dict, width: int, height: int) -> dict:
    x1 = min(max(float(box["x1"]), 0.0), float(width))
    y1 = min(max(float(box["y1"]), 0.0), float(height))
    x2 = min(max(float(box["x2"]), 0.0), float(width))
    y2 = min(max(float(box["y2"]), 0.0), float(height))
    out = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
    if "conf" in box:
        out["conf"] = float(box["conf"])
    return out


def _pick_device() -> str | int:
    try:
        import torch
        if torch.cuda.is_available():
            return 0
    except ImportError:
        pass
    return "cpu"


def extract_tracks_from_result(result, img_w: int, img_h: int) -> list[tuple[int, float, float, tuple]]:
    out = []
    if result.boxes is None or len(result.boxes) == 0:
        return out
    boxes = result.boxes.xyxy.cpu().numpy()
    ids = result.boxes.id
    if ids is None:
        return out
    ids = ids.cpu().numpy().astype(int)
    cls_ids = result.boxes.cls.cpu().numpy().astype(int) if result.boxes.cls is not None else [0] * len(boxes)
    names = {}
    if hasattr(result, "names"):
        names = result.names or {}
    for i, box in enumerate(boxes):
        x1, y1, x2, y2 = box
        cx = (x1 + x2) / 2 / img_w
        cy = (y1 + y2) / 2 / img_h
        cls_id = int(cls_ids[i])
        cls_name = names.get(cls_id, "fish") if isinstance(names, dict) else "fish"
        out.append((
            int(ids[i]),
            float(cx),
            float(cy),
            (float(x1), float(y1), float(x2), float(y2)),
            cls_id,
            cls_name,
        ))
    return out


class VideoTracker:
    """Tracker incremental frame par frame (ByteTrack via Ultralytics)."""

    def __init__(
        self,
        model_path: str | None = None,  # ignore : le modele vient du registre
        conf: float = 0.25,
        tracker: str = "bytetrack.yaml",
    ):
        from fish_detect import tracking_model  # noqa: WPS433

        self._model = tracking_model()
        self._conf = conf
        self._tracker = tracker
        self._trajectories: dict[int, list[dict]] = {}
        self._unique_ids: set[int] = set()
        self._frame_tracks: dict[int, list] = {}

    @property
    def trajectories(self) -> dict[int, list[dict]]:
        return self._trajectories

    @property
    def unique_count(self) -> int:
        return len(self._unique_ids)

    def reset(self) -> None:
        self._trajectories.clear()
        self._unique_ids.clear()
        self._frame_tracks.clear()

    def process_frame(self, bgr: np.ndarray, frame_index: int) -> list[dict[str, Any]]:
        if bgr is None or bgr.size == 0:
            return []
        h, w = bgr.shape[:2]
        results = self._model.track(
            bgr,
            persist=True,
            tracker=self._tracker,
            conf=self._conf,
            verbose=False,
            device=_pick_device(),
        )
        if not results:
            return []
        tracks = extract_tracks_from_result(results[0], w, h)
        boxes: list[dict[str, Any]] = []
        for ext_id, cx, cy, bbox, cls_id, cls_name in tracks:
            self._unique_ids.add(ext_id)
            self._trajectories.setdefault(ext_id, []).append({
                "frame": frame_index,
                "cx": cx,
                "cy": cy,
            })
            boxes.append({
                "track_id": ext_id,
                "x1": bbox[0],
                "y1": bbox[1],
                "x2": bbox[2],
                "y2": bbox[3],
                "cx": cx,
                "cy": cy,
                "cls_id": cls_id,
                "cls_name": cls_name,
                "conf": 1.0,
            })
        self._frame_tracks[frame_index] = boxes
        return boxes

    def get_cached_boxes(self, frame_index: int) -> list[dict[str, Any]] | None:
        cached = self._frame_tracks.get(frame_index)
        if cached is None:
            return None
        return [dict(b) for b in cached]

    def get_trails_up_to_frame(
        self,
        frame_index: int,
        *,
        visible_only: bool = True,
        max_points: int = 80,
    ) -> dict[int, list[tuple[float, float]]]:
        """Centroïdes pixel (rectifié) — uniquement pistes visibles à frame_index."""
        current = self._frame_tracks.get(frame_index) or []
        visible_ids = {
            int(b["track_id"])
            for b in current
            if b.get("track_id") is not None
        }
        if visible_only and not visible_ids:
            return {}

        trails: dict[int, list[tuple[float, float]]] = {}
        for fidx in sorted(self._frame_tracks.keys()):
            if fidx > frame_index:
                break
            for box in self._frame_tracks[fidx]:
                tid = box.get("track_id")
                if tid is None:
                    continue
                tid = int(tid)
                if visible_only and tid not in visible_ids:
                    continue
                cx = (float(box["x1"]) + float(box["x2"])) * 0.5
                cy = (float(box["y1"]) + float(box["y2"])) * 0.5
                trails.setdefault(tid, []).append((cx, cy))
        if max_points > 0:
            for tid in trails:
                trails[tid] = trails[tid][-max_points:]
        return trails

    @property
    def cached_frame_count(self) -> int:
        return len(self._frame_tracks)


def track_video(
    source: str | int,
    *,
    model_path: str | None = None,
    max_frames: Optional[int] = None,
    on_frame: Optional[Callable[[int, np.ndarray, list[dict[str, Any]]], None]] = None,
) -> dict[str, Any]:
    """Traite une video complete et retourne trajectoires."""
    import cv2

    tracker = VideoTracker(model_path=model_path)
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {source}")

    frame_idx = 0
    while cap.isOpened():
        ok, frame = cap.read()
        if not ok:
            break
        if max_frames and frame_idx >= max_frames:
            break
        boxes = tracker.process_frame(frame, frame_idx)
        if on_frame:
            on_frame(frame_idx, frame, boxes)
        frame_idx += 1
    cap.release()
    return {
        "frames": frame_idx,
        "unique_tracks": tracker.unique_count,
        "trajectories": {str(k): v for k, v in tracker.trajectories.items()},
    }
