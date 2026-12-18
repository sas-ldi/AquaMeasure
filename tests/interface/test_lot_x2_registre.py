"""Lot X2, registre en grille et liste d'espèces (demandes du 17/12/2026).

Critère de fin : « Nom latin » porte toujours le nom latin, « Espèce » le nom
commun ou rien ; un double-clic sur Espèce ou Nom latin écrit dans la case
avec la recherche de la fiche, et l'enregistrement passe par la fiche (Entrée
valide, Échap annule, Longueur et Temps ne s'écrivent pas) ; un clic sur un
titre trie (croissant, décroissant, retour) avec sa flèche ; la liste proposée
donne d'abord les espèces de Madagascar par leur nom français, les étiquettes
Fishial hors Madagascar ensuite, toujours trouvables.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, Property, Qt, QUrl, Signal
from PySide6.QtQml import QQmlComponent, QQmlContext, QQmlExpression, qmlContext
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_lot_u_fiche as fiche  # noqa: E402

COMPONENTS = APP_ROOT / "qml" / "components"
FICHE_W = 360

# Le câblage de la page Mesure, à l'identique (vérifié par
# `test_la_page_branche_la_case_sur_la_fiche`).
PAGE_QML = """
import QtQuick
import QtQuick.Controls
import AquaMeasure
ApplicationWindow {
    width: %d; height: 720; color: Theme.bg
    FishWorkflowPanel {
        id: fishPanel
        x: parent.width - width; width: %d; height: parent.height; docked: true
    }
    CompactRegistryPanel {
        objectName: "registre"
        property int closedCount: 0
        property var chosen: []
        y: 300; width: parent.width - fishPanel.width; height: 420; dense: true
        taxonOptions: fishPanel.taxonOptions
        onTaxonChosen: function(text, rank) {
            chosen = chosen.concat([text])
            fishPanel.chooseTaxon(text, rank)
            fishPanel.saveFish()
        }
        onEditClosed: closedCount += 1
    }
}
"""

ALONE_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 1100; height: 420; color: Theme.bg
    CompactRegistryPanel { objectName: "registre"; anchors.fill: parent; dense: true }
}
"""


