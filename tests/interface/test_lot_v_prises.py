"""Lot V : choisir et nommer les prises (demande du 17/12/2026).

« Comment tu fais s'il y a cinq prises ? Des flèches pour choisir ? Et clic
droit pour les renommer, pour ne pas être perdu ? » Une sortie de terrain,
c'est la mire puis une vidéo par heure : dix à vingt prises.

- Nom par défaut utile sans rien faire : « Prise 3 · 08:52 », l'heure de
  début lue dans la vidéo, le même dans la barre, la page Sessions et le bilan.
- Beaucoup de prises : la barre montre la prise ouverte entre deux flèches
  (précédente, suivante), son menu les liste toutes ; Ctrl+Page préc. / suiv.
  au clavier. C'est le repli existant, pas une seconde règle de place.
- Renommer : clic droit sur la pastille (ou « Renommer » dans le menu de la
  prise, page Sessions). Le nom remplace « Prise N », l'heure reste.

Partie 1 : vrai contrôleur, vraie base, vidéos MP4 datées. Partie 2 : vraie
fenêtre `Main.qml`, fausses sessions.
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
FV_ROOT = REPO_ROOT / "annotations"
for candidate in (APP_ROOT, Path(__file__).resolve().parent, REPO_ROOT, FV_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import test_video_layout_qml as vl  # noqa: E402 - charge le greffon QML avant OpenCV
import numpy as np  # noqa: E402
from PySide6.QtCore import QObject, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtQml import QQmlComponent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import src  # noqa: E402

for namespace_part in (APP_ROOT / "src", FV_ROOT / "src"):
    if str(namespace_part) not in src.__path__:
        src.__path__.append(str(namespace_part))

from src.annodb.connection import init_db, session_scope  # noqa: E402
from src.annodb import sessions as sessions_mod  # noqa: E402
from src.controllers.app_controller import AppController  # noqa: E402
from src.util import paths, take_pairing  # noqa: E402

MP4_EPOCH_SHIFT = 2082844800  # les dates des MP4 comptent depuis 1904


def write_dated_video(path: Path, shade: int, started: datetime | None) -> str:
    """Petite vidéo MP4 ; `started` est écrit dans son en-tête comme le fait
    une caméra (heure de son horloge), None laisse l'en-tête sans date."""
    import cv2

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (64, 48))
    assert writer.isOpened(), f"encodeur indisponible pour {path}"
    for i in range(30):
        writer.write(np.full((48, 64, 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()
    if started is not None:
        data = bytearray(path.read_bytes())
        at = data.find(b"mvhd")
        assert at > 0 and data[at + 4] == 0, "en-tête MP4 inattendu"
        stamp = int(started.replace(tzinfo=timezone.utc).timestamp()) + MP4_EPOCH_SHIFT
        data[at + 8:at + 12] = struct.pack(">I", stamp)
        path.write_bytes(bytes(data))
        assert take_pairing.container_start(str(path)) is not None
    return str(path)


class TakeNamesControllerTest(unittest.TestCase):
    """Le nom d'une prise, du fichier vidéo jusqu'à la barre et au bilan."""

    HOURS = (datetime(2026, 12, 4, 7, 2), datetime(2026, 12, 4, 8, 52), None)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lot_v_prises_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.cam = self.root / "camera_parameters"
        self.cam.mkdir()
        from src.annodb.rectify import ENV_CAMERA_PARAMS

        for name, value in (
            (ENV_CAMERA_PARAMS, str(self.cam)),
            ("FISH_VISION_DB", str(self.root / "annotations.db")),
            ("AQUAMEASURE_STORAGE_CONFIG", str(self.root / "storage.json")),
            ("FISH_VISION_SETTINGS", str(self.root / "settings.json")),
        ):
            previous = os.environ.get(name)
            os.environ[name] = value
            if previous is None:
                self.addCleanup(os.environ.pop, name, None)
            else:
                self.addCleanup(os.environ.__setitem__, name, previous)
        from src.annodb import storage_config

        storage_config.invalidate_cache()
        self.addCleanup(storage_config.invalidate_cache)
        orig_dir = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: self.cam)
        self.addCleanup(setattr, paths, "camera_params_dir", orig_dir)
        init_db(self.root / "annotations.db", seed=True)
        pairs = []
        for index, started in enumerate(self.HOURS):
            pairs.append((write_dated_video(self.root / f"L{index}.mp4", 40 * index, started),
                          write_dated_video(self.root / f"R{index}.mp4", 40 * index + 9, started)))
        self.ctrl = AppController()
        self.app.processEvents()
        import fish_annotate as fa

        self.fa = fa
        self.sid = fa.create_session(site="Ifaty", session_date="2026-12-04")["session_id"]
        for left, right in pairs:
            fa.attach_media_pair(self.sid, left, right)
        S = self.sessions
        S.refresh()
        S.selectSession(S._sessions.index_of(self.sid))
        self.settle()
        self.pair_ids = [p["pair_id"] for p in fa.get_session(self.sid)["pairs"]]

    def tearDown(self):
        self.sessions.waitProbes(10.0)
        self.app.processEvents()
        self.sessions.shutdown()
        self.ctrl.data().shutdown()
        self.ctrl.deleteLater()
        self.app.processEvents()
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    @property
    def sessions(self):
        return self.ctrl.sessions()

    def settle(self):
        """L'aperçu demande les sondes, elles lisent l'heure, l'aperçu se refait."""
        S = self.sessions
        for _ in range(3):
            S.selectedTakes
            self.assertTrue(S.waitProbes(15.0))
            self.app.processEvents()

    def take_labels(self):
        return [t["label"] for t in self.sessions.selectedTakes]

    def chip_labels(self):
        return [c["label"] for c in self.sessions.contextChips if c["kind"] != "calibration"]

    def stored_labels(self):
        return [p["label"] for p in self.fa.get_session(self.sid)["pairs"]]

    def report_labels(self):
        S = self.sessions
        S.refreshReport()
        self.assertTrue(S.waitReport(20.0))
        return [t["label"] for t in S.report.get("takes") or []]

    def test_nom_par_defaut_avec_l_heure_de_la_video_le_meme_partout(self):
        expected = ["Prise 1 · 07:02", "Prise 2 · 08:52", "Prise 3"]
        self.assertEqual(self.take_labels(), expected)
        self.assertEqual(self.chip_labels(), expected)
        self.assertEqual(self.stored_labels(), expected, "l'heure est retenue en base, avec la prise")
        self.assertEqual(self.report_labels(), expected)
        for label in expected:
            self.assertNotIn("—", label)

    def test_renommer_le_nom_remplace_le_numero_l_heure_reste(self):
        S = self.sessions
        self.assertTrue(S.renameTake(self.pair_ids[1], "  Banc   nord "))
        expected = ["Prise 1 · 07:02", "Banc nord · 08:52", "Prise 3"]
        self.assertEqual(self.take_labels(), expected)
        self.assertEqual(self.chip_labels(), expected)
        self.assertEqual(self.stored_labels(), expected)
        self.assertEqual(self.report_labels(), expected)
        take = S.selectedTakes[1]
        self.assertEqual((take["name"], take["defaultName"], take["number"]), ("Banc nord", "Prise 2", 2))
        self.assertEqual(take["phrase"], "prise « Banc nord »")
        self.assertEqual(S._take_phrase(self.pair_ids[0]), "prise 1")
        chip = next(c for c in S.contextChips if c["pairId"] == self.pair_ids[1])
        self.assertEqual((chip["name"], chip["defaultName"]), ("Banc nord", "Prise 2"))

    def test_nom_vide_la_prise_reprend_son_numero(self):
        S = self.sessions
        self.assertTrue(S.renameTake(self.pair_ids[2], "Herbier"))
        self.assertEqual(self.take_labels()[2], "Herbier")
        self.assertTrue(S.renameTake(self.pair_ids[2], "   "))
        self.assertEqual(self.take_labels(), ["Prise 1 · 07:02", "Prise 2 · 08:52", "Prise 3"])

    def test_nom_en_double_permis_l_heure_departage(self):
        S = self.sessions
        self.assertTrue(S.renameTake(self.pair_ids[0], "Tombant"))
        self.assertTrue(S.renameTake(self.pair_ids[1], "Tombant"))
        self.assertEqual(self.take_labels()[:2], ["Tombant · 07:02", "Tombant · 08:52"])

    def test_nom_borne(self):
        S = self.sessions
        self.assertEqual(S.takeNameMax, sessions_mod.TAKE_NAME_MAX)
        self.assertTrue(S.renameTake(self.pair_ids[2], "x" * 400))
        self.assertEqual(S.selectedTakes[2]["name"], "x" * sessions_mod.TAKE_NAME_MAX)

    def test_prise_supprimee_puis_renommee_refus_sans_degat(self):
        S = self.sessions
        gone = self.pair_ids[0]
        self.assertTrue(S.detachTake(gone))
        self.assertFalse(S.renameTake(gone, "Trop tard"))
        self.assertIn("introuvable", S.statusText)
        # F12 : les autres gardent leur numéro, et leur nom.
        self.assertEqual(self.take_labels(), ["Prise 2 · 08:52", "Prise 3"])

    def test_renommer_pendant_un_import_refuse_et_dit_pourquoi(self):
        S = self.sessions
        S._set_busy(True, "Import des vidéos…")
        try:
            self.assertFalse(S.renameTake(self.pair_ids[1], "Pendant l'import"))
            self.assertEqual(S.statusText, "Import des vidéos…")
        finally:
            S._set_busy(False)
        self.assertEqual(self.stored_labels()[1], "Prise 2 · 08:52")
        # Une fois l'import fini, le même geste passe.
        self.assertTrue(S.renameTake(self.pair_ids[1], "Après l'import"))
        self.assertEqual(self.take_labels()[1], "Après l'import · 08:52")

    def test_heure_jamais_ecrite_pendant_un_import(self):
        """La base est prise par l'import : l'heure attend la sonde suivante."""
        S = self.sessions
        with session_scope() as db:
            sessions_mod.set_pair_start(db, self.pair_ids[0], None)
        S.refresh()
        self.assertEqual(self.stored_labels()[0], "Prise 1 · 07:02", "relue dès la sélection")
        with session_scope() as db:
            sessions_mod.set_pair_start(db, self.pair_ids[0], None)
        S._set_busy(True, "Import des vidéos…")
        try:
            S._selected["pairs"][0]["start_text"] = ""
            S._remember_take_starts()
            self.assertEqual(self.stored_labels()[0], "Prise 1")
        finally:
            S._set_busy(False)
        S._remember_take_starts()
        self.assertEqual(self.stored_labels()[0], "Prise 1 · 07:02")

    def test_phrases_d_etat_avec_le_nom(self):
        S = self.sessions
        self.assertTrue(S.renameTake(self.pair_ids[0], "Platier"))
        # Le bouton d'étape suivante nomme la prise comme la barre.
        step = S._after_calibration_step({"kind": "export"}, S.selectedTakes)
        self.assertEqual(step["label"], "Mesurer la prise « Platier »")
        step = S._after_calibration_step({"kind": "export"}, S.selectedTakes[1:])
        self.assertEqual(step["label"], "Mesurer la prise 2")
        self.assertTrue(S.detachTake(self.pair_ids[0]))
        self.assertEqual(S.statusText, "Prise « Platier » retirée de la session")
        self.assertTrue(S.detachTake(self.pair_ids[1]))
        self.assertEqual(S.statusText, "Prise 2 retirée de la session")


def _named(window, name):
    return [i for i in vl.tree(window) if i.objectName() == name]


def _shown(item):
    while item is not None:
        if not item.isVisible() or item.opacity() < 0.5:
            return False
        item = item.parentItem()
    return True


def _box(item):
    top_left = item.mapToScene(QPointF(0, 0))
    return top_left.x(), top_left.x() + item.width()


class TakeBarQmlTest(unittest.TestCase):
    """La barre du haut avec 2, 6 et 15 prises ; le clic droit ; le clavier."""

    report: dict = {}

    @classmethod
    def setUpClass(cls):
        vl.VideoLayoutQmlTest.setUpClass.__func__(cls)
        cls.qml_main = vl.APP_ROOT / "qml" / "Main.qml"
        import main as app_main

        app_main._load_bundled_fonts(vl.APP_ROOT / "resources" / "fonts")
        sessions = cls.sessions
        sessions._with_active = True
        sessions.selectSession(sessions.row("s-recif"))
        sessions.set_active("s-recif")
        cls.saved_takes = list(sessions._details["s-recif"]["takes"])
        cls.saved_active = dict(sessions._details["s-recif"]["active"])

    @classmethod
    def tearDownClass(cls):
        cls.sessions._details["s-recif"]["takes"] = cls.saved_takes
        cls.sessions._details["s-recif"]["active"] = cls.saved_active
        vl.VideoLayoutQmlTest.tearDownClass.__func__(cls)

    def set_takes(self, count, active):
        """`count` prises nommées comme sur le terrain, la n° `active` ouverte."""
        sessions = self.sessions
        detail = sessions._details["s-recif"]
        base = dict(self.saved_takes[0])
        detail["takes"] = [dict(base, pairId=f"p{i + 1}", position=i, number=i + 1, name="", defaultName=f"Prise {i + 1}",
                                label=f"Prise {i + 1} · {7 + i // 2:02d}:{(i % 2) * 30 + 2:02d}")
                           for i in range(count)]
        detail["active"] = {"kind": "prise", "pairId": f"p{active}", "label": detail["takes"][active - 1]["label"]}
        sessions.calls.clear()
        sessions.selectedChanged.emit()
        sessions.activeSessionChanged.emit()

    def main_window(self, width, height=768, page=4):
        self.controller.currentPage = page
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(self.qml_main)))
        while component.isLoading():
            QTest.qWait(10)
        window = component.create()
        self.assertIsNotNone(window, [str(e) for e in component.errors()])
        self._objects.extend((component, window))
        self.addCleanup(window.close)
        window.setProperty("visibility", 2)
        window.setWidth(width)
        window.setHeight(height)
        window.show()
        QTest.qWait(600)
        return window

    def click(self, window, item, button=Qt.LeftButton):
        pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        QTest.mouseClick(window, button, Qt.NoModifier, pos)
        QTest.qWait(250)

    def shown(self, window, name):
        return [i for i in _named(window, name) if _shown(i) and i.width() > 0]

    def test_quinze_prises_la_prise_ouverte_entre_ses_deux_fleches(self):
        self.set_takes(15, active=8)
        for width in (1280, 1366, 1920):
            with self.subTest(width=width):
                window = self.main_window(width)
                fold = self.shown(window, "sessionChipFold")
                prev, nxt = self.shown(window, "sessionChipPrev"), self.shown(window, "sessionChipNext")
                self.assertEqual((len(fold), len(prev), len(nxt)), (1, 1, 1))
                self.assertEqual(self.shown(window, "sessionChip"), [], "aucune rangée qui déborde")
                label = _named(window, "sessionChipFoldLabel")
                self.assertEqual(label[0].property("text"), "Prise 8 · 10:32")
                self.assertFalse(label[0].property("truncated"))
                add = self.shown(window, "sessionBarAddButton")[0]
                boxes = [_box(i) for i in (prev[0], fold[0], nxt[0], add)]
                for (_a, a_right), (b_left, _b) in zip(boxes, boxes[1:]):
                    self.assertLessEqual(a_right, b_left + 0.5, (width, boxes))
                self.assertLessEqual(boxes[-1][1], width + 0.5)
                # Flèches : la prise d'à côté, en un clic.
                self.sessions.calls.clear()
                self.click(window, nxt[0])
                self.click(window, prev[0])
                self.assertEqual([c for c in self.sessions.calls if c[0] == "activateTake"],
                                 [("activateTake", "p9"), ("activateTake", "p7")])
                window.close()

    def test_menu_liste_toutes_les_prises_nom_heure_etat_et_reste_dans_la_fenetre(self):
        self.set_takes(15, active=14)
        window = self.main_window(1366, 768)
        self.click(window, self.shown(window, "sessionChipFold")[0])
        menu = window.findChild(QObject, "sessionChipFoldMenu")
        self.assertTrue(menu.property("visible"))
        self.assertEqual(menu.property("count"), 16)  # la mire et quinze prises
        texts = [i.property("text") for i in _named(window, "sessionChipFoldItem")]
        self.assertIn("Prise 3 · 08:02 · fait", texts)
        self.assertLessEqual(menu.property("y") + menu.property("height"), 768)
        # Ouvert sur la prise en cours, même en bas d'une longue liste.
        self.assertEqual(menu.property("currentIndex"), 14)
        menu.close()

    def test_bouts_de_liste_la_fleche_s_eteint(self):
        self.set_takes(15, active=15)
        window = self.main_window(1366)
        prev, nxt = self.shown(window, "sessionChipPrev")[0], _named(window, "sessionChipNext")[0]
        self.assertTrue(prev.property("possible"))
        self.assertFalse(nxt.property("possible"))
        self.click(window, nxt)
        self.assertEqual([c for c in self.sessions.calls if c[0].startswith("activate")], [])

    def test_clavier_precedente_suivante(self):
        self.set_takes(6, active=1)
        window = self.main_window(1920, 1080)
        window.requestActivate()
        QTest.qWait(100)
        QTest.keyClick(window, Qt.Key_PageDown, Qt.ControlModifier)
        QTest.keyClick(window, Qt.Key_PageUp, Qt.ControlModifier)
        QTest.qWait(150)
        # Depuis la prise 1 : la suivante est la 2, la précédente la mire.
        self.assertEqual([c for c in self.sessions.calls if c[0].startswith("activate")],
                         [("activateTake", "p2"), ("activateCalibration",)])

    def test_peu_de_prises_la_rangee_reste_sans_fleches(self):
        """Une seule règle de place : tant que les pastilles tiennent, rien ne change."""
        self.set_takes(2, active=1)
        window = self.main_window(1920, 1080)
        self.assertEqual(len(self.shown(window, "sessionChip")), 3)
        for name in ("sessionChipFold", "sessionChipPrev", "sessionChipNext"):
            self.assertEqual(self.shown(window, name), [], name)

    def test_clic_droit_sur_une_pastille_la_renomme(self):
        self.set_takes(2, active=1)
        window = self.main_window(1920, 1080)
        chips = sorted(self.shown(window, "sessionChip"), key=lambda i: _box(i)[0])
        # La mire ne se renomme pas.
        self.click(window, chips[0], Qt.RightButton)
        self.assertEqual(self.shown(window, "takeRenameField"), [])
        self.click(window, chips[2], Qt.RightButton)
        field = self.shown(window, "takeRenameField")
        self.assertEqual(len(field), 1)
        self.assertEqual((field[0].property("text"), field[0].property("placeholderText")), ("", "Prise 2"))
        self.assertTrue(field[0].property("activeFocus"))
        for char in "Banc nord":
            QTest.keyClick(window, char)
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(250)
        self.assertIn(("renameTake", "p2", "Banc nord"), self.sessions.calls)
        self.assertEqual(self.shown(window, "takeRenameField"), [])
        labels = [i.property("text") for i in vl.tree(window)
                  if i.parentItem() is not None and i.property("text") == "Banc nord"]
        self.assertTrue(labels, "le nom se voit tout de suite sur la pastille")
        # Aucun appel d'ouverture : le clic droit ne change pas de prise.
        self.assertEqual([c for c in self.sessions.calls if c[0].startswith("activate")], [])

    def test_echap_annule_le_renommage(self):
        self.set_takes(2, active=1)
        window = self.main_window(1920, 1080)
        chips = sorted(self.shown(window, "sessionChip"), key=lambda i: _box(i)[0])
        self.click(window, chips[1], Qt.RightButton)
        self.assertEqual(len(self.shown(window, "takeRenameField")), 1)
        QTest.keyClick(window, "X")
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(250)
        self.assertEqual(self.shown(window, "takeRenameField"), [])
        self.assertEqual([c for c in self.sessions.calls if c[0] == "renameTake"], [])

    def test_clic_droit_sur_la_prise_repliee(self):
        self.set_takes(15, active=4)
        window = self.main_window(1366)
        self.click(window, self.shown(window, "sessionChipFold")[0], Qt.RightButton)
        field = self.shown(window, "takeRenameField")
        self.assertEqual(len(field), 1)
        self.assertEqual(field[0].property("placeholderText"), "Prise 4")
        self.assertFalse(window.findChild(QObject, "sessionChipFoldMenu").property("visible"))
        QTest.keyClick(window, Qt.Key_Escape)

    def test_page_sessions_renommer_dans_le_menu_et_au_clic_droit(self):
        self.set_takes(3, active=1)
        window = self.main_window(1920, 1080, page=7)
        QTest.qWait(400)
        labels = sorted(self.shown(window, "takeRowLabel"), key=lambda i: i.mapToScene(QPointF(0, 0)).y())
        self.assertEqual(len(labels), 3)
        self.click(window, labels[1], Qt.RightButton)
        field = self.shown(window, "takeRenameField")
        self.assertEqual(len(field), 1)
        self.assertEqual(field[0].property("placeholderText"), "Prise 2")
        for char in "Herbier":
            QTest.keyClick(window, char)
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(250)
        self.assertIn(("renameTake", "p2", "Herbier"), self.sessions.calls)
        # Le menu « … » de la prise (il existe dès qu'une autre session peut la recevoir).
        more = sorted(self.shown(window, "takeMoreButton"), key=lambda i: i.mapToScene(QPointF(0, 0)).y())
        self.assertEqual(len(more), 3)
        self.click(window, more[0])
        row = self.shown(window, "takeRenameRow")
        self.assertEqual(len(row), 1)
        self.click(window, row[0])
        field = self.shown(window, "takeRenameField")
        self.assertEqual(len(field), 1)
        self.assertEqual(field[0].property("placeholderText"), "Prise 1")
        QTest.keyClick(window, Qt.Key_Escape)

    def test_aucun_avertissement_qml(self):
        self.set_takes(15, active=2)
        before = len(self.warnings)
        window = self.main_window(1366)
        self.click(window, self.shown(window, "sessionChipFold")[0], Qt.RightButton)
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(100)
        ours = [w for w in self.warnings[before:] if "SessionBar.qml" in w]
        self.assertEqual(ours, [])


if __name__ == "__main__":
    unittest.main()
