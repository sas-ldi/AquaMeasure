"""Export / import ZIP d'un jeu de calibration."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from src.util import paths
from src.util.wording import RMSE_DIGITS, decimal

PACKAGE_FILES = (
    "mtx1.npy",
    "dist1.npy",
    "mtx2.npy",
    "dist2.npy",
    "R.npy",
    "T.npy",
    "F.npy",
    "stereo_rmse.npy",
    "left_rmse.npy",
    "right_rmse.npy",
    "videos.txt",
    "charuco_config.json",
    "calib_meta.json",
    "sync_frames.npy",
    "trim_frames.npy",
)

MANIFEST_NAME = "manifest.json"
# Taille des images de la mire (`calib_resolution.IMAGE_SIZES_FILE`) : sans
# elle, l'alerte « résolution différente de la calibration » se tait (X8).
IMAGE_SIZES_MEMBER = "verify/image_sizes.npy"
# Mot de l'utilisateur pour l'erreur de reprojection (terme technique :
# RMSE) : le même dans la calibration, l'import d'une archive et le journal.
CALIBRATION_ERROR_LABEL = "Erreur de calibration"
INVALID_ARCHIVE_TEXT = (
    "Archive invalide : ce n'est pas une calibration complète "
    "(paramètres des caméras manquants)"
)


def calibration_error_text(rmse: float | None) -> str:
    """« Erreur de calibration : 0,42 px », « … : inconnue » si elle manque."""
    if rmse is None or rmse < 0:
        return f"{CALIBRATION_ERROR_LABEL} : inconnue"
    return f"{CALIBRATION_ERROR_LABEL} : {decimal(rmse, RMSE_DIGITS)} px"


IMAGE_SIZES_UNKNOWN_TEXT = (
    "Taille des images de la mire inconnue (archive d'une ancienne version) : "
    "l'application ne pourra pas vous prévenir si vos vidéos n'ont pas la "
    "résolution de la calibration. Vérifiez-la vous-même."
)


def _sizes_path(directory: Path) -> Path:
    return Path(directory) / Path(IMAGE_SIZES_MEMBER)


def _member_name(member: str) -> str:
    """Nom de membre d'archive avec des barres obliques, quel que soit l'outil."""
    return member.replace(chr(92), "/")


def read_image_sizes(directory: Path) -> list[list[int]] | None:
    """[[largeur, hauteur] gauche, [largeur, hauteur] droite] de la calibration, ou None."""
    from src.util import calib_resolution

    sizes = calib_resolution.calibration_sizes(Path(directory))
    if sizes is None:
        return None
    return [list(sizes[0]), list(sizes[1])]


def _sizes_from_manifest(manifest: dict) -> list[list[int]] | None:
    value = manifest.get("image_sizes") if isinstance(manifest, dict) else None
    try:
        flat = [int(v) for pair in value for v in pair]
    except (TypeError, ValueError):
        return None
    if len(flat) < 4 or min(flat[:4]) <= 0:
        return None
    return [flat[0:2], flat[2:4]]


def _write_image_sizes(directory: Path, sizes: list[list[int]]) -> None:
    import numpy as np

    target = _sizes_path(directory)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.import")
    with tmp.open("wb") as handle:
        np.save(handle, np.asarray(sizes, dtype=np.int32))
    os.replace(tmp, target)


def _import_files() -> tuple[str, ...]:
    """Ce qu'un import reprend : la calibration seule (lot B, cas 24).

    Matrices, distorsions, R, T, F, RMSE, réglages de mire, taille des images
    et manifeste : l'ensemble que la session range comme « sa calibration »
    (`session_context.CALIB_FILES`). Jamais `videos.txt` ni les fichiers de
    synchro (`sync_frames.npy`, `trim_frames.npy`…) de la sortie d'origine :
    ils décriraient des vidéos qui ne sont pas celles de la session.
    """
    from src.controllers.session_context import CALIB_FILES

    return tuple(CALIB_FILES)


def calibration_package_complete(dir_path: Path) -> bool:
    return all((dir_path / name).is_file() for name in paths.CALIB_REQUIRED_FILES)


def _copy_checked(src: Path, dst: Path) -> str | None:
    try:
        if dst.exists():
            dst.unlink()
        shutil.copy2(src, dst)
    except OSError as exc:
        return f"Copie echouee {src} : {exc}"
    return None


def _write_manifest(staging: Path, origin: dict | None = None) -> str | None:
    manifest = {
        "format": "aquameasure-calib-v1",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "stereo_rmse": paths.stereo_rmse_if_exists(),
    }
    # La taille des images de la mire voyage avec la calibration (X8).
    sizes = read_image_sizes(paths.camera_params_dir())
    if sizes is not None:
        manifest["image_sizes"] = sizes
    # D'où vient la calibration (session, lieu, date) : montré à l'import.
    if origin:
        manifest["origin"] = {k: str(v) for k, v in origin.items() if v}
    try:
        (staging / MANIFEST_NAME).write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except OSError as exc:
        return f"manifest.json : {exc}"
    return None


def _zip_dir(src_dir: Path, dest_zip: Path) -> str | None:
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    if dest_zip.exists():
        try:
            dest_zip.unlink()
        except OSError:
            return "Fichier de destination verrouille"
    ps = (
        f"Compress-Archive -Path '{src_dir}\\*' "
        f"-DestinationPath '{dest_zip}' -Force"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0 or not dest_zip.is_file():
        err = (proc.stderr or proc.stdout or "").strip()
        return f"Creation du zip echouee : {err or 'PowerShell'}"
    return None


def export_calibration_package(dest_zip: str, origin: dict | None = None) -> str | None:
    src_dir = paths.camera_params_dir()
    if not calibration_package_complete(src_dir):
        return "Aucune calibration complete dans camera_parameters/"

    dest = Path(dest_zip)
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        for name in PACKAGE_FILES:
            src = src_dir / name
            if src.is_file():
                err = _copy_checked(src, staging / name)
                if err:
                    return err
        sizes_src = _sizes_path(src_dir)
        if sizes_src.is_file():
            (staging / "verify").mkdir(exist_ok=True)
            err = _copy_checked(sizes_src, _sizes_path(staging))
            if err:
                return err
        err = _write_manifest(staging, origin)
        if err:
            return err
        return _zip_dir(staging, dest)


# ── Lecture d'une archive (aperçu et import) ────────────────────────────


def _archive_image_sizes(archive: zipfile.ZipFile, folder: str, manifest: dict) -> list[list[int]] | None:
    """Taille des images de la mire lue dans l'archive (fichier, sinon manifeste)."""
    prefix = f"{folder}/" if folder else ""
    wanted = f"{prefix}{IMAGE_SIZES_MEMBER}"
    for member in archive.namelist():
        if _member_name(member) != wanted:
            continue
        try:
            import numpy as np

            arr = np.asarray(np.load(io.BytesIO(archive.read(member)))).astype(int).reshape(-1)
        except Exception:  # noqa: BLE001 - fichier abîmé : on essaie le manifeste
            break
        if arr.size >= 4 and min(arr[:4]) > 0:
            return [[int(arr[0]), int(arr[1])], [int(arr[2]), int(arr[3])]]
        break
    return _sizes_from_manifest(manifest)


