"""Lot B côté écran : messages, confirmations, ajout incomplet, page qui reste.

Thème réel, faux contexte `Sessions` (contrat de l'API) : la fenêtre de
confirmation (titre 24 px, Annuler qui a le focus, Échap et clic dehors =
Annuler, rouge plein si l'action détruit), les messages du bas (succès qui
part seul, attention qui reste, file sans empilement), les gestes de la page
Sessions qui passent par une confirmation, « Rouvrir la session », le bloc
Calibration d'une calibration reprise, la fenêtre d'ajout qui montre les
vidéos seules et reste ouverte jusqu'au résultat, l'accueil par session.
"""

from __future__ import annotations

import unittest

from PySide6.QtCore import QMetaObject, QObject, QPointF, Qt, Q_ARG
from PySide6.QtTest import QTest

from interface.test_sessions_ui_qml import APP_ROOT, SessionsUiQmlTest, tree, visible_items

ACCENT = "#2563eb"
DANGER_FILL = "#dc2626"



def border_width(rect):
    """`border.width` d'un Rectangle QML (le stylo n'a pas de convertisseur)."""
    from PySide6.QtQml import QQmlExpression, qmlContext

    value = QQmlExpression(qmlContext(rect), rect, "border.width").evaluate()
    return round(value[0] if isinstance(value, tuple) else value)

