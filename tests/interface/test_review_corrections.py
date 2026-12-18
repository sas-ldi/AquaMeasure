"""Défauts relevés par la revue de l'établi par contexte (D1 à D3).

Reprend la reproduction de la revue (bascule pendant l'attache, remplacement
d'une prise mesurée) et garde chaque correction :

1. aucune bascule (prise, calibration, session) pendant une attache ;
   `_store_active` refuse un établi qui ne décrit pas son contexte ;
2. une prise mesurée ne change pas de vidéo ; une seule vidéo choisie ne
   remplace rien ;
3. recalibrer archive l'ancienne calibration : les prises mesurées la gardent
   (base et établi), les autres passent à la nouvelle ;
4. exporter une session non active : sa calibration rangée, jamais l'établi ;
5. choisir une autre session pendant une calibration : refusé, la
   calibration reste à la session qui l'a lancée ;
6. ancien établi sans prise : statut lisible, reprise proposée ;
7. synchro déduite : images comptées exactement, « à vérifier ».
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from interface import test_session_workbench as base
from interface.test_session_workbench import _ImmediateThread, _write_calibration

from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as scmod  # noqa: E402

_deferred: list = []


class _DeferredThread:
    """Le travail de fond ne part qu'à la demande du test (attache en cours)."""

    def __init__(self, *, target, daemon: bool):
        self._target = target

    def start(self):
        _deferred.append(self._target)


