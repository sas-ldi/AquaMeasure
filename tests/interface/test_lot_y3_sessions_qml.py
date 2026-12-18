"""Lot Y3, page Sessions (thème réel, faux contexte `Sessions`).

- double-clic sur une session : elle s'ouvre (son étape suivante) ;
- clic droit : menu court (Renommer, Ouvrir le dossier des vidéos,
  Supprimer), aux mêmes règles que le menu « … » de l'en-tête ;
- un seul mot pour ce qu'une prise porte : des poissons ;
- vidéos déposées : la fenêtre Importer préremplie des deux caméras.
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

import test_sessions_ui_qml as su  # noqa: E402
from PySide6.QtCore import QObject, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

PAGE = (APP_ROOT / "qml" / "pages" / "SessionsPage.qml").read_text(encoding="utf-8")


class LotY3SessionsQmlTest(unittest.TestCase):
    setUp = su.SessionsUiQmlTest.setUp
    tearDown = su.SessionsUiQmlTest.tearDown
    create = su.SessionsUiQmlTest.create
    bring_into_view = su.SessionsUiQmlTest.bring_into_view
    click = su.SessionsUiQmlTest.click
    one = su.SessionsUiQmlTest.one
    page = su.SessionsUiQmlTest.page

    @classmethod
    def setUpClass(cls):
        su.SessionsUiQmlTest.setUpClass.__func__(cls)

    def cards(self, window):
        return su.visible_items(window, lambda i: i.objectName() == "sessionCard")

    def center(self, item):
        return item.mapToScene(QPointF(item.width() / 2, item.height() - 8)).toPoint()

    def menu(self, window):
        return [o for o in window.findChildren(QObject) if o.objectName() == "sessionCardMenu"][0]

    # ── double-clic ──────────────────────────────────────────────────────

    def test_un_clic_choisit_un_double_clic_ouvre(self):
        window = self.page()
        cards = self.cards(window)
        self.assertGreaterEqual(len(cards), 2)
        other = next(c for c in cards if c.property("sourceIndex") != self.sessions.selectedRow)
        target = other.property("sourceIndex")
        self.bring_into_view(other)
        pos = self.center(other)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(80)
        self.assertEqual(self.sessions.selectedRow, target)
        self.assertNotIn(("runNextStep",), self.sessions.calls, "un seul clic n'ouvre rien")
        QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(120)
        self.assertEqual(self.sessions.selectedRow, target)
        self.assertEqual(self.sessions.calls.count(("runNextStep",)), 1,
                         "le double-clic fait le geste du bouton principal, une fois")
        self.assertEqual(self.warnings, [])

    # ── clic droit ───────────────────────────────────────────────────────

    def right_click(self, window, card):
        self.bring_into_view(card)
        QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, self.center(card))
        QTest.qWait(260)

    def rows(self, window):
        names = ("cardRenameRow", "cardOpenFolderRow", "cardDeleteRow")
        found = {o.objectName(): o for o in su.tree(window) if o.objectName() in names and o.isVisible()}
        return [found.get(name) for name in names]

    def test_clic_droit_menu_court_sur_la_session_cliquee(self):
        window = self.page()
        other = next(c for c in self.cards(window) if c.property("sourceIndex") != self.sessions.selectedRow)
        target = other.property("sourceIndex")
        self.right_click(window, other)
        menu = self.menu(window)
        self.assertTrue(menu.property("opened"))
        self.assertEqual(self.sessions.selectedRow, target, "le menu agit sur la session cliquée")
        rows = self.rows(window)
        self.assertNotIn(None, rows)
        self.assertEqual([r.property("text") for r in rows],
                         ["Renommer", "Ouvrir le dossier des vidéos", "Supprimer la session"])
        self.assertNotIn(("runNextStep",), self.sessions.calls)
        # Renommer : le champ du titre, comme le crayon de l'en-tête.
        self.click(window, rows[0])
        QTest.qWait(250)
        self.assertFalse(menu.property("opened"))
        field = [o for o in su.tree(window) if o.objectName() == "sessionTitleField"][0]
        self.assertTrue(field.isVisible())
        self.assertTrue(field.hasActiveFocus())
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertEqual(self.warnings, [])

    def test_ouvrir_le_dossier_et_supprimer_suivent_les_regles_de_l_en_tete(self):
        window = self.page()
        selected = next(c for c in self.cards(window) if c.property("sourceIndex") == self.sessions.selectedRow)
        self.right_click(window, selected)
        _rename, folder, delete = self.rows(window)
        # Session avec vidéos : le dossier s'ouvre, la suppression est refusée avec sa raison.
        self.assertTrue(folder.property("requires"))
        self.assertFalse(delete.property("requires"))
        self.assertEqual(delete.property("reason"),
                         "Elle contient des vidéos : marquez-la terminée plutôt que de la supprimer.")
        self.click(window, delete)
        QTest.qWait(200)
        self.assertFalse([c for c in self.sessions.calls if c[0] == "deleteSelectedSession"])
        self.assertEqual(su.visible_items(window, lambda i: i.objectName() == "confirmActionButton"), [])
        if not self.menu(window).property("opened"):
            self.right_click(window, selected)
            _rename, folder, delete = self.rows(window)
        self.click(window, folder)
        QTest.qWait(150)
        self.assertIn(("openSelectedFolder",), self.sessions.calls)

    def test_une_seule_regle_pour_les_deux_menus(self):
        for rule in ("requires: root.canDeleteSession", "reason: root.keepSessionReason",
                     "requires: root.canOpenVideoFolder", "reason: root.noVideoFolderReason"):
            self.assertEqual(PAGE.count(rule), 2, rule)
        self.assertEqual(PAGE.count("root.takes.length === 0 && root.calib.hasVideos !== true"), 1)
        self.assertEqual(PAGE.count('qsTr("Ouvrir le dossier des vidéos")'), 2)
        self.assertNotIn('qsTr("Ouvrir le dossier vidéo")', PAGE)
        card_menu = PAGE[PAGE.index('objectName: "sessionCardMenu"'):]
        card_menu = card_menu[:card_menu.index("// Nom d'une prise")]
        self.assertEqual(card_menu.count("SessionBar.MenuRow {"), 3, "menu court : trois gestes")
        self.assertIn("root.askDeleteSession()", card_menu)

    # ── « poissons » partout ─────────────────────────────────────────────

    def test_un_seul_mot_les_poissons(self):
        window = self.page()
        summary = self.one(window, "exportSummary").property("text")
        self.assertIn("poissons", summary)
        for old in ("mesures", "observation"):
            self.assertNotIn(old, summary)
        headers = [t.property("text") for t in su.tree(window)
                   if t.isVisible() and t.property("text") in ("Mesures", "Poissons")]
        self.assertEqual(headers, ["Poissons"])
        for old in ('qsTr("mesure"), qsTr("mesures")', 'qsTr("observation"), qsTr("observations")'):
            self.assertNotIn(old, PAGE)

    def test_le_refus_de_retirer_une_prise_compte_ses_poissons_une_fois(self):
        window = self.page()
        crosses = su.visible_items(window, lambda i: i.objectName() == "takeRemoveButton")
        self.click(window, crosses[0])
        page = next(i for i in su.tree(window) if i.objectName() == "sessionsPage")
        text = page.property("removeRefusal")
        self.assertTrue(text, "la prise mesurée refuse de partir")
        take = self.sessions.selectedTakes[0]
        fish = max(int(take["observationCount"]), int(take["measurementCount"]))
        self.assertIn(f"porte déjà {fish} poissons", text)
        self.assertNotIn("mesure", text)

    # ── vidéos déposées ──────────────────────────────────────────────────

    def test_videos_deposees_la_fenetre_importer_est_preremplie(self):
        window = self.page()
        lefts = ["C:/sortie/LEFT/Runcam6_0001.MP4", "C:/sortie/LEFT/Runcam6_0017.MP4"]
        rights = ["C:/sortie/RIGHT/Runcam6_0016.MP4"]
        self.sessions.requestImportFiles(lefts + rights)
        QTest.qWait(400)
        dialog = [o for o in window.findChildren(QObject) if o.objectName() == "addTakesDialog"]
        self.assertTrue(dialog, "la page Sessions porte la fenêtre Importer")
        dialog = dialog[0]
        self.assertTrue(dialog.property("opened"))
        self.assertEqual(dialog.property("mode"), "takes")

        def paths(name):
            value = dialog.property(name)
            value = value.toVariant() if hasattr(value, "toVariant") else value
            return [Path(p) for p in value]

        self.assertEqual(paths("leftPaths"), [Path(p) for p in lefts])
        self.assertEqual(paths("rightPaths"), [Path(p) for p in rights])
        self.assertTrue([c for c in self.sessions.calls if c[0] == "proposeTakePairs"],
                        "la proposition de paires est calculée, rien n'est ajouté")
        self.assertFalse([c for c in self.sessions.calls if c[0] == "addTakes"])


if __name__ == "__main__":
    unittest.main()
