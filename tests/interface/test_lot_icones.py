"""Lot icônes (17/12/2026) : la pastille d'un type d'événement.

- une seule règle de rendu : `EventSymbol` ; aucun écran ne peint lui-même le
  caractère d'un type, et chaque pictogramme du catalogue a son dessin ;
- une base d'avant le lot (table `event_types` sans colonne `icon`) s'ouvre
  sans rien perdre : bouchée et broutage prennent leur pictogramme, un type
  ajouté garde la forme de son caractère, les exports gardent `symbol` ;
- la couleur et le pictogramme choisis sont retenus et relus par la fiche ;
- une image déposée est copiée dans le dossier de données, réduite et ronde ;
- sur l'image, la bouchée marquée est une pastille, plus un rond peint.
"""

from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from interface import test_jeu_broutage_export as jeu  # noqa: E402
from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
QML_DIR = APP_ROOT / "qml"
# Écrans qui montrent un type : image, pop de la bouchée, frise, registre,
# fiche, Bilan, Préférences et choix de l'apparence.
SCREENS = (
    "components/VideoOverlayCanvas.qml", "components/MeasureStereoView.qml",
    "components/EventMarkerStrip.qml", "components/CompactRegistryPanel.qml",
    "components/FishEventsPanel.qml", "components/SessionReport.qml",
    "components/BehaviorLookPopup.qml", "pages/SettingsPage.qml",
)


def _sources():
    for folder in ("components", "pages"):
        for path in sorted((QML_DIR / folder).glob("*.qml")):
            yield path, path.read_text(encoding="utf-8")


class RenduCommunTest(unittest.TestCase):
    def test_chaque_ecran_passe_par_event_symbol(self):
        for name in SCREENS:
            self.assertIn("EventSymbol {", (QML_DIR / name).read_text(encoding="utf-8"), name)

    def test_aucun_ecran_ne_peint_le_caractere_d_un_type(self):
        painted = re.compile(
            r"fillText\([^)\n]*[sS]ymbol"                      # peint dans un Canvas
            r"|text:\s*[\w.]*\b(symbol|typeSymbol|eventSymbol)\b"   # écrit dans un Text
        )
        for path, source in _sources():
            if path.name == "EventSymbol.qml":
                continue
            self.assertIsNone(painted.search(source), f"{path.name} dessine un type sans EventSymbol")

    def test_chaque_pictogramme_du_catalogue_a_son_dessin(self):
        from src.util import storage_config  # noqa: F401 - rend `src.annodb` importable
        from src.annodb.event_types import GLYPH_ICONS, ICON_BITE, ICON_DEFAULT, ICON_GRAZE, ICONS

        source = (QML_DIR / "components" / "EventSymbol.qml").read_text(encoding="utf-8")
        shapes = source[source.index("readonly property var shapes"):source.index("readonly property bool isImage")]
        drawn = set(re.findall(r'^\s*"(\w+)":', shapes, re.M))
        for name in list(ICONS) + list(GLYPH_ICONS.values()):
            self.assertIn(name, drawn, f"« {name} » n'a pas de dessin dans EventSymbol")
        for name in (ICON_BITE, ICON_GRAZE, ICON_DEFAULT):
            self.assertIn(name, ICONS)
        self.assertGreaterEqual(len(ICONS), 8)
        self.assertEqual(len(ICONS), len(set(ICONS)))
        # Les anciens caractères sont lus de la même façon des deux côtés.
        names = source[source.index("readonly property var glyphNames"):source.index("readonly property string _mini")]
        for glyph, name in GLYPH_ICONS.items():
            self.assertIn(f'"{glyph}": "{name}"', names)


