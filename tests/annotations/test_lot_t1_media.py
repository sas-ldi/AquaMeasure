"""Lot T, équipe T1 (17/12/2026) : import et mesure, côté base.

E2 : l'empreinte complète d'une vidéo nouvelle dit où elle en est, et n'est
     lue qu'une fois par vidéo (elle l'était deux fois de suite).
R-VIDÉO : une vidéo nouvelle dont la fin annoncée ne se lit pas est refusée
     à son entrée en base ; une vidéo déjà connue n'est jamais recontrôlée.
Auto : une longueur automatique dont les deux bouts ne sont pas à la même
     distance, ou hors de la plage plausible, n'est pas proposée.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from annotations.helpers import TempDbCase

from src.annodb import measurement_doubt as md
from src.annodb import projects
from src.annodb.connection import init_db, session_scope
from src.annodb.models import MediaAsset


def _write_video(path: Path, frames: int = 12, shade: int = 30) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (64, 48))
    for i in range(frames):
        writer.write(np.full((48, 64, 3), (shade + i) % 255, dtype=np.uint8))
    writer.release()


class _TruncatedCapture:
    """Vidéo qui s'ouvre, annonce 300 images, et ne lit que les 100 premières."""

    def __init__(self, _path):
        self.pos = 0

    def isOpened(self):
        return True

    def get(self, prop):
        return {cv2.CAP_PROP_FRAME_COUNT: 300, cv2.CAP_PROP_FPS: 30.0,
                cv2.CAP_PROP_FRAME_WIDTH: 64, cv2.CAP_PROP_FRAME_HEIGHT: 48}.get(prop, 0)

    def set(self, prop, value):
        if prop == cv2.CAP_PROP_POS_FRAMES:
            self.pos = int(value)

    def read(self):
        return (self.pos < 100, None)

    def release(self):
        pass


class FingerprintProgressTest(TempDbCase):
    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)
        self.video = self.tmp_path / "Runcam6_0016.mp4"
        self.video.write_bytes(b"\x01" * (3 * (1 << 20) + 17))

    def test_progression_reelle_de_l_empreinte(self):
        seen = []
        digest = projects._sha256_file(self.video, lambda done, total: seen.append((done, total)))
        size = self.video.stat().st_size
        self.assertEqual(digest, projects._sha256_file(self.video), "le rappel ne change pas l'empreinte")
        self.assertEqual(seen[-1], (size, size))
        self.assertEqual([d for d, _ in seen], sorted(d for d, _ in seen))
        self.assertGreater(len(seen), 2, "plusieurs étapes, pas un seul saut à la fin")
        self.assertTrue(all(total == size for _, total in seen))

    def test_empreinte_en_cache_sans_rappel(self):
        import fish_annotate as fa

        _write_video(self.video)
        media_id = fa.resolve_media_id(str(self.video), create=True)
        seen = []
        with session_scope(self.db_path) as db:
            projects.sha256_for_path(db, self.video, progress=lambda d, t: seen.append(d))
        self.assertTrue(media_id)
        self.assertEqual(seen, [], "empreinte connue : rien n'est relu")

    def test_une_seule_lecture_complete_par_video_nouvelle(self):
        import fish_annotate as fa

        _write_video(self.video)
        calls, seen = [], []
        real = projects._sha256_file

        def counted(path, progress=None):
            calls.append(Path(path).name)
            return real(path, progress)

        with patch.object(projects, "_sha256_file", counted):
            media_id = fa.resolve_media_id(
                str(self.video), create=True,
                progress=lambda path, done, total: seen.append((Path(path).name, done, total)))
        self.assertTrue(media_id)
        self.assertEqual(calls, [self.video.name], "l'empreinte complète était lue deux fois de suite")
        self.assertEqual(seen[-1][0], self.video.name)
        self.assertEqual(seen[-1][1], seen[-1][2])
        with session_scope(self.db_path) as db:
            media = db.get(MediaAsset, media_id)
            self.assertEqual(media.sha256, real(self.video), "la règle d'identité n'a pas changé")


