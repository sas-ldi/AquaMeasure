"""Sauvegardes complètes (lot A « garder les données »).

Ce qui doit être vrai :

- une sauvegarde est un dossier daté qui contient la base (copie cohérente,
  WAL compris), `camera_parameters/`, les réglages, `storage.json` et un
  manifeste, sans aucune vidéo ;
- jamais de sauvegarde à moitié écrite, ni quand une copie échoue, ni quand
  la place manque (refus qui dit la place nécessaire) ;
- la rotation garde 10 automatiques, 5 avant mise à jour, 5 avant
  restauration, et toutes les manuelles ;
- la restauration se programme, s'applique au démarrage après une copie de
  l'état actuel, et un échec laisse l'état actuel intact ;
- un changement de version copie la base avant sa première ouverture.

Tout vit dans un dossier temporaire : `FISH_VISION_DB`,
`AQUAMEASURE_STORAGE_CONFIG` et `FISH_VISION_SETTINGS` y pointent.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "annotations"))

from annotations.helpers import TempDirCase, dispose_engine  # noqa: E402


def _set_env(case: unittest.TestCase, name: str, value: str | None) -> None:
    previous = os.environ.get(name)

    def restore() -> None:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous

    case.addCleanup(restore)
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value


class BackupCase(TempDirCase):
    """Racine des données jetable, avec une base remplie et une calibration."""

    def setUp(self) -> None:
        super().setUp()
        from src.annodb import app_settings, backup, storage_config

        self.sc = storage_config
        self.bk = backup
        self.settings = app_settings
        self.root = self.tmp_path / "donnees"
        self.root.mkdir()
        self.sc.set_data_root(self.root)
        self.db_path = self.root / self.sc.DB_FILE_NAME
        _set_env(self, "FISH_VISION_DB", str(self.db_path))
        _set_env(self, app_settings.ENV_SETTINGS_PATH, str(self.root / "app_settings.json"))
        self.addCleanup(dispose_engine)
        self.addCleanup(backup.clear_startup_messages)

        self.cam = self.sc.camera_params_dir()
        self.calib_file = self.cam / "sessions" / "S1" / "calibration.txt"
        self.calib_file.parent.mkdir(parents=True)
        self.calib_file.write_text("v1", encoding="utf-8")
        app_settings.save_settings({"current_annotator_id": "operateur-1"})
        self._fill_database(sessions=1)

    def _fill_database(self, sessions: int) -> None:
        from src.annodb.connection import init_db, session_scope
        from src.annodb.models import (
            CaptureSession,
            MediaAsset,
            Project,
            SessionMediaPair,
            SpatialAnnotation,
            Track,
        )

        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as s:
            if s.get(Project, "p1") is None:
                # Le projet du registre de la page Mesure, plus un autre
                # (références Fishial) dont les images ne sont pas des
                # poissons du registre.
                s.add(Project(id="p1", name=self.bk.REGISTRY_PROJECT))
                s.add(Project(id="p2", name="references_fishial"))
                s.flush()
                s.add(MediaAsset(
                    id="ref", project_id="p2", media_type="image",
                    rel_path="E:/references/b.png",
                ))
                for side in ("L", "R"):
                    s.add(MediaAsset(
                        id=f"m{side}", project_id="p1", media_type="video",
                        rel_path=f"E:/sortie/{side}_0001.MP4", sha256=f"sha-{side}",
                    ))
                s.add(MediaAsset(
                    id="img", project_id="p1", media_type="image",
                    rel_path="E:/images/a.png",
                ))
                s.flush()
                for n in (1, 2):
                    s.add(Track(id=f"t{n}", media_id="mL", external_track_id=n))
                s.flush()
                # Trois poissons mesurés : un rattaché à une piste, deux
                # mesurés à la main sans piste (cas de la recette du 27/10).
                for n in range(3):
                    s.add(SpatialAnnotation(
                        id=f"a{n}", media_id="mL", geom_type="bbox",
                        geometry_json="{}", track_id="t1" if n == 0 else None,
                        measurement_mm=120.0 + n,
                    ))
                s.add(SpatialAnnotation(
                    id="ref1", media_id="ref", geom_type="bbox", geometry_json="{}",
                ))
            existing = s.query(CaptureSession).count()
            for n in range(existing, sessions):
                s.add(CaptureSession(
                    id=f"S{n + 1}", name=f"Sortie {n + 1}", site="Site",
                    session_date=datetime(2026, 10, 1 + n),
                ))
                if n == 0:
                    s.flush()
                    s.add(SessionMediaPair(
                        id="pair1", session_id="S1", position=0,
                        left_media_id="mL", right_media_id="mR",
                    ))

    def _session_count(self, db: Path) -> int:
        conn = sqlite3.connect(str(db))
        try:
            return conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        finally:
            conn.close()

    def _backup_dirs(self) -> list[Path]:
        folder = self.bk.backups_dir()
        return sorted(p for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []


class CreateBackupTest(BackupCase):

    def test_le_dossier_contient_tout_sauf_les_videos(self):
        result = self.bk.sauvegarder(self.bk.TYPE_MANUAL)
        folder = Path(result["chemin"])
        self.assertEqual(folder.parent, self.root / "sauvegardes")
        self.assertRegex(folder.name, r"^\d{4}-\d{2}-\d{2}_\d{6}_manuelle$")
        self.assertTrue((folder / "fish_annotations.db").is_file())
        self.assertTrue((folder / "camera_parameters" / "sessions" / "S1" / "calibration.txt").is_file())
        self.assertTrue((folder / "app_settings.json").is_file())
        self.assertTrue((folder / "storage.json").is_file())
        self.assertTrue((folder / "manifest.json").is_file())
        self.assertFalse(list(folder.rglob("*.MP4")))
        self.assertFalse((folder / "fish_annotations.db-wal").exists())
        self.assertFalse(list(folder.parent.glob("*.partiel")))
        self.assertEqual(self._session_count(folder / "fish_annotations.db"), 1)

    def test_manifeste(self):
        result = self.bk.sauvegarder(self.bk.TYPE_MANUAL)
        manifest = json.loads((Path(result["chemin"]) / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["type"], "manuelle")
        datetime.fromisoformat(manifest["date"])
        self.assertIn("version_application", manifest)
        self.assertTrue(manifest["version_schema"].startswith("schema-"))
        self.assertGreater(manifest["taille"], 0)
        self.assertEqual(
            manifest["compte"],
            # « poissons » = lignes du registre (3, dont 2 sans piste) ; les
            # pistes et la référence Fishial ne sont pas des poissons.
            {"sessions": 1, "prises": 1, "poissons": 3, "pistes": 2, "observations": 4},
        )
        self.assertEqual(
            manifest["videos"],
            [
                {"chemin": "E:/sortie/L_0001.MP4", "sha256": "sha-L"},
                {"chemin": "E:/sortie/R_0001.MP4", "sha256": "sha-R"},
            ],
        )
        self.assertEqual(len(manifest["base"]["sha256"]), 64)

    def test_base_ouverte_journal_wal_compris(self):
        conn = sqlite3.connect(str(self.db_path))
        self.addCleanup(conn.close)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            "INSERT INTO sessions (id, name, site, session_date, status, created_at, updated_at) "
            "VALUES ('S9', 'WAL', 'Site', '2026-10-09', 'planned', '2026-10-09', '2026-10-09')"
        )
        conn.commit()
        self.assertTrue(Path(str(self.db_path) + "-wal").is_file())
        result = self.bk.sauvegarder(self.bk.TYPE_MANUAL)
        self.assertEqual(self._session_count(Path(result["chemin"]) / "fish_annotations.db"), 2)

    def test_erreur_au_milieu_rien_de_garde(self):
        with mock.patch.object(self.bk.shutil, "copytree", side_effect=OSError("disque arraché")):
            with self.assertRaises(OSError):
                self.bk.sauvegarder(self.bk.TYPE_MANUAL)
        self.assertEqual(self._backup_dirs(), [])
        self.assertEqual(self.bk.lister(), [])

    def test_place_insuffisante_refus_clair(self):
        with mock.patch.object(self.bk, "free_space", return_value=10):
            with self.assertRaises(self.bk.NotEnoughSpace) as ctx:
                self.bk.sauvegarder(self.bk.TYPE_MANUAL)
        message = str(ctx.exception)
        self.assertIn("Place insuffisante", message)
        self.assertIn("demande", message)
        self.assertGreater(ctx.exception.needed, 0)
        self.assertEqual(self._backup_dirs(), [])

    def test_sauvegarder_vers_un_disque_externe(self):
        external = self.tmp_path / "disque_externe"
        result = self.bk.sauvegarder_vers(external)
        folder = Path(result["chemin"])
        self.assertEqual(folder.parent, external)
        self.assertTrue((folder / "camera_parameters").is_dir())
        self.assertEqual(len(self.bk.lister(external)), 1)
        self.assertEqual(self.bk.lister(), [])

    def test_lister_lit_les_manifestes(self):
        self.bk.sauvegarder(self.bk.TYPE_AUTO, now=datetime(2026, 10, 1, 9, 0))
        self.bk.sauvegarder(self.bk.TYPE_MANUAL, now=datetime(2026, 10, 2, 9, 0))
        (self.bk.backups_dir() / "dossier_etranger").mkdir()
        listed = self.bk.lister()
        self.assertEqual([e["type"] for e in listed], ["manuelle", "automatique"])
        self.assertEqual(listed[0]["compte"]["sessions"], 1)


class RotationTest(BackupCase):

    def test_quotas_par_type_et_manuelles_intouchables(self):
        start = datetime(2026, 1, 1, 8, 0)
        for n in range(12):
            self.bk.sauvegarder(self.bk.TYPE_AUTO, now=start + timedelta(days=n))
        for n in range(7):
            self.bk.sauvegarder(self.bk.TYPE_UPDATE, now=start + timedelta(days=n, hours=1))
        for n in range(6):
            self.bk.sauvegarder(self.bk.TYPE_RESTORE, now=start + timedelta(days=n, hours=2))
        for n in range(12):
            self.bk.sauvegarder(self.bk.TYPE_MANUAL, now=start + timedelta(days=n, hours=3))
        kinds = [e["type"] for e in self.bk.lister()]
        self.assertEqual(kinds.count("automatique"), 10)
        self.assertEqual(kinds.count("avant-mise-a-jour"), 5)
        self.assertEqual(kinds.count("avant-restauration"), 5)
        self.assertEqual(kinds.count("manuelle"), 12)
        autos = [e["date"] for e in self.bk.lister() if e["type"] == "automatique"]
        # Les deux plus anciennes sont parties, la plus récente est restée.
        self.assertEqual(min(autos), (start + timedelta(days=2)).isoformat())
        self.assertEqual(max(autos), (start + timedelta(days=11)).isoformat())


class AutoBackupTest(BackupCase):

    def test_une_par_jour_et_seulement_si_la_base_change(self):
        day = datetime(2026, 10, 20, 18, 0)
        self.assertTrue(self.bk.auto_backup(now=day)["done"])
        self.assertEqual(self.bk.auto_backup(now=day + timedelta(hours=1))["reason"],
                         "déjà faite aujourd'hui")
        self.assertEqual(self.bk.auto_backup(now=day + timedelta(days=1))["reason"],
                         "base inchangée")
        self._fill_database(sessions=2)
        self.assertTrue(self.bk.auto_backup(now=day + timedelta(days=1))["done"])
        self.assertEqual(len(self.bk.lister()), 2)

    def test_desactivable(self):
        self.assertTrue(self.bk.auto_backup_enabled())
        self.bk.set_auto_backup_enabled(False)
        self.assertEqual(self.bk.auto_backup()["reason"], "désactivée")
        self.assertEqual(self.bk.lister(), [])

    def test_fermeture_jamais_d_exception(self):
        with mock.patch.object(self.bk, "create_backup", side_effect=RuntimeError("panne")):
            result = self.bk.backup_on_close()
        self.assertFalse(result["done"])
        journal = (self.bk.backups_dir() / self.bk.JOURNAL_NAME).read_text(encoding="utf-8")
        self.assertIn("panne", journal)


class RestoreTest(BackupCase):

    def setUp(self) -> None:
        super().setUp()
        self.saved = Path(self.bk.sauvegarder(self.bk.TYPE_MANUAL)["chemin"])
        # Après la sauvegarde : une session de plus, une calibration changée,
        # un autre opérateur.
        self._fill_database(sessions=2)
        self.calib_file.write_text("v2", encoding="utf-8")
        self.settings.save_settings({"current_annotator_id": "operateur-2"})
        dispose_engine()

    def test_programmee_puis_appliquee_au_demarrage(self):
        self.bk.programmer_restauration(self.saved)
        self.assertEqual(self.bk.pending_restore(), str(self.saved))
        result = self.bk.apply_pending_restore(wait=0)
        self.assertTrue(result["ok"], result["message"])
        self.assertIn("restaurée", result["message"])
        self.assertEqual(self._session_count(self.db_path), 1)
        self.assertEqual(self.calib_file.read_text(encoding="utf-8"), "v1")
        self.assertEqual(self.settings.get_setting("current_annotator_id"), "operateur-1")
        self.assertIsNone(self.bk.pending_restore())
        self.assertFalse(Path(str(self.db_path) + "-wal").exists())
        self.assertFalse(Path(str(self.db_path) + "-shm").exists())
        self.assertFalse(list(self.root.glob("*.ancien")))
        self.assertFalse(list(self.root.glob("*.restauration")))
        self.assertEqual(self.bk.startup_messages()[-1]["level"], "success")

    def test_copie_de_l_etat_actuel_avant_restauration(self):
        self.bk.programmer_restauration(self.saved)
        self.bk.apply_pending_restore(wait=0)
        before = [e for e in self.bk.lister() if e["type"] == "avant-restauration"]
        self.assertEqual(len(before), 1)
        folder = Path(before[0]["chemin"])
        self.assertEqual(self._session_count(folder / "fish_annotations.db"), 2)
        self.assertEqual(
            (folder / "camera_parameters" / "sessions" / "S1" / "calibration.txt").read_text(encoding="utf-8"),
            "v2",
        )

    def test_echec_au_milieu_etat_actuel_intact(self):
        self.bk.programmer_restauration(self.saved)
        real_rename = self.bk._rename_with_wait
        seen = []

        def flaky(src, dst, wait):
            seen.append(Path(dst))
            # Base déjà remplacée, ancienne calibration écartée : la mise en
            # place de la calibration restaurée lâche.
            if Path(dst) == self.cam:
                raise PermissionError("fichier verrouillé")
            return real_rename(src, dst, wait)

        with mock.patch.object(self.bk, "_rename_with_wait", side_effect=flaky):
            result = self.bk.apply_pending_restore(wait=0)
        self.assertIn(self.db_path, seen)
        self.assertFalse(result["ok"])
        self.assertIn("n'ont pas été modifiées", result["message"])
        self.assertEqual(self._session_count(self.db_path), 2)
        self.assertEqual(self.calib_file.read_text(encoding="utf-8"), "v2")
        self.assertEqual(self.settings.get_setting("current_annotator_id"), "operateur-2")
        self.assertIsNone(self.bk.pending_restore())
        self.assertFalse(list(self.root.glob("*.ancien")))
        self.assertFalse(list(self.root.glob("*.restauration")))
        self.assertEqual(self.bk.startup_messages()[-1]["level"], "error")

    def test_sauvegarde_abimee_refusee_sans_rien_toucher(self):
        (self.saved / "fish_annotations.db").write_bytes(b"ceci n'est pas une base" * 100)
        self.bk.programmer_restauration(self.saved)
        result = self.bk.apply_pending_restore(wait=0)
        self.assertFalse(result["ok"])
        self.assertEqual(self._session_count(self.db_path), 2)
        self.assertEqual(
            [e for e in self.bk.lister() if e["type"] == "avant-restauration"], []
        )

    def test_la_cible_programmee_echappe_a_la_rotation(self):
        auto = Path(self.bk.sauvegarder(self.bk.TYPE_AUTO, now=datetime(2020, 1, 1))["chemin"])
        self.bk.programmer_restauration(auto)
        for n in range(11):
            self.bk.sauvegarder(self.bk.TYPE_AUTO, now=datetime(2026, 1, 1) + timedelta(days=n))
        self.assertTrue(auto.is_dir())


class UpdateBackupTest(BackupCase):

    def test_copie_avant_mise_a_jour_une_seule_fois(self):
        self.sc.save_config({self.sc.KEY_LAST_VERSION: "ancienne"})
        result = self.bk.check_update(version="nouvelle")
        self.assertTrue(result["ok"])
        kinds = [e["type"] for e in self.bk.lister()]
        self.assertEqual(kinds, ["avant-mise-a-jour"])
        self.assertEqual(self.sc.load_config()[self.sc.KEY_LAST_VERSION], "nouvelle")
        self.assertIsNone(self.bk.check_update(version="nouvelle"))
        self.assertEqual(len(self.bk.lister()), 1)

    def test_premier_lancement_avec_une_base_existante(self):
        self.assertNotIn(self.sc.KEY_LAST_VERSION, self.sc.load_config())
        self.bk.check_update(version="v1")
        self.assertEqual([e["type"] for e in self.bk.lister()], ["avant-mise-a-jour"])

    def test_sans_base_rien_a_copier(self):
        dispose_engine()
        self.db_path.unlink()
        self.assertIsNone(self.bk.check_update(version="v2"))
        self.assertEqual(self.bk.lister(), [])
        self.assertEqual(self.sc.load_config()[self.sc.KEY_LAST_VERSION], "v2")

    def test_version_courante_est_une_empreinte_du_schema(self):
        self.assertRegex(self.bk.current_version(), r"^schema-[0-9a-f]{12}$")


class WarningsTest(BackupCase):

    def test_dossiers_synchronises(self):
        self.assertEqual(self.bk.sync_service(Path("C:/Users/t/OneDrive/AquaMeasure")), "OneDrive")
        self.assertEqual(self.bk.sync_service(Path("G:/My Drive/AquaMeasure")), "Google Drive")
        self.assertEqual(self.bk.sync_service(Path("C:/Users/t/Dropbox/x")), "Dropbox")
        self.assertEqual(self.bk.sync_service(Path("C:/Users/t/iCloudDrive/x")), "iCloud Drive")
        self.assertIsNone(self.bk.sync_service(Path("D:/Donnees")))
        self.assertEqual(
            self.bk.sync_warning(Path("C:/Users/t/OneDrive/AquaMeasure")),
            "Ce dossier est synchronisé par OneDrive : fermez AquaMeasure avant "
            "que la synchronisation ne copie la base.",
        )
        self.assertEqual(self.bk.sync_warning(Path("D:/Donnees")), "")

    def test_place_libre_sous_deux_go(self):
        with mock.patch.object(self.bk, "free_space", return_value=1_500_000_000):
            warning = self.bk.low_space_warning(self.root)
        self.assertIn("Go libres", warning)
        with mock.patch.object(self.bk, "free_space", return_value=50 * 1024 ** 3):
            self.assertEqual(self.bk.low_space_warning(self.root), "")
        self.assertEqual(self.bk.short_size(412 * 1024 ** 3), "412 Go")


class SettingsLocationTest(TempDirCase):
    """`app_settings.json` suit la racine des données."""

    def setUp(self) -> None:
        super().setUp()
        from src.annodb import app_settings, storage_config

        self.sc = storage_config
        self.settings = app_settings
        _set_env(self, app_settings.ENV_SETTINGS_PATH, None)
        self.legacy = self.tmp_path / "programme" / "app_settings.json"
        self.legacy.parent.mkdir()
        self.legacy.write_text(json.dumps({"current_annotator_id": "ancien"}), encoding="utf-8")
        patcher = mock.patch.object(app_settings, "legacy_settings_path", return_value=self.legacy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sous_la_racine_avec_migration_unique(self):
        root = self.tmp_path / "racine"
        root.mkdir()
        self.sc.set_data_root(root)
        self.assertEqual(self.settings.settings_path(), root / "app_settings.json")
        self.assertEqual(self.settings.get_setting("current_annotator_id"), "ancien")
        self.assertTrue(self.legacy.is_file())
        self.settings.save_settings({"current_annotator_id": "nouveau"})
        self.legacy.write_text(json.dumps({"current_annotator_id": "autre"}), encoding="utf-8")
        self.assertEqual(self.settings.get_setting("current_annotator_id"), "nouveau")

    def test_changer_de_racine_ne_reprend_jamais_l_ancien_fichier(self):
        # Relecture, défaut 4 : B reprenait le fichier périmé du programme.
        a = self.tmp_path / "racine_a"
        a.mkdir()
        self.sc.set_data_root(a)
        self.settings.save_settings({"current_annotator_id": "nouveau"})
        b = self.tmp_path / "racine_b"
        b.mkdir()
        self.sc.set_data_root(b)
        self.assertEqual(self.settings.settings_path(), b / "app_settings.json")
        self.assertNotEqual(self.settings.get_setting("current_annotator_id"), "ancien")
        self.assertFalse((b / "app_settings.json").exists())
        self.assertTrue(self.legacy.is_file())

    def test_la_copie_de_racine_emporte_les_reglages(self):
        a = self.tmp_path / "racine_a"
        a.mkdir()
        self.sc.set_data_root(a)
        self.settings.save_settings({"current_annotator_id": "nouveau"})
        b = self.tmp_path / "racine_b"
        self.sc.copy_data_tree(b)
        self.sc.set_data_root(b)
        self.assertEqual(self.settings.get_setting("current_annotator_id"), "nouveau")

    def test_la_variable_garde_la_priorite(self):
        root = self.tmp_path / "racine"
        root.mkdir()
        self.sc.set_data_root(root)
        forced = self.tmp_path / "force.json"
        _set_env(self, self.settings.ENV_SETTINGS_PATH, str(forced))
        self.assertEqual(self.settings.settings_path(), forced)
        self.assertFalse((root / "app_settings.json").exists())


class _Cut(BaseException):
    """Coupure de courant simulée : plus aucune ligne de code ne s'exécute."""


