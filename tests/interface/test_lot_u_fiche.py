"""Lot U, équipe « Fiche du poisson » (17/12/2026).

Cadrage : design/retours-terrain-2026-10/33-lot-u-mesure.md, § 5 et § 7.
Le vrai panneau (`FishWorkflowPanel`), les vrais contrôleurs, une base isolée.

Invariants gardés :

1. Jetons : trois tailles (12, 14, 20), `accent` et `warn`, jetons de Mesure.
2. Trois tailles et deux couleurs dans la fiche, dans tous ses états.
3. Aucun texte coupé de 240 à 520 px, nom de type long compris.
4. Une ligne d'état : « Enregistré », « Modifié » et son « Annuler »,
   « Non enregistré » ; « Enregistrer » seulement s'il y a quelque chose à
   enregistrer.
5. La fiche reste ouverte après « Enregistrer » ; le clavier revient à la
   vidéo ; les puces ignorent le clic un instant.
6. Une recherche sur les trois rangs ; famille et genre se lisent sous le
   champ ; plus de tiroir « Préciser famille / genre ».
7. Suivre : la puce du type devient le bouton d'arrêt, la croix abandonne ;
   pendant un suivi la fiche ne se ferme pas, l'espèce ne se change pas.
8. Un suivi ne se lance pas sur une fiche modifiée.
9. Liste datée : la plus récente en tête, « début · durée », état du trajet,
   retrait en un clic.
10. `FishFollowPanel.qml` n'existe plus et n'a plus d'appelant ; plus de
    geste « durée » ni de touches I et O dans la fiche.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QMetaObject, QPointF, Q_ARG, Q_RETURN_ARG, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QFont, QFontDatabase  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent, QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for path in (APP_ROOT, REPO_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import main as app_main  # noqa: E402
from src.controllers.app_controller import AppController  # noqa: E402
from src.controllers.fish_controller import FishController  # noqa: E402
from src.imaging.frame_image_provider import FrameImageProvider  # noqa: E402

COMPONENTS = APP_ROOT / "qml" / "components"
FICHE_FILES = ("FishWorkflowPanel.qml", "FishEventsPanel.qml", "AiStatusLine.qml")
WIDTHS = (240, 260, 360, 520)
HEIGHT = 900
FPS = 25.0
LONG_TYPE = "Parade nuptiale très longue"

PANEL_QML = """
import QtQuick
import QtQuick.Controls
import AquaMeasure
ApplicationWindow {
    width: %d; height: %d; color: Theme.panel
    property int closedCount: 0
    FishWorkflowPanel { anchors.fill: parent; docked: true; onClosed: closedCount += 1 }
}
"""


def theme_value(engine, expression: str):
    component = QQmlComponent(engine)
    component.setData(("import QtQuick\nimport AquaMeasure\nQtObject { property var v: %s }" % expression)
                      .encode("utf-8"), QUrl("inline:theme.qml"))
    obj = component.create()
    assert obj is not None, [e.toString() for e in component.errors()]
    value = obj.property("v")
    obj.deleteLater()
    return value


class FicheUTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QQuickStyle.setStyle("Basic")
        for filename in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "consola.ttf"):
            font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
            if font_path.exists():
                QFontDatabase.addApplicationFont(str(font_path))
        cls.app.setFont(QFont("Segoe UI"))
        cls._tmp = tempfile.TemporaryDirectory(prefix="lot_u_fiche_", ignore_cleanup_errors=True)
        root = Path(cls._tmp.name)
        (root / "storage.json").write_text('{"data_root": "%s"}' % root.as_posix(), encoding="utf-8")
        cls.env = patch.dict(os.environ, {
            "FISH_VISION_DB": str(root / "annotations.db"),
            "FISH_VISION_SETTINGS": str(root / "settings.json"),
            "AQUAMEASURE_STORAGE_CONFIG": str(root / "storage.json"),
        })
        cls.env.start()
        cls.patches = [patch.object(FishController, "warm_fishial"),
                       patch.object(FishController, "_schedule_auto_detect")]
        for p in cls.patches:
            p.start()
        app_main._setup_paths()
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)

        import cv2
        import numpy as np
        import fish_annotate as fa

        cls.media = root / "recif_gauche.avi"
        writer = cv2.VideoWriter(str(cls.media), cv2.VideoWriter_fourcc(*"MJPG"), FPS, (320, 240))
        for _ in range(10):
            writer.write(np.zeros((240, 320, 3), dtype=np.uint8))
        writer.release()
        fa.resolve_media_id(str(cls.media), create=True)
        from src.annodb.annotators import create_annotator
        from src.annodb.connection import session_scope

        with session_scope() as session:
            create_annotator(session, display_name="Hélène Rakoto")
        cls.ann_ids = [
            fa.add_observation(str(cls.media), frame, {"x1": 100.0, "y1": 80.0, "x2": 220.0, "y2": 160.0},
                               source="manual", measurement_mm=mm, frame_ref="absolute")["ann_id"]
            for frame, mm in ((1200, 158.5), (1300, 121.0))
        ]

        cls.controller = AppController()
        cls.images = FrameImageProvider()
        for part in (cls.controller.sync(), cls.controller.calibration(), cls.controller.measure()):
            part.set_image_provider(cls.images)
        cls.engine = QQmlApplicationEngine()
        cls.engine.addImportPath(str(cls.qml_root))
        cls.engine.addImageProvider("frames", cls.images)
        cls.warnings = []
        cls.engine.warnings.connect(lambda errs: cls.warnings.extend(e.toString() for e in errs))
        ctx = cls.engine.rootContext()
        c = cls.controller
        for name, value in (
            ("App", c), ("Device", c.device()), ("Sync", c.sync()), ("Calib", c.calibration()),
            ("Measure", c.measure()), ("Settings", c.settings()), ("Fish", c.fish()),
            ("Detectors", c.detectors()), ("Data", c.data()), ("DbExplorer", c.dbExplorer()),
            ("Sessions", c.sessions()), ("Annotator", c.annotator()), ("ProTools", c.proTools()),
            ("Tracks", c.tracks()), ("Pecks", c.pecks()), ("Storage", c.storage()),
            ("AppLogoUrl", QUrl()), ("AppSansFont", "Segoe UI"), ("AppMonoFont", "Consolas"),
        ):
            ctx.setContextProperty(name, value)

        measure, data = c.measure(), c.data()
        service = measure._service
        measure._left = str(cls.media)
        measure._frame_count = 9000
        service._total_frames = 9000
        service._left_start = 0
        service._width, service._height = 320, 240
        service._left_fps = FPS
        measure.leftVideoChanged.emit()
        measure.videoMetaChanged.emit()
        measure.frameCountChanged.emit()
        cls._goto(1200)
        c.currentPage = 4
        data.loadEventTypes()
        data._ensure_taxonomy_now()
        for _ in range(100):
            if len(data.speciesOptions) > 10:
                break
            QTest.qWait(50)
        data.refreshRegistry()
        cls.instant = data.pointEventTypes[0]["key"]
        cls.follow = data.durationEventTypes[0]["key"]
        cls.long_follow = data.createEventTypeQuick(LONG_TYPE, "interval")

        # Le poisson 1 : une espèce, trois instants, une durée bornée.
        cls._select(cls.ann_ids[0])
        data.chooseTaxonRank(2, "Acanthurus lineatus")
        data.saveSelectedRow(data.editFamily, data.editGenus, data.editSpecies)
        for frame in (1625, 1775, 2100):
            cls._goto(frame)
            data.markFishInstant(cls.instant)
        # Une durée d'avant le lot U (bornée à la main, sans trajet).
        import fish_annotate as fa

        fa.add_fish_duration(cls.ann_ids[0], cls.follow, 1550, 2000)
        data._reload_fish_events()
        cls._windows = {}
        cls._components = []

    @classmethod
    def tearDownClass(cls):
        for window in cls._windows.values():
            window.close()
            window.deleteLater()
        cls._components.clear()
        cls.app.processEvents()
        del cls.engine
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        for p in cls.patches:
            p.stop()
        cls.env.stop()
        cls._tmp.cleanup()

    # ── Montage ────────────────────────────────────────────────────────────
    @classmethod
    def _goto(cls, frame: int) -> None:
        measure = cls.controller.measure()
        measure._frame_index = frame
        measure.frameIndexChanged.emit()

    @classmethod
    def _select(cls, ann_id: str) -> None:
        data = cls.controller.data()
        for row in range(data.registry.rowCount()):
            if data.registry.row_at(row).get("ann_id") == ann_id:
                data.focusRegistryRow(row)
                return
        raise AssertionError(ann_id)

    def _window(self, width: int):
        window = self._windows.get(width)
        if window is None:
            component = QQmlComponent(self.engine)
            component.setData((PANEL_QML % (width, HEIGHT)).encode("utf-8"), QUrl("inline:fiche.qml"))
            while component.isLoading():
                QTest.qWait(20)
            window = component.create()
            self.assertIsNotNone(window, [e.toString() for e in component.errors()])
            self._components.append(component)
            self._windows[width] = window
        window.show()
        QTest.qWait(120)
        return window

    def _reset(self) -> None:
        data, fish, measure = self.controller.data(), self.controller.fish(), self.controller.measure()
        fish._graze_state = "idle"
        fish.grazingWorkflowChanged.emit()
        if data.draftActive:
            data._draft_active = False
            data._draft_target = {}
            data._draft_fishial = {}
            data._edit_measurement_mm = 0.0
            data._edit_species = data._edit_genus = data._edit_family = ""
            for sig in (data.editSpeciesChanged, data.editGenusChanged, data.editFamilyChanged,
                        data.editMeasurementMmChanged, data.draftChanged):
                sig.emit()
        measure._measure_step = 0
        measure.measureStepChanged.emit()
        if data.selectedAnnId:
            data.discardRowEdits()
            data.clearSelection()
        QTest.qWait(120)

    def setUp(self):
        self._reset()
        for window in self._windows.values():
            # Le clavier quitte le champ Espèce, comme quand il revient à la vidéo.
            self._item(window, "fishWorkflowPanel").forceActiveFocus()
            window.hide()

    def _draft(self, step: int = 0) -> None:
        data, measure = self.controller.data(), self.controller.measure()
        data._db_ok = True
        data._draft_active = True
        data._draft_target = {"box_index": 0}
        data._draft_fishial = {
            "species": "chirurgien brun (Acanthurus nigrofuscus)", "source": "fishial",
            "confidence": 0.41, "applied": False,
            "alternatives": [
                {"species": "chirurgien strié (Ctenochaetus striatus)", "confidence": 0.39},
                {"species": "demoiselle bleu-vert (Chromis viridis)", "confidence": 0.31},
            ]}
        data._draft_fishial_state = "done"
        data.draftChanged.emit()
        measure._measure_step = step
        measure.measureStepChanged.emit()
        QTest.qWait(200)

    def _saved(self) -> None:
        self._select(self.ann_ids[0])
        self._goto(1850)
        QTest.qWait(250)

    def _follow_open(self, window, key: str, start: int = 1875, now: int = 2050) -> None:
        """Suivi ouvert (début posé) : l'état que lit la fiche."""
        fish = self.controller.fish()
        self._goto(now)
        fish._graze_behavior = (key, key)
        fish._graze_start_abs = start
        fish._graze_state = "marked"
        fish.grazingWorkflowChanged.emit()
        QTest.qWait(200)

    def _choose(self, window, text: str, rank: int) -> None:
        panel = self._item(window, "fishWorkflowPanel")
        QMetaObject.invokeMethod(panel, "chooseTaxon", Qt.DirectConnection,
                                 Q_ARG("QVariant", text), Q_ARG("QVariant", rank))
        QTest.qWait(200)

    def _all(self, window, name: str, root=None) -> list:
        """Éléments de ce nom dans l'arbre affiché (délégués et listes ouvertes compris)."""
        found = []

        def walk(item):
            if item.objectName() == name:
                found.append(item)
            for child in item.childItems():
                walk(child)

        walk(root if root is not None else window.contentItem())
        return found

    def _item(self, window, name: str, root=None):
        items = self._all(window, name, root)
        self.assertTrue(items, name)
        return items[0]

    def _gone(self, window, name: str) -> None:
        self.assertEqual(self._all(window, name), [], name)
        self.assertIsNone(window.findChild(QQuickItem, name), name)

    def _shown(self, window, name: str) -> bool:
        return any(self._visible(item) for item in self._all(window, name))

    @staticmethod
    def _visible(item) -> bool:
        while item is not None:
            if not item.isVisible():
                return False
            item = item.parentItem()
        return True

    @staticmethod
    def _qml(item, expression: str):
        return QQmlExpression(qmlContext(item), item, expression).evaluate()[0]

    def _click(self, window, item) -> None:
        pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(120)

    def _texts(self, window):
        """Textes visibles de la fenêtre, listes ouvertes par-dessus comprises."""
        out = []

        def walk(item):
            if not item.isVisible() or item.opacity() <= 0:
                return
            cls_name = item.metaObject().className()
            text = item.property("text")
            if isinstance(text, str) and text.strip() and item.width() > 0 \
                    and ("Text" in cls_name or "Label" in cls_name) \
                    and "Field" not in cls_name and "TextInput" not in cls_name:
                out.append(item)
            for child in item.childItems():
                walk(child)

        walk(window.contentItem())
        return out

    def _state(self, window, state: str) -> None:
        self._reset()
        if state == "nouveau":
            self._draft(0)
        elif state == "mesure":
            self._draft(3)
        elif state != "vide":
            self._saved()
            if state == "modifie":
                genus = next(g for g in self.controller.data().genusOptions if "Acanthurus" in g)
                self._choose(window, genus, 1)
            elif state == "suivi":
                self._follow_open(window, self.follow)
            elif state == "suivilong":
                self._follow_open(window, self.long_follow)
            elif state == "famille":
                field = self._item(window, "taxonSearchInput")
                self._item(window, "fishWorkflowPanel").forceActiveFocus()
                window.requestActivate()
                QTest.qWait(150)
                field.forceActiveFocus()
                QTest.qWait(150)
                for ch in "acanth":
                    QTest.keyClick(window, ch)
                QTest.qWait(250)
        QTest.qWait(150)

    STATES = ("vide", "nouveau", "mesure", "enregistre", "modifie", "suivi", "suivilong", "famille")

    # ── 1. Jetons ──────────────────────────────────────────────────────────
    def test_jetons_du_theme(self):
        value = lambda expr: theme_value(self.engine, expr)  # noqa: E731
        self.assertEqual([value("Theme.fzSm"), value("Theme.fzMd"), value("Theme.fzXl")], [12, 14, 20])
        self.assertEqual(value("Theme.accent").name(), "#2563eb")
        self.assertEqual(value("Theme.warn").name(), "#fbbf24")
        self.assertEqual(value("Theme.measureBoxSelected").name(), "#ffffff")
        for name, expected in (("measureFicheRailMinWidth", 240), ("measureFicheRailMaxWidth", 520),
                               ("measureViewMinWidth", 320), ("measureLaneH", 14),
                               ("measureEventRowH", 30), ("measureTransportH", 60), ("measureSaveH", 40)):
            self.assertEqual(value("Theme." + name), expected, name)
        # Aucun jeton d'avant retiré : les autres pages les lisent encore.
        for name in ("ok", "danger", "fzXs", "fzBase", "fzLg", "fzRead", "fzHint", "controlLargeH",
                     "measureFicheRailNarrowWidth", "measureDrawerHeadH", "measureRegistryRowH"):
            self.assertIsNotNone(value("Theme." + name), name)

    # ── 2. Trois tailles, deux couleurs ────────────────────────────────────
    def test_trois_tailles_deux_couleurs_dans_tous_les_etats(self):
        value = lambda expr: theme_value(self.engine, expr)  # noqa: E731
        sizes = {value("Theme.fzSm"), value("Theme.fzMd"), value("Theme.fzXl")}
        neutral = {value("Theme." + n).name() for n in ("text", "textMuted", "textDim", "textDisabled")}
        accent = {value("Theme." + n).name() for n in ("accentText", "textOnAccent")}
        warn = {value("Theme.warn").name()}
        window = self._window(360)
        seen_accent = seen_warn = False
        for state in self.STATES:
            self._state(window, state)
            for item in self._texts(window):
                where = (state, item.property("text")[:30])
                self.assertIn(item.property("font").pixelSize(), sizes, where)
                color = item.property("color").name()
                self.assertIn(color, neutral | accent | warn, where)
                seen_accent |= color in accent
                seen_warn |= color in warn
            QTest.keyClick(window, Qt.Key_Escape)
        self.assertTrue(seen_accent and seen_warn, "les deux couleurs servent")
        # La longueur est le seul texte à la grande taille.
        self._state(window, "enregistre")
        big = [i.objectName() for i in self._texts(window)
               if i.property("font").pixelSize() == value("Theme.fzXl")]
        self.assertEqual(big, ["draftMeasurementValue"])

    def test_sources_sans_vert_ni_rouge_ni_couleur_d_espece(self):
        banned = re.compile(r"Theme\.(ok|okSoft|success|danger|dangerSoft|error|speciesTint|fzXs|fzBase|fzLg"
                            r"|fzRead|fzHint|fzTab|fontHero)\b|danger:\s*true")
        for name in FICHE_FILES:
            source = (COMPONENTS / name).read_text(encoding="utf-8")
            code = "\n".join(line.split("//")[0] for line in source.split("\n"))
            self.assertEqual(banned.findall(code), [], name)
            # Aucune taille ni couleur écrite en dur.
            self.assertEqual(re.findall(r"pixelSize:\s*\d", code), [], name)
            self.assertEqual(re.findall(r'"#[0-9a-fA-F]{3,8}"', code), [], name)
            # Aucun tiret cadratin dans une chaîne rendue.
            self.assertNotIn("\u2014", "".join(re.findall(r'qsTr\("[^"]*"\)', source)), name)

    # ── 3. Aucun texte coupé de 240 à 520 px ───────────────────────────────
    def test_aucun_texte_coupe_de_240_a_520(self):
        checked = 0
        for width in WIDTHS:
            window = self._window(width)
            panel = self._item(window, "fishWorkflowPanel")
            for state in self.STATES:
                self._state(window, state)
                for item in self._texts(window):
                    text = item.property("text")
                    where = (width, state, text[:40])
                    self.assertIsNot(item.property("truncated"), True, where)
                    left = item.mapToItem(panel, QPointF(0, 0)).x()
                    right = item.mapToItem(panel, QPointF(item.width(), 0)).x()
                    self.assertGreaterEqual(left, -1.0, where)
                    self.assertLessEqual(right, panel.width() + 1.0, where)
                    # Sur une ligne : le texte tient dans la place donnée.
                    if self._qml(item, "wrapMode === Text.NoWrap"):
                        self.assertLessEqual(float(item.property("contentWidth")), item.width() + 1.0, where)
                    checked += 1
                QTest.keyClick(window, Qt.Key_Escape)
            window.hide()
        self.assertGreater(checked, 200)

    def test_puce_au_nom_long_passe_a_la_ligne(self):
        window = self._window(240)
        self._state(window, "suivilong")
        chip = self._item(window, "followChip_" + self.long_follow)
        label = self._item(window, "eventChipLabel", chip)
        self.assertEqual(label.property("text"), LONG_TYPE)
        self.assertGreater(label.property("lineCount"), 1)
        self.assertFalse(label.property("truncated"))
        self.assertLessEqual(chip.width(), self._item(window, "fishEventsPanel").width())
        self.assertGreater(chip.height(), theme_value(self.engine, "Theme.controlH"))

    # ── 4. Une ligne d'état ────────────────────────────────────────────────
    def test_ligne_d_etat_unique(self):
        window = self._window(360)
        expected = {"nouveau": ("Non enregistré", False, True), "enregistre": ("Enregistré", False, False),
                    "modifie": ("Modifié", True, True), "suivi": ("Enregistré", False, False)}
        for state, (text, undo, save) in expected.items():
            self._state(window, state)
            self.assertEqual(self._item(window, "fishStateText").property("text"), text, state)
            self.assertEqual(self._shown(window, "discardTaxonButton"), undo, state)
            self.assertEqual(self._shown(window, "saveFishButton"), save, state)
        # L'état n'est écrit qu'une fois dans la fiche.
        self._state(window, "enregistre")
        words = [i.property("text") for i in self._texts(window)]
        self.assertEqual(sum("nregistré" in w for w in words), 1, words)
        for gone in ("fishStateBadge", "fishChangeNote", "lengthNote", "savedMeasureLine",
                     "fishLatinName", "fishSpeciesSwatch", "annotatorLink", "ficheAiLine",
                     "fishMeasuredCount", "fishEventsTotal", "fishEventsSummary", "fishEventsEmpty"):
            self._gone(window, gone)

    def test_titre_au_numero_du_registre(self):
        window = self._window(360)
        self._state(window, "nouveau")
        self.assertEqual(self._item(window, "fishNameTitle").property("text"), "Nouveau poisson")
        self._state(window, "enregistre")
        # Le numéro reste quand la vidéo a quitté l'image du poisson.
        self.assertNotEqual(self.controller.measure().leftAbsFrame, 1200)
        self.assertEqual(self._item(window, "fishNameTitle").property("text"), "Poisson 1")

    def test_annuler_revient_a_l_etat_enregistre(self):
        window = self._window(360)
        data = self.controller.data()
        self._state(window, "modifie")
        self.assertEqual(data.editSpecies, "")
        self._click(window, self._item(window, "discardTaxonButton"))
        QTest.qWait(150)
        self.assertIn("Acanthurus lineatus", data.editSpecies)
        self.assertEqual(self._item(window, "fishStateText").property("text"), "Enregistré")
        self.assertFalse(self._shown(window, "saveFishButton"))
        self.assertEqual(data.selectedAnnId, self.ann_ids[0], "la fiche reste sur ce poisson")

    # ── 5. La fiche reste ouverte après « Enregistrer » ────────────────────
    def test_fiche_ouverte_apres_enregistrer(self):
        window = self._window(360)
        data = self.controller.data()
        self._state(window, "modifie")
        before = window.property("closedCount")
        with patch.object(data, "markFishInstant", return_value=True) as mark:
            self._click(window, self._item(window, "saveFishButton"))
            for _ in range(60):
                if not data.registryRowDirty and not data.busy:
                    break
                QTest.qWait(50)
            self.assertEqual(data.selectedAnnId, self.ann_ids[0], "le poisson reste choisi")
            self.assertTrue(self._shown(window, "fishEventsPanel"), "les gestes sont offerts tout de suite")
            self.assertEqual(self._item(window, "fishStateText").property("text"), "Enregistré")
            self.assertFalse(self._shown(window, "saveFishButton"))
            self.assertEqual(window.property("closedCount"), before + 1, "le clavier revient à la vidéo")
            # Un double-clic sur « Enregistrer » ne pose rien.
            chip = self._item(window, "instantChip_" + self.instant)
            self.assertTrue(self._item(window, "fishWorkflowPanel").property("saveGuard"))
            self._click(window, chip)
            self.assertEqual(mark.call_count, 0)
            QTest.qWait(theme_value(self.engine, "Theme.measureSaveGuardMs") + 150)
            self._click(window, chip)
            self.assertEqual(mark.call_count, 1)
        # Remise en état du poisson 1 pour les autres essais.
        data.chooseTaxonRank(2, "Acanthurus lineatus")
        data.saveSelectedRow(data.editFamily, data.editGenus, data.editSpecies)
        QTest.qWait(300)

    # ── 6. Une recherche, trois rangs ──────────────────────────────────────
    def test_recherche_sur_trois_rangs(self):
        window = self._window(360)
        data = self.controller.data()
        self._state(window, "famille")
        field = self._item(window, "speciesTaxonField")
        self.assertEqual(self._item(window, "taxonSearchInput").property("placeholderText"),
                         "Espèce, genre ou famille")
        self.assertEqual(self._qml(field, "inputText"), "acanth")
        first_screen = [int(r) for r in str(self._qml(
            field, "filteredOptions.slice(0, 11).map(function(o) { return o.rank }).join(',')")).split(",")]
        self.assertEqual(sorted(set(first_screen)), [0, 1, 2], "les trois rangs dès le premier écran")
        self.assertEqual(first_screen, sorted(first_screen, reverse=True), "espèces, puis genres, puis familles")
        tags = {t.property("text") for t in self._texts(window) if t.objectName() == "taxonOptionRank"}
        self.assertEqual(tags, {"Genre", "Famille"})
        QTest.keyClick(window, Qt.Key_Escape)

        # Un genre : la famille et le genre se lisent sous le champ.
        self._state(window, "enregistre")
        line = self._item(window, "taxonLine")
        self.assertEqual(line.property("text"), "Acanthuridae › <i>Acanthurus lineatus</i>")
        genus = next(g for g in data.genusOptions if "Acanthurus" in g)
        self._choose(window, genus, 1)
        self.assertEqual(data.editSpecies, "")
        self.assertEqual(data.editGenus, genus)
        self.assertEqual(line.property("text"), "Acanthuridae › <i>Acanthurus</i>")
        # Une famille seule.
        family = next(f for f in data.familyOptions if "Scaridae" in f)
        self._choose(window, family, 0)
        self.assertEqual((data.editGenus, data.editSpecies), ("", ""))
        self.assertEqual(line.property("text"), "Scaridae")
        # Une espèce : famille et genre suivent d'eux-mêmes.
        species = next(s for s in data.speciesOptions if "Chlorurus sordidus" in s)
        self._choose(window, species, 2)
        self.assertEqual(line.property("text"), "Scaridae › <i>Chlorurus sordidus</i>")
        self.assertIn("Chlorurus", data.editGenus)
        # Le tiroir et ses deux champs n'existent plus.
        for gone in ("taxonRefineToggle", "taxonRefineSection", "familyTaxonField", "genusTaxonField"):
            self._gone(window, gone)
        self.assertEqual(len(self._all(window, "taxonSearchInput")), 1)

    def test_propositions_en_lignes_et_entree(self):
        window = self._window(360)
        data = self.controller.data()
        self._state(window, "nouveau")
        self.assertEqual(self._item(window, "fishialSourceText").property("text"), "Fishial hésite")
        rows = [i for i in self._all(window, "fishialSuggestionButton")
                + self._all(window, "fishialAlternative") if self._visible(i)]
        self.assertEqual(len(rows), 3)
        self.assertFalse(self._shown(window, "fishEventsPanel"), "pas de comportements avant l'enregistrement")
        with patch.object(type(data), "acceptFishialSuggestion", autospec=True) as accept:
            self._item(window, "taxonSearchInput").forceActiveFocus()
            QTest.qWait(80)
            QTest.keyClick(window, Qt.Key_Return)
            QTest.qWait(120)
        self.assertEqual(accept.call_count, 1, "Entrée dans le champ vide prend la première proposition")

    # ── 7. Suivre ──────────────────────────────────────────────────────────
    def test_puce_du_type_devient_le_bouton_d_arret(self):
        window = self._window(360)
        fish = self.controller.fish()
        self._state(window, "enregistre")
        chip = self._item(window, "followChip_" + self.follow)

        def where(item):
            p = item.mapToScene(QPointF(0, 0))
            return (p.x(), p.y())

        place = where(chip)
        self.assertFalse(chip.property("live"))
        self.assertTrue(self._shown(window, "addFollowTypeChip"))
        self.assertFalse(self._shown(window, "followAbandonButton"))
        with patch.object(type(fish), "beginBehaviorFollow", autospec=True, return_value=True) as begin, \
                patch.object(type(fish), "_finish_follow", autospec=True, return_value=True) as finish, \
                patch.object(type(fish), "cancelGrazingAnalysis", autospec=True) as cancel:
            self._click(window, chip)
            self.assertEqual([c.args[1] for c in begin.call_args_list], [self.follow])
            self._follow_open(window, self.follow)
            self.assertTrue(chip.property("live"))
            self.assertEqual(where(chip), place, "même puce, même place")
            self.assertEqual(self._item(window, "followElapsed").property("text"), "0:07")
            self.assertTrue(self._shown(window, "followAbandonButton"))
            # La croix « Abandonner » suit la puce d'arrêt, à toute largeur
            # (elle partait en bout de rangée, après les autres types).
            cross = where(self._item(window, "followAbandonButton"))
            gap = self._qml(chip, "Theme.s2")
            self.assertAlmostEqual(cross[0], place[0] + chip.width() + gap, delta=1)
            self.assertAlmostEqual(cross[1], place[1], delta=1)
            self.assertFalse(self._shown(window, "addFollowTypeChip"))
            # Les autres types attendent ; l'instant reste offert.
            self.assertFalse(self._item(window, "followChip_" + self.long_follow).property("actionable"))
            self.assertTrue(self._item(window, "instantChip_" + self.instant).property("actionable"))
            # Rien ne se ferme ni ne se change pendant un suivi.
            self.assertFalse(self._shown(window, "fishMoreButton"))
            self.assertFalse(self._shown(window, "clearSelectionButton"))
            self.assertFalse(self._item(window, "fishIdentifyColumn").isEnabled())
            self.assertEqual(self._item(window, "fishStateText").property("text"), "Enregistré")
            panel = self._item(window, "fishWorkflowPanel")
            said = []
            self.controller.notified.connect(lambda kind, text, _d: said.append(text))
            for method in ("closeFiche", "focusSpeciesField"):
                self.assertFalse(QMetaObject.invokeMethod(panel, method, Qt.DirectConnection,
                                                          Q_RETURN_ARG("QVariant")), method)
            self.assertEqual(said, ["Arrêtez d'abord le suivi en cours."] * 2)
            self.assertEqual(self.controller.data().selectedAnnId, self.ann_ids[0])
            # La même puce arrête ; la croix abandonne.
            self._click(window, chip)
            self.assertEqual(finish.call_count, 1)
            self._click(window, self._item(window, "followAbandonButton"))
            self.assertEqual(cancel.call_count, 1)
        # Plus aucun geste « durée » ni bouton de l'ancien suivi.
        for gone in ("gestureDuration", "durationStartChip", "durationEndChip", "durationCancelLink",
                     "followToggleLink", "trackFollowInButton", "trackFollowOutButton",
                     "trackFollowCancelButton", "trackFollowBlock", "trackDetachConfirm"):
            self._gone(window, gone)

    def test_calcul_du_trajet_rien_ne_se_lance(self):
        window = self._window(360)
        fish = self.controller.fish()
        self._state(window, "enregistre")
        fish._graze_state = "tracking"
        fish.grazingWorkflowChanged.emit()
        QTest.qWait(150)
        for name in ("followChip_" + self.follow, "instantChip_" + self.instant):
            self.assertFalse(self._item(window, name).property("actionable"), name)
        self.assertFalse(self._shown(window, "followAbandonButton"))
        self.assertFalse(self._shown(window, "clearSelectionButton"))

    # ── 8. Fiche modifiée : pas de suivi ───────────────────────────────────
    def test_fiche_modifiee_ne_lance_pas_de_suivi(self):
        window = self._window(360)
        fish = self.controller.fish()
        self._state(window, "modifie")
        chip = self._item(window, "followChip_" + self.follow)
        self.assertFalse(chip.property("actionable"))
        self.assertTrue(self._item(window, "instantChip_" + self.instant).property("actionable"))
        with patch.object(type(fish), "beginBehaviorFollow", autospec=True, return_value=True) as begin:
            self._click(window, chip)
            events = self._item(window, "fishEventsPanel")
            self.assertFalse(QMetaObject.invokeMethod(events, "toggleFollow", Qt.DirectConnection,
                                                      Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", self.follow)))
        self.assertEqual(begin.call_count, 0)

    # ── 9. Liste datée ─────────────────────────────────────────────────────
    def test_liste_datee_la_plus_recente_en_tete(self):
        window = self._window(360)
        self._state(window, "enregistre")
        rows = [r for r in self._all(window, "fishEventRow") if self._visible(r)]
        rows.sort(key=lambda r: r.y())
        times = [self._item(window, "fishEventTime", r).property("text") for r in rows]
        self.assertEqual(times, ["01:24", "01:11", "01:05", "01:02 · 18 s · sans trajet"])
        for gone in ("fishEventConfirmRemove", "fishEventKeep"):
            self._gone(window, gone)

    def test_etat_du_trajet_sur_la_ligne(self):
        window = self._window(360)
        events = self._item(window, "fishEventsPanel")

        def said(event: dict) -> str:
            base = {"frameStart": 3000, "frameEnd": 3175, "time": "", "state": ""}
            base.update(event)
            return QMetaObject.invokeMethod(events, "timeText", Qt.DirectConnection,
                                            Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", base))

        self.assertEqual(said({}), "02:00 · 7 s")
        self.assertEqual(said({"frameEnd": -1}), "02:00")
        self.assertEqual(said({"state": "sans trajet"}), "02:00 · 7 s · sans trajet")
        self.assertEqual(said({"state": "partiel", "trackEndFrame": 3100}), "02:00 · 7 s · trajet jusqu'à 02:04")
        self.assertEqual(said({"frameEnd": 6000}), "02:00 · 2 min 0 s")

    def test_retrait_en_un_clic(self):
        window = self._window(360)
        data = self.controller.data()
        self._state(window, "enregistre")
        events = self._item(window, "fishEventsPanel")
        first = data.selectedFishEvents[0]
        with patch.object(type(data), "removeFishEvent", autospec=True, return_value=True) as remove:
            QMetaObject.invokeMethod(events, "removeEvent", Qt.DirectConnection,
                                     Q_ARG("QVariant", first["eventId"]), Q_ARG("QVariant", first["kind"]))
            QTest.qWait(120)
        self.assertEqual([c.args[1:] for c in remove.call_args_list], [(first["eventId"], first["kind"])])
        self.assertTrue(self._shown(window, "fishEventUndoLine"), "« Retiré » se lit dans la fiche")
        # « Annuler » n'est offert que si le contrôleur sait remettre la ligne.
        self.assertEqual(self._shown(window, "fishEventUndo"),
                         callable(getattr(data, "restoreLastRemovedEvent", None)))

    # ── 10. Ce qui a disparu ───────────────────────────────────────────────
    def test_ancien_panneau_de_suivi_supprime(self):
        self.assertFalse((COMPONENTS / "FishFollowPanel.qml").exists())
        for path in list(COMPONENTS.glob("*.qml")) + list((APP_ROOT / "qml" / "pages").glob("*.qml")):
            self.assertNotIn("FishFollowPanel", path.read_text(encoding="utf-8"), path.name)
        code = "\n".join(line.split("//")[0] for name in FICHE_FILES
                         for line in (COMPONENTS / name).read_text(encoding="utf-8").split("\n"))
        for old in ("startFishDuration", "endFishDuration", "cancelFishDuration", "durationPending",
                    "setDurationKey", "durationStartKey", "durationEndKey", "beginTrackFollow",
                    "resumeAssistFromBox", "assistWaiting", "setFamilyFilter"):
            self.assertNotIn(old, code, old)
        # Contrat branché : la fiche lit `Fish.followState`, sans garde ni
        # repli vers les anciens noms d'état.
        for name in ("FishWorkflowPanel.qml", "FishEventsPanel.qml"):
            source = (COMPONENTS / name).read_text(encoding="utf-8")
            self.assertIn("Fish.followState", source, name)
            for old in ("trackFollowActive", "trackFollowStartMarked", "followState !== undefined",
                        "contractReady", "genusOptions", "familyOptions"):
                self.assertNotIn(old, source, f"{name} : {old}")

    def test_etat_vide_guide_et_ia_du_poste(self):
        window = self._window(240)
        self._state(window, "vide")
        self.assertTrue(self._shown(window, "fishGuideSteps"))
        words = [i.property("text") for i in self._texts(window)]
        for label in ("Détection", "Espèces", "Références apprises"):
            self.assertIn(label, words)
        self.assertFalse(any("mesuré" in w for w in words), "le registre dit déjà le nombre de poissons")

    def test_aucun_avertissement_qml_de_la_fiche(self):
        window = self._window(360)
        for state in self.STATES:
            self._state(window, state)
            QTest.keyClick(window, Qt.Key_Escape)
        mine = [w for w in self.warnings if any(name in w for name in FICHE_FILES)]
        self.assertEqual(mine, [])


if __name__ == "__main__":
    unittest.main()
