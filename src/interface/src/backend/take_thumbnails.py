"""Vignettes des prises : une image de la vidéo gauche, mise en cache sur disque.

Chaque prise d'une session reçoit une vignette JPEG rangée dans le dossier de
la session, **hors** du dossier de la prise
(`camera_parameters/sessions/<id>/vignettes/<pair_id>.jpg`) : écrite depuis
un autre fil, elle recréait le dossier de la prise entre les deux renommages
d'une bascule, qui échouait alors (X3).
L'image est prise vers 10 % de la durée : le tout début d'une vidéo
sous-marine est souvent noir ou montre la mise à l'eau.

La lecture vidéo est lente (plusieurs centaines de millisecondes sur un
fichier horaire) : `ThumbnailWorker` la fait sur un fil à part, une prise à la
fois, et prévient l'appelant par une fonction de rappel. Le fil de
l'interface ne fait que tester l'existence du fichier.

Les vignettes d'avant (`prise-<pair_id>/vignette.jpg`) restent où elles sont,
sans être relues : la nouvelle est refaite une fois.
"""

from __future__ import annotations

import os
import queue
import threading
from pathlib import Path
from typing import Callable, Optional

THUMBNAIL_NAME = "vignette.jpg"
THUMBNAIL_DIRNAME = "vignettes"
# Deux fois la taille affichée (96 × 54) : nette sur un écran à haute densité.
THUMBNAIL_WIDTH = 192
THUMBNAIL_HEIGHT = 108
# Position de l'image retenue, en fraction de la durée.
THUMBNAIL_FRACTION = 0.10
JPEG_QUALITY = 82


def thumbnail_path(session_id: str, pair_id: str) -> Path:
    """Emplacement de la vignette d'une prise (le fichier peut ne pas exister)."""
    from src.controllers import session_context as sc

    return sc.session_dir(str(session_id)) / THUMBNAIL_DIRNAME / f"{pair_id}.jpg"


def _read_frame(video_path: str, fraction: float):
    import cv2

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        cap = cv2.VideoCapture(video_path, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        return None
    try:
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        target = int(max(0, count - 1) * max(0.0, min(1.0, fraction)))
        if target > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, target)
        ok, frame = cap.read()
        if not ok or frame is None:
            # Positionnement refusé par le décodeur : première image lisible.
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        return frame if ok and frame is not None else None
    finally:
        cap.release()


def _cover(frame, width: int, height: int):
    """Recadre au centre puis réduit : la vignette garde son format 16/9."""
    import cv2

    h, w = frame.shape[:2]
    if w <= 0 or h <= 0:
        return None
    target = width / height
    if w / h > target:
        crop_w = int(round(h * target))
        x0 = (w - crop_w) // 2
        frame = frame[:, x0:x0 + crop_w]
    else:
        crop_h = int(round(w / target))
        y0 = (h - crop_h) // 2
        frame = frame[y0:y0 + crop_h, :]
    return cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)


def generate_thumbnail(
    video_path: str,
    dest: Path,
    *,
    width: int = THUMBNAIL_WIDTH,
    height: int = THUMBNAIL_HEIGHT,
    fraction: float = THUMBNAIL_FRACTION,
) -> bool:
    """Écrit la vignette de `video_path` dans `dest`. Rend False si la vidéo est illisible.

    L'écriture passe par un fichier voisin puis un renommage : l'interface ne
    lit jamais une vignette à moitié écrite.
    """
    import cv2

    if not video_path or not Path(video_path).is_file():
        return False
    frame = _read_frame(str(video_path), fraction)
    if frame is None:
        return False
    small = _cover(frame, width, height)
    if small is None:
        return False
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.stem}.{os.getpid()}.{threading.get_ident()}.tmp.jpg")
    # `cv2.imwrite` refuse les chemins non ASCII sous Windows (X5) : encodage
    # en mémoire, écriture par Python.
    ok, buffer = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY])
    if not ok:
        return False
    try:
        tmp.write_bytes(buffer.tobytes())
        os.replace(tmp, dest)
        return True
    except OSError:
        return False
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


class ThumbnailWorker:
    """File d'attente de vignettes, traitée sur un fil à part, une à la fois.

    `request()` ne fait rien si la même vignette est déjà demandée ou a déjà
    échoué pendant cette exécution (vidéo illisible : on ne la relit pas en
    boucle). `on_ready(dest)` est appelée depuis le fil de travail : à
    l'appelant de revenir sur le fil de l'interface (signal Qt).

    Le fil est lancé hors du verrou : un fil remplacé par un appel direct
    (tests) ne bloque pas la file.
    """

    def __init__(self, on_ready: Optional[Callable[[str], None]] = None):
        self._on_ready = on_ready
        self._queue: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self._known: set[str] = set()
        self._lock = threading.Lock()
        self._running = False
        self._idle = threading.Event()
        self._idle.set()

    def request(self, video_path: str, dest: Path) -> bool:
        """Met la vignette en file ; rend True si elle vient d'être demandée."""
        key = str(dest)
        with self._lock:
            if key in self._known:
                return False
            self._known.add(key)
            self._queue.put((str(video_path), key))
            start = not self._running
            if start:
                self._running = True
                self._idle.clear()
        if start:
            threading.Thread(target=self._run, daemon=True).start()
        return True

    def forget(self, dest: Path) -> None:
        """Autorise une nouvelle demande (vidéo remplacée, fichier effacé)."""
        with self._lock:
            self._known.discard(str(dest))

    def wait_idle(self, timeout: float = 10.0) -> bool:
        """Attend que la file soit vide (tests et captures). Rend False au délai dépassé."""
        return self._idle.wait(timeout)

    def _run(self) -> None:
        while True:
            with self._lock:
                try:
                    video, dest = self._queue.get_nowait()
                except queue.Empty:
                    self._running = False
                    self._idle.set()
                    return
            try:
                ok = generate_thumbnail(video, Path(dest))
            except Exception:  # noqa: BLE001 - une vidéo abîmée ne doit rien casser
                ok = False
            if ok and self._on_ready is not None:
                try:
                    self._on_ready(dest)
                except Exception:  # noqa: BLE001
                    pass
