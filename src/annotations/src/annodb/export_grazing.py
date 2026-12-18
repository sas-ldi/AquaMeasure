"""Jeu broutage : la base de données qui entraîne un détecteur de broutage (D19).

Un paquet d'un geste, pour une ou plusieurs sessions :

- `suivi/<jeu>/` : le jeu de suivi du noyau (`export_dataset`, format MOT) :
  COCO-VID, MOT, images de chaque piste, images d'événement, découpage scellé ;
- `segments.jsonl` et `segments.csv` : un exemple par ligne, rattaché à sa
  piste et à ses images. Positifs : chaque broutage (durée), chaque bouchée
  (instant), chaque type personnalisé. Négatifs : des tronçons de piste sans
  aucun événement, en nombre comparable, tirés avec une graine fixe ;
- `pistes.csv` : chaque piste avec son poisson, son espèce et sa longueur ;
- `hors_jeu.csv` : chaque événement qui n'a pas pu entrer, avec sa raison ;
- `bilan_broutage.json` : les comptes, le découpage et ses contrôles ;
- `extraits/<segment_id>.mp4` : la vidéo brute de chaque exemple positif, sur
  sa fenêtre (`extrait_debut` → `extrait_fin`), rien dessiné dessus. Chaque
  exemple porte aussi la vitesse du centre de son cadre (px/s, longueurs de
  corps par seconde, et mm/s approchée quand le poisson est mesuré ou sa
  distance aux caméras connue).

Trois règles
------------
1. **Rien de faux en silence.** Un instant posé sur la fiche d'un poisson, ou un
   ancien drapeau, n'entre que s'il est rattaché à la piste **du même poisson**
   et que cette piste couvre l'image ; sinon il est listé à part. Une
   présomption automatique n'est jamais apprise comme vérité.
2. **Découpage sans fuite.** Une piste entière, avec ses positifs et ses
   négatifs, va dans un seul sous-ensemble ; deux images d'une même prise
   rangées dans deux sous-ensembles sont séparées de plus de
   `NEIGHBOUR_GUARD_S` (contrôle écrit, bloquant). La validation et le test
   reçoivent chacun des exemples dès qu'il y a assez de groupes qui en portent.
3. **Zéro exemple est un échec**, dit avec ce qui manque ; aucun dossier ne reste.
"""

from __future__ import annotations

import csv
import json
import math
import random
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import export_behavior, export_core
from . import sessions as sessions_mod
from .event_types import is_point_scope
from .export_media import ExportExclusions, ExportFrame, materialize_frame_image
from .export_tracking import COCO_VID_NAME
from .fish_events import summary_line
from .identification import resolve_track_taxa
from .measurement_doubt import csv_doubt_values
from .models import EventType, MediaAsset, SpatialAnnotation, TaxonNode, Track, TrackSample
from .rectify import IMAGE_SPACE_RAW

# ── Noms et règles du paquet ──────────────────────────────────────────────

FORMAT_GRAZING = "grazing"
TRACKING_DIR = "suivi"
SEGMENTS_JSONL = "segments.jsonl"
SEGMENTS_CSV = "segments.csv"
TRACKS_CSV = "pistes.csv"
OUTSIDE_CSV = "hors_jeu.csv"
REPORT_NAME = "bilan_broutage.json"
REPLAY_NAME = ".decoupage_broutage.json"
SCHEMA = "aquameasure.grazing_segments.v1"

NEGATIVE_LABEL = "sans_evenement"
NEGATIVE_LABEL_TEXT = "Aucun événement"
KIND_POSITIVE = "positif"
KIND_NEGATIVE = "negatif"

# Fenêtre d'un instant (bouchée) : un modèle d'action lit un court extrait,
# pas une image ; l'instant reste écrit tel quel à côté.
POINT_WINDOW_S = 1.0
# Un négatif reste à cette distance de tout événement, quel qu'il soit.
NEGATIVE_MARGIN_S = 1.0
# Longueur maximale d'un négatif (la médiane des positifs sinon).
NEGATIVE_WINDOW_MAX_S = 10.0
# Écart minimal entre deux images d'une prise rangées dans deux sous-ensembles.
NEIGHBOUR_GUARD_S = 1.0
# En dessous, la piste ne montre pas assez de mouvement pour un exemple.
MIN_TRACK_S = 0.5
# Trou de suivi au-delà duquel une piste est coupée en morceaux (même règle
# que l'interpolation des boîtes de l'export comportement).
MAX_SAMPLE_GAP_S = export_behavior.DEFAULT_AVA_MAX_GAP_S
# Images de chaque exemple, réparties sur toute sa durée : une par seconde par
# défaut (réglable), et jamais moins de huit, pour qu'une bouchée d'une
# seconde montre le mouvement. Plafonné au nombre d'images de l'extrait.
DEFAULT_IMAGES_PER_SECOND = 1.0
MIN_IMAGES_PER_EXAMPLE = 8
EXTRACTS_DIR = "extraits"
# Extraits vidéo (07/12/2026) : un MP4 par positif, image brute ; les négatifs
# n'en ont pas par défaut, pour garder un paquet léger.
CLIP_SUFFIX = ".mp4"
CLIP_FOURCC = "mp4v"
CLIP_NEGATIVES = False
# Causes d'un extrait non écrit, dites dans le bilan et le LISEZ-MOI.
CLIP_MISSING = "vidéo introuvable"
CLIP_UNREADABLE = "vidéo illisible"
CLIP_NO_CODEC = "codec absent"
# Après un saut qui ne tombe pas sur l'image visée (vidéo à images clés
# espacées), on repart de cette durée avant et on lit en avançant.
CLIP_SEEK_BACK_S = 10.0
# Origine du cadre d'une image d'exemple (champ `origine`).
ORIGIN_TRACKED = "suivi"
ORIGIN_INTERPOLATED = "interpole"
# « Assez de données » : un groupe porteur d'exemples par sous-ensemble.
MIN_POSITIVE_GROUPS = len(export_core.SPLIT_NAMES)

SPLIT_LABELS = {"train": "entraînement", "val": "validation", "test": "test"}

# Pourquoi un événement n'entre pas dans le jeu : clé écrite dans
# `hors_jeu.csv`, phrase dite dans le LISEZ-MOI et la fenêtre de fin.
REASON_NO_TRACK = "poisson_sans_piste"
REASON_NOT_COVERING = "piste_ne_couvre_pas_l_image"
REASON_VIDEO_MISSING = "video_absente"
REASON_TRACK_TOO_SHORT = "piste_trop_courte"
REASON_OUTSIDE_TRACK = "hors_des_images_suivies"
REASON_NOT_MANUAL = "presomption_automatique"
REASON_DATE_UNKNOWN = "date_inconnue"
REASON_NO_IMAGE = "images_non_ecrites"
REASON_DUPLICATE = "doublon_de_la_piste"
# Durée suivie en partie seulement : la part suivie est dans le jeu (un
# exemple par tronçon), la part non suivie est listée et comptée à part.
REASON_PARTIAL = "partiellement_suivi"
REASON_TEXT = {
    REASON_NO_TRACK: "poisson sans piste",
    REASON_NOT_COVERING: "piste du poisson hors de l'image",
    REASON_VIDEO_MISSING: "vidéo absente",
    REASON_TRACK_TOO_SHORT: "piste trop courte",
    REASON_OUTSIDE_TRACK: "hors des images suivies",
    REASON_NOT_MANUAL: "présomption automatique",
    REASON_DATE_UNKNOWN: "date inconnue",
    REASON_NO_IMAGE: "images illisibles",
    REASON_DUPLICATE: "doublon déjà sur la piste",
    REASON_PARTIAL: "suivi en partie",
}
# Pas une perte entière : le même événement est déjà dans le jeu (doublon),
# ou sa part suivie y est (suivi en partie, compté à part en secondes).
NOT_A_LOSS = {REASON_DUPLICATE, REASON_PARTIAL}
# L'étiquette qui fait l'objet du jeu : servie la première au découpage.
PRIMARY_LABEL = "grazing"

SEGMENT_CSV_FIELDS = (
    "segment_id", "type", "etiquette", "libelle", "portee", "sous_ensemble",
    "session", "prise", "camera", "video", "piste", "piste_db", "poisson_id",
    "espece", "longueur_mm", "image_debut", "image_fin", "extrait_debut", "extrait_fin",
    "duree_s", "troncon", "troncons", "chevauche", "nb_images", "premiere_image",
    "derniere_image", "provenance", "evenement_id",
    "vitesse_px_s_moyenne", "vitesse_px_s_max", "longueur_px",
    "vitesse_lc_s_moyenne", "vitesse_lc_s_max", "distance_cameras_mm",
    "vitesse_mm_s_approx_moyenne", "vitesse_mm_s_approx_max", "source_vitesse_mm",
    "extrait_video",
)
SPEED_FIELDS = ("vitesse_px_s_moyenne", "vitesse_px_s_max", "longueur_px",
                "vitesse_lc_s_moyenne", "vitesse_lc_s_max", "distance_cameras_mm",
                "vitesse_mm_s_approx_moyenne", "vitesse_mm_s_approx_max", "source_vitesse_mm")
# D'où vient la vitesse en mm/s (`source_vitesse_mm`) ; vide : pas de mm/s.
SPEED_MM_FROM_LENGTH = "longueur_mesuree"
SPEED_MM_FROM_DEPTH = "profondeur"
TRACK_CSV_FIELDS = (
    "piste", "piste_db", "piste_externe", "poisson_id", "espece", "longueur_mm",
    "session", "prise", "camera", "video", "premiere_image", "derniere_image",
    "nb_images", "sous_ensemble", "positifs", "negatifs", "dans_le_jeu", "raison",
)
OUTSIDE_CSV_FIELDS = (
    "evenement_id", "etiquette", "libelle", "raison", "explication", "session", "video",
    "image_debut", "image_fin", "poisson_id", "piste_db", "provenance",
    "secondes_suivies", "secondes_totales",
)


class GrazingExportError(ValueError):
    """Aucun exemple : le jeu serait vide. Le message dit pourquoi."""


@dataclass
class TrackInfo:
    track: Track
    media: Optional[MediaAsset]
    frames: List[int]
    fps: float
    available: bool
    fish_id: str = ""
    species: str = ""
    length_mm: Optional[float] = None
    session_name: str = ""
    take: int = 0
    camera: str = ""
    video: str = ""
    reason: str = ""

    @property
    def eligible(self) -> bool:
        return not self.reason


@dataclass
class GrazingPlan:
    tracks: Dict[str, TrackInfo]
    positives: List[Dict[str, Any]]
    negatives: List[Dict[str, Any]]
    outside: List[Dict[str, Any]]
    negative_window_s: float
    candidate_negatives: int
    labels: Dict[str, str]
    extras: Dict[str, Any] = field(default_factory=dict)


# ── Règles partagées ──────────────────────────────────────────────────────


