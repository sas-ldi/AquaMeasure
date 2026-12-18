"""Lisibilité du 29/11, hors Mesure : bilan, sessions et données se lisent en entier.

Recette de bout en bout du 29/11 (captures 01g, 04a, 05a, 06b, 06d) :

- aucun chiffre coupé : durée d'une prise, longueur médiane, « min - max »
  d'une espèce, en-tête « Taille (mm) » du registre de Données ;
- les bornes de l'histogramme des longueurs ne se chevauchent pas ;
- un texte qui peut déborder passe sur deux lignes ou garde une infobulle :
  nom de session, nom d'espèce, nom d'événement, listes de filtres ;
- mêmes couleurs qu'en Mesure : `Theme.speciesTint(nom latin)` partout où
  une espèce a une pastille ;
- mêmes mots : « Non identifié » (à identifier plus tard) et « Non
  identifiable » (NA choisi), jamais « Sans espèce validée » ;
- la carte d'une session dit ses événements quand elle en a.

Données denses, police réelle de l'application (IBM Plex, livrée), aux
largeurs 1366, 1920 et 2560 (échelle de `Theme.windowWidth`).
"""

from __future__ import annotations

import json
import unittest

from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QMetaObject, QPointF
from PySide6.QtGui import QFont, QFontMetricsF
from PySide6.QtQml import QQmlExpression
from PySide6.QtTest import QTest

import main as app_main
# Modules importés entiers : leurs classes de test ne sont pas rejouées ici.
from interface import test_lisibilite_2026_11 as lisibilite
from interface import test_sessions_ui_qml as ui

APP_ROOT = ui.APP_ROOT
tree = ui.tree

LATIN = ("Plectorhinchus vittatus", "Chromis atripectoralis", "Pseudanthias squamipinnis")


def _fish(i, taxon, common, latin, length):
    return {"ann_id": f"a{i}", "taxon_id": taxon, "common_name": common, "scientific_name": latin,
            "species_label": (common or latin) if taxon else "Sans espèce validée",
            "take_index": i % 3, "take_label": f"Prise {i % 3 + 1}", "time_text": "12:40",
            "length_mm": length, "measured": length is not None,
            "has_events": i % 2 == 0, "events_text": "Bouchée × 3" if i % 2 == 0 else "",
            "event_keys": ["bite"] if i % 2 == 0 else [], "color": "#4ade80",
            "event_color": "#fb7185", "thumbUrl": "", "track_id": ""}


def dense_report():
    """Noms longs, longueurs à 4 et 5 chiffres, un groupe sans espèce."""
    fish = [
        _fish(0, "t1", "Indian Ocean oriental sweetlips", LATIN[0], 12873.4),
        _fish(1, "t1", "Indian Ocean oriental sweetlips", LATIN[0], 166.0),
        _fish(2, "t2", "Black-axil chromis", LATIN[1], 92926.0),
        _fish(3, "t3", "", LATIN[2], 1447.0),
        _fish(4, "", "", "", 1605.0),
        _fish(5, "", "", "", None),
    ]
    species = [
        {"taxon_id": "t1", "label": "Indian Ocean oriental sweetlips", "scientific_name": LATIN[0],
         "count": 2, "share": 1.0, "mean_length_mm": 6519.7, "min_length_mm": 166.0,
         "max_length_mm": 12873.4, "event_count": 1299, "color": "#f472b6", "validated": True},
        {"taxon_id": "t2", "label": "Black-axil chromis", "scientific_name": LATIN[1],
         "count": 1, "share": 0.5, "mean_length_mm": 92926.0, "min_length_mm": 92926.0,
         "max_length_mm": 92926.0, "event_count": 2, "color": "#60a5fa", "validated": True},
        {"taxon_id": "t3", "label": LATIN[2], "scientific_name": LATIN[2], "count": 1,
         "share": 0.5, "mean_length_mm": 1447.0, "min_length_mm": 1447.0,
         "max_length_mm": 1447.0, "event_count": 0, "color": "#facc15", "validated": True},
        {"taxon_id": "", "label": "Sans espèce validée", "scientific_name": "", "count": 2,
         "share": 1.0, "mean_length_mm": 1605.0, "min_length_mm": 1605.0,
         "max_length_mm": 1605.0, "event_count": 0, "color": "#7e909e", "validated": False},
    ]
    bins = [{"start": s, "end": s + 200, "count": 1 if s in (0, 1400, 12800, 92800) else 0}
            for s in range(0, 93000, 200)]
    return {
        "fish_count": 6, "species_count": 3, "measured_count": 5, "median_length_mm": 12873.4,
        "event_count": 1301, "measured_take_count": 3, "take_count": 3,
        "fish": fish, "species": species,
        "event_types": [
            {"key": "chase", "label": "Poursuite d'un congénère territorial au-dessus du récif",
             "count": 1128, "color": "#60c8ff", "duration_s": 3725.0, "custom": True},
            {"key": "bite", "label": "Bouchée", "count": 3, "color": "#fb7185",
             "duration_s": 0, "custom": False}],
        "takes": [{"label": f"Prise {i + 1}", "measured": True, "fish_count": 2,
                   "event_count": 400 + i} for i in range(3)],
        "histogram": {"bin_mm": 200, "bins": bins, "max_count": 1},
    }


