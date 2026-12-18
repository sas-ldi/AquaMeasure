"""Lot G : contrôles globaux (12/12/2026).

Une règle, un calcul (`src/util/session_rules.py`) ; les écrans ne font que lire.

1. `state` et `cause` sont calculés une fois par prise et par mire ; la coche
   des onglets, les pastilles et les badges de Sessions les lisent.
2. Une prise à une autre résolution que la mire est « prête », sans doute de
   longueur pour cette cause ; le détail existe derrière le « i » de Mesure.
3. Le sélecteur « Calibration » de Mesure : absent avec une seule calibration,
   défaut = la dernière, change la calibration de la prise, inactif sur une
   prise qui a des longueurs.
4. Une synchro déduite compte comme synchronisée.
5. Garde-fous intacts : doute d'une longueur pour une autre cause,
   `TakeHasMeasurementsError`, longueurs douteuses hors de l'export du broutage.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import Q_ARG, QMetaObject, QObject, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import test_measure_dock_layout as dock  # noqa: E402
from test_sessions_decembre_2026 import DecembreBase, _fish  # noqa: E402
from interface.test_sessions_ui_qml import SessionsUiQmlTest, visible_items  # noqa: E402

from src.backend.measure_service import (  # noqa: E402
    CHECK_CALIBRATION,
    CHECK_EPIPOLAR,
    CHECK_LENGTH,
    check_measurement,
)
from src.controllers import session_context as sc  # noqa: E402
from src.controllers.app_controller import PAGE_MEASURE  # noqa: E402
from src.util import calib_resolution, session_rules  # noqa: E402


class LotGBase(DecembreBase):
    def _one_calibration(self) -> tuple[str, str]:
        """Session dont la calibration 1 (96 × 64) est calculée."""
        sid = self._create()
        self._select(sid)
        self.assertTrue(self.sessions.setMireVideos(self.videos["ML"], self.videos["MR"]))
        return sid, self._calibrate_workbench((96, 64), -100.0)

    def _add(self, sid: str, left: str, right: str, **kw) -> str:
        """Une prise de plus, comme la fenêtre Importer ; rend son identifiant."""
        before = {p["pair_id"] for p in self._session(sid)["pairs"]}
        self.assertEqual(self.sessions.addTakes([{"left": self.videos[left], "right": self.videos[right]}]), 1)
        self._pump()
        pair_id = next(p["pair_id"] for p in self._session(sid)["pairs"] if p["pair_id"] not in before)
        if kw.get("synced", True):
            import fish_annotate as fa

            fa.set_pair_frame_offset(pair_id, 0)
        return pair_id

    def _open(self, pair_id: str) -> None:
        self._open_take(pair_id)
        self.sessions.waitTakeVerified(20)
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()


# ── 1 : une règle, un calcul, lue partout ────────────────────────────────────

class UnSeulCalculTest(LotGBase):
    def _read_everything(self):
        s = self.sessions
        return (s.selectedTakes, s.contextChips, s.selectedCalibrations, s.nextStep,
                s.measureCalibration, self.ctrl.syncOk, self.ctrl.calibOk)

    def test_un_calcul_par_prise_et_par_mire(self):
        sid, _sha1, _sha2 = self._two_calibrations()
        self._add(sid, "L1", "R1")
        self._add(sid, "G96", "D96", synced=False)
        self._takes()
        with patch.object(session_rules, "take_rule", wraps=session_rules.take_rule) as take_rule, \
                patch.object(type(self.sessions), "_calibration_overview", autospec=True,
                             side_effect=type(self.sessions)._calibration_overview) as mire:
            self.sessions._overview_dirty()
            for _ in range(3):
                self._read_everything()
            self.assertEqual(take_rule.call_count, 2, "un calcul par prise")
            self.assertEqual(mire.call_count, 2, "un calcul par mire")

    def test_pastilles_badges_et_coches_lisent_la_regle(self):
        sid, _sha = self._one_calibration()
        ready = self._add(sid, "L1", "R1")
        todo = self._add(sid, "G96", "D96", synced=False)
        takes = {t["pairId"]: t for t in self._takes()}
        self.assertEqual((takes[ready]["state"], takes[ready]["cause"]), (session_rules.TAKE_READY, ""))
        self.assertEqual((takes[todo]["state"], takes[todo]["cause"], takes[todo]["remedy"]),
                         (session_rules.TAKE_TODO, session_rules.CAUSE_NOT_SYNCED, session_rules.REMEDY_SYNC))
        # Badge de Sessions et pastille : le mot de la règle, sans le recalculer.
        chips = {c["pairId"]: c for c in self.sessions.contextChips if c["kind"] == sc.KIND_TAKE}
        for pair_id, take in takes.items():
            self.assertEqual(chips[pair_id]["word"], take["statusLabel"])
        self.assertTrue(chips[ready]["ready"])
        self.assertFalse(chips[todo]["ready"])
        mire = self.sessions.selectedCalibration
        self.assertEqual(mire["state"], session_rules.CALIBRATION_PRESENT)
        # Coches des onglets : la paire ouverte (R1) et la session (R2), même
        # si l'établi dit autre chose.
        with patch("src.util.paths.sync_exists", return_value=True), \
                patch("src.util.paths.calibration_exists", return_value=False):
            self._open(todo)
            self.assertFalse(self.ctrl.syncOk, "prise ouverte pas synchronisée")
            self.assertTrue(self.ctrl.calibOk, "la session a une calibration")
        # Une règle qui change change tout ce qui la lit.
        forced = dict(session_rules.take_rule(measures=3, synced=True, calibrated=True))
        with patch.object(session_rules, "take_rule", return_value=forced):
            self.sessions._overview_dirty()
            self.assertEqual({t["state"] for t in self.sessions.selectedTakes}, {session_rules.TAKE_MEASURED})
            done = [c["state"] for c in self.sessions.contextChips
                    if c["kind"] == sc.KIND_TAKE and c["pairId"] != todo]
            self.assertEqual(done, [session_rules.CHIP_DONE])
            self.assertEqual(self.sessions.nextStep["kind"], "export")
        self.sessions._overview_dirty()

    def test_sans_calibration_la_cause_est_celle_de_r2(self):
        sid = self._create()
        self._attach(sid, "L1", "R1", frame_offset=0)
        self._select(sid)
        take = self._takes()[0]
        self.assertEqual((take["state"], take["cause"]),
                         (session_rules.TAKE_TODO, session_rules.CAUSE_NO_CALIBRATION))
        self.assertEqual(take["remedy"], session_rules.REMEDY_IMPORT_MIRE)
        self.assertEqual(self.sessions.selectedCalibration["state"], session_rules.CALIBRATION_ABSENT)


class BadgesDeSessionsQmlTest(SessionsUiQmlTest):
    def test_le_badge_et_le_bouton_de_la_ligne_affichent_la_regle(self):
        window = self.page()
        takes = self.sessions.selectedTakes
        pills = [i for i in self.items(window, "takeSyncStatus")]
        self.assertEqual([p.property("word") for p in pills], [t["statusLabel"] for t in takes])
        buttons = self.items(window, "takeActionButton")
        self.assertEqual([b.property("text") for b in buttons], [t["remedy"]["label"] for t in takes])

    def items(self, window, name):
        found = visible_items(window, lambda i: i.objectName() == name)
        return sorted(found, key=lambda i: i.mapToScene(dock.QPointF(0, 0)).y())


# ── 2 : une autre résolution n'est qu'un détail ──────────────────────────────

class AutreResolutionTest(LotGBase):
    def test_prise_prete_sans_doute_avec_son_detail(self):
        sid, _sha = self._one_calibration()
        other = self._add(sid, "L1", "R1")            # 64 × 48, mire en 96 × 64
        take = next(t for t in self._takes() if t["pairId"] == other)
        self.assertEqual(take["state"], session_rules.TAKE_READY)
        self.assertEqual(take["statusLabel"], session_rules.TAKE_READY_LABEL)
        self.assertEqual(take["remedy"], session_rules.REMEDY_MEASURE)
        self.assertIn("64", take["resolutionDetail"])
        self.assertIn("96", take["resolutionDetail"])
        self.assertEqual(self.sessions.nextStep["kind"], "measure_take")
        for retired in ("calibrationMismatch", "resolutionWarning", "rowAction", "formatDecision"):
            self.assertNotIn(retired, take)
        # Elle s'ouvre sans question ; Mesure garde le détail, rien de plus.
        asked = len(self.asked)
        self._open(other)
        self.assertEqual(sc.read_active()["pair_id"], other)
        self.assertEqual(len(self.asked), asked, "aucune confirmation")
        self.assertEqual(self.measure.resolutionDetail, take["resolutionDetail"])
        self.assertEqual(self._notices("warning"), [])

    def test_aucun_doute_de_longueur_pour_la_resolution(self):
        import inspect

        from src.controllers import measure_controller

        source = inspect.getsource(measure_controller.MeasureController._update_measure_check)
        self.assertNotIn("calibration_mismatch", source)
        check = check_measurement(((10, 10), (60, 10), (5, 10), (55, 10)), 150.0)
        self.assertFalse(check["doubtful"])
        self.assertNotIn(CHECK_CALIBRATION, [r["code"] for r in check["reasons"]])
        found = calib_resolution.describe(Path("."), "", "")
        self.assertIsNone(found)
        for retired in ("take_warning", "MEASURE_WARNING_TEXT", "PAIR_WARNING_TEXT", "rate_note"):
            self.assertFalse(hasattr(calib_resolution, retired), retired)


class DetailDerriereLeITest(dock.MeasureDockLayoutTest):
    DETAIL = "Calibration en 96 × 64 (caméras gauche et droite), vidéos 64 × 48"

    def _row(self, window):
        return window.findChild(QObject, "measureCalibrationRow")

    def test_le_i_de_mesure_porte_le_detail_sans_bandeau(self):
        measure = self.controller.measure()
        saved = (measure._left, measure._right)
        self.addCleanup(lambda: setattr(measure, "_left", saved[0]) or setattr(measure, "_right", saved[1]))
        measure._left, measure._right = "gauche.mp4", "droite.mp4"
        with patch.object(calib_resolution, "describe", return_value={"detail": self.DETAIL}):
            window = self._window(1366, 768)
            measure.videoMetaChanged.emit()
            QTest.qWait(150)
            info = window.findChild(QObject, "measureResolutionInfo")
            self.assertTrue(info.property("visible"))
            self.assertEqual(info.property("text"), self.DETAIL)
            self.assertIsNone(window.findChild(QObject, "measureResolutionBanner"))
            self.assertIsNone(window.findChild(QObject, "measureCalibrationRemedyLink"))
            self.assertFalse(window.findChild(QObject, "measureCalibrationCombo").property("visible"))
            window.close()
        measure.videoMetaChanged.emit()

    def test_selecteur_visible_des_deux_calibrations_inactif_si_longueurs(self):
        detail = self.sessions._details[self.sessions.selectedId]
        self.addCleanup(lambda: (detail.pop("measureCalibration", None), self.sessions.selectedChanged.emit()))
        window = self._window(1366, 768)
        combo = window.findChild(QObject, "measureCalibrationCombo")
        self.assertFalse(self._row(window).property("visible"), "une seule calibration : pas de sélecteur")
        detail["measureCalibration"] = {
            "visible": True, "pairId": "p3", "labels": ["Calibration 1", "Calibration 2"],
            "numbers": [1, 2], "index": 1, "locked": False, "lockText": ""}
        self.sessions.selectedChanged.emit()
        QTest.qWait(150)
        self.assertTrue(combo.property("visible"))
        self.assertTrue(combo.property("enabled"))
        self.assertEqual(combo.property("currentText"), "Calibration 2")
        self.assertEqual(combo.property("count"), 2)
        # Choisir « Calibration 1 » : le seul geste, il écrit la calibration de
        # la prise ouverte (`Sessions.setTakeCalibration`).
        self.sessions.calls.clear()
        QMetaObject.invokeMethod(combo, "activated", Q_ARG(int, 0))
        QTest.qWait(80)
        self.assertEqual(self.sessions.calls, [("setTakeCalibration", "p3", 1)])
        # Le geste à la souris : ouvrir la liste, cliquer « Calibration 1 ».
        self.sessions.calls.clear()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         combo.mapToScene(dock.QPointF(combo.width() / 2, combo.height() / 2)).toPoint())
        QTest.qWait(300)
        below = combo.mapToScene(dock.QPointF(0, combo.height())).y()
        stack, entries = [window.contentItem()], []
        while stack:
            item = stack.pop()
            if item.isVisible() and item.property("text") == "Calibration 1" \
                    and item.mapToScene(dock.QPointF(0, 0)).y() >= below:
                entries.append(item)
            stack.extend(item.childItems())
        self.assertTrue(entries, "la liste ouverte montre les calibrations")
        entry = entries[0]
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                         entry.mapToScene(dock.QPointF(entry.width() / 2, entry.height() / 2)).toPoint())
        QTest.qWait(200)
        self.assertEqual(self.sessions.calls, [("setTakeCalibration", "p3", 1)])
        detail["measureCalibration"].update(locked=True, lockText="Prise mesurée")
        self.sessions.selectedChanged.emit()
        QTest.qWait(150)
        self.assertTrue(combo.property("visible"), "il reste affiché")
        self.assertFalse(combo.property("enabled"), "inactif : la prise a des longueurs")
        window.close()


# ── 3 : le sélecteur de calibration de Mesure ────────────────────────────────

class SelecteurDeCalibrationTest(LotGBase):
    def test_absent_avec_une_seule_calibration(self):
        sid, _sha = self._one_calibration()
        self._open(self._add(sid, "G96", "D96"))
        self.assertFalse(self.sessions.measureCalibration["visible"])

    def test_defaut_la_derniere_puis_le_choix_change_la_prise(self):
        sid, sha1, sha2 = self._two_calibrations()
        self.assertEqual(sc.last_calibration(sid), 2, "la dernière calculée est retenue")
        first = self._add(sid, "G96", "D96")
        self.assertEqual(self._pair(sid, "G96")["calibration_number"], 2, "défaut : la dernière")
        self._open(first)
        choice = self.sessions.measureCalibration
        self.assertTrue(choice["visible"])
        self.assertEqual(choice["labels"], ["Calibration 1", "Calibration 2"])
        self.assertEqual(choice["numbers"][choice["index"]], 2)
        self.assertFalse(choice["locked"])
        self.assertEqual(sc.calibration_sha(sc.workbench_dir()), sha2)
        # Le choix écrit la calibration de la prise ouverte ; l'établi et la
        # rectification de Mesure la reprennent.
        with patch.object(self.measure, "loadCalibration", wraps=self.measure.loadCalibration) as reload:
            self.assertTrue(self.sessions.setTakeCalibration(first, 1))
            self.assertTrue(reload.called, "la rectification se recharge")
        self.assertEqual(self._pair(sid, "G96")["calibration_sha256"], sha1)
        self.assertEqual(sc.calibration_sha(sc.workbench_dir()), sha1)
        choice = self.sessions.measureCalibration
        self.assertEqual(choice["numbers"][choice["index"]], 1)
        # La dernière choisie devient le défaut des prises suivantes.
        self.assertEqual(sc.last_calibration(sid), 1)
        self._add(sid, "L1", "R1")
        self.assertEqual(self._pair(sid, "L1")["calibration_number"], 1)

    def test_inactif_sur_une_prise_qui_a_des_longueurs(self):
        sid, _sha1, sha2 = self._two_calibrations()
        pair_id = self._add(sid, "G96", "D96")
        _fish(self._pair(sid, "G96")["left_media_id"], length=150.0)
        self._takes()
        self._open(pair_id)
        choice = self.sessions.measureCalibration
        self.assertTrue(choice["visible"], "le sélecteur reste affiché")
        self.assertTrue(choice["locked"])
        self.assertTrue(choice["lockText"])
        self.assertFalse(self.sessions.setTakeCalibration(pair_id, 1))
        self.assertEqual(self._pair(sid, "G96")["calibration_sha256"], sha2, "elle garde la sienne")


# ── 4 : la synchro déduite compte comme synchronisée ─────────────────────────

class SynchroDeduiteTest(LotGBase):
    def test_deduite_egale_synchronisee(self):
        sid, _sha = self._one_calibration()
        pair_id = self._add(sid, "G96", "D96")
        sc.mark_derived_sync(sc.make_context(sid, sc.KIND_TAKE, pair_id), 3, "la prise 1")
        self.sessions._overview_dirty()
        take = next(t for t in self._takes() if t["pairId"] == pair_id)
        self.assertTrue(take["synced"])
        self.assertEqual((take["state"], take["statusLabel"]),
                         (session_rules.TAKE_READY, session_rules.TAKE_READY_LABEL))
        self.assertIn("déduite de la prise 1", take["offsetText"])
        self.assertNotIn("à vérifier", take["offsetText"])
        chip = next(c for c in self.sessions.contextChips if c["pairId"] == pair_id)
        self.assertTrue(chip["ready"])
        self.assertEqual(session_rules.sync_rule(True)["state"], session_rules.SYNC_DONE)


# ── 5 : garde-fous ───────────────────────────────────────────────────────────

class GardeFousTest(LotGBase):
    def test_doute_de_longueur_pour_une_autre_cause(self):
        # Écart entre les vues : toujours douteux, et la mesure le garde.
        gap = check_measurement(((10, 10), (60, 10), (5, 150), (55, 10)), 150.0)
        self.assertTrue(gap["doubtful"])
        self.assertEqual([r["code"] for r in gap["reasons"]], [CHECK_EPIPOLAR])
        absurd = check_measurement(((10, 10), (60, 10), (5, 10), (55, 10)), 92926.0)
        self.assertEqual([r["code"] for r in absurd["reasons"]], [CHECK_LENGTH])
        # La confirmation avant d'enregistrer une longueur douteuse joue encore :
        # le doute attend, « Enregistrer quand même » le lève.
        data = self.ctrl.data()
        data._pending_measure_check = gap
        data._measure_doubt_confirmed = False
        self.assertTrue(data._measure_doubt_waiting())
        self.assertTrue(data.confirmMeasureDoubt())
        self.assertFalse(data._measure_doubt_waiting())
        self.assertTrue(data._confirmed_check().get("confirmed"))

    def test_prise_mesuree_garde_sa_calibration_et_ne_se_detache_pas(self):
        import fish_annotate as fa
        from src.annodb.sessions import TakeHasMeasurementsError

        sid, _sha1, _sha2 = self._two_calibrations()
        pair_id = self._add(sid, "G96", "D96")
        _fish(self._pair(sid, "G96")["left_media_id"], length=150.0)
        other = next(c["calibration_id"] for c in self._session(sid)["calibrations"] if c["number"] == 1)
        with self.assertRaises(TakeHasMeasurementsError):
            fa.set_take_calibration(pair_id, other)
        with self.assertRaises(TakeHasMeasurementsError):
            fa.detach_media_pair(pair_id)

    def test_export_du_broutage_ecarte_toujours_les_longueurs_douteuses(self):
        from src.annodb import export_grazing
        from src.annodb.measurement_doubt import MEASUREMENT_CHECK_KEY, csv_doubt_values

        import inspect

        self.assertIs(export_grazing.csv_doubt_values, csv_doubt_values)
        # La même règle que le bilan, là où l'export lit les longueurs.
        self.assertIn('.get("measurement_doubtful") != 1', inspect.getsource(export_grazing))
        gap = check_measurement(((10, 10), (60, 10), (5, 150), (55, 10)), 150.0)
        doubtful = json.dumps({MEASUREMENT_CHECK_KEY: gap})
        self.assertEqual(csv_doubt_values(150.0, doubtful)["measurement_doubtful"], 1)
        self.assertEqual(csv_doubt_values(150.0, "{}")["measurement_doubtful"], 0)
        # Une longueur gardée avant le lot G avec la cause « calibration » reste
        # douteuse : la trace enregistrée n'est pas réécrite.
        old = check_measurement(((10, 10), (60, 10), (5, 10), (55, 10)), 150.0,
                                calibration_mismatch="Calibration en 96 × 64, vidéos 64 × 48.")
        self.assertEqual(csv_doubt_values(150.0, json.dumps({MEASUREMENT_CHECK_KEY: old}))["measurement_doubtful"], 1)


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    """Seuls les tests de ce module (pas ceux hérités des classes de base)."""
    suite = unittest.TestSuite()
    # Les pages QML d'abord : le moteur de mesure, une fois chargé, empêche
    # le greffon QtQuick.Dialogs de se charger.
    for case in (BadgesDeSessionsQmlTest, DetailDerriereLeITest, UnSeulCalculTest, AutreResolutionTest,
                 SelecteurDeCalibrationTest, SynchroDeduiteTest, GardeFousTest):
        names = [n for n in loader.getTestCaseNames(case) if n in vars(case)]
        suite.addTests(case(n) for n in names)
    return suite


if __name__ == "__main__":
    unittest.main()