def frames_for(seconds: float, fps: float) -> int:
    return max(1, int(round(float(seconds) * float(fps))))


def _fps(media: Optional[MediaAsset]) -> float:
    return float(media.fps) if media is not None and media.fps else export_core.GUARD_FALLBACK_FPS


def _runs(frames: Sequence[int], max_gap: int) -> List[Tuple[int, int]]:
    """Morceaux suivis d'une piste : un trou plus large que `max_gap` coupe."""
    out: List[Tuple[int, int]] = []
    for frame in frames:
        if out and frame - out[-1][1] <= max_gap:
            out[-1] = (out[-1][0], frame)
        else:
            out.append((frame, frame))
    return out


def _subtract(span: Tuple[int, int], blocked: Sequence[Tuple[int, int]]) -> List[Tuple[int, int]]:
    pieces = [span]
    for low, high in blocked:
        nxt = []
        for start, end in pieces:
            if high < start or low > end:
                nxt.append((start, end))
                continue
            if low > start:
                nxt.append((start, low - 1))
            if high < end:
                nxt.append((high + 1, end))
        pieces = nxt
    return pieces


def overlaps(a: Tuple[int, int], b: Tuple[int, int]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


# ── Préparation : pistes, positifs, hors jeu, négatifs ────────────────────


def _labels(db: Session) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Libellé et portée de chaque type, dans l'ordre du catalogue."""
    labels, scopes = {}, {}
    for kind in db.scalars(select(EventType).order_by(EventType.sort_order, EventType.key)):
        labels[kind.key] = kind.label
        scopes[kind.key] = kind.scope
    return labels, scopes


def _track_infos(
    db: Session, media_ids: Sequence[str], available: set,
) -> Dict[str, TrackInfo]:
    tracks = list(db.scalars(select(Track).where(Track.media_id.in_(list(media_ids)))))
    by_track: Dict[str, List[int]] = defaultdict(list)
    if tracks:
        for track_id, frame in db.execute(
            select(TrackSample.track_id, TrackSample.frame_index)
            .where(TrackSample.track_id.in_([t.id for t in tracks]))
        ):
            by_track[track_id].append(int(frame))
    taxa = resolve_track_taxa(db, tracks)
    names = {t.id: t.scientific_name for t in db.scalars(select(TaxonNode))}
    fish: Dict[str, List[str]] = defaultdict(list)
    lengths: Dict[str, List[float]] = defaultdict(list)
    for ann in db.scalars(select(SpatialAnnotation).where(
        SpatialAnnotation.track_id.in_([t.id for t in tracks])
    )) if tracks else []:
        fish[ann.track_id].append(ann.id)
        # Même règle que le bilan : une longueur douteuse (gardée ou non malgré
        # le doute) ne nourrit ni longueur_mm ni la vitesse en mm/s.
        if ann.measurement_mm and csv_doubt_values(
            ann.measurement_mm, ann.geometry_json
        ).get("measurement_doubtful") != 1:
            lengths[ann.track_id].append(float(ann.measurement_mm))
    out: Dict[str, TrackInfo] = {}
    for track in tracks:
        media = db.get(MediaAsset, track.media_id)
        frames = sorted(set(by_track.get(track.id, [])))
        pair = sessions_mod.pair_for_media(db, track.media_id)
        capture = sessions_mod.find_session_for_media(db, track.media_id)
        info = TrackInfo(
            track=track, media=media, frames=frames, fps=_fps(media),
            available=track.media_id in available,
            fish_id=sorted(fish.get(track.id, []))[0] if fish.get(track.id) else "",
            species=names.get(taxa.get(track.id) or "", "") or "",
            length_mm=round(median(lengths[track.id]), 1) if lengths.get(track.id) else None,
            session_name=capture.name if capture is not None else "",
            take=int(getattr(pair, "position", 0) or 0) + 1 if pair is not None else 0,
            camera=("gauche" if pair is not None and pair.left_media_id == track.media_id
                    else "droite" if pair is not None else ""),
            video=Path(media.rel_path).name if media is not None and media.rel_path else "",
        )
        if not info.available:
            info.reason = REASON_VIDEO_MISSING
        elif len(frames) < 2 or frames[-1] - frames[0] + 1 < frames_for(MIN_TRACK_S, info.fps):
            info.reason = REASON_TRACK_TOO_SHORT
        out[track.id] = info
    return out


def _outside_row(event: Dict[str, Any], reason: str, labels: Dict[str, str],
                 track_id: str = "") -> Dict[str, Any]:
    return {
        "evenement_id": event.get("event_id") or event.get("id") or "",
        "etiquette": event.get("event_type") or "",
        "libelle": labels.get(event.get("event_type") or "", event.get("event_type") or ""),
        "raison": reason,
        "explication": REASON_TEXT.get(reason, reason),
        "session": event.get("session_name") or "",
        "video": event.get("media_name") or "",
        "image_debut": event.get("frame_start"),
        "image_fin": event.get("frame_end"),
        "poisson_id": event.get("annotation_id") or "",
        "piste_db": track_id or event.get("track_id") or "",
        "provenance": event.get("origin") or "",
    }


def _undated_event(db: Session, event_id: str) -> Tuple[str, str, str]:
    """(type, piste, poisson) d'un événement que la synchro ne sait plus dater.

    Trois origines, trois tables : `temporal_events` (sur une piste),
    `fish_events` (sur un poisson) et les anciens drapeaux
    (`flag:<poisson>:<type>`). Vides quand la ligne est introuvable.
    """
    from .fish_events import FishEvent
    from .models import TemporalEvent

    if event_id.startswith("flag:"):
        _prefix, fish_id, key = (event_id.split(":", 2) + ["", ""])[:3]
        ann = db.get(SpatialAnnotation, fish_id)
        return key, (ann.track_id or "") if ann is not None else "", fish_id
    row = db.get(TemporalEvent, event_id)
    if row is not None:
        return row.event_type or "", row.track_id or "", ""
    fish = db.get(FishEvent, event_id)
    if fish is not None:
        ann = db.get(SpatialAnnotation, fish.spatial_annotation_id)
        return fish.event_type or "", (ann.track_id or "") if ann is not None else "", fish.spatial_annotation_id
    return "", "", ""


def plan_segments(
    db: Session,
    media_ids: Sequence[str],
    missing_media_ids: Sequence[str] = (),
    *,
    seed: int = export_core.DEFAULT_SEED,
) -> GrazingPlan:
    """Positifs, négatifs et hors jeu, lus dans la base (sans image).

    `media_ids` : vidéos accessibles ; `missing_media_ids` : vidéos absentes,
    lues seulement pour compter ce qu'elles portent.
    """
    available = {str(m) for m in media_ids if m}
    every = sorted(available | {str(m) for m in missing_media_ids if m})
    labels, scopes = _labels(db)
    if not every:
        return GrazingPlan({}, [], [], [], POINT_WINDOW_S, 0, labels)
    tracks = _track_infos(db, every, available)
    exclusions = ExportExclusions()
    events, media_by_id, _tracks = export_behavior.collect_events(
        db, None, media_ids=every, exclusions=exclusions,
    )
    outside: List[Dict[str, Any]] = []
    # Événement qu'on ne sait plus dater : compté, jamais placé au hasard, et
    # aucun négatif sur toute la piste de son poisson (sur toute sa vidéo
    # quand le poisson n'a pas de piste) : il a peut-être lieu n'importe où.
    wanted = set(every)
    undated_tracks: set = set()
    undated_media: set = set()
    for row in exclusions.rows():
        if row["reason"] != export_behavior.REASON_EVENT_OFFSET or row.get("media_id") not in wanted:
            continue
        media = media_by_id.get(row["media_id"])
        key, track_id, fish_id = _undated_event(db, str(row.get("annotation_id") or ""))
        if track_id and track_id in tracks:
            undated_tracks.add(track_id)
        else:
            undated_media.add(row["media_id"])
        outside.append(_outside_row({
            "event_id": row.get("annotation_id"), "event_type": key,
            "frame_start": row.get("frame_index"), "annotation_id": fish_id,
            "media_name": Path(media.rel_path).name if media is not None and media.rel_path else "",
        }, REASON_DATE_UNKNOWN, labels, track_id))

    # 1. Chaque événement retrouve sa piste, ou sa raison d'être à part.
    attached: List[Tuple[Dict[str, Any], TrackInfo]] = []
    unattached_by_media: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    seen_on_track = set()
    for event in sorted(events, key=lambda e: (e["origin"] != export_behavior.ORIGIN_TRACK,
                                               int(e["frame_start"]), str(e["event_id"]))):
        start, end = int(event["frame_start"]), int(event["frame_end"])
        if event["origin"] == export_behavior.ORIGIN_TRACK:
            info = tracks.get(event["track_id"])
        else:
            info = tracks.get(event.get("fish_track_id") or "")
            if info is None:
                outside.append(_outside_row(event, REASON_NO_TRACK, labels))
                unattached_by_media[event["media_id"]].append((start, end))
                continue
            if not (int(info.track.first_frame or 0) <= start and end <= int(info.track.last_frame or 0)):
                outside.append(_outside_row(event, REASON_NOT_COVERING, labels, info.track.id))
                unattached_by_media[event["media_id"]].append((start, end))
                continue
        if info is None:
            continue
        key = (info.track.id, event["event_type"], start, end)
        if key in seen_on_track:
            outside.append(_outside_row(event, REASON_DUPLICATE, labels, info.track.id))
            continue
        seen_on_track.add(key)
        attached.append((event, info))

    # 2. Positifs : un exemple par événement pointé, sur une piste utilisable.
    positives: List[Dict[str, Any]] = []
    blocked: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    for event, info in attached:
        start, end = int(event["frame_start"]), int(event["frame_end"])
        margin = frames_for(NEGATIVE_MARGIN_S, info.fps)
        blocked[info.track.id].append((start - margin, end + margin))
        if not info.eligible:
            outside.append(_outside_row(event, info.reason, labels, info.track.id))
            continue
        if event.get("source") != export_behavior.SOURCE_MANUAL:
            outside.append(_outside_row(event, REASON_NOT_MANUAL, labels, info.track.id))
            continue
        point = is_point_scope(scopes.get(event["event_type"], "")) or start == end
        # Même règle que les négatifs : un exemple ne tient que sur un tronçon
        # suivi sans trou de plus de MAX_SAMPLE_GAP_S ; jamais de cadre
        # interpolé au-delà (il glisserait en ligne droite, souvent sur l'eau).
        runs = _runs(info.frames, frames_for(MAX_SAMPLE_GAP_S, info.fps))
        if point:
            run = next((r for r in runs if r[0] <= start <= r[1]), None)
            half = frames_for(POINT_WINDOW_S, info.fps) // 2
            pieces = [(max(run[0], start - half), min(run[1], end + half))] if run else []
        else:
            shortest = min(frames_for(MIN_TRACK_S, info.fps), end - start + 1)
            pieces = [(max(r[0], start), min(r[1], end)) for r in runs if r[0] <= end and start <= r[1]]
            pieces = [p for p in pieces if p[1] - p[0] + 1 >= shortest]
        if not pieces:
            outside.append(_outside_row(event, REASON_OUTSIDE_TRACK, labels, info.track.id))
            continue
        label = labels.get(event["event_type"], event["event_type"])
        if not point:
            covered = sum(high - low + 1 for low, high in pieces)
            length = end - start + 1
            if covered < length:
                row = _outside_row(event, REASON_PARTIAL, labels, info.track.id)
                row["explication"] = (
                    f"{label.lower()} partiellement suivi : {_s(covered / info.fps)} suivies "
                    f"sur {_s(length / info.fps)}"
                )
                row["secondes_suivies"] = round(covered / info.fps, 2)
                row["secondes_totales"] = round(length / info.fps, 2)
                outside.append(row)
        for index, piece in enumerate(pieces, start=1):
            segment = _segment(
                info, KIND_POSITIVE, event["event_type"], label,
                "instant" if point else "duree", start, end, piece,
                origin=event["origin"], event_id=str(event["event_id"]),
                truncated=(not point and (piece[0] > start or piece[1] < end)),
            )
            segment["troncon"] = index
            segment["troncons"] = len(pieces)
            positives.append(segment)

    # 3. Négatifs : tronçons suivis sans aucun événement, ni sur la piste ni
    # posé sans piste sur la même vidéo (ce pouvait être ce poisson).
    durations = [(p["extrait_fin"] - p["extrait_debut"] + 1) / tracks[p["piste_db"]].fps for p in positives]
    window_s = min(NEGATIVE_WINDOW_MAX_S, max(POINT_WINDOW_S, median(durations))) if durations else POINT_WINDOW_S
    candidates: List[Tuple[TrackInfo, Tuple[int, int]]] = []
    for track_id in sorted(tracks, key=lambda t: (tracks[t].track.media_id,
                                                  tracks[t].track.external_track_id, t)):
        info = tracks[track_id]
        if not info.eligible or track_id in undated_tracks or info.track.media_id in undated_media:
            continue
        margin = frames_for(NEGATIVE_MARGIN_S, info.fps)
        zones = list(blocked.get(track_id, []))
        zones += [(s - margin, e + margin) for s, e in unattached_by_media.get(info.track.media_id, [])]
        width = frames_for(window_s, info.fps)
        max_gap = frames_for(MAX_SAMPLE_GAP_S, info.fps)
        for run in _runs(info.frames, max_gap):
            for low, high in _subtract(run, sorted(zones)):
                start = low
                while start + width - 1 <= high:
                    window = (start, start + width - 1)
                    if bisect_right(info.frames, window[1]) - bisect_left(info.frames, window[0]):
                        candidates.append((info, window))
                    start += width
    rng = random.Random(seed)
    wanted = min(len(candidates), len(positives))
    chosen = sorted(rng.sample(range(len(candidates)), wanted)) if wanted else []
    negatives = [
        _segment(info, KIND_NEGATIVE, NEGATIVE_LABEL, NEGATIVE_LABEL_TEXT, "duree",
                 window[0], window[1], window)
        for info, window in (candidates[i] for i in chosen)
    ]
    for index, row in enumerate(negatives, start=1):
        row["segment_id"] = f"neg-{index:05d}"
    for index, row in enumerate(positives, start=1):
        row["segment_id"] = f"pos-{index:05d}"
    return GrazingPlan(
        tracks=tracks, positives=positives, negatives=negatives, outside=outside,
        negative_window_s=round(window_s, 3), candidate_negatives=len(candidates), labels=labels,
    )


def _segment(info: TrackInfo, kind: str, label: str, label_text: str, scope: str,
             start: int, end: int, clip: Tuple[int, int], *, origin: str = "",
             event_id: str = "", truncated: bool = False) -> Dict[str, Any]:
    return {
        "segment_id": "",
        "type": kind,
        "etiquette": label,
        "libelle": label_text,
        "portee": scope,
        "sous_ensemble": "",
        "session": info.session_name,
        "prise": info.take,
        "camera": info.camera,
        "video": info.video,
        "media_id": info.track.media_id,
        "piste": None,
        "piste_db": info.track.id,
        "piste_externe": info.track.external_track_id,
        "poisson_id": info.fish_id,
        "espece": info.species,
        "longueur_mm": info.length_mm,
        "image_debut": int(start),
        "image_fin": int(end),
        "extrait_debut": int(clip[0]),
        "extrait_fin": int(clip[1]),
        "duree_s": round((clip[1] - clip[0] + 1) / info.fps, 3),
        "fps": info.fps,
        "tronque": bool(truncated),
        "troncon": 1,
        "troncons": 1,
        # Autres exemples de la même piste qui recouvrent celui-ci (un même
        # moment peut porter plusieurs étiquettes : broutage et bouchée).
        "chevauche": [],
        "provenance": origin,
        "evenement_id": event_id,
    }


# ── Découpage : groupes du noyau, exemples répartis ──────────────────────


def assign_groups(stats: Dict[str, Dict[str, int]], ratios: Dict[str, float],
                  seed: int) -> Dict[str, str]:
    """Sous-ensemble de chaque groupe ; chaque groupe reste entier.

    Stratifié par étiquette, le broutage d'abord (`PRIMARY_LABEL`), puis les
    étiquettes portées par le moins de groupes : pour chacune, entraînement,
    validation et test reçoivent un groupe qui la porte (le plus petit pour
    validation et test) dès qu'il reste des groupes libres pour le faire ;
    l'entraînement passe d'abord quand il y en a moins de
    `MIN_POSITIVE_GROUPS`. Puis les autres groupes à exemples là où il manque
    le plus d'exemples, puis les groupes sans exemple selon leurs images.
    `stats[g]["labels"]` : exemples par étiquette. Ordre tiré avec la
    graine : même base, même découpage.
    """
    names = export_core.SPLIT_NAMES
    order = sorted(stats)
    random.Random(seed).shuffle(order)
    rank = {group: index for index, group in enumerate(order)}
    out: Dict[str, str] = {}
    labels_of = {g: Counter(stats[g].get("labels") or {}) for g in order}
    every_label = sorted({label for c in labels_of.values() for label in c},
                         key=lambda l: (l != PRIMARY_LABEL,
                                        sum(1 for c in labels_of.values() if c[l]), l))
    for label in every_label:
        carriers = [g for g in order if labels_of[g][label]]
        wanted = ((export_core.SPLIT_TRAIN, export_core.SPLIT_VAL, export_core.SPLIT_TEST)
                  if len(carriers) >= MIN_POSITIVE_GROUPS
                  else (export_core.SPLIT_TRAIN, export_core.SPLIT_VAL, export_core.SPLIT_TEST)[:len(carriers)])
        for split in wanted:
            if any(out.get(g) == split for g in carriers):
                continue
            free = [g for g in carriers if g not in out]
            if not free:
                break
            # Le plus gros groupe pour l'entraînement, le plus petit ailleurs.
            pick = sorted(free, key=lambda g: (labels_of[g][label], rank[g]))
            out[pick[-1] if split == export_core.SPLIT_TRAIN else pick[0]] = split
    rest = [g for g in order if stats[g]["positives"] and g not in out]
    total_pos = sum(stats[g]["positives"] for g in order) or 1
    taken_pos = Counter({name: 0 for name in names})
    for group, split in out.items():
        taken_pos[split] += stats[group]["positives"]
    for group in sorted(rest, key=lambda g: (-stats[g]["positives"], rank[g])):
        best = max(names, key=lambda s: (ratios[s] * total_pos - taken_pos[s], -names.index(s)))
        out[group] = best
        taken_pos[best] += stats[group]["positives"]
    total_img = sum(stats[g]["images"] for g in order) or 1
    taken_img = Counter({name: 0 for name in names})
    for group, split in out.items():
        taken_img[split] += stats[group]["images"]
    for group in sorted((g for g in order if g not in out), key=lambda g: (-stats[g]["images"], rank[g])):
        best = max(names, key=lambda s: (ratios[s] * total_img - taken_img[s], -names.index(s)))
        out[group] = best
        taken_img[best] += stats[group]["images"]
    return out


def _group_of_track(info: TrackInfo, group_of_frame: Dict[str, str]) -> str:
    groups = {group_of_frame.get(f"{info.track.media_id}_{frame}") for frame in info.frames}
    groups.discard(None)
    if len(groups) != 1:
        raise export_core.ExportIntegrityError(
            f"La piste {info.track.id} tombe dans {len(groups)} groupes de découpage : "
            "une piste ne doit jamais être coupée"
        )
    return next(iter(groups))


def choose_split(db: Session, plan: GrazingPlan, inputs: export_core.TrackingPlanInputs,
                 ratios: Dict[str, float], seed: int) -> Dict[str, Any]:
    """Grain (session, prise, blocs) et sous-ensemble de chaque groupe."""
    segments = plan.positives + plan.negatives
    tried = []
    best = None
    for grain in export_core.auto_grains(db, inputs.planned_frames):
        group_of_frame, _info = export_core.groups_for_grain(
            db, inputs.planned_frames, grain, strict_grouping=None,
            spans_by_media=inputs.spans_by_media,
        )
        stats: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {"images": 0, "positives": 0, "negatives": 0, "labels": Counter()})
        for frame in inputs.frames:
            stats[group_of_frame[frame.key]]["images"] += 1
        for frame in inputs.planned_frames:
            stats[group_of_frame[frame.key]]
        track_group = {}
        for segment in segments:
            info = plan.tracks[segment["piste_db"]]
            if info.track.id not in track_group:
                track_group[info.track.id] = _group_of_track(info, group_of_frame)
            group = stats[track_group[info.track.id]]
            if segment["type"] == KIND_POSITIVE:
                group["positives"] += 1
                group["labels"][segment["etiquette"]] += 1
            else:
                group["negatives"] += 1
        groups = assign_groups(dict(stats), ratios, seed)
        per_split = {name: {"groups": 0, "images": 0, "positives": 0, "negatives": 0, "labels": Counter()}
                     for name in export_core.SPLIT_NAMES}
        for group, split in groups.items():
            per_split[split]["groups"] += 1
            for key in ("images", "positives", "negatives"):
                per_split[split][key] += stats[group][key]
            per_split[split]["labels"].update(stats[group]["labels"])
        labels = sorted({l for s in per_split.values() for l in s["labels"]})
        # Le broutage dans chaque sous-ensemble d'abord, puis chaque étiquette,
        # puis des exemples et des images partout.
        score = (sum(1 for s in per_split.values() if s["labels"][PRIMARY_LABEL]),
                 sum(1 for s in per_split.values() for l in labels if s["labels"][l]),
                 sum(1 for s in per_split.values() if s["positives"]),
                 sum(1 for s in per_split.values() if s["images"]))
        carriers = {l: sum(1 for g in stats.values() if g["labels"][l]) for l in labels}
        entry = {"grain": grain, "group_count": len(groups),
                 "groups_with_examples": sum(1 for g in stats.values() if g["positives"]),
                 "groups_per_label": carriers,
                 "planned": {name: {**s, "labels": dict(s["labels"])} for name, s in per_split.items()},
                 "all_splits_have_examples": score[2] == len(per_split)}
        tried.append(entry)
        if best is None or score > best[0]:
            best = (score, grain, groups, entry)
        full = len(per_split)
        if score[1] == full * len(labels) and score[3] == full:
            break
    _score, grain, groups, entry = best
    return {"grain": grain, "groups": groups, "planned": entry["planned"], "tried": tried,
            "groups_per_label": entry["groups_per_label"],
            "seed": int(seed), "ratios": dict(ratios)}


