"""Lot S3 : fin de la simplification (11/12/2026).

Le lot retire, renomme ou déplace ; il n'ajoute ni bouton, ni menu, ni
fenêtre. Ces invariants gardent :

A1. La ligne d'une prise ouvre directement la fenêtre Importer au format de
    la prise (jamais la reprise d'une autre session, qui remplacerait la
    calibration 1) ; sans calibration calculée, le lien du bloc Calibration
    dit « Reprendre la calibration d'une autre session ».
A2. Le bandeau de Mesure porte le remède de la ligne de la prise ; « Refaire »
    et « Refaites » ont disparu. (Le geste lui-même est éprouvé sur le vrai
    contrôleur dans `test_measure_entry_after_calibration_qml`.)
A3. « Synchronisée » ne s'affiche ni avec une synchro déduite à vérifier, ni
    quand les vues ont quitté le décalage enregistré ; le panneau des courbes
    n'existe que s'il a des courbes.
A4. Champs de session : un échec d'écriture rend « Enregistrement refusé. »
    et les champs reviennent à la ligne stockée ; date illisible dite comme
    telle ; lieu et date vérifiés avant d'écrire le nom.
B5. Prise pas mesurable juste : pastille ambre (triangle), mesurée ou
    ouverte ; « Mesurer la prise N » n'est alors pas le bouton bleu plein.
B6. La pastille de la calibration s'appelle « Mire » (l'onglet garde
    « Calibration »).
B7. Fiche à 1366 × 768 : pas de titre en double ; « Marquer une durée » et le
    type de durée visibles entiers ; les liens rares sous les comportements.
B9. Barre du haut : voyant de la machine seulement connectée ou en erreur ;
    plus de « Sync OK ».
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_barre_haut_place as bar  # noqa: E402
import test_measure_dock_layout as dock  # noqa: E402
import test_video_layout_qml as vl  # noqa: E402
from test_lot_fc_videos import LotFCBase  # noqa: E402
from interface.test_sessions_ui_qml import SessionsUiQmlTest, tree, visible_items  # noqa: E402

QML = APP_ROOT / "qml"


def _code(*parts: str) -> str:
    """Le QML sans ses commentaires de ligne (ils citent l'ancien)."""
    text = QML.joinpath(*parts).read_text(encoding="utf-8")
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("//"))


def _named(window, name, visible=True):
    return [i for i in vl.tree(window) if i.objectName() == name and (not visible or i.isVisible())]


def _bottom(item) -> float:
    return item.mapToScene(QPointF(0, item.height())).y()


def _top(item) -> float:
    return item.mapToScene(QPointF(0, 0)).y()


# ── A4 et B6 : le vrai contrôleur ────────────────────────────────────────────

