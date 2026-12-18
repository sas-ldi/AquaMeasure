"""Fin d'export dans l'application : vraie session, vrai script, vrai message.

Recette de bout en bout du 29/11 rejouée par `ProToolsController` (le bouton
de l'onglet Données), sur une base et des vidéos isolées :

- un poisson validé et un poisson non identifié sur la même image : la fin
  d'export dit « Export incomplet » et les images écartées de YOLO, jamais
  « exportée » sans réserve ;
- des événements posés sur la fiche, sans piste : l'export du suivi passe ;
- le nom accentué de la session reste dans le nom du dossier ;
- l'export tourne hors du fil de l'interface : celui-ci bat sans gel pendant
  tout l'export, progression comprise.
"""

from __future__ import annotations

import json
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QElapsedTimer, QTimer

from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402

SESSION_NAME = "Sortie d'Hélène - récif"
# Un battement du fil de l'interface toutes les 20 ms ; au-delà de ce trou,
# la fenêtre est figée (seuil de la recette de bout en bout : 200 ms).
HEARTBEAT_MS = 20
FREEZE_MS = 200


class _Heartbeat:
    """Plus long trou entre deux battements du fil de l'interface."""

    def __init__(self):
        self.clock = QElapsedTimer()
        self.longest = 0
        self.timer = QTimer()
        self.timer.setInterval(HEARTBEAT_MS)
        self.timer.timeout.connect(self._tick)

    def start(self):
        self.clock.start()
        self.timer.start()

    def _tick(self):
        self.longest = max(self.longest, self.clock.restart())

    def stop(self):
        self.timer.stop()


class ExportEndMessageTest(FingerprintBase):
    def setUp(self):
        super().setUp()
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.models import SpatialAnnotation, TaxonNode

        self.sid = fa.create_session(name=SESSION_NAME, site="Récif Nord",
                                     session_date="2026-11-29")["session_id"]
        self._attach(self.sid, "L1", "R1", frame_offset=0)
        self._attach(self.sid, "L2", "R2", frame_offset=0)
        self._select(self.sid)
        box = {"x1": 4.0, "y1": 4.0, "x2": 24.0, "y2": 20.0}
        other = {"x1": 34.0, "y1": 24.0, "x2": 60.0, "y2": 44.0}
        self.validated = fa.add_observation(self.videos["L1"], 5, box, source="manual",
                                            frame_ref="absolute", measurement_mm=92.0)["ann_id"]
        self.unknown = fa.add_observation(self.videos["L1"], 5, other, source="manual",
                                          frame_ref="absolute", measurement_mm=59.0)["ann_id"]
        self.alone = fa.add_observation(self.videos["L2"], 12, box, source="manual",
                                        frame_ref="absolute", measurement_mm=55.0)["ann_id"]
        with session_scope() as db:
            species = [row.id for row in db.query(TaxonNode).filter(TaxonNode.rank == "species")
                       .order_by(TaxonNode.id).limit(2)]
            for ann_id, taxon in ((self.validated, species[0]), (self.alone, species[1])):
                row = db.get(SpatialAnnotation, ann_id)
                row.taxon_node_id = taxon
                row.identification_status = "identified"
        from src.annodb.fish_events import add_fish_event

        with session_scope() as db:
            add_fish_event(db, annotation_id=self.validated, event_type="bite", frame_start=5)
            add_fish_event(db, annotation_id=self.alone, event_type="bite", frame_start=12)
        self.pro = self.ctrl.proTools()
        # Paquets écrits dans le dossier du test, jamais dans les exports de
        # l'application ; ils repartent avec lui (disque presque plein).
        self.exports = self.root / "exports"
        self.exports.mkdir()
        exports_root = patch.object(self.pro, "_export_root", return_value=self.exports)
        exports_root.start()
        self.addCleanup(exports_root.stop)

    def _export(self, fmt: str) -> tuple[dict, int]:
        self.pro.sessionExportFormat = fmt
        beat = _Heartbeat()
        beat.start()
        self.pro.exportSession(self.sid)
        end = time.monotonic() + 300
        while (self.pro.busy or self.pro.lastExport["status"] in ("idle", "running")) \
                and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self._pump()
        beat.stop()
        return dict(self.pro.lastExport), beat.longest

    def test_images_des_poissons_fin_honnete_et_sans_gel(self):
        state, longest = self._export("coco")
        self.assertEqual(state["status"], "success", state)
        self.assertTrue(state["incomplete"], state)
        self.assertTrue(state["warning"].startswith("Export incomplet : "), state["warning"])
        self.assertIn("1 image écartée de YOLO : un poisson n'y est pas identifié", state["warning"])
        directory = Path(state["directory"])
        self.assertEqual(directory.parent, self.exports)
        self.assertTrue(directory.name.startswith(f"session_{SESSION_NAME}_coco_"), directory.name)
        train = list(directory.rglob("yolo/images/train/*.jpg"))
        self.assertEqual(len(train), 1, "le poisson validé seul reste en entraînement")
        self.assertLess(longest, FREEZE_MS, f"fil de l'interface figé {longest} ms pendant l'export")

    def test_images_du_suivi_avec_evenements_de_fiche_sans_piste(self):
        state, longest = self._export("tracking")
        self.assertEqual(state["status"], "success", state)
        self.assertNotIn("Ni piste", state["error"])
        # Deux événements ne remplissent pas trois sous-ensembles : l'export
        # le dit (règle du 29/11, une image d'événement = un sous-ensemble).
        self.assertTrue(state["incomplete"], state)
        self.assertIn("Export incomplet", state["warning"])
        self.assertIn("Aucune piste dans ces vidéos", state["warning"])
        payload = json.loads(next(Path(state["directory"]).rglob("coco_vid.json"))
                             .read_text(encoding="utf-8"))
        self.assertEqual(len(payload["events"]), 2)
        self.assertLess(longest, FREEZE_MS, f"fil de l'interface figé {longest} ms pendant l'export")

    def test_message_sans_reserve_quand_tout_est_la(self):
        out = self.root / "complet"
        out.mkdir()
        self.pro._record_export_result(0, json.dumps({"output_path": str(out)}))
        self.assertEqual(self.pro.lastExport["status"], "success")
        self.assertFalse(self.pro.lastExport["incomplete"])
        self.assertEqual(self.pro.lastExport["warning"], "")


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