# ── Contrôles après écriture ─────────────────────────────────────────────


def neighbour_leaks(db: Session, images: Sequence[Dict[str, Any]],
                    guard_by_media: Dict[str, int]) -> List[Dict[str, Any]]:
    """Paires d'images d'une même prise, de deux sous-ensembles, trop proches."""
    by_take: Dict[str, List[Tuple[int, str, str]]] = defaultdict(list)
    cache: Dict[str, str] = {}
    for image in images:
        media_id = image["media_id"]
        if media_id not in cache:
            pair = sessions_mod.pair_for_media(db, media_id)
            cache[media_id] = f"take:{pair.id}" if pair is not None else f"media:{media_id}"
        by_take[cache[media_id]].append((int(image["frame_index"]), image["split"], media_id))
    leaks = []
    for take, rows in by_take.items():
        rows.sort()
        last_of: Dict[str, int] = {}
        for frame, split, media_id in rows:
            guard = guard_by_media.get(media_id, 0)
            for other, other_frame in last_of.items():
                if other != split and frame - other_frame <= guard:
                    leaks.append({"prise": take, "image": frame, "voisine": other_frame,
                                  "sous_ensembles": sorted((split, other))})
            last_of[split] = frame
    return leaks


# ── Paquet complet ───────────────────────────────────────────────────────


