"""Lot R : retraits (12/12/2026).

Le lot ne fait que retirer, renommer ou déplacer ; chaque fonction garde un
chemin, un seul. Ces invariants gardent :

1. Barre du haut : plus de coche sur les onglets ; les pastilles gardent la leur.
3. Mesure : plus de bulle « n observations » ni « Base de nouveau disponible »
   sur l'image ; dans une liste, la valeur choisie porte une coche.
4. Pastilles « IA de ce poste » : dans le rail de Mesure seulement.
6. Sessions : les gestes d'une calibration dans son menu « … », la même ligne
   pour toutes, sans les textes retirés ; filtres cachés sous deux sessions ;
   l'état de la session dit par son seul badge.
8. Bilan : le clic sur la ligne ouvre le poisson, plus de tuile en double,
   chaque poisson porte le numéro du registre ; « Annuler » de l'apprentissage
   Fishial y reste (les vidéos de la session peuvent ne pas s'ouvrir), présent
   seulement quand la session a appris des images.
9. Fiche et guide de Mesure : plus de phrase sous les gestes ni sous les
   étapes ; l'état vide dit une fois ; le numéro du registre sur l'image.

Restes de la relecture du lot G : le remède suit l'ordre (« Synchroniser »
avant « Calibrer », rien sur une calibration « Calibrée »), le sélecteur ne
compte que les calibrations calculées, la calibration par défaut s'applique à
l'ouverture d'une prise après les contrôles d'occupation, et une même valeur
s'écrit de la même façon partout.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_barre_haut_place as bar  # noqa: E402
import test_measure_dock_layout as dock  # noqa: E402
import test_video_layout_qml as vl  # noqa: E402
from test_lot_g import LotGBase  # noqa: E402
from interface import test_bilan_longueurs_douteuses_qml as bilan  # noqa: E402
from interface.test_session_list import RealPageCase  # noqa: E402
from interface import test_sessions_ui_qml as sui  # noqa: E402

from src.controllers import data_controller as dc  # noqa: E402
from src.controllers import session_controller as session_module  # noqa: E402
from src.util import session_rules  # noqa: E402
from src.util.calib_package_io import calibration_error_text  # noqa: E402
from src.util.wording import RMSE_DIGITS  # noqa: E402

QML = APP_ROOT / "qml"
CALIBRATION_GESTURES = ("Refaire la synchro", "Refaire la calibration", "Ajouter une calibration")
RETIRED_SESSION_TEXTS = ("par défaut", "aussi mesurées", "Aucune prise ne la suit encore",
                         "vidéos de la mire", "prises mesurées", "sur 5 mesurées")


def _named(window, name, visible=True):
    return [i for i in vl.tree(window) if i.objectName() == name and (not visible or i.isVisible())]


def _under(item):
    stack, out = [item], []
    while stack:
        current = stack.pop()
        out.append(current)
        stack.extend(current.childItems())
    return out


def _texts(item):
    return [str(i.property("text")) for i in _under(item)
            if i.isVisible() and i.inherits("QQuickText") and i.property("text")]


def _glyphs(item):
    """Noms des icônes visibles sous un élément (`SessionBar.Glyph`)."""
    return [str(i.parentItem().property("name")) for i in _under(item)
            if i.objectName() == "glyphShape" and i.isVisible()]


def _ancestors(item):
    names = []
    while item is not None:
        names.append(item.objectName())
        item = item.parentItem()
    return names


def _read(*parts):
    return QML.joinpath(*parts).read_text(encoding="utf-8")


# ── 1 : barre du haut ────────────────────────────────────────────────────────

class BarreDuHautRTest(bar.TopBarRoomTest):
    def test_onglets_sans_coche_les_pastilles_gardent_la_leur(self):
        with patch("src.util.paths.sync_exists", return_value=True), \
                patch("src.util.paths.calibration_exists", return_value=True):
            self.controller.projectStateChanged.emit()
            window = self.main_window(bar.PAGES["Mesure"], 1366, 768)
            tabs = _named(window, "mainTab")
            self.assertEqual(len(tabs), 5)
            self.assertTrue(self.controller.syncOk and self.controller.calibOk, "étapes faites")
            for tab in tabs:
                self.assertEqual(_glyphs(tab), [], f"onglet {tab.property('text')} sans coche")
            chips = _named(window, "sessionChip")
            self.assertTrue(chips)
            self.assertIn("check", [g for chip in chips for g in _glyphs(chip)],
                          "les pastilles des prises faites gardent leur coche")
            window.close()
        self.controller.projectStateChanged.emit()


# ── 3, 4 et 9 : Mesure ───────────────────────────────────────────────────────

class MesureRTest(dock.MeasureDockLayoutTest):
    def _saved_fish(self):
        data = self.controller.data()
        self.controller.currentPage = 4
        data._registry.set_rows([
            {"ann_id": "r2", "created_at": "2026-12-02T10:00:00", "species": "Chromis viridis"},
            {"ann_id": "r1", "created_at": "2026-12-01T10:00:00", "measurement_mm": 209.5,
             "species": "Acanthurus chirurgus"},
        ])
        data.registryChanged.emit()
        saved = (data._selected_ann_id, data._edit_species, data._edit_measurement_mm)
        signals = (data.selectedAnnIdChanged, data.editSpeciesChanged, data.editMeasurementMmChanged)
        data._selected_ann_id = "r1"
        data._edit_species = "Acanthurus chirurgus"
        data._edit_measurement_mm = 209.5
        for signal in signals:
            signal.emit()

        def restore():
            data._selected_ann_id, data._edit_species, data._edit_measurement_mm = saved
            for signal in signals:
                signal.emit()
            data._registry.set_rows([])
            data.registryChanged.emit()

        self.addCleanup(restore)
        return data

    # 3
    def test_plus_de_bulle_de_comptage_ni_de_base_disponible(self):
        data, fish = self.controller.data(), self.controller.fish()
        saved = (data._status, fish._status)
        self.addCleanup(lambda: (data._set_status(saved[0]), fish._set_status(saved[1])))
        window = self._window(1366, 768)
        self._reset_state(window)
        chip = window.findChild(dock.QQuickItem, "measureStatusChip")
        # Le registre relu ne dit plus son compte sur l'image.
        data._set_status("ancien message")
        data.refreshRegistry()
        self.assertEqual(data.statusText, "")
        # Base occupée : dit ; de nouveau libre : au journal seulement.
        data._set_db_busy(True)
        QTest.qWait(50)
        self.assertEqual(data.statusText, dc.DB_BUSY_TEXT)
        self.assertTrue(chip.isVisible(), "« base occupée » reste dit")
        data._set_db_busy(False)
        QTest.qWait(50)
        self.assertEqual(data.statusText, "")
        self.assertEqual(data._logs._lines[-1], dc.DB_FREE_TEXT, "dit au journal")
        # Rien à dire : aucune bulle, même si la détection a parlé avant.
        fish._set_status("14 poisson(s) detecte(s)")
        QTest.qWait(50)
        self.assertFalse(chip.isVisible(), "aucune bulle posée sur l'image au repos")
        window.close()

    # 3
    def test_la_valeur_choisie_d_une_liste_porte_une_coche(self):
        self.assertIn("AppComboBox {\n                                id: calibrationCombo",
                      _read("pages", "MeasurePage.qml").replace("\r\n", "\n"),
                      "le sélecteur « Calibration » est une liste de l'application")
        window = self._raw_window("""
            import QtQuick
            import QtQuick.Window
            import AquaMeasure
            Window { width: 400; height: 300
                AppComboBox { objectName: "combo"; width: 220
                    model: ["Calibration 1", "Calibration 2"]; currentIndex: 1
                    Component.onCompleted: popup.open() }
            }
        """)
        QTest.qWait(250)
        checks = [i for i in vl.tree(window) if i.objectName() == "comboItemCheck" and i.isVisible()]
        self.assertEqual(len(checks), 1, "une seule coche, sur la valeur choisie")
        self.assertEqual(str(checks[0].parentItem().property("text")), "Calibration 2")
        window.close()

    # 4
    def test_pastilles_ia_dans_le_rail_de_mesure_seulement(self):
        data = self._saved_fish()
        for width, height in ((1366, 768), (2560, 1440)):
            window = self._window(width, height)
            self._reset_state(window)
            # Lot U : plus d'état de l'IA dans chaque fiche de poisson.
            self.assertEqual(_named(window, "aiStatusLine") + _named(window, "ficheAiLine", visible=False), [],
                             f"{width} : rien sous un poisson ouvert")
            # Rien de choisi : l'IA du poste, une seule fois, dans le rail.
            data._selected_ann_id = ""
            data.selectedAnnIdChanged.emit()
            QTest.qWait(200)
            lines = _named(window, "aiStatusLine")
            self.assertEqual(len(lines), 1, f"{width} : l'IA du poste une seule fois")
            self.assertIn("fishWorkflowPanel", _ancestors(lines[0]), "dans le rail de la fiche")
            self.assertEqual(_named(window, "measureAiLine", visible=False), [],
                             "plus de pastilles dans la barre de lecture")
            data._selected_ann_id = "r1"
            data.selectedAnnIdChanged.emit()
            window.close()
        for name, count in (("pages/MeasurePage.qml", 0), ("components/SessionReport.qml", 0),
                            ("components/FishWorkflowPanel.qml", 1)):
            self.assertEqual(_read(*name.split("/")).count("AiStatusLine {"), count, name)

    # 9
    def test_gestes_sans_phrase_et_guide_en_trois_titres(self):
        data = self._saved_fish()
        window = self._window(1366, 768)
        self._reset_state(window)
        self.assertEqual(len(_named(window, "gestureInstant")), 1)
        self.assertEqual([str(i.property("text")) for i in _named(window, "gestureDetail")], [],
                         "plus de phrase sous « Marquer un instant », « une durée », « Suivre »")
        window.close()
        # Sans poisson ouvert : le guide, trois titres et rien d'autre.
        data._selected_ann_id = ""
        data.selectedAnnIdChanged.emit()
        fiche = _read("components", "FishWorkflowPanel.qml")
        guide = fiche[fiche.index('objectName: "fishGuideSteps"'):]
        guide = guide[:guide.index("Rectangle {")]
        self.assertEqual(guide.count("GuideStep {"), 3)
        self.assertEqual(guide.count("qsTr("), 3, "trois titres, sans phrase")
        self.assertNotIn("property string detail", fiche)
        # L'état vide se dit une seule fois (l'image ou le registre le dit).
        for retired in ("Aucune vidéo ouverte", "Choisissez une prise dans la barre du haut",
                        "Aucun poisson mesuré sur cette prise"):
            self.assertNotIn(retired, fiche)

    # 9
    def test_l_etiquette_sur_l_image_porte_le_numero_du_registre(self):
        data = self._saved_fish()
        registry = data._registry
        self.assertEqual((registry.number_of("r1"), registry.number_of("r2")), (1, 2))
        # Lot U : le numéro est posé par l'image devant le nom du poisson
        # ouvert (« 2 · Chromis viridis »). Le contrôleur donne le nom seul :
        # donner aussi le numéro l'écrivait deux fois (« 2 · 2 »).
        self.assertEqual(data._box_label({"ann_id": "r2", "species": "Chromis viridis"}), "Chromis viridis")
        self.assertEqual(data._box_label({"ann_id": "", "species": "Chromis viridis"}), "Chromis viridis")
        source = Path(dc.__file__).read_text(encoding="utf-8")
        call = source[source.index("self._fish.focusAnnotationBox("):]
        self.assertIn("self._box_label(data)", call[:200], "c'est ce nom que reçoit le cadre")
        canvas = (APP_ROOT / "qml" / "components" / "VideoOverlayCanvas.qml").read_text(encoding="utf-8")
        self.assertIn("const focusNumber = root.numberOf(fb.annId)", canvas)
        self.assertIn('focusNumber + (focusName.length > 0 ? " · " + focusName : "")', canvas)


# ── 6 : Sessions, Préparation ────────────────────────────────────────────────

class CalibrationsDeLaSessionRTest(sui.SessionsUiQmlTest):
    def _two(self):
        """Une calibration de plus, calculée mais dont la mire n'est pas synchronisée."""
        self.sessions._details["s-recif"]["extraCalibrations"] = [{
            "number": 2, "label": "Calibration 2", "isDefault": False, "hasVideos": True,
            "synced": False, "calibrated": True, "rmseText": "erreur de calibration 0,93 px",
            "removable": True, "takeCount": 0, "takeLabels": []}]
        self.sessions.selectedChanged.emit()

    def _shown(self, window):
        return [t for t in _texts(window.contentItem())]

    def test_gestes_dans_le_menu_de_la_calibration(self):
        window = self.page()
        shown = self._shown(window)
        for gesture in CALIBRATION_GESTURES:
            self.assertNotIn(gesture, shown, "plus de lien sous la calibration")
        more = self.one(window, "calibrationMoreButton")
        self.click(window, more)
        QTest.qWait(250)
        self.assertTrue(window.findChild(QObject, "calibrationMenu").property("opened"))
        rows = sui.visible_items(window, lambda i: i.objectName() in
                             ("calibrationMenuSync", "calibrationMenuCalibrate", "addCalibrationLink"))
        self.assertEqual([str(r.property("text")) for r in rows], list(CALIBRATION_GESTURES))
        # Chaque geste garde son chemin : « Refaire la synchro » ouvre la
        # Synchronisation sur la mire de cette calibration.
        self.click(window, rows[0])
        QTest.qWait(150)
        self.assertEqual(self.app_ctx.currentPage, 2)
        self.assertFalse(window.findChild(QObject, "calibrationMenu").property("opened"))
        self.assertEqual(self.warnings, [])

    def test_la_meme_ligne_pour_toutes_sans_les_textes_retires(self):
        self._two()
        window = self.page()
        rows = sui.visible_items(window, lambda i: i.objectName() == "calibrationRow")
        self.assertEqual(len(rows), 2, "la 1 et la 2 sur la même forme de ligne")
        self.assertEqual(round(rows[0].width()), round(rows[1].width()))
        self.assertEqual(rows[0].x(), rows[1].x())
        for row in rows:
            names = {i.objectName() for i in _under(row) if i.isVisible()}
            self.assertLessEqual({"calibrationRowName", "calibrationRowStatus", "calibrationMoreButton"}, names)
        self.assertEqual(sui.visible_items(window, lambda i: i.objectName() in
                                       ("calibrationFilled", "defaultCalibrationLabel", "calibFolderText")), [])
        shown = " | ".join(self._shown(window))
        for retired in RETIRED_SESSION_TEXTS:
            self.assertNotIn(retired, shown)
        # Reste de la relecture : « Calibrée » ne propose pas « Synchroniser ».
        second = rows[1]
        self.assertTrue(_texts(next(i for i in _under(second) if i.objectName() == "calibrationRowStatus"))[0]
                        .startswith("Calibrée"))
        action = next(i for i in _under(second) if i.objectName() == "calibrationRowAction")
        self.assertFalse(action.isVisible(), "une calibration « Calibrée » n'a pas de geste à faire")
        self.assertNotIn("Synchroniser", _texts(second))
        self.assertEqual(self.warnings, [])

    def test_l_etat_de_la_session_se_dit_une_seule_fois(self):
        window = self.page()
        cards = sui.visible_items(window, lambda i: i.objectName() == "sessionCard")
        self.assertTrue(cards)
        for card in cards:
            self.assertFalse([t for t in _texts(card) if "prise" in t], _texts(card))
        page = _read("pages", "SessionsPage.qml")
        for retired in ("function takeCounter", "measuredTakes", "sur %2 mesurées"):
            self.assertNotIn(retired, page)


