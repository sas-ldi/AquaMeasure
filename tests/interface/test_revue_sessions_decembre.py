"""Relecture du lot F de décembre 2026 (après 1edf719).

Les deux preuves de la relecture (`PreuvesRevueTest`, recopiées de
`revue-sessions/preuves/test_preuves_revue.py`) et la preuve en base
(`preuve_db.py`, `CalibrationParDefautEnBaseTest`), puis un test par défaut :

- BLOQUANT : retirer, remplacer ou déplacer une prise ne change jamais la
  calibration par défaut (calibration 1) de la session.
- MAJEUR : l'aperçu et la confirmation d'une recalibration portent sur la
  calibration visée (son erreur, ses prises, « première calibration »).
- Mineurs : aucun code interne à l'écran et un bouton « Apprendre » qui ne
  compte que ce qui peut l'être ; une suppression après l'export repasse la
  session « En cours » ; une calibration au bon format non calculée est
  proposée au calcul ; le bilan de plusieurs sessions suit la règle « mesurée »
  et la médiane non arrondie du bilan d'une session.
"""

from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_sessions_decembre_2026 import DecembreBase, _calibration, _fish, _species  # noqa: E402

from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as session_module  # noqa: E402
from src.controllers.app_controller import PAGE_MEASURE  # noqa: E402


class PreuvesRevueTest(DecembreBase):
    """Recopie des preuves de la relecture (elles échouaient sur 1edf719)."""

    def _three_takes(self):
        sid, sha1, sha2 = self._two_calibrations()
        self.sessions.addTakes([
            {"left": self.videos["G96"], "right": self.videos["D96"]},
            {"left": self.videos["L1"], "right": self.videos["R1"]},
            {"left": self.videos["G96b"], "right": self.videos["D96b"]},
        ])
        self._pump()
        # Lot G : les prises ajoutées suivent la dernière calibration (la 2) ;
        # le choix de Mesure met les deux prises 96 × 64 sur la calibration 1.
        for name in ("G96", "G96b"):
            self.assertTrue(self.sessions.setTakeCalibration(self._pair(sid, name)["pair_id"], 1))
        return sid, sha1, sha2

    def test_retirer_une_prise_ecrase_la_calibration_1(self):
        sid, sha1, sha2 = self._three_takes()
        last = self._pair(sid, "G96b")
        self.assertTrue(self.sessions.detachTake(last["pair_id"]))
        self._pump()
        s = self._session(sid)
        self.assertEqual(s["calibrations"][0]["sha256"], sha1, "calibration 1 écrasée par celle de la 2")
        # Les prises gardent chacune la leur, et la suivante importée prend la 1.
        self.assertEqual([(p["label"], p["calibration_label"]) for p in s["pairs"]],
                         [("Prise 1", "Calibration 1"), ("Prise 2", "Calibration 2")])

    def test_apercu_recalibrer_la_2_parle_de_la_1(self):
        sid, sha1, sha2 = self._three_takes()
        self.assertTrue(self.sessions.activateCalibrationNumber(2))
        self._pump()
        p = self.sessions.calibrationChangePreview("")
        self.assertNotIn(self._pair(sid, "G96")["number"], p["follow"],
                         "aperçu de la calibration 2 annonce que les prises de la 1 la suivront")
        self.assertEqual(p["follow"], [self._pair(sid, "L1")["number"]])
        self.assertIn("calibration 2", p["title"])