def sample_frames(start: int, end: int, fps: float, images_per_second: float) -> List[int]:
    """Images d'un exemple, réparties régulièrement de `start` à `end` inclus.

    `ceil(durée × images_per_second)` images, au moins `MIN_IMAGES_PER_EXAMPLE`,
    au plus une par image de la vidéo ; la première et la dernière toujours.
    """
    length = int(end) - int(start) + 1
    if length <= 1:
        return [int(start)]
    wanted = math.ceil(length / float(fps) * float(images_per_second))
    count = min(length, max(MIN_IMAGES_PER_EXAMPLE, wanted))
    step = (length - 1) / (count - 1)
    return sorted({int(start) + int(round(i * step)) for i in range(count)})


def estimate_extract_frames(db: Session, media_ids: Sequence[str],
                            images_per_second: float) -> Dict[str, int]:
    """Images d'exemple au plus, par vidéo, pour estimer la place (`extraits/`).

    Chaque événement d'une piste donne `sample_frames` images (un instant, une
    fenêtre de `POINT_WINDOW_S`), autant pour les négatifs : majorant, car une
    image de piste n'est pas extraite une seconde fois.
    """
    from .models import TemporalEvent

    out: Counter = Counter()
    wanted = [str(m) for m in media_ids if m]
    if not wanted:
        return {}
    fps_of = {m.id: _fps(m) for m in db.scalars(select(MediaAsset).where(MediaAsset.id.in_(wanted)))}
    for event, media_id in db.execute(
        select(TemporalEvent, Track.media_id).join(Track, TemporalEvent.track_id == Track.id)
        .where(Track.media_id.in_(wanted))
    ).all():
        fps = fps_of.get(media_id, export_core.GUARD_FALLBACK_FPS)
        start, end = sorted((int(event.frame_start), int(event.frame_end)))
        if start == end:
            half = frames_for(POINT_WINDOW_S, fps) // 2
            start, end = start - half, end + half
        out[media_id] += 2 * len(sample_frames(start, end, fps, images_per_second))
        # Extrait vidéo du positif : compté comme autant d'images (majorant,
        # une image de MP4 pèse bien moins qu'un JPEG).
        out[media_id] += end - start + 1
    return dict(out)


# ── Vitesse du poisson ─────────────────────────────────────────────────────


def _centre(bbox: Sequence[float]) -> Tuple[float, float]:
    x, y, w, h = (float(v) for v in bbox)
    return x + w / 2.0, y + h / 2.0


def centre_speed_px_s(boxes: Dict[int, Sequence[float]], start: int, end: int,
                      fps: float, max_gap: int) -> Optional[Dict[str, float]]:
    """Vitesse du centre du cadre [x, y, largeur, hauteur], en pixels par seconde.

    Sur les images suivies de `start` à `end` inclus, d'une image suivie à la
    suivante : distance du centre divisée par le temps (écart d'images / fps).
    Un trou de plus de `max_gap` images n'est pas franchi. Moyenne : chemin
    total sur temps total ; maximum : le plus rapide de ces pas. None s'il n'y
    a aucun pas.
    """
    frames = sorted(f for f in boxes if int(start) <= f <= int(end))
    path = seconds = 0.0
    peak = 0.0
    for a, b in zip(frames, frames[1:]):
        gap = b - a
        if gap <= 0 or gap > max_gap:
            continue
        (xa, ya), (xb, yb) = _centre(boxes[a]), _centre(boxes[b])
        step = math.hypot(xb - xa, yb - ya)
        dt = gap / float(fps)
        path += step
        seconds += dt
        peak = max(peak, step / dt)
    if seconds <= 0:
        return None
    return {"mean": path / seconds, "max": peak}


def body_length_px(boxes: Dict[int, Sequence[float]], start: int, end: int) -> Optional[float]:
    """Longueur du poisson en pixels : diagonale médiane de son cadre
    [x, y, largeur, hauteur] sur les images suivies de la fenêtre.

    La diagonale plutôt que le grand côté : un poisson oblique dans l'image a
    un cadre dont le grand côté est bien plus court que lui ; la diagonale
    reste proche de sa longueur quelle que soit son orientation (un peu plus
    longue, de la hauteur du corps). None sans cadre dans la fenêtre."""
    diagonals = [math.hypot(float(b[2]), float(b[3])) for f, b in boxes.items()
                 if int(start) <= f <= int(end) and float(b[2]) > 0 and float(b[3]) > 0]
    return median(diagonals) if diagonals else None


def rectified_focal_px(matrices: Dict[str, Any], image_size: Tuple[int, int]) -> float:
    """Focale (pixels) de la vue gauche rectifiée : celle des images du paquet."""
    from .measurement_points import _stereo_rectify

    _r1, _r2, p1, *_ = _stereo_rectify(matrices, image_size)
    return float(p1[0][0])