class ChampsDeSessionS3Test(LotFCBase):
    def test_echec_d_ecriture_dit_et_champs_revenus(self):
        from src.controllers import session_controller as sc

        sid = self._create(site="Récif A")
        self._attach(sid, "L1", "R1")
        self._select(sid)
        data = self.ctrl.data()
        # Ce que la page Mesure affichait avant : il ne doit pas ressortir.
        data._set_status("Ligne enregistrée : Chaetodon auriga")
        with patch("fish_annotate.update_session", side_effect=RuntimeError("disk I/O error")):
            refusal = self.sessions.saveSelectedFields("Ailleurs", "2026-12-01", "Houle")
        self._pump()
        self.assertEqual(refusal, "Enregistrement refusé.")
        self.assertEqual(refusal, sc.SESSION_FIELDS_REFUSED_TEXT)
        # Les champs partagés avec la page reviennent à la ligne stockée.
        self.assertEqual(data.sessionSite, "Récif A")
        self.assertEqual(data.sessionDate, "2026-11-20")
        self.assertEqual(data.sessionNotes, "")
        stored = self._session(sid)
        self.assertEqual(stored["site"], "Récif A")
        self.assertEqual(str(stored["session_date"])[:10], "2026-11-20")
        # Sans la panne, la même écriture passe (le refus venait bien d'elle).
        self.assertEqual(self.sessions.saveSelectedFields("Ailleurs", "2026-12-01", "Houle"), "")
        self.assertEqual(self._session(sid)["site"], "Ailleurs")

    def test_date_illisible_dite_comme_telle_sans_rien_ecrire(self):
        sid = self._create(site="Récif A")
        self._select(sid)
        for call in (lambda: self.sessions.checkSelectedFields("Récif B", "pas une date"),
                     lambda: self.sessions.saveSelectedFields("Récif B", "pas une date", "n")):
            self.assertEqual(call(), "Date illisible (jj/mm/aaaa)")
        self.assertEqual(self.sessions.checkSelectedFields("", "2026-12-01"),
                         "Le lieu et la date sont obligatoires.")
        self.assertEqual(self.sessions.checkSelectedFields("Récif B", ""),
                         "Le lieu et la date sont obligatoires.")
        # Les deux écritures tolérées par la base passent la vérification.
        for date in ("2026-12-01", "01/12/2026"):
            self.assertEqual(self.sessions.checkSelectedFields("Récif B", date), "", date)
        stored = self._session(sid)
        self.assertEqual(stored["site"], "Récif A")
        self.assertEqual(str(stored["session_date"])[:10], "2026-11-20")

    def test_pastille_de_la_calibration_nommee_mire(self):
        from src.controllers import session_controller as sc

        sid = self._create()
        self._attach(sid, "L1", "R1")
        self._select(sid)
        labels = [c["label"] for c in self.sessions.contextChips]
        self.assertEqual(labels, [sc.CHIP_CALIBRATION_LABEL, "Prise 1"])
        self.assertEqual(sc.CHIP_CALIBRATION_LABEL, "Mire")
        # Aucune pastille ne porte le nom d'un onglet.
        import re

        tabs = re.findall(r'\[qsTr\("([^"]+)"\), \d+\]', _code("Main.qml"))
        self.assertIn("Calibration", tabs)
        self.assertFalse(set(labels) & set(tabs), (labels, tabs))


# ── A1 et A4 : page Sessions ─────────────────────────────────────────────────

class PageSessionsS3Test(SessionsUiQmlTest):
    def test_refus_des_champs_avant_d_ecrire_le_nom(self):
        window = self.page()
        self.click(window, self.one(window, "renameSessionButton"))
        QTest.qWait(250)
        fields = {n: [o for o in tree(window) if o.objectName() == n][0]
                  for n in ("sessionTitleField", "sessionSiteField", "sessionDateField")}
        name_before = self.sessions.selectedName
        fields["sessionTitleField"].setProperty("text", "Un autre nom")
        fields["sessionDateField"].setProperty("text", "pas une date")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(80)
        self.assertEqual(self.one(window, "renameHint").property("text"), "Date illisible (jj/mm/aaaa)")
        self.assertFalse([c for c in self.sessions.calls if c[0] in ("renameSelected", "saveSelectedFields")],
                         "rien n'est écrit avant que les champs soient bons")
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(80)
        self.assertEqual(self.sessions.selectedName, name_before, "refus puis Échap : le nom n'a pas changé")
        # Champs bons : le nom puis les champs s'écrivent, dans cet ordre.
        self.click(window, self.one(window, "renameSessionButton"))
        QTest.qWait(250)
        fields["sessionTitleField"].setProperty("text", "Un autre nom")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(120)
        order = [c[0] for c in self.sessions.calls
                 if c[0] in ("checkSelectedFields", "renameSelected", "saveSelectedFields")]
        self.assertEqual(order[-3:], ["checkSelectedFields", "renameSelected", "saveSelectedFields"])
        self.assertEqual(self.sessions.selectedName, "Un autre nom")

    def _calibration(self, **changes):
        self.sessions._details["s-recif"]["calibration"].update(changes)
        self.sessions.selectedChanged.emit()
        QTest.qWait(120)

    def test_lien_du_bloc_calibration_dit_ce_qu_il_ouvre(self):
        window = self.page()
        link = self.calibration_link(window)
        self.assertEqual(link.property("text"), "Ajouter une calibration")
        # Mire synchronisée, pas encore calculée : la fenêtre ne propose que
        # la reprise d'une autre session, le lien le dit.
        self._calibration(calibrated=False, statusLabel="À calibrer")
        link = self.one(window, "addCalibrationLink")
        self.assertEqual(link.property("text"), "Reprendre la calibration d'une autre session")
        self.click(window, link)
        QTest.qWait(220)
        self.assertFalse(visible_items(window, lambda i: i.objectName() == "addCalibrationImportRow"))
        self.assertTrue(visible_items(window, lambda i: i.objectName() == "copyCalibrationRow"))

    def test_ligne_d_une_prise_n_ouvre_jamais_la_reprise(self):
        page = _code("pages", "SessionsPage.qml")
        row = page[page.index('objectName: "takeActionButton"'):page.index('objectName: "takeMoreButton"')]
        self.assertNotIn("openAddCalibration", row)
        self.assertNotIn("copyCalibMenu", row)
        # Lot G : la ligne n'ouvre plus la fenêtre Importer non plus ; son
        # bouton fait le remède de la règle (synchroniser, mesurer, étape suivante).
        self.assertNotIn("addTakesDialog", row)
        self.assertIn("remedy.kind === \"sync\" ? root.openTake(takeRow.modelData, 2)", row)
        # Le geste « deux sources » ne part plus que du bloc Calibration.
        self.assertEqual(page.count("root.openAddCalibration("), 2)

        self.sessions._details["s-recif"]["takes"][1]["resolutionDetail"] = "Calibration en 96 × 64, vidéos 64 × 48"
        self.sessions.selectedChanged.emit()
        window = self.page()
        buttons = visible_items(window, lambda i: i.objectName() == "takeActionButton")
        self.assertEqual({str(b.property("text")) for b in buttons}, {"Mesurer", "Synchroniser"})
        self.click(window, buttons[1])
        QTest.qWait(300)
        self.assertFalse(visible_items(window, lambda i: i.objectName() in
                                       ("copyCalibrationRow", "addCalibrationImportRow")),
                         "un clic : pas de fenêtre de choix")
        self.assertFalse(window.findChild(QObject, "addTakesDialog").property("opened"))


