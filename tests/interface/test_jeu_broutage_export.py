"""Jeu broutage (D19) dans l'application : le choix, le bouton, la fin dite.

Sur le vrai `ProToolsController` (le bouton de Données > Session), une base et
des vidéos isolées : deux prises, un poisson suivi par prise avec un broutage
et une bouchée, un instant posé sur un poisson sans piste. La fin d'export dit
ce que contient le jeu (`lastExport.note`) et ce qui n'a pas pu entrer
(`lastExport.warning`, « Export incomplet ») ; un jeu sans aucun exemple est un
échec dit, jamais « exporté ». Le choix « Jeu broutage » est dans le composant
des choix d'export, donc aussi dans « Exporter ces sessions ».
"""

from __future__ import annotations

import json
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QUrl  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402
from interface.test_lot_fc_videos import APP_ROOT  # noqa: E402

SESSION_NAME = "Broutage d'Hélène"


class GrazingExportEndTest(FingerprintBase):
    def setUp(self):
        super().setUp()
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.fish_events import add_fish_event
        from src.annodb.models import MediaAsset, TemporalEvent, Track, TrackSample

        self.sid = fa.create_session(name=SESSION_NAME, site="Récif Nord",
                                     session_date="2026-12-07")["session_id"]
        self._attach(self.sid, "L1", "R1", frame_offset=0)
        self._attach(self.sid, "L2", "R2", frame_offset=0)
        self._select(self.sid)
        with session_scope() as db:
            media = {Path(m.rel_path).stem: m.id for m in db.query(MediaAsset)}
            for number, name in enumerate(("L1", "L2"), start=1):
                track = Track(id=f"piste-{name}", media_id=media[name], external_track_id=number,
                              first_frame=0, last_frame=38, source="manual")
                db.add(track)
                db.flush()
                for frame in range(0, 39, 2):
                    db.add(TrackSample(track_id=track.id, frame_index=frame, cx=20.0, cy=20.0,
                                       bbox_json=json.dumps({"x_min": 10, "y_min": 10,
                                                             "x_max": 30, "y_max": 30}),
                                       origin="keyframe"))
                db.add(TemporalEvent(id=f"broutage-{name}", track_id=track.id, event_type="grazing",
                                     frame_start=4, frame_end=12, frame_ref="absolute", source="manual"))
                db.add(TemporalEvent(id=f"bouchee-{name}", track_id=track.id, event_type="bite",
                                     frame_start=20, frame_end=20, frame_ref="absolute", source="manual"))
        self.lone = fa.add_observation(self.videos["L1"], 30, {"x1": 40.0, "y1": 4.0, "x2": 60.0, "y2": 20.0},
                                       source="manual", frame_ref="absolute", measurement_mm=80.0)["ann_id"]
        with session_scope() as db:
            add_fish_event(db, annotation_id=self.lone, event_type="bite", frame_start=31)
        self.pro = self.ctrl.proTools()
        self.exports = self.root / "exports"
        self.exports.mkdir()
        exports_root = patch.object(self.pro, "_export_root", return_value=self.exports)
        exports_root.start()
        self.addCleanup(exports_root.stop)

    def _export(self) -> dict:
        self.pro.sessionExportFormat = "grazing"
        self.assertEqual(self.pro.sessionExportFormat, "grazing")
        self.pro.exportSession(self.sid)
        end = time.monotonic() + 300
        while (self.pro.busy or self.pro.lastExport["status"] in ("idle", "running")) \
                and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self._pump()
        return dict(self.pro.lastExport)

    def test_fin_dit_le_contenu_et_ce_qui_manque(self):
        state = self._export()
        self.assertEqual(state["status"], "success", state)
        directory = Path(state["directory"])
        self.assertTrue(directory.name.startswith(f"session_{SESSION_NAME}_broutage_"), directory.name)
        # Ce que contient le jeu, en clair : 2 broutages, 2 bouchées.
        self.assertIn("Jeu broutage : ", state["note"])
        self.assertIn("2 broutage", state["note"])
        self.assertIn("2 bouchée", state["note"])
        # Ce qui manque : l'instant sans piste, et deux prises ne remplissent
        # pas trois sous-ensembles.
        self.assertTrue(state["incomplete"], state)
        self.assertTrue(state["warning"].startswith("Export incomplet : "), state["warning"])
        self.assertIn("poisson sans piste : 1", state["warning"])
        self.assertIn("aucun exemple en", state["warning"])
        for name in ("segments.jsonl", "segments.csv", "pistes.csv", "hors_jeu.csv", "LISEZ-MOI.txt"):
            self.assertTrue((directory / name).is_file(), name)
        self.assertFalse(any(p.name.endswith(".en-cours") for p in self.exports.iterdir()))

    def test_sans_piste_l_application_dit_aucune_piste(self):
        """Suivi en échec (07/12) : un broutage sur la fiche seulement, jamais un jeu vide réussi."""
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.fish_events import add_fish_event

        sid = fa.create_session(name="Sans suivi", site="Récif", session_date="2026-12-07")["session_id"]
        self._attach(sid, "ML", "MR", frame_offset=0)
        nu = fa.add_observation(self.videos["ML"], 2, {"x1": 4.0, "y1": 4.0, "x2": 20.0, "y2": 20.0},
                                source="manual", frame_ref="absolute", measurement_mm=70.0)["ann_id"]
        with session_scope() as db:
            add_fish_event(db, annotation_id=nu, event_type="grazing", frame_start=2, frame_end=18)
        self.sid = sid
        state = self._export()
        self.assertEqual(state["status"], "error", state)
        self.assertTrue(state["error"].startswith("Jeu broutage non créé : Aucune piste dans ces vidéos"),
                        state["error"])
        self.assertEqual(state["note"], "")
        self.assertEqual(list(self.exports.iterdir()), [])

    def test_aucun_exemple_est_un_echec_dit(self):
        output = (
            "Traceback (most recent call last):\n  File \"export_session.py\", line 1\n"
            "src.annodb.export_grazing.GrazingExportError: Aucun exemple de broutage, de bouchée "
            "ou d'autre événement sur une piste utilisable : 1 événement hors du jeu "
            "(poisson sans piste : 1). Rien n'a été gardé.\n"
        )
        self.pro._record_export_result(1, output)
        self.assertEqual(self.pro.lastExport["status"], "error")
        self.assertTrue(self.pro.lastExport["error"].startswith("Jeu broutage non créé : Aucun exemple"),
                        self.pro.lastExport["error"])
        self.assertEqual(self.pro.lastExport["note"], "")


