"""Nom des prises (lot V) : « Prise 3 · 08:52 », renommable, le même partout.

Sur le terrain une session porte dix à vingt prises (une vidéo par heure) :
le numéro seul ne dit pas laquelle est laquelle. Le nom par défaut ajoute
l'heure de début de la vidéo ; un nom donné remplace « Prise N », l'heure
reste (elle départage deux prises du même nom). Une seule règle,
`sessions.take_label`, lue par la liste des sessions et par le bilan.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime

from annotations.helpers import TempDbCase, dispose_engine

from src.annodb import sessions as sessions_mod
from src.annodb.connection import init_db, session_scope
from src.annodb.models import MediaAsset, Project, SessionMediaPair
from src.annodb.session_summary import session_summary


class TakeLabelRuleTest(TempDbCase):
    """La règle seule, sans base."""

    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)

    def test_numero_seul_sans_heure_connue(self):
        self.assertEqual(sessions_mod.take_label(2), "Prise 3")

    def test_heure_de_debut_ajoutee(self):
        self.assertEqual(sessions_mod.take_label(2, "", datetime(2026, 10, 20, 8, 52, 31)), "Prise 3 · 08:52")
        self.assertEqual(sessions_mod.take_label(2, None, "2026-10-20 08:52:31"), "Prise 3 · 08:52")

    def test_nom_donne_remplace_le_numero_et_garde_l_heure(self):
        when = datetime(2026, 10, 20, 15, 4)
        self.assertEqual(sessions_mod.take_label(2, "Banc nord", when), "Banc nord · 15:04")
        self.assertEqual(sessions_mod.take_label(2, "Banc nord"), "Banc nord")

    def test_nom_vide_ou_blanc_rend_le_numero(self):
        self.assertEqual(sessions_mod.take_label(0, "   "), "Prise 1")
        self.assertEqual(sessions_mod.take_label(0, None), "Prise 1")

    def test_nom_sur_une_ligne_et_borne(self):
        self.assertEqual(sessions_mod.clean_take_name("  Banc \n nord\t "), "Banc nord")
        self.assertEqual(len(sessions_mod.clean_take_name("x" * 500)), sessions_mod.TAKE_NAME_MAX)

    def test_aucun_cadratin_dans_le_nom_affiche(self):
        label = sessions_mod.take_label(2, "Banc nord", datetime(2026, 10, 20, 8, 52))
        self.assertNotIn("—", label)
        self.assertNotIn("—", sessions_mod.TAKE_TIME_SEPARATOR)


class TakeNameStoreTest(TempDbCase):
    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            project_id = str(uuid.uuid4())
            db.add(Project(id=project_id, name="projet"))
            row = sessions_mod.create_session(db, name="Sortie", site="Récif", session_date="2026-10-20")
            self.sid = row.id
            self.pairs = []
            for index in range(3):
                media = []
                for side in "LR":
                    asset = MediaAsset(id=str(uuid.uuid4()), project_id=project_id, media_type="video",
                                       rel_path=f"{side}{index}.mp4", fps=30.0, frame_count=300)
                    db.add(asset)
                    media.append(asset.id)
                db.flush()
                sessions_mod.attach_media_pair(db, self.sid, left_media_id=media[0], right_media_id=media[1])
            self.pairs = [p.id for p in sessions_mod.media_pairs(db, self.sid)]
            self.spare = MediaAsset(id=str(uuid.uuid4()), project_id=project_id, media_type="video",
                                    rel_path="autre.mp4", fps=30.0, frame_count=300)
            db.add(self.spare)
            db.flush()
            self.spare_id = self.spare.id

    def labels(self):
        with session_scope(self.db_path) as db:
            row = db.get(sessions_mod.CaptureSession, self.sid)
            return [p["label"] for p in sessions_mod.session_as_dict(db, row)["pairs"]]

    def test_sans_rien_faire_le_numero(self):
        self.assertEqual(self.labels(), ["Prise 1", "Prise 2", "Prise 3"])

    def test_heure_retenue_puis_affichee_partout(self):
        with session_scope(self.db_path) as db:
            self.assertTrue(sessions_mod.set_pair_start(db, self.pairs[2], datetime(2026, 10, 20, 8, 52)))
            # La même heure une seconde fois : rien ne change.
            self.assertFalse(sessions_mod.set_pair_start(db, self.pairs[2], datetime(2026, 10, 20, 8, 52)))
        self.assertEqual(self.labels(), ["Prise 1", "Prise 2", "Prise 3 · 08:52"])
        with session_scope(self.db_path) as db:
            summary = sessions_mod.label_summary_takes(db, session_summary(db, self.sid))
        self.assertEqual([t["label"] for t in summary["takes"]], self.labels())

    def test_renommer_puis_vider(self):
        with session_scope(self.db_path) as db:
            sessions_mod.set_pair_start(db, self.pairs[1], datetime(2026, 10, 20, 9, 5))
            self.assertIsNotNone(sessions_mod.rename_media_pair(db, self.pairs[1], "  Banc   nord "))
        self.assertEqual(self.labels(), ["Prise 1", "Banc nord · 09:05", "Prise 3"])
        with session_scope(self.db_path) as db:
            row = db.get(sessions_mod.CaptureSession, self.sid)
            pair = sessions_mod.session_as_dict(db, row)["pairs"][1]
        self.assertEqual((pair["name"], pair["start_text"], pair["number"]), ("Banc nord", "09:05", 2))
        with session_scope(self.db_path) as db:
            sessions_mod.rename_media_pair(db, self.pairs[1], "   ")
        self.assertEqual(self.labels(), ["Prise 1", "Prise 2 · 09:05", "Prise 3"])

    def test_nom_en_double_permis_l_heure_departage(self):
        with session_scope(self.db_path) as db:
            for index, hour in ((0, 7), (1, 8)):
                sessions_mod.rename_media_pair(db, self.pairs[index], "Tombant")
                sessions_mod.set_pair_start(db, self.pairs[index], datetime(2026, 10, 20, hour, 0))
        self.assertEqual(self.labels()[:2], ["Tombant · 07:00", "Tombant · 08:00"])

    def test_prise_supprimee_renommage_sans_effet(self):
        with session_scope(self.db_path) as db:
            sessions_mod.detach_media_pair(db, self.pairs[0])
        with session_scope(self.db_path) as db:
            self.assertIsNone(sessions_mod.rename_media_pair(db, self.pairs[0], "Trop tard"))
            self.assertFalse(sessions_mod.set_pair_start(db, self.pairs[0], datetime(2026, 10, 20, 7, 0)))
        # F12 : les numéros restent figés, aucun nom n'a glissé sur une autre prise.
        self.assertEqual(self.labels(), ["Prise 2", "Prise 3"])

    def test_le_nom_suit_la_prise_deplacee(self):
        with session_scope(self.db_path) as db:
            other = sessions_mod.create_session(db, name="Autre", site="Passe", session_date="2026-10-21")
            sessions_mod.rename_media_pair(db, self.pairs[2], "Herbier")
            sessions_mod.set_pair_start(db, self.pairs[2], datetime(2026, 10, 20, 16, 30))
            sessions_mod.move_media_pair(db, self.pairs[2], other.id)
            moved = sessions_mod.session_as_dict(db, other)["pairs"]
        self.assertEqual([p["label"] for p in moved], ["Herbier · 16:30"])

    def test_autre_video_l_heure_repart_a_zero(self):
        with session_scope(self.db_path) as db:
            sessions_mod.rename_media_pair(db, self.pairs[0], "Platier")
            sessions_mod.set_pair_start(db, self.pairs[0], datetime(2026, 10, 20, 7, 10))
            pair = db.get(SessionMediaPair, self.pairs[0])
            sessions_mod.replace_pair_media(db, pair, left_media_id=self.spare_id)
        # Le nom donné reste, l'heure de l'ancienne vidéo ne reste pas.
        self.assertEqual(self.labels()[0], "Platier")


class TakeNameMigrationTest(TempDbCase):
    """Une base d'avant le lot V s'ouvre sans rien perdre."""

    def test_colonnes_ajoutees_sans_toucher_aux_prises(self):
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            row = sessions_mod.create_session(db, name="Sortie", site="Récif", session_date="2026-10-20")
            sid = row.id
            db.add(SessionMediaPair(id="p-ancienne", session_id=sid, position=4, frame_offset=7))
        dispose_engine()
        conn = sqlite3.connect(self.db_path)
        try:
            for column in ("name", "started_at"):
                conn.execute(f"ALTER TABLE session_media_pairs DROP COLUMN {column}")
            conn.commit()
            before = {r[1] for r in conn.execute("PRAGMA table_info(session_media_pairs)")}
        finally:
            conn.close()
        self.assertFalse({"name", "started_at"} & before)

        init_db(self.db_path, seed=False)
        init_db(self.db_path, seed=False)  # rejouée : sans effet
        conn = sqlite3.connect(self.db_path)
        try:
            after = {r[1] for r in conn.execute("PRAGMA table_info(session_media_pairs)")}
            kept = conn.execute(
                "SELECT position, frame_offset, name, started_at FROM session_media_pairs WHERE id='p-ancienne'"
            ).fetchone()
        finally:
            conn.close()
        self.assertTrue({"name", "started_at"} <= after)
        self.assertEqual(kept, (4, 7, None, None))
        with session_scope(self.db_path) as db:
            row = db.get(sessions_mod.CaptureSession, sid)
            self.assertEqual([p["label"] for p in sessions_mod.session_as_dict(db, row)["pairs"]], ["Prise 5"])


if __name__ == "__main__":
    import unittest

    unittest.main()
