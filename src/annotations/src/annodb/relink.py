"""Relier les vidéos d'une session que l'application ne trouve plus (lot C).

Les vidéos ne sont jamais copiées : la base retient leur chemin complet et
leur empreinte. Un disque externe qui change de lettre (E: devenu F:), un
dossier déplacé ou un fichier renommé rendent alors les prises
« introuvables ». Ce module les retrouve à partir d'un dossier indiqué une
fois :

la fin de leur ancien chemin posée sous le dossier choisi (préfixe remplacé :
aucun parcours du disque), puis tous les fichiers vidéo de **la même taille**
dans le dossier et ses sous-dossiers. Le nom ne sert qu'à **trier** ces
candidats (le plus ressemblant d'abord) : c'est l'empreinte rapide (D15,
`fingerprint.py`, 12 Mo lus) qui décide.

Règle de sûreté : un fichier n'est relié seul que si son empreinte est celle
de la vidéo d'origine. Un fichier du même nom mais de contenu différent n'est
jamais relié sans confirmation explicite (`force=True`). Une vidéo d'avant
l'empreinte rapide est comparée par son empreinte complète (cache de taille
et date, sinon fichier relu) ; l'empreinte complète reste la preuve, refaite
en tâche de fond par `prove_media`.

Les fonctions de recherche lisent des fichiers entiers quand le cache ne
suffit pas : **à appeler hors du fil de l'interface**, avec `progress` pour
suivre l'avancement et `should_stop` pour interrompre.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CaptureSession, MediaAsset, SessionMediaFolder
from .fingerprint import CloudOnlyFile, cloud_only, quick_fingerprint
from .projects import (
    FILE_CHANGED,
    FILE_MISSING,
    _sha256_file,
    file_signature,
    media_file_state,
    remember_quick,
    remember_sha256,
    resolve_media_path,
    sha256_for_path,
)
from .sessions import find_session_for_media, media_pairs

VIDEO_SUFFIXES = frozenset({".mp4", ".avi", ".mov", ".mkv"})

# Comment une vidéo a été retrouvée.
HOW_PREFIX = "prefix"      # même fin de chemin sous le dossier choisi
HOW_NAME = "name"          # même nom, ailleurs dans le dossier
HOW_CONTENT = "content"    # renommée : même taille et même empreinte
HOW_NEARBY = "nearby"      # retrouvée seule, près du dossier de la session

# Recherche automatique autour du dossier de la session : bornes, pour ne
# jamais parcourir un disque entier sans qu'on l'ait demandé.
NEARBY_MAX_DEPTH = 3
NEARBY_MAX_FILES = 20000

# Verdicts de `check_fingerprint`.
SAME = "same"
DIFFERENT = "different"
UNKNOWN = "unknown"

ProgressFn = Callable[[int, int, str], None]
StopFn = Callable[[], bool]


class FingerprintMismatch(ValueError):
    """Le fichier proposé n'a pas l'empreinte de la vidéo d'origine."""


class RelinkConflict(ValueError):
    """Le fichier proposé est déjà une autre vidéo connue de la base."""


# ── Dossier des vidéos d'une session ────────────────────────────────────


def session_folder(db: Session, session_id: str) -> str:
    """Dossier des vidéos retenu pour la session ("" s'il n'y en a pas)."""
    row = db.get(SessionMediaFolder, session_id) if session_id else None
    return str(row.folder) if row is not None else ""


def set_session_folder(db: Session, session_id: str, folder: str) -> str:
    """Retient le dossier des vidéos de la session ; "" l'oublie."""
    if not session_id or db.get(CaptureSession, session_id) is None:
        return ""
    value = str(folder or "").strip()
    row = db.get(SessionMediaFolder, session_id)
    if not value:
        if row is not None:
            db.delete(row)
            db.flush()
        return ""
    if row is None:
        db.add(SessionMediaFolder(session_id=session_id, folder=value))
    elif row.folder != value:
        row.folder = value
        row.updated_at = datetime.utcnow()
    db.flush()
    return value


