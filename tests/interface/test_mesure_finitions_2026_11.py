"""Dernières finitions de l'écran Mesure (29/11/2026).

1. Une longueur douteuse DÉJÀ EN BASE se voit douteuse partout où elle
   s'affiche : un poisson enregistré avant les contrôles (92 926,3 mm)
   disait « Mesuré : A et B posés sur les deux vues » sans un mot. La fiche
   montre le même bloc d'alerte et les mêmes gestes (« Reprendre la mesure »,
   « Garder cette longueur ») ; le registre colore la longueur et en dit la
   raison en infobulle. Rien n'est réécrit en silence : seul « Garder cette
   longueur » écrit la confirmation, qui garde ensuite sa trace.
2. La fiche dit « Non identifié » / « Non identifiable », comme le reste de
   l'application (Theme.unidentifiedLabel, Theme.unidentifiableLabel).
3. Le suivi impossible sur ce poste se sait avant « Fin » : `Fish.
   trackingAvailable` et sa raison, en mots de terrain (« Suivi
   indisponible : … »), jamais « Tracking indisponible ».
"""

from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_measure_dock_layout as dock  # noqa: E402
from src.backend import measure_service as ms  # noqa: E402
from src.models.registry_list_model import RegistryListModel  # noqa: E402
from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402

LEGACY_MM = 92926.3     # recette du 29/11 : enregistré avant les contrôles
PLAIN_MM = 151.0


def _epipolar_trace(mm: float) -> dict:
    """Trace d'une mesure faite avec un écart de 141 px sur le point A."""
    return ms.check_measurement(((800, 500), (1000, 500), (750, 641), (950, 503)), mm,
                                calibration_error_px=0.56)


def _plain(text) -> str:
    """Espaces des milliers (fine insécable, insécable) lues comme des espaces."""
    return str(text or "").replace(" ", " ").replace("\xa0", " ")


def _tree(root):
    stack = [root.contentItem() if not isinstance(root, QQuickItem) else root]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.childItems())


def _named(root, name, visible=True):
    return [it for it in _tree(root) if it.objectName() == name and (not visible or it.isVisible())]


# ── 1 a. La règle : relue à l'affichage, rien d'écrit ──────────────────────
class DouteRelaALaLectureTest(unittest.TestCase):
    def test_longueur_d_avant_les_controles_est_douteuse(self):
        doubt = ms.stored_measurement_doubt(LEGACY_MM, {})
        self.assertTrue(doubt["doubtful"])
        self.assertFalse(doubt["confirmed"])
        self.assertEqual([r["code"] for r in doubt["reasons"]], [ms.CHECK_LENGTH])
        self.assertIn("92 926 mm hors de la plage plausible", _plain(doubt["text"]))
        self.assertTrue(doubt["tooltip"].startswith("Longueur douteuse :"))

    def test_longueur_plausible_sans_trace_ne_dit_rien(self):
        self.assertFalse(ms.stored_measurement_doubt(PLAIN_MM, {})["doubtful"])
        self.assertEqual(ms.stored_measurement_doubt(PLAIN_MM, None)["tooltip"], "")
        self.assertFalse(ms.stored_measurement_doubt(0, {})["doubtful"])

    def test_ecart_entre_les_vues_relu_dans_la_trace(self):
        trace = _epipolar_trace(410.0)
        trace.pop("reasons")          # seuls les écarts mesurés comptent
        doubt = ms.stored_measurement_doubt(410.0, trace)
        self.assertTrue(doubt["doubtful"])
        self.assertIn("écart de 141 px", doubt["text"])

    def test_doute_confirme_n_alerte_plus_mais_garde_sa_trace(self):
        trace = _epipolar_trace(590.0)
        trace.update(confirmed=True, confirmed_by="Kévine")
        doubt = ms.stored_measurement_doubt(590.0, trace)
        self.assertFalse(doubt["doubtful"])
        self.assertTrue(doubt["confirmed"])
        self.assertIn("confirmé par Kévine", doubt["tooltip"])
        self.assertIn("écart de 141 px", doubt["tooltip"])

    def test_confirmation_d_une_autre_longueur_ne_vaut_pas(self):
        trace = _epipolar_trace(590.0)
        trace.update(confirmed=True, confirmed_by="Kévine")
        doubt = ms.stored_measurement_doubt(LEGACY_MM, trace)
        self.assertTrue(doubt["doubtful"], "la confirmation portait sur 590 mm")


