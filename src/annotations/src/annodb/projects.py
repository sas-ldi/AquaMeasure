"""Project and media asset helpers."""

from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from pathlib import Path
from typing import Callable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import MediaAsset, Project

_PKG_ROOT = Path(__file__).resolve().parents[2]
_MEDIA_ROOT = _PKG_ROOT / "data" / "media"
_APP_ROOT = _PKG_ROOT.parent


def media_root() -> Path:
    _MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    return _MEDIA_ROOT


def resolve_project_ids(
    session: Session, names: Optional[list[str]],
) -> Optional[list[str]]:
    """Noms **ou** identifiants de projets → identifiants réels.

    Les filtres d'export attendent des `project_id` (des UUID). Passer
    directement ce que l'opérateur a tapé (`--project "Sortie mai"`) comparait
    un nom à un UUID : le filtre ne retenait rien et l'export sortait vide,
    sans le moindre message. Un nom inconnu est signalé ; si **aucun** n'est
    reconnu, on renvoie `None` (pas de filtre) plutôt qu'une liste vide, qui
    filtrerait tout.
    """
    if not names:
        return None
    ids: list[str] = []
    for name in names:
        row = session.scalar(
            select(Project).where((Project.id == name) | (Project.name == name))
        )
        if row is None:
            print(f"[!] Projet inconnu, ignoré : {name}")
            continue
        if row.id not in ids:
            ids.append(row.id)
    if not ids:
        print("[!] Aucun projet reconnu - export sur la base entière.")
        return None
    return ids


def get_or_create_project(
    session: Session,
    name: str,
    description: Optional[str] = None,
    project_id: Optional[str] = None,
) -> Project:
    existing = session.scalar(select(Project).where(Project.name == name))
    if existing:
        return existing
    proj = Project(
        id=project_id or str(uuid.uuid4()),
        name=name,
        description=description,
    )
    session.add(proj)
    session.flush()
    return proj


# Rappel de progression d'une empreinte : (octets lus, octets du fichier).
Progress = Callable[[int, int], None]


def _sha256_file(path: Path, progress: Optional[Progress] = None) -> str:
    h = hashlib.sha256()
    total = path.stat().st_size if progress is not None else 0
    done = 0
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            if progress is not None:
                done += len(chunk)
                progress(done, total)
    return h.hexdigest()


def file_signature(path: Path) -> tuple[Optional[int], Optional[float]]:
    """(taille, date de modification) - la signature qui valide le cache sha256."""
    try:
        st = path.stat()
    except OSError:
        return None, None
    # mtime arrondi : les systèmes de fichiers ne conservent pas tous la même
    # précision, et une différence de microseconde ne veut rien dire ici.
    return int(st.st_size), round(float(st.st_mtime), 3)


def _signature_matches(media: MediaAsset, size: Optional[int], mtime: Optional[float]) -> bool:
    if not media.sha256 or media.sha256_size is None or media.sha256_mtime is None:
        return False
    if size is None or mtime is None:
        return False
    return int(media.sha256_size) == int(size) and abs(
        float(media.sha256_mtime) - float(mtime)
    ) < 0.002


def sha256_for_path(
    session: Session,
    path: Path,
    *,
    project_id: Optional[str] = None,
    candidates: Optional[list[MediaAsset]] = None,
    progress: Optional[Progress] = None,
) -> str:
    """sha256 du fichier, **réutilisé** si (taille, mtime) n'ont pas bougé.

    `progress(octets lus, total)` est rappelé pendant la lecture (jamais quand
    l'empreinte vient du cache) : l'import montre où il en est.

    Le condensé d'une vidéo de plusieurs Go était recalculé à chaque annotation
    et à chaque enregistrement de session, sur le thread UI : c'est le gel
    observé sur `saveSession`. Le cache est porté par `media_assets`
    (`sha256_size`, `sha256_mtime`) : il survit au redémarrage, et la moindre
    réécriture du fichier l'invalide.
    """
    size, mtime = file_signature(path)
    rows = list(candidates) if candidates is not None else _media_candidates(
        session, path, project_id,
    )
    for media in rows:
        if _signature_matches(media, size, mtime):
            return str(media.sha256)

    sha = _sha256_file(path) if progress is None else _sha256_file(path, progress)
    for media in rows:
        # Jamais l'empreinte d'un autre contenu (X1) : seulement la même, ou
        # une première empreinte pour la ligne qui désigne exactement ce
        # fichier (pas une homonyme trouvée par son seul nom).
        if media.sha256 == sha or (not media.sha256 and _designates(media, path)):
            media.sha256 = sha
            media.sha256_size = size
            media.sha256_mtime = mtime
    return sha


