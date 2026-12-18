"""Vidéos déposées sur la fenêtre : lesquelles, et de quelle caméra.

Règle unique du glisser-déposer (lot Y3) : un dossier déposé vaut ses vidéos
(les sous-dossiers LEFT / RIGHT d'une sortie compris), un fichier qui n'est
pas une vidéo est laissé de côté, et le côté se lit dans le nom du fichier
puis dans celui de ses dossiers. Sans indice, l'ordre du dépôt : la première
à gauche, la suivante à droite. Rien n'est écrit : la fenêtre Importer
montre la proposition, que l'on corrige avant de valider.
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QUrl

VIDEO_SUFFIXES = frozenset({".mp4", ".mov", ".avi", ".mkv", ".m4v"})
# Dossiers parcourus sous un dossier déposé (sortie / LEFT / fichier).
FOLDER_DEPTH = 2
# Dossiers remontés pour lire le côté (fichier, LEFT, sortie).
SIDE_PARENTS = 2

_LEFT = re.compile(r"left|gauche|(?<![a-z0-9])g(?![a-z0-9])", re.IGNORECASE)
_RIGHT = re.compile(r"right|droite|(?<![a-z0-9])d(?![a-z0-9])", re.IGNORECASE)


def local_path(value) -> str:
    text = str(value.toString() if isinstance(value, QUrl) else value or "").strip()
    if text.startswith("file:"):
        return QUrl(text).toLocalFile()
    return text


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_SUFFIXES


def _folder_videos(folder: Path, depth: int) -> list[Path]:
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    found = [p for p in entries if p.is_file() and is_video(p)]
    if depth > 0:
        for entry in entries:
            if entry.is_dir():
                found += _folder_videos(entry, depth - 1)
    return found


def dropped_videos(values) -> list[str]:
    """Vidéos d'un dépôt, dans son ordre, sans doublon."""
    out: list[str] = []
    for value in values or []:
        text = local_path(value)
        if not text:
            continue
        path = Path(text)
        files = _folder_videos(path, FOLDER_DEPTH) if path.is_dir() else ([path] if is_video(path) else [])
        for file in files:
            name = str(file)
            if name not in out:
                out.append(name)
    return out


def side_of(path: str) -> str:
    """« left », « right » ou "" quand ni le nom ni ses dossiers ne le disent."""
    file = Path(path)
    names = [file.stem] + [p.name for p in list(file.parents)[:SIDE_PARENTS]]
    for name in names:
        left, right = bool(_LEFT.search(name)), bool(_RIGHT.search(name))
        if left != right:
            return "left" if left else "right"
    return ""


def split_sides(paths: list[str]) -> tuple[list[str], list[str]]:
    """Répartit un dépôt entre les deux caméras."""
    lefts: list[str] = []
    rights: list[str] = []
    unknown: list[str] = []
    for path in paths:
        side = side_of(path)
        (lefts if side == "left" else rights if side == "right" else unknown).append(path)
    for path in unknown:
        (lefts if len(lefts) <= len(rights) else rights).append(path)
    return lefts, rights