def _stored_path(media: MediaAsset) -> str:
    """Chemin enregistré (absolu quand la vidéo n'est pas dans le magasin)."""
    return str(media.rel_path or "")


def _is_absolute(path: str) -> bool:
    return Path(path).is_absolute() or PureWindowsPath(path).is_absolute()


def common_folder(paths: Iterable[str]) -> str:
    """Dossier commun à ces fichiers ("" s'ils n'en partagent aucun).

    Des vidéos sur deux disques n'ont pas de dossier commun ; la racine d'un
    disque (« E:\\ ») en est un, c'est le cas d'une carte SD.
    """
    parents = [str(Path(p).parent) for p in paths if p and _is_absolute(p)]
    if not parents:
        return ""
    try:
        return os.path.commonpath(parents)
    except ValueError:
        return ""


def remember_folder_from_media(db: Session, session_id: str) -> str:
    """Recalcule le dossier des vidéos d'après les prises lisibles.

    Seules les vidéos présentes comptent : un chemin périmé ne doit pas
    redevenir « le dossier de la sortie ». Sans dossier commun, l'ancien
    dossier retenu est gardé.
    """
    paths: List[str] = []
    for item in session_media(db, session_id):
        if item["available"]:
            paths.append(item["path"])
    folder = common_folder(paths)
    if folder:
        return set_session_folder(db, session_id, folder)
    return session_folder(db, session_id)


# ── État des vidéos d'une session ───────────────────────────────────────


def _media_path(media: MediaAsset) -> Path:
    try:
        return resolve_media_path(media)
    except OSError:
        return Path(media.rel_path)


def session_media(db: Session, session_id: str) -> List[Dict[str, Any]]:
    """Vidéos des prises de la session, dans l'ordre, avec leur disponibilité.

    ``available`` est faux pour une vidéo introuvable **ou changée** (un autre
    contenu à son emplacement) : les deux se relient. Un fichier OneDrive pas
    encore sur ce PC reste « disponible » ici (il est à sa place) ; ``state``
    le dit, et rien ne le lit.
    """
    out: List[Dict[str, Any]] = []
    for index, pair in enumerate(media_pairs(db, session_id)):
        for side, media_id in (("left", pair.left_media_id), ("right", pair.right_media_id)):
            media = db.get(MediaAsset, media_id) if media_id else None
            if media is None:
                continue
            path = _media_path(media)
            state = media_file_state(media, path)
            out.append({
                "media_id": media.id,
                "pair_id": pair.id,
                "position": index,
                "side": side,
                "name": Path(media.rel_path).name,
                "path": str(path),
                "stored_path": _stored_path(media),
                "sha256": media.sha256 or "",
                "size": media.quick_size if media.quick_size is not None else media.sha256_size,
                "available": state not in (FILE_MISSING, FILE_CHANGED),
                "state": state,
            })
    return out


def missing_media(db: Session, session_id: str) -> List[Dict[str, Any]]:
    """Vidéos de la session que l'application ne trouve plus."""
    return [item for item in session_media(db, session_id) if not item["available"]]


# ── Empreinte ───────────────────────────────────────────────────────────


def check_fingerprint(db: Session, media: MediaAsset, path: Path) -> tuple[str, str]:
    """Le fichier `path` est-il la vidéo `media` ? (`verdict`, empreinte).

    Empreinte rapide d'abord (D15) : 12 Mo lus, rendue en second. Vidéo
    d'avant l'empreinte rapide : empreinte complète (cache de taille et date
    réutilisé), rendue en second. `UNKNOWN` : la base n'a jamais noté
    d'empreinte pour cette vidéo, rien ne permet de vérifier. Une taille
    différente suffit à conclure sans lire le fichier. Un fichier OneDrive pas
    encore sur ce PC n'est jamais lu : `CloudOnlyFile`.
    """
    size, _mtime = file_signature(path)
    if cloud_only(path):
        raise CloudOnlyFile(path)
    reference = media.quick_size if media.quick_size is not None else media.sha256_size
    if reference is not None and size is not None and int(size) != int(reference):
        return DIFFERENT, ""
    if media.quick_sha256:
        digest = quick_fingerprint(path, size=size)
        return (SAME if digest == media.quick_sha256 else DIFFERENT), digest
    if not media.sha256:
        return UNKNOWN, ""
    digest = sha256_for_path(db, path, candidates=[media])
    return (SAME if digest == media.sha256 else DIFFERENT), digest


