"""Lot F de décembre 2026 : D17, D18, D20 et les statuts qui mentent.

Sur le vrai `SessionController` (par `AppController`), données isolées dans
un dossier temporaire (outils du lot F+C).

- D17 : plusieurs calibrations dans une session ; chaque prise suit la
  sienne (Mesure, export, bilan), la change tant qu'elle n'a aucune mesure.
- D18 : bilan de plusieurs sessions, additionné, une ligne par session.
- D20 : Fishial apprend d'une session ; seule une espèce relue est apprise.
- F6, F7, F12 : prise mesurée avec une mire d'un autre format jamais en vert,
  session exportée puis modifiée qui repasse « En cours », numéros de prise
  stables.
"""

from __future__ import annotations

import json
import sys
import unittest
import uuid
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_lot_fc_videos import LotFCBase, _write_calibration, _write_video  # noqa: E402

from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as session_module  # noqa: E402
from src.controllers.app_controller import PAGE_MEASURE  # noqa: E402

SIZE_96 = session_module.format_size((96, 64))
SIZE_64 = session_module.format_size((64, 48))


def _calibration(directory: Path, size: tuple[int, int], tx: float, rmse: float = 0.4) -> None:
    """Calibration d'essai au format `size` ; `tx` la rend unique (empreinte)."""
    _write_calibration(directory, rmse)
    width, height = size
    mtx = np.array([[800.0, 0, width / 2], [0, 800.0, height / 2], [0, 0, 1]])
    np.save(directory / "mtx1.npy", mtx)
    np.save(directory / "mtx2.npy", mtx)
    np.save(directory / "T.npy", np.array([[tx], [0.0], [0.0]]))
    (directory / "verify").mkdir(exist_ok=True)
    np.save(directory / "verify" / "image_sizes.npy", np.asarray([[width, height], [width, height]]))


def _fish(media_id: str, frame: int = 5, *, taxon_id: str | None = None, length: float | None = 150.0,
          identified: bool = True) -> str:
    """Un poisson enregistré sur la vidéo `media_id` (base réelle de l'essai)."""
    from src.annodb.connection import session_scope
    from src.annodb.models import SpatialAnnotation

    ann_id = str(uuid.uuid4())
    with session_scope() as db:
        db.add(SpatialAnnotation(
            id=ann_id, media_id=media_id, frame_index=frame, frame_ref="absolute",
            geom_type="bbox",
            geometry_json=json.dumps({"x_min": 10, "y_min": 10, "x_max": 40, "y_max": 30}),
            taxon_node_id=taxon_id, source="validated" if identified else "model",
            identification_status="identified" if identified and taxon_id else "unreviewed",
            measurement_mm=length,
        ))
    return ann_id


def _species(count: int) -> list[str]:
    from src.annodb.connection import session_scope
    from src.annodb.models import TaxonNode

    out = []
    with session_scope() as db:
        for index in range(count):
            taxon_id = f"espece-decembre-{index}"
            if db.get(TaxonNode, taxon_id) is None:
                db.add(TaxonNode(id=taxon_id, rank="species",
                                 scientific_name=f"Pisces decembris{index}",
                                 common_name=f"Poisson {index}"))
            out.append(taxon_id)
    return out


