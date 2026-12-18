"""Lot S : simplification (11/12/2026, `design/retours-terrain-2026-10/27-simplification.md`).

Ce lot retire et fusionne. Ces invariants gardent ce qui est parti (aucune
action en double ne revient) et ce qui reste (les protections, les accès).

1. Mesure : une seule mise en page, plus de menu Disposition, l'alerte de
   calibration hors de l'image.
2. Un seul état par mesure : une longueur douteuse, gardée ou non, reste en
   couleur d'alerte dans le registre, comme sur la fiche et le Bilan.
3. Une prise se retire d'une croix ; refus expliqué si elle porte des mesures.
4. Synchronisation et Calibration : ni barre des cinq étapes ni console.
5. Cinq onglets ; Machine dans le menu Outils ; plus de ligne de menu en double.
6. Données : l'écran d'export, quatre cartes dont « Détection (YOLO / COCO) ».
7. Le modèle se choisit dans le tiroir, ouvert aussi par la pastille IA.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

QML = APP_ROOT / "qml"


def _read(*parts: str) -> str:
    return QML.joinpath(*parts).read_text(encoding="utf-8")


def _code(text: str) -> str:
    """Le QML sans ses commentaires de ligne (les commentaires citent l'ancien)."""
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("//"))


class CinqOngletsTest(unittest.TestCase):
    def setUp(self):
        self.main = _code(_read("Main.qml"))

    def test_cinq_onglets_sans_accueil_ni_machine(self):
        block = self.main[self.main.index("function rebuildTabs()"):self.main.index("Component.onCompleted: rebuildTabs()")]
        tabs = re.findall(r'\[qsTr\("([^"]+)"\), (\d+)\]', block)
        self.assertEqual(tabs, [("Sessions", "7"), ("Synchronisation", "2"), ("Calibration", "3"),
                                ("Mesure", "4"), ("Données", "5")])
        self.assertFalse((QML / "pages" / "HomePage.qml").exists(), "la page d'accueil est retirée")

    def test_on_arrive_sur_sessions(self):
        from src.controllers import app_controller as ac

        source = (APP_ROOT / "src" / "controllers" / "app_controller.py").read_text(encoding="utf-8")
        self.assertIn("self._current_page = PAGE_SESSIONS", source)
        self.assertEqual(ac.PAGE_SESSIONS, 7)

    def test_machine_dans_le_menu_outils(self):
        tools = self.main[self.main.index('title: qsTr("Outils")'):self.main.index('title: qsTr("Aide")')]
        self.assertIn('objectName: "machineMenuItem"', tools)
        self.assertIn("App.currentPage = 1", tools)
        self.assertTrue((QML / "pages" / "DevicePage.qml").exists(), "Machine ne disparaît pas")

    def test_plus_de_ligne_de_menu_en_double(self):
        for gone in ("Importer des prises", "Effacer les points de mesure", "Recharger la calibration enregistrée",
                     "Enregistrer une copie de la calibration", "Détection & suivi",
                     "Console série de la machine", "shortcutSaveCalibrationCopy"):
            self.assertNotIn(gone, self.main, gone)
        # Ce qui n'a pas d'autre chemin reste.
        for kept in ("Importer une calibration…", "Exporter la calibration…", "Préférences…",
                     "Lignes de contrôle (épipolaires)", "Mode Pro"):
            self.assertIn(kept, self.main, kept)

    def test_preferences_ont_un_acces_visible(self):
        self.assertIn('objectName: "preferencesButton"', self.main)
        button = self.main[self.main.index('objectName: "preferencesButton"'):]
        self.assertIn("win.openPreferences()", button[:2000])


