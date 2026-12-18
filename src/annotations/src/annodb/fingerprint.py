"""Empreinte rapide d'une vidéo et fichiers « en ligne seulement » (D15).

Une vidéo est reconnue par son contenu, jamais par son nom ni son chemin.
L'empreinte complète (SHA-256 du fichier entier, `projects._sha256_file`)
reste la preuve, mais elle relit plusieurs Go. L'**empreinte rapide** lit
12 Mo au plus : SHA-256 de la taille du fichier, puis de 4 Mo du début, 4 Mo
du milieu et 4 Mo de la fin. Elle distingue deux GOPR0001.MP4 de deux cartes
(contenus différents dès les premiers octets) et retrouve un fichier renommé
ou déplacé (mêmes octets).

Un fichier OneDrive « à la demande » existe pour `is_file()` mais n'est pas
sur le disque : le lire déclenche le téléchargement de plusieurs Go, ou
échoue hors connexion. `cloud_only()` le reconnaît par ses attributs Windows,
sans l'ouvrir, et rien ne le lit tant qu'il n'est pas téléchargé.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Optional

# Taille de chacun des trois morceaux lus.
QUICK_CHUNK_BYTES = 4 * 1024 * 1024
# Version du calcul, mêlée au condensé : un changement de recette ne peut
# pas faire passer une ancienne empreinte pour une nouvelle.
QUICK_FINGERPRINT_VERSION = b"aquameasure-empreinte-rapide-v1"

# Attributs Windows d'un fichier dont le contenu n'est pas sur le disque.
FILE_ATTRIBUTE_OFFLINE = 0x00001000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000
CLOUD_ONLY_ATTRIBUTES = (
    FILE_ATTRIBUTE_OFFLINE
    | FILE_ATTRIBUTE_RECALL_ON_OPEN
    | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)

CLOUD_ONLY_TEXT = (
    "« {name} » est dans OneDrive mais pas encore sur ce PC : l'ouvrir "
    "téléchargerait toute la vidéo. Dans l'Explorateur, clic droit sur le "
    "fichier, « Toujours conserver sur cet appareil », attendez la fin du "
    "téléchargement, puis réessayez."
)


class CloudOnlyFile(OSError):
    """Le fichier n'est pas sur le disque (OneDrive « à la demande »)."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        super().__init__(cloud_only_text(self.path))


def cloud_only_text(path: Path | str) -> str:
    return CLOUD_ONLY_TEXT.format(name=Path(path).name)


def file_attributes(path: Path | str) -> int:
    """Attributs Windows du fichier (0 ailleurs ou s'il est illisible)."""
    try:
        st = os.stat(path)
    except OSError:
        return 0
    return int(getattr(st, "st_file_attributes", 0) or 0)


def cloud_only(path: Path | str) -> bool:
    """Le contenu du fichier n'est-il qu'en ligne ? (lu sans ouvrir le fichier)"""
    return bool(file_attributes(path) & CLOUD_ONLY_ATTRIBUTES)


def _chunk_offsets(size: int) -> list[int]:
    """Début des trois morceaux lus : début, milieu, fin (sans doublon)."""
    if size <= 0:
        return []
    last = max(0, size - QUICK_CHUNK_BYTES)
    middle = max(0, min(last, size // 2 - QUICK_CHUNK_BYTES // 2))
    offsets: list[int] = []
    for offset in (0, middle, last):
        if offset not in offsets:
            offsets.append(offset)
    return offsets


def quick_fingerprint(path: Path | str, *, size: Optional[int] = None) -> str:
    """Empreinte rapide du fichier (hexadécimal).

    Lève `CloudOnlyFile` pour un fichier qui n'est pas sur le disque, et
    `OSError` si le fichier ne peut pas être lu. À appeler hors du fil de
    l'interface quand la lecture peut dépasser 50 ms (disque lent, USB).
    """
    path = Path(path)
    if cloud_only(path):
        raise CloudOnlyFile(path)
    if size is None:
        size = int(path.stat().st_size)
    digest = hashlib.sha256()
    digest.update(QUICK_FINGERPRINT_VERSION)
    digest.update(f"|{int(size)}|".encode("ascii"))
    with path.open("rb") as handle:
        for offset in _chunk_offsets(int(size)):
            handle.seek(offset)
            digest.update(handle.read(QUICK_CHUNK_BYTES))
    return digest.hexdigest()
