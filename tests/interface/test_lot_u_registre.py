"""Lot U, registre de Mesure (cadrage `33-lot-u-mesure.md`, équipe U-R).

Critère de fin : colonnes de la carte cible (N°, Espèce, Nom latin, Longueur,
Événements, Temps ; plus de colonne « Image » ni de couleur par espèce) ;
« Événements » jamais coupé (trois types puis « +2 », à la ligne si la colonne
manque) ; comptage « Visibles sur l'image − n + Valider » dans la barre du
registre ; un suivi ouvert ou en calcul (`Fish.followState`) rend le clic sur
une ligne inactif ; à la hauteur de la barre seule, rien ne se chevauche.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, Property, Qt, QUrl, Signal
from PySide6.QtQml import QQmlComponent, QQmlContext
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_dock_layout as dock  # noqa: E402
from src.models.registry_list_model import RegistryListModel  # noqa: E402

TAKE = "media-lot-u-registre"
COLUMNS = ["N°", "Espèce", "Nom latin", "Longueur", "Événements", "Temps"]
# Largeur du registre sous les vues à 1280, 1366, 1920 et 2560 (fiche à sa
# largeur par défaut), puis fiche tirée à sa borne haute à 1280.
REGISTRY_WIDTHS = ((1280, 1014), (1366, 1100), (1920, 1554), (2560, 2158), (1280, 754))

REGISTRY_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    CompactRegistryPanel { objectName: "registre"; anchors.fill: parent; dense: true }
}
"""

BITE = {"key": "bite", "label": "Bouchée", "scope": "instant"}
CLEAN = {"key": "clean", "label": "Nettoyage", "scope": "instant"}
GRAZE = {"key": "grazing", "label": "Broutage", "scope": "interval"}
PARADE = {"key": "parade", "label": "Parade nuptiale long", "scope": "interval"}
CHASE = {"key": "chase", "label": "Poursuite", "scope": "interval"}


def _ev(kind, count):
    return dict(kind, count=count)


def thirty_fish():
    """Trente poissons : noms longs, cinq types sur le premier, longueurs à
    cinq chiffres, non identifiés, non mesurés."""
    species = ["Acanthurus lineatus", "Chaetodon auriga", "Chlorurus sordidus", "Chromis viridis", "",
               "Zanclus cornutus", "Ctenochaetus striatus", "Acanthurus triostegus",
               "Acanthurus nigrofuscus", "Naso unicornis"]
    tallies = [
        [_ev(GRAZE, 1), _ev(BITE, 24), _ev(PARADE, 2), _ev(CLEAN, 4), _ev(CHASE, 1)],
        [],
        [_ev(BITE, 3), _ev(GRAZE, 1)],
        [],
        [_ev(BITE, 1), _ev(CLEAN, 1), _ev(PARADE, 1)],
        [_ev(BITE, 112), _ev(CLEAN, 14), _ev(PARADE, 12), _ev(GRAZE, 11)],
    ]
    rows = []
    for i in range(30):
        rows.append({
            "ann_id": f"u-{i:02d}", "created_at": f"2026-12-17T10:{i:02d}:00",
            "frame_index_abs": 2880 + i * 263, "media_id": TAKE,
            "measurement_mm": None if i % 11 == 10 else (92926.3 if i == 7 else 64.2 + i * 7.3),
            "species": species[i % len(species)],
            "event_tally": tallies[i % len(tallies)],
            "track_id": "7" if i == 3 else None,
        })
    return list(reversed(rows))   # lecture du registre : le plus récent en tête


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


class FakeFish(QObject):
    """Le contrat de l'équipe U-B : `followState` vaut « », « ouvert » ou « calcul »."""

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


