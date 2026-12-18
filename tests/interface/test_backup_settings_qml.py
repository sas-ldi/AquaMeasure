"""Section « Sauvegardes » de la page Paramètres (lot A).

La page réelle est chargée avec le vrai `StorageController`, sur une racine
de données jetable : la section s'affiche, liste les sauvegardes, ouvre la
confirmation de restauration, puis montre le bandeau « Restauration prête ».
Aucun test ne lit ni n'écrit `%APPDATA%/AquaMeasure` ni Documents :
`FISH_VISION_DB`, `AQUAMEASURE_STORAGE_CONFIG` et `FISH_VISION_SETTINGS`
pointent tous dans un dossier temporaire.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Property, QMetaObject, QObject, QUrl, Signal, Slot
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import main as app_main  # noqa: E402

_ENV_NAMES = ("FISH_VISION_DB", "AQUAMEASURE_STORAGE_CONFIG", "FISH_VISION_SETTINGS")


class FakeData(QObject):
    changed = Signal()

    @Property("QVariantList", notify=changed)
    def behaviorTypes(self):
        return []

    @Property(str, notify=changed)
    def statusText(self):
        return ""

    @Property(bool, notify=changed)
    def dbAvailable(self):
        return True

    @Slot()
    def loadEventTypes(self):
        pass


class FakeAnnotator(QObject):
    changed = Signal()

    @Property(str, notify=changed)
    def currentName(self):
        return "Opératrice"

    @Property(str, notify=changed)
    def currentOrcid(self):
        return ""

    @Property(int, notify=changed)
    def count(self):
        return 1

    @Property(bool, notify=changed)
    def dbAvailable(self):
        return True


class BackupSettingsQmlTest(unittest.TestCase):
    root_name = "donnees"

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="backup_qml_")
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        saved = {name: os.environ.get(name) for name in _ENV_NAMES}
        self.addCleanup(self._restore_env, saved)
        os.environ["AQUAMEASURE_STORAGE_CONFIG"] = str(tmp / "storage.json")
        self.root = tmp / self.root_name
        self.root.mkdir(parents=True)
        os.environ["FISH_VISION_DB"] = str(self.root / "fish_annotations.db")
        os.environ["FISH_VISION_SETTINGS"] = str(self.root / "app_settings.json")

        from src.util import storage_config

        storage_config.invalidate_cache()
        storage_config.set_data_root(self.root)
        from src.annodb import backup, connection

        self.backup = backup
        self.connection = connection
        self.addCleanup(self._dispose_engine)
        connection.init_db(Path(os.environ["FISH_VISION_DB"]), seed=False)
        cam = self.root / "camera_parameters" / "sessions" / "S1"
        cam.mkdir(parents=True)
        (cam / "sync_frames.txt").write_text("12 15", encoding="utf-8")
        self.prepare_backups()

        from src.controllers.storage_controller import StorageController

        self.storage = StorageController()
        self.data = FakeData()
        self.annotator = FakeAnnotator()
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.qml_root))
        ctx = self.engine.rootContext()
        ctx.setContextProperty("Storage", self.storage)
        ctx.setContextProperty("Data", self.data)
        ctx.setContextProperty("Annotator", self.annotator)
        self.component = QQmlComponent(self.engine)
        self.component.setData(b"""
            import QtQuick
            import QtQuick.Controls
            import AquaMeasure
            ApplicationWindow {
                width: 1440; height: 1100
                visible: true
                color: Theme.bg
                // Text scale follows the width, as in Main.qml (layout
                // tests only).
                property bool scaleWithWidth: false
                Binding { target: Theme; property: "windowWidth"; value: width; when: scaleWithWidth }
                SettingsPage { objectName: "settingsPage"; anchors.fill: parent }
            }
        """, QUrl("inline:backup-settings.qml"))
        for _ in range(200):
            if not self.component.isLoading():
                break
            QTest.qWait(20)
        self.window = self.component.create()
        self.assertIsNotNone(self.window, [str(e) for e in self.component.errors()])
        self.addCleanup(self._close_window)
        QTest.qWait(400)

    def prepare_backups(self):
        now = datetime.now().replace(microsecond=0)
        self.backup.create_backup(self.backup.TYPE_AUTO, now=now - timedelta(days=1))
        self.backup.create_backup(self.backup.TYPE_MANUAL, now=now - timedelta(minutes=5))

    def _dispose_engine(self):
        if self.connection._engine is not None:
            self.connection._engine.dispose()
            self.connection._engine = None
            self.connection._SessionLocal = None
        self.connection._migrated_paths.clear()

    def _close_window(self):
        self._wait_idle()
        self.window.close()
        self.window.deleteLater()
        self.component.deleteLater()
        self.app.processEvents()

    @staticmethod
    def _restore_env(saved):
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        from src.util import storage_config

        storage_config.invalidate_cache()

    def _all_objects(self):
        """Arbre d'objets plus arbre visuel : les lignes d'un Repeater et le
        contenu d'un Dialog (posé sur l'overlay) n'ont pas la fenêtre pour
        parent d'objet."""
        seen = []
        ids = set()

        def visit(obj):
            if obj is None or id(obj) in ids:
                return
            ids.add(id(obj))
            seen.append(obj)
            for child in obj.children():
                visit(child)
            if isinstance(obj, QQuickItem):
                for child in obj.childItems():
                    visit(child)

        top = self.window.contentItem()
        while top.parentItem() is not None:
            top = top.parentItem()
        visit(self.window)
        visit(top)
        return seen

    def find_all(self, name):
        return [o for o in self._all_objects() if o.objectName() == name]

    def find(self, name):
        found = self.find_all(name)
        self.assertTrue(found, name)
        return found[0]

    def _wait_idle(self):
        """Les tailles et les sauvegardes tournent en fil séparé : on les
        laisse finir avant de fermer la base et d'effacer le dossier."""
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if not self.storage._computing and not self.storage.busy:
                break
            QTest.qWait(50)


