"""Le bouton de fin de calibration mène à l'étape suivante de la session.

Les vidéos de la mire ne sont jamais une prise : le bouton ne les charge plus en
Mesure, il appelle `Sessions.runAfterCalibrationStep()` (prochaine prise ou ajout des vidéos
du site ; la première prise quand tout est mesuré) et son libellé suit
`Sessions.afterCalibrationStep.label`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
sys.path.insert(0, str(APP_ROOT))
import main as app_main

app_main._setup_paths()

import cv2
import numpy as np
from PySide6.QtCore import QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from src.controllers.app_controller import AppController
from src.controllers.fish_controller import FishController
from src.imaging.frame_image_provider import FrameImageProvider
from interface.sessions_ui_fake import FakeSessions


# Attente bornée de chaque fil qui lit la base avant de la rendre.
RELEASE_WAIT_S = 10.0


def release_database(app, controller, timeout: float = RELEASE_WAIT_S) -> bool:
    """Rend la base : fils en vol attendus, connexions fermées, moteur jeté.

    WinError 32 relevé au tearDownClass, une fois sur cinq ou six : le
    rangement de la paire (`SessionController._join_loaded`, fil lancé quand
    Mesure change de vidéos) tenait encore une connexion quand le moteur
    était jeté ; elle revenait ensuite dans un pool que plus rien ne vidait
    et gardait `annotations.db` ouverte. On attend donc les fils du
    contrôleur des données (`wait_for_workers`), l'attache de la session
    (`busy`) et le retour de toute connexion au pool, avant de le vider.
    Vrai si plus rien ne tenait la base.
    """
    from src.annodb import connection
    from src.controllers import data_controller

    deadline = time.monotonic() + max(0.0, float(timeout))
    sessions = controller.sessions() if controller is not None else None

    def left() -> float:
        return max(0.0, deadline - time.monotonic())

    def held() -> int:
        engine = connection._engine
        return engine.pool.checkedout() if engine is not None else 0

    released = data_controller.wait_for_workers(left())
    if sessions is not None:
        released = sessions.shutdown() and released
    while time.monotonic() < deadline and (
            (sessions is not None and sessions.busy) or held() > 0):
        app.processEvents()
        time.sleep(0.02)
    released = data_controller.wait_for_workers(left()) and released
    released = released and held() == 0 and not (sessions is not None and sessions.busy)
    if connection._engine is not None:
        connection._engine.dispose()
        connection._engine = connection._SessionLocal = None
    connection._migrated_paths.clear()
    return released


class CalibrationMeasureButtonQmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        if os.name == "nt":
            for filename in ("segoeui.ttf", "segoeuib.ttf", "consola.ttf"):
                QFontDatabase.addApplicationFont(str(Path("C:/Windows/Fonts") / filename))
            cls.app.setFont(QFont("Segoe UI"))
        cls.tmp = tempfile.TemporaryDirectory(prefix="calibration_button_")
        cls.root = Path(cls.tmp.name)
        (cls.root / "storage.json").write_text(
            json.dumps({"data_root": str(cls.root)}), encoding="utf-8"
        )
        cls.env = patch.dict(os.environ, {
            "FISH_VISION_DB": str(cls.root / "annotations.db"),
            "FISH_VISION_SETTINGS": str(cls.root / "settings.json"),
            "AQUAMEASURE_STORAGE_CONFIG": str(cls.root / "storage.json"),
        })
        cls.env.start()
        cls.cam = cls.root / "camera_parameters"
        cls.cam.mkdir()
        cls.left, cls.right, cls.previous = [cls.root / name for name in
                                              ("left.avi", "right.avi", "previous.avi")]
        for number, path in enumerate((cls.left, cls.right, cls.previous)):
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30, (64, 48))
            assert writer.isOpened(), str(path)
            for frame in range(12):
                writer.write(np.full((48, 64, 3), number * 40 + frame, np.uint8))
            writer.release()
        cls.warmup = patch.object(FishController, "warm_fishial")
        cls.auto_detect = patch.object(FishController, "_schedule_auto_detect")
        cls.warmup.start()
        cls.auto_detect.start()
        cls.controller = AppController()
        cls.images = FrameImageProvider()
        cls.controller.measure().set_image_provider(cls.images)
        cls.controller.calibration().set_image_provider(cls.images)
        cls.engine = QQmlApplicationEngine()
        cls.engine.addImportPath(str(app_main._prepare_qml_module(APP_ROOT)))
        cls.engine.addImageProvider("frames", cls.images)
        cls.sessions = FakeSessions()
        for name, value in (
            ("Sessions", cls.sessions),
            ("App", cls.controller), ("Measure", cls.controller.measure()),
            ("Calib", cls.controller.calibration()), ("Sync", cls.controller.sync()),
            ("Settings", cls.controller.settings()), ("AppSansFont", "Segoe UI"),
            ("AppMonoFont", "Consolas"),
        ):
            cls.engine.rootContext().setContextProperty(name, value)
        cls.warnings = []
        cls.engine.warnings.connect(lambda errors: cls.warnings.extend(str(e) for e in errors))

    @classmethod
    def tearDownClass(cls):
        cls.controller.measure().resetForNewSession()
        cls.controller.measure().shutdown()
        release_database(cls.app, cls.controller)
        cls.engine.deleteLater()
        cls.controller.deleteLater()
        cls.app.processEvents()
        release_database(cls.app, None)
        cls.auto_detect.stop()
        cls.warmup.stop()
        cls.env.stop()
        cls.tmp.cleanup()

    def setUp(self):
        self.controller.currentPage = 3
        self.controller.calibration()._busy = False
        self.controller.measure().resetForNewSession()
        self.sessions.calls.clear()
        self.warnings.clear()
        mtx = np.array([[60., 0, 32.], [0, 60., 24.], [0, 0, 1.]])
        for name, value in {
            "mtx1.npy": mtx, "mtx2.npy": mtx, "dist1.npy": np.zeros(5),
            "dist2.npy": np.zeros(5), "R.npy": np.eye(3),
            "T.npy": np.array([[-600.], [0.], [0.]]),
            "stereo_rmse.npy": np.array([0.87]), "sync_frames.npy": np.array([0, 0]),
        }.items():
            np.save(self.cam / name, value)
        (self.cam / "videos.txt").write_text(f"{self.left}\n{self.right}\n", encoding="utf-8")
        self.controller.calibration().importFromSync(str(self.left), str(self.right))
        self.controller.calibration().savedCalibrationChanged.emit()
        self.component = QQmlComponent(self.engine)
        self.component.setData(b"""
            import QtQuick
            import QtQuick.Window
            import AquaMeasure
            Window { width: 480; height: 920; color: "#0b1217"
                CalibResultsPanel { anchors.fill: parent }
            }
        """, QUrl("inline:calibration-measure-button.qml"))
        while self.component.isLoading():
            QTest.qWait(20)
        self.window = self.component.create()
        self.assertIsNotNone(self.window, [str(e) for e in self.component.errors()])
        self.window.show()
        QTest.qWait(80)
        self.button = self.window.findChild(QObject, "calibrationGoToMeasureButton")
        self.assertIsNotNone(self.button)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.component.deleteLater()
        self.app.processEvents()

    def click_button(self):
        pos = self.button.mapToScene(QPointF(self.button.width() / 2, self.button.height() / 2))
        self.assertTrue(0 < pos.y() < self.window.height(), pos)
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, pos.toPoint())
        QTest.qWait(60)

    def assert_next_step_requested(self):
        # L'étape après la calibration : celle de la session, sauf quand elle
        # ne mène plus à la mesure (voir le test « toute mesurée »).
        self.assertEqual(self.sessions.calls, [("runAfterCalibrationStep",)], self.warnings)
        self.assertEqual(self.warnings, [])

    def test_erreur_de_calibration_affichee_une_seule_fois(self):
        """Juge final du 07/12/2026 : l'erreur (0,93 px) écrite quatre fois.
        Panneau ouvert : une fois, dans son tableau ; replié : dans l'en-tête.
        Le titre de la page ne la répète plus."""

        def shown(item):
            while item is not None:
                if not item.isVisible():
                    return False
                item = item.parentItem()
            return True

        def error_texts():
            out = []
            stack = [self.window.contentItem()]
            while stack:
                item = stack.pop()
                stack.extend(item.childItems())
                text = str(item.property("text") or "") if item.inherits("QQuickText") else ""
                if "0,87" in text and shown(item):
                    out.append(text)
            return out

        calib = self.controller.calibration()
        calib.reloadSavedCalibration()  # « Actualiser » : relit stereo_rmse.npy
        QTest.qWait(60)
        self.assertAlmostEqual(calib.rmseStereo, 0.87, places=3)
        self.assertEqual(len(error_texts()), 1, error_texts())
        header = self.window.findChild(QObject, "calibResultsHeaderError")
        self.assertFalse(header.isVisible())
        panel = self.window.contentItem().childItems()[0]
        panel.setProperty("expanded", False)
        QTest.qWait(40)
        # Lot R : le même arrondi que partout (0,87 px).
        self.assertEqual(error_texts(), ["Erreur de calibration : 0,87 px"])
        page = (APP_ROOT / "qml" / "pages" / "CalibrationPage.qml").read_text(encoding="utf-8")
        title = page[page.index("readonly property string stepTitle"):page.index("readonly property string stepGlyph")]
        self.assertNotIn("rmseStereo", title, "le titre de la page ne répète pas l'erreur")
        self.assertEqual(self.warnings, [])

    def test_session_toute_mesuree_le_bouton_mene_a_la_mesure(self):
        """Juge final du 07/12/2026 : « Passez à la mesure » au-dessus d'un
        bouton principal « Exporter la session » (toutes les prises
        mesurées). Le bouton mène à la mesure de la première prise."""
        detail = self.sessions._detail()
        saved = dict(detail["next"])
        self.addCleanup(lambda: detail.__setitem__("next", saved))
        detail["next"] = {"label": "Exporter la session", "kind": "export", "pairId": "", "page": 5}
        self.sessions.selectedChanged.emit()
        QTest.qWait(40)
        first = detail["takes"][0]
        self.assertEqual(self.button.property("text"), f"Mesurer la {first['label'].lower()}")
        self.assertEqual(self.sessions.afterCalibrationStep["pairId"], first["pairId"])
        self.click_button()
        self.assert_next_step_requested()

    def test_click_runs_the_next_session_step(self):
        self.assertEqual(self.button.property("text"), "Synchroniser la prise 3")
        self.click_button()
        self.assert_next_step_requested()

    def test_click_never_loads_the_calibration_videos_as_a_take(self):
        self.controller.measure().refresh(str(self.previous), str(self.previous))
        self.click_button()
        self.assert_next_step_requested()
        self.assertEqual(self.controller.currentPage, 3, "la page suivante est choisie par la session")
        measure = self.controller.measure()
        self.assertNotEqual(Path(measure.leftVideo), self.left)
        self.assertNotEqual(Path(measure.rightVideo), self.right)

    def test_un_import_suivant_reste_au_seul_bouton_importer(self):
        """Étape suivante = un import : pas de second bouton au même libellé,
        ni de ligne qui renvoie au bouton « Importer » de la barre (lot T6 :
        le bouton du haut le dit seul)."""
        self.sessions.selectSession(self.sessions.row("s-lagon"))
        QTest.qWait(40)
        self.assertTrue(self.sessions.nextStep.get("isImport"))
        self.assertFalse(self.button.property("visible"))
        self.assertIsNone(self.window.findChild(QObject, "calibrationNextImportHint"))
        reason = self.window.findChild(QObject, "calibrationGoToMeasureReasonRow")
        self.assertFalse(reason.property("visible"))
        self.assertEqual(self.warnings, [])

    def test_reutiliser_la_mire_jamais_coupe(self):
        """Septième juge à froid (juge8, 01i3 à 2560 px) : « Réutiliser la
        vidéo de la mire comme pr… ». Libellé entier s'il tient, sinon
        « Réutiliser comme prise », jamais d'ellipse."""
        from src.controllers.session_controller import MIRE_TAKE_ACTION, MIRE_TAKE_ACTION_SHORT

        self.sessions.mire_take_offer = {"available": True, "action": MIRE_TAKE_ACTION,
                                         "actionShort": MIRE_TAKE_ACTION_SHORT}
        self.addCleanup(lambda: setattr(self.sessions, "mire_take_offer", {}))
        self.sessions.selectedChanged.emit()
        seen = set()
        for width in (300, 330, 480, 900):
            self.window.setProperty("width", width)
            QTest.qWait(80)
            button = self.window.findChild(QObject, "calibrationMeasureMireTooButton")
            self.assertTrue(button.property("visible"))
            text = button.property("text")
            self.assertIn(text, (MIRE_TAKE_ACTION, MIRE_TAKE_ACTION_SHORT))
            seen.add(text)
            label = next(c for c in button.childItems() if c.property("text") == text)
            self.assertFalse(label.property("truncated"), f"{width} px : {text} coupé")
            self.assertLessEqual(label.property("implicitWidth"), button.property("width"), (width, text))
        self.assertEqual(seen, {MIRE_TAKE_ACTION, MIRE_TAKE_ACTION_SHORT}, "les deux libellés selon la place")
        # Le cas du juge : fenêtre de 2560 px, texte à l'échelle 1,3, panneau
        # large. Le libellé entier y tient, le plafond des boutons de barre
        # (`Theme.buttonMaxWidth`, non mis à l'échelle) ne le coupe plus.
        from PySide6.QtQml import QQmlExpression, qmlContext

        def scale_to(width):
            expr = QQmlExpression(qmlContext(self.window), self.window, f"Theme.windowWidth = {width}; true")
            expr.evaluate()
            self.assertFalse(expr.hasError(), expr.error().toString() if expr.hasError() else "")

        self.addCleanup(scale_to, 0)
        scale_to(2560)
        self.window.setProperty("width", 900)
        QTest.qWait(120)
        button = self.window.findChild(QObject, "calibrationMeasureMireTooButton")
        self.assertEqual(button.property("text"), MIRE_TAKE_ACTION, "2560 px, panneau large : le libellé entier")
        label = next(c for c in button.childItems() if c.property("text") == MIRE_TAKE_ACTION)
        self.assertFalse(label.property("truncated"), "2560 px : jamais « comme pr… »")
        self.assertEqual(self.warnings, [])

    def test_click_is_unavailable_without_a_saved_calibration(self):
        (self.cam / "T.npy").unlink()
        self.controller.calibration().savedCalibrationChanged.emit()
        QTest.qWait(20)
        self.assertFalse(self.button.property("actionable"))
        self.click_button()
        self.assertEqual(self.controller.currentPage, 3)
        self.assertEqual(self.sessions.calls, [])

    def test_click_is_unavailable_while_calibration_runs(self):
        self.controller.calibration()._busy = True
        self.controller.calibration().busyChanged.emit()
        QTest.qWait(20)
        self.assertFalse(self.button.property("actionable"))
        self.click_button()
        self.assertEqual(self.controller.currentPage, 3)
        self.assertEqual(self.sessions.calls, [])


    def test_la_base_se_rend_meme_quand_un_fil_la_lit_encore(self):
        """Un fil qui lit la base au moment de la rendre est attendu : le
        fichier se déplace ensuite (sans quoi WinError 32 au nettoyage)."""
        from sqlalchemy import text
        from src.annodb.connection import session_scope

        reading = threading.Event()

        def reader():
            with session_scope() as session:
                session.execute(text("select 1"))
                reading.set()
                time.sleep(0.6)

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        self.assertTrue(reading.wait(5))
        self.assertTrue(release_database(self.app, self.controller))
        db = self.root / "annotations.db"
        moved = db.with_name("annotations.moved.db")
        os.replace(db, moved)
        os.replace(moved, db)
        thread.join(5)


if __name__ == "__main__":
    unittest.main()
