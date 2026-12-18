"""Lot Y3 « Fenêtre, réactivité, exports » : les règles, sans fenêtre.

- fenêtre, page et dossier d'export retenus d'un lancement à l'autre
  (`SettingsController`, `ui_settings.json`) ;
- « Exporter vers… » : dossier choisi et retenu, dossier par défaut toujours
  proposé, dossier devenu inaccessible dit au lieu d'un export ailleurs ;
- vidéos déposées sur la fenêtre : lesquelles, et de quelle caméra ;
- compte des exports : celui des dossiers présents (3 annoncés pour 5 faits) ;
- l'écran répond d'abord : `AppController.after_paint`.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for _path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

from src.controllers import app_controller as ac  # noqa: E402
from src.controllers import pro_tools_controller as ptc  # noqa: E402
from src.controllers import settings_controller as stc  # noqa: E402
from src.controllers import storage_controller as sto  # noqa: E402
from src.util import dropped_videos as dv  # noqa: E402
from src.util import paths  # noqa: E402


class IsolatedDataTest(unittest.TestCase):
    """Dossier de données jetable : rien n'est lu ni écrit ailleurs."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_y3_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "storage.json").write_text(
            json.dumps({"data_root": self.root.as_posix()}), encoding="utf-8")
        env = patch.dict(os.environ, {"AQUAMEASURE_STORAGE_CONFIG": str(self.root / "storage.json")})
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(paths.app_data_root().resolve(), self.root.resolve())


class FenetreRetenueTest(IsolatedDataTest):
    def test_place_taille_et_etat_reviennent_au_lancement_suivant(self):
        first = stc.SettingsController()
        self.assertEqual(first.windowState, {}, "première fois : rien de retenu, fenêtre agrandie")
        first.rememberWindow(120, 80, 1400, 820, False)
        again = stc.SettingsController()
        self.assertEqual(again.windowState,
                         {"x": 120, "y": 80, "width": 1400, "height": 820, "maximized": False})
        again.rememberWindow(120, 80, 1400, 820, True)
        self.assertTrue(stc.SettingsController().windowState["maximized"])

    def test_une_fenetre_abimee_n_est_pas_retenue(self):
        settings = stc.SettingsController()
        for bad in ((0, 0, 0, 0), (0, 0, stc.WINDOW_SIZE_MIN - 1, 800),
                    (0, 0, 1400, stc.WINDOW_SIZE_MAX + 1), (stc.WINDOW_SIZE_MAX + 1, 0, 1400, 800)):
            settings.rememberWindow(*bad, False)
            self.assertEqual(settings.windowState, {}, bad)
        path = paths.cam_param(stc._UI_SETTINGS_FILE)
        paths.ensure_camera_params_dir()
        path.write_text(json.dumps({"window": {"x": "a", "width": 10}, "last_page": True,
                                    "export_directory": 12}), encoding="utf-8")
        relu = stc.SettingsController()
        self.assertEqual(relu.windowState, {})
        self.assertEqual(relu.rememberedPage(ac.PAGE_SESSIONS), ac.PAGE_SESSIONS)
        self.assertEqual(relu.export_directory, "")

    def test_la_fenetre_ne_fait_pas_dire_enregistre(self):
        settings = stc.SettingsController()
        said = []
        settings.saved.connect(said.append)
        settings.rememberWindow(10, 10, 1300, 700, True)
        settings.rememberPage(ac.PAGE_MEASURE)
        self.assertFalse(settings._saved_timer.isActive(), "une taille n'est pas un réglage")
        self.assertEqual(said, [])

    def test_la_page_est_retenue_et_les_largeurs_de_panneaux_gardees(self):
        settings = stc.SettingsController()
        settings.setPanelWidth("sync", 420)
        settings.rememberPage(ac.PAGE_MEASURE)
        relu = stc.SettingsController()
        self.assertEqual(relu.rememberedPage(ac.PAGE_SESSIONS), ac.PAGE_MEASURE)
        self.assertEqual(relu.panelWidth("sync", 0), 420)

    def test_pages_de_passage_ne_sont_pas_des_pages_de_retour(self):
        self.assertNotIn(ac.PAGE_DEVICE, ac.RESTORABLE_PAGES)
        self.assertNotIn(ac.PAGE_STORAGE, ac.RESTORABLE_PAGES)
        self.assertNotIn(ac.PAGE_HOME, ac.RESTORABLE_PAGES)
        for page in (ac.PAGE_SYNC, ac.PAGE_CALIB, ac.PAGE_MEASURE, ac.PAGE_DATA, ac.PAGE_SESSIONS):
            self.assertIn(page, ac.RESTORABLE_PAGES)


