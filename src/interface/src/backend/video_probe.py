from __future__ import annotations

import os
from dataclasses import dataclass, replace

import cv2


@dataclass
class VideoMeta:
    valid: bool = False
    frame_count: int = 0
    fps: float = 30.0
    width: int = 0
    height: int = 0


# Sondes déjà faites, par version du fichier (chemin, taille, date). Chaque
# changement de prise sondait quatre fois les mêmes vidéos sur le fil de
# l'interface (Synchronisation et Calibration : 150 ms, 18/12/2026). Seules
# les sondes réussies sont retenues : un échec peut être passager.
_KNOWN: dict[tuple, VideoMeta] = {}
_KNOWN_MAX = 512


def _version(path: str) -> tuple | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (str(path), st.st_size, st.st_mtime_ns)


def probe_video(path: str) -> VideoMeta:
    if not path:
        return VideoMeta()
    key = _version(path)
    known = _KNOWN.get(key) if key is not None else None
    if known is not None:
        return replace(known)
    meta = _read_meta(path)
    if meta.valid and key is not None:
        if len(_KNOWN) >= _KNOWN_MAX:
            _KNOWN.clear()
        _KNOWN[key] = replace(meta)
    return meta


def _read_meta(path: str) -> VideoMeta:
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        return VideoMeta()
    fc = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()
    return VideoMeta(valid=True, frame_count=max(0, fc), fps=fps or 30.0, width=w, height=h)
