"""Bascule par une pastille de la barre de session (retour terrain).

Relevé à l'écran : après un clic sur « Prise 2 », rien ne se redessinait
pendant 500 à 640 ms, puis les vidéos changeaient avant la barre et le titre ;
une fois, la barre est restée sur « Prise 2 » alors que Mesure montrait la
Prise 1. Attendu : la pastille et le titre basculent tout de suite (état
« chargement »), la copie de l'établi se fait hors du fil de l'interface, et
l'état final est le même partout, même après des clics rapprochés.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402,F401 - avant cv2
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
FV_ROOT = REPO_ROOT / "annotations"
for candidate in (APP_ROOT, REPO_ROOT, FV_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import src  # noqa: E402

for namespace_part in (APP_ROOT / "src", FV_ROOT / "src"):
    if str(namespace_part) not in src.__path__:
        src.__path__.append(str(namespace_part))

from src.annodb.connection import init_db  # noqa: E402
from src.controllers import session_context as sc  # noqa: E402
from src.controllers.app_controller import PAGE_MEASURE, AppController  # noqa: E402
from src.util import paths  # noqa: E402
from interface.measure_wait import wait_measure_open  # noqa: E402

FPS = 30.0
SESSION_BAR = APP_ROOT / "qml" / "components" / "SessionBar.qml"


def _write_video(path: Path, frames: int, shade: int) -> None:
    import cv2

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (64, 48))
    assert writer.isOpened(), f"encodeur indisponible pour {path}"
    for i in range(frames):
        writer.write(np.full((48, 64, 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()


class ContextChipSwitchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        # Greffon QML chargé avant OpenCV et le reste de l'application : chargé
        # après, Windows refuse sa DLL (« procédure introuvable »).
        from PySide6.QtCore import QByteArray, QUrl

        cls._warm_engine = QQmlApplicationEngine()
        warm = QQmlComponent(cls._warm_engine)
        warm.setData(QByteArray(b"import QtQml\nQtObject {}\n"), QUrl())
        cls._warm_object = warm.create()
        assert cls._warm_object is not None, warm.errorString()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="context_chip_switch_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.cam = self.root / "camera_parameters"
        self.cam.mkdir()
        from src.annodb.rectify import ENV_CAMERA_PARAMS

        for name, value in (
            (ENV_CAMERA_PARAMS, str(self.cam)),
            ("FISH_VISION_DB", str(self.root / "annotations.db")),
            ("AQUAMEASURE_STORAGE_CONFIG", str(self.root / "storage.json")),
            ("FISH_VISION_SETTINGS", str(self.root / "settings.json")),
        ):
            self._set_env(name, value)
        from src.annodb import storage_config

        storage_config.invalidate_cache()
        self.addCleanup(storage_config.invalidate_cache)
        orig_dir = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: self.cam)
        self.addCleanup(setattr, paths, "camera_params_dir", orig_dir)
        init_db(self.root / "annotations.db", seed=True)
        self.videos = {}
        for shade, (name, frames) in enumerate((("L1", 40), ("R1", 40), ("L2", 30), ("R2", 30))):
            path = self.root / f"{name}.mp4"
            _write_video(path, frames, 30 * shade)
            self.videos[name] = str(path)
        self.ctrl = AppController()
        self.app.processEvents()
        import fish_annotate as fa

        self.sid = fa.create_session(site="Récif A", session_date="2026-10-20")["session_id"]
        fa.attach_media_pair(self.sid, self.videos["L1"], self.videos["R1"], frame_offset=3)
        fa.attach_media_pair(self.sid, self.videos["L2"], self.videos["R2"])
        S = self.sessions
        S.refresh()
        S.selectSession(S._sessions.index_of(self.sid))
        self.app.processEvents()
        self.take_1, self.take_2 = [p["pair_id"] for p in fa.get_session(self.sid)["pairs"]]
        self.assertTrue(S.activateTake(self.take_1))
        np.save(self.cam / "sync_frames.npy", np.asarray([2, 5], dtype=np.int64))
        self.ctrl.currentPage = PAGE_MEASURE
        self.app.processEvents()
        wait_measure_open(self.ctrl.measure())
        self.assertEqual(self.ctrl.measure().leftVideo, self.videos["L1"])

    def tearDown(self):
        self.sessions.waitContextLoaded(10.0)
        self.app.processEvents()
        # Fermeture comme l'application (aboutToQuit) : les fils de fond qui
        # tiennent la base sont arrêtés et attendus avant d'effacer le dossier.
        self.ctrl.data().shutdown()
        self.ctrl.measure().resetForNewSession()
        # Une ouverture en vol est attendue, ses lecteurs rendus (WinError 32
        # sur R1.mp4 au nettoyage, 18/12/2026).
        self.ctrl.measure().shutdown()
        self.ctrl.deleteLater()
        self.app.processEvents()
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    def _set_env(self, name: str, value: str) -> None:
        previous = os.environ.get(name)
        os.environ[name] = value
        if previous is None:
            self.addCleanup(os.environ.pop, name, None)
        else:
            self.addCleanup(os.environ.__setitem__, name, previous)

    @property
    def sessions(self):
        return self.ctrl.sessions()

    def _click(self, label: str) -> bool:
        chip = next(c for c in self.sessions.contextChips if c["label"] == label)
        return self.sessions.requestContext(chip["kind"], chip["pairId"])

    def _assert_coherent(self, label: str, left: str, right: str) -> None:
        S = self.sessions
        self.assertTrue(S.waitContextLoaded(10.0), "bascule jamais terminée")
        self.app.processEvents()
        wait_measure_open(self.ctrl.measure())
        active = json.loads((self.cam / sc.CONTEXT_FILE).read_text(encoding="utf-8"))
        expected_pair = {"Prise 1": self.take_1, "Prise 2": self.take_2}[label]
        self.assertEqual((active["kind"], active["pair_id"], active["state"]),
                         (sc.KIND_TAKE, expected_pair, sc.STATE_READY))
        self.assertEqual(S.activeContext["label"], label)
        self.assertFalse(S.activeContext["loading"])
        self.assertFalse(S.contextLoading)
        actives = [c["label"] for c in S.contextChips if c["state"] == "active"]
        self.assertEqual(actives, [label], "une seule pastille active, la bonne")
        self.assertFalse(any(c["loading"] for c in S.contextChips))
        self.assertEqual(sc.read_videos(self.cam), (left, right))
        self.assertEqual(self.ctrl.measure().leftVideo, left, "Mesure montre une autre prise")
        self.assertEqual(self.ctrl.measure().rightVideo, right)
        self.assertEqual(self.ctrl.sync().leftVideo, left)

    def test_la_pastille_et_le_titre_basculent_avant_les_videos(self):
        S = self.sessions
        self.assertTrue(self._click("Prise 2"))
        # Aucun tour de boucle encore : la barre dit déjà « Prise 2 · chargement »,
        # Mesure n'a pas encore été relu (le travail lourd vient après).
        self.assertEqual(S.activeContext["label"], "Prise 2")
        self.assertTrue(S.activeContext["loading"])
        chip = next(c for c in S.contextChips if c["label"] == "Prise 2")
        self.assertEqual((chip["state"], chip["loading"]), ("active", True))
        self.assertEqual(self.ctrl.measure().leftVideo, self.videos["L1"])
        self._assert_coherent("Prise 2", self.videos["L2"], self.videos["R2"])

    def test_les_images_affichees_suivent_la_synchro_de_la_prise(self):
        """Troisième juge (30/11/2026) : Mesure de la prise 2 (décalage 0),
        étiquettes « image 30 » et « image 44 », le décalage de la prise 1.
        Les images absolues gauche/droite liées en QML (étiquettes des vues,
        lecteurs) doivent suivre la synchro de la prise chargée, même quand
        l'index de la frise ne change pas (0 -> 0)."""
        from PySide6.QtCore import QByteArray, QUrl

        measure = self.ctrl.measure()
        component = QQmlComponent(self._warm_engine)
        component.setData(QByteArray(
            b"import QtQml\nQtObject {\n property var m\n"
            b" property int left: m ? m.leftAbsFrame : -1\n"
            b" property int right: m ? m.rightAbsFrame : -1\n}\n"), QUrl())
        bound = component.create()
        self.assertIsNotNone(bound, component.errorString())
        bound.setProperty("m", measure)

        def fresh():
            left = int(measure.leftAbsFrameAt(int(measure.frameIndex)))
            return left, left + int(measure.syncOffset)

        self.assertEqual((bound.property("left"), bound.property("right")), fresh())
        before = fresh()
        self.assertEqual(before[1] - before[0], 3, "prise 1 : synchro (2, 5)")
        self.assertTrue(self._click("Prise 2"))
        self._assert_coherent("Prise 2", self.videos["L2"], self.videos["R2"])
        self.assertEqual(int(measure.frameIndex), 0)
        self.assertNotEqual(fresh(), before, "la prise 2 a une autre synchro")
        self.assertEqual((bound.property("left"), bound.property("right")), fresh(),
                         "étiquettes et lecteurs restés sur la synchro de la prise 1")
        self.assertTrue(self._click("Prise 1"))
        self._assert_coherent("Prise 1", self.videos["L1"], self.videos["R1"])
        self.assertEqual((bound.property("left"), bound.property("right")), before)
        bound.setProperty("m", None)

    def test_clics_rapides_prise_1_prise_2_prise_1(self):
        self.assertTrue(self._click("Prise 2"))
        self.assertTrue(self._click("Prise 1"))
        self.assertTrue(self._click("Prise 2"))
        self.assertTrue(self._click("Prise 1"))
        self._assert_coherent("Prise 1", self.videos["L1"], self.videos["R1"])
        # La synchro de la prise 1 a survécu aux allers-retours.
        self.assertEqual(sc.read_sync_frames(self.cam), (2, 5))

    def test_clics_rapides_avec_la_boucle_qui_tourne_entre_deux(self):
        S = self.sessions
        for label in ("Prise 2", "Prise 1", "Prise 2"):
            self.assertTrue(self._click(label))
            for _ in range(3):
                self.app.processEvents()
        self._assert_coherent("Prise 2", self.videos["L2"], self.videos["R2"])
        self.assertTrue(self._click("Prise 1"))
        S.waitContextLoaded(10.0)
        self.assertEqual(sc.read_sync_frames(self.cam), (2, 5))

    def _qml_mirror(self):
        """Ce que lit vraiment une liaison QML (barre de session) sur `Sessions`."""
        from PySide6.QtCore import QByteArray, QUrl

        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("Sessions", self.sessions)
        component = QQmlComponent(engine)
        component.setData(QByteArray(
            b"import QtQml\nQtObject {\n"
            b"  property var chips: Sessions.contextChips\n"
            b"  property var context: Sessions.activeContext\n}\n"
        ), QUrl())
        mirror = component.create()
        self.assertIsNotNone(mirror, component.errorString())
        # Le moteur vit autant que le test (sinon il emporte l'objet QML).
        self._qml_keep = (engine, component, mirror)
        self.addCleanup(engine.deleteLater)

        def read():
            chips = mirror.property("chips")
            chips = chips.toVariant() if hasattr(chips, "toVariant") else chips
            ctx = mirror.property("context")
            ctx = ctx.toVariant() if hasattr(ctx, "toVariant") else ctx
            active = [c["label"] for c in chips if c["state"] == "active"]
            return active, ctx.get("label"), bool(ctx.get("loading"))

        return mirror, read

    def test_le_qml_lit_l_etat_courant_pas_le_precedent(self):
        # Les liaisons QML sont prévenues avant les slots Python : un cache
        # vidé par un slot laissait la barre en retard d'une bascule.
        _mirror, read = self._qml_mirror()
        self.assertEqual(read(), (["Prise 1"], "Prise 1", False))
        self.assertTrue(self._click("Prise 2"))
        self.assertEqual(read(), (["Prise 2"], "Prise 2", True))
        self.sessions.waitContextLoaded(10.0)
        self.assertEqual(read(), (["Prise 2"], "Prise 2", False))
        self.assertTrue(self.sessions.activateTake(self.take_1))
        self.assertEqual(read(), (["Prise 1"], "Prise 1", False))

    def test_la_barre_passe_par_la_bascule_sans_figer(self):
        text = SESSION_BAR.read_text(encoding="utf-8")
        self.assertIn("Sessions.requestContext(", text)
        self.assertIn("sessionChipLoading", text)


if __name__ == "__main__":
    unittest.main()
