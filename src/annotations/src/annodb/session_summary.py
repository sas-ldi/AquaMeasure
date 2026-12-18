"""Bilan d'une session : une seule source pour tous les chiffres affichés.

Le bilan de la page Sessions, le résumé de Données & IA et les effectifs de la
liste des sessions (`sessions.session_counts`) lisent tous ce module : ils ne
peuvent donc pas se contredire.

Comptage des événements (`count_events`)
-----------------------------------------
Raccordé le 29/11 à **la** fonction de comptage, `fish_events.count_events`
(celle de la fiche, de la frise et du registre) : aucune requête propre ici.
Un événement est, au choix :

- une ligne de `temporal_events` portée par une piste d'une vidéo de la
  session (intervalle daté ou instant daté) ;
- un événement posé sur un poisson sans piste (`fish_events`, instant ou
  durée datés), par exemple une bouchée posée sans suivi ;
- un ancien drapeau de fiche (`spatial_behavior_flags`), daté par l'image du
  poisson.

Avant, ce module ignorait `fish_events` : une bouchée sans suivi comptait 1
sur la fiche et au registre, 0 au bilan et dans la liste des sessions.
`EventCounts` garde sa forme pour les appelants ; il est seulement rempli
depuis la lecture unique.

État d'identification (`identification_state`)
------------------------------------------------
Raccordé le 29/11 à **la** règle des exports, `identification.identification_state`
(colonne `identification_state` de session.csv) : chaque poisson du bilan est
« identifié », « à identifier » ou « non identifiable », par la même fonction,
fiche par fiche. Un poisson identifié au genre (ou à la famille) reste
« identifié » dans la règle : ce n'est pas un quatrième état, c'est le rang
retenu (`rank`), dit sous son nom (« au genre seulement »). Avant, ces trois
cas et les propositions non relues tombaient tous dans « Sans espèce validée ».

Longueurs douteuses (`length_doubtful`)
---------------------------------------
Raccordé le 29/11 (recette finale) à **la** règle de la fiche et du
registre, `measurement_doubt.length_doubt` : une longueur douteuse,
confirmée (« Garder cette longueur quand même ») ou non, est marquée sur sa
ligne (`length_doubtful`, raison dans `length_doubt_text`), comptée à part
(`doubtful_length_count`) et EXCLUE par défaut des statistiques : médiane,
moyenne et min - max par espèce, histogramme. Les mêmes chiffres, longueurs
douteuses comprises, sont dans `with_doubtful` : l'écran les montre sur
demande, sans relancer le calcul. Avant, 92 926 mm étirait l'histogramme de
400 à 92 800 mm et faussait la moyenne de son espèce sans un mot.

Tout se calcule en lecture seule, sans Qt : l'appelant le lance hors du fil
de l'interface.
"""

from __future__ import annotations

import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import frame_ref as frame_ref_mod
from .event_types import SCOPE_INTERVAL, icon_of
from .identification import (
    IDENTIFICATION_STATES,
    STATE_IDENTIFIED,
    STATE_TO_IDENTIFY,
    STATE_UNIDENTIFIABLE,
    authoritative_identification_clause,
    identification_state,
)
from .measurement_doubt import MEASUREMENT_CHECK_KEY, length_doubt
from .models import (
    CaptureSession,
    EventType,
    MediaAsset,
    SessionMediaPair,
    SpatialAnnotation,
    TaxonNode,
    Track,
)

# Rang retenu pour le tableau « Espèces » : seules les déterminations
# autoritaires à l'espèce comptent (même règle que l'export d'entraînement).
SPECIES_RANK = "species"

# Classe de l'histogramme des longueurs : 50 mm si les données s'y prêtent,
# sinon le pas « rond » le plus proche qui donne entre 6 et 16 classes.
DEFAULT_BIN_MM = 50
BIN_STEPS_MM = (5, 10, 20, 25, 50, 100, 200)
MIN_BINS = 6
MAX_BINS = 16

