"""Sauvegardes complètes des données AquaMeasure : créer, lister, restaurer.

Pourquoi ce module existe
-------------------------
Avant lui, la seule sauvegarde copiait le fichier `.db` dans un dossier choisi
à la main : les calibrations et synchros rangées par session
(`camera_parameters/`) restaient de côté, alors que l'export en a besoin ; rien
ne se faisait seul ; aucune restauration n'existait ; et la base se migrait à
l'ouverture d'une nouvelle version sans aucune copie avant (audit
`design/retours-terrain-2026-10/11-audit-parcours.md`, « Comment on garde les
données »).

Une sauvegarde
--------------
Un dossier daté ``<racine>/sauvegardes/AAAA-MM-JJ_HHMMSS_<type>/`` :

    fish_annotations.db    copie cohérente (API `sqlite3.Connection.backup`,
                           journal WAL compris, même base ouverte)
    camera_parameters/     calibrations et synchros, par session
    app_settings.json      réglages (opérateur, seuils…)
    storage.json           copie, pour mémoire (jamais restaurée)
    manifest.json          inventaire : type, date, version, tailles, nombre de
                           sessions, prises, poissons, observations, et la
                           liste des vidéos référencées (chemin, sha256)

Les vidéos ne sont jamais copiées : elles restent sur leur disque.

Le dossier s'écrit d'abord sous le nom ``….partiel`` puis est renommé : une
sauvegarde interrompue (disque plein, coupure de courant) ne se confond jamais
avec une sauvegarde complète. La place libre est vérifiée avant (taille des
données + 10 %).

Restauration
------------
Une base ouverte ne se remplace pas à chaud : on la *programme*
(`storage.json`, clé `restauration_en_attente`), et `main.py` l'applique au
démarrage suivant, avant toute ouverture de la base. On fait d'abord une
sauvegarde « avant-restauration » de l'état actuel ; si quoi que ce soit
échoue, l'état actuel reste en place et le message le dit.

Ce module est en pur `stdlib` (pas de Qt) : il tourne avant la création de
l'interface.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import app_settings, storage_config

log = logging.getLogger(__name__)

BACKUPS_SUBDIR = storage_config.BACKUPS_SUBDIR
# Journal d'échange d'une restauration, sous la racine : écrit avant de
# toucher au moindre fichier, effacé à la fin. Sa présence au démarrage
# signale une restauration interrompue (coupure de courant).
SWAP_JOURNAL_NAME = "restauration_en_cours.json"
# Projet du registre de la page Mesure : « poissons » compte les mêmes
# lignes que lui. Recopie de `fish_annotate.REGISTRY_PROJECT` (module à la
# racine du dépôt, que annotations n'importe pas) ; un test vérifie l'égalité.
REGISTRY_PROJECT = "madagascar_measure"
MANIFEST_NAME = "manifest.json"
MANIFEST_FORMAT = 1
PARTIAL_SUFFIX = ".partiel"
SETTINGS_NAME = app_settings.SETTINGS_FILE_NAME
STORAGE_COPY_NAME = storage_config.CONFIG_FILE_NAME
JOURNAL_NAME = "journal.txt"

TYPE_AUTO = "automatique"
TYPE_MANUAL = "manuelle"
TYPE_UPDATE = "avant-mise-a-jour"
TYPE_RESTORE = "avant-restauration"
TYPES = (TYPE_AUTO, TYPE_MANUAL, TYPE_UPDATE, TYPE_RESTORE)
TYPE_LABELS = {
    TYPE_AUTO: "Automatique",
    TYPE_MANUAL: "Manuelle",
    TYPE_UPDATE: "Avant mise à jour",
    TYPE_RESTORE: "Avant restauration",
}

# Combien on en garde, par type. Les manuelles n'y sont pas : jamais effacées.
KEEP_BY_TYPE = {TYPE_AUTO: 10, TYPE_UPDATE: 5, TYPE_RESTORE: 5}

# Marge exigée au-delà de la taille des données avant d'écrire.
SPACE_MARGIN = 0.10
# En dessous, la page avertit : une mesure ou une sauvegarde peut échouer.
LOW_SPACE_BYTES = 2 * 1024 ** 3
# Un `.partiel` plus vieux que ça vient d'une sauvegarde interrompue.
STALE_PARTIAL_SECONDS = 600
# Attente maximale d'un fichier encore verrouillé (ancienne instance qui se
# ferme pendant que la nouvelle démarre, après « Redémarrer maintenant »).
LOCK_WAIT_SECONDS = 15.0

# Repères d'un dossier synchronisé, cherchés dans le chemin (minuscules).
SYNC_MARKERS = (
    ("onedrive", "OneDrive"),
    ("google drive", "Google Drive"),
    ("googledrive", "Google Drive"),
    ("my drive", "Google Drive"),
    ("dropbox", "Dropbox"),
    ("iclouddrive", "iCloud Drive"),
    ("icloud drive", "iCloud Drive"),
)

SETTING_AUTO_ON_CLOSE = "auto_backup_on_close"


class BackupError(RuntimeError):
    """Sauvegarde ou restauration refusée ; le message est prêt à afficher."""


class NotEnoughSpace(BackupError):
    def __init__(self, needed: int, free: int, folder: Path) -> None:
        self.needed = needed
        self.free = free
        self.folder = Path(folder)
        super().__init__(
            f"Place insuffisante sur {drive_label(folder)} : cette sauvegarde "
            f"demande {short_size(needed)} libres, il en reste "
            f"{short_size(free)}. Libérez de la place ou choisissez un autre "
            "disque. Rien n'a été écrit."
        )


# Messages produits au démarrage (restauration, copie avant mise à jour),
# relus par la page Paramètres une fois l'interface créée.
_startup_messages: List[Dict[str, Any]] = []
# Source de la restauration en cours dans ce processus : la rotation ne la
# touche jamais.
_restoring_from: Optional[Path] = None


# ── Petits outils ─────────────────────────────────────────────────────────


def backups_dir() -> Path:
    return storage_config.data_root() / BACKUPS_SUBDIR


def short_size(num_bytes: Optional[int]) -> str:
    """« 412 Go », « 1,4 Go » : la décimale disparaît au-delà de dix."""
    text = storage_config.human_size(num_bytes)
    head, _, unit = text.partition(" ")
    try:
        value = float(head.replace(",", "."))
    except ValueError:
        return text
    if value >= 10:
        return f"{int(round(value))} {unit}"
    return text


def drive_label(path: Path) -> str:
    """« C: » sous Windows, sinon le point de montage."""
    p = Path(path)
    return p.drive or p.anchor or str(p)


def _existing_parent(path: Path) -> Path:
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def free_space(path: Optional[Path] = None) -> Optional[int]:
    """Octets libres sur le disque de `path` (racine des données par défaut)."""
    target = _existing_parent(Path(path) if path else storage_config.data_root())
    try:
        return shutil.disk_usage(str(target)).free
    except OSError:
        return None


def free_space_text(path: Optional[Path] = None) -> str:
    target = Path(path) if path else storage_config.data_root()
    free = free_space(target)
    if free is None:
        return ""
    return f"{short_size(free)} libres sur {drive_label(target)}"


def low_space_warning(path: Optional[Path] = None, threshold: int = LOW_SPACE_BYTES) -> str:
    """Texte d'avertissement sous le seuil de place libre, sinon chaîne vide."""
    target = Path(path) if path else storage_config.data_root()
    free = free_space(target)
    if free is None or free >= threshold:
        return ""
    return (
        f"Il ne reste que {short_size(free)} libres sur {drive_label(target)} : "
        "libérez de la place, une mesure ou une sauvegarde pourrait échouer."
    )


