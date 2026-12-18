"""Événements d'un poisson : une seule lecture, un seul compte.

Le problème vécu (retours du 23/11 et du 27/11) : la fiche du poisson, la
frise sous les vidéos, le registre et le bilan lisaient quatre sources
différentes et ne disaient pas le même nombre de bouchées. Une bouchée posée
sans suivi n'était qu'un drapeau unique, sans date (`spatial_behavior_flags`).

Ce module donne :

- une table neuve, `fish_events`, pour les événements datés posés sur un
  poisson qui n'a pas de piste (instant ou durée). Un poisson suivi garde ses
  événements sur sa piste (`temporal_events`), comme avant ;
- **la** fonction de lecture, `events_for_media`, qui ramène les trois
  origines (piste, poisson, ancien drapeau) au même format, en index absolu ;
- **la** fonction de compte, `tally`, et la phrase de résumé, `summary_line`.

Tout écran ou export qui compte des événements passe par ces fonctions.

Les anciens drapeaux restent en base, lus et comptés comme un instant à
l'image du poisson : aucune migration destructive.

Évolution du modèle à proposer à l'équipe qui tient `models.py` : rendre
`temporal_events.track_id` facultatif et y ajouter `spatial_annotation_id`.
`fish_events` pourrait alors y être reversée telle quelle (mêmes colonnes).
"""

from __future__ import annotations

import uuid
from collections import OrderedDict, defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import DateTime, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import frame_ref as fref
from .event_types import (
    SCOPE_INTERVAL, SCOPE_POINT, get_by_key, icon_from, icon_of, is_point_scope,
)
from .models import (
    Base,
    EventType,
    SpatialAnnotation,
    SpatialBehaviorFlag,
    TemporalEvent,
    Track,
    TrackSample,
)

# Origine d'un événement, telle qu'elle sort de `events_for_media`.
KIND_TRACK = "track"
KIND_FISH = "fish"
KIND_FLAG = "flag"

SOURCE_MANUAL = "manual"

# État du trajet d'une durée, tel que la liste datée de la fiche le dit :
# rien (trajet sur toute la durée), « sans trajet », « partiel » (le trajet
# s'arrête avant la fin). `STATE_BARE` : la ligne d'un trajet sans durée.
STATE_COMPLETE = ""
STATE_NO_TRACK = "sans trajet"
STATE_PARTIAL = "partiel"
STATE_BARE = "trajet"
DEFAULT_COLOR = "#f59e0b"
DEFAULT_SYMBOL = "●"


class FishEvent(Base):
    """Événement daté posé sur un poisson enregistré, sans piste.

    Pas de clé étrangère déclarée vers `spatial_annotations` : supprimer une
    observation ne doit jamais échouer à cause d'une table qu'un autre module
    ignore. `delete_for_annotation` fait le ménage, et une ligne orpheline est
    simplement ignorée à la lecture.
    """

    __tablename__ = "fish_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    spatial_annotation_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    media_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    frame_start: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_end: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_ref: Mapped[str] = mapped_column(String, default=fref.FRAME_REF_ABSOLUTE)
    source: Mapped[str] = mapped_column(String, default=SOURCE_MANUAL)
    author: Mapped[Optional[str]] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


def ensure_table(session: Session) -> None:
    """Crée `fish_events` si la base ne l'a pas encore.

    Vérifié à chaque appel (une lecture de `sqlite_master`) plutôt que mis en
    cache : une base recréée au même chemin (restauration, tests) doit
    retrouver sa table.
    """
    FishEvent.__table__.create(bind=session.connection(), checkfirst=True)


# ── Écriture ──────────────────────────────────────────────────────────────


