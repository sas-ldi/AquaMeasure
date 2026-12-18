"""Lisibilité du 29/11 : un scientifique comprend chaque écran sans jargon.

- T15 : le bilan de session dit quelle IA travaille, avec le même composant
  et les mêmes mots qu'en Mesure (détecteur, modèle d'espèces, images apprises).
- T19 : la page Sessions montre où tout s'enregistre, et mène au réglage.
- Textes faux : plus de renvoi à l'onglet disparu « Fin de session », plus de
  titre « Retirer la la prise ».
- P13 : RMSE, MaxN, ChArUco, ArUco, In / Out, pip install, COCO, YOLO, MOT ne
  s'affichent plus qu'en infobulle, présentés comme terme technique.
- Écrans morts retirés : aucun n'est chargé, ni par son nom ni par un chemin.
- Registre sous les vidéos : les logos d'événements d'une ligne, « Suivi »
  compris, sont centrés à la même hauteur.
- Textes produits par Python (2e passe du 29/11) : calibration, import d'une
  archive, bilan de comptage, raison du détecteur. Mêmes mots de terrain
  qu'en QML (« Erreur de calibration : X px », « Max. vus ensemble »,
  « Composants à installer sur ce PC : … ») ; la commande reste à l'expert.
- Ligne « IA de ce poste » : « Détection : … », « Espèces : … »,
  « Références apprises : N », jamais coupée sans infobulle, à 1366, 1920 et
  2560 px, en Mesure comme dans le bilan.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Property, QMetaObject, QObject, QPointF, Q_ARG, Signal, Slot
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from interface.test_sessions_ui_qml import SessionsUiQmlTest, tree, visible_items

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
QML = APP_ROOT / "qml"

DEAD = (
    "components/MeasureRegistryModal.qml", "pages/data/DataTracksTab.qml",
    "pages/data/DataExplorerTab.qml", "components/CollapsibleCard.qml",
    "components/SidebarItem.qml", "components/ToolButtonAM.qml",
    "components/PageShell.qml", "components/AMSeparator.qml",
    "components/JsonDetailPanel.qml", "components/DataExplorerTableRow.qml",
    # Doublons jamais chargés de la fiche et du registre réels.
    "components/MeasureRegistryPanel.qml", "components/FishProgressBanner.qml",
    # Lot S : accueil, second registre de Données et barre des cinq étapes.
    "pages/HomePage.qml", "pages/data/DataRegistryTab.qml",
    "components/DataTableRow.qml", "components/StepIndicator.qml",
)

# Python dont les chaînes s'affichent (statut, résumé, bilan, infobulle).
PY_DISPLAYED = (
    "src/controllers/calibration_controller.py", "src/controllers/measure_controller.py",
    "src/controllers/session_controller.py", "src/controllers/detector_controller.py",
    "src/controllers/data_controller.py", "src/util/calib_package_io.py",
)

JARGON = re.compile(r"RMSE|MaxN|ChArUco|ArUco|pip install|COCO|YOLO|\bMOT|\bIn\b|\bOut\b|dataset")
# Une phrase qui garde le terme technique doit le présenter comme tel.
EXPERT = re.compile(r"[Tt]erme technique|Pour l'expert|Commande d'installation|\(MaxN\)")
# Mode Pro (outils d'administration du modèle) et crédits : public expert.
EXPERT_FILES = {"ProHubPage.qml", "AboutDialog.qml"}
# Lot S (11/12/2026) : la carte d'export de la détection se nomme ainsi, à la
# demande du commanditaire qui cherchait « YOLO » à l'écran. Seule exception.
NAMED_FORMATS = {"Détection (YOLO / COCO)"}


def _qml_sources():
    for path in sorted(QML.rglob("*.qml")):
        if "AquaMeasure" in path.relative_to(QML).parts:
            continue
        yield path, path.read_text(encoding="utf-8")


class SourceInvariantsTest(unittest.TestCase):
    def test_les_ecrans_morts_sont_retires_et_rien_ne_les_charge(self):
        sources = list(_qml_sources())
        for rel in DEAD:
            self.assertFalse((QML / rel).exists(), rel)
            name = Path(rel).stem
            users = [p.name for p, text in sources if re.search(rf"\b{name}\b", text)]
            self.assertEqual(users, [], f"{name} encore cité")

    def test_le_jargon_ne_s_affiche_qu_en_terme_technique(self):
        offenders = []
        for path, text in _qml_sources():
            if path.name in EXPERT_FILES:
                continue
            for string in re.findall(r'qsTr\("((?:[^"\\]|\\.)*)"\)', text):
                if string in NAMED_FORMATS:
                    continue
                if JARGON.search(string) and not EXPERT.search(string):
                    offenders.append(f"{path.name} : {string[:90]}")
            for literal in re.findall(r'\btext:\s*"([^"]*)"', text):
                if JARGON.search(literal):
                    offenders.append(f"{path.name} : {literal}")
        self.assertEqual(offenders, [])

    def test_aucun_renvoi_a_un_onglet_disparu(self):
        for path, text in _qml_sources():
            for string in re.findall(r'qsTr\("((?:[^"\\]|\\.)*)"\)', text):
                self.assertNotIn("Fin de session", string, path.name)

    def test_les_pastilles_ia_ne_sont_que_dans_le_rail_de_mesure(self):
        # Lot R : ni au bilan, ni dans la barre de lecture.
        for name in ("components/SessionReport.qml", "pages/MeasurePage.qml"):
            self.assertNotIn("AiStatusLine {", (QML / name).read_text(encoding="utf-8"), name)
        fiche = (QML / "components" / "FishWorkflowPanel.qml").read_text(encoding="utf-8")
        self.assertIn("AiStatusLine {", fiche)

    def test_le_jargon_des_textes_python_ne_s_affiche_plus(self):
        """Toute chaîne Python hors docstring : pas de RMSE, MaxN, ChArUco,
        pip install, In / Out ni « frame(s) », sauf présentée pour l'expert."""
        jargon = re.compile(JARGON.pattern + r"|frame\(s\)")
        offenders = []
        for rel in PY_DISPLAYED:
            path = APP_ROOT / rel
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docstrings = set()
            for node in ast.walk(tree):
                body = getattr(node, "body", None)
                if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                        and isinstance(body[0].value, ast.Constant):
                    docstrings.add(id(body[0].value))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and id(node) not in docstrings and jargon.search(node.value) \
                        and not EXPERT.search(node.value):
                    offenders.append(f"{path.name}:{node.lineno} : {node.value[:80]}")
        self.assertEqual(offenders, [])