def prove_media(db: Session, media_id: str) -> str:
    """Empreinte complète du fichier de la vidéo : la preuve, en tâche de fond.

    Après un reliage ou une ouverture reconnus par l'empreinte rapide, le
    cache de l'empreinte complète peut ne plus décrire le fichier (date
    changée). On relit alors le fichier entier : identique, le cache est
    remis à jour (`SAME`) ; différent, l'empreinte complète n'est pas
    touchée et l'empreinte rapide est effacée (`DIFFERENT`) : la prochaine
    ouverture relira le fichier et le dira « changé ». `UNKNOWN` : rien à
    prouver (fichier absent, OneDrive, ou aucune empreinte complète notée).
    """
    media = db.get(MediaAsset, media_id)
    if media is None or not media.sha256:
        return UNKNOWN
    path = _media_path(media)
    try:
        if not path.is_file() or cloud_only(path):
            return UNKNOWN
    except OSError:
        return UNKNOWN
    size, mtime = file_signature(path)
    if (
        media.sha256_size is not None and size is not None
        and int(media.sha256_size) == int(size)
        and media.sha256_mtime is not None and mtime is not None
        and abs(float(media.sha256_mtime) - float(mtime)) < 0.002
    ):
        return SAME
    try:
        digest = _sha256_file(path)
    except OSError:
        return UNKNOWN
    if digest != media.sha256:
        media.quick_sha256 = None
        media.quick_size = None
        media.quick_mtime = None
        db.flush()
        return DIFFERENT
    remember_sha256(media, path, digest)
    db.flush()
    return SAME


# ── Recherche dans un dossier ───────────────────────────────────────────


def _parts(path: str) -> List[str]:
    """Composants d'un chemin, quel que soit le séparateur enregistré.

    La lettre de disque (« E: ») n'en fait pas partie : c'est elle qui change.
    """
    return [
        part for part in str(path).replace("\\", "/").split("/")
        if part and not part.endswith(":")
    ]


def _common_tail(a: str, b: str) -> int:
    """Nombre de composants identiques en fin de chemin (sans la casse)."""
    pa, pb = _parts(a), _parts(b)
    count = 0
    while count < min(len(pa), len(pb)) and pa[-1 - count].lower() == pb[-1 - count].lower():
        count += 1
    return count


def tail_candidate(folder: Path, old_path: str) -> Optional[Path]:
    """Fichier du dossier qui reprend la plus longue fin de l'ancien chemin.

    « E:\\Mada\\J2\\G001.mp4 » sous « F:\\Mada » donne « F:\\Mada\\J2\\G001.mp4 » :
    le préfixe a changé, la fin est la même. Quelques accès disque par vidéo,
    aucun parcours du dossier.
    """
    parts = _parts(old_path)
    # La racine choisie peut elle-même reprendre un morceau de l'ancien chemin.
    for start in range(len(parts)):
        candidate = folder.joinpath(*parts[start:])
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