def _designates(media: MediaAsset, path: Path) -> bool:
    """Le chemin enregistré du média est-il exactement ce fichier ?"""
    stored = Path(str(media.rel_path or ""))
    target = os.path.normcase(str(Path(path).resolve()))
    candidates = [stored] if stored.is_absolute() else [media_root() / stored]
    for cand in candidates:
        try:
            if os.path.normcase(str(cand.resolve())) == target:
                return True
        except OSError:
            continue
    return False


def _media_candidates(
    session: Session, path: Path, project_id: Optional[str],
) -> list[MediaAsset]:
    """Lignes média susceptibles de décrire ce fichier (mêmes chemins connus)."""
    rel_candidates = {str(path), path.name}
    try:
        rel_candidates.add(str(path.relative_to(media_root())))
    except ValueError:
        pass
    q = select(MediaAsset).where(MediaAsset.rel_path.in_(sorted(rel_candidates)))
    if project_id:
        q = q.where(MediaAsset.project_id == project_id)
    return list(session.scalars(q))


def remember_sha256(media: MediaAsset, path: Path, sha: str) -> None:
    """Grave le condensé et la signature du fichier qui l'a produit."""
    size, mtime = file_signature(path)
    media.sha256 = sha
    media.sha256_size = size
    media.sha256_mtime = mtime


# ── Empreinte rapide : l'identité d'une vidéo (D15) ─────────────────────

# Verdicts de `media_file_state` et `verify_media_file`.
FILE_SAME = "same"            # le fichier est bien la vidéo du média
FILE_CHANGED = "changed"      # un autre contenu est à cet endroit
FILE_MISSING = "missing"      # aucun fichier à cet endroit
FILE_CLOUD = "cloud"          # fichier OneDrive pas encore sur ce PC
FILE_UNVERIFIED = "unverified"  # date changée, taille identique : à relire

MEDIA_CHANGED_TEXT = (
    "« {name} » n'est plus la vidéo enregistrée à cet endroit : le fichier a "
    "été remplacé par une autre vidéo. Rien n'a été écrit. Reliez la vidéo "
    "d'origine depuis la page Sessions (« Relier… »)."
)


class MediaContentChanged(ValueError):
    """Le fichier d'un chemin connu n'a plus le contenu du média enregistré."""

    def __init__(self, path: Path | str, media_id: str = ""):
        self.path = Path(path)
        self.media_id = media_id
        super().__init__(MEDIA_CHANGED_TEXT.format(name=self.path.name))


# ── Vidéo incomplète (R-VIDÉO, lot T) ──────────────────────────────────────
# Un téléchargement ou une copie interrompus laissent un fichier qui s'ouvre,
# annonce toutes ses images, puis s'arrête en route (« partial file ») : la
# détection tournait dessus sans rien dire. Refusé au seul moment où la vidéo
# entre en base ; une vidéo déjà connue n'est jamais recontrôlée ici.
MEDIA_INCOMPLETE_TEXT = "Vidéo incomplète (copie ou téléchargement interrompu ?) : « {name} »"
# Le nombre d'images annoncé par le conteneur peut dépasser d'une ou deux
# images ce qui se décode : la fin est lisible si une image se lit dans la
# dernière seconde annoncée.
INCOMPLETE_TAIL_S = 1.0


class MediaIncomplete(ValueError):
    """La fin annoncée de la vidéo ne se lit pas : fichier tronqué."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        super().__init__(MEDIA_INCOMPLETE_TEXT.format(name=self.path.name))


def video_end_reads(cap, frame_count: int, fps: Optional[float]) -> bool:
    """La dernière image annoncée se lit-elle ? Deux sauts au plus, aucune
    lecture complète. `cap` : un `cv2.VideoCapture` ouvert."""
    import cv2

    last = int(frame_count) - 1
    if last < 0:
        return True
    tail = max(1, int(round(float(fps or 0.0) * INCOMPLETE_TAIL_S)))
    for index in dict.fromkeys((last, max(0, last - tail))):
        cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, _frame = cap.read()
        if ok:
            return True
    return False


def _same_mtime(a: Optional[float], b: Optional[float]) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) < 0.002


def remember_quick(media: MediaAsset, path: Path, digest: Optional[str] = None) -> str:
    """Grave l'empreinte rapide du fichier `path` sur le média (calculée au besoin)."""
    from .fingerprint import quick_fingerprint

    size, mtime = file_signature(path)
    if digest is None:
        digest = quick_fingerprint(path, size=size)
    media.quick_sha256 = digest
    media.quick_size = size
    media.quick_mtime = mtime
    return digest


