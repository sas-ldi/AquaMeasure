"""Vérité restante du 07/12/2026 : ce que les données gardent et exportent.

1. Points A et B de chaque mesure : gardés (pixels de l'image source et de la
   vue rectifiée, images gauche et droite, empreinte de la calibration),
   relus pour l'écart gauche/droite d'une prise, recalculables avec une autre
   calibration ; une base ancienne s'ouvre et ses mesures disent qu'elles
   n'ont pas de points. CSV (colonnes point_*) et COCO (keypoints A, B).
2. `session.csv` : doute de la longueur (règle du bilan) et opérateur rempli
   avec l'annotateur à défaut de l'opérateur de la session.
9. Jeu broutage : vitesse du poisson (px/s, longueurs de corps par seconde,
   mm/s approchée par la longueur mesurée ou la profondeur) et extrait MP4
   brut de chaque positif ; un codec absent est dit, rien de faux.
"""

from __future__ import annotations

import csv
import json
import math
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from unittest import mock

import numpy as np

from annotations import session_fixture as fx
from annotations.helpers import TempDbCase, dispose_engine, set_camera_params_env, write_fake_calibration
from annotations import test_export_core as core_tests
from annotations import test_session_csv_tables as tables_tests

from src.annodb import export_grazing as eg
from src.annodb import measurement_points as mp
from src.annodb.connection import init_db, session_scope
from src.annodb.export_session_tables import CSV_README
from sqlalchemy import select
from src.annodb.models import CaptureSession, SpatialAnnotation, TrackSample

ROOT = Path(__file__).resolve().parents[2] / "src" / "annotations"
SCRIPT = ROOT / "scripts" / "export_session.py"

# Banc synthétique : deux caméras de 640 × 480, focale 800 px, base 60 mm,
# la droite tournée de 2° autour de l'axe vertical.
SIZE = (640, 480)
K = np.array([[800.0, 0, 320.0], [0, 800.0, 240.0], [0, 0, 1.0]])
ANGLE = math.radians(2.0)
ROT = np.array([[math.cos(ANGLE), 0, math.sin(ANGLE)], [0, 1, 0],
                [-math.sin(ANGLE), 0, math.cos(ANGLE)]])
A_3D = np.array([-50.0, 10.0, 600.0])
B_3D = np.array([70.0, -5.0, 640.0])


def _matrices(baseline_mm: float = 60.0) -> dict:
    return {"mtx1": K, "dist1": np.zeros(5), "mtx2": K.copy(), "dist2": np.zeros(5),
            "R": ROT, "T": np.array([[-baseline_mm], [0.0], [0.0]])}


def _project(point, rot=np.eye(3), t=np.zeros(3)):
    cam = rot @ point + t
    pix = K @ cam
    return [float(pix[0] / pix[2]), float(pix[1] / pix[2])]


def _synthetic_points(calibration_sha256: str = "sha-calib") -> dict:
    m = _matrices()
    t = m["T"].ravel()
    raw_left = [_project(A_3D), _project(B_3D)]
    raw_right = [_project(A_3D, ROT, t), _project(B_3D, ROT, t)]
    seed = mp.build_points(raw_left=raw_left, raw_right=raw_right, rect_left=raw_left,
                           rect_right=raw_right, left_frame_index=12, right_frame_index=15,
                           image_size=SIZE, length_mm=0.0)
    rect = mp.rectify_raw_points(seed, m)
    return mp.build_points(
        raw_left=raw_left, raw_right=raw_right, rect_left=rect["left"], rect_right=rect["right"],
        left_frame_index=12, right_frame_index=15, image_size=SIZE,
        length_mm=float(np.linalg.norm(B_3D - A_3D)), calibration_sha256=calibration_sha256,
    )