class FiltresDeLaListeRTest(RealPageCase):
    def test_filtres_caches_sous_deux_sessions(self):
        self.create("Sortie A", "Nosy Ve", "2026-11-25")
        window = self.page(1366, 768)
        self.sessions.refresh()
        QTest.qWait(250)
        self.assertEqual(self.visible(window, "sessionFilters"), [], "une session : rien à filtrer")
        self.assertEqual(len(self.visible(window, "sessionSearchField")), 1)
        self.create("Sortie B", "Ifaty", "2026-11-26")
        self.sessions.refresh()
        QTest.qWait(250)
        self.assertEqual(len(self.visible(window, "sessionFilters")), 1, "deux sessions : les filtres")
        # Une date s'écrit jj/mm/aaaa.
        cards = " | ".join(t for card in self.visible(window, "sessionCard") for t in _texts(card))
        self.assertIn("25/11/2026", cards)
        self.assertIn("26/11/2026", cards)


# ── 8 et 4 : Bilan ───────────────────────────────────────────────────────────

class BilanRTest(unittest.TestCase):
    """Même session que `test_bilan_longueurs_douteuses_qml` : trois poissons."""

    _seed = classmethod(bilan.BilanLongueursDouteusesQmlTest._seed.__func__)
    _window = bilan.BilanLongueursDouteusesQmlTest._window
    _items = bilan.BilanLongueursDouteusesQmlTest._items

    # Ordre d'enregistrement, différent de l'ordre des images : le premier
    # poisson de la vidéo a été enregistré en dernier.
    RECORDED = (3, 1, 2)

    @classmethod
    def setUpClass(cls):
        from datetime import datetime

        from src.annodb.connection import session_scope
        from src.annodb.models import SpatialAnnotation

        bilan.BilanLongueursDouteusesQmlTest.setUpClass.__func__(cls)
        with session_scope() as db:
            for ann_id, rank in zip(cls.ann, cls.RECORDED):
                db.get(SpatialAnnotation, ann_id).created_at = datetime(2026, 11, 29, 10, rank)

    @classmethod
    def tearDownClass(cls):
        bilan.BilanLongueursDouteusesQmlTest.tearDownClass.__func__(cls)

    def setUp(self):
        sessions = self.controller.sessions()
        sessions.refresh()
        for row in range(20):
            sessions.selectSession(row)
            if sessions.selectedId == self.session_id:
                break
        self.assertEqual(sessions.selectedId, self.session_id)
        sessions.refreshReport()
        self.assertTrue(sessions.waitReport(20))
        self.window = self._window(
            "Flickable { anchors.fill: parent; contentHeight: r.implicitHeight\n"
            "  SessionReport { id: r; objectName: 'r'; width: parent.width; report: Sessions.report\n"
            "    property string opened: ''; onOpenFish: function(annId) { opened = annId } } }",
            1440, 1800)
        self.report = self.window.findChild(QObject, "r")

    def test_le_clic_sur_la_ligne_ouvre_le_poisson(self):
        self.assertEqual(self._items("openFishButton"), [], "plus de « Ouvrir dans la vidéo » par ligne")
        self.assertNotIn("Ouvrir dans la vidéo", _texts(self.window.contentItem()))
        rows = self._items("fishRow")
        self.assertEqual(len(rows), 3)
        target = rows[1]
        pos = target.mapToScene(QPointF(target.width() / 2, target.height() / 2)).toPoint()
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(100)
        self.assertEqual(self.report.property("opened"), str(target.property("modelData")["ann_id"]))

    def test_plus_de_compteur_en_double_ni_de_pastilles_ia(self):
        tiles = [t.objectName() for t in self._items("reportTiles")[0].childItems() if t.isVisible()]
        self.assertEqual(tiles, ["tileFish", "tileSpecies", "tileMedian", "tileEvents"])
        shown = " | ".join(_texts(self.window.contentItem()))
        for retired in ("mesurés", "prises mesurées", "IA de ce poste", "Appris dans cette session"):
            self.assertNotIn(retired, shown)
        for name in ("reportAiRow", "reportAiLine", "aiStatusLine", "aiDetectorPill", "aiSpeciesPill",
                     "aiLibraryPill", "reportLearningUndo"):
            self.assertIsNone(self.window.findChild(QObject, name), name)

    def _learn(self, ann_id):
        """Une image apprise dans la session : la référence et son journal."""
        import uuid

        from src.annodb.connection import session_scope
        from src.annodb.fishial_learning import record
        from src.annodb.models import SpatialAnnotation, TaxonReferenceEmbedding

        with session_scope() as db:
            ann = db.get(SpatialAnnotation, ann_id)
            ref_id = str(uuid.uuid4())
            db.add(TaxonReferenceEmbedding(
                id=ref_id, taxon_node_id=ann.taxon_node_id, spatial_annotation_id=ann.id,
                media_id=ann.media_id, frame_index=ann.frame_index,
                embedding=b"\x00" * 16, source="validated"))
            db.flush()
            record(db, reference_id=ref_id, annotation_id=ann.id, taxon_id=ann.taxon_node_id,
                   capture_session_id=self.session_id, media_id=ann.media_id)
        return ref_id

    def _reference(self, ref_id):
        from src.annodb.connection import session_scope
        from src.annodb.models import TaxonReferenceEmbedding

        with session_scope() as db:
            return db.get(TaxonReferenceEmbedding, ref_id)

    def _reload(self):
        sessions = self.controller.sessions()
        sessions.refreshReport()
        self.assertTrue(sessions.waitReport(20))
        QTest.qWait(150)
        return sessions

    def test_annuler_l_apprentissage_reste_au_bilan(self):
        # Les vidéos de cette session ne s'ouvrent pas (`absent/g.avi`) : le
        # rail de Mesure n'existe pas, le Bilan est le seul chemin.
        sessions = self.controller.sessions()
        self.assertEqual(sessions.report["learning"]["images"], 0)
        self.assertIsNone(self.window.findChild(QObject, "reportLearningUndo"), "rien appris : pas de lien")

        ref_id = self._learn(self.ann[0])
        self.addCleanup(sessions.undoSessionLearning)
        self._reload()
        self.assertEqual(sessions.report["learning"]["images"], 1)
        undo = self._items("reportLearningUndo")
        self.assertEqual(len(undo), 1, "un seul lien « Annuler »")
        undo = undo[0]
        self.assertEqual(undo.property("text"), "Annuler")
        row = self._items("reportLearningRow")[0]
        self.assertIn("reportLearningRow", _ancestors(undo))
        learn = self._items("reportLearnButton")[0]
        self.assertIn(learn, _under(row), "à côté de « Apprendre de cette session »")
        # Lot F : « Annuler » dit ce qu'il défait, par la phrase de Mesure
        # (« Appris dans cette session : 1 image pour 1 espèce ») ; aucun
        # autre texte d'explication.
        phrase = sessions.report["learning"]["text"]
        self.assertTrue(phrase.startswith("Appris dans cette session"), phrase)
        self.assertEqual(sorted(_texts(row)), sorted(["Fishial", phrase, learn.property("text"), "Annuler"]),
                         "aucun texte d'explication")

        pos = undo.mapToScene(QPointF(undo.width() / 2, undo.height() / 2)).toPoint()
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, pos)
        self.assertTrue(sessions.waitReport(20))
        QTest.qWait(150)
        # Le clic a bien passé par `Sessions.undoSessionLearning` : la
        # référence a quitté la bibliothèque, le contrôleur le dit.
        self.assertIsNone(self._reference(ref_id))
        self.assertEqual(sessions.statusText, session_module.LEARN_UNDONE_TEXT.format(
            count=1, plural="", name=sessions.selectedName))
        self.assertEqual(sessions.report["learning"]["images"], 0)
        self.assertIsNone(self.window.findChild(QObject, "reportLearningUndo"), "plus rien d'appris : plus de lien")

    def test_chaque_poisson_porte_le_numero_du_registre(self):
        import fish_annotate as fa

        from src.annodb import session_summary
        from src.models import registry_list_model
        from src.models.registry_list_model import RegistryListModel

        # Une seule règle : le registre lit celle du bilan.
        self.assertIs(registry_list_model.registration_numbers, session_summary.registration_numbers)
        registry = RegistryListModel()
        registry.set_rows(fa.list_observations(capture_session_id=self.session_id))
        expected = {ann: registry.number_of(ann) for ann in self.ann}
        self.assertEqual([expected[ann] for ann in self.ann], list(self.RECORDED))
        shown = {str(row.property("modelData")["ann_id"]):
                 next(i for i in _under(row) if i.objectName() == "fishNumber").property("text")
                 for row in self._items("fishRow")}
        self.assertEqual(shown, {ann: str(number) for ann, number in expected.items()})

    def test_une_longueur_s_ecrit_au_dixieme_comme_dans_mesure(self):
        lengths = sorted(str(i.property("text")).replace("\u202f", "").replace("\u00a0", "").replace(" ", "")
                         for i in self._items("fishLength"))
        self.assertEqual(lengths, ["554,1mm", "590,3mm", "92926,3mm"])