class ReviewRestoreTest(BackupCase):
    """Relecture du lot A, défauts 1 et 2."""

    def setUp(self) -> None:
        super().setUp()
        self.saved = Path(self.bk.sauvegarder(self.bk.TYPE_MANUAL)["chemin"])
        self._fill_database(sessions=2)
        self.calib_file.write_text("v2", encoding="utf-8")
        dispose_engine()

    def _journal(self) -> Path:
        return self.root / self.bk.SWAP_JOURNAL_NAME

    def _cut_after_first_rename(self) -> None:
        """Restauration coupée net après le premier renommage de l'échange."""
        real = self.bk._rename_with_wait
        calls = {"n": 0}

        def cut(src, dst, wait):
            real(src, dst, wait)
            calls["n"] += 1
            if calls["n"] == 1:
                raise _Cut()

        def dead(_steps):
            raise _Cut()  # rien ne remet en place : le courant est coupé

        self.bk.programmer_restauration(self.saved)
        with mock.patch.object(self.bk, "_rename_with_wait", side_effect=cut), \
                mock.patch.object(self.bk, "_undo_swap", side_effect=dead):
            with self.assertRaises(_Cut):
                self.bk.apply_pending_restore(wait=0)
        self.assertFalse(self.db_path.exists())
        self.assertTrue(self._journal().is_file())

    def test_restaurer_la_plus_ancienne_avant_restauration(self):
        # Défaut 1 : la rotation de la copie « avant restauration » effaçait
        # la source avant qu'elle soit copiée.
        start = datetime(2020, 1, 1, 8, 0)
        made = [
            Path(self.bk.sauvegarder(self.bk.TYPE_RESTORE, now=start + timedelta(days=n))["chemin"])
            for n in range(5)
        ]
        oldest = made[0]
        self.bk.programmer_restauration(oldest)
        result = self.bk.apply_pending_restore(wait=0)
        self.assertTrue(result["ok"], result["message"])
        self.assertTrue(oldest.is_dir())
        self.assertEqual(self._session_count(self.db_path), 2)
        kinds = [e["type"] for e in self.bk.lister()]
        # 5 anciennes + la copie de l'état d'avant : la source est protégée.
        self.assertEqual(kinds.count("avant-restauration"), 6)

    def test_coupure_pendant_l_echange_terminee_au_demarrage(self):
        self._cut_after_first_rename()
        messages = self.bk.prepare_startup()
        self.assertEqual(self.bk.blocking_message(), "")
        self.assertIn("interrompue", messages[0]["message"])
        self.assertIn("terminée", messages[0]["message"])
        self.assertEqual(self._session_count(self.db_path), 1)
        self.assertEqual(self.calib_file.read_text(encoding="utf-8"), "v1")
        self.assertFalse(self._journal().exists())
        self.assertFalse(list(self.root.glob("*.ancien")))
        self.assertFalse(list(self.root.glob("*.restauration")))

    def test_coupure_sans_copie_preparee_remet_l_etat_d_avant(self):
        self._cut_after_first_rename()
        Path(str(self.db_path) + ".restauration").unlink()
        messages = self.bk.prepare_startup()
        self.assertIn("remis en place", messages[0]["message"])
        self.assertEqual(self._session_count(self.db_path), 2)
        self.assertEqual(self.calib_file.read_text(encoding="utf-8"), "v2")
        self.assertFalse(self._journal().exists())

    def test_reprise_impossible_bloque_l_ouverture(self):
        self._cut_after_first_rename()
        Path(str(self.db_path) + ".restauration").unlink()
        Path(str(self.db_path) + ".ancien").unlink()
        self.bk.prepare_startup()
        self.assertIn("n'a pas pu être réparée", self.bk.blocking_message())
        self.assertFalse(self.db_path.exists())
        self.assertTrue(self._journal().is_file())

    def test_coupure_pendant_la_preparation(self):
        real = shutil.copytree

        def cut(src, dst, *args, **kwargs):
            # Coupure pendant la copie préparée des calibrations, après la
            # copie « avant restauration ».
            if str(dst).endswith("camera_parameters.restauration"):
                raise _Cut()
            return real(src, dst, *args, **kwargs)

        self.bk.programmer_restauration(self.saved)
        with mock.patch.object(self.bk.shutil, "copytree", side_effect=cut), \
                mock.patch.object(self.bk, "_remove_leftovers"), \
                mock.patch.object(self.bk, "_clear_swap_journal"):
            with self.assertRaises(_Cut):
                self.bk.apply_pending_restore(wait=0)
        self.assertTrue(self._journal().is_file())
        messages = self.bk.prepare_startup()
        self.assertIn("avant tout changement", messages[0]["message"])
        self.assertEqual(self._session_count(self.db_path), 2)
        self.assertFalse(list(self.root.glob("*.restauration")))
        self.assertFalse(self._journal().exists())