def sync_service(path: Optional[Path] = None) -> Optional[str]:
    """Nom du service qui synchronise ce dossier, ou `None`."""
    target = str(Path(path) if path else storage_config.data_root()).lower()
    for marker, name in SYNC_MARKERS:
        if marker in target:
            return name
    return None


def sync_warning(path: Optional[Path] = None) -> str:
    service = sync_service(path)
    if not service:
        return ""
    return (
        f"Ce dossier est synchronisé par {service} : fermez AquaMeasure avant "
        "que la synchronisation ne copie la base."
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def journal(message: str) -> None:
    """Consigne un événement de sauvegarde (jamais bloquant)."""
    log.info(message)
    try:
        folder = backups_dir()
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().isoformat(timespec="seconds")
        with open(folder / JOURNAL_NAME, "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {message}\n")
    except OSError:
        pass


# ── Version de l'application ──────────────────────────────────────────────


def application_version() -> Optional[str]:
    """Version de l'exécutable Windows (« 2026.09.24 »), ou `None`.

    Seule la distribution compilée porte une version (ressource de l'exe,
    `packaging/windows-version.txt`) ; lancée depuis les sources,
    l'application n'en a pas.
    """
    if not getattr(sys, "frozen", False) or sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        exe = str(Path(sys.executable).resolve())
        ver = ctypes.windll.version
        size = ver.GetFileVersionInfoSizeW(exe, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(exe, 0, size, buf):
            return None
        ptr = ctypes.c_void_p()
        length = wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None
        words = ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD * 13)).contents
        # VS_FIXEDFILEINFO : [4] = dwProductVersionMS, [5] = dwProductVersionLS
        ms, ls = int(words[4]), int(words[5])
        return f"{ms >> 16}.{ms & 0xFFFF:02d}.{ls >> 16:02d}"
    except Exception:  # noqa: BLE001 - une version illisible n'est pas grave
        return None


def schema_fingerprint() -> str:
    """Empreinte du schéma attendu : le code qui crée et migre la base.

    Elle change dès que `schema.sql`, `models.py` ou les migrations de
    `connection.py` changent, c'est-à-dire exactement quand l'ouverture de la
    base risque de modifier sa structure. À défaut (fichiers illisibles), la
    date de modification du code de migration.

    Dans l'exe PyInstaller, le module compilé ne vit pas forcément à côté de
    ses sources : `aquameasure-windows.spec` embarque les `.py` de
    `annotations/src` et `annotations/db/schema.sql` comme données, sous
    `<dossier de l'exe>/annotations/` (`contents_directory="."`). On les
    cherche donc aussi là.
    """
    sources = _schema_sources()
    if sources is not None:
        digest = hashlib.sha256()
        try:
            for path in sources:
                digest.update(path.read_bytes())
            return "schema-" + digest.hexdigest()[:12]
        except OSError:
            pass
    for folder in _annodb_candidates():
        try:
            return f"migration-{int((folder / 'connection.py').stat().st_mtime)}"
        except OSError:
            continue
    return "inconnue"


def _annodb_candidates() -> List[Path]:
    """Dossiers où chercher les sources de `annodb`, dans l'ordre."""
    folders = [Path(__file__).resolve().parent]
    bases = []
    if getattr(sys, "frozen", False):
        bases.append(Path(sys.executable).resolve().parent)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bases.append(Path(meipass))
    for base in bases:
        folders.append(base / "annotations" / "src" / "annodb")
    return folders