def _find_item(item, name):
    """Élément visuel par son nom (les délégués d'un Repeater compris)."""
    if item is None:
        return None
    if item.objectName() == name:
        return item
    for child in item.childItems():
        found = _find_item(child, name)
        if found is not None:
            return found
    return None


class GrazingChoiceQmlTest(FingerprintBase):
    def _window(self, body: str):
        engine = QQmlApplicationEngine()
        import main as app_main

        engine.addImportPath(str(app_main._prepare_qml_module(APP_ROOT)))
        context = engine.rootContext()
        c = self.ctrl
        for name, value in (
            ("App", c), ("Device", c.device()), ("Sync", c.sync()), ("Calib", c.calibration()),
            ("Measure", c.measure()), ("Settings", c.settings()), ("Fish", c.fish()),
            ("Detectors", c.detectors()), ("Data", c.data()), ("DbExplorer", c.dbExplorer()),
            ("Sessions", c.sessions()), ("Annotator", c.annotator()), ("ProTools", c.proTools()),
            ("Tracks", c.tracks()), ("Storage", c.storage()),
            ("AppLogoUrl", QUrl()), ("AppSansFont", "Segoe UI"), ("AppMonoFont", "Consolas"),
        ):
            context.setContextProperty(name, value)
        component = QQmlComponent(engine)
        component.setData(body.encode(), QUrl("inline:jeu-broutage.qml"))
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [str(error) for error in component.errors()])
        window.show()
        QTest.qWait(80)
        self.addCleanup(lambda: (window.close(), window.deleteLater(), component.deleteLater()))
        self._engine = engine
        return window

    def test_choix_jeu_broutage_choisi_d_un_clic_et_bouton_qui_le_dit(self):
        sid = self._create()
        self._attach(sid, "L1", "R1", frame_offset=0)
        self._select(sid)
        window = self._window(
            "import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
            "Window { width: 1366; height: 768; DataExportTab { anchors.fill: parent } }"
        )
        selector = window.findChild(QQuickItem, "sessionExportFormatSelector")
        choice = _find_item(selector, "exportChoice_grazing")
        self.assertIsNotNone(choice, "le choix « Jeu broutage » est à côté des autres exports")
        self.assertIn("Jeu broutage", choice.property("modelData")["label"])
        self.assertIn("listé à part", choice.property("modelData")["tip"])
        self.assertNotIn("—", choice.property("modelData")["tip"])
        self.ctrl.proTools().sessionExportFormat = "grazing"
        self._pump()
        self.assertTrue(choice.property("current"))
        button = window.findChild(QObject, "sessionExportButton")
        self.assertEqual(button.property("text"), "Exporter le jeu broutage")
        # Ni piste ni événement : le bouton dit pourquoi il attend.
        self.assertFalse(button.property("requires"))
        self.assertIn("Suivez un poisson", button.property("disabledReason"))
        # Densité réglable, dans les réglages avancés, seulement pour ce jeu.
        row = window.findChild(QQuickItem, "grazingDensityRow")
        self.assertIsNotNone(row)
        spin = window.findChild(QQuickItem, "grazingDensitySpin")
        self.assertEqual(spin.property("value"), 1)
        self.ctrl.proTools().sessionExportFormat = "csv"
        self._pump()
        self.assertFalse(row.property("visible"))

    def test_densite_passee_au_script_et_bornee(self):
        pro = self.ctrl.proTools()
        pro.grazingImagesPerSecond = 0
        self.assertEqual(pro.grazingImagesPerSecond, 1)
        pro.grazingImagesPerSecond = 3
        calls = []
        with patch.object(pro, "_run_script", lambda script, args, **kw: calls.append(args)):
            pro._pending_session_ids = ["s1"]
            pro.sessionExportFormat = "grazing"
            pro._start_session_export(allow_missing=False)
            pro.sessionExportFormat = "tracking"
            pro._start_session_export(allow_missing=False)
        grazing, tracking = calls
        self.assertEqual(grazing[grazing.index("--images-par-seconde") + 1], "3")
        self.assertNotIn("--images-par-seconde", tracking)
        pro.sessionExportFormat = "csv"


if __name__ == "__main__":
    unittest.main()
