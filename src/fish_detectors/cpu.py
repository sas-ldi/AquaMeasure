"""Poste sans carte graphique : savoir le dire, et y régler PyTorch.

Le PC du client n'a pas de carte graphique. Deux conséquences :

1. Le détecteur par défaut ne peut pas être le même que sur un poste équipé :
   un gros modèle (YOLOv12x à 1024 px) demande plus de dix secondes par image
   sur processeur. `cuda_possible` permet au registre de choisir l'ordre de
   préférence adapté, **sans importer torch** (l'import coûte plusieurs
   secondes au démarrage) : il faut à la fois un pilote NVIDIA et une version
   de torch compilée pour CUDA.

2. PyTorch occupe par défaut un fil par cœur physique. Dans l'application, le
   décodage vidéo et l'interface tournent en même temps : mesuré le
   29/11/2026 sur un Ryzen 7 5700X chargé, le petit détecteur passe de 6,7 s
   par image avec 8 fils à 0,5 s avec 4, et Fishial de 7,8 s à 1,0 s.
   `configure_torch_for_cpu` borne donc le nombre de fils, une fois, dès
   qu'un moteur tourne sur processeur. `AQUAMEASURE_CPU_THREADS` force une
   autre valeur.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import threading
from pathlib import Path

ENV_CPU_THREADS = "AQUAMEASURE_CPU_THREADS"
# Au plus quatre fils : au-delà, le gain sur processeur est nul ou négatif
# dès que la vidéo et l'interface tournent à côté (voir mesures ci-dessus).
MAX_CPU_THREADS = 4

_lock = threading.Lock()
_configured: int = 0


def _nvidia_driver_present() -> bool:
    if sys.platform.startswith("win"):
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        return (Path(system_root) / "System32" / "nvcuda.dll").is_file()
    if sys.platform.startswith("linux"):
        return Path("/proc/driver/nvidia/version").is_file()
    return False


def _torch_built_with_cuda() -> bool:
    spec = importlib.util.find_spec("torch")
    if spec is None or not spec.submodule_search_locations:
        return False
    for location in spec.submodule_search_locations:
        lib = Path(location) / "lib"
        if not lib.is_dir():
            continue
        for pattern in ("cudart*", "cublas*", "libcudart*"):
            if any(lib.glob(pattern)):
                return True
    return False


def cuda_possible() -> bool:
    """Vrai si une carte NVIDIA et un torch CUDA sont là, sans importer torch."""
    return _nvidia_driver_present() and _torch_built_with_cuda()


def cpu_threads() -> int:
    """Nombre de fils PyTorch retenu sur processeur."""
    raw = os.environ.get(ENV_CPU_THREADS, "").strip()
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    logical = os.cpu_count() or 1
    # Un quart des processeurs logiques (la moitié des cœurs physiques sur
    # une machine à deux fils par cœur), entre 1 et MAX_CPU_THREADS.
    return max(1, min(MAX_CPU_THREADS, logical // 4))


def configure_torch_for_cpu() -> int:
    """Borne les fils de PyTorch, une seule fois par processus.

    Retourne le nombre de fils retenu, 0 si torch est absent.
    """
    global _configured
    with _lock:
        if _configured:
            return _configured
        try:
            import torch
        except ImportError:
            return 0
        threads = cpu_threads()
        try:
            torch.set_num_threads(threads)
        except RuntimeError:
            # Déjà fixé ailleurs dans le processus : on garde le réglage.
            threads = torch.get_num_threads()
        _configured = threads
        return threads
