"""Apparier les vidéos gauche et droite d'une sortie (lot C, cas terrain 8).

Apparier par simple rang de nom se trompe dès qu'un fichier manque au milieu
d'une série : G001, G003 face à D001, D002, D003 donnait G003 avec D002, sans
rien dire. Ici, les paires se forment d'après **l'heure de début** de chaque
vidéo quand elle est lisible :

1. l'heure de création écrite dans le conteneur (MP4, MOV : atome `mvhd`),
   qui survit aux copies ;
2. sinon la date du fichier moins sa durée (une caméra ferme son fichier à la
   fin de l'enregistrement).

Les horloges des deux caméras ne sont pas réglées l'une sur l'autre : on ne
compare donc pas les heures directement. On cherche le décalage d'horloge
unique qui fait se recouvrir le plus de vidéos gauche et droite. Si plusieurs
décalages font aussi bien (ou si les heures ne sont pas cohérentes), la
question est **indécidable** : le rang des noms est gardé et l'appelant le dit.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# D'où vient l'heure de début d'une vidéo.
SOURCE_CONTAINER = "container"
SOURCE_FILE = "file"

# Comment les paires ont été formées.
METHOD_TIME = "time"
METHOD_RANK = "rank"

# Pourquoi l'heure n'a pas servi (`Pairing.reason`).
REASON_NONE = ""
REASON_UNREADABLE = "unreadable"   # durée ou heure illisible pour une vidéo
REASON_OVERLAP = "overlap"         # deux vidéos d'une même caméra se chevauchent
REASON_AMBIGUOUS = "ambiguous"     # plusieurs décalages d'horloge aussi plausibles
REASON_NO_MATCH = "no_match"       # aucun décalage ne fait se recouvrir deux vidéos

# Les dates des conteneurs MP4 et MOV comptent les secondes depuis 1904.
_MP4_EPOCH_SHIFT = 2082844800
# Avant cette date, l'horloge de la caméra n'était pas réglée (1904, 1970…).
_MIN_PLAUSIBLE_START = 946684800.0  # 01/01/2000
_CONTAINER_SUFFIXES = frozenset({".mp4", ".mov", ".m4v"})
_MAX_ATOMS = 4096

# Deux vidéos forment une paire si elles se recouvrent sur au moins cette part
# de la plus courte, une fois le décalage d'horloge retiré.
MIN_OVERLAP_RATIO = 0.5
# Chevauchement toléré entre deux vidéos consécutives d'une même caméra :
# 2 s au plus, et jamais plus du quart de la vidéo.
SAME_CAMERA_OVERLAP_S = 2.0
SAME_CAMERA_OVERLAP_RATIO = 0.25
# Entre deux décalages aussi bons, on retient celui qui suppose des horloges
# presque à l'heure, s'il est le seul dans ce cas.
CLOCK_TRUST_S = 120.0


@dataclass(frozen=True)
class Clip:
    """Une vidéo candidate : chemin, durée (s) et heure de début (s, ou None)."""

    path: str
    duration: float = -1.0
    start: Optional[float] = None
    source: str = ""


@dataclass
class Pairing:
    """Paires proposées : indices dans les listes reçues, dans l'ordre des prises."""

    method: str = METHOD_RANK
    source: str = ""
    reason: str = REASON_NONE
    pairs: list[tuple[Optional[int], Optional[int]]] = field(default_factory=list)
    # Appariement par format (`pair_by_format`) : un groupe par format
    # d'image, et le groupe de chaque ligne de `pairs`.
    groups: list[dict] = field(default_factory=list)
    group_of: list[int] = field(default_factory=list)


# ── Heure de début ──────────────────────────────────────────────────────


def _read_atoms(handle, start: int, end: int):
    """Atomes (`type`, début du contenu, fin) entre deux positions du fichier."""
    position = start
    for _ in range(_MAX_ATOMS):
        if position + 8 > end:
            return
        handle.seek(position)
        header = handle.read(8)
        if len(header) < 8:
            return
        size, kind = struct.unpack(">I4s", header)
        body = position + 8
        if size == 1:
            wide = handle.read(8)
            if len(wide) < 8:
                return
            size = struct.unpack(">Q", wide)[0]
            body = position + 16
        elif size == 0:
            size = end - position
        if size < 8:
            return
        yield kind, body, min(position + size, end)
        position += size


def container_start(path: str) -> Optional[float]:
    """Heure de création écrite dans un MP4 ou un MOV (secondes Unix), ou None.

    Lit seulement les en-têtes d'atomes : quelques accès disque, même pour
    un fichier de plusieurs gigaoctets.
    """
    if Path(path).suffix.lower() not in _CONTAINER_SUFFIXES:
        return None
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            for kind, body, end in _read_atoms(handle, 0, size):
                if kind != b"moov":
                    continue
                for inner, inner_body, _inner_end in _read_atoms(handle, body, end):
                    if inner != b"mvhd":
                        continue
                    handle.seek(inner_body)
                    head = handle.read(12)
                    if len(head) < 12:
                        return None
                    if head[0] == 1:
                        created = struct.unpack(">Q", head[4:12])[0]
                    else:
                        created = struct.unpack(">I", head[4:8])[0]
                    stamp = float(created) - _MP4_EPOCH_SHIFT
                    return stamp if stamp >= _MIN_PLAUSIBLE_START else None
                return None
    except (OSError, struct.error):
        return None
    return None