class FakeFish(QObject):
    """Le contrat du suivi : `followState` vaut « », « ouvert » ou « calcul »."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self._state = ""

    @Property(str, notify=changed)
    def followState(self):
        return self._state

    def set_state(self, value):
        self._state = value
        self.changed.emit()


def _tree(root):
    stack = [root.contentItem() if not isinstance(root, QQuickItem) else root]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.childItems())


def _named(root, name, visible=True):
    return [it for it in _tree(root) if it.objectName() == name and (not visible or it.isVisible())]


def _box(item):
    p = item.mapToScene(QPointF(0, 0))
    return p.x(), p.y(), p.x() + item.width(), p.y() + item.height()


def _center(item):
    x1, y1, x2, y2 = _box(item)
    return QPointF((x1 + x2) / 2, (y1 + y2) / 2).toPoint()


class RegistreX2Test(unittest.TestCase):
    setUpClass = classmethod(fiche.FicheUTest.setUpClass.__func__)
    tearDownClass = classmethod(fiche.FicheUTest.tearDownClass.__func__)
    _goto = classmethod(fiche.FicheUTest._goto.__func__)
    _select = classmethod(fiche.FicheUTest._select.__func__)

    def setUp(self):
        self.data = self.controller.data()
        self._leave_fiche()
        self.warnings.clear()

    def tearDown(self):
        for window in list(self._windows.values()):
            window.close()
            window.deleteLater()
        self._windows.clear()
        self.app.processEvents()
        self.assertEqual([w for w in self.warnings if "CompactRegistryPanel" in w], [])

    # ── outils ───────────────────────────────────────────────────────────
    def _leave_fiche(self):
        """Aucune fiche ouverte, aucune saisie en attente d'une décision."""
        self.data.discardRowEdits()
        self.data.clearSelection()
        self.app.processEvents()
        self.assertEqual(self.data.selectedAnnId, "")

    def _open(self, width=1366):
        component = QQmlComponent(self.engine)
        component.setData((PAGE_QML % (width, FICHE_W)).encode("utf-8"), QUrl("inline:lot-x2.qml"))
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [e.toString() for e in component.errors()])
        self._components.append(component)
        self._windows[width] = window
        window.show()
        window.requestActivate()
        QTest.qWaitForWindowActive(window, 2000)
        QTest.qWait(700)   # cascade d'entrée des lignes finie
        return window

    def _species_rows(self):
        return [row for row in self.data.taxonSearchOptions if row["rank"] == 2]

    def _reference(self):
        from src.annodb.seed_madagascar import madagascar_reference_names

        return madagascar_reference_names()

    @staticmethod
    def _latin(label):
        return label.rsplit(" (", 1)[1][:-1] if " (" in label else label

    @staticmethod
    def _common(label):
        return label.rsplit(" (", 1)[0] if " (" in label else ""

    def _identify(self, ann_id, label):
        self._select(ann_id)
        self.data.chooseTaxonRank(2, label)
        self.assertEqual(self.data.selectedAnnId, ann_id)
        self.assertTrue(self.data._save_selected_row(
            self.data.editFamily, self.data.editGenus, self.data.editSpecies), self.data.statusText)
        self._leave_fiche()
        QTest.qWait(60)

    @staticmethod
    def _chosen(registre):
        value = registre.property("chosen")
        return list(value.toVariant() if hasattr(value, "toVariant") else value)

    def _rows(self, window):
        """Lignes affichées, de haut en bas."""
        return sorted(_named(window, "denseRegistryRow"), key=lambda r: _box(r)[1])

    def _row(self, window, ann_id):
        return next(r for r in self._rows(window) if r.property("annId") == ann_id)

    def _cell(self, row, name):
        return next(t for t in _tree(row) if t.objectName() == name)

    def _stored_species(self, ann_id):
        self.data.refreshRegistry()
        registry = self.data.registry
        row = next(registry.row_at(i) for i in range(registry.rowCount())
                   if registry.row_at(i).get("ann_id") == ann_id)
        return str(row.get("species") or "")

    def _editors(self, window):
        return [it for it in _named(window, "denseRegistryEditor") if it.property("active")]

    def _edit_field(self, window):
        editor = self._editors(window)[0]
        return next(t for t in _tree(editor) if t.objectName() == "taxonSearchInput")

    def _double_click(self, window, item):
        QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, _center(item))
        QTest.qWait(250)

    def _type(self, window, text):
        for char in text:
            QTest.keyClick(window, char)
        QTest.qWait(250)

    def _fishial_only_label(self):
        reference = self._reference()
        return next(row["label"] for row in self._species_rows()
                    if " (" not in row["label"] and row["label"].casefold() not in reference)

    def _french_label(self, start=0):
        reference = self._reference()
        rows = [row["label"] for row in self._species_rows()
                if " (" in row["label"] and self._latin(row["label"]).isascii()
                and reference.get(self._latin(row["label"]).casefold(), {}).get("language") == "fr"]
        return rows[start]

    # ── colonnes ─────────────────────────────────────────────────────────
    def test_nom_latin_toujours_ecrit(self):
        # Le cas signalé : une étiquette Fishial, sans nom commun.
        bare = self._fishial_only_label()
        french = self._french_label()
        self._identify(self.ann_ids[0], french)
        self._identify(self.ann_ids[1], bare)
        window = self._open()
        row = self._row(window, self.ann_ids[1])
        self.assertEqual(self._cell(row, "denseRegistryLatin").property("text"), bare)
        self.assertEqual(self._cell(row, "denseRegistryName").property("text"), "")
        row = self._row(window, self.ann_ids[0])
        self.assertEqual(self._cell(row, "denseRegistryLatin").property("text"), self._latin(french))
        self.assertEqual(self._cell(row, "denseRegistryName").property("text"), self._common(french))
        for name in ("denseRegistryLatin", "denseRegistryName"):
            for cell in _named(window, name):
                self.assertFalse(cell.property("truncated"), cell.property("text"))

    # ── écrire dans une case ─────────────────────────────────────────────
    def test_double_clic_ecrit_dans_la_case_et_la_fiche_enregistre(self):
        self._identify(self.ann_ids[1], self._fishial_only_label())
        target = self._french_label(3)
        for column, cell_name in (("species", "denseRegistryName"), ("latin", "denseRegistryLatin")):
            self._identify(self.ann_ids[1], self._fishial_only_label())
            window = self._open()
            registre = _named(window, "registre")[0]
            row = self._row(window, self.ann_ids[1])
            cell = self._cell(row, cell_name).parentItem()
            self._double_click(window, cell)
            # Le premier clic a ouvert la fiche du poisson, le second la case.
            self.assertEqual(self.data.selectedAnnId, self.ann_ids[1], column)
            self.assertEqual(registre.property("editColumn"), column)
            self.assertEqual(len(self._editors(window)), 1, column)
            field = self._edit_field(window)
            self.assertTrue(field.property("activeFocus"), column)
            ex1, _ey1, ex2, _ey2 = _box(self._editors(window)[0])
            cx1, _cy1, cx2, _cy2 = _box(cell.parentItem())
            self.assertAlmostEqual(ex1, cx1, delta=0.5, msg=f"{column} : le champ est dans sa case")
            self.assertAlmostEqual(ex2, cx2, delta=0.5, msg=f"{column} : le champ est dans sa case")
            QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
            self._type(window, self._latin(target).lower())
            # Taper n'écrit rien : la fiche n'est pas modifiée.
            self.assertFalse(self.data.registryRowDirty, column)
            QTest.keyClick(window, Qt.Key_Down)
            QTest.keyClick(window, Qt.Key_Return)
            QTest.qWait(400)
            self.assertEqual(self._chosen(registre), [target], column)
            self.assertEqual(self._editors(window), [], column)
            self.assertEqual(registre.property("closedCount"), 1, column)
            self.assertEqual(self._stored_species(self.ann_ids[1]), self._latin(target), column)
            QTest.qWait(200)
            row = self._row(window, self.ann_ids[1])
            self.assertEqual(self._cell(row, "denseRegistryLatin").property("text"), self._latin(target))
            self.assertEqual(self._cell(row, "denseRegistryName").property("text"), self._common(target))
            window.close()

    def test_la_liste_de_la_case_n_est_jamais_coupee_par_la_fenetre(self):
        # Le registre est en bas de l'écran : la liste s'ouvre au-dessus du
        # champ quand la place manque dessous.
        self._identify(self.ann_ids[1], self._fishial_only_label())
        window = self._open()
        row = self._row(window, self.ann_ids[1])
        self._double_click(window, self._cell(row, "denseRegistryLatin").parentItem())
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        self._type(window, "ch")
        editor = self._editors(window)[0]
        # La liste vit dans la couche de la fenêtre : ses coordonnées sont les siennes.
        search = self._edit_field(window)

        def popup(what):
            expression = QQmlExpression(qmlContext(search), search, "suggestPopup." + what)
            value = expression.evaluate()
            self.assertFalse(expression.hasError(), expression.error().toString())
            return value[0] if isinstance(value, tuple) else value

        self.assertTrue(popup("opened"))
        y1 = popup("y")
        y2 = y1 + popup("height")
        self.assertGreater(y2 - y1, 200, "la liste est longue : elle ne tient pas sous le champ")
        self.assertGreaterEqual(y1, 0)
        self.assertLessEqual(y2, window.height())
        self.assertLessEqual(y2, _box(editor)[1], "au-dessus du champ, sans le couvrir")
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(100)

    def test_echap_annule_sans_rien_ecrire(self):
        bare = self._fishial_only_label()
        self._identify(self.ann_ids[1], bare)
        window = self._open()
        registre = _named(window, "registre")[0]
        row = self._row(window, self.ann_ids[1])
        self._double_click(window, self._cell(row, "denseRegistryLatin").parentItem())
        self.assertEqual(len(self._editors(window)), 1)
        self.assertEqual(self._edit_field(window).property("text"), bare)
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        self._type(window, "chaetodon")
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(150)
        self.assertEqual(self._editors(window), [])
        self.assertEqual(self._chosen(registre), [])
        self.assertFalse(self.data.registryRowDirty)
        self.assertEqual(self.data.selectedAnnId, self.ann_ids[1], "Échap referme la case, pas la fiche")
        self.assertEqual(self._stored_species(self.ann_ids[1]), bare)

    def test_entree_sans_changement_referme_la_case(self):
        bare = self._fishial_only_label()
        self._identify(self.ann_ids[1], bare)
        window = self._open()
        registre = _named(window, "registre")[0]
        row = self._row(window, self.ann_ids[1])
        self._double_click(window, self._cell(row, "denseRegistryLatin").parentItem())
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(150)
        self.assertEqual(self._editors(window), [])
        self.assertEqual(self._chosen(registre), [])
        self.assertEqual(self._stored_species(self.ann_ids[1]), bare)

    def test_longueur_temps_et_evenements_ne_s_ecrivent_pas(self):
        window = self._open()
        for cell_name in ("denseRegistryLength", "denseRegistryFramePill", "denseRegistryNumber"):
            self._leave_fiche()
            QTest.qWait(60)
            row = self._row(window, self.ann_ids[0])
            self._double_click(window, self._cell(row, cell_name).parentItem())
            self.assertEqual(self._editors(window), [], cell_name)
            self.assertEqual(self.data.selectedAnnId, self.ann_ids[0], f"{cell_name} : la fiche s'ouvre")
        self._leave_fiche()
        QTest.qWait(60)
        row = self._row(window, self.ann_ids[0])
        self._double_click(window, next(c for c in _tree(row) if c.objectName() == "denseRegistryEvents"))
        self.assertEqual(self._editors(window), [])
        self.assertEqual(self.data.selectedAnnId, self.ann_ids[0], "Événements : la fiche s'ouvre")

    def test_suivi_en_cours_aucune_case_ne_s_ouvre(self):
        fish = FakeFish()
        component = QQmlComponent(self.engine)
        component.setData(ALONE_QML.encode("utf-8"), QUrl("inline:lot-x2-seul.qml"))
        while component.isLoading():
            QTest.qWait(20)
        context = QQmlContext(self.engine.rootContext())
        context.setContextProperty("Fish", fish)
        window = component.create(context)
        self.assertIsNotNone(window, [e.toString() for e in component.errors()])
        self._components.extend((component, context, fish))
        self._windows["seul"] = window
        window.show()
        window.requestActivate()
        QTest.qWaitForWindowActive(window, 2000)
        QTest.qWait(700)
        self._select(self.ann_ids[0])
        fish.set_state("ouvert")
        QTest.qWait(60)
        row = self._row(window, self.ann_ids[0])
        self._double_click(window, self._cell(row, "denseRegistryName").parentItem())
        self.assertEqual(self._editors(window), [])
        # Contre-épreuve : sans suivi, le même geste ouvre la case ; un suivi
        # qui démarre la referme.
        fish.set_state("")
        QTest.qWait(60)
        self._double_click(window, self._cell(row, "denseRegistryName").parentItem())
        self.assertEqual(len(self._editors(window)), 1)
        fish.set_state("calcul")
        QTest.qWait(60)
        self.assertEqual(self._editors(window), [])

    def test_la_page_branche_la_case_sur_la_fiche(self):
        # Une seule règle d'écriture et un seul enregistrement : ceux de la fiche.
        page = (APP_ROOT / "qml" / "pages" / "MeasurePage.qml").read_text(encoding="utf-8")
        block = page[page.index("CompactRegistryPanel {"):]
        block = " ".join(block[:block.index("}\n", block.index("onEditClosed"))].split())
        self.assertIn("taxonOptions: fishPanel.taxonOptions", block)
        self.assertIn("onTaxonChosen: function(text, rank) { fishPanel.chooseTaxon(text, rank) fishPanel.saveFish() }",
                      block)
        registry = (COMPONENTS / "CompactRegistryPanel.qml").read_text(encoding="utf-8")
        self.assertIn("sourceComponent: FishWorkflowPanel.TaxonSearch {", registry)
        for second_rule in ("Data.saveFish", "Data.saveSelected", "Data.chooseTaxonRank", "Data.setSpeciesFilter",
                            "Data.taxonSearchOptions"):
            self.assertNotIn(second_rule, registry, second_rule)

    # ── tri ──────────────────────────────────────────────────────────────
    def _head(self, window, label):
        return next(h for h in _named(window, "denseRegistryHead") if h.property("label") == label)

    def _click_head(self, window, label):
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _center(self._head(window, label)))
        QTest.qWait(150)

    def _marks(self, window):
        return {m.parentItem().parentItem().property("label"): m.property("name")
                for m in _named(window, "denseRegistrySortMark")}

    def test_tri_au_clic_sur_un_titre(self):
        self._identify(self.ann_ids[0], self._french_label())
        self._identify(self.ann_ids[1], self._fishial_only_label())
        window = self._open()
        registre = _named(window, "registre")[0]
        first, second = self.ann_ids          # 158,5 mm puis 121,0 mm
        start = [r.property("annId") for r in self._rows(window)]
        self.assertEqual(sorted(start), sorted(self.ann_ids))
        self.assertEqual(self._marks(window), {})

        self._click_head(window, "Longueur")
        self.assertEqual([r.property("annId") for r in self._rows(window)], [second, first])
        self.assertEqual(self._marks(window), {"Longueur": "sortUp"})
        self._click_head(window, "Longueur")
        self.assertEqual([r.property("annId") for r in self._rows(window)], [first, second])
        self.assertEqual(self._marks(window), {"Longueur": "sortDown"})
        self._click_head(window, "Longueur")
        self.assertEqual([r.property("annId") for r in self._rows(window)], start)
        self.assertEqual(self._marks(window), {})
        self.assertEqual(registre.property("sortKey"), "")

        # Une ligne sans nom commun reste en bas, dans les deux sens.
        self._click_head(window, "Espèce")
        self.assertEqual([r.property("annId") for r in self._rows(window)], [first, second])
        self._click_head(window, "Espèce")
        self.assertEqual([r.property("annId") for r in self._rows(window)], [first, second])
        self.assertEqual(self._marks(window), {"Espèce": "sortDown"})

        # Changer de colonne repart en croissant ; les titres ne bougent pas.
        before = [_box(h) for h in _named(window, "denseRegistryHead")]
        self._click_head(window, "Temps")
        self.assertEqual(self._marks(window), {"Temps": "sortUp"})
        self.assertEqual([r.property("annId") for r in self._rows(window)], [first, second])   # images 1200, 1300
        self._click_head(window, "Temps")
        self.assertEqual([r.property("annId") for r in self._rows(window)], [second, first])
        self.assertEqual([_box(h) for h in _named(window, "denseRegistryHead")], before)
        for head in _named(window, "denseRegistryHead"):
            label = next(t for t in _tree(head) if t.property("text") == head.property("label"))
            self.assertFalse(label.property("truncated"), head.property("label"))

        # Le clic sur une ligne triée ouvre bien ce poisson-là.
        top = self._rows(window)[0]
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, _center(self._cell(top, "denseRegistryLength")))
        QTest.qWait(120)
        self.assertEqual(self.data.selectedAnnId, second)

    def test_tri_par_nom_latin_et_numero(self):
        labels = (self._french_label(), self._french_label(5))
        low, high = sorted(labels, key=lambda label: self._latin(label).lower())
        self._identify(self.ann_ids[0], high)
        self._identify(self.ann_ids[1], low)
        window = self._open()
        self._click_head(window, "Nom latin")
        self.assertEqual([r.property("annId") for r in self._rows(window)], [self.ann_ids[1], self.ann_ids[0]])
        self._click_head(window, "N°")
        numbers = [self._cell(r, "denseRegistryNumber").property("text") for r in self._rows(window)]
        self.assertEqual(numbers, ["1", "2"])
        self._click_head(window, "N°")
        numbers = [self._cell(r, "denseRegistryNumber").property("text") for r in self._rows(window)]
        self.assertEqual(numbers, ["2", "1"])

    # ── liste proposée ───────────────────────────────────────────────────
    def test_liste_madagascar_et_noms_francais_d_abord(self):
        reference = self._reference()
        species = self._species_rows()
        self.assertGreater(len(species), 2000)

        def group(row):
            known = reference.get(self._latin(row["label"]).casefold())
            if known is None:
                return 2
            return 0 if known["language"] == "fr" and " (" in row["label"] else 1

        groups = [group(row) for row in species]
        self.assertTrue(groups == sorted(groups), "noms français, reste de Madagascar, puis hors Madagascar")
        self.assertEqual({0, 1, 2}, set(groups))
        first = species[0]["label"]
        self.assertEqual(reference[self._latin(first).casefold()]["language"], "fr", first)
        self.assertNotIn("flyingfish", first)
        self.assertNotIn("_order", species[0])
        # Dans le groupe des noms français : l'ordre alphabétique, sans les accents.
        import unicodedata

        def plain(text):
            return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).casefold()

        french = [plain(row["label"]) for row, g in zip(species, groups) if g == 0]
        self.assertTrue(french == sorted(french), "noms français par ordre alphabétique")
        # Une étiquette hors Madagascar reste proposée, et se trouve par son nom.
        bare = self._fishial_only_label()
        self.assertIn(bare, [row["label"] for row in species])

    def test_la_fiche_propose_un_nom_francais_en_premier(self):
        bare = self._fishial_only_label()
        self._select(self.ann_ids[1])
        window = self._open()
        search = _named(window, "speciesTaxonField")[0]
        entry = next(t for t in _tree(search) if t.objectName() == "taxonSearchInput")
        entry.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(window, Qt.Key_Delete)
        QTest.qWait(250)
        first = str(search.property("firstSuggestion"))
        self.assertIn(" (", first, "un nom commun en tête de liste")
        self.assertEqual(self._reference()[self._latin(first).casefold()]["language"], "fr", first)
        self.assertNotEqual(first, "Abe's flyingfish (Cheilopogon abei)")
        # Trouvable par son nom, bien que rangée après Madagascar.
        self._type(window, bare.lower())
        self.assertEqual(str(search.property("firstSuggestion")), bare)
        QTest.keyClick(window, Qt.Key_Escape)
        self._leave_fiche()


if __name__ == "__main__":
    unittest.main()