class LotBQmlTest(SessionsUiQmlTest):
    def call(self, obj, method, *args):
        QMetaObject.invokeMethod(obj, method, *[Q_ARG("QVariant", a) for a in args])
        QTest.qWait(30)

    def named(self, window, name):
        return [o for o in tree(window) if o.objectName() == name]

    def calls(self, name):
        return [c for c in self.sessions.calls if c[0] == name]

    def confirm_open(self, window):
        dialogs = [o for o in tree(window) if o.objectName() == "confirmTitle" and o.isVisible()]
        return dialogs[0] if dialogs else None

    def open_session_menu(self, window):
        self.click(window, self.one(window, "sessionMoreButton"))
        QTest.qWait(220)

    # ── Messages ─────────────────────────────────────────────────────────

    def test_message_succes_part_seul_attention_reste_et_file(self):
        window = self.create("NoticeHost { id: host; objectName: 'host'; autoHideMs: 400 }")
        host = window.findChild(QObject, "host")
        self.call(host, "push", "success", "3 prises ajoutées à la session", "")
        card = self.one(window, "noticeCard")
        # Entrée glissée et fondue : à mi-chemin, encore transparente.
        self.assertLess(card.property("opacity"), 1.0)
        QTest.qWait(260)
        self.assertAlmostEqual(card.property("opacity"), 1.0, places=2)
        self.assertEqual(self.one(window, "noticeText").property("text"), "3 prises ajoutées à la session")
        self.assertEqual(self.one(window, "noticeBadge").property("color").name(), "#4ade80")
        self.assertGreaterEqual(card.height(), 48)
        top = card.mapToScene(QPointF(0, 0))
        self.assertGreater(top.y(), window.height() / 2, "en bas de l'écran")
        self.assertAlmostEqual(top.x() + card.width() / 2, window.width() / 2, delta=2)
        QTest.qWait(700)
        self.assertIsNone(host.property("current"), "un succès part seul")

        self.call(host, "push", "warning", "Patientez : la vidéo est en cours d'enregistrement", "")
        self.call(host, "push", "error", "Copie de la calibration impossible", "Disque plein")
        self.call(host, "push", "error", "Copie de la calibration impossible", "Disque plein")
        QTest.qWait(900)
        self.assertEqual(self.one(window, "noticeText").property("text"),
                         "Patientez : la vidéo est en cours d'enregistrement", "l'attention reste")
        self.assertEqual(self.one(window, "noticeBadge").property("color").name(), "#fbbf24")
        self.assertEqual(host.property("pendingCount"), 1, "un doublon ne s'empile pas")
        self.assertEqual(self.one(window, "noticePending").property("text"), "+1 message")
        self.click(window, self.one(window, "noticeCloseButton"))
        QTest.qWait(450)
        self.assertEqual(self.one(window, "noticeText").property("text"), "Copie de la calibration impossible")
        self.assertEqual(self.one(window, "noticeBadge").property("color").name(), "#f87171")
        self.click(window, self.one(window, "noticeDetailsLink"))
        QTest.qWait(250)
        self.assertEqual(self.one(window, "noticeDetailsText").property("text"), "Disque plein")
        self.click(window, self.one(window, "noticeCloseButton"))
        QTest.qWait(450)
        self.assertIsNone(host.property("current"))
        self.assertEqual(self.warnings, [])

    def test_echec_de_calibration_retire_au_succes_les_autres_restent(self):
        """Équipe synchro et calibration (07/12/2026) : l'attention d'une
        calibration en échec restait après la réussite suivante.
        `Sessions.noticeWithdrawn(texte)` la retire, à l'écran ou en attente."""
        failed = "Les vues gauche et droite ne correspondent pas : vérifiez la synchronisation de la mire."
        window = self.create("NoticeHost { id: host; objectName: 'host' }")
        host = window.findChild(QObject, "host")
        self.call(host, "push", "warning", failed, "")
        self.call(host, "push", "error", "Copie de la calibration impossible", "")
        QTest.qWait(250)
        self.assertEqual(host.property("message"), failed)
        self.sessions.noticeWithdrawn.emit(failed)
        QTest.qWait(450)
        self.assertEqual(host.property("message"), "Copie de la calibration impossible",
                         "l'échec retiré, le message suivant prend sa place")
        self.call(host, "push", "warning", failed, "")
        self.assertEqual(host.property("pendingCount"), 1)
        self.sessions.noticeWithdrawn.emit(failed)
        QTest.qWait(100)
        self.assertEqual(host.property("pendingCount"), 0, "retiré aussi en attente")
        self.assertEqual(host.property("message"), "Copie de la calibration impossible")
        self.assertEqual(self.warnings, [])

    def test_info_remplacee_par_le_message_suivant(self):
        window = self.create("NoticeHost { id: host; objectName: 'host' }")
        host = window.findChild(QObject, "host")
        self.call(host, "push", "info", "Choisissez aussi la vidéo droite", "")
        QTest.qWait(250)
        self.call(host, "push", "success", "Synchro de la prise 2 enregistrée (+37 images)", "")
        QTest.qWait(500)
        self.assertEqual(self.one(window, "noticeText").property("text"),
                         "Synchro de la prise 2 enregistrée (+37 images)")
        self.assertEqual(host.property("pendingCount"), 0)
        self.assertEqual(self.one(window, "noticeBadge").property("color").name(), "#4ade80")

    # ── Fenêtre de confirmation ──────────────────────────────────────────

    def test_confirmation_annuler_par_defaut_echap_et_clic_dehors(self):
        window = self.create(
            "ConfirmDialog { id: dlg; objectName: 'dlg'; property int done: 0;"
            " function go(destructive) { ask({ title: 'Retirer la Prise 2 de la session ?',"
            " text: 'La prise et sa synchronisation sont retirées de la session.',"
            " keep: 'Ses vidéos restent sur le disque.', action: 'Retirer la prise',"
            " destructive: destructive }, function() { done += 1 }) } }")
        dlg = window.findChild(QObject, "dlg")
        self.call(dlg, "go", True)
        QTest.qWait(300)
        title = self.one(window, "confirmTitle")
        self.assertEqual(title.property("font").pixelSize(), 24)
        cancel = self.one(window, "confirmCancelButton")
        action = self.one(window, "confirmActionButton")
        self.assertTrue(cancel.hasActiveFocus(), "le focus est sur Annuler")
        # Septième juge à froid (01j2) : à l'ouverture, anneau discret (liseré
        # fin) ; l'anneau plein revient quand le clavier déplace le focus.
        self.assertEqual(border_width(cancel), 1)
        self.assertFalse(cancel.property("ring"))
        QTest.keyClick(window, Qt.Key_Tab)
        QTest.qWait(60)
        self.assertTrue(action.hasActiveFocus())
        self.assertTrue(action.property("ring"), "Tab : l'anneau plein suit le clavier")
        QTest.keyClick(window, Qt.Key_Backtab)
        QTest.qWait(60)
        self.assertTrue(cancel.hasActiveFocus())
        self.assertTrue(cancel.property("ring"))
        self.assertEqual(border_width(cancel), 2)
        self.assertEqual(action.property("color").name(), DANGER_FILL, "destructeur : rouge plein")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(250)
        self.assertFalse(dlg.property("opened"))
        self.assertEqual(dlg.property("done"), 0, "Entrée sur Annuler n'agit pas")

        self.call(dlg, "go", True)
        QTest.qWait(300)
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(250)
        self.assertFalse(dlg.property("opened"))
        self.assertEqual(dlg.property("done"), 0, "Échap = Annuler")

        self.call(dlg, "go", False)
        QTest.qWait(300)
        self.assertEqual(self.one(window, "confirmActionButton").property("color").name(), ACCENT)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPointF(8, 8).toPoint())
        QTest.qWait(250)
        self.assertFalse(dlg.property("opened"))
        self.assertEqual(dlg.property("done"), 0, "clic hors fenêtre = Annuler")

        self.call(dlg, "go", True)
        QTest.qWait(300)
        self.click(window, self.one(window, "confirmActionButton"))
        QTest.qWait(250)
        self.assertEqual(dlg.property("done"), 1)
        self.assertEqual(self.warnings, [])

    # ── Page Sessions : gestes confirmés ─────────────────────────────────

    def test_supprimer_et_marquer_terminee_demandent_confirmation(self):
        window = self.page()
        self.sessions.selectSession(self.sessions.row("s-lagon"))
        QTest.qWait(150)
        self.open_session_menu(window)
        self.click(window, self.one(window, "deleteSessionRow"))
        QTest.qWait(300)
        self.assertIn("Supprimer la session", self.confirm_open(window).property("text"))
        self.assertEqual(self.one(window, "confirmActionButton").property("color").name(), DANGER_FILL)
        self.click(window, self.one(window, "confirmCancelButton"))
        QTest.qWait(250)
        self.assertEqual(self.calls("deleteSelectedSession"), [])
        self.open_session_menu(window)
        self.click(window, self.one(window, "deleteSessionRow"))
        QTest.qWait(300)
        self.click(window, self.one(window, "confirmActionButton"))
        QTest.qWait(200)
        self.assertEqual(self.calls("deleteSelectedSession"), [("deleteSelectedSession",)])

        self.open_session_menu(window)
        self.click(window, self.one(window, "markDoneRow"))
        QTest.qWait(300)
        self.assertIn("terminée", self.confirm_open(window).property("text"))
        self.assertEqual(self.calls("setSelectedStatus"), [])
        self.click(window, self.one(window, "confirmActionButton"))
        QTest.qWait(200)
        self.assertEqual(self.calls("setSelectedStatus"), [("setSelectedStatus", "done")])

    def test_rouvrir_une_session_terminee(self):
        self.sessions.set_status("s-recif", "done")
        window = self.page()
        self.open_session_menu(window)
        self.assertFalse([o for o in self.named(window, "markDoneRow") if o.isVisible()])
        self.click(window, self.one(window, "reopenSessionRow"))
        QTest.qWait(150)
        self.assertEqual(self.calls("reopenSelectedSession"), [("reopenSelectedSession",)])

    def test_deplacer_une_prise_et_reprendre_une_calibration_confirmes(self):
        window = self.page()
        more = visible_items(window, lambda i: i.objectName() == "takeMoreButton")
        self.click(window, more[0])
        QTest.qWait(220)
        # Lot T6 : le menu ne contenait que « Déplacer vers… » ; il s'ouvre
        # directement sur les sessions où ranger la prise (un clic de moins).
        self.assertFalse(visible_items(window, lambda i: i.property("text") == "Déplacer vers…"))
        target = visible_items(window, lambda i: i.objectName() == "moveTargetRow")[0]
        self.click(window, target)
        QTest.qWait(300)
        title = self.confirm_open(window).property("text")
        self.assertTrue(title.startswith("Déplacer la Prise 1 vers"), title)
        text = self.one(window, "confirmText").property("text")
        self.assertIn("24 poissons passent dans", text)
        self.assertEqual(self.calls("movePairTo"), [])
        self.click(window, self.one(window, "confirmActionButton"))
        QTest.qWait(200)
        self.assertEqual(len(self.calls("movePairTo")), 1)

        # Lot S2 : « Ajouter » et « Reprendre d'une autre session » sont un
        # seul geste ; sa fenêtre propose les deux sources.
        self.assertFalse(visible_items(
            window, lambda i: i.property("text") == "Reprendre la calibration d'une autre session"))
        link = self.calibration_link(window)
        self.assertEqual(link.property("text"), "Ajouter une calibration")
        self.click(window, link)
        QTest.qWait(220)
        self.one(window, "addCalibrationImportRow")
        self.click(window, visible_items(window, lambda i: i.objectName() == "copyCalibrationRow")[0])
        QTest.qWait(300)
        previews = self.calls("calibrationChangePreview")
        self.assertEqual(len(previews), 1, "le texte vient du contrôleur")
        self.assertIn("Les prises 1 et 2 déjà mesurées gardent la leur",
                      self.one(window, "confirmText").property("text"))
        self.assertEqual(self.calls("copyCalibrationFrom"), [])
        self.click(window, self.one(window, "confirmActionButton"))
        QTest.qWait(200)
        self.assertEqual(len(self.calls("copyCalibrationFrom")), 1)

    def test_refus_de_bascule_la_page_ne_change_pas(self):
        window = self.page()
        self.sessions.refuse_context = True
        self.click(window, visible_items(window, lambda i: i.objectName() == "takeActionButton")[0])
        self.assertIn(("activateTake", "p1"), self.sessions.calls)
        self.assertEqual(self.app_ctx.currentPage, 7, "refusé : on reste sur Sessions")
        self.sessions.refuse_context = False
        self.click(window, visible_items(window, lambda i: i.objectName() == "takeActionButton")[0])
        self.assertEqual(self.app_ctx.currentPage, 4)

    def test_bloc_calibration_reprise_sans_videos_de_mire(self):
        self.sessions.set_calibration("s-recif", hasVideos=False, calibrated=True,
                                      originText="Calibration reprise de « Passe de Toliara »")
        window = self.page()
        self.assertFalse([o for o in self.named(window, "calibrationEmpty") if o.isVisible()],
                         "plus de « Commencez par la mire »")
        self.one(window, "calibrationBorrowed")
        self.assertEqual(self.one(window, "calibOriginText").property("text"),
                         "Calibration reprise de « Passe de Toliara »")
        self.assertEqual(self.one(window, "calibBorrowedPill").property("word"), "Calibrée · RMSE 0,42 px")
        # 30/11 : plus de lien d'import dans le bloc ; « Importer », en tête.
        self.assertFalse([o for o in self.named(window, "addMireVideosLink") if o.isVisible()])
        self.one(window, "sessionImportButton")

    # ── Fenêtre d'ajout : caméra incomplète ──────────────────────────────

    def add_dialog(self, window):
        self.sessions.addTakesRequested.emit()
        QTest.qWait(300)
        dialog = window.findChild(QObject, "addTakesDialog")
        left = [f"D:/terrain/left/LEFT_Runcam6_00{n}.MP4" for n in (10, 11, 12, 13)]
        right = [f"D:/terrain/right/RIGHT_Runcam6_00{n:02d}.MP4" for n in (8, 9, 10)]
        dialog.setProperty("leftPaths", left)
        dialog.setProperty("rightPaths", right)
        QMetaObject.invokeMethod(dialog, "recompute")
        QTest.qWait(200)
        return dialog

    def test_ajout_camera_incomplete_montre_la_video_seule(self):
        window = self.page()
        dialog = self.add_dialog(window)
        self.assertEqual(len(visible_items(window, lambda i: i.objectName() == "addTakesPairRow")), 3)
        solos = visible_items(window, lambda i: i.objectName() == "addTakesSoloRow")
        self.assertEqual(len(solos), 1)
        texts = [t.property("text") for t in tree(window)
                 if t.inherits("QQuickText") and t.isVisible() and solos[0].isAncestorOf(t)]
        for word in ("Vidéo seule", "LEFT_Runcam6_0013.MP4", "Aucune vidéo droite", "Restera de côté"):
            self.assertIn(word, texts)
        box = self.one(window, "addTakesUnpairedText").property("text")
        self.assertIn("La caméra droite a un fichier de moins", box)
        self.assertIn("3 prises complètes seront ajoutées", box)
        self.assertIn("1 vidéo gauche restera de côté", box)
        self.assertEqual(self.one(window, "addTakesShiftShortColumn").property("text"),
                         "Décaler la colonne droite")
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Importer 3 prises")

        # « Décaler la colonne droite » : la vidéo seule passe en tête.
        self.click(window, self.one(window, "addTakesShiftShortColumn"))
        QTest.qWait(150)
        rows = visible_items(window, lambda i: i.objectName() in ("addTakesPairRow", "addTakesSoloRow"))
        self.assertEqual(rows[0].objectName(), "addTakesSoloRow")
        self.assertEqual(dialog.property("shift"), -1)

    def test_ajout_reste_ouvert_pendant_l_ajout_et_garde_la_saisie_sur_refus(self):
        window = self.page()
        dialog = self.add_dialog(window)
        self.sessions.add_takes_outcome = "La vidéo « RIGHT_Runcam6_0009.MP4 » appartient déjà à la session « Lagon Sud »"
        self.click(window, self.one(window, "addTakesConfirmButton"))
        self.assertIn(("addTakes", 3), self.sessions.calls)
        self.assertTrue(dialog.property("opened"), "ouverte pendant l'ajout")
        self.assertTrue(dialog.property("busy"))
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Import en cours…")
        QTest.qWait(250)
        self.assertTrue(dialog.property("opened"), "le refus ne ferme pas la fenêtre")
        self.assertFalse(dialog.property("busy"))
        self.assertIn("appartient déjà", self.one(window, "addTakesErrorText").property("text"))
        self.assertEqual(len(dialog.property("leftPaths")), 4, "saisie conservée")
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Importer 3 prises")

        self.sessions.add_takes_outcome = None
        self.click(window, self.one(window, "addTakesConfirmButton"))
        self.assertTrue(dialog.property("opened"))
        QTest.qWait(300)
        self.assertFalse(dialog.property("opened"), "fermée au succès")

    # ── Accueil ──────────────────────────────────────────────────────────

    def test_accueil_parcours_par_session_sans_machine(self):
        # Lot S : la page d'accueil est retirée, on arrive sur Sessions, dont
        # la préparation porte déjà le parcours (calibration, prises, export).
        self.assertFalse((APP_ROOT / "qml" / "pages" / "HomePage.qml").exists())
        main_qml = (APP_ROOT / "qml" / "Main.qml").read_text(encoding="utf-8")
        self.assertNotIn('qsTr("Accueil")', main_qml)
        self.assertNotIn('[qsTr("Machine"), 1]', main_qml)
        window = self.create("SessionsPage { anchors.fill: parent; anchors.margins: 16 }", width=1440, height=900)
        QTest.qWait(500)
        texts = [t.property("text") for t in tree(window)
                 if t.inherits("QQuickText") and t.isVisible()]
        self.assertNotIn("Machine", texts)
        self.assertEqual(self.warnings, [])


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    """Seuls les tests de ce module (pas ceux hérités de la page Sessions)."""
    names = [n for n in loader.getTestCaseNames(LotBQmlTest) if n in LotBQmlTest.__dict__]
    return unittest.TestSuite(LotBQmlTest(n) for n in names)


if __name__ == "__main__":
    unittest.main()
