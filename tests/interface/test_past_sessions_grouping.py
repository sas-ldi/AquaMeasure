"""Sessions passées jamais commencées : « En cours », pas « À venir » (retour terrain).

Une session datée d'hier, jamais commencée, restait rangée sous « À venir »,
parmi les sorties à préparer. Elle s'affiche désormais sous « En cours » ; son
statut en base ne change qu'au premier travail réel.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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

from src.annodb.connection import init_db  # noqa: E402
from src.annodb.sessions import STATUS_ACTIVE, STATUS_LABELS, STATUS_PLANNED  # noqa: E402
from src.controllers.app_controller import AppController  # noqa: E402
from src.models.session_rows_model import SessionRowsModel  # noqa: E402
from src.util import paths  # noqa: E402


class PastSessionsGroupingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="past_sessions_")
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        cam = root / "camera_parameters"
        cam.mkdir()
        from src.annodb.rectify import ENV_CAMERA_PARAMS

        for name, value in (
            (ENV_CAMERA_PARAMS, str(cam)),
            ("FISH_VISION_DB", str(root / "annotations.db")),
            ("AQUAMEASURE_STORAGE_CONFIG", str(root / "storage.json")),
            ("FISH_VISION_SETTINGS", str(root / "settings.json")),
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
        paths.camera_params_dir = staticmethod(lambda: cam)
        self.addCleanup(setattr, paths, "camera_params_dir", orig_dir)
        init_db(root / "annotations.db", seed=True)
        self.ctrl = AppController()
        self.app.processEvents()

    def tearDown(self):
        self.ctrl.deleteLater()
        self.app.processEvents()
        from src.annodb import connection

        if connection._engine is not None:
            connection._engine.dispose()
            connection._engine = None
            connection._SessionLocal = None
        connection._migrated_paths.clear()

    def _shown(self, session_id: str) -> tuple[str, str]:
        model = self.ctrl.sessions().sessions
        row = model.index(model.index_of(session_id), 0)
        return (
            model.data(row, SessionRowsModel.StatusRole),
            model.data(row, SessionRowsModel.StatusLabelRole),
        )

    def test_une_sortie_passee_jamais_commencee_est_en_cours(self):
        import fish_annotate as fa

        day = lambda delta: (datetime.now() + timedelta(days=delta)).strftime("%Y-%m-%d")  # noqa: E731
        past = fa.create_session(site="Hier", session_date=day(-1))["session_id"]
        today = fa.create_session(site="Aujourd'hui", session_date=day(0))["session_id"]
        future = fa.create_session(site="Demain", session_date=day(1))["session_id"]
        S = self.ctrl.sessions()
        S.refresh()

        self.assertEqual(self._shown(past), (STATUS_ACTIVE, STATUS_LABELS[STATUS_ACTIVE]))
        self.assertEqual(self._shown(today), (STATUS_PLANNED, STATUS_LABELS[STATUS_PLANNED]))
        self.assertEqual(self._shown(future), (STATUS_PLANNED, STATUS_LABELS[STATUS_PLANNED]))
        # Rien n'a été fait : la base garde « À venir ».
        self.assertEqual(fa.get_session(past)["status"], STATUS_PLANNED)
        self.assertIn("2 à venir", S.statusText)

        # Premier travail réel : la base passe « En cours », l'affichage ne bouge pas.
        self.assertTrue(S._start_session_if_due(past))
        self.assertEqual(fa.get_session(past)["status"], STATUS_ACTIVE)
        self.assertEqual(self._shown(past), (STATUS_ACTIVE, STATUS_LABELS[STATUS_ACTIVE]))


if __name__ == "__main__":
    unittest.main()