def _reference_size(media: MediaAsset) -> Optional[int]:
    """Taille connue de la vidéo (empreinte rapide, sinon empreinte complète)."""
    if media.quick_size is not None:
        return int(media.quick_size)
    if media.sha256_size is not None:
        return int(media.sha256_size)
    return None


def media_file_state(media: MediaAsset, path: Path) -> str:
    """Le fichier `path` est-il la vidéo `media` ? Réponse sans lire le fichier.

    Un simple `stat` : `FILE_SAME` quand taille et date sont celles du
    dernier calcul d'empreinte, `FILE_CHANGED` quand la taille diffère (un
    autre contenu, sûr), `FILE_UNVERIFIED` quand seule la date a bougé ou que
    la vidéo n'a encore aucune empreinte rapide (à vérifier en lisant
    12 Mo), `FILE_MISSING` et `FILE_CLOUD` sinon.
    """
    from .fingerprint import cloud_only

    path = Path(path)
    try:
        if not path.is_file():
            return FILE_MISSING
    except OSError:
        return FILE_MISSING
    if cloud_only(path):
        return FILE_CLOUD
    size, mtime = file_signature(path)
    if size is None:
        return FILE_MISSING
    reference = _reference_size(media)
    if reference is not None and int(size) != reference:
        return FILE_CHANGED
    if media.quick_sha256 and media.quick_size is not None and _same_mtime(media.quick_mtime, mtime):
        return FILE_SAME
    return FILE_UNVERIFIED


def verify_media_file(media: MediaAsset, path: Path) -> str:
    """Vérifie, en lisant au plus 12 Mo, que `path` est la vidéo `media`.

    N'écrit que l'empreinte rapide (et sa signature) sur le média, jamais un
    autre contenu : un fichier différent rend `FILE_CHANGED` sans rien
    modifier. Média ancien sans empreinte rapide : elle est calculée au
    premier accès, après contrôle par l'empreinte complète en cache (taille
    et date identiques), sinon par l'empreinte complète relue. Média sans
    aucune empreinte : rien à comparer, celle du fichier est retenue.
    À appeler hors du fil de l'interface (lecture disque, parfois du fichier
    entier pour un média ancien dont la date a changé).
    """
    from .fingerprint import CloudOnlyFile, quick_fingerprint

    path = Path(path)
    state = media_file_state(media, path)
    if state != FILE_UNVERIFIED:
        return state
    size, mtime = file_signature(path)
    try:
        if media.quick_sha256:
            digest = quick_fingerprint(path, size=size)
            if digest != media.quick_sha256:
                return FILE_CHANGED
            media.quick_size = size
            media.quick_mtime = mtime
            return FILE_SAME
        # Média d'avant l'empreinte rapide.
        if media.sha256:
            if not _signature_matches(media, size, mtime) and _sha256_file(path) != media.sha256:
                return FILE_CHANGED
            if not _signature_matches(media, size, mtime):
                remember_sha256(media, path, str(media.sha256))
        remember_quick(media, path)
        return FILE_SAME
    except CloudOnlyFile:
        return FILE_CLOUD
    except OSError:
        return FILE_MISSING


def find_by_quick(
    session: Session, digest: str, size: Optional[int], *, project_id: Optional[str] = None,
) -> Optional[MediaAsset]:
    """Média dont l'empreinte rapide (et la taille) valent celles-ci."""
    if not digest:
        return None
    query = select(MediaAsset).where(MediaAsset.quick_sha256 == digest)
    if size is not None:
        query = query.where(MediaAsset.quick_size == int(size))
    if project_id:
        query = query.where(MediaAsset.project_id == project_id)
    return session.scalars(query.order_by(MediaAsset.created_at)).first()


