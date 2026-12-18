"""Lot S2 : suite de la simplification (11/12/2026).

Le lot retire, déplace ou fusionne ; il n'ajoute ni bouton, ni tiroir, ni
fenêtre. Ces invariants gardent :

1. Lieu, date et notes d'une session se modifient au crayon de son nom
   (page Sessions), avec le nom, et s'écrivent en base.
2. Le refus de la croix ne renvoie au menu « … » que s'il existe une autre
   session où déplacer la prise.
3. Mesure : dès 1366 × 768, fiche resserrée en rail et registre sous les
   vues ; chaque vue montre l'image sur au moins 560 px de large.
4. Un message, une action : le bandeau de résolution porte son remède (lot
   S3 : celui de la ligne de la prise) ; « Enregistrer le poisson » ne s'affiche pas pour un
   poisson enregistré et non modifié.
5. Pas de répétition : pastilles IA une seule fois, « Revoir l'image N »
   seulement quand on a quitté l'image, doute de longueur dit une fois dans
   le Bilan.
6. L'étape suivante de la Calibration est sous la qualité, pas en bas du
   panneau ; la synchro faite se dit en un mot.
7. Une seule entrée « Ajouter une calibration », qui propose les deux sources
   (lot S3 : depuis le bloc Calibration ; la ligne d'une prise importe sa mire).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from test_lot_fc_videos import LotFCBase  # noqa: E402
from interface.test_sessions_ui_qml import SessionsUiQmlTest, tree, visible_items  # noqa: E402

QML = APP_ROOT / "qml"


def _read(*parts: str) -> str:
    return QML.joinpath(*parts).read_text(encoding="utf-8")


def _code(text: str) -> str:
    """Le QML sans ses commentaires de ligne (les commentaires citent l'ancien)."""
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("//"))


# ── 1. Lieu, date et notes : le contrôleur écrit en base ────────────────────

class ChampsDeSessionTest(LotFCBase):
    def test_lieu_date_et_notes_s_enregistrent(self):
        sid = self._create(site="Récif A")
        self._attach(sid, "L1", "R1")
        self._select(sid)
        self.assertEqual(self.sessions.selectedSite, "Récif A")
        refusal = self.sessions.saveSelectedFields("  Passe de Toliara ", "2026-12-01", "Houle forte")
        self._pump()
        self.assertEqual(refusal, "")
        stored = self._session(sid)
        self.assertEqual(stored["site"], "Passe de Toliara")
        self.assertEqual(str(stored["session_date"])[:10], "2026-12-01")
        self.assertEqual(stored["notes"], "Houle forte")
        # La page relit ce qui vient d'être écrit, sans changer de session.
        self.assertEqual(self.sessions.selectedId, sid)
        self.assertEqual(self.sessions.selectedSite, "Passe de Toliara")
        self.assertEqual(self.sessions.selectedDate, "2026-12-01")
        self.assertEqual(self.sessions.selectedNotes, "Houle forte")
        # Les médias de la prise reçoivent le lieu (l'export d'abondance le lit là).
        import fish_db_stats as fdb

        media = fdb.get_session_metadata(stored["pairs"][0]["left_media_id"])
        self.assertEqual(media["site"], "Passe de Toliara")
        self.assertEqual(media["notes"], "Houle forte")

    def test_refus_dit_en_une_phrase_rien_n_est_ecrit(self):
        sid = self._create(site="Récif A")
        self._select(sid)
        for site, date in (("", "2026-12-01"), ("Récif B", ""), ("Récif B", "pas une date")):
            refusal = self.sessions.saveSelectedFields(site, date, "note")
            self._pump()
            self.assertTrue(refusal, (site, date))
            if not site or not date:
                # La phrase de la page, pas le statut du contrôleur de données.
                self.assertEqual(refusal, "Le lieu et la date sont obligatoires.", (site, date))
            stored = self._session(sid)
            self.assertEqual(stored["site"], "Récif A", (site, date))
            self.assertEqual(str(stored["session_date"])[:10], "2026-11-20", (site, date))
            self.assertFalse(stored.get("notes"), (site, date))
        self.assertIn("obligatoires", self.sessions.saveSelectedFields("", "", ""))

    def test_sans_session_choisie_rien_a_enregistrer(self):
        self.assertTrue(self.sessions.saveSelectedFields("Récif", "2026-12-01", ""))


