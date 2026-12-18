"""Lot T, équipe T6 : défauts relevés par le juge visuel à froid, hors Calibration.

Règles gardées
--------------
- Bulles : un bouton libellé n'a jamais de bulle qui redit son libellé
  (`Theme.tipFor`, lu par tous les boutons) ; les bulles prennent les couleurs
  de l'application.
- Nombres à virgule dans les champs à dixièmes (« 49,5 », plus « 49.5 »).
- Sessions : la liste se tire tant que la session garde sa largeur utile ;
  plafonnée, la session se centre.
- Machine : tuiles et blocs alignés à 1920 et 2560 px ; plus de barre colorée
  sur un seul côté ; plus de bloc technique du port.
- Synchronisation : le résumé du décalage tient sur une ligne quand il a la place.
- Préférences : « Enregistré » ne se pose sur aucun bouton ; retraits.
- Fishial : un seul bouton plein, plus de légende des couleurs.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from interface import test_video_layout_qml as vl  # isort: skip

from PySide6.QtCore import QObject, QRectF  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from interface import test_lot_t2 as t2  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
QML = APP_ROOT / "qml"
WIDE_SIZES = ((1920, 1080), (2560, 1440))

BUTTONS_QML = """
import QtQuick
import QtQuick.Controls
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    Item { visible: false; anchors.fill: parent; %s }
    Column {
        PrimaryButton { objectName: "repeats1"; text: "Mesurer"; tooltipText: "Mesurer la prise 1" }
        GhostButton { objectName: "repeats2"; text: "Importer…"; tooltipText: "Importer" }
        SessionBar.OutlineButton { objectName: "repeats3"; text: "Importer"; tooltipText: "Importer des vidéos : depuis le PC." }
        AppButton { id: repeats4; text: "Guide carte"; tooltipText: "Guide carte" }
        PrimaryButton { objectName: "says1"; text: "Relancer"; tooltipText: "Analyse la mire." }
        GhostButton { objectName: "says2"; text: "Ouvrir"; requires: false; disabledReason: "Ouvrir : rien à ouvrir." }
        SessionBar.OutlineButton { objectName: "says3"; icon: "close"; tooltipText: "Retirer la prise" }
        AppButton { id: says4; text: "Guide carte"; tooltipText: "Rappel des commandes." }
        AppSpinBox { id: tenths; objectName: "tenths"; from: 1; to: 10000; value: 495
                     textFromValue: tenthsText; valueFromText: tenthsValue }
    }
    property string appRepeats: repeats4.ToolTip.text
    property string appSays: says4.ToolTip.text
    property string shown: tenths.textFromValue(tenths.value, tenths.locale)
    property int comma: tenths.valueFromText("37,5", tenths.locale)
    property int dot: tenths.valueFromText("37.5", tenths.locale)
}
"""

DEVICE_QML = """
import QtQuick
import QtQuick.Controls
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    Item { visible: false; anchors.fill: parent; %s }
    ScrollView {
        id: deviceScroll
        anchors.fill: parent
        anchors.margins: Theme.spaceLg
        contentWidth: availableWidth
        DevicePage {
            width: Theme.fitWidth(deviceScroll.availableWidth, Theme.contentMaxWidth)
            x: Theme.centerX(deviceScroll.availableWidth, width)
        }
    }
}
"""

SETTINGS_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    Item { visible: false; anchors.fill: parent; %s }
    SettingsPage { anchors.fill: parent; anchors.margins: Theme.spaceXl }
}
"""


def scene_rect(item):
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


def source(*parts) -> str:
    return QML.joinpath(*parts).read_text(encoding="utf-8")


def own_sources():
    return [p for p in QML.rglob("*.qml") if "AquaMeasure" not in p.relative_to(QML).parts]


class VideoLayoutBase(unittest.TestCase):
    """Le montage de `VideoLayoutQmlTest` (vrais contrôleurs), sans ses tests."""

    report: dict = {}
    setUpClass = classmethod(vl.VideoLayoutQmlTest.setUpClass.__func__)
    tearDownClass = classmethod(vl.VideoLayoutQmlTest.tearDownClass.__func__)
    _window = vl.VideoLayoutQmlTest._window
    _eval = vl.VideoLayoutQmlTest._eval

    def setUp(self):
        self.warnings.clear()

    def open(self, template, width, height):
        """Fenêtre à l'échelle réelle : Main.qml écrit sa largeur dans Theme."""
        window = self._window(template, width, height)
        self.addCleanup(window.close)
        self._eval(window, f"Theme.windowWidth = {width}; true")
        self.addCleanup(self._eval, window, "Theme.windowWidth = 0; true")
        QTest.qWait(250)
        return window