class MeasurementPointsTest(TempDbCase):
    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            project = fx.project(db)
            self.media = fx.media(db, project, self.tmp_path / "g.avi", 30)
            self.ann = fx.fish(db, self.media, 12, taxon_id=None, length=147.4)

    def test_recalcul_de_la_longueur_depuis_les_points_bruts(self):
        points = _synthetic_points()
        true = float(np.linalg.norm(B_3D - A_3D))
        self.assertAlmostEqual(mp.recompute_length_mm(points, _matrices()), true, delta=0.2)
        # Une autre calibration (base 10 % plus longue) donne une autre longueur,
        # recalculée sans reposer les points.
        self.assertAlmostEqual(mp.recompute_length_mm(points, _matrices(66.0)), true * 1.1, delta=0.3)

    def test_base_ancienne_s_ouvre_et_ses_mesures_disent_sans_points(self):
        dispose_engine()
        con = sqlite3.connect(self.db_path)
        con.execute(f"ALTER TABLE spatial_annotations DROP COLUMN {mp.POINTS_COLUMN}")
        con.commit()
        con.close()
        with session_scope(self.db_path) as db:
            row = db.get(SpatialAnnotation, self.ann)
            read = mp.stored_points(row.measurement_mm, row.measurement_points_json)
        self.assertEqual(read["status"], mp.STATUS_NOT_STORED)
        self.assertIn("non enregistrés", read["text"])
        con = sqlite3.connect(self.db_path)
        columns = [r[1] for r in con.execute("PRAGMA table_info(spatial_annotations)")]
        con.close()
        self.assertIn(mp.POINTS_COLUMN, columns)

    def test_points_relus_pour_l_ecart_d_une_prise_meme_calibration_seulement(self):
        points = _synthetic_points("sha-1")
        with session_scope(self.db_path) as db:
            row = db.get(SpatialAnnotation, self.ann)
            row.measurement_mm = points["length_mm"]
            row.measurement_points_json = mp.dumps_points(points)
            other = fx.fish(db, self.media, 14, taxon_id=None, length=200.0)
            # Longueur changée à la main après les points : jamais relue comme mesurée.
            db.get(SpatialAnnotation, other).measurement_points_json = mp.dumps_points(points)
        with session_scope(self.db_path) as db:
            shifts = mp.measured_prise_shifts(db, self.media, "sha-1")
            self.assertEqual(mp.measured_prise_shifts(db, self.media, "autre"), {})
            status = mp.stored_points(200.0, mp.dumps_points(points))["status"]
        self.assertEqual(list(shifts), [("mesure", self.ann)])
        expected = mp.rectified_shift_px(points)
        self.assertGreater(expected, 0)
        self.assertAlmostEqual(shifts[("mesure", self.ann)], expected)
        self.assertEqual(status, mp.STATUS_OTHER_LENGTH)


class SessionCsvTruthTest(tables_tests.SessionCsvTablesTest):
    """Doute, points et opérateur dans `session.csv` (fixture des tables)."""

    def test_doute_points_et_operateur_dans_session_csv(self):
        points = _synthetic_points()
        with session_scope(self.db_path) as db:
            measured = db.get(SpatialAnnotation, "second-measure")
            measured.measurement_mm = points["length_mm"]
            measured.measurement_points_json = mp.dumps_points(points)
            db.get(SpatialAnnotation, "session-ann-2").measurement_mm = 92926.3
            self.assertFalse((db.get(CaptureSession, self.session_id).operator or "").strip())
        output, _ = self.export_tables("verite")
        rows = {r["annotation_id"]: r for r in self.rows(output, "session.csv")}
        # Doute : la règle du bilan (92 926,3 mm est hors de toute longueur plausible).
        self.assertEqual(rows["session-ann-2"]["measurement_doubtful"], "1")
        self.assertTrue(rows["session-ann-2"]["measurement_doubt_reason"])
        self.assertEqual(rows["second-measure"]["measurement_doubtful"], "0")
        # Points : gardés avec la nouvelle mesure, « not_stored » pour l'ancienne.
        new = rows["second-measure"]
        self.assertEqual(new["measurement_points_status"], mp.STATUS_STORED)
        self.assertAlmostEqual(float(new["point_a_left_x"]), points["raw"]["left"][0][0], places=2)
        self.assertAlmostEqual(float(new["point_b_right_y"]), points["raw"]["right"][1][1], places=2)
        self.assertEqual(new["points_right_frame_index"], "15")
        self.assertEqual(rows["session-ann-1"]["measurement_points_status"], mp.STATUS_NOT_STORED)
        self.assertEqual(rows["session-ann-1"]["point_a_left_x"], "")
        # Opérateur : la session n'en a pas, l'annotatrice de ses observations le remplit.
        self.assertEqual({r["operator"] for r in rows.values()}, {"Camille"})
        readme = CSV_README
        for needle in ("measurement_doubtful", "not_stored", "operator"):
            self.assertIn(needle, readme)

    def test_operateur_vide_si_personne_ne_s_est_identifie(self):
        with session_scope(self.db_path) as db:
            for ann in db.query(SpatialAnnotation).all():
                ann.author = None
        output, _ = self.export_tables("sans-nom")
        self.assertEqual({r["operator"] for r in self.rows(output, "session.csv")}, {""})


