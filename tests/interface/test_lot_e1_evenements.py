"""Lot E1 (27/11/2026) : événements clairs, dans les vrais contrôleurs et la fiche.

- un instant posé sans piste est daté, plusieurs bouchées par poisson ;
- une durée d'avant, posée sans trajet, reste lue et dite « sans trajet » ;
  I et O ne sont plus des gestes (lot U) ;
- la touche du Broutage ouvre le suivi puis l'arrête : la durée est écrite ;
- fiche, frise, registre et bilan disent le même nombre ;
- sans poisson ouvert, une touche ne pose rien et le dit ; « Fermer la
  fiche » désarme la piste qu'elle avait calée ;
- la fiche montre trois gestes, la liste datée et le résumé ; un instant se
  pose aussi en lecture (lot U).
"""

from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_dock_layout as dock  # noqa: E402

FICHE_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 420; height: 1100
    FishWorkflowPanel { objectName: "fiche"; anchors.fill: parent; docked: true }
}
"""


def _tree(root):
    stack = [root.contentItem() if not isinstance(root, QQuickItem) else root]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.childItems())


def _named(root, name, visible=True):
    return [it for it in _tree(root) if it.objectName() == name and (not visible or it.isVisible())]


class LotE1EvenementsTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _eval = dock.MeasureDockLayoutTest._eval
    _raw_window = dock.MeasureDockLayoutTest._raw_window

    def setUp(self):
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.models import MediaAsset, Project, SpatialAnnotation
        from src.annodb.projects import get_or_create_project

        self.fa = fa
        self.data = self.controller.data()
        self.measure = self.controller.measure()
        self.pecks = self.controller.pecks()
        self.data.clearSelection()
        self.media_id = "media-e1-" + uuid.uuid4().hex[:8]
        self.ann_id = "fish-" + uuid.uuid4().hex[:8]
        fa._ensure_db()
        with session_scope() as session:
            project = get_or_create_project(session, fa.REGISTRY_PROJECT)
            session.flush()
            session.add(MediaAsset(id=self.media_id, project_id=project.id, media_type="video",
                                   rel_path=f"{self.media_id}.mp4", width=1920, height=1080,
                                   fps=30.0, frame_count=9000))
            session.flush()
            session.add(SpatialAnnotation(
                id=self.ann_id, media_id=self.media_id, frame_index=100, frame_ref="absolute",
                geom_type="bbox", source="manual",
                geometry_json='{"x1": 800, "y1": 400, "x2": 1000, "y2": 520, "units": "px"}',
            ))
            _ = Project
        self.data._media_id = self.media_id
        self.data.loadEventTypes()
        types = {row["key"]: row for row in fa.list_event_types(active_only=False)}
        self.flee = next((k for k, r in types.items() if r["label"] == "Fuite"), "")
        if not self.flee:
            created = fa.create_behavior_type("Fuite", "instant", "●")
            fa.set_behavior_shortcut(created["id"], "F")
            self.flee = created["key"]
        bite = types["bite"]
        if not bite.get("shortcut"):
            fa.set_behavior_shortcut(bite["id"], "U")
        self.bite_letter = bite.get("shortcut") or "U"
        self.data.loadEventTypes()
        # Une prise de 20 000 images (11 min à 30 i/s) : les temps de l'image
        # de référence (05:02,10) y tiennent.
        self.measure._service._total_frames = 20000
        self.measure._frame_count = 20000
        self.measure.frameCountChanged.emit()
        self.measure.numberingChanged.emit()
        self.measure.frameIndex = 100
        QTest.qWait(30)

    def tearDown(self):
        self.data.cancelFishDuration()
        self.data.clearSelection()
        self.app.processEvents()

    def _open_fish(self):
        self.data.refreshRegistry()
        row = next(i for i in range(self.data._registry.rowCount())
                   if self.data._registry.row_at(i)["ann_id"] == self.ann_id)
        self.data.loadRegistryRow(row)
        self.app.processEvents()
        self.assertEqual(self.data.selectedAnnId, self.ann_id)

    def _goto(self, frame):
        self.measure.frameIndex = self.measure.alignedIndexFromLeftAbs(frame)
        self.app.processEvents()

    def _registry_summary(self):
        model = self.data._registry
        for i in range(model.rowCount()):
            if model.row_at(i)["ann_id"] == self.ann_id:
                return model.data(model.index(i), model.EventSummaryRole)
        return None

    # ── Instants datés, sans piste, et compte unique ──────────────────────
    def test_instant_sans_piste_date_plusieurs_bouchees_meme_compte_partout(self):
        from src.annodb.connection import session_scope
        from src.annodb.fish_events import FishEvent

        self._open_fish()
        self._goto(9063)
        self.assertTrue(self.data.markFishInstant("bite"))
        self._goto(9102)
        self.assertTrue(self.data.handleEventKey(self.bite_letter, False))    # la touche de Bouchée
        self._goto(9360)
        self.assertTrue(self.data.markFishInstant(self.flee))
        # Deux appuis sur la même image ne font pas deux bouchées.
        self.assertFalse(self.data.markFishInstant(self.flee))
        with session_scope() as session:
            frames = sorted(r.frame_start for r in session.query(FishEvent)
                            .filter_by(spatial_annotation_id=self.ann_id, event_type="bite"))
        self.assertEqual(frames, [9063, 9102])
        # La fiche : liste datée et résumé.
        self.assertEqual(self.data.selectedFishEventTotal, 3)
        times = [row["time"] for row in self.data.selectedFishEvents]
        self.assertEqual(times, ["05:02,10", "05:03,40", "05:12,00"])
        self.assertEqual(self.data.selectedFishEventSummary, "2 bouchées · 1 fuite")
        # La frise : mêmes événements.
        self.assertEqual(len(self.data.selectedFishEventMarkers), 3)
        # Le registre : même compte.
        self.assertEqual(self._registry_summary(), "Bouchée × 2\nFuite × 1")
        # Le bilan : même compte.
        self.data._refresh_session_stats()
        self.assertIn("3 événements", self.data.sessionStatsSummary)
        self.assertEqual(self.data.sessionEventSummary, "2 bouchées · 1 fuite")
        # Retrait d'une ligne : partout à la fois.
        first = self.data.selectedFishEvents[0]
        self.assertTrue(self.data.removeFishEvent(first["eventId"], first["kind"]))
        self.assertEqual(self.data.selectedFishEventTotal, 2)
        self.assertEqual(self._registry_summary(), "Bouchée × 1\nFuite × 1")

    def test_ancien_drapeau_reste_lu_et_compte(self):
        self.fa.toggle_observation_behavior(self.ann_id, "bite")
        self._open_fish()
        rows = self.data.selectedFishEvents
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["legacy"])
        self.assertEqual(rows[0]["frameStart"], 100)
        self.assertEqual(self._registry_summary(), "Bouchée × 1")
        self.assertTrue(self.data.removeFishEvent(rows[0]["eventId"], rows[0]["kind"]))
        self.assertEqual(self.data.selectedFishEventTotal, 0)

    # ── Durées ────────────────────────────────────────────────────────────
    def test_duree_d_avant_sans_trajet_reste_lue_et_i_o_ne_posent_rien(self):
        # Lot U : la durée sans trajet ne se pose plus par I et O (le geste
        # est le suivi), mais celles d'avant restent lues telles quelles.
        self._open_fish()
        self.assertEqual((self.data.durationStartKey, self.data.durationEndKey), ("", ""))
        self._goto(9120)
        self.assertFalse(self.data.handleEventKey("i", False))
        self.assertFalse(self.data.durationPending)
        self._goto(9330)
        self.assertFalse(self.data.handleEventKey("o", False))
        self.assertEqual(self.data.selectedFishEvents, [])
        self.fa.add_fish_duration(self.ann_id, "grazing", 9120, 9330)
        self.data._reload_fish_events()
        rows = self.data.selectedFishEvents
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["time"], "05:04 → 05:11 (7 s)")
        self.assertEqual((rows[0]["state"], rows[0]["startTime"], rows[0]["durationText"]),
                         ("sans trajet", "05:04", "7 s"))
        self.assertEqual(self.data.selectedTrackDbId, "")            # aucun suivi créé
        self.assertEqual(self.data.selectedFishEventSummary, "1 broutage (7 s)")

    def test_la_touche_du_broutage_marche(self):
        types = {row["key"]: row for row in self.fa.list_event_types(active_only=False)}
        letter = types["grazing"]["shortcut"]
        self.assertTrue(letter, "le Broutage livré a une touche")
        fish = self.controller.fish()
        self._open_fish()
        # Ailleurs que sur un cadre du poisson : la touche ouvre le suivi
        # quand même (lot X, 17/12 au soir) ; abandonné, rien n'est écrit.
        self._goto(9000)
        self.assertTrue(self.data.handleEventKey(letter, False))
        self.assertEqual(fish.followState, "ouvert", fish.grazingWorkflowMessage)
        fish.cancelGrazingAnalysis()
        self.assertEqual(fish.followState, "")
        self.assertEqual(self.data.selectedFishEvents, [])
        # Sur son image : la touche ouvre le suivi, la même l'arrête.
        # (Ce banc n'a pas de vidéo : le cadre d'enregistrement est posé comme
        # le clic sur la ligne du registre le pose.)
        self._goto(100)
        fish.focusAnnotationBox(self.ann_id, self.measure.frameIndex, 800, 400, 1000, 520, "")
        start = self.measure.leftAbsFrame
        self.assertTrue(self.data.handleEventKey(letter, False))     # début
        self.assertEqual(fish.followState, "ouvert", fish.grazingWorkflowMessage)
        self.assertTrue(self.data.durationPending)
        self.assertIn("Broutage depuis ", self.data.durationPendingText)
        self._goto(start + 90)
        self.assertTrue(self.data.handleEventKey(letter, False))     # fin
        self.assertEqual(fish.followState, "")
        # Aucune vidéo dans ce banc : la durée bornée est écrite sans trajet.
        self.assertEqual([(r["key"], r["frameStart"], r["frameEnd"], r["state"])
                          for r in self.data.selectedFishEvents],
                         [("grazing", start, start + 90, "sans trajet")])

    # ── Plus rien d'armé sans poisson ouvert ──────────────────────────────
    def test_sans_poisson_ouvert_la_touche_ne_pose_rien_et_le_dit(self):
        from src.annodb.connection import session_scope
        from src.annodb.tracks import add_track_sample, get_or_create_track, refresh_track_bounds

        with session_scope() as session:
            track = get_or_create_track(session, media_id=self.media_id, external_track_id=31)
            for frame in range(90, 111):
                add_track_sample(session, track_id=track.id, frame_index=frame,
                                 cx=0.5, cy=0.5, bbox=(800.0, 400.0, 1000.0, 520.0))
            refresh_track_bounds(session, track.id)
            session.get(type(track), track.id)
            track_id = track.id
        self.fa.attach_observation_to_track(self.ann_id, track_id)
        self._open_fish()
        # La fiche cale la piste du poisson (comme TrackPeckPanel le faisait).
        self.pecks.loadPointTypes()
        self.pecks._tracks = [{"trackId": track_id, "label": "Piste #31", "firstFrame": 90,
                               "lastFrame": 110, "sampleCount": 21, "markerCount": 0,
                               "externalTrackId": 31, "taxon": ""}]
        self.pecks.selectTrack(track_id, False)
        self.assertTrue(self.pecks.armed)
        self.data.clearSelection()
        self.app.processEvents()
        self.assertFalse(self.pecks.armed)          # « Fermer la fiche » désarme
        before = self.fa.media_event_overview([self.media_id])["total"]
        self.assertTrue(self.data.handleEventKey(self.bite_letter, False))   # consommée...
        self.assertEqual(self.data.statusText, "Choisissez d'abord un poisson")
        self.assertEqual(self.fa.media_event_overview([self.media_id])["total"], before)
        self.assertFalse(self.data.markFishInstant("bite"))
        self.assertEqual(self.fa.media_event_overview([self.media_id])["total"], before)
        # Un poisson suivi : l'instant va sur sa piste, daté, et compte partout.
        self._open_fish()
        self._goto(100)
        self.assertTrue(self.data.markFishInstant("bite"))
        # Suivi sans durée : la ligne « Trajet » d'abord, puis l'instant.
        self.assertEqual([(r["kind"], r["scope"]) for r in self.data.selectedFishEvents],
                         [("trajet", "interval"), ("track", "instant")])
        self.assertEqual(self.fa.media_event_overview([self.media_id])["total"], before + 1)

    # ── La fiche : trois gestes, liste datée, résumé, raison écrite ───────
    def test_fiche_deux_gestes_liste_datee_et_retrait_reversible(self):
        # Lot U : deux gestes (instant, suivre) ; le geste « durée » à part,
        # le résumé en gras et le compteur ont disparu, la liste suffit.
        self._open_fish()
        self._goto(9063)
        self.data.markFishInstant("bite")
        window = self._raw_window(FICHE_QML)
        QTest.qWait(300)
        for name in ("gestureInstant", "gestureFollow"):
            self.assertEqual(len(_named(window, name)), 1, name)
        for gone in ("gestureDuration", "fishEventsSummary", "fishEventsTotal"):
            self.assertEqual(_named(window, gone), [], gone)
        chips = _named(window, "instantChip_bite")
        self.assertEqual(len(chips), 1)
        # La touche de la bouchée se lit sur sa puce.
        self.assertEqual(chips[0].property("keyLetter"), "M")
        self.assertEqual(len(_named(window, "addInstantTypeChip")), 1)
        rows = _named(window, "fishEventRow")
        self.assertEqual(len(rows), 1)
        # Un clic sur une puce pose un instant à l'image affichée.
        self._goto(9102)
        chip = chips[0]
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         chip.mapToScene(QPointF(chip.width() / 2, chip.height() / 2)).toPoint())
        QTest.qWait(150)
        self.assertEqual(len(_named(window, "fishEventRow")), 2)
        self.assertEqual(self.data.selectedFishEventTotal, 2)
        # Lecture en cours (lot U, R-LECTURE) : l'instant se pose aussi en
        # lecture, plus aucune raison de griser.
        self.measure._playing = True
        self.measure.playingChanged.emit()
        QTest.qWait(100)
        self.assertEqual(_named(window, "fishEventsReason"), [])
        self.assertTrue(_named(window, "instantChip_bite")[0].property("actionable"))
        self.measure._playing = False
        self.measure.playingChanged.emit()
        QTest.qWait(100)
        self.assertEqual(_named(window, "fishEventsReason"), [])
        # Croix : un clic retire, « Retiré · Annuler » remet (plus de
        # question « Retirer / Garder »).
        row = _named(window, "fishEventRow")[0]
        self._eval(window, "true")
        row.setProperty("objectName", "fishEventRow")
        cross = [it for it in _tree(row) if it.objectName() == "fishEventRemove"][0]
        QTest.mouseMove(window, row.mapToScene(QPointF(row.width() / 2, row.height() / 2)).toPoint())
        QTest.qWait(80)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         cross.mapToScene(QPointF(cross.width() / 2, cross.height() / 2)).toPoint())
        QTest.qWait(150)
        self.assertEqual([it for it in _tree(window.contentItem())
                          if it.objectName() == "fishEventConfirmRemove"], [])
        self.assertEqual(self.data.selectedFishEventTotal, 1)
        self.assertEqual(len(_named(window, "fishEventRow")), 1)
        self.assertEqual(len(_named(window, "fishEventUndoLine")), 1, "« Retiré » se lit dans la fiche")
        undo = _named(window, "fishEventUndo")[0]
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         undo.mapToScene(QPointF(undo.width() / 2, undo.height() / 2)).toPoint())
        QTest.qWait(150)
        self.assertEqual(self.data.selectedFishEventTotal, 2, "« Annuler » remet la ligne")
        self.assertEqual(len(_named(window, "fishEventRow")), 2)
        window.close()

    def test_heure_d_une_duree_jamais_coupee_au_bord(self):
        """Juge final du 07/12/2026, 2560 px : « Broutage 04:50 → 07:37 (2 min »
        coupé au bord droit de « Sur ce poisson ». L'heure passe à la ligne.
        Lot U : la ligne dit le début, la durée et l'état du trajet
        (« 05:00 · 3 s · sans trajet »), plus de flèche."""
        self._open_fish()
        self.fa.add_fish_duration(self.ann_id, "grazing", 9000, 9090)
        self.data._reload_fish_events()
        # Volet étroit : la durée ne tient pas sur une ligne à côté du nom.
        window = self._raw_window(FICHE_QML.replace("width: 420", "width: 190"))
        QTest.qWait(300)
        times = _named(window, "fishEventTime")
        self.assertEqual(len(times), 1)
        label = times[0]
        row = label.parentItem().parentItem()
        self.assertEqual(label.property("text"), "05:00 · 3 s · sans trajet")
        self.assertFalse(label.property("truncated"), "heure coupée")
        right = label.mapToScene(QPointF(label.width(), 0)).x()
        layout = label.parentItem()
        kids = [(c.objectName(), c.isVisible(), round(c.x()), round(c.width()), str(c.property("text") or ""))
                for c in layout.childItems()]
        self.assertLessEqual(right, row.mapToScene(QPointF(row.width(), 0)).x() + 0.5,
                             (kids, layout.width(), row.mapToScene(QPointF(0, 0)).x()))
        self.assertLessEqual(label.property("contentWidth"), label.width() + 0.5)
        # Elle passe à la ligne : sous le nom, sur toute la largeur, et la
        # rangée grandit avec elle.
        name = next(c for c in layout.childItems() if c.objectName() == "fishEventName")
        self.assertTrue(row.property("stacked"))
        self.assertGreaterEqual(label.y(), name.y() + name.height() - 0.5,
                                ("elle passe à la ligne", label.property("text"), label.width(),
                                 label.property("implicitWidth"), row.width()))
        self.assertGreaterEqual(row.height(), name.height() + label.height(), "la rangée grandit avec elle")
        window.close()

    def test_type_cree_sur_place_recoit_une_touche_libre(self):
        self._open_fish()
        key = self.data.createEventTypeQuick("Nettoyage " + uuid.uuid4().hex[:4], "instant")
        self.assertTrue(key)
        row = next(r for r in self.data.pointEventTypes if r["key"] == key)
        self.assertTrue(row["shortcut"])
        self.assertNotIn(row["shortcut"], {"I", "O", "Z"})
        self.assertTrue(self.data.handleEventKey(row["shortcut"], False))
        self.assertIn(key, [r["key"] for r in self.data.selectedFishEvents])


if __name__ == "__main__":
    unittest.main()