class EvenementsDuModeleTest(unittest.TestCase):
    def _chips(self, row):
        model = RegistryListModel()
        model.set_rows([row])
        return model.data(model.index(0), model.EventChipsRole)

    def test_trois_types_instants_d_abord_puis_plus_n(self):
        chips = self._chips({"event_tally": [
            _ev(GRAZE, 1), _ev(BITE, 24), _ev(PARADE, 2), _ev(CLEAN, 4), _ev(CHASE, 1)]})
        self.assertEqual([c["text"] for c in chips], ["Bouchée 24", "Nettoyage 4", "Broutage 1", "+2"])
        self.assertEqual([c["kind"] for c in chips], ["instant", "instant", "suivi", "plus"])
        # « +2 » dit ce qu'il résume : rien n'est perdu, la bulle le donne.
        self.assertEqual(chips[-1]["detail"], "Parade nuptiale long 2 · Poursuite 1")

    def test_trois_types_tiennent_sans_plus(self):
        chips = self._chips({"event_tally": [_ev(GRAZE, 1), _ev(BITE, 3), _ev(CLEAN, 2)]})
        self.assertEqual([c["text"] for c in chips], ["Bouchée 3", "Nettoyage 2", "Broutage 1"])
        self.assertTrue(all(c["detail"] == "" for c in chips))

    def test_trajet_sans_type_dit_tant_qu_il_est_seul(self):
        # Donnée d'avant le lot U (§ 3 du cadrage) : un trajet nu reste lisible.
        self.assertEqual([(c["kind"], c["text"]) for c in self._chips({"track_id": "4", "event_tally": []})],
                         [("suivi", "Trajet 1")])
        self.assertEqual([c["text"] for c in self._chips(
            {"track_id": "4", "event_tally": [_ev(BITE, 2)]})], ["Bouchée 2", "Trajet 1"])
        # Un suivi typé porte déjà son trajet : il n'est pas dit deux fois.
        self.assertEqual([c["text"] for c in self._chips(
            {"track_id": "4", "event_tally": [_ev(GRAZE, 1)]})], ["Broutage 1"])
        self.assertEqual(self._chips({}), [])

    def test_le_role_est_expose_au_tableau(self):
        self.assertIn(b"eventChips", RegistryListModel().roleNames().values())


class RegistreLotUTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _eval = dock.MeasureDockLayoutTest._eval

    def setUp(self):
        self.warnings.clear()
        self.data = self.controller.data()
        self.data.clearSelection()

    def tearDown(self):
        self.data._registry.set_rows([])
        self.data.registryChanged.emit()
        self.data._frame_count_validated = False
        self.data.frameCountValidatedChanged.emit()
        self.app.processEvents()

    # ── outils ───────────────────────────────────────────────────────────
    def _open(self, width, height, window_width=None, fish=None):
        component = QQmlComponent(self.engine)
        component.setData((REGISTRY_QML % (width, height)).encode("utf-8"), QUrl("inline:lot-u-registre.qml"))
        while component.isLoading():
            QTest.qWait(10)
        context = None
        if fish is not None:
            context = QQmlContext(self.engine.rootContext())
            context.setContextProperty("Fish", fish)
        window = component.create(context) if context is not None else component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend(o for o in (component, context, fish, window) if o is not None)
        window.show()
        self._eval(window, f"Theme.windowWidth = {window_width or 0}; true")
        self.data._media_id = TAKE
        self.data.mediaIdChanged.emit()
        self.data._registry.set_rows(thirty_fish())
        self.data.registryChanged.emit()
        QTest.qWait(700)   # cascade d'entrée des lignes finie
        return window

    def _no_overlap(self, items, where):
        boxes = sorted((_box(it) for it in items), key=lambda b: b[0])
        for left, right in zip(boxes, boxes[1:]):
            self.assertLessEqual(left[2], right[0] + 0.5, f"{where} : chevauchement {left} / {right}")

    # ── colonnes ─────────────────────────────────────────────────────────
    def test_colonnes_de_la_carte_cible(self):
        for window_width, width in REGISTRY_WIDTHS:
            where = f"{window_width} ({width} px)"
            window = self._open(width, 420, window_width)
            head = _named(window, "denseRegistryColumns")[0]
            texts = [t for t in _tree(head) if t.isVisible() and t.property("text")]
            texts.sort(key=lambda t: _box(t)[0])
            self.assertEqual([t.property("text") for t in texts], COLUMNS, where)
            for text in texts:
                self.assertFalse(text.property("truncated"), f"{where} : en-tête « {text.property('text')} » coupé")
            self.assertFalse(_named(window, "denseRegistryFrame", visible=False), where)
            self.assertFalse(_named(window, "denseRegistrySwatch", visible=False), f"{where} : pastille d'espèce")
            rows = _named(window, "denseRegistryRow")
            self.assertGreaterEqual(len(rows), 5, where)
            for name in ("denseRegistryNumber", "denseRegistryLength", "denseRegistryFramePill"):
                for text in _named(window, name):
                    self.assertFalse(text.property("truncated"), f"{where} : « {text.property('text')} » coupé")
            self.assertIn("non mesuré", [t.property("text") for t in _named(window, "denseRegistryLength")], where)
            window.close()

    def test_ni_couleur_par_espece_ni_colonne_image_dans_le_tableau(self):
        source = (APP_ROOT / "qml" / "components" / "CompactRegistryPanel.qml").read_text(encoding="utf-8")
        table = source[source.index('objectName: "denseRegistryTable"'):]
        for gone in ("speciesTint", "headFrame", "colFrame", "modelData.color"):
            self.assertNotIn(gone, table, gone)
        self.assertNotIn("speciesTint", source)

    # ── la même icône partout (lot N, 18/12/2026) ────────────────────────
    def test_chaque_evenement_porte_la_pastille_de_son_type(self):
        """Le registre gardait des repères gris (un point, une barre) là où
        l'image, la fiche, la frise et le Bilan montrent la pastille du type."""
        from PySide6.QtGui import QColor

        window = self._open(1100, 420, 1366)
        self.data._registry.set_rows([{
            "ann_id": "n-1", "created_at": "2026-12-18T09:00:00", "frame_index_abs": 120,
            "media_id": TAKE, "measurement_mm": 158.5, "species": "Acanthurus lineatus",
            "event_tally": [
                dict(GRAZE, count=2, icon="graze", color="#22c55e"),
                dict(BITE, count=1, icon="bite", color="#f97316"),
                dict(CLEAN, count=4, symbol="★", color="#c084fc"),
                dict(CHASE, count=1, icon="bolt", color="#38bdf8"),
            ],
        }])
        self.data.registryChanged.emit()
        QTest.qWait(300)
        badges = sorted(_named(window, "denseRegistryBadge"), key=lambda b: _box(b)[0])
        marks = [(b.findChild(QQuickItem, "denseRegistryBadgeMark"),
                  b.findChild(QQuickItem, "denseRegistryBadgeText").property("text")) for b in badges]
        seen = [(text, mark.property("icon") or mark.property("picto"), QColor(mark.property("tint")).name())
                for mark, text in marks if mark.isVisible()]
        self.assertEqual(seen, [("Bouchée 1", "bite", "#f97316"), ("Nettoyage 4", "star", "#c084fc"),
                                ("Broutage 2", "graze", "#22c55e")])
        # « +1 » résume : il n'a pas de pastille.
        self.assertEqual([text for mark, text in marks if not mark.isVisible()], ["+1"])
        for mark, text in marks:
            if mark.isVisible():
                self.assertEqual((mark.width(), mark.height()),
                                 (self._eval(window, "Theme.s4"), self._eval(window, "Theme.s4")), text)
        source = (APP_ROOT / "qml" / "components" / "CompactRegistryPanel.qml").read_text(encoding="utf-8")
        chips = source[source.index("component EventChips"):source.index("component FishRow")]
        self.assertIn("EventSymbol {", chips)
        self.assertNotIn("Rectangle {", chips, "un repère peint à la main à la place de la pastille")
        window.close()

    def test_un_trajet_nu_porte_le_repere_de_la_piste(self):
        chips = RegistryListModel._event_chips({"track_id": "4", "event_tally": []})
        self.assertEqual([(c["text"], c["icon"], c["tint"]) for c in chips], [("Trajet 1", "suivi", "")])

    # ── événements jamais coupés ─────────────────────────────────────────
    def test_evenements_jamais_coupes(self):
        for window_width, width in REGISTRY_WIDTHS + ((1280, 560),):
            where = f"{window_width} ({width} px)"
            window = self._open(width, 900, window_width)
            cells = _named(window, "denseRegistryEvents")
            seen = 0
            for cell in cells:
                texts = [t for t in _tree(cell) if t.objectName() == "denseRegistryBadgeText"]
                self.assertLessEqual(len(texts), RegistryListModel.EVENT_CHIPS_SHOWN + 1, where)
                cx1, cy1, cx2, cy2 = _box(cell)
                for text in texts:
                    seen += 1
                    label = text.property("text")
                    self.assertFalse(text.property("truncated"), f"{where} : « {label} » coupé")
                    self.assertAlmostEqual(text.width(), text.property("implicitWidth"), delta=0.5,
                                           msg=f"{where} : « {label} » rétréci")
                    x1, y1, x2, y2 = _box(text)
                    self.assertGreaterEqual(x1, cx1 - 0.5, f"{where} : « {label} » sort à gauche")
                    self.assertLessEqual(x2, cx2 + 0.5, f"{where} : « {label} » sort à droite de sa colonne")
                    self.assertGreaterEqual(y1, cy1 - 0.5, f"{where} : « {label} » sort en haut de sa ligne")
                    self.assertLessEqual(y2, cy2 + 0.5, f"{where} : « {label} » sort en bas de sa ligne")
            self.assertGreaterEqual(seen, 8, where)
            shown = {t.property("text") for t in _named(window, "denseRegistryBadgeText")}
            self.assertIn("+2", shown, where)
            self.assertIn("Parade nuptiale long 12", shown, where)
            window.close()

    def test_une_ligne_garde_sa_hauteur_tant_que_ses_evenements_tiennent(self):
        window = self._open(1554, 900, 1920)
        row_h = self._eval(window, "Theme.measureRegistryRowH")
        heights = {round(r.height()) for r in _named(window, "denseRegistryRow")}
        self.assertEqual(heights, {row_h})
        window.close()

    # ── comptage dans la barre ───────────────────────────────────────────
    def test_comptage_dans_la_barre_du_registre(self):
        for window_width, width in REGISTRY_WIDTHS:
            where = f"{window_width} ({width} px)"
            window = self._open(width, 420, window_width)
            header = _named(window, "registryHeader")[0]
            hx1, hy1, hx2, hy2 = _box(header)
            button = _named(window, "validateFrameCountButton")[0]
            spin = _named(window, "measurementCountSpin")[0]
            label = _named(window, "frameCountLabel")[0]
            self.assertEqual(label.property("text"), "Visibles sur l'image", where)
            self.assertEqual(button.property("text"), "Valider", where)
            for item in (label, spin, button):
                x1, y1, x2, y2 = _box(item)
                self.assertGreaterEqual(y1, hy1 - 0.5, where)
                self.assertLessEqual(y2, hy2 + 0.5, where)
                self.assertLessEqual(x2, hx2 + 0.5, where)
            self._no_overlap([_named(window, "registryDrawerToggle")[0], _named(window, "registrySearchBox")[0],
                              label, spin, button], where)
            self.assertFalse(label.property("truncated"), where)
            before = button.width()
            self.data._frame_count_validated = True
            self.data.frameCountValidatedChanged.emit()
            QTest.qWait(40)
            self.assertEqual(button.property("text"), "✓ Validé", where)
            self.assertEqual(button.width(), before, f"{where} : le bouton ne bouge pas en changeant de mot")
            self.data._frame_count_validated = False
            self.data.frameCountValidatedChanged.emit()
            window.close()

    def test_barre_etroite_le_libelle_cede_sans_etre_coupe(self):
        window = self._open(560, 420)
        self.assertFalse(_named(window, "frameCountLabel"), "le libellé se retire, il n'est jamais coupé")
        button = _named(window, "validateFrameCountButton")[0]
        self._no_overlap([_named(window, "registryDrawerToggle")[0], _named(window, "registrySearchBox")[0],
                          _named(window, "measurementCountSpin")[0], button], "560 px")
        self.assertLessEqual(_box(button)[2], 560 + 0.5, "le bouton reste dans la barre")
        self.assertLessEqual(_box(_named(window, "denseRegistryColumns")[0])[2], 560 + 0.5,
                             "le tableau garde la largeur du registre")
        window.close()

    # ── suivi en cours ───────────────────────────────────────────────────
    def _click_first_row(self, window):
        row = min(_named(window, "denseRegistryRow"), key=lambda r: _box(r)[1])
        x1, y1, x2, y2 = _box(row)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPointF((x1 + x2) / 2, (y1 + y2) / 2).toPoint())
        QTest.qWait(80)
        return str(row.property("annId"))

    def test_suivi_ouvert_ou_en_calcul_le_clic_sur_une_ligne_est_inactif(self):
        fish = FakeFish()
        window = self._open(1100, 420, 1366, fish=fish)
        panel = _named(window, "registre")[0]
        for state in ("ouvert", "calcul"):
            fish.set_state(state)
            QTest.qWait(40)
            self.assertTrue(panel.property("followBusy"), state)
            before = self.data.selectedAnnId
            self._click_first_row(window)
            self.assertEqual(self.data.selectedAnnId, before, f"suivi « {state} » : la ligne ne répond pas")
        fish.set_state("")
        QTest.qWait(40)
        self.assertFalse(panel.property("followBusy"))
        # Contre-épreuve : sans suivi, le même clic mène bien au poisson.
        clicked = self._click_first_row(window)
        self.assertEqual(self.data.selectedAnnId, clicked)
        window.close()

    def test_le_registre_lit_followstate_du_vrai_controleur(self):
        # Contrat branché : `Fish.followState` du contrôleur réel décide,
        # sans repli vers l'ancien drapeau, et le registre s'ouvre sans erreur.
        source = (APP_ROOT / "qml" / "components" / "CompactRegistryPanel.qml").read_text(encoding="utf-8")
        self.assertIn("Fish.followState", source)
        self.assertNotIn("trackFollowActive", source)
        self.assertNotIn("followState !== undefined", source)
        window = self._open(1100, 420, 1366)
        panel = _named(window, "registre")[0]
        self.assertFalse(panel.property("followBusy"))
        fish = self.controller.fish()
        fish._graze_state = "marked"
        fish.grazingWorkflowChanged.emit()
        QTest.qWait(40)
        try:
            self.assertTrue(panel.property("followBusy"))
        finally:
            fish._graze_state = "idle"
            fish.grazingWorkflowChanged.emit()
        self.assertFalse([w for w in self.warnings if "CompactRegistryPanel" in w or "FrameAbundanceBar" in w],
                         self.warnings)
        window.close()

    # ── barre seule ──────────────────────────────────────────────────────
    def test_hauteur_de_la_barre_seule_sans_chevauchement(self):
        for window_width, width in REGISTRY_WIDTHS:
            for height in (44, None):
                window = self._open(width, 420, window_width)
                bar = self._eval(window, "Theme.measureDrawerHeadH")
                height = height or bar
                where = f"{window_width} ({width} × {height})"
                window.setHeight(height)
                QTest.qWait(120)
                panel = _named(window, "registre")[0]
                self.assertTrue(panel.property("barOnly"), where)
                self.assertFalse(_named(window, "denseRegistryTable"), f"{where} : tableau caché")
                self.assertFalse(_named(window, "denseRegistryRow"), where)
                label = _named(window, "frameCountLabel")[0]
                spin = _named(window, "measurementCountSpin")[0]
                button = _named(window, "validateFrameCountButton")[0]
                title = _named(window, "registryDrawerToggle")[0]
                for item in (title, label, spin, button):
                    x1, y1, x2, y2 = _box(item)
                    self.assertGreaterEqual(y1, -0.5, f"{where} : {item.objectName()} dépasse en haut")
                    self.assertLessEqual(y2, height + 0.5, f"{where} : {item.objectName()} dépasse en bas")
                    self.assertGreaterEqual(x1, -0.5, where)
                    self.assertLessEqual(x2, width + 0.5, where)
                self._no_overlap([title, label, spin, button], where)
                window.close()

    def test_la_barre_fait_la_hauteur_de_son_jeton(self):
        window = self._open(1100, 420, 1366)
        header = _named(window, "registryHeader")[0]
        self.assertEqual(header.height(), self._eval(window, "Theme.measureDrawerHeadH"))
        window.close()


if __name__ == "__main__":
    unittest.main()