class FolderIndex:
    """Vidéos d'un dossier et de ses sous-dossiers, par nom et par taille."""

    def __init__(self) -> None:
        self.by_name: Dict[str, List[Path]] = {}
        self._sizes: Optional[Dict[int, List[Path]]] = None
        self.files: List[Path] = []

    @classmethod
    def scan(cls, folder: Path, should_stop: Optional[StopFn] = None) -> "FolderIndex":
        index = cls()
        for root, _dirs, names in os.walk(folder, onerror=lambda _exc: None):
            if should_stop is not None and should_stop():
                break
            for name in names:
                if Path(name).suffix.lower() not in VIDEO_SUFFIXES:
                    continue
                path = Path(root) / name
                index.files.append(path)
                index.by_name.setdefault(name.lower(), []).append(path)
        return index

    def named(self, name: str, old_path: str) -> List[Path]:
        """Fichiers de ce nom, celui qui ressemble le plus à l'ancien chemin d'abord."""
        hits = list(self.by_name.get(str(name).lower(), []))
        hits.sort(key=lambda p: (-_common_tail(str(p), old_path), str(p).lower()))
        return hits

    def sized(self, size: Optional[int]) -> List[Path]:
        """Fichiers de cette taille (la taille n'est lue qu'à la première demande)."""
        if size is None:
            return []
        if self._sizes is None:
            self._sizes = {}
            for path in self.files:
                try:
                    self._sizes.setdefault(int(path.stat().st_size), []).append(path)
                except OSError:
                    continue
        return list(self._sizes.get(int(size), []))


def locate_files(
    folder: str, old_paths: Iterable[str], *, should_stop: Optional[StopFn] = None,
) -> Dict[str, str]:
    """Retrouve des fichiers **par leur nom** sous `folder` (sans empreinte).

    Sert aux vidéos de la mire, que la base ne connaît pas : ancien chemin
    vers nouveau chemin, pour ceux qui ont été retrouvés. Un nom présent
    plusieurs fois n'est retenu que si la fin du chemin désigne un seul
    fichier.
    """
    root = Path(folder)
    out: Dict[str, str] = {}
    index: Optional[FolderIndex] = None
    for old in old_paths:
        if not old:
            continue
        hit = tail_candidate(root, old)
        if hit is None:
            if index is None:
                index = FolderIndex.scan(root, should_stop)
            parts = _parts(old)
            hits = index.named(parts[-1], old) if parts else []
            if len(hits) == 1 or (
                len(hits) > 1 and _common_tail(str(hits[0]), old) > _common_tail(str(hits[1]), old)
            ):
                hit = hits[0]
        if hit is not None:
            out[old] = str(hit)
    return out


def _candidate_rank(path: Path, name: str, old_path: str) -> tuple:
    """Ordre d'essai d'un candidat : même nom, fin de chemin commune, nom proche.

    Le nom ne décide jamais : il fait seulement lire en premier le fichier
    qui a le plus de chances d'être le bon.
    """
    candidate = str(path.name).lower()
    wanted = str(name or "").lower()
    stem_a, stem_b = Path(candidate).stem, Path(wanted).stem
    shared = 0
    while shared < min(len(stem_a), len(stem_b)) and stem_a[shared] == stem_b[shared]:
        shared += 1
    return (candidate != wanted, -_common_tail(str(path), old_path), -shared, str(path).lower())


def _taken_paths(db: Session, project_id: Optional[str], media_id: str) -> set[str]:
    """Chemins déjà enregistrés pour d'autres vidéos du même projet."""
    query = select(MediaAsset.rel_path).where(MediaAsset.id != media_id)
    if project_id:
        query = query.where(MediaAsset.project_id == project_id)
    return {os.path.normcase(str(path)) for path in db.scalars(query)}


