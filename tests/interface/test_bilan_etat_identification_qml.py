"""État d'identification à l'écran, et deux restes d'export (29/11).

Vrai `AppController`, vraie base isolée, vrai bilan (`annodb.session_summary`)
sur une session fictive : un poisson identifié à l'espèce, un à identifier
(proposition du modèle jamais relue), un identifié au genre seulement, un
non identifiable (NA).

1. Le bilan de la page Sessions et le résumé de Données & IA séparent les
   quatre groupes, avec les mots de l'écran (Theme.unidentifiedLabel,
   Theme.unidentifiableLabel) et ceux de l'export (« à identifier », « au
   genre seulement ») ; la pastille du genre a la couleur du registre.
2. La fenêtre d'export de plusieurs sessions dit « Export incomplet » quand
   il manque une partie promise, jamais « Export terminé ».
3. À 1366 × 768, « Espèces de la session » se lit au-dessus du bloc Export,
   dans la zone visible, sans passer dessous.
"""

from __future__ import annotations

import json
import unittest
import uuid

from PySide6.QtCore import QObject, QPointF, QUrl
from PySide6.QtQml import QQmlComponent
from PySide6.QtTest import QTest

from interface import test_simple_session_export_qml as base

GENUS = "Epinephelus"
SPECIES = "Pisces exemplum"


def _tree(item):
    stack = [item]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.childItems())