class ReviewUpdateTest(BackupCase):
    """Relecture, défaut 3 : la version n'est retenue qu'après la copie."""

    def test_echec_de_copie_ne_retient_pas_la_version(self):
        self.sc.save_config({self.sc.KEY_LAST_VERSION: "ancienne"})
        with mock.patch.object(self.bk, "free_space", return_value=10):
            result = self.bk.check_update(version="nouvelle")
        self.assertFalse(result["ok"])
        self.assertEqual(self.sc.load_config()[self.sc.KEY_LAST_VERSION], "ancienne")
        self.assertEqual(self.bk.lister(), [])
        # Lancement suivant, place libérée : la copie est retentée.
        self.assertTrue(self.bk.check_update(version="nouvelle")["ok"])
        self.assertEqual([e["type"] for e in self.bk.lister()], ["avant-mise-a-jour"])
        self.assertEqual(self.sc.load_config()[self.sc.KEY_LAST_VERSION], "nouvelle")

    def test_dossier_de_donnees_introuvable(self):
        absent = self.tmp_path / "disque_debranche" / "donnees"
        self.sc.set_data_root(absent)
        _set_env(self, "FISH_VISION_DB", str(absent / "fish_annotations.db"))
        self.sc.save_config({self.sc.KEY_LAST_VERSION: "ancienne"})
        result = self.bk.check_update(version="nouvelle")
        self.assertTrue(result["blocking"])
        self.assertIn("introuvable", result["message"])
        self.assertEqual(self.sc.load_config()[self.sc.KEY_LAST_VERSION], "ancienne")
        self.assertFalse(absent.exists())