class SectionTest(BackupSettingsQmlTest):

    def test_la_section_s_affiche_avec_son_etat(self):
        card = self.find("backupsCard")
        self.assertTrue(card.property("visible"))
        self.assertEqual(card.property("title"), "Sauvegardes")
        self.assertEqual(self.storage.backupState, "ok")
        status = self.find("backupStatusText").property("text")
        self.assertTrue(status.startswith("Dernière sauvegarde aujourd'hui à"), status)
        self.assertTrue(status.endswith("· manuelle"), status)
        self.assertIn("libres sur", self.find("freeSpaceText").property("text"))
        self.assertIn("10 sauvegardes automatiques", self.find("rotationText").property("text"))
        self.assertTrue(self.find("autoBackupSwitch").property("checked"))
        self.assertTrue(self.find("backupNowButton").property("actionable"))

    def test_la_liste_montre_chaque_sauvegarde(self):
        rows = [r for r in self.find_all("backupRow") if r.property("visible")]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].property("height"), 48)
        first, second = self.storage.backups
        self.assertEqual(first["kindLabel"], "Manuelle")
        self.assertTrue(first["when"].startswith("Aujourd'hui"))
        self.assertEqual(second["kindLabel"], "Automatique")
        self.assertTrue(second["when"].startswith("Hier"))
        self.assertEqual(first["summary"].split(" · ")[0], "0 session")
        self.assertFalse(self.find("backupEmpty").property("visible"))

    def test_restaurer_demande_confirmation_puis_bandeau(self):
        dialog = self.find("restoreDialog")
        self.assertFalse(dialog.property("opened"))
        restore_buttons = self.find_all("backupRestoreButton")
        self.assertEqual(len(restore_buttons), 2)
        QMetaObject.invokeMethod(restore_buttons[0], "clicked")
        QTest.qWait(300)
        self.assertTrue(dialog.property("opened"))
        entry = self.storage.backups[0]
        date_text = self.find("restoreDialogDate").property("text")
        self.assertEqual(date_text, f"Sauvegarde du {entry['longWhen']}")
        self.assertIn("0 session, 0 prise", self.find("restoreDialogContent").property("text"))
        self.assertIn("Avant restauration", self.find("restoreDialogSafety").property("text"))
        self.assertFalse(self.storage.restorePending)

        QMetaObject.invokeMethod(self.find("restoreConfirmButton"), "clicked")
        QTest.qWait(300)
        self.assertFalse(dialog.property("opened"))
        self.assertTrue(self.storage.restorePending)
        self.assertEqual(self.backup.pending_restore(), entry["path"])
        banner = self.find("restorePendingBanner")
        self.assertTrue(banner.property("visible"))
        self.assertTrue(banner.property("text").startswith("Restauration prête : redémarrez"))

    def test_annuler_ne_programme_rien(self):
        QMetaObject.invokeMethod(self.find_all("backupRestoreButton")[1], "clicked")
        QTest.qWait(300)
        QMetaObject.invokeMethod(self.find("restoreCancelButton"), "clicked")
        QTest.qWait(300)
        self.assertFalse(self.find("restoreDialog").property("opened"))
        self.assertIsNone(self.backup.pending_restore())
        self.assertFalse(self.find("restorePendingBanner").property("visible"))

    def test_redemarrer_relance_puis_ferme_sans_sauvegarde_de_fermeture(self):
        from src.controllers import storage_controller as module

        self.storage.scheduleRestore(self.storage.backups[0]["path"])
        with mock.patch.object(module.QProcess, "startDetached", return_value=(True, 1234)) as start, \
                mock.patch.object(module.QCoreApplication, "quit") as quit_app, \
                mock.patch.object(module.backups, "backup_on_close") as on_close:
            QMetaObject.invokeMethod(self.find("restartNowButton"), "clicked")
            self.storage.backupOnClose()
        program, args = module.relaunch_command()
        start.assert_called_once()
        self.assertEqual(start.call_args.args[0], program)
        self.assertEqual(start.call_args.args[1], args)
        quit_app.assert_called_once()
        on_close.assert_not_called()

    def test_sauvegarder_maintenant_ajoute_une_ligne(self):
        QMetaObject.invokeMethod(self.find("backupNowButton"), "clicked")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            QTest.qWait(50)
            if not self.storage.busy and self.storage.backupMessageLevel != "info":
                break
        self.assertEqual(self.storage.backupMessageLevel, "success", self.storage.backupMessage)
        self.assertEqual(len(self.storage.backups), 3, (self.storage.backupMessage, [b["name"] for b in self.storage.backups]))
        self.assertEqual(self.storage.backups[0]["kind"], "manuelle")

    def test_interrupteur_de_sauvegarde_automatique(self):
        self.storage.setAutoBackupEnabled(False)
        QTest.qWait(50)
        self.assertFalse(self.find("autoBackupSwitch").property("checked"))
        self.assertFalse(self.backup.auto_backup_enabled())

    def test_phrase_de_rotation_un_quota_par_type(self):
        # Relecture : « 5 de chaque type », pas « 5 en tout ».
        text = self.find("rotationText").property("text")
        self.assertIn("10 sauvegardes automatiques", text)
        self.assertIn("5 dernières copies avant mise à jour", text)
        self.assertIn("5 dernières copies avant restauration", text)

    def test_coche_vectorielle_et_aucun_signe_texte(self):
        # Recette du 27/10 : « ✓ » absent d'IBM Plex, dessiné comme un « V ».
        glyph = self.find("backupStateCheckGlyph")
        self.assertTrue(glyph.property("visible"))
        self.assertEqual(glyph.property("name"), "check")
        source = (APP_ROOT / "qml" / "pages" / "SettingsPage.qml").read_text(encoding="utf-8")
        for code in ("✓", "✕", "⚠"):
            self.assertNotIn(f'"{code}"', source)
            self.assertNotIn(f'"\\u{ord(code):04x}"', source.lower())

    def test_fermeture_trop_longue_dite_au_demarrage_suivant(self):
        from src.controllers import storage_controller as module

        def slow():
            time.sleep(1.0)

        with mock.patch.object(module, "CLOSE_BACKUP_TIMEOUT_S", 0.05), \
                mock.patch.object(module.backups, "backup_on_close", side_effect=slow):
            self.storage.backupOnClose()
        self.backup.clear_startup_messages()
        self.backup._report_close_backup_failure()
        texts = [m["message"] for m in self.backup.startup_messages()]
        self.assertTrue(any("n'a pas pu finir" in t for t in texts), texts)
        self.backup.clear_startup_messages()