class MesureTest(unittest.TestCase):
    def setUp(self):
        self.page = _code(_read("pages", "MeasurePage.qml"))

    def test_plus_de_menu_disposition(self):
        for gone in ("measureLayoutMenu", "measureLayoutButton", "Empilées", "Côte à côte",
                     "Vidéos en grand (Ctrl+Maj+F)\")\n                            checkable"):
            self.assertNotIn(gone, self.page, gone)
        # Lot U : la page n'a plus qu'une disposition, les deux vues côte à
        # côte ; la vue droite ne disparaît à aucune largeur.
        self.assertIn("readonly property bool dockMode: true", self.page)
        self.assertNotIn("tacked", self.page, "plus de disposition empilée")
        self.assertIn("readonly property real rightX: leftX + viewW + gap", self.page,
                      "toujours côte à côte : la vue droite ne disparaît plus à 1366 px")

    def test_registre_a_gauche_fiche_a_droite_ouverts_par_defaut(self):
        # Sous le seuil du rail : registre à gauche, fiche à droite, fiche
        # ouverte à l'arrivée. Lot S2 : le registre y est replié par défaut
        # (son rail le rouvre), l'écran va aux vidéos.
        # Lot U : la fiche est le rail de droite, le registre le tiroir sous
        # les vues ; les deux sont ouverts à l'arrivée, à toute largeur.
        theme = _code(_read("style", "Theme.qml"))
        self.assertIn("property bool measureDockHidden: false", theme)
        self.assertIn("property bool measureRegistryDrawerOpen: true", theme)
        self.assertIn("readonly property bool dockShown: !Theme.measureDockHidden || root.ficheOpen",
                      self.page)
        self.assertIn("readonly property bool drawerOpen: Theme.measureRegistryDrawerOpen",
                      self.page)
        frame = self.page.index('objectName: "measureViewsFrame"')
        self.assertLess(frame, self.page.index("collapsed: !root.drawerOpen"),
                        "le registre est sous les vues")
        self.assertIn("readonly property real viewH: viewW / ratio", self.page,
                      "les vues gardent le format de la vidéo")

    def test_calibration_et_detail_hors_de_l_image(self):
        # Lot G : plus d'alerte de calibration ; la ligne du choix de la
        # calibration (et du détail « i ») reste au-dessus des vues.
        self.assertNotIn('objectName: "measureResolutionBanner"', self.page)
        row = self.page.index('objectName: "measureCalibrationRow"')
        frame = self.page.index('objectName: "measureViewsFrame"')
        notices = self.page.index('objectName: "measureNotices"')
        self.assertLess(row, frame, "la ligne est posée au-dessus des vues")
        self.assertLess(row, notices, "elle n'est pas dans la surimpression des vues")

    def test_tiroir_garde_la_detection_seule(self):
        panel = _code(_read("components", "ContextSidePanel.qml"))
        mesure = panel[panel.index("visible: App.currentPage === 4"):panel.index("visible: App.currentPage === 6")]
        titles = re.findall(r'title: qsTr\("([^"]+)"\)', mesure)
        self.assertEqual(titles, ["Détection IA"])
        self.assertIn("Detectors.setActive", mesure, "la liste des modèles est là")

    def test_pastille_ia_ouvre_la_liste_des_modeles(self):
        line = _code(_read("components", "AiStatusLine.qml"))
        self.assertIn("signal detectorClicked()", line)
        self.assertIn("onClicked: root.detectorClicked()", line)
        self.assertIn("onModelListRequested: root.openModelList()", self.page)
        self.assertIn("root.sideShell.toggleSettings()", self.page)

    def test_registre_sans_actualiser_ni_ouvrir_les_donnees(self):
        registry = _code(_read("components", "CompactRegistryPanel.qml"))
        for gone in ("Actualiser", "Ouvrir les données"):
            self.assertNotIn(gone, registry, gone)


