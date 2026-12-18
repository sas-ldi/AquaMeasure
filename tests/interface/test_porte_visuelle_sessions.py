"""Corrections de la porte visuelle du 28/10/2026 (verdict BLOQUE, juge n° 1).

Sessions : une vignette par prise (vidéo gauche vers 10 % de la durée, cachée
sur disque à côté du contexte de la prise), une seule action visible hors
survol, statut en pastille de couleur franche, « Exporter la session » une
seule fois, page qui monte d'un cran à 2200 px et plus. Barre de session sans
session : neutre, pas une alerte jaune. Synchronisation : plus d'étiquette en
majuscules à chasse fixe ni de mot anglais, cadre vidéo au format de la vidéo.
Calibration : une phrase en clair, la ligne technique et les chemins dans
« Détails techniques » fermé.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QFont, QFontDatabase  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import main as app_main  # noqa: E402

app_main._setup_paths()

from sessions_ui_fake import FakeAnnotator, FakeApp, FakeData, FakeSessions  # noqa: E402
from src.backend import take_thumbnails  # noqa: E402

FPS = 30.0
WARN = "#fbbf24"


def _write_video(path: Path, frames: int, step: int = 5, size=(160, 90)) -> None:
    """Vidéo factice : l'image i est unie, de valeur `step * i`."""
    import cv2

    w, h = size
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (w, h))
    assert writer.isOpened(), f"encodeur indisponible pour {path}"
    for i in range(frames):
        writer.write(np.full((h, w, 3), (step * i) % 256, dtype=np.uint8))
    writer.release()


def tree(window):
    out, stack = [], [window.contentItem()]
    while stack:
        item = stack.pop()
        out.append(item)
        stack.extend(item.childItems())
    return out


def visible_named(window, name):
    found = [i for i in tree(window) if i.objectName() == name and i.isVisible() and i.width() > 0]
    return sorted(found, key=lambda i: (round(i.mapToScene(QPointF(0, 0)).y()),
                                        i.mapToScene(QPointF(0, 0)).x()))


def shown(item):
    """Visible et opaque, parents compris (un bouton à opacité 0 ne se voit pas)."""
    while item is not None:
        if not item.isVisible() or item.opacity() < 0.5:
            return False
        item = item.parentItem()
    return True


def visible_texts(window):
    return [i for i in tree(window)
            if i.inherits("QQuickText") and shown(i) and str(i.property("text") or "").strip()]


# ── Vignettes ────────────────────────────────────────────────────────────


class ThumbnailTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="vignettes_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.video = self.root / "LEFT_0010.mp4"
        _write_video(self.video, 50)

    def test_vignette_prise_vers_dix_pour_cent_au_format_16_9(self):
        import cv2

        dest = self.root / "sessions" / "s1" / "prise-p1" / take_thumbnails.THUMBNAIL_NAME
        self.assertTrue(take_thumbnails.generate_thumbnail(str(self.video), dest))
        image = cv2.imread(str(dest))
        self.assertEqual(image.shape[:2], (take_thumbnails.THUMBNAIL_HEIGHT, take_thumbnails.THUMBNAIL_WIDTH))
        # Image 4 sur 0..49 (10 %) : valeur 20 ; la première (0) serait noire.
        self.assertAlmostEqual(float(image.mean()), 20.0, delta=6.0)
        self.assertEqual([p.name for p in dest.parent.iterdir()], [take_thumbnails.THUMBNAIL_NAME],
                         "aucun fichier temporaire laissé")

    def test_video_illisible_ne_donne_rien(self):
        dest = self.root / "v.jpg"
        self.assertFalse(take_thumbnails.generate_thumbnail(str(self.root / "absente.mp4"), dest))
        broken = self.root / "cassee.mp4"
        broken.write_bytes(b"pas une video")
        self.assertFalse(take_thumbnails.generate_thumbnail(str(broken), dest))
        self.assertFalse(dest.exists())

    def test_file_hors_du_fil_appelant_et_sans_doublon(self):
        import threading

        done, threads = [], []
        worker = take_thumbnails.ThumbnailWorker(
            on_ready=lambda p: (done.append(p), threads.append(threading.get_ident())))
        dest = self.root / "a" / "vignette.jpg"
        self.assertTrue(worker.request(str(self.video), dest))
        self.assertFalse(worker.request(str(self.video), dest), "déjà demandée")
        self.assertTrue(worker.wait_idle(10))
        self.assertEqual(done, [str(dest)])
        self.assertNotEqual(threads[0], threading.get_ident(), "décodage hors du fil appelant")
        self.assertTrue(dest.is_file())