class _Speeds:
    """Vitesse de chaque exemple : px/s sur les cadres du paquet, et en
    longueurs de corps par seconde (px/s / longueur du cadre en px).

    mm/s approchée (poisson supposé parallèle à l'image) :
    - poisson mesuré : longueurs de corps par seconde × sa longueur en mm ;
    - sinon, si la piste a une distance aux caméras (`position_z_mm`) et des
      images rectifiées par une calibration connue (même empreinte) :
      px/s × distance / focale.
    Sinon la cellule reste vide ; `source_vitesse_mm` dit laquelle a servi."""

    def __init__(self, db: Session, default_rectifier: Any, cache: Dict[tuple, Any]):
        self.db = db
        self.default = default_rectifier
        self.cache = cache
        self.focal: Dict[tuple, Optional[float]] = {}
        self.depths: Dict[str, Dict[int, float]] = {}

    def _depths(self, track_id: str) -> Dict[int, float]:
        if track_id not in self.depths:
            self.depths[track_id] = {
                int(frame): float(z) for frame, z in self.db.execute(
                    select(TrackSample.frame_index, TrackSample.position_z_mm)
                    .where(TrackSample.track_id == track_id)
                    .where(TrackSample.position_z_mm.isnot(None))
                ) if z is not None and float(z) > 0
            }
        return self.depths[track_id]

    def _focal(self, media_id: str, frame: int, sha: str, size: Tuple[int, int]) -> Optional[float]:
        key = (media_id, sha, tuple(size))
        if key not in self.focal:
            value = None
            target = ExportFrame(media_id=media_id, frame_index=int(frame), media_type="video")
            rectifier = export_core._frame_rectifier(
                self.db, target, enabled=True, default_rectifier=self.default,
                cache=self.cache, assume_rectified=True,
            )
            if (rectifier is not None and sha
                    and getattr(rectifier, "calibration_sha256", "") == sha):
                try:
                    value = rectified_focal_px(rectifier.matrices(), size)
                except Exception:  # noqa: BLE001 - calibration illisible : vide plutôt que faux
                    value = None
            self.focal[key] = value
        return self.focal[key]

    def of(self, segment: Dict[str, Any], rows: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
        out: Dict[str, Any] = {name: None for name in SPEED_FIELDS}
        fps = float(segment["fps"])
        start, end = segment["extrait_debut"], segment["extrait_fin"]
        speed = centre_speed_px_s({f: r["bbox"] for f, r in rows.items()}, start, end, fps,
                                  frames_for(MAX_SAMPLE_GAP_S, fps))
        if speed is None:
            return out
        out["vitesse_px_s_moyenne"] = round(speed["mean"], 2)
        out["vitesse_px_s_max"] = round(speed["max"], 2)
        length_px = body_length_px({f: r["bbox"] for f, r in rows.items()}, start, end)
        if length_px:
            out["longueur_px"] = round(length_px, 1)
            lc_mean, lc_max = speed["mean"] / length_px, speed["max"] / length_px
            out["vitesse_lc_s_moyenne"] = round(lc_mean, 3)
            out["vitesse_lc_s_max"] = round(lc_max, 3)
            length_mm = segment.get("longueur_mm")
            if length_mm not in (None, "") and float(length_mm) > 0:
                out["vitesse_mm_s_approx_moyenne"] = round(lc_mean * float(length_mm), 1)
                out["vitesse_mm_s_approx_max"] = round(lc_max * float(length_mm), 1)
                out["source_vitesse_mm"] = SPEED_MM_FROM_LENGTH
                return out
        depths = [z for f, z in self._depths(segment["piste_db"]).items() if start <= f <= end]
        inside = [r for f, r in sorted(rows.items()) if start <= f <= end]
        if not depths or not inside:
            return out
        first = inside[0]
        if first.get("image_space") == IMAGE_SPACE_RAW or not first.get("size"):
            return out
        focal = self._focal(segment["media_id"], start, first.get("calibration_sha256", ""),
                            first["size"])
        if not focal:
            return out
        z = median(depths)
        out["distance_cameras_mm"] = round(z, 1)
        out["vitesse_mm_s_approx_moyenne"] = round(speed["mean"] * z / focal, 1)
        out["vitesse_mm_s_approx_max"] = round(speed["max"] * z / focal, 1)
        out["source_vitesse_mm"] = SPEED_MM_FROM_DEPTH
        return out


# ── Extraits vidéo des positifs ────────────────────────────────────────────


def _seek_exact(cap, target: int, fps: float) -> bool:
    """Place `cap` sur l'image `target` ; faux si la position reste incertaine.

    Un saut par CAP_PROP_POS_FRAMES peut tomber sur l'image clé d'avant (ou
    d'après) : la position relue le dit. Dans ce cas on repart de
    `CLIP_SEEK_BACK_S` avant la cible et on lit en avançant jusqu'à elle."""
    import cv2

    target = int(target)
    cap.set(cv2.CAP_PROP_POS_FRAMES, target)
    if int(round(cap.get(cv2.CAP_PROP_POS_FRAMES))) == target:
        return True
    back = max(0, target - int(round(CLIP_SEEK_BACK_S * max(1.0, float(fps)))))
    cap.set(cv2.CAP_PROP_POS_FRAMES, back)
    position = int(round(cap.get(cv2.CAP_PROP_POS_FRAMES)))
    if position > target:
        return False
    while position < target:
        if not cap.grab():
            return False
        position += 1
    return int(round(cap.get(cv2.CAP_PROP_POS_FRAMES))) == target


def count_clip_frames(path: Path) -> int:
    """Images qu'OpenCV relit vraiment dans le fichier (0 s'il ne s'ouvre pas)."""
    import cv2

    check = cv2.VideoCapture(str(path))
    count = 0
    try:
        while check.isOpened() and check.grab():
            count += 1
    finally:
        check.release()
    return count


def write_clip(src: Path, dest: Path, start: int, end: int, fps: float) -> Tuple[int, str, bool]:
    """Écrit les images brutes `start`..`end` de `src` dans le MP4 `dest`.

    Rend (images écrites, raison d'échec, position sûre). Un fichier qu'OpenCV
    ne relit pas, ou relit avec un autre nombre d'images, est retiré : rien de
    faux. Position incertaine : le saut n'a pas pu être vérifié, l'extrait est
    gardé et le bilan le dit."""
    try:
        import cv2
    except ImportError:
        return 0, "OpenCV indisponible", True
    if not Path(src).is_file():
        return 0, f"{CLIP_MISSING} : {Path(src).name}", True
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        return 0, f"{CLIP_UNREADABLE} : {Path(src).name}", True
    writer = None
    written = 0
    sure = True
    try:
        sure = _seek_exact(cap, int(start), fps)
        for _ in range(int(end) - int(start) + 1):
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if writer is None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                h, w = frame.shape[:2]
                writer = cv2.VideoWriter(str(dest), cv2.VideoWriter_fourcc(*CLIP_FOURCC),
                                         float(fps), (w, h))
                if not writer.isOpened():
                    writer = None
                    return 0, f"{CLIP_NO_CODEC} : {CLIP_FOURCC} indisponible pour écrire un MP4", sure
            writer.write(frame)
            written += 1
    finally:
        cap.release()
        if writer is not None:
            writer.release()
    expected = int(end) - int(start) + 1
    reason = ""
    if written != expected:
        reason = f"{written} image(s) lue(s) sur {expected}"
    else:
        count = count_clip_frames(dest)
        if count != expected:
            reason = f"MP4 relu avec {count} image(s) sur {expected} (codec {CLIP_FOURCC})"
    if reason:
        dest.unlink(missing_ok=True)
        return 0, reason, sure
    return written, "", sure


def write_clips(db: Session, root: Path, segments: Sequence[Dict[str, Any]],
                progress=None) -> Dict[str, Any]:
    """Un MP4 par exemple (positifs ; négatifs si `CLIP_NEGATIVES`).

    Chaque exemple reçoit `extrait_video` (chemin relatif, vide si l'écriture a
    échoué) ; le bilan compte et nomme les échecs et les positions incertaines,
    l'export continue. `progress(fait, total)` suit les extraits."""
    from .projects import resolve_media_path

    wanted = [s for s in segments if s["type"] == KIND_POSITIVE or CLIP_NEGATIVES]
    failed: List[Dict[str, str]] = []
    uncertain: List[str] = []
    written = 0
    for done, segment in enumerate(wanted, start=1):
        if progress is not None:
            progress(done, len(wanted))
        rel = f"{EXTRACTS_DIR}/{segment['segment_id']}{CLIP_SUFFIX}"
        media = db.get(MediaAsset, segment["media_id"])
        if media is None or not media.rel_path:
            count, reason, sure = 0, CLIP_MISSING, True
        else:
            count, reason, sure = write_clip(resolve_media_path(media), root / rel,
                                             segment["extrait_debut"], segment["extrait_fin"],
                                             segment["fps"])
        if count:
            segment["extrait_video"] = rel
            written += 1
            if not sure:
                uncertain.append(segment["segment_id"])
        else:
            segment["extrait_video"] = ""
            failed.append({"segment_id": segment["segment_id"], "raison": reason})
    for segment in segments:
        segment.setdefault("extrait_video", "")
    return {
        "dossier": EXTRACTS_DIR, "format": "mp4", "codec": CLIP_FOURCC,
        "negatifs": CLIP_NEGATIVES, "voulus": len(wanted), "ecrits": written,
        "echecs": failed, "positions_incertaines": uncertain,
    }


def image_at(rows: Dict[int, Dict[str, Any]], frame: int, max_gap: int) -> Optional[Dict[str, Any]]:
    """Image et cadre de la piste à cette image : suivi, ou interpolé entre
    les deux images suivies qui l'encadrent, seulement si elles sont à moins
    de `max_gap` images l'une de l'autre (règle d'`export_behavior.box_at_frame`)."""
    if frame in rows:
        row = rows[frame]
        return {"image": row["image"], "bbox": list(row["bbox"]), "origine": ORIGIN_TRACKED}
    known = sorted(rows)
    position = bisect_left(known, frame)
    if position == 0 or position >= len(known):
        return None
    before, after = known[position - 1], known[position]
    if after - before > max_gap:
        return None
    ratio = (frame - before) / float(after - before)
    box = [round(a + (b - a) * ratio, 2) for a, b in zip(rows[before]["bbox"], rows[after]["bbox"])]
    return {"image": None, "bbox": box, "origine": ORIGIN_INTERPOLATED,
            "entre": [before, after]}


class _Extractor:
    """Écrit les images d'exemple absentes du jeu de suivi, une seule fois
    chacune, par le même code que les images de piste (calibration de la
    prise, chemins accentués)."""

    def __init__(self, db: Session, root: Path):
        self.db = db
        self.root = Path(root)
        self.default = export_core.load_left_rectifier()
        self.cache: Dict[tuple, Any] = {}
        self.paths: Dict[Tuple[str, int], Optional[str]] = {}
        self.written: List[Dict[str, Any]] = []
        self.failed = 0

    def write(self, media_id: str, frame: int, split: str) -> Optional[str]:
        key = (media_id, int(frame))
        if key not in self.paths:
            target = ExportFrame(media_id=media_id, frame_index=int(frame), media_type="video")
            rel = f"{EXTRACTS_DIR}/{split}/{target.file_name}"
            dims = materialize_frame_image(
                self.db, target, self.root / rel,
                transform=export_core._frame_rectifier(
                    self.db, target, enabled=True, default_rectifier=self.default,
                    cache=self.cache, assume_rectified=True,
                ),
            )
            self.paths[key] = rel if dims else None
            if dims:
                self.written.append({"media_id": media_id, "frame_index": int(frame), "split": split})
            else:
                self.failed += 1
        return self.paths[key]


@dataclass
class GrazingResult:
    result: Any
    summary: Dict[str, Any]
    readme: str


def build_package(
    db: Session,
    root: Path,
    *,
    media_ids: Sequence[str],
    missing_media_ids: Sequence[str] = (),
    ratios: Dict[str, float],
    seed: int,
    dataset_name: str,
    dataset_version: str,
    progress=None,
    images_per_second: float = DEFAULT_IMAGES_PER_SECOND,
    extract_progress=None,
    clip_progress=None,
) -> GrazingResult:
    """Écrit le jeu broutage sous `root` (le dossier temporaire du paquet).

    `images_per_second` : densité des images de chaque exemple, sur toute sa
    durée (au moins `MIN_IMAGES_PER_EXAMPLE`). `progress(fait, total)` suit
    les images de piste, `extract_progress(fait, total)` les extraits.
    """
    if not images_per_second or float(images_per_second) <= 0:
        raise ValueError("La densité d'images du jeu broutage doit être positive")
    root = Path(root)
    plan = plan_segments(db, media_ids, missing_media_ids, seed=seed)
    if not plan.positives:
        raise GrazingExportError(empty_text(plan))

    inputs = export_core.tracking_plan_inputs(
        db, None, media_ids=list(media_ids), neighbour_guard_s=NEIGHBOUR_GUARD_S,
    )
    decision = choose_split(db, plan, inputs, ratios, seed)
    replay = root / REPLAY_NAME
    replay.write_text(json.dumps({"split_by": decision["grain"], "seed": seed,
                                  "groups": decision["groups"]}, ensure_ascii=False), encoding="utf-8")
    try:
        result = export_core.export_dataset(
            db, root / TRACKING_DIR,
            split_by=decision["grain"], taxonomy_rank=export_core.RANK_FISH,
            fmt=export_core.FORMAT_MOT, media_ids=list(media_ids),
            dataset_name=dataset_name, dataset_version=dataset_version,
            seed=seed, ratios=ratios, min_instances=1, min_media=1,
            strict_grouping=None, mark_sessions_exported=False, progress=progress,
            replay_splits=replay, neighbour_guard_s=NEIGHBOUR_GUARD_S,
        )
    finally:
        replay.unlink(missing_ok=True)

    coco = json.loads((result.output_dir / COCO_VID_NAME).read_text(encoding="utf-8"))
    image_of_id = {image["id"]: image for image in coco["images"]}
    instance_of_track = {t["track_db_id"]: t["id"] for t in coco["tracks"]}
    rel_root = result.output_dir.relative_to(root).as_posix()
    per_track: Dict[str, Dict[int, Dict[str, Any]]] = defaultdict(dict)
    for box in coco["annotations"]:
        image = image_of_id[box["image_id"]]
        per_track[box["attributes"]["track_db_id"]][int(image["frame_id"])] = {
            "image": f"{rel_root}/images/{image['file_name']}",
            "bbox": [round(float(v), 2) for v in box["bbox"]],
            "split": image["split"],
            # Espace et taille de l'image : la vitesse en mm/s en dépend.
            "image_space": image.get("image_space") or IMAGE_SPACE_RAW,
            "calibration_sha256": (image.get("calibration") or {}).get("calibration_sha256", ""),
            "size": (int(image["width"]), int(image["height"])),
        }
    split_of_track: Dict[str, str] = {}
    for track_id, rows in per_track.items():
        splits = {row["split"] for row in rows.values()}
        if len(splits) != 1:
            raise export_core.ExportIntegrityError(
                f"La piste {track_id} a des images dans {sorted(splits)} : fuite entre sous-ensembles"
            )
        split_of_track[track_id] = splits.pop()

    # Images de chaque exemple, réparties sur toute sa durée : une image de
    # piste quand elle existe, sinon une image extraite de la vidéo
    # (`extraits/<sous-ensemble>/`), cadre interpolé entre deux images suivies.
    extractor = _Extractor(db, root)
    jobs = [(segment, sample_frames(segment["extrait_debut"], segment["extrait_fin"],
                                    segment["fps"], images_per_second))
            for segment in plan.positives + plan.negatives]
    total = sum(len(frames) for _segment, frames in jobs) or 1
    done = 0
    dropped: Counter = Counter()
    kept: List[Dict[str, Any]] = []
    for segment, wanted in jobs:
        rows = per_track.get(segment["piste_db"], {})
        split = split_of_track.get(segment["piste_db"], "")
        frames = []
        known = sorted(rows)
        # Une image de piste à moins d'un demi-pas remplace l'image visée : son
        # cadre est suivi, pas interpolé, et rien n'est extrait en plus.
        half_step = (wanted[-1] - wanted[0]) / (2.0 * max(1, len(wanted) - 1))
        used = set()
        targets = set(wanted)
        for frame in wanted:
            done += 1
            if extract_progress is not None:
                extract_progress(done, total)
            # La première et la dernière image de l'exemple restent les siennes.
            if frame not in rows and known and frame not in (wanted[0], wanted[-1]):
                position = bisect_left(known, frame)
                near = [known[i] for i in (position - 1, position) if 0 <= i < len(known)]
                near = [f for f in near if abs(f - frame) <= half_step and f not in used
                        and f not in targets
                        and segment["extrait_debut"] <= f <= segment["extrait_fin"]]
                if near:
                    frame = min(near, key=lambda f: (abs(f - frame), f))
            if frame in used:
                continue
            used.add(frame)
            image = image_at(rows, frame, frames_for(MAX_SAMPLE_GAP_S, segment["fps"]))
            if image is None:
                dropped["sans_cadre"] += 1
                continue
            if image["origine"] == ORIGIN_INTERPOLATED:
                path = extractor.write(segment["media_id"], frame, split)
                if path is None:
                    dropped["illisibles"] += 1
                    continue
                image["image"] = path
            frames.append({"image_index": frame, **image})
        if frames and (frames[0]["image_index"] != wanted[0] or frames[-1]["image_index"] != wanted[-1]):
            dropped["bornes_manquantes"] += 1
        if not frames:
            if segment["type"] == KIND_POSITIVE:
                plan.outside.append(_outside_row({
                    "event_id": segment["evenement_id"], "event_type": segment["etiquette"],
                    "session_name": segment["session"], "media_name": segment["video"],
                    "frame_start": segment["image_debut"], "frame_end": segment["image_fin"],
                    "annotation_id": segment["poisson_id"], "origin": segment["provenance"],
                }, REASON_NO_IMAGE, plan.labels, segment["piste_db"]))
            continue
        segment["sous_ensemble"] = split_of_track[segment["piste_db"]]
        segment["piste"] = instance_of_track.get(segment["piste_db"])
        segment["images"] = frames
        kept.append(segment)
    positives = [s for s in kept if s["type"] == KIND_POSITIVE]
    negatives = [s for s in kept if s["type"] == KIND_NEGATIVE]
    if not positives:
        raise GrazingExportError(empty_text(plan))
    # Un même moment d'une piste peut porter plusieurs étiquettes : chaque
    # exemple nomme ceux qui le recouvrent (multi-étiquette, jamais caché).
    by_track: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for segment in positives:
        by_track[segment["piste_db"]].append(segment)
    for rows in by_track.values():
        for a in rows:
            a["chevauche"] = [
                b["segment_id"] for b in rows if b is not a and overlaps(
                    (a["extrait_debut"], a["extrait_fin"]), (b["extrait_debut"], b["extrait_fin"]))
            ]

    # Aucun positif ne touche un négatif de la même piste (contrôle écrit).
    for neg in negatives:
        for pos in positives:
            if pos["piste_db"] == neg["piste_db"] and overlaps(
                (pos["extrait_debut"], pos["extrait_fin"]), (neg["extrait_debut"], neg["extrait_fin"])
            ):
                raise export_core.ExportIntegrityError(
                    f"Le négatif {neg['segment_id']} chevauche le positif {pos['segment_id']}"
                )
    # Vitesse du centre du cadre, puis la vidéo brute de chaque positif.
    speeds = _Speeds(db, extractor.default, extractor.cache)
    for segment in kept:
        segment.update(speeds.of(segment, per_track.get(segment["piste_db"], {})))
    clips = write_clips(db, root, kept, progress=clip_progress)
    images_written = [
        {"media_id": image["media_id"], "frame_index": image["frame_id"], "split": image["split"]}
        for image in list(coco["images"]) + list(coco.get("event_images") or [])
    ] + extractor.written
    # La garde est recalculée ici, pas relue dans la préparation : le contrôle
    # ne dépend pas de ce qu'il contrôle.
    guards = {media_id: export_core.guard_frames(db.get(MediaAsset, media_id), NEIGHBOUR_GUARD_S)
              for media_id in {row["media_id"] for row in images_written}}
    leaks = neighbour_leaks(db, images_written, guards)
    if leaks:
        raise export_core.ExportIntegrityError(
            f"{len(leaks)} image(s) voisine(s) dans deux sous-ensembles, par exemple {leaks[0]}"
        )

    summary = _summary(plan, positives, negatives, decision, result, split_of_track)
    summary["images"] = {
        "images_per_second": float(images_per_second),
        "min_images_per_example": MIN_IMAGES_PER_EXAMPLE,
        "extracted": len(extractor.written),
        "extraction_failed": extractor.failed,
        # Images visées et retirées : illisibles dans la vidéo, ou sans cadre
        # (trou de suivi) ; exemples privés de leur première ou dernière image.
        "removed_unreadable": dropped["illisibles"],
        "removed_without_box": dropped["sans_cadre"],
        "examples_missing_bounds": dropped["bornes_manquantes"],
        "per_example_min": min(len(s["images"]) for s in kept),
        "per_example_max": max(len(s["images"]) for s in kept),
    }
    summary["extraits_video"] = clips
    summary["vitesse"] = {
        "avec_px_s": sum(1 for s in kept if s.get("vitesse_px_s_moyenne") is not None),
        "avec_lc_s": sum(1 for s in kept if s.get("vitesse_lc_s_moyenne") is not None),
        "avec_mm_s": sum(1 for s in kept if s.get("vitesse_mm_s_approx_moyenne") is not None),
        "mm_s_par_source": {
            source: sum(1 for s in kept if s.get("source_vitesse_mm") == source)
            for source in (SPEED_MM_FROM_LENGTH, SPEED_MM_FROM_DEPTH)},
        "exemples": len(kept),
    }
    _write_outputs(root, plan, positives, negatives, split_of_track, instance_of_track, summary)
    readme = grazing_readme(summary, rel_root)
    return GrazingResult(result=result, summary=summary, readme=readme)


def _per_split(segments: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    counts = Counter(s["sous_ensemble"] for s in segments)
    return {name: counts.get(name, 0) for name in export_core.SPLIT_NAMES}


def _summary(plan: GrazingPlan, positives, negatives, decision, result, split_of_track) -> Dict[str, Any]:
    outside = Counter(row["raison"] for row in plan.outside)
    lost = {key: value for key, value in outside.items() if key not in NOT_A_LOSS}
    tracks_total = len(plan.tracks)
    tracks_reasons = Counter(info.reason for info in plan.tracks.values() if info.reason)
    per_split_pos = _per_split(positives)
    per_split_neg = _per_split(negatives)
    total_groups_with_examples = max(
        (entry["groups_with_examples"] for entry in decision["tried"]
         if entry["grain"] == decision["grain"]), default=0)
    empty = [name for name, count in per_split_pos.items() if not count]
    warning = ""
    if empty:
        warning = (
            f"Trop peu d'exemples pour remplir entraînement, validation et test "
            f"({len(positives)} exemple(s) en {total_groups_with_examples} groupe(s) indivisible(s)) : "
            "pointez des broutages ou des bouchées sur d'autres poissons ou d'autres prises, "
            "puis exportez à nouveau."
        )
    # Étiquettes par sous-ensemble, et celles qui manquent quelque part
    # (le broutage d'abord) : dit par étiquette, jamais une moyenne.
    labels_by_split = {name: dict(Counter(s["etiquette"] for s in positives if s["sous_ensemble"] == name))
                       for name in export_core.SPLIT_NAMES}
    order = [key for key in plan.labels if any(s["etiquette"] == key for s in positives)]
    order.sort(key=lambda key: key != PRIMARY_LABEL)
    missing_labels = [
        {"label": key, "splits": [n for n in export_core.SPLIT_NAMES if not labels_by_split[n].get(key)],
         "groups": int((decision.get("groups_per_label") or {}).get(key, 0))}
        for key in order
    ]
    missing_labels = [row for row in missing_labels if row["splits"]]
    partial = [row for row in plan.outside if row["raison"] == REASON_PARTIAL]
    return {
        "schema": SCHEMA,
        "positives": len(positives),
        "negatives": len(negatives),
        # Dans l'ordre du catalogue : broutage, bouchée, puis les types créés.
        "positives_by_label": {key: count for key in plan.labels
                               for count in [sum(1 for s in positives if s["etiquette"] == key)] if count},
        "labels": {key: plan.labels.get(key, key) for key in sorted({s["etiquette"] for s in positives})},
        "positives_by_split": per_split_pos,
        "negatives_by_split": per_split_neg,
        "negative_window_s": plan.negative_window_s,
        "negative_candidates": plan.candidate_negatives,
        "tracks": tracks_total,
        "tracks_in_set": len(split_of_track),
        "tracks_left_out": dict(sorted(tracks_reasons.items())),
        "outside": dict(sorted(outside.items())),
        "outside_lost": dict(sorted(lost.items())),
        "split": {
            "grain": decision["grain"], "seed": decision["seed"], "ratios": decision["ratios"],
            "tried": decision["tried"], "guard_s": NEIGHBOUR_GUARD_S,
            "empty_example_splits": empty, "warning": warning,
            "labels_by_split": labels_by_split, "missing_labels": missing_labels,
        },
        "partial": {
            "events": len(partial),
            "seconds_tracked": round(sum(float(r["secondes_suivies"]) for r in partial), 2),
            "seconds_total": round(sum(float(r["secondes_totales"]) for r in partial), 2),
        },
        "rules": {
            "point_window_s": POINT_WINDOW_S, "negative_margin_s": NEGATIVE_MARGIN_S,
            "negative_window_max_s": NEGATIVE_WINDOW_MAX_S, "min_track_s": MIN_TRACK_S,
            "max_sample_gap_s": MAX_SAMPLE_GAP_S, "neighbour_guard_s": NEIGHBOUR_GUARD_S,
        },
        "tracking_dataset": result.output_dir.name,
    }


def _write_outputs(root: Path, plan: GrazingPlan, positives, negatives, split_of_track,
                   instance_of_track, summary) -> None:
    segments = positives + negatives
    with (root / SEGMENTS_JSONL).open("w", encoding="utf-8", newline="\n") as handle:
        for segment in segments:
            handle.write(json.dumps({"schema": SCHEMA, **segment}, ensure_ascii=False) + "\n")
    with (root / SEGMENTS_CSV).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SEGMENT_CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for segment in segments:
            writer.writerow({
                **segment,
                "nb_images": len(segment["images"]),
                "chevauche": ";".join(segment.get("chevauche") or []),
                "premiere_image": segment["images"][0]["image"],
                "derniere_image": segment["images"][-1]["image"],
            })
    counts = Counter((s["piste_db"], s["type"]) for s in segments)
    with (root / TRACKS_CSV).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=TRACK_CSV_FIELDS)
        writer.writeheader()
        for track_id, info in sorted(plan.tracks.items(), key=lambda kv: (
                kv[1].session_name, kv[1].take, kv[1].camera, kv[1].track.external_track_id, kv[0])):
            in_set = track_id in split_of_track
            writer.writerow({
                "piste": instance_of_track.get(track_id, ""),
                "piste_db": track_id,
                "piste_externe": info.track.external_track_id,
                "poisson_id": info.fish_id,
                "espece": info.species,
                "longueur_mm": info.length_mm if info.length_mm is not None else "",
                "session": info.session_name, "prise": info.take, "camera": info.camera,
                "video": info.video,
                "premiere_image": info.frames[0] if info.frames else "",
                "derniere_image": info.frames[-1] if info.frames else "",
                "nb_images": len(info.frames),
                "sous_ensemble": split_of_track.get(track_id, ""),
                "positifs": counts.get((track_id, KIND_POSITIVE), 0),
                "negatifs": counts.get((track_id, KIND_NEGATIVE), 0),
                "dans_le_jeu": "oui" if in_set and info.eligible else "non",
                "raison": REASON_TEXT.get(info.reason, info.reason) if info.reason else "",
            })
    with (root / OUTSIDE_CSV).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTSIDE_CSV_FIELDS)
        writer.writeheader()
        for row in plan.outside:
            writer.writerow(row)
    (root / REPORT_NAME).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