class CalibrationParDefautEnBaseTest(DecembreBase):
    """Preuve en base (`preuve_db.py`), étendue au remplacement et au déplacement."""

    def _setup(self):
        from src.annodb import calibrations as C
        from src.annodb import sessions as S
        from src.annodb.models import MediaAsset, Project
        from sqlalchemy import select

        db = self._db
        pid = db.scalars(select(Project.id)).first()
        if pid is None:
            pid = str(uuid.uuid4())
            db.add(Project(id=pid, name="p"))
            db.flush()
        cap = S.create_session(db, name="Mada", site="Nosy", session_date="2026-11-20")
        c1 = C.register_calibration(db, profile_name="classic", sha256="a" * 64, image_width=640, image_height=480)
        c2 = C.register_calibration(db, profile_name="classic", sha256="b" * 64, image_width=1920, image_height=1080)
        S.set_session_calibration(db, cap.id, calibration_id=c1.id, calibration_profile="classic",
                                  calibration_sha256=c1.sha256)
        n = C.add_session_calibration(db, cap.id)
        C.set_slot_calibration(db, cap.id, n, c2.id)
        ids = []
        for i in range(8):
            m = MediaAsset(id=str(uuid.uuid4()), project_id=pid, media_type="video", rel_path=f"v{i}.mp4")
            db.add(m)
            db.flush()
            ids.append(m.id)
        for k in range(3):
            S.attach_media_pair(db, cap.id, left_media_id=ids[2 * k], right_media_id=ids[2 * k + 1],
                                calibration_id=c1.id, calibration_sha256=c1.sha256,
                                calibration_profile="classic")
        pairs = S.media_pairs(db, cap.id)
        C.set_pair_calibration(db, pairs[1].id, c2.id)   # prise 2 -> calibration 2
        return cap.id, c1, c2, pairs, ids

    def _slots(self, sid):
        from src.annodb import calibrations as C

        return [s["calibration_id"] for s in C.session_calibration_slots(self._db, sid)]

    def _run(self, gesture):
        from src.annodb.connection import session_scope

        with session_scope() as db:
            self._db = db
            sid, c1, c2, pairs, ids = self._setup()
            gesture(db, sid, c1, c2, pairs, ids)
            self.assertEqual(self._slots(sid), [c1.id, c2.id], "la calibration 1 n'a pas bougé")

    def test_retirer_la_derniere_prise(self):
        from src.annodb import sessions as S

        # Le scénario de la relecture : prise 2 sur la calibration 2, on
        # retire la prise 3 ; la prise 2 devient la dernière.
        self._run(lambda db, sid, c1, c2, pairs, ids: S.detach_media_pair(db, pairs[2].id))

    def test_remplacer_et_deplacer_une_prise(self):
        from src.annodb import sessions as S

        def gesture(db, sid, c1, c2, pairs, ids):
            # Remplacer une vidéo de la prise 2 (calibration 2).
            S.replace_pair_media(db, pairs[1], left_media_id=ids[6])
            self.assertEqual(self._slots(sid), [c1.id, c2.id])
            # La prise 3 part ailleurs : la 2 devient la dernière prise.
            other = S.create_session(db, name="Ailleurs", site="Nosy", session_date="2026-11-21")
            S.move_media_pair(db, pairs[2].id, other.id)
            self.assertIsNone(db.get(type(other), other.id).calibration_id,
                              "la session d'arrivée n'adopte pas une calibration en silence")

        self._run(gesture)

    def test_attacher_remplit_une_session_sans_calibration_sans_jamais_ecraser(self):
        from src.annodb import calibrations as C
        from src.annodb import sessions as S
        from src.annodb.connection import session_scope
        from src.annodb.models import CaptureSession, MediaAsset, Project
        from sqlalchemy import select

        with session_scope() as db:
            pid = db.scalars(select(Project.id)).first()
            cap = S.create_session(db, name="Vide", site="Nosy", session_date="2026-11-20")
            c1 = C.register_calibration(db, profile_name="classic", sha256="c" * 64)
            c2 = C.register_calibration(db, profile_name="classic", sha256="d" * 64)
            ids = []
            for i in range(4):
                m = MediaAsset(id=str(uuid.uuid4()), project_id=pid, media_type="video", rel_path=f"w{i}.mp4")
                db.add(m)
                db.flush()
                ids.append(m.id)
            S.attach_media_pair(db, cap.id, left_media_id=ids[0], right_media_id=ids[1],
                                calibration_id=c1.id, calibration_sha256=c1.sha256)
            self.assertEqual(db.get(CaptureSession, cap.id).calibration_id, c1.id)
            S.attach_media_pair(db, cap.id, left_media_id=ids[2], right_media_id=ids[3],
                                calibration_id=c2.id, calibration_sha256=c2.sha256)
            self.assertEqual(db.get(CaptureSession, cap.id).calibration_id, c1.id)


class ApercuDeLaCalibrationViseeTest(DecembreBase):
    def test_refaire_la_2_dit_son_erreur_et_ses_prises(self):
        sid, sha1, sha2 = self._two_calibrations()
        self.sessions.addTakes([
            {"left": self.videos["G96"], "right": self.videos["D96"]},
            {"left": self.videos["L1"], "right": self.videos["R1"]},
        ])
        self._pump()
        self.assertTrue(self.sessions.setTakeCalibration(self._pair(sid, "G96")["pair_id"], 1))
        # La 2 recalculée avec une autre erreur que la 1 (0,40 px).
        self.assertTrue(self.sessions.activateCalibrationNumber(2))
        _calibration(sc.workbench_dir(), (64, 48), -131.0, rmse=0.9)
        self.sessions._on_calibration_saved()
        self._pump()
        self.assertTrue(self.sessions.activateCalibrationNumber(2))
        self.assertTrue(self.sessions._confirm_recalibration(lambda: None))
        spec = self.asked[-1]
        self.assertEqual(spec["title"], f"Refaire la calibration 2 de « {self.sessions.selectedName} » ?")
        self.assertIn(session_module.format_rmse(0.9), spec["text"])
        self.assertNotIn(session_module.format_rmse(0.4), spec["text"])
        number = self._pair(sid, "L1")["number"]
        self.assertIn(f"La prise {number} la suivra.", spec["text"])
        self._answer(False)

    def test_premiere_calibration_sans_remplacera(self):
        sid, _sha1, _sha2 = self._two_calibrations()
        self.sessions.prepareNewCalibration()
        self.assertTrue(self.sessions.setMireVideos(self.videos["G96"], self.videos["D96"]))
        self.assertEqual(sc.read_active()["number"], 3)
        preview = self.sessions.calibrationChangePreview("")
        self.assertFalse(preview["hasCalibration"])
        self.assertEqual(preview["number"], 3)
        self.assertIn("première calibration", preview["text"])
        self.assertIn("calibration 3", preview["text"])
        self.assertNotIn("remplacera", preview["text"])
        # Rien à confirmer : la calibration 3 n'a jamais été calculée.
        self.assertFalse(self.sessions._confirm_recalibration(lambda: None))


