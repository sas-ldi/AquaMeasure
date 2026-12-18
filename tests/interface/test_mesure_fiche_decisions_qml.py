"""La fiche dit ce qui attend une décision (recette du 29/11/2026).

- Longueur douteuse : Ctrl+Entrée n'enregistrait rien et ne disait rien,
  sous une ligne « Espèce modifiée : enregistrez (Ctrl+Entrée) ». Il mène au
  bloc du doute avec un message, et la ligne ne dit plus « enregistrez ».
- Champ Espèce rogné sous l'en-tête (captures 03b, 1920 et 2560) : le
  défilement laissé par la fiche précédente ne passe pas à la suivante.
- Poisson en cours non enregistré : la question « Enregistrer / Abandonner /
  Annuler » se voit en haut de la fiche.

Même pile que `Main.qml` (montage de `test_measure_dock_layout`).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_dock_layout as dock  # noqa: E402
from src.backend import measure_service as ms  # noqa: E402

DOUBT_POINTS = ((800, 500), (1000, 500), (750, 641), (950, 503))


class FicheDecisionsTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    setUp = dock.MeasureDockLayoutTest.setUp
    _window = dock.MeasureDockLayoutTest._window
    _eval = dock.MeasureDockLayoutTest._eval
    _reset_state = dock.MeasureDockLayoutTest._reset_state

    def _clear(self):
        data = self.controller.data()
        measure = self.controller.measure()
        data._leave_ask = {}
        getattr(data, "leaveAskChanged", data.draftChanged).emit()
        data._draft_active = False
        data._draft_target = {}
        data._edit_measurement_mm = 0.0
        data._edit_species = ""
        data.editSpeciesChanged.emit()
        data._pending_measure_check = {}
        data._measure_doubt_confirmed = False
        data.measureDoubtChanged.emit()
        data.editMeasurementMmChanged.emit()
        data.draftChanged.emit()
        data._selected_ann_id = ""
        data.selectedAnnIdChanged.emit()
        measure._distance_mm = 0.0
        measure._measure_check = {}
        measure.measureCheckChanged.emit()
        measure.distanceMmChanged.emit()
        QTest.qWait(200)

    def _doubtful_draft(self):
        data = self.controller.data()
        measure = self.controller.measure()
        data._db_ok = True
        data.dbAvailableChanged.emit()
        data._draft_active = True
        data._draft_target = {"box_index": 0}
        data._edit_measurement_mm = 590.0
        data.editMeasurementMmChanged.emit()
        data.draftChanged.emit()
        check = ms.check_measurement(DOUBT_POINTS, 590.0)
        measure._distance_mm = 590.0
        measure._measure_check = check
        measure.measureCheckChanged.emit()
        measure.distanceMmChanged.emit()
        data._pending_measure_check = check
        data._measure_doubt_confirmed = False
        data.measureDoubtChanged.emit()
        QTest.qWait(320)

    # ── Point 2 : Ctrl+Entrée sur une longueur douteuse ────────────────────
    def test_ctrl_entree_sur_longueur_douteuse_mene_a_la_decision_et_le_dit(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        data = self.controller.data()
        old_db = data._db_ok
        said = []
        self.controller.notified.connect(lambda kind, text, _d: said.append((kind, text)))
        saved = []
        try:
            self._doubtful_draft()
            panel = window.findChild(QQuickItem, "fishWorkflowPanel")
            panel.setProperty("lastChange", "species")
            QTest.qWait(80)
            # Lot U : plus de ligne « … : enregistrez ». Aucun texte de la
            # fiche n'invite à enregistrer tant que le doute attend ; le bloc
            # du doute, lui, se lit.
            self.assertIsNone(window.findChild(QQuickItem, "fishChangeNote"))
            words = []
            stack = [panel]
            while stack:
                item = stack.pop()
                if item.isVisible() and item.inherits("QQuickText") and item.property("text"):
                    words.append(str(item.property("text")))
                stack.extend(item.childItems())
            self.assertFalse([w for w in words if "enregistrez" in w.lower()], words)
            self.assertTrue([w for w in words if "Longueur douteuse" in w], words)
            self.assertIn("Non enregistré", words)

            window.requestActivate()
            QTest.qWait(80)
            with patch.object(data, "saveDraftObservation", side_effect=lambda: saved.append(1)):
                QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
                QTest.qWait(150)
            self.assertEqual(saved, [], "rien n'est enregistré avant la décision")
            self.assertTrue(panel.property("doubtAsked"))
            self.assertTrue(window.findChild(QQuickItem, "measureDoubtBlock").isVisible())
            self.assertTrue(window.findChild(QQuickItem, "keepDoubtfulMeasureButton").isVisible())
            self.assertTrue(said, "Ctrl+Entrée retenu se dit à l'écran")
            kind, text = said[-1]
            self.assertEqual(kind, "warning")
            self.assertIn("rien n'est enregistré", text)
            self.assertIn("Garder cette longueur quand même", text)
        finally:
            data._db_ok = old_db
            data.dbAvailableChanged.emit()
            self._clear()
            window.close()

    # ── Point 3 : le champ Espèce n'est jamais rogné à l'ouverture ─────────
    def _saved_fish(self, ann_id: str, species: str, check: dict):
        data = self.controller.data()
        data._edit_species = species
        data._edit_measurement_mm = 590.0
        data._saved_measurement_mm = 590.0
        data._selected_measure_check = dict(check)
        data._selected_ann_id = ann_id
        data.editSpeciesChanged.emit()
        data.editMeasurementMmChanged.emit()
        data.selectedAnnIdChanged.emit()
        data.measureDoubtChanged.emit()
        QTest.qWait(400)

    def test_fiche_suivante_s_ouvre_en_haut_champ_espece_entier(self):
        """03b : la fiche d'avant était descendue (bloc du doute, « Qui
        annote ? ») ; la suivante, ouverte depuis le registre, gardait ce
        défilement et rognait le nom de l'espèce sous l'en-tête."""
        check = ms.check_measurement(DOUBT_POINTS, 590.0)
        check.update(confirmed=True, confirmed_by="Hélène Rakoto")
        # Lot U : la fiche est plus courte et sa liste défile seule ; elle ne
        # défile plus qu'en fenêtre basse, avec la question « Qui annote ? ».
        for width, height in ((1366, 560), (1366, 768), (1920, 1080), (2560, 1440)):
            window = self._window(width, height)
            self._reset_state(window)
            try:
                flick = window.findChild(QQuickItem, "fishWorkflowFlick")
                # Fiche 1, longue (trace du doute, « Qui annote ? ») : on y descend.
                self._saved_fish("ann-1", "Acanthurus chirurgus", check)
                window.findChild(QQuickItem, "fishWorkflowPanel").setProperty("askingAnnotator", True)
                QTest.qWait(120)
                room = flick.property("contentHeight") - flick.property("height")
                if room <= 1:
                    continue  # tout tient sans défiler à cette taille
                flick.setProperty("contentY", min(60.0, room))
                QTest.qWait(80)
                self.assertGreater(flick.property("contentY"), 0, (width, "fiche 1 descendue"))
                # Fiche 2, rouverte depuis le registre : nom long, deux lignes.
                self._saved_fish("ann-2", "Black-axil chromis (Chromis atripectoralis)", check)
                self.assertEqual(flick.property("contentY"), 0, width)
                field = window.findChild(QQuickItem, "speciesTaxonField")
                top_field = field.mapToScene(QPointF(0, 0)).y()
                top_flick = flick.mapToScene(QPointF(0, 0)).y()
                self.assertGreaterEqual(top_field + 0.5, top_flick,
                                        (width, "le champ Espèce commence sous l'en-tête"))
                self.checked = getattr(self, "checked", 0) + 1
            finally:
                self._clear()
                window.close()
        self.assertGreater(getattr(self, "checked", 0), 0, "au moins une taille où la fiche défile")

    # ── Point 1 : la question de la fiche ─────────────────────────────────
    def test_poisson_non_enregistre_la_fiche_demande(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        data = self.controller.data()
        try:
            self._doubtful_draft()
            calls = []
            data._leave_ask = {"action": lambda: calls.append("geste"), "goal": "ouvrir l'autre poisson",
                               "text": data._leave_text(["ses points", "son espèce"], "ouvrir l'autre poisson"),
                               "saved": False}
            data.leaveAskChanged.emit()
            QTest.qWait(200)
            block = window.findChild(QQuickItem, "leaveAskBlock")
            self.assertTrue(block.isVisible())
            self.assertEqual(window.findChild(QQuickItem, "leaveAskTitle").property("text"),
                             "Le poisson en cours n'est pas enregistré")
            text = window.findChild(QQuickItem, "leaveAskText").property("text")
            self.assertIn("ses points et son espèce", text)
            self.assertIn("avant d'ouvrir l'autre poisson", text)
            for name in ("leaveSaveButton", "leaveDiscardButton", "leaveCancelButton"):
                self.assertTrue(window.findChild(QQuickItem, name).isVisible(), name)
            # Visible sans défiler : sous l'en-tête, au-dessus de la fiche.
            panel = window.findChild(QQuickItem, "fishWorkflowPanel")
            bottom = block.mapToScene(QPointF(0, block.height())).y()
            self.assertLessEqual(bottom, panel.mapToScene(QPointF(0, panel.height())).y())
            cancel = window.findChild(QQuickItem, "leaveCancelButton")
            pos = cancel.mapToScene(QPointF(cancel.width() / 2, cancel.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(150)
            self.assertFalse(data.leaveAsked)
            self.assertFalse(block.isVisible())
            self.assertEqual(calls, [], "Annuler ne fait pas le geste")
            self.assertTrue(data.draftActive, "le poisson reste ouvert")
        finally:
            self._clear()
            window.close()

    # ── Lot I : la fiche longue ne passe pas sous sa barre de défilement ──
    def test_fiche_longue_s_arrete_avant_sa_barre_de_defilement(self):
        """Capture du 07/12 (1366) : « Fin 0 », « + type », « trous »,
        « reprenez » et le champ Espèce coupés sous la barre de la fiche."""
        self.maxDiff = None
        defiled = 0
        # Lot U : la fiche est plus courte ; elle ne défile plus qu'en fenêtre
        # basse, avec la question « Qui annote ? » ouverte sous le doute.
        for width, height in ((1366, 560), (1366, 768), (1440, 900), (1920, 1080), (2560, 1440)):
            window = self._window(width, height)
            self._reset_state(window)
            try:
                self._doubtful_draft()
                window.findChild(QQuickItem, "fishWorkflowPanel").setProperty("askingAnnotator", True)
                QTest.qWait(120)
                flick = window.findChild(QQuickItem, "fishWorkflowFlick")
                bar = window.findChild(QQuickItem, "fishWorkflowScrollBar")
                cards = window.findChild(QQuickItem, "fishWorkflowCards")
                overflows = flick.property("contentHeight") - flick.height() > 1
                # La barre ne se peint qu'au défilement, mais sa place
                # est réservée dès que la fiche déborde.
                self.assertEqual(bar.property("size") < 1.0, overflows, width)
                limit = bar.mapToItem(flick, QPointF(0, 0)).x() if overflows else flick.width()
                defiled += overflows
                cut = []
                stack = [cards]
                while stack:
                    item = stack.pop()
                    if not item.isVisible() or item.opacity() <= 0 or item.width() <= 0:
                        continue
                    right = item.mapToItem(flick, QPointF(item.width(), 0)).x()
                    if right > limit + 0.5:
                        cut.append((item.objectName() or item.metaObject().className(),
                                    str(item.property("text") or "")[:24], round(right - limit, 1)))
                    stack.extend(item.childItems())
                self.assertEqual(cut, [], (width, "coupé sous la barre", limit))
            finally:
                self._clear()
                window.close()
        self.assertGreater(defiled, 0, "au moins une taille où la fiche défile")


if __name__ == "__main__":
    unittest.main()