# Couleurs d'espèce : une par taxon, stable d'une session à l'autre (dérivée
# de l'identifiant), lisible sur fond sombre.
SPECIES_PALETTE = (
    "#4ade80", "#60a5fa", "#facc15", "#f472b6", "#a78bfa",
    "#fb923c", "#2dd4bf", "#f87171", "#a3e635", "#38bdf8",
    "#e879f9", "#fbbf24",
)
UNIDENTIFIED_COLOR = "#7e909e"
# Noms des deux groupes sans identification retenue : ceux de l'écran
# (Theme.unidentifiedLabel, Theme.unidentifiableLabel), le même mot que le
# registre de Mesure et de Données. L'export, lui, écrit l'état
# (`identification_state`), donné à côté.
UNIDENTIFIED_LABEL = "Non identifié"
UNIDENTIFIABLE_LABEL = "Non identifiable"
STATE_LABELS = {
    STATE_TO_IDENTIFY: UNIDENTIFIED_LABEL,
    STATE_UNIDENTIFIABLE: UNIDENTIFIABLE_LABEL,
}
# Pluriel de chaque état, pour les comptes du bilan (« 2 identifiés »).
STATE_PLURALS = {
    STATE_IDENTIFIED: "identifiés",
    STATE_TO_IDENTIFY: "à identifier",
    STATE_UNIDENTIFIABLE: "non identifiables",
}
# Rang retenu d'un poisson identifié au-dessus de l'espèce, dit sous son nom.
RANK_NOTES = {
    "genus": "au genre seulement",
    "family": "à la famille seulement",
}
# Autre rang au-dessus de l'espèce (ordre, sous-famille…).
HIGHER_RANK_NOTE = "au-dessus de l'espèce seulement"
IDENTIFICATION_SEPARATOR = " · "
# Ordre du tableau : identifiés à l'espèce, au genre, plus haut, puis à
# identifier, puis non identifiables.
RANK_ORDER = {SPECIES_RANK: 0, "genus": 1}

# Durée d'un événement : seuls les intervalles ont une durée.
SCOPE_INSTANT = ("instant", "point", "ponctuel")

# Libellé d'une prise, le même partout (bilan, liste, export).
TAKE_LABEL = "Prise {n}"


def species_color(taxon_id: Optional[str]) -> str:
    """Couleur stable d'une espèce (gris pour « sans espèce »)."""
    if not taxon_id:
        return UNIDENTIFIED_COLOR
    total = sum((index + 1) * ord(char) for index, char in enumerate(str(taxon_id)))
    return SPECIES_PALETTE[total % len(SPECIES_PALETTE)]


def take_label(position: int) -> str:
    return TAKE_LABEL.format(n=int(position) + 1)


def time_text(frame: Optional[int], fps: Optional[float]) -> str:
    """« 05:02 » (minutes:secondes) ; « 1:02:03 » au-delà d'une heure."""
    if frame is None or not fps or fps <= 0:
        return ""
    total = int(max(0, frame) / float(fps))
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


# ── Comptage des événements (source unique) ─────────────────────────────────


@dataclass
class EventCounts:
    """Événements d'un ensemble de vidéos, par type, par piste, par poisson."""

    total: int = 0
    # clé de type -> nombre
    by_type: Dict[str, int] = field(default_factory=dict)
    # clé de type -> nombre d'images couvertes par les intervalles
    frames_by_type: Dict[str, int] = field(default_factory=dict)
    # clé de type -> durée en secondes (intervalles seulement)
    seconds_by_type: Dict[str, float] = field(default_factory=dict)
    # piste -> [(clé, nombre)]
    by_track: Dict[str, Counter] = field(default_factory=dict)
    # poisson (annotation) -> [clés des événements posés sur sa fiche, sans
    # piste : `fish_events` et anciens drapeaux]
    flags_by_annotation: Dict[str, List[str]] = field(default_factory=dict)
    # média -> nombre (pour « par prise »)
    by_media: Dict[str, int] = field(default_factory=dict)
    # événements portés par une piste / posés sur la fiche d'un poisson
    dated: int = 0
    flags: int = 0


def count_events(db: Session, media_ids: Sequence[str]) -> EventCounts:
    """Compte les événements des vidéos `media_ids` (voir l'en-tête).

    Une seule lecture : `fish_events.count_events`, la fonction de la fiche,
    de la frise et du registre. Ce qui suit ne fait que ranger son résultat.
    """
    from . import fish_events as fe

    out = EventCounts()
    ids = [str(m) for m in media_ids if m]
    if not ids:
        return out
    fps_of = {
        mid: (float(fps) if fps else None)
        for mid, fps in db.execute(
            select(MediaAsset.id, MediaAsset.fps).where(MediaAsset.id.in_(ids))
        ).all()
    }
    counted = fe.count_events(db, media_ids=ids)
    by_type: Counter = Counter()
    frames: Counter = Counter()
    seconds: Dict[str, float] = defaultdict(float)
    by_media: Counter = Counter()
    for event in counted["events"]:
        key = event["key"] or "event"
        media_id = event["media_id"]
        by_type[key] += 1
        by_media[media_id] += 1
        if event["kind"] == fe.KIND_TRACK:
            out.dated += 1
            out.by_track.setdefault(event["track_id"], Counter())[key] += 1
        else:
            out.flags += 1
            out.flags_by_annotation.setdefault(event["annotation_id"], []).append(key)
        start, end = event["frame_start"], event["frame_end"]
        if event["scope"] == SCOPE_INTERVAL and start is not None and end is not None:
            span = abs(int(end) - int(start)) + 1
            frames[key] += span
            fps = fps_of.get(media_id)
            if fps:
                seconds[key] += span / fps
    out.total = int(counted["total"])
    out.by_type = dict(by_type)
    out.frames_by_type = dict(frames)
    out.seconds_by_type = dict(seconds)
    out.by_media = dict(by_media)
    return out


