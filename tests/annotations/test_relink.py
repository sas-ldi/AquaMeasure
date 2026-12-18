"""Relier les vidéos d'une session que l'application ne trouve plus (lot C).

Ce qui doit être vrai :

- un dossier indiqué une fois retrouve toutes les vidéos manquantes d'une
  session : par la fin de leur ancien chemin (disque qui change de lettre,
  dossier déplacé), par leur nom dans un sous-dossier, par leur taille et leur
  empreinte quand elles ont été renommées ;
- un fichier dont l'empreinte diffère n'est jamais relié sans `force` ;
- chaque session retient le dossier de ses vidéos, sauvegardé avec la base.

Tout vit dans un dossier temporaire (`FISH_VISION_DB`, `storage.json`).
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "annotations"))

from annotations.helpers import TempDbCase  # noqa: E402
from annotations.test_backup import BackupCase  # noqa: E402

from src.annodb import relink  # noqa: E402
from src.annodb.connection import init_db, session_scope  # noqa: E402
from src.annodb.models import (  # noqa: E402
    CaptureSession,
    MediaAsset,
    Project,
    SessionMediaFolder,
    SessionMediaPair,
)
from src.annodb.projects import sha256_for_path  # noqa: E402
from src.annodb.sessions import delete_session, session_as_dict  # noqa: E402
from src.annodb.storage_config import set_data_root  # noqa: E402

SESSION = "S1"
NAMES = ("G001", "D001", "G002", "D002")


class RelinkCase(TempDbCase):
    """Deux prises dont les vidéos vivent sur un « disque » que l'on renomme."""

    def setUp(self) -> None:
        super().setUp()
        set_data_root(self.tmp_path / "donnees")
        init_db(self.db_path, seed=False)
        self.disk = self.tmp_path / "disqueE"
        self.folder = self.disk / "Mada" / "J2"
        self.folder.mkdir(parents=True)
        self.shas: dict[str, str] = {}
        with session_scope(self.db_path) as db:
            db.add(Project(id="p1", name="registre"))
            db.flush()
            for index, name in enumerate(NAMES):
                path = self.folder / f"{name}.mp4"
                # Tailles distinctes : la recherche par taille ne doit pas
                # confondre deux vidéos.
                path.write_bytes(bytes([index + 1]) * (4096 + 16 * index))
                media = MediaAsset(
                    id=name, project_id="p1", media_type="video", rel_path=str(path),
                )
                db.add(media)
                db.flush()
                self.shas[name] = sha256_for_path(db, path, candidates=[media])
            db.add(CaptureSession(
                id=SESSION, name="Sortie", site="Récif", session_date=datetime(2026, 11, 20),
            ))
            db.flush()
            for position, (left, right) in enumerate((("G001", "D001"), ("G002", "D002"))):
                db.add(SessionMediaPair(
                    id=f"pair{position + 1}", session_id=SESSION, position=position,
                    left_media_id=left, right_media_id=right,
                ))
            db.flush()
            relink.remember_folder_from_media(db, SESSION)

    def _move_disk(self) -> Path:
        moved = self.tmp_path / "disqueF"
        os.rename(self.disk, moved)
        return moved

    def _paths(self) -> dict[str, Path]:
        with session_scope(self.db_path) as db:
            return {name: Path(db.get(MediaAsset, name).rel_path) for name in NAMES}


class SessionFolderTest(RelinkCase):

    def test_le_dossier_des_videos_est_retenu_et_expose(self):
        with session_scope(self.db_path) as db:
            self.assertEqual(Path(relink.session_folder(db, SESSION)), self.folder)
            row = session_as_dict(db, db.get(CaptureSession, SESSION), with_stats=False)
            self.assertEqual(Path(row["media_folder"]), self.folder)

    def test_un_chemin_perime_ne_devient_pas_le_dossier(self):
        self._move_disk()
        with session_scope(self.db_path) as db:
            self.assertEqual(len(relink.missing_media(db, SESSION)), 4)
            # Plus rien de lisible : l'ancien dossier reste noté, tel quel.
            self.assertEqual(
                Path(relink.remember_folder_from_media(db, SESSION)), self.folder,
            )

    def test_deux_disques_n_ont_pas_de_dossier_commun(self):
        self.assertEqual(relink.common_folder([r"E:\a\G.mp4", r"F:\a\D.mp4"]), "")
        self.assertEqual(
            Path(relink.common_folder([r"E:\Mada\J1\G.mp4", r"E:\Mada\J2\D.mp4"])),
            Path(r"E:\Mada"),
        )

    def test_supprimer_la_session_oublie_son_dossier(self):
        with session_scope(self.db_path) as db:
            for pair in db.query(SessionMediaPair).all():
                db.delete(pair)
            db.flush()
            self.assertTrue(delete_session(db, SESSION))
        with session_scope(self.db_path) as db:
            self.assertIsNone(db.get(SessionMediaFolder, SESSION))