def register_media(
    session: Session,
    *,
    project_id: str,
    file_path: Path,
    media_type: Optional[str] = None,
    copy_into_store: bool = True,
    progress: Optional[Progress] = None,
    known_sha256: Optional[str] = None,
) -> MediaAsset:
    """Rend le média de ce fichier, créé s'il est nouveau.

    `progress` suit la lecture de l'empreinte complète. `known_sha256` :
    l'empreinte complète de CE fichier, que l'appelant vient de calculer dans
    la même transaction (elle était lue deux fois de suite à l'import).
    Une vidéo nouvelle dont la fin ne se lit pas lève `MediaIncomplete`.
    """
    file_path = file_path.resolve()
    if not file_path.exists():
        raise FileNotFoundError(file_path)

    if media_type is None:
        media_type = "video" if file_path.suffix.lower() in {".mp4", ".avi", ".mov", ".mkv"} else "image"

    if copy_into_store:
        dest_dir = media_root() / project_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / file_path.name
        if dest.resolve() != file_path and not dest.exists():
            shutil.copy2(file_path, dest)
        rel_path = f"{project_id}/{file_path.name}"
        stored = dest
    else:
        try:
            rel_path = str(file_path.relative_to(media_root()))
        except ValueError:
            rel_path = str(file_path.resolve())
        stored = file_path

    # Un chemin déjà connu dont le contenu a changé (GOPR0001.MP4 recopié
    # d'une autre carte par-dessus) n'est jamais réécrit en silence : la
    # vidéo enregistrée garde son empreinte, ses mesures et ses pistes (X1).
    existing = session.scalar(
        select(MediaAsset).where(
            MediaAsset.project_id == project_id,
            MediaAsset.rel_path == rel_path,
        )
    )
    if existing is not None and verify_media_file(existing, stored) == FILE_CHANGED:
        raise MediaContentChanged(stored, existing.id)

    # Empreinte rapide : l'identité (D15). Un fichier renommé ou déplacé
    # retrouve sa vidéo sans relire ses gigaoctets.
    from .fingerprint import quick_fingerprint

    size, _mtime = file_signature(stored)
    quick = quick_fingerprint(stored, size=size)

    # Condensé d'abord : s'il est en cache, on ne relit pas le fichier - et si
    # la ligne existe déjà avec ses dimensions, on évite aussi d'ouvrir la
    # vidéo pour redemander une taille qu'on connaît.
    known = _media_candidates(session, stored, project_id)
    if existing is not None and existing not in known:
        known.append(existing)
    sha = known_sha256 or sha256_for_path(
        session, stored, project_id=project_id, candidates=known, progress=progress)

    by_hash = session.scalar(
        select(MediaAsset).where(
            MediaAsset.project_id == project_id,
            MediaAsset.sha256 == sha,
        )
    )
    if by_hash is not None and by_hash.width:
        if by_hash.rel_path != rel_path:
            by_hash.rel_path = rel_path
        remember_sha256(by_hash, stored, sha)
        remember_quick(by_hash, stored, quick)
        session.flush()
        return by_hash

    width = height = frame_count = None
    fps = None
    end_reads = True
    try:
        import cv2
        if media_type == "image":
            img = cv2.imread(str(stored))
            if img is not None:
                height, width = img.shape[:2]
        else:
            cap = cv2.VideoCapture(str(stored))
            if cap.isOpened():
                width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                fps = cap.get(cv2.CAP_PROP_FPS) or None
                frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                if by_hash is None and existing is None:
                    # Vidéo nouvelle seulement (R-VIDÉO).
                    end_reads = video_end_reads(cap, frame_count, fps)
            cap.release()
    except ImportError:
        pass

    if by_hash:
        if by_hash.rel_path != rel_path:
            by_hash.rel_path = rel_path
        if width and not by_hash.width:
            by_hash.width = width
            by_hash.height = height
            by_hash.fps = fps
            by_hash.frame_count = frame_count
        remember_sha256(by_hash, stored, sha)
        remember_quick(by_hash, stored, quick)
        session.flush()
        return by_hash

    if existing is not None:
        # Même contenu (vérifié plus haut), empreinte complète encore jamais
        # notée : on la grave, jamais par-dessus une autre.
        if existing.sha256 and existing.sha256 != sha:
            raise MediaContentChanged(stored, existing.id)
        remember_sha256(existing, stored, sha)
        remember_quick(existing, stored, quick)
        session.flush()
        return existing

    if not end_reads:
        raise MediaIncomplete(stored)
    media = MediaAsset(
        id=str(uuid.uuid4()),
        project_id=project_id,
        media_type=media_type,
        rel_path=rel_path,
        width=width,
        height=height,
        fps=fps,
        frame_count=frame_count,
    )
    remember_sha256(media, stored, sha)
    remember_quick(media, stored, quick)
    session.add(media)
    session.flush()
    return media


def resolve_media_path(media: MediaAsset) -> Path:
    """Chemin du fichier sur le disque : chemin enregistré, ou magasin de médias.

    Aucune recherche par le seul nom (X2) : un fichier homonyme du dossier du
    programme (`annotations/data/media`, `camera_parameters/videos.txt`)
    n'est pas la vidéo de la prise. Une vidéo absente est rendue telle
    quelle (chemin enregistré) : l'appelant la dit « introuvable », et la
    recherche se fait par empreinte (`relink.py`).
    """
    p = Path(media.rel_path)
    if p.is_absolute():
        return p
    candidate = media_root() / media.rel_path
    if candidate.is_file():
        return candidate
    if p.is_file():
        return p
    return candidate
