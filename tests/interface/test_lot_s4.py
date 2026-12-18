"""Lot S4 : dernière passe de simplification (11/12/2026).

Le lot retire, renomme ou change un état ; il n'ajoute ni bouton, ni menu, ni
texte. Ces invariants gardent :

1. L'onglet « Calibration » : son état suit la règle de la session (lot G :
   plus de cas « prise ouverte à une autre résolution » ; lot R : plus de coche).
3. « Ajouter une calibration » (lot R : menu « … » de la calibration) ouvre directement la fenêtre
   Importer quand son menu n'aurait qu'une ligne ; le menu reste quand il y a
   une autre session calibrée à reprendre.
4. La fiche d'un poisson à la longueur douteuse n'a plus de badge « Douteux » ;
   l'avertissement sous la longueur reste.
5. « Suivre le poisson » : « Début du suivi » / « Fin du suivi », les deux
   ensemble et jamais coupés ; « Marquer une durée » garde « Début » / « Fin ».
8. « Machine · erreur » seulement si une machine a été connectée depuis le
   lancement.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPointF
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_barre_haut_place as bar  # noqa: E402
import test_measure_dock_layout as dock  # noqa: E402
import test_video_layout_qml as vl  # noqa: E402
from interface.test_sessions_ui_qml import SessionsUiQmlTest, visible_items  # noqa: E402


def _named(window, name, visible=True):
    return [i for i in vl.tree(window) if i.objectName() == name and (not visible or i.isVisible())]


def _under(item):
    stack, out = [item], []
    while stack:
        current = stack.pop()
        out.append(current)
        stack.extend(current.childItems())
    return out


def _texts(item):
    return [str(i.property("text")) for i in _under(item)
            if i.isVisible() and i.inherits("QQuickText") and i.property("text")]


# ── 3 : page Sessions ────────────────────────────────────────────────────────

class LienAjouterUneCalibrationS4Test(SessionsUiQmlTest):
    def _menu_rows(self, window):
        return visible_items(window, lambda i: i.objectName() in
                             ("addCalibrationImportRow", "copyCalibrationRow"))

    def test_menu_a_une_ligne_retire_le_lien_agit(self):
        # Aucune autre session à reprendre : le menu n'aurait qu'une ligne.
        self.sessions.no_move_targets = True
        self.sessions.moveTargetsChanged.emit()
        window = self.page()
        link = self.calibration_link(window)
        self.assertEqual(link.property("text"), "Ajouter une calibration")
        self.click(window, link)
        QTest.qWait(400)
        self.assertEqual(self._menu_rows(window), [], "plus de menu à une seule ligne")
        self.assertFalse(window.findChild(QObject, "copyCalibrationMenu").property("opened"))
        dialog = window.findChild(QObject, "addTakesDialog")
        self.assertTrue(dialog.property("opened"), "le lien ouvre directement la fenêtre Importer")
        self.assertTrue(dialog.property("addsCalibration"))

    def test_menu_garde_quand_il_a_deux_sources(self):
        window = self.page()
        self.click(window, self.calibration_link(window))
        QTest.qWait(220)
        names = {r.objectName() for r in self._menu_rows(window)}
        self.assertEqual(names, {"addCalibrationImportRow", "copyCalibrationRow"})
        self.assertFalse(window.findChild(QObject, "addTakesDialog").property("opened"))


# ── 1 et 8 : barre du haut ───────────────────────────────────────────────────

class BarreDuHautS4Test(bar.TopBarRoomTest):
    def _tab(self, window, label):
        return next(t for t in _named(window, "mainTab") if t.property("text") == label)

    def test_onglets_sans_coche_l_etat_suit_la_regle_pas_la_resolution(self):
        # Lot R : les onglets ne portent plus de coche (les pastilles gardent
        # la leur). Lot G : l'état lu (R1, R2) dit si la session a une
        # calibration ; une prise ouverte à une autre résolution que la mire
        # ne le change pas.
        detail = self.sessions._details["s-recif"]
        opened = next(t for t in detail["takes"] if t["pairId"] == detail["active"].get("pairId"))
        saved = dict(opened)
        self.addCleanup(lambda: (opened.clear(), opened.update(saved), self.sessions.selectedChanged.emit()))
        self.assertNotIn("activeTakeMismatch", self.qml_main.read_text(encoding="utf-8"))
        with patch("src.util.paths.sync_exists", return_value=True), \
                patch("src.util.paths.calibration_exists", return_value=True):
            self.controller.projectStateChanged.emit()
            for page in ("Mesure", "Calibration", "Sessions"):
                window = self.main_window(bar.PAGES[page], 1366, 768)
                for label in ("Calibration", "Synchronisation"):
                    self.assertIsNone(self._tab(window, label).property("done"), f"{page} : pas de coche")
                self.assertTrue(self.controller.calibOk, page)
                opened.update(resolutionDetail="Calibration en 96 × 64, vidéos 64 × 48")
                self.sessions.selectedChanged.emit()
                QTest.qWait(80)
                self.assertTrue(self.controller.calibOk, f"{page} : l'état reste")
                self.assertTrue(self.controller.syncOk, page)
                window.close()
        # Sans calibration ni synchro : l'état le dit.
        with patch("src.util.paths.sync_exists", return_value=False), \
                patch("src.util.paths.calibration_exists", return_value=False):
            self.controller.projectStateChanged.emit()
            self.assertFalse(self.controller.calibOk)
            self.assertFalse(self.controller.syncOk)
        self.controller.projectStateChanged.emit()

    def test_machine_erreur_seulement_apres_une_connexion(self):
        device = self.controller.device()

        def state(connected, error=""):
            device._connected = connected
            device._last_error = error
            device.connectedChanged.emit()
            device.lastErrorChanged.emit()
            QTest.qWait(60)

        self.addCleanup(lambda: state(True))
        # Personne n'a connecté de machine depuis le lancement.
        state(False)
        window = self.main_window(bar.PAGES["Mesure"], 1920, 1080)
        top = next(i for i in vl.tree(window) if i.objectName() == "topBar")
        state(False, "Sélectionnez un port COM")
        self.assertEqual(_named(window, "topBarMachineStatus"), [], "pas d'erreur sans machine")
        self.assertNotIn("Machine · erreur", _texts(top))
        # Une machine a été connectée : son port, puis l'erreur si elle tombe.
        device._port = "COM7"
        device.portNameChanged.emit()
        state(True)
        self.assertIn("Machine · COM7", _texts(top))
        state(False, "Connexion impossible : COM7")
        self.assertEqual(len(_named(window, "topBarMachineStatus")), 1)
        self.assertIn("Machine · erreur", _texts(top))
        # Sans erreur, rien (lot S3).
        state(False)
        self.assertEqual(_named(window, "topBarMachineStatus"), [])
        window.close()


# ── 4 et 5 : fiche du poisson ────────────────────────────────────────────────

class FicheS4Test(dock.MeasureDockLayoutTest):
    def _saved_fish(self):
        data = self.controller.data()
        self.controller.currentPage = 4
        data._registry.set_rows([
            {"ann_id": "r1", "frame_index_abs": 10330, "measurement_mm": 209.5,
             "species": "Acanthurus chirurgus"},
        ])
        data.registryChanged.emit()
        saved = (data._selected_ann_id, data._edit_species, data._edit_measurement_mm)
        signals = (data.selectedAnnIdChanged, data.editSpeciesChanged, data.editMeasurementMmChanged)
        data._selected_ann_id = "r1"
        data._edit_species = "Acanthurus chirurgus"
        data._edit_measurement_mm = 209.5
        for signal in signals:
            signal.emit()

        def restore():
            data._selected_ann_id, data._edit_species, data._edit_measurement_mm = saved
            for signal in signals:
                signal.emit()
            data._registry.set_rows([])
            data.registryChanged.emit()

        self.addCleanup(restore)
        return data

    def test_plus_de_badge_douteux_l_avertissement_reste(self):
        data = self._saved_fish()
        window = self._window(1366, 768)
        self._reset_state(window)
        fiche = window.findChild(dock.QQuickItem, "fishWorkflowPanel")
        self.assertTrue(fiche.property("isSaved"))
        # Lot U : plus de badge ; l'état se lit sur sa ligne, en gris.
        self.assertEqual(_named(window, "fishStateBadge", visible=False), [])
        state = _named(window, "fishStateText")
        self.assertEqual([s.property("text") for s in state], ["Enregistré"])
        calm = state[0].property("color")
        with patch.object(data, "_stored_doubt",
                          return_value={"doubtful": True, "text": "Écart entre les deux vues"}):
            data.measureDoubtChanged.emit()
            QTest.qWait(150)
            self.assertTrue(fiche.property("anyDoubt"))
            self.assertEqual(_named(window, "fishStateBadge", visible=False), [],
                             "pas de badge sur une longueur douteuse")
            self.assertNotIn("Douteux", _texts(fiche))
            # La ligne d'état ne prend pas la couleur d'alerte (elle se lirait
            # comme une espèce douteuse) : c'est le poisson qui est enregistré.
            self.assertEqual(state[0].property("text"), "Enregistré")
            self.assertEqual(state[0].property("color"), calm)
            # L'avertissement sous la longueur le dit, avec ses gestes.
            self.assertEqual(len(_named(window, "measureDoubtBlock")), 1)
            self.assertEqual(_named(window, "measureDoubtTitle")[0].property("text"), "Longueur douteuse")
        data.measureDoubtChanged.emit()
        window.close()

    def _follow_chips(self, window):
        """Les puces de « Suivre », libellé entier, dans la fiche."""
        fiche = window.findChild(dock.QQuickItem, "fishWorkflowPanel")
        follow = _named(window, "gestureFollow")[0]
        chips = [i for i in _under(follow) if i.isVisible() and i.objectName().startswith("followChip_")]
        self.assertTrue(chips)
        right = fiche.mapToScene(QPointF(fiche.width(), 0)).x()
        for chip in chips:
            label = next(i for i in _under(chip) if i.objectName() == "eventChipLabel")
            self.assertFalse(label.property("truncated"), chip.property("label"))
            self.assertLessEqual(chip.mapToScene(QPointF(chip.width(), 0)).x(), right + 0.5)
        return [str(chip.property("label")) for chip in chips]

    def test_debut_et_fin_du_suivi(self):
        self._saved_fish()
        # Grand rail (360 px) : les libellés entiers.
        window = self._window(1920, 1080)
        self._reset_state(window)
        self.assertFalse(window.findChild(dock.QQuickItem, "fishWorkflowPanel").property("narrow"))
        # Lot U : « Suivre » n'a plus de Début ni de Fin ; une puce par type,
        # qui ouvre puis arrête. « Marquer une durée » a disparu avec eux.
        wide = self._follow_chips(window)
        self.assertIn("Broutage", wide)
        fiche = window.findChild(dock.QQuickItem, "fishWorkflowPanel")
        words = _texts(fiche)
        self.assertFalse([t for t in words if "Début" in t or t.startswith("Fin")], words)
        self.assertEqual(_named(window, "gestureDuration", visible=False), [])
        window.close()
        # Rail resserré : jamais coupées, les mêmes puces.
        window = self._window(1366, 768)
        self._reset_state(window)
        self.assertTrue(window.findChild(dock.QQuickItem, "fishWorkflowPanel").property("narrow"))
        self.assertEqual(self._follow_chips(window), wide)
        window.close()

    def test_libelles_courts_quand_la_fiche_est_trop_etroite(self):
        self._saved_fish()
        component = dock.QQmlComponent(self.engine)
        component.setData(b"""
            import QtQuick
            import QtQuick.Window
            import AquaMeasure
            Window { width: 100; height: 400
                FishEventsPanel { anchors.fill: parent }
            }
        """, dock.QUrl("inline:follow-narrow.qml"))
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.show()
        QTest.qWait(200)

        def chip_label():
            chip = next(i for i in _under(window.contentItem()) if i.objectName() == "followChip_grazing")
            label = next(i for i in _under(chip) if i.objectName() == "eventChipLabel")
            self.assertEqual(label.property("text"), "Broutage")
            self.assertFalse(label.property("truncated"))
            self.assertLessEqual(chip.width(), window.width())
            return chip, label

        # Lot U : plus de libellé court de rechange ; trop étroite, la puce
        # passe son nom à la ligne et grandit, jamais de coupe.
        chip, label = chip_label()
        self.assertGreater(label.property("lineCount"), 1)
        narrow_height = chip.height()
        window.setWidth(380)
        QTest.qWait(150)
        chip, label = chip_label()
        self.assertEqual(label.property("lineCount"), 1)
        self.assertLess(chip.height(), narrow_height)
        window.close()


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    """Seuls les tests de ce module (pas ceux hérités des classes de base)."""
    suite = unittest.TestSuite()
    # Les pages QML d'abord : le moteur de mesure, une fois chargé, empêche
    # le greffon QtQuick.Dialogs de se charger.
    for case in (LienAjouterUneCalibrationS4Test, BarreDuHautS4Test, FicheS4Test):
        names = [n for n in loader.getTestCaseNames(case) if n in vars(case)]
        suite.addTests(case(n) for n in names)
    return suite


if __name__ == "__main__":
    unittest.main()
