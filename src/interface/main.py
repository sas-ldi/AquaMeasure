#!/usr/bin/env python3
"""Point d'entree AquaMeasure PySide6 + QML."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# L'application utilise son runtime testé ; une inférence n'installe rien.
os.environ["YOLO_AUTOINSTALL"] = "false"


def _setup_paths() -> Path:
    if getattr(sys, "frozen", False):
        # Une distribution PyInstaller se compose de deux emplacements :
        # le dossier portable, a cote de l'exe, pour les donnees durables ;
        # et le bundle (_MEIPASS), pour les ressources internes.
        repo = Path(sys.executable).resolve().parent
        bundle = Path(getattr(sys, "_MEIPASS", repo)).resolve()
        app_candidates = (
            bundle / "interface",
            repo / "interface",
            bundle,
        )
        here = next(
            (candidate for candidate in app_candidates if (candidate / "qml").is_dir()),
            bundle / "interface",
        )
        fv_candidates = (repo / "annotations", bundle / "annotations")
        fv_roots = [candidate for candidate in fv_candidates if candidate.is_dir()]
    else:
        here = Path(__file__).resolve().parent
        repo = here.parent
        fv_roots = [repo / "annotations"]

    # Namespace 'src' partagé : interface/src + annotations/src (annodb).
    # Sans cela, fish_annotate.is_available() échoue après import des contrôleurs PySide.
    import types

    if "src" not in sys.modules:
        src_pkg = types.ModuleType("src")
        src_pkg.__path__ = [
            str(path)
            for path in (
                here / "src",
                *(fv_root / "src" for fv_root in fv_roots),
            )
            if path.is_dir()
        ]
        sys.modules["src"] = src_pkg

    if str(here) not in sys.path:
        sys.path.insert(0, str(here))
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    for fv_root in fv_roots:
        if str(fv_root) not in sys.path:
            sys.path.insert(0, str(fv_root))
    # Noté avant le changement de dossier : « Redémarrer maintenant »
    # relance avec les mêmes arguments, relatifs à ce dossier-là.
    os.environ.setdefault("AQUAMEASURE_LAUNCH_CWD", os.getcwd())
    os.chdir(repo)
    return here


def _prepare_data() -> None:
    """Avant toute ouverture de la base : restauration programmée, puis copie
    « avant mise à jour » si la version a changé (`annodb/backup.py`).

    Rien ici ne doit empêcher le démarrage : les erreurs deviennent des
    messages, relus par la page Paramètres et affichés au lancement.
    """
    try:
        from src.annodb import backup

        backup.prepare_startup()
    except Exception as exc:  # noqa: BLE001 - le démarrage passe avant tout
        print(f"Préparation des données impossible : {exc}", flush=True)


def _startup_blocking_message() -> str:
    """Texte qui interdit d'ouvrir la base (`backup.blocking_message`), ou ""."""
    try:
        from src.annodb import backup

        return str(backup.blocking_message() or "")
    except Exception as exc:  # noqa: BLE001 - le démarrage passe avant tout
        print(f"Contrôle des données impossible : {exc}", flush=True)
        return ""


def _show_startup_notice(app_ctrl) -> None:
    """Dit au lancement ce qui s'est passé avant l'ouverture de la base
    (restauration réussie ou non, copie avant mise à jour impossible) et
    avertit si le disque des données est presque plein ou synchronisé.

    Par le même canal que les autres messages (bas de la fenêtre), une fois
    la fenêtre posée : une boîte modale au lancement bloquait l'écran."""
    from PySide6.QtCore import QTimer

    storage = app_ctrl.storage()
    messages = []
    if storage.startupNotice:
        kind = "error" if storage.startupNoticeLevel == "error" else "success"
        messages.append((kind, storage.startupNotice))
    if storage.diskWarning:
        messages.append(("warning", storage.diskWarning))
    if storage.syncWarning:
        messages.append(("warning", storage.syncWarning))

    def show() -> None:
        # Messages de la fenêtre, pas d'une page : ils restent au
        # changement de page, jusqu'à ce qu'on les ferme.
        for kind, text in messages:
            app_ctrl.notifyWindow(kind, text)

    if messages:
        QTimer.singleShot(800, show)


def _sync_tree(src: Path, dst: Path) -> None:
    """Recopie src -> dst en supprimant les fichiers dont la source a disparu.

    Sans la purge, un composant retiré de qml/ survivait indéfiniment dans le
    module généré : le projet compilait grâce à un fichier fantôme absent de la
    source (cas vécu avec PrimaryButton.qml).
    """
    import shutil

    if not src.is_dir():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        s, d = item, dst / item.name
        if item.is_dir():
            _sync_tree(s, d)
        else:
            shutil.copy2(s, d)

    for item in dst.iterdir():
        if item.name == "qmldir":
            continue
        counterpart = src / item.name
        if counterpart.exists():
            continue
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)