def add_fish_event(
    session: Session,
    *,
    annotation_id: str,
    event_type: str,
    frame_start: int,
    frame_end: Optional[int] = None,
    author: Optional[str] = None,
    frame_ref: str = fref.FRAME_REF_ABSOLUTE,
) -> FishEvent:
    """Pose un instant (`frame_end` absent) ou une durée sur un poisson.

    La portée du type fait foi : un type ponctuel refuse une durée, un type
    de durée refuse un instant. Les bornes sont des index ABSOLUS.
    """
    ensure_table(session)
    annotation = session.get(SpatialAnnotation, str(annotation_id or ""))
    if annotation is None:
        raise ValueError("Poisson introuvable : enregistrez-le d'abord")
    key = (event_type or "").strip()
    kind = get_by_key(session, key) if key else None
    if kind is None:
        raise ValueError(f"Type d'événement inconnu : {key or '(vide)'}")
    start = int(frame_start)
    end = start if frame_end is None else int(frame_end)
    if end < start:
        start, end = end, start
    point = is_point_scope(kind.scope)
    if point and end != start:
        raise ValueError("Un type ponctuel se pose à un instant, pas sur une durée")
    if not point and frame_end is None:
        raise ValueError("Ce type se pose sur une durée : marquez son début et sa fin")
    if author is None:
        from .annotators import current_author_name

        author = current_author_name(session)
    row = FishEvent(
        id=str(uuid.uuid4()),
        spatial_annotation_id=annotation.id,
        media_id=annotation.media_id,
        event_type=key,
        frame_start=start,
        frame_end=end,
        frame_ref=frame_ref or fref.FRAME_REF_ABSOLUTE,
        source=SOURCE_MANUAL,
        author=(author or "").strip() or None,
    )
    session.add(row)
    session.flush()
    return row


def delete_fish_event(session: Session, event_id: str) -> bool:
    ensure_table(session)
    row = session.get(FishEvent, str(event_id or ""))
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return True


def delete_for_annotation(session: Session, annotation_id: str) -> int:
    """Retire les événements d'un poisson supprimé ; renvoie leur nombre."""
    ensure_table(session)
    rows = session.scalars(
        select(FishEvent).where(FishEvent.spatial_annotation_id == str(annotation_id))
    ).all()
    for row in rows:
        session.delete(row)
    session.flush()
    return len(rows)


def count_by_type(session: Session) -> Dict[str, int]:
    """Usage de chaque type dans `fish_events` (catalogue, retrait d'un type)."""
    ensure_table(session)
    out: Dict[str, int] = defaultdict(int)
    for key in session.scalars(select(FishEvent.event_type)):
        out[str(key)] += 1
    return dict(out)


# ── Lecture : la source unique ────────────────────────────────────────────


def _catalog(session: Session) -> Dict[str, EventType]:
    return {kind.key: kind for kind in session.scalars(select(EventType))}


def _scope_of(kind: Optional[EventType], start: Optional[int], end: Optional[int]) -> str:
    if kind is not None:
        return SCOPE_POINT if is_point_scope(kind.scope) else SCOPE_INTERVAL
    return SCOPE_POINT if start is not None and start == end else SCOPE_INTERVAL