def _schema_sources() -> Optional[tuple]:
    for folder in _annodb_candidates():
        sources = (
            folder / "connection.py",
            folder / "models.py",
            folder.parents[1] / "db" / "schema.sql",
        )
        if all(path.is_file() for path in sources):
            return sources
    return None


def current_version() -> str:
    """Ce que l'on compare d'un lancement à l'autre (`derniere_version`)."""
    app = application_version()
    schema = schema_fingerprint()
    return f"{app}+{schema}" if app else schema


# ── Créer ─────────────────────────────────────────────────────────────────


def _source_size() -> int:
    total = 0
    db = storage_config.annotations_db_path()
    for path in (db, Path(str(db) + "-wal")):
        total += storage_config.directory_size(path)
    total += storage_config.directory_size(storage_config.camera_params_dir())
    total += storage_config.directory_size(app_settings.settings_path())
    return total


def _clean_stale_partials(parent: Path) -> None:
    now = time.time()
    for child in parent.glob("*" + PARTIAL_SUFFIX):
        try:
            if now - child.stat().st_mtime > STALE_PARTIAL_SECONDS:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue


def _unique_name(parent: Path, base: str) -> str:
    name = base
    index = 2
    while (parent / name).exists() or (parent / (name + PARTIAL_SUFFIX)).exists():
        name = f"{base}-{index}"
        index += 1
    return name


def copy_database(src: Path, dst: Path) -> None:
    """Copie cohérente d'une base SQLite, même ouverte ailleurs, WAL compris."""
    source = sqlite3.connect(str(src), timeout=30)
    try:
        target = sqlite3.connect(str(dst))
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def _count(conn: sqlite3.Connection, table: str) -> int:
    try:
        row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0


def _count_registry_fish(conn: sqlite3.Connection) -> int:
    """Poissons du registre : les lignes que montre la page Mesure.

    Même requête que `fish_annotate.count_observations` : les observations
    rattachées à un média du projet du registre. Les pistes (`tracks`) n'en
    sont pas : un poisson mesuré à la main n'en a aucune, d'où le « 0
    poisson » vu en recette.
    """
    try:
        row = conn.execute(
            "SELECT COUNT(a.id) FROM spatial_annotations a "
            "JOIN media_assets m ON a.media_id = m.id "
            "JOIN projects p ON m.project_id = p.id "
            "WHERE p.name = ?",
            (REGISTRY_PROJECT,),
        ).fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0


def describe_database(db: Path) -> Dict[str, Any]:
    """Comptes et vidéos référencées, lus dans une copie de base."""
    conn = sqlite3.connect(str(db))
    try:
        counts = {
            "sessions": _count(conn, "sessions"),
            "prises": _count(conn, "session_media_pairs"),
            "poissons": _count_registry_fish(conn),
            "pistes": _count(conn, "tracks"),
            "observations": _count(conn, "spatial_annotations"),
        }
        try:
            rows = conn.execute(
                "SELECT rel_path, sha256 FROM media_assets "
                "WHERE media_type = 'video' ORDER BY rel_path"
            ).fetchall()
        except sqlite3.Error:
            rows = []
    finally:
        conn.close()
    videos = [{"chemin": str(path), "sha256": sha or None} for path, sha in rows]
    return {"compte": counts, "videos": videos}


def _write_manifest(folder: Path, data: Dict[str, Any]) -> None:
    (folder / MANIFEST_NAME).write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def create_backup(
    kind: str = TYPE_MANUAL,
    *,
    destination: Optional[Path] = None,
    now: Optional[datetime] = None,
    skip_if_unchanged_sha: Optional[str] = None,
    rotate: bool = True,
) -> Optional[Dict[str, Any]]:
    """Écrit une sauvegarde complète et renvoie son manifeste (avec `chemin`).

    `destination` : dossier parent (disque externe) ; par défaut
    `<racine>/sauvegardes`. La rotation ne s'applique qu'au dossier par défaut.

    `skip_if_unchanged_sha` : si la base copiée a cette empreinte, rien n'est
    gardé et la fonction renvoie `None` (sauvegarde automatique d'une base
    inchangée).
    """
    if kind not in TYPES:
        raise ValueError(f"Type de sauvegarde inconnu : {kind}")
    db = storage_config.annotations_db_path()
    if not db.is_file():
        raise BackupError(f"Aucune base à sauvegarder : {db} n'existe pas encore.")
    parent = Path(destination) if destination is not None else backups_dir()
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError(f"Dossier de sauvegarde impossible à créer : {parent} ({exc})") from exc
    _clean_stale_partials(parent)

    needed = int(_source_size() * (1 + SPACE_MARGIN))
    free = free_space(parent)
    if free is not None and free < needed:
        raise NotEnoughSpace(needed, free, parent)

    when = (now or datetime.now()).replace(microsecond=0)
    name = _unique_name(parent, f"{when:%Y-%m-%d_%H%M%S}_{kind}")
    final = parent / name
    partial = parent / (name + PARTIAL_SUFFIX)
    partial.mkdir()
    try:
        db_copy = partial / storage_config.DB_FILE_NAME
        copy_database(db, db_copy)
        db_sha = _sha256(db_copy)
        if skip_if_unchanged_sha and db_sha == skip_if_unchanged_sha:
            shutil.rmtree(partial, ignore_errors=True)
            return None
        cam = storage_config.camera_params_dir()
        if cam.is_dir():
            shutil.copytree(cam, partial / storage_config.CAMERA_PARAMS_SUBDIR)
        settings = app_settings.settings_path()
        if settings.is_file():
            shutil.copy2(settings, partial / SETTINGS_NAME)
        config = storage_config.config_path()
        if config.is_file():
            shutil.copy2(config, partial / STORAGE_COPY_NAME)

        manifest: Dict[str, Any] = {
            "format": MANIFEST_FORMAT,
            "type": kind,
            "date": when.isoformat(timespec="seconds"),
            "version_application": application_version(),
            "version_schema": schema_fingerprint(),
            "racine_donnees": str(storage_config.data_root()),
            "base": {
                "fichier": storage_config.DB_FILE_NAME,
                "origine": str(db),
                "taille": db_copy.stat().st_size,
                "sha256": db_sha,
            },
            "contenu": {
                "camera_parameters": cam.is_dir(),
                "app_settings": settings.is_file(),
                "storage": config.is_file(),
            },
        }
        manifest.update(describe_database(db_copy))
        # La taille compte le manifeste lui-même à quelques octets près.
        manifest["taille"] = storage_config.directory_size(partial)
        _write_manifest(partial, manifest)
        # Sous Windows, l'antivirus ou l'indexation ouvrent souvent les fichiers
        # tout juste écrits : le renommage du dossier est alors refusé quelques
        # instants (WinError 5). On patiente au lieu de perdre la sauvegarde.
        _rename_retrying(partial, final, wait=5.0)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise

    storage_config.record_backup(final, when.isoformat(timespec="seconds"))
    journal(f"Sauvegarde {kind} : {final}")
    if rotate and destination is None:
        rotate_backups(parent)
    manifest["chemin"] = str(final)
    manifest["nom"] = final.name
    return manifest