# ── A2 : textes du bandeau ───────────────────────────────────────────────────

class BandeauDeMesureS3Test(unittest.TestCase):
    def test_plus_de_refaire(self):
        # Lot G : plus de bandeau du tout (ni « Refaire », ni remède) ; il ne
        # reste que le détail de `calib_resolution.describe`, sans phrase d'alerte.
        from src.util import calib_resolution as cr

        for retired in ("MEASURE_WARNING_TEXT", "MEASURE_INFERRED_WARNING_TEXT", "PAIR_WARNING_TEXT"):
            self.assertFalse(hasattr(cr, retired), retired)
        page = _code("pages", "MeasurePage.qml")
        for retired in ("measureResolutionBanner", "remedyTake", "redoCalibration", "Refai",
                        "calibrationMismatch", "resolutionWarning"):
            self.assertNotIn(retired, page)
        self.assertIn("text: Measure.resolutionDetail", page)


# ── A3 et B5 : page Synchronisation ──────────────────────────────────────────

class SynchronisationS3Test(vl.VideoLayoutQmlTest):
    def _open(self, sessions=None):
        self.controller.currentPage = 2
        sync = self.controller.sync()
        sync._step = 2
        sync.stepChanged.emit()
        self.addCleanup(lambda: (setattr(sync, "_step", 0), sync.stepChanged.emit()))
        ctx = self._sync_context(sync, sessions) if sessions is not None else None
        window = self._window(vl.SYNC_QML, 1366, 768, ctx)
        QTest.qWait(150)
        return sync, window

    def test_synchronisee_seulement_sans_doute(self):
        sync, window = self._open()
        self.assertEqual(len(_named(window, "syncDoneLabel")), 1)
        self.assertEqual(_named(window, "syncDoneLabel")[0].property("text"), "Synchronisée")
        # Sans courbes, le panneau n'annonce rien.
        self.assertEqual(_named(window, "brightnessCurvesPanel"), [])
        texts = [str(i.property("text")) for i in vl.tree(window) if i.isVisible() and i.property("text")]
        self.assertFalse([t for t in texts if "après la détection du flash" in t], texts)

        # Les vues ont quitté le décalage enregistré.
        sync._sync_dirty = True
        sync.syncDirtyChanged.emit()
        QTest.qWait(60)
        self.assertEqual(_named(window, "syncDoneLabel"), [])
        sync._sync_dirty = False
        sync.syncDirtyChanged.emit()
        QTest.qWait(60)
        self.assertEqual(len(_named(window, "syncDoneLabel")), 1)

        # Synchro déduite de la prise précédente, à vérifier.
        saved = sync._derive_info
        sync._derive_info = {"pending": True}
        sync.deriveChanged.emit()
        QTest.qWait(60)
        self.assertTrue(sync.derivedSyncPending)
        self.assertEqual(_named(window, "syncDoneLabel"), [])
        sync._derive_info = saved
        sync.deriveChanged.emit()
        QTest.qWait(60)
        self.assertEqual(len(_named(window, "syncDoneLabel")), 1)
        window.close()

    def test_mesurer_la_prise_reste_l_action_principale_a_une_autre_resolution(self):
        # Lot G : une autre résolution que la mire ne change rien au bouton.
        sessions = vl.FakeSessions()
        sessions.set_active("s-recif")
        sync, window = self._open(sessions)
        button = _named(window, "syncStepButton", visible=False)[0]
        self.assertEqual(button.property("text"), "Mesurer la prise 3")
        self.assertFalse(button.property("quiet"))
        sessions.warn_resolution("s-recif", sessions._details["s-recif"]["active"]["pairId"],
                                 "Calibration en 96 × 64, vidéos 64 × 48")
        QTest.qWait(80)
        self.assertFalse(button.property("quiet"), "toujours l'action principale")
        self.assertEqual(button.property("text"), "Mesurer la prise 3")
        self.assertNotIn("activeTakeMismatch", _code("pages", "SyncPage.qml"))
        window.close()