class NomDuCadreTest(unittest.TestCase):
    def test_cadre_et_bulle_disent_les_etats_de_l_application(self):
        from src.controllers.data_controller import DataController

        label = DataController._observation_label
        self.assertEqual(label({"track_id": "abc"}), "Non identifié")
        self.assertEqual(label({}), "Non identifié")
        self.assertEqual(label({"genus_is_na": True}), "Non identifiable")
        self.assertEqual(label({"identification_status": "unidentifiable"}), "Non identifiable")
        self.assertEqual(label({"species": "Naso unicornis"}), "Naso unicornis")


class RegistreModeleTest(unittest.TestCase):
    def test_roles_longueur_douteuse_et_note(self):
        confirmed = _epipolar_trace(590.0)
        confirmed.update(confirmed=True, confirmed_by="Kévine")
        model = RegistryListModel()
        model.set_rows([
            {"ann_id": "a", "measurement_mm": LEGACY_MM},
            {"ann_id": "b", "measurement_mm": PLAIN_MM},
            {"ann_id": "c", "measurement_mm": 590.0, "measurement_check": confirmed},
            {"ann_id": "d", "measurement_mm": None},
        ])
        roles = {bytes(v).decode(): k for k, v in model.roleNames().items()}
        doubtful = [model.data(model.index(i, 0), roles["lengthDoubtful"]) for i in range(4)]
        notes = [model.data(model.index(i, 0), roles["lengthNote"]) for i in range(4)]
        # Lot S : un seul état par mesure. Une longueur gardée malgré un
        # doute reste en alerte dans le registre, comme sur la fiche, dans le
        # Bilan et dans la liste des prises ; sa note dit qui l'a gardée.
        self.assertEqual(doubtful, [True, False, True, False])
        self.assertIn("hors de la plage plausible", notes[0])
        self.assertEqual(notes[1], "")
        self.assertIn("confirmé par Kévine", notes[2])
        self.assertEqual(notes[3], "")
        # Ligne remplacée : son doute est relu.
        model.update_row_by_ann_id("a", {"ann_id": "a", "measurement_mm": 180.0})
        self.assertFalse(model.data(model.index(0, 0), roles["lengthDoubtful"]))


# ── 1 b. De la base à la confirmation, sans écriture silencieuse ──────────
class LongueurDejaEnBaseTest(FingerprintBase):
    def setUp(self):
        super().setUp()
        import fish_annotate as fa

        fa.create_annotator("Mesureuse Test")
        self.sid, _takes = self._two_takes()
        self.ann = fa.add_observation(
            self.videos["L1"], 5, {"x1": 10.0, "y1": 8.0, "x2": 40.0, "y2": 30.0},
            source="manual", frame_ref="absolute", measurement_mm=LEGACY_MM)["ann_id"]
        self.data = self.ctrl.data()
        self.data._db_ok = True

    def _open(self):
        self.data.refreshRegistry()
        idx = self.data._registry_index_by_ann_id(self.ann)
        self.assertGreaterEqual(idx, 0)
        self.data.loadRegistryRow(idx)
        self._pump()
        return idx

    def _stored_trace(self) -> dict:
        import fish_annotate as fa

        rows = fa.list_observations(ann_id=self.ann, limit=1)
        return rows[0]["measurement_check"]

    def test_douteuse_partout_puis_gardee_par_un_geste(self):
        idx = self._open()
        self.assertTrue(self.data.selectedMeasureDoubt)
        self.assertIn("hors de la plage plausible", self.data.selectedMeasureDoubtReasons)
        self.assertEqual(self.data.selectedMeasureDoubtText, "", "pas encore confirmée")
        model = self.data._registry
        roles = {bytes(v).decode(): k for k, v in model.roleNames().items()}
        self.assertTrue(model.data(model.index(idx, 0), roles["lengthDoubtful"]))
        # Lire n'écrit rien.
        self.assertEqual(self._stored_trace(), {})

        self.assertTrue(self.data.keepSelectedMeasurement())
        for _ in range(100):
            self._pump()
            if self._stored_trace():
                break
        trace = self._stored_trace()
        self.assertTrue(trace["confirmed"])
        self.assertEqual(trace["confirmed_by"], "Mesureuse Test")
        self.assertTrue(trace["confirmed_on_review"])
        self.assertEqual(trace["reasons"][0]["code"], ms.CHECK_LENGTH)
        idx = self._open()
        self.assertAlmostEqual(model.row_at(idx)["measurement_mm"], LEGACY_MM, places=1)
        self.assertFalse(self.data.selectedMeasureDoubt)
        self.assertIn("malgré un doute, confirmé par Mesureuse Test",
                      self.data.selectedMeasureDoubtText)
        # Lot S : gardée, elle reste en couleur d'alerte (un seul état).
        self.assertTrue(model.data(model.index(idx, 0), roles["lengthDoubtful"]))
        self.assertIn("confirmé par Mesureuse Test",
                      model.data(model.index(idx, 0), roles["lengthNote"]))
        # Plus rien à garder.
        self.assertFalse(self.data.keepSelectedMeasurement())