class BullesEtNombresTest(VideoLayoutBase):
    def tip(self, window, name):
        button = window.findChild(QQuickItem, name)
        tips = [o for o in button.findChildren(QObject) if o.inherits("QQuickToolTip")]
        self.assertEqual(len(tips), 1, name)
        return str(tips[0].property("text"))

    def test_regle_une_bulle_ne_redit_jamais_le_libelle(self):
        window = self.open(BUTTONS_QML, 1366, 768)
        cases = (("Importer", "Importer des vidéos : depuis le PC.", ""),
                 ("Importer…", "importer", ""),
                 ("Mesurer", "Mesurer", ""),
                 ("Relancer", "Analyse la mire.", "Analyse la mire."),
                 ("", "Fermer les Préférences", "Fermer les Préférences"))
        for label, tip, expected in cases:
            script = "Theme.tipFor(%r, %r)" % (label, tip)
            self.assertEqual(self._eval(window, script.replace("'", '"')), expected, (label, tip))

    def test_boutons_libelles_aucune_bulle_egale_au_libelle(self):
        window = self.open(BUTTONS_QML, 1366, 768)
        for name in ("repeats1", "repeats2", "repeats3"):
            self.assertEqual(self.tip(window, name), "", name)
        self.assertEqual(window.property("appRepeats"), "")
        # Ce qui dit autre chose reste : explication, raison d'un bouton
        # grisé, nom d'un bouton sans libellé.
        self.assertEqual(self.tip(window, "says1"), "Analyse la mire.")
        self.assertEqual(self.tip(window, "says2"), "Ouvrir : rien à ouvrir.")
        self.assertEqual(self.tip(window, "says3"), "Retirer la prise")
        self.assertEqual(window.property("appSays"), "Rappel des commandes.")

    def test_tous_les_boutons_libelles_lisent_la_regle(self):
        for parts in (("components", "PrimaryButton.qml"), ("components", "GhostButton.qml"),
                      ("components", "AppButton.qml"), ("components", "SessionBar.qml")):
            self.assertIn("Theme.tipFor(", source(*parts), parts[-1])

    def test_aucune_bulle_ecrite_ne_redit_le_libelle_voisin(self):
        def plain(text):
            return re.sub("…$", "", text).strip().lower()

        repeats = []
        for path in own_sources():
            lines = path.read_text(encoding="utf-8").splitlines()
            for index, line in enumerate(lines):
                tip = re.match(r"(\s*)(tooltipText|ToolTip\.text): (.*)", line)
                if not tip:
                    continue
                tips = re.findall(r'qsTr\("([^"]*)"\)', tip.group(3))
                for other in lines[max(0, index - 14):index + 14]:
                    label = re.match(re.escape(tip.group(1)) + r"text: (.*)", other)
                    for word in re.findall(r'qsTr\("([^"]*)"\)', label.group(1)) if label else []:
                        repeats += [(path.name, index + 1, word) for t in tips
                                    if plain(word) and plain(t).startswith(plain(word))]
        self.assertEqual(repeats, [])

    def test_bulles_aux_couleurs_de_l_application(self):
        main = source("Main.qml")
        palette = main[main.index("    palette {"):main.index("font.family:", main.index("    palette {"))]
        self.assertIn("toolTipBase:     Theme.elevated", palette)
        self.assertIn("toolTipText:     Theme.text", palette)

    def test_dixiemes_a_la_virgule(self):
        window = self.open(BUTTONS_QML, 1366, 768)
        self.assertEqual(window.property("shown"), "49,5")
        self.assertEqual(window.property("comma"), 375)
        self.assertEqual(window.property("dot"), 375)
        box = window.findChild(QQuickItem, "tenths")
        shown = [str(i.property("text")) for i in box.childItems() if i.inherits("QQuickTextInput")]
        self.assertEqual(shown, ["49,5"])
        for name in ("CalibCharucoSettingsDialog.qml", "PrintCharucoDialog.qml"):
            text = source("components", name)
            self.assertEqual(text.count("textFromValue: tenthsText"), 2, name)
            self.assertFalse("toFixed(1)" in text, name)


