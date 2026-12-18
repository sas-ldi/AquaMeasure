"""Bilan : une longueur douteuse se voit douteuse (recette finale du 29/11/2026).

Capture `04a-bilan-*` : 92 926,3 mm, gardée « quand même » dans la fiche,
s'affichait au bilan comme une longueur normale ; l'histogramme allait de
400 à 92 800 mm et la moyenne de son espèce valait 92 926 mm.

Vrai `AppController`, vraie base isolée, vrai bilan (`annodb.session_summary`)
sur la session de la recette : 554,1 mm, 590,3 mm et 92 926,3 mm. La longueur
douteuse est marquée (couleur d'alerte, raison en infobulle), comptée à part
(une seule fois, carte Longueurs) et exclue par défaut de la médiane, des
moyennes et de l'histogramme ; « Inclure » l'y remet, « Exclure » l'en
retire.
"""

from __future__ import annotations

import json
import unittest
import uuid

from PySide6.QtCore import QObject, QPointF, QUrl
from PySide6.QtQml import QQmlComponent
from PySide6.QtTest import QTest

from interface import test_simple_session_export_qml as base

LENGTHS = (554.1, 590.3, 92926.3)   # recette du 29/11 : la troisième est douteuse
SPECIES = ("Acanthurus chirurgus", "Chromis atripectoralis", "Chromis atripectoralis")


def _tree(item):
    stack = [item]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.childItems())


class BilanLongueursDouteusesQmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.SimpleSessionExportQmlTest.setUpClass.__func__(cls)
        cls._seed()

    @classmethod
    def tearDownClass(cls):
        cls.controller.sessions().shutdown()
        base.SimpleSessionExportQmlTest.tearDownClass.__func__(cls)

    @classmethod
    def _seed(cls):
        from src.annodb import sessions as sm
        from src.annodb.connection import session_scope
        from src.annodb.models import MediaAsset, Project, SpatialAnnotation, TaxonNode
        from src.annodb.spatial import make_bbox_geometry

        with session_scope() as db:
            project = Project(id=str(uuid.uuid4()), name="bilan-douteuses")
            db.add(project)
            db.add(TaxonNode(id="t-acan", rank="species", scientific_name=SPECIES[0]))
            db.add(TaxonNode(id="t-chro", rank="species", scientific_name=SPECIES[1]))
            db.flush()
            sid = sm.create_session(db, name="Sortie d'Hélène", site="Récif Nord",
                                    session_date="2026-11-29").id
            mids = []
            for side in ("g", "d"):
                mid = str(uuid.uuid4())
                db.add(MediaAsset(id=mid, project_id=project.id, media_type="video",
                                  rel_path=f"absent/{side}.avi", width=160, height=120,
                                  fps=10.0, frame_count=60))
                db.flush()
                mids.append(mid)
            sm.attach_media_pair(db, sid, left_media_id=mids[0], right_media_id=mids[1], frame_offset=0)
            geom = json.dumps(make_bbox_geometry(20, 20, 80, 60, space="raw", ref_width=160, ref_height=120))
            cls.ann = []
            for frame, (taxon, mm) in enumerate(zip(("t-acan", "t-chro", "t-chro"), LENGTHS)):
                ann_id = str(uuid.uuid4())
                cls.ann.append(ann_id)
                db.add(SpatialAnnotation(
                    id=ann_id, media_id=mids[0], frame_index=2 + frame, frame_ref="absolute",
                    geom_type="bbox", geometry_json=geom, taxon_node_id=taxon, source="manual",
                    identification_status="identified", measurement_mm=mm))
        cls.session_id = sid

    def setUp(self):
        sessions = self.controller.sessions()
        sessions.refresh()
        for row in range(20):
            sessions.selectSession(row)
            if sessions.selectedId == self.session_id:
                break
        self.assertEqual(sessions.selectedId, self.session_id)
        sessions.refreshReport()
        self.assertTrue(sessions.waitReport(20))
        self.theme = self.engine.singletonInstance("AquaMeasure", "Theme")
        self.window = self._window(
            "Flickable { anchors.fill: parent; contentHeight: r.implicitHeight\n"
            "  SessionReport { id: r; objectName: 'r'; width: parent.width; report: Sessions.report } }",
            1440, 1800)
        self.report = self.window.findChild(QObject, "r")

    def _window(self, body: str, width: int, height: int):
        component = QQmlComponent(self.engine)
        component.setData((
            "import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
            f"Window {{ width: {width}; height: {height}; color: Theme.bg\n{body}\n}}"
        ).encode(), QUrl("inline:bilan-douteuses.qml"))
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        window.show()
        QTest.qWait(150)
        self.addCleanup(component.deleteLater)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def _items(self, name):
        root = self.window.contentItem()
        found = [it for it in _tree(root) if it.objectName() == name and it.isVisible()]
        return sorted(found, key=lambda it: it.mapToItem(root, QPointF(0, 0)).y())

    def _tile(self, name):
        tile = self.window.findChild(QObject, name)
        texts = [it.property("text") for it in _tree(tile)
                 if it.isVisible() and it.property("text")]
        return tile, texts

    def test_1_comptee_a_part(self):
        # Lot R : la tuile « mesurés » répétait le compte des poissons, elle
        # est retirée. Lot S2 : le doute se dit une seule fois dans le bilan,
        # sur la carte Longueurs, avec son geste ; aucune tuile ne le répète.
        self.assertIsNone(self.window.findChild(QObject, "tileMeasured"))
        _tile, texts = self._tile("tileFish")
        self.assertIn("3", texts)
        tiles = [t for name in ("tileFish", "tileSpecies", "tileMedian", "tileEvents")
                 for t in self._tile(name)[1]]
        self.assertFalse([t for t in tiles if "douteuse" in str(t)], tiles)
        line = self._items("lengthDoubtText")
        self.assertEqual(len(line), 1)
        self.assertIn("1 longueur douteuse hors", line[0].property("text").replace(" ", " "))

    def test_2_exclue_des_statistiques_par_defaut(self):
        _tile, texts = self._tile("tileMedian")
        # Médiane de 554,1 et 590,3 : 572,2 mm, pas 590,3 mm (lot R : une
        # longueur s'écrit partout à 0,1 mm).
        self.assertIn("572,2 mm", texts)
        hist = self._items("lengthHistogram")[0]
        bins = hist.property("bins")
        self.assertLess(bins[-1]["end"], 2000, "92 926 mm n'étire plus l'axe")
        means = [it.property("text") for it in self._items("speciesMean")]
        self.assertEqual(means, ["590,3", "554,1"])  # Chromis (2 poissons) d'abord
        # Lot S2 : la moyenne exclut toujours la longueur douteuse, sans le
        # redire sous l'espèce (la carte Longueurs le dit).
        self.assertEqual(self._items("speciesDoubtNote"), [])
        _tile, median = self._tile("tileMedian")
        self.assertFalse([t for t in median if "douteuses" in str(t)], median)

    def test_3_marquee_dans_la_liste_avec_sa_raison(self):
        cells = {it.property("text"): it for it in self._items("fishLength")}
        doubtful = cells["92\u202f926,3 mm"]
        self.assertEqual(doubtful.property("color"), self.theme.property("warn"))
        self.assertIn("plage plausible", doubtful.property("doubtNote"))
        normal = cells["554,1 mm"]
        self.assertEqual(normal.property("color"), self.theme.property("text"))
        self.assertEqual(normal.property("doubtNote"), "")

    def test_4_inclure_puis_exclure(self):
        toggle = self._items("lengthDoubtToggle")[0]
        self.assertEqual(toggle.property("text"), "Inclure")
        toggle.clicked.emit()
        QTest.qWait(150)
        _tile, texts = self._tile("tileMedian")
        self.assertIn("590,3 mm", texts)
        bins = self._items("lengthHistogram")[0].property("bins")
        self.assertGreater(bins[-1]["end"], 92926)
        self.assertEqual(sum(b["doubtful"] for b in bins), 1)
        self.assertEqual([it.property("text") for it in self._items("speciesMean")], ["46\u202f758,3", "554,1"])
        self.assertEqual(toggle.property("text"), "Exclure")
        toggle.clicked.emit()
        QTest.qWait(150)
        _tile, texts = self._tile("tileMedian")
        self.assertIn("572,2 mm", texts)

    def test_5_filtre_des_longueurs_douteuses(self):
        self.report.setProperty("measureFilter", "doubtful")
        QTest.qWait(120)
        self.assertEqual([it.property("text") for it in self._items("fishLength")], ["92\u202f926,3 mm"])
        self.report.clearFilters()


class UneSeuleRegleTest(unittest.TestCase):
    """La fiche, le registre et le bilan lisent la même règle, la même trace."""

    def test_measure_service_reexporte_la_regle_du_bilan(self):
        from src.annodb import measurement_doubt as md
        from src.backend import measure_service as ms

        for name in ("stored_measurement_doubt", "check_measurement", "confirmed_stored_check",
                     "PLAUSIBLE_LENGTH_MM", "epipolar_tolerance_px"):
            self.assertIs(getattr(ms, name), getattr(md, name), name)

    def test_meme_cle_de_trace_que_l_ecriture(self):
        import fish_annotate as fa
        from src.annodb.measurement_doubt import MEASUREMENT_CHECK_KEY

        self.assertEqual(MEASUREMENT_CHECK_KEY, fa.MEASUREMENT_CHECK_KEY)


if __name__ == "__main__":
    unittest.main()