def backup_to(folder: Path) -> Dict[str, Any]:
    """Sauvegarde manuelle vers un dossier choisi (disque externe), même structure."""
    result = create_backup(TYPE_MANUAL, destination=Path(folder))
    return result or {}


# ── Lister, faire tourner ─────────────────────────────────────────────────


def read_manifest(folder: Path) -> Optional[Dict[str, Any]]:
    path = Path(folder) / MANIFEST_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("type") not in TYPES:
        return None
    data["chemin"] = str(Path(folder))
    data["nom"] = Path(folder).name
    return data


def list_backups(folder: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Sauvegardes complètes du dossier, la plus récente d'abord."""
    parent = Path(folder) if folder is not None else backups_dir()
    if not parent.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    for child in parent.iterdir():
        if not child.is_dir() or child.name.endswith(PARTIAL_SUFFIX):
            continue
        data = read_manifest(child)
        if data is not None:
            out.append(data)
    out.sort(key=lambda d: (str(d.get("date") or ""), d["nom"]), reverse=True)
    return out


def rotate_backups(folder: Optional[Path] = None, protect: Iterable[Path] = ()) -> List[str]:
    """Efface les plus anciennes au-delà du quota de leur type.

    Jamais effacées : les manuelles ; la sauvegarde dont la restauration est
    programmée ; la source d'une restauration en cours ou interrompue (journal
    d'échange), que la demande soit encore là ou non ; et `protect`.
    """
    kept = [Path(p) for p in protect]
    try:
        pending = pending_restore()
    except Exception:  # noqa: BLE001 - configuration illisible
        pending = None
    if pending:
        kept.append(Path(pending))
    journal_data = _read_swap_journal()
    if journal_data and journal_data.get("source"):
        kept.append(Path(journal_data["source"]))
    if _restoring_from is not None:
        kept.append(_restoring_from)
    removed: List[str] = []
    entries = list_backups(folder)
    for kind, keep in KEEP_BY_TYPE.items():
        same = [e for e in entries if e.get("type") == kind]
        for entry in same[keep:]:
            path = Path(entry["chemin"])
            if any(_same_path(path, other) for other in kept):
                continue
            shutil.rmtree(path, ignore_errors=True)
            removed.append(str(path))
    if removed:
        journal(f"Rotation : {len(removed)} sauvegarde(s) effacée(s)")
    return removed


def _same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return str(a) == str(b)


# ── Sauvegarde automatique à la fermeture ─────────────────────────────────


def auto_backup_enabled() -> bool:
    return bool(app_settings.get_setting(SETTING_AUTO_ON_CLOSE, True))


def set_auto_backup_enabled(enabled: bool) -> None:
    app_settings.save_settings({SETTING_AUTO_ON_CLOSE: bool(enabled)})


def auto_backup(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Sauvegarde automatique : une par jour au plus, si la base a changé."""
    if not auto_backup_enabled():
        return {"done": False, "reason": "désactivée"}
    if not storage_config.annotations_db_path().is_file():
        return {"done": False, "reason": "aucune base"}
    when = now or datetime.now()
    entries = list_backups()
    today = when.date().isoformat()
    if any(
        e.get("type") == TYPE_AUTO and str(e.get("date", "")).startswith(today)
        for e in entries
    ):
        return {"done": False, "reason": "déjà faite aujourd'hui"}
    last_sha = None
    if entries:
        last_sha = (entries[0].get("base") or {}).get("sha256")
    manifest = create_backup(TYPE_AUTO, now=when, skip_if_unchanged_sha=last_sha)
    if manifest is None:
        return {"done": False, "reason": "base inchangée"}
    return {"done": True, "reason": "", "manifest": manifest}


def backup_on_close() -> Dict[str, Any]:
    """Appelée à la fermeture : ne lève jamais, consigne toute erreur.

    Un échec est noté dans storage.json pour être dit au démarrage suivant :
    la fenêtre est déjà fermée, personne ne le verrait sinon.
    """
    try:
        return auto_backup()
    except Exception as exc:  # noqa: BLE001 - la fermeture passe avant tout
        log.exception("Sauvegarde automatique à la fermeture")
        journal(f"[!] Sauvegarde automatique impossible : {exc}")
        note_close_backup_failure(str(exc))
        return {"done": False, "reason": str(exc)}


def note_close_backup_failure(reason: str, when: Optional[datetime] = None) -> None:
    """Retient qu'une sauvegarde de fermeture n'a pas pu finir. Ne lève jamais."""
    stamp = (when or datetime.now()).replace(microsecond=0).isoformat(timespec="seconds")
    try:
        storage_config.save_config({
            storage_config.KEY_CLOSE_BACKUP_FAILURE: {"date": stamp, "raison": str(reason)},
        })
    except Exception:  # noqa: BLE001
        log.exception("Échec de sauvegarde de fermeture non noté")


def _report_close_backup_failure() -> None:
    """Au démarrage : dit l'échec de la dernière sauvegarde de fermeture."""
    try:
        note = storage_config.load_config().get(storage_config.KEY_CLOSE_BACKUP_FAILURE)
    except Exception:  # noqa: BLE001
        return
    if not note:
        return
    try:
        storage_config.save_config({storage_config.KEY_CLOSE_BACKUP_FAILURE: None})
    except Exception:  # noqa: BLE001
        pass
    if not isinstance(note, dict):
        note = {"date": "", "raison": str(note)}
    stamp = str(note.get("date") or "")
    # Le fil de fermeture a pu finir malgré l'attente dépassée : une
    # automatique datée d'après la note dit que tout va bien.
    if stamp and any(
        e.get("type") == TYPE_AUTO and str(e.get("date", "")) >= stamp
        for e in list_backups()
    ):
        return
    when = _fmt_date(stamp) if stamp else "la dernière fermeture"
    reason = str(note.get("raison") or "").strip()
    _startup_messages.append({
        "ok": False,
        "level": "error",
        "message": (
            f"La sauvegarde de fermeture du {when} n'a pas pu finir"
            + (f" ({reason})" if reason else "")
            + ". Faites « Sauvegarder maintenant » dans Paramètres."
        ),
    })


# ── Restaurer ─────────────────────────────────────────────────────────────


class RestoreIncomplete(BackupError):
    """Échec pendant l'échange, et l'état d'avant n'a pas pu être remis."""


def pending_restore() -> Optional[str]:
    value = storage_config.load_config().get(storage_config.KEY_PENDING_RESTORE)
    return str(value) if value else None


def _check_backup(folder: Path) -> Dict[str, Any]:
    manifest = read_manifest(folder)
    if manifest is None:
        raise BackupError(f"Sauvegarde introuvable ou incomplète : {folder}")
    db = Path(folder) / storage_config.DB_FILE_NAME
    if not db.is_file():
        raise BackupError(f"La sauvegarde ne contient pas de base : {folder}")
    return manifest


def schedule_restore(folder: Path) -> Dict[str, Any]:
    """Programme la restauration au prochain démarrage ; renvoie le manifeste."""
    manifest = _check_backup(Path(folder))
    storage_config.save_config({storage_config.KEY_PENDING_RESTORE: str(Path(folder))})
    journal(f"Restauration programmée : {folder}")
    return manifest


def cancel_restore() -> None:
    storage_config.save_config({storage_config.KEY_PENDING_RESTORE: None})


def _integrity_ok(db: Path) -> bool:
    try:
        conn = sqlite3.connect(str(db))
        try:
            row = conn.execute("PRAGMA quick_check").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return bool(row) and str(row[0]).lower() == "ok"


def _rename_with_wait(src: Path, dst: Path, wait: float) -> None:
    """Renomme, en patientant si une ancienne instance tient encore le fichier.

    Étape de l'échange de restauration (les tests la coupent à cet endroit)."""
    _rename_retrying(src, dst, wait)


def _rename_retrying(src: Path, dst: Path, wait: float) -> None:
    """Renomme, en réessayant tant qu'un autre processus tient le fichier."""
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        try:
            os.rename(src, dst)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.2)


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        try:
            path.unlink()
        except OSError:
            pass


# ── Journal d'échange ─────────────────────────────────────────────────────
#
# Une étape = une cible (base, calibrations, réglages) :
#   cible      chemin remplacé
#   prepare    copie de la sauvegarde posée à côté (`.restauration`), ou None
#              quand la sauvegarde n'en a pas (la cible est alors écartée)
#   annexes    fichiers écartés avec la cible (`-wal`, `-shm` de la base)
#   existait   la cible existait avant l'échange
# L'ancienne version de chaque chemin est renommée `<chemin>.ancien`.
#
# Phases : « preparation » (copies en cours, rien n'est touché), « echange »
# (renommages), « nettoyage » (échange fini, effacement des `.ancien`).

PHASE_PREPARATION = "preparation"
PHASE_SWAP = "echange"
PHASE_CLEANUP = "nettoyage"
OLD_SUFFIX = ".ancien"
STAGED_SUFFIX = ".restauration"


def _swap_journal_path() -> Path:
    return storage_config.data_root() / SWAP_JOURNAL_NAME


def _read_swap_journal() -> Optional[Dict[str, Any]]:
    path = _swap_journal_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"illisible": True}
    return data if isinstance(data, dict) else {"illisible": True}