class DecembreBase(LotFCBase):
    def setUp(self):
        super().setUp()
        # Prises au format de la calibration 1 (96 × 64) ; L1/R1 et L2/R2 sont
        # en 64 × 48 (format de la calibration 2).
        for name, shade in (("G96", 10), ("D96", 60), ("G96b", 20), ("D96b", 70)):
            path = self.disk / "Mada" / "J2" / f"{name}.mp4"
            _write_video(path, 40, shade, size=(96, 64))
            self.videos[name] = str(path)

    def _takes(self):
        self.sessions.refresh()
        self._pump()
        self.sessions.selectedTakes  # demande les sondes
        self.assertTrue(self.sessions.waitProbes(20))
        self.sessions.refresh()
        self._pump()
        return self.sessions.selectedTakes

    def _calibrate_workbench(self, size, tx) -> str:
        """Calcul réussi sur l'établi (contexte calibration ouvert), rangé en base."""
        _calibration(sc.workbench_dir(), size, tx)
        self.sessions._on_calibration_saved()
        self._pump()
        return sc.calibration_sha(sc.workbench_dir())

    def _two_calibrations(self) -> tuple[str, str, str]:
        """Session : calibration 1 en 96 × 64, calibration 2 (ajoutée) en 64 × 48."""
        sid = self._create()
        self._select(sid)
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        sha1 = self._calibrate_workbench((96, 64), -100.0)
        self.sessions.prepareNewCalibration()
        self.assertTrue(self.sessions.setMireVideos(self.videos["L2"], self.videos["R2"]))
        self.assertEqual(sc.read_active()["number"], 2, "la mire ouvre la calibration 2")
        sha2 = self._calibrate_workbench((64, 48), -130.0)
        self.assertNotEqual(sha1, sha2)
        return sid, sha1, sha2

    def _pair(self, sid: str, left: str) -> dict:
        return next(p for p in self._session(sid)["pairs"] if Path(p["left_path"]) == Path(self.videos[left]))

    def _take(self, pair_id: str) -> dict:
        return next(t for t in self._takes() if t["pairId"] == pair_id)


