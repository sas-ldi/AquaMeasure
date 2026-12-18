"""Importer : un seul geste pour faire entrer des vidéos (30/11/2026).

Sur le vrai `SessionController` (par `AppController`), données isolées dans
un dossier temporaire (mêmes outils que les lots F et C).

Thomas : « bah oui les deux c'est pour ça qu'on avait codé le fait de
réimporter avec un simple bouton la vidéo de la calibration dans celle de
mesure […] c'est pour ça qu'on a les poignées dans la synchro pour juste
viser la calibration ». La paire de la mire peut devenir aussi une prise :
même fichier, même décalage de synchro, jamais de seconde synchro ; la
calibration garde sa fenêtre In/Out, la prise se mesure sur toute la vidéo.
Jamais en silence : un geste explicite (`measureMireToo`, rôle « both » à
l'import, ajout de la paire exacte dans la fenêtre d'ajout).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_lot_fc_videos import LotFCBase  # noqa: E402

from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as session_module  # noqa: E402
from src.controllers.app_controller import PAGE_CALIB, PAGE_MEASURE, PAGE_SYNC  # noqa: E402
from src.util import session_rules  # noqa: E402

# Format des prises d'essai, écrit comme à l'écran (espaces insécables).
SIZE_64 = session_module.format_size((64, 48))


class MireAlsoATakeTest(LotFCBase):
    def _added(self) -> list[tuple]:
        done: list[tuple] = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        return done

    def test_mesurer_aussi_sur_la_mire_reprend_sa_synchro_sans_ses_poignees(self):
        sid = self._session_with_mire()
        # Fenêtre In/Out de la calibration (les poignées de la synchro).
        np.save(self.cam / "trim_frames.npy", np.asarray([5, 15, 6, 16], dtype=np.int64))
        offer = self.sessions.mireTakeOffer
        self.assertTrue(offer["available"], offer["reason"])
        self.assertEqual(offer["action"], session_module.MIRE_TAKE_ACTION)
        self.assertEqual((offer["leftName"], offer["rightName"]), ("ML.mp4", "MR.mp4"))
        self.assertTrue(offer["synced"])
        done = self._added()
        self.assertEqual(self.sessions.measureMireToo(), 1)
        self._pump()
        self.assertEqual(done[-1][0], 1, done)
        session = self._session(sid)
        self.assertEqual(session["pair_count"], 1)
        pair = session["pairs"][0]
        # Même fichier : rien n'est copié.
        self.assertEqual(Path(pair["left_path"]), Path(self.videos["ML"]))
        self.assertEqual(Path(pair["right_path"]), Path(self.videos["MR"]))
        # Même synchro : le décalage de la mire, figé en base.
        self.assertEqual(pair["frame_offset"], sc.timeline_offset_from_sync(2, 3))
        take = sc.take_dir(sid, pair["pair_id"])
        self.assertEqual(sc.read_sync_frames(take), (2, 3))
        self.assertEqual(sc.read_videos(take), (self.videos["ML"], self.videos["MR"]))
        # La prise se mesure sur toute la vidéo : pas de fenêtre In/Out.
        self.assertFalse((take / "trim_frames.npy").exists())
        # La mire reste la mire, poignées comprises.
        self.assertEqual(sc.read_videos(self.cam), (self.videos["ML"], self.videos["MR"]))
        self.assertTrue((self.cam / "trim_frames.npy").exists())
        # La prise est dite partout : liste des prises, bloc Calibration.
        take_row = self.sessions.selectedTakes[0]
        self.assertTrue(take_row["fromMire"])
        self.assertTrue(take_row["synced"])
        self.assertEqual(take_row["folder"], str(Path(self.videos["ML"]).parent))
        self.assertEqual(self.sessions.selectedCalibration["alsoTake"], "Prise 1")

    def test_une_seule_fois(self):
        sid = self._session_with_mire()
        self.assertEqual(self.sessions.measureMireToo(), 1)
        self._pump()
        offer = self.sessions.mireTakeOffer
        self.assertFalse(offer["available"])
        self.assertEqual(offer["takeLabel"], "Prise 1")
        self.assertIn("prise 1", offer["reason"])
        done = self._added()
        self.assertEqual(self.sessions.measureMireToo(), 0)
        self.assertIn("prise 1", done[-1][1])
        self.assertEqual(self._session(sid)["pair_count"], 1)

    def test_sans_mire_rien_a_reutiliser(self):
        sid = self._create()
        self._select(sid)
        offer = self.sessions.mireTakeOffer
        self.assertFalse(offer["available"])
        self.assertEqual(offer["reason"], session_module.MIRE_TAKE_NO_VIDEOS_TEXT)
        done = self._added()
        self.assertEqual(self.sessions.measureMireToo(), 0)
        self.assertEqual(done[-1], (0, session_module.MIRE_TAKE_NO_VIDEOS_TEXT))
        self.assertEqual(self._session(sid)["pair_count"], 0)

    def test_mire_pas_encore_synchronisee_la_prise_suit_la_synchro(self):
        sid = self._create()
        self._select(sid)
        sc.write_videos(self.videos["ML"], self.videos["MR"])
        self.ctrl.sync().reloadForContext()
        self.assertFalse(self.sessions.mireTakeOffer["synced"])
        done = self._added()
        self.assertEqual(self.sessions.measureMireToo(), 1)
        self._pump()
        self.assertIn(session_module.MIRE_TAKE_WAITS_SYNC_TEXT[1:], done[-1][1])
        pair = self._session(sid)["pairs"][0]
        self.assertIsNone(pair["frame_offset"])
        # La mire est synchronisée : la prise suit, sans seconde synchro.
        np.save(self.cam / "sync_frames.npy", np.asarray([4, 9], dtype=np.int64))
        self.sessions.onSyncApplied(self.videos["ML"], self.videos["MR"])
        self._pump()
        pair = self._session(sid)["pairs"][0]
        self.assertEqual(pair["frame_offset"], sc.timeline_offset_from_sync(4, 9))
        self.assertEqual(sc.read_sync_frames(sc.take_dir(sid, pair["pair_id"])), (4, 9))

    def test_retirer_la_prise_garde_la_mire(self):
        sid = self._session_with_mire()
        self.sessions.measureMireToo()
        self._pump()
        pair_id = self._session(sid)["pairs"][0]["pair_id"]
        self.sessions.detachTake(pair_id)
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 0)
        mire = sc.source_dir(sc.make_context(sid, sc.KIND_CALIBRATION))
        self.assertEqual(sc.read_videos(mire), (self.videos["ML"], self.videos["MR"]))
        self.assertEqual(sc.read_sync_frames(mire), (2, 3))
        self.assertTrue(self.sessions.mireTakeOffer["available"])

    def test_origine_de_la_paire_ouverte(self):
        sid = self._session_with_mire()
        origin = self.sessions.pairOrigin
        self.assertEqual(origin["kind"], "mire")
        self.assertEqual(origin["label"], "Mire de la session")
        self.assertEqual(origin["folder"], str(Path(self.videos["ML"]).parent))
        self.assertTrue(origin["synced"])
        self.sessions.measureMireToo()
        self._pump()
        self.assertEqual(self.sessions.pairOrigin["alsoTake"], "Prise 1")
        pair_id = self._session(sid)["pairs"][0]["pair_id"]
        self._open_take(pair_id)
        origin = self.sessions.pairOrigin
        self.assertEqual((origin["kind"], origin["label"]), ("take", "Prise 1"))
        self.assertEqual(origin["alsoTake"], "Mire de la session")
        self.assertEqual((origin["leftName"], origin["rightName"]), ("ML.mp4", "MR.mp4"))


class ImportRowsTest(LotFCBase):
    """Ce que dit chaque ligne de la fenêtre d'import (juge du 30/11)."""

    def test_format_different_de_la_mire_n_est_pas_signale(self):
        # Lot G (12/12/2026) : une autre résolution que la mire n'est ni une
        # alerte ni une chose à vérifier avant d'importer.
        self._session_with_mire()
        from test_lot_fc_videos import _write_video

        big_l = self.disk / "Mada" / "J2" / "GL.mp4"
        big_r = self.disk / "Mada" / "J2" / "GR.mp4"
        _write_video(big_l, 40, 10, size=(96, 64))
        _write_video(big_r, 40, 60, size=(96, 64))
        self.sessions.proposeTakePairs([str(big_l)], [str(big_r)])
        self.assertTrue(self.sessions.waitProbes(20))
        rows = self.sessions.proposeTakePairs([str(big_l)], [str(big_r)])
        row = rows[0]
        self.assertNotIn("formatWarning", row)
        self.assertEqual((row["cautions"], row["notes"], row["toCheck"]), ([], [], False), row)
        self.assertEqual(row["formatKey"], "96x64x30.0")
        self.assertFalse(hasattr(self.sessions, "formatKeySize"), "plus de format écrit dans la fenêtre")
        same = self.sessions.proposeTakePairs([self.videos["L1"]], [self.videos["R1"]])[0]
        self.assertEqual((same["cautions"], same["toCheck"]), ([], False))

    def test_ecart_de_duree_est_une_information(self):
        sid = self._create()
        self._select(sid)
        from test_lot_fc_videos import _write_video

        long_r = self.disk / "Mada" / "J1" / "R_long.mp4"
        _write_video(long_r, 200, 90)
        self.sessions.proposeTakePairs([self.videos["L1"]], [str(long_r)])
        self.assertTrue(self.sessions.waitProbes(20))
        row = self.sessions.proposeTakePairs([self.videos["L1"]], [str(long_r)])[0]
        self.assertEqual(row["cautions"], [])
        self.assertFalse(row["toCheck"], "un écart de durée ne fausse pas la mesure")
        self.assertTrue(row["notes"] and row["notes"][0].startswith("Durées différentes"), row)

    def test_libelles_partages(self):
        texts = self.sessions.importTexts
        self.assertEqual(texts["importMire"], session_module.IMPORT_MIRE_LABEL)
        self.assertEqual(texts["importTakes"], session_module.IMPORT_TAKES_LABEL)
        self.assertNotIn("mireFormat", texts, "plus de ligne de format (lot G)")
        sid = self._create()
        self._select(sid)
        self.assertEqual(self.sessions.nextStep["label"], session_module.IMPORT_MIRE_LABEL)


