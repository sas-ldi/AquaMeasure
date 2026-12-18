"""Lot Y3 à l'écran : vraie fenêtre `Main.qml`, vrais contrôleurs.

- fermer avec un poisson non enregistré : la fiche pose sa question, la
  fenêtre reste ; « Abandonner » ferme, « Annuler » garde ;
- une attention née sur une page part avec elle ; celles de la fenêtre et
  les erreurs restent ;
- la page s'affiche avant ses relectures ;
- « Exporter vers… » : le dossier se lit et se change sous le bouton ;
- des vidéos déposées sur la fenêtre ouvrent la fenêtre Importer préremplie ;
- place et taille de la fenêtre retenues à la fermeture.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_video_layout_qml as vl  # noqa: E402
from PySide6.QtCore import QMetaObject, QMimeData, QObject, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent, QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QFileDialog  # noqa: E402

from src.controllers import app_controller as ac  # noqa: E402
from src.controllers import notices  # noqa: E402
from src.util import paths  # noqa: E402

MAIN_QML = (APP_ROOT / "qml" / "Main.qml").read_text(encoding="utf-8")


def shown(item):
    while item is not None:
        if not item.isVisible() or item.opacity() < 0.5:
            return False
        item = item.parentItem()
    return True


class LotY3MainQmlTest(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        cls.qml_main = vl.APP_ROOT / "qml" / "Main.qml"

    @classmethod
    def tearDownClass(cls):
        vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    _mimes: list = []

    def setUp(self):
        self.warnings.clear()
        self.controller._quit_cleared = False
        self.controller.flushAfterPaint()

    def tearDown(self):
        mine = ("NoticeHost", "noticeHost", "windowDrop", "paintWait", "DataExportTab", "exportDestination",
                "undoMenuItem", "redoMenuItem", "normalGeometry", "savedWindow", "sessionsLoader")
        # Le banc d'essai a un faux `Annotator` vite détruit : ses
        # avertissements (`currentName`) sont antérieurs au lot.
        self.assertEqual([w for w in self.warnings
                          if any(m in w for m in mine) and "currentName" not in w], [])

    def main_window(self, page, size=(1440, 900)):
        self.controller.currentPage = page
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.qml_main)))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.setProperty("visibility", 2)  # fenêtrée
        window.setX(60)
        window.setY(40)
        window.setWidth(size[0])
        window.setHeight(size[1])
        window.show()
        QTest.qWait(500)
        return window

    def named(self, window, name):
        return [i for i in vl.tree(window) if i.objectName() == name and shown(i)]

    def _click_item(self, window, item):
        pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(250)

    def texts(self, window):
        return [t.property("text") for t in self.named(window, "noticeText")]

    def settled_texts(self, window, expected, timeout=4000):
        """Messages à l'écran une fois les fondus finis (plusieurs fenêtres
        d'essai vivent en même temps : l'attente fixe ne suffit pas)."""
        waited = 0
        while self.texts(window) != expected and waited < timeout:
            QTest.qWait(100)
            waited += 100
        QTest.qWait(250)
        return self.texts(window)

    def click(self, window, item):
        pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos.toPoint())
        QTest.qWait(80)

    # ── 1. Fermeture avec un poisson non enregistré ──────────────────────

    def test_fermer_avec_un_poisson_non_enregistre_pose_la_question_de_la_fiche(self):
        window = self.main_window(ac.PAGE_SESSIONS)
        data = self.controller.data()
        confirmed = []
        self.controller.quitConfirmed.connect(lambda: confirmed.append(1))
        with patch.object(data, "_unsaved_work", return_value=["ses points"]):
            window.close()
            QTest.qWait(150)
            self.assertTrue(window.isVisible(), "la fenêtre ne se ferme pas sur un poisson non enregistré")
            self.assertTrue(data.leaveAsked, "le bloc existant de la fiche pose la question")
            self.assertEqual(data.leaveAskText,
                             "Sa fiche porte ses points. Enregistrez-le ou abandonnez-le avant de quitter AquaMeasure.")
            self.assertEqual(self.controller.currentPage, ac.PAGE_MEASURE, "la fiche est sur la page Mesure")
            # « Annuler » : on reste, rien n'est fermé ni perdu.
            data.leaveCancel()
            QTest.qWait(100)
            self.assertTrue(window.isVisible())
            self.assertFalse(data.leaveAsked)
            self.assertEqual(confirmed, [])
            # Ctrl+Q passe par la même question.
            QMetaObject.invokeMethod(window.findChild(QObject, "shortcutQuit"), "activated")
            QTest.qWait(150)
            self.assertTrue(window.isVisible())
            self.assertTrue(data.leaveAsked)
            # « Abandonner » : la fermeture demandée reprend.
            data.leaveDiscard()
            QTest.qWait(200)
        self.assertEqual(confirmed, [1])
        self.assertFalse(window.isVisible(), "la fenêtre s'est fermée après la réponse")

    def test_sans_poisson_en_cours_la_fenetre_se_ferme_et_retient_sa_place(self):
        window = self.main_window(ac.PAGE_SESSIONS, size=(1500, 860))
        QTest.qWait(450)  # la place est notée une fois le geste fini
        self.assertTrue(self.controller.mayQuit())
        window.close()
        QTest.qWait(150)
        self.assertFalse(window.isVisible())
        state = self.controller.settings().windowState
        self.assertEqual((state["width"], state["height"], state["maximized"]), (1500, 860, False))
        self.assertEqual((state["x"], state["y"]), (window.x(), window.y()))

    def test_une_seule_sortie_pour_la_croix_ctrl_q_et_quitter(self):
        self.assertNotIn("Qt.quit()", MAIN_QML, "Qt.quit() fermait sans rien demander")
        self.assertEqual(MAIN_QML.count("win.close()"), 3, "Ctrl+Q, Fichier > Quitter, et la reprise après la réponse")
        closing = MAIN_QML[MAIN_QML.index("onClosing: (close) => {"):]
        closing = closing[:closing.index("Connections {")]
        self.assertLess(closing.index("App.mayQuit()"), closing.index("win.rememberWindow()"))
        self.assertIn("close.accepted = false", closing)
        # Aucune autre fenêtre : la question est celle de la fiche.
        self.assertNotIn("ConfirmDialog", closing)
        self.assertNotIn("appConfirm", closing)

    # ── 3. Une attention de contexte part avec sa page ───────────────────

    def test_une_attention_part_avec_sa_page_celles_de_la_fenetre_restent(self):
        window = self.main_window(ac.PAGE_SESSIONS)
        host = window.findChild(QObject, "noticeHost")
        refus = "La Prise 1 · 05:04 porte déjà 2 poissons : elle ne peut pas être retirée."
        self.controller.notify(notices.NOTICE_WARNING, refus, "")
        QTest.qWait(host.property("gestureMs") + 200)
        self.assertEqual(self.settled_texts(window, [refus]), [refus])
        self.controller.currentPage = ac.PAGE_STORAGE
        self.assertEqual(self.settled_texts(window, []), [], "elle ne suit pas sur Préférences")
        # Celle de la fenêtre et une erreur restent d'une page à l'autre.
        disque = "Disque presque plein : 2 Go libres."
        self.controller.notifyWindow(notices.NOTICE_WARNING, disque, "")
        self.controller.notify(notices.NOTICE_ERROR, "Enregistrement impossible", "")
        QTest.qWait(host.property("gestureMs") + 200)
        self.controller.currentPage = ac.PAGE_SESSIONS
        QTest.qWait(600)
        self.assertEqual(self.settled_texts(window, [disque]), [disque])
        self.assertEqual(host.property("pendingCount"), 1, "l'erreur attend toujours son tour")
        QMetaObject.invokeMethod(host, "clearAll")

    def test_une_attention_en_attente_part_aussi_et_celle_du_geste_suit(self):
        window = self.main_window(ac.PAGE_DATA)
        host = window.findChild(QObject, "noticeHost")
        self.controller.notifyWindow(notices.NOTICE_WARNING, "Dossier synchronisé", "")
        self.controller.notify(notices.NOTICE_WARNING, "Export incomplet : validation et test vides.", "")
        QTest.qWait(host.property("gestureMs") + 200)
        self.assertEqual(host.property("pendingCount"), 1)
        self.controller.currentPage = ac.PAGE_SESSIONS
        QTest.qWait(300)
        self.assertEqual(host.property("pendingCount"), 0, "elle ne ressort pas plus tard, ailleurs")
        QMetaObject.invokeMethod(host, "clearAll")
        QTest.qWait(400)
        # Un geste qui avertit puis change de page : l'attention suit l'arrivée.
        suite = "Aucune vidéo dans ce dépôt : déposez des fichiers vidéo ou leur dossier."
        self.controller.notify(notices.NOTICE_WARNING, suite, "")
        self.controller.currentPage = ac.PAGE_SYNC
        QTest.qWait(600)
        self.assertEqual(self.settled_texts(window, [suite]), [suite])
        QTest.qWait(host.property("gestureMs"))
        self.controller.currentPage = ac.PAGE_SESSIONS
        self.assertEqual(self.settled_texts(window, []), [])

    def test_les_messages_du_lancement_sont_ceux_de_la_fenetre(self):
        import main as app_main

        source = Path(app_main.__file__).read_text(encoding="utf-8")
        start = source[source.index("def _show_startup_notice(app_ctrl)"):source.index("def _sync_tree(")]
        self.assertIn("app_ctrl.notifyWindow(kind, text)", start)
        self.assertNotIn("app_ctrl.notify(kind, text)", start)

    # ── 2. La page d'abord, ses relectures ensuite ───────────────────────

    def test_la_page_s_affiche_avant_ses_relectures(self):
        window = self.main_window(ac.PAGE_SESSIONS)
        self.controller.flushAfterPaint()
        seen = []
        with patch.object(self.controller, "_reload_page", lambda page, entry: seen.append(page)):
            self.controller.currentPage = ac.PAGE_DATA
            self.assertEqual(self.controller.currentPage, ac.PAGE_DATA)
            self.assertEqual(seen, [], "le clic rend la main avant toute relecture")
            for _ in range(60):
                if seen:
                    break
                QTest.qWait(10)
            self.assertEqual(seen, [ac.PAGE_DATA], "elle part une fois l'image présentée")
        self.assertTrue(window.isVisible())

    def test_une_page_deja_quittee_n_est_pas_relue(self):
        self.main_window(ac.PAGE_SESSIONS)
        self.controller.flushAfterPaint()
        with (patch.object(self.controller._data, "refreshAll") as data_all,
              patch.object(self.controller._sessions, "refresh") as sessions_refresh):
            self.controller.currentPage = ac.PAGE_DATA
            self.controller.currentPage = ac.PAGE_SESSIONS
            self.controller.flushAfterPaint()
            data_all.assert_not_called()
            self.assertEqual(sessions_refresh.call_count, 1)

    # ── 4. Exporter vers… ───────────────────────────────────────────────

    def test_le_dossier_d_export_se_lit_et_se_change_sous_le_bouton(self):
        window = self.main_window(ac.PAGE_DATA)
        pro = self.controller.proTools()
        pro.resetExportDirectory()
        QTest.qWait(200)
        label = self.named(window, "exportDestinationLabel")
        self.assertEqual(len(label), 1)
        self.assertEqual(Path(label[0].property("text")), paths.exports_dir())
        self.assertEqual(self.named(window, "exportDestinationResetButton"), [], "rien à défaire par défaut")
        chosen = Path(self._tmp.name) / "exports terrain"
        chosen.mkdir(exist_ok=True)
        with patch.object(QFileDialog, "getExistingDirectory", staticmethod(lambda *_a: str(chosen))):
            self.click(window, self.named(window, "exportDestinationButton")[0])
        QTest.qWait(150)
        self.assertEqual(Path(label[0].property("text")), chosen)
        reset = self.named(window, "exportDestinationResetButton")
        self.assertEqual([b.property("text") for b in reset], ["Dossier par défaut"])
        self.click(window, reset[0])
        QTest.qWait(150)
        self.assertEqual(Path(label[0].property("text")), paths.exports_dir())
        self.assertTrue(pro.exportDirectoryIsDefault)

    # ── 5. Dépôt de vidéos sur toute la fenêtre ─────────────────────────

    def drop(self, window, urls, pos=None, release=True):
        mime = QMimeData()
        mime.setUrls(urls)
        self._mimes.append(mime)
        point = pos or QPoint(window.width() // 2, window.height() // 2)
        QGuiApplication.sendEvent(window, QDragEnterEvent(
            point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        QTest.qWait(80)
        if release:
            QGuiApplication.sendEvent(window, QDropEvent(
                QPointF(point), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
            QTest.qWait(150)

    def test_des_videos_deposees_n_importe_ou_ouvrent_importer_prerempli(self):
        window = self.main_window(ac.PAGE_DATA)
        self.sessions.calls.clear()
        files = ["C:/sortie/LEFT/Runcam6_0017.MP4", "C:/sortie/RIGHT/Runcam6_0016.MP4"]
        urls = [QUrl.fromLocalFile(f) for f in files]
        self.assertEqual(self.named(window, "windowDropHint"), [])
        self.drop(window, urls, release=False)
        hint = self.named(window, "windowDropHint")
        self.assertEqual(len(hint), 1, "pendant le survol, la fenêtre dit qu'elle accepte le dépôt")
        QGuiApplication.sendEvent(window, QDragLeaveEvent())
        QTest.qWait(80)
        self.assertEqual(self.named(window, "windowDropHint"), [])
        self.drop(window, urls)
        calls = [c for c in self.sessions.calls if c[0] == "requestImportFiles"]
        self.assertEqual(len(calls), 1)
        self.assertEqual([Path(p) for p in calls[0][1]], [Path(f) for f in files])
        self.assertEqual(self.named(window, "windowDropHint"), [])

    def test_un_depot_sans_adresse_de_fichier_est_refuse(self):
        window = self.main_window(ac.PAGE_SESSIONS)
        self.sessions.calls.clear()
        # Gardé jusqu'à la fin du survol : Qt y lit pendant tout le glisser.
        mime = QMimeData()
        self._mimes.append(mime)
        mime.setText("du texte")
        point = QPoint(window.width() // 2, window.height() // 2)
        QGuiApplication.sendEvent(window, QDragEnterEvent(
            point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        QTest.qWait(80)
        self.assertEqual(self.named(window, "windowDropHint"), [])
        self.assertEqual([c for c in self.sessions.calls if c[0] == "requestImportFiles"], [])
        QGuiApplication.sendEvent(window, QDragLeaveEvent())
        QTest.qWait(40)

    # ── Menu Édition : Annuler / Rétablir quand le contrôleur les fournit ─

    def test_annuler_retablir_n_apparaissent_que_si_le_controleur_les_fournit(self):
        window = self.main_window(ac.PAGE_MEASURE)
        data = self.controller.data()
        for name, slot in (("undoMenuItem", "undoMeasure"), ("redoMenuItem", "redoMeasure")):
            self.assertIn(f'objectName: "{name}"', MAIN_QML)
            self.assertIn(f'typeof Data.{slot} === "function"', MAIN_QML)
            self.assertIn(f"onTriggered: Data.{slot}()", MAIN_QML)
        for prop in ("undoMeasureText", "redoMeasureText", "canUndoMeasure", "canRedoMeasure"):
            self.assertIn(f"Data.{prop}", MAIN_QML)
        # Lot Y1 fusionné : le contrôleur les fournit, les entrées sont là sur
        # Mesure (grisées tant que rien n'est à défaire), absentes ailleurs.
        self.assertTrue(hasattr(data, "undoMeasure") and hasattr(data, "redoMeasure"))
        # Le menu ouvert comme le fait l'utilisateur : le bouton menu, puis « Édition ».
        def open_edit_menu():
            button = self.named(window, "mainMenuButton")
            self.assertEqual(len(button), 1)
            self._click_item(window, button[0])
            entry = [i for i in self.named(window, "mainMenuEntry") if i.property("text") == "Édition"]
            self.assertEqual(len(entry), 1)
            self._click_item(window, entry[0])

        def close_menus():
            for _ in range(2):
                QTest.keyClick(window, Qt.Key_Escape)
                QTest.qWait(120)

        open_edit_menu()
        self.addCleanup(close_menus)
        items = {name: window.findChild(QObject, name) for name in ("undoMenuItem", "redoMenuItem")}
        self.assertEqual({name: (item.property("known"), item.property("visible"), item.property("text"))
                          for name, item in items.items()},
                         {"undoMenuItem": (True, True, "Annuler"), "redoMenuItem": (True, True, "Rétablir")})
        self.assertEqual([items[name].property("enabled") for name in items],
                         [data.canUndoMeasure, data.canRedoMeasure])
        close_menus()
        self.controller.currentPage = ac.PAGE_SESSIONS
        QTest.qWait(50)
        open_edit_menu()
        self.assertEqual([item.property("visible") for item in items.values()], [False, False])
        self.assertEqual([w for w in self.warnings if "undo" in w or "redo" in w], [])
        self.assertTrue(window.isVisible())


if __name__ == "__main__":
    unittest.main()