class PlusieursCalibrationsTest(DecembreBase):
    def test_deux_calibrations_les_prises_ajoutees_suivent_la_derniere(self):
        sid, sha1, sha2 = self._two_calibrations()
        session = self._session(sid)
        self.assertEqual([c["number"] for c in session["calibrations"]], [1, 2])
        self.assertTrue(all(c["calibration_id"] for c in session["calibrations"]))
        # La calibration 2 a son rangement et son archive par empreinte (là
        # où l'export la cherche).
        self.assertEqual(sc.calibration_sha(sc.calibration_dir(sid, 2)), sha2)
        self.assertEqual(sc.calibration_sha(sc.calibration_archive_dir(sid, sha2)), sha2)
        self.assertEqual(sc.calibration_sha(sc.calibration_dir(sid)), sha1, "la 1 n'a pas bougé")
        # Lot G (12/12/2026) : plus de choix d'office par format. Les prises
        # ajoutées prennent la dernière calibration de la session (la 2,
        # calculée en dernier), quelle que soit leur résolution, sans un mot.
        done = []
        self.sessions.takesAdded.connect(lambda n, msg: done.append((n, msg)))
        self.assertEqual(self.sessions.addTakes([
            {"left": self.videos["L1"], "right": self.videos["R1"]},
            {"left": self.videos["G96"], "right": self.videos["D96"]},
        ]), 2)
        self._pump()
        self.assertEqual(done[-1][0], 2, done)
        self.assertNotIn("au format", done[-1][1])
        a, b = self._pair(sid, "L1"), self._pair(sid, "G96")
        self.assertEqual((a["calibration_number"], a["calibration_sha256"]), (2, sha2))
        self.assertEqual((b["calibration_number"], b["calibration_sha256"]), (2, sha2))
        take_a, take_b = self._take(a["pair_id"]), self._take(b["pair_id"])
        self.assertEqual(take_a["calibrationLabel"], "Calibration 2")
        self.assertTrue(take_a["showCalibration"])
        for take in (take_a, take_b):
            self.assertNotIn("calibrationMismatch", take)
        self.assertEqual(take_a["resolutionDetail"], "")
        self.assertIn(SIZE_96, take_b["resolutionDetail"], "un détail, sans état")
        self.assertEqual(take_a["state"], take_b["state"])
        self.assertIn(SIZE_64, take_a["calibrationTip"])
        # Pastilles : une par calibration, puis les prises.
        self.assertEqual([c["label"] for c in self.sessions.contextChips],
                         ["Calibration 1", "Calibration 2", "Prise 1", "Prise 2"])
        calibs = self.sessions.selectedCalibrations
        self.assertEqual([(c["number"], c["formatSize"], c["takeCount"]) for c in calibs],
                         [(1, SIZE_96, 0), (2, SIZE_64, 2)])
        self.assertFalse(calibs[1]["removable"], "des prises la suivent")

    def test_mesure_reprend_la_calibration_de_chaque_prise(self):
        sid, sha1, sha2 = self._two_calibrations()
        self.sessions.addTakes([
            {"left": self.videos["L1"], "right": self.videos["R1"]},
            {"left": self.videos["G96"], "right": self.videos["D96"]},
        ])
        self._pump()
        # Lot G : les deux prises suivent la dernière calibration (la 2) ; le
        # choix de Mesure met la seconde sur la calibration 1.
        self.assertTrue(self.sessions.setTakeCalibration(self._pair(sid, "G96")["pair_id"], 1))
        a, b = self._pair(sid, "L1"), self._pair(sid, "G96")
        for pair, sha in ((a, sha2), (b, sha1), (a, sha2)):
            self.sessions.activateTake(pair["pair_id"])
            self.sessions.waitTakeVerified(20)
            self._pump()
            self.assertEqual(sc.read_active()["pair_id"], pair["pair_id"])
            self.assertEqual(sc.calibration_sha(sc.workbench_dir()), sha,
                             "l'établi porte la calibration de la prise ouverte")
        # Revenir sur la calibration 2 ne touche pas à la calibration 1.
        self.assertTrue(self.sessions.activateCalibrationNumber(2))
        self.assertEqual(sc.calibration_sha(sc.calibration_dir(sid)), sha1)

    def test_export_et_bilan_utilisent_la_calibration_de_chaque_prise(self):
        sid, sha1, sha2 = self._two_calibrations()
        self.sessions.addTakes([
            {"left": self.videos["L1"], "right": self.videos["R1"]},
            {"left": self.videos["G96"], "right": self.videos["D96"]},
        ])
        self._pump()
        self.assertTrue(self.sessions.setTakeCalibration(self._pair(sid, "G96")["pair_id"], 1))
        a, b = self._pair(sid, "L1"), self._pair(sid, "G96")
        from src.annodb import export_core
        from src.annodb.connection import session_scope
        from src.annodb.session_summary import session_summary

        # On quitte la session : l'établi ne porte plus aucune des deux.
        other = self._create("Ailleurs")
        self._select(other)
        with session_scope() as db:
            cache: dict = {}
            for pair, sha in ((a, sha2), (b, sha1)):
                frame = export_core.ExportFrame(media_id=pair["left_media_id"], frame_index=0,
                                                media_type="video")
                rectifier = export_core._frame_rectifier(
                    db, frame, enabled=True, default_rectifier=None, cache=cache, assume_rectified=True)
                self.assertIsNotNone(rectifier, pair["left_path"])
                self.assertEqual(rectifier.calibration_sha256, sha)
            summary = session_summary(db, sid)
        labels = {t["pair_id"]: t["calibration_label"] for t in summary["takes"]}
        self.assertEqual(labels, {a["pair_id"]: "Calibration 2", b["pair_id"]: "Calibration 1"})

    def test_le_choix_change_la_calibration_tant_que_la_prise_n_a_pas_de_longueur(self):
        sid, sha1, sha2 = self._two_calibrations()
        self.sessions.addTakes([
            {"left": self.videos["L1"], "right": self.videos["R1"]},
            {"left": self.videos["G96"], "right": self.videos["D96"]},
        ])
        self._pump()
        a, b = self._pair(sid, "L1"), self._pair(sid, "G96")
        take_b = self._take(b["pair_id"])
        self.assertEqual([(c["number"], c["current"]) for c in take_b["calibrationChoices"]],
                         [(1, False), (2, True)])
        self.assertFalse(take_b["calibrationLocked"])
        # Lot G : le choix est celui de la personne. Une calibration d'une autre
        # résolution est permise, sans ambre ni proposition ; ouvrir la prise
        # en Mesure ne le défait pas.
        self.assertTrue(self.sessions.setTakeCalibration(b["pair_id"], 1))
        take_b = self._take(b["pair_id"])
        self.assertEqual(take_b["calibrationNumber"], 1)
        for retired in ("calibrationMismatch", "formatDecision", "rowAction"):
            self.assertNotIn(retired, take_b)
        self.assertTrue(self.sessions.setTakeCalibration(b["pair_id"], 2))
        self.assertTrue(self._take(b["pair_id"])["resolutionDetail"])
        self.sessions.openTakeOnPage(b["pair_id"], PAGE_MEASURE)
        self.sessions.waitTakeVerified(20)
        self._pump()
        self.assertEqual(self._pair(sid, "G96")["calibration_sha256"], sha2, "le choix reste")
        # Des cadres sans longueur n'enferment pas la prise : elle change encore.
        _fish(a["left_media_id"], length=None)
        self.assertFalse(self._take(a["pair_id"])["calibrationLocked"])
        self.assertTrue(self.sessions.setTakeCalibration(a["pair_id"], 1))
        self._pump()
        self.assertEqual(self._pair(sid, "L1")["calibration_sha256"], sha1)
        self.assertTrue(self.sessions.setTakeCalibration(a["pair_id"], 2))
        self._pump()
        self.assertEqual(self._pair(sid, "L1")["calibration_sha256"], sha2)
        # Une prise mesurée garde la sienne : le sélecteur dit pourquoi.
        _fish(a["left_media_id"], frame=6)
        take_a = self._take(a["pair_id"])
        self.assertTrue(take_a["calibrationLocked"])
        self.assertIn("garde la calibration de ses mesures", take_a["calibrationLockText"])
        self.assertFalse(self.sessions.setTakeCalibration(a["pair_id"], 1))
        self.assertIn("garde la calibration de ses mesures", self.sessions.statusText)
        self.assertEqual(self._pair(sid, "L1")["calibration_sha256"], sha2, "jamais en silence")

    def test_recalibrer_la_1_ne_deplace_pas_les_prises_de_la_2(self):
        sid, sha1, sha2 = self._two_calibrations()
        self.sessions.addTakes([
            {"left": self.videos["L1"], "right": self.videos["R1"]},
            {"left": self.videos["G96"], "right": self.videos["D96"]},
        ])
        self._pump()
        self.assertTrue(self.sessions.setTakeCalibration(self._pair(sid, "G96")["pair_id"], 1))
        self.assertTrue(self.sessions.activateCalibrationNumber(1))
        sha1b = self._calibrate_workbench((96, 64), -101.0)
        self.assertNotEqual(sha1b, sha1)
        self.assertEqual(self._pair(sid, "L1")["calibration_sha256"], sha2, "la prise de la 2 reste")
        self.assertEqual(self._pair(sid, "G96")["calibration_sha256"], sha1b, "la prise de la 1 suit")
        self.assertEqual(sc.calibration_sha(sc.calibration_dir(sid, 2)), sha2)

    def test_retirer_une_calibration_sans_prise(self):
        sid, _sha1, _sha2 = self._two_calibrations()
        self._takes()
        calibs = self.sessions.selectedCalibrations
        self.assertTrue(calibs[1]["removable"])
        self.assertTrue(self.sessions.removeCalibration(2))
        self.assertEqual([c["number"] for c in self._session(sid)["calibrations"]], [1])
        self.assertEqual(sc.read_active()["number"], 1, "l'établi revient sur la calibration 1")

    def test_import_annule_ne_cree_aucune_calibration(self):
        sid = self._create()
        self._select(sid)
        self.sessions.prepareNewCalibration()
        self.sessions.cancelNewCalibration()
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        self.assertEqual([c["number"] for c in self._session(sid)["calibrations"]], [1])

    def test_plus_de_regle_par_format_la_derniere_calibration_par_defaut(self):
        # Lot G : `format_decision` (utiliser, calibrer, ajouter, importer selon
        # le format) est retiré. Une seule règle : la dernière calibration
        # choisie ou calculée dans la session, retenue par la session.
        self.assertFalse(hasattr(session_module, "format_decision"))
        sid, _sha1, sha2 = self._two_calibrations()
        self.assertEqual(sc.last_calibration(sid), 2)
        self.sessions.addTakes([{"left": self.videos["G96"], "right": self.videos["D96"]}])
        self._pump()
        self.assertEqual(self._pair(sid, "G96")["calibration_sha256"], sha2)
        self.assertTrue(self.sessions.setTakeCalibration(self._pair(sid, "G96")["pair_id"], 1))
        self.assertEqual(sc.last_calibration(sid), 1, "la dernière choisie")
        self.sessions.addTakes([{"left": self.videos["L1"], "right": self.videos["R1"]}])
        self._pump()
        self.assertEqual(self._pair(sid, "L1")["calibration_number"], 1)