class UnSeulEtatParMesureTest(unittest.TestCase):
    def test_longueur_gardee_malgre_un_doute_reste_en_alerte_dans_le_registre(self):
        from src.models.registry_list_model import RegistryListModel

        model = RegistryListModel()
        trace = {"length_mm": 209.5, "doubtful": True, "confirmed": True, "confirmed_by": "Hélène Rakoto",
                 "reasons": [{"code": "epipolar", "text": "Les points A ne désignent pas le même endroit."}]}
        model.set_rows([
            {"annotation_id": "a", "measurement_mm": 209.5, "measurement_check": trace},
            {"annotation_id": "b", "measurement_mm": 131.8, "measurement_check": None},
        ])
        kept = model.data(model.index(0, 0), RegistryListModel.LengthDoubtfulRole)
        plain = model.data(model.index(1, 0), RegistryListModel.LengthDoubtfulRole)
        self.assertTrue(kept, "gardée ou non, une longueur douteuse reste orange")
        self.assertFalse(plain)

    def test_fiche_sans_coche_verte_ni_mur_de_texte(self):
        fiche = _code(_read("components", "FishWorkflowPanel.qml"))
        # Lot U : la coche « Mesuré » est retirée pour tous les poissons (la
        # longueur affichée le dit), donc aussi à côté d'une longueur douteuse.
        self.assertNotIn("savedMeasureLine", fiche)
        self.assertNotIn("Theme.ok", fiche, "aucune coche verte dans la fiche")
        self.assertIn("root.anyDoubt ? Theme.warn : Theme.text", fiche, "la longueur douteuse reste orange")
        note = fiche[fiche.index('objectName: "savedMeasureDoubtNote"'):]
        self.assertIn("text: root.keptDoubtLead", note[:400], "une phrase ; les raisons au survol")
        self.assertNotIn('qsTr("Reprendre la mesure")', fiche, "un seul mot pour un seul geste")
        # La protection reste : garder une longueur douteuse se confirme.
        self.assertIn("Data.confirmMeasureDoubt()", fiche)
        self.assertIn("Data.keepSelectedMeasurement()", fiche)


class SessionsTest(unittest.TestCase):
    def setUp(self):
        self.page = _code(_read("pages", "SessionsPage.qml"))

    def test_une_croix_retire_la_prise(self):
        self.assertIn('objectName: "takeRemoveButton"', self.page)
        self.assertIn("onClicked: root.removeTake(takeRow.modelData)", self.page)
        button = self.page[self.page.index('objectName: "takeRemoveButton"'):]
        self.assertNotIn("opacity", button[:600], "la croix ne se cache pas hors survol")

    def test_refus_explique_si_la_prise_porte_des_mesures(self):
        remove = self.page[self.page.index("function removeTake(take)"):self.page.index("function askDetach(take)")]
        self.assertIn("if (n > 0)", remove)
        self.assertIn('App.notify("warning"', remove)
        self.assertIn("elle ne peut pas être retirée", remove)
        # Le `return` du refus, pas celui de `if (!take)` : il est dans le
        # bloc `if (n > 0) { … }`, après le message, et la confirmation ne
        # vient qu'après ce bloc.
        refusal = remove[remove.index("if (n > 0)"):remove.index("root.askDetach(take)")]
        self.assertLess(refusal.index('App.notify("warning"'), refusal.rindex("return"),
                        "avec des mesures, on dit le refus puis on s'arrête avant la confirmation")
        self.assertEqual(refusal.count("{"), refusal.count("}"),
                         "la confirmation est hors du bloc du refus")
        # Le refus du contrôleur reste aussi (API) : la base lève dès qu'une
        # observation ou une piste porte sur la prise, avant de l'effacer, et
        # le contrôleur rend False sans rafraîchir.
        source = (APP_ROOT / "src" / "controllers" / "session_controller.py").read_text(encoding="utf-8")
        detach = source[source.index("def detachTake(self, pairId: str)"):]
        detach = detach[:detach.index("self.refresh()")]
        self.assertIn("fa.detach_media_pair(pairId)", detach)
        refused = detach[detach.index("except ValueError as exc:"):]
        self.assertIn("NOTICE_WARNING", refused[:200])
        self.assertIn("return False", refused[:260], "le refus de la base arrête le retrait")
        base = (APP_ROOT.parent / "annotations" / "src" / "annodb" / "sessions.py").read_text(encoding="utf-8")
        guard = base[base.index("def detach_media_pair("):]
        self.assertLess(guard.index("raise TakeHasMeasurementsError("), guard.index("db.delete(pair)"),
                        "la base refuse avant d'effacer la prise")
        self.assertIn('counts["observation_count"] or counts["track_count"]',
                      guard[:guard.index("raise TakeHasMeasurementsError(")])

    def test_nouvelle_session_partie_deplacer_reste(self):
        self.assertNotIn("Mettre dans une nouvelle session", self.page)
        self.assertNotIn("moveTakeToNewSession", self.page)
        # Lot T6 : le menu « ⋯ » s'ouvre directement sur les sessions cibles.
        self.assertIn('objectName: "moveTargetRow"', self.page)
        self.assertIn("root.askMove(take, index, modelData)", self.page)
        self.assertNotIn("Actualiser la liste", self.page)