def _write_swap_journal(data: Dict[str, Any]) -> None:
    """Écriture sûre : fichier temporaire, vidage disque, puis remplacement."""
    path = _swap_journal_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, indent=2, ensure_ascii=False))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _clear_swap_journal() -> None:
    for path in (_swap_journal_path(), _swap_journal_path().with_name(SWAP_JOURNAL_NAME + ".tmp")):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _old(path: Path) -> Path:
    return path.with_name(path.name + OLD_SUFFIX)


def _step_paths(step: Dict[str, Any]) -> tuple:
    target = Path(step["cible"])
    prepared = Path(step["prepare"]) if step.get("prepare") else None
    extras = [Path(p) for p in step.get("annexes") or []]
    return target, prepared, extras


def _do_swap(steps: List[Dict[str, Any]], wait: float) -> None:
    """Pose chaque version préparée ; reprenable après une coupure.

    Chaque geste vérifie l'état du disque avant d'agir : relancé sur un
    échange à moitié fait, il termine ce qui manque sans rien défaire.
    """
    for step in steps:
        target, prepared, extras = _step_paths(step)
        placed = prepared is not None and not prepared.exists() and target.exists()
        if not placed:
            for path in [target, *extras]:
                if path.exists() and not _old(path).exists():
                    _rename_with_wait(path, _old(path), wait)
                elif path.exists():
                    raise BackupError(f"État inattendu : {path} et {_old(path)} existent tous deux.")
            if prepared is not None:
                _rename_with_wait(prepared, target, wait)
        else:
            for path in extras:
                if path.exists() and not _old(path).exists():
                    _rename_with_wait(path, _old(path), wait)