class StatutsQuiMententTest(DecembreBase):
    def test_numero_de_prise_stable_apres_retrait_et_deplacement(self):
        sid = self._create()
        self._select(sid)
        for left, right in (("L1", "R1"), ("L2", "R2"), ("G96", "D96")):
            self._attach(sid, left, right, frame_offset=0)
        takes = self._takes()
        self.assertEqual([t["label"] for t in takes], ["Prise 1", "Prise 2", "Prise 3"])
        self.assertTrue(self.sessions.detachTake(takes[0]["pairId"]))
        self.assertIn("Prise 1 retirée", self.sessions.statusText)
        takes = self._takes()
        self.assertEqual([t["label"] for t in takes], ["Prise 2", "Prise 3"], "le trou se voit")
        other = self._create("Autre")
        self.sessions.movePairTo(0, other)
        self._pump()
        self.assertEqual([t["label"] for t in self._takes()], ["Prise 3"])
        from src.annodb.connection import session_scope
        from src.annodb.session_summary import session_summary

        with session_scope() as db:
            self.assertEqual([t["label"] for t in session_summary(db, sid)["takes"]], ["Prise 3"])
        self.assertEqual([c["label"] for c in self.sessions.contextChips], ["Mire", "Prise 3"])

    def test_prise_mesuree_a_une_autre_resolution_est_mesuree(self):
        """Lot G (12/12/2026) : une prise mesurée avec une mire d'une autre
        résolution est « Mesurée » comme les autres (F6 du 07/12, « jamais en
        vert », est retiré) ; sa résolution reste un détail."""
        sid = self._create()
        self._select(sid)
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        self._calibrate_workbench((96, 64), -100.0)
        self._attach(sid, "L1", "R1", frame_offset=0)
        self._attach(sid, "G96", "D96", frame_offset=0)
        pair = self._pair(sid, "L1")
        self.assertTrue(pair["calibration_sha256"], "calibration figée à l'attache")
        _fish(pair["left_media_id"], length=210.0)
        take = self._take(pair["pair_id"])
        self.assertEqual((take["state"], take["statusLabel"]), ("measured", "Mesurée"))
        self.assertGreater(take["measurementCount"], 0)
        for size in (SIZE_64, SIZE_96):
            self.assertIn(size, take["resolutionDetail"])
        for retired in ("calibrationMismatch", "measuredWord", "mireFormatSize"):
            self.assertNotIn(retired, take)
        chip = next(c for c in self.sessions.contextChips if c["pairId"] == pair["pair_id"])
        self.assertEqual(chip["state"], "done")

    def test_session_exportee_puis_modifiee_repasse_en_cours(self):
        from src.annodb.connection import session_scope
        from src.annodb.models import CaptureSession, SessionExport
        from src.annodb.sessions import STATUS_ACTIVE, STATUS_EXPORTED

        sid = self._create()
        self._select(sid)
        self._attach(sid, "L1", "R1", frame_offset=0)
        pair = self._pair(sid, "L1")
        _fish(pair["left_media_id"])
        # Le noyau d'export pose le statut lui-même : la date est notée.
        with session_scope() as db:
            db.get(CaptureSession, sid).status = STATUS_EXPORTED
        with session_scope() as db:
            self.assertIsNotNone(db.get(SessionExport, sid))
        # Relire ne change rien.
        self.sessions.refresh()
        self.assertEqual(self._session(sid)["status"], STATUS_EXPORTED)
        self.assertEqual(self.sessions.selectedStatus, STATUS_EXPORTED)
        # Six poissons ajoutés depuis l'export : « En cours ».
        for frame in range(6):
            _fish(pair["left_media_id"], frame=10 + frame)
        self.sessions.refresh()
        self.assertEqual(self._session(sid)["status"], STATUS_ACTIVE)
        self.assertEqual(self.sessions.selectedStatus, STATUS_ACTIVE)
        self.assertEqual(self._session(sid)["status_label"], "En cours")
        # L'export suivant la remet « Exportée » et note la nouvelle date.
        with session_scope() as db:
            db.get(CaptureSession, sid).status = STATUS_EXPORTED
        self.sessions.refresh()
        self.assertEqual(self._session(sid)["status"], STATUS_EXPORTED)