class ReviewCorrectionsTest(base.SessionWorkbenchTest):
    def _process(self) -> None:
        for _ in range(3):
            self.app.processEvents()

    def _measure(self, video: str) -> None:
        import fish_annotate as fa

        fa.add_observation(
            self.videos[video], 1, {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
            source="manual", frame_ref="absolute", measurement_mm=123.0,
        )
        self.sessions.refresh()

    def _pairs_by_id(self, sid: str) -> dict:
        import fish_annotate as fa

        return {p["pair_id"]: p for p in fa.get_session(sid)["pairs"]}

    # ── 1. bascule pendant l'attache ───────────────────────────────

    def test_aucune_bascule_pendant_l_attache(self):
        sid, take_a, take_b = self._two_take_session()
        other = self._create("Récif B")
        self.sessions.refresh()
        sync = self.ctrl.sync()
        self.sessions.activateTake(take_b)
        sync.applyManual(1, 4)
        b_stored = self._bytes(sc.take_dir(sid, take_b), sc.SYNC_FILES)
        self.sessions.activateTake(take_a)
        sync.applyManual(3, 9)
        _deferred.clear()
        with patch("src.controllers.session_controller.threading.Thread", _DeferredThread):
            sync.setUserVideo(True, self.videos["L3"])
            sync.setUserVideo(False, self.videos["R3"])
        self.assertEqual(len(_deferred), 1, "l'attache doit être en cours")

        self.assertFalse(self.sessions.activateTake(take_b))
        self.assertIn("Patientez", self.sessions.statusText)
        self.assertFalse(self.sessions.activateCalibration())
        self.sessions.selectSession(self.sessions._sessions.index_of(other))
        self.assertEqual(self.sessions.selectedId, sid)
        self.assertIn("Patientez", self.sessions.statusText)
        self.assertEqual(self._active()["pair_id"], take_a)

        _deferred.pop()()
        self._process()
        self.assertEqual(self._active()["pair_id"], take_a)
        self.assertEqual(self._active()["state"], sc.STATE_READY)
        self.assertEqual(
            sc.read_videos(sc.take_dir(sid, take_a)), (self.videos["L3"], self.videos["R3"])
        )
        self.assertEqual(self._bytes(sc.take_dir(sid, take_b), sc.SYNC_FILES), b_stored)
        pairs = self._pairs_by_id(sid)
        self.assertEqual(Path(pairs[take_a]["left_path"]).name, "L3.mp4")
        self.assertEqual(Path(pairs[take_b]["left_path"]).name, "L2.mp4")

    def test_rangement_refuse_si_l_etabli_ne_decrit_pas_son_contexte(self):
        sid, take_a, take_b = self._two_take_session()
        sync = self.ctrl.sync()
        self.sessions.activateTake(take_a)
        sync.applyManual(3, 9)
        a_stored = self._bytes(sc.take_dir(sid, take_a), sc.SYNC_FILES)
        self.sessions.activateTake(take_b)
        sync.applyManual(1, 4)
        # L'établi porte B, mais active_context.json dit A (bascule ratée).
        sc.write_active(sc.make_context(sid, sc.KIND_TAKE, take_a))
        self.assertFalse(self.sessions._store_active())
        self.assertEqual(self._bytes(sc.take_dir(sid, take_a), sc.SYNC_FILES), a_stored)
        self.assertIn("Rangement refusé", self.sessions._logs.fullText)
        # Une bascule ne range pas non plus B dans A : l'établi est sauvegardé à part.
        self.assertTrue(self.sessions.activateCalibration())
        self.assertEqual(self._bytes(sc.take_dir(sid, take_a), sc.SYNC_FILES), a_stored)
        saved = list(sc.sessions_root().glob(f"{sc.MISMATCH_BACKUP_PREFIX}*"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(sc.read_videos(saved[0]), (self.videos["L2"], self.videos["R2"]))

    # ── 2. remplacement d'une prise ────────────────────────────────

    def test_prise_mesuree_ne_change_pas_de_video(self):
        import fish_annotate as fa

        sid, take_a, _take_b = self._two_take_session()
        self._measure("L1")
        self.sessions.activateTake(take_a)
        sync = self.ctrl.sync()
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            sync.setUserVideo(True, self.videos["L3"])
            sync.setUserVideo(False, self.videos["R3"])
            self._process()
        self.assertIn("« Importer »", self.sessions.statusText)
        self.assertIn("Prise 1", self.sessions.statusText)
        self.assertEqual(sync.leftVideo, self.videos["L1"])
        pairs = self._pairs_by_id(sid)
        self.assertEqual(Path(pairs[take_a]["left_path"]).name, "L1.mp4")
        self.assertEqual(self._active()["state"], sc.STATE_READY)
        # Même règle en base (chemin Mesure) : refus, rien ne change.
        result = fa.join_loaded_pair(sid, self.videos["L3"], self.videos["R1"])
        self.assertEqual(result["action"], "refused")
        self.assertIn("« Importer »", result["message"])
        pairs = self._pairs_by_id(sid)
        self.assertEqual(Path(pairs[take_a]["left_path"]).name, "L1.mp4")
        # Lot Y3 : ce qu'une prise porte se dit en poissons (`_carried_text`).
        self.assertIn("porte 1 poisson :", fa.pair_replacement_block(take_a))

    def test_une_seule_video_choisie_ne_remplace_rien(self):
        sid, take_a, _take_b = self._two_take_session()
        self.sessions.activateTake(take_a)
        sync = self.ctrl.sync()
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            sync.setUserVideo(True, self.videos["L3"])
            self._process()
            pairs = self._pairs_by_id(sid)
            self.assertEqual(Path(pairs[take_a]["left_path"]).name, "L1.mp4")
            self.assertEqual(Path(pairs[take_a]["right_path"]).name, "R1.mp4")
            self.assertIn("vidéo droite", self.sessions.statusText)
            sync.setUserVideo(False, self.videos["R3"])
            self._process()
        pairs = self._pairs_by_id(sid)
        self.assertEqual(len(pairs), 2)
        self.assertEqual(Path(pairs[take_a]["left_path"]).name, "L3.mp4")
        self.assertEqual(Path(pairs[take_a]["right_path"]).name, "R3.mp4")
        self.assertEqual(self._active()["pair_id"], take_a)

    # ── 3. recalibration ───────────────────────────────────────────

    def test_recalibrer_garde_la_calibration_des_prises_mesurees(self):
        import fish_annotate as fa
        from src.annodb.rectify import load_calibration_profile, load_left_rectifier_by_sha

        sid, take_a, take_b = self._two_take_session()
        calib = self.ctrl.calibration()
        _write_calibration(self.cam, 0.42, seed=1.0)
        calib.calibrationComplete.emit()
        c1 = load_calibration_profile(sc.calibration_dir(sid), profile="classic").sha256
        c1_bytes = self._bytes(sc.calibration_dir(sid), sc.CALIB_FILES)
        self._measure("L1")
        _write_calibration(self.cam, 0.9, seed=2.0)
        calib.calibrationComplete.emit()
        c2 = load_calibration_profile(sc.calibration_dir(sid), profile="classic").sha256
        self.assertNotEqual(c1, c2)
        self.assertIn("La prise 1 déjà mesurée garde", self.sessions.statusText)

        stored = fa.get_session(sid)
        pairs = {p["pair_id"]: p for p in stored["pairs"]}
        self.assertEqual(stored["calibration_sha256"], c2)
        self.assertEqual(pairs[take_a]["calibration_sha256"], c1)
        self.assertEqual(pairs[take_b]["calibration_sha256"], c2)
        archive = sc.calibration_archive_dir(sid, c1)
        self.assertEqual(self._bytes(archive, sc.CALIB_FILES), c1_bytes)

        # Mesure de la prise 1 : l'établi porte C1 ; prise 2 : C2.
        self.assertTrue(self.sessions.activateTake(take_a))
        self.assertEqual(sc.calibration_sha(self.cam), c1)
        self.assertEqual(self.sessions.selectedCalibration["rmseText"], "erreur de calibration 0,90 px")
        self.assertTrue(self.sessions.activateTake(take_b))
        self.assertEqual(sc.calibration_sha(self.cam), c2)
        # Ranger la prise 1 n'a pas remis C1 comme calibration courante.
        self.assertEqual(sc.calibration_sha(sc.calibration_dir(sid)), c2)
        # L'export retrouve C1 dans les archives.
        rect = load_left_rectifier_by_sha(c1)
        self.assertIsNotNone(rect)
        self.assertEqual(rect.calibration_sha256, c1)

    # ── 4. export d'une session non active ─────────────────────────

    def test_export_d_une_session_non_active_prend_sa_calibration(self):
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.export_core import _frame_rectifier
        from src.annodb.export_media import ExportFrame
        from src.annodb.rectify import load_calibration_profile, load_left_rectifier

        first = self._create("Récif A")
        self._attach(first, "L1", "R1")
        second = self._create("Récif B")
        self._attach(second, "L2", "R2")
        # Calibration rangée de A, jamais enregistrée en base pour sa prise.
        _write_calibration(sc.calibration_dir(first), 0.4, seed=1.0)
        c1 = load_calibration_profile(sc.calibration_dir(first), profile="classic").sha256
        self._select(second)
        _write_calibration(self.cam, 0.8, seed=3.0)
        c_active = load_calibration_profile(self.cam, profile="classic").sha256
        self.assertNotEqual(c1, c_active)
        left_a = fa.get_session(first)["pairs"][0]["left_media_id"]
        left_b = fa.get_session(second)["pairs"][0]["left_media_id"]
        default = load_left_rectifier()
        with session_scope() as db:
            cache: dict = {}
            rect_a = _frame_rectifier(
                db, ExportFrame(media_id=left_a, frame_index=0, media_type="video"),
                enabled=True, default_rectifier=default, cache=cache,
            )
            rect_b = _frame_rectifier(
                db, ExportFrame(media_id=left_b, frame_index=0, media_type="video"),
                enabled=True, default_rectifier=default, cache=cache,
            )
        self.assertIsNotNone(rect_a)
        self.assertEqual(rect_a.calibration_sha256, c1)
        self.assertIs(rect_b, default)
        # Sans calibration rangée : image brute déclarée, pas l'établi.
        for name in sc.CALIB_FILES:
            (sc.calibration_dir(first) / name).unlink(missing_ok=True)
        with session_scope() as db:
            rect_none = _frame_rectifier(
                db, ExportFrame(media_id=left_a, frame_index=0, media_type="video"),
                enabled=True, default_rectifier=default, cache={},
            )
        self.assertIsNone(rect_none)

    # ── 5. session choisie pendant une calibration ─────────────────

    def test_session_choisie_pendant_une_calibration(self):
        import fish_annotate as fa

        first = self._create("Récif A")
        second = self._create("Récif B")
        self._select(first)
        calib = self.ctrl.calibration()
        self.assertTrue(self.sessions._ensure_calibration_context())
        calib._busy = True
        self.sessions.selectSession(self.sessions._sessions.index_of(second))
        self.assertEqual(self.sessions.selectedId, first)
        self.assertIn("Calibration en cours", self.sessions.statusText)
        _write_calibration(self.cam, 0.42)
        calib._busy = False
        calib.calibrationComplete.emit()
        self.assertTrue(fa.get_session(first)["calibration_id"])
        self.assertFalse(fa.get_session(second)["calibration_id"])
        self.assertTrue(sc.has_complete_calibration(sc.calibration_dir(first)))

    # ── 6. ancien établi sans prise ────────────────────────────────

    def test_ancien_etabli_sans_prise_signale_et_repris(self):
        sid = self._create("Récif A")
        self._attach(sid, "L1", "R1")
        self._drop_controller(self.ctrl)
        (self.cam / "videos.txt").write_text(
            f"{self.videos['ML']}\n{self.videos['MR']}\n", encoding="utf-8"
        )
        _write_calibration(self.cam, 0.6)
        old = self._bytes(self.cam, sc.CALIB_FILES)
        self.ctrl = self._new_controller()
        self._select(sid)
        status = self.sessions.statusText
        self.assertIn("sauvegardés dans", status)
        self.assertIn(sc.LEGACY_BACKUP_PREFIX, status)
        self.assertIn("Reprendre la calibration d'une autre session", status)
        self.assertIn(scmod.LEGACY_CALIBRATION_LABEL, status)
        backups = self.sessions.calibrationBackups
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0]["name"].startswith(scmod.LEGACY_CALIBRATION_LABEL))
        self.assertTrue(self.sessions.copyCalibrationFrom(backups[0]["session_id"]))
        self.assertEqual(self._bytes(sc.calibration_dir(sid), sc.CALIB_FILES), old)
        self.assertIn(scmod.LEGACY_CALIBRATION_LABEL, self.sessions.statusText)

    # ── 7. synchro déduite ─────────────────────────────────────────

    def test_nombre_exact_d_images(self):
        scmod._FRAME_COUNT_CACHE.clear()
        for announced in (10, 40, 100, 400):
            scmod._FRAME_COUNT_CACHE.clear()
            self.assertEqual(scmod.exact_frame_count(self.videos["L1"], announced), 40, announced)

    def test_synchro_deduite_comptee_exactement_et_a_verifier(self):
        import fish_annotate as fa
        from src.backend.video_probe import VideoMeta

        sid = self._create("Récif A")
        self._attach(sid, "L1", "R1")
        self._attach(sid, "L2", "R2")
        self._select(sid)
        take_a, take_b = self._pair_ids(sid)
        sync = self.ctrl.sync()
        self.sessions.activateTake(take_a)
        sync.applyManual(10, 13)  # +3 ; L1 = 40 images, R1 = 48
        # En-têtes faux (CAP_PROP_FRAME_COUNT approximatif).
        wrong = {"L1.mp4": 45, "R1.mp4": 100}
        real_probe = scmod._probe

        def fake_probe(path):
            meta = real_probe(path)
            name = Path(path).name
            if meta is not None and name in wrong:
                return VideoMeta(valid=True, frame_count=wrong[name], fps=meta.fps,
                                 width=meta.width, height=meta.height)
            return meta

        scmod._FRAME_COUNT_CACHE.clear()
        with patch.object(scmod, "_probe", fake_probe):
            self.sessions.activateTake(take_b)
            self.assertEqual(sync.derivedOffsetText, "-5 images d'après la prise 1")
            self.assertFalse(sync.derivedSyncPending)
            sync.deriveOffsetFromPreviousTake()
            self.assertEqual(list(np.load(self.cam / "sync_frames.npy")), [5, 0])
            self.assertTrue(sync.derivedSyncPending)
            self.assertIn("déduite de la prise 1, à vérifier", sync.derivedOffsetText)
            takes = self.sessions.selectedTakes
            # Lot G : une synchro déduite compte comme synchronisée ; « déduite
            # de la prise 1 » reste dans le texte du décalage, sans statut à part.
            self.assertTrue(takes[1]["synced"])
            self.assertNotEqual(takes[1]["statusLabel"], "Synchro déduite, à vérifier")
            self.assertIn("déduite de la prise 1", takes[1]["offsetText"])
            self.assertEqual(self._pairs_by_id(sid)[take_b]["frame_offset"], 5)
            # Le marqueur suit la prise : il revient après un aller-retour.
            self.sessions.activateTake(take_a)
            self.sessions.activateTake(take_b)
            self.assertTrue(sync.derivedSyncPending)
            # Un geste : le même bouton valide la synchro déduite.
            sync.deriveOffsetFromPreviousTake()
            self.assertFalse(sync.derivedSyncPending)
            # Synchro validée ; la session n'a encore ni mire ni calibration :
            # la règle R3 donne la cause de R2 (lot G).
            self.assertEqual(self.sessions.selectedTakes[1]["cause"], "pas de calibration")
            self.assertEqual(self.sessions.selectedTakes[1]["statusLabel"], "Pas de calibration")
            self.assertEqual(self._pairs_by_id(sid)[take_b]["frame_offset"], 5)
            # Déduite à nouveau, puis corrigée à la main : plus « à vérifier ».
            sync.applyManual(0, 0)
            sync.deriveOffsetFromPreviousTake()
            self.assertTrue(sync.derivedSyncPending)
            sync.applyManual(6, 1)
            self.assertFalse(sync.derivedSyncPending)
            self.assertIsNone(sc.derived_sync(sc.make_context(sid, sc.KIND_TAKE, take_b)))

    # ── invariants ─────────────────────────────────────────────────

    def test_noms_de_rangement_partages_avec_l_export(self):
        from src.annodb import rectify

        self.assertEqual(sc.SESSIONS_DIRNAME, rectify.SESSIONS_DIRNAME)
        self.assertEqual(sc.CALIBRATION_DIRNAME, rectify.SESSION_CALIBRATION_DIRNAME)
        self.assertEqual(sc.CALIBRATION_ARCHIVE_DIRNAME, rectify.CALIBRATION_ARCHIVE_DIRNAME)
        self.assertEqual(sc.LEGACY_BACKUP_PREFIX, rectify.LEGACY_BACKUP_PREFIX)
        self.assertEqual(sc.CONTEXT_FILE, rectify.WORKBENCH_CONTEXT_FILE)
        _write_calibration(self.cam, 0.5)
        self.assertEqual(
            sc.calibration_sha(self.cam),
            rectify.load_calibration_profile(self.cam, profile="classic").sha256,
        )


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    """Seuls les tests de ce module (pas ceux hérités de l'établi)."""
    names = [n for n in loader.getTestCaseNames(ReviewCorrectionsTest)
             if n in ReviewCorrectionsTest.__dict__]
    return unittest.TestSuite(ReviewCorrectionsTest(n) for n in names)


if __name__ == "__main__":
    unittest.main()