# ── B5 et B9 : barre du haut ─────────────────────────────────────────────────

class BarreDuHautS3Test(bar.TopBarRoomTest):
    def _chips(self, window):
        return {str(c.property("modelData")["label"]): c for c in _named(window, "sessionChip", visible=False)}

    def _bar_texts(self, window):
        top = next(i for i in vl.tree(window) if i.objectName() == "topBar")
        stack, out = [top], []
        while stack:
            item = stack.pop()
            if item.isVisible():
                if item.property("text"):
                    out.append(str(item.property("text")))
                stack.extend(item.childItems())
        return out

    def test_pastilles_sans_ambre_a_une_autre_resolution(self):
        # Lot G : la pastille lit l'état de la règle (fait, prête, à faire) ;
        # une autre résolution que la mire ne la colore plus.
        detail = self.sessions._details["s-recif"]
        measured, opened = detail["takes"][0], detail["takes"][2]
        saved = (dict(measured), dict(opened))
        self.addCleanup(lambda: (measured.clear(), measured.update(saved[0]),
                                 opened.clear(), opened.update(saved[1]),
                                 self.sessions.selectedChanged.emit()))
        for take in (measured, opened):
            take.update(resolutionDetail="Calibration en 96 × 64, vidéos 64 × 48")
        self.sessions.selectedChanged.emit()
        window = self.main_window(bar.PAGES["Mesure"], 1920, 1080)
        chips = self._chips(window)
        done, active, fine = chips["Prise 1"], chips["Prise 3"], chips["Prise 2"]
        self.assertTrue(done.property("isDone"), "mesurée : coche verte")
        self.assertTrue(active.property("isActive"))
        self.assertTrue(fine.property("isDone"))
        theme = {k: self._qml(window, f"Theme.{k}").name() for k in ("warn", "ok")}
        for chip in (done, fine):
            self.assertEqual(self._qml(chip, "border.color").name(), theme["ok"])
        self.assertNotEqual(self._qml(active, "border.color").name(), theme["warn"])
        for chip, label in ((done, "Prise 1"), (active, "Prise 3")):
            texts = [str(i.property("text")) for i in self._under(chip) if i.property("text")]
            self.assertEqual(texts, [label])
        window.close()
        # Repliées (1366) : plus de pastille « en problème » à côté du menu.
        window = self.main_window(bar.PAGES["Mesure"], 1366, 768)
        self.assertEqual(_named(window, "sessionProblemChip", visible=False), [])
        self.assertEqual(len(_named(window, "sessionChipFold")), 1)
        bar_qml = _code("components", "SessionBar.qml")
        for retired in ("chipMismatch", "isProblem", "activeProblem", "todoWord"):
            self.assertNotIn(retired, bar_qml)
        window.close()

    @staticmethod
    def _under(item):
        stack, out = [item], []
        while stack:
            current = stack.pop()
            out.append(current)
            stack.extend(current.childItems())
        return out

    def _qml(self, item, script):
        from PySide6.QtQml import QQmlExpression, qmlContext

        expr = QQmlExpression(qmlContext(item), item, script)
        value = expr.evaluate()
        self.assertFalse(expr.hasError(), expr.error().toString() if expr.hasError() else "")
        return value[0] if isinstance(value, tuple) else value

    def test_voyants_seulement_quand_ils_disent_quelque_chose(self):
        device = self.controller.device()

        def state(connected, error=""):
            device._connected = connected
            device._last_error = error
            device.connectedChanged.emit()
            device.lastErrorChanged.emit()
            QTest.qWait(60)

        self.addCleanup(lambda: state(True))
        with patch("src.util.paths.sync_exists", return_value=True), \
                patch("src.util.paths.calibration_exists", return_value=True):
            self.controller.projectStateChanged.emit()
            window = self.main_window(bar.PAGES["Mesure"], 1920, 1080)
            # Ni machine ni erreur : rien à droite, même avec la synchro faite.
            state(False)
            self.assertEqual(_named(window, "topBarMachineStatus"), [])
            texts = " ".join(self._bar_texts(window))
            for gone in ("Machine", "déconnectée", "Sync OK"):
                self.assertNotIn(gone, texts)
            self.assertEqual(_named(window, "topBarSyncStatus", visible=False), [])
            # Erreur de connexion : le voyant le dit.
            state(False, "Connexion impossible : COM7")
            self.assertEqual(len(_named(window, "topBarMachineStatus")), 1)
            self.assertIn("Machine · erreur", self._bar_texts(window))
            # Connectée : le port.
            device._port = "COM7"
            device.portNameChanged.emit()
            state(True)
            self.assertIn("Machine · COM7", self._bar_texts(window))
            window.close()
        self.controller.projectStateChanged.emit()
        main = _code("Main.qml")
        for gone in ("Sync OK", "topBarSyncStatus", "Machine · déconnectée"):
            self.assertNotIn(gone, main)