class CalibrationEnEchecTest(DecembreBase):
    """Équipe synchro et calibration (07/12/2026) : le message du bas après une
    calibration en échec dit la cause du calcul (`Calib.lastRunNotice`), sinon
    « rien n'a été enregistré », jamais une phrase fixe qui ment ; il part à
    la calibration réussie suivante."""

    def _fail(self, notice: str) -> list[str]:
        from types import SimpleNamespace
        from unittest.mock import patch

        calib = SimpleNamespace(lastRunNotice=notice, lastRunError="journal",
                                savedCalibrationChanged=SimpleNamespace(emit=lambda: None))
        with patch.object(self.sessions, "_calib_ctrl", lambda: calib):
            self.sessions._on_calibration_failed()
        return self._notices("warning")

    def test_la_cause_du_calcul_puis_retiree_au_succes(self):
        sid = self._create()
        self._select(sid)
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        cause = "Les vues gauche et droite ne correspondent pas : vérifiez la synchronisation de la mire."
        self.assertEqual(self._fail(cause)[-1], cause)
        withdrawn: list[str] = []
        self.sessions.noticeWithdrawn.connect(withdrawn.append)
        self._calibrate_workbench((96, 64), -100.0)
        self.assertEqual(withdrawn, [cause], "le message d'échec part après la réussite")
        # Un second succès n'a plus rien à retirer.
        self._calibrate_workbench((96, 64), -101.0)
        self.assertEqual(withdrawn, [cause])

    def test_sur_la_page_calibration_la_cause_n_est_dite_qu_une_fois(self):
        """Lot T6 : le bandeau d'étape de la page Calibration porte déjà la
        cause ; le message du bas ne la répète pas quand on y est."""
        from src.controllers.app_controller import PAGE_CALIB

        sid = self._create()
        self._select(sid)
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        cause = "Calibration arrêtée. Aucune calibration n'est enregistrée pour l'instant."
        self.ctrl.currentPage = PAGE_CALIB
        self.assertNotIn(cause, self._fail(cause))
        self.assertEqual(self.sessions.statusText, cause)
        # Ailleurs (on a quitté la page pendant le calcul), le message du bas le dit.
        self.ctrl.currentPage = PAGE_CALIB - 1
        self.assertEqual(self._fail(cause)[-1], cause)

    def test_sans_cause_rien_n_a_ete_enregistre_meme_avec_une_calibration(self):
        sid = self._create()
        self._select(sid)
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        self._calibrate_workbench((96, 64), -100.0)
        said = self._fail("")
        self.assertEqual(said[-1], session_module.CALIBRATION_FAILED_TEXT)
        self.assertNotIn("garde sa calibration précédente", " ".join(said))