# Seuls les tests ci-dessus : ceux de la fixture tournent dans leur module.
for _name in [n for n in dir(tables_tests.SessionCsvTablesTest) if n.startswith("test_")]:
    setattr(SessionCsvTruthTest, _name, None)


class CocoKeypointsTest(core_tests.PhotoFixture):
    def test_points_a_et_b_en_keypoints_coco(self):
        # Photo 64 × 48 : points posés sur une image de 640 × 480, ramenés à l'échelle.
        points = mp.build_points(raw_left=[(100.0, 200.0), (300.0, 260.0)],
                                 raw_right=[(80.0, 200.0), (280.0, 260.0)],
                                 rect_left=[(0, 0), (1, 1)], rect_right=[(0, 0), (1, 1)],
                                 left_frame_index=0, right_frame_index=0, image_size=(640, 480),
                                 length_mm=123.4)
        with session_scope(self.db_path) as db:
            row = db.get(SpatialAnnotation, "ann-m00-0")
            row.measurement_mm = 123.4
            row.measurement_points_json = mp.dumps_points(points)
            db.get(SpatialAnnotation, "ann-m00-1").measurement_mm = 99.0  # ancienne : sans points
        result = self.export("coco")
        coco = json.loads((result.output_dir / "instances_family.json").read_text(encoding="utf-8"))
        by_id = {a["attributes"]["spatial_annotation_id"]: a for a in coco["annotations"]}
        self.assertEqual(by_id["ann-m00-0"]["keypoints"], [10.0, 20.0, 2, 30.0, 26.0, 2])
        self.assertEqual(by_id["ann-m00-0"]["num_keypoints"], 2)
        self.assertEqual(by_id["ann-m00-1"]["num_keypoints"], 0)
        self.assertEqual(by_id["ann-m00-1"]["attributes"]["measurement_points_status"],
                         mp.STATUS_NOT_STORED)
        self.assertTrue(all(c["keypoints"] == ["A", "B"] for c in coco["categories"]))


# ── Point 9 : vitesse et extraits vidéo du jeu broutage ────────────────────

STEP_PX = 1          # le cadre avance d'un pixel par image
DEPTH_MM = 500.0
TRACK = list(range(0, 101, 2))
BOX_PX = 20          # cadre carré de 20 px : diagonale 28,28 px
LENGTH_MM = 150.0
# Prise 1 : poisson mesuré et profondeur ; prise 2 : profondeur sans longueur ;
# prise 3 : poisson mesuré sans profondeur (position_z_mm jamais écrite, le
# cas réel de la relecture du 07/12).
TAKES = ((LENGTH_MM, DEPTH_MM), (None, DEPTH_MM), (LENGTH_MM, None))


