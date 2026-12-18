"""Lot Y1 « Suppression, Annuler, clavier » dans Mesure (17/12/2026).

Le vrai panneau (`FishWorkflowPanel`), les vrais contrôleurs, une base isolée
(montage de `test_lot_u_fiche`).

Invariants gardés :

1. Supprimer un poisson le retire tout de suite et le dit en mots (« Poisson N
   supprimé », avec accents) ; « Annuler » le remet à l'identique : lui, ses
   événements, son trajet, ses positions.
2. La suppression devient définitive à l'ouverture d'un autre poisson et au
   changement de prise ; fiche fermée, elle reste annulable.
3. Une seule pile : événement posé, événement retiré, espèce choisie,
   enregistrement, point A ou B, suppression. Ctrl+Z défait dans l'ordre
   inverse, Ctrl+Y rétablit dans l'ordre.
4. La ligne « Poisson N supprimé · Annuler » de la fiche vide remet le poisson.
5. La ligne d'état dit une mesure incomplète (« 3 points sur 4, sans
   longueur ») et le rappelle après l'enregistrement (« sans longueur »).
6. Entrée sur un choix et Échap rendent le clavier à la vidéo ; la liste
   d'espèces se ferme quand la saisie est quittée et ne recouvre pas la suite
   de la fiche.
"""

from __future__ import annotations

import unittest

from PySide6.QtCore import QObject, Qt, QUrl
from PySide6.QtQml import QQmlComponent
from PySide6.QtTest import QTest

import interface.test_lot_u_fiche as base
from interface.test_lot_u_fiche import APP_ROOT, HEIGHT

PANEL_QML = """
import QtQuick
import QtQuick.Controls
import AquaMeasure
ApplicationWindow {
    width: %d; height: %d; color: Theme.panel
    property int closedCount: 0
    property int releasedCount: 0
    Item { id: video; objectName: "videoFocus"; focus: true }
    FishWorkflowPanel {
        anchors.fill: parent; docked: true
        onClosed: closedCount += 1
        onKeyboardReleased: { releasedCount += 1; video.forceActiveFocus() }
    }
}
"""

WIDTH = 360


def database_rows() -> dict:
    """Toute la base, table par table, hors numéros automatiques."""
    from sqlalchemy import text

    from src.annodb.connection import session_scope

    out = {}
    with session_scope() as session:
        tables = [r[0] for r in session.execute(text(
            "select name from sqlite_master where type='table' and name not like 'sqlite_%'"))]
        for table in sorted(tables):
            rows = []
            for row in session.execute(text(f'select * from "{table}"')).mappings():
                rows.append(tuple(sorted(
                    (k, repr(v)) for k, v in row.items() if not (k == "id" and isinstance(v, int)))))
            out[table] = sorted(rows)
    return out


