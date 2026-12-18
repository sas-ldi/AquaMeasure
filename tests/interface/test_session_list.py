"""Liste des sessions : recherche, filtres, tri, mémorisation, session masquée.

Trois niveaux :

- le modèle seul (`SessionFilterModel`), sur des lignes fabriquées : recherche
  sans casse ni accents (nom, lieu, opérateur, notes, fichiers vidéo), chaque
  filtre, leurs combinaisons, chaque tri, les groupes, 500 sessions ;
- le vrai `SessionController` sur une base temporaire : faits lus en base
  (vidéo introuvable, calibration, dernière modification), réglages mémorisés
  dans `camera_parameters/sessions_list.json`, session masquée qui reste
  ouverte ;
- la vraie page (`SessionsPage.qml`) branchée sur ce contrôleur : champ de
  recherche, Ctrl+F, Échap, puces de filtre, compteur, menu de tri, état
  « 0 session », bandeau « masquée par le filtre », 500 sessions.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
FV_ROOT = REPO_ROOT / "annotations"
for candidate in (APP_ROOT, REPO_ROOT, FV_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import src  # noqa: E402

for namespace_part in (APP_ROOT / "src", FV_ROOT / "src"):
    if str(namespace_part) not in src.__path__:
        src.__path__.append(str(namespace_part))

import main as app_main  # noqa: E402

from src.annodb.connection import init_db  # noqa: E402
from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as session_module  # noqa: E402
from src.controllers.app_controller import AppController  # noqa: E402
from src.models import session_rows_model as rows_module  # noqa: E402
from src.models.session_rows_model import (  # noqa: E402
    SessionFilterModel,
    SessionRowsModel,
    fold,
    row_facts,
)
from src.util import paths  # noqa: E402

TODAY = date(2026, 11, 27)  # un vendredi : la semaine va du 23 au 29


def _side(name: str, available: bool = True) -> dict:
    return {"media_id": f"m-{name}", "name": name, "available": available}


def _row(
    sid: str,
    name: str,
    site: str,
    day: str,
    status: str = "planned",
    *,
    operator: str = "",
    notes: str = "",
    takes: int = 0,
    measured: int = 0,
    missing: bool = False,
    calibrated: bool = False,
    fish: int = 0,
    updated: str = "",
) -> dict:
    pairs = []
    for index in range(takes):
        pairs.append({
            "pair_id": f"{sid}-p{index}",
            "left": _side(f"GX01{sid}{index:02d}.MP4", not (missing and index == 0)),
            "right": _side(f"GX02{sid}{index:02d}.MP4"),
            "measurement_count": 3 if index < measured else 0,
            "calibration_sha256": "",
        })
    return {
        "session_id": sid, "name": name, "site": site, "session_date": day, "status": status,
        "status_label": status, "operator": operator, "notes": notes, "pairs": pairs,
        "pair_count": takes, "calibrated": calibrated, "observation_count": fish,
        "updated_at": updated or f"{day}T08:00:00",
    }


def sample_rows() -> list[dict]:
    return [
        _row("a", "Récif Nord - matin", "Nosy Ve", "2026-11-25", "active", operator="Kevine Rasoa",
             takes=3, measured=1, calibrated=True, fish=24, updated="2026-11-26T18:00:00"),
        _row("b", "Passe de Toliara", "Toliara", "2026-11-10", "active", notes="Houle forte, visibilité 6 m",
             takes=2, measured=2, calibrated=True, fish=61, updated="2026-11-12T09:00:00"),
        _row("c", "Lagon Sud", "Ifaty", "2026-11-28", "planned", operator="Thomas Lamy"),
        _row("d", "Tombant d'Anakao", "Anakao", "2026-12-03", "planned", takes=2, missing=True),
        _row("e", "Herbier de Sarodrano", "Nosy Ve", "2026-10-02", "done", takes=4, measured=4,
             calibrated=True, fish=130, updated="2026-10-20T10:00:00"),
        _row("f", "Épave du Winterton", "Toliara", "2026-09-14", "exported", takes=1, measured=1,
             calibrated=True, fish=7, updated="2026-09-15T10:00:00"),
    ]


class FilterModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.source = SessionRowsModel()
        self.model = SessionFilterModel(self.source)
        self.model.set_today(TODAY)
        self.source.set_rows(sample_rows())

    def ids(self) -> list[str]:
        role = SessionRowsModel.SessionIdRole
        return [self.model.data(self.model.index(i, 0), role) for i in range(self.model.rowCount())]

    # ── recherche ────────────────────────────────────────────────────────

    def test_recherche_sans_casse_ni_accents(self):
        self.assertEqual(fold("Récif NORD"), "recif nord")
        for typed in ("recif", "RÉCIF", "Recif Nord", "nord récif"):
            self.model.search = typed
            self.assertEqual(self.ids(), ["a"], typed)
        self.model.search = "epave"
        self.assertEqual(self.ids(), ["f"])

    def test_recherche_dans_lieu_operateur_notes_et_fichiers_video(self):
        for typed, expected in (
            ("toliara", ["b", "f"]),          # lieu (et nom)
            ("kevine", ["a"]),                # opérateur
            ("visibilite", ["b"]),            # notes, sans accent
            ("gx01d00", ["d"]),               # fichier vidéo gauche d'une prise
            ("GX02e03.mp4", ["e"]),           # fichier vidéo droite
            ("rien de tel", []),
        ):
            self.model.search = typed
            self.assertEqual(sorted(self.ids()), expected, typed)
        self.model.search = "   "
        self.assertEqual(len(self.ids()), 6, "des espaces seuls ne filtrent rien")

    def test_compteur_et_effacement(self):
        self.assertEqual(self.model.counterText, "6 sessions")
        self.model.search = "nosy"
        self.assertEqual(self.model.counterText, "2 sur 6")
        self.assertTrue(self.model.filtered)
        self.assertFalse(self.model.filterActive, "la recherche n'est pas un filtre")
        self.model.clearSearch()
        self.assertEqual(self.model.search, "")
        self.assertEqual(self.model.count, 6)

    # ── filtres ──────────────────────────────────────────────────────────

    def test_filtre_statut(self):
        self.model.toggleStatus("active")
        self.assertEqual(sorted(self.ids()), ["a", "b"])
        self.model.toggleStatus("done")
        self.assertEqual(sorted(self.ids()), ["a", "b", "e", "f"], "exportée = terminée")
        self.assertEqual(self.model.statuses, ["active", "done"])
        self.model.toggleStatus("active")
        self.assertEqual(sorted(self.ids()), ["e", "f"])
        self.model.toggleStatus("inconnu")
        self.assertEqual(self.model.statuses, ["done"])
        self.model.toggleStatus("planned")
        self.model.toggleStatus("done")
        self.assertEqual(sorted(self.ids()), ["c", "d"])

    def test_filtre_videos_introuvables(self):
        self.model.missingOnly = True
        self.assertEqual(self.ids(), ["d"])
        self.assertTrue(self.model.filterActive)

    def test_filtre_non_calibree(self):
        self.model.uncalibratedOnly = True
        self.assertEqual(sorted(self.ids()), ["c", "d"])

    def test_filtre_reste_a_mesurer(self):
        self.model.toMeasureOnly = True
        # a : 1 prise sur 3 mesurée ; d : aucune. b est finie, c n'a pas de
        # prise, e et f sont terminées.
        self.assertEqual(sorted(self.ids()), ["a", "d"])

    def test_filtre_lieu(self):
        self.assertEqual(self.model.sites, ["Anakao", "Ifaty", "Nosy Ve", "Toliara"])
        self.model.site = "Nosy Ve"
        self.assertEqual(sorted(self.ids()), ["a", "e"])
        self.model.site = ""
        self.assertEqual(self.model.count, 6)

    def test_filtre_periode(self):
        self.model.period = "week"       # du 23 au 29 novembre 2026
        self.assertEqual(sorted(self.ids()), ["a", "c"])
        self.model.period = "month"      # novembre 2026
        self.assertEqual(sorted(self.ids()), ["a", "b", "c"])
        self.model.setCustomPeriod("2026-09-01", "2026-10-31")
        self.assertEqual(self.model.period, "custom")
        self.assertEqual(sorted(self.ids()), ["e", "f"])
        self.model.setCustomPeriod("2026-12-01", "")
        self.assertEqual(self.ids(), ["d"])
        self.model.setCustomPeriod("", "2026-09-14")
        self.assertEqual(self.ids(), ["f"], "la borne est comprise")
        self.model.setCustomPeriod("pas une date", "")
        self.assertEqual(self.ids(), ["f"], "une date illisible ne change rien")
        self.model.period = ""
        self.assertEqual(self.model.count, 6)

    def test_filtres_combines_et_tout_effacer(self):
        self.model.site = "Nosy Ve"
        self.model.toggleStatus("active")
        self.model.toMeasureOnly = True
        self.model.search = "recif"
        self.assertEqual(self.ids(), ["a"])
        self.model.search = "herbier"
        self.assertEqual(self.ids(), [], "chaque critère restreint les autres")
        self.assertEqual(self.model.counterText, "0 sur 6")
        self.model.setSort("name")
        self.model.clearAll()
        self.assertEqual(self.model.count, 6)
        self.assertFalse(self.model.filtered)
        self.assertEqual(self.model.search, "")
        self.assertEqual(self.model.sortKey, "name", "le tri n'est pas un filtre")

    # ── tri et groupes ───────────────────────────────────────────────────

    def test_tri_par_defaut_date_recente_en_haut_par_groupe(self):
        self.assertTrue(self.model.grouped)
        self.assertEqual(self.model.sortKey, "date")
        self.assertTrue(self.model.descending)
        # En cours, puis À venir, puis Terminées ; la plus récente d'abord.
        self.assertEqual(self.ids(), ["a", "b", "d", "c", "e", "f"])
        self.model.toggleDirection()
        self.assertEqual(self.ids(), ["b", "a", "c", "d", "f", "e"], "les groupes ne s'inversent pas")

    def test_liste_plate_des_qu_un_statut_est_filtre_ou_un_autre_tri(self):
        self.model.toggleStatus("active")
        self.assertFalse(self.model.grouped)
        self.model.toggleStatus("active")
        self.assertTrue(self.model.grouped)
        self.model.setSort("name")
        self.assertFalse(self.model.grouped)
        self.assertEqual(self.ids(), ["f", "e", "c", "b", "a", "d"], "É et E sont la même lettre")
        self.model.toggleDirection()
        self.assertEqual(self.ids(), ["d", "a", "b", "c", "e", "f"])

    def test_chaque_tri(self):
        expected = {
            "site": ["d", "c", "e", "a", "f", "b"],       # lieu, puis nom
            "modified": ["d", "c", "a", "b", "e", "f"],   # dernière modification
            "fish": ["e", "b", "a", "f", "c", "d"],       # nombre de poissons
            "progress": ["f", "e", "b", "a", "c", "d"],   # part des prises mesurées, puis nom
        }
        for key, order in expected.items():
            self.model.setSort(key)
            self.assertEqual(self.ids(), order, key)
        self.model.setSort("inconnu")
        self.assertEqual(self.model.sortKey, "progress")
        self.model.setSort("date")
        self.model.toggleStatus("planned")
        self.assertEqual(self.ids(), ["d", "c"], "date décroissante, liste plate")

    def test_role_rang_de_la_session(self):
        self.model.setSort("name")
        role = SessionFilterModel.SourceIndexRole
        self.assertEqual(self.model.roleNames()[role], b"sourceIndex")
        first = self.model.data(self.model.index(0, 0), role)
        self.assertEqual(self.source.row_at(first)["session_id"], "f")
        self.assertTrue(self.model.shows_source_row(first))
        self.model.search = "lagon"
        self.assertFalse(self.model.shows_source_row(first))
        self.assertFalse(self.model.shows_source_row(-1))

    # ── mémorisation ─────────────────────────────────────────────────────

    def test_etat_repris_tel_quel(self):
        self.model.search = "Nosy"
        self.model.toggleStatus("done")
        self.model.missingOnly = True
        self.model.site = "Nosy Ve"
        self.model.setCustomPeriod("2026-10-01", "2026-10-31")
        self.model.setSort("fish")
        self.model.toggleDirection()
        state = json.loads(json.dumps(self.model.state()))
        other = SessionFilterModel(self.source)
        other.restore(state)
        self.assertEqual(other.state(), self.model.state())
        self.assertEqual(other.search, "Nosy")
        self.assertEqual(other.sortKey, "fish")
        self.assertFalse(other.descending)

    def test_etat_abime_garde_les_valeurs_par_defaut(self):
        self.model.restore({"sort": "n'importe quoi", "period": "siecle", "statuses": "active",
                            "date_from": "hier"})
        self.assertEqual(self.model.sortKey, "date")
        self.assertEqual(self.model.period, "")
        self.assertEqual(self.model.dateFrom, "")
        self.model.restore(None)
        self.assertEqual(self.model.count, 6)

    def test_lieu_filtre_disparu_ne_vide_pas_la_liste(self):
        self.model.site = "Ifaty"
        self.assertEqual(self.ids(), ["c"])
        self.source.set_rows([row for row in sample_rows() if row["session_id"] != "c"])
        self.assertEqual(self.model.site, "")
        self.assertEqual(self.model.count, 5)

    # ── charge ───────────────────────────────────────────────────────────

    def test_cinq_cents_sessions_sans_ralentir(self):
        rows = []
        for n in range(500):
            rows.append(_row(
                f"s{n:03d}", f"Sortie {n:03d} récif {'nord' if n % 2 else 'sud'}",
                ("Nosy Ve", "Ifaty", "Anakao", "Toliara", "Sarodrano")[n % 5],
                f"2026-{1 + n % 12:02d}-{1 + n % 28:02d}",
                ("active", "planned", "done")[n % 3], takes=4, measured=n % 5,
                missing=n % 50 == 0, calibrated=n % 4 != 0, fish=n,
            ))
        started = time.perf_counter()
        self.source.set_rows(rows)
        loaded = time.perf_counter() - started
        self.assertEqual(self.model.counterText, "500 sessions")
        emitted = []
        self.model.changed.connect(lambda: emitted.append(1))
        started = time.perf_counter()
        for typed in ("s", "so", "sor", "sort", "sorti", "sortie", "sortie 1", "sortie 12", "nord", ""):
            self.model.search = typed
        self.model.toggleStatus("active")
        self.model.missingOnly = True
        self.model.setSort("fish")
        self.model.setSort("name")
        self.model.clearAll()
        elapsed = time.perf_counter() - started
        self.assertEqual(len(emitted), 15)
        self.assertEqual(self.model.count, 500)
        # 15 changements de critère sur 500 sessions : chacun reste loin sous
        # l'image (16 ms) qu'une frappe peut se permettre.
        self.assertLess(elapsed / 15, 0.05, f"{elapsed:.3f} s pour 15 changements")
        self.assertLess(loaded, 0.5, f"chargement de la liste : {loaded:.3f} s")
        self.model.search = "sortie 123"
        self.assertEqual(self.ids(), ["s123"])

    def test_faits_d_une_ligne(self):
        facts = row_facts(sample_rows()[3])
        self.assertTrue(facts["missing"])
        self.assertFalse(facts["calibrated"])
        self.assertTrue(facts["to_measure"])
        self.assertEqual(facts["day"], date(2026, 12, 3))
        self.assertIn("gx01d00.mp4", facts["haystack"])
        legacy = row_facts({"name": "Ancienne", "site": "X", "left": _side("L.mp4", False),
                            "right": _side("R.mp4"), "calibration_sha256": "abc"})
        self.assertTrue(legacy["missing"], "session d'avant les prises multiples")
        self.assertTrue(legacy["calibrated"])


# ── Vrai contrôleur, base temporaire ─────────────────────────────────────


def _write_video(path: Path, frames: int, shade: int) -> None:
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (64, 48))
    assert writer.isOpened(), f"encodeur indisponible pour {path}"
    for i in range(frames):
        writer.write(np.full((48, 64, 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()


class RealControllerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="session_list_")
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
            self._set_env(name, value)
        from src.annodb import storage_config

        storage_config.invalidate_cache()
        self.addCleanup(storage_config.invalidate_cache)
        orig_dir = paths.camera_params_dir
        paths.camera_params_dir = staticmethod(lambda: self.cam)
        self.addCleanup(setattr, paths, "camera_params_dir", orig_dir)
        init_db(self.root / "annotations.db", seed=True)
        self.ctrl = None
        self.addCleanup(self._close)

    def _set_env(self, name: str, value: str) -> None:
        previous = os.environ.get(name)
        os.environ[name] = value
        if previous is None:
            self.addCleanup(os.environ.pop, name, None)
        else:
            self.addCleanup(os.environ.__setitem__, name, previous)

    def _close(self) -> None:
        self._drop()
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    def _drop(self) -> None:
        if self.ctrl is None:
            return
        self.app.processEvents()
        # Un réglage de liste en attente est écrit maintenant, dans le dossier
        # de ce test, et non plus tard dans celui du test suivant.
        self.ctrl.sessions().flushListState()
        # Aperçus et vignettes en cours : finis avant d'effacer le dossier.
        self.ctrl.sessions().waitPreviews(10)
        self.ctrl.sessions().waitThumbnails(10)
        # Sondes et preuves d'empreinte aussi : la fermeture du contrôleur les
        # attend (un fil de sonde gardait la vidéo ouverte, WinError 32).
        self.assertTrue(self.ctrl.sessions().shutdown(), "fils de lecture finis à la fermeture")
        # Référentiel et bilan de session se lisent en tâche de fond : leurs
        # fils rendent la base avant qu'elle soit effacée.
        self.ctrl.data().shutdown()
        self.ctrl.measure().resetForNewSession()
        # Une ouverture en vol est attendue, ses lecteurs rendus (WinError 32
        # sur R1.mp4 au nettoyage, 18/12/2026).
        self.ctrl.measure().shutdown()
        self.ctrl.deleteLater()
        self.ctrl = None
        self.app.processEvents()

    def open_app(self) -> AppController:
        self._drop()
        self.ctrl = AppController()
        self.app.processEvents()
        self.ctrl.sessions().refresh()
        return self.ctrl

    @property
    def sessions(self):
        return self.ctrl.sessions()

    @property
    def listing(self):
        return self.ctrl.sessions().sessionList

    def create(self, name: str, site: str, day: str, **fields) -> str:
        import fish_annotate as fa

        return fa.create_session(name=name, site=site, session_date=day, **fields)["session_id"]

    def names(self) -> list[str]:
        role = SessionRowsModel.NameRole
        return [self.listing.data(self.listing.index(i, 0), role) for i in range(self.listing.rowCount())]

    def select(self, sid: str) -> None:
        self.sessions.selectSession(self.sessions._sessions.index_of(sid))
        self.app.processEvents()

    def seed(self) -> dict[str, str]:
        import fish_annotate as fa

        ids = {
            "recif": self.create("Récif Nord - matin", "Nosy Ve", "2026-11-25", operator="Kevine",
                                 notes="Courant fort"),
            "lagon": self.create("Lagon Sud", "Ifaty", "2026-11-28"),
            "passe": self.create("Passe de Toliara", "Toliara", "2026-10-02"),
        }
        self.videos = {}
        for shade, name in enumerate(("GX010041", "GX020041", "GX010042", "GX020042")):
            path = self.root / "disque" / f"{name}.MP4"
            _write_video(path, 12, 30 * shade)
            self.videos[name] = str(path)
        fa.add_takes(ids["recif"], [(self.videos["GX010041"], self.videos["GX020041"])])
        fa.add_takes(ids["passe"], [(self.videos["GX010042"], self.videos["GX020042"])])
        fa.update_session(ids["passe"], status="done")
        return ids


class ControllerListTest(RealControllerCase):
    def test_faits_lus_en_base_videos_calibration_modification(self):
        import fish_annotate as fa

        ids = self.seed()
        # « Passe » : calibrée (fichiers rangés), et sa vidéo droite disparaît.
        directory = sc.calibration_dir(ids["passe"])
        directory.mkdir(parents=True)
        for name in paths.CALIB_REQUIRED_FILES:
            np.save(directory / name, np.eye(3))
        os.remove(self.videos["GX020042"])
        fa.add_observation(
            self.videos["GX010041"], 1, {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
            source="manual", frame_ref="absolute", measurement_mm=120.0,
        )
        self.open_app()
        rows = {row["name"]: row for row in self.sessions._all_rows()}
        self.assertTrue(rows["Passe de Toliara"]["calibrated"])
        self.assertFalse(rows["Lagon Sud"]["calibrated"])
        self.assertRegex(rows["Lagon Sud"]["updated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")

        self.listing.search = "gx020042"
        self.assertEqual(self.names(), ["Passe de Toliara"], "nom du fichier vidéo d'une prise")
        self.listing.search = "courant"
        self.assertEqual(self.names(), ["Récif Nord - matin"], "notes")
        self.listing.clearSearch()
        self.listing.missingOnly = True
        self.assertEqual(self.names(), ["Passe de Toliara"])
        self.listing.missingOnly = False
        self.listing.uncalibratedOnly = True
        self.assertEqual(sorted(self.names()), ["Lagon Sud", "Récif Nord - matin"])
        self.listing.uncalibratedOnly = False
        self.listing.setSort("fish")
        self.assertEqual(self.names()[0], "Récif Nord - matin")
        self.listing.setSort("modified")
        self.assertEqual(self.names()[0], "Récif Nord - matin", "l'annotation est la plus récente")

    def test_reglages_memorises_entre_deux_ouvertures(self):
        self.seed()
        self.open_app()
        self.listing.search = "Récif"
        self.listing.toggleStatus("active")
        self.listing.site = "Nosy Ve"
        self.listing.setSort("name")
        self.listing.toggleDirection()
        self.sessions.flushListState()
        stored = json.loads((self.cam / session_module.LIST_STATE_FILE).read_text(encoding="utf-8"))
        self.assertEqual(stored["search"], "Récif")
        self.assertEqual(stored["sort"], "name")
        # Le réglage est un fichier d'interface, pas la base.
        self.assertEqual(Path(self.cam / session_module.LIST_STATE_FILE).parent, self.cam)

        self.open_app()   # l'application est relancée
        self.assertEqual(self.listing.search, "Récif")
        self.assertEqual(self.listing.statuses, ["active"])
        self.assertEqual(self.listing.site, "Nosy Ve")
        self.assertEqual(self.listing.sortKey, "name")
        self.assertTrue(self.listing.descending)
        self.assertEqual(self.names(), ["Récif Nord - matin"])
        self.assertEqual(self.listing.counterText, "1 sur 3")

    def test_reglage_ecrit_seul_apres_un_changement(self):
        self.seed()
        self.open_app()
        self.listing.search = "lagon"
        target = self.cam / session_module.LIST_STATE_FILE
        self.assertFalse(target.exists(), "ouvrir la liste n'écrit rien")
        end = time.time() + 3
        while not target.is_file() and time.time() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["search"], "lagon")

    def test_session_masquee_reste_ouverte_et_on_le_dit(self):
        ids = self.seed()
        self.open_app()
        self.select(ids["recif"])
        changes = []
        self.sessions.selectedHiddenChanged.connect(lambda: changes.append(self.sessions.selectedHidden))
        self.assertFalse(self.sessions.selectedHidden)
        self.listing.search = "lagon"
        self.assertTrue(self.sessions.selectedHidden)
        self.assertEqual(self.sessions.selectedId, ids["recif"], "la session ouverte ne change pas")
        self.assertEqual(self.sessions.activeContext["sessionId"], ids["recif"])
        self.assertIn(True, changes)
        # Rafraîchir la liste ne la fait pas non plus changer.
        self.sessions.refresh()
        self.assertEqual(self.sessions.selectedId, ids["recif"])
        self.assertTrue(self.sessions.selectedHidden)
        self.listing.clearAll()
        self.assertFalse(self.sessions.selectedHidden)
        self.assertEqual(self.sessions.selectedSite, "Nosy Ve")
        self.assertEqual(self.sessions.selectedDate, "2026-11-25")

    def test_filtre_videos_introuvables_suit_le_relink(self):
        ids = self.seed()
        moved = self.root / "disque2"
        os.rename(self.root / "disque", moved)
        self.open_app()
        self.listing.missingOnly = True
        self.assertEqual(sorted(self.names()), ["Passe de Toliara", "Récif Nord - matin"])
        self.select(ids["recif"])
        self.assertEqual(self.sessions.missingCount, 2)
        from unittest.mock import patch

        with patch("src.controllers.session_controller.threading.Thread", _ImmediateThread):
            self.sessions.relinkFolder(str(moved))
        self.app.processEvents()
        self.assertEqual(self.sessions.missingCount, 0)
        # La session réparée sort du filtre ; elle reste ouverte, et c'est dit.
        self.assertEqual(self.names(), ["Passe de Toliara"])
        self.assertEqual(self.sessions.selectedId, ids["recif"])
        self.assertTrue(self.sessions.selectedHidden)


class _ImmediateThread:
    def __init__(self, *, target, daemon: bool):
        self._target = target

    def start(self):
        self._target()


# ── Vraie page, vrai contrôleur ──────────────────────────────────────────


def tree(window):
    out, stack = [], [window.contentItem()]
    while stack:
        item = stack.pop()
        out.append(item)
        stack.extend(item.childItems())
    return out


class RealPageCase(RealControllerCase):
    """La vraie page Sessions branchée sur le vrai contrôleur (outils de test)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        QQuickStyle.setStyle("Basic")
        for filename in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "consola.ttf"):
            font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
            if font_path.exists():
                QFontDatabase.addApplicationFont(str(font_path))
        cls.app.setFont(QFont("Segoe UI"))
        cls.qml_root = app_main._prepare_qml_module(APP_ROOT)

    def page(self, width=1366, height=768):
        ctrl = self.ctrl or self.open_app()
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.qml_root))
        for name, value in (
            ("Sessions", ctrl.sessions()), ("Annotator", ctrl.annotator()), ("App", ctrl),
            ("Data", ctrl.data()), ("AppSansFont", "Segoe UI"), ("AppMonoFont", "Consolas"),
        ):
            self.engine.rootContext().setContextProperty(name, value)
        self.warnings = []
        self.engine.warnings.connect(lambda errs: self.warnings.extend(e.toString() for e in errs))
        component = QQmlComponent(self.engine)
        component.setData(
            # Ctrl+F : le raccourci unique de Main.qml, qui appelle la
            # recherche de la page affichée (`focusPageSearch`).
            ("import QtQuick\nimport QtQuick.Window\nimport AquaMeasure\n"
             "Window { width: %d; height: %d; color: Theme.bg\n"
             "SessionsPage { id: page; anchors.fill: parent; anchors.margins: 16 }\n"
             "Shortcut { sequences: [StandardKey.Find]; onActivated: page.focusPageSearch() }\n}"
             % (width, height)).encode(),
            QUrl("inline:session-list.qml"),
        )
        while component.isLoading():
            QTest.qWait(20)
        window = component.create()
        self.assertIsNotNone(window, [e.toString() for e in component.errors()])

        def close():
            window.close()
            window.deleteLater()
            component.deleteLater()
            self.app.processEvents()
            self.engine.deleteLater()
            self.app.processEvents()

        # Dernier enregistré, premier exécuté : la fenêtre se ferme avant le
        # contrôleur et avant l'effacement du dossier temporaire.
        self.addCleanup(close)
        window.show()
        window.requestActivate()
        QTest.qWait(450)
        return window

    def one(self, window, name):
        found = [o for o in tree(window) if o.objectName() == name and o.isVisible()]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def visible(self, window, name):
        return [o for o in tree(window) if o.objectName() == name and o.isVisible()]

    def click(self, window, item):
        pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, pos.toPoint())
        QTest.qWait(120)

    def cards(self, window) -> list[str]:
        cards = self.visible(window, "sessionCard")
        cards.sort(key=lambda c: c.mapToScene(QPointF(0, 0)).y())
        return [str(c.property("model").property("name")) if isinstance(c.property("model"), QObject)
                else self._card_title(c) for c in cards]

    def _card_title(self, card) -> str:
        # Textes visibles seulement : le pied de carte sans événement est caché (lot R).
        texts = [t for t in self._under(card) if t.inherits("QQuickText") and t.isVisible()]
        texts.sort(key=lambda t: (t.mapToScene(QPointF(0, 0)).y(), t.mapToScene(QPointF(0, 0)).x()))
        return str(texts[0].property("text"))

    def _under(self, item):
        out, stack = [], [item]
        while stack:
            current = stack.pop()
            out.append(current)
            stack.extend(current.childItems())
        return out

    def titles(self, window) -> list[str]:
        heads = self.visible(window, "sessionGroupTitle")
        heads.sort(key=lambda h: h.mapToScene(QPointF(0, 0)).y())
        return [str(h.property("text")) for h in heads]