class BilanDePlusieursSessionsTest(DecembreBase):
    def _session_with_fish(self, site: str, left: str, right: str, taxa: list[str]) -> str:
        sid = self._create(site)
        self._attach(sid, left, right, frame_offset=0)
        media = self._pair(sid, left)["left_media_id"]
        for index, taxon in enumerate(taxa):
            _fish(media, frame=index, taxon_id=taxon, length=100.0 + 10 * index)
        return sid

    def test_bilan_additionne_une_ligne_par_session(self):
        taxa = _species(3)
        s1 = self._session_with_fish("Récif A", "L1", "R1", [taxa[0], taxa[1]])
        s2 = self._session_with_fish("Récif B", "L2", "R2", [taxa[1], taxa[2], taxa[2]])
        self._select(s1)
        self.assertFalse(self.sessions.openMultiReport([s1]))
        self.assertEqual(self.sessions.statusText, session_module.MULTI_REPORT_TOO_FEW_TEXT)
        self.assertTrue(self.sessions.openMultiReport([s1, s2]))
        self.assertTrue(self.sessions.waitMultiReport(20))
        report = self.sessions.multiReport
        self.assertTrue(self.sessions.multiReportActive)
        self.assertEqual(report["scope"], "sessions")
        self.assertEqual(report["fish_count"], 5)
        self.assertEqual(report["species_count"], 3)
        self.assertEqual(report["median_length_mm"], 110.0)
        rows = report["takes"]
        self.assertEqual([(r["session_id"], r["fish_count"], r["species_count"]) for r in rows],
                         [(s1, 2, 2), (s2, 3, 2)])
        self.assertEqual(self.sessions.selectedId, s1, "le bilan ne change pas la session choisie")
        counts = {r["taxon_id"]: r["count"] for r in report["species"]}
        self.assertEqual(counts, {taxa[0]: 1, taxa[1]: 2, taxa[2]: 2})
        # Une ligne mène à sa session, sur son bilan.
        self.assertTrue(self.sessions.openSessionReport(s2))
        self.assertEqual(self.sessions.selectedId, s2)
        self.assertFalse(self.sessions.multiReportActive)