def _calibration_members(archive: zipfile.ZipFile) -> tuple[dict[str, str], str]:
    """Fichiers de calibration de l'archive : `{nom: membre}` et dossier retenu.

    Les fichiers sont à la racine, ou dans un sous-dossier (archive faite à la
    main). On retient le premier dossier qui porte les six fichiers requis.
    """
    by_folder: dict[str, dict[str, str]] = {}
    for member in archive.namelist():
        if member.endswith("/"):
            continue
        posix = PurePosixPath(member.replace("\\", "/"))
        folder = str(posix.parent) if str(posix.parent) != "." else ""
        by_folder.setdefault(folder, {})[posix.name] = member
    wanted = set(_import_files())
    for folder in sorted(by_folder, key=lambda f: (f.count("/"), f) if f else (-1, "")):
        files = by_folder[folder]
        if all(name in files for name in paths.CALIB_REQUIRED_FILES):
            return {name: m for name, m in files.items() if name in wanted}, folder
    return {}, ""


def when_text(value: str) -> str:
    """« 21/10/2026 à 14:32 » (heure locale), ou le texte tel quel."""
    try:
        when = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return str(value or "")
    if when.tzinfo is not None:
        when = when.astimezone()
    return when.strftime("%d/%m/%Y à %H:%M")


def origin_text(origin) -> str:
    if isinstance(origin, dict):
        parts = []
        name = origin.get("session") or origin.get("name")
        if name:
            parts.append(f"session « {name} »")
        for key in ("site", "date"):
            if origin.get(key):
                parts.append(str(origin[key]))
        return ", ".join(parts)
    return str(origin or "")