class AnnulerY1Test(base.FicheUTest):
    def _window(self, width: int = WIDTH):
        window = self._windows.get(width)
        if window is None:
            component = QQmlComponent(self.engine)
            component.setData((PANEL_QML % (width, HEIGHT)).encode("utf-8"), QUrl("inline:fiche_y1.qml"))
            while component.isLoading():
                QTest.qWait(20)
            window = component.create()
            self.assertIsNotNone(window, [e.toString() for e in component.errors()])
            self._components.append(component)
            self._windows[width] = window
        window.show()
        QTest.qWait(120)
        return window

    def setUp(self):
        super().setUp()
        self.data = self.controller.data()
        self.data._undo.clear()
        self._made = []

    def tearDown(self):
        import fish_annotate as fa

        self._reset()
        for ann_id in self._made:
            fa.delete_observation(ann_id)
        self.data._undo.clear()
        self.data.refreshRegistry()

    def _fish(self, frame: int = 1500, tracked: bool = False) -> str:
        """Un poisson de plus : une bouchée, et au besoin un trajet suivi."""
        import fish_annotate as fa

        ann_id = fa.add_observation(
            str(self.media), frame, {"x1": 40.0, "y1": 30.0, "x2": 120.0, "y2": 90.0},
            source="manual", measurement_mm=97.5, frame_ref="absolute")["ann_id"]
        self._made.append(ann_id)
        fa.add_fish_instant(ann_id, self.instant, frame + 5)
        if tracked:
            from src.annodb import tracks
            from src.annodb.connection import session_scope
            from src.annodb.models import SpatialAnnotation

            with session_scope() as db:
                media_id = db.get(SpatialAnnotation, ann_id).media_id
                track = tracks.get_or_create_track(db, media_id=media_id, external_track_id=41)
                tracks.add_track_samples_bulk(
                    db, track_id=track.id,
                    rows=[(f, .5, .5, (40.0, 30.0, 120.0, 90.0)) for f in range(frame, frame + 12)])
                track_id = track.id
            self.assertEqual(fa.attach_observation_to_track(ann_id, track_id), fa.LINK_LINKED)
            fa.add_grazing_interval(track_id, frame, frame + 11, event_type=self.follow)
        self.data.refreshRegistry()
        self._select(ann_id)
        self._goto(frame)
        QTest.qWait(150)
        self.assertEqual(self.data.selectedAnnId, ann_id)
        return ann_id

    def _events(self, ann_id: str) -> list:
        import fish_annotate as fa

        events = fa.fish_event_overview([ann_id]).get(ann_id, {}).get("events", [])
        return sorted((e["key"], e["frame_start"]) for e in events)

    def _exists(self, ann_id: str) -> bool:
        return self.data._registry_index_by_ann_id(ann_id) >= 0

    # ── 1. Supprimer, puis Annuler : à l'identique ─────────────────────────
    def test_supprimer_puis_annuler_remet_a_l_identique(self):
        ann_id = self._fish(tracked=True)
        number = self.data.registry.number_of(ann_id)
        self.assertGreater(number, 0)
        before = database_rows()
        self.assertTrue(any(before["tracks"]) and any(before["track_samples"]))

        self.data.deleteSelectedObservation()
        self.assertFalse(self._exists(ann_id))
        self.assertEqual(self.data.selectedAnnId, "")
        self.assertEqual(self.data.statusText, f"Poisson {number} supprimé")
        self.assertEqual(self.data.deletedFishText, f"Poisson {number} supprimé")
        gone = database_rows()
        self.assertEqual((gone["tracks"], gone["track_samples"], gone["temporal_events"]), ([], [], []))

        self.assertTrue(self.data.undoFishDeletion())
        self.assertEqual(database_rows(), before)
        self.assertEqual(self.data.selectedAnnId, ann_id)
        self.assertEqual(self.data.registry.number_of(ann_id), number)
        self.assertEqual(self.data.deletedFishText, "")
        # Rétablir : il repart, Annuler (Ctrl+Z) le remet encore.
        self.assertTrue(self.data.redoMeasure())
        self.assertFalse(self._exists(ann_id))
        self.assertTrue(self.data.undoMeasure())
        self.assertEqual(database_rows(), before)

    def test_message_en_mots_avec_accents(self):
        for name in ("src/controllers/data_controller.py", "src/controllers/measure_undo.py"):
            source = (APP_ROOT / name).read_text(encoding="utf-8")
            self.assertNotIn("Observation supprim", source, name)
        ann_id = self._fish()
        self.data.deleteSelectedObservation()
        self.assertRegex(self.data.statusText, r"^Poisson \d+ supprimé$")
        self.assertTrue(self.data.undoFishDeletion())
        self.assertRegex(self.data.statusText, r"^Poisson \d+ remis$")
        self.assertTrue(self._exists(ann_id))

    # ── 2. Définitif : autre poisson, autre prise ──────────────────────────
    def test_suppression_definitive_a_l_ouverture_d_un_autre_poisson(self):
        ann_id = self._fish()
        self.data.deleteSelectedObservation()
        # Fiche fermée, un point posé : toujours annulable.
        self.data.notePointUndoable()
        self.assertTrue(self.data.deletedFishText)
        self._select(self.ann_ids[1])
        QTest.qWait(100)
        self.assertEqual(self.data.deletedFishText, "")
        self.assertFalse(self.data.undoFishDeletion())
        self.data.undoMeasure()
        self.assertFalse(self._exists(ann_id))
        self._made.remove(ann_id)

    def test_suppression_definitive_au_changement_de_prise(self):
        ann_id = self._fish()
        self.data.deleteSelectedObservation()
        self.assertTrue(self.data.canUndoMeasure)
        self.data._on_video_changed()
        self.assertFalse(self.data.canUndoMeasure)
        self.assertEqual(self.data.deletedFishText, "")
        self.data.refreshRegistry()
        self.assertFalse(self._exists(ann_id))
        self._made.remove(ann_id)

    # ── 3. Une seule pile ──────────────────────────────────────────────────
    def test_pile_unique_dans_l_ordre(self):
        data = self.data
        ann_id = self._fish(frame=1600)
        start = self._events(ann_id)
        # Geste 1 : une bouchée posée. Geste 2 : la première retirée.
        self._goto(1640)
        self.assertTrue(data.markFishInstant(self.instant))
        posed = self._events(ann_id)
        self.assertEqual(len(posed), len(start) + 1)
        first = next(e for e in data._fish_event_overview["events"] if e["frame_start"] == 1605)
        self.assertTrue(data.removeFishEvent(first["id"], first["kind"]))
        removed = self._events(ann_id)
        # Geste 3 : l'espèce choisie. Geste 4 : l'enregistrement.
        window = self._window()
        self._choose(window, "Acanthurus lineatus", 2)
        self.assertEqual(data.undoMeasureText, "Annuler l'espèce choisie")
        chosen = data.editSpecies
        self.assertTrue(chosen)
        data.saveFish(data.editFamily, data.editGenus, data.editSpecies)
        QTest.qWait(150)
        saved = database_rows()["spatial_annotations"]
        self.assertEqual(data.undoMeasureText, "Annuler l'enregistrement")

        self.assertTrue(data.undoMeasure())          # l'enregistrement
        self.assertNotEqual(database_rows()["spatial_annotations"], saved)
        self.assertEqual(data.editSpecies, "")
        self.assertEqual(data.selectedAnnId, ann_id)
        self.assertTrue(data.undoMeasure())          # l'espèce choisie
        self.assertEqual(self._events(ann_id), removed)
        self.assertTrue(data.undoMeasure())          # le retrait
        self.assertEqual(self._events(ann_id), posed)
        self.assertTrue(data.undoMeasure())          # la bouchée posée
        self.assertEqual(self._events(ann_id), start)
        self.assertFalse(data.canUndoMeasure)
        self.assertFalse(data.undoMeasure())
        self.assertEqual(data.statusText, "Rien à annuler")

        self.assertTrue(data.redoMeasure())
        self.assertEqual(self._events(ann_id), posed)
        self.assertTrue(data.redoMeasure())
        self.assertEqual(self._events(ann_id), removed)
        self.assertTrue(data.redoMeasure())
        self.assertEqual(data.editSpecies, chosen)
        self.assertTrue(data.redoMeasure())
        self.assertEqual(database_rows()["spatial_annotations"], saved)
        self.assertFalse(data.canRedoMeasure)
        # Un geste neuf vide « Rétablir ».
        self.assertTrue(data.undoMeasure())
        self._goto(1660)
        self.assertTrue(data.markFishInstant(self.instant))
        self.assertFalse(data.canRedoMeasure)

    def test_points_dans_la_pile_par_la_page(self):
        data = self.data
        ann_id = self._fish(frame=1700)
        asked = []
        answer = {"done": True}

        def undo():
            asked.append("undo")
            data.reportPointUndo(answer["done"])

        def redo():
            asked.append("redo")
            data.reportPointUndo(answer["done"])

        data.pointUndoRequested.connect(undo)
        data.pointRedoRequested.connect(redo)
        try:
            self._goto(1710)
            self.assertTrue(data.markFishInstant(self.instant))
            count = len(self._events(ann_id))
            data.notePointUndoable()
            self.assertEqual(data.undoMeasureText, "Annuler le dernier point")
            self.assertTrue(data.undoMeasure())
            self.assertEqual((asked, len(self._events(ann_id))), (["undo"], count))
            self.assertTrue(data.redoMeasure())
            self.assertEqual(asked, ["undo", "redo"])
            # Retour arrière a défait le point hors pile : Ctrl+Z passe au geste d'avant.
            data.forgetPointUndo()
            self.assertTrue(data.undoMeasure())
            self.assertEqual((asked, len(self._events(ann_id))), (["undo", "redo"], count - 1))
            # Jalon périmé (points effacés) : la page dit non, le geste d'avant part.
            self.assertTrue(data.redoMeasure())
            data.notePointUndoable()
            answer["done"] = False
            self.assertTrue(data.undoMeasure())
            self.assertEqual(len(self._events(ann_id)), count - 1)
        finally:
            data.pointUndoRequested.disconnect(undo)
            data.pointRedoRequested.disconnect(redo)

    def test_page_mesure_branche_la_pile(self):
        page = (APP_ROOT / "qml" / "pages" / "MeasurePage.qml").read_text(encoding="utf-8")
        for needle in ("Data.undoMeasure()", "Data.redoMeasure()", "Data.notePointUndoable()",
                       "Data.forgetPointUndo()", "function onPointUndoRequested()",
                       "function onPointRedoRequested()", "event.key === Qt.Key_Y",
                       "onKeyboardReleased: transportFocus.forceActiveFocus()"):
            self.assertIn(needle, page, needle)

    # ── 4. La ligne « Poisson N supprimé · Annuler » ───────────────────────
    def test_ligne_supprime_annuler_dans_la_fiche(self):
        window = self._window()
        self.assertFalse(self._shown(window, "fishDeletedLine"))
        ann_id = self._fish()
        number = self.data.registry.number_of(ann_id)
        self.data.deleteSelectedObservation()
        QTest.qWait(200)
        self.assertTrue(self._shown(window, "fishDeletedLine"))
        self.assertEqual(self._item(window, "fishDeletedText").property("text"),
                         f"Poisson {number} supprimé")
        link = self._item(window, "fishDeletedUndo")
        self.assertEqual(link.property("text"), "Annuler")
        self._click(window, link)
        QTest.qWait(200)
        self.assertTrue(self._exists(ann_id))
        self.assertEqual(self.data.selectedAnnId, ann_id)
        self.assertFalse(self._shown(window, "fishDeletedLine"))
        self.assertEqual(self._item(window, "fishNameTitle").property("text"), f"Poisson {number}")

    # ── 5. Mesure incomplète sur la ligne d'état ───────────────────────────
    def test_ligne_d_etat_dit_la_mesure_incomplete(self):
        window = self._window()
        self._draft(3)
        note = self._item(window, "fishStateNote")
        self.assertTrue(self._visible(note))
        self.assertEqual(note.property("text"), "· 3 points sur 4, sans longueur")
        self.assertEqual(self._item(window, "fishStateText").property("text"), "Non enregistré")
        self._draft(1)
        self.assertEqual(note.property("text"), "· 1 point sur 4, sans longueur")
        self._draft(0)
        self.assertFalse(self._visible(note))
        self._draft(4)
        self.assertFalse(self._visible(note))
        # Enregistré sans longueur : rappelé, sans couleur.
        self._reset()
        import fish_annotate as fa

        ann_id = fa.add_observation(
            str(self.media), 1800, {"x1": 40.0, "y1": 30.0, "x2": 120.0, "y2": 90.0},
            source="manual", frame_ref="absolute")["ann_id"]
        self._made.append(ann_id)
        self.data.refreshRegistry()
        self._select(ann_id)
        self._goto(1800)
        QTest.qWait(200)
        self.assertEqual(self._item(window, "fishStateText").property("text"), "Enregistré")
        self.assertEqual(note.property("text"), "· sans longueur")
        # Mesuré : rien de plus sur la ligne.
        self._saved()
        self.assertFalse(self._visible(note))

    # ── 6. Clavier rendu à la vue, liste d'espèces ─────────────────────────
    def _type_in_species(self, window, text: str):
        field = self._item(window, "taxonSearchInput")
        window.requestActivate()
        QTest.qWait(150)
        field.forceActiveFocus()
        QTest.qWait(150)
        for ch in text:
            QTest.keyClick(window, ch)
        QTest.qWait(250)
        return field

    def _popup(self, window):
        popup = window.findChild(QObject, "taxonSearchPopup")
        self.assertIsNotNone(popup)
        return popup

    def test_entree_sur_un_choix_rend_le_clavier(self):
        window = self._window()
        self._saved()
        released = window.property("releasedCount")
        field = self._type_in_species(window, "chromis")
        popup = self._popup(window)
        self.assertTrue(popup.property("visible"))
        QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(200)
        self.assertEqual(window.property("releasedCount"), released + 1)
        self.assertFalse(field.property("activeFocus"))
        self.assertFalse(popup.property("visible"))
        text = field.property("text")
        QTest.keyClick(window, "m")
        QTest.qWait(100)
        self.assertEqual(field.property("text"), text)

    def test_entree_sur_un_nom_inconnu_garde_le_clavier(self):
        window = self._window()
        self._saved()
        released = window.property("releasedCount")
        field = self._type_in_species(window, "chrom")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(200)
        self.assertEqual(window.property("releasedCount"), released)
        self.assertTrue(field.property("activeFocus"))

    def test_echap_rend_le_clavier_et_ferme_la_liste(self):
        window = self._window()
        self._saved()
        released = window.property("releasedCount")
        field = self._type_in_species(window, "zzz")
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(250)
        self.assertEqual(window.property("releasedCount"), released + 1)
        self.assertFalse(field.property("activeFocus"))
        self.assertFalse(self._popup(window).property("visible"))
        self.assertEqual(self.data.selectedAnnId, self.ann_ids[0])   # la fiche reste ouverte
        QTest.keyClick(window, "m")
        QTest.qWait(100)
        self.assertNotIn("m", field.property("text")[-1:])

    def test_liste_fermee_quand_la_saisie_est_quittee(self):
        window = self._window()
        self._saved()
        self._type_in_species(window, "a")
        popup = self._popup(window)
        self.assertTrue(popup.property("visible"))
        self._item(window, "videoFocus").forceActiveFocus()
        QTest.qWait(200)
        self.assertFalse(popup.property("visible"))

    def test_liste_ouverte_ne_recouvre_pas_la_suite(self):
        window = self._window()
        self._draft(4)
        self._type_in_species(window, "zeb")
        popup = self._popup(window)
        self.assertTrue(popup.property("visible"))
        bottom = popup.property("y") + popup.property("height")
        for name in ("saveWithoutSpeciesButton", "fishMeasureColumn"):
            item = self._item(window, name)
            self.assertTrue(self._visible(item), name)
            self.assertGreaterEqual(item.mapToScene(item.boundingRect().topLeft()).y(), bottom, name)
        # La liste s'ouvre sous son champ, pas ailleurs dans la fenêtre.
        field = self._item(window, "taxonSearchInput").parentItem()
        below = field.mapToScene(field.boundingRect().bottomLeft())
        self.assertAlmostEqual(popup.property("y"), below.y(), delta=8)
        self.assertAlmostEqual(popup.property("x"), below.x(), delta=1)
        self.assertEqual([w for w in self.warnings if "FishWorkflowPanel" in w], [])

    def test_aucun_avertissement_qml(self):
        window = self._window()
        ann_id = self._fish()
        self.data.deleteSelectedObservation()
        QTest.qWait(150)
        self.data.undoMeasure()
        QTest.qWait(150)
        self.assertEqual(self.data.selectedAnnId, ann_id)
        self.assertTrue(window.isVisible())
        self.assertEqual([w for w in self.warnings if "FishWorkflowPanel" in w or "fiche_y1" in w], [])


# Le montage est hérité ; les invariants du lot U restent dans leur module.
for _name in dir(base.FicheUTest):
    if _name.startswith("test_"):
        setattr(AnnulerY1Test, _name, None)


if __name__ == "__main__":
    unittest.main()