# ── 9. Un échec qui n'allait que dans une console retirée se dit à l'écran ──

class EchecsDitsALEcranTest(LotFCBase):
    def test_synchro_et_calibration(self):
        sync, calib = self.ctrl.sync(), self.ctrl.calibration()
        # Synchro : caler sans vidéo prête.
        sync.applyManualFromCurrent()
        self.assertIn("Vidéos pas encore prêtes : attendez la fin du chargement.", self._notices("warning"))
        # Calibration : un export qui échoue vraiment (aucune calibration à
        # exporter) passe par le même canal, avec son détail.
        target = str(self.root / "export" / "calib.zip")
        with patch("src.controllers.calibration_controller.QFileDialog.getSaveFileName",
                   return_value=(target, "")):
            calib.exportCalibrationPackage()
        failed = [n for n in self.ctrl.recentNotices()
                  if n[0] == "error" and n[1] == "L'export de la calibration a échoué."]
        self.assertEqual(len(failed), 1, self.ctrl.recentNotices())
        self.assertTrue(failed[0][2], "le détail de l'échec accompagne le message")
        self.assertIn(f"[!] L'export de la calibration a échoué. : {failed[0][2]}", calib.logs.fullText)
        self.assertFalse(Path(target).exists())

    def test_cadres_non_relus_dits_dans_mesure(self):
        """Les trois relectures des cadres enregistrés, mises en échec pour de
        vrai : chacune le dit dans le message de la page Mesure."""
        self._session_with_take()
        fish = self.ctrl.fish()
        path = self.measure.leftVideo
        boom = RuntimeError("base illisible")

        def reset():
            fish._set_status("")
            self.assertEqual(fish.statusText, "")

        # 1. Cadres des poissons enregistrés (relecture du registre).
        reset()
        with patch.object(self.ctrl.data(), "saved_boxes_for_current_media", side_effect=boom):
            fish.refreshSavedBoxes()
        self.assertEqual(fish.statusText, fish.OVERLAY_UNREADABLE_TEXT)
        # 2. Index des annotations, lu directement.
        reset()
        fish._annotation_overlay_cache = None
        fish._overlay_pending_gen = -1
        with patch("fish_annotate.list_video_annotation_overlays", side_effect=boom):
            fish._annotation_overlays()
        self.assertEqual(fish.statusText, fish.OVERLAY_UNREADABLE_TEXT)
        # 3. Le même index, lu hors du fil de l'interface puis posé.
        reset()
        fish._overlay_gen += 1
        fish._overlay_pending_gen = fish._overlay_gen
        with patch("fish_annotate.list_video_annotation_overlays", side_effect=boom):
            result = fish._read_overlay_data(fish._overlay_gen, path)
        fish._on_overlay_data_read(result)
        self.assertEqual(fish.statusText, fish.OVERLAY_UNREADABLE_TEXT)
        self.assertIn("[!] Relecture annotations : base illisible", fish.logs.fullText)

    def test_plus_d_echec_muet_dans_synchro_et_calibration(self):
        """Chaque « [!] » d'un geste refusé passe par `_warn` (journal + écran) ;
        il ne reste au journal seul que des remarques (cadre absent : image
        entière, poignées non enregistrées, mire suggérée, fichier absent que
        la session signale déjà)."""
        import re

        allowed = {
            "sync_controller.py": ("Enregistrement des cadres du flash", "Impossible d'ouvrir la vidéo",
                                   "Synchro déduite", "Cadre gauche manquant", "Cadre droite manquant"),
            "calibration_controller.py": ("Début et fin non enregistrés", "Mire détectée", "Import calibration",
                                          "Dictionnaire utilisé"),
        }
        for name, kept in allowed.items():
            source = (APP_ROOT / "src" / "controllers" / name).read_text(encoding="utf-8")
            self.assertIn("def _warn(self, text: str", source, name)
            silent = [m.group(0) for m in re.finditer(r'_logs\.append\(\s*f?"\[!\][^"]*', source)]
            unknown = [s for s in silent if not any(k in s for k in kept) and "[!] {text}" not in s]
            self.assertEqual(unknown, [], name)


# ── 1 et 2. Page Sessions : le crayon, le refus de la croix, la fusion ──────