class ReviewRootCopyTest(BackupCase):
    """Relecture, défaut 4 : la copie de racine emporte réglages et sauvegardes."""

    def test_copie_de_racine(self):
        self.bk.sauvegarder(self.bk.TYPE_MANUAL)
        dest = self.tmp_path / "nouvelle_racine"
        report = self.sc.copy_data_tree(dest)
        self.assertEqual(report["errors"], [])
        self.assertTrue((dest / "app_settings.json").is_file())
        self.sc.set_data_root(dest)
        _set_env(self, "FISH_VISION_DB", str(dest / "fish_annotations.db"))
        _set_env(self, self.settings.ENV_SETTINGS_PATH, None)
        self.assertEqual(len(self.bk.lister()), 1)
        self.assertEqual(self.settings.get_setting("current_annotator_id"), "operateur-1")


class ReviewCloseFailureTest(BackupCase):
    """Relecture, défaut 5 : une sauvegarde de fermeture ratée se dit."""

    def test_echec_dit_au_demarrage_suivant(self):
        with mock.patch.object(self.bk, "create_backup", side_effect=RuntimeError("disque plein")):
            self.bk.backup_on_close()
        messages = self.bk.prepare_startup()
        texts = [m["message"] for m in messages]
        self.assertTrue(any("n'a pas pu finir" in t and "disque plein" in t for t in texts), texts)
        self.assertNotIn(self.sc.KEY_CLOSE_BACKUP_FAILURE, self.sc.load_config())

    def test_rien_a_dire_si_la_sauvegarde_a_fini_ensuite(self):
        self.bk.note_close_backup_failure("trop longue", when=datetime(2026, 10, 20, 18, 0))
        self.bk.auto_backup(now=datetime(2026, 10, 20, 18, 1))
        self.bk.clear_startup_messages()
        self.bk._report_close_backup_failure()
        self.assertEqual(self.bk.startup_messages(), [])


