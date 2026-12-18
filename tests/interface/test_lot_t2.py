"""Lot T, équipe T2 : enregistrement, tailles, écran.

Ce que les tests gardent
------------------------
- R-ENREG : un réglage écrit sur le disque le dit par un seul signal
  (`Settings.saved`), une fois par rafale de changements ; rien au démarrage,
  rien sans changement, rien si l'écriture échoue ; les autres contrôleurs
  passent par `notices.report_saved()`. À l'écran, « Enregistré » est bref,
  étroit, ne déplace pas la page et ne remplace jamais une attention.
- E5 et préréglages : l'écartement ne fait plus passer en « Personnalisé » ;
  deux préréglages, « Rapide » par défaut et « Complet » ; les anciens noms
  enregistrés se relisent ; la durée annoncée suit la mesure de Madagascar.
- R-TAILLE : la largeur d'un panneau tirée à la main est relue au lancement
  suivant ; fichier absent ou abîmé, valeur absurde : largeur par défaut.
  La coque à panneau et la liste de Sessions s'en servent.
- R-ÉCRAN : fenêtres en proportion, bornées ; pages centrées ; à 1280 px un
  nom de fichier ne déborde plus de sa colonne dans Sessions.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, Qt, Q_ARG  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from src.controllers import notices  # noqa: E402
from src.controllers import settings_controller as sc  # noqa: E402
from src.controllers.settings_controller import SettingsController  # noqa: E402
from src.util import paths  # noqa: E402
from interface import test_video_layout_qml as vl  # noqa: E402
from interface import test_sessions_ui_qml as su  # noqa: E402
from interface.test_sessions_ui_qml import tree  # noqa: E402


class SessionsQmlBase(unittest.TestCase):
    """Le montage de `SessionsUiQmlTest` (thème réel, faux `Sessions`), sans
    ses tests."""

    setUpClass = classmethod(su.SessionsUiQmlTest.setUpClass.__func__)
    setUp = su.SessionsUiQmlTest.setUp
    tearDown = su.SessionsUiQmlTest.tearDown
    create = su.SessionsUiQmlTest.create
    one = su.SessionsUiQmlTest.one

GROUP_WAIT_MS = notices.SAVED_GROUP_MS + 300
# Mire de Madagascar : 9 629 images, Rapide 2 min 50, Complet 8 min 15.
MADAGASCAR_SPAN = 9629


class IsolatedSettings:
    """Réglages dans un dossier temporaire : jamais ceux de l'utilisateur."""

    def start_settings(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_t2_")
        self.cam = Path(self._tmp.name) / "camera_parameters"
        self._orig_cam_dir = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: self.cam)

    def stop_settings(self):
        paths.camera_params_dir = self._orig_cam_dir
        notices.set_saved_sink(None)
        self._tmp.cleanup()

    def listen(self, settings):
        heard = []
        settings.saved.connect(heard.append)
        return heard

    def ui_file(self) -> Path:
        return self.cam / sc._UI_SETTINGS_FILE

    def calib_file(self) -> Path:
        return self.cam / sc._CALIB_SETTINGS_FILE