class PageSessionsTest(SessionsUiQmlTest):
    def _field(self, window, name):
        return [o for o in tree(window) if o.objectName() == name][0]

    def test_le_crayon_modifie_aussi_lieu_date_et_notes(self):
        window = self.page()
        site, date, notes = (self._field(window, n) for n in
                             ("sessionSiteField", "sessionDateField", "sessionNotesField"))
        self.assertFalse(site.isVisible(), "hors édition, la page ne montre pas de champs")
        pencils = visible_items(window, lambda i: i.objectName() == "renameSessionButton")
        self.assertEqual(len(pencils), 1, "un seul crayon : aucun bouton ajouté")
        self.click(window, pencils[0])
        QTest.qWait(250)
        for field in (site, date, notes):
            self.assertTrue(field.isVisible())
        # Préremplis avec ce que la session porte déjà.
        self.assertEqual(site.property("text"), self.sessions.selectedSite)
        self.assertEqual(date.property("text"), self.sessions.selectedDate)
        self.assertTrue(site.property("text"))

        # Lieu vidé : refus dit sur place, l'édition reste ouverte.
        site.setProperty("text", "")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(80)
        self.assertTrue(site.isVisible())
        self.assertIn("obligatoires", self.one(window, "renameHint").property("text"))

        site.setProperty("text", "Passe de Toliara")
        date.setProperty("text", "2026-12-01")
        notes.setProperty("text", "Houle forte")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(120)
        self.assertIn(("saveSelectedFields", "Passe de Toliara", "2026-12-01", "Houle forte"),
                      self.sessions.calls)
        self.assertFalse(site.isVisible(), "enregistré : l'édition se referme")
        texts = [t.property("text") for t in tree(window) if t.inherits("QQuickText") and t.isVisible()]
        self.assertTrue([t for t in texts if "Passe de Toliara" in str(t)], "l'en-tête dit le nouveau lieu")

    def test_echap_n_enregistre_rien(self):
        window = self.page()
        self.click(window, self.one(window, "renameSessionButton"))
        QTest.qWait(250)
        self._field(window, "sessionSiteField").setProperty("text", "Ailleurs")
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(80)
        self.assertFalse([c for c in self.sessions.calls if c[0] == "saveSelectedFields"])

    def _refusal(self, window):
        crosses = visible_items(window, lambda i: i.objectName() == "takeRemoveButton")
        page = next(o for o in tree(window) if o.property("removeRefusal") is not None)
        self.click(window, crosses[0])
        QTest.qWait(260)
        return str(page.property("removeRefusal"))

    def test_refus_de_la_croix_sans_autre_session(self):
        self.sessions.no_move_targets = True
        self.sessions.moveTargetsChanged.emit()
        window = self.page()
        self.assertFalse(visible_items(window, lambda i: i.objectName() == "takeMoreButton"),
                         "sans autre session, pas de menu « … » où déplacer")
        refusal = self._refusal(window)
        self.assertTrue(refusal.endswith("elle ne peut pas être retirée."), refusal)
        self.assertNotIn("menu", refusal)
        self.assertNotIn("Déplacez", refusal)

    def test_refus_de_la_croix_avec_une_autre_session(self):
        window = self.page()
        refusal = self._refusal(window)
        self.assertIn("elle ne peut pas être retirée.", refusal)
        self.assertIn("Déplacez-la vers une autre session (menu « … » de la ligne).", refusal)

    def test_une_seule_entree_pour_ajouter_une_calibration(self):
        window = self.page()
        # Session calibrée : l'état vide (mire à importer) et son lien ne sont pas à l'écran.
        texts = [str(t.property("text")) for t in visible_items(window, lambda i: bool(i.property("text")))]
        self.assertFalse([t for t in texts if t.startswith("Reprendre la calibration d'une autre session")])
        self.assertFalse([t for t in texts if "autre réglage des caméras)" in t])
        # Lot R : l'entrée est rangée dans le menu « … » de la calibration.
        self.assertFalse(visible_items(window, lambda i: i.objectName() == "addCalibrationLink"))
        links = [self.calibration_link(window)]
        self.click(window, links[0])
        QTest.qWait(220)
        # Les deux sources dans la même fenêtre.
        self.one(window, "addCalibrationImportRow")
        self.assertTrue(visible_items(window, lambda i: i.objectName() == "copyCalibrationRow"))


