"""Contrôle rapide des composants de l'application avant son lancement.

Appelé par `Lancer-AquaMeasure.bat` à chaque démarrage. Bibliothèque standard seulement : il
doit marcher justement quand des paquets manquent.

1. Lit `requirements.txt` et vérifie, sans rien importer
   ni installer, que chaque paquet est présent dans la bonne version (moins
   d'une seconde). Tout est là : on sort, rien n'est réinstallé.
2. Sinon, lance `pip install -r requirements.txt` et écrit TOUTE sa sortie
   dans un journal lisible, `logs/installation-moteurs.log` à la racine.
3. S'il manque encore quelque chose, dit en français ce qui manque, ce que
   cela coupe (détection automatique, proposition d'espèce) et où lire le
   journal : dans la console, dans le journal et dans une fenêtre qui ne
   bloque pas le démarrage. L'application démarre quand même.

Code de sortie : 0 si tout est en place, 1 sinon (le lanceur continue).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = ROOT / "requirements.txt"
LOG_PATH = ROOT / "logs" / "installation-moteurs.log"
TITLE = "AquaMeasure : installation incomplète"

# Ce que l'absence d'un paquet coupe dans l'application, en mots de terrain.
_EFFECTS = {
    "torch": "détection automatique et proposition d'espèce",
    "ultralytics": "détection automatique et suivi des poissons",
    "albumentations": "proposition d'espèce (Fishial)",
    "onnxruntime": "détecteurs au format ONNX",
}


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_class():
    try:
        from packaging.requirements import Requirement
        return Requirement
    except ImportError:
        pass
    try:
        from pip._vendor.packaging.requirements import Requirement
        return Requirement
    except ImportError:
        return None


def read_requirements(path: Path) -> list[str]:
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line and not line.startswith("-"):
            lines.append(line)
    return lines


def installed_versions() -> dict[str, str]:
    from importlib import metadata

    versions: dict[str, str] = {}
    for dist in metadata.distributions():
        name = dist.metadata["Name"] if dist.metadata else None
        if name:
            versions.setdefault(_normalize(name), dist.version)
    return versions


def missing_requirements(lines: list[str], versions: dict[str, str] | None = None) -> list[str]:
    """Lignes de requirements non satisfaites (absentes ou mauvaise version)."""
    versions = installed_versions() if versions is None else versions
    requirement_cls = _requirement_class()
    missing = []
    for line in lines:
        if requirement_cls is not None:
            try:
                req = requirement_cls(line)
            except Exception:  # noqa: BLE001 - ligne illisible : on la signale
                missing.append(line)
                continue
            if req.marker is not None and not req.marker.evaluate():
                continue
            have = versions.get(_normalize(req.name))
            if have is None:
                missing.append(line)
            elif req.specifier and not req.specifier.contains(have, prereleases=True):
                missing.append(line)
        else:
            name = re.split(r"[<>=!~;\[ ]", line, 1)[0]
            if _normalize(name) not in versions:
                missing.append(line)
    return missing


def _package_name(line: str) -> str:
    return _normalize(re.split(r"[<>=!~;\[ ]", line, 1)[0])


def failure_message(missing: list[str], log_path: Path) -> str:
    names = [_package_name(line) for line in missing]
    effects = sorted({_EFFECTS[n] for n in names if n in _EFFECTS})
    lines = [
        "AquaMeasure n'a pas pu installer : " + ", ".join(names) + ".",
    ]
    if effects:
        lines.append("Indisponible tant que ce n'est pas réglé : " + " ; ".join(effects) + ".")
    lines += [
        "L'application démarre quand même ; tout le reste marche, et les cadres se tracent à la main.",
        "Pour réessayer : vérifiez la connexion internet de ce PC, puis relancez AquaMeasure.",
        f"Si cela se répète, envoyez ce journal au support : {log_path}",
    ]
    return "\n".join(lines)


def _log(log_path: Path, text: str) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(text.rstrip("\n") + "\n")


def run_pip(requirements: Path, log_path: Path) -> int:
    command = [
        sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
        # Hors ligne, pip insiste plusieurs minutes avant d'échouer : on
        # abrège, le démarrage ne doit pas paraître figé.
        "--retries", "1", "--timeout", "20",
        "-r", str(requirements),
    ]
    _log(log_path, "$ " + " ".join(command))
    try:
        completed = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )
    except OSError as exc:
        _log(log_path, f"pip n'a pas pu démarrer : {exc}")
        return 1
    _log(log_path, completed.stdout or "")
    _log(log_path, f"pip a terminé avec le code {completed.returncode}")
    return completed.returncode


def show_window(message: str) -> None:
    """Fenêtre d'avertissement, dans un processus détaché : ne bloque rien."""
    if not sys.platform.startswith("win"):
        return
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--fenetre", message],
            creationflags=flags, close_fds=True,
        )
    except OSError:
        pass


def _message_box(message: str) -> None:
    import ctypes

    MB_ICONWARNING = 0x30
    MB_TOPMOST = 0x40000
    ctypes.windll.user32.MessageBoxW(0, message, TITLE, MB_ICONWARNING | MB_TOPMOST)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--requirements", type=Path, default=REQUIREMENTS)
    parser.add_argument("--log", type=Path, default=LOG_PATH)
    parser.add_argument("--sans-installation", action="store_true",
                        help="Contrôle seulement, sans lancer pip")
    parser.add_argument("--sans-fenetre", action="store_true",
                        help="Pas de fenêtre d'avertissement (tests, serveur)")
    parser.add_argument("--fenetre", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.fenetre is not None:
        _message_box(args.fenetre)
        return 0

    lines = read_requirements(args.requirements)
    missing = missing_requirements(lines)
    if not missing:
        return 0

    stamp = _dt.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    _log(args.log, f"\n=== {stamp} : composants manquants : {', '.join(missing)}")
    print("AquaMeasure : installation des composants manquants "
          f"({', '.join(_package_name(m) for m in missing)})...", flush=True)
    if not args.sans_installation:
        run_pip(args.requirements, args.log)
        missing = missing_requirements(lines)
    if not missing:
        _log(args.log, "Installation réussie : tous les composants sont en place.")
        print("AquaMeasure : composants installés.", flush=True)
        return 0

    message = failure_message(missing, args.log)
    _log(args.log, message)
    print("\n" + message + "\n", file=sys.stderr, flush=True)
    if not args.sans_fenetre and not os.environ.get("AQUAMEASURE_SANS_FENETRE"):
        show_window(message)
    return 1


def _safe_main() -> int:
    """Une panne du contrôle lui-même ne doit ni bloquer ni se taire."""
    try:
        return main()
    except Exception as exc:  # noqa: BLE001 - tout est dit dans le journal
        message = f"Contrôle des composants impossible : {exc!r}"
        try:
            _log(LOG_PATH, message)
        except OSError:
            pass
        print(message, file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(_safe_main())