def file_start(path: str, duration: float) -> Optional[float]:
    """Date du fichier moins la durée : début estimé de l'enregistrement."""
    if duration is None or duration < 0:
        return None
    try:
        return float(os.path.getmtime(path)) - float(duration)
    except OSError:
        return None


def describe(
    paths: list[str], durations: list[float], stamps: Optional[list] = None,
) -> list[Clip]:
    """Vidéos avec leur heure de début, **toutes lues à la même source**.

    L'heure du conteneur n'est retenue que si chaque vidéo en porte une :
    mêler deux sources comparerait des horloges différentes. `stamps` :
    heures du conteneur déjà lues (hors du fil de l'interface) ; une valeur
    None n'ouvre pas le fichier (OneDrive « en ligne seulement », sonde pas
    encore faite). Sans `stamps`, les en-têtes sont lus ici.
    """
    if stamps is None:
        stamps = [container_start(path) for path in paths]
    else:
        stamps = list(stamps) + [None] * (len(paths) - len(stamps))
    use_container = bool(paths) and all(stamp is not None for stamp in stamps)
    clips = []
    for path, duration, stamp in zip(paths, durations, stamps):
        if use_container:
            clips.append(Clip(path, duration, stamp, SOURCE_CONTAINER))
        else:
            clips.append(Clip(path, duration, file_start(path, duration), SOURCE_FILE))
    return clips


# ── Appariement ─────────────────────────────────────────────────────────


def by_rank(left_count: int, right_count: int, reason: str = REASON_NONE) -> Pairing:
    """Paires par rang : le 1er gauche avec le 1er droit, et ainsi de suite."""
    pairs: list[tuple[Optional[int], Optional[int]]] = []
    for i in range(max(left_count, right_count)):
        pairs.append((i if i < left_count else None, i if i < right_count else None))
    return Pairing(method=METHOD_RANK, reason=reason, pairs=pairs)


def _coherent(clips: list[Clip]) -> bool:
    """Une caméra n'enregistre pas deux vidéos à la fois."""
    ordered = sorted(clips, key=lambda clip: clip.start)
    for before, after in zip(ordered, ordered[1:]):
        allowed = min(SAME_CAMERA_OVERLAP_S, SAME_CAMERA_OVERLAP_RATIO * before.duration)
        if before.start + before.duration - after.start > allowed:
            return False
    return True


def _overlap(left: Clip, right: Clip, offset: float) -> float:
    """Durée commune, l'horloge droite ramenée sur la gauche par `offset`."""
    start = max(left.start, right.start + offset)
    end = min(left.start + left.duration, right.start + offset + right.duration)
    return end - start


def _match(lefts: list[Clip], rights: list[Clip], offset: float) -> tuple[tuple[int, int], ...]:
    """Paires qui se recouvrent pour ce décalage d'horloge (gauche, droite)."""
    used: set[int] = set()
    found: list[tuple[int, int]] = []
    for i in sorted(range(len(lefts)), key=lambda k: lefts[k].start):
        best, best_overlap = None, 0.0
        for j, right in enumerate(rights):
            if j in used:
                continue
            common = _overlap(lefts[i], right, offset)
            needed = MIN_OVERLAP_RATIO * min(lefts[i].duration, right.duration)
            if common >= needed and common > best_overlap:
                best, best_overlap = j, common
        if best is not None:
            used.add(best)
            found.append((i, best))
    return tuple(found)