class EmptyStateTest(BackupSettingsQmlTest):

    def prepare_backups(self):
        pass

    def test_aucune_sauvegarde_etat_rouge(self):
        self.assertEqual(self.storage.backupState, "none")
        self.assertEqual(self.find("backupStatusText").property("text"),
                         "Aucune sauvegarde pour l'instant")
        self.assertTrue(self.find("backupEmpty").property("visible"))
        self.assertEqual(
            [r for r in self.find_all("backupRow") if r.property("visible")], []
        )


class MoveDataRestartTest(BackupSettingsQmlTest):
    """« Copier puis basculer », puis « Redémarrer maintenant » dans le
    bandeau (30/11/2026) : avant, la page disait seulement « Fermez et
    rouvrez AquaMeasure »."""

    def _move(self):
        # Déjà chargé dans l'application : le fil de copie l'importe sinon à
        # froid, et l'import de la page Mesure dépasse le délai du test.
        from src.controllers import data_controller  # noqa: F401
        from src.controllers import storage_controller as module

        target = Path(self._tmp.name) / "nouveau dossier"
        with mock.patch.object(module.QFileDialog, "getExistingDirectory", return_value=str(target)):
            self.storage.pickDataRoot()
        QTest.qWait(200)
        self.storage.applyDataRoot(True)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and self.storage.busy:
            QTest.qWait(50)
        QTest.qWait(300)
        return target

    def test_le_bandeau_propose_de_redemarrer_par_le_meme_chemin(self):
        from src.controllers import storage_controller as module

        banner = self.find("moveRestartBanner")
        self.assertFalse(banner.property("visible"))
        target = self._move()
        self.assertTrue(self.storage.restartNeeded, (self.storage.statusText, self.storage.progressText))
        self.assertTrue((target / "fish_annotations.db").is_file())
        self.assertTrue(banner.property("visible"))
        self.assertNotIn("Fermez et rouvrez", self.find("moveRestartText").property("text"))
        button = self.find("moveRestartButton")
        self.assertEqual(button.property("text"), "Redémarrer maintenant")
        with mock.patch.object(module.QProcess, "startDetached", return_value=(True, 1234)) as start, \
                mock.patch.object(module.QCoreApplication, "quit") as quit_app, \
                mock.patch.object(module.backups, "backup_on_close") as on_close:
            QMetaObject.invokeMethod(button, "clicked")
            self.storage.backupOnClose()
        program, args = module.relaunch_command()
        start.assert_called_once()
        self.assertEqual(start.call_args.args[:2], (program, args))
        quit_app.assert_called_once()
        on_close.assert_not_called()

    def tearDown(self):
        # La copie et le rafraîchissement ont rouvert la base dans des fils :
        # on les attend et on rend toutes les connexions avant l'effacement.
        import gc

        from src.controllers import data_controller

        self._wait_idle()
        data_controller.wait_for_workers(10.0)
        self._dispose_engine()
        gc.collect()


