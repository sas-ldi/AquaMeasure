"""Renommer un dossier d'export que Windows tient un instant.

Sous Windows, un antivirus, l'indexation ou un client de synchronisation
(Google Drive, OneDrive) ouvre un instant les fichiers tout juste écrits ;
tant qu'il les tient, renommer leur dossier lève `PermissionError`
(`WinError 5`, accès refusé, ou `WinError 32`, fichier utilisé). L'export
échouait alors au hasard, à son tout dernier geste. On réessaie avec une
attente qui double, dans une enveloppe d'environ deux secondes, puis on
renonce avec un message qui dit quoi faire.

Le renommage d'un dossier est atomique : soit la cible apparaît complète,
soit rien ne change. Un dossier final à moitié écrit n'existe donc jamais.
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import List

RENAME_FIRST_WAIT_S = 0.05
RENAME_TOTAL_WAIT_S = 2.0

# Points d'appel isolés pour que les tests simulent un verrou passager.
_rename_once = os.rename
_replace_once = os.replace
_sleep = time.sleep


class ExportFolderLockedError(PermissionError):
    """Le dossier d'export est resté tenu par un autre programme."""


def retry_waits() -> List[float]:
    """Attentes successives entre deux essais : doublées, total plafonné."""
    waits: List[float] = []
    wait, spent = RENAME_FIRST_WAIT_S, 0.0
    while spent < RENAME_TOTAL_WAIT_S - 1e-9:
        step = min(wait, RENAME_TOTAL_WAIT_S - spent)
        waits.append(step)
        spent += step
        wait *= 2
    return waits


def rename_with_retry(src: Path, dst: Path) -> int:
    """Renomme `src` en `dst` ; renvoie le nombre d'essais.

    Seul un refus d'accès passager est réessayé : une cible déjà présente ou
    une source disparue échouent tout de suite.
    """
    return _with_retry(lambda: _rename_once(src, dst), ExportFolderLockedError(
        "le dossier de l'export n'a pas pu prendre son nom final après "
        f"{len(retry_waits()) + 1} essais en {RENAME_TOTAL_WAIT_S:.0f} s, car un autre "
        "programme le tenait ouvert (antivirus, indexation Windows, "
        "synchronisation Google Drive ou OneDrive). Rien n'a été gardé : "
        "relancez l'export, ou choisissez un dossier de destination hors "
        "des dossiers synchronisés."
    ))


def replace_with_retry(src: Path, dst: Path) -> int:
    """Remplace `dst` par `src` (écriture atomique d'un fichier) ; nombre d'essais.

    Deux écritures simultanées du même fichier, ou un antivirus qui lit la
    cible, font refuser `os.replace` un instant sous Windows.
    """
    return _with_retry(lambda: _replace_once(src, dst), PermissionError(
        f"le fichier {Path(dst).name} est resté tenu par un autre programme pendant "
        f"{RENAME_TOTAL_WAIT_S:.0f} s (antivirus, synchronisation) : réessayez dans un instant."
    ))


def _with_retry(operation, failure: PermissionError) -> int:
    waits = retry_waits()
    for attempt in range(len(waits) + 1):
        try:
            operation()
            return attempt + 1
        except (FileExistsError, FileNotFoundError):
            raise
        except PermissionError as exc:
            if attempt >= len(waits):
                raise failure from exc
            _sleep(waits[attempt])
    raise AssertionError("inatteignable")


def remove_tree_with_retry(path: Path) -> bool:
    """Retire un dossier inachevé, avec la même patience que le renommage.

    Renvoie False s'il en reste quelque chose.
    """
    for wait in [*retry_waits(), None]:
        if not Path(path).exists():
            return True
        shutil.rmtree(path, ignore_errors=True)
        if not Path(path).exists():
            return True
        if wait is not None:
            _sleep(wait)
    return not Path(path).exists()