def _can_finish(steps: List[Dict[str, Any]]) -> bool:
    for step in steps:
        target, prepared, _extras = _step_paths(step)
        if prepared is None:
            continue
        if not prepared.exists() and not target.exists():
            return False
    return True


def _undo_swap(steps: List[Dict[str, Any]]) -> List[str]:
    """Remet l'état d'avant, à partir de ce qui est sur le disque.

    Renvoie la liste des chemins qui n'ont pas pu être remis (vide = réussi).
    Utilise `os.rename` directement : on défait, on n'attend personne.
    """
    failures: List[str] = []
    for step in reversed(steps):
        target, prepared, extras = _step_paths(step)
        try:
            restored_copy_in_place = (
                prepared is not None and not prepared.exists() and target.exists()
                and (_old(target).exists() or not step.get("existait"))
            )
            if restored_copy_in_place:
                _remove(target)
            if _old(target).exists() and not target.exists():
                os.rename(_old(target), target)
            for path in extras:
                if _old(path).exists() and not path.exists():
                    os.rename(_old(path), path)
        except OSError as exc:
            log.exception("Remise en place impossible : %s", target)
            failures.append(f"{target} ({exc})")
            continue
        if step.get("existait") and not target.exists():
            failures.append(str(target))
    return failures


def _remove_leftovers(steps: List[Dict[str, Any]], *, olds: bool, staged: bool) -> None:
    for step in steps:
        target, prepared, extras = _step_paths(step)
        if olds:
            for path in [target, *extras]:
                _remove(_old(path))
        if staged and prepared is not None:
            _remove(prepared)


def restore(folder: Path, *, wait: float = LOCK_WAIT_SECONDS) -> Dict[str, Any]:
    """Restaure une sauvegarde : copie de l'état actuel d'abord, puis échange.

    À n'appeler qu'avec la base fermée (au démarrage). Lève `BackupError` si
    rien n'a été changé, `RestoreIncomplete` si l'échange a échoué ET que
    l'état d'avant n'a pas pu être remis entièrement.

    La source n'est jamais effacée par la rotation : la copie « avant
    restauration » est écrite sans rotation, et la rotation n'a lieu
    qu'après une restauration réussie, en protégeant la source.
    """
    global _restoring_from
    source = Path(folder)
    manifest = _check_backup(source)
    src_db = source / storage_config.DB_FILE_NAME
    if not _integrity_ok(src_db):
        raise BackupError(f"La base de cette sauvegarde est abîmée : {src_db}")

    _restoring_from = source
    try:
        db = storage_config.annotations_db_path()
        before = None
        if db.is_file():
            before = create_backup(TYPE_RESTORE, rotate=False)

        cam = storage_config.camera_params_dir()
        settings = app_settings.settings_path()
        steps: List[Dict[str, Any]] = [{
            "cible": str(db),
            "prepare": str(db.with_name(db.name + STAGED_SUFFIX)),
            "annexes": [str(db) + "-wal", str(db) + "-shm"],
            "existait": db.exists(),
        }]
        src_cam = source / storage_config.CAMERA_PARAMS_SUBDIR
        steps.append({
            "cible": str(cam),
            # Sauvegarde sans calibration : l'état restauré n'en a pas non
            # plus (l'actuel reste dans « avant restauration »).
            "prepare": str(cam.with_name(cam.name + STAGED_SUFFIX)) if src_cam.is_dir() else None,
            "annexes": [],
            "existait": cam.exists(),
        })
        src_settings = source / SETTINGS_NAME
        if src_settings.is_file():
            steps.append({
                "cible": str(settings),
                "prepare": str(settings.with_name(settings.name + STAGED_SUFFIX)),
                "annexes": [],
                "existait": settings.exists(),
            })
        record = {
            "source": str(source),
            "date": datetime.now().replace(microsecond=0).isoformat(timespec="seconds"),
            "avant_restauration": (before or {}).get("chemin"),
            "phase": PHASE_PREPARATION,
            "etapes": steps,
        }
        _write_swap_journal(record)

        # Préparation : copies posées à côté des cibles, rien n'est touché.
        try:
            # Des `.ancien` sans journal sont des restes orphelins : une
            # restauration interrompue garde toujours son journal tant
            # qu'elle n'est pas réparée.
            _remove_leftovers(steps, olds=True, staged=True)
            db.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_db, steps[0]["prepare"])
            if steps[1]["prepare"]:
                shutil.copytree(src_cam, steps[1]["prepare"])
            if len(steps) > 2:
                settings.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_settings, steps[2]["prepare"])
        except BaseException:
            _remove_leftovers(steps, olds=False, staged=True)
            _clear_swap_journal()
            raise

        record["phase"] = PHASE_SWAP
        _write_swap_journal(record)
        try:
            _do_swap(steps, wait)
        except BaseException as exc:
            failures = _undo_swap(steps)
            if failures:
                # Le journal reste : le prochain démarrage réessaiera.
                raise RestoreIncomplete(
                    "l'échange a échoué (" + str(exc) + ") et l'état d'avant n'a pas "
                    "pu être remis entièrement : " + ", ".join(failures)
                ) from exc
            _remove_leftovers(steps, olds=False, staged=True)
            _clear_swap_journal()
            raise

        record["phase"] = PHASE_CLEANUP
        _write_swap_journal(record)
        _remove_leftovers(steps, olds=True, staged=True)
        _clear_swap_journal()
        journal(f"Restauration appliquée : {source}")
        rotate_backups(protect=[source])
        return {"manifest": manifest, "before": before}
    finally:
        _restoring_from = None


