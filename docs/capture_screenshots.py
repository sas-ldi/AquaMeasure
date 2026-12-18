#!/usr/bin/env python3
"""Capture les écrans réels d'AquaMeasure pour la documentation.

Le script ouvre la vraie fenêtre (même ``Main.qml``, mêmes contrôleurs que
``main.py``) sur un dossier de données de démonstration, prépare chaque état
de la liste ``SHOTS`` d'``annotate_screenshots.py`` par les gestes de
l'interface, puis capture la fenêtre et relève la position de chaque élément
dans ``images/brut/geometry.json``.

Données : une vraie session, préparée à la main dans l'application, rangée
dans un dossier à part (jamais le dossier de travail) :

- une mire synchronisée et calibrée ;
- deux prises synchronisées, dont l'une porte au moins cinq poissons
  identifiés et mesurés ;
- sur un de ces poissons, des bouchées et un broutage suivi.

Les vidéos de la session doivent être accessibles. Les captures ajoutent au
dossier un type de comportement « Passage de raie » et deux sauvegardes.

Usage :
    python docs/capture_screenshots.py --data-root DOSSIER
    python docs/annotate_screenshots.py

Options :
    --only NOM...        refait seulement ces captures ;
    --width, --height    taille de la fenêtre (1600 × 900 par défaut).

La fenêtre s'affiche à l'écran, sans prendre le clavier ni la souris : le
lecteur vidéo natif ne décode qu'à l'écran.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_DIR = HERE.parent / "src" / "interface"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import main as am  # noqa: E402  (main.py de src/interface)

# Captures brutes et geometry.json. `annotate_screenshots.py` en tire les
# images annotées de `docs/images/`, celles que citent les manuels.
OUT_DIR = HERE / "images" / "brut"
WIN_W, WIN_H = 1600, 900
BILAN_H = 1600  # le bilan se lit en entier, jusqu'au tableau des poissons

# La session créée en 01 et remplie en 02, sur un dossier de données vide :
# le début de la sortie de démonstration.
NEW_SESSION = ("Rose Garden, matin", "Rose Garden", "2026-09-28")
CUSTOM_BEHAVIOR = "Passage de raie"
# Le poisson mesuré devant le lecteur en 05 : un poisson de la prise mesurée,
# pas encore enregistré. Image de la vidéo gauche, puis la tête (A) et la
# queue (B) sur chaque vue, en pixels de l'image ; la fiche est abandonnée
# après la capture.
DRAFT_FISH = {"frame": 2547, "la": (1564, 507), "lb": (1588, 549),
              "ra": (1195, 506), "rb": (1209, 548), "species": "Ctenochaetus striatus"}
READ_ZOOM = 4.0  # cadrage du poisson : assez près pour voir A et B, assez loin pour situer


def _configure_isolated_data(root: Path) -> None:
    """Déroute base, réglages et racine écrite vers ``root``."""
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    config = root / "storage.json"
    config.write_text(
        json.dumps({"data_root": str(root)}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.environ["AQUAMEASURE_STORAGE_CONFIG"] = str(config)
    os.environ["FISH_VISION_DB"] = str(root / "fish_annotations.db")
    os.environ["FISH_VISION_SETTINGS"] = str(root / "app_settings.json")


def _prepare_isolated_qml(work: Path) -> Path:
    """Copie le module QML source dans un dossier temporaire importable."""
    source = APP_DIR / "qml"
    qml_root = work / "qml"
    module = qml_root / "AquaMeasure"
    qml_root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source / "Main.qml", qml_root / "Main.qml")
    for subdir in ("components", "pages", "style"):
        shutil.copytree(source / subdir, module / subdir)

    from tools.gen_qmldir import write_qmldir

    write_qmldir(module)
    return qml_root


def _visual_items(win) -> list:
    """Tous les éléments affichés, délégués et fenêtres surgissantes compris.

    ``findChildren`` suit les parents des objets : il ne voit pas les
    délégués d'un Repeater ou d'une ListView (onglets, lignes, puces). La
    descente par ``childItems`` suit ce qui est dessiné et les trouve. Les
    deux listes sont réunies.
    """
    from PySide6.QtQuick import QQuickItem

    seen: dict[int, object] = {}
    stack = [win.contentItem()]
    while stack:
        item = stack.pop()
        if item is None or id(item) in seen:
            continue
        seen[id(item)] = item
        stack.extend(item.childItems())
    for item in win.findChildren(QQuickItem):
        seen.setdefault(id(item), item)
    return list(seen.values())


def _shown(item) -> bool:
    """Vrai si l'élément et tous ses parents sont visibles."""
    while item is not None:
        if not item.isVisible() or item.opacity() <= 0.01:
            return False
        item = item.parentItem()
    return True


