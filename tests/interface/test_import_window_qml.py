"""Fenêtre Importer, vraie page et vrai contrôleur (30/11/2026).

Thomas : « on comprenait pas ces boutons on comprenait pas d'où ça se
chargeait, fais un bouton importer avec des options ». Un bouton
« Importer », une fenêtre à trois tuiles dites « d'où, vers quoi » : depuis
le PC (avec le rôle de chaque paire), la vidéo de la mire réutilisée comme
prise, une paire déjà dans une session. Chaque option se joue ici au clic.
"""

from __future__ import annotations

import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPointF
from PySide6.QtTest import QTest

from interface.test_session_list import RealPageCase, _write_video, tree
from src.controllers import session_context as sc
from src.controllers import session_controller as session_module
from src.controllers.app_controller import PAGE_MEASURE, PAGE_SYNC

CADRATIN = "—"


def _write_video_size(path: Path, frames: int, shade: int, size: tuple[int, int]) -> None:
    """Vidéo d'essai à une autre taille que celles de `_write_video` (64 × 48)."""
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, size)
    assert writer.isOpened(), f"encodeur indisponible pour {path}"
    for i in range(frames):
        writer.write(np.full((size[1], size[0], 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()


class ImportWindowTest(RealPageCase):
    def setUp(self):
        super().setUp()
        previews = patch.object(session_module, "preview_dir", lambda: self.root / "apercus")
        previews.start()
        self.addCleanup(previews.stop)
        self.files = {}
        for shade, name in enumerate(("GX010041", "GX020041", "ML", "MR")):
            path = self.root / "disque" / f"{name}.MP4"
            _write_video(path, 30, 35 * shade)
            self.files[name] = str(path)
        self.sid = self.create("Récif Nord", "Nosy Ve", "2026-11-25")
        self.open_app()
        self.select(self.sid)

    # ── outils ─────────────────────────────────────────────────────

    def shown(self, window, name):
        found = [o for o in tree(window) if o.objectName() == name and o.isVisible()]
        found.sort(key=lambda o: (o.mapToScene(QPointF(0, 0)).y(), o.mapToScene(QPointF(0, 0)).x()))
        return found

    def texts(self, window):
        return [str(o.property("text")) for o in tree(window)
                if o.isVisible() and o.inherits("QQuickText") and o.property("text")]

    def wait_closed(self, dialog, timeout=20.0):
        end = time.time() + timeout
        while dialog.property("opened") and time.time() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertFalse(dialog.property("opened"), dialog.property("errorText"))

    def open_import(self, window):
        """« Importer » ; quand il porte l'étape suivante (une option précise),
        le lien « Toutes les façons d'importer » ramène à l'accueil."""
        self.click(window, self.one(window, "sessionImportButton"))
        QTest.qWait(300)
        dialog = window.findChild(QObject, "addTakesDialog")
        self.assertTrue(dialog.property("opened"))
        if dialog.property("mode") != "home" and self.shown(window, "importBackLink"):
            self.click(window, self.one(window, "importBackLink"))
            QTest.qWait(150)
        return dialog

    def with_take(self):
        import fish_annotate as fa

        fa.attach_media_pair(self.sid, self.files["GX010041"], self.files["GX020041"], frame_offset=0)
        self.sessions.refresh()
        self.app.processEvents()

    def synced_mire(self):
        self.assertTrue(self.sessions.setMireVideos(self.files["ML"], self.files["MR"]))
        np.save(sc.workbench_dir() / "sync_frames.npy", np.asarray([2, 3], dtype=np.int64))
        self.sessions.onSyncApplied(self.files["ML"], self.files["MR"])
        self.app.processEvents()

    # ── accueil ────────────────────────────────────────────────────

    def test_session_vide_importer_porte_l_etape_et_une_seule_tuile(self):
        # Un seul bouton « Importer » : session vide, il porte l'étape
        # suivante (la mire) et ouvre la fenêtre sur cette option.
        window = self.page(1366, 768)
        button = self.one(window, "sessionImportButton")
        self.assertEqual(button.property("text"), session_module.IMPORT_MIRE_LABEL)
        self.assertTrue(button.property("isPrimaryAction"))
        self.assertFalse(self.shown(window, "sessionNextStepButton"), "jamais deux boutons côte à côte")
        self.click(window, button)
        QTest.qWait(300)
        dialog = window.findChild(QObject, "addTakesDialog")
        self.assertEqual(dialog.property("mode"), "takes")
        self.assertTrue(dialog.property("preferMire"))
        self.assertEqual(self.one(window, "addTakesTitle").property("text"), "Importer la vidéo de la mire")
        # Rien à réutiliser ni à rouvrir : une seule façon d'importer. Pas de
        # lien « Toutes les façons d'importer » ; les autres façons en une
        # ligne, dans le tableau (troisième juge).
        self.assertFalse(self.shown(window, "importBackLink"))
        self.assertFalse(self.shown(window, "importTileMireTake"))
        self.assertFalse(self.shown(window, "importTileOpen"))
        self.assertIn("rouvrir une paire existante", self.one(window, "importLaterLine").property("text"))
        # « Importer » ordinaire, session vide : le tableau directement aussi.
        QMetaObject.invokeMethod(dialog, "close")
        QTest.qWait(150)
        QMetaObject.invokeMethod(dialog, "openImport", Q_ARG("QVariant", "Récif"), Q_ARG("QVariant", "home"))
        QTest.qWait(150)
        self.assertEqual(dialog.property("mode"), "takes")
        self.assertFalse(self.shown(window, "importHome"))
        self.assertFalse(self.shown(window, "importBackLink"))
        self.one(window, "importLaterLine")
        self.assertEqual(self.warnings, [])

    def test_accueil_trois_facons_dites_d_ou_vers_quoi(self):
        self.with_take()
        window = self.page(1366, 768)
        dialog = self.open_import(window)
        self.assertEqual(dialog.property("mode"), "home")
        self.assertEqual(self.one(window, "addTakesTitle").property("text"), "Importer des vidéos")
        tiles = [self.one(window, name) for name in ("importTilePc", "importTileMireTake", "importTileOpen")]
        self.assertEqual([t.property("title") for t in tiles],
                         ["Depuis le PC", "Réutiliser la vidéo de la mire comme prise",
                          "Rouvrir une paire existante"])
        # Lot T6 : les lignes « D'où / Vers » sont retirées (à 1280 × 720 elles
        # coupaient le lien sous les tuiles) ; le titre et l'action disent tout.
        self.assertEqual(window.findChildren(QObject, "importTileLine"), [])
        self.assertEqual(len([i for i in window.findChildren(QObject, "importTileAction") if i.isVisible()]), 3)
        # Trois tuiles côte à côte à 1366 px, même hauteur.
        ys = {round(t.mapToScene(QPointF(0, 0)).y()) for t in tiles}
        self.assertEqual(len(ys), 1)
        self.assertEqual(len({round(t.height()) for t in tiles}), 1)
        # Sans mire, la tuile de la mire dit pourquoi au lieu d'agir.
        self.assertFalse(tiles[1].property("available"))
        self.assertEqual(tiles[1].property("reason"), session_module.MIRE_TAKE_NO_VIDEOS_TEXT)
        self.assertFalse(self.shown(window, "addTakesConfirmButton"))
        self.assertEqual(self.one(window, "addTakesCancelButton").property("text"), "Fermer")
        self.assertFalse([t for t in self.texts(window) if CADRATIN in t])
        self.assertEqual(self.warnings, [])

    def test_accueil_a_1280_x_720_le_lien_sous_les_tuiles_est_entier(self):
        """Lot T6 : à 1280 × 720 « Remplacer une vidéo de la mire » était
        coupé sous les tuiles. Tout l'accueil tient sans défiler."""
        # La page d'abord : ses greffons Qt se chargent avant le moteur de
        # synchronisation (ils ne se chargent plus après lui).
        window = self.page(1280, 720)
        self.with_take()
        self.synced_mire()
        self.sessions.refresh()
        QTest.qWait(300)
        dialog = self.open_import(window)
        self.assertEqual(dialog.property("mode"), "home")
        body = self.one(window, "addTakesBody")
        link = self.one(window, "importReplaceMireButton")
        bottom = link.mapToItem(body, QPointF(0, link.height())).y()
        self.assertLessEqual(bottom, body.height() + 0.5, "le lien sous les tuiles est coupé")
        self.assertLessEqual(body.property("contentHeight"), body.height() + 0.5, "l'accueil défile")

    def test_depuis_le_pc_la_mire_et_une_prise_d_un_coup(self):
        import fish_annotate as fa

        window = self.page(1440, 900)
        dialog = self.open_import(window)
        # Session vide, une seule façon d'importer : le tableau directement,
        # sans lien vers les autres façons (troisième juge).
        self.assertEqual(dialog.property("mode"), "takes")
        self.assertFalse(self.shown(window, "importBackLink"))
        dialog.setProperty("leftPaths", [self.files["GX010041"], self.files["ML"]])
        dialog.setProperty("rightPaths", [self.files["GX020041"], self.files["MR"]])
        QMetaObject.invokeMethod(dialog, "recompute")
        QTest.qWait(200)
        self.assertTrue(self.sessions.waitProbes(20))
        QTest.qWait(80)
        self.assertEqual(self.one(window, "addTakesRoleHead").property("text"), "Devient")
        both = self.shown(window, "addTakesRole_both")
        self.assertEqual(len(both), 2)
        # Deuxième ligne : ML / MR, « Les deux » (mire et prise).
        self.click(window, both[1])
        confirm = self.one(window, "addTakesConfirmButton")
        self.assertEqual(confirm.property("text"), "Importer la mire et 2 prises")
        # Une seule mire : « Mire » sur l'autre ligne rend la première à « Prise ».
        self.click(window, self.shown(window, "addTakesRole_mire")[0])
        self.assertEqual(confirm.property("text"), "Importer la mire et 1 prise")
        self.click(window, self.shown(window, "addTakesRole_both")[1])
        self.assertEqual(confirm.property("text"), "Importer la mire et 2 prises")
        self.click(window, confirm)
        self.wait_closed(dialog)
        session = fa.get_session(self.sid)
        self.assertEqual(session["pair_count"], 2)
        mire = sc.source_dir(sc.make_context(self.sid, sc.KIND_CALIBRATION))
        self.assertEqual(tuple(Path(p).name for p in sc.read_videos(mire)), ("ML.MP4", "MR.MP4"))
        ml = [p for p in session["pairs"] if Path(p["left_path"]).name == "ML.MP4"][0]
        self.assertTrue(sc.is_mire_take(self.sid, ml["pair_id"]))
        self.assertEqual(self.warnings, [])

    def test_mire_reutilisee_comme_prise_en_un_geste(self):
        import shutil

        import fish_annotate as fa

        # Les noms réels de la caméra (juge9) : longs, ils passent à la ligne
        # dans la colonne Prise.
        for key, name in (("ML", "LEFT_Runcam6_0010.MP4"), ("MR", "RIGHT_Runcam6_0008.MP4")):
            longer = Path(self.files[key]).with_name(name)
            shutil.copyfile(self.files[key], longer)
            self.files[key] = str(longer)
        self.synced_mire()
        window = self.page(1440, 900)
        dialog = self.open_import(window)
        tile = self.one(window, "importTileMireTake")
        self.assertTrue(tile.property("available"))
        self.assertIn("LEFT_Runcam6_0010.MP4", tile.property("detail"))
        self.click(window, tile)
        self.assertEqual(dialog.property("mode"), "mireTake")
        self.assertEqual(self.one(window, "importMireTakeSync").property("text"), "Décalage : +1 image")
        facts = [f.property("text") for f in self.shown(window, "importMireTakeFact")]
        self.assertEqual(len(facts), 3)
        self.assertTrue(any("toute la vidéo" in f for f in facts))
        confirm = self.one(window, "importMireTakeConfirm")
        self.assertEqual(confirm.property("text"), "Importer 1 prise")
        self.click(window, confirm)
        self.wait_closed(dialog)
        pair = fa.get_session(self.sid)["pairs"][0]
        self.assertEqual(pair["frame_offset"], sc.timeline_offset_from_sync(2, 3))
        QTest.qWait(300)
        labels = [str(t.property("text")) for t in self.shown(window, "takeRowLabel")]
        # Lot R : ni « vidéos de la mire » sur la prise, ni « aussi mesurées »
        # sur la calibration ; sa ligne nomme la prise qui la suit.
        self.assertEqual(labels, ["Prise 1"])
        self.assertEqual(self.shown(window, "calibFolderText"), [])
        self.assertEqual(str(self.one(window, "calibrationRowTakes").property("text")), "1 prise · Prise 1")
        # Rouvert : la tuile dit pourquoi elle n'agit plus.
        dialog = self.open_import(window)
        tile = self.one(window, "importTileMireTake")
        self.assertFalse(tile.property("available"))
        self.assertIn("prise 1", tile.property("reason"))
        self.assertEqual(self.warnings, [])
        # Juge9 (08b à 1366 px) : « Prise 1 · vidéos de … ». À la plus petite
        # fenêtre permise, le nom passe à la ligne, entier, dans sa ligne.
        # La police de l'application (IBM Plex livrée, choisie comme main.py),
        # plus large que Segoe UI : c'est elle qui coupait le nom.
        import main as app_main

        app_main._load_bundled_fonts(Path(app_main.__file__).resolve().parent / "resources" / "fonts")
        sans = app_main._pick_font_family(["IBM Plex Sans", "Segoe UI", "Arial"], "Segoe UI")
        self.click(window, self.one(window, "addTakesCancelButton"))
        narrow = self.page(1280, 720)
        self.engine.rootContext().setContextProperty("AppSansFont", sans)
        QTest.qWait(300)
        label = self.shown(narrow, "takeRowLabel")[0]
        # Lot R : sans « vidéos de la mire », le nom tient sur sa ligne, entier.
        self.assertEqual(label.property("text"), "Prise 1")
        self.assertEqual(label.property("lineCount"), 1)
        self.assertFalse(label.property("truncated"), "jamais « vidéos de … »")
        row = label
        while row is not None and row.objectName() != "takeRow":
            row = row.parentItem()
        self.assertIsNotNone(row)
        # Le nom et les fichiers dessous restent dans leur ligne, en haut
        # comme en bas : la ligne grandit avec le nom.
        texts = label.parentItem()
        top = texts.mapToItem(row, QPointF(0, 0)).y()
        bottom = texts.mapToItem(row, QPointF(0, texts.height())).y()
        self.assertGreaterEqual(top, 0, "le nom reste dans sa ligne")
        self.assertLessEqual(bottom, row.height(), "les fichiers restent dans la ligne")
        self.assertEqual(self.warnings, [])

    def test_une_paire_deja_dans_la_session_se_rouvre(self):
        import fish_annotate as fa

        self.synced_mire()
        fa.attach_media_pair(self.sid, self.files["GX010041"], self.files["GX020041"], frame_offset=0)
        self.sessions.refresh()
        self.app.processEvents()
        window = self.page(1440, 900)
        dialog = self.open_import(window)
        self.click(window, self.one(window, "importTileOpen"))
        self.assertEqual(dialog.property("mode"), "open")
        self.assertTrue(self.one(window, "importOpenMire").isVisible())
        takes = self.shown(window, "importOpenTake")
        self.assertEqual(len(takes), 1)
        self.assertEqual(takes[0].property("actionText"), "Ouvrir dans Mesure")
        self.assertIn("disque", takes[0].property("folder"))
        pages = []
        self.ctrl.currentPageChanged.connect(lambda: pages.append(self.ctrl.currentPage))
        top = takes[0].mapToScene(QPointF(0, 0)).y()
        button = [o for o in self.shown(window, "importOpenPairButton")
                  if top <= o.mapToScene(QPointF(0, 0)).y() <= top + takes[0].height()][0]
        self.click(window, button)
        self.wait_closed(dialog)
        end = time.time() + 10
        while PAGE_MEASURE not in pages and time.time() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertIn(PAGE_MEASURE, pages)
        self.assertEqual(fa.get_session(self.sid)["pair_count"], 1, "rien n'est recréé")
        self.assertEqual(self.warnings, [])

    def test_retour_aux_options_et_remplacement_avance(self):
        self.synced_mire()
        window = self.page(1366, 768)
        dialog = self.open_import(window)
        # Option avancée du fil de fer : un lien discret, visible d'emblée.
        replace = self.one(window, "importReplaceMireButton")
        self.click(window, replace)
        self.assertEqual(dialog.property("mode"), "mire")
        self.assertEqual(self.one(window, "addTakesTitle").property("text"), "Remplacer une vidéo de la mire")
        self.assertEqual([Path(p).name for p in dialog.property("leftPaths").toVariant()], ["ML.MP4"])
        self.click(window, self.one(window, "importBackLink"))
        self.assertEqual(dialog.property("mode"), "home")
        self.assertEqual(self.warnings, [])

    # ── Juge à froid du 30/11 : ambre réservé, format de la mire, titres ──

    def pc_rows(self, window, lefts, rights):
        dialog = self.open_import(window)
        # Une seule façon d'importer (session vide) : déjà le tableau.
        if dialog.property("mode") == "home":
            self.click(window, self.one(window, "importTilePc"))
        # Session vide : la fenêtre s'ouvre en mode mire (quatrième juge).
        self.assertIn(self.one(window, "addTakesTitle").property("text"),
                      ("Importer depuis le PC", "Importer la vidéo de la mire"))
        dialog.setProperty("leftPaths", lefts)
        dialog.setProperty("rightPaths", rights)
        QMetaObject.invokeMethod(dialog, "recompute")
        QTest.qWait(200)
        self.assertTrue(self.sessions.waitProbes(20))
        # Aperçus écrits hors du fil : finis avant la fin du test (fichiers rendus).
        self.assertTrue(self.sessions.waitPreviews(20))
        QTest.qWait(300)
        return dialog

    def test_format_different_de_la_mire_n_est_pas_une_alerte(self):
        # Lot G (12/12/2026) : mire 64 × 48 de la session, une prise filmée en
        # 96 × 64. Ni ambre, ni « à vérifier », ni pied de fenêtre.
        self.synced_mire()
        big_l, big_r = self.root / "disque" / "GX_GRAND_G.MP4", self.root / "disque" / "GX_GRAND_D.MP4"
        for path, shade in ((big_l, 10), (big_r, 40)):
            _write_video_size(path, 30, shade, (96, 64))
        window = self.page(1440, 900)
        dialog = self.pc_rows(window, [str(big_l)], [str(big_r)])
        self.assertEqual(self.shown(window, "addTakesWarningText"), [])
        self.assertEqual([s.property("text") for s in self.shown(window, "addTakesRowState")], ["Complète"])
        self.assertEqual(self.shown(window, "addTakesFooterNote"), [])
        self.assertEqual(dialog.property("cautionCount"), 0)
        self.assertFalse([t for t in self.texts(window) if "manquante" in t or "À vérifier avant" in t])
        self.assertEqual(self.warnings, [])

    def test_mire_choisie_dans_la_fenetre_et_prise_d_un_autre_format(self):
        # Rien en session : la mire est la paire 96 × 64 choisie ici ; la prise
        # 64 × 48 n'est pas signalée (lot G), la mire ne prend pas de numéro.
        big_l, big_r = self.root / "disque" / "MIRE_G.MP4", self.root / "disque" / "MIRE_D.MP4"
        for path, shade in ((big_l, 10), (big_r, 40)):
            _write_video_size(path, 30, shade, (96, 64))
        window = self.page(1440, 900)
        dialog = self.pc_rows(window, [self.files["GX010041"], str(big_l)], [self.files["GX020041"], str(big_r)])
        self.assertEqual(self.shown(window, "addTakesWarningText"), [])
        names = [dict(p)["leftName"] for p in dialog.property("pairs").toVariant()]
        mire_row = names.index("MIRE_G.MP4")
        self.click(window, self.shown(window, "addTakesRole_mire")[mire_row])
        self.assertEqual(self.shown(window, "addTakesWarningText"), [])
        self.assertEqual(self.shown(window, "addTakesRoleWarn"), [])
        labels = [t.property("text") for t in self.shown(window, "addTakesRowLabel")]
        expected = ["Prise 1", "Prise 1"]
        expected[mire_row] = "Mire"
        self.assertEqual(labels, expected, "la mire ne prend pas de numéro de prise")
        self.assertEqual(self.shown(window, "addTakesFooterNote"), [])
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Importer la mire et 1 prise")
        roles = [t.property("text") for t in tree(window) if t.objectName() == "addTakesRole_both" and t.isVisible()]
        self.assertTrue(roles)
        self.assertEqual(dialog.property("cautionCount"), 0)
        self.assertEqual(self.warnings, [])

    def test_ecart_de_duree_est_une_information_grise(self):
        long_r = self.root / "disque" / "GX020099.MP4"
        _write_video(long_r, 120, 70)
        window = self.page(1440, 900)
        dialog = self.pc_rows(window, [self.files["GX010041"]], [str(long_r)])
        self.assertEqual(self.shown(window, "addTakesWarningText"), [])
        notes = [n.property("text") for n in self.shown(window, "addTakesNoteText")]
        self.assertTrue(notes and notes[0].startswith("Durées différentes"), notes)
        self.assertEqual([s.property("text") for s in self.shown(window, "addTakesRowState")], ["Complète"])
        self.assertEqual(self.shown(window, "addTakesFooterNote"), [], "le pied ne dit rien à vérifier")
        self.assertEqual(dialog.property("cautionCount"), 0)
        # Ouverte par « Importer la vidéo de la mire » (session vide), la seule
        # paire est proposée comme mire (troisième juge).
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Importer la mire")
        self.assertEqual(self.warnings, [])

    def test_titres_des_etapes_et_dossier_en_clair(self):
        self.synced_mire()
        window = self.page(1366, 768)
        dialog = self.open_import(window)
        self.click(window, self.one(window, "importTileMireTake"))
        self.assertEqual(self.one(window, "addTakesTitle").property("text"),
                         "Réutiliser la vidéo de la mire comme prise")
        self.assertEqual(self.one(window, "importMireTakeConfirm").property("text"), "Importer 1 prise")
        folder = self.one(window, "importFolderName").property("text")
        self.assertEqual(folder, "disque", "le dernier dossier, en clair")
        self.assertEqual(dialog.property("mode"), "mireTake")
        self.assertEqual(self.warnings, [])

    def test_deux_paires_deux_formats_la_mire_vue_sur_les_deux_cameras_est_proposee(self):
        """Troisième juge : deux paires à deux formats, chacune diffère de
        l'autre et le format ne tranche pas (cas des vidéos du 09/07/2026).
        La paire où la mire ChArUco se voit sur les deux caméras est proposée."""
        import cv2

        aruco = cv2.aruco
        board = aruco.CharucoBoard((5, 7), 0.039, 0.029, aruco.getPredefinedDictionary(aruco.DICT_5X5_100))
        picture = cv2.cvtColor(board.generateImage((480, 640), marginSize=20), cv2.COLOR_GRAY2BGR)
        mire = []
        for name in ("CAL_G.MP4", "CAL_D.MP4"):
            path = self.root / "disque" / name
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (480, 640))
            self.assertTrue(writer.isOpened())
            for _ in range(20):
                writer.write(picture)
            writer.release()
            mire.append(str(path))
        window = self.page(1440, 900)
        self.pc_rows(window, [self.files["GX010041"], mire[0]], [self.files["GX020041"], mire[1]])
        end = time.time() + 20
        banner = ""
        while time.time() < end:
            # time.sleep rend la main au fil de lecture (QTest.qWait la garde).
            self.app.processEvents()
            time.sleep(0.05)
            banner = self.one(window, "importMireBannerText").property("text")
            if banner.startswith("Proposée"):
                break
        self.assertTrue(banner.startswith("Proposée comme mire : CAL_G.MP4 · CAL_D.MP4, la mire se voit"), banner)
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Importer la mire et 1 prise")
        self.assertTrue(self.sessions.shutdown(), "lecture des vidéos finie")
        self.assertEqual(self.warnings, [])

    def test_session_sans_mire_la_paire_d_un_autre_format_est_proposee(self):
        extra_l, extra_r = self.root / "disque" / "GX010043.MP4", self.root / "disque" / "GX020043.MP4"
        _write_video(extra_l, 30, 120)
        _write_video(extra_r, 30, 150)
        big_l, big_r = self.root / "disque" / "MIRE_G.MP4", self.root / "disque" / "MIRE_D.MP4"
        for path, shade in ((big_l, 10), (big_r, 40)):
            _write_video_size(path, 30, shade, (96, 64))
        window = self.page(1440, 900)
        dialog = self.pc_rows(window, [self.files["GX010041"], str(extra_l), str(big_l)],
                              [self.files["GX020041"], str(extra_r), str(big_r)])
        banner = self.one(window, "importMireBannerText").property("text")
        self.assertTrue(banner.startswith("Proposée comme mire : MIRE_G.MP4 · MIRE_D.MP4"), banner)
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Importer la mire et 2 prises")
        # Un choix fait à la main n'est jamais repris.
        self.click(window, self.shown(window, "addTakesRole_take")[
            [dict(p)["leftName"] for p in dialog.property("pairs").toVariant()].index("MIRE_G.MP4")])
        # Sans mire choisie, le bouton le dit (troisième juge).
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Importer 3 prises, sans mire")
        self.assertIn("n'a pas encore de mire", self.one(window, "importMireBannerText").property("text"))
        self.assertEqual(self.warnings, [])

    def _calibrated_96x64(self):
        from interface.test_lot_fc_videos import _write_calibration

        calib = sc.calibration_source_dir(self.sid)
        _write_calibration(calib, 0.4)
        (calib / "verify").mkdir(exist_ok=True)
        np.save(calib / "verify" / "image_sizes.npy", np.asarray([[96, 64], [96, 64]]))

    def test_deux_prises_de_resolutions_differentes_la_meme_ligne(self):
        """Lot G (12/12/2026) : une prise à une autre résolution que la mire
        et une prise à la sienne ont la même ligne (« Prête à mesurer »,
        « Mesurer »). Plus de « Ajouter une calibration en… » sur la ligne ni
        de « Remplacer la mire » ou de calibration dans le menu « ⋯ »."""
        import fish_annotate as fa

        self.synced_mire()
        self._calibrated_96x64()
        self.with_take()
        good_l, good_r = self.root / "disque" / "OK_G.MP4", self.root / "disque" / "OK_D.MP4"
        for path, shade in ((good_l, 10), (good_r, 40)):
            _write_video_size(path, 30, shade, (96, 64))
        fa.attach_media_pair(self.sid, str(good_l), str(good_r), frame_offset=0)
        self.sessions.refresh()
        self.sessions.selectedTakes
        self.assertTrue(self.sessions.waitProbes(20))
        self.sessions.refresh()
        self.app.processEvents()
        window = self.page(1440, 900)
        QTest.qWait(300)
        takes = self.sessions.selectedTakes
        self.assertEqual([t["statusLabel"] for t in takes], ["Prête à mesurer"] * 2)
        self.assertTrue(takes[0]["resolutionDetail"])
        self.assertEqual(self.sessions.nextStep["label"], "Mesurer la prise 1")
        self.assertEqual([p.property("word") for p in self.shown(window, "takeSyncStatus")], ["Prête à mesurer"] * 2)
        buttons = self.shown(window, "takeActionButton")
        self.assertEqual([b.property("text") for b in buttons], ["Mesurer", "Mesurer"])
        # Le détail de résolution : au survol du nom de la prise 1, nulle part ailleurs.
        self.assertEqual([lab.property("tip") for lab in self.shown(window, "takeRowLabel")],
                         [takes[0]["resolutionDetail"], ""])
        self.assertEqual(self.shown(window, "takeResolutionWarning"), [])
        for name in ("replaceMireRow", "takeCalibrationRow", "takeCalibrationHeader", "newSessionRow"):
            self.assertIsNone(window.findChild(QObject, name), name)
        self.assertEqual(self.shown(window, "takeMoreButton"), [], "aucune autre session : pas de menu « ⋯ »")
        self.assertEqual(self.warnings, [])

    def test_prise_a_une_autre_resolution_la_ligne_mesure(self):
        """Lot G : « Mire 64 × 48 manquante » et « Importer la mire 64 × 48 »
        sont retirés. La ligne dit « Prête à mesurer » et son bouton ouvre la
        prise dans Mesure, sans question."""
        self._calibrated_96x64()
        self.with_take()
        self.sessions.selectedTakes
        self.assertTrue(self.sessions.waitProbes(20))
        self.sessions.refresh()
        self.app.processEvents()
        window = self.page(1440, 900)
        QTest.qWait(300)
        take = self.sessions.selectedTakes[0]
        self.assertEqual(take["statusLabel"], "Prête à mesurer")
        texts = self.texts(window)
        self.assertFalse([t for t in texts if "manquante" in t or t.startswith("Filmée en")], texts)
        self.assertEqual(self.sessions.nextStep.get("pairId"), take["pairId"])
        button = self.one(window, "takeActionButton")
        self.assertEqual(button.property("text"), "Mesurer")
        self.click(window, button)
        self.sessions.waitTakeVerified(20)
        # La bascule copie l'établi hors du fil de l'interface (lot N).
        self.assertTrue(self.sessions.waitContextLoaded(20))
        QTest.qWait(300)
        self.assertFalse(window.findChild(QObject, "addTakesDialog").property("opened"))
        self.assertIsNone(window.findChild(QObject, "takeFormatConfirmDialog"))
        self.assertEqual(sc.read_active()["pair_id"], take["pairId"], "la prise est ouverte")
        self.assertEqual(self.ctrl.currentPage, 4)
        self.assertEqual(self.warnings, [])

    def test_tuile_indisponible_en_retrait(self):
        self.with_take()
        window = self.page(1366, 768)
        self.open_import(window)
        tile = self.one(window, "importTileMireTake")
        self.assertFalse(tile.property("available"))
        self.assertLess(tile.property("opacity"), 0.7)
        self.assertEqual(self.one(window, "importTilePc").property("opacity"), 1.0)


class PagesRouteToImportTest(unittest.TestCase):
    """Les volets et pages renvoient à Importer ; plus jamais « Charger depuis Sync »."""

    ROOT = Path(__file__).resolve().parents[2] / "src" / "interface" / "qml"

    def test_plus_de_chargement_propre_aux_volets(self):
        panel = (self.ROOT / "components" / "ContextSidePanel.qml").read_text(encoding="utf-8")
        for gone in ("Charger depuis Sync", "Recharger dernière paire", "Choisir sur le PC",
                     "pickLeftVideo", "pickRightVideo", "loadVideosFromSync()\n"):
            self.assertNotIn(gone, panel.replace("Calib.loadVideosFromSync()", ""))
        # 30/11 (second juge) : plus de bouton d'import dans les volets.
        self.assertNotIn("Importer…", panel)
        # Lot S : la carte d'origine ne reste que dans le panneau de la
        # Synchronisation ; Calibration la répétait, le tiroir de Mesure ne
        # garde que la détection.
        self.assertEqual(panel.count("OriginCard {"), 1, "Synchro seule")
        for qml in self.ROOT.rglob("*.qml"):
            if "AquaMeasure" in qml.relative_to(self.ROOT).parts:
                continue
            source = qml.read_text(encoding="utf-8")
            self.assertNotIn("Charger depuis Sync", source, qml.name)
            self.assertNotIn("Ajouter des vidéos du site", source, qml.name)

    def test_un_seul_bouton_importer(self):
        """Un seul bouton porte « Importer » : la barre (pages 2 à 4) et
        l'en-tête de la session ; plus aucun dans les blocs ni les volets."""
        import re

        bar = (self.ROOT / "components" / "SessionBar.qml").read_text(encoding="utf-8")
        block = bar[bar.index('objectName: "sessionBarAddButton"'):]
        block = block[:block.index("onClicked")]
        self.assertIn('qsTr("Importer")', block)
        self.assertIn("solid: root.importIsNext", block)
        page = (self.ROOT / "pages" / "SessionsPage.qml").read_text(encoding="utf-8")
        buttons = re.findall(r'icon: "import"', page)
        self.assertEqual(len(buttons), 1, "un seul bouton d'import dans la page Sessions")
        for name in ("loadMireButton", "addMireVideosLink", "changeMireVideosLink", "addTakesButton"):
            self.assertNotIn(f'objectName: "{name}"', page)
        panel = (self.ROOT / "components" / "ContextSidePanel.qml").read_text(encoding="utf-8")
        self.assertNotIn('icon: "import"', panel)


if __name__ == "__main__":
    unittest.main()