class ExporterVersTest(IsolatedDataTest):
    def controller(self):
        settings = stc.SettingsController()
        pro = ptc.ProToolsController()
        pro.set_settings(settings)
        return pro, settings

    def test_par_defaut_le_dossier_des_donnees(self):
        pro, _settings = self.controller()
        self.assertTrue(pro.exportDirectoryIsDefault)
        self.assertEqual(Path(pro.exportDirectory), paths.exports_dir())
        self.assertEqual(pro._export_root(), paths.exports_dir())

    def test_dossier_choisi_retenu_d_une_fois_sur_l_autre(self):
        pro, _settings = self.controller()
        chosen = self.root / "cle usb" / "exports terrain"
        chosen.mkdir(parents=True)
        changed = []
        pro.exportDirectoryChanged.connect(lambda: changed.append(1))
        asked = []

        def pick(_parent, title, start):
            asked.append((title, start))
            return str(chosen)

        with patch.object(QFileDialog, "getExistingDirectory", staticmethod(pick)):
            pro.chooseExportDirectory()
        self.assertEqual(asked, [(ptc.EXPORT_FOLDER_DIALOG_TITLE, str(paths.exports_dir()))],
                         "le dossier par défaut reste proposé au départ")
        self.assertEqual(changed, [1])
        self.assertFalse(pro.exportDirectoryIsDefault)
        self.assertEqual(Path(pro.exportDirectory), chosen)
        # Lancement suivant : nouveaux contrôleurs, même dossier de données.
        later, _ = self.controller()
        self.assertEqual(Path(later.exportDirectory), chosen)
        self.assertFalse(later.exportDirectoryIsDefault)
        # Le prochain choix part du dossier retenu ; annuler ne change rien.
        with patch.object(QFileDialog, "getExistingDirectory", staticmethod(lambda _p, _t, start: asked.append(start) or "")):
            later.chooseExportDirectory()
        self.assertEqual(asked[-1], str(chosen))
        self.assertEqual(Path(later.exportDirectory), chosen)
        later.resetExportDirectory()
        self.assertTrue(later.exportDirectoryIsDefault)
        self.assertTrue(self.controller()[0].exportDirectoryIsDefault)

    def test_choisir_le_dossier_par_defaut_reste_par_defaut(self):
        pro, settings = self.controller()
        paths.exports_dir().mkdir(parents=True)
        with patch.object(QFileDialog, "getExistingDirectory",
                          staticmethod(lambda *_a: str(paths.exports_dir()))):
            pro.chooseExportDirectory()
        self.assertTrue(pro.exportDirectoryIsDefault)
        self.assertEqual(settings.export_directory, "")

    def test_l_export_de_session_part_dans_le_dossier_choisi(self):
        pro, settings = self.controller()
        chosen = self.root / "ailleurs"
        settings.set_export_directory(str(chosen))
        runs = []
        pro._pending_session_id = "s1"
        pro._pending_session_ids = ["s1"]
        with patch.object(pro, "_run_script", lambda script, args, **kw: runs.append((script, args))):
            pro._start_session_export(allow_missing=False)
        self.assertEqual(len(runs), 1)
        args = runs[0][1]
        self.assertEqual(Path(args[args.index("--out") + 1]), chosen)
        self.assertTrue(chosen.is_dir())

    def test_dossier_choisi_inaccessible_dit_au_lieu_d_exporter_ailleurs(self):
        pro, settings = self.controller()
        blocker = self.root / "fichier.txt"
        blocker.write_text("x", encoding="utf-8")
        gone = blocker / "exports"
        settings.set_export_directory(str(gone))
        runs = []
        pro._pending_session_id = "s1"
        pro._pending_session_ids = ["s1"]
        with patch.object(pro, "_run_script", lambda *a, **k: runs.append(a)):
            pro._start_session_export(allow_missing=False)
        self.assertEqual(runs, [], "aucun export lancé, ni là ni dans le dossier par défaut")
        last = pro.lastExport
        self.assertEqual(last["status"], "error")
        self.assertEqual(last["error"], ptc.EXPORT_FOLDER_GONE_TEXT.format(folder=gone))
        self.assertIn("Exporter vers…", last["error"])

    def test_choisir_un_dossier_dit_enregistre(self):
        _pro, settings = self.controller()
        settings.set_export_directory(str(self.root / "x"))
        self.assertTrue(settings._saved_timer.isActive(), "un réglage choisi dit « Enregistré » (R-ENREG)")


class VideosDeposeesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_y3_depot_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def touch(self, relative: str) -> str:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
        return str(path)

    def test_un_dossier_de_sortie_vaut_ses_videos_par_camera(self):
        l1, l2 = self.touch("sortie/LEFT/Runcam6_0001.MP4"), self.touch("sortie/LEFT/Runcam6_0017.MP4")
        r1 = self.touch("sortie/RIGHT/Runcam6_0016.MP4")
        self.touch("sortie/notes.txt")
        self.touch("sortie/LEFT/apercu.jpg")
        files = dv.dropped_videos([str(self.root / "sortie")])
        self.assertEqual(sorted(files), sorted([l1, l2, r1]))
        self.assertEqual(dv.split_sides(files), ([l1, l2], [r1]))

    def test_adresses_file_et_doublons(self):
        left = self.touch("gauche.MP4")
        from PySide6.QtCore import QUrl

        url = QUrl.fromLocalFile(left)
        files = dv.dropped_videos([url, url.toString(), left])
        self.assertEqual([Path(f) for f in files], [Path(left)])

    def test_le_cote_se_lit_dans_le_nom_puis_dans_les_dossiers(self):
        self.assertEqual(dv.side_of(r"D:\sortie\LEFT_Runcam6_0010.MP4"), "left")
        self.assertEqual(dv.side_of(r"D:\sortie\RIGHT_Runcam6_0008.MP4"), "right")
        self.assertEqual(dv.side_of(r"D:\video\left\gauche.MP4"), "left")
        self.assertEqual(dv.side_of(r"D:\video\right\droite.MP4"), "right")
        self.assertEqual(dv.side_of(r"D:\sortie\prise_g.mp4"), "left")
        self.assertEqual(dv.side_of(r"D:\sortie\prise_d.mp4"), "right")
        # Ni « g » ni « d » dans un mot : aucun indice.
        self.assertEqual(dv.side_of(r"D:\sortie\Runcam6_0016.MP4"), "")
        self.assertEqual(dv.side_of(r"D:\grand\dossier\video.mp4"), "")
        # Le nom du fichier passe avant son dossier.
        self.assertEqual(dv.side_of(r"D:\left\droite.MP4"), "right")

    def test_sans_indice_l_ordre_du_depot(self):
        a, b, c = r"D:\x\a.mp4", r"D:\x\b.mp4", r"D:\x\c.mp4"
        self.assertEqual(dv.split_sides([a, b]), ([a], [b]))
        self.assertEqual(dv.split_sides([a, b, c]), ([a, c], [b]))
        self.assertEqual(dv.split_sides([a]), ([a], []))

    def test_ce_qui_n_est_pas_une_video_est_laisse(self):
        self.assertEqual(dv.dropped_videos([self.touch("calib.zip"), self.touch("mire.pdf"), ""]), [])

    def test_le_controleur_ouvre_la_fenetre_preremplie(self):
        source = (APP_ROOT / "src" / "controllers" / "session_controller.py").read_text(encoding="utf-8")
        slot = source[source.index("def requestImportFiles(self, paths)"):]
        slot = slot[:slot.index("    # ── Voir une vidéo avant de l'ajouter")]
        self.assertIn("dropped_videos.dropped_videos(paths)", slot)
        self.assertIn("self._set_status(NO_DROPPED_VIDEO_TEXT, NOTICE_WARNING)", slot)
        # Lot F : une seule paire suit le même chemin que plusieurs (le tableau
        # « Devient ») ; elle ne propose plus « Importer la mire » d'office.
        self.assertNotIn("self.requestVideoPickerWith(", slot)
        self.assertNotIn("len(lefts) <= 1", slot)
        self.assertIn("self.requestNewSession()", slot)
        self.assertIn("self.importFilesRequested.emit(lefts, rights)", slot)
        self.assertNotIn("addTakes(", slot, "rien n'est ajouté avant la validation de la fenêtre")