class PlanRelinkTest(RelinkCase):

    def test_lettre_de_disque_changee_une_seule_action(self):
        moved = self._move_disk()
        seen = []
        with session_scope(self.db_path) as db:
            plan = relink.plan_relink(
                db, SESSION, str(moved), progress=lambda d, t, n: seen.append((d, t, n)),
            )
            self.assertEqual(len(plan["found"]), 4)
            self.assertEqual(plan["different"], [])
            self.assertEqual(plan["not_found"], [])
            self.assertEqual({item["how"] for item in plan["found"]}, {relink.HOW_PREFIX})
            result = relink.apply_relink(db, SESSION, plan["found"])
            self.assertEqual(len(result["relinked"]), 4)
            self.assertEqual(Path(result["folder"]), moved / "Mada" / "J2")
            self.assertEqual(relink.missing_media(db, SESSION), [])
        self.assertEqual(seen[0], (0, 4, "G001.mp4"))
        self.assertEqual(seen[-1], (4, 4, ""))
        for name, path in self._paths().items():
            self.assertEqual(path, (moved / "Mada" / "J2" / f"{name}.mp4").resolve())

    def test_chercher_n_ecrit_aucun_chemin(self):
        moved = self._move_disk()
        with session_scope(self.db_path) as db:
            relink.plan_relink(db, SESSION, str(moved))
        self.assertEqual(self._paths()["G001"], self.folder / "G001.mp4")

    def test_videos_rangees_dans_un_sous_dossier(self):
        moved = self._move_disk()
        deep = moved / "tri" / "gauche"
        deep.mkdir(parents=True)
        os.rename(moved / "Mada" / "J2" / "G002.mp4", deep / "G002.mp4")
        with session_scope(self.db_path) as db:
            plan = relink.plan_relink(db, SESSION, str(moved))
            hows = {item["name"]: item["how"] for item in plan["found"]}
        self.assertEqual(hows["G002.mp4"], relink.HOW_NAME)
        self.assertEqual(hows["G001.mp4"], relink.HOW_PREFIX)

    def test_fichier_renomme_retrouve_par_son_contenu(self):
        moved = self._move_disk()
        os.rename(moved / "Mada" / "J2" / "D001.mp4", moved / "GOPR0042.mp4")
        with session_scope(self.db_path) as db:
            plan = relink.plan_relink(db, SESSION, str(moved))
            found = {item["name"]: item for item in plan["found"]}
            self.assertEqual(found["D001.mp4"]["how"], relink.HOW_CONTENT)
            self.assertEqual(Path(found["D001.mp4"]["new_path"]), moved / "GOPR0042.mp4")
            self.assertEqual(plan["not_found"], [])

    def test_meme_nom_contenu_different_demande_une_confirmation(self):
        moved = self._move_disk()
        impostor = moved / "Mada" / "J2" / "G002.mp4"
        impostor.write_bytes(b"\x09" * 5000)
        with session_scope(self.db_path) as db:
            plan = relink.plan_relink(db, SESSION, str(moved))
            self.assertEqual([item["name"] for item in plan["different"]], ["G002.mp4"])
            self.assertEqual(len(plan["found"]), 3)
            # Sans `force`, il n'est pas relié.
            refused = relink.apply_relink(db, SESSION, plan["different"])
            self.assertEqual(refused["relinked"], [])
            self.assertIn("empreinte SHA-256 différente", refused["refused"][0]["reason"])
        self.assertEqual(self._paths()["G002"], self.folder / "G002.mp4")
        with session_scope(self.db_path) as db:
            self.assertEqual(db.get(MediaAsset, "G002").sha256, self.shas["G002"])
            forced = relink.apply_relink(db, SESSION, plan["different"], force=True)
            self.assertEqual(len(forced["relinked"]), 1)
            self.assertFalse(forced["relinked"][0]["verified"])
        with session_scope(self.db_path) as db:
            media = db.get(MediaAsset, "G002")
            self.assertEqual(Path(media.rel_path), impostor.resolve())
            self.assertNotEqual(media.sha256, self.shas["G002"])

    def test_dossier_sans_les_videos(self):
        self._move_disk()
        empty = self.tmp_path / "vide"
        empty.mkdir()
        with session_scope(self.db_path) as db:
            plan = relink.plan_relink(db, SESSION, str(empty))
            self.assertEqual(len(plan["not_found"]), 4)
            with self.assertRaises(FileNotFoundError):
                relink.plan_relink(db, SESSION, str(self.tmp_path / "absent"))

    def test_un_fichier_ne_sert_pas_a_deux_videos(self):
        moved = self._move_disk()
        target = moved / "Mada" / "J2" / "G001.mp4"
        with session_scope(self.db_path) as db:
            relink.relink_media(db, "G001", str(target))
            with self.assertRaises(relink.RelinkConflict):
                relink.relink_media(db, "G002", str(target), force=True)


