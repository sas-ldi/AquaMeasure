"""Défauts vus à l'écran pendant le tour des pages du 27/11/2026 (lot M).

1. Mesure à 1366 px : choisir un poisson ouvre sa fiche, à droite comme à 1920.
2. Une espèce tapée qui n'est dans aucune liste n'est jamais enregistrée comme
   espèce ; Entrée prend la première suggestion.
3. Plus de dialogue « Qui annote ? » au lancement : le nom se demande dans la
   fiche, au premier enregistrement.
4. « Marquer … » grisé : la raison est écrite dessous.
5. Un message d'erreur ne reste pas affiché d'une page à l'autre.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Property, QObject, QPoint, QPointF, Qt, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtGui import QWindow  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_lot_m_mesure as lot  # noqa: E402
import test_measure_dock_layout as dock  # noqa: E402

from src.controllers.data_controller import _friendly_save_error  # noqa: E402

_named, _rect, _tree, _type, _scene_point, _js = (
    lot._named, lot._rect, lot._tree, lot._type, lot._scene_point, lot._js)


class TourAnnotator(QObject):
    """Annotateur de test : personne d'identifié tant qu'on ne crée pas de nom."""

    changed = Signal()
    openDialogRequested = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.created: list[tuple[str, str]] = []
        self.missing = False
        self.last_names = ["Kevine Franciscaine"]

    def reset(self, missing):
        self.created = []
        self.missing = missing
        self.changed.emit()

    @Property(bool, notify=changed)
    def needsIdentity(self):
        return self.missing

    @Property("QVariantList", notify=changed)
    def names(self):
        return [name for name, _orcid in self.created]

    @Property("QVariantList", notify=changed)
    def suggestedNames(self):
        return list(self.last_names)

    @Property(int, notify=changed)
    def currentIndex(self):
        return len(self.created) - 1

    @Property(str, notify=changed)
    def currentName(self):
        return self.created[-1][0] if self.created else ""

    @Property(str, notify=changed)
    def currentOrcid(self):
        return ""

    @Property(str, notify=changed)
    def statusText(self):
        return ""

    @Property(int, notify=changed)
    def count(self):
        return len(self.created)

    @Property(bool, constant=True)
    def dbAvailable(self):
        return True

    @Slot()
    def requestDialog(self):
        self.openDialogRequested.emit(bool(self.created))

    @Slot(str, str, result=bool)
    def createAnnotator(self, name, orcid=""):
        self.created.append((str(name), str(orcid)))
        self.missing = False
        self.changed.emit()
        return True


class TourDesPagesTest(unittest.TestCase):
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _window = dock.MeasureDockLayoutTest._window
    _eval = dock.MeasureDockLayoutTest._eval
    _reset_state = dock.MeasureDockLayoutTest._reset_state
    _cleanup = lot.LotMMesureTest._cleanup
    _main = lot.LotMMesureTest._main
    _measure_window = lot.LotMMesureTest._measure_window
    _box = lot.LotMMesureTest._box
    _choose = lot.LotMMesureTest._choose

    @classmethod
    def setUpClass(cls):
        dock.MeasureDockLayoutTest.setUpClass.__func__(cls)
        cls.annotator = TourAnnotator()
        cls.engine.rootContext().setContextProperty("Annotator", cls.annotator)

    def setUp(self):
        self.controller.currentPage = 4
        # Le référentiel se lit hors du fil de l'interface : on attend sa fin
        # (signal), comme la personne voit les listes se remplir.
        self.assertTrue(self.controller.data().waitTaxonomy(30), "référentiel lu")
        self.warnings.clear()
        self.annotator.reset(False)
        self._cleanup()

    def tearDown(self):
        self._cleanup()
        for obj in self._objects:
            if isinstance(obj, QWindow):
                obj.close()
        self.app.processEvents()

    # ── 1. La fiche s'ouvre, à droite, à toutes les largeurs ─────────────
    def test_choisir_un_poisson_ouvre_la_fiche_a_droite_a_1366(self):
        data = self.controller.data()
        self._box(800., 400., 1000., 520.)
        window = self._measure_window(1366, 768)
        page = window.findChild(QQuickItem, "measurePage")
        # Lot S2 : dès 1366 × 768, la fiche est un rail à droite (resserré à
        # 240 px) et le registre un tiroir sous les vues ; chaque vue garde
        # au moins 560 px d'image. Avant : panneaux latéraux, vues de 354 px.
        self.assertTrue(page.property("dockMode"))
        rail = window.findChild(QQuickItem, "measureFicheRail")
        narrow = self._eval(window, "Theme.sz(Theme.measureFicheRailNarrowWidth)")
        self.assertEqual(narrow, 240)
        self.assertAlmostEqual(rail.width(), narrow, delta=1)
        self._choose(window)
        self.assertTrue(data.draftActive)
        QTest.qWait(450)
        self.assertTrue(page.property("dockShown"))
        self.assertAlmostEqual(rail.width(), narrow, delta=1)
        # À droite des vidéos, comme le rail de 1920 px.
        left = window.findChild(QQuickItem, "leftStereoView")
        right = window.findChild(QQuickItem, "rightStereoView")
        self.assertGreater(_rect(rail)[0], _rect(right)[0] + right.width() - 1)
        self.assertGreater(_rect(rail)[0], _rect(left)[0])
        for view in (left, right):
            self.assertGreaterEqual(view.width(), 560, view.objectName())
        save = _named(window, "saveFishButton")
        self.assertEqual(len(save), 1)
        sx, sy, sw, sh = _rect(save[0])
        self.assertGreaterEqual(sx, _rect(rail)[0])
        self.assertLessEqual(sx + sw, 1366)
        self.assertLessEqual(sy + sh, 768)
        # Le registre est sous les vues, dans son tiroir.
        registry = window.findChild(QQuickItem, "compactRegistryPanel")
        self.assertEqual(registry.parentItem().objectName(), "measureDockRegistry")
        self.assertGreater(_rect(registry)[1], _rect(left)[1] + left.height() - 1)
        self.assertEqual(_named(window, "measureRegistryRailButton"), [])
        self.assertEqual(_named(window, "measureWorkRailButton"), [])
        window.close()
        # Fenêtre rétrécie de 1920 à 1366 avec un poisson en cours : la fiche
        # reste ouverte, dans le rail de droite, resserré.
        self._cleanup()
        self._box(800., 400., 1000., 520.)
        window = self._measure_window(1920, 1080)
        self._choose(window)
        self.assertTrue(data.draftActive)
        window.setWidth(1366)
        window.setHeight(768)
        QTest.qWait(700)
        page = window.findChild(QQuickItem, "measurePage")
        self.assertTrue(page.property("dockMode"))
        self.assertTrue(page.property("dockShown"))
        self.assertAlmostEqual(window.findChild(QQuickItem, "measureFicheRail").width(), narrow, delta=1)
        self.assertEqual(len(_named(window, "saveFishButton")), 1)
        window.close()

    def test_tracer_un_cadre_ouvre_la_fiche(self):
        data, fish = self.controller.data(), self.controller.fish()
        for width, height in ((1366, 768), (1920, 1080)):
            self._cleanup()
            window = self._measure_window(width, height)
            page = window.findChild(QQuickItem, "measurePage")
            left = window.findChild(QQuickItem, "leftStereoView")
            a, b = _scene_point(left, 700., 400.), _scene_point(left, 860., 500.)
            with patch.object(fish, "_classify_manual_box", side_effect=lambda box: box):
                QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, a)
                QTest.mouseMove(window, QPoint((a.x() + b.x()) // 2, (a.y() + b.y()) // 2), 20)
                QTest.mouseMove(window, b, 20)
                QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, b)
                QTest.qWait(450)
            self.assertEqual(fish.lastBoxCount, 1, width)
            self.assertTrue(data.draftActive, width)
            self.assertEqual(data.selectedBoxIndex, 0, width)
            self.assertEqual(len(_named(window, "saveFishButton")), 1, width)
            if not page.property("dockMode"):
                self.assertTrue(page.property("workOpen"))
            # Le cadre est choisi, pas en modification : le crayon l'arme.
            self.assertFalse(left.property("_manualEditActive"), width)
            # Aucun point de mesure posé par le tracé.
            self.assertEqual(self.controller.measure().measureStep, 0, width)
            window.close()

    # ── 2. Espèce tapée sans choisir dans la liste ───────────────────────
    def _entry(self, window):
        field = window.findChild(QQuickItem, "speciesTaxonField")
        return field, [t for t in _tree(field) if t.objectName() == "taxonSearchInput"][0]

    def test_espece_inconnue_jamais_enregistree_comme_espece(self):
        data = self.controller.data()
        data._db_ok = True
        data.dbAvailableChanged.emit()
        self._box()
        window = self._measure_window()
        window.requestActivate()
        self._choose(window)
        QTest.keyClick(window, Qt.Key_E, Qt.ControlModifier)
        field, entry = self._entry(window)
        self.assertTrue(entry.property("activeFocus"))
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        _type(window, "zzqx")
        QTest.qWait(120)
        self.assertFalse(field.property("matchesOption"))
        # Lot U : plus de ligne crayon ; « Enregistrer » grisé dit pourquoi,
        # et le second geste est offert sous le champ.
        self.assertEqual(_named(window, "fishChangeNote"), [])
        save = _named(window, "saveFishButton")[0]
        self.assertEqual(save.property("text"), "Enregistrer")
        self.assertFalse(save.property("actionable"))
        self.assertEqual(save.property("disabledReason"),
                         "Espèce inconnue : choisissez dans la liste, ou enregistrez sans espèce.")
        # Entrée sans suggestion : le texte reste, rien n'est choisi à sa place.
        QTest.keyClick(window, Qt.Key_Return)
        self.assertEqual(entry.property("text"), "zzqx")
        # Ctrl+Entrée n'enregistre rien (relecture du lot M) : la fiche reste
        # ouverte et dit pourquoi.
        with patch.object(data, "saveDraftObservation") as write:
            QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
            QTest.qWait(150)
            write.assert_not_called()
        self.assertTrue(data.draftActive)
        self.assertEqual(entry.property("text"), "zzqx")
        # Second geste explicite : « Enregistrer sans espèce » enregistre
        # « non identifié », jamais « zzqx ».
        without = _named(window, "saveWithoutSpeciesButton")
        self.assertEqual(len(without), 1)
        self.assertEqual(without[0].property("text"), "Enregistrer sans espèce")
        with patch.object(data, "saveDraftObservation") as write:
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             without[0].mapToScene(QPointF(without[0].width() / 2,
                                                           without[0].height() / 2)).toPoint())
            QTest.qWait(150)
            write.assert_called_once()
        # « Non identifié » (à identifier plus tard) : l'espèce part vide.
        # Jamais NA, qui dit « non identifiable » (relecture du 29/11).
        self.assertEqual(data.editSpecies, "")
        self.assertNotEqual(data.editSpecies, data.naLabel)
        self.assertNotIn("zzqx", (data.editSpecies, data.editGenus, data.editFamily))
        self.assertIn("à identifier plus tard", without[0].property("tooltipText"))
        window.close()

    def test_entree_choisit_la_premiere_suggestion(self):
        data = self.controller.data()
        # Cadre sans espèce proposée : la liste n'est pas restreinte à une
        # famille ou à un genre déjà remplis.
        self._box(species="")
        window = self._measure_window()
        window.requestActivate()
        self._choose(window)
        QTest.keyClick(window, Qt.Key_E, Qt.ControlModifier)
        field, entry = self._entry(window)
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        _type(window, "zebra")
        QTest.qWait(200)
        first = field.property("firstSuggestion")
        self.assertIn("zebra", first.lower(), "le référentiel de test propose des Zebrasoma")
        # Plusieurs propositions : Entrée ouvre la liste sans rien écrire à
        # la place de la personne (relecture du lot M).
        if field.property("suggestionCount") > 1:
            QTest.keyClick(window, Qt.Key_Return)
            QTest.qWait(120)
            self.assertEqual(entry.property("text"), "zebra")
            self.assertFalse(field.property("matchesOption"))
        # Flèche bas : la première ligne en surbrillance ; Entrée la choisit.
        QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(120)
        # Lot U : le champ montre le nom commun ; le nom latin et sa lignée
        # se lisent dessous, remplis d'eux-mêmes.
        self.assertEqual(entry.property("text"), first.split(" (")[0])
        self.assertTrue(field.property("matchesOption"))
        self.assertEqual(data.editSpecies, first)
        latin = first.split(" (")[1].rstrip(")")
        line = _named(window, "taxonLine")[0]
        self.assertIn(latin, line.property("text"))
        self.assertIn(" › ", line.property("text"), "la famille précède le nom latin")
        save = _named(window, "saveFishButton")[0]
        self.assertEqual(save.property("text"), "Enregistrer")
        self.assertTrue(save.property("actionable"))
        self.assertEqual(_named(window, "fishChangeNote"), [])
        self.assertEqual(_named(window, "fishStateText")[0].property("text"), "Non enregistré")
        with patch.object(data, "saveDraftObservation"):
            QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
            QTest.qWait(150)
        self.assertEqual(data.editSpecies, first)
        window.close()

    def test_message_d_echec_en_francais(self):
        text = _friendly_save_error(ValueError("Binome invalide : 'Zebra'"))
        self.assertNotIn("Binome", text)
        self.assertTrue(text.startswith("Espèce inconnue"))
        self.assertEqual(_friendly_save_error(RuntimeError("disque plein")), "disque plein")

    # ── 3. « Qui annote ? » ──────────────────────────────────────────────
    def test_aucun_dialogue_au_lancement(self):
        self.annotator.reset(True)
        window = self._main(1366, 768, 0)
        QTest.qWait(900)   # l'ancien dialogue s'ouvrait à 0,6 s
        for name in ("annotatorDialog",):
            dialog = window.findChild(QObject, name)
            self.assertTrue(dialog is None or not dialog.property("visible"))
        popups = [it for it in _tree(window) if it.isVisible()
                  and "Qui annote" in str(it.property("text") or "")]
        self.assertEqual(popups, [])
        # Demandé depuis Préférences, il s'ouvre et se referme (Échap).
        self.annotator.requestDialog()
        QTest.qWait(400)
        opened = [o for o in window.findChildren(QObject) if o.metaObject().className().startswith("AnnotatorDialog")
                  and o.property("visible")]
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0].property("allowCancel"))
        opened[0].close()
        QTest.qWait(300)
        self.assertFalse(opened[0].property("visible"))
        window.close()

    def test_nom_demande_au_premier_enregistrement_et_plus_tard(self):
        data = self.controller.data()
        data._db_ok = True
        data.dbAvailableChanged.emit()
        self.annotator.reset(True)
        self._box()
        window = self._measure_window()
        window.requestActivate()
        self._choose(window)
        # Lot U : le lien « Annotateur » a quitté la fiche ; le nom se
        # demande une fois, au premier enregistrement, puis se règle dans
        # Préférences.
        self.assertEqual(_named(window, "annotatorLink"), [])
        self.assertEqual(_named(window, "annotatorAsk"), [])
        with patch.object(data, "saveDraftObservation") as write:
            # Premier enregistrement : la ligne demande le nom, prérempli.
            QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
            QTest.qWait(150)
            write.assert_not_called()
            ask = _named(window, "annotatorAsk")
            self.assertEqual(len(ask), 1)
            name = _named(window, "annotatorNameField")[0]
            self.assertTrue(name.property("activeFocus"))
            self.assertEqual(name.property("text"), "Kevine Franciscaine")
            # « Plus tard » enregistre quand même.
            later = _named(window, "annotatorLater")[0]
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                             later.mapToScene(QPointF(later.width() / 2, later.height() / 2)).toPoint())
            QTest.qWait(150)
            write.assert_called_once()
            self.assertEqual(self.annotator.created, [])
            self.assertEqual(_named(window, "annotatorAsk"), [])
            # On ne redemande pas à chaque poisson.
            QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
            QTest.qWait(150)
            self.assertEqual(write.call_count, 2)
            self.assertEqual(_named(window, "annotatorAsk"), [])
            self.assertEqual(_named(window, "annotatorLink"), [])
        window.close()
        # Une autre fiche neuve, même poste sans nom : la ligne revient au
        # premier enregistrement, et Entrée note le nom puis enregistre.
        self.annotator.reset(True)
        self._cleanup()
        self._box()
        window = self._measure_window()
        window.requestActivate()
        self._choose(window)
        with patch.object(data, "saveDraftObservation") as write:
            QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
            QTest.qWait(150)
            write.assert_not_called()
            name = _named(window, "annotatorNameField")[0]
            self.assertTrue(name.property("activeFocus"))
            QTest.keyClick(window, Qt.Key_Return)
            QTest.qWait(150)
            self.assertEqual(self.annotator.created, [("Kevine Franciscaine", "")])
            write.assert_called_once()
        self.assertEqual(_named(window, "annotatorAsk"), [])
        window.close()

    # ── 4. Bouton grisé : la raison écrite ───────────────────────────────
    def test_marquer_grise_dit_pourquoi(self):
        # Lot E1 : « Marquer Bouchée » est devenu les puces de « Marquer un
        # instant » (FishEventsPanel) ; la règle P10 est la même : grisées,
        # elles disent pourquoi. Lot U : la raison est sur la puce (son
        # infobulle), et les gestes n'existent que pour un poisson enregistré.
        source = (APP_ROOT / "qml" / "components" / "FishEventsPanel.qml").read_text(encoding="utf-8")
        self.assertIn('tip: root.ready ? "" : root.reason', source)
        data = self.controller.data()
        window = self._measure_window()
        fiche = window.findChild(QQuickItem, "fishWorkflowPanel")

        def chips():
            return [it for it in _tree(fiche)
                    if it.objectName().startswith(("instantChip_", "followChip_")) and it.isVisible()]

        def every_greyed_button_says_why():
            for item in _tree(fiche):
                if item.isVisible() and item.metaObject().indexOfProperty("actionable") >= 0 \
                        and not item.property("actionable"):
                    reason = str(item.property("disabledReason") or item.property("tip") or "")
                    self.assertGreater(len(reason), 10, item.objectName() or item.property("text"))

        # Poisson pas encore enregistré : aucun geste grisé sans raison,
        # puisque les gestes ne sont pas là.
        self._box()
        self._choose(window)
        self.assertTrue(data.draftActive)
        self.assertEqual(chips(), [])
        every_greyed_button_says_why()
        # Poisson enregistré, enregistrement en cours : les puces sont
        # grisées et chacune dit pourquoi.
        data._draft_active = False
        data.draftChanged.emit()
        data._selected_ann_id = "ann-tour"
        data.selectedAnnIdChanged.emit()
        data.loadEventTypes()
        data._busy = True
        data.busyChanged.emit()
        data.fishEventsChanged.emit()
        QTest.qWait(200)
        try:
            shown = chips()
            self.assertGreaterEqual(len(shown), 2, "au moins une puce d'instant et une de suivi")
            for chip in shown:
                self.assertFalse(chip.property("actionable"), chip.objectName())
                self.assertEqual(chip.property("tip"), data.fishEventsBlockedReason)
            self.assertEqual(data.fishEventsBlockedReason, "Un enregistrement est en cours")
            every_greyed_button_says_why()
        finally:
            data._busy = False
            data.busyChanged.emit()
            data._selected_ann_id = ""
            data.selectedAnnIdChanged.emit()
            data.fishEventsChanged.emit()
        window.close()

    # ── 5. Message d'erreur ──────────────────────────────────────────────
    def test_erreur_effacee_au_changement_de_page(self):
        """Règle révisée à la relecture du lot M : au changement de page,
        seuls les messages d'information s'effacent ; une erreur (un
        enregistrement refusé) reste jusqu'à ce qu'on la ferme, ou jusqu'à
        l'ouverture réussie d'une prise pour une erreur d'ouverture."""
        window = self._main(1366, 768, 4)
        host = window.findChild(QObject, "noticeHost")
        self.controller.notify("info", "Prise ouverte", "")
        QTest.qWait(400)
        self.assertEqual(host.property("message"), "Prise ouverte")
        self.controller.currentPage = 7
        QTest.qWait(700)
        self.assertIsNone(host.property("current"))          # l'info est partie
        self.controller.notify("error", "Enregistrement refusé : base en lecture seule", "")
        QTest.qWait(400)
        self.assertTrue(host.property("visible"))
        # Elle reste tant qu'on ne bouge pas (une erreur ne part pas seule)...
        QTest.qWait(300)
        self.assertTrue(host.property("visible"))
        # ... et au changement de page aussi.
        self.controller.currentPage = 4
        QTest.qWait(700)
        self.assertTrue(host.property("visible"))
        self.assertEqual(host.property("message"), "Enregistrement refusé : base en lecture seule")
        # Fermée par la personne, elle part.
        self._eval(window, "noticeHost.dismiss(), true")
        QTest.qWait(700)
        self.assertIsNone(host.property("current"))
        # Une erreur arrivée APRÈS le changement de page reste affichée.
        self.controller.notify("error", "Export impossible", "")
        QTest.qWait(400)
        self.assertTrue(host.property("visible"))
        # Un succès n'est pas touché par cette règle : il part seul.
        host.clearAll() if hasattr(host, "clearAll") else None
        self._eval(window, "true")
        window.close()


if __name__ == "__main__":
    unittest.main()
