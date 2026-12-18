"""Lance les tests avec les chemins du dépôt et des données isolées.

La suite data tourne dans un seul processus. La suite interface lance chaque
module dans son propre processus, avec son propre dossier de données : les
tests Qt ne se mélangent pas, et l'arrêt des fils de calcul en fin de module
ne coupe pas les suivants.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CORE = (
    "test_madagascar_taxonomy", "test_sessions", "test_session_csv_tables",
    "test_session_export_workflow", "test_export_tracking",
)
MODULE_TIMEOUT_S = 900


def base_env() -> dict[str, str]:
    env = os.environ.copy()
    paths = [ROOT / "tests", ROOT / "src"]
    env["PYTHONPATH"] = os.pathsep.join(map(str, paths))
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env["YOLO_AUTOINSTALL"] = "false"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def isolate(env: dict[str, str], tmp: str) -> dict[str, str]:
    env = dict(env)
    env["AQUAMEASURE_STORAGE_CONFIG"] = str(Path(tmp) / "storage.json")
    env["FISH_VISION_DB"] = str(Path(tmp) / "annotations.db")
    env["FISH_VISION_SETTINGS"] = str(Path(tmp) / "settings.json")
    return env


def run_module(module: Path) -> tuple[str, str, str, float]:
    """(état, nombre de tests, sortie, durée) d'un module lancé seul."""
    start = time.time()
    with tempfile.TemporaryDirectory(prefix="aquameasure_tests_") as tmp:
        command = [sys.executable, "-m", "unittest", "interface." + module.stem]
        env = isolate(base_env(), tmp)
        # Le dossier de l'application est importable, comme dans le dépôt de
        # travail où les tests partent du dossier de l'application.
        env["PYTHONPATH"] += os.pathsep + str(ROOT / "src" / "interface")
        try:
            proc = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=MODULE_TIMEOUT_S)
        except subprocess.TimeoutExpired as exc:
            return "DÉLAI", f">{MODULE_TIMEOUT_S}s", str(exc.stdout or "") + str(exc.stderr or ""), time.time() - start
    text = proc.stdout + proc.stderr
    found = re.search(r"Ran (\d+) tests?", text)
    ran = found.group(1) if found else "?"
    if proc.returncode == 0:
        return "OK", ran, text, time.time() - start
    failed = re.search(r"FAILED \(([^)]*)\)", text)
    return "ÉCHEC", f"{ran} ({failed.group(1) if failed else f'code {proc.returncode}'})", text, time.time() - start


def run_interface(pattern: str, jobs: int) -> int:
    modules = sorted((ROOT / "tests" / "interface").glob(pattern))
    totals = {"OK": 0, "ÉCHEC": 0, "DÉLAI": 0}
    failures: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for module, (state, ran, text, seconds) in zip(modules, pool.map(run_module, modules)):
            totals[state] += 1
            print(f"{state:6} {seconds:5.0f} s  {module.name}  {ran}", flush=True)
            if state != "OK":
                failures.append((module.name, text))
    for name, text in failures:
        print(f"\n===== {name}\n{text[-4000:]}", flush=True)
    print(f"\n{len(modules)} modules : " + ", ".join(f"{k} {v}" for k, v in totals.items()), flush=True)
    return 0 if modules and totals["OK"] == len(modules) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("data", "interface"), default="data")
    parser.add_argument("--pattern", default="test_*.py")
    parser.add_argument("--core", action="store_true", help="Tests de données utilisés en intégration continue")
    parser.add_argument("--jobs", type=int, default=1, help="modules d'interface lancés en même temps")
    args = parser.parse_args()
    if args.core and args.suite != "data":
        parser.error("--core concerne la suite data")
    if args.suite == "interface":
        return run_interface(args.pattern, args.jobs)
    command = [sys.executable, "-m", "unittest"]
    if args.core:
        command += ["annotations." + name for name in CORE]
    else:
        command += ["discover", "-s", str(ROOT / "tests" / "annotations"), "-p", args.pattern,
                    "-t", str(ROOT / "tests")]
    with tempfile.TemporaryDirectory(prefix="aquameasure_tests_") as tmp:
        return subprocess.run(command, cwd=ROOT, env=isolate(base_env(), tmp)).returncode


if __name__ == "__main__":
    raise SystemExit(main())
