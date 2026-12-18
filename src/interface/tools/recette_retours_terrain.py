#!/usr/bin/env python3
"""Recette des retours terrain d'octobre 2026 (R1 à R9) dans la vraie fenêtre.

Le script démarre l'application comme ``main.py`` (même ``Main.qml``, mêmes
contrôleurs, même fournisseur d'images), fenêtre **à l'écran** pour que le
lecteur vidéo natif décode vraiment, puis enchaîne les gestes de l'équipe IRD
de l'intérieur : appels des slots que déclenchent les boutons, événements Qt
(clics, touches, molette, glisser) envoyés à la fenêtre, ``QTimer``. Il ne
prend jamais la souris ni le clavier du poste et ne capture que la fenêtre
(``grabWindow``).

Les données sont toujours isolées : ``--data-root`` est obligatoire, la base,
les réglages et la racine écrite y sont déroutés (``AQUAMEASURE_STORAGE_CONFIG``,
``FISH_VISION_DB``, ``FISH_VISION_SETTINGS``). Un dossier de données réel est
refusé.

Deux phases :
    --phase parcours   étapes 1 à 8 sur un dossier neuf ;
    --phase relance    étape 9 : relance sur le même dossier, rien ne se perd.

Exemple :
    python src/interface/tools/recette_retours_terrain.py \\
        --data-root %TEMP%/am-recette --out design/retours-terrain-2026-10/recette

Chaque vérification est écrite dans ``<out>/resultats-<phase>.json`` ; les
captures PNG portent le numéro de l'étape.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_DIR = HERE.parent
REPO = APP_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
# `docs/` est à la racine du dépôt public, deux niveaux au-dessus.
if str(APP_DIR.parents[1]) not in sys.path:
    sys.path.insert(0, str(APP_DIR.parents[1]))

import main as am  # noqa: E402  (main.py de src/interface)
from docs.capture_screenshots import (  # noqa: E402
    _configure_isolated_data,
    _prepare_isolated_qml,
)



def _find_video_root() -> Path:
    """Dossier ``video`` du client : à côté du dépôt, ou au-dessus d'un worktree."""
    for parent in (REPO, *REPO.parents):
        candidate = parent / "video"
        if (candidate / "2026-07-09").is_dir():
            return candidate
    return REPO.parent / "video"


VIDEO_ROOT = _find_video_root()
DAY = VIDEO_ROOT / "2026-07-09"
MIRE = (DAY / "1_60cm_4deg_petite_mire" / "LEFT_Runcam6_0004.MP4",
        DAY / "1_60cm_4deg_petite_mire" / "RIGHT_Runcam6_0004.MP4")
MIRE_ARCHIVE = DAY / "1_60cm_4deg_petite_mire" / "AquaMeasure_calib.zip"
SITE_RUNCAM = (DAY / "3_60cm_4deg_tous_les_tests" / "LEFT_Runcam6_0010.MP4",
               DAY / "3_60cm_4deg_tous_les_tests" / "RIGHT_Runcam6_0008.MP4")
SITE_GD = (VIDEO_ROOT / "left" / "gauche.MP4", VIDEO_ROOT / "right" / "droite.MP4")

FIRST_SESSION = ("Récif Nord - matin", "Récif Nord", "2026-10-27")
SECOND_SESSION = ("Lagon Sud", "Lagon Sud", "2026-10-28")
RENAMED_PAGE = "Récif Nord - matin (plongée 1)"
RENAMED_BAR = "Récif Nord - matin, plongée 1"
ANNOTATOR = "Équipe IRD"
SIZES = ((1366, 768), (1920, 1080), (2560, 1440))
# Fenêtre In/Out de la mire : celle de l'archive client (trim_frames.npy).
MIRE_TRIM = (4586, 13450, 4026, 13542)
# Décalage de secours de la mire si le flash n'est pas trouvé (sync_frames.npy).
MIRE_SYNC = (75, 73)


def _refuse_real_data(root: Path) -> None:
    """Un dossier de données réel ne sert jamais de terrain de recette."""
    resolved = root.resolve()
    forbidden = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        forbidden.append(Path(appdata) / "AquaMeasure")
    forbidden.append(Path.home() / "Documents" / "AquaMeasure - Donnees")
    for bad in forbidden:
        bad = bad.resolve()
        if resolved == bad or bad in resolved.parents:
            raise SystemExit(f"Refus : {resolved} est un dossier de données réel")


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-root", type=Path, required=True,
                        help="dossier isolé (neuf pour la phase parcours)")
    parser.add_argument("--out", type=Path,
                        default=REPO / "design" / "retours-terrain-2026-10" / "recette")
    parser.add_argument("--phase", choices=("parcours", "relance"), default="parcours")
    parser.add_argument("--steps", nargs="+", type=int,
                        help="étapes à jouer (par défaut : toutes celles de la phase)")
    parser.add_argument("--calibration", choices=("run", "import"), default="run",
                        help="run : calcul réel, import de l'archive au-delà de --calib-timeout")
    parser.add_argument("--calib-timeout", type=int, default=600, help="secondes")
    parser.add_argument("--keep-open", action="store_true",
                        help="laisse la fenêtre ouverte à la fin")
    return parser.parse_args()


# ── Outils d'inspection de la fenêtre ───────────────────────────────────────


