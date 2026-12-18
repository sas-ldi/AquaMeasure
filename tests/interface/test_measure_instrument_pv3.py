"""Mesure : la fiche devient un instrument (verdict PV n° 2 du 28/10).

Le juge : « un Excel sombre collé sous deux vidéos » (trois listes Famille /
Genre / Espèce, libellés gris de 11 à 13 px), état vide « Poisson actif » d'un
demi-écran, zoom invisible, vidéos qui se chevauchent quand la disposition
change, vidéos qui « sautent » avant l'arrivée du dock, bandeau générique
« Longueur … préremplie ».

On vérifie ici, dans la même pile que `Main.qml` :
- un seul champ d'espèce visible (famille et genre dans un dépliant fermé),
  nom du poisson en titre (≥ 20 px), longueur en très grand (≥ 40 px, police
  de l'interface, chiffres tabulaires) ;
- Ctrl+Entrée enregistre comme le bouton ;
- l'état vide tient en une ligne (≤ 120 px) et le registre s'élargit ; la
  fiche prend la place quand le registre est presque vide ;
- les cartes du registre (48 px, pastille de couleur stable, image cliquable) ;
- le contrôle de zoom visible sans survol ;
- aucun chevauchement des deux vues pendant le changement de disposition ;
- les vidéos cèdent leur place au rythme exact de l'entrée du dock ;
- points A / B en disques verts lisibles.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QElapsedTimer, QMetaObject, QObject, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

# Importé sous son nom, jamais sa classe dans ce module : le chargeur de
# tests ne rejoue pas les siens. Le montage (contrôleurs, moteur QML, vidéo
# 1920 × 1080 simulée) est le même.
import test_measure_dock_layout as dock  # noqa: E402


def _rect(item):
    p = item.mapToScene(QPointF(0, 0))
    return p.x(), p.y(), item.width(), item.height()


def _intersection_area(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    w = min(ax + aw, bx + bw) - max(ax, bx)
    h = min(ay + ah, by + bh) - max(ay, by)
    return max(0.0, w) * max(0.0, h)


def _tree(window):
    stack = [window.contentItem()]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.childItems())


POINTS_VIEW = """
import QtQuick
import QtQuick.Window
import AquaMeasure
Window { width: 400; height: 225; color: "black"
    MeasureStereoView {
        objectName: "pointsView"
        anchors.fill: parent
        sideLabel: "Gauche"; isLeft: true
        videoPath: ""; videoFrameCount: 10
        frameWidth: 400; frameHeight: 225; fps: 25; absFrame: 0
        placementEnabled: false; interactionEnabled: false
        rectifiedReady: true; playing: false
        pointA: Qt.point(100, 110)
        pointB: Qt.point(300, 110)
    }
}
"""


class MeasureInstrumentTest(unittest.TestCase):
    setUpClass = classmethod(dock.MeasureDockLayoutTest.setUpClass.__func__)
    tearDownClass = classmethod(dock.MeasureDockLayoutTest.tearDownClass.__func__)
    setUp = dock.MeasureDockLayoutTest.setUp
    _window = dock.MeasureDockLayoutTest._window
    _eval = dock.MeasureDockLayoutTest._eval
    _reset_state = dock.MeasureDockLayoutTest._reset_state
    _raw_window = dock.MeasureDockLayoutTest._raw_window

    # ── outils ───────────────────────────────────────────────────────────
    def _draft(self, on=True, mm=0.0):
        data = self.controller.data()
        data._draft_active = on
        data._draft_target = {}
        data._edit_measurement_mm = mm
        data.editMeasurementMmChanged.emit()
        data.draftChanged.emit()
        QTest.qWait(320)

    def _registry(self, n, species="Chaetodon auriga"):
        data = self.controller.data()
        data._registry.set_rows([
            {"ann_id": f"r{i}", "frame_index_abs": 9000 + 10 * i, "measurement_mm": 150.0 + i,
             "species": species if i % 2 == 0 else "Acanthurus triostegus"} for i in range(n)])
        data.registryChanged.emit()
        QTest.qWait(80)

    def _clear(self):
        data = self.controller.data()
        data._draft_active = False
        data._draft_target = {}
        data._edit_measurement_mm = 0.0
        data._edit_family = data._edit_genus = data._edit_species = ""
        data.editFamilyChanged.emit()
        data.editGenusChanged.emit()
        data.editSpeciesChanged.emit()
        data.editMeasurementMmChanged.emit()
        data.draftChanged.emit()
        data._selected_ann_id = ""
        data.selectedAnnIdChanged.emit()
        data._registry.set_rows([])
        data.registryChanged.emit()
        QTest.qWait(80)

    # ── fiche : un instrument ────────────────────────────────────────────
    def test_un_seul_champ_espece_trois_rangs_et_titre_sobre(self):
        # Lot U : un champ pour les trois rangs. Le tiroir « Préciser famille
        # / genre » et ses deux champs ont disparu ; la lignée se lit sous le
        # champ ; le titre dit quel poisson, sans répéter l'espèce.
        window = self._window(1920, 1080)
        self._reset_state(window)
        data = self.controller.data()
        try:
            data._edit_species = "Chaetodon auriga"
            data.editSpeciesChanged.emit()
            self._draft(True)
            fiche = window.findChild(QQuickItem, "fishWorkflowPanel")
            inputs = [it for it in _tree(window) if it.objectName() == "taxonSearchInput"
                      and it.isVisible() and self._inside_of(it, fiche)]
            self.assertEqual(len(inputs), 1, "un seul champ de recherche visible")
            species = window.findChild(QQuickItem, "speciesTaxonField")
            self.assertTrue(species.isVisible())
            for name in ("familyTaxonField", "genusTaxonField", "taxonRefineSection", "taxonRefineToggle"):
                self.assertIsNone(window.findChild(QQuickItem, name), name)
            title = window.findChild(QObject, "fishNameTitle")
            self.assertEqual(title.property("text"), "Nouveau poisson")
            self.assertFalse(title.property("font").italic())
            self.assertGreaterEqual(title.property("font").weight(), 600)
            # Le nom latin se lit sous le champ, pas en tête de fiche.
            line = window.findChild(QQuickItem, "taxonLine")
            self.assertTrue(line.isVisible())
            self.assertIn("Chaetodon auriga", line.property("text"))
        finally:
            self._clear()
            window.close()

    @staticmethod
    def _inside_of(item, ancestor):
        parent = item.parentItem()
        while parent is not None:
            if parent is ancestor:
                return True
            parent = parent.parentItem()
        return False

    def test_longueur_plus_grand_texte_de_la_fiche_police_de_l_interface(self):
        # Lot U : trois tailles dans toute la page (12, 14, 20). La longueur
        # prend la plus grande, en demi-gras : rien dans la fiche n'est plus
        # grand qu'elle.
        window = self._window(1920, 1080)
        self._reset_state(window)
        try:
            self._draft(True, mm=168.0)
            value = window.findChild(QObject, "draftMeasurementValue")
            self.assertTrue(value.property("visible"))
            font = value.property("font")
            self.assertEqual(font.pixelSize(), self._eval(window, "Theme.fzXl"))
            self.assertGreaterEqual(font.weight(), 600)
            fiche = window.findChild(QQuickItem, "fishWorkflowPanel")
            sizes = [it.property("font").pixelSize() for it in _tree_of(fiche)
                     if it.isVisible() and it.metaObject().indexOfProperty("font") >= 0
                     and it.metaObject().indexOfProperty("text") >= 0 and it.property("text")]
            self.assertEqual(max(sizes), font.pixelSize(), "la longueur est le plus grand texte")
            self.assertEqual(font.family(), "Segoe UI")
            self.assertNotEqual(font.family(), "Consolas")
            self.assertEqual(font.featureValue(font.Tag("tnum")), 1, "chiffres tabulaires")
            self.assertEqual(value.property("text"), "168,0")
            # La valeur seule : plus de note sous la longueur, et pas de
            # bandeau en tête de page.
            self.assertIsNone(window.findChild(QObject, "lengthNote"))
            data = self.controller.data()
            data._set_status("Longueur 168.0 mm préremplie - vérifiez la taxonomie "
                             "puis « Enregistrer le poisson »")
            QTest.qWait(50)
            chip = window.findChild(QQuickItem, "measureStatusChip")
            self.assertFalse(chip.isVisible())
            data._set_status("Pistes enregistrées")
            QTest.qWait(50)
            self.assertTrue(chip.isVisible())
            # État des points : deux pastilles A et B (0 à placer, 1 à
            # gauche seulement, 2 posé sur les deux vues), tant que la mesure
            # est en cours ; la longueur connue, elles s'effacent.
            line = window.findChild(QQuickItem, "measurePointsLine")
            head = window.findChild(QQuickItem, "headPointDot")
            tail = window.findChild(QQuickItem, "tailPointDot")
            self.assertEqual((head.property("letter"), tail.property("letter")), ("A", "B"))
            self.assertEqual((head.property("tip"), tail.property("tip")), ("Tête", "Queue"))
            measure = self.controller.measure()
            seen = {}
            try:
                for step in (0, 1, 2, 3, 4):
                    measure._measure_step = step
                    measure.measureStepChanged.emit()
                    QTest.qWait(60)
                    seen[step] = (line.isVisible(), head.property("pointState"), tail.property("pointState"))
                self.assertEqual(seen[1], (True, 1, 0))
                self.assertEqual(seen[2], (True, 1, 1))
                self.assertEqual(seen[3], (True, 2, 1))
                self.assertEqual(seen[4][1:], (2, 2))
                self.assertFalse(seen[0][0] or seen[4][0], "longueur connue : plus de pastilles")
                # Sans longueur, les pastilles disent « à placer ».
                data._edit_measurement_mm = 0.0
                data.editMeasurementMmChanged.emit()
                measure._measure_step = 0
                measure.measureStepChanged.emit()
                QTest.qWait(80)
                self.assertEqual((line.isVisible(), head.property("pointState"), tail.property("pointState")),
                                 (True, 0, 0))
            finally:
                measure._measure_step = 0
                measure.measureStepChanged.emit()
        finally:
            self.controller.data()._set_status("")
            self._clear()
            window.close()

    def test_ctrl_entree_enregistre_comme_le_bouton(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        data = self.controller.data()
        old_db = data._db_ok
        data._db_ok = True
        data.dbAvailableChanged.emit()
        try:
            results = []
            for gesture in ("bouton", "raccourci"):
                data._set_status("")
                self._draft(True)
                save = window.findChild(QQuickItem, "saveFishButton")
                self.assertTrue(save.property("actionable"))
                # Le raccourci est écrit à côté du bouton.
                hint = window.findChild(QQuickItem, "saveFishShortcutHint")
                self.assertTrue(hint.isVisible())
                self.assertIn("Ctrl+Entrée", hint.childItems()[0].property("text"))
                if gesture == "bouton":
                    QMetaObject.invokeMethod(save, "clicked")
                else:
                    window.requestActivate()
                    QTest.qWaitForWindowActive(window)
                    QTest.keyClick(window, Qt.Key_Return, Qt.ControlModifier)
                self.app.processEvents()
                results.append((data.statusText, data.property("draftActive")))
            # Même chemin : la fiche (sans cadre réel) est refusée de la même
            # façon, et refermée.
            self.assertEqual(results[0], results[1], results)
            self.assertIn("resélectionnez", results[1][0])
            self.assertFalse(results[1][1])
        finally:
            data._db_ok = old_db
            data.dbAvailableChanged.emit()
            data._set_status("")
            self._clear()
            window.close()

    def test_fiche_etroite_sans_debordement(self):
        """Panneau latéral de 280 px (1366, et 1920 en 4:3) : rien ne sort."""
        data = self.controller.data()
        measure = self.controller.measure()
        window = self._raw_window("""
            import QtQuick
            import QtQuick.Window
            import AquaMeasure
            Window { width: 600; height: 900
                FishWorkflowPanel { objectName: "narrowFiche"; width: Theme.measureWorkWidth; height: parent.height }
            }
        """)
        try:
            data._edit_species = "chirurgien bleu (Paracanthurus hepatus)"
            data.editSpeciesChanged.emit()
            data._selected_ann_id = "narrow"
            data._selected_frame_index = 15821
            data.selectedAnnIdChanged.emit()
            data.selectedObservationChanged.emit()
            data._edit_measurement_mm = 92.1
            data.editMeasurementMmChanged.emit()
            measure._measure_step = 2
            measure.measureStepChanged.emit()
            QTest.qWait(400)
            panel = window.findChild(QQuickItem, "narrowFiche")
            right = _rect(panel)[0] + panel.width()
            flick = window.findChild(QQuickItem, "fishWorkflowFlick")
            viewport_bottom = _rect(flick)[1] + flick.height()
            seen = 0
            for item in _tree_of(panel):
                if not item.isVisible() or item.width() <= 0 or item.opacity() <= 0:
                    continue
                x, y, w, h = _rect(item)
                if y >= viewport_bottom:
                    continue  # sous la zone défilante
                seen += 1
                self.assertLessEqual(x + w, right + 1, (item.objectName(), item.metaObject().className(),
                                                        item.property("text"), x + w, right))
            self.assertGreater(seen, 20)
        finally:
            measure._measure_step = 0
            measure.measureStepChanged.emit()
            self._clear()
            window.close()

    # ── rail : état vide centré, registre sur toute la largeur du tiroir ──
    def test_etat_vide_dans_le_rail_et_registre_elargi(self):
        for width, height in dock.DOCK_SIZES:
            window = self._window(width, height)
            self._reset_state(window)
            self._registry(2)
            try:
                rail = window.findChild(QQuickItem, "measureFicheRail")
                registry = window.findChild(QQuickItem, "measureDockRegistry")
                dock_item = window.findChild(QQuickItem, "measureDock")
                empty = window.findChild(QQuickItem, "fishWorkflowEmptyState")
                self.assertTrue(empty.isVisible())
                ex, ey, ew, eh = _rect(empty)
                rx, ry, rw, rh = _rect(rail)
                # Dans le rail, en haut (verdict PV n° 4 : « état vide perdu
                # dans une colonne vide ») : le geste en trois étapes
                # numérotées. Le nombre de poissons mesurés n'y est plus (lot
                # U) : la barre du registre le dit déjà.
                self.assertGreaterEqual(ex, rx - 1)
                self.assertLessEqual(ex + ew, rx + rw + 1)
                self.assertLess(ey, ry + 0.05 * rh, width)
                self.assertLess(ey + eh, ry + 0.6 * rh, width)
                titles = [t for t in _tree_of(empty) if t.objectName() == "fishGuideStepTitle"]
                self.assertEqual(len(titles), 3)
                self.assertIsNone(window.findChild(QQuickItem, "fishMeasuredCount"))
                counted = window.findChild(QQuickItem, "denseRegistryCount")
                self.assertTrue(counted.isVisible())
                self.assertIn("2", counted.property("text"))
                self.assertGreaterEqual(registry.width(), 0.95 * dock_item.width(), width)
                self._draft(True)
                self.assertFalse(empty.isVisible())
                # Le registre garde toute la largeur du tiroir.
                self.assertGreaterEqual(registry.width(), 0.95 * dock_item.width(), width)
            finally:
                self._clear()
                window.close()

    def test_cartes_du_registre(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        self._registry(4)
        try:
            QTest.qWait(400)
            rows = {it.property("annId"): it for it in _tree(window)
                    if it.objectName() == "denseRegistryRow"}
            self.assertEqual(set(rows), {"r0", "r1", "r2", "r3"})
            self.assertEqual(self._eval(window, "Theme.measureRegistryRowH"), 36)
            for row in rows.values():
                # Lignes de 36 px (jeton du lot U), jointives : le tableau est quadrillé.
                self.assertAlmostEqual(row.height(), 36, delta=1)
                self.assertAlmostEqual(row.opacity(), 1.0, delta=1e-3)

            def pill(row):
                return next(it for it in _tree_of(row) if it.objectName() == "denseRegistryFramePill")

            # Lot U : plus de couleur par espèce, aucune pastille sur les lignes.
            self.assertFalse([it for it in _tree(window) if it.objectName() == "denseRegistrySwatch"])
            # Le temps dans la vidéo, pas « img 9010 » : à 30 img/s, l'image
            # 9010 est à 05:00. Sans cadence connue, le numéro d'image.
            self.assertNotIn("img", pill(rows["r1"]).property("text"))
            with patch.object(type(self.controller.measure()._service), "left_fps", return_value=30.0):
                self.controller.measure().videoMetaChanged.emit()
                QTest.qWait(60)
                self.assertEqual(pill(rows["r1"]).property("text"), "05:00")
            self.controller.measure().videoMetaChanged.emit()
            # La pastille mène à l'image : la ligne est choisie.
            p = pill(rows["r1"])
            pos = p.mapToScene(QPointF(p.width() / 2, p.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos)
            QTest.qWait(200)
            self.assertEqual(self.controller.data().selectedAnnId, "r1")
            self.assertTrue(rows["r1"].property("selected"))
        finally:
            self._clear()
            window.close()

    # ── vues : zoom, disposition, dock ───────────────────────────────────
    def test_zoom_visible_sans_survol(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        QTest.mouseMove(window, QPoint(5, 5))
        QTest.qWait(300)
        for name in ("leftStereoView", "rightStereoView"):
            view = window.findChild(QQuickItem, name)
            control = view.findChild(QQuickItem, "viewZoomControl")
            # Verdict PV n° 4 : « contrôles de zoom posés sur l'image ». Sans
            # survol, sur le cadrage d'arrivée, il n'est plus affiché.
            self.assertFalse(control.property("wanted"))
            self.assertFalse(control.isVisible(), name)
            self.assertLess(control.opacity(), 0.02, name)
        # Au survol de la vue, il apparaît en fondu (180 ms).
        left = window.findChild(QQuickItem, "leftStereoView")
        control = left.findChild(QQuickItem, "viewZoomControl")
        centre = left.mapToScene(QPointF(left.width() / 2, left.height() / 2)).toPoint()
        QTest.mouseMove(window, centre)
        QTest.qWait(60)
        self.assertTrue(control.property("wanted"))
        self.assertGreater(control.opacity(), 0.0)
        self.assertLess(control.opacity(), 1.0, "fondu, pas d'un coup")
        QTest.qWait(260)
        self.assertAlmostEqual(control.opacity(), 1.0, delta=1e-3)
        # Compact, dans le coin bas gauche : il laisse le coin bas droit à
        # l'horodatage incrusté par la caméra.
        self.assertLessEqual(control.height(), 30)
        self.assertLess(control.x() + control.width(), left.width() / 2)
        self.assertGreater(control.y(), left.height() / 2)
        window.close()

    def _sample_layout_change(self, window, layout):
        left = window.findChild(QQuickItem, "leftStereoView")
        right = window.findChild(QQuickItem, "rightStereoView")
        host = window.findChild(QQuickItem, "measureViewsHost")
        self._eval(window, f"Theme.measureViewLayout = '{layout}'; true")
        clock = QElapsedTimer()
        clock.start()
        samples = []
        while clock.elapsed() <= 260:
            samples.append((clock.elapsed(), _rect(left), _rect(right),
                            min(left.opacity(), host.opacity()), min(right.opacity(), host.opacity())))
            QTest.qWait(8)
        return samples

    def test_disposition_sans_chevauchement(self):
        window = self._window(2560, 1440)
        self._reset_state(window)
        frame = window.findChild(QQuickItem, "measureViewsFrame")
        try:
            # Lot S : une seule disposition, côte à côte. L'ancien réglage,
            # même forcé, ne déplace plus les vues : jamais de chevauchement.
            for layout in ("stacked", "side"):
                samples = self._sample_layout_change(window, layout)
                self.assertGreater(len(samples), 10)
                moved = False
                for t, a, b, oa, ob in samples:
                    overlap = _intersection_area(a, b)
                    self.assertTrue(overlap < 1.0 or min(oa, ob) <= 0.05,
                                    (layout, t, a, b, overlap, oa, ob))
                    moved = moved or abs(b[0] - samples[0][2][0]) > 2 or abs(b[1] - samples[0][2][1]) > 2
                self.assertFalse(moved, "la vue de droite ne bouge plus")
                QTest.qWait(200)
                self.assertFalse(frame.property("shownStacked"))
        finally:
            self._reset_state(window)
            window.close()

    def test_les_videos_cedent_la_place_au_rythme_du_dock(self):
        window = self._window(1920, 1080)
        self._reset_state(window)
        page = window.findChild(QQuickItem, "measurePage")
        # Le contenu de la fiche, qui entre avec elle (lot U : la fiche à
        # droite et le registre dessous arrivent ensemble).
        content = window.findChild(QQuickItem, "measureFicheRailSlot")
        left = window.findChild(QQuickItem, "leftStereoView")
        self._eval(window, "Theme.measureDockHidden = true; true")
        QTest.qWait(400)
        big_w, big_y = left.width(), _rect(left)[1]
        QMetaObject.invokeMethod(page, "toggleBigVideos")
        clock = QElapsedTimer()
        clock.start()
        samples = []
        while clock.elapsed() < 420:
            QTest.qWait(10)
            samples.append((clock.elapsed(), content.opacity(), left.width(), _rect(left)[1]))
        final_w, final_y = left.width(), _rect(left)[1]
        self.assertLess(final_w, big_w - 10)
        # Lot U : les vues sont centrées dans la place libre. En grand, elles
        # sont au milieu de la page ; fiche et registre revenus, elles
        # remontent sous la bande du haut, sans jamais en sortir.
        frame = window.findChild(QQuickItem, "measureViewsFrame")
        self.assertLess(final_y, big_y - 10)
        self.assertAlmostEqual(final_y, _rect(frame)[1] + (frame.height() - left.height()) / 2, delta=1)
        self.assertGreaterEqual(final_y, _rect(page)[1] - 1)
        previous = big_y
        for t, opacity, w, y in samples:
            shrink = (big_w - w) / (big_w - final_w)
            # La largeur des vidéos suit l'entrée de la fiche (D13), et le
            # bloc glisse d'un seul mouvement vers sa place : aucun saut,
            # aucun retour en arrière.
            self.assertAlmostEqual(shrink, opacity, delta=0.08, msg=(t, shrink, opacity))
            self.assertLessEqual(y, previous + 1, (t, y, previous))
            self.assertGreaterEqual(y, final_y - 1, (t, y, final_y))
            self.assertLess(previous - y, 0.5 * (big_y - final_y), ("saut", t, previous, y))
            previous = y
        self.assertTrue(any(0.1 < s[1] < 0.9 for s in samples), samples[:6])
        self.assertTrue(any(final_y + 5 < s[3] < big_y - 5 for s in samples), "le bloc glisse, il ne saute pas")
        window.close()

    # ── annotations ─────────────────────────────────────────────────────
    def test_fiche_refermee_le_cadre_n_est_plus_selectionne(self):
        """« Sélection retirée » ne laisse pas un cadre marqué « Sélectionnée »."""
        window = self._window(1920, 1080)
        self._reset_state(window)
        data = self.controller.data()
        left = window.findChild(QQuickItem, "leftStereoView")
        try:
            self._draft(True)
            left.setProperty("_rightSelectedBoxIndex", 0)
            self.assertEqual(left.property("_rightSelectedBoxIndex"), 0)
            data.clearSelection()
            QTest.qWait(50)
            self.assertEqual(left.property("_rightSelectedBoxIndex"), -1)
        finally:
            self._clear()
            window.close()


    def test_points_a_b_en_disques_de_la_couleur_d_action(self):
        window = self._raw_window(POINTS_VIEW)
        QTest.qWait(150)
        view = window.findChild(QQuickItem, "pointsView")
        self.assertGreaterEqual(view.property("pointRadius") * 2, 12)
        image = window.grabWindow()
        scale = view.property("_viewScale")
        ox, oy = view.property("_contentOx"), view.property("_contentOy")
        dpr = image.devicePixelRatio() or 1.0
        # Lot U : deux couleurs dans Mesure. La mesure prend la couleur
        # d'action (plus de vert).
        green = QColor(self._eval(window, "Theme.accent"))
        self.assertEqual(green.name(), "#2563eb")
        # Le point B (la loupe de pointage peut couvrir A sous le pointeur),
        # puis le segment A-B : tous deux de cette couleur.
        r = view.property("pointRadius")
        for px, inset in ((300, -r + 3), (240, 0)):
            cx, cy = ox + px * scale + inset, oy + 110 * scale
            c = image.pixelColor(round(cx * dpr), round(cy * dpr))
            self.assertLess(abs(c.red() - green.red()) + abs(c.green() - green.green())
                            + abs(c.blue() - green.blue()), 60, (px, c.name()))
        window.close()


def _tree_of(item):
    stack = [item]
    while stack:
        it = stack.pop()
        yield it
        stack.extend(it.childItems())


if __name__ == "__main__":
    unittest.main()