class SessionListQmlTest(RealPageCase):
    # ── recherche ────────────────────────────────────────────────────────

    def test_recherche_en_direct_ctrl_f_et_echap(self):
        import fish_annotate as fa
        from datetime import timedelta

        ids = self.seed()
        # « Lagon Sud » doit rester une sortie future : datée du 28/11 en dur,
        # elle passait « En cours » dès le 29/11 (une sortie passée s'affiche
        # « En cours », `_display_row`) et prenait la tête du groupe.
        fa.update_session(ids["lagon"], session_date=(date.today() + timedelta(days=3)).isoformat())
        window = self.page()
        self.assertEqual(self.cards(window), ["Récif Nord - matin", "Lagon Sud", "Passe de Toliara"])
        self.assertEqual(self.titles(window), ["En cours", "À venir", "Terminées"])
        self.assertEqual(self.one(window, "sessionCounter").property("text"), "3 sessions")
        field = self.one(window, "sessionSearchField")
        self.assertFalse(field.hasActiveFocus())
        self.assertEqual(field.property("placeholderText"), "Rechercher")

        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier)
        QTest.qWait(80)
        self.assertTrue(field.hasActiveFocus(), "Ctrl+F place le curseur dans la recherche")
        for key in "recif":
            QTest.keyClick(window, key)
        QTest.qWait(150)
        self.assertEqual(self.cards(window), ["Récif Nord - matin"])
        self.assertEqual(self.one(window, "sessionCounter").property("text"), "1 sur 3")
        self.assertEqual(self.listing.search, "recif")

        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(150)
        self.assertEqual(field.property("text"), "", "Échap vide la recherche")
        self.assertEqual(len(self.cards(window)), 3)
        self.assertTrue(field.hasActiveFocus())
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(80)
        self.assertFalse(field.hasActiveFocus(), "champ vide : Échap rend le clavier")
        self.assertEqual(self.warnings, [])

    def test_zero_session_et_lien_effacer_la_recherche(self):
        self.seed()
        window = self.page()
        self.listing.search = "introuvable ailleurs"
        QTest.qWait(200)
        self.assertEqual(self.cards(window), [])
        self.assertEqual(self.one(window, "sessionListEmptyText").property("text"), "0 session")
        link = self.one(window, "sessionListEmptyClearSearch")
        self.assertEqual(link.property("text"), "Effacer la recherche")
        self.assertEqual(self.one(window, "sessionSearchField").property("text"), "introuvable ailleurs")
        self.click(window, link)
        self.assertEqual(self.listing.search, "")
        self.assertEqual(len(self.cards(window)), 3)
        self.assertEqual(self.visible(window, "sessionListEmpty"), [])
        self.assertEqual(self.warnings, [])

    # ── filtres ──────────────────────────────────────────────────────────

    def test_puces_de_filtre_compteur_et_tout_effacer(self):
        self.seed()
        window = self.page()
        self.assertEqual(self.visible(window, "clearFiltersButton"), [], "aucun filtre : pas de bouton")
        names = ("filterStatusActive", "filterStatusPlanned", "filterStatusDone", "filterMissing",
                 "filterUncalibrated", "filterToMeasure", "filterSite", "filterPeriod")
        chips = {name: self.one(window, name) for name in names}
        tips = [chips[name].property("tip") for name in names]
        self.assertEqual(tips, ["En cours", "À venir", "Terminées", "Vidéos introuvables",
                                "Non calibrées", "Reste à mesurer", "Lieu", "Période"])
        column = self.one(window, "sessionList")
        for chip in chips.values():
            self.assertFalse(chip.property("active"))
            right = chip.mapToScene(QPointF(chip.width(), 0)).x()
            self.assertLessEqual(right, column.mapToScene(QPointF(column.width(), 0)).x() + 1,
                                 "les puces tiennent dans la colonne")
        self.assertEqual(len({round(c.mapToScene(QPointF(0, 0)).y()) for c in chips.values()}), 1,
                         "une seule rangée à 1366 px")

        self.click(window, chips["filterStatusDone"])
        self.assertTrue(chips["filterStatusDone"].property("active"))
        self.assertEqual(self.cards(window), ["Passe de Toliara"])
        self.assertEqual(self.titles(window), [], "filtre de statut : liste plate")
        self.assertEqual(self.one(window, "sessionCounter").property("text"), "1 sur 3")
        self.click(window, chips["filterToMeasure"])
        self.assertEqual(self.cards(window), [], "terminée et rien à mesurer")
        self.assertEqual(self.one(window, "sessionListEmptyClearAll").property("text"), "Tout effacer")
        clear = self.one(window, "clearFiltersButton")
        self.click(window, clear)
        self.assertEqual(len(self.cards(window)), 3)
        self.assertEqual(self.listing.statuses, [])
        self.assertEqual(self.visible(window, "clearFiltersButton"), [])
        self.assertEqual(self.warnings, [])

    def test_filtre_lieu_et_periode_par_leurs_menus(self):
        self.seed()
        self.open_app()
        self.listing.set_today(TODAY)
        window = self.page()
        self.click(window, self.one(window, "filterSite"))
        QTest.qWait(250)
        choices = self.visible(window, "siteChoice")
        self.assertEqual(sorted(c.property("text") for c in choices), ["Ifaty", "Nosy Ve", "Toliara"])
        self.click(window, next(c for c in choices if c.property("text") == "Ifaty"))
        QTest.qWait(250)
        self.assertEqual(self.cards(window), ["Lagon Sud"])
        self.assertEqual(self.one(window, "filterSite").property("tip"), "Lieu : Ifaty")
        self.assertTrue(self.one(window, "filterSite").property("active"))
        self.listing.site = ""

        self.click(window, self.one(window, "filterPeriod"))
        QTest.qWait(250)
        rows = {c.property("text"): c for c in self.visible(window, "periodChoice")}
        self.assertEqual(sorted(rows), ["Ce mois", "Cette semaine", "Toutes les dates"])
        self.click(window, rows["Cette semaine"])
        QTest.qWait(250)
        self.assertEqual(sorted(self.cards(window)), ["Lagon Sud", "Récif Nord - matin"])
        self.assertEqual(self.one(window, "filterPeriod").property("tip"), "Période : cette semaine")

        # « Choisir » : deux dates saisies, validées par Entrée.
        self.click(window, self.one(window, "filterPeriod"))
        QTest.qWait(250)
        start = self.one(window, "periodFromField")
        start.forceActiveFocus()
        start.setProperty("text", "2026-10-01")
        self.one(window, "periodToField").setProperty("text", "2026-10-31")
        QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(250)
        self.assertEqual(self.listing.period, "custom")
        self.assertEqual(self.cards(window), ["Passe de Toliara"])
        self.assertEqual(self.one(window, "filterPeriod").property("tip"),
                         "Période : du 01/10/2026 au 31/10/2026")
        self.assertEqual(self.warnings, [])

    # ── tri ──────────────────────────────────────────────────────────────

    def test_menu_de_tri(self):
        self.seed()
        window = self.page()
        button = self.one(window, "sessionSortButton")
        self.assertEqual(button.property("tip"), "Tri : date de sortie, décroissant")
        self.click(window, button)
        QTest.qWait(250)
        choices = self.visible(window, "sortChoice")
        choices.sort(key=lambda c: c.mapToScene(QPointF(0, 0)).y())
        self.assertEqual([c.property("text") for c in choices],
                         ["Date de sortie", "Nom", "Lieu", "Dernière modification",
                          "Nombre de poissons", "Avancement"])
        self.assertEqual([c.property("checked") for c in choices], [True] + [False] * 5)
        self.assertTrue(self.one(window, "sortDescending").property("checked"))
        self.click(window, choices[1])
        QTest.qWait(150)
        self.assertEqual(self.listing.sortKey, "name")
        self.assertEqual(self.cards(window), ["Lagon Sud", "Passe de Toliara", "Récif Nord - matin"])
        self.assertEqual(self.titles(window), [], "tri par nom : liste plate")
        self.click(window, self.one(window, "sortDescending"))
        QTest.qWait(150)
        self.assertEqual(self.cards(window), ["Récif Nord - matin", "Passe de Toliara", "Lagon Sud"])
        self.assertEqual(self.warnings, [])

    # ── sélection ────────────────────────────────────────────────────────

    def test_session_masquee_par_le_filtre(self):
        ids = self.seed()
        self.open_app()
        self.select(ids["recif"])
        window = self.page()
        self.assertEqual(self.visible(window, "selectedHiddenNotice"), [])
        self.listing.search = "lagon"
        QTest.qWait(200)
        self.assertEqual(self.one(window, "selectedHiddenText").property("text"),
                         "Cette session est masquée par le filtre")
        self.assertEqual(self.one(window, "sessionTitle").property("text"), "Récif Nord - matin")
        self.assertEqual(self.sessions.selectedId, ids["recif"])
        self.click(window, self.one(window, "selectedHiddenClear"))
        QTest.qWait(200)
        self.assertEqual(self.visible(window, "selectedHiddenNotice"), [])
        self.assertEqual(self.listing.search, "")
        # Cliquer une carte de la liste filtrée ouvre bien cette session-là.
        self.listing.setSort("name")
        QTest.qWait(150)
        card = [c for c in self.visible(window, "sessionCard") if self._card_title(c) == "Lagon Sud"][0]
        self.click(window, card)
        self.assertEqual(self.sessions.selectedId, ids["lagon"])
        self.assertEqual(self.warnings, [])

    # ── charge ───────────────────────────────────────────────────────────

    def test_cinq_cents_sessions_dans_la_page(self):
        from src.annodb.connection import session_scope
        from src.annodb.sessions import create_session

        with session_scope() as db:
            for n in range(500):
                create_session(
                    db, name=f"Sortie {n:03d}", site=("Nosy Ve", "Ifaty", "Anakao")[n % 3],
                    session_date=f"2026-{1 + n % 12:02d}-{1 + n % 28:02d}",
                    status=("active", "planned", "done")[n % 3],
                )
        started = time.perf_counter()
        self.open_app()
        opened = time.perf_counter() - started
        window = self.page()
        self.assertEqual(self.one(window, "sessionCounter").property("text"), "500 sessions")
        cards = [o for o in tree(window) if o.objectName() == "sessionCard"]
        self.assertLess(len(cards), 60, "seules les cartes proches de l'écran existent")
        started = time.perf_counter()
        for typed in ("s", "so", "sor", "sort", "sortie", "sortie 4", "sortie 42"):
            self.listing.search = typed
            self.app.processEvents()
        typing = time.perf_counter() - started
        QTest.qWait(150)
        expected = sorted(f"Sortie {n:03d}" for n in range(500) if "42" in f"{n:03d}")
        shown = self.cards(window)
        self.assertTrue(shown and set(shown) <= set(expected), shown)
        self.assertEqual(self.one(window, "sessionCounter").property("text"),
                         f"{len(expected)} sur 500")
        self.assertLess(typing / 7, 0.1, f"{typing:.2f} s pour 7 frappes, page comprise")
        print(f"\n[500 sessions] ouverture et lecture de la liste : {opened:.2f} s ; "
              f"7 frappes : {typing * 1000:.0f} ms", flush=True)
        self.assertEqual(self.warnings, [])


if __name__ == "__main__":
    unittest.main()