# ── 1 c, 2, 3. À l'écran ──────────────────────────────────────────────────
FICHE_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 420; height: 1100
    FishWorkflowPanel { objectName: "fiche"; anchors.fill: parent; docked: true }
}
"""

REGISTRY_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 1200; height: 420; color: Theme.bg
    CompactRegistryPanel { anchors.fill: parent; dense: true }
}
"""


class FicheEtRegistreTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    _raw_window = dock.MeasureDockLayoutTest._raw_window
    _eval = dock.MeasureDockLayoutTest._eval

    def setUp(self):
        self.controller.currentPage = 4
        self.warnings.clear()
        self.data = self.controller.data()
        self.fish = self.controller.fish()
        self.data.clearSelection()

    def tearDown(self):
        self.data.clearSelection()
        self.fish._set_grazing_workflow("idle", "")
        self.fish.refreshTrackingAvailability()
        self.app.processEvents()

    def _saved_fish(self, mm, check=None):
        """Un poisson enregistré, ouvert dans la fiche, lu depuis la base."""
        import json

        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.models import MediaAsset, SpatialAnnotation
        from src.annodb.projects import get_or_create_project

        media_id = "media-fin-" + uuid.uuid4().hex[:8]
        ann_id = "fish-" + uuid.uuid4().hex[:8]
        geometry = {"x1": 800, "y1": 400, "x2": 1000, "y2": 520, "units": "px"}
        if check:
            geometry["measurement_check"] = check
        fa._ensure_db()
        with session_scope() as session:
            project = get_or_create_project(session, fa.REGISTRY_PROJECT)
            session.flush()
            session.add(MediaAsset(id=media_id, project_id=project.id, media_type="video",
                                   rel_path=f"{media_id}.mp4", width=1920, height=1080,
                                   fps=30.0, frame_count=9000))
            session.flush()
            session.add(SpatialAnnotation(
                id=ann_id, media_id=media_id, frame_index=100, frame_ref="absolute",
                geom_type="bbox", source="manual", measurement_mm=mm,
                geometry_json=json.dumps(geometry),
            ))
        self.data._media_id = media_id
        self.data.mediaIdChanged.emit()
        self.data.refreshRegistry()
        row = self.data._registry_index_by_ann_id(ann_id)
        self.data.loadRegistryRow(row)
        self.app.processEvents()
        return ann_id

    # ── 1. Fiche ─────────────────────────────────────────────────────────
    def test_fiche_longueur_d_avant_les_controles_en_alerte(self):
        self._saved_fish(LEGACY_MM)
        window = self._raw_window(FICHE_QML)
        QTest.qWait(450)
        block = _named(window, "measureDoubtBlock")
        self.assertEqual(len(block), 1, "même bloc d'alerte que pendant la mesure")
        text = _named(window, "measureDoubtText")[0].property("text")
        self.assertIn("92 926 mm hors de la plage plausible", _plain(text))
        retake = _named(window, "retakeStoredMeasureButton")[0]
        # Lot S : un seul mot pour ce geste, « Mesurer à nouveau ».
        self.assertEqual(retake.property("text"), "Mesurer à nouveau")
        self.assertFalse(_named(window, "measureSelectedBoxButton"),
                         "un seul « Mesurer à nouveau » à l'écran")
        keep = _named(window, "keepStoredMeasureButton")[0]
        self.assertEqual(keep.property("text"), "Garder cette longueur")
        self.assertTrue(keep.property("actionable"))
        value = _named(window, "draftMeasurementValue")[0]
        self.assertEqual(QColor(value.property("color")), QColor(self._eval(window, "Theme.warn")))
        # Lot S : ni « Enregistrée » ni coche verte à côté d'un doute. Lot U :
        # la note sous la longueur est retirée ; le bloc d'alerte dit le doute.
        self.assertEqual(_named(window, "lengthNote", visible=False), [])
        self.assertEqual(_named(window, "savedMeasureLine", visible=False), [])
        self.assertIn("douteuse", _named(window, "measureDoubtTitle")[0].property("text").lower())
        self.assertFalse(_named(window, "savedMeasureDoubtNote"))
        # « Garder cette longueur » : le geste passe par la confirmation.
        with patch.object(self.data, "keepSelectedMeasurement", return_value=True) as kept:
            pos = keep.mapToScene(QPointF(keep.width() / 2, keep.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(80)
        self.assertEqual(kept.call_count, 1)
        window.close()

    def test_fiche_longueur_plausible_sans_alerte(self):
        self._saved_fish(PLAIN_MM)
        window = self._raw_window(FICHE_QML)
        QTest.qWait(450)
        self.assertFalse(_named(window, "measureDoubtBlock"))
        self.assertFalse(_named(window, "keepStoredMeasureButton"))
        window.close()

    def test_fiche_doute_confirme_trace_sans_alerte(self):
        trace = _epipolar_trace(590.0)
        trace.update(confirmed=True, confirmed_by="Kévine")
        self._saved_fish(590.0, trace)
        window = self._raw_window(FICHE_QML)
        QTest.qWait(450)
        self.assertFalse(_named(window, "measureDoubtBlock"))
        note = _named(window, "savedMeasureDoubtNote")
        self.assertEqual(len(note), 1)
        self.assertIn("confirmé par Kévine", note[0].property("text"))
        window.close()

    # ── 1. Registre ──────────────────────────────────────────────────────
    def test_registre_colonne_longueur_en_alerte_avec_sa_raison(self):
        confirmed = _epipolar_trace(590.0)
        confirmed.update(confirmed=True, confirmed_by="Kévine")
        self.data._registry.set_rows([
            {"ann_id": "r-legacy", "frame_index_abs": 100, "measurement_mm": LEGACY_MM,
             "species": "Chromis atripectoralis", "event_tally": []},
            {"ann_id": "r-plain", "frame_index_abs": 200, "measurement_mm": PLAIN_MM,
             "species": "Chromis atripectoralis", "event_tally": []},
            {"ann_id": "r-kept", "frame_index_abs": 300, "measurement_mm": 590.0,
             "measurement_check": confirmed, "species": "Naso unicornis",
             "event_tally": []},
        ])
        self.data.registryChanged.emit()
        window = self._raw_window(REGISTRY_QML)
        QTest.qWait(500)
        warn = QColor(self._eval(window, "Theme.warn"))
        text = QColor(self._eval(window, "Theme.text"))
        cells = {_plain(c.property("text")): QColor(c.property("color"))
                 for c in _named(window, "denseRegistryLength")}
        self.assertEqual(cells["92 926,3 mm"], warn)
        self.assertEqual(cells["151,0 mm"], text)
        self.assertEqual(cells["590,0 mm"], warn, "gardée malgré un doute : reste en alerte (lot S)")
        rows = {r.property("annId"): r for r in _named(window, "denseRegistryRow")}
        legacy = rows["r-legacy"]
        self.assertIn("hors de la plage plausible", legacy.property("lengthNote"))
        self.assertIn("confirmé par Kévine", rows["r-kept"].property("lengthNote"))
        # Infobulle sur la colonne Longueur : la raison, seule.
        length_cell = [c for c in _tree(legacy) if c.objectName() == "denseRegistryLength"][0]
        mouse = [it for it in _tree(legacy) if it.metaObject().indexOfProperty("overLength") >= 0][0]
        centre = length_cell.mapToItem(mouse, QPointF(length_cell.width() / 2,
                                                      length_cell.height() / 2))
        QTest.mouseMove(window, mouse.mapToScene(centre).toPoint())
        QTest.qWait(50)
        self.assertTrue(mouse.property("overLength"))
        self.assertTrue(mouse.property("tip").startswith("Longueur douteuse :"))
        window.close()

    # ── 2. Mots de l'application ─────────────────────────────────────────
    def test_fiche_dit_non_identifie_et_non_identifiable(self):
        self._saved_fish(PLAIN_MM)
        window = self._raw_window(FICHE_QML)
        QTest.qWait(300)
        panel = _named(window, "fiche")[0]
        # Lot U : le nom n'est plus un titre ; il se lit dans le champ Espèce.
        # Non identifié : le champ reste vide, à remplir (rien n'est inventé).
        self.assertEqual(self._eval(window, "Theme.unidentifiedLabel"), "Non identifié")
        self.assertEqual(panel.property("fieldDisplay"), "")
        field = _named(window, "taxonSearchInput")[0]
        self.assertEqual(field.property("text"), "")
        self.assertEqual(field.property("placeholderText"), "Espèce, genre ou famille")
        # Un rang NA (choix de l'observateur), aucun taxon : non identifiable,
        # même règle que le registre et les exports (identification_state).
        self.data.editFamily = self.data.naLabel
        QTest.qWait(50)
        self.assertEqual(panel.property("fieldDisplay"), "Non identifiable")
        self.assertEqual(field.property("text"), "Non identifiable")
        texts = [str(t.property("text")) for t in _tree(window)
                 if t.isVisible() and t.metaObject().indexOfProperty("text") >= 0]
        self.assertFalse([t for t in texts if "Poisson non identifi" in t], texts)
        window.close()

    # ── 3. Suivi possible ou non, su avant « Fin » ───────────────────────
    def test_suivi_indisponible_su_avant_fin_en_mots_de_terrain(self):
        self._saved_fish(PLAIN_MM)
        with patch("fish_track.is_available", return_value=False):
            self.fish.refreshTrackingAvailability()
        self.assertFalse(self.fish.trackingAvailable)
        self.assertEqual(self.fish.trackingUnavailableReason, self.fish.TRACKING_NO_MODEL_REASON)
        window = self._raw_window(FICHE_QML)
        QTest.qWait(300)
        # Aucun échec encore : la raison est déjà sous « Suivre ».
        self.assertEqual(self.fish.grazingWorkflowState, "idle")
        follow = _named(window, "gestureFollow")[0]
        detail = [t for t in _tree(follow) if t.objectName() == "followAlert" and t.isVisible()]
        self.assertEqual(len(detail), 1)
        # Lot U : la cause, rien d'autre.
        self.assertEqual(detail[0].property("text"),
                         "Suivi indisponible : aucun modèle de détection YOLO installé.")
        # Lot U (S7) : la puce borne quand même la durée, elle n'est pas
        # grisée ; jamais « Tracking » à l'écran.
        chips = [t for t in _tree(follow) if t.objectName().startswith("followChip_") and t.isVisible()]
        self.assertTrue(chips)
        self.assertTrue(all(chip.property("actionable") for chip in chips))
        texts = [str(t.property("text")) for t in _tree(window)
                 if t.isVisible() and t.metaObject().indexOfProperty("text") >= 0]
        self.assertFalse([t for t in texts if "Tracking" in t], texts)
        # L'échec au moment de « Fin » dit la même chose.
        self.assertEqual(self.fish.tracking_unavailable_message(),
                         "Suivi indisponible : aucun modèle de détection YOLO installé.")
        window.close()

    def test_suivi_possible_ne_dit_rien(self):
        self._saved_fish(PLAIN_MM)
        with patch("fish_track.is_available", return_value=True):
            self.fish.refreshTrackingAvailability()
        self.assertTrue(self.fish.trackingAvailable)
        self.assertEqual(self.fish.trackingUnavailableReason, "")
        window = self._raw_window(FICHE_QML)
        QTest.qWait(300)
        follow = _named(window, "gestureFollow")[0]
        # Lot R : suivi possible, plus de phrase sous « Suivre le poisson ».
        detail = [t for t in _tree(follow) if t.objectName() == "gestureDetail" and t.isVisible()]
        self.assertEqual(detail, [])
        window.close()


if __name__ == "__main__":
    unittest.main()
