"""Lot B « dire ce qui se passe », sur le vrai contrôleur (cas terrain 7, 15 à 18, 23 à 26, 29).

1. un canal unique de messages (`App.notified`) reçoit refus, conflits,
   échecs et résultats ;
2. une caméra arrêtée plus tôt : les paires complètes sont ajoutées, la vidéo
   seule reste de côté et le message la nomme ;
3. une session terminée se rouvre ;
4. un geste refusé ne change pas de page ;
5. un `.zip` de calibration n'apporte jamais `videos.txt` ni la synchro, et
   attend la confirmation, avec son aperçu ;
6. recalibrer et resynchroniser une prise mesurée demandent confirmation ;
7. « Appliquer » le décalage déduit devient « Valider le décalage » ;
8. le bloc Calibration dit d'où vient une calibration reprise ;
9. l'export signale une vidéo sortie sans sa calibration ;
10. l'accueil décrit le parcours par session.
"""

from __future__ import annotations

import json
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

from interface import test_session_workbench as base
from interface.test_session_workbench import _ImmediateThread, _write_calibration, _write_video

from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as scmod  # noqa: E402
from src.controllers.app_controller import PAGE_SESSIONS, PAGE_SYNC  # noqa: E402


class LotBRetoursTest(base.SessionWorkbenchTest):
    def setUp(self):
        super().setUp()
        self.notices: list[tuple[str, str, str]] = []
        self.ctrl.notified.connect(lambda k, t, d: self.notices.append((k, t, d)))

    def _kinds(self, needle: str) -> list[str]:
        return [k for k, t, _d in self.notices if needle in t]

    def _listen_confirmations(self) -> list[dict]:
        """Une fenêtre de confirmation écoute (comme `Main.qml`)."""
        asked: list[dict] = []
        self.ctrl.confirmationRequested.connect(lambda spec: asked.append(dict(spec)))
        return asked

    def _measure(self, video: str) -> None:
        import fish_annotate as fa

        fa.add_observation(
            self.videos[video], 1, {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
            source="manual", frame_ref="absolute", measurement_mm=123.0,
        )
        self.sessions.refresh()

    # ── 1. canal unique ────────────────────────────────────────────

    def test_refus_et_resultats_dits_par_le_canal_unique(self):
        sid, take_a, _take_b = self._two_take_session()
        self.sessions._set_busy(True, scmod.BUSY_ATTACH_TEXT)
        self.assertFalse(self.sessions.activateTake(take_a))
        self.assertEqual(self._kinds("Patientez"), ["warning"])
        self.sessions._set_busy(False)
        self.assertTrue(self.sessions.renameSelected("Récif A - aube"))
        self.assertEqual(self._kinds("Session renommée"), ["success"])
        # Un simple statut (compteurs) n'est pas un message à l'écran.
        before = len(self.notices)
        self.sessions.refresh()
        self.assertEqual(len(self.notices), before)
        # Genre inconnu : rien n'est perdu, il devient une information.
        self.ctrl.notify("bizarre", "Texte", "")
        self.assertEqual(self.notices[-1], ("info", "Texte", ""))
        self.assertEqual(self.ctrl.recentNotices()[-1], ("info", "Texte", ""))
        self.assertTrue(sid)

    # ── 2. caméra arrêtée plus tôt ─────────────────────────────────

    def test_camera_incomplete_ajoute_les_paires_completes(self):
        import fish_annotate as fa

        names = {}
        for shade, stem in enumerate(("LEFT_0010", "LEFT_0011", "LEFT_0012", "LEFT_0013",
                                      "RIGHT_0008", "RIGHT_0009", "RIGHT_0010")):
            path = self.root / f"{stem}.mp4"
            _write_video(path, 30, 90 + 17 * shade)
            names[stem] = str(path)
        sid = self._create("Récif Nord")
        self._select(sid)
        lefts = [names[f"LEFT_00{n}"] for n in (10, 11, 12, 13)]
        rights = [names[f"RIGHT_00{n:02d}"] for n in (8, 9, 10)]
        # Comme la fenêtre : première proposition, sondes hors du fil de
        # l'interface, puis proposition refaite (`probesReady`).
        self.sessions.proposeTakePairs(lefts, rights)
        self.assertTrue(self.sessions.waitProbes(20))
        proposal = self.sessions.proposeTakePairs(lefts, rights)
        self.assertEqual([p["complete"] for p in proposal], [True, True, True, False])
        self.assertEqual([p["position"] for p in proposal], [0, 1, 2, -1])
        self.assertEqual(proposal[3]["missingSide"], "right")
        self.assertIn("restera de côté", proposal[3]["warning"])

        done = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            submitted = self.sessions.addTakes(proposal)
        self.assertEqual(submitted, 3, "les paires complètes partent, pas de refus du lot")
        self.assertEqual(done[-1][0], 3, done[-1][1])
        self.assertIn("1 vidéo restée de côté", done[-1][1])
        self.assertIn("LEFT_0013.mp4", done[-1][1])
        self.assertEqual(fa.get_session(sid)["pair_count"], 3)
        self.assertEqual(self._kinds("restée de côté"), ["warning"])

        # Rien de complet : refus dit à la fenêtre (takesAdded), pas en silence.
        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            self.assertEqual(self.sessions.addTakes([{"left": lefts[3], "right": ""}]), 0)
        self.assertEqual(done[-1][0], 0)
        self.assertIn("Aucune paire complète", done[-1][1])

    # ── 3. rouvrir ─────────────────────────────────────────────────

    def test_rouvrir_une_session_terminee(self):
        import fish_annotate as fa

        sid = self._create("Récif A")
        self._select(sid)
        self.assertFalse(self.sessions.selectedIsClosed)
        self.sessions.setSelectedStatus("done")
        self.assertTrue(self.sessions.selectedIsClosed)
        self.assertEqual(self._kinds("marquée terminée"), ["success"])
        self.sessions.reopenSelectedSession()
        self.assertEqual(fa.get_session(sid)["status"], "active")
        self.assertFalse(self.sessions.selectedIsClosed)
        self.assertEqual(self._kinds("rouverte"), ["success"])

    # ── 4. refus : la page ne change pas ───────────────────────────

    def test_geste_refuse_la_page_ne_change_pas(self):
        sid, _take_a, _take_b = self._two_take_session()
        _write_calibration(self.cam, 0.42)
        self.ctrl.calibration().calibrationComplete.emit()
        step = self.sessions.nextStep
        self.assertIn(step["kind"], ("sync_take", "measure_take"))
        self.ctrl.currentPage = PAGE_SESSIONS
        self.sessions._set_busy(True, scmod.BUSY_TAKES_TEXT)
        self.sessions.runNextStep()
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
        self.assertIn("warning", self._kinds("Patientez"))
        self.sessions._set_busy(False)
        self.sessions.runNextStep()
        self.assertEqual(self.ctrl.currentPage, step["page"])
        self.assertTrue(sid)

    # ── 5. import d'une calibration .zip ───────────────────────────

    def _calibration_zip(self, name: str = "calib.zip") -> Path:
        src = self.root / "autre_sortie"
        _write_calibration(src, 0.37, seed=4.0)
        (src / "videos.txt").write_text("E:/autre/LEFT.MP4\nE:/autre/RIGHT.MP4\n", encoding="utf-8")
        np.save(src / "sync_frames.npy", np.asarray([100, 140], dtype=np.int64))
        np.save(src / "trim_frames.npy", np.asarray([1, 2, 3, 4], dtype=np.int64))
        (src / "manifest.json").write_text(json.dumps({
            "format": "aquameasure-calib-v1",
            "exported_at": "2026-10-21T12:32:00+00:00",
            "stereo_rmse": 0.37,
            "origin": {"session": "Passe de Toliara", "site": "Toliara", "date": "2026-10-21"},
        }), encoding="utf-8")
        archive = self.root / name
        with zipfile.ZipFile(archive, "w") as zf:
            for item in src.iterdir():
                zf.write(item, item.name)
        return archive

    def test_import_zip_sans_videos_ni_synchro_apres_confirmation(self):
        from src.util import calib_package_io

        sid = self._create_via_form("Récif A")
        archive = self._calibration_zip()
        preview = calib_package_io.read_package_preview(str(archive))
        self.assertEqual(preview["error"], "")
        self.assertIn("0,37 px", " ".join(preview["facts"]))
        self.assertIn("Passe de Toliara", " ".join(preview["facts"]))
        self.assertIn("21/10/2026", " ".join(preview["facts"]))
        self.assertIn("videos.txt", preview["ignored"])
        self.assertNotIn("videos.txt", preview["files"])
        self.assertNotIn("sync_frames.npy", preview["files"])

        # Établi de la mire de la session : ses vidéos et sa synchro.
        sc.write_videos(self.videos["ML"], self.videos["MR"])
        np.save(self.cam / "sync_frames.npy", np.asarray([2, 5], dtype=np.int64))
        before = self._bytes(self.cam, sc.SYNC_FILES)
        asked = self._listen_confirmations()
        calib = self.ctrl.calibration()
        self.assertTrue(calib.importCalibrationFile(str(archive)))
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0]["title"], "Importer cette calibration ?")
        self.assertIn("Erreur de calibration", " ".join(asked[0]["facts"]))  # mot du 29/11 : plus « RMSE »
        self.assertIn("vidéos et la synchronisation", asked[0]["keep"])
        self.assertFalse((self.cam / "mtx1.npy").exists(), "rien d'importé avant la réponse")

        self.ctrl.answerConfirmation(asked[0]["token"], False)
        self.assertFalse((self.cam / "mtx1.npy").exists(), "Annuler n'importe rien")

        calib.importCalibrationFile(str(archive))
        self.ctrl.answerConfirmation(asked[-1]["token"], True)
        self.assertTrue((self.cam / "mtx1.npy").exists())
        self.assertEqual(self._bytes(self.cam, sc.SYNC_FILES), before,
                         "ni videos.txt ni la synchro de l'autre sortie")
        self.assertTrue(sc.has_complete_calibration(sc.calibration_dir(sid)))
        self.assertEqual(self._kinds("Calibration importée"), ["success"])
        # Le bloc Calibration le dit : calibrée sans vidéos de mire ici ?
        # (ici la mire est chargée : état rempli, origine connue).
        self.assertTrue(self.sessions.selectedCalibration["calibrated"])

    def test_import_direct_sans_fenetre_ne_prend_que_la_calibration(self):
        from src.util import calib_package_io

        archive = self._calibration_zip()
        (self.cam / "videos.txt").write_text("G.mp4\nD.mp4\n", encoding="utf-8")
        self.assertIsNone(calib_package_io.import_calibration_package(str(archive)))
        self.assertEqual((self.cam / "videos.txt").read_text(encoding="utf-8"), "G.mp4\nD.mp4\n")
        self.assertFalse((self.cam / "sync_frames.npy").exists())
        self.assertFalse((self.cam / "trim_frames.npy").exists())
        self.assertTrue((self.cam / "manifest.json").exists())

    # ── 6. recalibrer, resynchroniser ──────────────────────────────

    def test_recalibrer_demande_confirmation_et_dit_quelles_prises_suivent(self):
        sid, _take_a, _take_b = self._two_take_session()
        calib = self.ctrl.calibration()
        started = []
        calib._service.run_calibration = lambda params: started.append(params)
        calib._service.is_running = lambda: False
        # Journal de calibration : pas de fichier ouvert dans le dossier temporaire.
        calib._file_logger.start_session = lambda header: self.root / "calib.log"
        calib._left, calib._right = self.videos["ML"], self.videos["MR"]
        # Lot T : « Lancer » demande la mire synchronisée (règle de la session).
        calib._videos_from_sync = True
        asked = self._listen_confirmations()

        # Première calibration : rien à remplacer, pas de question.
        calib.runCalibration()
        self.assertEqual(len(started), 1)
        self.assertEqual(asked, [])

        _write_calibration(self.cam, 0.42)
        calib.calibrationComplete.emit()
        self._measure("L1")
        calib._busy = False
        calib.runCalibration()
        self.assertEqual(len(started), 1, "rien ne part avant la réponse")
        self.assertEqual(len(asked), 1)
        self.assertIn("Refaire la calibration", asked[0]["title"])
        self.assertIn("La prise 2 la suivra", asked[0]["text"])
        self.assertIn("La prise 1 déjà mesurée garde la sienne", asked[0]["text"])
        self.ctrl.answerConfirmation(asked[0]["token"], False)
        self.assertEqual(len(started), 1)
        calib.runCalibration()
        self.ctrl.answerConfirmation(asked[-1]["token"], True)
        self.assertEqual(len(started), 2)
        self.assertTrue(sid)

    def test_resynchroniser_une_prise_mesuree_demande_confirmation(self):
        _sid, take_a, take_b = self._two_take_session()
        self._measure("L1")
        self.assertTrue(self.sessions.activateTake(take_a))
        self.ctrl.sync().applyManual(3, 9)
        preview = self.sessions.resyncPreview()
        self.assertTrue(preview["needed"])
        self.assertIn("(+6 images)", preview["text"])
        self.assertIn("La mesure déjà faite sur cette prise ne change pas", preview["text"])
        self.assertIn("seul le décalage est réécrit", preview["text"])
        self.assertTrue(self.sessions.activateTake(take_b))
        self.assertFalse(self.sessions.resyncPreview()["needed"])

    # ── 7. « Valider le décalage » ─────────────────────────────────

    def test_appliquer_le_decalage_deduit_devient_valider(self):
        from src.controllers.sync_controller import DERIVE_APPLY_LABEL, DERIVE_VALIDATE_LABEL

        sid = self._create("Récif A")
        self._attach(sid, "L1", "R1")
        self._attach(sid, "L2", "R2")
        self._select(sid)
        take_a, take_b = self._pair_ids(sid)
        sync = self.ctrl.sync()
        self.sessions.activateTake(take_a)
        sync.applyManual(10, 13)
        scmod._FRAME_COUNT_CACHE.clear()
        self.sessions.activateTake(take_b)
        self.assertTrue(sync.canDeriveOffset)
        self.assertEqual(sync.deriveActionLabel, DERIVE_APPLY_LABEL)
        sync.deriveOffsetFromPreviousTake()
        self.assertEqual(sync.deriveActionLabel, DERIVE_VALIDATE_LABEL)
        self.assertEqual(DERIVE_VALIDATE_LABEL, "Valider le décalage")
        self.assertIn("info", self._kinds("Valider le décalage"))
        sync.deriveOffsetFromPreviousTake()
        self.assertEqual(sync.deriveActionLabel, DERIVE_APPLY_LABEL)
        self.assertIn("success", self._kinds("Synchro de la prise 2 enregistrée"))

    # ── 8. calibration reprise ─────────────────────────────────────

    def test_calibration_reprise_dite_dans_le_bloc_et_le_message(self):
        source = self._create("Passe de Toliara")
        self._select(source)
        sc.write_videos(self.videos["ML"], self.videos["MR"])
        _write_calibration(self.cam, 0.52)
        self.ctrl.calibration().calibrationComplete.emit()
        sc.store(sc.read_active())
        target, take_a, _take_b = self._two_take_session()
        # Session calibrée sans vidéos de mire, prise 1 mesurée avec.
        _write_calibration(self.cam, 0.9, seed=2.0)
        self.ctrl.calibration().calibrationComplete.emit()
        self._measure("L1")
        preview = self.sessions.calibrationChangePreview(source)
        self.assertIn("Passe de Toliara", preview["title"])
        self.assertIn("erreur de calibration 0,52 px", preview["text"])  # mot du 27/11 : plus « RMSE »
        self.assertIn("Elle remplacera la calibration actuelle (erreur de calibration 0,90 px)", preview["text"])
        self.assertIn("La prise 2 la suivra.", preview["text"])
        self.assertIn("La prise 1 déjà mesurée garde la sienne.", preview["text"])
        self.assertTrue(self.sessions.copyCalibrationFrom(source))
        reprise = [t for k, t, _d in self.notices if k == "success" and "Calibration reprise" in t]
        self.assertEqual(len(reprise), 1)
        self.assertIn("La prise 2 la suit. La prise 1 déjà mesurée garde la sienne.", reprise[0])
        calib = self.sessions.selectedCalibration
        self.assertTrue(calib["calibrated"])
        self.assertFalse(calib["hasVideos"])
        self.assertEqual(calib["origin"], "copied")
        self.assertEqual(calib["originText"],
                         f"Calibration reprise de « {self.sessions._source_name(source)} »")
        self.assertIn("Passe de Toliara", calib["originText"])
        self.assertEqual(calib["rmseText"], "erreur de calibration 0,52 px")
        self.assertTrue(take_a and target)

    # ── 9. export sans calibration ─────────────────────────────────

    def test_export_signale_la_video_sortie_sans_calibration(self):
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.export_core import _frame_rectifier, uncalibrated_media
        from src.annodb.export_media import ExportFrame

        first = self._create("Récif A")
        self._attach(first, "L1", "R1")
        second = self._create("Récif B")
        self._select(second)
        left_a = fa.get_session(first)["pairs"][0]["left_media_id"]
        with session_scope() as db:
            cache: dict = {}
            rect = _frame_rectifier(
                db, ExportFrame(media_id=left_a, frame_index=0, media_type="video"),
                enabled=True, default_rectifier=None, cache=cache,
            )
            self.assertIsNone(rect)
            missing = uncalibrated_media(db, cache)
        self.assertEqual([m["media_id"] for m in missing], [left_a])
        self.assertEqual(missing[0]["name"], "L1.mp4")

        pro = self.ctrl.proTools()
        out = self.root / "export_ok"
        out.mkdir()
        payload = {"output_path": str(out), "uncalibrated_media": missing}
        pro._record_export_result(0, json.dumps(payload))
        self.assertEqual(pro.lastExport["status"], "success")
        self.assertIn("sans sa calibration", pro.lastExport["warning"])
        self.assertIn("L1.mp4", pro.lastExport["warningDetails"])
        self.assertEqual(self._kinds("sans sa calibration"), ["warning"])

    # ── 10. accueil ────────────────────────────────────────────────

    def test_accueil_parle_de_session_et_plus_de_machine(self):
        self.assertIn("session", self.ctrl.continueHint.lower())
        self.assertNotIn("machine", self.ctrl.continueHint.lower())
        sid = self._create_via_form("Récif A")
        hint = self.ctrl.continueHint
        self.assertIn("étape suivante", hint)
        self.assertIn(scmod.IMPORT_MIRE_LABEL.lower(), hint)
        asked = []
        self.ctrl.sessions().videoPickerRequested.connect(
            lambda mode, left, right: asked.append((mode, left, right))
        )
        self.ctrl.goToContinue()
        for _ in range(3):
            self.app.processEvents()
        # Règle du 27/11/2026 : la mire se choisit dans la fenêtre d'ajout de
        # la session (page Sessions), plus dans Synchronisation. La page ne
        # suffit pas : la fenêtre doit s'ouvrir, en mode « mire ».
        self.assertEqual(self.ctrl.currentPage, 7)
        self.assertEqual(asked, [("mire", "", "")])
        self.assertTrue(sid)


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    """Seuls les tests de ce module (pas ceux hérités de l'établi)."""
    names = [n for n in loader.getTestCaseNames(LotBRetoursTest)
             if n in LotBRetoursTest.__dict__]
    return unittest.TestSuite(LotBRetoursTest(n) for n in names)


if __name__ == "__main__":
    unittest.main()
