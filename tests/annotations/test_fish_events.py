"""Lot E1 : tout événement est daté, un seul compte partout, exports complets.

- un instant posé sur un poisson sans piste est un événement daté
  (`fish_events`), pas un drapeau unique ; plusieurs bouchées possibles ;
- une durée se pose sans suivi ;
- les anciens drapeaux restent lus et comptés ;
- `count_events` dit le même nombre par poisson (fiche, registre) et par
  média (bilan) ; le bilan de `session_stats` passe par elle ;
- `collect_events` (CSV d'événements, COCO-VID, AVA) voit les événements
  posés sans piste, avec leur poisson.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from annotations.helpers import TempDbCase, set_camera_params_env

from src.annodb import export_behavior, export_tracking
from src.annodb.connection import init_db, session_scope
from src.annodb.event_types import create_event_type, ensure_builtin_types
from src.annodb.export_media import ExportExclusions
from src.annodb.fish_events import (
    FishEvent,
    add_fish_event,
    count_events,
    delete_for_annotation,
    describe_time,
    summary_line,
    tally,
)
from src.annodb.models import (
    MediaAsset,
    Project,
    SpatialAnnotation,
    SpatialBehaviorFlag,
    TemporalEvent,
    Track,
)

FPS = 30.0


class FishEventsTest(TempDbCase):
    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)
        cam = self.tmp_path / "camera_parameters"
        cam.mkdir(parents=True, exist_ok=True)
        set_camera_params_env(self, cam)
        geometry = json.dumps({"x1": 10, "y1": 10, "x2": 40, "y2": 30, "units": "px"})
        with session_scope(self.db_path) as session:
            ensure_builtin_types(session)
            self.flee = create_event_type(session, label="Fuite", scope="instant").key
            project = Project(id=str(uuid.uuid4()), name="madagascar_measure")
            session.add(project)
            session.flush()
            session.add(MediaAsset(id="vid", project_id=project.id, media_type="video",
                                   rel_path=str(self.tmp_path / "a.mp4"), width=100,
                                   height=60, fps=FPS, frame_count=20000))
            session.flush()
            session.add(Track(id="trk", media_id="vid", external_track_id=4, source="manual"))
            session.flush()
            for ann_id, track in (("nu", None), ("suivi", "trk"), ("ancien", None)):
                session.add(SpatialAnnotation(
                    id=ann_id, media_id="vid", frame_index=9060, frame_ref="absolute",
                    geom_type="bbox", geometry_json=geometry, track_id=track,
                    source="manual",
                ))
            session.flush()
            # Ancien drapeau unique, sans date : il reste lu et compté.
            session.add(SpatialBehaviorFlag(spatial_annotation_id="ancien", event_type="bite"))
            session.add(TemporalEvent(id="ev-piste", track_id="trk", event_type="bite",
                                      frame_start=9100, frame_end=9100, frame_ref="absolute",
                                      source="manual"))

    def test_instant_sans_piste_date_et_plusieurs_bouchees(self):
        with session_scope(self.db_path) as session:
            add_fish_event(session, annotation_id="nu", event_type="bite", frame_start=9063)
            add_fish_event(session, annotation_id="nu", event_type="bite", frame_start=9102)
            add_fish_event(session, annotation_id="nu", event_type=self.flee, frame_start=9360)
        with session_scope(self.db_path) as session:
            rows = session.query(FishEvent).filter_by(spatial_annotation_id="nu").all()
            self.assertEqual(sorted(r.frame_start for r in rows), [9063, 9102, 9360])
            self.assertTrue(all(r.frame_start == r.frame_end for r in rows))
            counted = count_events(session, annotation_ids=["nu"], fps=FPS)
        self.assertEqual(counted["total"], 3)
        self.assertEqual([(r["key"], r["count"]) for r in counted["tally"]],
                         [("bite", 2), (self.flee, 1)])
        self.assertEqual(counted["summary"], "2 bouchées · 1 fuite")
        self.assertEqual(describe_time(counted["events"][0], FPS), "05:02,10")

    def test_duree_sans_suivi_et_refus_de_portee(self):
        with session_scope(self.db_path) as session:
            add_fish_event(session, annotation_id="nu", event_type="grazing",
                           frame_start=9330, frame_end=9120)       # fin avant début
            with self.assertRaises(ValueError):
                add_fish_event(session, annotation_id="nu", event_type="grazing",
                               frame_start=9000)                    # durée sans fin
            with self.assertRaises(ValueError):
                add_fish_event(session, annotation_id="nu", event_type="bite",
                               frame_start=9000, frame_end=9010)    # instant étalé
        with session_scope(self.db_path) as session:
            counted = count_events(session, annotation_ids=["nu"], fps=FPS)
        event = counted["events"][0]
        self.assertEqual((event["frame_start"], event["frame_end"]), (9120, 9330))
        self.assertEqual(event["track_id"], "")
        self.assertEqual(counted["summary"], "1 broutage (7 s)")
        self.assertEqual(describe_time(event, FPS), "05:04 → 05:11 (7 s)")

    def test_un_seul_compte_pour_la_fiche_le_registre_et_le_bilan(self):
        from src.annodb.session_stats import compute_session_stats

        with session_scope(self.db_path) as session:
            add_fish_event(session, annotation_id="nu", event_type="bite", frame_start=9063)
            add_fish_event(session, annotation_id="nu", event_type="grazing",
                           frame_start=9120, frame_end=9330)
        with session_scope(self.db_path) as session:
            per_fish = {a: count_events(session, annotation_ids=[a])["total"]
                        for a in ("nu", "suivi", "ancien")}
            whole = count_events(session, media_ids=["vid"])
            stats = compute_session_stats(session, session.get(MediaAsset, "vid"))
        # Poisson sans piste : 2 ; poisson suivi : la bouchée de sa piste ;
        # ancien drapeau : 1, daté à l'image du poisson.
        self.assertEqual(per_fish, {"nu": 2, "suivi": 1, "ancien": 1})
        self.assertEqual(whole["total"], sum(per_fish.values()))
        self.assertEqual(stats["event_total"], whole["total"])
        self.assertEqual(stats["event_tally"], whole["tally"])
        legacy = [e for e in whole["events"] if e["kind"] == "flag"][0]
        self.assertEqual(legacy["frame_start"], 9060)
        self.assertTrue(legacy["legacy"])

    def test_evenement_de_piste_partage_ne_compte_qu_une_fois(self):
        with session_scope(self.db_path) as session:
            session.get(SpatialAnnotation, "ancien").track_id = "trk"
        with session_scope(self.db_path) as session:
            whole = count_events(session, media_ids=["vid"])
            both = count_events(session, annotation_ids=["suivi", "ancien"])
        self.assertEqual(whole["total"], 2)          # la bouchée de piste + le drapeau
        self.assertEqual(both["total"], 2)
        self.assertEqual(tally(whole["events"] + whole["events"]), whole["tally"])

    def test_suppression_du_poisson_retire_ses_evenements(self):
        with session_scope(self.db_path) as session:
            add_fish_event(session, annotation_id="nu", event_type="bite", frame_start=9063)
            self.assertEqual(delete_for_annotation(session, "nu"), 1)
            self.assertEqual(count_events(session, annotation_ids=["nu"])["total"], 0)

    def test_exports_voient_les_evenements_sans_piste_avec_leur_poisson(self):
        with session_scope(self.db_path) as session:
            add_fish_event(session, annotation_id="nu", event_type="bite", frame_start=9063)
            add_fish_event(session, annotation_id="nu", event_type="grazing",
                           frame_start=9120, frame_end=9330)
        with session_scope(self.db_path) as session:
            events, _media, _tracks = export_behavior.collect_events(session)
        by_origin = {}
        for row in events:
            by_origin.setdefault(row["origin"], []).append(row)
        fish_rows = by_origin["fish_events"]
        self.assertEqual(sorted((r["event_type"], r["frame_start"], r["frame_end"]) for r in fish_rows),
                         [("bite", 9063, 9063), ("grazing", 9120, 9330)])
        self.assertTrue(all(r["annotation_id"] == "nu" and r["track_id"] is None for r in fish_rows))
        self.assertEqual(by_origin["spatial_behavior_flags"][0]["annotation_id"], "ancien")
        self.assertEqual(len(by_origin["temporal_events"]), 1)
        # Revue humaine (events.jsonl) : tous, avec leur poisson.
        export_behavior.write_events_jsonl(self.tmp_path, events=events, instance_of_track={})
        lines = [json.loads(l) for l in (self.tmp_path / export_behavior.EVENTS_JSONL)
                 .read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(lines), 4)
        self.assertIn("nu", {l["annotation_id"] for l in lines})
        # COCO-VID : l'événement sans piste sort, rattaché à son poisson.
        exclusions = ExportExclusions()
        payload, _types = export_tracking.build_track_events(
            events, [{"track_db_id": "trk", "id": 1, "video_id": 7}],
            [{"key": "bite", "scope": "instant", "label": "Bouchée"},
             {"key": "grazing", "scope": "interval", "label": "Broutage"}],
            resolve_image=lambda _m, _f: {"image_id": None, "file_name": None},
            exclusions=exclusions, video_id_of_media={"vid": 7},
        )
        self.assertEqual(len(payload), 4)
        fishless = [p for p in payload if p["annotation_db_id"] == "nu"]
        self.assertEqual(len(fishless), 2)
        self.assertTrue(all(p["track_id"] is None and p["video_id"] == 7 for p in fishless))
        self.assertEqual(exclusions.rows(), [])

    def test_resume_vide_et_durees_longues(self):
        self.assertEqual(summary_line([], FPS), "")
        rows = [{"key": "g", "label": "Broutage", "scope": "interval", "count": 1,
                 "frames": int(65 * FPS)}]
        self.assertEqual(summary_line(rows, FPS), "1 broutage (1 min 05 s)")