class OtherResolutionTakeTest(LotFCBase):
    """Lot G (12/12/2026) : une prise à une autre résolution que la mire est
    une prise comme une autre. Avant : statut « Mire … manquante », bouton
    « Importer la mire … », confirmation « Mesurer quand même » (juges du 30/11
    et D17) : tout cela est retiré, il reste un détail (`resolutionDetail`)."""

    def _session_calibrated_96x64(self) -> str:
        from test_lot_fc_videos import _write_calibration

        sid = self._create()
        self._select(sid)
        calib = sc.calibration_source_dir(sid)
        _write_calibration(calib, 0.4)
        (calib / "verify").mkdir(exist_ok=True)
        np.save(calib / "verify" / "image_sizes.npy", np.asarray([[96, 64], [96, 64]]))
        return sid

    def _takes(self):
        self.sessions.refresh()
        self._pump()
        self.sessions.selectedTakes  # demande les sondes
        self.assertTrue(self.sessions.waitProbes(20))
        self.sessions.refresh()
        self._pump()
        return self.sessions.selectedTakes

    def test_prise_a_une_autre_resolution_prete_et_etape_suivante(self):
        sid = self._session_calibrated_96x64()
        self._attach(sid, "L1", "R1", frame_offset=0)
        take = self._takes()[0]
        self.assertEqual((take["state"], take["status"]), (session_rules.TAKE_READY, session_module.TAKE_READY))
        self.assertEqual(take["statusLabel"], session_rules.TAKE_READY_LABEL)
        self.assertEqual(take["remedy"], session_rules.REMEDY_MEASURE)
        for size in (SIZE_64, session_module.format_size((96, 64))):
            self.assertIn(size, take["resolutionDetail"])
        for retired in ("calibrationMismatch", "mireImportLabel", "mireImportMode", "resolutionWarning",
                        "measuredWord", "rowAction", "replaceLabel", "formatDecision"):
            self.assertNotIn(retired, take)
        step = self.sessions.nextStep
        self.assertEqual(step["label"], "Mesurer la prise 1")
        self.assertFalse(step["isImport"])
        # Elle s'ouvre en Mesure sans question.
        self.assertFalse(hasattr(self.sessions, "takeFormatConfirmRequested"))
        self.assertFalse(hasattr(self.sessions, "confirmTakeFormat"))
        self.assertTrue(self.sessions.openNextTakeToMeasure(False))
        self.assertEqual(sc.read_active()["pair_id"], take["pairId"])
        self.assertEqual(self.asked, [], "aucune confirmation")

    def test_deux_resolutions_dans_la_session_la_meme_regle_pour_les_deux(self):
        from test_lot_fc_videos import _write_video
        import fish_annotate as fa

        sid = self._session_calibrated_96x64()
        self._attach(sid, "L1", "R1", frame_offset=0)
        good_l = self.disk / "Mada" / "J3" / "OK_G.mp4"
        good_r = self.disk / "Mada" / "J3" / "OK_D.mp4"
        _write_video(good_l, 40, 10, size=(96, 64))
        _write_video(good_r, 40, 60, size=(96, 64))
        fa.attach_media_pair(sid, str(good_l), str(good_r), frame_offset=0)
        other, same = self._takes()
        self.assertEqual([t["state"] for t in (other, same)], [session_rules.TAKE_READY] * 2)
        self.assertEqual([t["statusLabel"] for t in (other, same)], [session_rules.TAKE_READY_LABEL] * 2)
        self.assertTrue(other["resolutionDetail"])
        self.assertEqual(same["resolutionDetail"], "")
        self.assertEqual(self.sessions.nextStep["label"], "Mesurer la prise 1", "la première prise prête")
        self.assertTrue(self.sessions.openTakeOnPage(other["pairId"], PAGE_MEASURE))
        for retired in ("format_decision", "session_mire_need", "TAKE_CALIB_REDO", "TAKE_FORMAT_CONFIRM_MEASURE"):
            self.assertFalse(hasattr(session_module, retired), retired)
        for retired in ("formatStatusText", "formatLine", "moveTakeToNewSession", "checkReopenActive"):
            self.assertFalse(hasattr(self.sessions, retired), retired)
        # Repères des prises mises autrefois dans une nouvelle session : une
        # session existante les montre encore, chaque nom ouvre l'autre.
        source = self._session(sid)
        new_id = self._create("Ailleurs")
        created = self._session(new_id)
        sc.record_take_move(sid, source["name"], new_id, created["name"])
        self.sessions.refresh()
        self._select(new_id)
        came = dict(self.sessions.selectedMoves)["in"]
        self.assertEqual(came["text"], session_module.MOVED_IN_TEXT.format(name=source["name"]))
        self.assertEqual((came["sessionId"], came["linked"]), (sid, True))
        self.assertTrue(self.sessions.openSessionById(sid))
        self._pump()
        out = dict(self.sessions.selectedMoves)["out"]
        self.assertEqual([m["text"] for m in out],
                         [session_module.MOVED_OUT_TEXT.format(count=1, plural="", name=created["name"])])
        self.assertEqual((out[0]["sessionId"], out[0]["linked"]), (new_id, True))
        self.assertEqual(dict(self.sessions.selectedMoves)["in"], {})

    def test_reprendre_une_calibration_d_une_autre_resolution(self):
        """« Reprendre la calibration d'une autre session » à une autre
        résolution que les prises : la copie se fait, les prises la suivent,
        le message ne parle pas de résolution."""
        source = self._session_calibrated_96x64()
        target = self._create()
        self._select(target)
        self._attach(target, "L1", "R1", frame_offset=0)
        take = self._takes()[0]
        self.assertEqual((take["state"], take["cause"]),
                         (session_rules.TAKE_TODO, session_rules.CAUSE_NO_CALIBRATION))
        self.assertTrue(self.sessions.copyCalibrationFrom(source))
        said = self.sessions.statusText
        takes = self._takes()
        calib = dict(self.sessions.selectedCalibration)
        self.assertEqual(calib["state"], session_rules.CALIBRATION_PRESENT)
        self.assertNotIn("takesCanUse", calib)
        self.assertNotIn("mireNeed", calib)
        self.assertEqual(takes[0]["state"], session_rules.TAKE_READY)
        self.assertIn("La prise 1 la suit.", said)
        self.assertNotIn("manquante", said)

    def test_message_de_calibration_sans_cas_de_resolution(self):
        sid = self._session_calibrated_96x64()
        self._attach(sid, "L1", "R1")
        self._takes()
        self.assertFalse(hasattr(self.sessions, "_split_incompatible"))
        text = self.sessions._follow_keep_text([1], [], future=False)
        self.assertEqual(text, "La prise 1 la suit.")

    def test_cadence_et_resolution_ne_sont_plus_des_alertes(self):
        from src.util import calib_resolution

        for retired in ("rate_note", "take_warning", "RATE_NOTE_TEMPLATE", "TAKE_WARNING_TEMPLATE"):
            self.assertFalse(hasattr(calib_resolution, retired), retired)
        self.assertFalse(hasattr(session_module.SessionController, "_format_check"))
        self.assertFalse(hasattr(self.measure, "set_mire_rate_source"))
        self.assertTrue(callable(calib_resolution.describe), "le détail reste")

    def test_ecart_de_duree_ordinaire_tait(self):
        # Une minute d'écart sur 14 min (terrain) : rien ; au-delà d'un quart : dit.
        ratio = session_module.DURATION_NOTE_RATIO
        self.assertLess(60 / 870, ratio)
        self.assertGreater(90 / 120, ratio)

    def test_decalage_dit_en_mots(self):
        self.assertEqual(session_module.format_offset(0), "0 image")
        self.assertEqual(session_module.format_offset(1), "+1 image")
        self.assertEqual(session_module.format_offset(-14), "-14 images")