class ReviewCountsTest(BackupCase):
    """Recette du 27/10 : « 0 poisson » alors que la base en avait 5."""

    def test_poissons_du_registre_sans_piste(self):
        from src.annodb.connection import session_scope
        from src.annodb.models import SpatialAnnotation

        with session_scope(self.db_path) as s:
            for n in range(2):
                s.add(SpatialAnnotation(
                    id=f"main{n}", media_id="mR", geom_type="bbox",
                    geometry_json="{}", measurement_mm=200.0,
                ))
        manifest = self.bk.sauvegarder(self.bk.TYPE_MANUAL)
        self.assertEqual(manifest["compte"]["poissons"], 5)

    def test_meme_projet_que_le_registre(self):
        repo = Path(__file__).resolve().parents[2] / "src"
        sys.path.insert(0, str(repo))
        self.addCleanup(sys.path.remove, str(repo))
        import fish_annotate

        self.assertEqual(self.bk.REGISTRY_PROJECT, fish_annotate.REGISTRY_PROJECT)


class ReviewFrozenFingerprintTest(TempDirCase):
    """Relecture, défaut 5 : l'empreinte du schéma dans l'exe PyInstaller."""

    def test_empreinte_avec_la_disposition_de_l_exe(self):
        from src.annodb import backup

        expected = backup.schema_fingerprint()
        self.assertTrue(expected.startswith("schema-"))
        exe_dir = self.tmp_path / "AquaMeasure-Windows-portable"
        annodb = Path(backup.__file__).resolve().parent
        target = exe_dir / "annotations" / "src" / "annodb"
        target.mkdir(parents=True)
        for name in ("connection.py", "models.py"):
            shutil.copy2(annodb / name, target / name)
        (exe_dir / "annotations" / "db").mkdir()
        shutil.copy2(annodb.parents[1] / "db" / "schema.sql", exe_dir / "annotations" / "db" / "schema.sql")
        compiled = exe_dir / "src" / "annodb" / "backup.pyc"
        with mock.patch.object(backup, "__file__", str(compiled)), \
                mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable", str(exe_dir / "AquaMeasure.exe")):
            self.assertEqual(backup.schema_fingerprint(), expected)
            shutil.rmtree(exe_dir / "annotations")
            self.assertEqual(backup.schema_fingerprint(), "inconnue")


class FallbackRootTest(TempDirCase):
    """Programme non inscriptible et sans storage.json : Documents."""

    def test_documents_quand_le_programme_est_protege(self):
        from src.annodb import storage_config as sc

        docs = self.tmp_path / "Documents"
        program = sc.program_data_root()
        real = sc.is_writable_dir
        with mock.patch.object(sc, "documents_dir", return_value=docs), \
                mock.patch.object(sc, "is_writable_dir",
                                  side_effect=lambda p: False if Path(p) == program else real(p)):
            self.assertTrue(sc.is_fallback_root())
            self.assertEqual(sc.default_data_root(), docs / "AquaMeasure - Donnees")
            self.assertEqual(sc.data_root(), docs / "AquaMeasure - Donnees")
            self.assertEqual(sc.default_db_path(), docs / "AquaMeasure - Donnees" / "fish_annotations.db")
            self.assertEqual(sc.camera_params_dir(), docs / "AquaMeasure - Donnees" / "camera_parameters")
        self.assertFalse(sc.is_fallback_root())
        self.assertEqual(sc.default_data_root(), program)


if __name__ == "__main__":
    unittest.main()