# Relance pendant une fermeture : celle-ci attend au plus 15 s ses calculs,
# plus la sauvegarde de fermeture (30 s au plus, `CLOSE_BACKUP_TIMEOUT_S`).
OPEN_WAIT_S = 45
OPEN_GRACE_S = 5
# Style Qt Quick Controls de l'application. Il se fige au premier moteur QML
# qui importe QtQuick.Controls : à poser avant (les essais aussi).
QUICK_CONTROLS_STYLE = "Basic"
# Version de l'application : la même que l'installateur
# (packaging/windows-version.txt, packaging/AquaMeasure-installer.iss).
APP_VERSION = "2026.12.18"
# Écran de démarrage : le dessin de l'ouverture d'une prise (OpeningScreen.qml,
# ProgressLine.qml), en pixels logiques. La barre est figée : le chargement
# occupe le fil de l'interface, rien n'y bouge avant la fenêtre.
SPLASH_SIZE = (480, 300)
SPLASH_LOGO_H = 64
SPLASH_COLUMN_W = 360
SPLASH_BAR_H = 6
SPLASH_BAR_SHARE = 0.3
SPLASH_TEXT = "Démarrage d'AquaMeasure"


def _theme_tokens(qml_root: Path) -> dict:
    """Couleurs et espacements de `style/Theme.qml`, lus dans le fichier :
    l'écran de démarrage précède le moteur QML et garde le même thème."""
    import re

    text = (qml_root / "style" / "Theme.qml").read_text(encoding="utf-8")
    tokens = {name: value for name, value in re.findall(
        r'readonly property color (\w+):\s*"(#[0-9a-fA-F]{6})"', text)}
    tokens.update({name: int(value) for name, value in re.findall(
        r"readonly property int (\w+):\s*(\d+)\b", text)})
    # Tailles de texte à l'échelle 1 (`sz(14)`) : celle d'une fenêtre neuve.
    tokens.update({name: int(value) for name, value in re.findall(
        r"readonly property int (\w+):\s*sz\((\d+)\)", text)})
    return tokens


def _show_splash(app, app_dir: Path, qml_root: Path, font_family: str):
    """Écran de démarrage, montré dès le lancement : fond uni, logo de l'IRD
    centré, une phrase et la ligne d'attente, comme à l'ouverture d'une prise.
    Rien ne doit l'empêcher de démarrer : None en cas de souci."""
    try:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPixmap
        from PySide6.QtWidgets import QSplashScreen

        theme = _theme_tokens(qml_root)
        screen = app.primaryScreen()
        ratio = screen.devicePixelRatio() if screen is not None else 1.0
        w, h = SPLASH_SIZE
        pixmap = QPixmap(round(w * ratio), round(h * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(QColor(theme["bg"]))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(QColor(theme["border2"]))
        painter.drawRect(QRectF(0.5, 0.5, w - 1, h - 1))
        gap, line_gap = theme["s5"], theme["s1"]
        font = QFont(font_family)
        font.setPixelSize(theme["fzMd"])
        text_h = QFontMetrics(font).height()
        logo = QPixmap(str(app_dir / "resources" / "logo_ird.png"))
        logo_w = SPLASH_LOGO_H * logo.width() / max(1, logo.height()) if not logo.isNull() else 0
        block_h = (SPLASH_LOGO_H + gap if logo_w else 0) + text_h + line_gap + SPLASH_BAR_H
        top = (h - block_h) / 2
        if logo_w:
            painter.drawPixmap(QRectF((w - logo_w) / 2, top, logo_w, SPLASH_LOGO_H), logo,
                               QRectF(logo.rect()))
            top += SPLASH_LOGO_H + gap
        left = (w - SPLASH_COLUMN_W) / 2
        painter.setFont(font)
        painter.setPen(QColor(theme["text"]))
        painter.drawText(QRectF(left, top, SPLASH_COLUMN_W, text_h),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), SPLASH_TEXT)
        top += text_h + line_gap
        radius = SPLASH_BAR_H / 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme["border2"]))
        painter.drawRoundedRect(QRectF(left, top, SPLASH_COLUMN_W, SPLASH_BAR_H), radius, radius)
        painter.setBrush(QColor(theme["accent"]))
        painter.drawRoundedRect(QRectF(left, top, SPLASH_COLUMN_W * SPLASH_BAR_SHARE, SPLASH_BAR_H),
                                radius, radius)
        painter.end()
        splash = QSplashScreen(pixmap)
        splash.setObjectName("startupSplash")
        splash.show()
        app.processEvents()
        return splash
    except Exception as exc:  # noqa: BLE001 - un écran d'attente ne bloque jamais le lancement
        print(f"[!] Écran de démarrage : {exc}", flush=True)
        return None


