"""Mise en page des retours terrain d'octobre 2026, cinquième passe.

Captures réelles `design/retours-terrain-2026-10/reel/pv4/` : fenêtre plus
haute qu'un portable 1366 × 768, colonne « Résultat » de la calibration
coupée à droite, aperçus de la mire sur l'image 0, caméras « En attente »
sous une qualité « Excellente », titre de synchronisation sur deux lignes,
champ espèce et nom du poisson tronqués, bandeau d'état qui déborde, registre
en latin seul et nombres affichés avec un point décimal.

On rend les vraies pages dans la même pile que `Main.qml` (chrome, barre de
session, enveloppe du panneau latéral), à l'échelle typographique réelle
(`Theme.windowWidth`), et on mesure ce qui sort du cadre.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

# En premier : ce module prépare les chemins (main._setup_paths) et les
# contrôleurs partagés des tests de mise en page vidéo.
from interface import test_video_layout_qml as vl  # isort: skip

import numpy as np  # noqa: E402
from PySide6.QtCore import QRectF, QUrl  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from src.util.wording import decimal  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
MAIN_QML = APP_ROOT / "qml" / "Main.qml"

# Portable de terrain : 1366 × 768, moins la barre des tâches de Windows.
LAPTOP = (1366, 728)
WIDE_SIZES = ((1920, 1080), (2560, 1440))

# Nom long réel de la base Fishial : la fiche le tronquait en « (Pomacai ».
LONG_SPECIES = "poisson-ange impérial (Pomacanthus imperator)"

DECIMAL_POINT = re.compile(r"\d\.\d")

PANEL_QML = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: %d; height: %d; color: Theme.bg
    Item { visible: false; anchors.fill: parent; %s }
    PANEL
}
"""


def panel(content: str) -> str:
    """Gabarit d'un composant seul (le chrome est chargé mais caché)."""
    return PANEL_QML.replace("PANEL", content)


def scene_rect(item):
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


def shown_texts(window):
    """Textes réellement affichés (visibles, non vides, d'opacité non nulle)."""
    out = []
    for item in vl.tree(window):
        if not item.inherits("QQuickText") or not item.isVisible():
            continue
        if item.width() <= 0 or item.height() <= 0:
            continue
        text = str(item.property("text") or "")
        if text:
            out.append((item, text))
    return out