class CalibrationNonCalculeeAuBonFormatTest(DecembreBase):
    def test_calibration_2_pas_encore_calculee_la_prise_prend_la_1(self):
        # Lot G (12/12/2026) : plus de « Calibrer la calibration 2 » proposé à
        # une prise selon son format. La prise ajoutée prend la dernière
        # calibration calculée (la 1) ; la calibration 2, mire chargée, reste
        # l'étape suivante de la session.
        sid = self._create()
        self._select(sid)
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        self._calibrate_workbench((96, 64), -100.0)
        self.sessions.prepareNewCalibration()
        self.assertTrue(self.sessions.setMireVideos(self.videos["L2"], self.videos["R2"]))
        self.assertEqual(self.sessions.addTakes([{"left": self.videos["L1"], "right": self.videos["R1"]}]), 1)
        self._pump()
        pair = self._pair(sid, "L1")
        self.assertEqual(pair["calibration_number"], 1)
        take = self._take(pair["pair_id"])
        for retired in ("calibrationMismatch", "formatDecision", "rowAction", "calibrateNumber"):
            self.assertNotIn(retired, take)
        self.assertEqual(self.sessions.nextStep["label"], "Synchroniser la mire 2")
        # Ouvrir la prise en Mesure l'ouvre, sans détour par la calibration 2.
        self.assertTrue(self.sessions.activateCalibrationNumber(1))
        self.sessions.openTakeOnPage(pair["pair_id"], PAGE_MEASURE)
        self.sessions.waitTakeVerified(20)
        self._pump()
        self.assertEqual(sc.read_active()["pair_id"], pair["pair_id"])
        self.assertNotIn("attend la calibration", self.sessions.statusText)

    def test_calibration_non_calculee_jamais_prise_par_defaut(self):
        # La calibration 2 retenue (mire chargée) mais pas calculée : une prise
        # sans calibration prend la dernière calculée, jamais celle-là.
        self.assertFalse(hasattr(session_module, "format_decision"))
        sid = self._create()
        self._select(sid)
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        self._calibrate_workbench((96, 64), -100.0)
        self.sessions.prepareNewCalibration()
        self.assertTrue(self.sessions.setMireVideos(self.videos["L2"], self.videos["R2"]))
        sc.remember_calibration(sid, 2)
        self.assertEqual(self.sessions.addTakes([{"left": self.videos["L1"], "right": self.videos["R1"]}]), 1)
        self._pump()
        self.assertEqual(self._pair(sid, "L1")["calibration_number"], 1)


class SuppressionApresExportTest(DecembreBase):
    def _exported(self, event_id: str = ""):
        from src.annodb.connection import session_scope
        from src.annodb.fish_events import FishEvent, ensure_table
        from src.annodb.models import CaptureSession
        from src.annodb.sessions import STATUS_EXPORTED

        sid = self._create()
        self._select(sid)
        self._attach(sid, "L1", "R1", frame_offset=0)
        media = self._pair(sid, "L1")["left_media_id"]
        ann = _fish(media)
        if event_id:
            with session_scope() as db:
                ensure_table(db)
                db.add(FishEvent(id=event_id, spatial_annotation_id=ann, media_id=media,
                                 event_type="feeding", frame_start=5, frame_end=5))
        with session_scope() as db:
            db.get(CaptureSession, sid).status = STATUS_EXPORTED
        self.sessions.refresh()
        self.assertEqual(self._session(sid)["status"], STATUS_EXPORTED)
        return sid, media, ann

    def test_poisson_supprime_apres_export(self):
        import fish_annotate as fa
        from src.annodb.sessions import STATUS_ACTIVE

        sid, _media, ann = self._exported()
        fa.delete_observation(ann)
        self.sessions.refresh()
        self.assertEqual(self._session(sid)["status"], STATUS_ACTIVE)
        self.assertEqual(self._session(sid)["status_label"], "En cours")

    def test_evenement_supprime_apres_export(self):
        from src.annodb.connection import session_scope
        from src.annodb.fish_events import delete_fish_event
        from src.annodb.sessions import STATUS_ACTIVE

        # Événement posé avant l'export, retiré après.
        event_id = str(uuid.uuid4())
        sid, _media, _ann = self._exported(event_id)
        with session_scope() as db:
            self.assertTrue(delete_fish_event(db, event_id))
        self.sessions.refresh()
        self.assertEqual(self._session(sid)["status"], STATUS_ACTIVE)