def plan_relink(
    db: Session,
    session_id: str,
    folder: str,
    *,
    progress: Optional[ProgressFn] = None,
    should_stop: Optional[StopFn] = None,
) -> Dict[str, Any]:
    """Cherche sous `folder` chaque vidéo manquante de la session. N'écrit rien.

    Renvoie ``found`` (empreinte identique : à relier), ``different`` (même
    nom, contenu différent ou empreinte d'origine inconnue : demande une
    confirmation explicite), ``not_found`` et ``folder``. Chaque élément porte
    ``media_id, pair_id, position, side, name, old_path`` et, s'il y a lieu,
    ``new_path``, ``how`` et ``reason``.
    """
    root = Path(folder)
    plan: Dict[str, Any] = {
        "session_id": session_id, "folder": str(root),
        "found": [], "different": [], "not_found": [], "stopped": False,
    }
    if not root.is_dir():
        raise FileNotFoundError(f"Dossier introuvable : {root}")
    missing = missing_media(db, session_id)
    total = len(missing)
    index: Optional[FolderIndex] = None
    used: set[str] = set()

    def base(item: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "media_id": item["media_id"], "pair_id": item["pair_id"],
            "position": item["position"], "side": item["side"],
            "name": item["name"], "old_path": item["stored_path"] or item["path"],
        }

    for done, item in enumerate(missing):
        if should_stop is not None and should_stop():
            plan["stopped"] = True
            break
        if progress is not None:
            progress(done, total, item["name"])
        media = db.get(MediaAsset, item["media_id"])
        if media is None:
            continue
        old = item["stored_path"] or item["path"]
        taken = _taken_paths(db, media.project_id, media.id)

        def free(path: Path) -> bool:
            key = os.path.normcase(str(path))
            return key not in used and key not in taken

        candidates: List[tuple[Path, str]] = []
        direct = tail_candidate(root, old)
        if direct is not None and free(direct):
            candidates.append((direct, HOW_PREFIX))
        chosen: Optional[tuple[Path, str]] = None
        refused: Optional[tuple[Path, str]] = None

        def try_candidates(items: List[tuple[Path, str]]) -> Optional[tuple[Path, str]]:
            nonlocal refused
            for path, how in items:
                key = os.path.normcase(str(path))
                if key in verdict_for:
                    continue
                try:
                    verdict, _digest = check_fingerprint(db, media, path)
                except OSError:
                    # OneDrive pas encore sur ce PC, fichier illisible : on ne
                    # le lit pas, on ne le relie pas.
                    verdict = UNKNOWN
                verdict_for[key] = verdict
                if verdict == SAME:
                    return path, how
                if refused is None and how != HOW_CONTENT:
                    refused = (path, verdict)
            return None

        verdict_for: Dict[str, str] = {}
        chosen = try_candidates(candidates)
        if chosen is None:
            if index is None:
                index = FolderIndex.scan(root, should_stop)
            # Tous les fichiers de la même taille, le nom ne servant qu'à
            # les trier : un fichier renommé est trouvé aussi vite qu'un
            # fichier déplacé, et un homonyme d'une autre taille n'est
            # jamais lu en entier.
            reference = media.quick_size if media.quick_size is not None else media.sha256_size
            if media.quick_sha256 or media.sha256:
                # `how` ne fait que raconter : « même nom, ailleurs » ou
                # « renommée » ; un homonyme de même taille mais d'autre
                # contenu part à la confirmation.
                by_size = [
                    (p, HOW_NAME if p.name.lower() == str(item["name"]).lower() else HOW_CONTENT)
                    for p in index.sized(reference) if free(p)
                ]
                by_size.sort(key=lambda entry: _candidate_rank(entry[0], item["name"], old))
                chosen = try_candidates(by_size)
            if chosen is None:
                # Même nom, autre contenu (ou vidéo sans empreinte) : proposé
                # à la confirmation, jamais relié seul.
                by_name = [(p, HOW_NAME) for p in index.named(item["name"], old) if free(p)]
                chosen = try_candidates(by_name)

        entry = base(item)
        if chosen is not None:
            entry.update(new_path=str(chosen[0]), how=chosen[1])
            used.add(os.path.normcase(str(chosen[0])))
            plan["found"].append(entry)
        elif refused is not None:
            entry.update(
                new_path=str(refused[0]),
                reason=(
                    "empreinte d'origine inconnue" if refused[1] == UNKNOWN
                    else "contenu différent de la vidéo d'origine"
                ),
            )
            plan["different"].append(entry)
        else:
            plan["not_found"].append(entry)
    if progress is not None:
        progress(total, total, "")
    return plan