class RelinkOneTest(RelinkCase):

    def test_relier_une_seule_video(self):
        moved = self._move_disk()
        with session_scope(self.db_path) as db:
            done = relink.relink_media(db, "D002", str(moved / "Mada" / "J2" / "D002.mp4"))
            self.assertTrue(done["verified"])
            self.assertEqual(Path(done["old_path"]), self.folder / "D002.mp4")
            self.assertEqual(len(relink.missing_media(db, SESSION)), 3)

    def test_mauvais_fichier_refuse(self):
        moved = self._move_disk()
        with session_scope(self.db_path) as db:
            with self.assertRaises(relink.FingerprintMismatch):
                relink.relink_media(db, "D002", str(moved / "Mada" / "J2" / "D001.mp4"))
        self.assertEqual(self._paths()["D002"], self.folder / "D002.mp4")

    def test_empreinte_jamais_notee_demande_une_confirmation(self):
        moved = self._move_disk()
        with session_scope(self.db_path) as db:
            db.get(MediaAsset, "D002").sha256 = None
        with session_scope(self.db_path) as db:
            with self.assertRaises(relink.FingerprintMismatch):
                relink.relink_media(db, "D002", str(moved / "Mada" / "J2" / "D002.mp4"))

    def test_fichiers_de_la_mire_retrouves_par_leur_nom(self):
        moved = self._move_disk()
        (moved / "mire").mkdir()
        (moved / "mire" / "ML.mp4").write_bytes(b"mire")
        old = [str(self.disk / "mire" / "ML.mp4"), str(self.disk / "mire" / "MR.mp4")]
        found = relink.locate_files(str(moved), old)
        self.assertEqual(found, {old[0]: str(moved / "mire" / "ML.mp4")})


class FolderIsBackedUpTest(BackupCase):
    """La table `session_media_folders` est en base : la sauvegarde l'emporte."""

    def test_le_dossier_des_videos_est_dans_la_sauvegarde(self):
        with session_scope(self.db_path) as db:
            relink.set_session_folder(db, "S1", "E:/sortie")
        result = self.bk.sauvegarder(self.bk.TYPE_MANUAL)
        folder = Path(result["chemin"])
        conn = sqlite3.connect(str(folder / "fish_annotations.db"))
        try:
            rows = conn.execute("SELECT session_id, folder FROM session_media_folders").fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [("S1", "E:/sortie")])
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        # Le manifeste compte toujours la session et sa prise.
        self.assertEqual(manifest["compte"]["sessions"], 1)
        self.assertEqual(manifest["compte"]["prises"], 1)


if __name__ == "__main__":
    import unittest

    unittest.main()