# ── Phrases : fenêtre de fin et LISEZ-MOI ────────────────────────────────


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _n(value: float) -> str:
    """« 1 », « 0,5 » : un nombre écrit à la française."""
    return f"{float(value):g}".replace(".", ",")


def _s(seconds: float) -> str:
    """« 1,35 s » : une durée écrite à la française."""
    return f"{float(seconds):g}".replace(".", ",") + " s"


def _join(words: List[str]) -> str:
    """« a », « a et b », « a, b et c »."""
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} et {words[-1]}"


# Groupes indivisibles au pluriel, pour dire combien il en faut.
GRAIN_UNITS = {
    export_core.SPLIT_BY_SESSION: "sessions",
    export_core.SPLIT_BY_TAKE: "prises",
    export_core.SPLIT_BY_BLOCK: "prises ou blocs",
}
# Groupe indivisible du découpage, dit dans les mots du terrain.
GRAIN_TEXT = {
    export_core.SPLIT_BY_SESSION: "la session",
    export_core.SPLIT_BY_TAKE: "la prise (ses deux caméras)",
    export_core.SPLIT_BY_BLOCK: "le bloc d'images contiguës d'une prise",
}


def outside_phrase(counts: Dict[str, int]) -> str:
    """« vidéo absente : 3, poisson sans piste : 1 » ; vide sinon."""
    return ", ".join(f"{REASON_TEXT.get(reason, reason)} : {count}"
                     for reason, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if count)