def recover_interrupted_restore(*, wait: float = LOCK_WAIT_SECONDS) -> Optional[Dict[str, Any]]:
    """Au démarrage, avant tout : termine ou défait une restauration coupée.

    Ne lève jamais. Si rien ne peut être réparé, le message est marqué
    `bloquant` : ouvrir la base créerait une base vide par-dessus.
    """
    data = _read_swap_journal()
    if data is None:
        return None
    if data.get("illisible") or not isinstance(data.get("etapes"), list):
        result = {
            "ok": False,
            "level": "error",
            "blocking": True,
            "message": (
                "Une restauration a été interrompue et son journal est illisible "
                f"({_swap_journal_path()}). Rien n'a été modifié automatiquement : "
                "vérifiez le dossier de données avant de continuer."
            ),
        }
        _startup_messages.append(result)
        return result
    steps = data["etapes"]
    phase = data.get("phase")
    source = data.get("source") or ""
    try:
        if phase == PHASE_PREPARATION:
            _remove_leftovers(steps, olds=False, staged=True)
            outcome = "intact"
        elif phase == PHASE_CLEANUP:
            outcome = "finished"
        elif _can_finish(steps):
            try:
                _do_swap(steps, wait)
                outcome = "finished"
            except Exception:  # noqa: BLE001 - on défait plutôt
                log.exception("Reprise de l'échange")
                failures = _undo_swap(steps)
                if failures:
                    raise RestoreIncomplete(", ".join(failures))
                outcome = "undone"
        else:
            failures = _undo_swap(steps)
            if failures:
                raise RestoreIncomplete(", ".join(failures))
            outcome = "undone"
        if outcome == "finished":
            _remove_leftovers(steps, olds=True, staged=True)
        else:
            _remove_leftovers(steps, olds=False, staged=True)
        _clear_swap_journal()
    except Exception as exc:  # noqa: BLE001 - le message dit ce qui reste à faire
        log.exception("Restauration interrompue")
        journal(f"[!] Restauration interrompue non réparée : {exc}")
        result = {
            "ok": False,
            "level": "error",
            "blocking": True,
            "message": (
                "Une restauration a été interrompue et n'a pas pu être réparée : "
                f"{exc}. Les fichiers « .ancien » et « .restauration » sont restés "
                f"dans {storage_config.data_root()}. Rien n'a été effacé."
            ),
        }
        _startup_messages.append(result)
        return result

    manifest = read_manifest(Path(source)) if source else None
    when = _fmt_date((manifest or {}).get("date", "")) if manifest else Path(source).name
    if outcome == "finished":
        journal(f"Restauration interrompue terminée : {source}")
        rotate_backups(protect=[Path(source)] if source else ())
        result = {
            "ok": True,
            "level": "success",
            "message": (
                f"La restauration de la sauvegarde du {when} avait été interrompue ; "
                "elle a été terminée. L'état d'avant est gardé dans la sauvegarde "
                "« avant restauration »."
            ),
        }
    elif outcome == "undone":
        journal(f"Restauration interrompue défaite : {source}")
        result = {
            "ok": False,
            "level": "error",
            "message": (
                f"La restauration de la sauvegarde du {when} avait été interrompue ; "
                "l'état d'avant a été remis en place. Relancez-la depuis Paramètres."
            ),
        }
    else:
        result = {
            "ok": False,
            "level": "error",
            "message": (
                f"La restauration de la sauvegarde du {when} avait été interrompue "
                "avant tout changement : vos données actuelles sont intactes. "
                "Relancez-la depuis Paramètres."
            ),
        }
    _startup_messages.append(result)
    return result


def _fmt_date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y à %H:%M")
    except (TypeError, ValueError):
        return str(iso or "")


