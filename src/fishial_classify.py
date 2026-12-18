"""Classification espece Fishial (866 classes, MIT) — crops depuis detection YOLO."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from app_paths import app_root

_APP_ROOT = Path(app_root())
_engine = None
_engine_lock = threading.Lock()
_model_dir: str | None = None
_input_size: tuple[int, int] = (154, 434)
# Appareil réellement retenu au chargement (« cuda » ou « cpu »), vide tant
# que le modèle n'est pas chargé : l'écran dit ce qui tourne, pas ce qui
# pourrait tourner.
_device: str = ""


_MODEL_NAMES = (
    "fishial_classification_v0.10.2",
    "fishial_classification_v0.10",
)
# Paquets que le moteur Fishial livré (`inference.py`) importe en plus de
# torch. Leur absence faisait dire « non installé » alors que le modèle
# était là : on la nomme, avec la commande qui la règle.
_ENGINE_PACKAGES = (
    ("torch", "torch"),
    ("albumentations", "albumentations==2.0.8"),
    ("PIL", "Pillow"),
)
EXTRACTED_MARKER = ".extracted"
# Même texte que `FISHIAL_ABSENT_REASON` de fish_controller, qui compare la
# raison reçue à cette phrase pour dire « absent » plutôt que « erreur ».
ABSENT_REASON = "modèle d'espèces non installé (voir le guide des modèles)"
# Journal des préparations du modèle (extraction de l'archive livrée), aussi
# écrit sur la sortie d'erreur : `messages()` le rend à qui veut l'afficher
# (console de l'application) et aux tests.
_messages: list[str] = []


def _models_root() -> Path:
    """Dossier des modèles : celui que les détecteurs lisent aussi.

    `AQUAMEASURE_MODELS_DIR` (fish_detectors.store.ENV_MODELS_DIR) prime
    quand il porte le modèle Fishial ou son archive : sans cela, une copie
    du dépôt sans poids voyait la détection et pas les espèces (recette du
    30/11/2026, worktree)."""
    import os

    from fish_detectors.store import ENV_MODELS_DIR

    override = os.environ.get(ENV_MODELS_DIR, "").strip()
    if override:
        root = Path(override).expanduser()
        if any((root / name).is_dir() or (root / f"{name}.zip").is_file() for name in _MODEL_NAMES):
            return root
    return _APP_ROOT / "annotations" / "models"


def default_model_dir() -> Path:
    for name in _MODEL_NAMES:
        p = _models_root() / name
        if (p / "model.pt").is_file():
            return p
        if p.is_dir() and any(p.rglob("model.pt")):
            return next(p.rglob("model.pt")).parent
    return _models_root() / _MODEL_NAMES[0]


def archive_path() -> Path | None:
    """Archive livrée du modèle (« fishial_classification_v0.10.2.zip »).

    Le téléchargement (`annotations/scripts/download_fishial.py`) dépose
    l'archive puis l'extrait à côté. Si l'extraction n'a pas eu lieu, ou si le
    dossier a été vidé, l'archive reste : le modèle est alors « à préparer »,
    pas « non installé ».
    """
    for name in _MODEL_NAMES:
        p = _models_root() / f"{name}.zip"
        if p.is_file():
            return p
    return None


def messages() -> list[str]:
    return list(_messages)


def _note(message: str) -> None:
    _messages.append(message)
    print(f"[Fishial] {message}", file=sys.stderr, flush=True)


def missing_packages() -> list[str]:
    """Paquets du moteur absents, en spécification pip (« albumentations==2.0.8 »)."""
    return [
        requirement for module, requirement in _ENGINE_PACKAGES
        if importlib.util.find_spec(module) is None
    ]


def extract_archive(archive: Path, target: Path) -> Path:
    """Extrait l'archive livrée dans `target`, sans rien supprimer d'autre.

    Garde-fous : les entrées `__MACOSX/` (métadonnées d'un Mac) sont ignorées,
    une entrée qui sortirait du dossier cible est refusée, et l'extraction se
    fait d'abord dans un dossier voisin, renommé seulement une fois complet :
    une coupure en plein milieu ne laisse jamais un `model.pt` tronqué que
    l'application prendrait pour bon.
    """
    import shutil
    import zipfile

    target = Path(target)
    staging = target.with_name(target.name + ".extraction")
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    root = staging.resolve()
    try:
        with zipfile.ZipFile(archive, "r") as zf:
            for info in zf.infolist():
                name = info.filename
                if name.startswith("__MACOSX/") or info.is_dir():
                    continue
                dest = (staging / name).resolve()
                if root not in dest.parents:
                    raise ValueError(f"Entrée d'archive hors du dossier du modèle : {name}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, dest.open("wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
        if not any(staging.rglob("model.pt")):
            raise FileNotFoundError(f"Aucun model.pt dans l'archive {archive}")
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    (staging / EXTRACTED_MARKER).write_text(archive.name, encoding="utf-8")
    target.mkdir(parents=True, exist_ok=True)
    # Le dossier cible existe souvent déjà, vide (dossier créé puis jamais
    # rempli) : on y déplace chaque fichier plutôt que de le remplacer.
    for item in staging.iterdir():
        dest = target / item.name
        if dest.exists():
            continue
        item.replace(dest)
    shutil.rmtree(staging, ignore_errors=True)
    return target


def ensure_model_files() -> Path:
    """Dossier du modèle, prêt à charger ; extrait l'archive livrée si besoin."""
    model_dir = default_model_dir()
    if (model_dir / "model.pt").is_file():
        return model_dir
    archive = archive_path()
    if archive is None:
        raise FileNotFoundError(
            f"model.pt introuvable dans {model_dir}. "
            "Téléchargez le pack de classification Fishial selon le guide des modèles."
        )
    size_mo = archive.stat().st_size // (1024 * 1024)
    target = archive.with_suffix("")
    _note(
        f"Préparation du modèle d'espèces : extraction de {archive.name} "
        f"({size_mo} Mo) vers {target}, une seule fois."
    )
    extract_archive(archive, target)
    _note("Modèle d'espèces extrait.")
    return default_model_dir()


def unavailable_reason() -> str:
    """Pourquoi Fishial ne peut pas proposer d'espèce, vide s'il le peut."""
    packages = missing_packages()
    if packages:
        return "Composants à installer sur ce PC : " + ", ".join(packages)
    if (default_model_dir() / "model.pt").is_file() or archive_path() is not None:
        return ""
    return ABSENT_REASON


def model_version() -> str:
    """« v0.10.2 », lu dans le nom du dossier du modèle, vide s'il manque."""
    name = default_model_dir().name
    marker = "_v"
    if marker in name:
        return "v" + name.rsplit(marker, 1)[1]
    return ""


def engine_device() -> str:
    """« cuda » ou « cpu » une fois le modèle chargé, sinon vide."""
    return _device


def status() -> dict[str, Any]:
    """État du modèle d'espèces, sans le charger ni importer torch."""
    present = (default_model_dir() / "model.pt").is_file()
    archive = archive_path()
    return {
        "present": present,
        # Modèle livré en archive, pas encore extrait : il le sera au premier
        # usage (voir ensure_model_files), il n'est donc pas « absent ».
        "archive": bool(archive) and not present,
        "loaded": _engine is not None,
        "version": model_version() if (present or archive) else "",
        "device": _device,
        "reason": unavailable_reason(),
        "missingPackages": missing_packages(),
    }


def _labels_path() -> Path:
    p = _models_root() / "fishial_labels.json"
    return p if p.is_file() else _models_root() / "fishial_labels.json"


def is_available() -> bool:
    """Vrai quand le modèle est sur ce PC, extrait ou encore en archive.

    Un composant manquant (torch, albumentations) ne rend plus le modèle
    « non installé » : le chargement échoue alors en nommant ce qui manque
    (`unavailable_reason`), et l'écran le dit au lieu de se taire.
    """
    return (default_model_dir() / "model.pt").is_file() or archive_path() is not None


def _load_inference_module(model_dir: Path):
    path = model_dir / "inference.py"
    if not path.is_file():
        raise FileNotFoundError(f"inference.py introuvable dans {model_dir}")
    spec = importlib.util.spec_from_file_location("fishial_inference", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Impossible de charger {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _read_input_size(model_dir: Path) -> tuple[int, int]:
    info = model_dir / "info.json"
    if info.is_file():
        try:
            data = json.loads(info.read_text(encoding="utf-8"))
            sz = data.get("image_size")
            if isinstance(sz, (list, tuple)) and len(sz) == 2:
                return int(sz[0]), int(sz[1])
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    return (154, 434)


def _pick_device() -> str:
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
    except ImportError:
        pass
    # Poste sans carte graphique : même réglage des fils que les détecteurs,
    # sans quoi Fishial passe de 1 s à 8 s par vignette sur un PC occupé.
    try:
        from fish_detectors.cpu import configure_torch_for_cpu

        configure_torch_for_cpu()
    except ImportError:
        pass
    return "cpu"


def _get_engine():
    # Le prechauffage et une detection peuvent demander le meme modele.
    with _engine_lock:
        return _load_engine()


def _load_engine():
    global _engine, _model_dir, _input_size, _device
    model_dir = default_model_dir()
    key = str(model_dir.resolve())
    if _engine is not None and _model_dir == key:
        return _engine

    if missing_packages():
        raise RuntimeError(unavailable_reason())
    model_dir = ensure_model_files()
    key = str(model_dir.resolve())
    bundle = model_dir / "model.pt"

    fishial_inf = _load_inference_module(model_dir)
    device = _pick_device()
    _input_size = _read_input_size(model_dir)
    _engine = fishial_inf.FishInferenceEngine.from_bundle(
        str(bundle),
        input_size=_input_size,
        device=device,
    )
    _model_dir = key
    _device = device
    return _engine


def _crop_box(bgr: np.ndarray, box: dict[str, Any], pad: float = 0.08) -> Optional[np.ndarray]:
    h, w = bgr.shape[:2]
    x1, y1, x2, y2 = float(box["x1"]), float(box["y1"]), float(box["x2"]), float(box["y2"])
    bw, bh = max(1.0, x2 - x1), max(1.0, y2 - y1)
    x1 = max(0, int(x1 - bw * pad))
    y1 = max(0, int(y1 - bh * pad))
    x2 = min(w, int(x2 + bw * pad))
    y2 = min(h, int(y2 + bh * pad))
    if x2 <= x1 or y2 <= y1:
        return None
    crop = bgr[y1:y2, x1:x2].copy()
    rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    return rgb


def classify_crop(bgr: np.ndarray, box: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Classifie un crop BGR (ou image entiere + bbox) -> espece Fishial."""
    empty = {"species_name": None, "species_conf": 0.0, "species_top3": []}
    if bgr is None or bgr.size == 0:
        return empty

    engine = _get_engine()
    if box is not None:
        rgb = _crop_box(bgr, box)
        bbox = [0.0, 0.0, float(rgb.shape[1]), float(rgb.shape[0])] if rgb is not None else None
    else:
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        bbox = [0.0, 0.0, float(rgb.shape[1]), float(rgb.shape[0])]

    if rgb is None or rgb.size == 0:
        return empty

    try:
        result = engine.predict_single(
            rgb,
            bbox=bbox,
            method="natural_centroid",
        )
    except Exception:
        result = engine.predict_single(
            rgb,
            bbox=bbox,
            method="arcface_logits",
        )

    top3 = []
    for pred in (result.top_k or [])[:3]:
        top3.append({
            "species_name": pred.name,
            "species_conf": round(float(pred.accuracy), 3),
        })
    best = result.best
    if best is None:
        return empty
    return {
        "species_name": best.name,
        "species_conf": round(float(best.accuracy), 3),
        "species_top3": top3,
    }


def classify_boxes(
    bgr: np.ndarray,
    boxes: list[dict[str, Any]],
    *,
    use_gallery: bool = True,
) -> list[dict[str, Any]]:
    """Enrichit chaque bbox avec species_name / species_conf."""
    if not boxes:
        return boxes
    if use_gallery:
        try:
            import fishial_gallery as _fg
            if _fg.gallery_has_entries():
                return _fg.classify_boxes_with_gallery(bgr, boxes)
        except ImportError:
            pass
    if not is_available():
        return boxes
    out: list[dict[str, Any]] = []
    for box in boxes:
        enriched = dict(box)
        try:
            enriched.update(classify_crop(bgr, box))
        except Exception as exc:
            enriched["species_error"] = str(exc)
        out.append(enriched)
    return out


def embed_crop(bgr: np.ndarray, box: Optional[dict[str, Any]] = None) -> Optional[np.ndarray]:
    """Extrait un vecteur embedding Fishial (512-D) depuis un crop BGR."""
    if bgr is None or bgr.size == 0:
        return None
    try:
        engine = _get_engine()
    except Exception:
        return None

    if box is not None:
        rgb = _crop_box(bgr, box)
    else:
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    if rgb is None or rgb.size == 0:
        return None

    bbox = [0.0, 0.0, float(rgb.shape[1]), float(rgb.shape[0])]

    for method_name in ("extract_embedding", "get_embedding", "embed", "compute_embedding"):
        fn = getattr(engine, method_name, None)
        if callable(fn):
            try:
                vec = fn(rgb, bbox=bbox)
                if vec is not None:
                    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
                    if arr.size > 0:
                        return arr
            except TypeError:
                try:
                    vec = fn(rgb)
                    if vec is not None:
                        arr = np.asarray(vec, dtype=np.float32).reshape(-1)
                        if arr.size > 0:
                            return arr
                except Exception:
                    pass
            except Exception:
                pass

    try:
        result = engine.predict_single(rgb, bbox=bbox, method="natural_centroid")
        for attr in ("embedding", "feature", "features", "vector"):
            vec = getattr(result, attr, None)
            if vec is not None:
                arr = np.asarray(vec, dtype=np.float32).reshape(-1)
                if arr.size > 0:
                    return arr
    except Exception:
        pass
    return None
