"""Lot F « Finitions » : la passe utilisateur finale, point par point.

1. Prise ouverte sans synchronisation : sa pastille garde « À synchroniser »
   et la ligne d'état de la fiche le dit (`activeContext.syncWarning`).
2. Vidéos déposées sur la fenêtre : un seul chemin, même pour une paire, le
   tableau « Devient » de la fenêtre Importer.
3. « Nouvelle session » : le clavier dans le premier champ, Entrée crée.
4. Ctrl+Z sur l'espèce : l'espèce d'avant, jamais le texte tapé.
6. Délais : relectures de Données une par tour de boucle.
7. « À propos » : logo, nom, version, licence et contact, au centre.
8. Une seule bulle d'aide (AppToolTip), sous l'élément décrit.
9. Nom de la session entier quand la place le permet.
10. Résultat d'export lié à son format, avertissement dit une fois.
11. Bilan : « Appris dans cette session… » devant « Annuler ».
12. Titre de la fenêtre : la session ouverte.
13. Écran de démarrage, au dessin de l'ouverture d'une prise.
14. Ctrl+F : un seul raccourci, la recherche de la page affichée.
15. Registre : un poisson d'une autre prise dit « Prise 1 · 00:30 ».
16. Mesure sans vidéo : pas de trait au travers de la phrase.
17. Plus de boucle de liaison dans Main.qml.
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO = APP_ROOT.parent
for _path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from PySide6.QtCore import QMetaObject, QObject, QPointF, Qt, QUrl, Signal  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import main as app_main  # noqa: E402
from src.util import session_rules  # noqa: E402

QML = APP_ROOT / "qml"


def _qml_sources():
    for path in sorted(QML.rglob("*.qml")):
        if "AquaMeasure" not in path.relative_to(QML).parts:
            yield path


def _source(*parts) -> str:
    return (APP_ROOT.joinpath(*parts)).read_text(encoding="utf-8")


# ── Règles, sans fenêtre ────────────────────────────────────────────────────

class RulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    # 1. La pastille ouverte garde son mot tant qu'elle reste à faire.
    def test_pastille_ouverte_a_synchroniser_garde_son_mot(self):
        todo = session_rules.chip_fields(session_rules.TAKE_TODO, session_rules.SYNC_TODO_LABEL,
                                         active=True, done_state=session_rules.TAKE_MEASURED)
        self.assertEqual(todo["state"], session_rules.CHIP_ACTIVE)
        self.assertEqual(todo["word"], session_rules.SYNC_TODO_LABEL)
        self.assertTrue(todo["pending"])
        for state in (session_rules.TAKE_READY, session_rules.TAKE_MEASURED):
            ready = session_rules.chip_fields(state, "x", active=True,
                                              done_state=session_rules.TAKE_MEASURED)
            self.assertEqual(ready["word"], session_rules.CHIP_ACTIVE_WORD, state)
            self.assertFalse(ready["pending"], state)
        closed = session_rules.chip_fields(session_rules.TAKE_TODO, session_rules.SYNC_TODO_LABEL,
                                           active=False, done_state=session_rules.TAKE_MEASURED)
        self.assertFalse(closed["pending"])
        bar = _source("qml", "components", "SessionBar.qml")
        self.assertIn("readonly property bool isPending: isActive && modelData.pending === true", bar)

    def test_la_fiche_dit_la_prise_a_synchroniser(self):
        panel = _source("qml", "components", "FishWorkflowPanel.qml")
        self.assertIn("Sessions.activeContext", panel)
        self.assertIn("ctx.syncWarning", panel)
        self.assertIn("text: root.stateNote.length > 0 ? \"· \" + root.stateNote : \"\"", panel)
        self.assertIn("[root.measureNote, root.syncNote]", panel)

    # 2. Une paire déposée : le tableau « Devient », comme plusieurs.
    def test_une_seule_paire_deposee_ouvre_le_tableau_devient(self):
        from src.controllers.session_controller import SessionController

        class Fake(QObject):
            importFilesRequested = Signal("QVariantList", "QVariantList")
            requestImportFiles = SessionController.requestImportFiles

            def __init__(self):
                super().__init__()
                self.selectedId = "s1"
                self.calls = []

            def _set_status(self, *args):
                self.calls.append(("status",) + args)

            def _go_to_page(self, page):
                self.calls.append(("page", page))

            def requestVideoPickerWith(self, left, right):
                self.calls.append(("picker", left, right))

            def requestNewSession(self):
                self.calls.append(("new",))

        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            left = Path(tmp) / "LEFT" / "Runcam6_0017.MP4"
            right = Path(tmp) / "RIGHT" / "Runcam6_0016.MP4"
            for path in (left, right):
                path.parent.mkdir()
                path.write_bytes(b"\0")
            fake = Fake()
            emitted = []
            fake.importFilesRequested.connect(lambda lefts, rights: emitted.append((lefts, rights)))
            fake.requestImportFiles([str(left), str(right)])
            for _ in range(5):
                self.app.processEvents()
        self.assertEqual([c for c in fake.calls if c[0] == "picker"], [], "plus de « Importer la mire »")
        self.assertEqual(len(emitted), 1, "le tableau « Depuis le PC » s'ouvre")
        self.assertEqual([Path(p).name for p in emitted[0][0]], [left.name])
        self.assertEqual([Path(p).name for p in emitted[0][1]], [right.name])

    # 6. Données : une relecture par tour de boucle, l'écran vivant entre deux.
    def test_relectures_une_par_tour_de_boucle(self):
        from src.controllers import app_controller as ac

        class FakeApp(ac.AppController.__mro__[1]):  # QObject
            paintRequested = Signal()
            _in_turns = ac.AppController._in_turns

            def __init__(self):
                super().__init__()
                self._current_page = ac.PAGE_DATA

        done = []
        steps = [lambda: done.append(1), lambda: done.append(2), lambda: done.append(3)]
        alone = FakeApp()
        alone._in_turns(ac.PAGE_DATA, list(steps))
        self.assertEqual(done, [1, 2, 3], "sans fenêtre : tout de suite")
        done.clear()
        shown = FakeApp()
        shown.paintRequested.connect(lambda: None)
        shown._in_turns(ac.PAGE_DATA, list(steps))
        self.assertEqual(done, [1], "une relecture, puis la main à l'écran")
        self.app.processEvents()
        self.assertEqual(done, [1, 2])
        shown._current_page = ac.PAGE_MEASURE
        self.app.processEvents()
        self.assertEqual(done, [1, 2], "page quittée : le reste n'a plus lieu d'être")
        data_steps = _source("src", "controllers", "app_controller.py")
        self.assertIn("self._in_turns(page, self._data.refresh_steps(stats_wait=False) "
                      "+ self._sessions.refresh_steps())", data_steps)

    # 7 et 13. Une version, celle de l'installateur.
    def test_version_unique(self):
        version = app_main.APP_VERSION
        info = (REPO.parent / "packaging" / "windows-version.txt").read_text(encoding="utf-8")
        self.assertIn(f"StringStruct('ProductVersion', '{version}')", info)
        iss = (REPO.parent / "packaging" / "AquaMeasure-installer.iss").read_text(encoding="utf-8")
        self.assertIn(f'#define MyAppVersion "{version}"', iss)
        main_src = _source("main.py")
        self.assertIn("QApplication.setApplicationVersion(APP_VERSION)", main_src)

    # 13. L'écran de démarrage : celui de l'ouverture d'une prise, tout de suite.
    def test_ecran_de_demarrage(self):
        theme = app_main._theme_tokens(QML)
        for key in ("bg", "text", "accent", "border2", "s1", "s5", "fzMd"):
            self.assertIn(key, theme)
        splash = app_main._show_splash(self.app, APP_ROOT, QML, "Segoe UI")
        self.assertIsNotNone(splash)
        try:
            image = splash.pixmap().toImage()
            ratio = splash.pixmap().devicePixelRatio()
            self.assertEqual((round(image.width() / ratio), round(image.height() / ratio)),
                             app_main.SPLASH_SIZE)
            self.assertEqual(QColor(image.pixel(round(4 * ratio), round(image.height() / 2))).name(),
                             theme["bg"], "fond de l'application")
            colors = {QColor(image.pixel(x, y)).name()
                      for x in range(0, image.width(), 2) for y in range(0, image.height(), 2)}
            self.assertIn(theme["accent"], colors, "la ligne d'attente")
        finally:
            splash.close()
        body = _source("main.py")
        main = body[body.index("def main() -> int:"):]
        self.assertLess(main.index("splash = _show_splash("), main.index("app_ctrl = AppController()"),
                        "montré avant le chargement")
        self.assertLess(main.index("instance = _acquire_instance(qml_root)"), main.index("splash = _show_splash("),
                        "jamais par-dessus « déjà ouvert »")

    # 8. Une seule bulle d'aide.
    def test_une_seule_bulle(self):
        for path in _qml_sources():
            if path.name == "AppToolTip.qml":
                continue
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?m)^\s*ToolTip \{",
                                f"{path.name} : bulle faite main (AppToolTip)")
        main = _source("qml", "Main.qml")
        self.assertIn("Component.onCompleted: tipStyle.dress(ToolTip.toolTip, tipHolder)", main)

    # 10. Le résultat d'un export ne passe pas à un autre format.
    def test_resultat_d_export_lie_a_son_format(self):
        from src.controllers import pro_tools_controller as ptc

        pro = ptc.ProToolsController()
        pro.sessionExportFormat = "csv"
        with patch.object(pro, "_load_session_preview", side_effect=RuntimeError("arrêt")):
            pro.exportSession("s1")
        self.assertEqual(pro.lastExport["format"], "csv")
        tab = _source("qml", "pages", "data", "DataExportTab.qml")
        self.assertIn('String(ProTools.lastExport.format || "") === ProTools.sessionExportFormat', tab)
        self.assertEqual(tab.count("&& !exportSuccessDialog.visible"), 2, "note et manques : une fois")
        self.assertEqual(ptc.EXPORT_KINDS_WITH_WINDOW, ("session", ptc.SESSIONS_EXPORT_KIND))

    def test_pas_de_bandeau_pour_un_export_qui_a_sa_fenetre(self):
        from src.controllers import app_controller as ac
        from src.controllers import pro_tools_controller as ptc

        said = []

        class FakeApp:
            notify = staticmethod(lambda kind, text, details: said.append(text))
            _on_export_result = ac.AppController._on_export_result

        for kind in ptc.EXPORT_KINDS_WITH_WINDOW:
            app = FakeApp()
            app._pro = type("P", (), {"lastExport": {"status": "success", "warning": "manque", "kind": kind}})()
            app._on_export_result()
        self.assertEqual(said, [])
        app._pro = type("P", (), {"lastExport": {"status": "success", "warning": "manque", "kind": ""}})()
        app._on_export_result()
        self.assertEqual(said, ["manque"], "les autres gardent le bandeau")

    # 14. Ctrl+F : un seul raccourci.
    def test_ctrl_f_un_seul_raccourci(self):
        finds = {path.name: path.read_text(encoding="utf-8").count("StandardKey.Find") for path in _qml_sources()}
        self.assertEqual({k: v for k, v in finds.items() if v}, {"Main.qml": 1})
        for name in ("SessionsPage.qml", "MeasurePage.qml"):
            folder = "pages"
            self.assertIn("function focusPageSearch()", _source("qml", folder, name), name)

    # 15. Registre : prise et instant d'un poisson d'une autre prise.
    def test_registre_prise_et_instant(self):
        from src.models.registry_list_model import RegistryListModel

        model = RegistryListModel()
        model.set_rows([
            {"ann_id": "a", "frame_index": 1820, "take_label": "Prise 1", "time_text": "00:30"},
            {"ann_id": "b", "frame_index": 12},
        ])
        role = RegistryListModel.TakeTimeRole
        self.assertEqual(model.roleNames()[role], b"takeTime")
        self.assertEqual(model.data(model.index(0, 0), role), "Prise 1 · 00:30")
        self.assertEqual(model.data(model.index(1, 0), role), "")
        panel = _source("qml", "components", "CompactRegistryPanel.qml")
        self.assertIn('return String(takeTime || "").length > 0 ? String(takeTime) : qsTr("image %1").arg(frame)',
                      panel)

    # 16. Sans vidéo, pas de trait entre les vues.
    def test_pas_de_trait_sans_video(self):
        self.assertIn("readonly property real gap: Measure.frameCount > 0 ? Theme.measureViewGap : 0",
                      _source("qml", "pages", "MeasurePage.qml"))


# ── 1. La règle de synchro, sur le vrai contrôleur ─────────────────────────

try:
    from interface import test_session_workbench as _workbench
except ImportError:  # pragma: no cover - lancé depuis tests/
    import test_session_workbench as _workbench


class SyncWarningTest(_workbench.SessionWorkbenchTest):
    """Seuls les essais du lot F (voir `load_tests`) : le reste est à son module."""

    def lot_f_prise_non_synchronisee_ouverte(self):
        _sid, take_a, take_b = self._two_take_session()
        synced = {t["pairId"]: bool(t["synced"]) for t in self.sessions.selectedTakes}
        self.assertEqual(synced, {take_a: True, take_b: False}, "A décalée de 5 images, B jamais synchronisée")
        # Prise synchronisée ouverte : rien à dire de la synchro (sans
        # calibration, sa pastille garde ce mot-là, pas « à synchroniser »).
        self.assertTrue(self.sessions.activateTake(take_a))
        self.assertEqual(self.sessions.activeContext.get("syncWarning"), "")
        chip = next(c for c in self.sessions.contextChips if c.get("pairId") == take_a)
        self.assertNotEqual(chip["word"], session_rules.SYNC_TODO_LABEL)
        # Prise non synchronisée ouverte pour mesurer : elle s'ouvre (rien
        # n'est bloqué), sa pastille et la fiche le disent.
        self.assertTrue(self.sessions.activateTake(take_b))
        self.assertEqual(self.sessions.activeContext.get("syncWarning"), session_rules.SYNC_TODO_LABEL)
        chip = next(c for c in self.sessions.contextChips if c.get("pairId") == take_b)
        self.assertEqual(chip["state"], session_rules.CHIP_ACTIVE)
        self.assertTrue(chip["pending"])
        self.assertEqual(chip["word"], session_rules.SYNC_TODO_LABEL)


# ── Main.qml, vraie fenêtre ─────────────────────────────────────────────────

import test_lot_y3_qml as _y3  # noqa: E402


class LotFMainQmlTest(unittest.TestCase):
    report: dict = {}
    setUpClass = classmethod(_y3.LotY3MainQmlTest.setUpClass.__func__)
    tearDownClass = classmethod(_y3.LotY3MainQmlTest.tearDownClass.__func__)
    main_window = _y3.LotY3MainQmlTest.main_window
    named = _y3.LotY3MainQmlTest.named
    _eval = _y3.vl.VideoLayoutQmlTest._eval

    def setUp(self):
        self.warnings.clear()
        self.controller.flushAfterPaint()

    def _focus_name(self, window):
        item = window.activeFocusItem()
        return item.objectName() if item is not None else ""

    # 12 et 17.
    def test_titre_de_la_fenetre_et_aucune_boucle_de_liaison(self):
        # Lancé sur une autre page : Sessions se précharge (minuterie de
        # 600 ms), le chemin qui bouclait.
        window = self.main_window(4)
        QTest.qWait(1200)
        self.assertTrue(window.findChild(QObject, "sessionsPageLoader").property("active"))
        name = self.sessions.selectedName
        self.assertTrue(name)
        self.assertEqual(window.title(), f"{name} - {QApplication.applicationName()}")
        self.assertEqual([w for w in self.warnings if "Binding loop" in w], [])
        window.close()

    # 7.
    def test_a_propos(self):
        QApplication.setApplicationVersion(app_main.APP_VERSION)
        window = self.main_window(7, (1366, 768))
        QMetaObject.invokeMethod(window, "openAboutDialog")
        QTest.qWait(400)
        dialog = window.findChild(QObject, "aboutDialog")
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.property("opened"))
        version = self.named(window, "aboutVersion")
        self.assertEqual([v.property("text") for v in version], [f"Version {app_main.APP_VERSION}"])
        for name in ("aboutName", "aboutLicence", "aboutContact", "aboutCloseButton"):
            self.assertTrue(self.named(window, name), name)
        self.assertIn("LDI", self.named(window, "aboutContact")[0].property("text"))
        width = float(dialog.property("width"))
        x = float(dialog.property("x"))
        self.assertGreater(width, 300)
        self.assertAlmostEqual(x + width / 2, window.width() / 2, delta=2, msg="au centre")
        self.assertFalse(any("—" in str(t.property("text") or "") for t in _y3.vl.tree(window)
                             if t.metaObject().indexOfProperty("text") >= 0 and t.isVisible()))
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(400)
        self.assertFalse(dialog.property("opened"))
        window.close()

    # 8.
    def test_la_bulle_partagee_a_le_dessin_de_l_application(self):
        window = self.main_window(7)
        background = self._eval(window, "tipHolder.ToolTip.toolTip.background")
        self.assertIsNotNone(background)
        self.assertEqual(QColor(background.property("color")).name(),
                         QColor(self._eval(window, "Theme.elevated")).name())
        self.assertGreater(float(background.property("radius")), 0)
        self.assertEqual(QColor(self._eval(window, "tipHolder.ToolTip.toolTip.background.border.color")).name(),
                         QColor(self._eval(window, "Theme.border2")).name())
        # Sous l'élément décrit.
        self.assertTrue(self._eval(window, "tipHolder.ToolTip.toolTip.y === tipStyle.placeY(tipHolder.ToolTip.toolTip)"))
        window.close()

    # 3.
    def test_nouvelle_session_clavier_et_entree(self):
        window = self.main_window(7)
        QTest.qWait(900)
        dialog = window.findChild(QObject, "newSessionDialog")
        self.assertIsNotNone(dialog)
        self.sessions.formName = ""
        self.sessions.formSite = ""
        self.sessions.formDate = ""
        self.sessions.calls.clear()
        QMetaObject.invokeMethod(dialog, "open")
        QTest.qWait(400)
        self.assertEqual(self._focus_name(window), "newSessionNameField", "on tape le nom tout de suite")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(150)
        self.assertEqual([c for c in self.sessions.calls if c[0] == "createSession"], [],
                         "formulaire incomplet : Entrée ne crée rien")
        self.assertTrue(dialog.property("opened"))
        self.sessions.formSite = "Rose Garden"
        self.sessions.formDate = "2026-09-28"
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(400)
        self.assertEqual([c for c in self.sessions.calls if c[0] == "createSession"], [("createSession",)])
        self.assertFalse(dialog.property("opened"))
        window.close()

    # 14.
    def test_ctrl_f_vise_la_recherche_de_la_page(self):
        # Mesure : la recherche du registre (la page Sessions : test_session_list).
        window = self.main_window(4)
        for _ in range(30):
            if self.named(window, "registrySearchField"):
                break
            QTest.qWait(100)
        window.requestActivate()
        QTest.qWaitForWindowActive(window, 2000)
        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier)
        QTest.qWait(150)
        self.assertEqual(self._focus_name(window), "registrySearchField")
        window.close()


# ── 4. Ctrl+Z sur l'espèce (vrai registre, vraie fiche) ─────────────────────

import test_lot_x2_registre as _x2  # noqa: E402


class EspeceAnnulerTest(unittest.TestCase):
    setUpClass = classmethod(_x2.RegistreX2Test.setUpClass.__func__)
    tearDownClass = classmethod(_x2.RegistreX2Test.tearDownClass.__func__)
    _goto = classmethod(_x2.RegistreX2Test._goto.__func__)
    _select = classmethod(_x2.RegistreX2Test._select.__func__)
    setUp = _x2.RegistreX2Test.setUp
    tearDown = _x2.RegistreX2Test.tearDown
    _leave_fiche = _x2.RegistreX2Test._leave_fiche
    _open = _x2.RegistreX2Test._open
    _identify = _x2.RegistreX2Test._identify
    _species_rows = _x2.RegistreX2Test._species_rows
    _reference = _x2.RegistreX2Test._reference
    _fishial_only_label = _x2.RegistreX2Test._fishial_only_label
    _french_label = _x2.RegistreX2Test._french_label
    _latin = staticmethod(_x2.RegistreX2Test._latin)
    _type = _x2.RegistreX2Test._type

    def test_ctrl_z_rend_l_espece_d_avant_pas_le_texte_tape(self):
        bare = self._fishial_only_label()
        target = self._french_label(2)
        self._identify(self.ann_ids[1], bare)
        self._select(self.ann_ids[1])
        window = self._open()
        search = _x2._named(window, "speciesTaxonField")[0]
        entry = next(t for t in _x2._tree(search) if t.objectName() == "taxonSearchInput")
        entry.forceActiveFocus()
        QTest.qWait(80)
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        typed = self._latin(target).split(" ")[0].lower()
        self._type(window, typed)
        self.assertEqual(self.data.editSpecies, typed, "la frappe écrit dans la fiche")
        # Un choix, puis Ctrl+Z dans le champ.
        option = next(i for i in range(int(search.property("suggestionCount")))
                      if self._eval_text(search, i) == target)
        for _ in range(option + 1):
            QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(200)
        self.assertEqual(self.data.editSpecies, target)
        entry.forceActiveFocus()
        QTest.qWait(80)
        QTest.keyClick(window, Qt.Key_Z, Qt.ControlModifier)
        QTest.qWait(200)
        self.assertEqual(self.data.editSpecies, bare, "l'espèce d'avant, pas « %s »" % typed)
        self.assertFalse(self.data.registryRowDirty)
        self.data.discardRowEdits()
        self._leave_fiche()

    def test_vider_le_champ_ne_le_remplit_pas_du_genre(self):
        bare = self._fishial_only_label()
        self._identify(self.ann_ids[1], bare)
        self._select(self.ann_ids[1])
        window = self._open()
        search = _x2._named(window, "speciesTaxonField")[0]
        entry = next(t for t in _x2._tree(search) if t.objectName() == "taxonSearchInput")
        entry.forceActiveFocus()
        QTest.qWait(80)
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(window, Qt.Key_Delete)
        QTest.qWait(250)
        self.assertEqual(entry.property("text"), "", "le champ vidé reste vide pendant la saisie")
        QTest.keyClick(window, Qt.Key_Escape)
        self.data.discardRowEdits()
        self._leave_fiche()

    @staticmethod
    def _eval_text(search, index):
        options = search.property("filteredOptions")
        options = options.toVariant() if hasattr(options, "toVariant") else options
        return str(options[index]["text"])


# ── 11. Bilan : la phrase de Mesure devant « Annuler » ──────────────────────

import test_simple_session_export_qml as _export  # noqa: E402


class BilanApprentissageTest(unittest.TestCase):
    setUpClass = classmethod(_export.SimpleSessionExportQmlTest.setUpClass.__func__)
    tearDownClass = classmethod(_export.SimpleSessionExportQmlTest.tearDownClass.__func__)

    def test_la_ligne_fishial_dit_ce_qu_annuler_defait(self):
        text = "Appris dans cette session : 4 images pour 4 espèces"
        component = QQmlComponent(self.engine)
        component.setData((
            "import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
            "Window { width: 1366; height: 600; color: Theme.bg\n"
            "  SessionReport { width: parent.width; report: ({ learning: { images: 4, species: 4, "
            f"learnable: 0, text: '{text}' }}, fish: [], takes: [] }}) }} }}"
        ).encode(), QUrl("inline:lot-f-bilan.qml"))
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        window.show()
        QTest.qWait(200)
        try:
            items = [i for i in _y3.vl.tree(window) if i.objectName() == "reportLearningText"]
            self.assertEqual([i.property("text") for i in items], [text])
            self.assertTrue([i for i in _y3.vl.tree(window)
                             if i.objectName() == "reportLearningUndo" and i.isVisible()])
        finally:
            window.close()
            window.deleteLater()


def load_tests(loader, tests, pattern):
    """Le banc de `SessionWorkbenchTest` sans ses essais : seuls ceux du lot F."""
    suite = unittest.TestSuite()
    for case in (RulesTest, LotFMainQmlTest, EspeceAnnulerTest, BilanApprentissageTest):
        suite.addTests(loader.loadTestsFromTestCase(case))
    suite.addTest(SyncWarningTest("lot_f_prise_non_synchronisee_ouverte"))
    return suite


if __name__ == "__main__":
    unittest.main()
