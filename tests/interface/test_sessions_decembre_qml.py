"""Lot F de décembre 2026 dans la vraie page Sessions (clics réels).

- La case d'une carte se coche sans ouvrir la session (jeu du 07/12 : le clic
  ouvrait la session) ; deux cases cochées : « Bilan de ces sessions ».
- Le bilan de plusieurs sessions est le même composant, « Par session », et
  chaque ligne mène à sa session.
- Bilan d'une session : « Apprendre de cette session » (lot R : ce qui est
  appris et « Annuler » sont dans le rail de Mesure).
"""

from __future__ import annotations

import json
import unittest
import uuid

from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest

from interface.test_session_list import RealPageCase, tree


class SessionsDecembreQmlTest(RealPageCase):
    def card_named(self, window, name: str):
        for card in self.visible(window, "sessionCard"):
            model = card.property("model")
            if model is not None and str(model.property("name")) == name:
                return card
        self.fail(f"carte « {name} » absente")

    def under(self, item, name: str):
        return [o for o in self._under(item) if o.objectName() == name]

    def add_fish(self, sid: str, left: str, right: str, count: int) -> None:
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.models import SpatialAnnotation, TaxonNode

        fa.add_takes(sid, [(left, right)])
        media = fa.get_session(sid)["pairs"][0]["left_media_id"]
        with session_scope() as db:
            if db.get(TaxonNode, "espece-qml") is None:
                db.add(TaxonNode(id="espece-qml", rank="species", scientific_name="Pisces qml",
                                 common_name="Poisson d'essai"))
                db.flush()
            for index in range(count):
                db.add(SpatialAnnotation(
                    id=str(uuid.uuid4()), media_id=media, frame_index=index, frame_ref="absolute",
                    geom_type="bbox", geometry_json=json.dumps({"x_min": 1, "y_min": 1, "x_max": 9, "y_max": 9}),
                    taxon_node_id="espece-qml", source="validated", identification_status="identified",
                    measurement_mm=120.0 + index,
                ))

    def test_cocher_sans_ouvrir_puis_bilan_de_ces_sessions(self):
        from interface.test_session_list import _write_video

        ids = {"a": self.create("Sortie A", "Nosy Ve", "2026-11-25"),
               "b": self.create("Sortie B", "Ifaty", "2026-11-26")}
        videos = {}
        for shade, name in enumerate(("GA", "DA", "GB", "DB")):
            path = self.root / "disque" / f"{name}.MP4"
            _write_video(path, 12, 30 * shade)
            videos[name] = str(path)
        self.add_fish(ids["a"], videos["GA"], videos["DA"], 2)
        self.add_fish(ids["b"], videos["GB"], videos["DB"], 3)
        window = self.page(1366, 768)
        self.sessions.refresh()
        QTest.qWait(200)
        before = self.sessions.selectedId
        for key in ("a", "b"):
            card = self.card_named(window, f"Sortie {key.upper()}")
            check = self.under(card, "sessionCheck")[0]
            self.click(window, check)
        self.assertEqual(self.sessions.selectedId, before, "la case ne choisit pas la session")
        self.assertEqual(sorted(self.listing.checkedIds), sorted(ids.values()))
        button = self.one(window, "multiReportButton")
        self.click(window, button)
        self.assertTrue(self.sessions.waitMultiReport(20))
        QTest.qWait(300)
        self.assertTrue(self.one(window, "multiReportView").isVisible())
        self.assertEqual(self.one(window, "multiReportTitle").property("text"), "Bilan de 2 sessions")
        rows = self.visible(window, "reportTakeRow")
        rows.sort(key=lambda r: r.mapToScene(QPointF(0, 0)).y())
        self.assertEqual(len(rows), 2)
        names = [str(self.under(r, "reportTakeName")[0].property("text")) for r in rows]
        self.assertEqual(sorted(names), ["Sortie A", "Sortie B"])
        tiles = self.one(window, "tileFish")
        self.assertEqual(str(self.under(tiles, "tileValue")[0].property("text")), "5")
        # Une ligne mène à sa session, sur son bilan.
        target = rows[names.index("Sortie B")]
        # La ligne est plus bas dans le bilan : on y fait défiler la vue.
        flick = self.one(window, "multiReportView")
        top = flick.mapToScene(QPointF(0, 0)).y()
        below = target.mapToScene(QPointF(0, 0)).y() - top - flick.height() / 2
        flick.setProperty("contentY", float(flick.property("contentY")) + max(0.0, below))
        QTest.qWait(200)
        self.click(window, self.under(target, "reportOpenSession")[0])
        QTest.qWait(300)
        self.assertTrue(self.sessions.waitReport(20))
        self.assertEqual(self.sessions.selectedId, ids["b"])
        self.assertFalse(self.sessions.multiReportActive)
        self.assertFalse(self.visible(window, "multiReportView"))
        self.assertEqual(self.warnings, [])

    def test_bilan_dit_ce_que_fishial_a_appris_et_propose_d_apprendre(self):
        from interface.test_session_list import _write_video

        sid = self.create("Sortie C", "Toliara", "2026-11-27")
        videos = {}
        for shade, name in enumerate(("GC", "DC")):
            path = self.root / "disque" / f"{name}.MP4"
            _write_video(path, 12, 30 * shade)
            videos[name] = str(path)
        self.add_fish(sid, videos["GC"], videos["DC"], 3)
        window = self.page(1366, 768)
        self.select(sid)
        QTest.qWait(200)
        self.click(window, self.one(window, "tabReport"))
        self.assertTrue(self.sessions.waitReport(20))
        QTest.qWait(300)
        row = self.one(window, "reportLearningRow")
        # Lot R : la ligne ne garde que le geste propre au bilan ; ce qui est
        # appris et « Annuler » se lisent dans le rail de Mesure.
        self.assertEqual(str(self.under(row, "reportLearningText")[0].property("text")), "")
        self.assertEqual(self.under(row, "reportLearningUndo"), [])
        learn = self.under(row, "reportLearnButton")[0]
        self.assertTrue(learn.isVisible())
        self.assertEqual(str(learn.property("text")), "Apprendre de cette session (3 poissons)")
        learned = []
        self.sessions._session_learner = lambda ann_id, session_id: learned.append(ann_id) or {"ok": True}
        self.click(window, learn)
        self.assertTrue(self.sessions.waitLearning(20))
        self.assertEqual(len(learned), 3)
        # Le bilan se recalcule après l'apprentissage : fini avant de fermer.
        self.assertTrue(self.sessions.waitReport(20))
        QTest.qWait(200)
        self.assertEqual(self.warnings, [])


if __name__ == "__main__":
    unittest.main()