def _collect_geometry(win) -> list[dict]:
    """Position à l'écran de chaque élément nommé ou porteur de texte.

    Les repères de ``annotate_screenshots.py`` désignent un élément par son
    nom d'objet QML (``name``) ou par son libellé (``text``, à défaut le texte
    d'invite d'un champ vide). Les relever dans la fenêtre qui vient d'être
    capturée rend les cadres exacts par construction.
    """
    from PySide6.QtCore import QPointF

    found: list[dict] = []
    for item in _visual_items(win):
        if not _shown(item):
            continue
        width, height = item.width(), item.height()
        if width < 8 or height < 8:
            continue
        meta = item.metaObject()
        text = ""
        for prop in ("text", "placeholderText"):
            if meta.indexOfProperty(prop) < 0:
                continue
            value = item.property(prop)
            if isinstance(value, str) and value.strip():
                text = value.strip()
                break
        name = item.objectName()
        if len(text) > 90:
            text = ""
        if not text and not name:
            continue
        top_left = item.mapToScene(QPointF(0.0, 0.0))
        # Le nom de classe QML (« GhostButton_QMLTYPE_42 ») dit s'il s'agit
        # d'un contrôle ou du simple libellé posé à l'intérieur.
        kind = meta.className().split("_QMLTYPE_")[0]
        found.append({
            "text": text, "name": name, "kind": kind,
            "x": round(top_left.x()), "y": round(top_left.y()),
            "w": round(width), "h": round(height),
        })
    return found


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-root", type=Path, required=True,
                        help="dossier de données de démonstration (jamais le vrai)")
    parser.add_argument("--only", nargs="+", help="noms de captures à refaire")
    parser.add_argument("--videos", nargs="+", type=Path,
                        help="vidéos déposées en 02 (mire et prises, gauche et droite) ; "
                             "par défaut, celles de la session de démonstration")
    parser.add_argument("--width", type=int, default=WIN_W)
    parser.add_argument("--height", type=int, default=WIN_H)
    parser.add_argument("--output-dir", type=Path, default=OUT_DIR)
    return parser.parse_args()