class TextesPythonTest(unittest.TestCase):
    """Ce que l'utilisateur lit, produit par les contrôleurs."""

    def test_erreur_de_calibration_meme_mot_partout(self):
        from src.util.calib_package_io import calibration_error_text

        # Lot R : un seul arrondi, celui de `wording.RMSE_DIGITS`.
        self.assertEqual(calibration_error_text(0.4234), "Erreur de calibration : 0,42 px")
        with self.assertRaises(TypeError):
            calibration_error_text(0.4234, 3)
        self.assertEqual(calibration_error_text(-1), "Erreur de calibration : inconnue")

    def test_bilan_de_comptage_en_mots_de_terrain(self):
        from PySide6.QtWidgets import QApplication

        from src.controllers.data_controller import DataController
        from src.controllers.measure_controller import MeasureController

        QApplication.instance() or QApplication([])
        fish = SimpleNamespace(frameCountReady=False, fishCount=0, lastBoxCount=0,
                               selectedFishIndex=-1, setSelectedFishIndex=lambda _i: None,
                               clearFocusBox=lambda: None)
        data = DataController(MeasureController(), fish)
        data._db_ok = True
        data._media_id = "m1"
        data._stats_generation = 7
        data._finish_session_stats({
            "generation": 7, "media": "m1", "max": 4, "validated": 3,
            "detail": {"grazing_count": 2, "species_count": 5},
        })
        self.assertEqual(data.sessionStatsSummary,
                         "Max. vus ensemble : 4 · 3 images validées · 2 événements · 5 espèces")
        data._stats_generation = 8
        data._finish_session_stats({
            "generation": 8, "media": "m1", "max": 1, "validated": 1,
            "detail": {"event_total": 1, "species_count": 1},
        })
        self.assertEqual(data.sessionStatsSummary,
                         "Max. vus ensemble : 1 · 1 image validée · 1 événement · 1 espèce")

    def test_raison_du_detecteur_sans_commande(self):
        from src.controllers.detector_controller import plain_detector_reason, short_detector_label

        def status(missing, *, known=True, weights=True, downloadable=False):
            return SimpleNamespace(known_backend=known, missing_requirements=missing,
                                   weights_present=weights,
                                   spec=SimpleNamespace(downloadable=downloadable))

        reason = plain_detector_reason(status(["transformers", "torch", "huggingface-login"]))
        self.assertEqual(reason, "Composants à installer sur ce PC : transformers, torch")
        self.assertNotIn("pip", reason)
        self.assertIn("Hugging Face", plain_detector_reason(status(["huggingface-login"])))
        self.assertEqual(plain_detector_reason(status([], weights=False, downloadable=True)),
                         "modèle à télécharger")
        self.assertEqual(plain_detector_reason(status([])), "prêt")
        for label, short in (
            ("AquaMeasure - modele maison (Hub Pro)", "AquaMeasure"),
            ("Community Fish Detector 1.00 (YOLOv12x)", "Community Fish Detector 1.00"),
            ("Meta SAM 3 - poisson (prompt texte)", "Meta SAM 3"),
            ("MBARI 315k (YOLOv8) - 499 taxons, filtre poisson", "MBARI 315k"),
        ):
            self.assertEqual(short_detector_label(label), short)

    def test_le_vrai_controleur_rend_la_raison_en_clair_et_garde_le_detail(self):
        from PySide6.QtWidgets import QApplication

        from src.controllers.detector_controller import DetectorController

        QApplication.instance() or QApplication([])
        ctrl = DetectorController()
        rows = ctrl.models
        self.assertTrue(rows)
        for row in rows:
            self.assertNotIn("pip install", row["reason"], row["id"])
            self.assertIn("reasonDetail", row)
        self.assertNotIn("pip install", ctrl.activeReason)
        self.assertTrue(ctrl.activeShortLabel)
        self.assertNotIn("(", ctrl.activeShortLabel)