# ── Restes de la relecture du lot G ──────────────────────────────────────────

class RemedeDansL_OrdreTest(unittest.TestCase):
    def test_synchroniser_avant_calibrer(self):
        take = dict(measures=0, synced=True, calibrated=False)
        rule = session_rules.take_rule(**take, mire_videos=False)
        self.assertEqual(rule["remedy"], session_rules.REMEDY_IMPORT_MIRE)
        rule = session_rules.take_rule(**take, mire_videos=True, mire_synced=False)
        self.assertEqual(rule["remedy"]["label"], session_rules.REMEDY_SYNC["label"])
        # Ce n'est pas la prise qu'on synchronise, c'est la mire.
        self.assertNotEqual(rule["remedy"]["kind"], session_rules.REMEDY_SYNC["kind"])
        self.assertEqual(rule["cause"], session_rules.CAUSE_NO_CALIBRATION)
        rule = session_rules.take_rule(**take, mire_videos=True, mire_synced=True)
        self.assertEqual(rule["remedy"], session_rules.REMEDY_CALIBRATE)
        # La prise elle-même d'abord.
        rule = session_rules.take_rule(measures=0, synced=False, calibrated=False, mire_synced=False)
        self.assertEqual(rule["remedy"], session_rules.REMEDY_SYNC)

    def test_une_calibration_calibree_ne_propose_rien(self):
        for synced in (True, False):
            rule = session_rules.calibration_rule(True, True, synced, "erreur de calibration 0,93 px")
            self.assertEqual(rule["remedy"], session_rules.NO_REMEDY, f"synchronisée={synced}")
        self.assertEqual(session_rules.calibration_rule(False, True, False)["remedy"], session_rules.REMEDY_SYNC)
        self.assertEqual(session_rules.calibration_rule(False, True, True)["remedy"],
                         session_rules.REMEDY_CALIBRATE)

    def test_l_erreur_de_calibration_au_meme_arrondi_partout(self):
        self.assertEqual(RMSE_DIGITS, 2)
        self.assertEqual(session_module.format_rmse(0.9289), "erreur de calibration 0,93 px")
        self.assertEqual(calibration_error_text(0.9289), "Erreur de calibration : 0,93 px")
        from src.controllers.calibration_controller import CalibrationController
        from src.controllers.settings_controller import SettingsController

        self.assertEqual(CalibrationController(SettingsController()).rmseText(0.9289), "0,93")
        for name in ("components/RmseQualityRow.qml", "components/CalibResultsPanel.qml"):
            source = _read(*name.split("/"))
            self.assertIn("Calib.rmseText(", source, name)
            self.assertNotIn('"f", 3)', source, name)
            self.assertNotIn("rmseStereo, 3)", source, name)