class FishialParSessionTest(DecembreBase):
    def test_apprendre_de_la_session_seulement_les_especes_relues(self):
        taxa = _species(2)
        sid = self._create()
        self._select(sid)
        self._attach(sid, "L1", "R1", frame_offset=0)
        media = self._pair(sid, "L1")["left_media_id"]
        relues = [_fish(media, 1, taxon_id=taxa[0]), _fish(media, 2, taxon_id=taxa[1])]
        _fish(media, 3, taxon_id=taxa[0], identified=False)  # proposition de Fishial non relue
        _fish(media, 4, taxon_id=None, identified=False)  # sans espèce
        self.sessions.refreshReport()
        self.assertTrue(self.sessions.waitReport(20))
        self.assertEqual(self.sessions.report["learning"]["learnable"], 2)
        self.assertEqual(self.sessions.report["learning"]["images"], 0)
        learned: list[str] = []

        def learner(ann_id: str, session_id: str) -> dict:
            """Apprentissage d'essai : la référence et son journal, sans modèle."""
            from src.annodb.connection import session_scope
            from src.annodb.fishial_learning import record
            from src.annodb.models import SpatialAnnotation, TaxonReferenceEmbedding

            learned.append(ann_id)
            with session_scope() as db:
                ann = db.get(SpatialAnnotation, ann_id)
                ref_id = str(uuid.uuid4())
                db.add(TaxonReferenceEmbedding(
                    id=ref_id, taxon_node_id=ann.taxon_node_id, spatial_annotation_id=ann.id,
                    media_id=ann.media_id, frame_index=ann.frame_index,
                    embedding=np.ones(4, dtype=np.float32).tobytes(), source="validated"))
                db.flush()
                record(db, reference_id=ref_id, annotation_id=ann.id, taxon_id=ann.taxon_node_id,
                       capture_session_id=session_id, media_id=ann.media_id)
            return {"ok": True}

        self.sessions._session_learner = learner
        progress: list[tuple] = []
        self.sessions.learningChanged.connect(
            lambda: progress.append((self.sessions.learningDone, self.sessions.learningTotal)))
        self.assertTrue(self.sessions.learnFromSession())
        self.assertTrue(self.sessions.waitLearning(20))
        self.assertEqual(sorted(learned), sorted(relues), "jamais une proposition non relue")
        self.assertIn((2, 2), progress)
        self.assertFalse(self.sessions.learningBusy)
        self.assertIn("2 images apprises", self.sessions.statusText)
        self.assertTrue(self.sessions.waitReport(20))
        learning = self.sessions.report["learning"]
        self.assertEqual((learning["images"], learning["species"], learning["learnable"]), (2, 2, 0))
        self.assertEqual(learning["text"], "Appris dans cette session : 2 images pour 2 espèces")
        # Rien de plus à apprendre : le geste le dit.
        self.assertFalse(self.sessions.learnFromSession())
        # « Annuler » retire ce que la session a appris.
        self.assertEqual(self.sessions.undoSessionLearning(), 2)
        self.assertTrue(self.sessions.waitReport(20))
        self.assertEqual(self.sessions.report["learning"]["images"], 0)
        self.assertEqual(self.sessions.report["learning"]["learnable"], 2)


if __name__ == "__main__":
    unittest.main()
