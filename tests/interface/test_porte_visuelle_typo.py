"""Porte visuelle du 28/10/2026, juge n° 2 : typographie, onglets, action principale.

« Tout entre 11 et 14 px, pattes de mouche sur un 27 pouces », « police
système », « onglets minuscules et dispersés », « tout est gris ou en attente,
je ne sais pas sur quoi cliquer ». On charge ici la vraie fenêtre `Main.qml`
(avec IBM Plex livrée dans resources/fonts) aux trois tailles du cadrage et on
mesure : l'échelle du thème, la taille des textes visibles de Sessions,
Synchronisation et Calibration, les onglets, et l'unique bouton bleu plein de
l'étape en cours.
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import test_video_layout_qml as vl  # noqa: E402
from PySide6.QtCore import QPointF, QUrl  # noqa: E402
from PySide6.QtGui import QFont, QFontInfo  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

SIZES = ((1366, 768), (1920, 1080), (2560, 1440))
ACCENT = "#2563eb"
DANGER = "#f87171"
MONO = re.compile(r"consol|mono|courier", re.IGNORECASE)
PAGES = {"Sessions": 7, "Synchronisation": 2, "Calibration": 3}


def shown(item):
    """Visible et opaque, parents compris."""
    while item is not None:
        if not item.isVisible() or item.opacity() < 0.5:
            return False
        item = item.parentItem()
    return True


def visible_texts(window):
    return [i for i in vl.tree(window)
            if i.inherits("QQuickText") and shown(i) and str(i.property("text") or "").strip()
            and i.width() > 0]


def named(window, name):
    return [i for i in vl.tree(window) if i.objectName() == name and shown(i)]


class TypographieEchelleTest(unittest.TestCase):
    report: dict = {}

    @classmethod
    def setUpClass(cls):
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        vl.app_main._load_bundled_fonts(vl.APP_ROOT / "resources" / "fonts")
        cls.sans = vl.app_main._pick_font_family(["IBM Plex Sans", "Segoe UI"], "Segoe UI")
        cls.mono = vl.app_main._pick_font_family(["IBM Plex Mono", "Consolas"], "Consolas")
        cls.engine.rootContext().setContextProperty("AppSansFont", cls.sans)
        cls.engine.rootContext().setContextProperty("AppMonoFont", cls.mono)
        cls.qml_main = vl.APP_ROOT / "qml" / "Main.qml"

    @classmethod
    def tearDownClass(cls):
        if cls.report:
            print("\nTailles de texte mesurées (px) :", flush=True)
            for key in sorted(cls.report):
                print(f"  {key}: {cls.report[key]}", flush=True)
        vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def setUp(self):
        self.warnings.clear()
        calib = self.controller.calibration()
        sync = self.controller.sync()
        self._saved = (calib._left, calib._right, sync._left, sync._right, sync._step)

    def tearDown(self):
        calib = self.controller.calibration()
        sync = self.controller.sync()
        calib._left, calib._right, sync._left, sync._right, sync._step = self._saved
        calib.leftVideoChanged.emit()
        calib.rightVideoChanged.emit()
        calib.bothVideosSelectedChanged.emit()
        sync.bothVideosSelectedChanged.emit()
        sync.stepChanged.emit()

    # ── outils ───────────────────────────────────────────────────────────
    def main_window(self, width, height, page):
        self.controller.currentPage = page
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.qml_main)))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        window.setProperty("visibility", 2)  # fenêtrée
        window.setWidth(width)
        window.setHeight(height)
        window.show()
        QTest.qWait(600)
        return window

    def theme(self, window):
        return vl.VideoLayoutQmlTest._eval(self, window, "Theme")

    def set_calib_videos(self, on):
        if not on:
            # La page Calibration reprend sinon la paire de la synchro
            # (videos.txt) à son ouverture.
            from src.util import paths

            self.set_sync_videos(False)
            paths.cam_param("videos.txt").unlink(missing_ok=True)
        calib = self.controller.calibration()
        calib._left, calib._right = ("g.mp4", "d.mp4") if on else ("", "")
        if on:
            # Lot T : « Lancer » demande la mire synchronisée (règle de la
            # session) ; la page relit l'état de la synchro à son ouverture.
            from src.util import npy_io, paths

            paths.ensure_camera_params_dir()
            for name in ("videos.txt", "sync_frames.npy"):
                self.addCleanup(paths.cam_param(name).unlink, missing_ok=True)
            paths.cam_param("videos.txt").write_text("g.mp4\nd.mp4\n", encoding="utf-8")
            npy_io.save_int1d(str(paths.cam_param("sync_frames.npy")), [0, 0])
        calib.leftVideoChanged.emit()
        calib.rightVideoChanged.emit()
        calib.bothVideosSelectedChanged.emit()
        calib._refresh_sync_state()

    def set_sync_videos(self, on, step=0):
        sync = self.controller.sync()
        sync._left, sync._right = ("g.mp4", "d.mp4") if on else ("", "")
        sync._step = step
        sync.bothVideosSelectedChanged.emit()
        sync.leftVideoChanged.emit()
        sync.rightVideoChanged.emit()
        sync.stepChanged.emit()

    def solid_primaries(self, window):
        return [i for i in vl.tree(window)
                if i.property("_solid") is True and shown(i) and i.width() > 0]

    # ── échelle ──────────────────────────────────────────────────────────
    def test_echelle_suit_la_largeur_de_la_fenetre(self):
        # Règle du 07/12/2026 (écran de 3440 px à 100 % : « tout est gros ») :
        # 1,0 jusqu'à 1600 px, 1,05 à 1920, 1,1 à 2560 et au-delà.
        expected = {1366: 1.0, 1920: 1.05, 2560: 1.1}
        for width, height in SIZES:
            window = self.main_window(width, height, 0)
            theme = self.theme(window)
            scale = theme.property("uiScale")
            self.assertAlmostEqual(scale, expected[width], places=3, msg=f"{width}: échelle {scale}")
            sizes = {k: theme.property(k) for k in
                     ("fzXs", "fzSm", "fzBase", "fzMd", "fzRead", "fzLg", "fzXl", "fontHero", "fzTab")}
            self.report[f"jetons {width}"] = sizes
            self.assertGreaterEqual(min(sizes.values()), 12, width)
            self.assertGreaterEqual(sizes["fontHero"], 28, width)
            # Chaque jeton = taille dessinée pour 1366 × échelle, arrondie.
            for key, ref in (("fzBase", 13), ("fzMd", 14), ("fzRead", 15), ("fontHero", 32)):
                self.assertEqual(sizes[key], round(ref * expected[width] + 1e-9), f"{width} {key}")
            self.assertEqual(theme.property("controlH"), round(32 * expected[width] + 1e-9), width)
            if width == 1366:
                # 1366 × 768 inchangé : les tailles dessinées pour lui.
                self.assertEqual((sizes["fzBase"], sizes["fzMd"], sizes["fontHero"]), (13, 14, 32))
            # Au-delà de 2560 (3440 × 1440 à 100 %), le texte ne grossit plus.
            scale_for = QQmlExpression(qmlContext(window.contentItem()), theme,
                                       "[scaleForWidth(1600), scaleForWidth(2560), "
                                       "scaleForWidth(3440), scaleForWidth(5120)].join(';')").evaluate()[0]
            self.assertEqual([round(float(v), 3) for v in str(scale_for).split(";")], [1.0, 1.1, 1.1, 1.1])
            window.close()

    # ── police ───────────────────────────────────────────────────────────
    def test_police_ibm_plex_rendue(self):
        self.assertEqual(self.sans, "IBM Plex Sans", "resources/fonts doit être chargée")
        self.assertEqual(QFontInfo(QFont("IBM Plex Sans")).family(), "IBM Plex Sans")
        window = self.main_window(1366, 768, 3)
        self.assertEqual(self.theme(window).property("fontFamily"), "IBM Plex Sans")
        families = Counter(t.property("font").family() for t in visible_texts(window))
        self.assertEqual(families.most_common(1)[0][0], "IBM Plex Sans", families)
        window.close()

    # ── aucun texte sous 12 px ; texte courant ≥ 15 px à 1920 ────────────
    def test_aucun_texte_sous_12_px_et_texte_courant_lisible(self):
        self.set_calib_videos(True)
        self.set_sync_videos(True, step=2)
        for width, height in SIZES:
            for label, page in PAGES.items():
                window = self.main_window(width, height, page)
                texts = visible_texts(window)
                self.assertTrue(texts, label)
                small = sorted({(t.property("font").pixelSize(), str(t.property("text"))[:40])
                                for t in texts if t.property("font").pixelSize() < 12})
                self.assertEqual(small, [], f"{label} {width}")
                # Taille dominante pondérée par le nombre de caractères. La
                # barre de menus, seule exclue jusqu'ici, n'existe plus : ses
                # menus sont repliés dans un bouton. Onglets et session,
                # comptés avant, le restent dans la barre unique du haut.
                weights = Counter()
                for t in texts:
                    weights[t.property("font").pixelSize()] += len(str(t.property("text")))
                total = sum(weights.values())
                acc, median = 0, 0
                for size in sorted(weights):
                    acc += weights[size]
                    if acc >= total / 2:
                        median = size
                        break
                self.report[f"{label} {width}"] = (
                    f"médiane {median} px, min {min(weights)} px, max {max(weights)} px")
                if width >= 1920:
                    self.assertGreaterEqual(median, 15, f"{label} {width} : {sorted(weights.items())}")
                window.close()

    # ── onglets ──────────────────────────────────────────────────────────
    def test_onglets_lisibles_groupes_a_gauche_et_actif_marque(self):
        for width, height in SIZES:
            window = self.main_window(width, height, 3)
            tabs = sorted(named(window, "mainTab"), key=lambda t: t.mapToScene(QPointF(0, 0)).x())
            # Lot S : cinq onglets (Accueil retiré, Machine dans le menu Outils).
            self.assertGreaterEqual(len(tabs), 5)
            self.assertNotIn("Accueil", [t.property("text") for t in tabs])
            self.assertNotIn("Machine", [t.property("text") for t in tabs])
            labels = [[c for c in t.findChildren(QQuickItem) if c.objectName() == "mainTabLabel"][0]
                      for t in tabs]
            for lab in labels:
                self.assertGreaterEqual(lab.property("font").pixelSize(), 15, width)
            # Regroupés à gauche, sans étirement : même retrait dans chaque
            # onglet, onglets jointifs, le dernier finit avant les 3/4.
            pads = {round(lab.mapToItem(tab, QPointF(0, 0)).x()) for lab, tab in zip(labels, tabs)}
            self.assertEqual(len(pads), 1, pads)
            for a, b in zip(tabs, tabs[1:]):
                gap = b.mapToScene(QPointF(0, 0)).x() - a.mapToScene(QPointF(a.width(), 0)).x()
                self.assertAlmostEqual(gap, 0, delta=1)
            right = tabs[-1].mapToScene(QPointF(tabs[-1].width(), 0)).x()
            self.assertLess(right, width * 0.75, width)
            # Onglet actif : deux signes (texte plein et graissé + trait 3 px).
            active = [lab for lab in labels if lab.property("text") == "Calibration"][0]
            other = [lab for lab in labels if lab.property("text") == "Mesure"][0]
            self.assertEqual(active.property("color").name(), "#e6edf3")
            self.assertEqual(active.property("font").weight(), QFont.Weight.DemiBold)
            self.assertNotEqual(other.property("color").name(), "#e6edf3")
            QTest.qWait(250)
            bar = named(window, "mainTabIndicator")[0]
            self.assertEqual(round(bar.height()), 3)
            # Le trait glisse (Behavior on x, 200 ms) chaque fois que la barre
            # se repose ; suite complète chargée, 250 ms ne suffisaient pas
            # toujours (516 au lieu de 621, 29/11). On attend qu'il s'arrête,
            # 2 s au plus, puis la même exigence.
            target = active.mapToScene(QPointF(0, 0)).x()
            for _ in range(100):
                if abs(bar.mapToScene(QPointF(0, 0)).x() - target) <= 1.5:
                    break
                QTest.qWait(20)
                target = active.mapToScene(QPointF(0, 0)).x()
            x = bar.mapToScene(QPointF(0, 0)).x()
            self.assertAlmostEqual(x, active.mapToScene(QPointF(0, 0)).x(), delta=1.5)
            self.assertAlmostEqual(bar.width(), active.width(), delta=1.5)
            window.close()

    # ── Calibration : action principale et raison écrite ─────────────────
    def test_calibration_sans_video_etat_vide_et_import_bleu(self):
        self.set_calib_videos(False)
        for width, height in SIZES:
            window = self.main_window(width, height, 3)
            empty = named(window, "calibEmptyState")
            self.assertEqual(len(empty), 1, width)
            button = named(window, "calibImportButton")[0]
            self.assertEqual(button.property("text"), "Importer les vidéos de la mire")
            self.assertTrue(button.property("actionable"))
            self.assertEqual(button.property("color").name(), ACCENT)
            # Les deux cadres vides ne se voient plus derrière l'état vide.
            self.assertEqual(named(window, "calibPreviewLeft"), [])
            self.assertEqual([b.objectName() for b in self.solid_primaries(window)],
                             ["calibImportButton"], "un seul bouton bleu plein")
            window.close()

    def test_calibration_lancer_en_bleu_et_raison_sous_passer_a_la_mesure(self):
        self.set_calib_videos(True)
        for width, height in SIZES:
            window = self.main_window(width, height, 3)
            step = named(window, "calibStepButton")[0]
            self.assertEqual(step.property("text"), "Lancer la calibration")
            self.assertTrue(step.property("actionable"), "jamais désactivé sans raison")
            self.assertEqual(step.property("color").name(), ACCENT)
            self.assertEqual([b.objectName() for b in self.solid_primaries(window)],
                             ["calibStepButton"], "un seul bouton bleu plein")
            go = [i for i in vl.tree(window) if i.objectName() == "calibrationGoToMeasureButton"
                  and i.isVisible()][0]
            self.assertFalse(go.property("actionable"))
            self.assertEqual(go.property("text"), "Passer à la mesure")
            reason = [i for i in vl.tree(window) if i.objectName() == "calibrationGoToMeasureReason"
                      and i.isVisible()]
            self.assertEqual(len(reason), 1, "la raison est écrite sous le bouton")
            self.assertEqual(reason[0].property("text"), "Calibrez d'abord la mire.")
            self.assertGreaterEqual(reason[0].property("font").pixelSize(), 14)
            # Sans résultat, pastilles « En attente » neutres, jamais rouges.
            pills = [i for i in vl.tree(window) if i.objectName() == "rmseQualityPill" and i.isVisible()]
            self.assertTrue(pills)
            for pill in pills:
                self.assertTrue(pill.property("pending"))
                border = QQmlExpression(qmlContext(pill), pill, "border.color").evaluate()
                border = border[0] if isinstance(border, tuple) else border
                self.assertNotEqual(border.name(), DANGER)
                word = [c for c in pill.findChildren(QQuickItem) if c.inherits("QQuickText")][0]
                self.assertEqual(word.property("text"), "En attente")
                self.assertNotEqual(word.property("color").name(), DANGER)
            texts = [str(t.property("text")) for t in visible_texts(window)]
            self.assertFalse([t for t in texts if "→" in t], "flèches tapées en texte")
            window.close()

    # ── Synchronisation ──────────────────────────────────────────────────
    def test_synchronisation_etat_vide_puis_action_de_l_etape(self):
        self.set_sync_videos(False)
        window = self.main_window(1366, 768, 2)
        self.assertEqual(len(named(window, "syncEmptyState")), 1)
        choose = named(window, "syncChooseVideosButton")[0]
        self.assertEqual(choose.property("color").name(), ACCENT)
        self.assertEqual(choose.property("text"), "Choisir les deux vidéos")
        self.assertEqual([b.objectName() for b in self.solid_primaries(window)],
                         ["syncChooseVideosButton"])
        window.close()
        # Le faux contexte actif est une prise : son étape suivante est la
        # mesure, pas la calibration (celle-ci ne vaut que pour la mire).
        for step, text in ((0, "Détecter le flash"), (2, "Mesurer la prise 3")):
            self.set_sync_videos(True, step=step)
            for width, height in SIZES:
                window = self.main_window(width, height, 2)
                button = named(window, "syncStepButton")
                self.assertEqual(len(button), 1, width)
                self.assertEqual(button[0].property("text"), text)
                self.assertEqual(button[0].property("color").name(), ACCENT)
                self.assertEqual([b.objectName() for b in self.solid_primaries(window)],
                                 ["syncStepButton"], f"{width} étape {step}")
                window.close()

    def test_synchronisation_fenetre_et_temps_en_police_de_l_interface(self):
        self.set_sync_videos(True, step=2)
        self.controller.sync()._left_fc = self.controller.sync()._right_fc = 900
        self.controller.sync().leftMetaChanged.emit()
        try:
            window = self.main_window(1920, 1080, 2)
            values = [i for i in vl.tree(window) if i.objectName() == "timelineWindowValue"
                      and i.isVisible()]
            self.assertTrue(values)
            for v in values:
                self.assertTrue(v.property("text").startswith("± "))
                self.assertFalse(MONO.search(v.property("font").family()), v.property("font").family())
                self.assertGreaterEqual(v.property("font").pixelSize(), 15)
            mono = [str(t.property("text")) for t in visible_texts(window)
                    if MONO.search(t.property("font").family())]
            self.assertEqual(mono, [], "plus de chasse fixe en Synchronisation")
            window.close()
        finally:
            self.controller.sync()._left_fc = self.controller.sync()._right_fc = 0
            self.controller.sync().leftMetaChanged.emit()


if __name__ == "__main__":
    unittest.main()