class DecompteDesCalibrationsTest(LotGBase):
    def test_le_selecteur_ne_compte_que_les_calibrations_calculees(self):
        sid, _sha = self._one_calibration()
        # Une calibration de plus, sa mire importée, pas encore calculée.
        self.sessions.prepareNewCalibration()
        self.assertTrue(self.sessions.setMireVideos(self.videos["L2"], self.videos["R2"]))
        self._pump()
        pair_id = self._add(sid, "G96", "D96")
        self._open(pair_id)
        calibrations = self.sessions.selectedCalibrations
        self.assertEqual([c["calibrated"] for c in calibrations], [True, False])
        self.assertFalse(self.sessions.measureCalibration["visible"], "une seule calibration à choisir")
        self.assertFalse(self._take(pair_id)["showCalibration"])

    def test_calibration_par_defaut_a_l_ouverture_apres_les_controles_d_occupation(self):
        sid, _sha1, _sha2 = self._two_calibrations()
        first, second = self._add(sid, "G96", "D96"), self._add(sid, "L1", "R1")
        self._open(first)
        with patch.object(self.sessions, "_apply_default_calibration") as apply:
            self.assertTrue(self.sessions.activateTake(second))
            apply.assert_called_once_with([second])
        self._pump()
        for opening in (lambda: self.sessions.activateTake(first),
                        lambda: self.sessions.openTakeOnPage(first, 4)):
            with patch.object(self.sessions, "_workers_busy", return_value="Un calcul est en cours"), \
                    patch.object(self.sessions, "_apply_default_calibration") as apply:
                self.assertFalse(opening(), "bascule refusée : calcul en cours")
                apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()