# ── B7 : fiche du poisson à 1366 × 768 ───────────────────────────────────────

class FicheS3Test(dock.MeasureDockLayoutTest):
    def test_comportements_visibles_sans_defiler_a_1366(self):
        data = self.controller.data()
        self.controller.currentPage = 4
        data.loadEventTypes()
        self.assertTrue(data.durationEventTypes, "au moins un type de durée (Broutage)")
        data._registry.set_rows([
            {"ann_id": "r1", "frame_index_abs": 10330, "measurement_mm": 209.5,
             "species": "Acanthurus chirurgus"},
        ])
        data.registryChanged.emit()
        saved = (data._selected_ann_id, data._edit_species, data._edit_measurement_mm)
        data._selected_ann_id = "r1"
        data._edit_species = "Acanthurus chirurgus"
        data._edit_measurement_mm = 209.5
        for signal in (data.selectedAnnIdChanged, data.editSpeciesChanged, data.editMeasurementMmChanged):
            signal.emit()

        def restore():
            data._selected_ann_id, data._edit_species, data._edit_measurement_mm = saved
            for signal in (data.selectedAnnIdChanged, data.editSpeciesChanged, data.editMeasurementMmChanged):
                signal.emit()
            data._registry.set_rows([])
            data.registryChanged.emit()

        self.addCleanup(restore)
        window = self._window(1366, 768)
        self._reset_state(window)
        QTest.qWait(300)
        fiche = window.findChild(dock.QQuickItem, "fishWorkflowPanel")
        self.assertTrue(fiche.property("docked"))
        self.assertTrue(fiche.property("narrow"), "rail resserré à 1366 px")
        self.assertTrue(fiche.property("isSaved"))
        flick = _named(window, "fishWorkflowFlick")[0]
        self.assertEqual(flick.property("contentY"), 0, "sans défiler")

        # Lot U : l'espèce une seule fois, dans le champ ; le titre porte le
        # numéro du registre à toutes les largeurs.
        self.assertEqual([t.property("text") for t in _named(window, "fishNameTitle")], ["Poisson 1"])
        self.assertEqual(len(_named(window, "speciesTaxonField")), 1)
        self.assertEqual(_named(window, "fishStateBadge", visible=False), [], "plus de badge")
        self.assertEqual([t.property("text") for t in _named(window, "fishStateText")], ["Enregistré"],
                         "l'état reste dit, sur sa ligne")
        texts = [i.property("text") for i in BarreDuHautS3Test._under(fiche) if i.isVisible()
                 and i.inherits("QQuickText")]
        self.assertEqual(texts.count("Espèce"), 1)
        self.assertEqual(sum("chirurgus" in str(t) for t in texts), 1, "le nom latin une seule fois")

        # « Suivre » et la puce du type de suivi, entiers, sans défiler.
        limit = min(_bottom(flick), float(window.height()))
        follow = _named(window, "gestureFollow")[0]
        title = next(i for i in BarreDuHautS3Test._under(follow) if i.property("text") == "Suivre")
        key = data.durationEventTypes[0]["key"]
        chip = _named(window, "followChip_" + key)[0]
        for item, what in ((title, "« Suivre »"), (chip, "puce du type de suivi")):
            self.assertGreaterEqual(_top(item), _top(flick) - 0.5, what)
            self.assertLessEqual(_bottom(item), limit + 0.5, f"{what} coupé à 1366 × 768")
        self.assertEqual(_named(window, "gestureDuration", visible=False), [], "une durée est un suivi")

        # Les gestes rares sont au menu « … » de l'en-tête : plus de liens
        # sous les comportements.
        self.assertEqual(_named(window, "fishRareLinks", visible=False), [])
        more = _named(window, "fishMoreButton")
        self.assertEqual(len(more), 1)
        self.assertLessEqual(_bottom(more[0]), _top(flick) + 0.5, "dans l'en-tête")
        for name, text in (("remeasureFishLink", "Mesurer à nouveau"),
                           ("deleteObservationButton", "Supprimer ce poisson")):
            entry = window.findChild(dock.QQuickItem, name)
            self.assertIsNotNone(entry, name)
            self.assertEqual(entry.property("text"), text)
        self.assertTrue(fiche.property("canRemeasure"))
        # Un seul « Mesurer » : celui de la section s'efface pour ce poisson.
        self.assertEqual(_named(window, "measureSelectedBoxButton"), [])
        window.close()

    def test_gestes_rares_ranges_au_menu_de_l_en_tete(self):
        """Lot S3 : les gestes rares ne poussent pas les comportements sous le
        pli. Lot U : ils sont au menu « … » de l'en-tête, plus en liens."""
        fiche = _code("components", "FishWorkflowPanel.qml")
        events = fiche.index("FishEventsPanel {")
        menu = fiche.index('objectName: "fishMoreMenu"')
        state = fiche.index('objectName: "fishStateLine"')
        self.assertNotIn("fishRareLinks", fiche)
        self.assertLess(menu, events)
        for name in ("remeasureFishLink", "resetIdentificationButton", "deleteObservationButton",
                     "reviewObservationButton", "trackDetachButton", "clearStereoPointsButton",
                     "clearMeasurementButton"):
            self.assertEqual(fiche.count(f'objectName: "{name}"'), 1, name)
            self.assertLess(menu, fiche.index(f'objectName: "{name}"'), name)
            self.assertLess(fiche.index(f'objectName: "{name}"'), state, name)
        # Sans longueur : « Mesurer » reste à côté de la longueur.
        top = fiche.index('objectName: "measureSelectedBoxButton"')
        self.assertLess(top, events)
        self.assertIn("visible: root.lengthMm <= 0 && !root.storedDoubtShown", fiche[top:top + 600])
        # Le titre reste à toutes les largeurs (lot U : il porte le numéro).
        self.assertNotIn("titleShown", fiche)


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    """Seuls les tests de ce module (pas ceux hérités des classes de base)."""
    suite = unittest.TestSuite()
    # Les pages QML d'abord : le moteur de mesure, une fois chargé, empêche
    # le greffon QtQuick.Dialogs de se charger.
    for case in (PageSessionsS3Test, BandeauDeMesureS3Test, SynchronisationS3Test,
                 BarreDuHautS3Test, FicheS3Test, ChampsDeSessionS3Test):
        names = [n for n in loader.getTestCaseNames(case) if n in vars(case)]
        suite.addTests(case(n) for n in names)
    return suite


if __name__ == "__main__":
    unittest.main()