class Probe:
    """Regarde et touche la fenêtre comme le ferait l'utilisateur."""

    def __init__(self, win, out: Path):
        self.win = win
        self.out = out

    # Recherche ----------------------------------------------------------
    def tree(self):
        """Arbre visuel complet : les délégués de Repeater et de ListView n'ont
        pas la fenêtre pour parent QObject, ``findChildren`` ne les voit pas."""
        stack = [self.win.contentItem()]
        while stack:
            it = stack.pop()
            yield it
            stack.extend(reversed(it.childItems()))

    def items(self, name: str, visible: bool = True) -> list:
        found = [it for it in self.tree() if it.objectName() == name]
        if visible:
            found = [it for it in found if it.isVisible() and it.width() > 0]
        return found

    def item(self, name: str):
        found = self.items(name)
        return found[0] if found else None

    def obj(self, name: str):
        """Objet QML quelconque (un Popup n'est pas un QQuickItem)."""
        from PySide6.QtCore import QObject

        return self.win.findChild(QObject, name)

    def scroll_into_view(self, it) -> None:
        """Fait défiler la zone qui contient ``it``, comme la molette de l'utilisateur."""
        from PySide6.QtCore import QPointF

        parent = it.parentItem()
        while parent is not None:
            meta = parent.metaObject()
            if (meta.indexOfProperty("contentY") >= 0
                    and meta.indexOfProperty("contentItem") >= 0
                    and (parent.property("contentHeight") or 0) > parent.height()):
                content = parent.property("contentItem")
                y = it.mapToItem(content, QPointF(0, 0)).y()
                reach = max(0.0, parent.property("contentHeight") - parent.height())
                top = parent.property("contentY")
                if y < top or y + it.height() > top + parent.height():
                    parent.setProperty("contentY", max(0.0, min(reach, y - parent.height() / 3)))
                return
            parent = parent.parentItem()

    def by_text(self, text: str, kind: str = ""):
        for it in self.tree():
            if not it.isVisible() or it.metaObject().indexOfProperty("text") < 0:
                continue
            if it.property("text") != text:
                continue
            if kind and kind not in it.metaObject().className():
                continue
            return it
        return None

    def by_property(self, prop: str, value):
        return [it for it in self.tree()
                if it.isVisible() and it.metaObject().indexOfProperty(prop) >= 0
                and it.property(prop) == value]

    def rect(self, it) -> tuple[float, float, float, float]:
        from PySide6.QtCore import QPointF

        p = it.mapToScene(QPointF(0, 0))
        return (p.x(), p.y(), it.width(), it.height())

    def center(self, it):
        from PySide6.QtCore import QPoint

        x, y, w, h = self.rect(it)
        return QPoint(round(x + w / 2), round(y + h / 2))

    # Gestes -------------------------------------------------------------
    def click(self, target, button=None, modifiers=None) -> bool:
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest

        if target is None:
            return False
        self.focus_window()
        if not isinstance(target, QPoint):
            self.scroll_into_view(target)
        pos = target if isinstance(target, QPoint) else self.center(target)
        QTest.mouseClick(self.win, button or Qt.MouseButton.LeftButton,
                         modifiers or Qt.KeyboardModifier.NoModifier, pos)
        return True

    def focus_window(self) -> None:
        """Donne le focus clavier à la scène sans activer la fenêtre du système.

        La fenêtre n'est jamais mise au premier plan (le poste reste à son
        utilisateur) : Qt Quick reçoit seulement l'événement FocusIn qu'il
        recevrait à l'activation, ce qui rend le focus actif à ses éléments.
        """
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QFocusEvent, QGuiApplication

        QGuiApplication.sendEvent(self.win, QFocusEvent(
            QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason))

    def key(self, key, modifiers=None, text: str = "") -> None:
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QGuiApplication, QKeyEvent

        self.focus_window()
        mods = modifiers or Qt.KeyboardModifier.NoModifier
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QGuiApplication.sendEvent(self.win, QKeyEvent(kind, key, mods, text))

    def type_text(self, text: str) -> None:
        """Frappe caractère par caractère, accents compris."""
        from PySide6.QtCore import Qt

        for ch in text:
            code = ord(ch.upper()) if ch.isascii() and ch.isalnum() else 0
            if ch == " ":
                code = Qt.Key.Key_Space
            self.key(code, text=ch)

    def select_all_and_type(self, text: str) -> None:
        from PySide6.QtCore import Qt

        self.key(Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.type_text(text)

    def wheel(self, it, notches: int, modifiers=None) -> None:
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QGuiApplication, QWheelEvent

        pos = self.center(it)
        local = QPointF(pos)
        glob = QPointF(self.win.mapToGlobal(pos))
        step = 120 if notches > 0 else -120
        for _ in range(abs(notches)):
            ev = QWheelEvent(local, glob, QPoint(), QPoint(0, step),
                             Qt.MouseButton.NoButton,
                             modifiers or Qt.KeyboardModifier.NoModifier,
                             Qt.ScrollPhase.NoScrollPhase, False)
            QGuiApplication.sendEvent(self.win, ev)

    # Images -------------------------------------------------------------
    def grab(self, name: str):
        img = self.win.grabWindow()
        path = self.out / f"{name}.png"
        img.save(str(path))
        print(f"    capture {path.name} ({img.width()}x{img.height()})", flush=True)
        return img, path

    def content_box(self, img, it) -> dict:
        """Emprise de l'image vidéo (zone non noire) dans le rectangle d'une vue.

        Le fond de la vue est pris au coin ; un pixel compte s'il s'en écarte
        de plus de 24 niveaux. Une ligne ou colonne compte si 3 % de ses
        pixels comptent. Résultat en pixels logiques de la fenêtre.
        """
        import numpy as np
        from PySide6.QtGui import QImage

        dpr = img.devicePixelRatio() or 1.0
        x, y, w, h = self.rect(it)
        rgb = img.convertToFormat(QImage.Format.Format_RGB888)
        arr = np.frombuffer(rgb.constBits(), np.uint8).reshape(
            rgb.height(), rgb.bytesPerLine())[:, : rgb.width() * 3].reshape(
            rgb.height(), rgb.width(), 3).astype(np.int16)
        x0, y0 = max(0, int(x * dpr)), max(0, int(y * dpr))
        x1 = min(rgb.width(), int((x + w) * dpr))
        y1 = min(rgb.height(), int((y + h) * dpr))
        crop = arr[y0:y1, x0:x1]
        if crop.size == 0:
            return {"ok": False}
        bg = crop[1, 1]
        diff = np.abs(crop - bg).max(axis=2) > 24
        cols = np.where(diff.mean(axis=0) > 0.03)[0]
        rows = np.where(diff.mean(axis=1) > 0.03)[0]
        if cols.size == 0 or rows.size == 0:
            return {"ok": False, "noire": True}
        return {
            "ok": True,
            "x": round(cols[0] / dpr, 1), "y": round(rows[0] / dpr, 1),
            "w": round((cols[-1] - cols[0] + 1) / dpr, 1),
            "h": round((rows[-1] - rows[0] + 1) / dpr, 1),
            "mean": round(float(crop.mean()), 1),
        }


class Recette:
    """Journal des vérifications, écrit au fil de l'eau."""

    def __init__(self, out: Path, phase: str):
        self.out = out
        self.phase = phase
        self.rows: list[dict] = []
        self.path = out / f"resultats-{phase}.json"

    def check(self, step: int, label: str, ok, value=None) -> bool:
        verdict = "OK" if ok is True else ("KO" if ok is False else "INFO")
        self.rows.append({"etape": step, "verdict": verdict, "controle": label,
                          "valeur": value})
        print(f"  [{verdict}] {step}. {label} : {value}", flush=True)
        self.save()
        return bool(ok)

    def save(self) -> None:
        self.path.write_text(json.dumps(self.rows, ensure_ascii=False, indent=1,
                                        default=str) + "\n", encoding="utf-8")


# ── Le parcours ─────────────────────────────────────────────────────────────


def build_steps(app, ctrl, win, probe: Probe, log: Recette, args, data_root: Path):
    """Chaque étape est un générateur : ``yield ms`` attend, ``yield (fn, ms)``
    attend que ``fn()`` soit vrai (au plus ``ms``)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFileDialog

    S, sync, calib, measure = ctrl.sessions(), ctrl.sync(), ctrl.calibration(), ctrl.measure()
    data, pro, fish = ctrl.data(), ctrl.proTools(), ctrl.fish()
    memo: dict = {}

    picks: list[str] = []
    original_open = QFileDialog.getOpenFileName

    def fake_open(*_a, **_k):
        # Le sélecteur de fichiers natif rend le chemin que l'utilisateur
        # aurait choisi : le slot appelé est bien celui du bouton.
        return (picks.pop(0), "") if picks else original_open(*_a, **_k)

    QFileDialog.getOpenFileName = staticmethod(fake_open)

    def page_name() -> int:
        return int(ctrl.currentPage)

    tabs = {0: "Accueil", 7: "Sessions", 1: "Machine", 2: "Synchronisation",
            3: "Calibration", 4: "Mesure", 5: "Données & IA"}

    def goto(page: int) -> None:
        """Clic sur l'onglet, comme l'utilisateur ; repli sur la propriété."""
        probe.click(probe.by_text(tabs[page], "SectionTab"))
        if page_name() != page:
            ctrl.currentPage = page

    def chips() -> list[dict]:
        return [dict(c) for c in (S.contextChips or [])]

    def chip_state(label: str) -> str:
        return next((c.get("state") for c in chips() if c.get("label") == label), "")

    def click_chip(label: str) -> bool:
        for chip in probe.items("sessionChip"):
            for it in chip.childItems():
                for sub in [it, *it.childItems()]:
                    if sub.metaObject().indexOfProperty("text") < 0:
                        continue
                    text = str(sub.property("text") or "")
                    if text == label or text.startswith(label + " · "):
                        return probe.click(chip)
        return False

    def sync_state() -> dict:
        return {"left": Path(sync.leftVideo).name if sync.leftVideo else "",
                "right": Path(sync.rightVideo).name if sync.rightVideo else "",
                "offset": int(sync.syncOffset),
                "trim": [sync.leftInFrame, sync.leftOutFrame,
                         sync.rightInFrame, sync.rightOutFrame]}

    def wait_videos():
        return (lambda: sync.videosReady and sync.leftFrameCount > 0
                and sync.rightFrameCount > 0, 30000)

    def detect_or_manual(step: int, fallback: tuple[int, int] | None, label: str):
        """Flash d'abord, comme l'utilisateur ; sinon synchro manuelle."""
        start = time.perf_counter()
        sync.runDetectFromUi()
        yield (lambda: not sync.busy, 240000)
        elapsed = round(time.perf_counter() - start, 1)
        found = int(sync.step) >= 2
        log.check(step, f"{label} : détection du flash", None,
                  f"{'trouvé' if found else 'non trouvé'} en {elapsed} s, décalage {sync.syncOffset:+d}")
        if not found or fallback is not None and abs(int(sync.syncOffset)) > 600:
            lf, rf = fallback or (0, 0)
            sync.seekLeft(lf)
            sync.seekRight(rf)
            yield 800
            sync.applyManualFromCurrent()
            yield 500
            log.check(step, f"{label} : synchro manuelle (frames courantes)", None,
                      f"G {lf} / D {rf} -> décalage {sync.syncOffset:+d}")

    def set_trim(trim: tuple[int, int, int, int]):
        sync.setLeftIn(trim[0])
        sync.setLeftOut(trim[1])
        sync.setRightIn(trim[2])
        sync.setRightOut(trim[3])
        sync.saveTrim()

    # Étape 1 ------------------------------------------------------------
    def step1():
        yield 1500
        log.check(1, "page au démarrage", None, page_name())
        probe.grab("01-demarrage")
        moi = probe.by_text("C'est moi")
        if moi is not None:
            # Premier lancement : « Qui annote ? ». Clic dans le champ du nom.
            combo = probe.win.activeFocusItem()
            if combo is not None:
                from PySide6.QtCore import QPoint

                x, y, w, h = probe.rect(combo)
                probe.click(QPoint(round(x + w * 0.25), round(y + h / 2)))
            probe.type_text(ANNOTATOR)
            yield 300
            probe.click(probe.by_text("C'est moi"))
            yield 800
            log.check(1, "« Qui annote ? » au premier lancement", probe.by_text("C'est moi") is None,
                      f"annotateur « {ctrl.annotator().currentName} »")
        goto(7)
        yield 800
        probe.grab("01a-sessions-vide-1366")
        log.check(1, "état vide de la page Sessions", S.sessionCount == 0
                  and probe.item("sessionsNoSelection") is not None,
                  f"{S.sessionCount} session(s), bloc vide visible="
                  f"{probe.item('sessionsNoSelection') is not None}")
        probe.click(probe.item("newSessionButton"))
        yield 700
        name, site, date = FIRST_SESSION
        for placeholder, text in (("ex. Passe de Toliara - matin", name),
                                  ("ex. Récif Nord", site), ("2026-08-20", date)):
            field = next(iter(probe.by_property("placeholderText", placeholder)), None)
            probe.click(field)
            yield 150
            probe.select_all_and_type(text)
            yield 150
        probe.grab("01b-nouvelle-session-remplie")
        log.check(1, "formulaire valide", bool(S.formValid), S.formHint or "sans message")
        probe.click(probe.by_text("Créer la session"))
        yield 1500
        probe.grab("01c-session-creee")
        nxt = dict(S.nextStep or {})
        button = probe.item("sessionNextStepButton")
        log.check(1, "on reste sur la session (page Sessions, session choisie)",
                  page_name() == 7 and S.selectedName == name,
                  f"page {page_name()}, session « {S.selectedName} »")
        log.check(1, "action principale", nxt.get("label") == "Charger les vidéos de la mire",
                  f"« {nxt.get('label')} » / bouton « {button.property('text') if button else '?'} »")
        memo["s1"] = S.selectedId

    # Étape 2 ------------------------------------------------------------
    def step2():
        probe.click(probe.item("sessionNextStepButton"))
        yield 1200
        ctx = dict(S.activeContext or {})
        log.check(2, "l'action mène à Synchronisation en contexte calibration",
                  page_name() == 2 and ctx.get("kind") == "calibration",
                  f"page {page_name()}, contexte {ctx.get('kind')} « {ctx.get('label')} »")
        probe.grab("02a-sync-mire-vide")
        picks[:] = [str(MIRE[0])]
        sync.pickLeftVideo()
        picks[:] = [str(MIRE[1])]
        sync.pickRightVideo()
        yield wait_videos()
        yield 2500
        log.check(2, "vidéos de la mire chargées", sync_state()["left"] == MIRE[0].name
                  and sync_state()["right"] == MIRE[1].name, sync_state())
        log.check(2, "contexte après choix des vidéos de mire (D1 : jamais une prise)",
                  dict(S.activeContext or {}).get("kind") == "calibration",
                  dict(S.activeContext or {}))
        yield from detect_or_manual(2, MIRE_SYNC, "mire")
        set_trim(MIRE_TRIM)
        yield 800
        sync.seekLeft(MIRE_TRIM[0] + 600)
        sync.seekRight(MIRE_TRIM[0] + 600 + int(sync.syncOffset))
        yield 2500
        probe.grab("02b-sync-mire-synchronisee")
        log.check(2, "synchro et fenêtre In/Out de la mire", int(sync.step) >= 2,
                  sync_state())
        log.check(2, "pastille Calibration après synchro", None, chip_state("Mire"))
        btn = probe.by_text("→ Calibration")
        if btn is not None:
            probe.click(btn)
        else:
            ctrl.goToCalibrationFromSync()
        yield 2500
        log.check(2, "page Calibration avec les vidéos de la mire",
                  page_name() == 3 and Path(calib.leftVideo).name == MIRE[0].name,
                  f"page {page_name()}, {Path(calib.leftVideo).name} / {Path(calib.rightVideo).name}")
        probe.grab("02c-calibration-avant")
        how = "import"
        if args.calibration == "run":
            start = time.perf_counter()
            calib.runCalibration()
            yield 4000
            probe.grab("02d-calibration-en-cours")
            yield (lambda: not calib.busy, args.calib_timeout * 1000)
            elapsed = round(time.perf_counter() - start)
            if calib.busy:
                calib.cancel()
                yield (lambda: not calib.busy, 60000)
                log.check(2, "calibration complète", None,
                          f"> {args.calib_timeout} s : annulée, import de l'archive")
            else:
                how = "run"
                log.check(2, "calibration complète", bool(calib.hasSavedCalibration),
                          f"{elapsed} s, RMSE stéréo {calib.rmseStereo:.3f} px, "
                          f"{calib.detectionsLeft}/{calib.detectionsRight} détections, "
                          f"{calib.pairsSynced} paires, erreur « {calib.lastRunError} »")
                if not calib.hasSavedCalibration:
                    how = "import"
        if how == "import":
            picks[:] = [str(MIRE_ARCHIVE)]
            calib.importCalibrationPackage()
            yield 2000
            log.check(2, "import de l'archive AquaMeasure_calib.zip",
                      bool(calib.hasSavedCalibration), f"RMSE {calib.rmseStereo:.3f} px")
        memo["calibration"] = how
        yield 1500
        probe.grab("02e-calibration-faite")
        log.check(2, "barre de session : Calibration faite",
                  chip_state("Mire") in ("done", "active") and bool(
                      dict(S.selectedCalibration or {}).get("calibrated")),
                  f"pastille {chip_state('Mire')}, {dict(S.selectedCalibration or {})}")
        def mire_in_measure() -> bool:
            return (MIRE[0].name in (measure.leftVideo or "")
                    or MIRE[1].name in (measure.rightVideo or ""))

        def measure_name() -> str:
            return Path(measure.leftVideo).name if measure.leftVideo else ""

        # Clic sur l'onglet Mesure, sans prise encore : la mire n'y va pas.
        goto(4)
        yield 2500
        probe.grab("02f-onglet-mesure-apres-calibration")
        log.check(2, "onglet Mesure juste après la calibration : ni mire ni prise créée",
                  not mire_in_measure() and not S.selectedTakes,
                  f"Mesure « {measure_name()} », {len(S.selectedTakes or [])} prise(s), "
                  f"contexte {dict(S.activeContext or {}).get('kind')}")
        goto(5)
        yield 2000
        log.check(2, "onglet Données juste après la calibration : ni mire ni prise créée",
                  not mire_in_measure() and not S.selectedTakes,
                  f"Mesure « {measure_name()} », {len(S.selectedTakes or [])} prise(s)")
        goto(3)
        yield 1500
        go = probe.item("calibrationGoToMeasureButton")
        log.check(2, "bouton d'étape après calibration", None, go.property("text") if go else "absent")
        probe.click(go)
        yield 2000
        probe.grab("02g-apres-bouton-etape-suivante")
        dialog = probe.obj("addTakesDialog")
        log.check(2, "« Passer à la mesure » / étape suivante : pas de mire en Mesure",
                  not mire_in_measure() and not S.selectedTakes,
                  f"page {page_name()}, modale d'ajout ouverte="
                  f"{bool(dialog is not None and dialog.property('opened'))}, "
                  f"Mesure « {measure_name()} », {len(S.selectedTakes or [])} prise(s)")

    # Étape 3 ------------------------------------------------------------
    def step3():
        if page_name() != 7:
            goto(7)
            yield 800
        nxt = dict(S.nextStep or {})
        log.check(3, "étape suivante sur la session", nxt.get("kind") == "add_takes", nxt.get("label"))
        dialog = probe.obj("addTakesDialog")
        if dialog is None or not dialog.property("opened"):
            probe.click(probe.item("sessionNextStepButton"))
            yield 900
            dialog = probe.obj("addTakesDialog")
        opened = bool(dialog is not None and dialog.property("opened"))
        log.check(3, "la modale d'ajout s'ouvre", opened, "ouverte" if opened else "fermée")
        if dialog is None:
            return
        from PySide6.QtCore import QMetaObject
        # Ce que rendraient les deux sélecteurs multi-fichiers (onAccepted).
        dialog.setProperty("leftPaths", [str(SITE_RUNCAM[0]), str(SITE_GD[0])])
        dialog.setProperty("rightPaths", [str(SITE_RUNCAM[1]), str(SITE_GD[1])])
        QMetaObject.invokeMethod(dialog, "recompute")
        yield 1500
        probe.grab("03a-ajout-prises-lot")
        pairs = dialog.property("pairs")
        pairs = pairs.toVariant() if hasattr(pairs, "toVariant") else pairs
        pairs = [dict(p) for p in (pairs or [])]
        summary = [(p.get("leftName"), p.get("rightName"), p.get("leftDurationText"),
                    p.get("rightDurationText"), p.get("warning")) for p in pairs]
        log.check(3, "appariement proposé",
                  len(pairs) == 2 and all(
                      (p.get("leftName"), p.get("rightName")) in (
                          (SITE_RUNCAM[0].name, SITE_RUNCAM[1].name),
                          (SITE_GD[0].name, SITE_GD[1].name)) for p in pairs), summary)
        log.check(3, "avertissement de durées sur les deux paires",
                  all(p.get("warning") for p in pairs), [p.get("warning") for p in pairs])
        add = probe.by_text("Ajouter 2 prises")
        if add is not None:
            probe.click(add)
        else:
            QMetaObject.invokeMethod(dialog, "addAll")
        yield (lambda: len(S.selectedTakes or []) >= 2, 120000)
        yield 1500
        probe.grab("03b-session-deux-prises")
        takes = [dict(t) for t in (S.selectedTakes or [])]
        memo["takes"] = takes
        log.check(3, "deux prises rattachées, à synchroniser",
                  len(takes) == 2 and all(t.get("status") == "todo_sync" for t in takes),
                  [(t.get("label"), t.get("leftName"), t.get("rightName"), t.get("durationText"),
                    t.get("statusLabel")) for t in takes])

    # Étape 4 ------------------------------------------------------------
    def step4():
        takes = memo.get("takes") or [dict(t) for t in (S.selectedTakes or [])]
        saved = {}
        for idx, take in enumerate(takes[:2]):
            label = take.get("label")
            S.activateTake(take.get("pairId"))
            goto(2)
            yield wait_videos()
            yield 2500
            if idx == 1:
                card = probe.item("deriveOffsetCard")
                dot = probe.item("sidePanelAttentionDot")
                if card is None and sync.canDeriveOffset:
                    log.check(4, "encart de décalage dans un panneau replié", None,
                              f"pastille du rail visible={dot is not None}")
                    probe.click(probe.item("sidePanelOpenButton"))
                    yield 800
                    card = probe.item("deriveOffsetCard")
                log.check(4, "« Reprendre le décalage de la prise précédente » proposé",
                          None, f"carte visible={card is not None}, Sync.canDeriveOffset="
                          f"{sync.canDeriveOffset}, « {sync.derivedOffsetText} »")
                probe.grab("04b-sync-prise2-arrivee")
                apply = probe.item("applyDerivedOffsetButton")
                if apply is not None:
                    probe.click(apply)
                    yield 1500
                    probe.grab("04b2-sync-prise2-decalage-repris")
                    log.check(4, "décalage repris de la prise précédente", None,
                              f"décalage {sync.syncOffset:+d} (prises non consécutives : "
                              f"comparé au flash ci-dessous)")
            yield from detect_or_manual(4, (300, 300), label)
            fc_l, fc_r = int(sync.leftFrameCount), int(sync.rightFrameCount)
            fps = float(sync.leftFps) or 30.0
            lin, lout = int(60 * fps), min(fc_l - 1, int(600 * fps))
            off = int(sync.syncOffset)
            set_trim((lin, lout, max(0, lin + off), min(fc_r - 1, lout + off)))
            yield 800
            sync.seekLeft(lin + int(30 * fps))
            sync.seekRight(lin + int(30 * fps) + off)
            yield 3000
            probe.grab(f"04{'a' if idx == 0 else 'c'}-sync-{label.lower().replace(' ', '')}")
            saved[label] = sync_state()
            log.check(4, f"{label} synchronisée", int(sync.step) >= 2, saved[label])
        memo["sync"] = saved
        for label in ("Prise 1", "Prise 2", "Prise 1"):
            ok = click_chip(label)
            yield wait_videos()
            yield 2000
            now = sync_state()
            log.check(4, f"barre de session -> {label} : vidéos, synchro, fenêtre reviennent",
                      ok and now == saved.get(label), {"clic": ok, "lu": now, "attendu": saved.get(label)})
        probe.grab("04d-sync-retour-prise1")
        takes = [dict(t) for t in (S.selectedTakes or [])]
        log.check(4, "statut des prises après synchro", None,
                  [(t.get("label"), t.get("statusLabel"), t.get("offsetText")) for t in takes])

    # Étape 5 ------------------------------------------------------------
    def step5():
        memo["s1_sync"] = sync_state()
        goto(7)
        yield 800
        probe.click(probe.item("newSessionButton"))
        yield 700
        name, site, date = SECOND_SESSION
        for placeholder, text in (("ex. Passe de Toliara - matin", name),
                                  ("ex. Récif Nord", site), ("2026-08-20", date)):
            field = next(iter(probe.by_property("placeholderText", placeholder)), None)
            probe.click(field)
            yield 150
            probe.select_all_and_type(text)
            yield 150
        probe.click(probe.by_text("Créer la session"))
        yield 1500
        memo["s2"] = S.selectedId
        probe.grab("05a-lagon-sud-creee")
        for page, label in ((2, "Synchronisation"), (3, "Calibration"), (4, "Mesure")):
            goto(page)
            yield 2500
            probe.grab(f"05b-lagon-sud-{label.lower()}")
            seen = {
                "sync": sync_state(),
                "calib": [Path(calib.leftVideo).name if calib.leftVideo else "",
                          bool(calib.hasSavedCalibration), round(float(calib.rmseStereo or 0), 3)],
                "mesure": [Path(measure.leftVideo).name if measure.leftVideo else "",
                           int(measure.frameCount)],
                "barre": [c.get("label") for c in chips()],
                "session": S.activeSessionName,
            }
            clean = (not seen["sync"]["left"] and not seen["calib"][0] and not seen["calib"][1]
                     and not seen["mesure"][0] and seen["mesure"][1] == 0
                     and seen["barre"] == ["Mire"])
            log.check(5, f"Lagon Sud, {label} : rien de Récif Nord", clean, seen)
        goto(7)
        yield 800
        # Seule la carte de la liste porte encore ce nom : Lagon Sud est ouverte.
        card = probe.by_text(FIRST_SESSION[0])
        probe.click(card)
        yield 1500
        log.check(5, "retour sur Récif Nord par la liste", S.selectedId == memo["s1"],
                  f"carte trouvée={card is not None}, « {S.selectedName} », contexte {dict(S.activeContext or {})}")
        goto(2)
        yield wait_videos()
        yield 2000
        probe.grab("05c-retour-recif-nord-sync")
        log.check(5, "Récif Nord : la prise et sa synchro reviennent",
                  sync_state() == memo["s1_sync"], {"lu": sync_state(), "attendu": memo["s1_sync"]})
        goto(3)
        yield 2000
        log.check(5, "Récif Nord : la calibration revient", bool(calib.hasSavedCalibration),
                  f"RMSE {calib.rmseStereo:.3f}, vidéos {Path(calib.leftVideo).name if calib.leftVideo else '-'}")

    # Étape 6 ------------------------------------------------------------
    def step6():
        goto(7)
        yield 1000
        probe.click(probe.item("renameSessionButton"))
        yield 500
        probe.select_all_and_type(RENAMED_PAGE)
        probe.key(Qt.Key.Key_Return)
        yield 1200
        probe.grab("06a-renommee-page-sessions")
        title = probe.item("sessionTitle")
        cards = [t.property("text") for t in probe.by_property("text", RENAMED_PAGE)]
        log.check(6, "crayon de la page Sessions : titre et liste",
                  title is not None and title.property("text") == RENAMED_PAGE
                  and any(RENAMED_PAGE in c for c in cards),
                  f"titre « {title.property('text') if title else '?'} », dans la liste="
                  f"{any(RENAMED_PAGE in c for c in cards)}")
        for page in (2, 3, 4):
            goto(page)
            yield 1500
            bar = probe.item("sessionBarName")
            log.check(6, f"nom dans la barre (page {page})",
                      bar is not None and bar.property("text") == RENAMED_PAGE,
                      bar.property("text") if bar else "barre absente")
        goto(2)
        yield 1200
        probe.click(probe.item("sessionBarRenameButton"))
        yield 500
        probe.select_all_and_type(RENAMED_BAR)
        probe.key(Qt.Key.Key_Return)
        yield 1200
        probe.grab("06b-renommee-barre")
        bar = probe.item("sessionBarName")
        log.check(6, "crayon de la barre", bar is not None and bar.property("text") == RENAMED_BAR,
                  bar.property("text") if bar else "?")
        goto(7)
        yield 1200
        title = probe.item("sessionTitle")
        log.check(6, "nouveau nom repris par la page Sessions et la base",
                  title is not None and title.property("text") == RENAMED_BAR and S.selectedName == RENAMED_BAR,
                  f"titre « {title.property('text') if title else '?'} », Sessions.selectedName « {S.selectedName} »,"
                  f" Data « {getattr(data, 'sessionName', '?')} »")
        probe.grab("06c-page-sessions-apres-barre")

    # Étape 7 ------------------------------------------------------------
    def view_metrics() -> dict:
        out = {}
        for name in ("leftStereoView", "rightStereoView"):
            v = probe.item(name)
            if v is None:
                continue
            fit = float(v.property("_fitScale") or 0)
            ext_w = float(v.property("_extW") or 0)
            ext_h = float(v.property("_extH") or 0)
            out[name] = {"vue": [round(v.width()), round(v.height())],
                         "image": [round(ext_w * fit), round(ext_h * fit)]}
        return out

    def measure_at_size(w: int, h: int):
        tag = f"{w}"
        win.setProperty("visibility", 2)
        yield 400
        win.setWidth(w)
        win.setHeight(h)
        yield 2500
        real = [win.width(), win.height()]
        log.check(7, f"fenêtre {w}x{h}", None, f"obtenue {real[0]}x{real[1]}")
        left = probe.item("leftStereoView")
        if left is None:
            log.check(7, f"{tag} : vues de mesure", False, "leftStereoView absente")
            return
        # R9 : largeur des vues, panneaux tels qu'à l'arrivée puis basculés.
        first = view_metrics()
        total = sum(m["image"][0] for m in first.values())
        log.check(7, f"{tag} : largeur des vues (état d'arrivée)", None,
                  {"vues": first, "part de la fenêtre": round(total / max(1, real[0]), 3)})
        probe.grab(f"07-{tag}-a-arrivee")
        probe.click(probe.item("bigVideosButton"))
        yield 1200
        second = view_metrics()
        total2 = sum(m["image"][0] for m in second.values())
        log.check(7, f"{tag} : largeur des vues (panneaux basculés)", None,
                  {"vues": second, "part de la fenêtre": round(total2 / max(1, real[0]), 3)})
        probe.grab(f"07-{tag}-b-panneaux-bascules")
        folded = min((first, total), (second, total2), key=lambda pair: -pair[1])
        if w == 1366:
            log.check(7, "R9 : à 1366 la vidéo occupe au moins 60 % de la largeur (panneaux repliés)",
                      folded[1] / max(1, real[0]) >= 0.6, round(folded[1] / max(1, real[0]), 3))
        memo.setdefault("r9", {})[tag] = {"arrivee": first, "bascule": second}
        probe.click(probe.item("bigVideosButton"))
        yield 1200
        # R6 : lecture 2 s, pause, emprise de l'image avant et après.
        left = probe.item("leftStereoView")
        measure.seekFromLeftAbsFrame(int(measure.leftAbsFrame))
        yield 1500
        img, _ = probe.grab(f"07-{tag}-c-pause-avant-lecture")
        before = probe.content_box(img, left)
        probe.key(Qt.Key.Key_Space, text=" ")
        yield 1900
        img, _ = probe.grab(f"07-{tag}-d-lecture")
        playing_box = probe.content_box(img, left)
        was_playing = bool(measure.playing)
        probe.key(Qt.Key.Key_Space, text=" ")
        yield 300
        img, _ = probe.grab(f"07-{tag}-e-pause-300ms")
        p300 = probe.content_box(img, left)
        yield 700
        img, _ = probe.grab(f"07-{tag}-f-pause-1s")
        p1000 = probe.content_box(img, left)

        def same(a, b):
            return a.get("ok") and b.get("ok") and all(
                abs(a[k] - b[k]) <= 3 for k in ("x", "y", "w", "h"))

        log.check(7, f"R6 {tag} : emprise lecture / pause +300 ms / pause +1 s",
                  was_playing and same(playing_box, p300) and same(playing_box, p1000),
                  {"pause avant": before, "lecture": playing_box, "+300 ms": p300,
                   "+1 s": p1000, "lecture effective": was_playing})
        # R7 : glisser la barre de 30 % à 70 % en 1,5 s.
        slider = probe.item("transportScrubSlider")
        if slider is not None:
            from PySide6.QtCore import QPoint
            from PySide6.QtTest import QTest

            x, y, sw, sh = probe.rect(slider)
            pad = float(slider.property("leftPadding") or 0)
            avail = float(slider.property("availableWidth") or sw)
            handle = slider.property("handle")
            hw = float(handle.width()) if handle is not None else 0.0

            def at(f):
                return QPoint(round(x + pad + hw / 2 + f * (avail - hw)), round(y + sh / 2))

            frames = max(1, int(measure.frameCount) - 1)
            QTest.mousePress(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(0.3))
            stamps = [time.perf_counter()]
            n = 90
            for i in range(1, n + 1):
                yield 16
                stamps.append(time.perf_counter())
                QTest.mouseMove(win, at(0.3 + 0.4 * i / n))
            yield 30
            QTest.mouseRelease(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(0.7))
            released = time.perf_counter()
            gaps = [round((b - a) * 1000) for a, b in zip(stamps, stamps[1:])]
            target = int(measure.frameIndex)
            yield (lambda: int(measure.displayedFrameIndex) == int(measure.frameIndex)
                   and not measure.scrubbing, 5000)
            settle = round((time.perf_counter() - released) * 1000)
            yield 200
            img, _ = probe.grab(f"07-{tag}-g-relache-barre")
            box = probe.content_box(img, left)
            log.check(7, f"R7 {tag} : glisser 30 % -> 70 % en {round(stamps[-1] - stamps[0], 2)} s",
                      max(gaps) < 120 and abs(target / frames - 0.7) < 0.03
                      and int(measure.displayedFrameIndex) == target,
                      {"écart max entre événements (ms)": max(gaps),
                       "écarts > 50 ms": sum(1 for g in gaps if g > 50),
                       "médiane (ms)": sorted(gaps)[len(gaps) // 2],
                       "position relâchée": round(target / frames, 3),
                       "image affichée": int(measure.displayedFrameIndex), "index": target,
                       "image exacte après (ms)": settle, "emprise": box})
        # Aller à 5:02.
        probe.key(Qt.Key.Key_G, Qt.KeyboardModifier.ControlModifier)
        yield 300
        field = probe.item("transportJumpField")
        probe.select_all_and_type("5:02")
        probe.key(Qt.Key.Key_Return)
        yield (lambda: int(measure.displayedFrameIndex) == int(measure.frameIndex), 5000)
        yield 600
        img, _ = probe.grab(f"07-{tag}-h-aller-a-5-02")
        fps = float(measure.leftFps) or 30.0
        expected = round(302 * fps)
        label = probe.item("transportFrameLabel")
        log.check(7, f"{tag} : Ctrl+G 5:02 Entrée",
                  field is not None and abs(int(measure.leftAbsFrame) - expected) <= 1,
                  {"champ ouvert": field is not None, "image gauche": int(measure.leftAbsFrame),
                   "attendu": expected, "compteur": label.property("text") if label else "?"})
        # R8 : zoom ×3 à la molette puis Maj + flèches et haut / bas.
        right = probe.item("rightStereoView")
        for _ in range(12):
            if float(left.property("viewZoom")) >= 3.0:
                break
            probe.wheel(left, 1)
            yield 120
        z = (round(float(left.property("viewZoom")), 2), round(float(right.property("viewZoom")), 2))
        pan0 = [(round(float(v.property("panX"))), round(float(v.property("panY")))) for v in (left, right)]
        for keycode, mods in ((Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier),
                              (Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier),
                              (Qt.Key.Key_Down, None), (Qt.Key.Key_Down, None)):
            probe.key(keycode, mods)
            yield 200
        pan1 = [(round(float(v.property("panX"))), round(float(v.property("panY")))) for v in (left, right)]
        frame_after = int(measure.leftAbsFrame)
        img, _ = probe.grab(f"07-{tag}-i-zoom-deplace")
        log.check(7, f"R8 {tag} : zoom molette puis Maj+→ ×2, ↓ ×2",
                  z[0] >= 3.0 and z[0] == z[1] and pan1[0] != pan0[0] and pan1[0] == pan1[1]
                  and frame_after == int(measure.leftAbsFrame),
                  {"zoom gauche/droite": z, "pan avant": pan0, "pan après": pan1,
                   "image inchangée": frame_after})
        probe.key(Qt.Key.Key_0, text="0")
        yield 500

    def add_observation(step: int, label: str):
        """Un poisson mesuré : cadre, fiche, points A/B sur les deux vues, enregistrement."""
        fw, fh = int(measure.frameWidth), int(measure.frameHeight)
        cx, cy = fw * 0.5, fh * 0.5
        fish.addManualBox(cx - fw * 0.08, cy - fh * 0.06, cx + fw * 0.08, cy + fh * 0.06)
        yield 600
        data.selectBoxExplicit(int(fish.lastBoxCount) - 1)
        yield 600
        measure.placePoint(True, cx - fw * 0.06, cy)
        measure.placePoint(True, cx + fw * 0.06, cy)
        measure.placePoint(False, cx - fw * 0.10, cy)
        measure.placePoint(False, cx + fw * 0.02, cy)
        yield 400
        measure.computeMeasure()
        yield 1200
        data.saveFish(data.editFamily, data.editGenus, data.editSpecies)
        yield (lambda: not data.busy, 15000)
        yield 1200
        log.check(step, f"{label} : poisson mesuré enregistré", None,
                  f"longueur {measure.distanceMm:.1f} mm, statut « {data.statusText if hasattr(data, 'statusText') else ''} »")

    def step7():
        takes = [dict(t) for t in (S.selectedTakes or [])]
        goto(4)
        yield 1500
        click_chip(takes[0]["label"])
        yield (lambda: int(measure.frameCount) > 0, 30000)
        yield 3000
        log.check(7, "Mesure sur la prise 1", int(measure.frameCount) > 0,
                  f"{Path(measure.leftVideo).name} / {Path(measure.rightVideo).name}, "
                  f"{measure.frameCount} images, calibration {measure.rectifiedReady}")
        for w, h in SIZES:
            yield from measure_at_size(w, h)
        win.setWidth(1366)
        win.setHeight(768)
        yield 1500
        yield from add_observation(7, takes[0]["label"])
        click_chip(takes[1]["label"])
        yield 1500
        yield (lambda: int(measure.frameCount) > 0, 30000)
        yield 3000
        yield from add_observation(7, takes[1]["label"])

    # Étape 8 ------------------------------------------------------------
    def step8():
        goto(7)
        yield 1500
        probe.grab("08a-sessions-avant-export")
        takes = [dict(t) for t in (S.selectedTakes or [])]
        log.check(8, "prises de la session avant export", None,
                  [(t.get("label"), t.get("statusLabel"), t.get("measurementCount"),
                    t.get("observationCount")) for t in takes])
        btn = probe.item("exportSessionButton")
        log.check(8, "bouton « Exporter la session »", btn is not None,
                  btn.property("text") if btn else "absent")
        probe.click(btn)
        yield 2000
        log.check(8, "le bouton ouvre l'export de la session", page_name() == 5, f"page {page_name()}")
        pro.sessionExportFormat = "csv"
        yield 800
        probe.grab("08b-export-csv")
        exp_btn = probe.item("sessionExportButton")
        probe.click(exp_btn)
        yield 500
        yield (lambda: not pro.busy, 180000)
        yield 2000
        probe.grab("08c-export-termine")
        last = pro.lastExport
        last = last.toVariant() if hasattr(last, "toVariant") else last
        last = dict(last or {})
        directory = Path(str(last.get("directory") or ""))
        rows = []
        files = sorted(directory.rglob("*.csv")) if directory.is_dir() else []
        for f in files:
            with f.open(encoding="utf-8-sig", newline="") as fh:
                for r in csv.DictReader(fh):
                    r["_fichier"] = f.name
                    rows.append(r)
        inside = data_root.resolve() in directory.resolve().parents if directory.is_dir() else False
        log.check(8, "export dans le dossier isolé", inside and bool(files),
                  {"dossier": str(directory), "fichiers": [f.name for f in files], "etat": last})
        pairs = sorted({r.get("pair_number") for r in rows if r.get("pair_number")})
        sessions = sorted({r.get("session_id") for r in rows if r.get("session_id")})
        log.check(8, "les deux prises dans l'export (pair_number)", len(pairs) >= 2,
                  {"pair_number": pairs, "lignes": len(rows)})
        log.check(8, "rien de Lagon Sud", memo.get("s2") not in sessions and all(
            SECOND_SESSION[0] not in json.dumps(r, ensure_ascii=False) for r in rows),
                  {"session_id": sessions})
        (data_root / "recette-session-s1.txt").write_text(str(memo.get("s1")), encoding="utf-8")

    # Étape 9 (phase relance) -------------------------------------------
    def step9():
        yield 3000
        state_file = data_root / "recette-avant-relance.json"
        before = json.loads(state_file.read_text(encoding="utf-8")) if state_file.is_file() else {}
        now = {
            "session": S.selectedId, "nom": S.selectedName,
            "contexte": dict(S.activeContext or {}),
            "sync": sync_state(),
            "prises": [(t.get("label"), t.get("statusLabel")) for t in (dict(x) for x in S.selectedTakes or [])],
            "calibration": bool(dict(S.selectedCalibration or {}).get("calibrated")),
            "sessions": S.sessionCount,
        }
        probe.grab("09a-relance-arrivee")
        for key in ("session", "nom", "contexte", "sync", "prises", "calibration", "sessions"):
            log.check(9, f"après relance : {key}", json.loads(json.dumps(now.get(key), default=str)) == before.get(key),
                      {"lu": now.get(key), "avant": before.get(key)})
        goto(2)
        yield wait_videos()
        yield 2500
        probe.grab("09b-relance-sync")
        goto(7)
        yield 1500
        probe.grab("09c-relance-sessions")
        # Modale d'ajout rouverte sur une session à deux prises : numérotation
        # à la suite et durée (correctif « Prise nan »). Rien n'est ajouté.
        probe.click(probe.item("addTakesButton"))
        yield 900
        dialog = probe.obj("addTakesDialog")
        if dialog is not None and dialog.property("opened"):
            from PySide6.QtCore import QMetaObject

            dialog.setProperty("leftPaths", [str(MIRE[0])])
            dialog.setProperty("rightPaths", [str(MIRE[1])])
            QMetaObject.invokeMethod(dialog, "recompute")
            yield 1200
            probe.grab("09f-relance-modale-ajout-numerotee")
            numbered = probe.by_text("Prise 3") is not None
            pairs = dialog.property("pairs")
            pairs = pairs.toVariant() if hasattr(pairs, "toVariant") else pairs
            log.check(9, "modale d'ajout : « Prise 3 » et durée affichées", numbered and bool(
                pairs and dict(pairs[0]).get("durationText")),
                {"Prise 3 visible": numbered, "durée": dict(pairs[0]).get("durationText") if pairs else None})
            probe.click(probe.by_text("Annuler"))
            yield 600
        # Calibration de la session à 1366 : bouton d'étape atteint en
        # faisant défiler la page seule (correctif du bandeau de résultats).
        goto(3)
        yield 2500
        probe.grab("09d-relance-calibration-haut")
        go = probe.item("calibrationGoToMeasureButton")
        if go is not None:
            probe.scroll_into_view(go)
            yield 600
            img, _ = probe.grab("09e-relance-calibration-bouton-etape")
            x, y, w, h = probe.rect(go)
            log.check(9, "Calibration 1366 : bouton d'étape visible après défilement de la page",
                      0 <= y and y + h <= win.height(),
                      f"« {go.property('text')} » à y={round(y)}..{round(y + h)} / fenêtre {win.height()}")

    def snapshot_before_quit():
        state = {
            "session": S.selectedId, "nom": S.selectedName,
            "contexte": dict(S.activeContext or {}),
            "sync": sync_state(),
            "prises": [(t.get("label"), t.get("statusLabel")) for t in (dict(x) for x in S.selectedTakes or [])],
            "calibration": bool(dict(S.selectedCalibration or {}).get("calibrated")),
            "sessions": S.sessionCount,
        }
        (data_root / "recette-avant-relance.json").write_text(
            json.dumps(state, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        log.check(8, "état noté avant fermeture", None, state)
        yield 100

    table = {1: step1, 2: step2, 3: step3, 4: step4, 5: step5, 6: step6, 7: step7, 8: step8}
    if args.phase == "relance":
        return [step9, snapshot_before_quit]  # la relance suivante compare à cet état
    wanted = args.steps or sorted(table)
    return [table[n] for n in wanted if n in table] + [snapshot_before_quit]


def run_steps(app, steps, log: Recette, keep_open: bool) -> None:
    """Déroule les générateurs avec QTimer : l'interface reste vivante."""
    from PySide6.QtCore import QTimer

    queue = list(steps)
    state = {"gen": None, "name": ""}

    def finish():
        log.save()
        print(f"Recette terminée : {log.path}", flush=True)
        if not keep_open:
            QTimer.singleShot(500, app.quit)

    def advance():
        while True:
            if state["gen"] is None:
                if not queue:
                    finish()
                    return
                fn = queue.pop(0)
                state["name"] = fn.__name__
                print(f"== {fn.__name__}", flush=True)
                state["gen"] = fn()
            try:
                cmd = next(state["gen"])
            except StopIteration:
                state["gen"] = None
                continue
            except Exception as exc:  # une étape cassée n'arrête pas la recette
                import traceback

                traceback.print_exc()
                log.check(0, f"exception dans {state['name']}", False, repr(exc))
                state["gen"] = None
                continue
            if isinstance(cmd, int):
                QTimer.singleShot(cmd, advance)
                return
            if isinstance(cmd, tuple):
                cond, timeout = cmd
                deadline = time.perf_counter() + timeout / 1000

                def poll(cond=cond, deadline=deadline):
                    try:
                        done = bool(cond())
                    except Exception:
                        done = False
                    if done or time.perf_counter() > deadline:
                        if not done:
                            log.check(0, f"attente dépassée dans {state['name']}", False,
                                      f"{timeout} ms")
                        advance()
                    else:
                        QTimer.singleShot(100, poll)

                QTimer.singleShot(100, poll)
                return
            QTimer.singleShot(0, advance)
            return

    QTimer.singleShot(2500, advance)


def main() -> int:
    # Sortie redirigée vers un fichier : la console Windows (cp1252) ne sait
    # pas écrire « → » et arrêtait la recette au milieu.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _arguments()
    data_root = args.data_root.resolve()
    _refuse_real_data(data_root)
    if args.phase == "parcours" and data_root.exists() and any(data_root.iterdir()):
        raise SystemExit(f"--data-root doit être un dossier neuf pour le parcours : {data_root}")
    if args.phase == "relance" and not (data_root / "storage.json").is_file():
        raise SystemExit("--phase relance exige le dossier d'un parcours déjà joué")
    for path in (*MIRE, *SITE_RUNCAM, *SITE_GD):
        if not path.is_file():
            raise SystemExit(f"Vidéo introuvable : {path}")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    _configure_isolated_data(data_root)
    os.environ.pop("QT_QPA_PLATFORM", None)
    print(f"Données isolées : {data_root}", flush=True)

    qml_work = Path(tempfile.mkdtemp(prefix="am-recette-qml-"))
    app_dir = am._setup_paths()
    qml_root = _prepare_isolated_qml(qml_work)

    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication

    from src.controllers.app_controller import AppController
    from src.imaging.frame_image_provider import FrameImageProvider

    QApplication.setOrganizationName("IRD")
    QApplication.setOrganizationDomain("ird.fr")
    QApplication.setApplicationName("AquaMeasure")
    app = QApplication(sys.argv[:1])
    QQuickStyle.setStyle("Basic")

    ctrl = AppController()
    images = FrameImageProvider()
    ctrl.sync().set_image_provider(images)
    ctrl.calibration().set_image_provider(images)
    ctrl.measure().set_image_provider(images)

    engine = QQmlApplicationEngine()
    engine.addImportPath(str(qml_root))
    engine.addImageProvider("frames", images)
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    ctx = engine.rootContext()
    for name, obj in (("App", ctrl), ("Device", ctrl.device()), ("Sync", ctrl.sync()),
                      ("Calib", ctrl.calibration()), ("Measure", ctrl.measure()),
                      ("Settings", ctrl.settings()), ("Fish", ctrl.fish()),
                      ("Detectors", ctrl.detectors()), ("Data", ctrl.data()),
                      ("DbExplorer", ctrl.dbExplorer()), ("Sessions", ctrl.sessions()),
                      ("Annotator", ctrl.annotator()), ("ProTools", ctrl.proTools()),
                      ("Tracks", ctrl.tracks()), ("Pecks", ctrl.pecks()),
                      ("Storage", ctrl.storage())):
        ctx.setContextProperty(name, obj)
    logo = app_dir / "resources" / "logo_ird.png"
    ctx.setContextProperty("AppLogoUrl", QUrl.fromLocalFile(str(logo.resolve())))
    # IBM Plex livrée avec l'application, comme main.py : sans ce
    # chargement, la recette montrait la police système.
    am._load_bundled_fonts(app_dir / "resources" / "fonts")
    ctx.setContextProperty("AppSansFont", am._pick_font_family(
        ["IBM Plex Sans", "Segoe UI", "Arial"], "Segoe UI"))
    ctx.setContextProperty("AppMonoFont", am._pick_font_family(
        ["IBM Plex Mono", "Consolas", "Courier New"], "Consolas"))
    engine.load(QUrl.fromLocalFile(str((qml_root / "Main.qml").resolve())))
    if not engine.rootObjects():
        print("Échec du chargement QML", flush=True)
        return 1
    win = engine.rootObjects()[0]
    win.setProperty("visibility", 2)  # fenêtrée, pas maximisée
    win.setWidth(SIZES[0][0])
    win.setHeight(SIZES[0][1])
    win.setX(20)
    win.setY(20)
    screen = win.screen()
    print(f"Écran : {screen.geometry().width()}x{screen.geometry().height()} "
          f"(échelle {screen.devicePixelRatio()})", flush=True)

    log = Recette(out, args.phase)
    probe = Probe(win, out)
    steps = build_steps(app, ctrl, win, probe, log, args, data_root)
    run_steps(app, steps, log, args.keep_open)
    code = app.exec()
    (out / f"avertissements-qml-{args.phase}.txt").write_text(
        "\n".join(warnings) + "\n", encoding="utf-8")
    try:
        ctrl.measure().shutdown()
    except Exception:
        pass
    shutil.rmtree(qml_work, ignore_errors=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
