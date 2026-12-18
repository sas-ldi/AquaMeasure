#!/usr/bin/env python3
"""Chargement hors ecran de chaque page QML — detecte les erreurs de binding.

Usage : python interface/tools/qml_smoke.py
Sortie : liste des warnings QML par page, code retour 1 si au moins un warning.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main as app_main  # noqa: E402

WARNINGS: list[str] = []
FAILURES: list[str] = []


def main() -> int:
    app_dir = app_main._setup_paths()
    qml_root = app_main._prepare_qml_module(app_dir)

    from PySide6.QtCore import QTimer, QUrl, qInstallMessageHandler
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication

    from src.controllers.app_controller import AppController
    from src.imaging.frame_image_provider import FrameImageProvider

    def on_message(mode, context, message):
        text = str(message)
        if "qrc:" in text or ".qml" in text:
            WARNINGS.append(text)
        print(text, flush=True)

    qInstallMessageHandler(on_message)

    app = QApplication(sys.argv)
    QQuickStyle.setStyle("Basic")

    app_ctrl = AppController()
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
    ctx.setContextProperty("AppLogoUrl", QUrl())
    ctx.setContextProperty("AppSansFont", "Segoe UI")
    ctx.setContextProperty("AppMonoFont", "Consolas")

    engine.load(QUrl.fromLocalFile(str((qml_root / "Main.qml").resolve())))
    roots = engine.rootObjects()
    if not roots:
        print("[!] Main.qml non charge")
        return 1
    window = roots[0]

    def exercise_registry():
        data = app_ctrl.data()
        rows = data.registry.rowCount()
        print(f"--- registre : {rows} ligne(s) ---", flush=True)
        if rows <= 0:
            return
        data.focusRegistryRow(0)
        print(
            f"    selection : {data.selectedLabel!r} frame={data.selectedFrameIndex} "
            f"row={data.selectedRegistryRow} boxIndex={data.selectedBoxIndex}",
            flush=True,
        )
        print(f"    focusBox  : {app_ctrl.fish().focusBox}", flush=True)
        print(f"    Measure.frameIndex = {app_ctrl.measure().frameIndex}", flush=True)

    def report_match():
        data = app_ctrl.data()
        fish = app_ctrl.fish()
        print(
            f"    apres detection : {fish.lastBoxCount} bbox IA · "
            f"selectedFishIndex={fish.selectedFishIndex} · "
            f"Data.selectedBoxIndex={data.selectedBoxIndex} · "
            f"focus encore actif={fish.focusBox.get('valid')}",
            flush=True,
        )
        target, idx = fish._measure_target_box()
        print(f"      cible mesure : idx={idx} bbox={target}", flush=True)

    def open_detector_manager():
        window.openDetectorManager()
        detectors = app_ctrl.detectors()
        print(
            f"    actif : {detectors.activeId} ({detectors.activeBackend}) · "
            f"{detectors.installedCount}/{len(detectors.models)} modele(s) utilisable(s)",
            flush=True,
        )

    def report_sessions():
        sessions = app_ctrl.sessions()
        print(
            f"    sessions : {sessions.sessionCount} · {sessions.statusText!r}",
            flush=True,
        )

    def exercise_tracks():
        """Onglet « Pistes » : le panneau doit se peupler sans warning."""
        data = app_ctrl.data()
        tracks = app_ctrl.tracks()
        data.subTab = 2
        tracks.refresh()
        print(
            f"    pistes : {tracks.count} · {tracks.suspiciousCount} a verifier "
            f"({tracks.singleFrameCount} d'une frame, {tracks.veryLongCount} "
            f"tres longues, {tracks.gapCount} avec trous) · "
            f"{tracks.sampleCount} position(s)",
            flush=True,
        )
        print(f"    statut    : {tracks.statusText!r}", flush=True)
        if tracks.count > 0:
            tracks.selectRow(0)
            row = tracks.tracks.row_at(0)
            print(
                f"    1re piste : {tracks.selectedLabel} · "
                f"{row['sample_count']} position(s) · span {row['span']} · "
                f"suspicion {row['suspicion']} · drapeaux "
                f"1frame={row['single_frame']} longue={row['very_long']} "
                f"trous={row['has_gaps']}",
                flush=True,
            )
        data.subTab = 3

    def report_coco_without_pro():
        """COCO reste une action terrain : le Mode Pro ne garde pas l'export.

        L'ancien bouton « Export COCO » a été fondu dans l'export de session
        (un seul bouton, format choisi dans « exportChoice_coco ») : le Mode
        Pro ne doit changer ni son état ni sa raison.
        """
        from PySide6.QtCore import QObject

        # L'export vit dans l'onglet de la session (SessionDataTab, onglet 0).
        app_ctrl.currentPage = 5
        app_ctrl.data().subTab = 0
        app.processEvents()

        def find(name):
            # Arbre visuel : les pages chargées par Loader n'ont pas toujours
            # la fenêtre pour parent QObject.
            stack = [window.contentItem()]
            while stack:
                item = stack.pop()
                if item.objectName() == name:
                    return item
                stack.extend(item.childItems())
            return window.findChild(QObject, name)

        button = find("sessionExportButton")
        choice = find("exportChoice_coco")
        if button is None or choice is None:
            raise RuntimeError("Export de session ou choix COCO introuvable")
        seen = {}
        for pro in (False, True):
            app_ctrl.settings().proMode = pro
            app.processEvents()
            seen[pro] = (bool(button.property("actionable")),
                         str(button.property("disabledReason") or ""))
        app_ctrl.settings().proMode = False
        print(
            f"    export de session (COCO possible) : hors Mode Pro {seen[False]} · "
            f"Mode Pro {seen[True]}",
            flush=True,
        )
        if seen[False] != seen[True]:
            raise RuntimeError("Le Mode Pro ne doit pas garder l'export COCO")

    def report_measure_export_guide():
        """Depuis Mesure, les exports sont dans l'onglet « Données » (page 5).

        Lot S : le registre de Mesure ne porte plus de lien « Ouvrir les
        données » ; l'onglet du haut est le seul chemin, et la page est
        l'écran d'export (un bouton).
        """
        main = (qml_root / "Main.qml").read_text(encoding="utf-8")
        tab = '[qsTr("Données"), 5]'
        export = (qml_root / "pages" / "data" / "DataExportTab.qml").read_text(encoding="utf-8")
        if tab not in main or 'objectName: "sessionExportButton"' not in export:
            raise RuntimeError("Onglet « Données » ou bouton d'export absent")
        print("    exports depuis Mesure : onglet « Données » (page 5), un bouton d'export", flush=True)

    def report_storage():
        """Page Parametres : les chemins affiches sont ceux reellement utilises."""
        storage = app_ctrl.storage()
        print(f"    racine      : {storage.dataRoot} (defaut={storage.isDefaultRoot})", flush=True)
        print(f"    config      : {storage.configPath} (existe={storage.configExists})", flush=True)
        print(f"    base        : {storage.dbPath} (existe={storage.dbExists})", flush=True)
        print(f"    calibrations: {storage.calibrationsPath}", flush=True)
        print(f"    exports     : {storage.exportsPath}", flush=True)
        print(f"    medias      : {storage.mediaPath}", flush=True)
        print(f"    sauvegarde  : {storage.backupSummary!r} (retard={storage.backupOverdue})", flush=True)

    def report_storage_sizes():
        storage = app_ctrl.storage()
        print(
            f"    tailles : base={storage.dbSize} calib={storage.calibrationsSize} "
            f"exports={storage.exportsSize} medias={storage.mediaSize}",
            flush=True,
        )
        print(
            f"    exports traces : {storage.exportCount} · dernier {storage.lastExport!r} "
            f"· profils calib {storage.calibrationProfileCount}",
            flush=True,
        )

    steps = iter([
        ("page 4", lambda: setattr(app_ctrl, "currentPage", 4)),
        ("page 5", lambda: setattr(app_ctrl, "currentPage", 5)),
        ("onglet Pistes", exercise_tracks),
        ("export COCO hors Mode Pro", report_coco_without_pro),
        ("guide export depuis Mesure", report_measure_export_guide),
        ("page 7 (sessions)", lambda: setattr(app_ctrl, "currentPage", 7)),
        ("etat sessions", report_sessions),
        ("retour page 4", lambda: setattr(app_ctrl, "currentPage", 4)),
        ("focus registre", exercise_registry),
        ("resultat detection", report_match),
        ("gestionnaire de modeles", open_detector_manager),
        ("page 8 (parametres)", lambda: setattr(app_ctrl, "currentPage", 8)),
        ("chemins affiches", report_storage),
        ("tailles calculees", report_storage_sizes),
    ])

    def next_step():
        try:
            title, action = next(steps)
        except StopIteration:
            app.quit()
            return
        print(f"--- {title} ---", flush=True)
        try:
            action()
        except Exception as exc:  # une étape cassée ne bloque pas les suivantes
            FAILURES.append(f"{title} : {exc}")
            print(f"    [!] {exc}", flush=True)
        QTimer.singleShot(12000 if title == "focus registre" else 2500, next_step)

    QTimer.singleShot(800, next_step)
    app.exec()

    if FAILURES:
        print(f"\n{len(FAILURES)} étape(s) en échec :")
        for line in FAILURES:
            print(f"    {line}")
    if WARNINGS:
        print(f"\n{len(WARNINGS)} warning(s) QML")
        return 1
    if FAILURES:
        return 1
    print("\nAucun warning QML")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
