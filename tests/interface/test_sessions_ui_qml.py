"""Écrans de session : page Sessions, barre de session, fenêtre d'ajout.

Chargés avec le thème réel et un faux contexte `Sessions` (contrat de l'API en
construction, données denses), ils doivent montrer une seule action principale,
renommer au clavier, lister les prises, concevoir l'état vide, colorer les
pastilles selon leur état et signaler les durées différentes.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QMetaObject, QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import main as app_main  # noqa: E402
from sessions_ui_fake import FakeAnnotator, FakeApp, FakeData, FakeSessions  # noqa: E402


def tree(window):
    """Tous les éléments visuels, délégués de Repeater et fenêtres surgissantes compris."""
    out, stack = [], [window.contentItem()]
    while stack:
        item = stack.pop()
        out.append(item)
        stack.extend(item.childItems())
    return out


def visible_items(window, predicate):
    found = [item for item in tree(window)
             if item.isVisible() and item.width() > 0 and predicate(item)]
    return sorted(found, key=lambda i: (round(i.mapToScene(QPointF(0, 0)).y()),
                                        i.mapToScene(QPointF(0, 0)).x()))


class SessionsUiQmlTest(unittest.TestCase):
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
        self.annotator = FakeAnnotator()
        self.app_ctx = FakeApp()
        self.data = FakeData()
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.qml_root))
        for name, value in (
            ("Sessions", self.sessions), ("Annotator", self.annotator),
            ("App", self.app_ctx), ("Data", self.data),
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
            QUrl("inline:sessions-ui.qml"),
        )
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self.objects.extend((component, window))
        window.show()
        QTest.qWait(450)
        return window

    def bring_into_view(self, item):
        flick = item.parentItem()
        while flick is not None and not flick.inherits("QQuickFlickable"):
            flick = flick.parentItem()
        if flick is None:
            return
        content = flick.property("contentItem")
        top = item.mapToItem(content, QPointF(0, 0)).y()
        bottom = top + item.height()
        y = flick.property("contentY")
        if top < y or bottom > y + flick.height():
            limit = max(0.0, flick.property("contentHeight") - flick.height())
            flick.setProperty("contentY", max(0.0, min(top - 24, limit)))
            QTest.qWait(30)

    def click(self, window, item):
        self.bring_into_view(item)
        pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos.toPoint())
        QTest.qWait(80)

    def one(self, window, name):
        found = [o for o in tree(window) if o.objectName() == name and o.isVisible()]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def calibration_link(self, window):
        """Lot R : « Ajouter une calibration » est dans le menu « … » de la
        calibration ; rend l'entrée, menu ouvert."""
        self.click(window, self.one(window, "calibrationMoreButton"))
        QTest.qWait(220)
        return self.one(window, "addCalibrationLink")

    # ── Page Sessions ────────────────────────────────────────────────────

    def page(self):
        return self.create("SessionsPage { anchors.fill: parent; anchors.margins: 16 }")

    def test_une_seule_action_principale_visible_qui_dit_la_suite(self):
        window = self.page()
        primaries = visible_items(window, lambda i: i.property("isPrimaryAction") is True)
        self.assertEqual(len(primaries), 1, [p.property("text") for p in primaries])
        action = primaries[0]
        self.assertEqual(action.property("text"), "Synchroniser la prise 3")
        top = action.mapToScene(QPointF(0, 0)).y()
        self.assertLessEqual(top + action.height(), window.height(), "action sous la ligne de flottaison")
        self.assertGreaterEqual(action.height(), 44)
        self.click(window, action)
        self.assertIn(("runNextStep",), self.sessions.calls)
        self.assertEqual(self.warnings, [])

    def test_pastille_de_calibration_ne_double_pas_rmse(self):
        # Recette du 27/10/2026 : « Calibrée · RMSE RMSE 0,52 px ». Le
        # contrôleur rend rmseText = « RMSE 0,52 px » (contrat de l'API).
        window = self.page()
        pill = self.one(window, "calibrationRowStatus")
        self.assertEqual(pill.property("word"), "Calibrée · RMSE 0,42 px")

    def test_le_tableau_montre_les_cinq_prises_et_leur_etat(self):
        window = self.page()
        rows = visible_items(window, lambda i: i.objectName() == "takeRow")
        self.assertEqual(len(rows), 5)
        for row in rows:
            # Porte visuelle du 28/10/2026 : la ligne porte une vignette
            # de 96 × 54 px, elle passe de 48 à 64 px.
            self.assertEqual(row.height(), 64)
        actions = [b.property("text") for b in visible_items(window, lambda i: i.objectName() == "takeActionButton")]
        self.assertEqual(actions, ["Mesurer", "Mesurer", "Synchroniser", "Synchroniser", "Synchroniser"])
        title = self.one(window, "sessionTitle")
        self.assertGreaterEqual(title.property("font").pixelSize(), 28)
        self.click(window, visible_items(window, lambda i: i.objectName() == "takeActionButton")[0])
        self.assertIn(("activateTake", "p1"), self.sessions.calls)
        self.assertEqual(self.app_ctx.currentPage, 4)

    def test_renommer_entree_valide_echap_annule_vide_refuse(self):
        window = self.page()
        field = [o for o in tree(window) if o.objectName() == "sessionTitleField"][0]
        self.click(window, self.one(window, "renameSessionButton"))
        QTest.qWait(250)
        self.assertTrue(field.isVisible())
        self.assertTrue(field.hasActiveFocus())

        field.setProperty("text", "   ")
        QTest.keyClick(window, Qt.Key_Return)
        self.assertTrue(field.isVisible(), "un nom vide ne ferme pas l'édition")
        self.assertIn("vide", self.one(window, "renameHint").property("text"))
        self.assertFalse([c for c in self.sessions.calls if c[0] == "renameSelected"])

        field.setProperty("text", "Récif Nord - aube")
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertFalse(field.isVisible())
        self.assertFalse([c for c in self.sessions.calls if c[0] == "renameSelected"])
        self.assertEqual(self.one(window, "sessionTitle").property("text"), "Récif Nord - matin")

        self.click(window, self.one(window, "renameSessionButton"))
        field.setProperty("text", "Récif Nord - aube")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(80)
        self.assertIn(("renameSelected", "Récif Nord - aube"), self.sessions.calls)
        self.assertFalse(field.isVisible())
        self.assertEqual(self.one(window, "sessionTitle").property("text"), "Récif Nord - aube")

    def test_session_vide_a_un_etat_concu(self):
        window = self.page()
        self.sessions.selectSession(self.sessions.row("s-lagon"))
        QTest.qWait(150)
        self.one(window, "calibrationEmpty")
        self.one(window, "takesEmpty")
        self.assertFalse([o for o in tree(window) if o.objectName() == "takesTable"][0].isVisible())
        self.assertIn("Rien à exporter", self.one(window, "exportSummary").property("text"))
        self.assertFalse([o for o in tree(window) if o.objectName() == "exportSessionButton"][0].isVisible())
        # 30/11 : un seul bouton « Importer » ; l'étape suivante étant un
        # import, c'est lui l'action principale, au libellé de l'étape.
        primaries = visible_items(window, lambda i: i.property("isPrimaryAction") is True)
        self.assertEqual([p.objectName() for p in primaries], ["sessionImportButton"])
        self.assertEqual(primaries[0].property("text"), "Importer la vidéo de la mire")
        self.assertFalse(visible_items(window, lambda i: i.objectName() == "loadMireButton"))
        self.click(window, primaries[0])
        QTest.qWait(300)
        dialog = window.findChild(QObject, "addTakesDialog")
        self.assertTrue(dialog.property("opened"))
        self.assertEqual(dialog.property("mode"), "mire")

    def test_prise_a_une_autre_resolution_un_detail_au_survol(self):
        # Lot G (12/12/2026) : une autre résolution que la mire n'est plus une
        # alerte. Ni bandeau, ni ambre, ni ligne de plus : le détail se lit au
        # survol du nom de la prise, son badge reste celui de la règle.
        window = self.page()
        text = "Calibration en 2704 × 1520 (caméras gauche et droite), vidéos 1920 × 1080"
        before = [p.property("word") for p in visible_items(window, lambda i: i.objectName() == "takeSyncStatus")]
        self.sessions.warn_resolution("s-recif", "p2", text)
        QTest.qWait(450)
        names = {o.objectName() for o in tree(window)}
        self.assertFalse({"takeResolutionWarning", "takeResolutionText"} & names, "plus de bandeau de ligne")
        labels = visible_items(window, lambda i: i.objectName() == "takeRowLabel")
        self.assertEqual([lab.property("tip") for lab in labels], ["", text, "", "", ""])
        after = [p.property("word") for p in visible_items(window, lambda i: i.objectName() == "takeSyncStatus")]
        self.assertEqual(after, before, "le badge ne change pas")
        rows = [o for o in tree(window) if o.objectName() == "takeRow" and o.isVisible()]
        self.assertEqual({round(r.height()) for r in rows}, {64}, "aucune ligne de plus")

    def test_lignes_de_prises_detruites_avant_le_tour_suivant_sans_erreur(self):
        # Recette : « SessionsPage.qml:1008: TypeError: Cannot read property
        # 'selectedId' of undefined » quand la liste se recharge aussitôt.
        from PySide6.QtCore import qInstallMessageHandler

        import shiboken6

        messages = []
        previous = qInstallMessageHandler(lambda mode, ctx, msg: messages.append(msg))
        try:
            # Entrée normale : les lignes apparaissent, la page note que la
            # session a déjà eu son entrée échelonnée.
            window = self.page()
            page = window.contentItem().childItems()[0]
            # Passage par la session vide : les lignes de la suivante sont
            # recréées (deux listes de prises identiques ne le seraient pas).
            self.sessions.selectSession(self.sessions.row("s-lagon"))
            QTest.qWait(150)
            self.sessions.selectSession(self.sessions.row("s-toliara"))
            QTest.qWait(500)
            self.assertEqual(page.property("staggeredFor"), "s-toliara")
            rows = [o for o in tree(window) if o.objectName() == "takeRow" and o.isVisible()]
            self.assertEqual(len(rows), 5)
            self.assertTrue(all(r.property("opacity") == 1 for r in rows), "entrée terminée")
            # Page détruite dans le même tour que la création des lignes
            # (changement d'onglet juste après le choix d'une session).
            self.sessions.selectSession(self.sessions.row("s-lagon"))
            QTest.qWait(150)
            self.sessions.selectSession(self.sessions.row("s-herbier"))
            shiboken6.delete(page)
            QTest.qWait(150)
        finally:
            qInstallMessageHandler(previous)
        errors = [m for m in messages + self.warnings if "TypeError" in m or "selectedId" in m]
        self.assertEqual(errors, [])

    def test_retirer_une_prise_mesuree_est_refuse_avec_sa_raison(self):
        # Lot S : une prise se retire d'une croix sur sa ligne, toujours
        # visible ; le menu « … » ne porte plus ce geste.
        window = self.page()
        crosses = visible_items(window, lambda i: i.objectName() == "takeRemoveButton")
        self.assertGreaterEqual(len(crosses), 4)
        for cross in crosses:
            self.assertEqual(cross.property("opacity"), 1.0, "la croix ne se cache pas hors survol")
        page = next(o for o in tree(window) if o.property("removeRefusal") is not None)
        self.click(window, crosses[0])
        QTest.qWait(260)
        # Prise mesurée : refus, sa raison à l'écran, aucune confirmation.
        self.assertIn("24 poissons", page.property("removeRefusal"))
        self.assertIn("ne peut pas être retirée", page.property("removeRefusal"))
        self.assertFalse([o for o in tree(window) if o.objectName() == "confirmActionButton" and o.isVisible()])
        self.assertFalse([c for c in self.sessions.calls if c[0] == "detachTake"])
        self.assertIsNone(window.findChild(QObject, "detachTakeRow"))
        self.click(window, crosses[3])
        self.assertEqual(page.property("removeRefusal"), "")
        # Lot B : retirer une prise demande d'abord confirmation.
        QTest.qWait(260)
        self.assertFalse([c for c in self.sessions.calls if c[0] == "detachTake"])
        self.click(window, self.one(window, "confirmActionButton"))
        self.assertIn(("detachTake", "p4"), self.sessions.calls)

    def test_l_export_mene_a_l_export_existant(self):
        window = self.page()
        # Lot Y3 : un seul mot, « poissons » (l'écran disait « 32 mesures · 18 observations »).
        self.assertIn("32 poissons", self.one(window, "exportSummary").property("text"))
        self.click(window, self.one(window, "exportSessionButton"))
        self.assertEqual(self.app_ctx.currentPage, 5)
        self.assertEqual(self.data.subTab, 0)

    # ── Fenêtre d'ajout ──────────────────────────────────────────────────

    def test_fenetre_d_ajout_apparie_et_signale_les_durees(self):
        window = self.page()
        self.sessions.addTakesRequested.emit()
        QTest.qWait(300)
        dialog = window.findChild(QObject, "addTakesDialog")
        self.assertTrue(dialog.property("opened"))
        left = [f"D:/terrain/left/LEFT_Runcam6_00{n}.MP4" for n in (16, 15, 17)]
        right = [f"D:/terrain/right/RIGHT_Runcam6_00{n}.MP4" for n in (13, 14, 15)]
        dialog.setProperty("leftPaths", sorted(left))
        dialog.setProperty("rightPaths", right)
        QMetaObject.invokeMethod(dialog, "recompute")
        QTest.qWait(200)
        rows = visible_items(window, lambda i: i.objectName() == "addTakesPairRow")
        self.assertEqual(len(rows), 3)
        warnings = visible_items(window, lambda i: i.objectName() == "addTakesWarning")
        self.assertEqual(len(warnings), 1)
        confirm = self.one(window, "addTakesConfirmButton")
        self.assertEqual(confirm.property("text"), "Importer 3 prises")
        self.assertTrue(confirm.property("actionable"), "un avertissement ne bloque pas")

        QMetaObject.invokeMethod(dialog, "nudge", Q_ARG("QVariant", 1))
        QTest.qWait(120)
        self.assertEqual(len(visible_items(window, lambda i: i.objectName() == "addTakesPairRow")), 2)
        self.assertTrue(self.one(window, "addTakesUnpaired").isVisible())
        QMetaObject.invokeMethod(dialog, "nudge", Q_ARG("QVariant", -1))
        QTest.qWait(120)

        self.click(window, self.one(window, "addTakesConfirmButton"))
        QTest.qWait(250)
        self.assertIn(("addTakes", 3), self.sessions.calls)
        self.assertFalse(dialog.property("opened"))

    def test_chemins_choisis_tries_dans_l_ordre_naturel(self):
        window = self.create("AddTakesDialog { id: dlg; objectName: 'dlg' }")
        dialog = window.findChild(QObject, "dlg")
        urls = [QUrl.fromLocalFile(p) for p in ("C:/v/LEFT_10.MP4", "C:/v/LEFT_9.mp4", "C:/v/LEFT_100.MOV")]
        result = QMetaObject.invokeMethod(dialog, "toLocalPaths", Qt.DirectConnection,
                                          Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", urls))
        result = result.toVariant() if hasattr(result, "toVariant") else result
        self.assertEqual(list(result), ["C:/v/LEFT_9.mp4", "C:/v/LEFT_10.MP4", "C:/v/LEFT_100.MOV"])

    # ── Barre de session ─────────────────────────────────────────────────

    def bar(self, width=1366):
        return self.create("SessionBar { width: parent.width }", width=width, height=120)

    def test_barre_trois_etats_de_pastilles_et_activation(self):
        window = self.bar()
        bar = self.one(window, "sessionBar")
        self.assertGreaterEqual(bar.height(), 48)
        self.assertLessEqual(bar.height(), 56)
        chips = visible_items(window, lambda i: i.objectName() == "sessionChip")
        states = [c.property("chipState") for c in chips]
        self.assertEqual(states, ["done", "done", "done", "active", "todo", "todo"])
        todo = chips[4]
        self.assertIn("À synchroniser", todo.property("word"))
        self.assertEqual(self.one(window, "sessionBarName").property("text"), "Récif Nord - matin")
        self.click(window, todo)
        self.assertIn(("activateTake", "p4"), self.sessions.calls)
        self.click(window, chips[0])
        self.assertIn(("activateCalibration",), self.sessions.calls)
        before = len(self.sessions.calls)
        self.click(window, chips[3])
        self.assertEqual(len(self.sessions.calls), before, "la pastille active ne recharge rien")

    def test_barre_sans_session_propose_de_choisir(self):
        self.sessions.set_active("")
        window = self.bar()
        self.one(window, "sessionBarEmpty")
        self.assertFalse(visible_items(window, lambda i: i.objectName() == "sessionChip"))
        self.click(window, self.one(window, "sessionBarChooseButton"))
        self.assertEqual(self.app_ctx.currentPage, 7)

    def test_barre_defile_au_lieu_de_passer_a_la_ligne(self):
        self.sessions.inflate_takes("s-recif", 16)
        window = self.bar(width=1280)
        flick = self.one(window, "sessionBarChips")
        self.assertGreater(flick.property("contentWidth"), flick.width())
        self.assertTrue(self.one(window, "sessionBarScrollRight").isVisible())
        chips = [c for c in tree(window) if c.objectName() == "sessionChip"]
        self.assertEqual(len({round(c.y()) for c in chips}), 1, "une seule ligne de pastilles")
        self.click(window, self.one(window, "sessionBarScrollRight"))
        QTest.qWait(300)
        self.assertGreater(flick.property("contentX"), 0)

    def test_barre_renomme_au_crayon(self):
        window = self.bar()
        self.click(window, self.one(window, "sessionBarRenameButton"))
        QTest.qWait(220)
        field = self.one(window, "sessionBarNameField")
        field.setProperty("text", "")
        QTest.keyClick(window, Qt.Key_Return)
        self.assertTrue(field.isVisible())
        field.setProperty("text", "Récif Nord - soir")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(60)
        self.assertIn(("renameSession", "s-recif", "Récif Nord - soir"), self.sessions.calls)
        self.assertEqual(self.one(window, "sessionBarName").property("text"), "Récif Nord - soir")

    def test_ajouter_des_videos_depuis_la_barre(self):
        window = self.bar()
        self.click(window, self.one(window, "sessionBarAddButton"))
        QTest.qWait(300)
        dialog = window.findChild(QObject, "addTakesDialog")
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.property("opened"))
        self.assertEqual(dialog.property("sessionName"), "Récif Nord - matin")


if __name__ == "__main__":
    unittest.main()