class ImportRolesTest(LotFCBase):
    def test_mire_et_prise_d_un_coup(self):
        sid = self._create()
        self._select(sid)
        done: list[tuple] = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        rows = [
            {"left": self.videos["ML"], "right": self.videos["MR"], "role": session_module.ROLE_BOTH},
            {"left": self.videos["L1"], "right": self.videos["R1"], "role": session_module.ROLE_TAKE},
        ]
        self.assertEqual(self.sessions.importPairs(rows), 3)
        self._pump()
        self.assertEqual(done[-1][0], 2, done)
        mire = sc.source_dir(sc.make_context(sid, sc.KIND_CALIBRATION))
        self.assertEqual(sc.read_videos(mire), (self.videos["ML"], self.videos["MR"]))
        names = sorted(Path(p["left_path"]).name for p in self._session(sid)["pairs"])
        self.assertEqual(names, ["L1.mp4", "ML.mp4"])
        self.assertEqual(self.sessions.selectedCalibration["alsoTake"].startswith("Prise"), True)

    def test_mire_seule_ne_cree_aucune_prise(self):
        sid = self._create()
        self._select(sid)
        rows = [{"left": self.videos["ML"], "right": self.videos["MR"], "role": session_module.ROLE_MIRE}]
        self.assertEqual(self.sessions.importPairs(rows), 1)
        self._pump()
        self.assertEqual(self._session(sid)["pair_count"], 0)
        mire = sc.source_dir(sc.make_context(sid, sc.KIND_CALIBRATION))
        self.assertEqual(sc.read_videos(mire), (self.videos["ML"], self.videos["MR"]))

    def test_deux_mires_refusees(self):
        sid = self._create()
        self._select(sid)
        done: list[tuple] = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        rows = [
            {"left": self.videos["ML"], "right": self.videos["MR"], "role": session_module.ROLE_MIRE},
            {"left": self.videos["L1"], "right": self.videos["R1"], "role": session_module.ROLE_BOTH},
        ]
        self.assertEqual(self.sessions.importPairs(rows), 0)
        self.assertEqual(done[-1][0], 0)
        self.assertEqual(self._session(sid)["pair_count"], 0)
        mire = sc.source_dir(sc.make_context(sid, sc.KIND_CALIBRATION))
        self.assertEqual(sc.read_videos(mire), ("", ""))

    def test_demande_d_import_sans_session_mene_a_nouvelle_session(self):
        asked: list[str] = []
        self.sessions.importRequested.connect(asked.append)
        created: list[bool] = []
        self.sessions.newSessionRequested.connect(lambda: created.append(True))
        self.sessions.requestImport("home")
        self._pump()
        self.assertEqual(asked, [])
        self.assertEqual(created, [True])

    def test_demande_d_import_avec_session(self):
        sid = self._create()
        self._select(sid)
        asked: list[str] = []
        self.sessions.importRequested.connect(asked.append)
        self.sessions.requestImport("mireTake")
        self.sessions.requestImport("n'importe quoi")
        self._pump()
        self.assertEqual(asked, ["mireTake", session_module.PICKER_HOME])

    def test_les_pages_de_la_fenetre_suivent_l_application(self):
        # La fenêtre Importer ouvre Synchro, Calibration ou Mesure par leur
        # numéro : il doit rester celui de l'application.
        source = (Path(__file__).resolve().parents[2] / "src" / "interface" / "qml" / "components" / "AddTakesDialog.qml").read_text(
            encoding="utf-8")
        for name, page in (("syncPage", PAGE_SYNC), ("calibPage", PAGE_CALIB), ("measurePage", PAGE_MEASURE)):
            self.assertIn(f"readonly property int {name}: {page}\n", source)
        sessions_page = (Path(__file__).resolve().parents[2] / "src" / "interface" / "qml" / "pages" / "SessionsPage.qml").read_text(
            encoding="utf-8")
        self.assertIn(f"readonly property int measurePage: {PAGE_MEASURE}\n", sessions_page)


if __name__ == "__main__":
    unittest.main()