class MiseEnPagePv5Test(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        # Le greffon QtMultimedia doit être chargé avant le moteur
        # `aquameasure` (PyQt6), que la relecture de la calibration importe.
        prime = QQmlComponent(cls.engine)
        prime.setData(b"import QtQuick\nimport AquaMeasure\nSyncVideoPlayer { }\n",
                      QUrl("inline:prime-multimedia.qml"))
        while prime.isLoading():
            QTest.qWait(10)
        cls._prime = prime.create()
        assert cls._prime is not None, [str(e) for e in prime.errors()]
        cls._objects.extend((prime, cls._prime))

        from src.util import paths

        cam = paths.camera_params_dir()
        cam.mkdir(parents=True, exist_ok=True)
        # Calibration de terrain des captures pv4 : erreur stéréo seule,
        # sans erreur par caméra, avec une vraie rotation entre les caméras.
        mtx = np.array([[1731.5, 0, 960.], [0, 1731.5, 540.], [0, 0, 1.]])
        mtx2 = np.array([[1833.1, 0, 960.], [0, 1833.1, 540.], [0, 0, 1.]])
        angle = np.radians(11.99)
        rot = np.array([[np.cos(angle), 0, np.sin(angle)], [0, 1, 0],
                        [-np.sin(angle), 0, np.cos(angle)]])
        for name, value in {
            "mtx1.npy": mtx, "mtx2.npy": mtx2, "dist1.npy": np.zeros(5),
            "dist2.npy": np.zeros(5), "R.npy": rot,
            "T.npy": np.array([[-786.55], [0.], [0.]]),
            "stereo_rmse.npy": np.array([0.564]),
        }.items():
            np.save(cam / name, value)
        cls.controller.calibration().reloadSavedCalibration()

    @classmethod
    def tearDownClass(cls):
        vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    setUp = vl.VideoLayoutQmlTest.setUp
    _window = vl.VideoLayoutQmlTest._window
    _eval = vl.VideoLayoutQmlTest._eval

    def tearDown(self):
        # Échelle typographique partagée (singleton Theme) : on la rend.
        window = getattr(self, "_last", None)
        if window is not None:
            self._eval(window, "Theme.windowWidth = 0; true")
            window.close()

    def open(self, template, width, height, context=None):
        """Fenêtre à l'échelle réelle : Main.qml écrit sa largeur dans Theme."""
        window = self._window(template, width, height, context)
        self._eval(window, f"Theme.windowWidth = {width}; true")
        QTest.qWait(250)
        self._last = window
        return window

    def assert_inside(self, item, outer: QRectF, what: str):
        rect = scene_rect(item)
        self.assertGreaterEqual(rect.left(), outer.left() - 0.5, f"{what} : {rect} hors de {outer}")
        self.assertLessEqual(rect.right(), outer.right() + 0.5, f"{what} : {rect} hors de {outer}")
        self.assertLessEqual(rect.bottom(), outer.bottom() + 0.5, f"{what} : {rect} hors de {outer}")

    # ── 1. Hauteur minimale de la fenêtre ────────────────────────────────
    def test_fenetre_tient_sur_un_portable_1366x768(self):
        source = MAIN_QML.read_text(encoding="utf-8")
        height = int(re.search(r"minimumHeight:\s*(\d+)", source).group(1))
        width = int(re.search(r"minimumWidth:\s*(\d+)", source).group(1))
        # 768 moins la barre des tâches et la barre de titre de Windows.
        self.assertLessEqual(height, 700)
        self.assertGreaterEqual(height, 600)
        self.assertLessEqual(width, LAPTOP[0])

    def test_pages_a_1366x728_sans_coupure(self):
        width, height = LAPTOP
        whole = QRectF(0, 0, width, height)
        # Synchronisation : titre entier, au-dessus des vidéos ; action visible.
        self.controller.currentPage = 2
        sync = self.controller.sync()
        saved = (sync._left, sync._right, sync._step, sync._sync_offset)
        sync._left, sync._right, sync._step, sync._sync_offset = "g.mp4", "d.mp4", 2, 14
        for signal in (sync.bothVideosSelectedChanged, sync.stepChanged, sync.syncOffsetChanged):
            signal.emit()
        try:
            window = self.open(vl.SYNC_QML, width, height)
            title = vl.find_visible(window, "syncPageTitle")
            button = vl.find_visible(window, "syncStepButton")
            self.assert_inside(title, whole, "titre de synchro")
            self.assert_inside(button, whole, "bouton d'étape de synchro")
            for frame in (i for i in vl.tree(window) if i.objectName() == "syncVideoFrame"):
                self.assertGreaterEqual(scene_rect(frame).top(), scene_rect(title).bottom(),
                                        "le titre passe sous la vidéo")
            window.close()
        finally:
            sync._left, sync._right, sync._step, sync._sync_offset = saved
            for signal in (sync.bothVideosSelectedChanged, sync.stepChanged, sync.syncOffsetChanged):
                signal.emit()
        # Calibration : l'action d'étape dans la fenêtre ; les aperçus
        # commencent à l'écran, la page défile déjà pour le reste.
        self.controller.currentPage = 3
        window = self.open(vl.CALIB_QML, width, height)
        self.assert_inside(vl.find_visible(window, "calibStepButton"), whole, "calibStepButton")
        scroll = window.findChild(QQuickItem, "calibrationScroll")
        for name in ("calibPreviewLeft", "calibPreviewRight"):
            item = vl.find_visible(window, name)
            self.assertIsNotNone(item, name)
            rect = scene_rect(item)
            self.assertLessEqual(rect.right(), width + 0.5, name)
            self.assertLess(rect.top() + item.height() / 3, scene_rect(scroll).bottom(), name)
        window.close()
        # Mesure : les deux vues et la fiche dans la fenêtre.
        self.controller.currentPage = 4
        window = self.open(vl.MEASURE_QML, width, height)
        for name in ("leftStereoView", "rightStereoView"):
            item = window.findChild(QQuickItem, name)
            self.assertIsNotNone(item, name)
            self.assert_inside(item, whole, name)
        window.close()

    # ── 2. Calibration ───────────────────────────────────────────────────
    def test_colonne_resultat_entiere_a_1920_et_2560(self):
        self.controller.currentPage = 3
        for width, height in WIDE_SIZES:
            window = self.open(vl.CALIB_QML, width, height)
            column = window.findChild(QQuickItem, "calibResultsColumn")
            self.assertTrue(column.isVisible(), f"résultats à droite à {width} px")
            bounds = scene_rect(column)
            self.assertLessEqual(bounds.right(), width + 0.5)
            outside = [
                (str(item.property("text") or item.objectName())[:40], scene_rect(item))
                for item in vl.tree(window)
                if item.isVisible() and item.width() > 0 and item.height() > 0
                and column.isAncestorOf(item)
                and scene_rect(item).right() > bounds.right() + 0.5
            ]
            self.assertEqual(outside, [], f"coupé à droite à {width} px")
            button = vl.find_visible(window, "calibrationGoToMeasureButton")
            self.assert_inside(button, bounds, f"bouton d'étape suivante à {width} px")
            window.close()

    def test_cameras_non_mesurees_separement_sous_un_resultat_stereo(self):
        self.controller.currentPage = 3
        calib = self.controller.calibration()
        self.assertGreaterEqual(calib.rmseStereo, 0)
        self.assertLess(calib.rmseLeft, 0)
        window = self.open(vl.CALIB_QML, *WIDE_SIZES[0])
        texts = [t for _i, t in shown_texts(window)]
        self.assertNotIn("En attente", texts)
        # Lot T6 : une caméra sans erreur propre n'a pas de ligne (deux lignes
        # « non mesurée séparément » poussaient les focales hors de l'écran).
        self.assertNotIn("non mesurée séparément", texts)
        self.assertIn("Les deux caméras", texts)
        window.close()

    def test_apercus_de_la_mire_au_milieu_de_la_fenetre_et_au_vrai_fps(self):
        self.controller.currentPage = 3
        calib, sync = self.controller.calibration(), self.controller.sync()
        saved_calib = (calib._left, calib._right)
        saved_sync = (sync._left, sync._right, sync._left_fps, sync._right_fps,
                      sync._left_fc, sync._right_fc, sync._left_in, sync._left_out,
                      sync._right_in, sync._right_out)
        left = "D:/terrain/LEFT_Runcam6_0004.MP4"
        right = "D:/terrain/RIGHT_Runcam6_0004.MP4"
        calib._left, calib._right = left, right
        sync._left, sync._right = left.replace("/", "\\"), right
        sync._left_fps, sync._right_fps = 59.94, 59.94
        sync._left_fc, sync._right_fc = 18750, 18752
        sync._left_in, sync._left_out = 1200, 9800
        sync._right_in, sync._right_out = 1202, 9802
        try:
            for signal in (calib.leftVideoChanged, calib.rightVideoChanged,
                           calib.bothVideosSelectedChanged, sync.leftVideoChanged,
                           sync.rightVideoChanged, sync.leftMetaChanged, sync.rightMetaChanged,
                           sync.leftInFrameChanged, sync.leftOutFrameChanged,
                           sync.rightInFrameChanged, sync.rightOutFrameChanged):
                signal.emit()
            window = self.open(vl.CALIB_QML, *WIDE_SIZES[0])
            player = window.findChild(QQuickItem, "calibPreviewLeftPlayer")
            self.assertIsNotNone(player)
            self.assertEqual(player.property("frame"), 5500)
            self.assertAlmostEqual(player.property("fps"), 59.94, places=2)
            self.assertEqual(player.property("frameCount"), 18750)
            right_player = window.findChild(QQuickItem, "calibPreviewRightPlayer")
            self.assertEqual(right_player.property("frame"), 5502)
            window.close()
        finally:
            calib._left, calib._right = saved_calib
            (sync._left, sync._right, sync._left_fps, sync._right_fps,
             sync._left_fc, sync._right_fc, sync._left_in, sync._left_out,
             sync._right_in, sync._right_out) = saved_sync
            for signal in (calib.leftVideoChanged, calib.rightVideoChanged,
                           calib.bothVideosSelectedChanged, sync.leftVideoChanged,
                           sync.rightVideoChanged, sync.leftMetaChanged, sync.rightMetaChanged):
                signal.emit()

    # ── 3. Synchronisation ───────────────────────────────────────────────
    def test_titre_de_synchro_sur_une_ligne(self):
        self.controller.currentPage = 2
        sync = self.controller.sync()
        saved = (sync._left, sync._right, sync._step, sync._sync_offset)
        sync._left, sync._right, sync._step, sync._sync_offset = "g.mp4", "d.mp4", 2, 14
        for signal in (sync.bothVideosSelectedChanged, sync.stepChanged, sync.syncOffsetChanged):
            signal.emit()
        try:
            for width, height in (LAPTOP, *WIDE_SIZES):
                window = self.open(vl.SYNC_QML, width, height)
                title = vl.find_visible(window, "syncPageTitle")
                self.assertEqual(title.property("text"), "Synchroniser la prise 3")
                self.assertEqual(title.property("lineCount"), 1, width)
                self.assertFalse(title.property("truncated"), f"titre coupé à {width} px")
                row = window.findChild(QQuickItem, "syncTitleRow")
                self.assertLessEqual(title.height(), row.height() + 0.5)
                window.close()
        finally:
            sync._left, sync._right, sync._step, sync._sync_offset = saved
            for signal in (sync.bothVideosSelectedChanged, sync.stepChanged, sync.syncOffsetChanged):
                signal.emit()

    # ── 4. Mesure : fiche, bandeau et registre ───────────────────────────
    def test_champ_espece_montre_un_nom_long_en_entier(self):
        # Tenu sur le champ unique de la fiche (lot U : le composant à part,
        # sans appelant, est supprimé). Fiche étroite : le nom commun passe à
        # la ligne, entier ; en saisie, le champ rend le texte tel quel.
        data = self.controller.data()
        saved = (data._draft_active, data._edit_species)
        data._draft_active = True
        data._edit_species = LONG_SPECIES
        data.draftChanged.emit()
        data.editSpeciesChanged.emit()
        try:
            window = self.open(panel("""
                FishWorkflowPanel { x: 8; y: 8; width: 150; height: 660 }
            """), *LAPTOP)
            field = window.findChild(QQuickItem, "speciesTaxonField")
            idle = window.findChild(QQuickItem, "taxonIdleText")
            shown = LONG_SPECIES.split(" (")[0]
            self.assertTrue(field.property("idleWrapped"))
            self.assertTrue(idle.isVisible())
            self.assertEqual(idle.property("text"), shown)
            self.assertGreaterEqual(idle.property("lineCount"), 2)
            self.assertFalse(idle.property("truncated"))
            box = scene_rect(idle.parentItem())
            self.assert_inside(idle, box, "nom d'espèce")
            self.assertGreaterEqual(scene_rect(idle).top(), box.top() - 0.5)
            # En saisie : le champ rend le texte tel quel, sans le doubler.
            window.findChild(QQuickItem, "taxonSearchInput").forceActiveFocus()
            QTest.qWait(250)
            self.assertFalse(field.property("idleWrapped"))
            self.assertFalse(idle.isVisible())
            self.assertEqual(field.property("inputText"), shown)
            window.close()
        finally:
            data._draft_active, data._edit_species = saved
            data.draftChanged.emit()
            data.editSpeciesChanged.emit()

    def test_nom_du_poisson_sur_deux_lignes_dans_le_panneau_lateral(self):
        data = self.controller.data()
        saved = (data._draft_active, data._edit_species)
        data._draft_active = True
        data._edit_species = LONG_SPECIES
        data.draftChanged.emit()
        data.editSpeciesChanged.emit()
        try:
            window = self.open(panel("""
                FishWorkflowPanel { x: 8; y: 8; width: Theme.measureWorkWidth - 16; height: 660 }
            """), *LAPTOP)
            # Lot U : le titre dit le poisson (« Nouveau poisson »), le nom
            # n'est écrit qu'une fois, dans le champ Espèce.
            title = window.findChild(QQuickItem, "fishNameTitle")
            self.assertEqual(title.property("text"), "Nouveau poisson")
            self.assertFalse(title.property("truncated"), "titre coupé à 1366 px")
            self.assertLessEqual(title.property("lineCount"), 2)
            # Le champ montre le nom commun en entier : sur sa ligne s'il
            # tient, sinon passé à la ligne ; le nom latin se lit dessous.
            field = vl.find_visible(window, "taxonSearchInput")
            self.assertEqual(field.property("text"), "poisson-ange impérial")
            idle = vl.find_visible(window, "taxonIdleText")
            if idle is None:
                self.assertLessEqual(field.property("contentWidth"), field.width() + 0.5,
                                     "nom du poisson coupé à 1366 px")
            else:
                self.assertFalse(idle.property("truncated"))
            window.close()
            # Fiche à sa borne basse : le nom long passe à la ligne, entier.
            window = self.open(panel("""
                FishWorkflowPanel { x: 8; y: 8; width: 150; height: 660 }
            """), *LAPTOP)
            idle = vl.find_visible(window, "taxonIdleText")
            self.assertIsNotNone(idle, "le champ espèce montre le nom long en entier")
            self.assertEqual(idle.property("text"), "poisson-ange impérial")
            self.assertGreater(idle.property("lineCount"), 1)
            self.assertFalse(idle.property("truncated"))
            window.close()
        finally:
            data._draft_active, data._edit_species = saved
            data.draftChanged.emit()
            data.editSpeciesChanged.emit()

    def test_bandeau_d_etat_contenu_dans_l_en_tete(self):
        self.controller.currentPage = 4
        data = self.controller.data()
        saved = data._status
        data._status = "Sélection retirée - clic droit sur le poisson suivant"
        data.statusTextChanged.emit()
        try:
            window = self.open(vl.MEASURE_QML, *LAPTOP)
            chip = vl.find_visible(window, "measureStatusChip")
            self.assertIsNotNone(chip)
            label = window.findChild(QQuickItem, "measureStatusText")
            self.assertLessEqual(label.property("lineCount"), 2)
            chip_rect = scene_rect(chip)
            text_rect = label.mapRectToScene(QRectF(0, 0, label.width(), label.property("contentHeight")))
            self.assertGreaterEqual(text_rect.top(), chip_rect.top() - 0.5)
            self.assertLessEqual(text_rect.bottom(), chip_rect.bottom() + 0.5, "le texte sort du bandeau")
            # Le message est en surimpression, dans le coin haut droit des
            # vues : il reste dans la vue, sans couvrir son étiquette.
            frame = scene_rect(window.findChild(QQuickItem, "measureViewsFrame"))
            self.assertGreaterEqual(chip_rect.left(), frame.left())
            self.assertLessEqual(chip_rect.right(), frame.right() + 0.5)
            self.assertGreaterEqual(chip_rect.top(), frame.top())
            self.assertLessEqual(chip_rect.bottom(), frame.top() + 0.3 * frame.height())
            for badge in vl.tree(window):
                if badge.objectName() == "viewSideBadge" and badge.isVisible():
                    self.assertFalse(scene_rect(badge).intersects(chip_rect), "étiquette couverte")
            window.close()
        finally:
            data._status = saved
            data.statusTextChanged.emit()

    def registry_rows(self):
        return [
            {"ann_id": "a1", "species": "Zebrasoma scopas", "genus": "Zebrasoma",
             "family": "Acanthuridae", "measurement_mm": 151.0, "frame_index": 9060},
            {"ann_id": "a2", "species": "Naso elegans", "genus": "Naso",
             "family": "Acanthuridae", "measurement_mm": 318.0, "frame_index": 9060},
        ]

    def test_registre_nom_commun_puis_latin_et_virgule_decimale(self):
        data = self.controller.data()
        saved_options = data._species_options
        data._species_options = [data.naLabel, "Chirurgien à brosse jaune (Zebrasoma scopas)"]
        data.speciesOptionsChanged.emit()
        data._registry.set_rows(self.registry_rows())
        data.registryChanged.emit()
        try:
            for dense in ("false", "true"):
                window = self.open(panel("""
                    CompactRegistryPanel { anchors.fill: parent; anchors.margins: 8; dense: %s }
                """ % dense), 900 if dense == "true" else 260, 520)
                texts = [t for _i, t in shown_texts(window)]
                self.assertIn("Chirurgien à brosse jaune", texts, dense)
                self.assertIn("Zebrasoma scopas", texts, dense)
                self.assertIn("Naso elegans", texts, dense)
                self.assertIn("151,0 mm", texts, dense)
                self.assertNotIn("151.0 mm", texts, dense)
                items = {t: i for i, t in shown_texts(window)}
                common, latin = items["Chirurgien à brosse jaune"], items["Zebrasoma scopas"]
                if dense == "true":
                    # Tableau quadrillé du tiroir (commit 4173ac7, demande de
                    # Thomas) : le nom commun d'abord, le latin dans sa
                    # colonne « Nom latin », à droite, sur la même ligne.
                    self.assertGreaterEqual(scene_rect(latin).left(), scene_rect(common).right(),
                                            "le nom latin vient après le nom commun")
                    self.assertAlmostEqual(scene_rect(latin).center().y(),
                                           scene_rect(common).center().y(), delta=1.0)
                else:
                    self.assertGreater(scene_rect(latin).top(), scene_rect(common).top(),
                                       "le nom latin vient sous le nom commun")
                self.assertTrue(latin.property("font").italic())
                if dense == "true":
                    # Lot U : deux tailles dans tout le tableau (les en-têtes,
                    # le reste). Le latin s'y distingue par l'italique et le gris.
                    self.assertEqual(latin.property("font").pixelSize(), common.property("font").pixelSize())
                    self.assertEqual(latin.property("color"), self._eval(window, "Theme.textMuted"))
                    self.assertEqual(common.property("color"), self._eval(window, "Theme.text"))
                else:
                    self.assertLess(latin.property("font").pixelSize(), common.property("font").pixelSize())
                # Sans nom commun connu : le latin seul, en italique.
                self.assertTrue(items["Naso elegans"].property("font").italic())
                window.close()
        finally:
            data._species_options = saved_options
            data.speciesOptionsChanged.emit()
            data._registry.set_rows([])
            data.registryChanged.emit()

    # ── 5. Nombres en français ───────────────────────────────────────────
    def test_nombres_affiches_avec_une_virgule(self):
        self.assertEqual(decimal(0.5641, 3), "0,564")
        self.assertEqual(decimal(786.55, 2), "786,55")
        calib = self.controller.calibration()
        # Lot R : l'erreur de calibration au même arrondi partout (0,56 px).
        self.assertIn("0,56 px", calib.calibSummary)
        self.assertNotIn("0,564", calib.calibSummary)
        self.assertNotRegex(calib.rotationDetail, DECIMAL_POINT)
        self.controller.currentPage = 3
        for width, height in (LAPTOP, *WIDE_SIZES):
            window = self.open(vl.CALIB_QML, width, height)
            texts = [t for _i, t in shown_texts(window)]
            with_point = [t for t in texts if DECIMAL_POINT.search(t)]
            self.assertEqual(with_point, [], f"point décimal affiché à {width} px")
            # Juge du 07/12/2026 : l'erreur était dite quatre fois (titre,
            # en-tête, résumé, tuile). Une seule, à la virgule.
            self.assertEqual([t for t in texts if "0,56" in t], ["0,56 px"], texts)
            self.assertIn("786,55 mm", texts)
            window.close()


if __name__ == "__main__":
    unittest.main()