def _acquire_instance(qml_root: Path):
    """Verrou de la base, ou None (message déjà dit) si une autre instance la tient."""
    import time

    from PySide6.QtCore import QEventLoop, QThread
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtWidgets import QApplication, QMessageBox

    from src.util.instance_lock import InstanceLock, NoLock, closing_path_for

    try:
        instance = InstanceLock()
    except OSError as exc:
        print(f"Verrou des données impossible : {exc}", flush=True)
        return NoLock()
    app = QApplication.instance()
    # « Redémarrer » (Paramètres) lance la nouvelle instance juste avant de
    # fermer l'ancienne : on lui laisse le temps de dire qu'elle se ferme.
    grace = time.monotonic() + OPEN_GRACE_S
    while time.monotonic() < grace:
        if instance.try_lock():
            closing_path_for(instance.path).unlink(missing_ok=True)
            return instance
        if instance.owner_closing():
            break
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        QThread.msleep(50)
    if instance.owner_closing():
        from src.backend import model_threads

        engine = QQmlApplicationEngine()
        engine.addImportPath(str(qml_root))
        notice = model_threads.make_notice(engine, OPEN_WAIT_S)
        if notice is not None:
            notice.setProperty("heading", "AquaMeasure termine sa fermeture précédente…")
            notice.setProperty("detail", "La fenêtre s'ouvre dès qu'elle est finie.")
            notice.setProperty("visible", True)
        acquired = False
        started = time.monotonic()
        deadline = started + OPEN_WAIT_S
        while time.monotonic() < deadline:
            if notice is not None:
                notice.setProperty("elapsedMs", (time.monotonic() - started) * 1000.0)
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
            if instance.try_lock(50):
                acquired = True
                break
        if notice is not None:
            notice.setProperty("visible", False)
            notice.deleteLater()
        if acquired:
            closing_path_for(instance.path).unlink(missing_ok=True)
            return instance
    QMessageBox.information(
        None, "AquaMeasure",
        "AquaMeasure est déjà ouvert sur ces données : utilisez la fenêtre déjà ouverte.",
    )
    return None


def _prepare_qml_module(app_dir: Path) -> Path:
    qml_root = app_dir / "qml"
    module_dir = qml_root / "AquaMeasure"
    for sub in ("components", "pages", "style"):
        src = qml_root / sub
        dst = module_dir / sub
        _sync_tree(src, dst)
    from tools.gen_qmldir import write_qmldir

    write_qmldir(module_dir)
    _warm_image_plugins()
    return qml_root


def _warm_image_plugins() -> None:
    """Recense les greffons d'image sur le fil principal, avant le QML.

    Les icônes de l'interface sont des SVG en ligne. Quand la toute première
    image d'un processus est un SVG décodé par plusieurs fils du moteur QML
    à la fois, le recensement des greffons pouvait se faire sans le greffon
    SVG : toutes les icônes restaient alors vides (« Unsupported image
    format »). Le recensement est fait une fois, ici, dès qu'une
    application Qt existe.
    """
    from PySide6.QtGui import QGuiApplication, QImageReader

    if QGuiApplication.instance() is not None:
        QImageReader.supportedImageFormats()


def _load_bundled_fonts(fonts_dir: Path) -> None:
    """Charge IBM Plex livrée avec l'application (licence OFL, resources/fonts).

    Le thème est dessiné pour IBM Plex, mais elle n'est installée sur aucun
    poste du terrain : sans ce chargement, l'interface retombait sur la
    police système. Des TTF : à l'écran, le moteur de polices de Windows
    refuse le WOFF (seul le rendu hors écran l'acceptait).
    """
    from PySide6.QtGui import QFont, QFontDatabase

    if not fonts_dir.is_dir():
        return
    for path in sorted(fonts_dir.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))
    # IBM Plex n'a ni ✓, ni ●, ni ▾ : sans relais déclaré, Windows les
    # dessinait en carrés vides (listes déroulantes) ou en « V » (coche).
    # Les polices système de Windows prennent ces signes à leur compte.
    QFont.insertSubstitutions("IBM Plex Sans", ["Segoe UI", "Segoe UI Symbol"])
    QFont.insertSubstitutions("IBM Plex Mono", ["Consolas", "Segoe UI Symbol"])