def read_package_preview(source_zip: str) -> dict:
    """Aperçu d'une archive avant import : RMSE, date, origine, fichiers repris.

    Rend ``error`` (texte, vide si l'archive est lisible et complète),
    ``rmse`` (-1 si inconnu), ``exportedAt``, ``origin``, ``facts`` (lignes
    prêtes à afficher), ``files`` (repris) et ``ignored`` (laissés dans
    l'archive : vidéos, synchro).
    """
    out = {"error": "", "rmse": -1.0, "exportedAt": "", "origin": "", "facts": [],
           "files": [], "ignored": [], "imageSizes": [], "sizeWarning": ""}
    zip_path = Path(source_zip)
    if not zip_path.is_file():
        out["error"] = "Fichier introuvable"
        return out
    try:
        with zipfile.ZipFile(zip_path) as archive:
            members, folder = _calibration_members(archive)
            if not members:
                out["error"] = INVALID_ARCHIVE_TEXT
                return out
            manifest = {}
            if MANIFEST_NAME in members:
                try:
                    manifest = json.loads(archive.read(members[MANIFEST_NAME]).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    manifest = {}
            rmse = -1.0
            if "stereo_rmse.npy" in members:
                try:
                    import numpy as np

                    rmse = float(np.load(io.BytesIO(archive.read(members["stereo_rmse.npy"])))
                                 .reshape(-1)[0])
                except Exception:  # noqa: BLE001 - un RMSE illisible n'empêche pas l'import
                    rmse = -1.0
            if rmse < 0 and isinstance(manifest.get("stereo_rmse"), (int, float)):
                rmse = float(manifest["stereo_rmse"])
            prefix = f"{folder}/" if folder else ""
            sizes = _archive_image_sizes(archive, folder, manifest)
            ignored = sorted(
                PurePosixPath(_member_name(m)).name for m in archive.namelist()
                if not m.endswith("/") and _member_name(m).startswith(prefix)
                and PurePosixPath(_member_name(m)).name not in members
                and _member_name(m) != f"{prefix}{IMAGE_SIZES_MEMBER}"
            )
    except (OSError, zipfile.BadZipFile) as exc:
        out["error"] = f"Archive illisible : {exc}"
        return out
    out["rmse"] = rmse
    out["exportedAt"] = when_text(manifest.get("exported_at", "")) if manifest.get("exported_at") else ""
    out["origin"] = origin_text(manifest.get("origin", ""))
    out["files"] = sorted(members)
    out["ignored"] = ignored
    facts = [
        calibration_error_text(rmse),
        f"Exportée le {out['exportedAt']}" if out["exportedAt"] else "Date d'export inconnue",
        f"Origine : {out['origin']}" if out["origin"] else "Origine non précisée dans l'archive",
    ]
    if sizes is not None:
        out["imageSizes"] = sizes
        left, right = sizes
        from src.util.calib_resolution import format_size

        text = format_size(left)
        if right != left:
            text += f" à gauche, {format_size(right)} à droite"
        facts.append(f"Images de la mire : {text}")
    else:
        out["sizeWarning"] = IMAGE_SIZES_UNKNOWN_TEXT
        facts.append(IMAGE_SIZES_UNKNOWN_TEXT)
    out["facts"] = facts
    return out


def import_calibration_package(source_zip: str) -> str | None:
    """Remplace la calibration de l'établi par celle de l'archive.

    Seuls les fichiers de calibration sont repris (`_import_files`). Ils sont
    d'abord extraits à part ; l'établi n'est touché qu'une fois l'archive
    vérifiée. Les fichiers de calibration facultatifs absents de l'archive
    sont retirés de l'établi : ils décrivaient l'ancienne calibration.
    """
    zip_path = Path(source_zip)
    if not zip_path.is_file():
        return "Fichier introuvable"

    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        sizes = None
        try:
            with zipfile.ZipFile(zip_path) as archive:
                members, folder = _calibration_members(archive)
                if not members:
                    return INVALID_ARCHIVE_TEXT
                for name, member in members.items():
                    # Nom choisi ici, jamais le chemin de l'archive.
                    (staging / name).write_bytes(archive.read(member))
                manifest = {}
                if MANIFEST_NAME in members:
                    try:
                        manifest = json.loads((staging / MANIFEST_NAME).read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        manifest = {}
                sizes = _archive_image_sizes(archive, folder, manifest)
        except (OSError, zipfile.BadZipFile) as exc:
            return f"Extraction du zip echouee : {exc}"
        if not calibration_package_complete(staging):
            return INVALID_ARCHIVE_TEXT

        paths.ensure_camera_params_dir()
        dest_dir = paths.camera_params_dir()
        for name in _import_files():
            src = staging / name
            dst = dest_dir / name
            try:
                if src.is_file():
                    tmp_dst = dest_dir / f".{name}.import"
                    shutil.copy2(src, tmp_dst)
                    os.replace(tmp_dst, dst)
                elif dst.is_file():
                    dst.unlink()
            except OSError as exc:
                return f"Copie echouee {name} : {exc}"
        # Taille des images de la mire : reprise si l'archive la donne ;
        # sinon l'ancienne (celle d'une autre calibration) est retirée, pour
        # ne pas comparer les vidéos à une taille qui n'est pas la sienne.
        try:
            if sizes is not None:
                _write_image_sizes(dest_dir, sizes)
            elif _sizes_path(dest_dir).is_file():
                _sizes_path(dest_dir).unlink()
        except OSError as exc:
            return f"Copie echouee {IMAGE_SIZES_MEMBER} : {exc}"
    return None
