"""Message de résolution : il dit juste et ne gêne pas (recette finale du 29/11/2026).

1. La même calibration était annoncée « faite vers 2280 × 784 » pour la
   prise 1 et « vers 1920 × 1080 » pour la prise 2 : `calib_resolution`
   rendait le premier côté fautif sans le nommer. Chaque côté en cause est
   désormais nommé (« caméra gauche », « caméra droite »), avec les deux
   tailles. Valeurs réelles de l'archive de la recette (centres optiques
   (977,5 ; 481,6) à gauche, (1140,0 ; 391,9) à droite), prise 1 en
   1920 × 1080, prise 2 en 1920 × 1440.
2. Le message de la prise 2 restait sur la prise 1 puis suivait sur
   Sessions, Bilan et Données, où il couvrait les boutons d'export
   (`04a-bilan-1920`, `05-export-coco`). Un message propre à une prise part
   quand on quitte cette prise ou la page Mesure ; il ne s'affiche pas hors
   de Mesure ; et la place qu'un message prend en bas est rendue aux pages
   (`reservedHeight`, retirée par `Main.qml`).
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import Property, QMetaObject, QObject, Q_ARG, QUrl, Signal, Slot
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for _path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import main as app_main  # noqa: E402
from sessions_ui_fake import FakeApp  # noqa: E402
from src.util import calib_resolution as cr  # noqa: E402

LEFT_CENTER = (977.494267, 481.558459)    # mtx1.npy de AquaMeasure_calib.zip
RIGHT_CENTER = (1139.96297, 391.858644)   # mtx2.npy
TAKE1 = (1920, 1080)                      # gauche.MP4 / droite.MP4
TAKE2 = (1920, 1440)                      # Runcam 4:3
MEASURE_PAGE = 4
SESSIONS_PAGE = 7


def _write_archive_calibration(directory: Path) -> None:
    for name, (cx, cy) in (("mtx1.npy", LEFT_CENTER), ("mtx2.npy", RIGHT_CENTER)):
        np.save(directory / name, np.array([[1737.7, 0.0, cx], [0.0, 1725.2, cy], [0.0, 0.0, 1.0]]))


class CoteNommeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cam = Path(self._tmp.name)
        _write_archive_calibration(self.cam)
        cr._SIZE_CACHE.clear()

    # Lot G (12/12/2026) : il ne reste que le détail (`describe`), sans phrase
    # d'alerte (`take_warning` et les gabarits « mesures fausses » sont retirés).

    def _describe(self, size):
        with patch.object(cr, "video_size", lambda path: size):
            return cr.describe(self.cam, "g.mp4", "d.mp4")

    def test_prise_1_seule_la_camera_droite(self):
        found = self._describe(TAKE1)
        self.assertEqual(found["sides"], [cr.SIDE_RIGHT])
        self.assertIn("caméra droite", found["detail"])
        self.assertIn("2280\u00a0×\u00a0784", found["detail"])
        self.assertIn("1920\u00a0×\u00a01080", found["detail"])
        self.assertIn("la caméra gauche concorde", found["detail"])
        self.assertEqual(set(found), {"kind", "detail", "sides"}, "plus de phrase d'alerte")

    def test_prise_2_les_deux_cameras_et_leurs_tailles(self):
        found = self._describe(TAKE2)
        self.assertEqual(found["sides"], [cr.SIDE_LEFT, cr.SIDE_RIGHT])
        detail = found["detail"]
        self.assertIn("1920\u00a0×\u00a01080 (caméra gauche)", detail)
        self.assertIn("2280\u00a0×\u00a0784 (caméra droite)", detail)
        self.assertIn("vidéos 1920\u00a0×\u00a01440", detail)

    def test_les_deux_cotes_identiques_gardent_la_phrase_courte(self):
        np.save(self.cam / "mtx2.npy", np.load(self.cam / "mtx1.npy"))
        found = self._describe(TAKE2)
        self.assertIn("1920\u00a0×\u00a01080 (caméras gauche et droite)", found["detail"])
        self.assertFalse(hasattr(cr, "take_warning"))


class FakeMeasure(QObject):
    leftVideoChanged = Signal()
    videoMetaChanged = Signal()

    def __init__(self):
        super().__init__()
        self._left = ""
        self._text = ""

    def set_take(self, left: str, text: str) -> None:
        self._left, self._text = left, text
        self.leftVideoChanged.emit()
        self.videoMetaChanged.emit()

    @Property(str, notify=leftVideoChanged)
    def leftVideo(self):
        return self._left

    @Slot(str, result=bool)
    def isTakeNotice(self, text):  # noqa: N802 - contrat de MeasureController
        return bool(self._text) and str(text).strip() == self._text


# Messages propres à une prise (`MeasureController.notify`). Lot G : celui de
# la résolution n'existe plus ; la règle « il part avec sa prise » reste.
TEXT_TAKE1 = "3 cadres de la prise 1 n'ont pas pu être relus."
TEXT_TAKE2 = "3 cadres de la prise 2 n'ont pas pu être relus."


class MessageDePriseQmlTest(unittest.TestCase):
    """Vrai `NoticeHost`, thème réel ; faux `App` et `Measure` (leur contrat)."""

    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.app = QApplication.instance() or QApplication([])
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)

    def setUp(self):
        self.app_ctx = FakeApp()
        self.measure = FakeMeasure()
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.qml_root))
        for name, value in (("App", self.app_ctx), ("Measure", self.measure),
                            ("AppSansFont", "Segoe UI"), ("AppMonoFont", "Consolas")):
            self.engine.rootContext().setContextProperty(name, value)
        self.app_ctx.currentPage = MEASURE_PAGE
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
            QUrl("inline:notice-prise.qml"))
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self.objects.extend((component, window))
        window.show()
        QTest.qWait(300)
        return window

    def push(self, host, kind, text):
        QMetaObject.invokeMethod(host, "push", Q_ARG("QVariant", kind), Q_ARG("QVariant", text),
                                 Q_ARG("QVariant", ""))
        QTest.qWait(40)

    def shown(self, host):
        current = host.property("current")
        if current is None:
            return None
        return current.toVariant()["text"] if hasattr(current, "toVariant") else current["text"]

    def host(self):
        window = self.create("NoticeHost { id: host; objectName: 'host' }")
        return window, window.findChild(QObject, "host")

    def test_le_message_d_une_prise_part_avec_elle(self):
        _window, host = self.host()
        self.measure.set_take("prise2.mp4", TEXT_TAKE2)
        self.push(host, "warning", TEXT_TAKE2)
        self.assertEqual(self.shown(host), TEXT_TAKE2)
        # On passe à la prise 1 : le message de la prise 2 part, le sien vient.
        self.measure.set_take("prise1.mp4", TEXT_TAKE1)
        self.push(host, "warning", TEXT_TAKE1)
        QTest.qWait(450)
        self.assertEqual(self.shown(host), TEXT_TAKE1)
        self.assertEqual(host.property("pendingCount"), 0, "rien de la prise 2 en attente")

    def test_quitter_mesure_retire_le_message_de_la_prise(self):
        _window, host = self.host()
        self.measure.set_take("prise2.mp4", TEXT_TAKE2)
        self.push(host, "warning", TEXT_TAKE2)
        self.push(host, "warning", "Disque presque plein")
        self.app_ctx.currentPage = SESSIONS_PAGE
        QTest.qWait(450)
        self.assertEqual(self.shown(host), "Disque presque plein",
                         "une attention de la fenêtre reste, celle de la prise part")
        self.assertEqual(host.property("pendingCount"), 0)

    def test_en_attente_derriere_une_attention_il_part_aussi(self):
        # Recette : « +1 message » portait le message de la prise 2 derrière
        # une attention de la fenêtre ; il ressortait plus tard, ailleurs.
        _window, host = self.host()
        self.push(host, "warning", "Disque presque plein")
        self.measure.set_take("prise2.mp4", TEXT_TAKE2)
        self.push(host, "warning", TEXT_TAKE2)
        self.assertEqual(host.property("pendingCount"), 1)
        self.measure.set_take("prise1.mp4", "")
        QTest.qWait(60)
        self.assertEqual(host.property("pendingCount"), 0, "changer de prise le retire de la file")
        self.measure.set_take("prise2.mp4", TEXT_TAKE2)
        self.push(host, "warning", TEXT_TAKE2)
        self.assertEqual(host.property("pendingCount"), 1)
        self.app_ctx.currentPage = SESSIONS_PAGE
        QTest.qWait(60)
        self.assertEqual(host.property("pendingCount"), 0, "quitter Mesure le retire de la file")
        self.assertEqual(self.shown(host), "Disque presque plein")

    def test_une_information_de_prise_passe_seule_une_attention_reste(self):
        # Lot G : plus de cas à part pour le message de résolution. Une
        # information passe seule ; une attention reste jusqu'à ce qu'on la
        # ferme, ou que sa prise soit quittée.
        window = self.create("NoticeHost { id: host; objectName: 'host'; autoHideMs: 400 }")
        host = window.findChild(QObject, "host")
        self.measure.set_take("prise1.mp4", TEXT_TAKE1)
        self.push(host, "info", TEXT_TAKE1)
        self.assertEqual(self.shown(host), TEXT_TAKE1)
        QTest.qWait(1000)
        self.assertIsNone(self.shown(host), "il ne prend pas la place des pages")
        self.assertEqual(host.property("reservedHeight"), 0)
        self.push(host, "warning", TEXT_TAKE1)
        QTest.qWait(1000)
        self.assertEqual(self.shown(host), TEXT_TAKE1, "une attention ne passe pas seule")
        self.measure.set_take("prise2.mp4", "")
        QTest.qWait(450)
        self.assertIsNone(self.shown(host), "elle part avec sa prise")
        host_qml = (Path(__file__).resolve().parents[2] / "src" / "interface" / "qml" / "components" / "NoticeHost.qml").read_text(
            encoding="utf-8")
        self.assertNotIn("calibrationMismatchText", host_qml)

    def test_hors_de_mesure_le_message_d_une_prise_ne_s_affiche_pas(self):
        _window, host = self.host()
        self.app_ctx.currentPage = SESSIONS_PAGE
        self.measure.set_take("prise2.mp4", TEXT_TAKE2)
        self.push(host, "warning", TEXT_TAKE2)
        QTest.qWait(300)
        self.assertIsNone(self.shown(host))

    def test_la_place_du_message_est_rendue_aux_pages(self):
        window, host = self.host()
        self.assertEqual(host.property("reservedHeight"), 0)
        self.push(host, "warning", "Disque presque plein")
        QTest.qWait(300)
        card = next(o for o in window.findChildren(QObject) if o.objectName() == "noticeCard")
        top = card.mapToScene(card.boundingRect().topLeft()).y()
        self.assertGreaterEqual(window.height() - host.property("reservedHeight"), 0)
        self.assertLessEqual(window.height() - host.property("reservedHeight"), top,
                             "les pages s'arrêtent au-dessus du message")
        QMetaObject.invokeMethod(host, "dismiss")
        QTest.qWait(400)
        self.assertEqual(host.property("reservedHeight"), 0)

    def test_page_mesure_de_main_est_celle_du_controleur(self):
        from src.controllers.app_controller import PAGE_MEASURE

        _window, host = self.host()
        self.assertEqual(host.property("measurePage"), PAGE_MEASURE)

    def test_main_retire_la_place_du_message_aux_pages(self):
        main = (Path(__file__).resolve().parents[2] / "src" / "interface" / "qml" / "Main.qml").read_text(encoding="utf-8")
        stack = main[main.index('objectName: "pageStack"'):]
        self.assertIn("anchors.bottomMargin: noticeHost.reservedHeight", stack[:600])


class FakeData(QObject):
    """Contrat de `DataController` lu par `NoticeHost` pour le poisson en cours."""
    draftChanged = Signal()
    leaveAskChanged = Signal()

    def __init__(self):
        super().__init__()
        self.pending = True

    @Property(str, constant=True)
    def unsavedFishText(self):
        from src.controllers.data_controller import UNSAVED_FISH_TEXT

        return UNSAVED_FISH_TEXT

    @Slot(result=bool)
    def hasUnsavedFish(self):
        return self.pending


class PoissonEnCoursQmlTest(MessageDePriseQmlTest):
    """Huitième retour (captures 10a, 10b) : « Le poisson en cours n'est pas
    enregistré » restait après « Abandonner » et le déplacement de la prise."""

    def setUp(self):
        super().setUp()
        self.data = FakeData()
        self.engine.rootContext().setContextProperty("Data", self.data)

    def test_part_des_que_la_fiche_est_abandonnee(self):
        _window, host = self.host()
        fish = self.data.unsavedFishText
        self.app_ctx.currentPage = SESSIONS_PAGE
        self.push(host, "warning", "Disque presque plein")
        self.push(host, "warning", fish)
        self.assertEqual(host.property("pendingCount"), 1)
        # « Annuler » : la fiche reste ouverte, le refus aussi.
        self.data.leaveAskChanged.emit()
        QTest.qWait(60)
        self.assertEqual(host.property("pendingCount"), 1)
        # « Abandonner » : plus rien n'attend, le refus part.
        self.data.pending = False
        self.data.draftChanged.emit()
        QTest.qWait(60)
        self.assertEqual(host.property("pendingCount"), 0)
        self.assertEqual(self.shown(host), "Disque presque plein", "les autres messages restent")

    def test_affiche_il_part_aussi_et_reste_tant_que_la_fiche_attend(self):
        window = self.create("NoticeHost { id: host; objectName: 'host'; autoHideMs: 300 }")
        host = window.findChild(QObject, "host")
        fish = self.data.unsavedFishText
        self.app_ctx.currentPage = SESSIONS_PAGE
        self.push(host, "warning", fish)
        QTest.qWait(700)
        self.assertEqual(self.shown(host), fish, "une attention, pas un passager")
        self.data.pending = False
        self.data.leaveAskChanged.emit()
        QTest.qWait(450)
        self.assertIsNone(self.shown(host))


from interface import test_mesure_alertes_2026_11 as alertes  # noqa: E402


class TexteEnvoyeReconnuTest(alertes.CalibratedCase):
    """`NoticeHost.scopeOf` reconnaît le message d'une prise à sa phrase, celle
    que le contrôleur a envoyée (`notify`, `isTakeNotice`). Lot G : ouvrir une
    prise à une autre résolution que la mire n'envoie plus rien."""

    def test_la_phrase_envoyee_est_celle_de_la_prise(self):
        alertes._write_stereo_calibration(self.cam, center=(1350.0, 765.0))
        m, _ = alertes.CalibrationAutreResolutionTest._controller(self, (1920, 1080))
        said = []
        m.videoNotice.connect(lambda kind, text: said.append(text))
        m.loadCalibration()
        self.assertEqual(said, [], "aucun message de résolution à l'ouverture")
        self.assertIn("caméras gauche et droite", m.resolutionDetail)
        m.notify("warning", "3 cadres n'ont pas pu être relus.")
        self.assertEqual(said, ["3 cadres n'ont pas pu être relus."])
        self.assertTrue(m.isTakeNotice(said[0]))
        self.assertFalse(m.isTakeNotice("Disque presque plein"))


if __name__ == "__main__":
    unittest.main()