class ApprentissageSansCodeInterneTest(DecembreBase):
    def _session_with(self, count: int) -> tuple[str, list[str]]:
        taxa = _species(1)
        sid = self._create()
        self._select(sid)
        self._attach(sid, "L1", "R1", frame_offset=0)
        media = self._pair(sid, "L1")["left_media_id"]
        return sid, [_fish(media, frame, taxon_id=taxa[0]) for frame in range(1, count + 1)]

    def _learnable(self) -> int:
        self.sessions.refreshReport()
        self.assertTrue(self.sessions.waitReport(20))
        return int(self.sessions.report["learning"]["learnable"])

    def test_phrase_et_bouton_qui_disparait(self):
        sid, (a, b) = self._session_with(2)
        self.assertEqual(self._learnable(), 2)
        reasons = {a: "crop_invalide", b: "media_absent"}
        self.sessions._session_learner = lambda ann_id, _sid: {"ok": False, "reason": reasons[ann_id]}
        self.assertTrue(self.sessions.learnFromSession())
        self.assertTrue(self.sessions.waitLearning(20))
        said = self.sessions.statusText
        self.assertNotIn("crop_invalide", said)
        self.assertNotIn("media_absent", said)
        self.assertIn("1 poisson sans image exploitable", said)
        self.assertIn("1 poisson dont la vidéo est introuvable", said)
        # L'image inexploitable ne compte plus ; la vidéo absente reste proposée.
        self.assertEqual(self._learnable(), 1)
        reasons[b] = "embedding_invalide"
        self.assertTrue(self.sessions.learnFromSession())
        self.assertTrue(self.sessions.waitLearning(20))
        self.assertEqual(self._learnable(), 0, "le bouton disparaît : plus rien à apprendre")
        self.assertFalse(self.sessions.learnFromSession())
        # Boîte corrigée depuis : le poisson est de nouveau proposé.
        from datetime import datetime, timedelta

        from src.annodb.connection import session_scope
        from src.annodb.models import SpatialAnnotation

        with session_scope() as db:
            db.get(SpatialAnnotation, a).updated_at = datetime.utcnow() + timedelta(seconds=1)
        self.assertEqual(self._learnable(), 1)

    def test_erreur_sans_code_dit_le_journal(self):
        self._session_with(1)

        def learner(_ann_id, _sid):
            raise RuntimeError("Traceback interne")

        self.sessions._session_learner = learner
        self.assertTrue(self.sessions.learnFromSession())
        self.assertTrue(self.sessions.waitLearning(20))
        self.assertNotIn("Traceback", self.sessions.statusText)
        self.assertIn("1 poisson non appris : erreur notée au journal", self.sessions.statusText)


class BilanMultipleMemeRegleTest(DecembreBase):
    def _one(self, site, left, right):
        sid = self._create(site)
        self._attach(sid, left, right, frame_offset=0)
        return sid, self._pair(sid, left)["left_media_id"]

    def test_mesuree_et_mediane_non_arrondie(self):
        from src.annodb.connection import session_scope
        from src.annodb.models import Track
        from src.annodb.session_summary import multi_session_summary, session_summary

        taxa = _species(1)
        s1, m1 = self._one("Récif A", "L1", "R1")
        s2, m2 = self._one("Récif B", "L2", "R2")
        s3, m3 = self._one("Récif C", "G96", "D96")
        _fish(m1, 1, taxon_id=taxa[0], length=100.04)
        _fish(m2, 1, taxon_id=taxa[0], length=100.14)
        with session_scope() as db:
            # Une piste sans poisson enregistré : prise « mesurée » (règle du bilan d'une session).
            db.add(Track(id=str(uuid.uuid4()), media_id=m3, external_track_id=1))
        with session_scope() as db:
            single = session_summary(db, s3)
            multi = multi_session_summary(db, [s1, s2, s3])
        self.assertTrue(single["takes"][0]["measured"])
        rows = {r["session_id"]: r["measured"] for r in multi["takes"]}
        self.assertEqual(rows, {s1: True, s2: True, s3: True})
        # Médiane des longueurs exactes (100,09 -> 100,1), pas des arrondies (100,0).
        self.assertEqual(multi["median_length_mm"], 100.1)


if __name__ == "__main__":
    unittest.main()