class MachineTest(VideoLayoutBase):
    def test_tuiles_et_blocs_alignes_a_1920_et_2560(self):
        for width, height in WIDE_SIZES:
            window = self.open(DEVICE_QML, width, height)
            tiles = [i for i in vl.tree(window) if i.isVisible()
                     and i.metaObject().className().startswith("AppStatusCard")]
            cards = [i for i in vl.tree(window) if i.isVisible()
                     and i.metaObject().className().startswith("AppCard")]
            self.assertEqual(len(tiles), 3)
            self.assertGreaterEqual(len(cards), 3)
            left = min(scene_rect(t).left() for t in tiles)
            right = max(scene_rect(t).right() for t in tiles)
            for card in cards:
                self.assertAlmostEqual(scene_rect(card).left(), left, delta=1, msg=f"{width} px")
                self.assertAlmostEqual(scene_rect(card).right(), right, delta=1, msg=f"{width} px")
            window.close()

    def test_tuile_sans_barre_d_un_seul_cote_ni_bloc_technique(self):
        tile = source("components", "AppStatusCard.qml")
        self.assertFalse(re.search(r"anchors\.left: parent\.left\s+anchors\.top: parent\.top\s+"
                                   r"anchors\.bottom: parent\.bottom\s+width: \d", tile),
                         "barre colorée sur un seul côté")
        self.assertFalse("portDetailText" in source("pages", "DevicePage.qml"))
        window = self.open(DEVICE_QML, 1920, 1080)
        texts = [str(i.property("text")) for i in vl.tree(window) if i.inherits("QQuickText") and i.isVisible()]
        self.assertFalse([t for t in texts if "HWID" in t])


class SynchroTest(VideoLayoutBase):
    def test_resume_du_decalage_sur_une_ligne_a_1920_et_2560(self):
        self.controller.currentPage = 2
        sync = self.controller.sync()
        saved = (sync._left, sync._right, sync._step, sync._sync_offset, sync._saved_frames)

        def restore():
            sync._left, sync._right, sync._step, sync._sync_offset, sync._saved_frames = saved
            for signal in (sync.bothVideosSelectedChanged, sync.stepChanged, sync.syncOffsetChanged):
                signal.emit()

        self.addCleanup(restore)
        sync._left, sync._right = "g.mp4", "d.mp4"
        sync.bothVideosSelectedChanged.emit()
        sync._step = 2
        sync.stepChanged.emit()
        for width, height in WIDE_SIZES:
            for offset in range(0, 12):
                sync._sync_offset = offset
                sync._saved_frames = (2 + offset, 2 + 2 * offset)
                sync.syncOffsetChanged.emit()
                window = self.open(vl.SYNC_QML, width, height)
                summary = window.findChild(QQuickItem, "syncOffsetSummary")
                self.assertTrue(summary.isVisible())
                # À l'écran, la largeur du texte ne tombe pas sur un pixel
                # entier (355,22 px à 2560 px) : c'est ce qui renvoyait le
                # dernier chiffre à la ligne. Le rendu hors écran des tests
                # arrondit ; on lui rend des largeurs fractionnaires.
                font = QFont(summary.property("font"))
                font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.13)
                summary.setProperty("font", font)
                QTest.qWait(120)
                self.assertNotEqual(summary.implicitWidth(), round(summary.implicitWidth()))
                self.assertGreaterEqual(summary.width(), summary.implicitWidth(),
                                        f"{width} px : le résumé reçoit moins que sa largeur")
                self.assertEqual(summary.property("lineCount"), 1,
                                 f"{width} px : « {summary.property('text')} » sur deux lignes")
                window.close()


