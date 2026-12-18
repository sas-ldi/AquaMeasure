"""Une seule application ouverte sur une même base.

Il n'existait aucun verrou (relevé du 30/11/2026) : deux lancements ouvraient
deux fenêtres qui écrivaient dans la même base et le même établi. Avec la
fermeture bornée, le processus survit jusqu'à 15 s à sa fenêtre : une relance
pendant ce temps aurait ouvert une seconde instance.

Le verrou est un `QLockFile` posé à côté de la base. Un processus mort
(coupure, sortie forcée) laisse un verrou périmé que Qt reconnaît et reprend.
Pendant une fermeture, un repère voisin le dit : la relance attend alors la
fin, au lieu de refuser.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QLockFile

LOCK_SUFFIX = ".aquameasure.lock"
CLOSING_SUFFIX = ".aquameasure.fermeture"


def lock_path() -> Path:
    from src.annodb import storage_config

    db = Path(storage_config.annotations_db_path())
    return db.with_name(db.name + LOCK_SUFFIX)


class InstanceLock:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or lock_path())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = QLockFile(str(self.path))
        # Pas de péremption au temps : seul un processus mort libère le verrou.
        self._lock.setStaleLockTime(0)

    def try_lock(self, timeout_ms: int = 0) -> bool:
        return bool(self._lock.tryLock(int(timeout_ms)))

    def owner_closing(self) -> bool:
        """Vrai quand l'instance qui tient le verrou est en train de se fermer."""
        return closing_path_for(self.path).exists()

    def mark_closing(self) -> None:
        try:
            closing_path_for(self.path).write_text("fermeture\n", encoding="utf-8")
        except OSError:
            pass

    def unlock(self) -> None:
        try:
            closing_path_for(self.path).unlink(missing_ok=True)
        except OSError:
            pass
        self._lock.unlock()


def closing_path_for(lock: Path) -> Path:
    return lock.with_name(lock.name.replace(LOCK_SUFFIX, CLOSING_SUFFIX))


class NoLock:
    """Dossier des données injoignable (disque débranché) : pas de verrou
    possible ; le démarrage le dit ensuite (`backup.blocking_message`)."""

    path = Path()

    def try_lock(self, timeout_ms: int = 0) -> bool:
        return True

    def owner_closing(self) -> bool:
        return False

    def mark_closing(self) -> None:
        pass

    def unlock(self) -> None:
        pass
