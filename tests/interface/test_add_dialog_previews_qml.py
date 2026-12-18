"""Fenêtre d'ajout, vraie page et vrai contrôleur : voir avant de valider.

Chaque ligne montre une image de la vidéo gauche et de la droite (décodée
hors du fil de l'interface, arrivée après les lignes), la durée, la
résolution et la fréquence d'images. Une vidéo de 0 octet est dite illisible
et n'est pas ajoutée. Le survol d'une image l'agrandit. La même fenêtre, en
mode « mire », charge les deux vidéos de la mire. Après l'ajout, la page
montre les prises avec leur vignette et l'étape suivante.
"""

from __future__ import annotations

import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPointF, Qt
from PySide6.QtTest import QTest

from interface.test_session_list import RealPageCase, _write_video, tree
from src.controllers import session_context as sc
from src.controllers import session_controller as session_module


class AddDialogPreviewsTest(RealPageCase):
    def setUp(self):
        super().setUp()
        previews = patch.object(session_module, "preview_dir", lambda: self.root / "apercus")
        previews.start()
        self.addCleanup(previews.stop)
        self.files = {}
        for shade, name in enumerate(("GX010041", "GX020041", "GX010042", "GX020042", "ML", "MR")):
            path = self.root / "disque" / f"{name}.MP4"
            _write_video(path, 30, 35 * shade)
            self.files[name] = str(path)
        self.sid = self.create("Récif Nord", "Nosy Ve", "2026-11-25")
        self.open_app()
        self.select(self.sid)

    def open_dialog(self, window, mode="takes", left=(), right=()):
        dialog = window.findChild(QObject, "addTakesDialog")
        QMetaObject.invokeMethod(
            dialog, "openFor", Q_ARG("QVariant", "Récif Nord"), Q_ARG("QVariant", mode),
            Q_ARG("QVariant", ""), Q_ARG("QVariant", ""),
        )
        dialog.setProperty("leftPaths", list(left))
        dialog.setProperty("rightPaths", list(right))
        QMetaObject.invokeMethod(dialog, "recompute")
        QTest.qWait(200)
        self.wait_probes()
        return dialog

    def wait_probes(self):
        """Sondes lues hors du fil de l'interface : attendre leur fin, pas un délai.

        `probesReady` fait refaire la proposition par la fenêtre
        (`onProbesReady`) ; la ligne passe de « Lecture de la vidéo… » à son état.
        """
        self.assertTrue(self.sessions.waitProbes(20), "sondes finies")
        QTest.qWait(50)

    def overlay_items(self, window, name):
        """Éléments visibles de ce nom, fenêtres surgissantes comprises."""
        found = [o for o in tree(window) if o.objectName() == name and o.isVisible()]
        found.sort(key=lambda o: (o.mapToScene(QPointF(0, 0)).y(), o.mapToScene(QPointF(0, 0)).x()))
        return found

    def wait_images(self, window, count, timeout=15.0):
        end = time.time() + timeout
        ready = []
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.02)
            # L'image n'est visible qu'une fois chargée (`visible: status === Image.Ready`).
            ready = self.overlay_items(window, "addTakesThumbImage")
            if len(ready) >= count:
                break
        return ready

    def test_chaque_ligne_montre_ses_images_et_ses_caracteristiques(self):
        window = self.page(1440, 900)
        dialog = self.open_dialog(
            window, left=[self.files["GX010041"], self.files["GX010042"]],
            right=[self.files["GX020041"], self.files["GX020042"]],
        )
        # Les lignes sont là tout de suite ; la fenêtre reste utilisable.
        self.assertEqual(len(self.overlay_items(window, "addTakesPairRow")), 2)
        self.assertTrue(self.overlay_items(window, "addTakesConfirmButton")[0].property("actionable"))
        metas = [m.property("text") for m in self.overlay_items(window, "addTakesMeta")]
        self.assertEqual(metas, ["1 s · 64\u00a0×\u00a048 · 30 img/s"] * 4)
        ready = self.wait_images(window, 4)
        self.assertEqual(len(ready), 4, (sorted(Path(k).name for k in dialog.property("previews").toVariant()),
                                         [str(i.property("source").toString())[-14:] for i in tree(window) if i.objectName() == "addTakesThumbImage"]))
        self.assertEqual(len(dialog.property("previews").toVariant()), 4)

        # Survol d'une vignette : aperçu agrandi ; sortie : il disparaît.
        thumb = self.overlay_items(window, "addTakesThumb")[0]
        center = thumb.mapToScene(QPointF(thumb.width() / 2, thumb.height() / 2)).toPoint()
        away = QPointF(4, 4).toPoint()
        # Le survol passe par `showZoom` / `hideZoom` (appelés ici directement :
        # hors écran, le survol simulé n'arrive pas toujours) ; le clic est joué.
        url = str(thumb.property("url"))
        QMetaObject.invokeMethod(dialog, "showZoom", Q_ARG("QVariant", url), Q_ARG("QVariant", "GX010041.MP4"))
        QTest.qWait(250)
        self.assertTrue(str(dialog.property("zoomUrl")).startswith("file:"))
        zoom = self.overlay_items(window, "addTakesZoomImage")
        self.assertEqual(len(zoom), 1)
        self.assertEqual((zoom[0].width(), zoom[0].height()), (480, 270))
        QMetaObject.invokeMethod(dialog, "hideZoom")
        QTest.qWait(250)
        self.assertEqual(dialog.property("zoomUrl"), "")
        # Clic : l'aperçu reste, même souris partie ; second clic : il se ferme.
        QTest.mouseClick(window, Qt.LeftButton, pos=center)
        QTest.qWait(150)
        self.assertTrue(dialog.property("zoomPinned"))
        QTest.mouseMove(window, away)
        QTest.qWait(250)
        self.assertEqual(len(self.overlay_items(window, "addTakesZoomImage")), 1)
        QTest.mouseClick(window, Qt.LeftButton, pos=center)
        QTest.qWait(150)
        self.assertFalse(dialog.property("zoomPinned"))
        self.assertEqual(self.warnings, [])

    def test_video_de_zero_octet_dite_illisible_et_non_ajoutee(self):
        import fish_annotate as fa

        empty = self.root / "disque" / "GX010050.MP4"
        empty.write_bytes(b"")
        window = self.page(1440, 900)
        dialog = self.open_dialog(
            window, left=[self.files["GX010041"], str(empty)],
            right=[self.files["GX020041"], self.files["GX020042"]],
        )
        states = [s.property("text") for s in self.overlay_items(window, "addTakesRowState")]
        self.assertEqual(states, ["Complète", "Vidéo illisible"])
        warnings = [w.property("text") for w in self.overlay_items(window, "addTakesWarningText")]
        self.assertEqual(warnings, ["Vidéo illisible : GX010050.MP4"])
        confirm = self.overlay_items(window, "addTakesConfirmButton")[0]
        # Session sans mire : le bouton dit qu'on importe sans mire (troisième juge).
        self.assertEqual(confirm.property("text"), "Importer 1 prise, sans mire")
        self.assertEqual(self.overlay_items(window, "addTakesFooterNote")[0].property("text"),
                         "1 ligne ne sera pas importée.")
        self.assertEqual(dialog.property("blockedCount"), 1)

        # Après l'ajout : la prise, sa vignette et l'étape suivante, tout de suite.
        pos = confirm.mapToScene(QPointF(confirm.width() / 2, confirm.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, pos=pos)
        end = time.time() + 20
        while dialog.property("opened") and time.time() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertFalse(dialog.property("opened"))
        self.assertEqual(fa.get_session(self.sid)["pair_count"], 1)
        self.sessions.waitThumbnails(20)
        end = time.time() + 5
        while time.time() < end and not all(t["thumbnailUrl"] for t in self.sessions.selectedTakes):
            self.app.processEvents()
            time.sleep(0.02)
        takes = self.sessions.selectedTakes
        self.assertEqual([t["label"] for t in takes], ["Prise 1"])
        self.assertTrue(takes[0]["thumbnailUrl"].startswith("file:"))
        QTest.qWait(400)
        rows = [o for o in tree(window) if o.objectName() == "takeRow" and o.isVisible()]
        self.assertEqual(len(rows), 1)
        shown = [o for o in tree(window) if o.objectName() == "takeThumbnail" and o.isVisible()]
        self.assertTrue(shown and shown[0].property("shown"), "la vignette est affichée sans changer de page")
        # L'étape suivante est un import : « Importer » la porte, seul (lot G :
        # sans format dans le libellé).
        self.assertEqual(self.one(window, "sessionImportButton").property("text"),
                         session_module.IMPORT_MIRE_LABEL)
        self.assertEqual(takes[0]["cause"], "pas synchronisée")
        self.assertFalse([o for o in tree(window) if o.objectName() == "sessionNextStepButton" and o.isVisible()])
        self.assertEqual(self.warnings, [])

    def test_mode_mire_une_paire_puis_synchroniser_la_mire(self):
        import fish_annotate as fa

        window = self.page(1440, 900)
        # « Importer », action principale tant que la mire manque, ouvre le
        # tableau « Depuis le PC » (une seule façon d'importer : troisième
        # juge) ; la seule paire choisie y est proposée comme mire.
        self.click(window, self.one(window, "sessionImportButton"))
        QTest.qWait(300)
        dialog = window.findChild(QObject, "addTakesDialog")
        self.assertTrue(dialog.property("opened"))
        self.assertEqual(dialog.property("mode"), "takes")
        self.assertTrue(dialog.property("preferMire"))
        self.assertEqual(self.overlay_items(window, "addTakesTitle")[0].property("text"), "Importer la vidéo de la mire")
        confirm = self.overlay_items(window, "addTakesConfirmButton")[0]
        self.assertFalse(confirm.property("actionable"))
        dialog.setProperty("leftPaths", [self.files["ML"]])
        dialog.setProperty("rightPaths", [self.files["MR"]])
        QMetaObject.invokeMethod(dialog, "recompute")
        QTest.qWait(200)
        self.wait_probes()
        self.assertEqual(confirm.property("text"), "Importer la mire")
        self.assertTrue(confirm.property("actionable"))
        self.assertEqual(len(self.wait_images(window, 2)), 2)
        pos = confirm.mapToScene(QPointF(confirm.width() / 2, confirm.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, pos=pos)
        QTest.qWait(400)
        self.assertFalse(dialog.property("opened"))
        self.assertEqual(fa.get_session(self.sid)["pair_count"], 0)
        self.assertEqual(tuple(Path(p).name for p in sc.read_videos(sc.workbench_dir())), ("ML.MP4", "MR.MP4"))
        self.assertEqual(self.one(window, "sessionNextStepButton").property("text"), "Synchroniser la mire")
        self.assertEqual(self.warnings, [])


if __name__ == "__main__":
    unittest.main()