def apply_pending_restore(*, wait: float = LOCK_WAIT_SECONDS) -> Optional[Dict[str, Any]]:
    """Au démarrage, avant toute ouverture de la base. Ne lève jamais."""
    try:
        folder = pending_restore()
    except Exception:  # noqa: BLE001 - configuration illisible : rien à faire
        return None
    if not folder:
        return None
    # La demande est retirée d'abord : une restauration qui échoue ne doit
    # pas se rejouer (et échouer) à chaque lancement. Une coupure pendant
    # l'échange est couverte par le journal d'échange, pas par la demande.
    try:
        cancel_restore()
    except OSError as exc:
        result = {
            "ok": False,
            "level": "error",
            "message": (
                "La restauration programmée n'a pas été faite : le réglage "
                f"ne peut pas être modifié ({exc}). Vos données actuelles "
                "n'ont pas été touchées."
            ),
        }
        _startup_messages.append(result)
        return result
    try:
        done = restore(Path(folder), wait=wait)
        when = _fmt_date(done["manifest"].get("date", ""))
        before = done.get("before")
        tail = (
            " L'état d'avant est gardé dans la sauvegarde « avant restauration »."
            if before else ""
        )
        result = {
            "ok": True,
            "level": "success",
            "message": f"Sauvegarde du {when} restaurée.{tail}",
        }
    except RestoreIncomplete as exc:
        log.exception("Restauration")
        journal(f"[!] Restauration incomplète : {exc}")
        result = {
            "ok": False,
            "level": "error",
            "blocking": True,
            "message": (
                f"La restauration a échoué : {exc}. Les fichiers « .ancien » sont "
                f"restés dans {storage_config.data_root()} ; une copie de l'état "
                "d'avant est dans la sauvegarde « avant restauration »."
            ),
        }
    except Exception as exc:  # noqa: BLE001 - le message dit ce qui s'est passé
        log.exception("Restauration")
        journal(f"[!] Restauration impossible : {exc}")
        result = {
            "ok": False,
            "level": "error",
            "message": (
                f"La restauration n'a pas pu se faire : {exc} "
                "Vos données actuelles n'ont pas été modifiées."
            ),
        }
    _startup_messages.append(result)
    return result


# ── Copie avant mise à jour ───────────────────────────────────────────────


def check_update(version: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Si la version a changé depuis le dernier lancement, copie la base
    avant que la nouvelle version ne la migre. Ne lève jamais.

    La nouvelle version n'est retenue qu'une fois la copie faite : un échec
    (place insuffisante…) laisse l'ancienne, et la copie est retentée au
    lancement suivant. Sans base :
    - racine choisie mais introuvable (disque externe débranché) : rien n'est
      retenu ni créé, et le message le dit (`blocking`) ;
    - racine présente mais sans base (premier lancement) : la base que cette
      version va créer n'a rien à protéger, la version est retenue.
    """
    try:
        current = version or current_version()
        last = storage_config.load_config().get(storage_config.KEY_LAST_VERSION)
        if last == current:
            return None
        db = storage_config.annotations_db_path()
        if not db.is_file():
            root = storage_config.configured_data_root()
            if root is not None and not root.is_dir():
                result = {
                    "ok": False,
                    "level": "error",
                    "blocking": True,
                    "message": (
                        f"Le dossier de données est introuvable : {root}. Rebranchez "
                        "le disque qui le contient, ou choisissez un autre dossier "
                        "dans Paramètres. Aucune base n'a été créée."
                    ),
                }
                _startup_messages.append(result)
                return result
            storage_config.save_config({storage_config.KEY_LAST_VERSION: current})
            return None
        try:
            manifest = create_backup(TYPE_UPDATE)
        except Exception as exc:  # noqa: BLE001
            log.exception("Copie avant mise à jour")
            journal(f"[!] Copie avant mise à jour impossible : {exc}")
            result = {
                "ok": False,
                "level": "error",
                "message": (
                    "La copie de la base avant mise à jour n'a pas pu se faire : "
                    f"{exc} AquaMeasure la retentera au prochain lancement ; "
                    "faites une sauvegarde dès que possible."
                ),
            }
            _startup_messages.append(result)
            return result
        storage_config.save_config({storage_config.KEY_LAST_VERSION: current})
        return {"ok": True, "level": "info", "manifest": manifest, "message": ""}
    except Exception as exc:  # noqa: BLE001 - le démarrage passe avant tout
        log.exception("Vérification de version")
        journal(f"[!] Vérification de version : {exc}")
        return None


def prepare_startup() -> List[Dict[str, Any]]:
    """Avant toute ouverture de la base, dans cet ordre :

    1. restauration interrompue (journal d'échange) : terminée ou défaite ;
    2. restauration programmée ;
    3. copie avant mise à jour ;
    4. échec de la dernière sauvegarde de fermeture.

    Si un message est `blocking`, la base ne doit pas être ouverte
    (`blocking_message()`) : elle serait recréée vide.
    """
    recovered = recover_interrupted_restore()
    if not (recovered and recovered.get("blocking")):
        apply_pending_restore()
    if not blocking_message():
        check_update()
    _report_close_backup_failure()
    return startup_messages()


def blocking_message() -> str:
    """Message qui interdit d'ouvrir la base, ou chaîne vide."""
    for message in _startup_messages:
        if message.get("blocking"):
            return str(message.get("message") or "")
    return ""


def startup_messages() -> List[Dict[str, Any]]:
    return [dict(m) for m in _startup_messages]


def clear_startup_messages() -> None:
    _startup_messages.clear()


# Noms français demandés par le cadrage.
sauvegarder = create_backup
sauvegarder_vers = backup_to
lister = list_backups
programmer_restauration = schedule_restore
annuler_restauration = cancel_restore
