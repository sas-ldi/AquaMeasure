"""Lot Y2, des tableaux qui se comportent comme un tableur (17/12/2026).

Règle globale : un seul comportement (`TableBehavior`, `TableHeadCell`) pour
le registre de Mesure et les « Poissons » du Bilan.

Critère de fin, registre : les flèches changent de ligne et la fiche suit ;
Entrée écrit dans la case, Tab passe à la case suivante qui s'écrit ; Suppr
supprime le poisson ouvert par le geste de sa fiche ; Ctrl ou Maj + clic
choisit plusieurs lignes ; Ctrl + C les copie en texte tabulé avec titres,
nombres à la virgule ; la largeur tirée à la poignée d'un titre est retenue ;
le clic droit ouvre Copier, Supprimer, Aller à l'image.
Bilan : titres de colonnes, tri au clic, mêmes lignes choisies et même copie ;
« Voir ce poisson » au singulier.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

# Le style de l'application (main.py), avant le premier écran du module.
QQuickStyle.setStyle("Basic")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_lot_u_fiche as fiche  # noqa: E402
import test_lot_x2_registre as x2  # noqa: E402
from interface import test_bilan_longueurs_douteuses_qml as bilan  # noqa: E402

COMPONENTS = APP_ROOT / "qml" / "components"
REGISTRY_HEADS = "N°\tEspèce\tNom latin\tLongueur (mm)\tÉvénements\tTemps"
WIDTH_KEY = "measure.registryColumn.species"

_named, _box, _center, _tree = x2._named, x2._box, x2._center, x2._tree


class _Clipboard:
    """Le presse-papiers de la personne est rendu après chaque essai."""

    def setUp(self):
        self._clip_before = QGuiApplication.clipboard().text()
        QGuiApplication.clipboard().setText("")
        self.addCleanup(lambda: QGuiApplication.clipboard().setText(self._clip_before))

    @staticmethod
    def _copied():
        return QGuiApplication.clipboard().text().replace("\r\n", "\n").split("\n")


class TableauRegistreTest(_Clipboard, unittest.TestCase):
    tearDownClass = classmethod(fiche.FicheUTest.tearDownClass.__func__)
    _goto = classmethod(fiche.FicheUTest._goto.__func__)
    _select = classmethod(fiche.FicheUTest._select.__func__)
    _leave_fiche = x2.RegistreX2Test._leave_fiche
    _open = x2.RegistreX2Test._open
    _rows = x2.RegistreX2Test._rows
    _row = x2.RegistreX2Test._row
    _cell = x2.RegistreX2Test._cell
    _editors = x2.RegistreX2Test._editors
    _edit_field = x2.RegistreX2Test._edit_field
    _chosen = staticmethod(x2.RegistreX2Test._chosen)
    _latin = staticmethod(x2.RegistreX2Test._latin)
    _identify = x2.RegistreX2Test._identify
    _french_label = x2.RegistreX2Test._french_label
    _fishial_only_label = x2.RegistreX2Test._fishial_only_label
    _species_rows = x2.RegistreX2Test._species_rows
    _reference = x2.RegistreX2Test._reference
    _stored_species = x2.RegistreX2Test._stored_species
    _type = x2.RegistreX2Test._type
    tearDown = x2.RegistreX2Test.tearDown

    @classmethod
    def setUpClass(cls):
        fiche.FicheUTest.setUpClass.__func__(cls)
        # Un troisième poisson : Maj + clic prend une plage.
        cls.ann_ids.append(cls._add_fish(1400, 92.0))
        cls.controller.data().refreshRegistry()

    @classmethod
    def _add_fish(cls, frame, mm):
        import fish_annotate as fa

        return fa.add_observation(
            str(cls.media), frame, {"x1": 100.0, "y1": 80.0, "x2": 220.0, "y2": 160.0},
            source="manual", measurement_mm=mm, frame_ref="absolute")["ann_id"]

    def setUp(self):
        _Clipboard.setUp(self)
        self.data = self.controller.data()
        self.settings = self.controller.settings()
        self.settings.clearPanelWidth(WIDTH_KEY)
        self._leave_fiche()
        self.warnings.clear()

    # ── outils ───────────────────────────────────────────────────────────
    def _ids(self, window):
        return [r.property("annId") for r in self._rows(window)]

    def _click(self, window, ann_id, modifiers=Qt.NoModifier, button=Qt.LeftButton):
        QTest.mouseClick(window, button, modifiers, _center(self._row(window, ann_id)))
        QTest.qWait(200)

    def _picked(self, window):
        return sorted(r.property("annId") for r in self._rows(window) if r.property("picked"))

    def _key(self, window, key, modifiers=Qt.NoModifier):
        QTest.keyClick(window, key, modifiers)
        QTest.qWait(250)

    def _head(self, window, label):
        return next(h for h in _named(window, "denseRegistryHead") if h.property("label") == label)

    def _drag_handle(self, window, head, dx):
        x1, y1, x2_, y2 = _box(head)
        start = QPoint(round(x2_ - 2), round((y1 + y2) / 2))
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        for step in range(1, 7):
            QTest.mouseMove(window, QPoint(start.x() + round(dx * step / 6), start.y()))
            QTest.qWait(20)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(start.x() + dx, start.y()))
        QTest.qWait(200)

    def _menu(self, window):
        return next(m for m in window.findChildren(QObject, "denseRegistryRowMenu"))

    # ── clavier ──────────────────────────────────────────────────────────
    def test_les_fleches_changent_de_ligne_et_la_fiche_suit(self):
        window = self._open()
        ids = self._ids(window)
        self.assertEqual(len(ids), 3)
        self._click(window, ids[0])
        self.assertEqual(self.data.selectedAnnId, ids[0])
        self._key(window, Qt.Key_Down)
        self.assertEqual(self.data.selectedAnnId, ids[1], "la fiche suit la ligne")
        self._key(window, Qt.Key_Down)
        self._key(window, Qt.Key_Down)   # dernière ligne : on y reste
        self.assertEqual(self.data.selectedAnnId, ids[2])
        self._key(window, Qt.Key_Up)
        self.assertEqual(self.data.selectedAnnId, ids[1])
        self.assertTrue(self._row(window, ids[1]).property("selected"))

    def test_entree_ecrit_et_tab_passe_a_la_case_suivante(self):
        window = self._open()
        registre = _named(window, "registre")[0]
        ids = self._ids(window)
        self._click(window, ids[0])
        self._key(window, Qt.Key_Return)
        self.assertEqual(len(self._editors(window)), 1)
        self.assertEqual((registre.property("editAnnId"), registre.property("editColumn")), (ids[0], "species"))
        self.assertTrue(self._edit_field(window).property("activeFocus"))
        self._key(window, Qt.Key_Tab)
        self.assertEqual((registre.property("editAnnId"), registre.property("editColumn")), (ids[0], "latin"))
        self.assertTrue(self._edit_field(window).property("activeFocus"))
        self._key(window, Qt.Key_Tab)
        self.assertEqual((registre.property("editAnnId"), registre.property("editColumn")), (ids[1], "species"))
        self.assertEqual(self.data.selectedAnnId, ids[1], "la fiche suit la case")
        self.assertTrue(self._edit_field(window).property("activeFocus"))
        self._key(window, Qt.Key_Backtab, Qt.ShiftModifier)
        self.assertEqual((registre.property("editAnnId"), registre.property("editColumn")), (ids[0], "latin"))
        self._key(window, Qt.Key_Escape)
        self.assertEqual(self._editors(window), [])
        # Passer d'une case à l'autre n'écrit rien.
        self.assertEqual(self._chosen(registre), [])
        self.assertFalse(self.data.registryRowDirty)
        # Le clavier est resté au tableau.
        self._key(window, Qt.Key_Down)
        self.assertEqual(self.data.selectedAnnId, ids[1])

    def test_tab_valide_la_case_avant_de_passer_a_la_suivante(self):
        """Lot N : comme dans un tableur, par la règle d'écriture d'Entrée."""
        fish = self.ann_ids[1]
        self._identify(fish, self._fishial_only_label())
        target = self._french_label(3)
        window = self._open()
        registre = _named(window, "registre")[0]
        self._click(window, fish)
        self._key(window, Qt.Key_Return)
        self.assertEqual((registre.property("editAnnId"), registre.property("editColumn")), (fish, "species"))
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        self._type(window, self._latin(target).lower())
        QTest.keyClick(window, Qt.Key_Down)   # la ligne en surbrillance : celle qu'Entrée écrirait
        self._key(window, Qt.Key_Tab)
        QTest.qWait(300)
        self.assertEqual(self._chosen(registre), [target], "Tab n'a pas écrit la case")
        self.assertEqual(self._stored_species(fish), self._latin(target))
        # ... puis la case suivante est en écriture, le clavier y est.
        self.assertEqual((registre.property("editAnnId"), registre.property("editColumn")), (fish, "latin"))
        self.assertTrue(self._edit_field(window).property("activeFocus"))
        self.assertEqual(registre.property("closedCount"), 0, "le clavier est parti à la vidéo")
        # Une saisie qui reste à trancher (plusieurs propositions, aucune
        # choisie) : Entrée n'écrirait rien, Tab non plus, et la case reste.
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        self._type(window, "ch")
        self._key(window, Qt.Key_Tab)
        self.assertEqual((registre.property("editAnnId"), registre.property("editColumn")), (fish, "latin"))
        self.assertEqual(self._chosen(registre), [target])
        self.assertEqual(self._edit_field(window).property("text"), "ch")
        self._key(window, Qt.Key_Escape)
        self._key(window, Qt.Key_Escape)
        self.assertEqual(self._stored_species(fish), self._latin(target))

    def test_suppr_supprime_le_poisson_par_le_geste_de_la_fiche(self):
        extra = self._add_fish(1500, 77.0)
        self.data.refreshRegistry()
        window = self._open()
        self.assertIn(extra, self._ids(window))
        self._click(window, extra)
        self.assertEqual(self.data.selectedAnnId, extra)
        self._key(window, Qt.Key_Delete)
        QTest.qWait(300)
        self.assertNotIn(extra, self._ids(window))
        self.assertEqual(sorted(self._ids(window)), sorted(self.ann_ids))
        # Une seule règle de suppression : le slot de la fiche.
        source = (COMPONENTS / "CompactRegistryPanel.qml").read_text(encoding="utf-8")
        self.assertEqual(source.count("Data.deleteSelectedObservation()"), 1)
        for other in ("deleteObservation(", "delete_observation", "Data.removeFish"):
            self.assertNotIn(other, source)

    # ── lignes choisies ──────────────────────────────────────────────────
    def test_ctrl_et_maj_clic_choisissent_plusieurs_lignes(self):
        window = self._open()
        a, b, c = self._ids(window)
        self._click(window, a)
        self.assertEqual(self._picked(window), [])
        self._click(window, c, Qt.ControlModifier)
        self.assertEqual(self._picked(window), sorted([a, c]))
        self.assertEqual(self.data.selectedAnnId, a, "choisir une ligne n'ouvre pas un autre poisson")
        self._click(window, c, Qt.ControlModifier)
        self.assertEqual(self._picked(window), [a])
        self._click(window, a)
        self._click(window, c, Qt.ShiftModifier)
        self.assertEqual(self._picked(window), sorted([a, b, c]), "Maj + clic prend la plage")
        self.assertEqual(self.data.selectedAnnId, a)
        # Une ligne choisie se voit, sans être celle du poisson ouvert.
        theme = self.engine.singletonInstance("AquaMeasure", "Theme")
        self.assertEqual(self._row(window, b).property("color"), theme.property("accentSoft"))
        self.assertEqual(self._row(window, a).property("color"), theme.property("accentRow"))
        self._click(window, b)
        self.assertEqual(self._picked(window), [])
        self.assertEqual(self.data.selectedAnnId, b)

    def test_ctrl_c_copie_au_format_tableur(self):
        window = self._open()
        a, b, c = self._ids(window)
        self._click(window, a)
        self._click(window, c, Qt.ControlModifier)
        self._key(window, Qt.Key_C, Qt.ControlModifier)
        lines = self._copied()
        self.assertEqual(lines[0], REGISTRY_HEADS)
        self.assertEqual(len(lines), 3, lines)
        cells = [line.split("\t") for line in lines[1:]]
        self.assertTrue(all(len(row) == 6 for row in cells), cells)
        # Dans l'ordre affiché, avec le numéro et la longueur de la ligne.
        for ann_id, row in zip((a, c), cells):
            shown = self._row(window, ann_id)
            self.assertEqual(row[0], self._cell(shown, "denseRegistryNumber").property("text"))
            length = self._cell(shown, "denseRegistryLength").property("text")
            self.assertEqual(row[3], length.replace(" mm", ""), "nombre à la virgule, sans unité")
            self.assertEqual(row[5], self._cell(shown, "denseRegistryFramePill").property("text"))
        lengths = {row[3] for row in cells}
        self.assertTrue(lengths <= {"158,5", "121,0", "92,0"}, lengths)
        self.assertNotIn(".", "".join(lengths))

        # Rien de choisi, aucun poisson ouvert : tout le tableau.
        self._click(window, a)
        self._leave_fiche()
        self._key(window, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(len(self._copied()), 4)
        # Un poisson ouvert, rien d'autre : sa ligne.
        self._click(window, b)
        self._key(window, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(len(self._copied()), 2)
        # Ctrl + A choisit tout.
        self._key(window, Qt.Key_A, Qt.ControlModifier)
        self.assertEqual(self._picked(window), sorted([a, b, c]))
        self._key(window, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(len(self._copied()), 4)
        # Le poisson 1 porte des événements : ils sont écrits, sans tabulation.
        first = next(row for row in (line.split("\t") for line in self._copied()[1:])
                     if row[2] == "Acanthurus lineatus")
        self.assertRegex(first[4], r"\w+ \d+(, \w+.* \d+)*")

    # ── menu du clic droit ───────────────────────────────────────────────
    def test_clic_droit_copier_supprimer_aller_a_l_image(self):
        window = self._open()
        a, b, _c = self._ids(window)
        self._click(window, a)
        self._click(window, b, button=Qt.RightButton)
        menu = self._menu(window)
        self.assertTrue(menu.property("opened"))
        self.assertEqual(self.data.selectedAnnId, a, "le clic droit n'ouvre pas le poisson")
        self.assertEqual(self._picked(window), [b], "le menu vise la ligne cliquée")
        self.assertEqual(menu.property("count"), 3)
        self.assertEqual([window.findChild(QObject, name).property("text") for name in
                          ("registryMenuCopy", "registryMenuDelete", "registryMenuGoto")],
                         ["Copier", "Supprimer", "Aller à l'image"])
        copy = window.findChild(QObject, "registryMenuCopy")
        copy.triggered.emit()
        QTest.qWait(150)
        lines = self._copied()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[1].split("\t")[0],
                         self._cell(self._row(window, b), "denseRegistryNumber").property("text"))
        menu.close()
        QTest.qWait(200)
        self._click(window, b, button=Qt.RightButton)
        window.findChild(QObject, "registryMenuGoto").triggered.emit()
        QTest.qWait(200)
        self.assertEqual(self.data.selectedAnnId, b)
        menu.close()

        extra = self._add_fish(1600, 66.0)
        self.data.refreshRegistry()
        QTest.qWait(300)
        self._click(window, extra, button=Qt.RightButton)
        window.findChild(QObject, "registryMenuDelete").triggered.emit()
        QTest.qWait(300)
        self._menu(window).close()
        self.assertEqual(sorted(self._ids(window)), sorted(self.ann_ids))

    # ── largeur des colonnes ─────────────────────────────────────────────
    def test_largeur_tiree_a_la_poignee_et_retenue(self):
        window = self._open()
        head = self._head(window, "Espèce")
        own = head.width()
        cell = self._cell(self._rows(window)[0], "denseRegistryName").parentItem().parentItem()
        self._drag_handle(window, head, 60)
        self.assertAlmostEqual(head.width(), own + 60, delta=2)
        self.assertAlmostEqual(cell.width(), head.width(), delta=0.5, msg="les lignes suivent le titre")
        theme = self.engine.singletonInstance("AquaMeasure", "Theme")
        kept = self.settings.panelWidth(WIDTH_KEY, 0) - self.settings.panelSizeMin
        self.assertAlmostEqual(kept, head.width() / theme.property("uiScale"), delta=1)
        wide = head.width()
        window.close()
        self.app.processEvents()

        # Le registre rouvert retrouve la largeur.
        self._windows.clear()
        window = self._open()
        head = self._head(window, "Espèce")
        self.assertAlmostEqual(head.width(), wide, delta=1)
        # Double-clic sur la poignée : la colonne reprend sa largeur.
        x1, y1, x2_, y2 = _box(head)
        QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(x2_ - 2), round((y1 + y2) / 2)))
        QTest.qWait(200)
        self.assertEqual(self.settings.panelWidth(WIDTH_KEY, 0), 0)
        self.assertAlmostEqual(head.width(), own, delta=1)

        # Une colonne de chiffres s'élargit ; elle ne coupe jamais sa valeur.
        length = self._head(window, "Longueur")
        own_length = length.width()
        self._drag_handle(window, length, 60)
        self.assertGreater(length.width(), own_length + 5)
        self._drag_handle(window, length, -300)
        self.assertAlmostEqual(length.width(), own_length, delta=1)
        for text in _named(window, "denseRegistryLength"):
            self.assertFalse(text.property("truncated"), text.property("text"))
        self.settings.clearPanelWidth("measure.registryColumn.length")
        # Tirer une poignée ne trie pas.
        self.assertEqual(_named(window, "registre")[0].property("sortKey"), "")


class TableauBilanTest(_Clipboard, unittest.TestCase):
    setUpClass = classmethod(bilan.BilanLongueursDouteusesQmlTest.setUpClass.__func__)
    tearDownClass = classmethod(bilan.BilanLongueursDouteusesQmlTest.tearDownClass.__func__)
    _seed = classmethod(bilan.BilanLongueursDouteusesQmlTest._seed.__func__)
    _window = bilan.BilanLongueursDouteusesQmlTest._window
    _items = bilan.BilanLongueursDouteusesQmlTest._items

    def setUp(self):
        _Clipboard.setUp(self)
        bilan.BilanLongueursDouteusesQmlTest.setUp(self)
        self.window.requestActivate()
        QTest.qWaitForWindowActive(self.window, 2000)

    def _lengths(self):
        return [it.property("text").replace(" ", "") for it in self._items("fishLength")]

    def _point(self, item, fx=0.5):
        p = item.mapToScene(QPointF(item.width() * fx, item.height() / 2))
        return p.toPoint()

    def _head(self, label):
        return next(h for h in self._items("fishHead") if h.property("label") == label)

    def _click_head(self, label):
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, self._point(self._head(label), 0.3))
        QTest.qWait(150)

    def _marks(self):
        return {m.parentItem().parentItem().property("label"): m.property("name")
                for m in self._items("fishSortMark")}

    def test_titres_de_colonnes_et_tri_au_clic(self):
        heads = sorted(self._items("fishHead"), key=lambda h: h.mapToScene(QPointF(0, 0)).x())
        self.assertEqual([h.property("label") for h in heads],
                         ["N°", "Espèce", "Longueur", "Prise", "Événements"])
        for head in heads:
            label = next(t for t in bilan._tree(head) if t.property("text") == head.property("label"))
            self.assertFalse(label.property("truncated"), head.property("label"))
        # Chaque titre est au-dessus de sa colonne.
        row = self._items("fishRow")[0]
        length = next(t for t in bilan._tree(row) if t.objectName() == "fishLength")
        self.assertAlmostEqual(self._head("Longueur").mapToScene(QPointF(0, 0)).x(),
                               length.mapToScene(QPointF(0, 0)).x(), delta=0.5)

        start = self._lengths()
        self.assertEqual(start, ["554,1 mm", "590,3 mm", "92926,3 mm"])
        self.assertEqual(self._marks(), {})
        self._click_head("Longueur")
        self.assertEqual(self._lengths(), start)
        self.assertEqual(self._marks(), {"Longueur": "sortUp"})
        self._click_head("Longueur")
        self.assertEqual(self._lengths(), start[::-1])
        self.assertEqual(self._marks(), {"Longueur": "sortDown"})
        self._click_head("Longueur")
        self.assertEqual(self._lengths(), start)
        self.assertEqual(self._marks(), {})
        # Par espèce : Acanthurus avant Chromis, puis l'inverse.
        self._click_head("Espèce")
        self._click_head("Espèce")
        self.assertEqual(self._lengths()[-1], "554,1 mm")
        self.assertEqual(self._marks(), {"Espèce": "sortDown"})
        self.report.clearFilters()
        QTest.qWait(100)
        self.assertEqual(self.report.property("fishSortKey"), "")

    def test_lignes_choisies_et_copie_au_format_tableur(self):
        rows = self._items("fishRow")
        self.assertEqual(len(rows), 3)
        opened = []
        self.report.openFish.connect(opened.append)
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.ControlModifier, self._point(rows[0]))
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.ControlModifier, self._point(rows[2]))
        QTest.qWait(150)
        self.assertEqual(opened, [], "choisir une ligne n'ouvre pas le poisson")
        self.assertEqual([r.property("picked") for r in self._items("fishRow")], [True, False, True])
        QTest.keyClick(self.window, Qt.Key_C, Qt.ControlModifier)
        QTest.qWait(150)
        lines = self._copied()
        self.assertEqual(lines[0], "N°\tEspèce\tNom latin\tLongueur (mm)\tPrise\tTemps\tÉvénements")
        self.assertEqual([line.split("\t")[3] for line in lines[1:]], ["554,1", "92926,3"])
        self.assertEqual([line.split("\t")[2] for line in lines[1:]], [bilan.SPECIES[0], bilan.SPECIES[2]])
        self.assertTrue(all(len(line.split("\t")) == 7 for line in lines), lines)
        # Maj + clic : la plage ; Échap : plus rien de choisi ; puis tout se copie.
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.ShiftModifier, self._point(rows[1]))
        QTest.qWait(100)
        self.assertEqual([r.property("picked") for r in self._items("fishRow")], [False, True, True])
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(100)
        self.assertEqual([r.property("picked") for r in self._items("fishRow")], [False, False, False])
        QTest.keyClick(self.window, Qt.Key_C, Qt.ControlModifier)
        QTest.qWait(100)
        self.assertEqual(len(self._copied()), 4)
        # Clic droit : Copier, Aller à l'image.
        QTest.mouseClick(self.window, Qt.RightButton, Qt.NoModifier, self._point(rows[1]))
        QTest.qWait(200)
        menu = self.window.findChild(QObject, "fishRowMenu")
        self.assertTrue(menu.property("opened"))
        self.assertEqual(menu.property("count"), 2)
        self.assertEqual([self.window.findChild(QObject, name).property("text") for name in
                          ("fishMenuCopy", "fishMenuGoto")], ["Copier", "Aller à l'image"])
        self.window.findChild(QObject, "fishMenuGoto").triggered.emit()
        QTest.qWait(100)
        self.assertEqual(opened, [rows[1].property("annId")])
        menu.close()
        # Un clic simple ouvre toujours le poisson.
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, self._point(rows[0]))
        QTest.qWait(100)
        self.assertEqual(opened[-1], rows[0].property("annId"))

    def test_voir_ce_poisson_au_singulier(self):
        tips = sorted(o.property("text") for row in self._items("speciesRow")
                      for o in row.findChildren(QObject)
                      if "ToolTip" in o.metaObject().className()
                      and str(o.property("text") or "").startswith("Voir"))
        self.assertEqual(tips, ["Voir ce poisson", "Voir les 2 poissons"])


class UnSeulComportementTest(unittest.TestCase):
    """Le registre et le Bilan lisent les mêmes règles de tableau."""

    def test_les_deux_tableaux_passent_par_le_tableau_commun(self):
        for name in ("CompactRegistryPanel.qml", "SessionReport.qml"):
            source = (COMPONENTS / name).read_text(encoding="utf-8")
            self.assertEqual(source.count("TableBehavior {"), 1, name)
            self.assertIn("TableHeadCell {", source, name)
            # Ni tri, ni presse-papiers, ni largeur retenue hors de la règle.
            for own_rule in (".sort(", "toggleSort(key) {\n", "setPanelWidth", ".copy()", "sortDescending ?"):
                self.assertNotIn(own_rule, source.replace("\r\n", "\n"), f"{name} : {own_rule}")


if __name__ == "__main__":
    unittest.main()
