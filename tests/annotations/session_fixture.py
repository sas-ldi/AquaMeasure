"""Sessions de terrain fabriquées pour les tests du bilan et des exports.

Petites vidéos réelles (AVI MJPG écrites par OpenCV), prises gauche/droite,
poissons identifiés ou non, pistes, événements datés de types livrés et
personnalisés, drapeaux de fiche. Tout dans la base et le dossier du test.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from src.annodb import sessions as sessions_mod
from src.annodb.event_types import ensure_builtin_types
from src.annodb.models import (
    EventType,
    MediaAsset,
    Project,
    SpatialAnnotation,
    SpatialBehaviorFlag,
    TaxonNode,
    TemporalEvent,
    Track,
    TrackSample,
)
from src.annodb.spatial import make_bbox_geometry

VIDEO_W, VIDEO_H, VIDEO_FPS = 160, 120, 10.0

# Types personnalisés (créés par la personne, pas livrés avec l'application).
CUSTOM_TYPES = (
    {"key": "fuite", "label": "Fuite", "scope": "interval", "color": "#facc15"},
    {"key": "nettoyage", "label": "Nettoyage", "scope": "instant", "color": "#c084fc"},
)


def write_video(path: Path, frames: int, shade: int = 0) -> Path:
    """Vidéo courte lisible par OpenCV : chaque image porte son numéro en relief."""
    import cv2
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"MJPG"), VIDEO_FPS, (VIDEO_W, VIDEO_H),
    )
    if not writer.isOpened():
        raise RuntimeError("cv2.VideoWriter indisponible")
    for index in range(frames):
        img = np.full((VIDEO_H, VIDEO_W, 3), (shade + index * 3) % 255, dtype=np.uint8)
        cv2.putText(img, str(index), (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        writer.write(img)
    writer.release()
    return path


def project(db) -> str:
    row = Project(id=str(uuid.uuid4()), name=f"projet-{uuid.uuid4().hex[:6]}")
    db.add(row)
    db.flush()
    return row.id


def species(db, count: int) -> List[str]:
    out = []
    for index in range(count):
        taxon_id = f"species-{index:02d}"
        if db.get(TaxonNode, taxon_id) is None:
            db.add(TaxonNode(
                id=taxon_id, rank="species",
                scientific_name=f"Pisces exemplum{index:02d}",
                common_name=f"Poisson {index:02d}",
            ))
        out.append(taxon_id)
    db.flush()
    return out


def event_types(db) -> None:
    ensure_builtin_types(db)
    for order, spec in enumerate(CUSTOM_TYPES):
        if db.query(EventType).filter(EventType.key == spec["key"]).first() is None:
            db.add(EventType(
                id=str(uuid.uuid4()), key=spec["key"], label=spec["label"],
                scope=spec["scope"], color=spec["color"], is_builtin=False,
                sort_order=10 + order,
            ))
    db.flush()


def media(db, project_id: str, path: Path, frames: int) -> str:
    media_id = str(uuid.uuid4())
    db.add(MediaAsset(
        id=media_id, project_id=project_id, media_type="video", rel_path=str(path),
        width=VIDEO_W, height=VIDEO_H, fps=VIDEO_FPS, frame_count=frames,
    ))
    db.flush()
    return media_id


def session_with_takes(
    db, project_id: str, root: Path, *, name: str, takes: int, frames: int = 60,
    videos: bool = True,
) -> tuple[str, List[Dict[str, str]]]:
    """Session « name » avec `takes` prises (vidéos réelles si `videos`)."""
    session_id = sessions_mod.create_session(
        db, name=name, site="Récif test", session_date="2026-11-20",
    ).id
    pairs = []
    for index in range(takes):
        sides = {}
        for side, shade in (("left", 20), ("right", 90)):
            path = root / name.replace(" ", "_") / f"{side}_{index}.avi"
            if videos:
                write_video(path, frames, shade + index * 30)
            sides[side] = media(db, project_id, path, frames)
        sessions_mod.attach_media_pair(
            db, session_id, left_media_id=sides["left"], right_media_id=sides["right"],
            frame_offset=0,
        )
        pairs.append(sides)
    db.flush()
    for pair, row in zip(pairs, sessions_mod.media_pairs(db, session_id)):
        pair["pair_id"] = row.id
    return session_id, pairs


def fish(
    db, media_id: str, frame: int, *, taxon_id: Optional[str], length: Optional[float],
    box: Sequence[float] = (20, 20, 80, 60), identified: bool = True,
    track_id: Optional[str] = None,
) -> str:
    ann_id = str(uuid.uuid4())
    geometry = make_bbox_geometry(*box, space="raw", ref_width=VIDEO_W, ref_height=VIDEO_H)
    db.add(SpatialAnnotation(
        id=ann_id, media_id=media_id, frame_index=frame, frame_ref="absolute",
        geom_type="bbox", geometry_json=json.dumps(geometry),
        taxon_node_id=taxon_id, source="validated" if identified else "manual",
        identification_status="identified" if identified and taxon_id else "unreviewed",
        measurement_mm=length, track_id=track_id,
    ))
    db.flush()
    return ann_id


def track(db, media_id: str, external_id: int, frames: Sequence[int],
          box: Sequence[float] = (30, 30, 90, 70)) -> str:
    track_id = str(uuid.uuid4())
    db.add(Track(
        id=track_id, media_id=media_id, external_track_id=external_id,
        first_frame=min(frames), last_frame=max(frames), source="manual",
    ))
    db.flush()
    x1, y1, x2, y2 = box
    for frame in frames:
        db.add(TrackSample(
            track_id=track_id, frame_index=frame, cx=(x1 + x2) / 2, cy=(y1 + y2) / 2,
            bbox_json=json.dumps({"x_min": x1, "y_min": y1, "x_max": x2, "y_max": y2}),
            origin="keyframe",
        ))
    db.flush()
    return track_id


def event(db, track_id: str, key: str, start: int, end: Optional[int] = None) -> str:
    event_id = str(uuid.uuid4())
    db.add(TemporalEvent(
        id=event_id, track_id=track_id, event_type=key, frame_start=start,
        frame_end=start if end is None else end, frame_ref="absolute", source="manual",
    ))
    db.flush()
    return event_id


def flag(db, ann_id: str, key: str) -> None:
    db.add(SpatialBehaviorFlag(spatial_annotation_id=ann_id, event_type=key))
    db.flush()
