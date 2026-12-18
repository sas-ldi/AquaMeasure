"""Vérité restante (équipe H, 07/12/2026) : ce qu'AquaMeasure affiche et garde.

1. Les points A et B d'une mesure : pris sur la vraie triangulation de l'écran
   (pixels source, recalculables), écrits avec la longueur, relus pour
   l'écart gauche/droite d'une prise.
3. Page Données : le registre d'une session compte comme son bilan (même
   règle : toutes ses vidéos, quel que soit le projet, sans plafond de 500).
4. Synchronisation : une convention de signe et de sens, partout.
5. Message en bas : la liste des sessions reste entièrement atteignable.
6. Attentes : page Sessions gardée, image du poisson décodée hors du fil de
   l'interface, catalogue des événements relu sans tout redessiner.
7. Ménage : phrase vraie de l'export de plusieurs sessions, doublon du jeu
   broutage retiré, aucun écran QML mort.
8. Flash à vérifier : « Encadrer le flash » dans le bandeau, détection
   relancée dès les deux zones posées, verdict qui dit qu'une zone a servi.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtTest import QTest

from interface.test_lot_fc_empreintes import APP_ROOT, FingerprintBase  # noqa: E402
from src.controllers import session_context as sc  # noqa: E402
from interface import test_mesure_alertes_2026_11 as alertes  # noqa: E402
from interface import test_synchro_flash_confiance as flash  # noqa: E402
from interface import test_session_list as session_list  # noqa: E402
from src.backend import sync_service  # noqa: E402
from src.util import wording  # noqa: E402

QML = APP_ROOT / "qml"


def _qml_sources() -> dict[str, Path]:
    """Fichiers QML du dépôt (la copie générée `qml/AquaMeasure/` exclue)."""
    return {p.stem: p for p in QML.rglob("*.qml") if "AquaMeasure" not in p.relative_to(QML).parts}


def _points():
    from src.annodb import measurement_points as mp

    return mp


# ── 1. Points A et B ───────────────────────────────────────────────────────
SIZE = (1920, 1080)


def _write_rig(directory: Path) -> None:
    """Banc de synthèse non trivial : distorsion et caméra droite tournée de 1,5°."""
    angle = math.radians(1.5)
    rot = np.array([[math.cos(angle), 0, math.sin(angle)], [0, 1, 0],
                    [-math.sin(angle), 0, math.cos(angle)]])
    mtx = np.array([[1000.0, 0, 960.0], [0, 1000.0, 540.0], [0, 0, 1.0]])
    for name, value in (("mtx1", mtx), ("mtx2", mtx.copy()),
                        ("dist1", np.array([-0.08, 0.02, 0, 0, 0])),
                        ("dist2", np.array([-0.05, 0.01, 0, 0, 0])),
                        ("R", rot), ("T", np.array([[-100.0], [0.0], [0.0]])),
                        ("stereo_rmse", np.asarray([0.5]))):
        np.save(directory / f"{name}.npy", value)
    (directory / "verify").mkdir(exist_ok=True)
    np.save(directory / "verify" / "image_sizes.npy", np.array([list(SIZE), list(SIZE)]))


class PointsDeLaMesureEcranTest(alertes.CalibratedCase):
    def setUp(self):
        super().setUp()
        from src.controllers.measure_controller import MeasureController

        _write_rig(self.cam)
        self.measure = MeasureController()
        self.measure._service._width, self.measure._service._height = SIZE
        self.measure._frame_count = 100
        self.measure.loadCalibration()

    def test_points_bruts_qui_redonnent_la_longueur_de_l_ecran(self):
        from src.annodb.rectify import calibration_sha256_of

        mp = _points()
        m = self.measure
        for left, x, y in ((True, 700.0, 500.0), (True, 1000.0, 520.0),
                           (False, 640.0, 500.0), (False, 940.0, 520.0)):
            m.placePoint(left, x, y)
        self.assertGreater(m.distanceMm, 0.0)
        points = m.measure_points()
        self.assertEqual(points["rectified"]["left"], [[700.0, 500.0], [1000.0, 520.0]])
        self.assertEqual(points["calibration_sha256"], calibration_sha256_of(self.cam))
        # Les points bruts ne sont pas ceux de l'écran (distorsion, rotation)…
        self.assertGreater(abs(points["raw"]["right"][0][0] - 640.0), 1.0)
        # … et redonnent la longueur de l'écran par la calibration seule.
        matrices = {name: np.load(self.cam / f"{name}.npy")
                    for name in ("mtx1", "dist1", "mtx2", "dist2", "R", "T")}
        self.assertAlmostEqual(mp.recompute_length_mm(points, matrices), m.distanceMm, delta=0.5)


class PointsEnregistresTest(alertes.ConfirmationEtTraceTest):
    def test_les_points_partent_avec_la_longueur_et_se_relisent(self):
        import fish_annotate as fa

        mp = _points()
        points = mp.build_points(
            raw_left=[(100.0, 200.0), (300.0, 210.0)], raw_right=[(82.0, 201.0), (281.0, 211.0)],
            rect_left=[(110.0, 200.0), (310.0, 210.0)], rect_right=[(90.0, 200.0), (290.0, 210.0)],
            left_frame_index=5, right_frame_index=5, image_size=(64, 48), length_mm=410.0,
            calibration_sha256="sha-essai")
        with patch.object(self.ctrl.measure(), "measure_points", return_value=dict(points)):
            self._measured(410.0, {})
        self._wait_written(410.0)
        row = fa.list_observations(ann_id=self.ann, limit=1)[0]
        read = mp.stored_points(row["measurement_mm"], row["measurement_points_json"])
        self.assertEqual(read["status"], mp.STATUS_STORED)
        self.assertEqual(read["points"]["raw"], points["raw"])
        # Réouverture de la prise : l'écart gauche/droite de ce poisson est relu.
        self.assertEqual(fa.measured_prise_shifts(self.videos["L1"], "sha-essai"),
                         {("mesure", self.ann): 20.0})
        self.assertEqual(fa.measured_prise_shifts(self.videos["L1"], "autre-calibration"), {})


# Seuls les tests ci-dessus : ceux de la fixture tournent dans leur module.
for _name in [n for n in dir(alertes.ConfirmationEtTraceTest) if n.startswith("test_")]:
    setattr(PointsEnregistresTest, _name, None)


# ── 3. Un seul compte : le registre de la session est celui du bilan ───────
class CompteDeLaSessionTest(FingerprintBase):
    def test_registre_de_la_session_compte_comme_le_bilan(self):
        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.models import MediaAsset, Project, SpatialAnnotation

        sid, _pairs = self._two_takes()
        fa.add_observation(self.videos["L1"], 5, {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
                           source="manual", frame_ref="absolute", measurement_mm=123.0)
        # Une prise venue d'un autre projet (jeu de démonstration) et 505
        # poissons : le registre en montrait 0 (projet) ou 500 (plafond).
        media_l2 = fa.resolve_media_id(self.videos["L2"], create=False)
        geometry = json.dumps({"type": "bbox", "x_min": 1, "y_min": 1, "x_max": 9, "y_max": 9})
        with session_scope() as db:
            other = Project(id=str(uuid.uuid4()), name="demo-broutage")
            db.add(other)
            db.flush()
            db.get(MediaAsset, media_l2).project_id = other.id
            for index in range(505):
                db.add(SpatialAnnotation(
                    id=str(uuid.uuid4()), media_id=media_l2, frame_index=index % 40,
                    frame_ref="absolute", geom_type="bbox", geometry_json=geometry, source="manual"))
        data = self.ctrl.data()
        data._db_ok = True
        self._select(sid)
        self.assertEqual(data.sessionId, sid)
        data.refreshRegistry()
        self.sessions.refreshReport()
        self.assertTrue(self.sessions.waitReport(20))
        self.assertTrue(data.registryIsSession)
        self.assertEqual(data.registryCount, self.sessions.report["fish_count"])
        self.assertEqual(data.registryCount, 506)
        # Relecture : « 506 observations sur cette session, 1 en base ».
        self.assertGreaterEqual(data.registryTotalCount, data.registryCount,
                                "le compte de la session ne dépasse jamais le total en base")
        self.assertEqual(data.registryTotalCount, 506)
        # Lot S : le second registre de Données est retiré ; le compte de la
        # session reste celui du contrôleur, lu par le registre de Mesure.
        self.assertFalse((QML / "pages" / "data" / "DataRegistryTab.qml").exists())
        page = (QML / "pages" / "DataPage.qml").read_text(encoding="utf-8")
        self.assertLess(page.index("Data.loadSessionMetadata()"), page.index("Data.refreshAll()"),
                        "la session d'abord, le registre ensuite")


# ── 4. Synchronisation : une convention de signe et de sens ────────────────
CHECK_VERDICT = {"level": "a_verifier", "is_check": True, "is_sure": False, "is_missing": False,
                 "left_frame": 30, "right_frame": 33, "offset": 3, "reasons": ["deux éclairs"],
                 "proposals": [{"left_frame": 30, "right_frame": 33, "offset": 3}]}


class ConventionDuDecalageTest(flash._Base):
    def setUp(self):
        super().setUp()
        from src.controllers.sync_controller import SyncController

        self.sync = SyncController()
        self.sync._left, self.sync._right = "g.mp4", "d.mp4"
        self.sync._left_fc = self.sync._right_fc = 600
        self.sync._left_out = self.sync._right_out = 599
        self.sync._left_cur = self.sync._right_cur = 0
        self.runs: list[dict] = []
        self.sync._service.run_sync = lambda *a, **k: self.runs.append(dict(k, args=a))

    def test_une_seule_convention_signe_et_sens(self):
        self.assertEqual(wording.offset_text(3), "+3 images")
        self.assertEqual(wording.offset_sense(3), "la droite est en retard de 3 images")
        self.assertEqual(wording.offset_sense(-1), "la droite est en avance de 1 image")
        self.assertEqual(wording.offset_label(0), "0 image")
        self.sync.applyManual(10, 13)  # même instant : gauche 10, droite 13
        self.assertEqual(self.sync.syncOffset, 3)
        self.assertEqual(self.sync.syncOffsetText, "+3 images")
        self.assertEqual(self.sync.syncOffsetLabel, "+3 images (la droite est en retard de 3 images)")
        self.sync._on_flash_verdict(dict(CHECK_VERDICT))
        self.assertIn("+3 images (la droite est en retard de 3 images)", self.sync.flashTitle)
        line = sync_service.verdict_log_line(dict(CHECK_VERDICT, offset=-2))
        self.assertIn("-2 images (la droite est en avance de 2 images)", line)
        from src.controllers.session_controller import format_offset

        self.assertEqual(format_offset(-14), "-14 images")

    def test_aucun_ecran_ne_compose_son_propre_decalage(self):
        # Le jeu du 07/12/2026 : « +3 images » en tête, « 3 images » sur la
        # carte verte (Theme.plural, sans signe). Tout décalage affiché vient
        # de `wording` par les contrôleurs.
        bad = re.compile(r"plural\([^)]*[Oo]ffset|[Oo]ffset[\w.]*\s*>\s*0\s*\?\s*\"\+\"")
        found = [f"{p.name}:{n}" for p in _qml_sources().values()
                 for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
                 if bad.search(line)]
        self.assertEqual(found, [])
        sources = "\n".join(p.read_text(encoding="utf-8")
                            for p in (APP_ROOT / "src").rglob("*.py") if p.name != "wording.py")
        self.assertNotRegex(sources, r"sign = \"\+\" if|décalage[^\n]*:\+d\}")
        panel = (QML / "components" / "ContextSidePanel.qml").read_text(encoding="utf-8")
        self.assertIn("Sync.syncOffsetText", panel)
        # Lot S : la carte verte du panneau (et sa ligne de sens) répétait
        # l'en-tête de la page, qui dit le signe et le sens (offset_label).
        self.assertNotIn("syncResultSense", panel)
        self.assertIn("Sync.syncOffsetLabel", (QML / "pages" / "SyncPage.qml").read_text(encoding="utf-8"))


# ── 8. Flash à vérifier : encadrer le flash ────────────────────────────────
class EncadrerLeFlashTest(ConventionDuDecalageTest):
    test_une_seule_convention_signe_et_sens = None
    test_aucun_ecran_ne_compose_son_propre_decalage = None

    def test_encadrer_puis_detection_relancee_aux_deux_zones(self):
        s = self.sync
        s._on_flash_verdict(dict(CHECK_VERDICT))
        self.assertEqual(s.flashRoiActionLabel, "Encadrer le flash")
        self.assertEqual(s.flashRoiNote, "")
        s.frameFlash()
        self.assertTrue(s.roiModeEnabled)
        self.assertTrue(s.flashRoiPending)
        self.assertIn("vue gauche puis sur la vue droite", s.flashRoiNote)
        s.setLeftRoi(0.4, 0.3, 0.2, 0.2)
        self.assertEqual(self.runs, [], "une seule zone : on attend la seconde")
        self.assertIn("sur la vue droite", s.flashRoiNote)
        s.setRightRoi(0.42, 0.31, 0.2, 0.2)
        self.assertEqual(len(self.runs), 1, "les deux zones posées : détection relancée")
        self.assertEqual(self.runs[0]["left_roi"], (0.4, 0.3, 0.2, 0.2))
        self.assertEqual(self.runs[0]["right_roi"], (0.42, 0.31, 0.2, 0.2))
        self.assertFalse(s.flashRoiPending)
        # Zones déjà posées : le bandeau le dit, le geste devient « Recadrer ».
        self.assertTrue(s.flashRoisSet)
        self.assertEqual(s.flashRoiActionLabel, "Recadrer le flash")
        self.assertIn("Zones du flash posées", s.flashRoiNote)
        # Recadrer avec les mêmes zones relance aussi.
        s.frameFlash()
        s.setLeftRoi(0.4, 0.3, 0.2, 0.2)
        s.setRightRoi(0.42, 0.31, 0.2, 0.2)
        self.assertEqual(len(self.runs), 2)

    def test_le_verdict_dit_qu_une_zone_a_servi(self):
        s = self.sync
        s._on_flash_verdict(dict(CHECK_VERDICT, roi_sides=["gauche", "droite"]))
        self.assertTrue(s.flashTitle.startswith("Flash à vérifier dans la zone encadrée"))
        self.assertEqual(s.flashRoiNote, "", "le titre le dit, la note ne le répète pas")
        sure = dict(CHECK_VERDICT, is_check=False, is_sure=True, roi_sides=["gauche", "droite"])
        self.assertTrue(sync_service.verdict_log_line(sure).startswith(
            "Flash trouvé dans la zone encadrée : gauche image 30"))
        one = dict(CHECK_VERDICT, roi_sides=["gauche"])
        self.assertIn("(vue gauche seulement)", sync_service.verdict_log_line(one))
        self.assertNotIn("zone", sync_service.verdict_log_line(dict(CHECK_VERDICT)))
        missing = {"is_missing": True, "missing": ["droite"], "roi_sides": ["gauche", "droite"]}
        s._on_flash_verdict(missing)
        self.assertEqual(s.flashTitle, "Flash non trouvé dans la zone encadrée sur la vidéo droite")

    def test_le_service_note_les_zones_dans_le_verdict(self):
        import aquameasure

        li, lb, ri, rb, fps = flash._curves("vrai_3_60cm_tous_les_tests")
        answers = iter([(0, li, lb), (0, ri, rb)])
        got = {}
        with patch.object(aquameasure, "detect_flash_frame", lambda *a, **k: next(answers)), \
                patch.object(sync_service, "_video_fps", lambda _p: fps), \
                patch.object(flash.paths, "bind_engine_root", lambda: None):
            w = sync_service.SyncWorker("g.mp4", "d.mp4", 0.0, 0.0, 5.0,
                                        left_roi=(0.1, 0.1, 0.2, 0.2), right_roi=None)
            w.flashVerdict.connect(lambda v: got.setdefault("v", v))
            w.run()
        self.assertEqual(got["v"]["roi_sides"], ["gauche"])

    def test_le_bandeau_porte_le_geste(self):
        page = (QML / "pages" / "SyncPage.qml").read_text(encoding="utf-8")
        band = page[page.index('objectName: "syncFlashBand"'):page.index('objectName: "syncPlayersArea"')]
        self.assertIn('objectName: "syncFlashFrame"', band)
        self.assertIn("Sync.frameFlash()", band)
        self.assertIn("Sync.flashRoiActionLabel", band)
        self.assertIn("Sync.flashRoiNote", band)


# ── 6. Attentes ────────────────────────────────────────────────────────────
class ImageDuPoissonHorsDuFilTest(alertes.CalibratedCase):
    def test_l_image_visee_est_decodee_dans_un_fil_a_part(self):
        from src.controllers.measure_controller import MeasureController

        m = MeasureController()
        threads: list[bool] = []
        cached: set[int] = set()
        gate = threading.Event()

        def decode(index):
            threads.append(threading.current_thread() is threading.main_thread())
            gate.wait(5)
            cached.add(index)

        with patch.object(m._service, "get_rectified_pair", decode), \
                patch.object(m._service, "has_rectified", lambda i: i in cached):
            self.assertFalse(m.prefetch_rectified(17), "pas encore décodée")
            self.assertFalse(m.prefetch_rectified(17), "un seul décodage en cours")
            gate.set()
            end = time.time() + 5
            while not m.prefetch_rectified(17) and time.time() < end:
                time.sleep(0.01)
        self.assertTrue(m.prefetch_rectified(17))
        self.assertEqual(threads, [False], "décodée une fois, jamais sur le fil de l'interface")


class PagesGardeesEtRelecturesTest(unittest.TestCase):
    def test_la_page_sessions_est_gardee_apres_la_premiere_visite(self):
        main = (QML / "Main.qml").read_text(encoding="utf-8")
        block = main[main.index('objectName: "sessionsPageLoader"'):]
        block = block[:block.index("sourceComponent")]
        self.assertIn("active: App.currentPage === 7 || used", block)
        # Lot F : `used` passe à vrai juste après le chargement (sans boucle de liaison).
        self.assertIn("function keep() { used = true }", block)
        self.assertIn("onLoaded: Qt.callLater(sessionsLoader.keep)", block)
        page = (QML / "pages" / "SessionsPage.qml").read_text(encoding="utf-8")
        self.assertIn("onVisibleChanged: if (visible) requestThumbnails()", page)

    def test_ouvrir_dans_la_video_pose_le_poisson_au_tour_suivant(self):
        source = (APP_ROOT / "src" / "controllers" / "session_controller.py").read_text(encoding="utf-8")
        go = source[source.index("        def go() -> bool:"):source.index("    def _try_focus_fish")]
        self.assertNotIn("self._try_focus_fish()", go)
        self.assertIn("QTimer.singleShot(0, self._try_focus_fish)", go)
        focus = source[source.index("    def _try_focus_fish"):source.index("    def waitFishFocus")]
        self.assertIn("observation_frame_ready", focus)


# ── 7. Ménage ─────────────────────────────────────────────────────────────
def _reachable_qml() -> tuple[set[str], dict[str, Path]]:
    """Écrans QML atteints depuis `Main.qml` et le code Python (composant
    utilisé, singleton lu, nom de fichier ou chaîne qui le nomme)."""
    files = _qml_sources()

    def strip(text: str) -> str:
        return re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", text, flags=re.S))

    code = {name: strip(path.read_text(encoding="utf-8")) for name, path in files.items()}

    def refs(text: str) -> set[str]:
        return {name for name in files if (
            re.search(r"(?<![\w.])" + name + r"\s*\{", text)
            or re.search(r"(?<![\w.])" + name + r"\s*\.\w", text)
            or re.search(r"\." + name + r"\s*\{", text)
            or re.search(name + r"\.qml", text)
            or re.search(r"[\"']" + name + r"[\"']", text)
            or re.search(r"\b" + name + r"\s*\{\s*\}", text))}

    python = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                       for p in [*(APP_ROOT / "src").rglob("*.py"), APP_ROOT / "main.py"])
    # Nom de fichier, ou composant créé en ligne (`b"import AquaMeasure\nClosingNotice {}"`).
    roots = {"Main"} | {n for n in files if re.search(n + r"\.qml", python)
                        or re.search(n + r"\s*\{\s*\}", python)}
    seen: set[str] = set()
    todo = list(roots)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo.extend(refs(code[name]) - seen)
    return seen, files


class MenageTest(unittest.TestCase):
    def test_aucun_ecran_qml_mort(self):
        seen, files = _reachable_qml()
        dead = sorted(files[n].relative_to(APP_ROOT).as_posix() for n in set(files) - seen)
        self.assertEqual(dead, [], "écran QML que rien ne charge")
        for gone in ("AppTextArea", "ChoiceTabs", "TrackEventList", "TrackPeckPanel"):
            self.assertNotIn(gone, files)

    def test_un_seul_jeu_broutage(self):
        from src.controllers.data_controller import DataController

        self.assertFalse(hasattr(DataController, "exportGrazingDataset"))
        for path in _qml_sources().values():
            self.assertNotIn("exportGrazingDataset", path.read_text(encoding="utf-8"), path.name)

    def test_la_phrase_de_l_export_de_plusieurs_sessions_dit_vrai(self):
        from src.controllers.pro_tools_controller import ProToolsController
        from src.annodb import export_core

        tools = ProToolsController()
        for fmt in ("csv", "coco", "grazing"):
            tools._session_export_format = fmt
            self.assertEqual(tools.multiExportNote, export_core.multi_session_note(fmt))
        self.assertIn("Un dossier de tableaux par session", export_core.multi_session_note("csv"))
        self.assertIn(f"à partir de {export_core.MIN_SESSIONS_FOR_SESSION_SPLIT} sessions",
                      export_core.multi_session_note("coco"))
        page = (QML / "pages" / "SessionsPage.qml").read_text(encoding="utf-8")
        self.assertIn("ProTools.multiExportNote", page)
        self.assertNotIn("chaque session reste entière en entraînement", page)


# ── 5. Message en bas : la liste des sessions reste atteignable ────────────
class ListeDesSessionsAtteignableQmlTest(session_list.RealPageCase):
    """Vraie page Sessions à 1366 px, cinq sessions, la plus basse ouverte.
    La place qu'un message prend en bas (`NoticeHost.reservedHeight`, retirée
    aux pages par `Main.qml`) ne cache ni la session ouverte, ni le fait que
    la liste continue (barre de défilement visible)."""

    def test_la_session_ouverte_reste_en_vue_et_la_barre_le_dit(self):
        from PySide6.QtCore import QPointF

        for n in range(1, 6):
            self.create(f"Sortie {n}", "Récif", f"2026-12-0{n}")
        self.open_app()
        window = self.page(1366, 768)
        listing = self.one(window, "sessionList")

        def cards():
            return sorted(self.visible(window, "sessionCard"),
                          key=lambda c: c.mapToItem(listing, QPointF(0, 0)).y())

        def inside(card):
            top = card.mapToItem(listing, QPointF(0, 0)).y()
            return top >= -0.5 and top + card.height() <= listing.height() + 0.5

        lowest = [c for c in cards() if inside(c)][-1]
        name = str(lowest.property("model").property("name"))
        self.click(window, lowest)
        QTest.qWait(250)
        # Un message arrive en bas : la page perd sa place.
        window.setHeight(430)
        QTest.qWait(500)
        self.assertGreater(listing.property("contentHeight"), listing.height() + 1)
        shown = [c for c in cards() if str(c.property("model").property("name")) == name]
        self.assertTrue(shown and inside(shown[0]),
                        f"« {name} », session ouverte, reste en vue sous la place du message")
        bar = self.one(window, "sessionListScrollBar")
        from PySide6.QtQml import QQmlExpression, qmlContext

        always = QQmlExpression(qmlContext(bar), bar, "policy === ScrollBar.AlwaysOn").evaluate()[0]
        self.assertIs(always, True, "barre toujours visible (ScrollBar.AlwaysOn)")


# ── Relecture 1. Le décalage de la prise : écran, message, export ───────────
class DecalageDeLaPriseTest(FingerprintBase):
    """Synchro gauche 40 / droite 5 : la page Synchronisation, le message de
    création de la prise et `videos.csv` disent tous les trois -35 images.
    `frame_offset` (début de la timeline, 40) garde son sens dans l'export."""

    def test_ecran_message_et_export_disent_moins_35(self):
        import csv

        import fish_annotate as fa
        from src.annodb.connection import session_scope
        from src.annodb.export_session_tables import CSV_README, export_session_tables
        from src.annodb.models import CaptureSession
        from src.annodb.sessions import session_as_dict

        sid = self._create()
        self._select(sid)
        left, right = self.videos["L1"], self.videos["R1"]
        sc.write_videos(left, right)
        np.save(self.cam / "sync_frames.npy", np.asarray([40, 5], dtype=np.int64))
        sync = self.ctrl.sync()
        sync.reloadForContext()
        self.assertEqual(sync.syncOffsetText, "-35 images")
        screen = sync.syncOffsetLabel
        self.assertEqual(screen, "-35 images (la droite est en avance de 35 images)")

        result = fa.join_loaded_pair(sid, left, right)
        self.assertEqual(result["action"], "attached")
        self.sessions._finish_pair_attached(dict(result, left=left, right=right, origin="measure"))
        self._pump()
        created = [t for t in self._notices() if "créée dans la session" in t]
        self.assertTrue(created, self._notices())
        self.assertIn(f"décalage figé à {screen}", created[-1])
        self.assertNotIn("+40", created[-1])

        out = self.root / "export-decalage"
        with session_scope() as db:
            capture = db.get(CaptureSession, sid)
            preview = session_as_dict(db, capture, with_stats=True)
            rows = []
            for pair in preview["pairs"]:
                for role in ("left", "right"):
                    media = dict(pair[role])
                    media.update(pair_number=int(pair["position"]) + 1,
                                 role="gauche" if role == "left" else "droite")
                    rows.append(media)
            export_session_tables(db, capture, preview, rows, out)
        with (out / "videos.csv").open(encoding="utf-8-sig", newline="") as handle:
            videos = list(csv.DictReader(handle))
        self.assertEqual({r["decalage_synchro_images"] for r in videos}, {"-35"})
        self.assertEqual({r["frame_offset"] for r in videos}, {"40"}, "frame_offset garde son sens")
        self.assertIn("decalage_synchro_images", CSV_README)


# ── Relecture 5. Un essai importé ne change pas le style des autres ─────────
class StyleDesControlsPartageTest(unittest.TestCase):
    """Ce module importe `test_lot_fc_empreintes`, dont le préchauffage crée un
    moteur QML avec QtQuick.Controls. Le style se fige à ce moment pour tout
    le processus : il doit être celui de l'application (`main.py`), sinon les
    pages mesurées ensuite changent de quelques pixels selon l'ordre des essais
    (aperçus de calibration : 507 px au lieu de 516 à 1366)."""

    def test_le_style_fige_est_celui_de_l_application(self):
        from PySide6.QtQuickControls2 import QQuickStyle

        from main import QUICK_CONTROLS_STYLE

        self.assertEqual(QQuickStyle.name(), QUICK_CONTROLS_STYLE)


if __name__ == "__main__":
    unittest.main()