def empty_text(plan: GrazingPlan) -> str:
    lost = Counter(row["raison"] for row in plan.outside if row["raison"] not in NOT_A_LOSS)
    if not plan.tracks:
        # Le cas du 07/12 : suivi en échec, broutage posé sur la fiche.
        # Jamais un jeu vide présenté comme réussi.
        head = ("Aucune piste dans ces vidéos : le jeu broutage a besoin d'un poisson suivi "
                "(Mesure, Suivre), puis de ses broutages ou bouchées pointés sur sa piste")
        if lost:
            return f"{head}. {_plural(sum(lost.values()), 'événement hors du jeu', 'événements hors du jeu')} ({outside_phrase(lost)}). Rien n'a été gardé."
        return f"{head}. Rien n'a été gardé."
    head = "Aucun exemple de broutage, de bouchée ou d'autre événement sur une piste utilisable"
    if lost:
        return f"{head} : {_plural(sum(lost.values()), 'événement hors du jeu', 'événements hors du jeu')} ({outside_phrase(lost)}). Rien n'a été gardé."
    return f"{head} : suivez un poisson et pointez ses broutages ou ses bouchées, puis exportez à nouveau. Rien n'a été gardé."


def end_note(summary: Dict[str, Any]) -> str:
    """Ce que contient le jeu, en une phrase, pour la fenêtre de fin."""
    labels = summary.get("labels") or {}
    # Même phrase que la fiche et le bilan (« 8 bouchées · 4 broutages »).
    rows = [{"label": labels.get(key, key), "count": count}
            for key, count in (summary.get("positives_by_label") or {}).items()]
    split = summary["positives_by_split"]
    negatives = _plural(summary["negatives"], "exemple sans événement", "exemples sans événement")
    return (
        f"Jeu broutage : {summary_line(rows)} et {negatives} ; "
        f"exemples en entraînement / validation / test : "
        f"{split['train']} / {split['val']} / {split['test']}."
    )


def incomplete_reasons(summary: Dict[str, Any]) -> List[str]:
    """Ce qui manque au jeu : événements hors du jeu, sous-ensembles sans exemple."""
    reasons = []
    lost = summary.get("outside_lost") or {}
    if lost:
        total = sum(lost.values())
        reasons.append(f"{_plural(total, 'événement hors du jeu', 'événements hors du jeu')} "
                       f"({outside_phrase(lost)}), listés dans {OUTSIDE_CSV}")
    partial = summary.get("partial") or {}
    if partial.get("events"):
        reasons.append(
            f"{_plural(partial['events'], 'événement suivi en partie', 'événements suivis en partie')} : "
            f"{_s(partial['seconds_tracked'])} suivies sur {_s(partial['seconds_total'])}, "
            f"seule la part suivie est dans le jeu ({OUTSIDE_CSV})"
        )
    empty = summary["split"].get("empty_example_splits") or []
    if empty:
        reasons.append("aucun exemple en " + _join([SPLIT_LABELS[name] for name in empty]))
    unit = GRAIN_UNITS.get(summary["split"].get("grain"), "groupes")
    for row in summary["split"].get("missing_labels") or []:
        splits = [name for name in row["splits"] if name not in empty]
        if not splits:
            continue
        label = (summary.get("labels") or {}).get(row["label"], row["label"]).lower()
        reasons.append(
            f"pas de {label} en {_join([SPLIT_LABELS[n] for n in splits])} : il faut au moins "
            f"{MIN_POSITIVE_GROUPS} {unit} qui en portent ({row['groups']} ici)"
        )
    images = summary.get("images") or {}
    removed = int(images.get("removed_unreadable", 0) or 0) + int(images.get("removed_without_box", 0) or 0)
    if removed:
        bounds = int(images.get("examples_missing_bounds", 0) or 0)
        reasons.append(
            f"{_plural(removed, 'image d’exemple retirée', 'images d’exemple retirées')} "
            f"(illisibles dans la vidéo : {images.get('removed_unreadable', 0)}, sans cadre : "
            f"{images.get('removed_without_box', 0)})"
            + (f", dont la première ou la dernière de {_plural(bounds, 'exemple', 'exemples')}"
               if bounds else "")
        )
    if summary["negatives"] < summary["positives"]:
        reasons.append(f"{_plural(summary['negatives'], 'exemple sans événement', 'exemples sans événement')}"
                       f" pour {summary['positives']} avec : les pistes ont peu de temps sans événement")
    clips = summary.get("extraits_video") or {}
    if clips.get("echecs"):
        first = clips["echecs"][0]["raison"]
        reasons.append(
            f"{_plural(len(clips['echecs']), 'extrait vidéo non écrit', 'extraits vidéo non écrits')} "
            f"sur {clips.get('voulus', 0)} ({first} ; liste dans {REPORT_NAME}), colonne "
            f"extrait_video vide pour ces exemples")
    if clips.get("positions_incertaines"):
        reasons.append(
            f"{_plural(len(clips['positions_incertaines']), 'extrait vidéo', 'extraits vidéo')} "
            f"à la première image non vérifiée après le saut dans la vidéo (liste dans "
            f"{REPORT_NAME}, positions_incertaines)")
    return reasons


