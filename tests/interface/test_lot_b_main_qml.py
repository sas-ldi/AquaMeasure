"""Lot B dans la vraie fenêtre `Main.qml` et le vrai `AppController`.

Le canal unique `App.notified` arrive au message du bas ; une attention de la
fenêtre (`notifyWindow`) y reste d'une page à l'autre, celle d'une page part
avec elle ;
une confirmation demandée par un contrôleur (recalibrer, importer) s'ouvre
dans la fenêtre de `Main.qml` et répond à `App.answerConfirmation` ; le bouton
du décalage déduit lit `Sync.deriveActionLabel` (« Valider le décalage »).
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_video_layout_qml as vl  # noqa: E402
from PySide6.QtCore import QObject, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


def shown(item):
    while item is not None:
        if not item.isVisible() or item.opacity() < 0.5:
            return False
        item = item.parentItem()
    return True


class LotBMainQmlTest(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        cls.qml_main = vl.APP_ROOT / "qml" / "Main.qml"

    @classmethod
    def tearDownClass(cls):
        vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def setUp(self):
        self.warnings.clear()

    def tearDown(self):
        # Avertissements des fichiers du lot (Main.qml en a d'antérieurs,
        # liés au faux `Annotator` du banc d'essai : pas ceux-là).
        mine = ("NoticeHost", "ConfirmDialog", "noticeHost", "appConfirm", "SyncPage",
                "HomePage", "SessionsPage", "ContextSidePanel")
        self.assertEqual([w for w in self.warnings if any(m in w for m in mine)], [])

    def main_window(self, page):
        self.controller.currentPage = page
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.qml_main)))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.setProperty("visibility", 2)  # fenêtrée
        window.setWidth(1440)
        window.setHeight(900)
        window.show()
        QTest.qWait(500)
        return window

    def named(self, window, name):
        return [i for i in vl.tree(window) if i.objectName() == name and shown(i)]

    def click(self, window, item):
        pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos.toPoint())
        QTest.qWait(80)

    def _past_gesture(self, window):
        """Au-delà du délai où une attention toute fraîche suit le geste qui
        change de page (`NoticeHost.gestureMs`)."""
        host = window.findChild(QObject, "noticeHost")
        QTest.qWait(int(host.property("gestureMs")) + 200)

    def test_canal_unique_jusqu_au_message_du_bas(self):
        window = self.main_window(7)
        text = "Disque presque plein : libérez de la place avant d'enregistrer"
        self.controller.notifyWindow("warning", text, "")
        QTest.qWait(350)
        texts = [t.property("text") for t in self.named(window, "noticeText")]
        self.assertEqual(texts, [text])
        card = self.named(window, "noticeCard")[0]
        self.assertGreater(card.mapToScene(QPointF(0, 0)).y(), window.height() / 2)
        # Autre page : le message reste, il appartient à la fenêtre.
        self._past_gesture(window)
        self.controller.currentPage = 2
        QTest.qWait(200)
        self.assertEqual([t.property("text") for t in self.named(window, "noticeText")], [text])
        self.click(window, self.named(window, "noticeCloseButton")[0])
        QTest.qWait(400)
        self.assertEqual(self.named(window, "noticeText"), [])

    def test_une_attention_de_page_part_avec_sa_page(self):
        window = self.main_window(7)
        self.controller.notify("warning", "Patientez : la vidéo est en cours d'enregistrement", "")
        QTest.qWait(350)
        self.assertEqual(len(self.named(window, "noticeText")), 1)
        self._past_gesture(window)
        self.controller.currentPage = 2
        QTest.qWait(200)
        self.assertEqual(self.named(window, "noticeText"), [])

    def test_la_ligne_d_attente_va_et_vient_sur_le_fil_du_rendu(self):
        """Lot N : l'écran d'ouverture reste animé pendant que le fil de
        l'interface ouvre la prise (un Animator, pas une NumberAnimation)."""
        component = QQmlComponent(self.engine)
        component.setData(
            b"import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
            b"Window { id: win; width: 420; height: 160; visible: true\n"
            b"    property real value: -1\n"
            b"    ProgressLine { objectName: \"line\"; x: 20; y: 40; width: 380;"
            b" value: win.value; text: \"Ouverture de la prise 2\" } }",
            QUrl.fromLocalFile(str(vl.APP_ROOT / "qml" / "lot_n_progress.qml")))
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        QTest.qWait(100)
        sweep = window.findChild(QObject, "progressLineSweep")
        self.assertIsNotNone(sweep)
        self.assertTrue(sweep.metaObject().className().startswith("QQuickXAnimator"),
                        sweep.metaObject().className())
        self.assertTrue(sweep.property("running"))
        window.setProperty("value", 0.5)  # avancement connu : la barre se remplit
        QTest.qWait(50)
        self.assertFalse(sweep.property("running"))

    def test_confirmation_demandee_par_un_controleur(self):
        window = self.main_window(3)
        self.assertTrue(self.controller.canConfirm(), "Main.qml écoute les confirmations")
        accepted = []
        asked = self.controller.ask({
            "title": "Refaire la calibration de « Récif A » ?",
            "text": "La prise 2 la suivra.", "keep": "", "action": "Lancer la calibration",
        }, lambda: accepted.append(1))
        self.assertTrue(asked)
        QTest.qWait(300)
        titles = [t.property("text") for t in self.named(window, "confirmTitle")]
        self.assertIn("Refaire la calibration de « Récif A » ?", titles)
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(300)
        self.assertEqual(accepted, [], "Échap = Annuler")
        self.controller.ask({"title": "Importer cette calibration ?", "action": "Importer"},
                            lambda: accepted.append(2))
        QTest.qWait(300)
        actions = [a for a in self.named(window, "confirmActionButton")
                   if a.property("text") == "Importer"]
        self.click(window, actions[0])
        QTest.qWait(250)
        self.assertEqual(accepted, [2])

    def test_bouton_du_decalage_deduit_devient_valider(self):
        sync = self.controller.sync()
        sync._derive_info = {"delta": 5, "source_label": "la prise 1", "pending": False}
        sync.deriveChanged.emit()
        try:
            window = self.main_window(2)
            buttons = self.named(window, "applyDerivedOffsetButton")
            self.assertEqual([b.property("text") for b in buttons], ["Appliquer"])
            sync._derive_info = {"delta": 5, "source_label": "la prise 1", "pending": True}
            sync.deriveChanged.emit()
            QTest.qWait(80)
            self.assertEqual(buttons[0].property("text"), "Valider le décalage")
        finally:
            sync._derive_info = None
            sync.deriveChanged.emit()


if __name__ == "__main__":
    unittest.main()