class GrazingSpeedAndClipsTest(TempDbCase):
    def setUp(self):
        super().setUp()
        from src.annodb.storage_config import set_data_root

        set_data_root(self.tmp_path / "donnees")
        init_db(self.db_path, seed=False)
        self.calib = write_fake_calibration(self.tmp_path / "camera_parameters",
                                            width=fx.VIDEO_W, height=fx.VIDEO_H)
        set_camera_params_env(self, self.calib)
        with session_scope(self.db_path) as db:
            project = fx.project(db)
            fx.event_types(db)
            taxon = fx.species(db, 1)[0]
            self.sid, pairs = fx.session_with_takes(db, project, self.tmp_path / "vidéos",
                                                    name="Vitesse", takes=3, frames=120)
            for index, (pair, (length, depth)) in enumerate(zip(pairs, TAKES)):
                track_id = str(uuid.uuid4())
                db.add(fx.Track(id=track_id, media_id=pair["left"], external_track_id=index + 1,
                                first_frame=TRACK[0], last_frame=TRACK[-1], source="manual"))
                for frame in TRACK:
                    x1 = 5 + STEP_PX * frame
                    db.add(TrackSample(
                        track_id=track_id, frame_index=frame, cx=x1 + 10, cy=50,
                        bbox_json=json.dumps({"x_min": x1, "y_min": 40, "x_max": x1 + BOX_PX,
                                              "y_max": 40 + BOX_PX}),
                        position_z_mm=depth, origin="keyframe"))
                db.flush()
                fx.fish(db, pair["left"], 10, taxon_id=taxon, length=length, track_id=track_id)
                fx.event(db, track_id, "grazing", 20, 40)
                fx.event(db, track_id, "bite", 70)

    def _export(self) -> Path:
        process = subprocess.run(
            [sys.executable, str(SCRIPT), "--db", str(self.db_path), "--out",
             str(self.tmp_path / "exports"), "--format", "grazing", "--session", self.sid],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        from annotations.test_grazing_export import _result

        return Path(_result(process.stdout)["output_path"])

    def test_vitesse_connue_et_extrait_lisible_au_bon_nombre_d_images(self):
        import cv2

        package = self._export()
        with (package / eg.SEGMENTS_CSV).open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        positives = [r for r in rows if r["type"] == eg.KIND_POSITIVE]
        negatives = [r for r in rows if r["type"] == eg.KIND_NEGATIVE]
        self.assertTrue(positives and negatives)
        fps = fx.VIDEO_FPS
        _r1, _r2, p1, *_ = cv2.stereoRectify(
            *(np.load(self.calib / f"{n}.npy") for n in ("mtx1", "dist1", "mtx2", "dist2")),
            (fx.VIDEO_W, fx.VIDEO_H), np.load(self.calib / "R.npy"), np.load(self.calib / "T.npy"),
            alpha=0)
        focal = float(p1[0][0])
        diagonal = math.hypot(BOX_PX, BOX_PX)
        sources = set()
        for row in rows:
            with self.subTest(row["segment_id"]):
                self.assertAlmostEqual(float(row["vitesse_px_s_moyenne"]), STEP_PX * fps, places=2)
                self.assertAlmostEqual(float(row["vitesse_px_s_max"]), STEP_PX * fps, places=2)
                self.assertAlmostEqual(float(row["longueur_px"]), diagonal, delta=0.051)
                self.assertAlmostEqual(float(row["vitesse_lc_s_moyenne"]), STEP_PX * fps / diagonal,
                                       delta=0.0006)
                source = row["source_vitesse_mm"]
                sources.add(source)
                speed_mm = float(row["vitesse_mm_s_approx_moyenne"])
                if row["longueur_mm"]:
                    # Poisson mesuré : longueurs de corps par seconde × longueur, avec
                    # ou sans profondeur.
                    self.assertEqual(source, eg.SPEED_MM_FROM_LENGTH)
                    self.assertAlmostEqual(speed_mm, STEP_PX * fps / diagonal * LENGTH_MM, delta=0.051)
                else:
                    self.assertEqual(source, eg.SPEED_MM_FROM_DEPTH)
                    self.assertEqual(float(row["distance_cameras_mm"]), DEPTH_MM)
                    self.assertAlmostEqual(speed_mm, STEP_PX * fps * DEPTH_MM / focal, delta=0.051)
        self.assertEqual(sources, {eg.SPEED_MM_FROM_LENGTH, eg.SPEED_MM_FROM_DEPTH})
        no_depth = [r for r in rows if r["longueur_mm"] and not r["distance_cameras_mm"]]
        self.assertTrue(no_depth, "une piste sans profondeur, poisson mesuré")
        self.assertTrue(all(r["vitesse_mm_s_approx_moyenne"] for r in no_depth))
        for row in negatives:
            self.assertEqual(row["extrait_video"], "")
        jsonl = {json.loads(l)["segment_id"]: json.loads(l) for l in
                 (package / eg.SEGMENTS_JSONL).read_text(encoding="utf-8").splitlines() if l}
        media_of = {}
        with session_scope(self.db_path) as db:
            for seg_id, seg in jsonl.items():
                media_of[seg_id] = db.get(fx.MediaAsset, seg["media_id"]).rel_path
        for row in positives:
            with self.subTest(clip=row["segment_id"]):
                self.assertEqual(row["extrait_video"], f"{eg.EXTRACTS_DIR}/{row['segment_id']}.mp4")
                self.assertEqual(jsonl[row["segment_id"]]["extrait_video"], row["extrait_video"])
                clip = cv2.VideoCapture(str(package / row["extrait_video"]))
                self.assertTrue(clip.isOpened())
                frames = []
                while True:
                    ok, frame = clip.read()
                    if not ok:
                        break
                    frames.append(frame)
                clip.release()
                start, end = int(row["extrait_debut"]), int(row["extrait_fin"])
                self.assertEqual(len(frames), end - start + 1)
                # Image brute de la bonne vidéo, à la bonne image (teinte = image × 3).
                src = cv2.VideoCapture(media_of[row["segment_id"]])
                src.set(cv2.CAP_PROP_POS_FRAMES, start)
                _ok, first = src.read()
                src.release()
                self.assertLess(float(np.abs(frames[0].astype(float) - first.astype(float)).mean()), 4.0)
        report = json.loads((package / eg.REPORT_NAME).read_text(encoding="utf-8"))
        self.assertEqual(report["extraits_video"]["ecrits"], len(positives))
        self.assertEqual(report["extraits_video"]["echecs"], [])
        readme = next(package.glob("LISEZ*"), None)
        text = readme.read_text(encoding="utf-8") if readme else ""
        self.assertIn("une approximation, le poisson est supposé parallèle à l'image",
                      " ".join(text.split()))
        self.assertIn("diagonale médiane", text)
        for column in ("vitesse_px_s_moyenne", "vitesse_lc_s_moyenne", "source_vitesse_mm",
                       "vitesse_mm_s_approx_moyenne"):
            self.assertIn(column, text)
        for cause in (eg.CLIP_MISSING, eg.CLIP_UNREADABLE, eg.CLIP_NO_CODEC):
            self.assertIn(f"« {cause} »", text)

    def test_longueur_douteuse_ne_nourrit_pas_la_vitesse(self):
        # Même règle que le bilan : 92 926,3 mm est douteuse, elle ne donne ni
        # longueur_mm ni vitesse en mm/s ; la piste retombe sur la profondeur.
        with session_scope(self.db_path) as db:
            for ann in db.scalars(select(SpatialAnnotation).where(
                    SpatialAnnotation.measurement_mm.is_not(None))):
                ann.measurement_mm = 92926.3
        package = self._export()
        with (package / eg.SEGMENTS_CSV).open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertTrue(rows)
        for row in rows:
            with self.subTest(row["segment_id"]):
                self.assertEqual(row["longueur_mm"], "")
                self.assertNotEqual(row["source_vitesse_mm"], eg.SPEED_MM_FROM_LENGTH)

    def test_codec_absent_l_export_continue_et_le_dit(self):
        import cv2

        class _Closed:
            def __init__(self, *a, **k):
                pass

            def isOpened(self):  # noqa: N802 - API OpenCV
                return False

            def release(self):
                pass

        with session_scope(self.db_path) as db:
            segments = [{"type": eg.KIND_POSITIVE, "segment_id": "pos-00001",
                         "media_id": db.query(fx.MediaAsset).first().id,
                         "extrait_debut": 0, "extrait_fin": 9, "fps": fx.VIDEO_FPS},
                        {"type": eg.KIND_NEGATIVE, "segment_id": "neg-00001",
                         "media_id": "", "extrait_debut": 0, "extrait_fin": 9, "fps": fx.VIDEO_FPS}]
            with mock.patch.object(cv2, "VideoWriter", _Closed):
                report = eg.write_clips(db, self.tmp_path / "paquet", segments)
        self.assertEqual(report["ecrits"], 0)
        self.assertEqual(report["voulus"], 1)
        self.assertIn("codec", report["echecs"][0]["raison"])
        self.assertEqual([s["extrait_video"] for s in segments], ["", ""])
        self.assertFalse(list((self.tmp_path / "paquet").rglob("*.mp4")))
        summary = {"outside_lost": {}, "partial": {}, "split": {}, "images": {},
                   "negatives": 1, "positives": 1, "extraits_video": report}
        self.assertTrue(any("extrait vidéo non écrit" in r for r in eg.incomplete_reasons(summary)))

    # ── Relecture : causes, avancement, position après le saut ────────────

    def _source(self) -> str:
        with session_scope(self.db_path) as db:
            return db.query(fx.MediaAsset).first().rel_path

    def test_introuvable_et_illisible_sont_deux_causes(self):
        missing, reason, _sure = eg.write_clip(self.tmp_path / "absente.mp4",
                                               self.tmp_path / "x" / "a.mp4", 0, 4, fx.VIDEO_FPS)
        self.assertEqual(missing, 0)
        self.assertTrue(reason.startswith(eg.CLIP_MISSING), reason)
        broken = self.tmp_path / "abimee.mp4"
        broken.write_bytes(b"pas une video")
        count, reason, _sure = eg.write_clip(broken, self.tmp_path / "x" / "b.mp4", 0, 4, fx.VIDEO_FPS)
        self.assertEqual(count, 0)
        self.assertTrue(reason.startswith(eg.CLIP_UNREADABLE), reason)
        self.assertNotEqual(eg.CLIP_MISSING, eg.CLIP_UNREADABLE)

    def test_avancement_des_extraits(self):
        seen = []
        with session_scope(self.db_path) as db:
            media = db.query(fx.MediaAsset).first().id
            segments = [{"type": eg.KIND_POSITIVE, "segment_id": f"pos-{n:05d}", "media_id": media,
                         "extrait_debut": 10 * n, "extrait_fin": 10 * n + 4, "fps": fx.VIDEO_FPS}
                        for n in range(3)]
            report = eg.write_clips(db, self.tmp_path / "paquet", segments,
                                    progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(seen, [(1, 3), (2, 3), (3, 3)])
        self.assertEqual(report["ecrits"], 3)
        for segment in segments:
            clip = self.tmp_path / "paquet" / segment["extrait_video"]
            self.assertEqual(eg.count_clip_frames(clip), 5, "mp4v relu par OpenCV, 5 images")

    def test_saut_mal_tombe_relu_puis_rattrape_ou_dit_incertain(self):
        import cv2

        real = cv2.VideoCapture
        source = self._source()

        class _Keyframes:
            """Le premier saut tombe 5 images trop tôt (image clé), et le dit."""

            def __init__(self, path, honest=True):
                self.cap = real(path)
                self.first = True
                self.honest = honest

            def set(self, prop, value):
                if prop == cv2.CAP_PROP_POS_FRAMES and self.first:
                    self.first = False
                    return self.cap.set(prop, max(0, int(value) - 5))
                return self.cap.set(prop, value)

            def get(self, prop):
                value = self.cap.get(prop)
                return value if self.honest or prop != cv2.CAP_PROP_POS_FRAMES else value + 999

            def __getattr__(self, name):
                return getattr(self.cap, name)

        start = 40
        with mock.patch.object(cv2, "VideoCapture", lambda p: _Keyframes(p) if Path(p).name == Path(source).name else real(p)):
            count, reason, sure = eg.write_clip(Path(source), self.tmp_path / "s" / "a.mp4",
                                                start, start + 4, fx.VIDEO_FPS)
        self.assertEqual((count, reason, sure), (5, "", True))
        clip = real(str(self.tmp_path / "s" / "a.mp4"))
        _ok, first = clip.read()
        clip.release()
        src = real(source)
        src.set(cv2.CAP_PROP_POS_FRAMES, start)
        _ok, expected = src.read()
        src.release()
        self.assertLess(float(np.abs(first.astype(float) - expected.astype(float)).mean()), 4.0,
                        "la première image est bien celle visée")
        with session_scope(self.db_path) as db:
            media = db.query(fx.MediaAsset).first().id
            segments = [{"type": eg.KIND_POSITIVE, "segment_id": "pos-00009", "media_id": media,
                         "extrait_debut": start, "extrait_fin": start + 4, "fps": fx.VIDEO_FPS}]
            with mock.patch.object(cv2, "VideoCapture",
                                   lambda p: _Keyframes(p, honest=False) if Path(p).name == Path(source).name else real(p)):
                report = eg.write_clips(db, self.tmp_path / "paquet2", segments)
        self.assertEqual(report["positions_incertaines"], ["pos-00009"])
        summary = {"outside_lost": {}, "partial": {}, "split": {}, "images": {},
                   "negatives": 1, "positives": 1, "extraits_video": report}
        self.assertTrue(any("non vérifiée" in r for r in eg.incomplete_reasons(summary)))