class MigrationTest(unittest.TestCase):
    """Base d'avant le lot : `event_types` sans colonne `icon`."""

    def setUp(self):
        from src.util import storage_config  # noqa: F401
        from src.annodb import connection

        self.connection = connection
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "avant.db"
        self.old_env = os.environ.get("FISH_VISION_DB")
        os.environ["FISH_VISION_DB"] = str(self.db)
        self._reset()
        connection.init_db(self.db, seed=False)
        self._reset()
        with sqlite3.connect(self.db) as conn:
            conn.execute("ALTER TABLE event_types DROP COLUMN icon")
            conn.execute(
                "INSERT INTO event_types (id, key, label, color, symbol, scope, is_builtin, is_active, sort_order)"
                " VALUES ('t-raie', 'raie', 'Passage d''une raie', '#60c8ff', '★', 'instant', 0, 1, 7)")
            conn.commit()
            self.before = conn.execute(
                "SELECT id, key, label, color, symbol, shortcut, scope FROM event_types ORDER BY key").fetchall()

    def _reset(self):
        connection = self.connection
        if connection._engine is not None:
            connection._engine.dispose()
        connection._engine = None
        connection._SessionLocal = None
        connection._migrated_paths.clear()

    def tearDown(self):
        self._reset()
        if self.old_env is None:
            os.environ.pop("FISH_VISION_DB", None)
        else:
            os.environ["FISH_VISION_DB"] = self.old_env
        self.tmp.cleanup()

    def test_base_existante_migree_sans_perte(self):
        from src.annodb.event_types import ICON_BITE, ICON_GRAZE, list_event_types

        with sqlite3.connect(self.db) as conn:
            self.assertNotIn("icon", {r[1] for r in conn.execute("PRAGMA table_info(event_types)")})
        self.connection.ensure_schema(self.db)
        with sqlite3.connect(self.db) as conn:
            self.assertIn("icon", {r[1] for r in conn.execute("PRAGMA table_info(event_types)")})
            after = conn.execute(
                "SELECT id, key, label, color, symbol, shortcut, scope FROM event_types ORDER BY key").fetchall()
            # Rien n'est écrit dans la nouvelle colonne : le défaut se calcule.
            self.assertEqual({r[0] for r in conn.execute("SELECT icon FROM event_types")}, {None})
        self.assertEqual(after, self.before, "la migration a modifié un type existant")
        with self.connection.session_scope() as session:
            rows = {row["key"]: row for row in list_event_types(session)}
        self.assertEqual(rows["bite"]["icon"], ICON_BITE)
        self.assertEqual(rows["grazing"]["icon"], ICON_GRAZE)
        self.assertEqual(rows["raie"]["icon"], "star")
        # Les exports lisent `symbol` : il n'a pas bougé.
        self.assertEqual([rows[k]["symbol"] for k in ("bite", "grazing", "raie")], ["●", "◆", "★"])

    def test_pictogramme_ou_couleur_invalide_refuse(self):
        from src.annodb.event_types import update_event_type

        self.connection.ensure_schema(self.db)
        with self.connection.session_scope() as session:
            for bad in ({"icon": "licorne"}, {"icon": "image:../ailleurs.png"}, {"color": "vert"}):
                with self.assertRaises(ValueError, msg=str(bad)):
                    update_event_type(session, "t-raie", **bad)
            self.assertEqual(update_event_type(session, "t-raie", icon="eye", color="#2DD4BF").color, "#2dd4bf")


def _items(window, name):
    found = []

    def walk(item):
        if item.objectName() == name and item.isVisible():
            found.append(item)
        for child in item.childItems():
            walk(child)

    walk(window if isinstance(window, QQuickItem) else window.contentItem())
    return found