class CompteDesExportsTest(IsolatedDataTest):
    def package(self, name: str, kind: str | None, when: datetime) -> Path:
        folder = paths.exports_dir() / name
        folder.mkdir(parents=True)
        if kind is not None:
            summary = folder / sto.EXPORT_SUMMARY_FILE
            summary.write_text(json.dumps({"export_type": kind}), encoding="utf-8")
            os.utime(summary, (when.timestamp(), when.timestamp()))
        return folder

    def read(self, traced: int, traced_last: str, traced_at):
        fake = SimpleNamespace(_logs=[], _last_traced_at=None, _export_packages=sto.StorageController._export_packages)

        def traced_exports():
            fake._last_traced_at = traced_at
            return traced, traced_last

        fake._read_traced_exports = traced_exports
        return sto.StorageController._read_export_runs(fake)

    def test_cinq_exports_faits_cinq_comptes(self):
        # Tour du 17/12/2026 : deux paquets de tableaux, un jeu broutage, un
        # jeu de détection, un jeu de suivi ; la base n'en trace que trois.
        for i, kind in enumerate(("csv", "grazing", "coco", "tracking", "csv")):
            self.package(f"session_Rose Garden_{kind}_{i}", kind, datetime(2026, 12, 17, 22, 52, i))
        self.package(".session_en_cours.en-cours", "csv", datetime(2026, 12, 17, 23, 0, 0))
        count, last = self.read(3, "17/12/2026 à 22:52 · images du suivi (MOT)", datetime(2026, 12, 17, 22, 52, 2))
        self.assertEqual(count, 5)
        self.assertEqual(last, "17/12/2026 à 22:52 · tableaux CSV", "le dernier fait : des tableaux")

    def test_sans_dossier_le_compte_de_la_base_reste(self):
        self.assertEqual(self.read(3, "x", None), (3, "x"))
        # Base illisible : le dossier, lui, se compte toujours (aucun export).
        self.assertEqual(self.read(-1, "", None), (0, ""))

    def test_paquets_de_session_ont_leur_mot(self):
        self.assertEqual(sto.export_format_label("tracking"), "images du suivi")
        self.assertEqual(sto.export_format_label("grazing"), "jeu broutage")
        self.assertEqual(sto.export_format_label("csv"), "tableaux CSV")


class FakeAfterPaintApp(ac.AppController):
    """Seule la règle « l'écran d'abord » : aucun autre contrôleur construit."""

    def __init__(self):
        QObject.__init__(self)
        self._after_paint = []
        from PySide6.QtCore import QTimer

        self._paint_fallback = QTimer(self)
        self._paint_fallback.setSingleShot(True)
        self._paint_fallback.setInterval(ac.PAINT_FALLBACK_MS)
        self._paint_fallback.timeout.connect(self._run_after_paint)


class EcranDAbordTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, ms: int) -> None:
        from PySide6.QtTest import QTest

        QTest.qWait(ms)

    def test_sans_fenetre_le_travail_se_fait_tout_de_suite(self):
        app = FakeAfterPaintApp()
        done = []
        app.after_paint(lambda: done.append(1))
        self.assertEqual(done, [1])

    def test_avec_une_fenetre_le_travail_attend_l_image(self):
        app = FakeAfterPaintApp()
        asked = []
        app.paintRequested.connect(lambda: asked.append(1))
        done = []
        app.after_paint(lambda: done.append("a"))
        app.after_paint(lambda: done.append("b"))
        self.assertEqual(done, [], "rien avant que l'écran ait répondu")
        self.assertEqual(asked, [1, 1])
        app.framePresented()
        self.assertEqual(done, [], "jamais dans le rendu lui-même : au tour suivant")
        self.wait(30)
        self.assertEqual(done, ["a", "b"], "dans l'ordre des demandes")

    def test_fenetre_qui_ne_presente_pas_d_image(self):
        app = FakeAfterPaintApp()
        app.paintRequested.connect(lambda: None)
        done = []
        app.after_paint(lambda: done.append(1))
        self.wait(ac.PAINT_FALLBACK_MS + 150)
        self.assertEqual(done, [1], "fenêtre réduite : le travail part quand même")
        app.framePresented()
        self.wait(30)
        self.assertEqual(done, [1], "une seule fois")

    def test_les_relectures_d_une_page_partent_apres_son_affichage(self):
        source = (APP_ROOT / "src" / "controllers" / "app_controller.py").read_text(encoding="utf-8")
        setter = source[source.index("    def currentPage(self, page: int):"):source.index("    def _reload_page(")]
        self.assertLess(setter.index("self.currentPageChanged.emit()"),
                        setter.index("self.after_paint(lambda: self._reload_page(page, entry))"))
        for heavy in ("refreshAll()", "refresh_steps(", "_db_explorer.refresh()", "_tracks.refresh()", "_sessions.refresh",
                      "_after_measure_entry(", "loadCalibration()"):
            self.assertNotIn(heavy, setter, f"{heavy} retiendrait le clic")
        reload = source[source.index("    def _reload_page("):source.index("    # ── L'écran répond d'abord")]
        self.assertIn("if page != self._current_page:", reload)
        for heavy in ("self._data.refresh_steps(stats_wait=False)", "self._sessions.refresh",
                      "self._after_measure_entry(entry[\"video\"])", "self._measure.loadCalibration()"):
            self.assertIn(heavy, reload)
        # Lot F : explorateur de base et liste des pistes, lus par aucune page,
        # ne sont plus relus à l'entrée de Données (0,5 s de gel).
        for unread in ("self._db_explorer.refresh()", "self._tracks.refresh()"):
            self.assertNotIn(unread, reload)
        qml = "\n".join(p.read_text(encoding="utf-8") for p in (APP_ROOT / "qml").rglob("*.qml")
                        if "AquaMeasure" not in p.relative_to(APP_ROOT / "qml").parts)
        for context_name in ("DbExplorer.", "Tracks."):
            self.assertNotIn(context_name, qml, "une page les lit : les relire à l'entrée")

    def test_la_ligne_du_registre_s_affiche_avant_son_image(self):
        source = (APP_ROOT / "src" / "controllers" / "data_controller.py").read_text(encoding="utf-8")
        focus = source[source.index("    def focusRegistryRow(self, row: int):"):source.index("    def focusSelectedObservation(self):")]
        self.assertLess(focus.index("self.loadRegistryRow(row)"), focus.index("after_paint(show_frame)"))
        self.assertIn("if self._selected_ann_id == ann_id:", focus)