class LisibiliteEcransTest(unittest.TestCase):
    # Le banc des écrans de session, sans reprendre ses propres tests.
    setUp_base = ui.SessionsUiQmlTest.setUp
    tearDown = ui.SessionsUiQmlTest.tearDown
    create = ui.SessionsUiQmlTest.create
    one = ui.SessionsUiQmlTest.one

    @classmethod
    def setUpClass(cls):
        ui.SessionsUiQmlTest.setUpClass.__func__(cls)
        # La police livrée avec l'application : les coupures en dépendent
        # (« 13 min 3… » n'apparaissait qu'avec IBM Plex).
        app_main._load_bundled_fonts(APP_ROOT / "resources" / "fonts")
        cls.sans = app_main._pick_font_family(["IBM Plex Sans", "Segoe UI"], "Segoe UI")
        cls.mono = app_main._pick_font_family(["IBM Plex Mono", "Consolas"], "Consolas")

    def setUp(self):
        self.setUp_base()
        # Gardés vivants par le test : un contexte sans référence est ramassé.
        self.storage = lisibilite.FakeStorage("D:/Terrain/AquaMeasure-donnees")
        self.detectors = lisibilite.FakeDetectors()
        self.fish = lisibilite.FakeFish()
        ctx = self.engine.rootContext()
        for name, value in (("AppSansFont", self.sans), ("AppMonoFont", self.mono),
                            ("Storage", self.storage), ("Detectors", self.detectors),
                            ("Fish", self.fish)):
            ctx.setContextProperty(name, value)

    # ── outils ───────────────────────────────────────────────────────────

    def at_width(self, body, width, height=900):
        """Fenêtre à cette largeur, avec l'échelle que Main.qml donnerait."""
        return self.create("Component.onCompleted: Theme.windowWidth = %d\n%s" % (width, body),
                           width, height)

    def report_window(self, width):
        # Le bilan a la largeur qu'il a dans la page Sessions : la fenêtre
        # moins la liste des sessions (`listWidth`) et les marges.
        roomy = width >= 2200
        list_width = round(max(320, min(460 if roomy else 400, width * 0.22)))
        report_width = width - list_width - 4 * 24
        body = ("Flickable { anchors.fill: parent; contentHeight: rep.implicitHeight\n"
                "  SessionReport { id: rep; objectName: \"rep\"; width: %d; report: (%s) } }"
                % (report_width, json.dumps(dense_report())))
        window = self.at_width(body, width)
        QTest.qWait(200)
        return window

    def named(self, window, name):
        """Éléments visibles de ce nom, de haut en bas."""
        found = [o for o in tree(window) if o.objectName() == name and o.isVisible()]
        return sorted(found, key=lambda o: o.mapToScene(QPointF(0, 0)).y())

    def assert_whole(self, item, what):
        """Le texte tient dans sa boîte : ni « … », ni débordement."""
        self.assertFalse(item.property("truncated"), f"{what} coupé : {item.property('text')!r}")
        self.assertLessEqual(item.property("contentWidth"), item.width() + 0.5,
                             f"{what} déborde : {item.property('text')!r}")

    def theme(self, window, expression):
        """Valeur de `Theme.<expression>`, lue dans le même moteur."""
        anchor = window.contentItem().childItems()[0]
        expr = QQmlExpression(self.engine.contextForObject(anchor), anchor, "Theme." + expression)
        value, failed = expr.evaluate()
        self.assertFalse(failed, expression)
        return value

    def tint(self, window, name):
        """Couleur de `Theme.speciesTint(name)`, en #rrggbb."""
        value = self.theme(window, "speciesTint(%s).toString()" % json.dumps(name))
        return str(value)

    # ── Bilan ────────────────────────────────────────────────────────────

    def test_bilan_aucun_chiffre_coupe_aux_trois_largeurs(self):
        for width in (1366, 1920, 2560):
            with self.subTest(width=width):
                window = self.report_window(width)
                tiles = self.named(window, "tileValue")
                # Lot R : plus de tuiles « mesurés » ni « prises mesurées ».
                self.assertEqual(len(tiles), 4)
                for tile in tiles:
                    self.assertLessEqual(tile.property("contentWidth"), tile.width() + 0.5,
                                         f"tuile coupée : {tile.property('text')}")
                ranges = self.named(window, "speciesRange")
                self.assertEqual(len(ranges), 4)
                for cell in ranges:
                    self.assert_whole(cell, "min - max")
                for cell in self.named(window, "fishLength"):
                    self.assertLessEqual(cell.property("contentWidth"), cell.width() + 0.5,
                                         f"longueur coupée : {cell.property('text')}")
                for name in self.named(window, "speciesName"):
                    self.assert_whole(name, "nom d'espèce")
                # Un nom d'événement passe sur deux lignes ; au-delà, « … » et
                # le nom entier au survol de sa ligne.
                for row in self.named(window, "eventTypeRow"):
                    name = [c for c in tree(window) if c.objectName() == "eventTypeName"
                            and c.parentItem().parentItem() == row][0]
                    self.assertLessEqual(name.property("lineCount"), 2)
                    if name.property("truncated"):
                        self.assertTrue(row.property("tipText"), "nom coupé sans infobulle")
                        self.assertIn(row.property("tipText")[:30], "Poursuite d'un congénère territorial au-dessus du récif")
                window.close()

    def test_bilan_filtres_lisibles_en_entier(self):
        window = self.report_window(1366)
        for name in ("fishTakeFilter", "fishSpeciesFilter", "fishEventFilter", "fishMeasureFilter"):
            combo = self.one(window, name)
            field = combo.property("contentItem")
            self.assertLessEqual(field.property("contentWidth"), field.width() + 0.5,
                                 f"{name} rogné : {field.property('text')!r}")

    def test_histogramme_bornes_sans_chevauchement(self):
        for width in (1366, 1920, 2560):
            with self.subTest(width=width):
                window = self.report_window(width)
                hist = self.one(window, "lengthHistogram")
                every = hist.property("labelEvery")
                bar = hist.property("barW")
                gap = hist.property("labelGap")
                # La mesure de l'étiquette la plus large est juste : celle de
                # « 92800 » dans la police et la taille du dessin.
                font = QFont(self.sans)
                font.setPixelSize(int(self.theme(window, "fzXs")))
                real = QFontMetricsF(font).horizontalAdvance("92800")
                self.assertGreaterEqual(hist.property("labelWidest") + 0.5, real)
                # Deux étiquettes voisines sont séparées d'au moins la plus
                # large étiquette et de l'écart.
                self.assertGreaterEqual(every * bar + 0.5, real + gap, (every, bar))
                window.close()

    def test_bilan_memes_mots_et_memes_couleurs_que_mesure(self):
        window = self.report_window(1920)
        names = [n.property("text") for n in self.named(window, "speciesName")]
        self.assertIn("Non identifié", names)
        texts = [o.property("text") for o in tree(window) if o.isVisible() and o.property("text")]
        self.assertFalse([t for t in texts if "Sans espèce validée" in str(t)])
        fish_names = [n.property("text") for n in self.named(window, "fishName")]
        self.assertEqual(fish_names.count("Non identifié"), 2)
        dots = self.named(window, "speciesDot")
        self.assertEqual(len(dots), 4)
        want = [self.tint(window, LATIN[0]), self.tint(window, LATIN[1]),
                self.tint(window, LATIN[2]), self.tint(window, "")]
        self.assertEqual([d.property("color").name() for d in dots], want)
        # Le rapport porte sa propre couleur (#f472b6…) : elle n'est plus lue.
        self.assertNotEqual(dots[0].property("color").name(), "#f472b6")
        # La recherche trouve les poissons sans espèce par leur mot affiché.
        rep = self.one(window, "rep")
        rep.setProperty("search", "non identifie")
        QTest.qWait(100)
        self.assertEqual(len(rep.property("filteredFish").toVariant()), 2)

    # ── Sessions ─────────────────────────────────────────────────────────

    def sessions_page(self, width):
        rows = self.sessions._model.rows()
        rows[0]["name"] = "Récif Nord - matin, transect profond devant la passe de Toliara"
        rows[0]["eventCount"] = 1145
        self.sessions._model.set_rows(rows)
        takes = self.sessions._details["s-recif"]["takes"]
        for take, text in zip(takes, ("59 min 58 s", "13 min 30 s", "1 h 02 min")):
            take["durationText"] = text
        self.sessions.selectSession(0)
        window = self.at_width("SessionsPage { anchors.fill: parent }", width, 1000)
        QTest.qWait(600)
        return window

    def test_sessions_duree_des_prises_jamais_coupee(self):
        for width in (1366, 1920, 2560):
            with self.subTest(width=width):
                window = self.sessions_page(width)
                rows = self.named(window, "takeRow")
                self.assertGreaterEqual(len(rows), 3)
                durations = [t for t in tree(window) if t.isVisible()
                             and str(t.property("text") or "") in ("59 min 58 s", "13 min 30 s", "1 h 02 min")]
                self.assertGreaterEqual(len(durations), 3)
                for cell in durations:
                    self.assert_whole(cell, "durée")
                window.close()

    def test_carte_de_session_nom_sur_deux_lignes_et_evenements(self):
        window = self.sessions_page(1366)
        names = self.named(window, "sessionCardName")
        long_name = [n for n in names if n.property("text").startswith("Récif Nord")][0]
        self.assertEqual(long_name.property("lineCount"), 2, "le nom passe sur deux lignes")
        counters = [c.property("text") for c in self.named(window, "sessionCardCounter")]
        # Lot R : l'état de la session tient dans son badge ; la carte ne
        # garde que ses événements, quand il y en a.
        self.assertIn("1145 événements", counters)
        self.assertFalse([c for c in counters if "prises mesurées" in c or "0 événement" in c])
        title = self.one(window, "sessionTitle")
        self.assertLessEqual(title.property("lineCount"), 2)

    # ── Données ──────────────────────────────────────────────────────────

    def test_donnees_en_tete_taille_et_mots_de_l_espece(self):
        # Lot S : le second registre de Données est retiré avec sa ligne de
        # tableau ; le registre de Mesure est le seul, et dit les mêmes mots.
        from pathlib import Path
        root = Path(__file__).resolve().parents[2] / "src" / "interface" / "qml"
        self.assertFalse((root / "components" / "DataTableRow.qml").exists())
        self.assertFalse((root / "pages" / "data" / "DataRegistryTab.qml").exists())
        registry = (root / "components" / "CompactRegistryPanel.qml").read_text(encoding="utf-8")
        self.assertIn('toLocaleString(Qt.locale("fr_FR"), "f", 1)', registry)

    def test_registre_de_donnees_dit_non_identifie_et_non_identifiable(self):
        # Lot S : mêmes mots, dans le seul registre qui reste (Mesure).
        from pathlib import Path
        root = Path(__file__).resolve().parents[2] / "src" / "interface" / "qml"
        registry = (root / "components" / "CompactRegistryPanel.qml").read_text(encoding="utf-8")
        self.assertIn("Theme.unidentifiableLabel", registry)
        self.assertIn("Theme.unidentifiedLabel", registry)
        theme = (root / "style" / "Theme.qml").read_text(encoding="utf-8")
        self.assertIn('unidentifiedLabel: qsTr("Non identifié")', theme)
        self.assertIn('unidentifiableLabel: qsTr("Non identifiable")', theme)


if __name__ == "__main__":
    unittest.main()