# ── Recherche automatique à l'ouverture d'une prise ─────────────────────


def nearby_folders(db: Session, media: MediaAsset, session_id: str) -> List[Path]:
    """Où chercher seul une vidéo absente : sans rien demander à personne.

    Le dossier des vidéos de la session, l'ancien dossier du fichier, puis
    leurs voisins (les autres dossiers de leur dossier parent) : une carte
    recopiée dans « Jour 2 » au lieu de « Jour 1 », un dossier renommé.
    """
    seen: set[str] = set()
    out: List[Path] = []

    def add(folder: Optional[Path]) -> None:
        if folder is None:
            return
        try:
            if not folder.is_dir():
                return
        except OSError:
            return
        key = os.path.normcase(str(folder))
        if key not in seen:
            seen.add(key)
            out.append(folder)

    bases: List[Path] = []
    folder = session_folder(db, session_id) if session_id else ""
    if folder:
        bases.append(Path(folder))
    stored = _stored_path(media)
    if stored and _is_absolute(stored):
        bases.append(Path(stored).parent)
    for base in bases:
        add(base)
    for base in bases:
        parent = base.parent
        if parent == base:
            continue
        try:
            siblings = sorted(p for p in parent.iterdir() if p.is_dir())
        except OSError:
            continue
        for sibling in siblings:
            add(sibling)
    return out


def _walk_videos(
    folders: Iterable[Path], *, should_stop: Optional[StopFn] = None,
) -> List[Path]:
    """Vidéos de ces dossiers, sous-dossiers compris, dans des bornes fixes."""
    files: List[Path] = []
    seen: set[str] = set()
    for folder in folders:
        base_depth = len(Path(folder).parts)
        for root, dirs, names in os.walk(folder, onerror=lambda _exc: None):
            if should_stop is not None and should_stop():
                return files
            if len(Path(root).parts) - base_depth >= NEARBY_MAX_DEPTH:
                dirs[:] = []
            for name in names:
                if Path(name).suffix.lower() not in VIDEO_SUFFIXES:
                    continue
                path = Path(root) / name
                key = os.path.normcase(str(path))
                if key in seen:
                    continue
                seen.add(key)
                files.append(path)
                if len(files) >= NEARBY_MAX_FILES:
                    return files
    return files


def find_nearby(
    db: Session, media_id: str, session_id: str, *, should_stop: Optional[StopFn] = None,
) -> Optional[Dict[str, Any]]:
    """Cherche par empreinte rapide une vidéo absente, près de la session.

    N'écrit rien. Seuls les fichiers de la même taille sont lus (12 Mo
    chacun) ; le nom ne fait que trier. Rend ``{"media_id", "new_path",
    "how": "nearby", "old_path"}`` pour un fichier d'empreinte identique, ou
    None. Le chemin n'est réécrit que par `relink_media`, qui revérifie.
    """
    media = db.get(MediaAsset, media_id)
    if media is None or not (media.quick_sha256 or media.sha256):
        return None
    reference = media.quick_size if media.quick_size is not None else media.sha256_size
    if reference is None:
        return None
    old = _stored_path(media)
    name = Path(old).name
    taken = _taken_paths(db, media.project_id, media.id)
    candidates: List[Path] = []
    for path in _walk_videos(nearby_folders(db, media, session_id), should_stop=should_stop):
        key = os.path.normcase(str(path))
        if key in taken or key == os.path.normcase(old):
            continue
        try:
            if int(path.stat().st_size) != int(reference):
                continue
        except OSError:
            continue
        candidates.append(path)
    candidates.sort(key=lambda p: _candidate_rank(p, name, old))
    for path in candidates:
        if should_stop is not None and should_stop():
            return None
        try:
            verdict, _digest = check_fingerprint(db, media, path)
        except OSError:
            continue
        if verdict == SAME:
            return {"media_id": media.id, "new_path": str(path), "how": HOW_NEARBY,
                    "old_path": old}
    return None