class FakeStorage(QObject):
    pathsChanged = Signal()

    def __init__(self, root):
        super().__init__()
        self._root = root
        self.opened = []

    @Property(str, notify=pathsChanged)
    def dataRoot(self):
        return self._root

    @Property(bool, notify=pathsChanged)
    def restartNeeded(self):
        return False

    @Slot(str)
    def openPath(self, path):
        self.opened.append(path)


class FakeDetectors(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._ready = True

    def set_ready(self, value: bool):
        self._ready = value
        self.changed.emit()

    @Property(bool, notify=changed)
    def ready(self):
        return self._ready

    @Property(str, notify=changed)
    def activeLabel(self):
        return "Community Fish Detector 2026 - RF-DETR medium (Hub Pro)"

    @Property(str, notify=changed)
    def activeShortLabel(self):
        return "Community Fish Detector 2026"

    @Property(str, notify=changed)
    def activeReason(self):
        return "" if self._ready else "Composants à installer sur ce PC : rfdetr"

    @Property(str, notify=changed)
    def activeReasonDetail(self):
        return "Pret" if self._ready else "Paquet requis : pip install rfdetr"


class FakeFish(QObject):
    changed = Signal()

    @Property(str, notify=changed)
    def fishialState(self):
        return "ready"

    @Property(str, notify=changed)
    def fishialVersion(self):
        return "v3"

    @Property(str, notify=changed)
    def fishialDevice(self):
        return "processeur"

    @Property(str, notify=changed)
    def fishialReason(self):
        return ""


REPORT = {
    "fish_count": 2, "species_count": 1, "measured_count": 1, "median_length_mm": 151.0,
    "event_count": 1, "measured_take_count": 1, "take_count": 2,
    "fish": [
        {"ann_id": "a1", "species_label": "Papillon cocher", "scientific_name": "Chaetodon auriga",
         "take_index": 0, "take_label": "Prise 1", "time_text": "00:40", "length_mm": 151.0,
         "measured": True, "has_events": True, "events_text": "Bouchée 3", "event_keys": ["bite"],
         "color": "#f59e0b", "event_color": "#fb7185", "thumbUrl": "", "taxon_id": "t1"},
        {"ann_id": "a2", "species_label": "Papillon cocher", "scientific_name": "Chaetodon auriga",
         "take_index": 1, "take_label": "Prise 2", "time_text": "01:05", "length_mm": None,
         "measured": False, "has_events": False, "events_text": "", "event_keys": [],
         "color": "#f59e0b", "event_color": "", "thumbUrl": "", "taxon_id": "t1"},
    ],
    "species": [{"label": "Papillon cocher", "scientific_name": "Chaetodon auriga", "count": 2,
                 "share": 1.0, "mean_length_mm": 151.0, "min_length_mm": 151.0,
                 "max_length_mm": 151.0, "event_count": 1, "color": "#f59e0b",
                 "validated": True, "taxon_id": "t1"}],
    "event_types": [{"key": "bite", "label": "Bouchée", "count": 3, "color": "#fb7185",
                     "duration_s": 0, "custom": False}],
    "takes": [{"label": "Prise 1", "measured": True, "fish_count": 1, "event_count": 3},
              {"label": "Prise 2", "measured": False, "fish_count": 1, "event_count": 0}],
    "histogram": {"bin_mm": 20, "bins": [{"start": 140, "end": 160, "count": 1}]},
}


class LisibiliteSessionsTest(SessionsUiQmlTest):
    STORAGE_ROOT = "D:/Terrain/AquaMeasure-donnees"

    def setUp(self):
        super().setUp()
        self.storage = FakeStorage(self.STORAGE_ROOT)
        self.detectors = FakeDetectors()
        self.fish = FakeFish()
        ctx = self.engine.rootContext()
        ctx.setContextProperty("Storage", self.storage)
        ctx.setContextProperty("Detectors", self.detectors)
        ctx.setContextProperty("Fish", self.fish)

    def test_les_pastilles_ia_disent_quelle_ia_travaille_plus_au_bilan(self):
        # Lot R : le bilan ne porte plus les pastilles ; elles gardent leurs
        # mots, dans le rail de Mesure.
        window = self.create("Flickable { anchors.fill: parent; contentHeight: rep.implicitHeight\n"
                             "  SessionReport { id: rep; width: parent.width; report: (%s) } }"
                             % __import__("json").dumps(REPORT), 1366, 900)
        self.assertEqual([o for o in tree(window) if o.objectName() in ("reportAiLine", "aiStatusLine")], [])
        window = self.create("AiStatusLine { width: parent.width }", 1366, 900)
        line = self.one(window, "aiStatusLine")
        self.assertTrue(line.isVisible())
        pills = {o.objectName(): o for o in tree(window)
                 if o.objectName() in ("aiDetectorPill", "aiSpeciesPill", "aiLibraryPill")}
        self.assertEqual(set(pills), {"aiDetectorPill", "aiSpeciesPill", "aiLibraryPill"})
        # On lit en clair quel détecteur, quel modèle d'espèces, combien de
        # références ; le nom complet du catalogue reste en infobulle.
        self.assertEqual(pills["aiDetectorPill"].property("label"),
                         "Détection : Community Fish Detector 2026")
        self.assertIn("RF-DETR medium (Hub Pro), prêt", pills["aiDetectorPill"].property("tip"))
        self.assertEqual(pills["aiSpeciesPill"].property("label"), "Espèces : Fishial v3")
        self.assertIn("Modèle d'espèces Fishial v3, prêt", pills["aiSpeciesPill"].property("tip"))
        self.assertEqual(pills["aiLibraryPill"].property("label"), "Références apprises : 0")
        self.assertEqual(self.warnings, [])

    def test_la_ligne_ia_ne_coupe_rien_sans_infobulle(self):
        source = "AiStatusLine { width: parent.width }"
        for width, height in ((1366, 768), (1920, 1080), (2560, 1440)):
            for ready in (True, False):
                self.detectors.set_ready(ready)
                window = self.create(source, width, height)
                pills = [o for o in tree(window)
                         if o.objectName() in ("aiDetectorPill", "aiSpeciesPill", "aiLibraryPill")]
                self.assertEqual(len(pills), 3)
                line = self.one(window, "aiStatusLine")
                # Lot U : trois lignes libellé / valeur, l'une sous l'autre,
                # lues sans survol ; aucun texte coupé.
                tops = [round(p.mapToScene(QPointF(0, 0)).y()) for p in pills]
                self.assertEqual(len(set(tops)), 3, f"trois lignes à {width} px")
                edge = line.mapToScene(QPointF(line.width(), 0)).x() + 1
                for pill in pills:
                    self.assertFalse(pill.property("stacked"), (width, pill.property("label")))
                    right = pill.mapToScene(QPointF(pill.width(), 0)).x()
                    self.assertLessEqual(right, edge)
                    texts = [t for t in _under(pill) if t.metaObject().indexOfProperty("truncated") >= 0]
                    self.assertEqual(len(texts), 2, "libellé et valeur")
                    for text in texts:
                        self.assertFalse(text.property("truncated"), (width, text.property("text")))
                        self.assertLessEqual(text.mapToScene(QPointF(text.property("contentWidth"), 0)).x(), edge,
                                             (width, text.property("text")))
                detector = next(p for p in pills if p.objectName() == "aiDetectorPill")
                if not ready:
                    self.assertEqual(detector.property("label"),
                                     "Détection : Community Fish Detector 2026, indisponible")
                    tip = detector.property("tip")
                    self.assertIn("Composants à installer sur ce PC : rfdetr", tip)
                    self.assertIn("Pour l'expert : Paquet requis : pip install rfdetr", tip)
                window.close()
        self.detectors.set_ready(True)

    def test_ligne_ia_trop_etroite_passe_a_la_ligne_sans_rien_couper(self):
        # Avant le lot U, la pastille trop étroite coupait son texte et le
        # gardait en infobulle. Désormais rien n'est coupé : la valeur passe
        # sous le libellé, sur autant de lignes qu'il faut ; l'infobulle
        # garde le détail.
        window = self.create("AiStatusLine { width: 160 }", 400, 300)
        pills = [o for o in tree(window) if o.objectName() == "aiDetectorPill"]
        self.assertEqual(len(pills), 1)
        pill = pills[0]
        self.assertTrue(pill.property("stacked"), "trop étroit : la valeur passe sous le libellé")
        self.assertLessEqual(pill.width(), 160.5)
        name, value = sorted((t for t in _under(pill) if t.metaObject().indexOfProperty("truncated") >= 0),
                             key=lambda t: t.mapToScene(QPointF(0, 0)).y())
        self.assertEqual(value.objectName(), "aiPillText")
        self.assertEqual(name.property("text") + " : " + value.property("text"), pill.property("label"))
        self.assertGreaterEqual(value.mapToScene(QPointF(0, 0)).y(),
                                name.mapToScene(QPointF(0, name.height())).y() - 0.5)
        for text in (name, value):
            self.assertFalse(text.property("truncated"), text.property("text"))
            self.assertLessEqual(text.property("contentWidth"), 160.5, text.property("text"))
        self.assertGreater(value.property("lineCount"), 1, "le nom long du détecteur tient sur deux lignes")
        self.assertGreaterEqual(pill.height(), name.height() + value.height())
        self.assertIn("Community Fish Detector 2026", pill.property("tip"))

    def test_sessions_montre_ou_tout_s_enregistre_et_mene_au_reglage(self):
        window = self.page()
        path = self.one(window, "sessionsStoragePath")
        self.assertEqual(path.property("text"), "Enregistré dans " + self.STORAGE_ROOT)
        self.click(window, path)
        self.assertEqual(self.storage.opened, [self.STORAGE_ROOT])
        self.click(window, self.one(window, "sessionsStorageChange"))
        self.assertEqual(self.app_ctx.currentPage, 8, "Préférences, emplacement des données")
        self.assertEqual([w for w in self.warnings if "Storage" in w or "win" in w], [])

    def test_retirer_une_prise_sans_nom_ne_dit_pas_la_la_prise(self):
        window = self.page()
        page = [o for o in tree(window) if o.objectName() == "sessionsPage"][0]
        for label, expected in (("", "Retirer la prise de la session ?"),
                                ("Prise 2", "Retirer la Prise 2 de la session ?")):
            QMetaObject.invokeMethod(page, "askDetach",
                                     Q_ARG("QVariant", {"label": label, "pairId": "p9"}))
            QTest.qWait(300)
            titles = [o.property("text") for o in tree(window)
                      if o.objectName() == "confirmTitle" and o.isVisible()]
            self.assertEqual(titles, [expected])
            self.click(window, self.one(window, "confirmCancelButton"))
            QTest.qWait(300)


# ── Registre sous les vidéos : logos centrés, « Suivi » compris ─────────
import test_measure_dock_layout as dock  # noqa: E402

GRAZE = {"key": "grazing", "label": "Broutage", "symbol": "◆", "color": "#f59e0b", "scope": "interval"}
BITE = {"key": "bite", "label": "Bouchée", "symbol": "●", "color": "#fb7185", "scope": "instant"}


def _ev(kind, count, frames=0):
    out = dict(kind)
    out["count"] = count
    out["frames"] = frames
    return out


class RegistreAligneTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    setUp = dock.MeasureDockLayoutTest.setUp
    _window = dock.MeasureDockLayoutTest._window
    _eval = dock.MeasureDockLayoutTest._eval
    _reset_state = dock.MeasureDockLayoutTest._reset_state

    def _rows(self, rows):
        data = self.controller.data()
        data._registry.set_rows(rows)
        data.registryChanged.emit()
        QTest.qWait(200)

    def tearDown(self):
        self._rows([])

    def test_logos_d_une_ligne_centres_a_la_meme_hauteur(self):
        self._rows([
            {"ann_id": "r0", "frame_index_abs": 1210, "measurement_mm": 151.0,
             "species": "Chaetodon auriga", "event_tally": [_ev(BITE, 3), _ev(GRAZE, 1, 210)],
             "track_id": "7"},
            {"ann_id": "r1", "frame_index_abs": 1587, "measurement_mm": 98.4,
             "species": "Acanthurus triostegus", "event_tally": [_ev(BITE, 12)], "track_id": "12"},
        ])
        # Le tableau du tiroir n'existe qu'en dock (grand écran, cf. DOCK_SIZES).
        for width, height in dock.DOCK_SIZES:
            window = self._window(width, height)
            self._reset_state(window)
            QTest.qWait(300)
            checked = 0
            for row in [i for i in dock_tree(window) if i.objectName() == "denseRegistryRow"]:
                badges = [b for b in dock_tree(row) if b.isVisible()
                          and b.objectName() in ("denseRegistryBadge", "denseRegistryBadgeShort")]
                if len(badges) < 2:
                    continue
                centres = [b.mapToScene(QPointF(0, b.height() / 2)).y() for b in badges]
                self.assertLess(max(centres) - min(centres), 0.6, (width, centres))
                checked += 1
            self.assertGreaterEqual(checked, 1, width)
            heads = [i.property("text") for i in dock_tree(window)
                     if i.parentItem() is not None and i.property("text") == "Événements"]
            self.assertTrue(heads, "en-tête de la colonne Événements")
            window.close()

    def test_ligne_ia_de_la_mesure_lisible_a_1366_1920_2560(self):
        """En Mesure : la ligne de la fiche (lot R : plus dans la barre de
        lecture), rien de coupé sans son texte en infobulle."""
        self._rows([])
        for width, height in ((1366, 768), (1920, 1080), (2560, 1440)):
            window = self._window(width, height)
            self._reset_state(window)
            if width == 1366:
                # Écran étroit : le volet de la fiche est replié d'office ;
                # la ligne s'y lit une fois le volet ouvert.
                self._eval(window, "Theme.measureWorkPanelState = 0; true")
            QTest.qWait(400)
            lines = [i for i in dock_tree(window)
                     if i.objectName() in ("aiStatusLine", "ficheAiLine") and i.isVisible()]
            self.assertFalse([i for i in dock_tree(window) if i.objectName() == "measureAiLine"])
            self.assertTrue(lines, f"ligne IA visible à {width} px")
            for line in lines:
                order = ("aiDetectorPill", "aiSpeciesPill", "aiLibraryPill")
                pills = sorted((p for p in dock_tree(line) if p.objectName() in order),
                               key=lambda p: order.index(p.objectName()))
                labels = [str(p.property("label")) for p in pills]
                self.assertEqual([lab.split(" : ")[0] for lab in labels],
                                 ["Détection", "Espèces", "Références apprises"], labels)
                self.assertNotIn("(", labels[0], "architecture et variante en infobulle")
                for pill in pills:
                    if pill.property("cut"):
                        self.assertTrue(str(pill.property("fullTip")).startswith(
                            str(pill.property("label"))), (width, pill.property("label")))
            window.close()

    def test_registre_vide_dit_le_geste(self):
        self._rows([])
        window = self._window(1920, 1080)
        self._reset_state(window)
        empty = [i for i in dock_tree(window) if i.objectName() == "denseRegistryEmpty"][0]
        self.assertTrue(empty.isVisible())
        texts = [str(i.property("text")) for i in dock_tree(empty) if i.property("text")]
        self.assertIn("Aucun poisson enregistré", texts)
        window.close()


def dock_tree(root):
    start = root.contentItem() if hasattr(root, "contentItem") else root
    out, stack = [], [start]
    while stack:
        item = stack.pop()
        out.append(item)
        stack.extend(item.childItems())
    return out


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    suite = unittest.TestSuite()
    for case in (SourceInvariantsTest, TextesPythonTest, LisibiliteSessionsTest, RegistreAligneTest):
        names = [n for n in loader.getTestCaseNames(case) if n in case.__dict__]
        suite.addTests(case(n) for n in names)
    return suite


def _under(item):
    """L'élément et tout ce qu'il contient."""
    out, stack = [], [item]
    while stack:
        current = stack.pop()
        out.append(current)
        stack.extend(current.childItems())
    return out


if __name__ == "__main__":
    unittest.main()