class UneSeuleEntreeVersUnePriseTest(unittest.TestCase):
    """Bouton d'étape, ligne de prise, « Mesurer la prise N », poisson du
    Bilan : la même séquence que l'onglet. La page et son chargement d'abord,
    la copie de l'établi ensuite (elle figeait l'écran d'où l'on venait)."""

    SOURCE = (APP_ROOT / "src" / "controllers" / "session_controller.py").read_text(encoding="utf-8")

    def body(self, start: str, end: str) -> str:
        text = self.SOURCE[self.SOURCE.index(start):]
        return text[:text.index(end)]

    def test_la_page_s_affiche_avant_la_copie_de_l_etabli(self):
        show = self.body("    def _show_take(", "    def _log_switch_report(")
        self.assertLess(show.index("self._begin_switch(target)"), show.rindex("return show()"))
        begin = self.body("    def _begin_switch(", "    def _after_loading_painted(")
        self.assertIn("self._after_loading_painted(lambda: self._run_switch(dict(target), flush))", begin)
        # Sans fenêtre (scripts, essais sans interface) : bascule immédiate, comme avant.
        self.assertIn("if _exposed_quick_window() is None:\n            return self._switch_context(target) and show()", show)

    def test_tous_les_boutons_passent_par_la_meme_entree(self):
        for start, end in (
            ("    def openTakeOnPage(", "    @Property(str, notify=checkingChanged)"),
            ("    def openNextTakeToMeasure(", "    @Slot"),
            ("    def _open_fish_row(", "    def _try_focus_fish("),
            ("    def openPairAt(", "    @Slot(int)\n    def openSessionAt("),
            ("    def _run_step(", "    @Slot()\n    def requestAddTakes("),
        ):
            body = self.body(start, end)
            self.assertIn("self._show_take(", body, start)
            self.assertNotIn("self._switch_context(target)", body,
                             f"{start} : la copie avant la page figeait la fenêtre")

    def test_le_poisson_du_bilan_attend_sa_prise(self):
        focus = self.body("    def _try_focus_fish(", "    def waitFishFocus(")
        self.assertLess(focus.index("if self._switching or"), focus.index('pending["tries"] += 1'))

    def test_un_seul_chargement_pour_tous_les_chemins(self):
        main = (APP_ROOT / "qml" / "Main.qml").read_text(encoding="utf-8")
        self.assertEqual(main.count("OpeningScreen {"), 1)
        block = main[main.index("OpeningScreen {"):]
        block = block[:block.index("\n            }\n") ]
        for part in ('objectName: "measurePageOpening"', "measureHost.waiting", "Sessions.contextLoading === true",
                     "Measure.opening === true", "Sessions.contextLoadingText"):
            self.assertIn(part, block)
        screen = (APP_ROOT / "qml" / "components" / "OpeningScreen.qml").read_text(encoding="utf-8")
        self.assertIn("AppLogoUrl", screen)
        self.assertEqual(screen.count("ProgressLine {"), 1, "la ligne d'attente commune, une seule")


if __name__ == "__main__":
    unittest.main()