def _pick_font_family(candidates: list[str], fallback: str) -> str:
    from PySide6.QtGui import QFontDatabase

    installed = set(QFontDatabase.families())
    for name in candidates:
        if name in installed:
            return name
    return fallback


def _set_application_icon(app, app_dir: Path) -> None:
    """Même logo IRD pour les fenêtres Qt et leur groupe dans la barre Windows."""
    from PySide6.QtGui import QIcon

    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("IRD.AquaMeasure")
    app.setWindowIcon(QIcon(str(app_dir / "resources" / "aquameasure.ico")))


def _run_cpu_tracking_self_test(output_path: Path) -> int:
    """Exerce le vrai modèle + ByteTrack depuis la distribution compilée.

    Ce point d'entrée est réservé au contrôle de livraison. Il écrit toujours
    un rapport JSON, y compris si un import ou une inférence échoue, car
    l'exécutable Windows n'a volontairement pas de console.
    """
    import json
    import time
    import traceback

    started = time.perf_counter()
    report: dict[str, object] = {"ok": False}
    try:
        import numpy as np
        import torch
        import ultralytics
        from ultralytics import YOLO

        import fish_detectors as fd

        registry = fd.registry()
        detector_id = "aquameasure-public"
        status = registry.status(detector_id)
        if status is None or not status.usable:
            reason = status.reason() if status is not None else "modèle absent"
            raise RuntimeError(f"{detector_id} indisponible : {reason}")
        weights = registry.weights_path(detector_id)
        if weights is None:
            raise RuntimeError("poids .pt de tracking introuvables")

        model = YOLO(str(weights))
        frame = np.zeros((320, 320, 3), dtype=np.uint8)
        results = model.track(
            frame,
            persist=True,
            tracker="bytetrack.yaml",
            conf=0.25,
            imgsz=320,
            verbose=False,
            device="cpu",
        )
        device = str(next(model.model.parameters()).device)
        cuda_build = torch.version.cuda
        cuda_available = bool(torch.cuda.is_available())
        if cuda_build is not None or cuda_available or device != "cpu":
            raise RuntimeError(
                f"runtime non CPU : build={cuda_build}, disponible={cuda_available}, device={device}"
            )

        report.update({
            "ok": True,
            "torch_version": torch.__version__,
            "torch_cuda_build": cuda_build,
            "torch_cuda_available": cuda_available,
            "ultralytics_version": ultralytics.__version__,
            "tracker": "bytetrack.yaml",
            "model_id": detector_id,
            "model_weights": str(weights),
            "device": device,
            "result_count": len(results or ()),
        })
    except Exception as exc:
        report.update({
            "error": str(exc),
            "traceback": traceback.format_exc(),
        })
    report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return 0 if report["ok"] else 1