class SavedSignalTest(IsolatedSettings, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.start_settings()
        self.settings = SettingsController()
        self.heard = self.listen(self.settings)

    def tearDown(self):
        self.stop_settings()

    def test_une_rafale_de_changements_un_seul_message(self):
        for views in (60, 61, 62, 63):
            self.settings.maxCalibViews = views
        self.settings.maxStereoPairs = 90
        self.settings.transportJumpFrames = 12
        self.assertEqual(self.heard, [], "rien avant la fin de la rafale")
        QTest.qWait(GROUP_WAIT_MS)
        self.assertEqual(self.heard, [notices.SAVED_TEXT])
        self.assertEqual(json.loads(self.calib_file().read_text(encoding="utf-8"))["max_views"], 63)
        # Un changement plus tard : un second message, pas plus.
        self.settings.maxCalibViews = 70
        QTest.qWait(GROUP_WAIT_MS)
        self.assertEqual(self.heard, [notices.SAVED_TEXT] * 2)

    def test_rien_au_demarrage_ni_sans_changement(self):
        QTest.qWait(GROUP_WAIT_MS)
        self.assertEqual(self.heard, [], "le premier fichier s'écrit sans rien annoncer")
        self.settings.maxCalibViews = self.settings.maxCalibViews
        # La mire réécrite à l'identique (fenêtre rouverte) n'est pas un changement.
        self.settings.charucoSquaresX = self.settings.charucoSquaresX
        self.settings.setPanelWidth("sync", 300)
        QTest.qWait(GROUP_WAIT_MS)
        self.assertEqual(self.heard, [])

    def test_la_mire_enregistree_le_dit(self):
        self.settings.applyCharucoPreset("long")
        QTest.qWait(GROUP_WAIT_MS)
        self.assertEqual(self.heard, [notices.SAVED_TEXT])

    def test_ecriture_impossible_rien_n_est_annonce(self):
        with patch.object(Path, "write_text", side_effect=OSError("disque plein")):
            self.settings.maxCalibViews = 77
            QTest.qWait(GROUP_WAIT_MS)
        self.assertEqual(self.heard, [])

    def test_les_autres_controleurs_passent_par_la_meme_fonction(self):
        notices.report_saved()
        notices.report_saved()
        self.settings.reportSaved()
        QTest.qWait(GROUP_WAIT_MS)
        self.assertEqual(self.heard, [notices.SAVED_TEXT])
        self.assertEqual(self.settings.savedText, notices.SAVED_TEXT)
        self.assertNotIn(chr(0x2014), notices.SAVED_TEXT)

    def test_sans_controleur_la_fonction_ne_casse_rien(self):
        notices.set_saved_sink(None)
        notices.report_saved()


class PresetsTest(IsolatedSettings, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.start_settings()

    def tearDown(self):
        self.stop_settings()

    def test_deux_prereglages_rapide_par_defaut(self):
        self.assertEqual(list(sc.CALIB_QUALITY_PRESETS), [sc.CALIB_PRESET_DEFAULT, sc.CALIB_PRESET_COMPLETE])
        self.assertEqual([p["label"] for p in sc.CALIB_QUALITY_PRESETS.values()], ["Rapide", "Complet"])
        settings = SettingsController()
        self.assertEqual(settings.calibQualityPreset, sc.CALIB_PRESET_DEFAULT)
        self.assertEqual(settings.calibQualityPresetLabel, "Rapide")

    def test_complet_est_l_ancien_standard(self):
        settings = SettingsController()
        settings.applyCalibQualityPreset(sc.CALIB_PRESET_COMPLETE)
        self.assertEqual((settings.maxCalibViews, settings.maxStereoPairs, settings.calibScanStride,
                          settings.calibDenseWindow, settings.calibDenseStride), (80, 120, 6, 18, 1))
        self.assertEqual(settings.calibQualityPresetLabel, "Complet")

    def test_anciens_noms_enregistres_relus_en_complet(self):
        for old in ("standard", "precise"):
            self.cam.mkdir(parents=True, exist_ok=True)
            self.calib_file().write_text(json.dumps({"preset_id": old}), encoding="utf-8")
            settings = SettingsController()
            self.assertEqual(settings.calibQualityPreset, sc.CALIB_PRESET_COMPLETE, old)
            self.assertEqual(settings.maxStereoPairs, 120, old)
            fresh = SettingsController()
            fresh.applyCalibQualityPreset(old)
            self.assertEqual(fresh.calibQualityPreset, sc.CALIB_PRESET_COMPLETE, old)

    def test_l_ecartement_ne_rend_pas_le_prereglage_personnalise(self):
        settings = SettingsController()
        settings.stereoNominalBaselineMm = 600.0
        self.assertEqual(settings.calibQualityPreset, sc.CALIB_PRESET_DEFAULT)
        self.assertEqual(settings.calibQualityPresetLabel, "Rapide")
        self.assertEqual(json.loads(self.calib_file().read_text(encoding="utf-8"))["baseline_mm"], 600.0)
        again = SettingsController()
        self.assertEqual(again.stereoNominalBaselineMm, 600.0)
        self.assertEqual(again.calibQualityPreset, sc.CALIB_PRESET_DEFAULT)
        # Un vrai réglage du calcul, lui, reste « Personnalisé ».
        settings.maxCalibViews = 55
        self.assertEqual(settings.calibQualityPresetLabel, "Personnalisé")

    def test_durees_annoncees_vraies(self):
        settings = SettingsController()
        self.assertEqual(settings.calibrationDurationHint(MADAGASCAR_SPAN), "Rapide · environ 3 min")
        # Fenêtre de 50 s à 60 images par seconde : 1 min 15 mesurée.
        self.assertEqual(settings.calibrationDurationHint(3000), "Rapide · environ 1 min")
        settings.applyCalibQualityPreset(sc.CALIB_PRESET_COMPLETE)
        self.assertEqual(settings.calibrationDurationHint(MADAGASCAR_SPAN), "Complet · environ 8 min")
        self.assertEqual(settings.calibrationDurationHint(0), "")
        settings.applyCalibQualityPreset(sc.CALIB_PRESET_DEFAULT)
        self.assertEqual(settings.calibrationDurationHint(300), "Rapide · moins d'une minute")


class PanelWidthsTest(IsolatedSettings, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.start_settings()

    def tearDown(self):
        self.stop_settings()

    def test_largeur_retenue_au_lancement_suivant(self):
        settings = SettingsController()
        self.assertEqual(settings.panelWidth("sync", 260), 260)
        settings.setPanelWidth("sync", 340)
        settings.setPanelWidth("sessions", 420)
        again = SettingsController()
        self.assertEqual(again.panelWidth("sync", 260), 340)
        self.assertEqual(again.panelWidth("sessions", 0), 420)
        self.assertEqual(again.panelWidth("calibration", 260), 260, "une page n'hérite pas d'une autre")
        # Le saut de la barre de lecture vit dans le même fichier : il reste.
        again.setTransportJump("seconds", 4)
        third = SettingsController()
        self.assertEqual(third.panelWidth("sync", 260), 340)
        self.assertEqual(third.transportJumpSeconds, 4.0)

    def test_fichier_abime_largeurs_par_defaut(self):
        self.cam.mkdir(parents=True, exist_ok=True)
        for broken in ("{\"panel_widths\": {\"sync\": 34", "[1, 2, 3]", "", "null",
                       json.dumps({"panel_widths": "large"}),
                       json.dumps({"panel_widths": {"sync": "abc"}}),
                       json.dumps({"panel_widths": {"sync": -40}}),
                       json.dumps({"panel_widths": {"sync": 99999}}),
                       json.dumps({"panel_widths": {"sync": True}}),
                       json.dumps({"panel_widths": {"sync": None}})):
            self.ui_file().write_text(broken, encoding="utf-8")
            settings = SettingsController()
            self.assertEqual(settings.panelWidth("sync", 260), 260, broken)
            self.assertEqual(settings.transportJumpFrames, sc.DEFAULT_JUMP_FRAMES, broken)

    def test_une_valeur_abimee_n_emporte_pas_les_autres(self):
        self.cam.mkdir(parents=True, exist_ok=True)
        self.ui_file().write_text(json.dumps({"panel_widths": {"sync": "abc", "sessions": 380}}),
                                  encoding="utf-8")
        settings = SettingsController()
        self.assertEqual(settings.panelWidth("sync", 260), 260)
        self.assertEqual(settings.panelWidth("sessions", 0), 380)

    def test_largeur_absurde_refusee_a_l_ecriture(self):
        settings = SettingsController()
        settings.setPanelWidth("sync", 300)
        for bad in (0, -5, sc.PANEL_WIDTH_MAX + 1, sc.PANEL_WIDTH_MIN - 1):
            settings.setPanelWidth("sync", bad)
        settings.setPanelWidth("", 300)
        self.assertEqual(SettingsController().panelWidth("sync", 260), 300)


class ShellWidthQmlTest(unittest.TestCase):
    """La coque à panneau (Synchronisation, Calibration) retient sa largeur."""

    report: dict = {}
    setUpClass = classmethod(vl.VideoLayoutQmlTest.setUpClass.__func__)
    tearDownClass = classmethod(vl.VideoLayoutQmlTest.tearDownClass.__func__)
    _window = vl.VideoLayoutQmlTest._window

    KEYED = vl.SYNC_QML.replace('objectName: "syncShell"', 'objectName: "syncShell"; sizeKey: "essai"')

    def setUp(self):
        self.controller.currentPage = 2
        self.settings = self.controller.settings()
        self.settings._panel_widths.pop("essai", None)

    def host(self, window):
        return window.findChild(QQuickItem, "sidePanelHost")

    def test_largeur_par_defaut_puis_largeur_retenue(self):
        window = self._window(self.KEYED, 1366, 768)
        self.assertEqual(round(self.host(window).width()), 260)
        window.close()
        self.settings.setPanelWidth("essai", 340)
        window = self._window(self.KEYED, 1366, 768)
        self.assertEqual(round(self.host(window).width()), 340)
        window.close()
        # Sans nom de page, rien n'est relu.
        window = self._window(vl.SYNC_QML, 1366, 768)
        self.assertEqual(round(self.host(window).width()), 260)
        window.close()

    def test_largeur_retenue_hors_bornes_ramenee(self):
        self.settings.setPanelWidth("essai", 1200)
        window = self._window(self.KEYED, 1366, 768)
        shell = window.findChild(QQuickItem, "syncShell")
        self.assertEqual(round(self.host(window).width()), shell.property("sideMaximumWidth"))
        window.close()

    def test_poignee_tiree_largeur_enregistree(self):
        window = self._window(self.KEYED, 1366, 768)
        host = self.host(window)
        start = host.mapToScene(QPointF(host.width() + 3, host.height() / 2)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        for dx in (10, 30, 60):
            QTest.mouseMove(window, start + QPoint(dx, 0))
            QTest.qWait(30)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPoint(60, 0))
        QTest.qWait(120)
        self.assertAlmostEqual(host.width(), 320, delta=3)
        self.assertAlmostEqual(self.settings.panelWidth("essai", 0), 320, delta=3)
        window.close()


class SessionsScreenTest(IsolatedSettings, SessionsQmlBase):
    """Sessions : poignée de la liste, fenêtres en proportion, rien ne déborde."""

    def setUp(self):
        super().setUp()
        self.start_settings()
        self.settings = SettingsController()
        self.engine.rootContext().setContextProperty("Settings", self.settings)

    def tearDown(self):
        super().tearDown()
        self.stop_settings()

    def evaluate(self, window, script):
        expr = QQmlExpression(qmlContext(window.contentItem().childItems()[0]), window, script)
        value = expr.evaluate()
        self.assertFalse(expr.hasError(), expr.error().toString() if expr.hasError() else "")
        return value[0] if isinstance(value, tuple) else value

    def page(self, width=1366, height=712):
        window = self.create("SessionsPage { objectName: 'page'; anchors.fill: parent }", width, height)
        return window, window.findChild(QQuickItem, "page")

    def test_liste_tiree_par_sa_poignee_et_retenue(self):
        window, page = self.page()
        before = page.property("listWidth")
        handle = self.one(window, "sessionsListHandle")
        start = handle.mapToScene(QPointF(handle.width() / 2, 200)).toPoint()
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        for dx in (20, 50, 80):
            QTest.mouseMove(window, start + QPoint(dx, 0))
            QTest.qWait(30)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPoint(80, 0))
        QTest.qWait(80)
        self.assertEqual(page.property("listWidth"), before + 80)
        self.assertEqual(self.settings.panelWidth("sessions", 0), before + 80)
        window.close()
        # Au lancement suivant, la page reprend la largeur choisie.
        self.engine.rootContext().setContextProperty("Settings", SettingsController())
        window, page = self.page()
        self.assertEqual(page.property("listWidth"), before + 80)

    def test_liste_bornee_et_largeur_par_defaut(self):
        window, page = self.page()
        self.assertEqual(page.property("listWidth"), page.property("listMinWidth"))
        self.settings.setPanelWidth("sessions", 1500)
        window.close()
        window, page = self.page()
        self.assertEqual(page.property("listWidth"), page.property("listMaxWidth"))
        self.assertLess(page.property("listWidth"), page.width() / 2)

    def test_noms_de_fichiers_dans_leur_colonne_a_1280(self):
        window, _page = self.page(1280, 664)
        names = [o for o in tree(window) if o.objectName() == "takeFileName" and o.isVisible()]
        self.assertTrue(names, "des prises à l'écran")
        for name in names:
            self.assertLessEqual(name.property("contentWidth"), name.width() + 1,
                                 name.property("text"))

    def test_fenetres_en_proportion_bornees(self):
        window = self.create("Item { objectName: 'probe' }")
        for reference, available, expected in (
                (480, 1280, 480), (480, 1366, 480), (480, 1920, 624), (480, 2560, 624),
                (760, 1920, 988), (760, 2560, 988), (760, 1366, 760), (600, 500, 436)):
            got = self.evaluate(window, f"Theme.dialogWidth({reference}, {available})")
            self.assertEqual(got, expected, (reference, available))
            self.assertLessEqual(got, available)
        self.assertEqual(self.evaluate(window, "Theme.centerX(1920, 960)"), 480)
        self.assertEqual(self.evaluate(window, "Theme.centerX(800, 960)"), 0)
        self.assertEqual(self.evaluate(window, "Theme.fitWidth(700, Theme.pageMaxWidth)"), 700)

    def test_nouvelle_session_suit_la_fenetre(self):
        widths = {}
        for width in (1280, 1920):
            window, _page = self.page(width, 720)
            dialog = window.findChild(QObject, "newSessionDialog")
            widths[width] = dialog.property("width")
            window.close()
        self.assertEqual(widths[1280], 480)
        self.assertGreater(widths[1920], widths[1280])
        self.assertLessEqual(widths[1920], 480 * 1.3 + 1)


class SavedNoticeQmlTest(IsolatedSettings, SessionsQmlBase):
    """« Enregistré » à l'écran : bref, étroit, ne déplace rien."""

    def setUp(self):
        super().setUp()
        self.start_settings()
        self.settings = SettingsController()
        self.engine.rootContext().setContextProperty("Settings", self.settings)

    def tearDown(self):
        super().tearDown()
        self.stop_settings()

    def push(self, host, kind, text):
        QMetaObject.invokeMethod(host, "push", Q_ARG("QVariant", kind), Q_ARG("QVariant", text),
                                 Q_ARG("QVariant", ""))
        QTest.qWait(40)

    def host(self):
        window = self.create("NoticeHost { objectName: 'host'; briefHideMs: 500 }")
        return window, window.findChild(QObject, "host")

    def test_enregistre_est_bref_et_ne_deplace_pas_la_page(self):
        window, host = self.host()
        self.push(host, "success", notices.SAVED_TEXT)
        QTest.qWait(260)
        card = self.one(window, "noticeCard")
        self.assertEqual(self.one(window, "noticeText").property("text"), "Enregistré")
        self.assertTrue(host.property("brief"))
        self.assertEqual(host.property("reservedHeight"), 0)
        self.assertLess(card.width(), 260)
        self.assertGreaterEqual(self.one(window, "noticeText").width(),
                                self.one(window, "noticeText").property("contentWidth"))
        left = card.mapToScene(QPointF(0, 0)).x()
        self.assertAlmostEqual(left + card.width() / 2, window.width() / 2, delta=2)
        QTest.qWait(900)
        self.assertIsNone(host.property("current"), "parti seul, vite")

    def test_un_autre_succes_garde_sa_forme(self):
        window, host = self.host()
        self.push(host, "success", "3 prises ajoutées à la session")
        QTest.qWait(260)
        self.assertFalse(host.property("brief"))
        self.assertGreater(host.property("reservedHeight"), 0)
        self.assertGreater(self.one(window, "noticeCard").width(), 900)

    def test_enregistre_ne_remplace_pas_une_attention(self):
        window, host = self.host()
        self.push(host, "warning", "Vidéo introuvable")
        self.push(host, "success", notices.SAVED_TEXT)
        QTest.qWait(700)
        self.assertEqual(self.one(window, "noticeText").property("text"), "Vidéo introuvable")
        self.assertEqual(host.property("pendingCount"), 0)

    def test_main_porte_le_signal_au_canal_des_messages(self):
        source = (APP_ROOT / "qml" / "Main.qml").read_text(encoding="utf-8")
        self.assertIn('function onSaved(text) { App.notify("success", text) }', source)


if __name__ == "__main__":
    unittest.main()