def fish_event_count(counts: EventCounts, ann_id: str, track_id: Optional[str]) -> Counter:
    """Événements d'un poisson, comme sa fiche : sa piste et sa fiche."""
    out: Counter = Counter()
    if track_id and track_id in counts.by_track:
        out.update(counts.by_track[track_id])
    for key in counts.flags_by_annotation.get(ann_id, []):
        out[key] += 1
    return out


# ── Espèces ─────────────────────────────────────────────────────────────────


def species_counts(db: Session, media_ids: Sequence[str]) -> List[Dict[str, Any]]:
    """Effectif par espèce validée, du plus fréquent au plus rare.

    Même règle que la liste des sessions : rang espèce, identification
    autoritaire (relue par un humain).
    """
    ids = [str(m) for m in media_ids if m]
    if not ids:
        return []
    rows = db.execute(
        select(TaxonNode.id, TaxonNode.scientific_name, func.count(SpatialAnnotation.id))
        .join(SpatialAnnotation, SpatialAnnotation.taxon_node_id == TaxonNode.id)
        .where(
            SpatialAnnotation.media_id.in_(ids),
            TaxonNode.rank == SPECIES_RANK,
            authoritative_identification_clause(SpatialAnnotation),
        )
        .group_by(TaxonNode.id, TaxonNode.scientific_name)
        .order_by(func.count(SpatialAnnotation.id).desc(), TaxonNode.scientific_name)
    ).all()
    return [
        {"taxon_id": taxon_id, "name": name, "count": int(count)}
        for taxon_id, name, count in rows
    ]


# ── Histogramme ─────────────────────────────────────────────────────────────


def choose_bin_mm(lengths: Sequence[float]) -> int:
    """Largeur de classe : 50 mm si cela donne entre 6 et 16 classes."""
    values = [float(v) for v in lengths if v is not None and v > 0]
    if not values:
        return DEFAULT_BIN_MM
    low, high = min(values), max(values)
    span = max(high - low, 1.0)

    def bins_for(step: int) -> int:
        return int(math.floor(high / step) - math.floor(low / step)) + 1

    if MIN_BINS <= bins_for(DEFAULT_BIN_MM) <= MAX_BINS:
        return DEFAULT_BIN_MM
    best = min(BIN_STEPS_MM, key=lambda step: (
        0 if MIN_BINS <= bins_for(step) <= MAX_BINS else 1,
        abs(bins_for(step) - 10),
        abs(step - span / 10),
    ))
    return int(best)


def length_histogram(lengths: Sequence[float], bin_mm: Optional[int] = None,
                     doubtful: Sequence[float] = ()) -> Dict[str, Any]:
    """Classes [début, fin[ couvrant les longueurs mesurées (sans trou).

    `doubtful` : celles de `lengths` qui sont douteuses ; chaque classe dit
    combien elle en porte (`doubtful`), pour les peindre à part.
    """
    values = sorted(float(v) for v in lengths if v is not None and v > 0)
    step = int(bin_mm or choose_bin_mm(values))
    if not values:
        return {"bin_mm": step, "bins": [], "max_count": 0}
    first = int(math.floor(values[0] / step)) * step
    last = int(math.floor(values[-1] / step)) * step
    counts: Counter = Counter(int(math.floor(v / step)) * step for v in values)
    doubts: Counter = Counter(
        int(math.floor(float(v) / step)) * step for v in doubtful if v is not None and v > 0)
    bins = [
        {"start": start, "end": start + step, "count": int(counts.get(start, 0)),
         "doubtful": int(doubts.get(start, 0))}
        for start in range(first, last + step, step)
    ]
    return {"bin_mm": step, "bins": bins, "max_count": max(b["count"] for b in bins)}


def _length_stats(values: Sequence[float]) -> Dict[str, Any]:
    """Moyenne, min - max et nombre d'un groupe de longueurs."""
    return {
        "measured_count": len(values),
        "mean_length_mm": _round(statistics.fmean(values)) if values else None,
        "min_length_mm": _round(min(values)) if values else None,
        "max_length_mm": _round(max(values)) if values else None,
    }


# ── Bilan complet ───────────────────────────────────────────────────────────


def _absolute_frame(ann: SpatialAnnotation, offset: Optional[int]) -> Optional[int]:
    return frame_ref_mod.to_absolute(ann.frame_index, ann.frame_ref, offset)