class StorageRowsLayoutTest(BackupSettingsQmlTest):
    """Page Paramètres aux trois largeurs : « Ouvrir le dossier » reste dans
    sa ligne et rien ne dépasse de sa carte (« Ouvrir le dossi » coupé sur la
    ligne Calibrations, 30/11/2026)."""

    LONG = ("127,9 ko · profil actif « 30/11/2026 18:33 · calcul local · Erreur de calibration : "
            "0,93 px » · 1 profil complet")

    def test_rien_ne_sort_des_lignes_aux_trois_largeurs(self):
        rows = self.find_all("storageRowOpen")
        self.assertEqual(len(rows), 4)
        # Faits les plus longs vus à la recette, sur toutes les lignes.
        for row in self.find_all("storageRowDetails"):
            row.setProperty("text", self.LONG)
        self.window.setProperty("scaleWithWidth", True)
        self.addCleanup(self.window.setProperty, "scaleWithWidth", False)
        for width, height in ((1366, 768), (1920, 1080), (2560, 1440)):
            self.window.setWidth(width)
            self.window.setHeight(height)
            QTest.qWait(300)
            for button in self.find_all("storageRowOpen"):
                line = button.parentItem().parentItem().parentItem()
                right = button.mapToItem(line, button.width(), 0).x()
                self.assertLessEqual(right, line.width() + 0.5, f"{width} px : bouton hors de sa ligne")
                self.assertGreater(button.width(), 0)
            # Lot T6 : le chemin sous chaque bloc est retiré (« Ouvrir le
            # dossier » y mène) ; restent les faits.
            self.assertEqual(self.find_all("storageRowPath"), [])
            for name in ("storageRowDetails",):
                for item in self.find_all(name):
                    line = item.parentItem().parentItem()
                    right = item.mapToItem(line, item.width(), 0).x()
                    self.assertLessEqual(right, line.width() + 0.5, f"{width} px : {name} dépasse")
                    self.assertLessEqual(item.property("contentWidth"), item.width() + 0.5,
                                         f"{width} px : {name} coupé")

    def test_format_d_export_en_clair(self):
        from src.controllers.storage_controller import export_format_label

        self.assertEqual(export_format_label("mot"), "images du suivi (MOT)")
        self.assertEqual(export_format_label("yolo"), "images des poissons (YOLO)")
        self.assertEqual(export_format_label("csv_timeline"), "chronologie CSV")


class SyncedFolderTest(BackupSettingsQmlTest):
    root_name = "OneDrive/AquaMeasure"

    def prepare_backups(self):
        pass

    def test_avertissement_dossier_synchronise(self):
        warning = self.find("syncWarning")
        self.assertTrue(warning.property("visible"))
        self.assertEqual(
            warning.property("text"),
            "Ce dossier est synchronisé par OneDrive : fermez AquaMeasure avant "
            "que la synchronisation ne copie la base.",
        )


if __name__ == "__main__":
    unittest.main()