class IncompleteVideoTest(TempDbCase):
    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)
        self.video = self.tmp_path / "tronquee.mp4"
        _write_video(self.video)

    def _count(self) -> int:
        with session_scope(self.db_path) as db:
            return len(db.query(MediaAsset).all())

    def test_fin_lisible_a_une_image_pres(self):
        cap = cv2.VideoCapture(str(self.video))
        try:
            count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            self.assertTrue(projects.video_end_reads(cap, count, 30.0))
            # Le conteneur annonce parfois une ou deux images de trop.
            self.assertTrue(projects.video_end_reads(cap, count + 2, 30.0))
            self.assertFalse(projects.video_end_reads(cap, count + 300, 30.0))
        finally:
            cap.release()

    def test_video_tronquee_refusee_a_l_import(self):
        import fish_annotate as fa

        with patch("cv2.VideoCapture", _TruncatedCapture):
            with self.assertRaises(projects.MediaIncomplete) as ctx:
                fa.resolve_media_id(str(self.video), create=True)
        self.assertIn("Vidéo incomplète (copie ou téléchargement interrompu ?)", str(ctx.exception))
        self.assertIn("tronquee.mp4", str(ctx.exception))
        self.assertEqual(self._count(), 0, "rien n'est entré en base")

    def test_video_complete_acceptee(self):
        import fish_annotate as fa

        self.assertTrue(fa.resolve_media_id(str(self.video), create=True))
        self.assertEqual(self._count(), 1)

    def test_video_deja_connue_jamais_recontrolee(self):
        import fish_annotate as fa
        from src.annodb.projects import get_or_create_project, register_media

        media_id = fa.resolve_media_id(str(self.video), create=True)
        # Vidéo connue dont la taille d'image n'a pas été notée : elle est
        # rouverte pour la lire, sa fin n'est pas recontrôlée pour autant.
        with session_scope(self.db_path) as db:
            db.get(MediaAsset, media_id).width = None
        with patch("cv2.VideoCapture", _TruncatedCapture), \
                patch.object(projects, "video_end_reads", side_effect=AssertionError("recontrôlée")):
            self.assertEqual(fa.resolve_media_id(str(self.video), create=True), media_id)
            with session_scope(self.db_path) as db:
                proj = get_or_create_project(db, fa.REGISTRY_PROJECT)
                again = register_media(db, project_id=proj.id, file_path=self.video,
                                       media_type="video", copy_into_store=False)
                self.assertEqual(again.id, media_id)
        self.assertEqual(self._count(), 1)


class AutoLengthRuleTest(unittest.TestCase):
    """Les deux bouts d'un poisson sont presque à la même distance."""

    def test_poisson_de_profil_propose(self):
        self.assertIsNone(md.auto_length_refusal((-100.0, 0.0, 1500.0), (120.0, 5.0, 1540.0), 223.7))

    def test_bouts_a_des_distances_sans_rapport_ecartes(self):
        # Cas de l'essai Madagascar : un bout à 0,5 m, l'autre à 9 m.
        refusal = md.auto_length_refusal((-80.0, 0.0, 520.0), (150.0, 0.0, 9200.0), 8683.0)
        self.assertEqual(refusal["code"], md.CHECK_AUTO_PAIRING)
        self.assertIn("pas trouvés à la même distance", refusal["text"])
        self.assertEqual(refusal["gesture"], md.AUTO_GESTURE)

    def test_longueur_de_600_a_2000_mm_incoherente_ecartee_aussi(self):
        # 80 longueurs sur 239 au-delà de 600 mm : la plage plausible seule
        # (jusqu'à 2 m) les laissait passer.
        refusal = md.auto_length_refusal((-60.0, 0.0, 900.0), (60.0, 0.0, 1650.0), 759.5)
        self.assertEqual(refusal["code"], md.CHECK_AUTO_PAIRING)

    def test_hors_de_la_plage_plausible_ecartee(self):
        low, high = md.PLAUSIBLE_LENGTH_MM
        refusal = md.auto_length_refusal((0.0, 0.0, 3000.0), (high + 500.0, 0.0, 3000.0), high + 500.0)
        self.assertEqual(refusal["code"], md.CHECK_LENGTH)
        self.assertIn("hors de la plage plausible", refusal["text"])
        self.assertEqual(md.auto_length_refusal((0.0, 0.0, 800.0), (low / 2, 0.0, 800.0), low / 2)["code"],
                         md.CHECK_LENGTH)

    def test_bouts_illisibles_ecartes(self):
        self.assertIsNotNone(md.auto_length_refusal(None, (0.0, 0.0, 1.0), 100.0))


if __name__ == "__main__":
    unittest.main()