def main() -> int:
    app_dir = _setup_paths()
    if "--self-test-clean-install" in sys.argv:
        from tools.release_install_test import run

        index = sys.argv.index("--self-test-clean-install")
        return run(Path(sys.argv[index + 1]).resolve(), app_dir)
    if "--self-test-models" in sys.argv:
        from tools.release_models_test import run
        index = sys.argv.index("--self-test-models")
        output = Path(sys.argv[index + 1]).resolve()
        return run(output)
    if "--self-test-cpu-tracking" in sys.argv:
        index = sys.argv.index("--self-test-cpu-tracking")
        output = (
            Path(sys.argv[index + 1]).expanduser().resolve()
            if index + 1 < len(sys.argv)
            else Path.cwd() / "tracking-self-test.json"
        )
        return _run_cpu_tracking_self_test(output)
    qml_root = _prepare_qml_module(app_dir)

    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

    QApplication.setOrganizationName("IRD")
    QApplication.setOrganizationDomain("ird.fr")
    QApplication.setApplicationName("AquaMeasure")
    QApplication.setApplicationVersion(APP_VERSION)

    app = QApplication(sys.argv)
    _warm_image_plugins()
    _set_application_icon(app, app_dir)
    QQuickStyle.setStyle(QUICK_CONTROLS_STYLE)
    _load_bundled_fonts(app_dir / "resources" / "fonts")
    sans_font = _pick_font_family(["IBM Plex Sans", "Segoe UI", "Arial"], "Segoe UI")

    # Une seule application sur une même base, AVANT de toucher aux données :
    # la restauration programmée remplace la base et l'établi, jamais sous
    # une autre instance qui tourne ou finit ses calculs. Une relance pendant
    # une fermeture attend sa fin ; une seconde ouverture est refusée.
    instance = _acquire_instance(qml_root)
    if instance is None:
        return 0
    # L'écran de démarrage, aussitôt la place prise (jamais par-dessus la
    # fenêtre « déjà ouvert » ou l'attente d'une fermeture) : la suite
    # prépare la base, le contrôleur et les pages.
    splash = _show_splash(app, app_dir, qml_root, sans_font)

    def close_splash():
        if splash is not None:
            splash.close()

    # Avant `AppController` (qui ouvre la base) : une base ouverte ne se
    # remplace pas, et une migration ne doit jamais précéder sa copie.
    _prepare_data()
    # Restauration interrompue que le démarrage n'a pas pu réparer, ou
    # dossier de données introuvable (disque externe débranché) : ouvrir la
    # base en créerait une vide par-dessus. On le dit et on s'arrête, sans
    # rien toucher.
    blocking = _startup_blocking_message()
    if blocking:
        close_splash()
        QMessageBox.critical(None, "AquaMeasure", blocking)
        instance.unlock()
        return 2

    from src.controllers.app_controller import AppController
    from src.imaging.frame_image_provider import FrameImageProvider

    app_ctrl = AppController()
    # Sauvegarde automatique à la fermeture (une par jour au plus, si la base
    # a changé) ; elle consigne ses erreurs et ne retient jamais la fenêtre.
    app.aboutToQuit.connect(app_ctrl.storage().backupOnClose)
    images = FrameImageProvider()
    app_ctrl.sync().set_image_provider(images)
    app_ctrl.calibration().set_image_provider(images)
    app_ctrl.measure().set_image_provider(images)

    engine = QQmlApplicationEngine()
    engine.addImportPath(str(qml_root))
    engine.addImageProvider("frames", images)

    ctx = engine.rootContext()
    ctx.setContextProperty("App", app_ctrl)
    ctx.setContextProperty("Device", app_ctrl.device())
    ctx.setContextProperty("Sync", app_ctrl.sync())
    ctx.setContextProperty("Calib", app_ctrl.calibration())
    ctx.setContextProperty("Measure", app_ctrl.measure())
    ctx.setContextProperty("Settings", app_ctrl.settings())
    ctx.setContextProperty("Fish", app_ctrl.fish())
    ctx.setContextProperty("Detectors", app_ctrl.detectors())
    ctx.setContextProperty("Data", app_ctrl.data())
    ctx.setContextProperty("DbExplorer", app_ctrl.dbExplorer())
    ctx.setContextProperty("Sessions", app_ctrl.sessions())
    ctx.setContextProperty("Annotator", app_ctrl.annotator())
    ctx.setContextProperty("ProTools", app_ctrl.proTools())
    ctx.setContextProperty("Tracks", app_ctrl.tracks())
    ctx.setContextProperty("Pecks", app_ctrl.pecks())
    ctx.setContextProperty("Storage", app_ctrl.storage())

    logo = app_dir / "resources" / "logo_ird.png"
    ctx.setContextProperty("AppLogoUrl", QUrl.fromLocalFile(str(logo.resolve())))
    ctx.setContextProperty("AppSansFont", sans_font)
    ctx.setContextProperty(
        "AppMonoFont",
        _pick_font_family(["IBM Plex Mono", "Consolas", "Courier New"], "Consolas"),
    )

    main_qml = qml_root / "Main.qml"
    engine.load(QUrl.fromLocalFile(str(main_qml.resolve())))
    if not engine.rootObjects():
        close_splash()
        print("Echec chargement QML - verifiez la console Qt.")
        return 1
    if splash is not None:
        # Il part quand la fenêtre est montrée, pas avant.
        window = engine.rootObjects()[0]
        if window.isExposed():
            splash.close()
        else:
            window.visibleChanged.connect(lambda _visible: splash.close())
            window.frameSwapped.connect(splash.close)

    _show_startup_notice(app_ctrl)
    print("AquaMeasure demarre - fenetre ouverte.", flush=True)
    app.aboutToQuit.connect(instance.mark_closing)
    code = app.exec()
    # Fils de calcul (IA, calibration, synchronisation) : arrêt demandé à
    # `aboutToQuit`, attente bornée ici avec la fenêtre « Fermeture… ». Au-delà,
    # sortie sans détruire ce qui tourne encore (sinon : plantage natif).
    from src.backend import model_threads

    if not model_threads.finish_close(engine):
        model_threads.abandon(code)
    instance.unlock()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
