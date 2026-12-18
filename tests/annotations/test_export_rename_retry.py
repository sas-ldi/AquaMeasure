"""Export de session sous Windows : le renommage final ne doit plus échouer au hasard.

Un antivirus, l'indexation ou Google Drive / OneDrive ouvrent un instant les
fichiers tout juste écrits ; renommer leur dossier levait alors
`PermissionError [WinError 5]` et l'export échouait à son dernier geste.
Le renommage est réessayé avec une attente qui double (environ 2 s en tout),
puis abandonné avec un message clair, sans jamais laisser de dossier final à
moitié écrit.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from annotations import session_fixture as fx
from annotations.helpers import TempDbCase, TempDirCase

from src.annodb import rename_retry
from src.annodb.connection import init_db, session_scope
from src.annodb.models import CaptureSession

ROOT = Path(__file__).resolve().parents[2] / "src" / "annotations"
SCRIPT = ROOT / "scripts" / "export_session.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("export_session_script_retry", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FlakyRename:
    """Refuse `failures` fois comme un antivirus, puis renomme vraiment."""

    def __init__(self, failures: int):
        self.failures = failures
        self.calls = 0

    def __call__(self, src, dst):
        self.calls += 1
        if self.calls <= self.failures:
            raise PermissionError(5, "Accès refusé", str(src))
        os.rename(src, dst)


class RetryScheduleTest(unittest.TestCase):
    def test_attentes_croissantes_sur_environ_deux_secondes(self):
        waits = rename_retry.retry_waits()
        self.assertGreaterEqual(len(waits), 4, waits)
        self.assertAlmostEqual(sum(waits), rename_retry.RENAME_TOTAL_WAIT_S, places=6)
        self.assertEqual(waits[0], rename_retry.RENAME_FIRST_WAIT_S)
        # Chaque attente double, sauf la dernière, rognée pour tenir l'enveloppe.
        for before, after in zip(waits[:-2], waits[1:-1]):
            self.assertAlmostEqual(after, before * 2)


class RenameWithRetryTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.src = self.tmp_path / ".paquet.en-cours"
        self.src.mkdir()
        (self.src / "LISEZ-MOI.txt").write_text("contenu", encoding="utf-8")
        self.dst = self.tmp_path / "paquet"
        self.sleeps: list[float] = []
        sleeper = patch.object(rename_retry, "_sleep", self.sleeps.append)
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_verrou_passager_puis_renomme(self):
        flaky = _FlakyRename(failures=3)
        with patch.object(rename_retry, "_rename_once", flaky):
            attempts = rename_retry.rename_with_retry(self.src, self.dst)
        self.assertEqual(attempts, 4)
        self.assertEqual(self.sleeps, rename_retry.retry_waits()[:3])
        self.assertTrue((self.dst / "LISEZ-MOI.txt").is_file())
        self.assertFalse(self.src.exists())

    def test_verrou_persistant_message_clair_et_rien_de_final(self):
        flaky = _FlakyRename(failures=10 ** 6)
        with patch.object(rename_retry, "_rename_once", flaky):
            with self.assertRaises(rename_retry.ExportFolderLockedError) as caught:
                rename_retry.rename_with_retry(self.src, self.dst)
        self.assertIsInstance(caught.exception, PermissionError)
        self.assertEqual(flaky.calls, len(rename_retry.retry_waits()) + 1)
        self.assertAlmostEqual(sum(self.sleeps), rename_retry.RENAME_TOTAL_WAIT_S, places=6)
        message = str(caught.exception)
        for text in ("antivirus", "Google Drive", "OneDrive", "relancez l'export"):
            self.assertIn(text, message)
        self.assertNotIn("—", message)
        self.assertFalse(self.dst.exists(), "aucun dossier au nom final")
        self.assertTrue((self.src / "LISEZ-MOI.txt").is_file())

    def test_cible_deja_presente_echoue_sans_attendre(self):
        def exists(src, dst):
            raise FileExistsError(183, "Existe déjà", str(dst))

        with patch.object(rename_retry, "_rename_once", exists):
            with self.assertRaises(FileExistsError):
                rename_retry.rename_with_retry(self.src, self.dst)
        self.assertEqual(self.sleeps, [])

    def test_remplacement_de_fichier_reessaye(self):
        """Deux ajouts Fishial simultanés écrivent le même cliché (fishial_gallery)."""
        target = self.tmp_path / "cliche.jpg"
        target.write_bytes(b"ancien")
        tmp = self.tmp_path / ".cliche.tmp"
        tmp.write_bytes(b"nouveau")
        calls = []

        def flaky(src, dst):
            calls.append(dst)
            if len(calls) <= 2:
                raise PermissionError(13, "Accès refusé", str(dst))
            os.replace(src, dst)

        with patch.object(rename_retry, "_replace_once", flaky):
            self.assertEqual(rename_retry.replace_with_retry(tmp, target), 3)
        self.assertEqual(target.read_bytes(), b"nouveau")
        with patch.object(rename_retry, "_replace_once",
                          lambda s, d: (_ for _ in ()).throw(PermissionError(13, "refus"))):
            with self.assertRaises(PermissionError) as caught:
                rename_retry.replace_with_retry(tmp, target)
        self.assertIn("cliche.jpg", str(caught.exception))
        self.assertNotIsInstance(caught.exception, rename_retry.ExportFolderLockedError)

    @unittest.skipUnless(
        os.name == "nt",
        "Seul Windows refuse de renommer un dossier dont un fichier est ouvert ; "
        "ailleurs le renommage réussit toujours et il n'y a rien à reproduire.",
    )
    def test_vrai_fichier_tenu_ouvert_sous_windows(self):
        """Le vrai mécanisme : un fichier ouvert dans le dossier bloque son renommage."""
        sleeper = patch.object(rename_retry, "_sleep", __import__("time").sleep)
        sleeper.start()
        self.addCleanup(sleeper.stop)
        handle = (self.src / "LISEZ-MOI.txt").open("rb")
        self.addCleanup(handle.close)
        with self.assertRaises(PermissionError):
            os.rename(self.src, self.dst)
        threading.Timer(0.3, handle.close).start()
        attempts = rename_retry.rename_with_retry(self.src, self.dst)
        self.assertGreater(attempts, 1)
        self.assertTrue((self.dst / "LISEZ-MOI.txt").is_file())


class ExportSessionLockTest(TempDbCase):
    """Le vrai script, en processus, avec un renommage final tenu par Windows."""

    def setUp(self):
        super().setUp()
        from src.annodb.storage_config import set_data_root

        set_data_root(self.tmp_path / "donnees")
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            project = fx.project(db)
            fx.event_types(db)
            taxa = fx.species(db, 1)
            self.sid, pairs = fx.session_with_takes(
                db, project, self.tmp_path / "videos", name="Verrou", takes=1, frames=12,
            )
            fx.fish(db, pairs[0]["left"], 3, taxon_id=taxa[0], length=120.0)
        with session_scope(self.db_path) as db:
            self.updated_before = db.get(CaptureSession, self.sid).updated_at
        self.out = self.tmp_path / "exports"
        self.module = _load_script()
        sleeper = patch.object(rename_retry, "_sleep", lambda _s: None)
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def _main(self, rename) -> tuple[int | None, str]:
        argv = [str(SCRIPT), "--db", str(self.db_path), "--out", str(self.out),
                "--session", self.sid, "--format", "csv"]
        stdout = io.StringIO()
        with patch.object(sys, "argv", argv), patch.object(rename_retry, "_rename_once", rename), \
                contextlib.redirect_stdout(stdout):
            code = self.module.main()
        return code, stdout.getvalue()

    def test_verrou_passager_l_export_aboutit(self):
        code, output = self._main(_FlakyRename(failures=2))
        self.assertEqual(code, 0, output)
        packages = [p for p in self.out.iterdir()]
        self.assertEqual(len(packages), 1, packages)
        self.assertFalse(packages[0].name.startswith("."), "le dossier a pris son nom final")
        self.assertTrue((packages[0] / "LISEZ-MOI.txt").is_file())
        self.assertTrue((packages[0] / "session.csv").is_file())
        self.assertIn("3e essai", output)

    def test_verrou_persistant_ni_dossier_final_ni_temporaire(self):
        with self.assertRaises(rename_retry.ExportFolderLockedError):
            self._main(_FlakyRename(failures=10 ** 6))
        self.assertEqual(list(self.out.iterdir()), [], "rien ne reste, ni final ni .en-cours")
        with session_scope(self.db_path) as db:
            self.assertEqual(db.get(CaptureSession, self.sid).updated_at, self.updated_before,
                             "la base n'enregistre pas un export qui n'a pas abouti")


if __name__ == "__main__":
    unittest.main()