def main() -> int:  # noqa: C901 - un parcours, écrit dans l'ordre des captures
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _arguments()
    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    import tools.recette_retours_terrain as rr
    from annotate_screenshots import SHOTS

    data_root = args.data_root.resolve()
    rr._refuse_real_data(data_root)  # noqa: SLF001
    _configure_isolated_data(data_root)
    os.environ.pop("QT_QPA_PLATFORM", None)
    qml_work = Path(tempfile.mkdtemp(prefix="am-docs-qml-"))
    app_dir = am._setup_paths()  # noqa: SLF001
    qml_root = _prepare_isolated_qml(qml_work)

    from PySide6.QtCore import QMetaObject, QObject, QPointF, QRect, QSize, Qt, QTimer, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication

    from src.controllers.app_controller import AppController
    from src.imaging.frame_image_provider import FrameImageProvider

    QApplication.setOrganizationName("IRD")
    QApplication.setOrganizationDomain("ird.fr")
    QApplication.setApplicationName("AquaMeasure")
    app = QApplication(sys.argv[:1])
    QQuickStyle.setStyle("Basic")
    am._set_application_icon(app, APP_DIR)  # noqa: SLF001

    ctrl = AppController()
    images = FrameImageProvider()
    for owner in (ctrl.sync(), ctrl.calibration(), ctrl.measure()):
        owner.set_image_provider(images)
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(qml_root))
    engine.addImageProvider("frames", images)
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
    ctx.setContextProperty("AppLogoUrl", QUrl.fromLocalFile(
        str((app_dir / "resources" / "logo_ird.png").resolve())))
    am._load_bundled_fonts(app_dir / "resources" / "fonts")  # noqa: SLF001
    ctx.setContextProperty("AppSansFont", am._pick_font_family(  # noqa: SLF001
        ["IBM Plex Sans", "Segoe UI", "Arial"], "Segoe UI"))
    ctx.setContextProperty("AppMonoFont", am._pick_font_family(  # noqa: SLF001
        ["IBM Plex Mono", "Consolas", "Courier New"], "Consolas"))
    engine.load(QUrl.fromLocalFile(str((qml_root / "Main.qml").resolve())))
    if not engine.rootObjects():
        print("Échec du chargement QML", flush=True)
        return 1
    win = engine.rootObjects()[0]
    win.setProperty("visibility", 2)  # fenêtrée, taille fixe
    win.setWidth(args.width)
    win.setHeight(args.height)
    win.setX(20)
    win.setY(20)

    S, sync, calib, measure = ctrl.sessions(), ctrl.sync(), ctrl.calibration(), ctrl.measure()
    data, fish, settings, storage = ctrl.data(), ctrl.fish(), ctrl.settings(), ctrl.storage()
    probe = rr.Probe(win, out_dir)
    log = rr.Recette(Path(qml_work), "captures")
    geometry: dict[str, list[dict]] = {}
    old = out_dir / "geometry.json"
    if args.only and old.is_file():
        geometry.update(json.loads(old.read_text(encoding="utf-8")))
    wanted = set(args.only or [shot.name for shot in SHOTS])
    failures: list[str] = []
    state: dict = {}

    # ── Outils ───────────────────────────────────────────────────────────
    def key(k, mods=None, text=""):
        probe.key(k, mods, text)

    def takes() -> list[dict]:
        return [dict(t) for t in (S.selectedTakes or [])]

    def fish_take() -> dict:
        """La prise qui porte le plus de poissons : celle de la mesure."""
        rows = takes()
        return max(rows, key=lambda t: int(t.get("fishCount") or t.get("observationCount") or 0)) \
            if rows else {}

    def other_take() -> dict:
        main_take = fish_take()
        return next((t for t in takes() if t.get("pairId") != main_take.get("pairId")), main_take)

    def popups_close():
        for obj in win.findChildren(QObject):
            meta = obj.metaObject()
            if meta.indexOfProperty("opened") >= 0 and obj.property("opened") \
                    and meta.indexOfMethod("close()") >= 0:
                QMetaObject.invokeMethod(obj, "close")

    def notices_clear():
        """Referme les messages du bas : ils masquent la page capturée."""
        for obj in win.findChildren(QObject):
            if obj.metaObject().indexOfMethod("dismissAll()") >= 0:
                QMetaObject.invokeMethod(obj, "dismissAll")

    def rect_of(item) -> tuple[int, int, int, int]:
        p = item.mapToScene(QPointF(0, 0))
        return round(p.x()), round(p.y()), round(item.width()), round(item.height())

    def grab(name: str, crop=None) -> None:
        """Capture la fenêtre (ou une zone) et relève ses éléments."""
        if name not in wanted:
            return
        hover_away()
        win.grabWindow()
        app.processEvents()
        img = win.grabWindow()
        items = _collect_geometry(win)
        if crop is not None:
            x, y, w, h = crop
            x, y = max(0, x), max(0, y)
            w, h = min(w, img.width() - x), min(h, img.height() - y)
            img = img.copy(QRect(x, y, w, h))
            moved = []
            for e in items:
                if e["x"] + e["w"] <= x or e["y"] + e["h"] <= y or e["x"] >= x + w or e["y"] >= y + h:
                    continue
                moved.append(dict(e, x=e["x"] - x, y=e["y"] - y))
            items = moved
        path = out_dir / f"{name}.png"
        if img.isNull() or not img.save(str(path)):
            failures.append(name)
            print(f"  [!] Capture impossible : {path.name}", flush=True)
            return
        geometry[name] = items
        print(f"  -> {path.name} ({img.width()}x{img.height()}), {len(items)} éléments", flush=True)

    def grab_item(name: str, item, scale: float = 1.5):
        """Capture d'un seul élément, sans repère (guides de détail)."""
        if name not in wanted:
            return
        from PySide6.QtCore import QEventLoop
        if item is None or not item.isVisible():
            failures.append(name)
            print(f"  [!] Élément absent pour {name}", flush=True)
            return
        result = item.grabToImage(QSize(round(item.width() * scale), round(item.height() * scale)))
        loop = QEventLoop()
        result.ready.connect(loop.quit)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        path = out_dir / f"{name}.png"
        if result.image().isNull() or not result.saveToFile(str(path)):
            failures.append(name)
            print(f"  [!] Capture impossible : {path.name}", flush=True)
            return
        print(f"  -> {path.name} (détail {result.image().width()}x{result.image().height()})", flush=True)

    def by_title(title: str):
        return next((it for it in probe.tree() if it.isVisible()
                     and it.metaObject().indexOfProperty("title") >= 0
                     and it.property("title") == title), None)

    def scroll_to(item, margin: float = 24.0):
        """Amène ``item`` en haut de sa zone défilable."""
        parent = item.parentItem()
        while parent is not None:
            meta = parent.metaObject()
            if meta.indexOfProperty("contentY") >= 0 and meta.indexOfProperty("contentHeight") >= 0 \
                    and (parent.property("contentHeight") or 0) > parent.height():
                content = parent.property("contentItem") or parent
                y = item.mapToItem(content, QPointF(0, 0)).y()
                reach = max(0.0, parent.property("contentHeight") - parent.height())
                parent.setProperty("contentY", max(0.0, min(reach, y - margin)))
                return
            parent = parent.parentItem()

    def seek(frame: int):
        measure.seekFromLeftAbsFrame(int(frame))
        yield 300
        yield (lambda: int(measure.displayedFrameIndex) == int(measure.frameIndex)
               and not measure.scrubbing, 20000)
        yield 600

    def open_on(page: int, take: dict | None):
        """Ouvre la mire (``take`` vide) ou une prise sur une page."""
        if take:
            S.openTakeOnPage(take.get("pairId"), page)
        else:
            S.activateCalibration()
            ctrl.currentPage = page
        yield 1500
        if page == 2:
            yield (lambda: sync.videosReady and sync.leftFrameCount > 0, 120000)
        if page == 4:
            yield (lambda: int(measure.frameCount) > 0 and not data.busy, 120000)
            # Le référentiel des espèces (noms communs, genre, famille) se lit
            # en tâche de fond à l'entrée dans Mesure : l'attendre.
            yield (lambda: bool(getattr(data, "_taxon_index", None))
                   and getattr(data, "_taxonomy_job", None) is None, 180000)
            yield 1000
        yield 2500

    def demo_session():
        """Choisit la session de démonstration : celle qui a des poissons."""
        S.refresh()
        yield 800
        if int(S.sessionCount) == 0:
            return
        best, best_n = 0, -1
        for row in range(int(S.sessionCount)):
            S.selectSession(row)
            n = sum(int(t.get("fishCount") or t.get("observationCount") or 0) for t in takes())
            if n > best_n:
                best, best_n = row, n
        S.selectSession(best)
        yield 1200

    def session_tab(report: bool):
        page_item = next((it for it in probe.tree() if it.metaObject().indexOfProperty("showReport") >= 0), None)
        if page_item is not None:
            page_item.setProperty("showReport", report)
        yield 1500

    def fish_rows():
        return probe.items("denseRegistryRow")

    def row_text(row) -> str:
        return " ".join(str(d.property("text")) for d in _descend(row)
                        if d.metaObject().indexOfProperty("text") >= 0)

    def row_length(row) -> float:
        import re
        found = re.search(r"(\d+(?:,\d+)?) mm", row_text(row))
        return float(found.group(1).replace(",", ".")) if found else 0.0

    def open_fish(with_events: bool):
        """Ouvre le poisson suivi (``with_events``) ou le plus grand des autres."""
        rows = fish_rows()
        followed = [r for r in rows if "Broutage" in row_text(r)]
        others = [r for r in rows if r not in followed]
        pool = followed if with_events else others
        if not pool:
            return False
        probe.click(max(pool, key=row_length))
        return True

    def frame_fish():
        """Z : cadre le poisson choisi sur les deux vues (la fonction de la touche)."""
        page = next((it for it in probe.tree()
                     if it.metaObject().indexOfMethod("zoomToChosenFish()") >= 0), None)
        if page is not None:
            QMetaObject.invokeMethod(page, "zoomToChosenFish")

    def views():
        return [v for v in (probe.item("leftStereoView"), probe.item("rightStereoView")) if v is not None]

    def moderate_zoom():
        """Ramène le cadrage du poisson à READ_ZOOM, autour du même centre."""
        for _ in range(12):
            left = probe.item("leftStereoView")
            if left is None or float(left.property("viewZoom")) <= READ_ZOOM:
                break
            QMetaObject.invokeMethod(left, "zoomOut")
            app.processEvents()

    def img_pt(view, x, y):
        from PySide6.QtCore import QPoint
        scale = float(view.property("_viewScale"))
        p = view.mapToScene(QPointF(float(view.property("_contentOx")) + x * scale,
                                    float(view.property("_contentOy")) + y * scale))
        return QPoint(round(p.x()), round(p.y()))

    def drag(p1, p2):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        probe.focus_window()
        QTest.mousePress(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
        for i in range(1, 13):
            QTest.mouseMove(win, QPoint(round(p1.x() + (p2.x() - p1.x()) * i / 12),
                                        round(p1.y() + (p2.y() - p1.y()) * i / 12)))
        QTest.mouseRelease(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p2)

    def hover_away():
        """Pointeur sur une zone neutre de la barre du haut : ni loupe ni bulle."""
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        QTest.mouseMove(win, QPoint(round(win.width() * 0.8), 24))
        app.processEvents()

    def video_paths() -> list[str]:
        """Les vidéos de la mire et des prises de la session ouverte."""
        rows = [dict(S.selectedCalibration or {})] + takes()
        right_dir = next((r.get("rightFolder") for r in rows if r.get("rightFolder")), "")
        paths = []
        for r in rows:
            left_dir = r.get("leftFolder") or r.get("folder") or ""
            for folder, name in ((left_dir, r.get("leftName")),
                                 (r.get("rightFolder") or right_dir, r.get("rightName"))):
                if folder and name:
                    paths.append(str(Path(folder) / name))
        return paths

    def _descend(item):
        stack = [item]
        while stack:
            cur = stack.pop()
            yield cur
            stack.extend(cur.childItems())

    # ── Le parcours, dans l'ordre des captures ────────────────────────────
    def s_start():
        yield 3500
        notices_clear()
        yield from demo_session()
        print(f"Session : {S.selectedName} ; prises : "
              f"{[(t.get('label'), t.get('statusLabel')) for t in takes()]}", flush=True)

    def s_01_session():
        ctrl.currentPage = 7
        yield 1500
        probe.click(probe.item("newSessionButton"))
        yield 900
        name, site, day = NEW_SESSION
        for placeholder, value in (("ex. Passe de Toliara - matin", name),
                                   ("ex. Récif Nord", site), ("2026-08-20", day)):
            field = next(iter(probe.by_property("placeholderText", placeholder)), None)
            if field is None:
                print(f"  [!] Champ absent : {placeholder}", flush=True)
                continue
            probe.click(field)
            yield 150
            probe.select_all_and_type(value)
            yield 150
        yield 600
        grab("01-session")
        # Entrée crée la session : la fenêtre Importer se montre sur elle,
        # vide, comme au début d'une sortie. Elle est supprimée ensuite.
        # Ces deux captures se prennent sur un dossier de données vide.
        state["videos"] = [str(v) for v in args.videos] if args.videos else video_paths()
        key(Qt.Key.Key_Return)
        yield 2000
        popups_close()
        yield 400

    def s_01b_session_ouverte():
        ctrl.currentPage = 7
        yield from demo_session()
        yield from session_tab(False)
        notices_clear()
        yield 800
        grab("01b-session-ouverte")

    def s_02_importer():
        # Les vidéos de la sortie déposées sur la nouvelle session : la
        # fenêtre Importer forme les paires et propose la mire. Rien n'est
        # importé ; la session de l'exemple est ensuite supprimée.
        ctrl.currentPage = 7
        yield 800
        temp = S.selectedName == NEW_SESSION[0] and not takes()
        paths = state.get("videos") or []
        if temp and paths:
            S.requestImportFiles([QUrl.fromLocalFile(p) for p in paths])
            yield 1500
            yield (lambda: str((probe.item("importMireBannerText") or win).property("text") or "")
                   .startswith("Proposée"), 60000)
            yield 1500
        else:
            print(f"  [!] Pas de session vide ({S.selectedName}) ou pas de vidéos", flush=True)
        grab("02-importer")
        key(Qt.Key.Key_Escape)
        yield 800
        popups_close()
        yield 400
        if temp and not takes():
            S.deleteSelectedSession()
            yield 1500

    def s_02b_barre():
        yield from open_on(4, other_take())
        notices_clear()
        yield 500
        grab("02b-barre-session")

    def s_03a_avant():
        # La mire d'une session neuve, juste importée, avant la détection :
        # « Détecter le flash » est le bouton de l'étape. Une vidéo n'entre
        # que dans une session : à prendre à part, sur un dossier de données
        # vide, avec --videos (les six vidéos de la sortie).
        if "03a-synchro-avant" not in wanted:
            return
        paths = [str(v) for v in args.videos] if args.videos else video_paths()
        ctrl.currentPage = 7
        yield 800
        S.formName, S.formSite, S.formDate = NEW_SESSION
        S.createSession()
        yield 2000
        popups_close()
        yield 400
        # Toutes les vidéos de la sortie : la fenêtre Importer forme les
        # paires et propose la mire, comme en 02.
        S.requestImportFiles([QUrl.fromLocalFile(p) for p in paths])
        yield 1500
        yield (lambda: str((probe.item("importMireBannerText") or win).property("text") or "")
               .startswith("Proposée"), 300000)
        yield 1000
        probe.click(probe.item("addTakesConfirmButton"))
        yield (lambda: len(takes()) >= 1 and bool(dict(S.selectedCalibration or {}).get("hasVideos"))
               and not S.busy, 600000)
        yield 2000
        S.runNextStep()
        yield 1500
        if int(ctrl.currentPage) != 2:
            ctrl.currentPage = 2
        yield (lambda: sync.videosReady and sync.leftFrameCount > 0 and sync.rightFrameCount > 0, 120000)
        yield 3000
        notices_clear()
        yield 600
        print(f"  synchro avant détection : étape {int(sync.step)}", flush=True)
        grab("03a-synchro-avant")

    def s_03_synchro():
        yield from open_on(2, None)
        notices_clear()
        yield 1500
        grab("03-synchronisation")

    def s_03b_a_verifier():
        if "03b-synchro-a-verifier" not in wanted:
            return
        # Une prise dont le flash est à vérifier : l'éclair est cherché dans
        # un cadre posé sur le flash, la première proposition attend.
        yield from open_on(2, other_take())
        sync.frameFlash()
        yield 300
        sync.setLeftRoi(0.92, 0.54, 0.065, 0.11)
        yield 200
        sync.setRightRoi(0.02, 0.56, 0.08, 0.12)
        yield 600
        yield (lambda: not sync.busy, 900000)
        yield 2000
        notices_clear()
        yield 400
        if not sync.flashNeedsCheck:
            print(f"  [!] Flash sans doute : étape {int(sync.step)}, état {sync.flashState}", flush=True)
        grab("03b-synchro-a-verifier")

    def s_04_calibration():
        yield from open_on(3, None)
        notices_clear()
        yield 1500
        grab("04-calibration")

    def s_04b_mire():
        if "04b-mire" not in wanted:
            return
        ctrl.currentPage = 3
        yield 1000
        QMetaObject.invokeMethod(win, "openCharucoSettingsDialog")
        yield 1500
        grab("04b-mire")
        key(Qt.Key.Key_Escape)
        yield 600
        popups_close()
        yield 400

    def s_04c_parametres():
        if "04c-parametres-calibration" not in wanted:
            return
        ctrl.currentPage = 3
        yield 800
        QMetaObject.invokeMethod(win, "openCalibScanSettingsDialog")
        yield 1500
        grab("04c-parametres-calibration")
        key(Qt.Key.Key_Escape)
        yield 600
        popups_close()
        yield 400

    def s_05_mesure():
        # Un poisson en cours de mesure, rien n'est enregistré : cadre tracé,
        # espèce choisie (05), puis Mesurer et A et B ajustés (05b).
        yield from open_on(4, fish_take())
        notices_clear()
        m = DRAFT_FISH
        yield from seek(m["frame"])
        left = probe.item("leftStereoView")
        xs, ys = (m["la"][0], m["lb"][0]), (m["la"][1], m["lb"][1])
        drag(img_pt(left, min(xs) - 14, min(ys) - 16), img_pt(left, max(xs) + 14, max(ys) + 16))
        yield 400
        yield (lambda: bool(data.draftActive), 8000)
        yield (lambda: data.draftFishialState != "running", 90000)
        yield 600
        shortcut = probe.obj("focusSpeciesShortcut")
        if shortcut is not None:
            QMetaObject.invokeMethod(shortcut, "activated")
            yield 400
        probe.select_all_and_type(m["species"])
        yield 1200
        field = probe.item("speciesTaxonField")
        if field is not None and int(field.property("suggestionCount") or 0) != 1:
            key(Qt.Key.Key_Down)
            yield 200
        key(Qt.Key.Key_Return)
        yield 900
        frame_fish()
        yield 300
        moderate_zoom()
        yield 1500
        print(f"  fiche : {bool(data.draftActive)}, espèce {data.editSpecies}", flush=True)
        grab("05-mesure")
        measure_button = probe.item("measureSelectedBoxButton")
        if measure_button is not None:
            probe.click(measure_button)
            yield 2500
            yield (lambda: not fish.busy, 30000)
        measure.clearPoints()
        yield 200
        measure.placePoint(True, *m["la"])
        measure.placePoint(True, *m["lb"])
        measure.placePoint(False, *m["ra"])
        measure.placePoint(False, *m["rb"])
        yield 1500
        print(f"  mesure : {float(measure.distanceMm):.1f} mm", flush=True)
        rail = probe.item("measureFicheRail")
        if rail is not None:
            x, y, w, h = rect_of(rail)
            grab("05b-fiche", (x - 8, y - 8, w + 16, min(h + 16, 470)))
        # La fiche est abandonnée : la session de démonstration ne change pas.
        data.abandonFiche()
        yield 1500
        if data.draftActive:
            print("  [!] La fiche du poisson de démonstration reste ouverte", flush=True)

    def s_06_comportement():
        yield from open_on(4, fish_take())
        if not open_fish(True):
            print("  [!] Poisson aux événements introuvable", flush=True)
        yield 2500
        yield (lambda: not data.busy, 20000)
        events = [dict(e) for e in (data.selectedFishEvents or [])]
        if events:
            # Au début du broutage : le poisson a son cadre, la frise montre
            # la durée suivie et les bouchées qui la suivent.
            yield from seek(min(int(e.get("frameStart", 0)) for e in events))
        frame_fish()
        yield 300
        moderate_zoom()
        yield 1500
        notices_clear()
        yield 1200
        grab("06-comportement")

    def s_06b_registre():
        yield from open_on(4, fish_take())
        heads = probe.items("denseRegistryHead")
        length_head = next((h for h in heads if "ongueur" in " ".join(
            str(d.property("text")) for d in _descend(h)
            if d.metaObject().indexOfProperty("text") >= 0)), None)
        if length_head is not None:
            probe.click(length_head)
            yield 900
        rows = fish_rows()
        if rows:
            probe.click(rows[0])
            yield 1800
            probe.click(fish_rows()[0], Qt.MouseButton.RightButton)
            yield 900
        dock = probe.item("measureDockRegistry")
        crop = None
        if dock is not None:
            x, y, w, h = rect_of(dock)
            crop = (x, y - 8, w, h + 8)
        grab("06b-registre", crop)
        key(Qt.Key.Key_Escape)
        yield 500
        popups_close()
        # Retour à l'ordre d'origine : deux clics de plus sur le titre.
        if length_head is not None:
            probe.click(length_head)
            yield 500
            probe.click(length_head)
            yield 500

    def s_07_export():
        # L'export des tableaux fait, sa fenêtre de fin refermée : la page
        # garde le résultat, son dossier et « Ouvrir le dossier ».
        ctrl.currentPage = 5
        yield 1500
        data.subTab = 0
        yield 2000
        pro = ctrl.proTools()
        button = probe.item("sessionExportButton")
        if button is not None and str(pro.sessionExportFormat) == "csv":
            probe.click(button)
            yield 1500
            yield (lambda: not pro.busy, 600000)
            yield 2000
            popups_close()
            yield 800
        else:
            print(f"  [!] Export non lancé (format {pro.sessionExportFormat})", flush=True)
        selector = probe.item("sessionExportFormatSelector")
        if selector is not None:
            scroll_to(selector, 70)
        yield 1000
        notices_clear()
        print(f"  export : {dict(pro.lastExport).get('status')} -> {dict(pro.lastExport).get('directory')}",
              flush=True)
        grab("07-export")

    def s_08_bilan():
        ctrl.currentPage = 7
        yield from demo_session()
        yield from session_tab(True)
        # Le bilan entier, du haut au tableau des poissons : fenêtre plus haute.
        win.setHeight(BILAN_H)
        yield 2500
        notices_clear()
        grab("08-bilan")
        win.setHeight(args.height)
        yield 1000
        yield from session_tab(False)

    def s_09_comportements():
        ctrl.currentPage = 8
        yield 2000
        types = [str(dict(t).get("label")) for t in (data.pointEventTypes or [])]
        field = probe.item("behaviorNameField")
        if CUSTOM_BEHAVIOR not in types and field is not None:
            scroll_to(field, 200)
            yield 600
            probe.click(field)
            yield 200
            probe.select_all_and_type(CUSTOM_BEHAVIOR)
            yield 300
            probe.click(probe.item("addBehaviorButton"))
            yield 1500
        card = by_title("Comportements")
        crop = None
        if card is not None:
            scroll_to(card, 16)
            yield 1200
            x, y, w, h = rect_of(card)
            crop = (x - 16, y - 16, w + 32, h + 32)
        yield 600
        notices_clear()
        grab("09-comportements", crop)

    def s_09b_sauvegardes():
        ctrl.currentPage = 8
        yield 1200
        count = len(list(storage.backups or [])) if hasattr(storage, "backups") else 0
        for _ in range(max(0, 2 - count)):
            storage.backupNow()
            yield 2500
        card = by_title("Sauvegardes")
        crop = None
        if card is not None:
            scroll_to(card, 16)
            yield 1200
            x, y, w, h = rect_of(card)
            crop = (x - 16, y - 16, w + 32, h + 32)
        yield 600
        notices_clear()
        grab("09b-sauvegardes", crop)

    def s_11_modeles():
        QMetaObject.invokeMethod(win, "openDetectorManager")
        yield 2000
        popup = next((it for it in win.findChildren(QQuickItem)
                      if "PopupItem" in it.metaObject().className()
                      and it.isVisible() and it.width() > 200), None)
        grab_item("11-modeles-detection-detail", popup)
        for obj in win.findChildren(QObject):
            if obj.metaObject().className().startswith("DetectorManagerDialog"):
                obj.setProperty("tab", 2)
        yield 1500
        grab_item("11b-ajout-modeles-detail", by_title("Ajouter des poids depuis le disque") or popup)
        popups_close()
        yield 600

    def s_fishial():
        ctrl.currentPage = 5
        yield 1500
        data.subTab = 1
        yield 3000
        grab_item("06c2-exports-galerie-detail", by_title("Bibliothèque Fishial locale"))
        transfer = by_title("Passer sur un autre PC")
        if transfer is not None:
            scroll_to(transfer, 16)
            yield 800
        grab_item("06d-fishial-transfert", transfer)

    def s_end():
        (out_dir / "geometry.json").write_text(
            json.dumps(geometry, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (out_dir / "capture-report.json").write_text(json.dumps({
            "captured_at": datetime.now().isoformat(timespec="seconds"),
            "session": S.selectedName, "window": [args.width, args.height],
            "captures": sorted(geometry), "failed": failures,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Captures : {len(geometry)} relevées, échecs : {failures or 'aucun'}", flush=True)
        yield 200

    steps = [
        (s_start, None),
        (s_01_session, ("01-session", "02-importer")),
        (s_02_importer, "02-importer"),
        (s_01b_session_ouverte, "01b-session-ouverte"),
        (s_02b_barre, "02b-barre-session"),
        (s_03_synchro, "03-synchronisation"),
        (s_04_calibration, "04-calibration"),
        (s_04b_mire, "04b-mire"),
        (s_04c_parametres, "04c-parametres-calibration"),
        (s_05_mesure, ("05-mesure", "05b-fiche")),
        (s_06_comportement, "06-comportement"),
        (s_06b_registre, "06b-registre"),
        (s_07_export, "07-export"),
        (s_08_bilan, "08-bilan"),
        (s_09_comportements, "09-comportements"),
        (s_09b_sauvegardes, "09b-sauvegardes"),
        (s_11_modeles, ("11-modeles-detection-detail", "11b-ajout-modeles-detail")),
        (s_fishial, ("06c2-exports-galerie-detail", "06d-fishial-transfert")),
        # Le flash à vérifier en dernier : il relance une détection sur une prise.
        (s_03b_a_verifier, "03b-synchro-a-verifier"),
        # La mire d'une session neuve : ajoute une session, à prendre à part.
        (s_03a_avant, "03a-synchro-avant"),
        (s_end, None),
    ]
    chosen = []
    for fn, names in steps:
        names = (names,) if isinstance(names, str) else names
        if names is None or wanted.intersection(names):
            chosen.append(fn)
    rr.run_steps(app, chosen, log, False)
    code = app.exec()
    try:
        measure.shutdown()
    except Exception:  # noqa: BLE001 - fermeture au mieux
        pass
    shutil.rmtree(qml_work, ignore_errors=True)
    return 1 if failures else code


if __name__ == "__main__":
    raise SystemExit(main())