def _measurement_trace(ann: SpatialAnnotation) -> Dict[str, Any]:
    """Trace du doute gardée avec la longueur (`geometry_json`), ou {}."""
    try:
        geometry = json.loads(ann.geometry_json or "{}")
    except (TypeError, ValueError):
        return {}
    trace = geometry.get(MEASUREMENT_CHECK_KEY) if isinstance(geometry, dict) else None
    return dict(trace) if isinstance(trace, dict) else {}


def registration_numbers(rows: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """Numéro de chaque poisson (`ann_id` -> 1, 2, …) dans l'ordre
    d'enregistrement (`created_at`) : le même au registre de Mesure, sur
    l'image et au bilan. À date égale, l'identifiant départage."""
    order = sorted(
        range(len(rows)),
        key=lambda i: (str(rows[i].get("created_at") or ""), str(rows[i].get("ann_id") or "")),
    )
    return {str(rows[i].get("ann_id") or i): rank + 1 for rank, i in enumerate(order)}


def _round(value: Optional[float], digits: int = 1) -> Optional[float]:
    return None if value is None else round(float(value), digits)


def identification_groups(states: Counter, ranks: Counter) -> List[Dict[str, Any]]:
    """Comptes par état, dans l'ordre des exports, avec leurs mots.

    `states` : état -> nombre de poissons ; `ranks` : rang -> nombre de
    poissons identifiés à ce rang. Le groupe « identifié » porte le détail
    par rang : `species_count`, `genus_count` et `above_species` (chaque
    rang au-dessus de l'espèce, avec la note de sa ligne : « au genre
    seulement », « à la famille seulement »).
    """
    out = []
    for state in IDENTIFICATION_STATES:
        group = {
            "state": state,
            "label": STATE_LABELS.get(state, state),
            "plural": STATE_PLURALS[state],
            "count": int(states.get(state, 0)),
        }
        if state == STATE_IDENTIFIED:
            group["species_count"] = int(ranks.get(SPECIES_RANK, 0))
            group["genus_count"] = int(ranks.get("genus", 0))
            above = sorted(
                (rank for rank in ranks if rank and rank != SPECIES_RANK and ranks[rank] > 0),
                key=lambda rank: (RANK_ORDER.get(rank, len(RANK_ORDER)), rank),
            )
            group["above_species"] = [
                {"rank": rank, "note": rank_note(rank), "count": int(ranks[rank])}
                for rank in above
            ]
        out.append(group)
    return out


NBSP = " "


def _unbroken(text: str) -> str:
    return text.replace(" ", NBSP)


def identification_text(groups: Sequence[Dict[str, Any]]) -> str:
    """La ligne du bilan, avec les mots de l'export.

    « 2 identifiés, dont 1 au genre seulement · 1 à identifier · 1 non
    identifiable ». Les états absents ne sont pas cités ; vide sans poisson.
    """
    parts = []
    for group in groups:
        count = int(group.get("count") or 0)
        if count <= 0:
            continue
        # Un nombre et son état ne se séparent pas d'une ligne à l'autre
        # (« 2 à / identifier ») : espaces insécables dans le morceau.
        text = _unbroken(f"{count} {group['state'] if count == 1 else group['plural']}")
        details = [_unbroken(f"{rank['count']} {rank['note']}")
                   for rank in group.get("above_species") or []]
        if details:
            text += ", dont " + " et ".join(details)
        parts.append(text)
    return IDENTIFICATION_SEPARATOR.join(parts)


def rank_note(rank: Optional[str]) -> str:
    """« au genre seulement » ; vide pour l'espèce."""
    if not rank or rank == SPECIES_RANK:
        return ""
    return RANK_NOTES.get(rank, HIGHER_RANK_NOTE)


def empty_summary(session_id: str = "") -> Dict[str, Any]:
    return {
        "session_id": session_id,
        # « session » (une) ou « sessions » (bilan additionné, D18).
        "scope": "session",
        "fish_count": 0,
        "species_count": 0,
        "measured_count": 0,
        "median_length_mm": None,
        # Longueurs douteuses : comptées à part, hors des statistiques.
        "doubtful_length_count": 0,
        "with_doubtful": {"median_length_mm": None, "histogram": length_histogram([]),
                          "species": {}},
        "event_count": 0,
        "dated_event_count": 0,
        "flag_event_count": 0,
        "take_count": 0,
        "measured_take_count": 0,
        "track_count": 0,
        "species": [],
        "identification": identification_groups(Counter(), Counter()),
        "identification_text": "",
        "histogram": length_histogram([]),
        "event_types": [],
        "takes": [],
        "fish": [],
    }


def session_summary(db: Session, session_id: str) -> Dict[str, Any]:
    """Tout le bilan d'une session, en une passe de lecture.

    Clés : ``fish_count, species_count, measured_count, median_length_mm,
    event_count, take_count, measured_take_count, track_count`` (tuiles),
    ``species`` (tableau : un groupe par taxon retenu, puis « à
    identifier » et « non identifiable »), ``identification`` (comptes par
    état, voir `identification_groups`), ``histogram``, ``event_types``,
    ``takes`` et ``fish`` (liste des poissons, avec prise, image, état et
    événements). Longueurs douteuses (voir l'en-tête) : ``fish[*].
    length_doubtful`` et ``length_doubt_text``, ``doubtful_length_count``,
    ``species[*].doubtful_count`` ; médiane, histogramme et statistiques par
    espèce les excluent, ``with_doubtful`` les comprend.
    """
    from . import sessions as sessions_mod

    capture = db.get(CaptureSession, session_id)
    if capture is None:
        return empty_summary(session_id)
    pairs = sessions_mod.media_pairs(db, capture.id)
    media_ids = sessions_mod.session_media_ids(db, capture)
    out = empty_summary(capture.id)
    out["take_count"] = len(pairs)
    # D17 : la calibration de chaque prise, dite par prise (« Par prise »).
    from .calibrations import calibration_label, session_calibration_slots, slot_number_for

    slots = session_calibration_slots(db, capture.id)
    several = len(slots) > 1

    def calib_of(pair: SessionMediaPair) -> str:
        if not several:
            return ""
        return calibration_label(slot_number_for(slots, pair.calibration_id, pair.calibration_sha256))

    if not media_ids:
        # Numéro d'une prise : sa position figée (F12), jamais son rang.
        out["takes"] = [
            {"pair_id": p.id, "position": int(p.position), "label": take_label(p.position),
             "calibration_label": calib_of(p),
             "fish_count": 0, "event_count": 0, "measured": False}
            for p in pairs
        ]
        return out

    # Prise de chaque vidéo (gauche et droite d'une prise vont ensemble).
    take_of_media: Dict[str, int] = {}
    pair_of_media: Dict[str, str] = {}
    position_of_index = {index: int(pair.position) for index, pair in enumerate(pairs)}
    for index, pair in enumerate(pairs):
        for media_id in (pair.left_media_id, pair.right_media_id):
            if media_id:
                take_of_media[media_id] = index
                pair_of_media[media_id] = pair.id

    medias = {
        m.id: m for m in db.scalars(select(MediaAsset).where(MediaAsset.id.in_(media_ids)))
    }
    offsets = {mid: sessions_mod.frame_offset_for_media(db, mid) for mid in media_ids}
    events = count_events(db, media_ids)
    catalog = {et.key: et for et in db.scalars(select(EventType))}

    # La règle de comptage unique (registre, page Données, exports).
    annotations = list(db.scalars(
        sessions_mod.session_annotations_query(db, capture)
        .order_by(SpatialAnnotation.frame_index, SpatialAnnotation.created_at, SpatialAnnotation.id)
    ))
    taxon_ids = {ann.taxon_node_id for ann in annotations if ann.taxon_node_id}
    taxa = {
        t.id: t for t in db.scalars(select(TaxonNode).where(TaxonNode.id.in_(taxon_ids)))
    } if taxon_ids else {}

    fish_rows: List[Dict[str, Any]] = []
    species_rows: Dict[str, Dict[str, Any]] = {}
    species_tracks: Dict[str, set] = defaultdict(set)
    # Longueurs retenues pour les statistiques, et longueurs douteuses.
    lengths: List[float] = []
    doubtful_lengths: List[float] = []
    states: Counter = Counter()
    ranks: Counter = Counter()
    for ann in annotations:
        # La règle des exports, fiche par fiche (voir l'en-tête).
        state = identification_state(ann)
        identified = state == STATE_IDENTIFIED
        taxon = taxa.get(ann.taxon_node_id) if identified else None
        rank = (taxon.rank or "") if taxon is not None else ""
        states[state] += 1
        if identified:
            ranks[rank] += 1
        # Clé de groupe : le taxon retenu, sinon l'état.
        key = str(ann.taxon_node_id) if identified else state
        label = (
            (taxon.common_name or taxon.scientific_name) if taxon is not None
            else (key if identified else STATE_LABELS[state])
        )
        abs_frame = _absolute_frame(ann, offsets.get(ann.media_id))
        media = medias.get(ann.media_id)
        fps = float(media.fps) if media is not None and media.fps else None
        fish_events = fish_event_count(events, ann.id, ann.track_id)
        event_total = int(sum(fish_events.values()))
        take_index = take_of_media.get(ann.media_id, -1)
        length = float(ann.measurement_mm) if ann.measurement_mm else None
        # La règle de la fiche et du registre, relue sur la trace gardée.
        doubt = length_doubt(length, _measurement_trace(ann)) if length is not None else {}
        doubtful = bool(doubt.get("flagged"))
        if length is not None:
            (doubtful_lengths if doubtful else lengths).append(length)
        summary_parts = []
        for event_key, count in sorted(fish_events.items(), key=lambda kv: (-kv[1], kv[0])):
            kind = catalog.get(event_key)
            # Nom propre à l'événement : `label` porte le nom du poisson.
            event_label = kind.label if kind is not None else event_key
            summary_parts.append(event_label if count == 1 else f"{event_label} × {count}")
        first_key = next(iter(sorted(fish_events, key=lambda k: (-fish_events[k], k))), "")
        first_kind = catalog.get(first_key)
        crop = str(ann.crop_path or "")
        fish_rows.append({
            "ann_id": ann.id,
            "created_at": ann.created_at.isoformat() if ann.created_at else "",
            "media_id": ann.media_id,
            "pair_id": pair_of_media.get(ann.media_id, ""),
            "take_index": take_index,
            "take_label": take_label(position_of_index[take_index]) if take_index >= 0 else "",
            "frame_abs": abs_frame,
            "time_text": time_text(abs_frame, fps),
            "taxon_id": key if identified else "",
            "species_key": key,
            "identification_state": state,
            "unidentifiable": state == STATE_UNIDENTIFIABLE,
            "rank": rank,
            "rank_note": rank_note(rank) if identified else "",
            "common_name": (taxon.common_name or "") if taxon is not None else "",
            "scientific_name": taxon.scientific_name if taxon is not None else "",
            "species_label": label,
            "color": species_color(key if identified else ""),
            "length_mm": _round(length),
            # Longueur non arrondie : le bilan de plusieurs sessions refait
            # médiane et statistiques dessus, comme ici (D18).
            "length_exact_mm": length,
            "measured": length is not None,
            "length_doubtful": doubtful,
            "length_doubt_confirmed": doubtful and bool(doubt.get("confirmed")),
            "length_doubt_text": str(doubt.get("tooltip") or "") if doubtful else "",
            "event_count": event_total,
            "events_text": ", ".join(summary_parts),
            "event_color": (first_kind.color if first_kind is not None else "") or "",
            "event_icon": icon_of(first_kind) if first_kind is not None else "",
            "has_events": event_total > 0,
            "event_keys": sorted(fish_events),
            "crop_path": crop if crop and Path(crop).is_file() else "",
            "track_id": ann.track_id or "",
        })
        row = species_rows.setdefault(key, {
            "key": key,
            "taxon_id": key if identified else "",
            "identification_state": state,
            "unidentifiable": state == STATE_UNIDENTIFIABLE,
            "rank": rank,
            "rank_note": rank_note(rank) if identified else "",
            "common_name": (taxon.common_name or "") if taxon is not None else "",
            "scientific_name": taxon.scientific_name if taxon is not None else "",
            "label": label,
            "color": species_color(key if identified else ""),
            "count": 0,
            "lengths": [],
            "doubtful_lengths": [],
            "event_count": 0,
            # « Espèce validée » : identifié à l'espèce (tuile « espèces »,
            # liste des sessions). Un genre est identifié, pas une espèce.
            "validated": identified and rank == SPECIES_RANK,
            "identified": identified,
        })
        row["count"] += 1
        if length is not None:
            row["doubtful_lengths" if doubtful else "lengths"].append(length)
        row["event_count"] += len(events.flags_by_annotation.get(ann.id, []))
        if ann.track_id:
            species_tracks[key].add(ann.track_id)

    numbers = registration_numbers(fish_rows)
    for row in fish_rows:
        row["number"] = numbers[str(row["ann_id"])]
    # Liste des poissons dans l'ordre du terrain : prise, puis image.
    fish_rows.sort(key=lambda r: (
        r["take_index"] if r["take_index"] >= 0 else 10 ** 6,
        r["frame_abs"] if r["frame_abs"] is not None else 10 ** 12,
        r["ann_id"],
    ))
    species: List[Dict[str, Any]] = []
    species_with_doubtful: Dict[str, Dict[str, Any]] = {}
    for key, row in species_rows.items():
        # Les événements d'une piste comptent une fois par espèce, même si
        # plusieurs fiches la partagent.
        row["event_count"] += sum(
            sum(events.by_track.get(track_id, Counter()).values())
            for track_id in species_tracks.get(key, ())
        )
        values = row.pop("lengths")
        doubts = row.pop("doubtful_lengths")
        # Par défaut, hors longueurs douteuses ; avec elles, à côté.
        row.update(_length_stats(values))
        row["doubtful_count"] = len(doubts)
        species_with_doubtful[key] = _length_stats(values + doubts)
        species.append(row)
    state_order = {state: index for index, state in enumerate(IDENTIFICATION_STATES)}
    species.sort(key=lambda r: (
        state_order.get(r["identification_state"], len(state_order)),
        RANK_ORDER.get(r["rank"], len(RANK_ORDER)) if r["identified"] else 0,
        -r["count"],
        r["label"].casefold(),
    ))
    top = max((r["count"] for r in species), default=0)
    for row in species:
        row["share"] = round(row["count"] / top, 4) if top else 0.0

    event_types: List[Dict[str, Any]] = []
    for key, count in events.by_type.items():
        kind = catalog.get(key)
        scope = (kind.scope if kind is not None else "interval") or "interval"
        instant = scope in SCOPE_INSTANT
        event_types.append({
            "key": key,
            "label": kind.label if kind is not None else key,
            "color": (kind.color if kind is not None else "") or "#f59e0b",
            "symbol": (kind.symbol if kind is not None else "") or "●",
            "icon": icon_of(kind),
            "custom": not (kind.is_builtin if kind is not None else False),
            "instant": instant,
            "count": int(count),
            "duration_s": None if instant else round(events.seconds_by_type.get(key, 0.0), 1),
            "sort_order": kind.sort_order if kind is not None else 9999,
        })
    event_types.sort(key=lambda r: (-r["count"], r["sort_order"], r["label"].casefold()))

    takes: List[Dict[str, Any]] = []
    fish_by_take = Counter(row["take_index"] for row in fish_rows)
    measured_takes = 0
    for index, pair in enumerate(pairs):
        mids = [m for m in (pair.left_media_id, pair.right_media_id) if m]
        fish = int(fish_by_take.get(index, 0))
        tracks = 0
        if mids:
            tracks = int(db.scalar(select(func.count(Track.id)).where(Track.media_id.in_(mids))) or 0)
        measured = bool(fish or tracks)
        measured_takes += int(measured)
        takes.append({
            "pair_id": pair.id,
            "position": int(pair.position),
            "label": take_label(pair.position),
            "calibration_label": calib_of(pair),
            "fish_count": fish,
            "event_count": int(sum(events.by_media.get(m, 0) for m in mids)),
            "measured": measured,
        })

    groups = identification_groups(states, ranks)
    every_length = lengths + doubtful_lengths
    out.update({
        "fish_count": len(fish_rows),
        "species_count": sum(1 for r in species if r["validated"]),
        # Poissons qui portent une longueur, douteuse ou non.
        "measured_count": len(every_length),
        "median_length_mm": _round(statistics.median(lengths)) if lengths else None,
        "doubtful_length_count": len(doubtful_lengths),
        "with_doubtful": {
            "median_length_mm": (_round(statistics.median(every_length))
                                 if every_length else None),
            "histogram": length_histogram(every_length, doubtful=doubtful_lengths),
            "species": species_with_doubtful,
        },
        "event_count": events.total,
        "dated_event_count": events.dated,
        "flag_event_count": events.flags,
        "measured_take_count": measured_takes,
        "track_count": int(db.scalar(
            select(func.count(Track.id)).where(Track.media_id.in_(media_ids))
        ) or 0),
        "species": species,
        "identification": groups,
        "identification_text": identification_text(groups),
        "histogram": length_histogram(lengths),
        "event_types": event_types,
        "takes": takes,
        "fish": fish_rows,
    })
    return out


# ── Bilan de plusieurs sessions (D18) ───────────────────────────────────────

# Le même bilan, additionné : le tableau « Par prise » devient « Par session »
# (une ligne par session, qui mène à elle), la liste des poissons dit leur
# session à la place de la prise.
SCOPE_SESSION = "session"
SCOPE_SESSIONS = "sessions"


def multi_session_summary(db: Session, session_ids: Sequence[str]) -> Dict[str, Any]:
    """Bilan additionné de plusieurs sessions, mêmes clés que `session_summary`.

    Chaque session est calculée par `session_summary` (la seule règle), puis
    les poissons sont mis bout à bout : médiane, histogramme, statistiques par
    espèce et comptes par état se recalculent sur l'ensemble ; effectifs et
    événements s'additionnent (les sessions n'ont aucune vidéo en commun).
    ``takes`` porte une ligne par session (``session_id``, ``label`` = son
    nom, poissons, espèces, événements) ; ``fish[*].take_index`` est le rang
    de la session et ``take_label`` son nom.
    """
    ids = [str(s) for s in dict.fromkeys(session_ids or []) if s]
    out = empty_summary("")
    out["scope"] = SCOPE_SESSIONS
    out["session_ids"] = ids
    parts: List[tuple] = []
    for sid in ids:
        capture = db.get(CaptureSession, sid)
        if capture is not None:
            parts.append((capture, session_summary(db, sid)))
    out["session_count"] = len(parts)
    fish: List[Dict[str, Any]] = []
    species_meta: Dict[str, Dict[str, Any]] = {}
    species_events: Counter = Counter()
    event_types: Dict[str, Dict[str, Any]] = {}
    sessions_rows: List[Dict[str, Any]] = []
    for index, (capture, part) in enumerate(parts):
        for row in part.get("fish") or []:
            item = dict(row)
            item["take_index"] = index
            item["take_label"] = capture.name
            item["pair_label"] = row.get("take_label", "")
            item["session_id"] = capture.id
            item["session_name"] = capture.name
            fish.append(item)
        for row in part.get("species") or []:
            species_meta.setdefault(row["key"], dict(row))
            species_events[row["key"]] += int(row.get("event_count") or 0)
        for row in part.get("event_types") or []:
            merged = event_types.setdefault(row["key"], {**row, "count": 0, "duration_s": None})
            merged["count"] += int(row.get("count") or 0)
            if row.get("duration_s") is not None:
                merged["duration_s"] = round((merged["duration_s"] or 0.0) + float(row["duration_s"]), 1)
        for key in ("event_count", "dated_event_count", "flag_event_count", "take_count",
                    "measured_take_count", "track_count"):
            out[key] += int(part.get(key) or 0)
        sessions_rows.append({
            "pair_id": "",
            "session_id": capture.id,
            "position": index,
            "label": capture.name,
            "site": capture.site,
            "calibration_label": "",
            "fish_count": int(part.get("fish_count") or 0),
            "species_count": int(part.get("species_count") or 0),
            "event_count": int(part.get("event_count") or 0),
            # Même règle que la ligne d'une prise : un poisson ou une piste.
            "measured": int(part.get("measured_take_count") or 0) > 0,
        })
    def exact(row: Dict[str, Any]) -> float:
        value = row.get("length_exact_mm")
        return float(value if value is not None else row["length_mm"])

    lengths = [exact(f) for f in fish if f.get("measured") and not f.get("length_doubtful")]
    doubts = [exact(f) for f in fish if f.get("measured") and f.get("length_doubtful")]
    states: Counter = Counter(f["identification_state"] for f in fish)
    ranks: Counter = Counter(f["rank"] for f in fish if f["identification_state"] == STATE_IDENTIFIED)
    species: List[Dict[str, Any]] = []
    with_doubtful: Dict[str, Dict[str, Any]] = {}
    for key, meta in species_meta.items():
        group = [f for f in fish if f.get("species_key") == key]
        kept = [exact(f) for f in group if f.get("measured") and not f.get("length_doubtful")]
        doubtful = [exact(f) for f in group if f.get("measured") and f.get("length_doubtful")]
        row = {k: v for k, v in meta.items() if k not in (
            "measured_count", "mean_length_mm", "min_length_mm", "max_length_mm", "share")}
        row.update(_length_stats(kept))
        row["count"] = len(group)
        row["doubtful_count"] = len(doubtful)
        row["event_count"] = int(species_events[key])
        with_doubtful[key] = _length_stats(kept + doubtful)
        species.append(row)
    state_order = {state: index for index, state in enumerate(IDENTIFICATION_STATES)}
    species.sort(key=lambda r: (
        state_order.get(r["identification_state"], len(state_order)),
        RANK_ORDER.get(r["rank"], len(RANK_ORDER)) if r["identified"] else 0,
        -r["count"],
        str(r["label"]).casefold(),
    ))
    top = max((r["count"] for r in species), default=0)
    for row in species:
        row["share"] = round(row["count"] / top, 4) if top else 0.0
    groups = identification_groups(states, ranks)
    every = lengths + doubts
    out.update({
        "fish_count": len(fish),
        "species_count": sum(1 for r in species if r["validated"]),
        "measured_count": len(every),
        "median_length_mm": _round(statistics.median(lengths)) if lengths else None,
        "doubtful_length_count": len(doubts),
        "with_doubtful": {
            "median_length_mm": _round(statistics.median(every)) if every else None,
            "histogram": length_histogram(every, doubtful=doubts),
            "species": with_doubtful,
        },
        "species": species,
        "identification": groups,
        "identification_text": identification_text(groups),
        "histogram": length_histogram(lengths),
        "event_types": sorted(event_types.values(),
                              key=lambda r: (-r["count"], r.get("sort_order", 9999),
                                             str(r["label"]).casefold())),
        "takes": sessions_rows,
        "fish": fish,
    })
    return out