def pair_clips(lefts: list[Clip], rights: list[Clip]) -> Pairing:
    """Paires d'après l'heure de début ; sinon par rang, avec la raison."""
    if not lefts or not rights:
        return by_rank(len(lefts), len(rights))
    if len(lefts) == 1 and len(rights) == 1:
        # Une vidéo de chaque côté : il n'y a rien à décider.
        return by_rank(1, 1)
    clips = lefts + rights
    sources = {clip.source for clip in clips}
    if len(sources) != 1 or any(
        clip.start is None or clip.duration is None or clip.duration <= 0 for clip in clips
    ):
        return by_rank(len(lefts), len(rights), REASON_UNREADABLE)
    if not (_coherent(lefts) and _coherent(rights)):
        return by_rank(len(lefts), len(rights), REASON_OVERLAP)

    # Chaque couple (gauche, droite) propose un décalage d'horloge.
    candidates: dict[tuple[tuple[int, int], ...], float] = {}
    for left in lefts:
        for right in rights:
            offset = left.start - right.start
            matched = _match(lefts, rights, offset)
            if not matched:
                continue
            known = candidates.get(matched)
            if known is None or abs(offset) < abs(known):
                candidates[matched] = offset
    if not candidates:
        return by_rank(len(lefts), len(rights), REASON_NO_MATCH)
    best_count = max(len(matched) for matched in candidates)
    best = [matched for matched in candidates if len(matched) == best_count]
    if len(best) > 1:
        trusted = [matched for matched in best if abs(candidates[matched]) <= CLOCK_TRUST_S]
        if len(trusted) != 1:
            return by_rank(len(lefts), len(rights), REASON_AMBIGUOUS)
        best = trusted
    chosen, offset = best[0], candidates[best[0]]

    # Ordre des prises : celui du temps, vidéos seules comprises.
    paired_left = {i for i, _j in chosen}
    paired_right = {j for _i, j in chosen}
    rows: list[tuple[float, Optional[int], Optional[int]]] = [
        (lefts[i].start, i, j) for i, j in chosen
    ]
    rows += [(lefts[i].start, i, None) for i in range(len(lefts)) if i not in paired_left]
    rows += [
        (rights[j].start + offset, None, j) for j in range(len(rights)) if j not in paired_right
    ]
    rows.sort(key=lambda row: row[0])
    return Pairing(
        method=METHOD_TIME, source=lefts[0].source,
        pairs=[(i, j) for _when, i, j in rows],
    )


# ── Plusieurs paires de caméras dans un même ajout ──────────────────────
# Recette finale du 29/11/2026 (N4) : quatre vidéos ajoutées ensemble, une
# paire 16:9 (1920 × 1080, mai) et une paire 4:3 (1920 × 1440, juillet), ne
# donnaient qu'une paire complète. `pair_clips` cherche UN décalage
# d'horloge pour toutes les vidéos ; deux jeux de caméras ont chacun le leur
# (ici 3 s, et plus d'un jour entre deux Runcam). Les vidéos se rangent donc
# d'abord par format d'image (largeur, hauteur, cadence) : les deux caméras
# d'une même prise filment au même format. Chaque format s'apparie à part,
# avec sa propre horloge, puis par l'ordre des noms s'il le faut.
#
# Le rangement ne sert que s'il est sans équivoque : plusieurs formats, et
# chacun présent des deux côtés. Sinon (une caméra mal réglée, un format
# seul d'un côté), l'appariement d'ensemble est gardé : il apparie, et la
# paire porte « Résolutions différentes » pour l'opérateur.

METHOD_FORMAT = "format"


def format_key(width, height, fps) -> Optional[tuple]:
    """Clé de format d'une vidéo, ou None si elle n'est pas encore lue."""
    if not width or not height or width <= 0 or height <= 0:
        return None
    return int(width), int(height), round(float(fps or 0.0), 1)


def pair_by_format(lefts: list[Clip], rights: list[Clip],
                   left_keys: list, right_keys: list) -> Pairing:
    """`pair_clips`, format d'image par format, quand il y en a plusieurs et
    que chacun est des deux côtés (voir plus haut). `*_keys` : `format_key`
    de chaque vidéo.

    Rend `Pairing(method=METHOD_FORMAT)` : `groups` dit pour chaque format
    la méthode, la raison et si un côté a plus de vidéos ; `group_of` donne
    le groupe de chaque ligne de `pairs`."""
    keys_l, keys_r = list(left_keys), list(right_keys)
    usable = (
        len(keys_l) == len(lefts) and len(keys_r) == len(rights)
        and None not in keys_l and None not in keys_r
        and len(set(keys_l)) > 1 and set(keys_l) == set(keys_r)
    )
    if not usable:
        return pair_clips(lefts, rights)
    # Ordre des prises : groupe par groupe, du plus ancien au plus récent
    # d'après la première vidéo gauche (horloge de chaque caméra, à la
    # journée près) ; sans heure lisible, l'ordre des noms.
    formats = sorted(set(keys_l), key=keys_l.index)
    if all(clip.start is not None for clip in lefts):
        formats.sort(key=lambda key: min(lefts[i].start for i, k in enumerate(keys_l) if k == key))
    out = Pairing(method=METHOD_FORMAT, source=lefts[0].source)
    for rank, key in enumerate(formats):
        idx_l = [i for i, k in enumerate(keys_l) if k == key]
        idx_r = [j for j, k in enumerate(keys_r) if k == key]
        sub = pair_clips([lefts[i] for i in idx_l], [rights[j] for j in idx_r])
        out.groups.append({"format": key, "method": sub.method, "reason": sub.reason,
                           "source": sub.source, "uneven": len(idx_l) != len(idx_r),
                           "single": len(idx_l) == 1 and len(idx_r) == 1})
        for i, j in sub.pairs:
            out.pairs.append((idx_l[i] if i is not None else None,
                              idx_r[j] if j is not None else None))
            out.group_of.append(rank)
    return out
