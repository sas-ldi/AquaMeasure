"""L'établi : `camera_parameters/` porte toujours les fichiers du contexte actif.

Voir `design/retours-terrain-2026-10/decisions.md`, D2. Tout le code de
synchro, de calibration et de mesure lit et écrit `camera_parameters/` (plus de
80 appels). Plutôt que de les réécrire, ce dossier devient **l'établi** et
chaque contexte a son dossier de rangement :

- `camera_parameters/sessions/<session_id>/calibration/` : vidéos de la mire,
  synchro, fenêtre In/Out et fichiers de calibration de la session ;
- `camera_parameters/sessions/<session_id>/prise-<pair_id>/` : vidéos, synchro
  et fenêtre d'une prise (`pair_id` = id de la ligne `session_media_pairs`).

Changer de contexte = ranger l'établi dans le dossier du contexte sortant,
vider l'établi, y recopier le contexte entrant (sa synchro + la calibration de
sa session), puis écrire `camera_parameters/active_context.json`. Si
l'application s'arrête en route, ce fichier dit à qui appartient l'établi.

Ce module ne dépend pas de Qt : il ne manipule que des fichiers. Les
contrôleurs (voir `session_controller.py`) décident quand basculer et
demandent ensuite aux écrans de relire.

Règles de prudence :

- seuls les fichiers listés ci-dessous sont touchés sur l'établi ; réglages,
  journaux, `active_session.json`, `profiles/` et `sessions/` ne bougent pas ;
- un dossier de rangement est réécrit d'un bloc (copie dans un dossier
  temporaire, puis renommage) ;
- une calibration incomplète sur l'établi n'écrase jamais la calibration
  complète déjà rangée pour la session ;
- un établi sans propriétaire (version précédente, sans `active_context.json`)
  est sauvegardé dans `sessions/_etabli-avant-sessions-<date>/` avant d'être
  vidé : rien n'est perdu ;
- une calibration remplacée n'est jamais perdue : avant d'écrire une nouvelle
  calibration dans `sessions/<id>/calibration/`, l'ancienne est archivée sous
  son empreinte dans `sessions/<id>/calibrations/<sha12>/` (jamais supprimé).
  Une prise mesurée garde la calibration de ses mesures : `load()` pose sur
  l'établi l'archive de son empreinte quand elle diffère de la courante ;
- un établi dont `videos.txt` ne décrit pas le contexte qu'on range n'est pas
  rangé (`switch(verify=...)`) : il est sauvegardé à part ;
- une bascule ne recopie que ce qui a changé (`_same_file`) et peut tourner
  hors du fil de l'interface : pendant ce temps l'établi est « en transit »
  (`in_transit()`), et rien d'autre ne doit y écrire.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

from src.util import paths

CONTEXT_FILE = "active_context.json"
SESSIONS_DIRNAME = "sessions"
CALIBRATION_DIRNAME = "calibration"
# Calibrations remplacées d'une session, une par empreinte (jamais effacées).
CALIBRATION_ARCHIVE_DIRNAME = "calibrations"
ARCHIVE_SHA_LENGTH = 12
TAKE_DIR_PREFIX = "prise-"
REMEMBERED_CONTEXT_FILE = "dernier_contexte.json"
LAST_CALIBRATION_FILE = "derniere_calibration.json"
# Prises mises dans une nouvelle session : la trace, dans chacune des deux.
TAKE_MOVES_FILE = "prises_deplacees.json"
LEGACY_BACKUP_PREFIX = "_etabli-avant-sessions-"
# Établi qui ne décrivait pas le contexte à ranger (voir `switch`).
MISMATCH_BACKUP_PREFIX = "_etabli-non-range-"
# Synchro d'une prise déduite de la précédente, pas encore vérifiée : posé
# dans le dossier de la prise (hors établi), retiré à la validation.
DERIVED_SYNC_FILE = "synchro_deduite.json"

KIND_CALIBRATION = "calibration"
KIND_TAKE = "prise"
KINDS = (KIND_CALIBRATION, KIND_TAKE)

# D17 : plusieurs calibrations par session (autres réglages des caméras). La 1
# est celle de la session, dans `calibration/` ; la n (n ≥ 2) dans
# `calibration-<n>/`, avec sa mire, sa synchro et ses fichiers. Toute
# calibration calculée est aussi archivée sous son empreinte
# (`calibrations/<sha12>/`) : Mesure, l'export et le bilan la retrouvent ainsi.
DEFAULT_CALIBRATION = 1
CALIBRATION_SLOT_PREFIX = "calibration-"

# État écrit dans active_context.json pendant une bascule : au redémarrage,
# un état autre que « ready » veut dire « recharger le contexte cible ».
STATE_READY = "ready"
STATE_SWITCHING = "switching"
STATE_PENDING = "pending"

# Fichiers propres à un contexte (mire ou prise) : vidéos, synchro, fenêtre.
SYNC_FILES: tuple[str, ...] = (
    "videos.txt",
    "sync_frames.npy",
    "trim_frames.npy",
    "flash_roi.npy",
    "sync_curves.png",
)

# Fichiers de calibration d'une session. Les six obligatoires viennent de
# paths.CALIB_REQUIRED_FILES ; les autres sont écrits par le moteur ou par
# l'import d'archive (manifest.json).
CALIB_OPTIONAL_FILES: tuple[str, ...] = (
    "F.npy",
    "stereo_rmse.npy",
    "left_rmse.npy",
    "right_rmse.npy",
    "charuco_config.npy",
    "calib_meta.json",
    "manifest.json",
)
CALIB_FILES: tuple[str, ...] = tuple(paths.CALIB_REQUIRED_FILES) + CALIB_OPTIONAL_FILES
CALIB_DIRS: tuple[str, ...] = ("verify",)
CALIB_SET: tuple[str, ...] = CALIB_FILES + CALIB_DIRS

WORKBENCH_SET: tuple[str, ...] = SYNC_FILES + CALIB_SET


# ── Établi en transit ───────────────────────────────────────────────────

# Vrai pendant qu'une bascule copie l'établi hors du fil de l'interface
# (`SessionController._run_switch`). Tout ce qui écrit l'établi (fenêtre
# In/Out, synchro, cadres du flash, calibration) le consulte d'abord : écrit
# pendant la copie, le fichier tombait dans la mauvaise prise ou se perdait
# (revue du 28/10/2026).
_transit = threading.Event()
# Ce que répond un geste refusé pendant ce temps.
BUSY_SWITCH_TEXT = "Ouverture de la prise en cours : patientez un instant"


def set_transit(moving: bool) -> None:
    if moving:
        _transit.set()
    else:
        _transit.clear()


def in_transit() -> bool:
    return _transit.is_set()


# ── Contexte ────────────────────────────────────────────────────────────


def calibration_number(value: Any = None) -> int:
    """Numéro d'une calibration de session (D17) : 1 par défaut.

    `value` : un nombre, un texte (« 2 », pastille de la barre), ou un
    contexte (sa clé « number »). Tout ce qui n'est pas un entier ≥ 1 vaut 1.
    """
    if isinstance(value, dict):
        value = value.get("number")
    try:
        number = int(str(value).strip()) if value not in (None, "") else DEFAULT_CALIBRATION
    except ValueError:
        return DEFAULT_CALIBRATION
    return number if number >= DEFAULT_CALIBRATION else DEFAULT_CALIBRATION


def make_context(session_id: str, kind: str, pair_id: str = "", number: Any = None) -> dict:
    """Contexte d'établi. Une calibration est désignée par son numéro (D17) :
    `number`, ou `pair_id` quand il vient d'une pastille (« 2 ») ; la 1
    par défaut. Une prise, par son identifiant."""
    if kind not in KINDS:
        raise ValueError(f"Contexte inconnu : {kind}")
    out: dict = {
        "session_id": str(session_id or ""),
        "kind": kind,
        "pair_id": str(pair_id or "") if kind == KIND_TAKE else "",
    }
    if kind == KIND_CALIBRATION:
        out["number"] = calibration_number(number if number not in (None, "") else pair_id)
    return out


def same_context(a: Optional[dict], b: Optional[dict]) -> bool:
    if not a or not b:
        return False
    return (
        str(a.get("session_id", "")) == str(b.get("session_id", ""))
        and str(a.get("kind", "")) == str(b.get("kind", ""))
        and str(a.get("pair_id", "") or "") == str(b.get("pair_id", "") or "")
        and (a.get("kind") != KIND_CALIBRATION
             or calibration_number(a) == calibration_number(b))
    )


def _context_args(ctx: dict) -> tuple:
    """Arguments de `make_context` qui recréent `ctx` (prise ou calibration n)."""
    return (ctx["session_id"], ctx["kind"], ctx.get("pair_id", ""), ctx.get("number"))


# ── Chemins ─────────────────────────────────────────────────────────────


def workbench_dir() -> Path:
    return paths.camera_params_dir()


def sessions_root() -> Path:
    return workbench_dir() / SESSIONS_DIRNAME


def session_dir(session_id: str) -> Path:
    return sessions_root() / str(session_id)


def calibration_dir(session_id: str, number: Any = DEFAULT_CALIBRATION) -> Path:
    """Rangement de la calibration `number` de la session (1 : `calibration/`)."""
    n = calibration_number(number)
    if n == DEFAULT_CALIBRATION:
        return session_dir(session_id) / CALIBRATION_DIRNAME
    return session_dir(session_id) / f"{CALIBRATION_SLOT_PREFIX}{n}"


def slot_calibration_dirs(session_id: str) -> list[Path]:
    """Rangements des calibrations 2, 3... de la session (dans l'ordre)."""
    base = session_dir(session_id)
    if not base.is_dir():
        return []
    found = []
    for item in base.iterdir():
        suffix = item.name[len(CALIBRATION_SLOT_PREFIX):]
        if item.is_dir() and item.name.startswith(CALIBRATION_SLOT_PREFIX) and suffix.isdigit():
            found.append((int(suffix), item))
    return [item for _n, item in sorted(found)]


def take_dir(session_id: str, pair_id: str) -> Path:
    return session_dir(session_id) / f"{TAKE_DIR_PREFIX}{pair_id}"


def calibration_archive_root(session_id: str) -> Path:
    return session_dir(session_id) / CALIBRATION_ARCHIVE_DIRNAME


def calibration_archive_dir(session_id: str, sha256: str) -> Path:
    return calibration_archive_root(session_id) / str(sha256)[:ARCHIVE_SHA_LENGTH]


def is_legacy_backup_id(name: str) -> bool:
    return str(name or "").startswith(LEGACY_BACKUP_PREFIX)


def context_dir(ctx: dict) -> Path:
    if ctx.get("kind") == KIND_TAKE:
        return take_dir(ctx["session_id"], ctx["pair_id"])
    return calibration_dir(ctx["session_id"], calibration_number(ctx))


# ── active_context.json ─────────────────────────────────────────────────


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read_active() -> Optional[dict]:
    """Contexte propriétaire de l'établi, ou None (établi sans propriétaire)."""
    data = _read_json(workbench_dir() / CONTEXT_FILE)
    if not data or not data.get("session_id") or data.get("kind") not in KINDS:
        return None
    out = make_context(data["session_id"], data["kind"], data.get("pair_id", ""), data.get("number"))
    out["state"] = str(data.get("state") or STATE_READY)
    return out


def write_active(ctx: Optional[dict], state: str = STATE_READY) -> None:
    path = workbench_dir() / CONTEXT_FILE
    if ctx is None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return
    payload = make_context(*_context_args(ctx))
    payload["state"] = state
    payload["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _write_json_atomic(path, payload)


def remember_context(ctx: dict) -> None:
    """Dernier contexte ouvert de la session : on y revient en la rouvrant."""
    try:
        _write_json_atomic(
            session_dir(ctx["session_id"]) / REMEMBERED_CONTEXT_FILE,
            make_context(*_context_args(ctx)),
        )
    except OSError:
        pass


def record_take_move(from_id: str, from_name: str, to_id: str, to_name: str) -> None:
    """« Mettre dans une nouvelle session » : chaque session garde la trace
    de l'autre (septième juge à froid : repères après le déplacement).
    Sessions : vers où sont parties ses prises ; nouvelle : d'où elle vient."""
    try:
        path = session_dir(from_id) / TAKE_MOVES_FILE
        data = _read_json(path) or {}
        out = [dict(m) for m in data.get("out") or [] if isinstance(m, dict)]
        found = next((m for m in out if m.get("session_id") == to_id), None)
        if found is None:
            out.append({"session_id": to_id, "name": to_name, "count": 1})
        else:
            found["count"] = int(found.get("count") or 0) + 1
            found["name"] = to_name
        data["out"] = out
        _write_json_atomic(path, data)
        path = session_dir(to_id) / TAKE_MOVES_FILE
        data = _read_json(path) or {}
        data["in"] = {"session_id": from_id, "name": from_name}
        _write_json_atomic(path, data)
    except OSError:
        pass


def take_moves(session_id: str) -> dict:
    """{"out": [{"session_id", "name", "count"}], "in": {"session_id", "name"}}."""
    data = _read_json(session_dir(session_id) / TAKE_MOVES_FILE) or {}
    out = [m for m in data.get("out") or [] if isinstance(m, dict) and m.get("session_id")]
    came = data.get("in") if isinstance(data.get("in"), dict) and data["in"].get("session_id") else {}
    return {"out": out, "in": came}


def remember_calibration(session_id: str, number: Any) -> None:
    """Dernière calibration choisie ou calculée dans la session (lot G) :
    celle que prend une prise sans calibration."""
    try:
        _write_json_atomic(session_dir(session_id) / LAST_CALIBRATION_FILE,
                           {"number": calibration_number(number)})
    except OSError:
        pass


def last_calibration(session_id: str) -> int:
    """Numéro retenu par `remember_calibration`, 0 si rien n'est retenu."""
    data = _read_json(session_dir(session_id) / LAST_CALIBRATION_FILE) or {}
    try:
        return int(data.get("number") or 0)
    except (TypeError, ValueError):
        return 0


def remembered_context(session_id: str) -> Optional[dict]:
    data = _read_json(session_dir(session_id) / REMEMBERED_CONTEXT_FILE)
    if not data or data.get("kind") not in KINDS:
        return None
    return make_context(session_id, data["kind"], data.get("pair_id", ""), data.get("number"))


# ── Copies ──────────────────────────────────────────────────────────────


def _copy_entry(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)


# Ne recopier que ce qui a changé (18/12/2026) : la bascule recopiait à chaque
# fois ~300 fichiers (50 Mo, images de contrôle de la calibration comprises),
# 2 à 3 s sur la prise de 12 min. Deux fichiers sont « les mêmes » s'ils ont la
# même taille et, pour les petits (synchro, fenêtre, matrices), le même
# contenu ; pour les gros (images), la même date : `copy2` la reporte, et elle
# n'est posée qu'une fois le contenu écrit.
SAME_BY_CONTENT_MAX_BYTES = 64 * 1024
# Copie en cours d'un fichier de l'établi : écrite à côté, puis substituée.
PART_SUFFIX = ".part"


def _same_file(a: Path, b: Path) -> bool:
    try:
        sa, sb = os.stat(a), os.stat(b)
    except OSError:
        return False
    if not (stat.S_ISREG(sa.st_mode) and stat.S_ISREG(sb.st_mode)):
        return False
    if sa.st_size != sb.st_size:
        return False
    if sa.st_size <= SAME_BY_CONTENT_MAX_BYTES:
        try:
            return a.read_bytes() == b.read_bytes()
        except OSError:
            return False
    return sa.st_mtime_ns == sb.st_mtime_ns


def _same_entry(src: Path, dst: Path) -> bool:
    """`dst` est déjà la copie exacte de `src` (fichier ou dossier entier)."""
    if src.is_dir():
        if not dst.is_dir() or dst.is_symlink():
            return False
        try:
            names = sorted(item.name for item in os.scandir(src))
            if names != sorted(item.name for item in os.scandir(dst)):
                return False
        except OSError:
            return False
        return all(_same_entry(src / name, dst / name) for name in names)
    return _same_file(src, dst)


def _part_of(dst: Path) -> Path:
    return dst.with_name(f".{dst.name}{PART_SUFFIX}")


def _drop_part(dst: Path) -> None:
    """Retire le reste d'une copie coupée de `dst` (arrêt en pleine bascule)."""
    try:
        _part_of(dst).unlink(missing_ok=True)
    except OSError:
        pass


def _mirror_file(src: Path, dst: Path) -> bool:
    """Pose `src` en `dst` s'il diffère ; jamais de fichier écrit à moitié."""
    if dst.is_dir() and not dst.is_symlink():
        _rmtree(dst)
    elif _same_file(src, dst):
        _drop_part(dst)
        return False
    part = _part_of(dst)
    try:
        shutil.copy2(src, part)
        _retry(os.replace, str(part), str(dst))
    except BaseException:
        _drop_part(dst)
        raise
    return True


def _mirror_entry(src: Path, dst: Path) -> int:
    """Rend `dst` identique à `src` en ne recopiant que ce qui a changé.

    Renvoie le nombre de fichiers recopiés. Dans un dossier, ce qui n'est plus
    dans `src` est retiré (restes `.part` d'une copie coupée compris).
    """
    if not src.is_dir():
        return int(_mirror_file(src, dst))
    if dst.exists() and (not dst.is_dir() or dst.is_symlink()):
        _remove_entry(dst)
    dst.mkdir(parents=True, exist_ok=True)
    names = {item.name for item in os.scandir(src)}
    for item in list(os.scandir(dst)):
        if item.name not in names:
            _remove_entry(Path(item.path))
    return sum(_mirror_entry(src / name, dst / name) for name in sorted(names))


def _remove_entry(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _has_complete_calibration(directory: Path) -> bool:
    return directory.is_dir() and all(
        (directory / name).is_file() for name in paths.CALIB_REQUIRED_FILES
    )


# Renommages de la bascule (X3) : sous Windows, un fichier que l'on vient de
# copier peut rester tenu quelques millisecondes (antivirus, indexation) et le
# renommage échoue (« [WinError 5] Accès refusé »). Quelques essais espacés,
# toujours sur le fil qui bascule.
RENAME_ATTEMPTS = 8
RENAME_DELAY_S = 0.05
# Erreurs Windows passagères : accès refusé, fichier utilisé par un autre
# processus, verrou.
TRANSIENT_WINERRORS = frozenset({5, 32, 33})


def _transient(exc: OSError) -> bool:
    return isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in TRANSIENT_WINERRORS


def _retry(action, *args) -> None:
    """Fait `action(*args)` ; réessaie quelques fois sur une erreur d'accès passagère."""
    for attempt in range(RENAME_ATTEMPTS):
        try:
            action(*args)
            return
        except OSError as exc:
            if attempt == RENAME_ATTEMPTS - 1 or not _transient(exc):
                raise
            time.sleep(RENAME_DELAY_S * (attempt + 1))


def _rename(src: Path, dst: Path) -> None:
    _retry(os.rename, str(src), str(dst))


def _rmtree(path: Path) -> None:
    if path.exists():
        _retry(shutil.rmtree, str(path))


def _leftovers(dest: Path) -> tuple[Path, Path]:
    return dest.parent / f".{dest.name}.tmp", dest.parent / f".{dest.name}.old"


# Écrit dans `.<nom>.tmp` quand toute la copie est finie, juste avant le
# renommage : un `.tmp` sans lui a été coupé en pleine copie.
COMPLETE_MARKER = ".copie-complete"
# Un `.tmp` incomplet n'est ni remis en place ni effacé : il est gardé à part.
INCOMPLETE_SUFFIX = ".copie-interrompue"


def _aside_name(dest: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return dest.parent / f".{dest.name}{INCOMPLETE_SUFFIX}-{stamp}"


def recover_dir(dest: Path) -> str:
    """Remet `dest` en état après une bascule interrompue ("" = rien à faire).

    `.<nom>.old` est l'ancien contenu complet de `dest` (renommé juste avant la
    substitution) ; `.<nom>.tmp` le nouveau, peut-être incomplet. `dest`
    absent et `.old` présent : la substitution s'est arrêtée entre les deux
    renommages, l'ancien contenu revient (rien n'est perdu ; l'établi, lui,
    porte toujours le nouveau). `dest` absent et `.tmp` seul : il n'est repris
    que s'il porte la marque de fin de copie (`COMPLETE_MARKER`) ; coupé en
    pleine copie, il est gardé à part (`INCOMPLETE_SUFFIX`), jamais remis en
    place ni effacé, et « incomplete » est rendu. `dest` présent : les restes
    sont effacés.
    """
    tmp, old = _leftovers(dest)
    if not dest.exists():
        if old.is_dir():
            _rename(old, dest)
            if tmp.exists():
                _rmtree(tmp)
            return "old"
        if tmp.is_dir():
            marker = tmp / COMPLETE_MARKER
            if not marker.is_file():
                _rename(tmp, _aside_name(dest))
                return "incomplete"
            _rename(tmp, dest)
            (dest / COMPLETE_MARKER).unlink(missing_ok=True)
            return "tmp"
        return ""
    done = ""
    for leftover in (tmp, old):
        if leftover.exists():
            _rmtree(leftover)
            done = "cleaned"
    return done


def recover_orphans(root: Optional[Path] = None) -> list[str]:
    """Au démarrage : dossiers de contexte restés en `.old` / `.tmp` (X3).

    Parcourt `camera_parameters/sessions/` : les sessions, leur calibration
    et leurs prises, et les archives de calibration. Rend la liste des
    dossiers repris ; une copie interrompue, gardée à part, y figure avec la
    mention « copie interrompue, gardée à part : <dossier> ».
    """
    base = Path(root) if root is not None else sessions_root()
    found: list[str] = []
    if not base.is_dir():
        return found
    targets: dict[str, Path] = {}
    sessions = [p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")]
    archives = [p / CALIBRATION_ARCHIVE_DIRNAME for p in sessions]
    for parent in [base] + sessions + [p for p in archives if p.is_dir()]:
        try:
            children = list(parent.iterdir())
        except OSError:
            continue
        for child in children:
            name = child.name
            for suffix in (".old", ".tmp"):
                if name.startswith(".") and name.endswith(suffix) and child.is_dir():
                    dest = parent / name[1:-len(suffix)]
                    targets[str(dest)] = dest
    for dest in targets.values():
        try:
            how = recover_dir(dest)
        except OSError:
            continue
        if how in ("old", "tmp"):
            found.append(str(dest))
        elif how == "incomplete":
            aside = sorted(dest.parent.glob(f".{dest.name}{INCOMPLETE_SUFFIX}-*"))
            found.append(
                f"{dest} (copie interrompue, gardée à part : {aside[-1] if aside else dest})"
            )
    return found


def _dir_up_to_date(dest: Path, entries: dict[str, Optional[Path]]) -> bool:
    """`dest` porte déjà exactement `entries` : le réécrire ne changerait rien."""
    if not dest.is_dir():
        return False
    for name, src in entries.items():
        target = dest / name
        if src is None or not src.exists():
            if target.exists():
                return False
        elif not _same_entry(src, target):
            return False
    return True


def _replace_dir(dest: Path, entries: dict[str, Optional[Path]]) -> None:
    """Réécrit `dest` d'un bloc : `entries` = nom -> source (None = absent).

    Les éléments de `dest` hors de `entries` sont conservés tels quels. Un
    `dest` qui porte déjà ce contenu n'est pas touché (`_dir_up_to_date`). Le
    nouveau contenu est assemblé dans un dossier temporaire voisin, puis
    substitué par renommage. Une bascule interrompue auparavant est d'abord
    réparée (`recover_dir`) : ses restes ne sont jamais effacés avant. Si la
    substitution échoue, l'ancien contenu est remis en place avant l'erreur.
    """
    parent = dest.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp, old = _leftovers(dest)
    recover_dir(dest)
    for leftover in (tmp, old):
        if leftover.exists():
            _rmtree(leftover)
    if _dir_up_to_date(dest, entries):
        return
    tmp.mkdir()
    if dest.is_dir():
        for item in dest.iterdir():
            if item.name not in entries:
                _copy_entry(item, tmp / item.name)
    for name, src in entries.items():
        if src is not None and src.exists():
            _copy_entry(src, tmp / name)
    # Toute la copie est faite : la marque le dit (voir `recover_dir`).
    (tmp / COMPLETE_MARKER).write_text("ok", encoding="utf-8")
    if not dest.exists():
        _rename(tmp, dest)
        (dest / COMPLETE_MARKER).unlink(missing_ok=True)
        return
    _rename(dest, old)
    try:
        _rename(tmp, dest)
        (dest / COMPLETE_MARKER).unlink(missing_ok=True)
    except OSError:
        # L'ancien contenu revient à sa place : la prise garde sa synchro.
        try:
            if not dest.exists():
                _rename(old, dest)
        finally:
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
        raise
    try:
        _rmtree(old)
    except OSError:
        # Reste sans conséquence : `dest` est complet, le prochain rangement
        # ou le démarrage l'efface.
        pass


def _workbench_entries(names: Iterable[str]) -> dict[str, Optional[Path]]:
    base = workbench_dir()
    return {name: (base / name if (base / name).exists() else None) for name in names}


def calibration_sha(directory: Path) -> str:
    """Empreinte d'une calibration complète (calcul de l'export), sinon ""."""
    if not _has_complete_calibration(Path(directory)):
        return ""
    try:
        from src.annodb.rectify import _sha256_of_files
    except ImportError:
        return ""
    try:
        return _sha256_of_files(Path(directory))[0]
    except OSError:
        return ""


def _calib_entries(src: Path) -> dict[str, Optional[Path]]:
    return {name: (src / name if (src / name).exists() else None) for name in CALIB_SET}


def archive_calibration(session_id: str, src: Path) -> Optional[Path]:
    """Copie la calibration `src` dans les archives de la session (une fois)."""
    sha = calibration_sha(src)
    if not sha:
        return None
    dest = calibration_archive_dir(session_id, sha)
    if calibration_sha(dest) == sha:
        return dest
    _replace_dir(dest, _calib_entries(Path(src)))
    return dest


def _archive_replaced(session_id: str, incoming: Path, number: Any = DEFAULT_CALIBRATION) -> None:
    """La calibration `number` va être remplacée par `incoming` : l'archiver."""
    current = calibration_dir(session_id, number)
    old = calibration_sha(current)
    if old and old != calibration_sha(incoming):
        archive_calibration(session_id, current)


def known_calibration_dir(session_id: str, sha256: str) -> Optional[Path]:
    """Dossier rangé de la session dont l'empreinte vaut `sha256`, ou None.

    La calibration 1, puis les calibrations 2, 3... (D17), puis les archives.
    """
    if not sha256:
        return None
    for candidate in [calibration_dir(session_id)] + slot_calibration_dirs(session_id):
        if calibration_sha(candidate) == sha256:
            return candidate
    archived = calibration_archive_dir(session_id, sha256)
    if calibration_sha(archived) == sha256:
        return archived
    return None


def _archive_slot(session_id: str, number: Any) -> None:
    """Calibration n ≥ 2 calculée : aussi rangée sous son empreinte, là où
    l'export la cherche (`rectify.stored_calibration_dirs`)."""
    if calibration_number(number) != DEFAULT_CALIBRATION:
        archive_calibration(session_id, calibration_dir(session_id, number))


def store(ctx: dict) -> None:
    """Range l'établi dans le dossier du contexte (et de sa session)."""
    base = workbench_dir()
    calib_complete = _has_complete_calibration(base)
    sid = ctx["session_id"]
    if ctx.get("kind") == KIND_TAKE:
        _replace_dir(context_dir(ctx), _workbench_entries(SYNC_FILES))
        # Une prise porte une calibration de sa session, ou l'archive de ses
        # mesures : seule une calibration encore inconnue de la session est
        # rangée (et devient la courante).
        if calib_complete and known_calibration_dir(sid, calibration_sha(base)) is None:
            _archive_replaced(sid, base)
            _replace_dir(calibration_dir(sid), _workbench_entries(CALIB_SET))
        return
    number = calibration_number(ctx)
    # Calibration incomplète sur l'établi : seule la synchro de la mire est
    # rangée, la calibration déjà rangée (complète ou absente) reste telle quelle.
    if calib_complete:
        _archive_replaced(sid, base, number)
    names = WORKBENCH_SET if calib_complete else SYNC_FILES
    _replace_dir(calibration_dir(sid, number), _workbench_entries(names))
    if calib_complete:
        _archive_slot(sid, number)


def store_calibration(session_id: str, number: Any = DEFAULT_CALIBRATION) -> bool:
    """Range tout de suite la calibration de l'établi dans la calibration `number`."""
    if not _has_complete_calibration(workbench_dir()):
        return False
    _archive_replaced(session_id, workbench_dir(), number)
    _replace_dir(calibration_dir(session_id, number), _workbench_entries(CALIB_SET))
    _archive_slot(session_id, number)
    return True


def clear_workbench(names: Iterable[str] = WORKBENCH_SET) -> None:
    base = workbench_dir()
    for name in names:
        _remove_entry(base / name)
        _drop_part(base / name)


def _copy_names_to_workbench(src_dir: Path, names: Iterable[str]) -> None:
    base = workbench_dir()
    base.mkdir(parents=True, exist_ok=True)
    for name in names:
        src = src_dir / name
        if src.exists():
            dst = base / name
            _remove_entry(dst)
            _copy_entry(src, dst)


def restore_calibration(session_id: str, calibration_sha: str = "",
                        number: Any = DEFAULT_CALIBRATION) -> None:
    """Remet sur l'établi la calibration rangée de la session (ou rien).

    Sert après une calibration en échec : le moteur a pu écrire `mtx1.npy`
    puis s'arrêter avant `R.npy`, laissant un mélange sur l'établi.
    `calibration_sha` : la calibration d'une prise (courante ou archivée) ;
    `number` : sinon, la calibration n de la session (D17).
    """
    clear_workbench(CALIB_SET)
    src = known_calibration_dir(session_id, calibration_sha) or calibration_dir(session_id, number)
    if _has_complete_calibration(src):
        _copy_names_to_workbench(src, CALIB_SET)


# Prises faites, par un geste explicite, des vidéos de la mire : leurs
# identifiants, un par ligne, dans le dossier de la session (le dossier d'une
# prise est remplacé à chaque rangement de l'établi, ce repère n'y tiendrait pas).
MIRE_TAKES_FILE = "prises_de_la_mire.txt"


def seed_take_from_mire(session_id: str, pair_id: str, left: str, right: str,
                        sync_frames: Optional[tuple[int, int]]) -> Path:
    """Établi d'une prise faite des vidéos de la mire (décision du 30/11/2026).

    Le terrain filme la mire puis les poissons dans le même fichier : la
    paire est synchronisée une fois. La prise reçoit les mêmes vidéos et la
    même synchro (`sync_frames.npy`, dès qu'elle existe), jamais la fenêtre
    In/Out de la calibration (`trim_frames.npy`) : toute la vidéo se mesure,
    la calibration garde sa fenêtre dans son propre dossier. Le repère
    `MIRE_TAKES_FILE` dit que ce partage de fichiers est voulu.
    """
    import numpy as np

    dest = take_dir(session_id, pair_id)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "videos.txt").write_text(
        f"{(left or '').strip()}\n{(right or '').strip()}\n", encoding="utf-8"
    )
    if sync_frames is not None:
        np.save(dest / "sync_frames.npy", np.asarray([int(sync_frames[0]), int(sync_frames[1])],
                                                     dtype=np.int64))
    if not is_mire_take(session_id, pair_id):
        marker = session_dir(session_id) / MIRE_TAKES_FILE
        with marker.open("a", encoding="utf-8") as fh:
            fh.write(f"{pair_id}\n")
    return dest


def is_mire_take(session_id: str, pair_id: str) -> bool:
    """Vrai si la prise a été faite, par un geste explicite, des vidéos de la mire."""
    if not (session_id and pair_id):
        return False
    try:
        lines = (session_dir(session_id) / MIRE_TAKES_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return str(pair_id) in {line.strip() for line in lines}


def write_videos(left: str, right: str) -> None:
    base = workbench_dir()
    base.mkdir(parents=True, exist_ok=True)
    (base / "videos.txt").write_text(
        f"{(left or '').strip()}\n{(right or '').strip()}\n", encoding="utf-8"
    )


def load(
    ctx: dict, *, videos: tuple[str, str] = ("", ""), calibration_sha: str = "",
) -> None:
    """Recopie le contexte sur l'établi (supposé vidé).

    Une prise jamais ouverte n'a pas de dossier : seul `videos.txt` est
    posé, avec les chemins connus en base (`videos`). `calibration_sha` =
    empreinte de la calibration de la prise en base : si elle a été
    archivée (prise mesurée avant une recalibration), c'est elle qui est
    posée, pour que Mesure travaille avec la calibration de ses mesures.
    """
    for name, src in _incoming_sources(ctx, calibration_sha).items():
        if src is not None:
            dst = workbench_dir() / name
            _remove_entry(dst)
            _copy_entry(src, dst)
    _seed_take_videos(ctx, videos)


def _incoming_sources(ctx: dict, calibration_sha: str = "") -> dict[str, Optional[Path]]:
    """Ce que l'établi doit porter pour `ctx` : nom -> source (None = absent).

    La synchro et la fenêtre du contexte ; la calibration de sa session : pour
    une prise, la sienne (D17 : la 1, la 2... ou l'archive de ses mesures),
    jamais d'office celle de la session.
    """
    sources: dict[str, Optional[Path]] = {name: None for name in WORKBENCH_SET}
    src = context_dir(ctx)
    if src.is_dir():
        for name in SYNC_FILES:
            if (src / name).exists():
                sources[name] = src / name
    calib = calibration_dir(ctx["session_id"], calibration_number(ctx))
    if ctx.get("kind") == KIND_TAKE and calibration_sha:
        calib = known_calibration_dir(ctx["session_id"], calibration_sha) or calib
    if _has_complete_calibration(calib):
        for name in CALIB_SET:
            if (calib / name).exists():
                sources[name] = calib / name
    return sources


def _seed_take_videos(ctx: dict, videos: tuple[str, str]) -> None:
    """Prise jamais ouverte : seul `videos.txt` est posé (chemins de la base)."""
    if (
        ctx.get("kind") == KIND_TAKE
        and not (workbench_dir() / "videos.txt").is_file()
        and videos[0]
        and videos[1]
    ):
        write_videos(*videos)


def refresh_workbench(
    ctx: dict, *, videos: tuple[str, str] = ("", ""), calibration_sha: str = "",
) -> int:
    """Met l'établi à l'image de `ctx` ; renvoie le nombre de fichiers recopiés.

    Même résultat que `clear_workbench()` puis `load()`, sans retirer ni
    recopier ce qui y est déjà à l'identique (`_mirror_entry`) : passer de la
    mire à une prise de la même session ne recopie que la synchro.
    """
    base = workbench_dir()
    base.mkdir(parents=True, exist_ok=True)
    copied = 0
    for name, src in _incoming_sources(ctx, calibration_sha).items():
        if src is None:
            _remove_entry(base / name)
            _drop_part(base / name)
        else:
            copied += _mirror_entry(src, base / name)
    _seed_take_videos(ctx, videos)
    return copied


def workbench_has_content() -> bool:
    base = workbench_dir()
    return any((base / name).exists() for name in WORKBENCH_SET)


def backup_unowned_workbench(prefix: str = LEGACY_BACKUP_PREFIX) -> Optional[Path]:
    """Copie un établi sans propriétaire avant de le vider ; None si vide."""
    if not workbench_has_content():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = sessions_root() / f"{prefix}{stamp}"
    _replace_dir(dest, _workbench_entries(WORKBENCH_SET))
    return dest


def legacy_backups() -> list[Path]:
    """Établis d'avant les sessions qui portent une calibration complète."""
    root = sessions_root()
    if not root.is_dir():
        return []
    return [
        item for item in sorted(root.iterdir())
        if item.is_dir() and is_legacy_backup_id(item.name) and _has_complete_calibration(item)
    ]


def switch(
    target: dict,
    *,
    store_outgoing: bool = True,
    load_incoming: bool = True,
    videos: tuple[str, str] = ("", ""),
    calibration_sha: str = "",
    verify: Optional[Any] = None,
) -> dict:
    """Bascule l'établi sur `target`. Renvoie ce qui a été fait (journal).

    `store_outgoing=False` : l'établi ne décrit plus le contexte sortant (une
    paire vient d'y être choisie) et ne doit pas écraser son rangement.
    `load_incoming=False` : l'établi décrit déjà `target`.
    `verify(ctx) -> str` : raison de ne pas ranger l'établi dans `ctx` (il
    ne le décrit pas) ; l'établi est alors sauvegardé à part, jamais rangé.
    """
    report: dict[str, Any] = {"stored": None, "backup": None, "refused": None}
    current = read_active()
    if current is not None and store_outgoing and current.get("state") == STATE_READY:
        reason = verify(current) if callable(verify) else ""
        if reason:
            backup = backup_unowned_workbench(MISMATCH_BACKUP_PREFIX)
            report["refused"] = reason
            report["mismatch_backup"] = str(backup) if backup else None
        else:
            store(current)
            report["stored"] = dict(current)
    elif current is None and load_incoming:
        backup = backup_unowned_workbench()
        report["backup"] = str(backup) if backup else None
    if load_incoming:
        write_active(target, state=STATE_SWITCHING)
        report["copied"] = refresh_workbench(
            target, videos=videos, calibration_sha=calibration_sha)
    write_active(target)
    remember_context(target)
    return report


def adopt(target: dict) -> None:
    """L'établi actuel (sans propriétaire) devient le contexte `target`."""
    write_active(target)
    store(target)
    remember_context(target)


def release(store_outgoing: bool = True) -> None:
    """Plus de session active : l'établi est rangé, vidé et sans propriétaire."""
    current = read_active()
    if current is None:
        return
    if store_outgoing and current.get("state") == STATE_READY:
        store(current)
    clear_workbench()
    write_active(None)


def recover(
    videos_for: Optional[Any] = None, calibration_sha_for: Optional[Any] = None,
) -> Optional[dict]:
    """Au démarrage : termine une bascule interrompue, sinon ne copie rien."""
    current = read_active()
    if current is None or current.get("state") == STATE_READY:
        return current
    videos = ("", "")
    if callable(videos_for):
        try:
            videos = videos_for(current) or ("", "")
        except Exception:  # noqa: BLE001 - la reprise ne doit jamais bloquer
            videos = ("", "")
    sha = ""
    if callable(calibration_sha_for):
        try:
            sha = str(calibration_sha_for(current) or "")
        except Exception:  # noqa: BLE001
            sha = ""
    clear_workbench()
    load(current, videos=videos, calibration_sha=sha)
    write_active(current)
    return current


def mark_pending() -> None:
    """L'utilisateur choisit une paire : l'établi peut cesser de décrire le contexte."""
    current = read_active()
    if current is not None:
        write_active(current, state=STATE_PENDING)


def mark_ready() -> None:
    current = read_active()
    if current is not None and current.get("state") != STATE_READY:
        write_active(current)


# ── Lecture d'un contexte (actif : établi ; sinon : son rangement) ─────


def source_dir(ctx: dict) -> Path:
    if same_context(read_active(), ctx):
        return workbench_dir()
    return context_dir(ctx)


def calibration_source_dir(session_id: str, number: Any = DEFAULT_CALIBRATION) -> Path:
    """Calibration `number` de la session : l'établi si c'est elle qui est active.

    En contexte prise, l'établi peut porter l'archive d'une prise mesurée
    avant une recalibration, ou une autre calibration de la session : la
    courante est alors celle qui est rangée.
    """
    n = calibration_number(number)
    active = read_active()
    if active is not None and active.get("session_id") == session_id:
        stored = calibration_dir(session_id, n)
        if active.get("kind") == KIND_TAKE:
            if _has_complete_calibration(stored):
                return stored
            # Prise ouverte sur la calibration 1 sans rangement complet
            # (session d'avant les sessions) : l'établi la porte.
            return workbench_dir() if n == DEFAULT_CALIBRATION else stored
        if calibration_number(active) != n:
            return stored
        return workbench_dir()
    return calibration_dir(session_id, n)


def read_videos(directory: Path) -> tuple[str, str]:
    try:
        lines = [
            ln.strip()
            for ln in (directory / "videos.txt").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
    except OSError:
        return "", ""
    return (lines[0] if lines else "", lines[1] if len(lines) > 1 else "")


def _path_key(path: str) -> str:
    """Clé de comparaison d'un chemin enregistré (séparateurs et casse)."""
    return os.path.normcase(os.path.normpath(str(path or "").strip()))


def repoint_videos(session_id: str, mapping: dict[str, str]) -> list[Path]:
    """Réécrit les `videos.txt` de la session après un déplacement de vidéos.

    `mapping` : ancien chemin vers nouveau chemin. Concerne le rangement de
    la mire, celui de chaque prise, et l'établi s'il appartient à la session.
    Les autres fichiers (synchro, fenêtre In/Out, calibration) ne décrivent
    pas d'emplacement : ils ne changent pas. Renvoie les fichiers réécrits.
    """
    wanted = {_path_key(old): str(new) for old, new in (mapping or {}).items() if old and new}
    if not session_id or not wanted:
        return []
    folders: list[Path] = []
    base = session_dir(session_id)
    if base.is_dir():
        folders.append(calibration_dir(session_id))
        folders.extend(
            item for item in sorted(base.iterdir())
            if item.is_dir() and item.name.startswith(TAKE_DIR_PREFIX)
        )
    active = read_active()
    if active is not None and active.get("session_id") == session_id:
        folders.append(workbench_dir())
    written: list[Path] = []
    for folder in folders:
        target = folder / "videos.txt"
        try:
            lines = target.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        changed = [wanted.get(_path_key(line), line) if line.strip() else line for line in lines]
        if changed == lines:
            continue
        tmp = target.with_suffix(".txt.tmp")
        tmp.write_text("\n".join(changed) + "\n", encoding="utf-8")
        os.replace(tmp, target)
        written.append(target)
    return written


def read_sync_frames(directory: Path) -> Optional[tuple[int, int]]:
    path = directory / "sync_frames.npy"
    if not path.is_file():
        return None
    try:
        import numpy as np

        arr = np.asarray(np.load(path)).ravel()
    except (OSError, ValueError):
        return None
    if arr.size < 2:
        return None
    return int(arr[0]), int(arr[1])


def has_complete_calibration(directory: Path) -> bool:
    return _has_complete_calibration(directory)


def read_scalar(directory: Path, name: str) -> float:
    path = directory / name
    if not path.is_file():
        return -1.0
    try:
        import numpy as np

        flat = np.asarray(np.load(path)).ravel()
        return float(flat[0]) if flat.size else -1.0
    except (OSError, ValueError):
        return -1.0


def copy_calibration(from_session_id: str, to_session_id: str) -> bool:
    """Reprend la calibration rangée d'une autre session ; False si absente.

    `from_session_id` peut aussi désigner une sauvegarde de l'établi d'avant
    les sessions (`_etabli-avant-sessions-<date>`).
    """
    if is_legacy_backup_id(from_session_id):
        src = sessions_root() / from_session_id
    else:
        src = calibration_source_dir(from_session_id)
    if not _has_complete_calibration(src):
        return False
    _archive_replaced(to_session_id, src)
    _replace_dir(calibration_dir(to_session_id), _calib_entries(src))
    active = read_active()
    if active is not None and active.get("session_id") == to_session_id and not (
        active.get("kind") == KIND_CALIBRATION
        and calibration_number(active) != DEFAULT_CALIBRATION
    ):
        clear_workbench(CALIB_SET)
        _copy_names_to_workbench(calibration_dir(to_session_id), CALIB_SET)
    return True


_SHA_CACHE: dict[str, tuple] = {}


def cached_calibration_sha(directory: Path) -> str:
    """Empreinte d'un rangement, mémorisée tant que ses fichiers ne changent pas."""
    return _cached_sha(Path(directory))


def _cached_sha(directory: Path) -> str:
    """Empreinte d'un rangement, mémorisée tant que ses fichiers ne changent pas."""
    try:
        stamp = tuple((directory / name).stat().st_mtime_ns for name in paths.CALIB_REQUIRED_FILES)
    except OSError:
        return ""
    key = str(directory)
    cached = _SHA_CACHE.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    sha = calibration_sha(directory)
    _SHA_CACHE[key] = (stamp, sha)
    return sha


def find_calibration_dir(sha256: str, session_id: str = "") -> Optional[Path]:
    """Rangement d'une calibration par son empreinte : la session d'abord,
    puis toutes les autres (prise venue d'une autre session), ou None."""
    if not sha256:
        return None
    if session_id:
        found = known_calibration_dir(session_id, sha256)
        if found is not None:
            return found
    for candidate in calibration_dirs_with_sha():
        if _cached_sha(candidate) == sha256:
            return candidate
    return None


def calibration_dirs_with_sha() -> list[Path]:
    """Calibrations rangées (sessions, archives, sauvegardes) : candidates à une reprise."""
    root = sessions_root()
    if not root.is_dir():
        return []
    out = []
    for item in sorted(root.iterdir()):
        if not item.is_dir():
            continue
        if is_legacy_backup_id(item.name):
            cands = [item]
        else:
            archives = item / CALIBRATION_ARCHIVE_DIRNAME
            cands = [item / CALIBRATION_DIRNAME] + slot_calibration_dirs(item.name) + (
                sorted(p for p in archives.iterdir() if p.is_dir()) if archives.is_dir() else []
            )
        out.extend(cand for cand in cands if _has_complete_calibration(cand))
    return out


# ── Synchro déduite (à vérifier) ───────────────────────────────────────


def mark_derived_sync(ctx: dict, delta: int, source_label: str) -> None:
    """La synchro de la prise vient d'être déduite : à vérifier."""
    _write_json_atomic(
        take_dir(ctx["session_id"], ctx["pair_id"]) / DERIVED_SYNC_FILE,
        {"delta": int(delta), "source_label": str(source_label or "")},
    )


def clear_derived_sync(ctx: dict) -> None:
    try:
        (take_dir(ctx["session_id"], ctx["pair_id"]) / DERIVED_SYNC_FILE).unlink(missing_ok=True)
    except OSError:
        pass


def derived_sync(ctx: dict) -> Optional[dict]:
    """{"delta", "source_label"} si la synchro de la prise est déduite non vérifiée."""
    if ctx.get("kind") != KIND_TAKE:
        return None
    return _read_json(take_dir(ctx["session_id"], ctx["pair_id"]) / DERIVED_SYNC_FILE)


# ── Synchro dérivée d'une prise à la suivante ──────────────────────────


def derive_sync_delta(previous_delta: int, previous_left_frames: int, previous_right_frames: int) -> int:
    """Décalage de la prise n déduit de la prise n-1, enregistrées sans coupure.

    Convention réelle de `sync_frames.npy` (voir SyncController.applyManual
    et MeasureService._recompute_timeline) : le fichier vaut `[g, d]`, les
    images `g` de la vidéo gauche et `d` de la vidéo droite montrent le même
    instant, et le décalage affiché est `delta = d - g` ; à un instant donné,
    `image_droite = image_gauche + delta`.

    Chaque caméra découpe son propre film : l'image 0 de la prise n gauche
    suit la dernière image de la prise n-1 gauche (L images), de même à
    droite (R images). À l'instant où la gauche est à l'image `j` de la prise
    n, elle est à l'image `L + j` de son film continu ; la droite est alors à
    `L + j + delta_{n-1}` de son film, soit `L + j + delta_{n-1} - R` dans la
    prise n. D'où :

        delta_n = delta_{n-1} + (L_{n-1} - R_{n-1})

    Remarque : le cadrage écrivait `+ (R - L)` ; ce signe contredit la
    convention ci-dessus (une prise droite plus longue commence plus tard,
    donc réduit le décalage). Les tests vérifient la forme retenue ici.
    """
    return int(previous_delta) + int(previous_left_frames) - int(previous_right_frames)


def _chunk_number(path: str) -> tuple[str, int] | None:
    """(préfixe, numéro) d'un fichier découpé par la caméra, ex. Runcam6_0010."""
    import re

    match = re.match(r"^(.*?)(\d+)$", Path(str(path)).stem)
    if match is None:
        return None
    return match.group(1).lower(), int(match.group(2))


def takes_follow(previous_left: str, previous_right: str, left: str, right: str) -> bool:
    """Les deux prises sont-elles deux morceaux successifs du même film ?

    La caméra numérote ses morceaux (LEFT_Runcam6_0010, puis 0011…) : la
    déduction du décalage n'a de sens que si chaque caméra passe au morceau
    suivant. Deux prises sans lien (autre plongée, autre jour) donneraient un
    décalage absurde, présenté comme fiable.
    """
    pairs = [(_chunk_number(previous_left), _chunk_number(left)),
             (_chunk_number(previous_right), _chunk_number(right))]
    for before, after in pairs:
        if before is None or after is None:
            return False
        if before[0] != after[0] or after[1] != before[1] + 1:
            return False
    return True


def sync_frames_for_delta(delta: int) -> tuple[int, int]:
    """Couple `[g, d]` minimal qui encode `delta` sans index négatif."""
    delta = int(delta)
    return (0, delta) if delta >= 0 else (-delta, 0)


def timeline_offset_from_sync(left_sync: int, right_sync: int) -> int:
    """Même calcul que `annodb.frame_ref.timeline_offset` (offset figé en base)."""
    delta = int(right_sync) - int(left_sync)
    return max(int(left_sync), -delta)


__all__ = [
    "CALIB_SET",
    "CONTEXT_FILE",
    "KIND_CALIBRATION",
    "KIND_TAKE",
    "SYNC_FILES",
    "adopt",
    "archive_calibration",
    "calibration_archive_dir",
    "calibration_dir",
    "calibration_sha",
    "context_dir",
    "copy_calibration",
    "derive_sync_delta",
    "derived_sync",
    "known_calibration_dir",
    "legacy_backups",
    "load",
    "make_context",
    "read_active",
    "recover",
    "release",
    "restore_calibration",
    "store",
    "store_calibration",
    "switch",
    "take_dir",
]
