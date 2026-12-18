"""Lot U, équipe D : le Bilan de l'application et les Préférences.

- Bilan (`Data.session*`, `Sessions.report`) sur une session qui mêle les
  formes d'avant le lot (durée sans trajet, trajet sans type, durée sur piste)
  et celles d'après (suivi typé avec une bouchée posée pendant le suivi,
  trajet partiel, durée arrêtée sans trajet) : chaque événement une fois. Le
  détail par export est dans `annotations/tests/test_lot_u_donnees_melees.py`.
- Poisson supprimé par la vraie suppression
  (`fish_annotate.delete_observation`, décision 3 du pilote) : sa piste et la
  durée de sa piste partent avec lui, le Bilan ne les compte plus.
- Préférences : plus de touches communes Début / Fin (I et O) ; chaque type,
  ponctuel ou durée, montre et règle sa touche.
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from interface import test_jeu_broutage_export as jeu  # noqa: E402
from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402

BOX = {"x1": 4.0, "y1": 4.0, "x2": 24.0, "y2": 20.0}
# Durées : durée nue, durée sur piste, suivi typé, trajet partiel, sans trajet.
INTERVALS = 5
# Instants : la bouchée posée pendant le suivi.
INSTANTS = 1


class MixedReportTest(FingerprintBase):
    def setUp(self):
        super().setUp()
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.fish_events import add_fish_event
        from src.annodb.models import MediaAsset, SpatialAnnotation, TemporalEvent, Track, TrackSample

        self.sid, _pairs = self._two_takes()
        self.fish, self.tracks = {}, {}

        def fish(name: str, video: str, frame: int) -> str:
            self.fish[name] = fa.add_observation(
                self.videos[video], frame, BOX, source="manual", frame_ref="absolute",
                measurement_mm=90.0)["ann_id"]
            return self.fish[name]

        for name, video, frame in (
            ("duree_nue", "L1", 2), ("trajet_nu", "L1", 4), ("duree_suivie", "L1", 6),
            ("suivi_type", "L2", 2), ("partiel", "L2", 4), ("sans_trajet", "L2", 6),
        ):
            fish(name, video, frame)
        with session_scope() as db:
            media = {Path(m.rel_path).stem: m.id for m in db.query(MediaAsset)}

            def track(name: str, video: str, number: int, first: int, last: int) -> str:
                row = Track(id=f"piste-{name}", media_id=media[video], external_track_id=number,
                            first_frame=first, last_frame=last, source="manual")
                db.add(row)
                db.flush()
                for frame in range(first, last + 1, 2):
                    db.add(TrackSample(track_id=row.id, frame_index=frame, cx=14.0, cy=12.0,
                                       bbox_json=json.dumps({"x_min": 4, "y_min": 4,
                                                             "x_max": 24, "y_max": 20}),
                                       origin="keyframe"))
                db.get(SpatialAnnotation, self.fish[name]).track_id = row.id
                self.tracks[name] = row.id
                return row.id

            def duration(name: str, start: int, end: int) -> None:
                db.add(TemporalEvent(id=f"duree-{name}", track_id=self.tracks[name],
                                     event_type="grazing", frame_start=start, frame_end=end,
                                     frame_ref="absolute", source="manual"))

            # Avant le lot.
            add_fish_event(db, annotation_id=self.fish["duree_nue"], event_type="grazing",
                           frame_start=2, frame_end=12)
            track("trajet_nu", "L1", 1, 4, 30)
            track("duree_suivie", "L1", 2, 6, 30)
            duration("duree_suivie", 8, 20)
            # Après le lot.
            track("suivi_type", "L2", 3, 2, 20)
            duration("suivi_type", 2, 20)
            add_fish_event(db, annotation_id=self.fish["suivi_type"], event_type="bite",
                           frame_start=10)
            track("partiel", "L2", 4, 4, 14)
            duration("partiel", 4, 26)
            add_fish_event(db, annotation_id=self.fish["sans_trajet"], event_type="grazing",
                           frame_start=6, frame_end=18)
        self.data = self.ctrl.data()
        self.data._db_ok = True

    def _bilan(self):
        import fish_annotate as fa

        data = self.data
        data._apply_session_row(fa.get_session(self.sid))
        data._media_id = fa.resolve_media_id(self.videos["L1"], create=False)
        data._refresh_session_stats(wait=True)
        self._select(self.sid)
        self.sessions.refreshReport()
        self.assertTrue(self.sessions.waitReport(20))
        return data, self.sessions.report

    def test_bilan_donnees_melees_chaque_evenement_une_fois(self):
        data, report = self._bilan()
        self.assertEqual(data.sessionIntervalCount, INTERVALS)
        self.assertEqual(data.sessionInstantCount, INSTANTS)
        self.assertEqual(data.sessionEventTotal, INTERVALS + INSTANTS)
        self.assertIn("5 broutages", data.sessionEventsLine)
        self.assertIn("1 bouchée", data.sessionEventsLine)
        self.assertEqual(report["event_count"], INTERVALS + INSTANTS)
        self.assertEqual(report["fish_count"], len(self.fish))
        self.assertEqual(report["track_count"], len(self.tracks))
        self.assertEqual(sum(row["event_count"] for row in report["fish"]), INTERVALS + INSTANTS)
        by_fish = {row["ann_id"]: row["event_count"] for row in report["fish"]}
        self.assertEqual(by_fish[self.fish["suivi_type"]], 2, "la durée de sa piste et sa bouchée")
        self.assertEqual(by_fish[self.fish["trajet_nu"]], 0, "un trajet sans type n'est pas un événement")
        self.assertEqual(self.sessions.selectedEventCount, report["event_count"])

    def test_poisson_supprime_sa_piste_et_ses_durees_partent(self):
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.models import TemporalEvent, Track

        fa.delete_observation(self.fish["suivi_type"])
        with session_scope() as db:
            self.assertIsNone(db.get(Track, self.tracks["suivi_type"]))
            self.assertIsNone(db.get(TemporalEvent, "duree-suivi_type"))
        data, report = self._bilan()
        # Sa bouchée de fiche et la durée de sa piste sont parties avec lui.
        self.assertEqual(data.sessionInstantCount, 0)
        self.assertEqual(data.sessionIntervalCount, INTERVALS - 1)
        self.assertEqual(report["event_count"], INTERVALS - 1)
        self.assertEqual(report["track_count"], len(self.tracks) - 1)
        # Plus de contradiction : la tuile et la liste des poissons disent
        # le même nombre de durées.
        self.assertEqual(report["fish_count"], len(self.fish) - 1)
        self.assertEqual(sum(row["event_count"] for row in report["fish"]), INTERVALS - 1)


class PreferencesKeysTest(FingerprintBase):
    _window = jeu.GrazingChoiceQmlTest._window

    QML = (
        "import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
        "Window { width: 1440; height: 900; color: Theme.bg\n"
        "    SettingsPage { anchors.fill: parent; anchors.margins: Theme.spaceXl } }"
    )

    def _open(self):
        window = self._window(self.QML)
        # Le montage commun ne pose pas `Pecks`, qui écrit la touche d'un type.
        self._engine.rootContext().setContextProperty("Pecks", self.ctrl.pecks())
        QTest.qWait(150)
        return window

    def _fields(self, window, name):
        found = []

        def walk(item):
            if item.objectName() == name and item.isVisible():
                found.append(item)
            for child in item.childItems():
                walk(child)

        walk(window.contentItem())
        return found

    def test_plus_de_touches_debut_fin_et_chaque_type_montre_sa_touche(self):
        import fish_annotate as fa

        data = self.ctrl.data()
        data.loadEventTypes()
        types = {row["key"]: row for row in fa.list_event_types(active_only=True)}
        # « Bouchée » sur M : la touche par défaut que pose l'équipe U-B.
        self.assertTrue(self.ctrl.pecks().setTypeShortcut(types["bite"]["id"], "M"))
        window = self._open()
        for name in ("durationKeysRow", "durationStartKeyField", "durationEndKeyField"):
            self.assertIsNone(window.findChild(QQuickItem, name), name)
        follow = self._fields(window, "followShortcutField")
        self.assertEqual([field.property("text") for field in follow],
                         [types["grazing"]["shortcut"]], "la touche du suivi est visible et réglable")
        self.assertEqual(types["grazing"]["shortcut"], "B")
        instants = self._fields(window, "behaviorShortcutField")
        self.assertEqual([field.property("text") for field in instants], ["M"])
        source = (Path(__file__).resolve().parents[2] / "src" / "interface" / "qml" / "pages" / "SettingsPage.qml") \
            .read_text(encoding="utf-8")
        for gone in ("durationStartKey", "durationEndKey", "setDurationKeys", "Début et Fin"):
            self.assertNotIn(gone, source, gone)
        self.assertNotIn("—", source)

    def test_la_touche_du_suivi_se_regle_ici(self):
        import fish_annotate as fa

        data = self.ctrl.data()
        data.loadEventTypes()
        window = self._open()
        field = self._fields(window, "followShortcutField")[0]
        field.setProperty("text", "g")
        field.editingFinished.emit()
        self._pump()
        grazing = next(row for row in fa.list_event_types(active_only=True)
                       if row["key"] == "grazing")
        self.assertEqual(grazing["shortcut"], "G")
        self.assertEqual(self._fields(window, "followShortcutField")[0].property("text"), "G")

    def test_les_exports_se_comptent_simplement(self):
        """Lot N : « 3 exports », plus « 3 exports tracés »."""
        from src.util import paths

        exports = self.root / "exports"
        original = paths.exports_dir
        paths.exports_dir = staticmethod(lambda: exports)
        self.addCleanup(setattr, paths, "exports_dir", original)
        for name in ("export-1", "export-2", "export-3"):
            (exports / name).mkdir(parents=True, exist_ok=True)
        storage = self.ctrl.storage()
        storage.refresh()  # compte en fil séparé
        for _ in range(200):
            if storage.exportCount == 3:
                break
            QTest.qWait(25)
        window = self._open()
        rows = [row for row in self._fields(window, "storageRowLabel")
                if row.property("text") == "Exports"]
        self.assertEqual(len(rows), 1)
        details = [item.property("text") for item in self._fields(window, "storageRowDetails")
                   if item.parentItem() is rows[0].parentItem().parentItem()
                   or item.parentItem() is rows[0].parentItem()]
        self.assertEqual(len(details), 1, details)
        self.assertIn("3 exports", details[0])
        self.assertNotIn("tracé", details[0])


if __name__ == "__main__":
    unittest.main()