def grazing_readme(summary: Dict[str, Any], rel_root: str) -> str:
    labels = summary.get("labels") or {}
    by_label = summary.get("positives_by_label") or {}
    pos, neg = summary["positives_by_split"], summary["negatives_by_split"]
    split = summary["split"]
    images = summary["images"]
    lines = [
        "Jeu broutage (AquaMeasure)",
        "",
        "Une base d'exemples pour entraîner un modèle qui reconnaît le broutage (et les autres",
        "comportements pointés) sur la piste d'un poisson : chaque exemple est un tronçon de",
        "piste, avec la position du poisson à chaque image, son étiquette et son sous-ensemble.",
        "",
    ]
    reasons = incomplete_reasons(summary)
    if reasons or split.get("warning"):
        lines += ["À savoir sur ce paquet", *(f"- {r}." for r in reasons)]
        if split.get("warning"):
            lines.append(f"- {split['warning']}")
        lines.append("")
    lines += [
        "Contenu",
        f"- {SEGMENTS_JSONL} : un exemple par ligne (schéma {SCHEMA}). Champs utiles : type",
        f"  ({KIND_POSITIVE} ou {KIND_NEGATIVE}), etiquette, sous_ensemble, piste (identifiant de la piste",
        "  dans coco_vid.json), image_debut et image_fin (l'événement tel que pointé, index absolus",
        "  de la vidéo), extrait_debut et extrait_fin (la durée de l'exemple), et images : les images",
        "  réparties sur toute cette durée, chacune avec son fichier, le cadre du poisson",
        "  [x, y, largeur, hauteur] en pixels et son origine (suivi : cadre de la piste ; interpole :",
        "  cadre calculé entre les deux images suivies qui l'encadrent, à moins de "
        f"{_s(MAX_SAMPLE_GAP_S)} l'une",
        "  de l'autre, champ entre). Aussi troncon et troncons (un événement suivi en partie donne un",
        "  exemple par tronçon suivi) et chevauche (les autres exemples de la piste qui le recouvrent).",
        f"- {EXTRACTS_DIR}/<sous-ensemble>/ : les images d'exemple qui ne sont pas des images de piste,",
        "  extraites de la vidéo, rangées dans le sous-ensemble de leur piste.",
        f"- {EXTRACTS_DIR}/<segment_id>{CLIP_SUFFIX} : la vidéo brute de chaque exemple positif, de",
        "  extrait_debut à extrait_fin, aux fps de la vidéo, sans rien dessiné dessus (colonne",
        "  extrait_video). Les négatifs n'en ont pas, pour garder un paquet léger. Si un extrait n'a",
        "  pas pu être écrit, extrait_video est vide et "
        f"{REPORT_NAME} (extraits_video, echecs) dit pourquoi :",
        f"  « {CLIP_MISSING} » (le fichier n'est plus à son chemin), « {CLIP_UNREADABLE} » (le fichier",
        f"  est là mais OpenCV ne l'ouvre pas) ou « {CLIP_NO_CODEC} » ({CLIP_FOURCC} indisponible). Un",
        "  extrait dont la première image n'a pas pu être vérifiée après le saut dans la vidéo est",
        "  gardé et nommé dans positions_incertaines.",
        f"- {SEGMENTS_CSV} : les mêmes exemples en tableau (première et dernière image de chaque",
        "  extrait), pour Excel ou R.",
        f"- {TRACKS_CSV} : chaque piste avec son poisson (poisson_id), son espèce, sa longueur, sa",
        "  prise, sa caméra, son sous-ensemble et son nombre d'exemples ; une piste écartée dit pourquoi.",
        f"- {OUTSIDE_CSV} : chaque événement qui n'est pas dans le jeu, avec sa raison.",
        f"- {rel_root}/ : le jeu de suivi complet, COCO-VID (coco_vid.json) et MOTChallenge (mot/),",
        "  les images de chaque piste rangées par sous-ensemble (images/train, images/val,",
        "  images/test) et track_events.jsonl (tous les événements datés, y compris ceux hors du jeu).",
        f"- {REPORT_NAME} : les comptes, les règles et le découpage.",
        "",
        "Combien",
        f"- Exemples positifs : {summary['positives']} "
        f"({', '.join(f'{labels.get(k, k)} : {v}' for k, v in by_label.items())}).",
        f"- Exemples négatifs ({NEGATIVE_LABEL}) : {summary['negatives']}.",
        f"- Pistes dans le jeu : {summary['tracks_in_set']} sur {summary['tracks']}.",
        "- Par sous-ensemble (positifs / négatifs) :",
        *(f"  {SPLIT_LABELS[name]} ({name}) : {pos[name]} / {neg[name]}" for name in export_core.SPLIT_NAMES),
        f"- Hors du jeu : {outside_phrase(summary.get('outside') or {}) or 'rien'}.",
        "",
        "Comment les exemples sont faits",
        f"- Chaque exemple porte des images réparties régulièrement sur toute sa durée : "
        f"{_n(images['images_per_second'])} par",
        f"  seconde, jamais moins de {MIN_IMAGES_PER_EXAMPLE} (plafonné au nombre d'images de la vidéo), la première",
        "  et la dernière visées ; une image illisible ou sans cadre est retirée et comptée ci-dessus.",
        f"  Ici, de {images['per_example_min']} à {images['per_example_max']} images par exemple, "
        f"dont {images['extracted']} extraites à part.",
        f"  Un broutage suivi de bout en bout pendant 2 min 47 s donne donc "
        f"{max(MIN_IMAGES_PER_EXAMPLE, math.ceil(167 * images['images_per_second']))} images.",
        "- Un broutage (durée) donne un exemple de sa première à sa dernière image, sur les seules",
        f"  images suivies sans trou de plus de {_s(MAX_SAMPLE_GAP_S)} : aucun cadre n'est inventé au-delà. Un",
        "  broutage suivi en partie donne un exemple par tronçon suivi (même evenement_id, champ",
        f"  tronque) ; la part non suivie est comptée et listée dans {OUTSIDE_CSV}. Même règle que les négatifs.",
        "- Vitesse du poisson (vitesse_px_s_moyenne, vitesse_px_s_max) : le centre du cadre, d'une image",
        "  suivie à la suivante dans la fenêtre de l'exemple, divisé par le temps entre elles (écart",
        f"  d'images / fps de la vidéo) ; un trou de plus de {_s(MAX_SAMPLE_GAP_S)} n'est pas franchi. La moyenne",
        "  est le chemin total sur le temps total, le maximum le pas le plus rapide. En pixels des",
        "  images du paquet.",
        "- vitesse_lc_s_moyenne et vitesse_lc_s_max : la même vitesse en longueurs de corps par",
        "  seconde, px/s divisé par longueur_px. longueur_px est la diagonale médiane du cadre du",
        "  poisson dans la fenêtre (retenue plutôt que le grand côté, trop court pour un poisson",
        "  oblique ; elle dépasse la longueur du poisson de sa hauteur de corps, au plus).",
        "- vitesse_mm_s_approx_moyenne et vitesse_mm_s_approx_max : une approximation, le poisson",
        "  est supposé parallèle à l'image. source_vitesse_mm dit d'où elle vient :",
        f"  {SPEED_MM_FROM_LENGTH} : poisson mesuré, longueurs de corps par seconde × longueur_mm ;",
        f"  {SPEED_MM_FROM_DEPTH} : sans longueur, px/s × distance aux caméras / focale de la vue",
        "  rectifiée, à distance constante (distance_cameras_mm, médiane des position_z_mm de la",
        "  piste dans la fenêtre). Vide quand ni l'une ni l'autre n'existe.",
        "- longueur_mm est la médiane des longueurs non douteuses du poisson, comme dans le bilan :",
        "  une longueur douteuse ne sert ni à longueur_mm ni à la vitesse en mm/s.",
        "- Un même moment d'une piste peut porter plusieurs étiquettes (un broutage et une bouchée) :",
        "  ce sont deux exemples qui se recouvrent, nommés l'un par l'autre dans le champ chevauche.",
        "  Pour un modèle à une seule étiquette par extrait, choisir une priorité ; sinon entraîner en",
        "  multi-étiquette.",
        f"- Une bouchée (instant) donne un extrait de {_s(POINT_WINDOW_S)} centré sur l'instant ;",
        "  l'instant lui-même reste dans image_debut (égal à image_fin).",
        "- Un instant posé sur la fiche d'un poisson, ou un ancien drapeau, entre seulement si ce",
        f"  poisson porte une piste qui couvre l'image ; sinon il est dans {OUTSIDE_CSV}.",
        "- Seuls les pointages humains entrent ; une présomption automatique reste hors du jeu.",
        f"- Négatifs : tronçons de {_s(summary['negative_window_s'])} (la durée médiane des exemples, "
        f"entre {_s(POINT_WINDOW_S)} et {_s(NEGATIVE_WINDOW_MAX_S)}),",
        f"  pris sur des pistes utilisables, à plus de {_s(NEGATIVE_MARGIN_S)} de tout événement de la piste",
        "  et de tout événement posé sans piste sur la même vidéo ; aucun sur la piste d'un poisson dont",
        "  un événement a perdu sa date (sur toute la vidéo s'il n'a pas de piste). Autant que de positifs quand les",
        f"  pistes le permettent, tirés avec la graine {split['seed']} parmi "
        f"{summary['negative_candidates']} tronçons possibles :",
        "  le même export redonne les mêmes négatifs. Un négatif ne chevauche jamais un positif.",
        f"- Une piste suivie moins de {_s(MIN_TRACK_S)} n'entre pas (trop courte pour un mouvement).",
        "",
        "Découpage entraînement / validation / test",
        f"- Groupe indivisible retenu : {GRAIN_TEXT.get(split['grain'], split['grain'])} "
        f"(`{split['grain']}`). Une piste,",
        "  avec tous ses exemples positifs et négatifs, est toujours dans un seul sous-ensemble.",
        "- Deux images d'une même prise rangées dans deux sous-ensembles sont séparées de plus de",
        f"  {_s(NEIGHBOUR_GUARD_S)} : aucune image presque identique de part et d'autre (contrôlé à l'export).",
        "- Découpage stratifié par étiquette, le broutage d'abord : entraînement, validation et test",
        f"  reçoivent chacun des exemples de chaque étiquette dès qu'au moins {MIN_POSITIVE_GROUPS} groupes",
        "  indivisibles la portent ; sinon le paquet le dit ci-dessus, étiquette par étiquette.",
        "- Par sous-ensemble et par étiquette :",
        *(f"  {SPLIT_LABELS[name]} ({name}) : "
          + (", ".join(f"{labels.get(k, k)} : {v}" for k, v in (split.get('labels_by_split') or {})
                       .get(name, {}).items()) or "aucun exemple")
          for name in export_core.SPLIT_NAMES),
        f"- Proportions demandées : {round(split['ratios']['train'] * 100)} / "
        f"{round(split['ratios']['val'] * 100)} / {round(split['ratios']['test'] * 100)} ; graine {split['seed']}.",
        "",
        "Entraîner un modèle de reconnaissance d'action",
        f"1. Lire {SEGMENTS_JSONL} ; garder les lignes de sous_ensemble = train pour apprendre, val pour",
        "   régler, test pour la mesure finale (une seule fois).",
        "2. Pour chaque exemple, découper le poisson dans chaque image de `images` grâce à son cadre",
        "   (en gardant un peu de marge), redimensionner, empiler les images : c'est un clip.",
        f"3. Classes : les étiquettes ci-dessus plus {NEGATIVE_LABEL}. Un modèle de clip (par exemple",
        "   un réseau 3D ou un réseau image suivi d'une couche temporelle) apprend l'étiquette du clip.",
        "4. Pour détecter le broutage dans une nouvelle vidéo : suivre les poissons, faire glisser une",
        "   fenêtre de même durée sur chaque piste, et garder les fenêtres classées broutage.",
        "Exemple Python :",
        "  import json",
        f"  rows = [json.loads(l) for l in open('{SEGMENTS_JSONL}', encoding='utf-8')]",
        "  train = [r for r in rows if r['sous_ensemble'] == 'train']",
        "  for r in train: print(r['etiquette'], [i['image'] for i in r['images']][:3], r['images'][0]['bbox'])",
        "",
    ]
    return "\n".join(lines)


__all__ = [
    "FORMAT_GRAZING", "GrazingExportError", "GrazingPlan", "GrazingResult", "NEGATIVE_LABEL",
    "assign_groups", "build_package", "choose_split", "empty_text", "end_note",
    "grazing_readme", "incomplete_reasons", "neighbour_leaks", "plan_segments",
]