class ChoixRetenuTest(FingerprintBase):
    _window = jeu.GrazingChoiceQmlTest._window

    def setUp(self):
        super().setUp()
        import fish_annotate as fa

        self.fa = fa
        self.data = self.ctrl.data()
        self.data.loadEventTypes()
        self.raie = fa.create_behavior_type("Passage d'une raie", "instant", "◆")
        self.data.loadEventTypes()

    def _type(self, key):
        return next(row for row in self.fa.list_event_types(active_only=False) if row["key"] == key)

    def test_couleur_et_pictogramme_retenus_et_relus_par_la_fiche(self):
        from src.annodb.event_types import ICONS, PALETTE

        self.assertEqual(list(self.data.behaviorPalette), PALETTE)
        self.assertEqual(list(self.data.behaviorIcons), ICONS)
        self.assertEqual(self._type(self.raie["key"])["icon"], "diamond", "forme de l'ancien caractère")
        self.assertTrue(self.data.setBehaviorColor(self.raie["id"], PALETTE[3]))
        self.assertTrue(self.data.setBehaviorIcon(self.raie["id"], "eye"))
        kept = self._type(self.raie["key"])
        self.assertEqual((kept["color"], kept["icon"], kept["symbol"]), (PALETTE[3], "eye", "◆"))
        chip = next(row for row in self.data.pointEventTypes if row["key"] == self.raie["key"])
        self.assertEqual((chip["color"], chip["icon"]), (PALETTE[3], "eye"))
        # Couleur libre (nuancier) acceptée, valeur invalide refusée sans rien changer.
        self.assertTrue(self.data.setBehaviorColor(self.raie["id"], "#123abc"))
        self.assertFalse(self.data.setBehaviorColor(self.raie["id"], "bleu"))
        self.assertFalse(self.data.setBehaviorIcon(self.raie["id"], "licorne"))
        kept = self._type(self.raie["key"])
        self.assertEqual((kept["color"], kept["icon"]), ("#123abc", "eye"))

    def test_nouveau_type_cree_avec_un_pictogramme_du_catalogue(self):
        self.assertTrue(self.data.addBehaviorType("Fuite", "instant", "bolt"))
        row = next(r for r in self.fa.list_event_types() if r["label"] == "Fuite")
        self.assertEqual((row["icon"], row["symbol"]), ("bolt", "●"))

    def test_image_deposee_copiee_reduite_et_ronde(self):
        from src.annodb.event_types import ICON_IMAGE_SIZE, icons_dir

        source = self.root / "logo-raie.png"
        picture = QImage(600, 400, QImage.Format_ARGB32)
        picture.fill(QColor("#ff0000"))
        self.assertTrue(picture.save(str(source)))
        size_before = source.stat().st_size
        url = QUrl.fromLocalFile(str(source)).toString()
        self.assertTrue(self.data.importBehaviorIcon(self.raie["id"], url))
        kept = self._type(self.raie["key"])
        self.assertTrue(kept["iconToken"].startswith("image:"), kept["iconToken"])
        copied = icons_dir() / kept["iconToken"].split(":", 1)[1]
        self.assertTrue(copied.is_file())
        self.assertEqual(Path(QUrl(kept["icon"]).toLocalFile()).resolve(), copied.resolve())
        self.assertNotEqual(copied.parent.resolve(), source.parent.resolve())
        self.assertEqual(source.stat().st_size, size_before, "l'original est intact")
        small = QImage(str(copied))
        self.assertEqual((small.width(), small.height()), (ICON_IMAGE_SIZE, ICON_IMAGE_SIZE))
        self.assertEqual(small.pixelColor(ICON_IMAGE_SIZE // 2, ICON_IMAGE_SIZE // 2).red(), 255)
        self.assertEqual(small.pixelColor(0, 0).alpha(), 0, "découpe ronde : le coin est transparent")
        # Un fichier qui n'est pas une image : refusé, l'image retenue reste.
        bad = self.root / "notes.png"
        bad.write_text("pas une image", encoding="utf-8")
        self.assertFalse(self.data.importBehaviorIcon(self.raie["id"], str(bad)))
        self.assertEqual(self._type(self.raie["key"])["iconToken"], kept["iconToken"])
        # Image disparue du disque : la pastille retombe sur le pictogramme par défaut.
        copied.unlink()
        self.assertEqual(self._type(self.raie["key"])["icon"], self.data.behaviorDefaultIcon)

    def test_preferences_un_clic_sur_la_pastille_ouvre_couleur_et_pictogramme(self):
        from src.annodb.event_types import ICONS, PALETTE

        window = self._window(
            "import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
            "Window { width: 1366; height: 800; color: Theme.bg\n"
            "    SettingsPage { anchors.fill: parent; anchors.margins: Theme.spaceXl } }")
        self._engine.rootContext().setContextProperty("Pecks", self.ctrl.pecks())
        QTest.qWait(150)
        pastilles = _items(window, "behaviorLookPastille")
        self.assertEqual(len(pastilles), len(self.fa.list_event_types(active_only=False)))
        by_icon = {it.property("icon"): it for it in pastilles}
        self.assertIn("bite", by_icon)
        self.assertIn("graze", by_icon)
        from PySide6.QtCore import QPointF, Qt as QtNS

        def click(item):
            p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
            QTest.mouseClick(window, QtNS.LeftButton, QtNS.NoModifier, p)
            QTest.qWait(250)

        # La section est sous le premier écran : on l'amène, puis un clic.
        scroll = window.findChild(QObject, "settingsScroll").property("contentItem")
        target = by_icon["diamond"]
        scroll.setProperty("contentY", max(0.0, target.mapToItem(scroll, QPointF(0, 0)).y() - 300))
        QTest.qWait(200)
        popup = window.findChild(QObject, "behaviorLookPopup")
        self.assertFalse(popup.property("opened"))
        click(target)
        self.assertTrue(popup.property("opened"), "un clic sur la pastille ouvre le choix")
        overlay = popup.property("contentItem")
        colors = _items(overlay, "behaviorColorTile")
        icons = _items(overlay, "behaviorIconTile")
        self.assertEqual(len(colors), len(PALETTE))
        self.assertEqual(len(icons), len(ICONS))
        self.assertEqual(len(_items(overlay, "behaviorColorFree")), 1)
        self.assertEqual(len(_items(overlay, "behaviorImageTile")), 1)
        # Un clic sur une case : écrit aussitôt, la pastille de la ligne suit.
        click(next(it for it in icons if it.property("modelData") == "heart"))
        click(next(it for it in colors if it.property("modelData") == PALETTE[4]))
        kept = self._type(self.raie["key"])
        self.assertEqual((kept["icon"], kept["color"]), ("heart", PALETTE[4]))
        shown = {it.property("icon") for it in _items(window, "behaviorLookPastille")}
        self.assertIn("heart", shown)
        window.close()


class PastilleSurImageTest(FingerprintBase):
    _window = jeu.GrazingChoiceQmlTest._window

    QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 800; height: 600; color: "#1c8f9a"
    VideoOverlayCanvas {
        objectName: "toile"; anchors.fill: parent; isLeft: true
        frameWidth: 800; frameHeight: 600
        peckBox: ({ "valid": true, "x1": 300, "y1": 200, "x2": 460, "y2": 290 })
        peckColor: "#f59e0b"; peckIcon: "bite"
        boxes: [{ "x1": 60, "y1": 60, "x2": 160, "y2": 120, "trackId": 1,
                  "behaviorBadges": [{ "key": "raie", "icon": "eye", "symbol": "◆", "color": "#60c8ff" }] }]
    }
}
"""

    def test_bouchee_marquee_en_pastille_avec_rebond(self):
        window = self._window(self.QML)
        QTest.qWait(200)
        canvas = window.findChild(QObject, "toile")
        self.assertEqual(_items(window, "peckMarkPastille"), [],
                         "pas de pastille tant que l'image n'est pas marquée")
        canvas.setProperty("peckMarked", True)
        QTest.qWait(40)
        pastilles = _items(window, "peckMarkPastille")
        self.assertEqual(len(pastilles), 1)
        pastille = pastilles[0]
        self.assertLess(pastille.property("scale"), 1.0, "la pastille apparaît par un rebond")
        QTest.qWait(400)
        self.assertAlmostEqual(pastille.property("scale"), 1.0, places=3)
        self.assertEqual((pastille.property("icon"), QColor(pastille.property("tint")).name()), ("bite", "#f59e0b"))
        # À cheval sur le coin haut droit du poisson.
        self.assertAlmostEqual(pastille.x() + pastille.width() / 2, 460, delta=1.5)
        self.assertAlmostEqual(pastille.y() + pastille.height() / 2, 200, delta=1.5)
        canvas.setProperty("peckMarked", False)
        QTest.qWait(60)
        self.assertEqual(_items(window, "peckMarkPastille"), [])
        # Poisson sans piste : l'instant de la fiche se pose au coin de son cadre.
        canvas.setProperty("peckBox", None)
        canvas.setProperty("focusBox", {"valid": True, "x1": 500, "y1": 300, "x2": 640, "y2": 380,
                                        "annId": "a", "label": "", "frame": 0})
        canvas.setProperty("instantMarks", [{"icon": "bolt", "symbol": "●", "color": "#c084fc", "scope": "instant"}])
        QTest.qWait(300)
        pastilles = _items(window, "peckMarkPastille")
        self.assertEqual([(p.property("icon"), QColor(p.property("tint")).name()) for p in pastilles],
                         [("bolt", "#c084fc")])
        # Le nom du poisson passe sur ce coin : la pastille se range au bout
        # de l'étiquette, sans la couvrir.
        mark = pastilles[0]
        labels = canvas.property("paintedLabels")
        labels = labels.toVariant() if hasattr(labels, "toVariant") else labels
        self.assertTrue(labels, "le poisson ouvert porte son étiquette")
        for r in labels:
            apart = (mark.x() >= r["x"] + r["w"] or mark.x() + mark.width() <= r["x"]
                     or mark.y() >= r["y"] + r["h"] or mark.y() + mark.height() <= r["y"])
            self.assertTrue(apart, f"la pastille couvre l'étiquette « {r['text']} »")
        self.assertLess(abs(mark.y() + mark.height() / 2 - 300), 40, "elle reste à hauteur du haut du cadre")
        canvas.setProperty("instantMarks", [])
        QTest.qWait(60)
        self.assertEqual(_items(window, "peckMarkPastille"), [])
        # Le comportement porté par un cadre est une pastille, pas un rond peint.
        badges = _items(window, "behaviorBadgeMark")
        self.assertEqual([(b.property("icon"), QColor(b.property("tint")).name()) for b in badges],
                         [("eye", "#60c8ff")])
        window.close()


if __name__ == "__main__":
    unittest.main()