def _event(
    *,
    event_id: str,
    kind_name: str,
    key: str,
    kind: Optional[EventType],
    start: Optional[int],
    end: Optional[int],
    frame_ref_source: str,
    media_id: str,
    track_id: str = "",
    annotation_id: str = "",
    source: str = SOURCE_MANUAL,
    author: Optional[str] = None,
    created_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    scope = _scope_of(kind, start, end)
    return {
        "id": event_id,
        "kind": kind_name,
        "key": key,
        "label": kind.label if kind is not None else (key or "Événement"),
        "symbol": (kind.symbol if kind is not None else "") or DEFAULT_SYMBOL,
        "icon": icon_of(kind),
        "color": (kind.color if kind is not None else "") or DEFAULT_COLOR,
        "shortcut": (kind.shortcut or "") if kind is not None else "",
        "sort_order": int(kind.sort_order or 0) if kind is not None else 0,
        "scope": scope,
        "frame_start": start,
        "frame_end": end,
        "frame_ref_source": frame_ref_source,
        "media_id": media_id,
        "track_id": track_id or "",
        "annotation_id": annotation_id or "",
        "annotation_ids": [annotation_id] if annotation_id else [],
        "source": source or SOURCE_MANUAL,
        "author": author or "",
        "created_at": created_at.isoformat() if created_at else "",
        # Un ancien drapeau n'a pas de date propre : il est daté à l'image du
        # poisson, et l'écran le dit.
        "legacy": kind_name == KIND_FLAG,
    }


def events_for_media(
    session: Session,
    media_ids: Iterable[str],
    *,
    offsets: Optional[Dict[str, Optional[int]]] = None,
) -> List[Dict[str, Any]]:
    """Tous les événements des médias, quelle que soit leur origine.

    Trois origines, un format :
    - `temporal_events` sur une piste du média (`kind="track"`), rattachés à
      chaque poisson enregistré qui porte cette piste ;
    - `fish_events` posés sur un poisson sans piste (`kind="fish"`) ;
    - anciens `spatial_behavior_flags` (`kind="flag"`), datés à l'image du
      poisson.

    Les frames sortent en index ABSOLU ; une ligne historique dont le décalage
    est inconnu garde `frame_start=None` (elle est comptée, pas placée).
    """
    wanted = sorted({str(m) for m in media_ids if m})
    if not wanted:
        return []
    ensure_table(session)
    from . import sessions as sessions_mod

    cache = dict(offsets or {})
    current_sync = fref.timeline_offset()

    def offset_for(media_id: str) -> Optional[int]:
        if media_id not in cache:
            frozen = sessions_mod.frame_offset_for_media(session, media_id)
            cache[media_id] = frozen if frozen is not None else current_sync
        return cache[media_id]

    def absolute(value: Optional[int], ref: Optional[str], media_id: str) -> Optional[int]:
        if value is None:
            return None
        return fref.to_absolute(int(value), fref.normalize(ref), offset_for(media_id))

    catalog = _catalog(session)
    annotations = session.scalars(
        select(SpatialAnnotation).where(SpatialAnnotation.media_id.in_(wanted))
    ).all()
    by_track: Dict[str, List[str]] = defaultdict(list)
    for ann in annotations:
        if ann.track_id:
            by_track[str(ann.track_id)].append(ann.id)
    known_annotations = {ann.id: ann for ann in annotations}

    out: List[Dict[str, Any]] = []
    for event, track in session.execute(
        select(TemporalEvent, Track)
        .join(Track, TemporalEvent.track_id == Track.id)
        .where(Track.media_id.in_(wanted))
        .order_by(TemporalEvent.frame_start, TemporalEvent.id)
    ).all():
        ref = getattr(event, "frame_ref", None)
        row = _event(
            event_id=event.id, kind_name=KIND_TRACK, key=event.event_type or "",
            kind=catalog.get(event.event_type or ""),
            start=absolute(event.frame_start, ref, track.media_id),
            end=absolute(event.frame_end, ref, track.media_id),
            frame_ref_source=fref.normalize(ref), media_id=track.media_id,
            track_id=track.id, source=event.source, author=event.author,
            created_at=event.created_at,
        )
        owners = sorted(by_track.get(track.id, []))
        row["annotation_ids"] = owners
        row["annotation_id"] = owners[0] if owners else ""
        out.append(row)

    for event in session.scalars(
        select(FishEvent).where(FishEvent.media_id.in_(wanted))
    ).all():
        ann = known_annotations.get(event.spatial_annotation_id)
        if ann is None:
            continue  # poisson supprimé hors de ce module : ligne ignorée
        out.append(_event(
            event_id=event.id, kind_name=KIND_FISH, key=event.event_type,
            kind=catalog.get(event.event_type),
            start=absolute(event.frame_start, event.frame_ref, event.media_id),
            end=absolute(event.frame_end, event.frame_ref, event.media_id),
            frame_ref_source=fref.normalize(event.frame_ref), media_id=event.media_id,
            track_id=ann.track_id or "", annotation_id=ann.id, source=event.source,
            author=event.author, created_at=event.created_at,
        ))

    for flag in session.scalars(
        select(SpatialBehaviorFlag)
        .join(SpatialAnnotation, SpatialBehaviorFlag.spatial_annotation_id == SpatialAnnotation.id)
        .where(SpatialAnnotation.media_id.in_(wanted))
    ).all():
        ann = known_annotations.get(flag.spatial_annotation_id)
        if ann is None:
            continue
        frame = absolute(ann.frame_index, getattr(ann, "frame_ref", None), ann.media_id)
        out.append(_event(
            event_id=f"flag:{ann.id}:{flag.event_type}", kind_name=KIND_FLAG,
            key=flag.event_type, kind=catalog.get(flag.event_type),
            start=frame, end=frame, frame_ref_source=fref.normalize(getattr(ann, "frame_ref", None)),
            media_id=ann.media_id, track_id=ann.track_id or "", annotation_id=ann.id,
            author=flag.author, created_at=flag.created_at,
        ))
        out[-1]["scope"] = SCOPE_POINT

    out.sort(key=_chronological)
    return out


def _chronological(event: Dict[str, Any]) -> tuple:
    start = event.get("frame_start")
    return (start is None, start if start is not None else 0, str(event.get("id")))


def events_by_annotation(
    session: Session, annotation_ids: Iterable[str],
) -> Dict[str, List[Dict[str, Any]]]:
    """Événements de chaque poisson demandé, par la lecture unique."""
    ids = [str(a) for a in annotation_ids if a]
    out: Dict[str, List[Dict[str, Any]]] = {ann_id: [] for ann_id in ids}
    if not ids:
        return out
    media_ids = {
        media_id for media_id in session.scalars(
            select(SpatialAnnotation.media_id).where(SpatialAnnotation.id.in_(ids))
        )
    }
    for event in events_for_media(session, media_ids):
        for owner in event["annotation_ids"]:
            if owner in out:
                out[owner].append(event)
    return out


# ── Le trajet d'une durée ─────────────────────────────────────────────────


def trajectory_state(
    frames: Sequence[int], start: Optional[int], end: Optional[int], max_gap: int = 1,
) -> tuple[str, Optional[int]]:
    """(état, dernière image du trajet) d'une durée `start`–`end` sur une
    piste dont `frames` sont les images suivies (index absolus, triés).

    Le trajet est suivi d'un seul tenant depuis le début de la durée : un trou
    de plus de `max_gap` images l'arrête (la règle du jeu de broutage). Rien
    de suivi au début : « sans trajet ». Arrêté avant la fin : « partiel ».
    """
    if start is None or end is None:
        return STATE_NO_TRACK, None
    low, high = sorted((int(start), int(end)))
    gap = max(1, int(max_gap))
    last = None
    for frame in frames:
        if frame < low:
            continue
        if frame > high or frame - (low if last is None else last) > gap:
            break
        last = int(frame)
    if last is None:
        return STATE_NO_TRACK, None
    if high - last > gap:
        return STATE_PARTIAL, last
    return STATE_COMPLETE, last


def mark_trajectories(
    session: Session, events: Iterable[Dict[str, Any]], max_gap: int = 1,
) -> Dict[str, List[int]]:
    """Pose `state` et `track_end` sur chaque événement (durées seulement ;
    un instant n'a pas de trajet). Rend les images suivies de chaque piste lue.
    """
    events = list(events)
    track_ids = sorted({str(e["track_id"]) for e in events
                        if e.get("kind") == KIND_TRACK and e.get("track_id")})
    frames: Dict[str, List[int]] = {track_id: [] for track_id in track_ids}
    if track_ids:
        for track_id, frame in session.execute(
            select(TrackSample.track_id, TrackSample.frame_index)
            .where(TrackSample.track_id.in_(track_ids))
            .order_by(TrackSample.frame_index)
        ):
            frames[str(track_id)].append(int(frame))
    for event in events:
        state, track_end = STATE_COMPLETE, None
        if event.get("scope") == SCOPE_INTERVAL:
            if event.get("kind") == KIND_TRACK:
                state, track_end = trajectory_state(
                    frames.get(str(event.get("track_id")), []),
                    event.get("frame_start"), event.get("frame_end"), max_gap)
            else:
                state = STATE_NO_TRACK
        event["state"], event["track_end"] = state, track_end
    return frames


# ── Le compte unique ──────────────────────────────────────────────────────


def unique_events(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Un événement porté par deux poissons de la même piste ne compte qu'une fois."""
    seen: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    for event in events:
        seen.setdefault(str(event["id"]), event)
    return list(seen.values())


def tally(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compte par type, dans l'ordre chronologique de la première occurrence.

    Chaque ligne : clé, libellé, symbole, couleur, portée, nombre, et pour une
    durée le total de frames (bornes incluses).
    """
    rows: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    for event in sorted(unique_events(events), key=_chronological):
        key = str(event.get("key") or "")
        row = rows.get(key)
        if row is None:
            row = rows[key] = {
                "key": key,
                "label": event.get("label") or key,
                "symbol": event.get("symbol") or DEFAULT_SYMBOL,
                "icon": icon_from(event),
                "color": event.get("color") or DEFAULT_COLOR,
                "scope": event.get("scope") or SCOPE_POINT,
                "count": 0,
                "frames": 0,
            }
        row["count"] += 1
        start, end = event.get("frame_start"), event.get("frame_end")
        if row["scope"] == SCOPE_INTERVAL and start is not None and end is not None:
            row["frames"] += abs(int(end) - int(start)) + 1
    return list(rows.values())


def total(events: Iterable[Dict[str, Any]]) -> int:
    return len(unique_events(events))


def count_events(
    session: Session,
    *,
    media_ids: Optional[Iterable[str]] = None,
    annotation_ids: Optional[Iterable[str]] = None,
    fps: Optional[float] = None,
) -> Dict[str, Any]:
    """LA fonction de comptage : fiche, frise, registre et bilan l'appellent.

    - `media_ids` : tous les événements de ces médias (bilan d'une prise ou
      d'une session : passer les médias de la session) ;
    - `annotation_ids` : seulement ceux de ces poissons (fiche, registre).
    Les deux à la fois : intersection.

    Retour : `{"events": [...], "tally": [...], "total": int, "summary": str}`
    où `events` sont au format de `events_for_media` (index absolus), `tally`
    le compte par type (`key, label, symbol, color, scope, count, frames`),
    `total` le nombre d'événements distincts (un événement de piste partagé
    par deux poissons compte une fois) et `summary` la phrase d'une ligne
    (« 2 bouchées · 1 broutage (7 s) »), durées données si `fps` est connu.
    """
    if media_ids is None and annotation_ids is None:
        raise ValueError("count_events : donnez des médias ou des poissons")
    wanted_ann = None if annotation_ids is None else {str(a) for a in annotation_ids if a}
    if media_ids is None:
        events = [
            event for rows in events_by_annotation(session, wanted_ann or []).values()
            for event in rows
        ]
    else:
        events = events_for_media(session, media_ids)
        if wanted_ann is not None:
            events = [e for e in events if wanted_ann.intersection(e["annotation_ids"])]
    events = unique_events(events)
    events.sort(key=_chronological)
    rows = tally(events)
    return {"events": events, "tally": rows, "total": len(events),
            "summary": summary_line(rows, fps)}


def _plural(label: str, count: int) -> str:
    text = str(label or "").strip()
    if text[:1].isupper() and not text[1:2].isupper():
        text = text[:1].lower() + text[1:]
    if count > 1 and text and text[-1] not in "sxz":
        words = text.split(" ")
        words[0] = words[0] + "s"
        text = " ".join(words)
    return text


def format_duration_s(seconds: float) -> str:
    """« 7 s », « 1 min 05 s » : la durée telle qu'on la lit."""
    whole = int(round(max(0.0, float(seconds))))
    if whole < 60:
        return f"{whole} s"
    minutes, rest = divmod(whole, 60)
    if minutes < 60:
        return f"{minutes} min {rest:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


def summary_line(rows: Sequence[Dict[str, Any]], fps: Optional[float] = None) -> str:
    """« 2 bouchées · 1 broutage (7 s) · 1 fuite » ; vide sans événement."""
    parts = []
    for row in rows:
        text = f"{row['count']} {_plural(row['label'], int(row['count']))}"
        if row.get("scope") == SCOPE_INTERVAL and fps and fps > 0 and row.get("frames"):
            text += f" ({format_duration_s(float(row['frames']) / float(fps))})"
        parts.append(text)
    return " · ".join(parts)


def format_clock(frame: Optional[int], fps: Optional[float], *, cents: bool = True) -> str:
    """Temps d'une image : « 05:02,10 » (centièmes) ou « 05:02 »."""
    if frame is None or not fps or fps <= 0:
        return "" if frame is None else f"image {int(frame)}"
    seconds = max(0.0, float(frame) / float(fps))
    whole = int(seconds)
    hundredths = int(round((seconds - whole) * 100))
    if hundredths >= 100:
        whole, hundredths = whole + 1, 0
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    head = f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
    return f"{head},{hundredths:02d}" if cents else head


def describe_time(event: Dict[str, Any], fps: Optional[float]) -> str:
    """Ce que la liste datée affiche à droite d'un événement."""
    start, end = event.get("frame_start"), event.get("frame_end")
    if start is None:
        return "date inconnue"
    if event.get("scope") == SCOPE_INTERVAL and end is not None:
        head = f"{format_clock(start, fps, cents=False)} → {format_clock(end, fps, cents=False)}"
        if fps and fps > 0:
            head += f" ({format_duration_s((abs(int(end) - int(start)) + 1) / float(fps))})"
        return head
    return format_clock(start, fps)


__all__ = [
    "FishEvent", "KIND_FISH", "KIND_FLAG", "KIND_TRACK",
    "STATE_BARE", "STATE_COMPLETE", "STATE_NO_TRACK", "STATE_PARTIAL",
    "mark_trajectories", "trajectory_state",
    "add_fish_event", "count_by_type", "count_events", "delete_fish_event", "delete_for_annotation",
    "describe_time", "ensure_table", "events_by_annotation", "events_for_media",
    "format_clock", "format_duration_s", "summary_line", "tally", "total",
    "unique_events",
]