# ── 3 à 7. Ce que le QML garde ──────────────────────────────────────────────

class MesureS2Test(unittest.TestCase):
    def setUp(self):
        self.page = _code(_read("pages", "MeasurePage.qml"))
        self.fiche = _code(_read("components", "FishWorkflowPanel.qml"))
        self.theme = _code(_read("style", "Theme.qml"))

    def _int(self, name: str) -> int:
        import re

        return int(re.search(rf"readonly property int {name}: (\d+)", self.theme).group(1))

    def test_560_px_d_image_par_vue_a_1366(self):
        # Rail de la fiche dès 1366 px, resserré sous le grand écran : les
        # deux vues se partagent le reste, bord à bord.
        self.assertLessEqual(self._int("measureRailMinWidth"), 1366)
        self.assertLessEqual(self._int("measureRailMinHeight"), 768 - 48)
        narrow = self._int("measureFicheRailNarrowWidth")
        gap = self._int("measureViewGap")
        self.assertGreaterEqual((1366 - narrow - gap) / 2, 560)
        self.assertEqual(self._int("measureFicheRailWidth"), 360, "grand écran : D13 conservé")
        self.assertEqual(self._int("measureFicheWideMinWidth"), 1560)
        self.assertIn("width: root.ficheRailWidth * root.dockReveal", self.page)
        # Lot U : les vues se partagent, bord à bord, ce que la fiche laisse.
        self.assertIn("readonly property real mainWidth: Math.max(0, videoPane.width "
                      "- root.dockReveal * root.ficheRailWidth)", self.page)
        self.assertIn("readonly property real viewW: Math.max(0, Math.min((width - gap) / 2, "
                      "height * ratio))", self.page)
        self.assertNotIn("Theme.measureFicheRailWidth * root.dockReveal", self.page)

    def test_ligne_de_calibration_un_menu_et_le_detail(self):
        # Lot G (12/12/2026) : le bandeau ambre et son bouton de remède sont
        # retirés. Au-dessus des vues : le menu « Calibration » (dès deux
        # calibrations) et le « i » du détail de résolution, rien d'autre.
        self.assertNotIn("measureResolutionBanner", self.page)
        self.assertNotIn("measureCalibrationRemedyLink", self.page)
        self.assertNotIn("remedyCalibration", self.page)
        row = self.page[self.page.index('objectName: "measureCalibrationRow"'):
                        self.page.index('objectName: "measureViewsFrame"')]
        self.assertEqual(row.count("Button {"), 0, "aucun bouton")
        self.assertEqual(row.count("AppComboBox {"), 1)
        self.assertEqual(row.count("InfoDot {"), 1)
        self.assertIn("text: Measure.resolutionDetail", row)
        self.assertIn("Sessions.setTakeCalibration(", row)
        self.assertNotIn("Theme.warn", row, "ni ambre ni alerte")

    def test_enregistrer_absent_pour_un_poisson_enregistre_non_modifie(self):
        button = self.fiche[self.fiche.index('objectName: "saveFishButton"'):]
        # Lot U : « modifié » est un état de la fiche (ligne d'état), plus une phrase.
        self.assertIn("visible: root.hasFish && (!root.isSaved || root.modified", button[:400])
        self.assertIn("readonly property bool modified: root.isSaved && (Data.registryRowDirty", self.fiche)
        # Le raccourci et le bouton partagent le même geste : rien n'est perdu.
        self.assertIn("onActivated: root.saveFromShortcut()", self.fiche)

    def test_pastilles_ia_une_seule_fois(self):
        # Lot U : l'IA du poste se lit une seule fois, quand rien n'est choisi.
        self.assertEqual(self.fiche.count("AiStatusLine {"), 1, "état vide seulement")
        self.assertNotIn("ficheAiLine", self.fiche)
        # Lot R : plus de pastilles dans la barre de lecture.
        self.assertNotIn("aiLineInBar", self.fiche)
        self.assertNotIn("aiLineInBar", self.page)
        self.assertNotIn("AiStatusLine {", self.page)

    def test_pas_de_copie_de_ce_que_la_fiche_dit(self):
        # « Revoir l'image N » (menu « … », lot U) seulement quand on a quitté l'image.
        self.assertIn("readonly property bool offImage: root.isSaved && Measure.leftAbsFrame !== Data.selectedFrameIndex",
                      self.fiche)
        review = self.fiche[self.fiche.index('objectName: "reviewObservationButton"'):]
        self.assertIn("visible: root.offImage", review[:120])
        chip = self.page[self.page.index('objectName: "measureStatusChip"'):]
        self.assertIn("&& !repeatsFiche", chip[:900])
        self.assertIn("Data.selectedAnnId.length > 0", chip[:1600])

    def test_registre_brouillon_reste_orange_apres_garder(self):
        registry = _code(_read("components", "CompactRegistryPanel.qml"))
        draft = registry[registry.index('objectName: "denseRegistryDraftRow"'):]
        self.assertIn("doubtful: Data.measureDoubt || Data.measureDoubtText.length > 0", draft[:1200])