class BilanEtatIdentificationQmlTest(unittest.TestCase):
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
            project = Project(id=str(uuid.uuid4()), name="bilan-etat")
            db.add(project)
            db.add(TaxonNode(id="t-species", rank="species", scientific_name=SPECIES))
            db.add(TaxonNode(id="t-genus", rank="genus", scientific_name=GENUS))
            db.flush()
            sid = sm.create_session(db, name="Quatre poissons", site="Récif", session_date="2026-11-29").id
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
            for frame, taxon, status, source, na in (
                (2, "t-species", "identified", "manual", None),
                (4, "t-species", "unreviewed", "model", None),     # à identifier
                (6, "t-genus", "identified", "manual", None),      # genre seulement
                (8, None, "unidentifiable", "manual", True),       # NA
            ):
                db.add(SpatialAnnotation(
                    id=str(uuid.uuid4()), media_id=mids[0], frame_index=frame, frame_ref="absolute",
                    geom_type="bbox", geometry_json=geom, taxon_node_id=taxon, source=source,
                    identification_status=status, measurement_mm=100.0 + frame, species_is_na=na))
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
        self.report = sessions.report

    def _window(self, body: str, width: int, height: int):
        component = QQmlComponent(self.engine)
        component.setData((
            "import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
            f"Window {{ width: {width}; height: {height}; color: Theme.bg\n{body}\n}}"
        ).encode(), QUrl("inline:bilan-etat.qml"))
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        window.show()
        QTest.qWait(120)
        self.addCleanup(component.deleteLater)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def _items(self, window, name):
        """Éléments visibles nommés `name`, dans l'ordre de lecture (haut en bas)."""
        root = window.contentItem()
        found = [it for it in _tree(root) if it.objectName() == name and it.isVisible()]
        return sorted(found, key=lambda it: it.mapToItem(root, QPointF(0, 0)).y())

    def _texts(self, window, name):
        return [it.property("text") for it in self._items(window, name)]

    def test_1_bilan_et_resume_separent_les_quatre_groupes(self):
        theme = self.engine.singletonInstance("AquaMeasure", "Theme")
        line = self.report["identification_text"]
        self.assertEqual(
            line.replace(" ", " "),
            "2 identifiés, dont 1 au genre seulement · 1 à identifier · 1 non identifiable",
        )
        window = self._window(
            "Flickable { anchors.fill: parent; contentHeight: r.implicitHeight\n"
            "  SessionReport { id: r; objectName: 'r'; width: parent.width; report: Sessions.report } }",
            1440, 1400)
        names = self._texts(window, "speciesName")
        self.assertEqual(names, [SPECIES, GENUS, theme.property("unidentifiedLabel"),
                                 theme.property("unidentifiableLabel")])
        self.assertEqual(self._texts(window, "speciesNote"), ["au genre seulement", "à identifier"])
        self.assertEqual(self._texts(window, "speciesIdentification"), [line])
        # Couleur du genre : celle du registre (Theme.speciesTint du nom latin).
        report = window.findChild(QObject, "r")
        genus_row = next(r for r in self.report["species"] if r["key"] == "t-genus")
        dots = self._items(window, "speciesDot")
        self.assertEqual(len(dots), 4)
        tint = report.speciesTint(genus_row)
        self.assertEqual(dots[1].property("color"), tint)
        self.assertNotEqual(tint, theme.property("textDim"), "un genre a sa couleur, pas le gris")
        # Lot S : Données est l'écran d'export. Le bilan ne vit plus que dans
        # Sessions : aucun second jeu de groupes à garder d'accord.
        data = self._window("DataExportTab { anchors.fill: parent }", 640, 1400)
        for name in ("dataSpeciesName", "dataSpeciesNote", "dataIdentificationText", "dataSpeciesCount"):
            self.assertEqual(self._texts(data, name), [], name)

    def test_2_export_de_plusieurs_sessions_incomplet(self):
        window = self._window("SessionsPage { anchors.fill: parent }", 1366, 768)
        loader = window.findChild(QObject, "multiExportLoader")
        loader.setProperty("active", True)
        QTest.qWait(40)
        dialog = window.findChild(QObject, "multiExportDialog")
        dialog.openFor(["a", "b"])
        pro = self.controller.proTools()
        reason = ("Export incomplet : validation et test vides (COCO et YOLO).", "")
        pro._set_last_export("success", 0, "C:/exports/sessions-incomplet", kind="sessions",
                             warning=reason, incomplete=True)
        QTest.qWait(80)
        title = window.findChild(QObject, "multiExportTitle")
        status = window.findChild(QObject, "multiExportStatus")
        self.assertEqual(title.property("text"), "Export incomplet")
        self.assertNotIn("terminé", status.property("text"))
        self.assertIn("en partie", status.property("text"))
        pro._set_last_export("success", 0, "C:/exports/sessions-complet", kind="sessions")
        QTest.qWait(80)
        self.assertEqual(status.property("text"), "Export terminé dans ce dossier :")
        self.assertEqual(title.property("text"), "Exporter 2 sessions")
        dialog.close()

    def test_3_especes_lisibles_au_dessus_de_l_export_a_1366(self):
        # La page Données entière sous la barre de navigation de l'application
        # (48 px) : la hauteur réelle de la recette du 29/11 à 1366 × 768.
        # Lot S : l'écran d'export. Les quatre cartes et le bouton tiennent
        # entiers dans la fenêtre, sans défiler ; plus de bilan au-dessus.
        window = self._window("DataPage { anchors.fill: parent }", 1366, 768 - 48)
        root = window.contentItem()
        self.assertFalse([it for it in _tree(root)
                          if it.property("text") == "Espèces de la session" and it.isVisible()])
        cards = [it for it in _tree(root)
                 if it.objectName().startswith("exportChoice_") and it.isVisible()]
        self.assertEqual(sorted(c.objectName() for c in cards),
                         ["exportChoice_coco", "exportChoice_csv", "exportChoice_grazing", "exportChoice_tracking"])
        export_button = window.findChild(QObject, "sessionExportButton")
        for item in cards + [export_button]:
            top = item.mapToItem(root, QPointF(0, 0)).y()
            self.assertGreaterEqual(top, 0)
            self.assertLessEqual(top + item.property("height"), 768 - 48,
                                 f"{item.objectName()} entier dans la fenêtre")
        self.assertGreater(export_button.mapToItem(root, QPointF(0, 0)).y(),
                           max(c.mapToItem(root, QPointF(0, 0)).y() + c.property("height") for c in cards),
                           "le bouton sous les cartes")


if __name__ == "__main__":
    unittest.main()