class SyncEtCalibrationTest(unittest.TestCase):
    def test_ni_barre_des_etapes_ni_console(self):
        sync = _code(_read("pages", "SyncPage.qml"))
        calib = _code(_read("pages", "CalibrationPage.qml"))
        for name, text in (("SyncPage", sync), ("CalibrationPage", calib)):
            self.assertNotIn("ConsolePanel", text, name)
            self.assertNotIn("StepIndicator", text, name)
        self.assertNotIn('qsTr("Découpe")', sync)
        self.assertEqual(sync.count('objectName: "syncStepButton"'), 1)

    def test_panneau_sans_doublon(self):
        panel = _code(_read("components", "ContextSidePanel.qml"))
        for gone in ("Prochaine étape", "syncGoToCalibrationButton", "syncResultBox",
                     "calibSideImportButton", "calibSideRunButton", "Lancer la calibration"):
            self.assertNotIn(gone, panel, gone)
        # Ce qui n'existe que là reste : caler à la main, début et fin, refaire.
        for kept in ("applyManualSyncButton", "Sync.saveTrim()", "syncRedetectSection",
                     "App.openCharucoSettings()", "App.openCalibScanSettings()"):
            self.assertIn(kept, panel, kept)

    def test_resultat_de_calibration_a_cote_des_1366(self):
        calib = _code(_read("pages", "CalibrationPage.qml"))
        # Lot T : plus de seuil ni de bandeau, le résultat reste à côté des
        # aperçus à toutes les largeurs (mesuré dans test_video_layout_qml).
        for gone in ("previewBesideMinWidth", "resultsBeside", "calibResultsBand"):
            self.assertNotIn(gone, calib, gone)
        self.assertIn('objectName: "calibResultsColumn"', calib)
        self.assertIn("root.sideShell.suggestCollapsed(", calib)


class DonneesTest(unittest.TestCase):
    def test_quatre_cartes_dont_yolo_coco(self):
        choices = _code(_read("components", "TrainingExportChoices.qml"))
        labels = re.findall(r'label: qsTr\("([^"]+)"\)', choices)
        self.assertEqual(labels, ["Tableaux (CSV)", "Détection (YOLO / COCO)",
                                  "Suivi et comportements", "Jeu broutage"])

    def test_ecran_d_export_sans_second_registre_ni_bilan(self):
        self.assertFalse((QML / "pages" / "data" / "DataRegistryTab.qml").exists())
        tab = _code(_read("pages", "data", "SessionDataTab.qml"))
        self.assertNotIn("DataRegistryTab", tab)
        export = _code(_read("pages", "data", "DataExportTab.qml"))
        for gone in ("Bilan de la session", "Sauvegarder la base", "Retrouver la vidéo manquante", "Actualiser"):
            self.assertNotIn(gone, export, gone)
        self.assertIn("ProTools.exportSession(Sessions.selectedId)", export)
        # Les sauvegardes restent dans Préférences.
        settings = _code(_read("pages", "SettingsPage.qml"))
        self.assertIn("Storage.backupNow()", settings)


if __name__ == "__main__":
    unittest.main()
