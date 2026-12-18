"""Application settings persisted as JSON.

Où vit le fichier
-----------------
- `FISH_VISION_SETTINGS` garde la priorité (tests, exécutions isolées) ;
- sinon, dès qu'une racine des données est choisie (ou que le repli dans
  Documents est actif), `<racine>/app_settings.json` : les réglages suivent
  les données, et une sauvegarde les emporte avec la base ;
- sinon l'emplacement historique, dans le dossier du programme.

Le tout premier accès à un emplacement sous une racine y **copie** l'ancien
fichier s'il existe (l'ancien reste en place) : le nom de l'opérateur ne se
perd pas. Cela n'arrive qu'une fois ; ensuite, un changement de racine
emporte `app_settings.json` avec les données (`storage_config.copyable_sources`).
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

_PKG_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_PATH = _PKG_ROOT / "data" / "app_settings.json"
SETTINGS_FILE_NAME = "app_settings.json"

# Même rôle que FISH_VISION_DB pour la base : permet aux tests (et à toute
# exécution hors application) d'isoler les réglages du fichier de l'utilisateur.
ENV_SETTINGS_PATH = "FISH_VISION_SETTINGS"

# Seuil de la bibliothèque Fishial : une espèce n'est proposée par la
# bibliothèque du poste qu'à partir de ce nombre d'images validées. 3 (lot H,
# 27/11/2026) : une faute de frappe isolée (1 image) ne propose jamais rien,
# deux erreurs identiques restent sous le seuil, et le troisième poisson
# confirmé suffit pour que les suivants en profitent. Avant l'apprentissage
# automatique, 5 était demandé à la main (Données > Fishial).
DEFAULT_FISHIAL_MIN_REFS = 3

_DEFAULTS: dict[str, Any] = {
    "fishial_min_refs": DEFAULT_FISHIAL_MIN_REFS,
    "gallery_similarity_threshold": 0.55,
    # Dernier annotateur utilisé (annotators.id) - évite de redemander
    # l'identité à chaque démarrage.
    "current_annotator_id": "",
    # Sauvegarde automatique à la fermeture (une par jour au plus, et
    # seulement si la base a changé) - voir `backup.py`.
    "auto_backup_on_close": True,
}


def legacy_settings_path() -> Path:
    """Emplacement historique, dans le dossier du programme."""
    return _DEFAULT_PATH


def _data_root_settings_path() -> Path | None:
    """`<racine>/app_settings.json` quand la racine n'est pas l'historique."""
    from . import storage_config

    root = storage_config.configured_data_root()
    if root is None and storage_config.is_fallback_root():
        root = storage_config.fallback_data_root()
    return None if root is None else root / SETTINGS_FILE_NAME


def _migrate_legacy(target: Path) -> None:
    """Copie **unique** de l'ancien fichier vers la racine ; l'ancien reste.

    Une seule fois dans la vie du poste (`reglages_migres` dans
    storage.json) : après un changement de racine, la nouvelle racine reçoit
    les réglages par la copie de racine (`copyable_sources`), jamais l'ancien
    fichier du dossier du programme, périmé depuis longtemps.
    """
    from . import storage_config

    if storage_config.load_config().get(storage_config.KEY_SETTINGS_MIGRATED):
        return
    legacy = legacy_settings_path()
    if not target.exists() and legacy.is_file():
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy, target)
        except OSError:
            # Réglages par défaut plutôt qu'un démarrage bloqué.
            pass
    try:
        storage_config.save_config({storage_config.KEY_SETTINGS_MIGRATED: True})
    except OSError:
        pass


def current_settings_path() -> Path:
    """Emplacement effectif, sans aucune reprise de l'ancien fichier."""
    env = os.environ.get(ENV_SETTINGS_PATH)
    if env:
        return Path(env)
    target = _data_root_settings_path()
    return _DEFAULT_PATH if target is None else target


def settings_path() -> Path:
    env = os.environ.get(ENV_SETTINGS_PATH)
    if env:
        return Path(env)
    target = _data_root_settings_path()
    if target is None:
        return _DEFAULT_PATH
    _migrate_legacy(target)
    return target


def load_settings() -> dict[str, Any]:
    path = settings_path()
    if not path.is_file():
        return dict(_DEFAULTS)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return dict(_DEFAULTS)
    out = dict(_DEFAULTS)
    out.update({k: v for k, v in data.items() if k in _DEFAULTS})
    return out


def save_settings(updates: dict[str, Any]) -> dict[str, Any]:
    current = load_settings()
    for key, value in updates.items():
        if key in _DEFAULTS:
            current[key] = value
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
    return current


def get_setting(key: str, default: Any = None) -> Any:
    return load_settings().get(key, default)