class ThumbnailUrlControllerTest(unittest.TestCase):
    """`selectedTakes[].thumbnailUrl` : vide, puis l'adresse de la vignette rangée."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from unittest.mock import patch

        from src.annodb.connection import init_db
        from src.annodb.rectify import ENV_CAMERA_PARAMS
        from src.util import paths

        self._tmp = tempfile.TemporaryDirectory(prefix="vignette_ctrl_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.cam = self.root / "camera_parameters"
        self.cam.mkdir()
        env = patch.dict(os.environ, {
            ENV_CAMERA_PARAMS: str(self.cam),
            "FISH_VISION_DB": str(self.root / "annotations.db"),
            "AQUAMEASURE_STORAGE_CONFIG": str(self.root / "storage.json"),
            "FISH_VISION_SETTINGS": str(self.root / "settings.json"),
        })
        env.start()
        self.addCleanup(env.stop)
        from src.annodb import storage_config

        storage_config.invalidate_cache()
        self.addCleanup(storage_config.invalidate_cache)
        orig = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: self.cam)
        self.addCleanup(setattr, paths, "camera_params_dir", orig)
        init_db(self.root / "annotations.db", seed=True)
        self.left, self.right = self.root / "L1.mp4", self.root / "R1.mp4"
        _write_video(self.left, 40)
        _write_video(self.right, 40, step=3)

    def tearDown(self):
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    def test_thumbnail_url_apres_la_vignette(self):
        import fish_annotate as fa

        from src.controllers.app_controller import AppController

        ctrl = AppController()
        self.app.processEvents()
        try:
            sid = fa.create_session(site="Récif Nord", session_date="2026-10-20")["session_id"]
            fa.attach_media_pair(sid, str(self.left), str(self.right))
            pair = fa.get_session(sid)["pairs"][0]
            sessions = ctrl.sessions()
            sessions.refresh()
            sessions.selectSession(sessions._sessions.index_of(sid))
            self.app.processEvents()
            takes = sessions.selectedTakes
            self.assertEqual(len(takes), 1)
            self.assertIn("thumbnailUrl", takes[0])
            self.assertEqual(takes[0]["thumbnailUrl"], "", "rien tant que la vignette n'est pas écrite")
            dest = take_thumbnails.thumbnail_path(sid, pair["pair_id"])
            self.assertFalse(dest.exists(), "aucun décodage sans demande de la page")

            sessions.requestThumbnails()
            self.assertTrue(sessions.waitThumbnails(10))
            QTest.qWait(400)  # signal du fil de travail, puis regroupement (120 ms)
            url = sessions.selectedTakes[0]["thumbnailUrl"]
            self.assertTrue(url.startswith("file:"), url)
            local = Path(QUrl(url).toLocalFile())
            # Lot F+C (X3, 27/11/2026) : la vignette n'est plus rangée dans le
            # dossier de la prise (`prise-<id>/vignette.jpg`) mais à côté, dans
            # `vignettes/<id>.jpg` : écrite depuis un autre fil, elle recréait
            # le dossier de la prise au milieu d'une bascule.
            self.assertEqual(local.name, f"{pair['pair_id']}.jpg")
            self.assertEqual(local.parent.name, take_thumbnails.THUMBNAIL_DIRNAME)
            self.assertEqual(local.parent.parent.name, sid)
            self.assertTrue(local.is_file())
        finally:
            ctrl.measure().resetForNewSession()
            ctrl.deleteLater()
            self.app.processEvents()


# ── Page Sessions et barre de session ────────────────────────────────────


class SessionsPorteVisuelleQmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        for filename in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "consola.ttf"):
            font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
            if font_path.exists():
                QFontDatabase.addApplicationFont(str(font_path))
        cls.app.setFont(QFont("Segoe UI"))
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)

    def setUp(self):
        self.sessions = FakeSessions()
        self.app_ctx = FakeApp()
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.qml_root))
        for name, value in (
            ("Sessions", self.sessions), ("Annotator", FakeAnnotator()),
            ("App", self.app_ctx), ("Data", FakeData()),
            ("AppSansFont", "Segoe UI"), ("AppMonoFont", "Consolas"),
        ):
            self.engine.rootContext().setContextProperty(name, value)
        self.warnings = []
        self.engine.warnings.connect(lambda errs: self.warnings.extend(str(e) for e in errs))
        self.objects = []

    def tearDown(self):
        for obj in reversed(self.objects):
            if hasattr(obj, "close"):
                obj.close()
            obj.deleteLater()
        self.app.processEvents()
        self.engine.deleteLater()
        self.app.processEvents()

    def create(self, body, width=1366, height=712):
        component = QQmlComponent(self.engine)
        component.setData(
            ("import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
             "Window { width: %d; height: %d; color: Theme.bg\n%s\n}" % (width, height, body)).encode(),
            QUrl("inline:porte-visuelle.qml"),
        )
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self.objects.extend((component, window))
        window.show()
        QTest.qWait(500)
        return window

    def page(self, width=1366, height=712):
        return self.create("SessionsPage { anchors.fill: parent; anchors.margins: 16 }", width, height)

    def hover(self, window, item):
        pos = item.mapToScene(QPointF(item.width() / 3, item.height() / 2)).toPoint()
        QTest.mouseMove(window, pos)
        QTest.qWait(320)

    def test_une_seule_action_visible_hors_survol_et_pleine(self):
        window = self.page()
        rows = visible_named(window, "takeRow")
        self.assertEqual(len(rows), 5)
        QTest.mouseMove(window, rows[0].mapToScene(QPointF(-40, -40)).toPoint())
        QTest.qWait(320)
        actions = visible_named(window, "takeActionButton")
        seen = [b for b in actions if shown(b)]
        # Sixième juge puis lot T6 : l'en-tête porte déjà ce geste
        # (« Synchroniser la prise 3 »), la ligne ne le répète plus hors survol.
        header = [b for b in visible_named(window, "sessionNextStepButton") if shown(b)]
        self.assertEqual([b.property("text") for b in header], ["Synchroniser la prise 3"])
        self.assertEqual([b.property("text") for b in seen], [],
                         "hors survol, aucun bouton de ligne ne double l'en-tête")
        # Lot S : plus de geste caché hors survol. Le menu « … » et la croix
        # de retrait sont visibles sur chaque ligne.
        self.assertEqual(len([b for b in visible_named(window, "takeMoreButton") if shown(b)]), 5,
                         "le menu « … » est visible sur chaque ligne")
        self.assertEqual(len([b for b in visible_named(window, "takeRemoveButton") if shown(b)]), 5,
                         "la croix de retrait est visible sur chaque ligne")
        # Ligne de l'étape suivante : fond et bordure accent (deux signes).
        nxt = rows[2]
        self.assertEqual(nxt.property("color").name(), "#16233b")
        self.assertEqual(round(self._border_width(nxt)), 1)

        # Survol d'une autre ligne : son bouton et son « … » arrivent, en fondu.
        self.hover(window, rows[0])
        self.assertTrue(shown(visible_named(window, "takeActionButton")[0]))
        self.assertTrue(shown(visible_named(window, "takeMoreButton")[0]))
        solid = [b for b in visible_named(window, "takeActionButton") if shown(b) and b.property("solid")]
        # Le bouton plein de ce geste est dans l'en-tête (sixième juge).
        self.assertEqual(len(solid), 0, "aucun bouton plein en double sur les lignes, même au survol")
        self.assertEqual(self.warnings, [])

    def _border_width(self, rect):
        from PySide6.QtQml import QQmlExpression, qmlContext

        expr = QQmlExpression(qmlContext(rect), rect, "border.width")
        value = expr.evaluate()
        return value[0] if isinstance(value, tuple) else value

    def test_statut_en_pastille_coloree_et_mesures_en_chiffres(self):
        window = self.page()
        pills = visible_named(window, "takeSyncStatus")
        self.assertEqual([p.property("word") for p in pills],
                         ["Mesurée", "Mesurée", "À synchroniser", "À synchroniser", "À synchroniser"])
        self.assertEqual(pills[0].property("fg").name(), "#4ade80")
        self.assertEqual(pills[2].property("fg").name(), WARN)
        self.assertNotEqual(pills[0].property("bg").alpha(), 0, "fond coloré")
        counts = visible_named(window, "takeMeasureCount")
        self.assertEqual([c.property("text") for c in counts], ["24", "8", "0", "0", "0"])
        self.assertGreaterEqual(counts[0].property("font").pixelSize(), 20)

    def test_mesuree_a_une_autre_resolution_reste_mesuree_en_vert(self):
        """Lot G (12/12/2026) : une prise mesurée avec une mire d'une autre
        résolution est « Mesurée », en vert, comme les autres ; plus de
        « Mesurée · longueurs douteuses » en ambre (huitième retour, retiré)."""
        from src.controllers import session_controller as session_module

        self.assertFalse(hasattr(session_module, "TAKE_MEASURED_DOUBT_WORD"))
        self.sessions._detail()["takes"][1]["resolutionDetail"] = "Calibration en 96 × 64, vidéos 64 × 48"
        window = self.page()
        pills = visible_named(window, "takeSyncStatus")
        for pill in pills[:2]:
            self.assertEqual(pill.property("word"), "Mesurée")
            self.assertEqual(pill.property("fg").name(), "#4ade80")
        self.assertNotIn(WARN, [p.property("fg").name() for p in pills[:2]])
        self.assertEqual(self.warnings, [])

    def test_bouton_de_ligne_ne_recouvre_jamais_le_nombre_de_mesures(self):
        """Juge final du 07/12/2026, 1366 et 1440 px : le bouton de la ligne
        recouvrait le nombre de mesures. Lot G : son libellé est le remède de
        la règle (« Mesurer »), toujours court ; il reste à droite du nombre
        et du statut à toutes les largeurs."""
        for width in (1000, 1070, 2200):
            window = self.page(width)
            count = visible_named(window, "takeMeasureCount")[0]
            button = visible_named(window, "takeActionButton")[0]
            pill = visible_named(window, "takeSyncStatus")[0]
            count_right = count.mapToScene(QPointF(0, 0)).x() + count.property("contentWidth")
            button_left = button.mapToScene(QPointF(0, 0)).x()
            self.assertEqual(count.property("text"), "24")
            self.assertGreaterEqual(button_left, count_right, f"{width} : le bouton recouvre le nombre")
            pill_right = pill.mapToScene(QPointF(pill.width(), 0)).x()
            self.assertGreaterEqual(button_left, pill_right, f"{width} : le bouton recouvre le statut")
            self.assertEqual(button.property("text"), "Mesurer")
            if width == 2200:
                self.assertEqual(round(button.width()), 184, "page large : le bouton à sa largeur")
            window.close()
        self.assertEqual(self.warnings, [])

    def test_vignette_cadre_neutre_puis_image_en_fondu(self):
        import cv2

        tmp = tempfile.TemporaryDirectory(prefix="vignette_qml_")
        self.addCleanup(tmp.cleanup)
        jpg = Path(tmp.name) / "vignette.jpg"
        cv2.imwrite(str(jpg), np.full((108, 192, 3), 180, dtype=np.uint8))
        window = self.page()
        thumbs = visible_named(window, "takeThumbnail")
        self.assertEqual(len(thumbs), 5)
        self.assertEqual((round(thumbs[0].width()), round(thumbs[0].height())), (96, 54))
        images = visible_named(window, "takeThumbnailImage")
        self.assertTrue(all(i.opacity() == 0 for i in images), "cadre neutre sans vignette")

        self.sessions._details["s-recif"]["takes"][0]["thumbnailUrl"] = QUrl.fromLocalFile(str(jpg)).toString()
        self.sessions.selectedChanged.emit()
        samples = []
        for _ in range(40):
            QTest.qWait(15)
            imgs = visible_named(window, "takeThumbnailImage")
            samples.append(imgs[0].opacity())
        self.assertEqual(samples[-1], 1.0)
        self.assertTrue(any(0.0 < s < 1.0 for s in samples), f"pas de fondu : {samples}")
        self.assertEqual(visible_named(window, "takeThumbnailImage")[1].opacity(), 0.0)

    def test_exporter_la_session_une_seule_fois(self):
        window = self.page()
        exports = [t for t in visible_texts(window) if t.property("text") == "Exporter la session"]
        self.assertEqual(len(exports), 1)
        # Étape suivante = exporter : l'en-tête s'efface, le bloc 3 la porte.
        self.sessions._details["s-recif"]["next"] = {"label": "Exporter la session", "kind": "export", "pairId": ""}
        self.sessions.selectedChanged.emit()
        QTest.qWait(200)
        exports = [t for t in visible_texts(window) if t.property("text") == "Exporter la session"]
        self.assertEqual(len(exports), 1, "un seul « Exporter la session »")
        primaries = [i for i in tree(window) if i.property("isPrimaryAction") is True and shown(i)]
        self.assertEqual([p.objectName() for p in primaries], ["exportSessionButton"])

    def test_grand_ecran_monte_d_un_cran_et_remplit_la_hauteur(self):
        small = self.page(1366, 712)
        title = visible_named(small, "sessionTitle")[0]
        self.assertEqual(title.property("font").pixelSize(), 32)
        self.assertEqual(round(visible_named(small, "takeRow")[0].height()), 64)
        small.close()

        big = self.page(2560, 1400)
        title = visible_named(big, "sessionTitle")[0]
        self.assertGreaterEqual(title.property("font").pixelSize(), 34)
        row = visible_named(big, "takeRow")[0]
        self.assertGreaterEqual(round(row.height()), 72)
        pills = visible_named(big, "takeSyncStatus")
        self.assertGreaterEqual(pills[0].property("textSize"), 16)
        # Bas du bloc export au bas de la page (à la marge près) : pas de vide.
        export = visible_named(big, "exportBlock")[0]
        bottom = export.mapToScene(QPointF(0, export.height())).y()
        self.assertGreaterEqual(bottom, 1400 - 16 - 24 - 2)
        takes = visible_named(big, "takesBlock")[0]
        self.assertGreater(takes.height(), takes.property("implicitHeight") + 40, "le bloc des prises s'étire")

    def test_barre_sans_session_neutre(self):
        self.sessions.set_active("")
        window = self.create("SessionBar { width: parent.width }", height=120)
        bar = visible_named(window, "sessionBar")[0]
        self.assertEqual(bar.property("color").name(), "#11181f", "fond panneau")
        title = visible_named(window, "sessionBarEmptyTitle")[0]
        self.assertNotEqual(title.property("color").name(), WARN, "pas une alerte jaune")
        self.assertNotEqual(title.property("font").weight(), QFont.Weight.DemiBold)
        icon = visible_named(window, "sessionBarEmptyIcon")[0]
        self.assertEqual(icon.property("name"), "folder")
        warn_texts = [t for t in visible_texts(window) if t.property("color").name() == WARN]
        self.assertEqual(warn_texts, [])
        self.assertTrue(visible_named(window, "sessionBarChooseButton"))


# ── Synchronisation et Calibration, sur les vrais contrôleurs ───────────


import test_video_layout_qml as vl  # noqa: E402

MONO = re.compile(r"consol|mono|courier", re.IGNORECASE)


class SyncCalibPorteVisuelleTest(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def setUp(self):
        self.warnings.clear()

    def _window(self, template, width, height):
        return vl.VideoLayoutQmlTest._window(self, template, width, height)

    def test_synchronisation_sans_majuscules_a_chasse_fixe_ni_anglais(self):
        self.controller.currentPage = 2
        sync = self.controller.sync()
        saved = (sync._left, sync._right, sync._step, sync._sync_offset)
        saved_sizes = (sync._left_w, sync._left_h, sync._right_w, sync._right_h)
        sync._left, sync._right = "g.mp4", "d.mp4"
        sync.bothVideosSelectedChanged.emit()
        # Droite en 4/3 dans une place taillée pour le 16/9 de gauche : sans
        # cadre au format, des bandes grises apparaîtraient de chaque côté.
        sync._left_w, sync._left_h, sync._right_w, sync._right_h = 1920, 1080, 1440, 1080
        sync.leftMetaChanged.emit()
        sync.rightMetaChanged.emit()
        ratios = {"syncLeftPanel": 16 / 9, "syncRightPanel": 4 / 3}
        sync._sync_offset = 14
        sync.syncOffsetChanged.emit()
        sync._step = 2
        sync.stepChanged.emit()
        try:
            for width, height in ((1366, 768), (2560, 1440)):
                window = self._window(vl.SYNC_QML, width, height)
                shell = window.findChild(QQuickItem, "syncShell")
                from PySide6.QtCore import QMetaObject

                QMetaObject.invokeMethod(shell, "openSide")
                QTest.qWait(450)
                texts = visible_texts(window)
                shouting = [t.property("text") for t in texts
                            if MONO.search(t.property("font").family())
                            and re.search(r"[A-ZÉÈ]{3,}", str(t.property("text")))]
                self.assertEqual(shouting, [], width)
                english = [t.property("text") for t in texts
                           if re.search(r"\btrim\b|\bframes?\b|\bCAM\b", str(t.property("text")), re.IGNORECASE)]
                self.assertEqual(english, [], width)
                badges = [t.property("text") for t in visible_named(window, "syncSideBadge")]
                self.assertEqual(sorted(badges), ["Caméra droite", "Caméra gauche"])
                summary = visible_named(window, "syncOffsetSummary")[0]
                self.assertTrue(summary.property("text").startswith("Décalage : +14 images"))
                self.assertFalse(MONO.search(summary.property("font").family()))
                # Cadre au format de la vidéo, centré dans sa place : pas de bande.
                for panel_name, ratio in ratios.items():
                    panel = window.findChild(QQuickItem, panel_name)
                    frame = [i for i in tree(window) if i.objectName() == "syncVideoFrame"
                             and i.parentItem().parentItem() == panel][0]
                    slot = frame.parentItem()
                    self.assertAlmostEqual(frame.width() / frame.height(), ratio, delta=0.02, msg=panel_name)
                    self.assertTrue(abs(frame.width() - slot.width()) < 1.5
                                    or abs(frame.height() - slot.height()) < 1.5)
                    self.assertAlmostEqual(frame.x() * 2 + frame.width(), slot.width(), delta=2.0)
                    self.assertAlmostEqual(frame.y() * 2 + frame.height(), slot.height(), delta=2.0)
                window.close()
        finally:
            sync._left_w, sync._left_h, sync._right_w, sync._right_h = saved_sizes
            sync.leftMetaChanged.emit()
            sync.rightMetaChanged.emit()
            sync._left, sync._right, sync._step, sync._sync_offset = saved
            sync.bothVideosSelectedChanged.emit()
            sync.stepChanged.emit()
            sync.syncOffsetChanged.emit()

    def test_calibration_en_clair_details_techniques_replies(self):
        self.controller.currentPage = 3
        calib = self.controller.calibration()
        saved = calib._left
        calib._left = "D:/terrain/mire/LEFT_Runcam6_0004.MP4"
        calib.leftVideoChanged.emit()
        try:
            window = self._window(vl.CALIB_QML, 1366, 768)
            plain = visible_named(window, "calibMirePlain")[0]
            self.assertTrue(plain.property("text").startswith("Mire : "), plain.property("text"))
            jargon = [t.property("text") for t in visible_texts(window)
                      if re.search(r"DICT_|OpenCV|rafale|saut \d|:/|:\\\\", str(t.property("text")))]
            self.assertEqual(jargon, [], "ni jargon ni chemins sur la page")
            # Lot R : « Détails techniques » répétait les réglages du panneau
            # de gauche ; le dépliant est retiré, les réglages y restent.
            for retired in ("calibTechLine", "calibTechDetails", "calibTechDetailsToggle"):
                self.assertIsNone(window.findChild(QQuickItem, retired), retired)
            side = (vl.APP_ROOT / "qml" / "components" / "ContextSidePanel.qml").read_text(encoding="utf-8")
            self.assertIn("value: Settings.charucoSummary", side)
            self.assertIn("value: Settings.calibSettingsSummary", side)
            texts = [t.property("text") for t in visible_texts(window)]
            self.assertIn("Focale gauche / droite", texts)
            self.assertFalse([t for t in texts if "Focale G / D" in t or "RMSE stéréo" in t])
            window.close()
        finally:
            calib._left = saved
            calib.leftVideoChanged.emit()

    def test_calibration_console_alignee_sur_les_resultats(self):
        # Lot S : la console de Calibration est retirée ; la colonne des
        # résultats descend jusqu'au bas de la page.
        self.controller.currentPage = 3
        window = self._window(vl.CALIB_QML, 1920, 1080)
        self.assertIsNone(vl.find_visible(window, "calibConsole"))
        column = vl.find_visible(window, "calibResultsColumn")
        self.assertIsNotNone(column)
        bottom = column.mapToScene(QPointF(0, column.height())).y()
        self.assertGreater(bottom, window.height() - 80)
        window.close()


if __name__ == "__main__":
    unittest.main()