class PreferencesTest(VideoLayoutBase):
    def test_enregistre_ne_se_pose_sur_aucun_bouton(self):
        """La pastille « Enregistré » occupe le bas de la fenêtre : page
        défilée jusqu'en bas, aucun bouton n'est dessous."""
        for width, height in ((1366, 768), (1920, 1080)):
            self.controller.currentPage = 8
            window = self.open(SETTINGS_QML, width, height)
            scroll = window.findChild(QQuickItem, "settingsScroll")
            flick = [c for c in scroll.childItems() if c.inherits("QQuickFlickable")][0]
            flick.setProperty("contentY", max(0.0, flick.property("contentHeight") - flick.height()))
            QTest.qWait(120)
            room = float(self._eval(window, "Theme.briefNoticeRoom"))
            pill_top = height - room
            low = [(str(i.property("text")), round(scene_rect(i).bottom()))
                   for i in vl.tree(window)
                   if i.isVisible() and scroll.isAncestorOf(i) and i.height() > 0
                   and i.metaObject().className().split("_")[0] in ("GhostButton", "PrimaryButton", "AppButton")
                   and scene_rect(i).bottom() > pill_top + 0.5 and scene_rect(i).top() < height]
            self.assertEqual(low, [], f"{width} px")
            window.close()

    def test_la_pastille_tient_dans_la_place_reservee(self):
        host = source("components", "NoticeHost.qml")
        self.assertIn("y: parent ? parent.height - height - Theme.s6 : 0", host)
        self.assertIn("height: Math.max(48, mainRow.implicitHeight + Theme.s2 * 2)", host)
        window = self.open(SETTINGS_QML, 1366, 768)
        self.assertGreaterEqual(float(self._eval(window, "Theme.briefNoticeRoom")),
                                48 + float(self._eval(window, "Theme.s6")))

    def test_retraits(self):
        page = source("pages", "SettingsPage.qml")
        for retired in ("Recalculer les tailles", "Réglage enregistré dans", "Storage.configPath"):
            self.assertFalse(retired in page, retired)
        self.assertFalse("storageRowPath" in source("components", "StorageLocationRow.qml"))
        # « Ouvrir le dossier » reste le chemin vers chaque emplacement.
        self.assertIn("Storage.openPath(root.path)", source("components", "StorageLocationRow.qml"))


class FishialTest(unittest.TestCase):
    def test_un_seul_bouton_plein_et_plus_de_legende(self):
        tab = source("pages", "data", "FishialLibraryTab.qml")
        self.assertFalse("Rouge : seuil non atteint" in tab)
        row = tab[tab.index('objectName: "fishialProjectPromoteButton"'):]
        row = row[:row.index("onClicked:")]
        self.assertIn("quiet: true", row)


class SessionsTest(t2.IsolatedSettings, t2.SessionsQmlBase):
    def setUp(self):
        super().setUp()
        self.start_settings()
        self.settings = t2.SettingsController()
        self.engine.rootContext().setContextProperty("Settings", self.settings)

    def tearDown(self):
        super().tearDown()
        self.stop_settings()

    def page(self, width, height):
        window = self.create("SessionsPage { objectName: 'page'; anchors.fill: parent }", width, height)
        return window, window.findChild(QQuickItem, "page")

    def test_liste_tiree_la_session_garde_sa_largeur_utile(self):
        # Référence : la session à 1280 px, liste à sa largeur par défaut.
        window, page = self.page(1280, 712)
        useful = window.findChild(QQuickItem, "sessionDetail").width()
        window.close()
        self.settings.setPanelWidth("sessions", 1500)
        for width in (1280, 1366, 1920):
            window, page = self.page(width, 712)
            self.assertEqual(page.property("listWidth"), page.property("listMaxWidth"), width)
            detail = window.findChild(QQuickItem, "sessionDetail")
            self.assertGreaterEqual(detail.width(), useful - 1,
                                    f"{width} px : la session est écrasée par la liste")
            window.close()

    def test_session_plafonnee_centree_a_2560(self):
        window, page = self.page(2560, 1440)
        flick = window.findChild(QQuickItem, "sessionDetail")
        title = self.one(window, "sessionTitle")
        column = title
        while column.parentItem() is not flick.property("contentItem"):
            column = column.parentItem()
        left = column.x()
        right = flick.width() - column.x() - column.width()
        self.assertGreater(left, 100, "la session ne colle plus à gauche")
        self.assertAlmostEqual(left, right, delta=12)


if __name__ == "__main__":
    unittest.main()
