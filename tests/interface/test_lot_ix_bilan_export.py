"""Lots I (bilan d'une session) et X (exports pour réentraîner), côté application.

Vrai `AppController`, données isolées (voir `test_lot_fc_videos`) :

- bilan calculé hors du fil de l'interface, une seule source, rafraîchi quand
  un poisson ou un événement change ;
- « Ouvrir dans la vidéo » : la bonne prise, la bonne image, le poisson choisi ;
- histogramme dessiné sur les données de démonstration ;
- sessions cochées ou filtrées pour un export groupé ;
- export : progression lue, annulation qui retire le dossier temporaire.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject, QUrl
from PySide6.QtQml import QQmlComponent

from interface.test_lot_fc_empreintes import APP_ROOT, REAL_THREAD, FingerprintBase, sc  # noqa: E402
from src.controllers.app_controller import PAGE_MEASURE, PAGE_SESSIONS  # noqa: E402
from src.controllers import pro_tools_controller as pro_module  # noqa: E402


def _add_fish(path: str, frame: int, length: float) -> str:
    import fish_annotate as fa

    out = fa.add_observation(
        path, frame, {"x1": 10.0, "y1": 8.0, "x2": 40.0, "y2": 30.0},
        source="manual", frame_ref="absolute", measurement_mm=length,
    )
    return out["ann_id"]


class ReportTest(FingerprintBase):
    def _session_with_fish(self):
        sid, (first, second) = self._two_takes()
        a = _add_fish(self.videos["L1"], 5, 120.0)
        b = _add_fish(self.videos["L2"], 12, 180.0)
        import fish_annotate as fa

        fa.toggle_observation_behavior(b, "bite")
        return sid, first, second, a, b

    def test_bilan_hors_du_fil_et_rafraichi(self):
        sid, first, second, a, b = self._session_with_fish()
        self._select(sid)
        threads = []
        from src.annodb import session_summary

        real = session_summary.session_summary

        def spy(db, session_id):
            threads.append(threading.current_thread() is threading.main_thread())
            return real(db, session_id)

        with patch("src.controllers.session_controller.threading.Thread", REAL_THREAD), \
                patch.object(session_summary, "session_summary", spy):
            self.assertEqual(self.sessions.report, {}, "rien avant l'affichage du bilan")
            self.sessions.refreshReport()
            self.assertTrue(self.sessions.reportLoading)
            self.assertTrue(self.sessions.waitReport(20))
            report = self.sessions.report
            self.assertEqual(report["fish_count"], 2)
            self.assertEqual(report["event_count"], 1)
            self.assertEqual([t["fish_count"] for t in report["takes"]], [1, 1])
            self.assertEqual(report["median_length_mm"], 150.0)
            # Même source que la liste des sessions.
            self.assertEqual(self.sessions.selectedEventCount, report["event_count"])
            self.assertEqual(self.sessions.selectedObservationCount, report["fish_count"])
            # Un poisson et un événement de plus : le bilan suit.
            c = _add_fish(self.videos["L2"], 20, 140.0)
            import fish_annotate as fa

            fa.toggle_observation_behavior(c, "bite")
            self.ctrl.data().registryChanged.emit()
            time.sleep(0.05)
            self.assertTrue(self.sessions.waitReport(20))
            self.assertEqual(self.sessions.report["fish_count"], 3)
            self.assertEqual(self.sessions.report["event_count"], 2)
        self.assertTrue(threads)
        self.assertFalse(any(threads), "jamais sur le fil de l'interface")
        self.assertFalse(self.sessions.reportLoading)

    def test_ouvrir_dans_la_video_bonne_prise_bonne_image(self):
        sid, first, second, a, b = self._session_with_fish()
        self._select(sid)
        self._open_take(first)
        self.sessions.refreshReport()
        self.assertTrue(self.sessions.waitReport(20))
        self.ctrl.currentPage = PAGE_SESSIONS
        self.sessions.openFish(b)
        self.assertTrue(self.sessions.waitFishFocus(20))
        self._pump(10)
        self.assertEqual(sc.read_active()["pair_id"], second, "la prise du poisson")
        self.assertEqual(self.ctrl.currentPage, PAGE_MEASURE)
        measure = self.ctrl.measure()
        self.assertEqual(measure.leftAbsFrameAt(measure.frameIndex), 12, "l'image du poisson")
        self.assertEqual(self.ctrl.data().selectedAnnId, b, "le poisson sélectionné")
        # Retour au premier poisson, sur l'autre prise.
        self.sessions.openFish(a)
        self.assertTrue(self.sessions.waitFishFocus(20))
        self._pump(10)
        self.assertEqual(sc.read_active()["pair_id"], first)
        self.assertEqual(measure.leftAbsFrameAt(measure.frameIndex), 5)
        self.assertEqual(self.ctrl.data().selectedAnnId, a)

    def test_poisson_inconnu_refuse_avec_message(self):
        sid, *_rest = self._session_with_fish()
        self._select(sid)
        self.sessions.refreshReport()
        self.sessions.waitReport(20)
        self.assertFalse(self.sessions.openFish("inexistant"))
        self.assertIn("introuvable", self.sessions.statusText)


class HistogramQmlTest(FingerprintBase):
    def test_histogramme_dessine_les_donnees_de_demo(self):
        from PySide6.QtQml import QQmlApplicationEngine
        # Type Python de la fenêtre Qt Quick (sans lui, `QWindow` sans grabWindow).
        from PySide6.QtQuick import QQuickWindow  # noqa: F401

        sys.path.insert(0, str(APP_ROOT.parent / "annotations"))
        from src.annodb.session_summary import length_histogram

        lengths = [112, 131, 149, 152, 166, 171, 178, 183, 190, 196, 204, 211, 238,
                   244, 262, 281, 288, 305, 322, 347, 362, 388]
        hist = length_histogram(lengths)
        engine = QQmlApplicationEngine()
        import main as app_main

        qml_root = app_main._prepare_qml_module(APP_ROOT)
        engine.addImportPath(str(qml_root))
        page = self.root / "histogramme.qml"
        page.write_text(
            "import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
            "Window { width: 520; height: 260; color: '#11181f'\n"
            "  LengthHistogram { objectName: 'h'; anchors.fill: parent; anchors.margins: 10 } }\n",
            encoding="utf-8",
        )
        engine.load(QUrl.fromLocalFile(str(page)))
        self.assertTrue(engine.rootObjects())
        window = engine.rootObjects()[0]
        histogram = window.findChild(QObject, "h")
        histogram.setProperty("bins", hist["bins"])
        window.show()
        self._pump(20)
        time.sleep(0.2)
        self._pump(20)
        self.assertEqual(histogram.property("maxCount"), max(b["count"] for b in hist["bins"]))
        self.assertGreaterEqual(histogram.property("yTop"), histogram.property("maxCount"))
        image = window.grabWindow()
        # Des barres de la couleur d'accent sont peintes dans la zone du graphe.
        accent = 0
        for x in range(40, image.width() - 4, 4):
            for y in range(10, image.height() - 40, 4):
                color = image.pixelColor(x, y)
                if color.blue() > 200 and color.red() < 80:
                    accent += 1
        self.assertGreater(accent, 50, "barres dessinées")
        window.close()
        window.deleteLater()


class MultiExportTest(FingerprintBase):
    def test_sessions_cochees_puis_filtre_actif(self):
        ids = [self._create(site) for site in ("Récif Alpha", "Lagon Beta", "Passe Gamma")]
        self.sessions.refresh()
        self._pump()
        listing = self.sessions.sessionList
        self.assertEqual(list(listing.exportIds), [])
        listing.toggleChecked(ids[0])
        listing.toggleChecked(ids[2])
        self.assertEqual(sorted(listing.exportIds), sorted([ids[0], ids[2]]))
        self.assertEqual(listing.exportScope, "checked")
        listing.clearChecked()
        listing.search = "beta"
        self.assertEqual(list(listing.exportIds), [ids[1]])
        self.assertEqual(listing.exportScope, "filtered")
        listing.search = ""
        pro = self.ctrl.proTools()
        with patch.object(pro, "_load_session_preview", return_value={"missing_media": []}), \
                patch.object(pro, "_run_script") as run:
            pro.exportSessions(ids)
        args = run.call_args.args[1]
        self.assertEqual([args[i + 1] for i, a in enumerate(args) if a == "--session"], ids)
        self.assertEqual(run.call_args.kwargs["export_kind"], pro_module.SESSIONS_EXPORT_KIND)
        for flag, value in (("--train", "70"), ("--val", "15"), ("--test", "15"), ("--seed", "42")):
            self.assertEqual(args[args.index(flag) + 1], value)

    def test_page_sessions_porte_la_barre_d_export_groupe(self):
        source = (APP_ROOT / "qml" / "pages" / "SessionsPage.qml").read_text(encoding="utf-8")
        self.assertIn('qsTr("Exporter ces sessions")', source)
        self.assertIn("ProTools.exportSessions(multiExportDialog.ids)", source)
        self.assertIn("toggleChecked(String(card.model.sessionId))", source)


class ExportProgressCancelTest(unittest.TestCase):
    def setUp(self):
        from PySide6.QtCore import QCoreApplication

        self.app = QCoreApplication.instance()
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_ix_cancel_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _controller(self, script: str):
        scripts = self.root / "fv" / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        (scripts / "export_session.py").write_text(script, encoding="utf-8")
        exports = self.root / "exports"
        exports.mkdir(exist_ok=True)
        pro = pro_module.ProToolsController()
        patches = (
            patch.object(pro, "_fv_root", return_value=self.root / "fv"),
            patch.object(pro, "_python_exe", return_value=sys.executable),
            patch.object(pro, "_export_root", return_value=exports),
            patch.object(pro, "_load_session_preview", return_value={"missing_media": []}),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return pro, exports

    def _wait(self, pro, cond, timeout=15.0):
        end = time.monotonic() + timeout
        while not cond() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        return cond()

    def test_progression_puis_annulation_sans_dossier_restant(self):
        script = (
            "import sys, time, pathlib\n"
            "sys.stdout.reconfigure(encoding='utf-8')\n"
            f"root = pathlib.Path(r'{self.root / 'exports'}')\n"
            "temp = root / '.session_essai_coco.en-cours'\n"
            "temp.mkdir()\n"
            "(temp / 'images').mkdir()\n"
            "print('DOSSIER_TEMPORAIRE ' + str(temp), flush=True)\n"
            "print('PROGRESSION 40 Images : 4 sur 10', flush=True)\n"
            "time.sleep(30)\n"
        )
        pro, exports = self._controller(script)
        pro.exportSession("session-1")
        self.assertTrue(self._wait(pro, lambda: pro.exportProgress >= 0.4))
        self.assertEqual(pro.exportProgressText, "Images : 4 sur 10")
        self.assertTrue((exports / ".session_essai_coco.en-cours").is_dir())
        pro.cancelExport()
        self.assertTrue(self._wait(pro, lambda: not pro.busy))
        self.assertEqual(pro.lastExport["status"], "cancelled")
        self.assertIn("annulé", pro.lastExport["error"])
        self.assertEqual(list(exports.iterdir()), [], "aucun dossier, ni temporaire ni final")

    def test_dossier_hors_des_exports_jamais_efface(self):
        outside = self.root / "ailleurs" / ".piege.en-cours"
        outside.mkdir(parents=True)
        script = (
            "import time\n"
            f"print('DOSSIER_TEMPORAIRE ' + r'{outside}', flush=True)\n"
            "time.sleep(30)\n"
        )
        pro, _exports = self._controller(script)
        pro.exportSession("session-1")
        self.assertTrue(self._wait(pro, lambda: bool(pro._export_temp_dir)))
        pro.cancelExport()
        self.assertTrue(self._wait(pro, lambda: not pro.busy))
        self.assertTrue(outside.is_dir())

    def test_avertissement_de_decoupage_dit_a_l_utilisateur(self):
        out = self.root / "fini"
        out.mkdir()
        pro = pro_module.ProToolsController()
        pro._record_export_result(0, json.dumps({
            "output_path": str(out),
            "split_warning": "Trop peu d'images pour remplir entraînement, validation et test",
        }))
        self.assertEqual(pro.lastExport["status"], "success")
        self.assertIn("Trop peu d'images", pro.lastExport["warning"])


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    suite = unittest.TestSuite()
    for case in (ReportTest, HistogramQmlTest, MultiExportTest, ExportProgressCancelTest):
        names = [n for n in loader.getTestCaseNames(case) if n in case.__dict__]
        suite.addTests(case(n) for n in names)
    return suite


if __name__ == "__main__":
    unittest.main()