class EtapeSuivanteTest(unittest.TestCase):
    def test_calibration_l_etape_suivante_sous_la_qualite(self):
        panel = _code(_read("components", "CalibResultsPanel.qml"))
        step = panel.index('objectName: "calibrationGoToMeasureButton"')
        # Lot S4 : « Enregistrée automatiquement… » est retirée (le bandeau
        # dit déjà « Calibration enregistrée ») ; le repère est le résumé.
        self.assertNotIn("Enregistrée automatiquement", panel)
        self.assertLess(step, panel.index('objectName: "calibResultsSummary"'),
                        "le bouton d'étape suivante est au-dessus du détail des erreurs")
        self.assertLess(step, panel.index('objectName: "rmseRowLeft"'))
        self.assertEqual(panel.count('objectName: "calibrationGoToMeasureButton"'), 1)

    def test_synchro_faite_dite_en_un_mot(self):
        sync = _code(_read("pages", "SyncPage.qml"))
        done = sync[sync.index('objectName: "syncDoneLabel"'):]
        self.assertIn('text: qsTr("Synchronisée")', done[:500])
        self.assertLess(sync.index('objectName: "syncDoneLabel"'), sync.index('objectName: "syncOffsetSummary"'))
        self.assertEqual(sync.count('objectName: "syncStepButton"'), 1)

    def test_bouton_de_ligne_jamais_coupe(self):
        # Lot G : le bouton de la ligne affiche le remède de la règle, toujours
        # court (plus de « Ajouter une calibration en 1920 × 1080 » à raccourcir).
        from src.controllers import session_controller as sc
        from src.util import session_rules

        self.assertFalse(hasattr(sc, "ROW_ACTION_TINY"))
        for remedy in (session_rules.REMEDY_SYNC, session_rules.REMEDY_MEASURE,
                       session_rules.REMEDY_CALIBRATE, session_rules.REMEDY_IMPORT_MIRE):
            self.assertLessEqual(len(remedy["label"]), len("Importer la mire"), remedy)
        page = _code(_read("pages", "SessionsPage.qml"))
        self.assertIn("text: String(remedy.label || \"\")", page)
        self.assertNotIn("tinyText", page)
        self.assertNotIn("rowAction", page)


class BilanS2Test(unittest.TestCase):
    def test_doute_de_longueur_dit_une_seule_fois(self):
        report = _code(_read("components", "SessionReport.qml"))
        self.assertEqual(report.count('objectName: "lengthDoubtRow"'), 1)
        for gone in ("tileNote", "speciesDoubtNote", "hors douteuses", "hors moyenne", 'qsTr("dont %1")'):
            self.assertNotIn(gone, report, gone)
        # Le geste reste, et le poisson garde sa couleur d'alerte.
        self.assertIn('objectName: "lengthDoubtToggle"', report)
        self.assertIn("doubtful ? Theme.warn : Theme.text", report)


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    """Seuls les tests de ce module (pas ceux hérités de la page Sessions)."""
    suite = unittest.TestSuite()
    # La page QML d'abord : ouvrir une prise dans Mesure charge le moteur de
    # mesure, après quoi le greffon QtQuick.Dialogs ne se charge plus.
    for case in (PageSessionsTest, ChampsDeSessionTest, EchecsDitsALEcranTest, MesureS2Test,
                 EtapeSuivanteTest, BilanS2Test):
        names = [n for n in loader.getTestCaseNames(case) if n in vars(case)]
        suite.addTests(case(n) for n in names)
    return suite


if __name__ == "__main__":
    unittest.main()