# ── Écriture ────────────────────────────────────────────────────────────


def relink_media(
    db: Session, media_id: str, new_path: str, *, force: bool = False,
) -> Dict[str, Any]:
    """Pointe la vidéo `media_id` vers `new_path` après contrôle d'empreinte.

    Lève `FingerprintMismatch` si le contenu diffère (ou si l'empreinte
    d'origine est inconnue) et que `force` est faux ; `RelinkConflict` si le
    fichier est déjà une autre vidéo de la base. Avec `force`, la vidéo prend
    l'empreinte du nouveau fichier : c'est une décision de l'utilisateur.
    """
    path = Path(new_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    media = db.get(MediaAsset, media_id)
    if media is None:
        raise ValueError("Vidéo inconnue dans la base")
    name = Path(media.rel_path).name
    old_path = _stored_path(media)
    if os.path.normcase(str(path)) in _taken_paths(db, media.project_id, media.id):
        other = db.scalar(
            select(MediaAsset).where(
                MediaAsset.id != media.id, MediaAsset.rel_path == str(path),
            )
        )
        owner = find_session_for_media(db, other.id) if other is not None else None
        where = f" de la session « {owner.name} »" if owner is not None else ""
        raise RelinkConflict(
            f"Le fichier « {path.name} » est déjà une autre vidéo{where} : "
            "il ne peut pas remplacer aussi celle-ci."
        )
    verdict, digest = check_fingerprint(db, media, path)  # CloudOnlyFile remonte
    if verdict != SAME and not force:
        if verdict == UNKNOWN:
            raise FingerprintMismatch(
                f"Rien ne permet de vérifier que le fichier choisi est bien « {name} » "
                "(aucune empreinte n'avait été notée)."
            )
        raise FingerprintMismatch(
            f"Le fichier choisi n'est pas la vidéo attendue « {name} » "
            "(empreinte SHA-256 différente)."
        )
    if verdict != SAME:
        # Décision explicite : la vidéo décrit désormais ce fichier-là.
        media.sha256 = None
        full = sha256_for_path(db, path, candidates=[media])
        media.rel_path = str(path)
        remember_sha256(media, path, full)
        remember_quick(media, path)
    elif media.quick_sha256 and digest == media.quick_sha256:
        # Reconnue par l'empreinte rapide : sa signature suit le fichier.
        # L'empreinte complète reste à prouver (`prove_media`) si la date
        # du fichier a changé.
        media.rel_path = str(path)
        size, mtime = file_signature(path)
        media.quick_size, media.quick_mtime = size, mtime
    else:
        # Reconnue par l'empreinte complète : l'empreinte rapide est
        # calculée maintenant, une fois.
        media.rel_path = str(path)
        remember_sha256(media, path, str(media.sha256))
        remember_quick(media, path)
    db.flush()
    return {
        "media_id": media.id, "path": str(path), "old_path": old_path,
        "sha256": media.sha256 or "", "verified": verdict == SAME,
    }


def apply_relink(
    db: Session,
    session_id: str,
    items: Iterable[Dict[str, Any]],
    *,
    force: bool = False,
) -> Dict[str, Any]:
    """Relie les vidéos d'un plan (`found`, ou `different` avec `force`).

    Renvoie ``relinked`` (éléments reliés, avec ``old_path`` et ``path``),
    ``refused`` (éléments écartés et pourquoi) et ``folder`` (dossier des
    vidéos de la session, recalculé).
    """
    relinked: List[Dict[str, Any]] = []
    refused: List[Dict[str, Any]] = []
    for item in items or []:
        try:
            result = relink_media(db, str(item["media_id"]), str(item["new_path"]), force=force)
        except (ValueError, OSError) as exc:
            refused.append({**item, "reason": str(exc)})
            continue
        relinked.append({**item, **result})
    folder = remember_folder_from_media(db, session_id) if session_id else ""
    return {"relinked": relinked, "refused": refused, "folder": folder}
