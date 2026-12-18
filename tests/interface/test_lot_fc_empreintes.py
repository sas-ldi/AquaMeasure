"""D15 et chasse aux pannes : une vidéo est reconnue par son contenu.

Sur le vrai `SessionController` (par `AppController`), données isolées dans un
dossier temporaire (`FISH_VISION_DB`, `AQUAMEASURE_STORAGE_CONFIG`,
`FISH_VISION_SETTINGS`, `camera_parameters/`), comme `test_lot_fc_videos`.

- Empreinte rapide (taille + 4 Mo du début, du milieu, de la fin) : deux
  fichiers de même nom et de contenus différents sont deux vidéos ; un fichier
  renommé et déplacé est retrouvé à l'ouverture de sa prise, mesures intactes ;
  un fichier tronqué ou réencodé est « vidéo changée » et la prise ne s'ouvre
  pas.
- Pannes de `18-chasse-aux-pannes.md` : X1 (même nom, autre contenu : aucune
  empreinte écrasée), X2 (aucune recherche par le seul nom ; « introuvable »,
  jamais « Prête à mesurer »), X3 (bascule de prise : nouvel essai sur accès
  refusé, ancien contenu remis, orphelins repris au démarrage, 50 passages),
  X5 (export avec images dans un dossier accentué, messages en français), X6
  (vidéo déplacée pendant l'export : « Export incomplet : N images sur M »,
  0 image = échec), X8 (archive de calibration sans taille d'image), X9
  (OneDrive « à la demande » : dit, jamais lu).
- Pages Synchronisation et Calibration : avec une session, elles mènent à la
  fenêtre d'ajout et ne chargent rien elles-mêmes (D1 remplacée le 27/11).
- Temps de l'empreinte rapide sur une vraie vidéo de plusieurs Go (lecture
  seule ; le chiffre est écrit dans la sortie du test).
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "interface"))
from main import QUICK_CONTROLS_STYLE  # noqa: E402

# Greffons Qt Quick (et Controls) chargés une fois, avant que les essais
# n'importent le moteur de mesure : une autre bibliothèque Qt chargée avant
# eux les rend inutilisables (« procédure introuvable ») pour le reste du
# processus.
_APP = QApplication.instance() or QApplication([])
# Le style des Controls se fige au premier moteur qui importe QtQuick.Controls :
# sans cette ligne, ce préchauffage figeait « Windows » pour tout le processus,
# et les pages mesurées ensuite (test_video_layout_qml) perdaient 3 px à 1366.
QQuickStyle.setStyle(QUICK_CONTROLS_STYLE)
_WARM_ENGINE = QQmlEngine()
_WARM = QQmlComponent(_WARM_ENGINE)
_WARM.setData(
    b"import QtMultimedia\nimport QtQuick\nimport QtQuick.Controls\nimport QtQuick.Dialogs\n"
    b"import QtQuick.Layouts\nimport QtQuick.Shapes\nimport QtQuick.Window\nItem {}\n",
    QUrl("inline:prechauffe.qml"),
)
_WARM_ITEM = _WARM.create()

from interface.test_lot_fc_videos import (  # noqa: E402
    APP_ROOT,
    REAL_THREAD,
    LotFCBase,
    _write_calibration,
    _write_video,
)
from src.annodb import projects  # noqa: E402
from src.annodb.fingerprint import (  # noqa: E402
    FILE_ATTRIBUTE_OFFLINE,
    QUICK_CHUNK_BYTES,
    CloudOnlyFile,
    cloud_only,
    quick_fingerprint,
)
from src.controllers import session_context as sc  # noqa: E402
from src.controllers import session_controller as session_module  # noqa: E402
from src.controllers.app_controller import PAGE_MEASURE, PAGE_SESSIONS, AppController  # noqa: E402

def _real_video_dir() -> Path:
    """Dossier `video/` du client, voisin du dépôt (lu seulement, jamais modifié)."""
    override = os.environ.get("AQUAMEASURE_REAL_VIDEOS")
    if override:
        return Path(override)
    for parent in APP_ROOT.parents:
        candidate = parent / "video"
        if candidate.is_dir() and (parent / "test").is_dir():
            return candidate
    return APP_ROOT / "video-absent"


REAL_VIDEO_DIR = _real_video_dir()
FILE_ATTRIBUTE_NORMAL = 0x80


def _set_attributes(path: Path, value: int) -> None:
    if not ctypes.windll.kernel32.SetFileAttributesW(str(path), int(value)):
        raise OSError(f"SetFileAttributesW a échoué pour {path}")


def _other_content_same_size(path: Path) -> None:
    """Réécrit le fichier avec un autre contenu de même taille (nouvelle carte)."""
    data = bytearray(Path(path).read_bytes())
    for i in range(0, min(len(data), QUICK_CHUNK_BYTES), 97):
        data[i] = (data[i] + 1) % 256
    time.sleep(0.02)
    Path(path).write_bytes(bytes(data))


class FingerprintBase(LotFCBase):
    def _media(self, media_id: str):
        from src.annodb.connection import session_scope
        from src.annodb.models import MediaAsset

        with session_scope() as db:
            media = db.get(MediaAsset, media_id)
            return {
                "rel_path": media.rel_path, "sha256": media.sha256,
                "quick": media.quick_sha256, "quick_size": media.quick_size,
            }

    def _take(self, pair_id: str) -> dict:
        return next(t for t in self.sessions.selectedTakes if t["pairId"] == pair_id)

    def _observations(self, pair_id: str) -> int:
        self.sessions.refresh()
        self._pump()
        return int(self._take(pair_id)["observationCount"])

    def _record_fish(self, path: str) -> None:
        import fish_annotate as fa

        fa.add_observation(
            path, 1, {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
            source="manual", frame_ref="absolute", measurement_mm=123.0,
        )

    def _two_takes(self) -> tuple[str, list[str]]:
        sid = self._create()
        self._attach(sid, "L1", "R1", frame_offset=0)
        self._attach(sid, "L2", "R2", frame_offset=0)
        self._select(sid)
        return sid, [p["pair_id"] for p in self._session(sid)["pairs"]]


class QuickFingerprintTest(FingerprintBase):
    def test_empreinte_rapide_lit_trois_morceaux_et_la_taille(self):
        big = self.root / "gros.bin"
        size = 3 * QUICK_CHUNK_BYTES + 12345
        with big.open("wb") as handle:
            handle.write(os.urandom(size))
        reads = []
        real_open = Path.open

        def spy(path, *args, **kwargs):
            handle = real_open(path, *args, **kwargs)
            real_read = handle.read

            def read(n=-1):
                data = real_read(n)
                reads.append(len(data))
                return data

            handle.read = read
            return handle

        with patch.object(Path, "open", spy):
            first = quick_fingerprint(big)
        self.assertEqual(sum(reads), 3 * QUICK_CHUNK_BYTES, "12 Mo lus, pas le fichier entier")
        self.assertEqual(first, quick_fingerprint(big), "même fichier, même empreinte")
        # Un octet changé au milieu suffit à la changer.
        with big.open("r+b") as handle:
            handle.seek(size // 2)
            byte = handle.read(1)
            handle.seek(size // 2)
            handle.write(bytes([(byte[0] + 1) % 256]))
        self.assertNotEqual(first, quick_fingerprint(big))

    def test_deux_fichiers_de_meme_nom_et_contenus_differents_sont_deux_videos(self):
        import fish_annotate as fa

        carte_a = self.root / "carteA" / "GOPR0001.MP4"
        carte_b = self.root / "carteB" / "GOPR0001.MP4"
        dr_a = self.root / "carteA" / "GOPR0002.MP4"
        dr_b = self.root / "carteB" / "GOPR0002.MP4"
        _write_video(carte_a, 30, 10)
        _write_video(carte_b, 30, 140)
        _write_video(dr_a, 30, 60)
        _write_video(dr_b, 30, 200)
        sid = self._create()
        self._select(sid)
        self.assertEqual(self.sessions.addTakes([
            {"left": str(carte_a), "right": str(dr_a)},
            {"left": str(carte_b), "right": str(dr_b)},
        ]), 2)
        self._pump()
        pairs = self._session(sid)["pairs"]
        self.assertEqual(len(pairs), 2, self.sessions.statusText)
        left_a, left_b = pairs[0]["left_media_id"], pairs[1]["left_media_id"]
        self.assertNotEqual(left_a, left_b, "deux médias distincts")
        self.assertNotEqual(self._media(left_a)["quick"], self._media(left_b)["quick"])
        self.assertEqual(Path(self._media(left_a)["rel_path"]), carte_a.resolve())
        self.assertEqual(Path(self._media(left_b)["rel_path"]), carte_b.resolve())
        # Chaque prise s'ouvre sur sa propre vidéo.
        self._open_take(pairs[1]["pair_id"])
        self.assertEqual(Path(sc.read_videos(sc.workbench_dir())[0]), carte_b.resolve())
        self.assertEqual(fa.resolve_media_id(str(carte_a)), left_a)
        self.assertEqual(fa.resolve_media_id(str(carte_b)), left_b)

    def test_fichier_renomme_et_deplace_retrouve_a_l_ouverture_mesures_intactes(self):
        import fish_annotate as fa

        sid, (first, second) = self._two_takes()
        self._record_fish(self.videos["L2"])
        before = self._session(sid)["pairs"][1]
        media_id = before["left_media_id"]
        self.assertEqual(self._observations(second), 1)
        # La carte est recopiée dans un dossier voisin, sous un autre nom.
        neighbour = self.disk / "Mada" / "J1 recopie"
        neighbour.mkdir()
        moved = neighbour / "GOPR9999.MP4"
        os.rename(self.videos["L2"], moved)
        self.sessions.refresh()
        self._pump()
        self.assertEqual(self._take(second)["status"], session_module.TAKE_MISSING)
        self.assertEqual(self._take(second)["statusLabel"], "Vidéo introuvable")

        self.assertTrue(self.sessions.activateTake(second))
        self._pump()
        after = self._session(sid)["pairs"][1]
        self.assertEqual(after["left_media_id"], media_id, "même média en base")
        self.assertEqual(Path(after["left_path"]), moved.resolve())
        self.assertEqual(self._observations(second), 1, "mesures toujours attachées")
        self.assertEqual(self._take(second)["measurementCount"], 1)
        self.assertEqual(Path(sc.read_videos(sc.workbench_dir())[0]), moved.resolve())
        self.assertEqual(sc.read_active()["pair_id"], second)
        self.assertTrue(any("retrouvée par son contenu" in t for t in self._notices()), self._notices())
        # La preuve (empreinte complète) est refaite en tâche de fond.
        self.assertTrue(self.sessions.waitProofs(30))
        self.assertEqual(fa.resolve_media_id(str(moved)), media_id)

    def test_fichier_tronque_ou_reencode_video_changee_prise_non_ouverte(self):
        sid, (first, second) = self._two_takes()
        self._open_take(first)
        sha_before = self._media(self._session(sid)["pairs"][1]["left_media_id"])["sha256"]
        # Tronqué : copie coupée.
        path = Path(self.videos["L2"])
        data = path.read_bytes()
        path.write_bytes(data[: len(data) // 2])
        self.sessions.refresh()
        self._pump()
        take = self._take(second)
        self.assertEqual(take["status"], session_module.TAKE_CHANGED)
        self.assertEqual(take["statusLabel"], "Vidéo changée")
        self.assertEqual(take["changedSides"], ["left"])
        self.ctrl.currentPage = PAGE_MEASURE
        self._pump()  # la prise 1 finit de s'ouvrir (lot T, E11)
        self.assertFalse(self.sessions.activateTake(second))
        self._pump()
        self.assertEqual(sc.read_active()["pair_id"], first, "la prise ne s'ouvre pas")
        self.assertEqual(Path(self.measure.leftVideo).name, "L1.mp4")
        self.assertTrue(any("n'est plus la vidéo de la prise" in t for t in self._notices(session_module.NOTICE_WARNING)))
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS, "la page Sessions propose « Relier… »")
        self.assertEqual(self._media(self._session(sid)["pairs"][1]["left_media_id"])["sha256"], sha_before)
        # Réencodé : une autre vidéo, même nom.
        _write_video(path, 25, 90, size=(80, 48))
        self.sessions.refresh()
        self._pump()
        self.assertEqual(self._take(second)["status"], session_module.TAKE_CHANGED)
        self.assertFalse(self.sessions.requestContext(sc.KIND_TAKE, second))
        self.assertEqual(sc.read_active()["pair_id"], first)


class X1SameNameOtherContentTest(FingerprintBase):
    """X1 : GOPR0001 recopié par-dessus depuis une autre carte."""

    def test_remplacer_le_fichier_n_ecrase_aucune_empreinte(self):
        import fish_annotate as fa

        sid, (first, second) = self._two_takes()
        self._record_fish(self.videos["L2"])
        media_id = self._session(sid)["pairs"][1]["left_media_id"]
        before = self._media(media_id)
        self._open_take(first)
        _other_content_same_size(Path(self.videos["L2"]))
        self.sessions.refresh()
        self._pump()
        # Même taille : seule la relecture (12 Mo) le voit, à l'ouverture.
        self.assertFalse(self.sessions.activateTake(second))
        self._pump()
        self.assertEqual(sc.read_active()["pair_id"], first)
        self.assertEqual(self._take(second)["status"], session_module.TAKE_CHANGED)
        self.assertTrue(any("n'est plus la vidéo" in t for t in self._notices()))
        # Enregistrer un poisson sur ce fichier ne réécrit rien en base.
        with self.assertRaises(projects.MediaContentChanged):
            fa.resolve_media_id(self.videos["L2"], create=True)
        with self.assertRaises(projects.MediaContentChanged):
            self._record_fish(self.videos["L2"])
        self.assertIsNone(fa.resolve_media_id(self.videos["L2"]))
        after = self._media(media_id)
        self.assertEqual(after["sha256"], before["sha256"], "empreinte complète intacte")
        self.assertEqual(after["quick"], before["quick"], "empreinte rapide intacte")
        self.assertEqual(self._observations(second), 1)

    def test_ajouter_le_fichier_remplace_est_refuse(self):
        sid, (first, second) = self._two_takes()
        # Une autre vidéo lisible, recopiée sous le même nom.
        _write_video(Path(self.videos["L2"]), 25, 90, size=(80, 48))
        other = self.disk / "Mada" / "J1" / "R9.mp4"
        _write_video(other, 30, 33)
        added: list[tuple] = []
        self.sessions.takesAdded.connect(lambda n, text: added.append((n, text)))
        self.sessions.addTakes([{"left": self.videos["L2"], "right": str(other)}])
        self._pump()
        self.assertEqual(added[-1][0], 0)
        self.assertIn("n'est plus la vidéo enregistrée", added[-1][1])
        self.assertEqual(len(self._session(sid)["pairs"]), 2)


class X2NoNameFallbackTest(FingerprintBase):
    """X2 : une vidéo supprimée n'est jamais remplacée par un homonyme."""

    def test_video_supprimee_introuvable_jamais_prete_a_mesurer(self):
        sid, (first, second) = self._two_takes()
        name = Path(self.videos["L2"]).name
        # Homonymes là où l'ancien code cherchait : magasin de médias et
        # `videos.txt` du dossier du programme.
        store = projects.media_root() / "test-homonyme"
        store.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, store, True)
        _write_video(store / name, 30, 77)
        sc.write_videos(str(store / name), self.videos["R2"])
        os.remove(self.videos["L2"])
        self.sessions.refresh()
        self._pump()
        take = self._take(second)
        self.assertFalse(take["leftAvailable"])
        self.assertEqual(take["status"], session_module.TAKE_MISSING)
        self.assertEqual(take["statusLabel"], "Vidéo introuvable")
        self.assertNotEqual(take["statusLabel"], "Prête à mesurer")
        self.assertEqual(take["missingSides"], ["left"])
        row = self._session(sid)["pairs"][1]
        self.assertEqual(Path(row["left_path"]), Path(self.videos["L2"]).resolve())
        self.assertFalse(self.sessions.activateTake(second))
        self.assertTrue(any("est introuvable" in t for t in self._notices()), self._notices())
        self.assertNotEqual(sc.read_active() and sc.read_active().get("pair_id"), second)

    def test_le_chemin_n_est_reecrit_que_si_l_empreinte_concorde(self):
        sid, (first, second) = self._two_takes()
        old = Path(self.videos["L2"])
        os.remove(old)
        # Un fichier de même nom et de même taille, à côté : autre contenu.
        neighbour = self.disk / "Mada" / "J2"
        neighbour.mkdir()
        shutil.copy2(self.videos["L1"], neighbour / old.name)
        self.assertFalse(self.sessions.activateTake(second))
        self._pump()
        self.assertEqual(Path(self._session(sid)["pairs"][1]["left_path"]), old.resolve())


class X3SwitchTest(FingerprintBase):
    def test_acces_refuse_passager_puis_bascule_reussie(self):
        sid, (first, second) = self._two_takes()
        self._open_take(first)
        np.save(self.cam / "sync_frames.npy", np.asarray([1, 2], dtype=np.int64))
        real = os.rename
        failures = {"n": 0}

        def flaky(src, dst):
            if str(src).endswith(".tmp") and failures["n"] < 2:
                failures["n"] += 1
                raise PermissionError(13, "Accès refusé", str(src), 5)
            return real(src, dst)

        with patch.object(sc.os, "rename", flaky):
            # Un seul geste : c'est la bascule elle-même qui réessaie.
            self.assertTrue(self.sessions.activateTake(second), self.sessions.statusText)
        self.assertEqual(failures["n"], 2, "deux échecs passagers, puis réussite")
        self.assertEqual(sc.read_active()["pair_id"], second)
        stored = sc.take_dir(sid, first)
        self.assertEqual(sc.read_sync_frames(stored), (1, 2), "synchro de la prise 1 rangée")
        for leftover in (stored.parent / f".{stored.name}.old", stored.parent / f".{stored.name}.tmp"):
            self.assertFalse(leftover.exists(), leftover)

    def test_echec_durable_remet_l_ancien_contenu(self):
        sid, (first, second) = self._two_takes()
        self._open_take(first)
        np.save(self.cam / "sync_frames.npy", np.asarray([1, 2], dtype=np.int64))
        self._open_take(second)
        self._open_take(first)
        np.save(self.cam / "sync_frames.npy", np.asarray([5, 9], dtype=np.int64))
        stored = sc.take_dir(sid, first)
        real = os.rename

        def locked(src, dst):
            if str(src).endswith(".tmp"):
                raise PermissionError(13, "Accès refusé", str(src), 5)
            return real(src, dst)

        with patch.object(sc.os, "rename", locked), patch.object(sc, "RENAME_DELAY_S", 0.001):
            self.assertFalse(self.sessions.activateTake(second))
        self.assertTrue(stored.is_dir(), "le dossier de la prise est remis en place")
        self.assertEqual(sc.read_sync_frames(stored), (1, 2), "ancien contenu, jamais perdu")
        self.assertFalse((stored.parent / f".{stored.name}.old").exists())
        self.assertTrue(any(session_module.SWITCH_FAILED_TEXT in t for t in self._notices()))
        # L'établi porte toujours la prise 1 et sa nouvelle synchro.
        self.assertEqual(sc.read_active()["pair_id"], first)
        self.assertEqual(sc.read_sync_frames(sc.workbench_dir()), (5, 9))

    def test_orphelins_repris_au_demarrage(self):
        sid, (first, second) = self._two_takes()
        self._open_take(first)
        np.save(self.cam / "sync_frames.npy", np.asarray([3, 4], dtype=np.int64))
        self._open_take(second)
        stored = sc.take_dir(sid, first)
        # Arrêt entre les deux renommages : seuls `.old` et `.tmp` existent.
        old = stored.parent / f".{stored.name}.old"
        tmp = stored.parent / f".{stored.name}.tmp"
        os.rename(stored, old)
        shutil.copytree(old, tmp)
        self.ctrl.measure().resetForNewSession()
        self.ctrl.deleteLater()
        self._pump()
        self.ctrl = AppController()
        self._pump()
        self.assertTrue(stored.is_dir())
        self.assertEqual(sc.read_sync_frames(stored), (3, 4))
        self.assertFalse(old.exists())
        self.assertFalse(tmp.exists())
        self.assertTrue(any("bascule interrompue" in line for line in self._log_lines()))

    def _log_lines(self) -> list[str]:
        model = self.ctrl.sessions().logs
        model = model() if callable(model) else model
        rows = getattr(model, "_lines", None) or getattr(model, "lines", None)
        if callable(rows):
            rows = rows()
        if rows is None:
            rows = [model.data(model.index(i, 0)) for i in range(model.rowCount())]
        return [str(r) for r in rows]

    def test_cinquante_passages_de_prise_sans_erreur(self):
        sid, (first, second) = self._two_takes()
        self.sessions.requestThumbnails()
        for i in range(50):
            target = first if i % 2 == 0 else second
            self._open_take(target)
            self.sessions.requestThumbnails()
            self.assertEqual(sc.read_active()["pair_id"], target)
        self.assertTrue(self.sessions.waitThumbnails(20))
        self.assertFalse(any(session_module.SWITCH_FAILED_TEXT in t for t in self._notices()))
        leftovers = [p for p in sc.session_dir(sid).iterdir() if p.name.endswith((".old", ".tmp"))]
        self.assertEqual(leftovers, [])
        # La vignette vit hors du dossier de la prise.
        thumb = session_module.take_thumbnails.thumbnail_path(sid, first)
        self.assertNotEqual(thumb.parent, sc.take_dir(sid, first))


class RealThreadsMixin:
    """La base remplace `threading.Thread` partout ; ces essais gardent le vrai."""

    def setUp(self):
        super().setUp()
        real = patch("threading.Thread", REAL_THREAD)
        real.start()
        self.addCleanup(real.stop)


class X5X6ExportTest(RealThreadsMixin, FingerprintBase):
    """Export COCO avec images : dossier accentué, vidéo déplacée."""

    def _export(self, out_root: Path):
        from src.annodb.connection import session_scope
        from src.annodb.export_core import export_dataset

        with session_scope() as db:
            return export_dataset(
                db, out_root, split_by="media", taxonomy_rank="fish", fmt="coco",
                min_instances=1, min_media=1, rectify_images=False, strict_grouping=None,
            )

    def _pro(self):
        from src.controllers.pro_tools_controller import ProToolsController

        pro = ProToolsController()
        self.addCleanup(pro.deleteLater)
        return pro

    def test_export_dans_un_dossier_accentue_ecrit_ses_images(self):
        self._two_takes()
        for name in ("L1", "L2"):
            self._record_fish(self.videos[name])
        out_root = self.root / "Hélène" / "Données à exporter"
        result = self._export(out_root)
        images = list(Path(result.output_dir).rglob("*.jpg"))
        self.assertEqual(len(images), 2, list(Path(result.output_dir).rglob("*")))
        self.assertEqual(result.report["image_count"], 2)
        pro = self._pro()
        pro._record_export_result(0, json.dumps({"output_path": str(result.output_dir)}))
        self.assertEqual(pro.lastExport["status"], "success")
        self.assertEqual(pro.lastExport["warning"], "")

    def test_erreur_d_export_dite_en_francais_sans_pile(self):
        pro = self._pro()
        output = (
            "Traceback (most recent call last):\n  File \"x.py\", line 3, in <module>\n"
            "src.annodb.export_core.ExportIntegrityError: 2 image(s) manquante(s) dans le dossier\n"
        )
        pro._record_export_result(1, output)
        error = pro.lastExport["error"]
        self.assertEqual(error, "Export refusé par le contrôle de l'export : 2 image(s) manquante(s) dans le dossier")
        self.assertNotIn("Traceback", error)
        self.assertNotIn(chr(0x2014), error)

    def test_video_deplacee_pendant_l_export_dit_export_incomplet(self):
        self._two_takes()
        for name in ("L1", "L2"):
            self._record_fish(self.videos[name])
        os.rename(self.videos["L2"], self.root / "ailleurs.mp4")
        result = self._export(self.root / "exports")
        pro = self._pro()
        pro._record_export_result(0, json.dumps({"output_path": str(result.output_dir)}))
        self.assertEqual(pro.lastExport["status"], "success")
        self.assertTrue(pro.lastExport["warning"].startswith("Export incomplet : 1 images sur 2"),
                        pro.lastExport["warning"])
        self.assertIn("vidéo introuvable : 1", pro.lastExport["warningDetails"])

    def test_aucune_image_ecrite_est_un_echec(self):
        self._two_takes()
        self._record_fish(self.videos["L1"])
        os.rename(self.videos["L1"], self.root / "ailleurs.mp4")
        result = self._export(self.root / "exports")
        pro = self._pro()
        pro._record_export_result(0, json.dumps({"output_path": str(result.output_dir)}))
        self.assertEqual(pro.lastExport["status"], "error")
        self.assertIn("aucune image écrite sur 1 prévue", pro.lastExport["error"])


class DraftWithoutThreadTest(RealThreadsMixin, FingerprintBase):
    """Régression du 27/11 : le brouillon ne laisse ni fil ni connexion ouverts."""

    def test_brouillon_fini_avant_le_retour_de_l_enregistrement(self):
        import threading

        import fish_annotate as fa

        self.measure.refresh(self.videos["L1"], self.videos["R1"])
        # Le contrôle « à qui est cette paire ? » qui suit un chargement part
        # dans un fil : on attend sa fin, comme l'utilisateur avant d'enregistrer.
        end = time.time() + 20
        self._pump()
        while self.sessions._workers_busy() and time.time() < end:
            self._pump()
            time.sleep(0.02)
        self.assertEqual(self.sessions._workers_busy(), "")
        self.assertEqual(self.sessions.selectedId, "")
        before = set(threading.enumerate())
        out = fa.add_observation(
            self.videos["L1"], 1, {"x1": 1.0, "y1": 1.0, "x2": 9.0, "y2": 9.0},
            source="manual", frame_ref="absolute",
        )
        data = self.ctrl.data()
        signal = next(getattr(data, n) for n in session_module.OBSERVATION_SIGNALS if hasattr(data, n))
        signal.emit({"out": dict(out or {}), "manual": True})
        # Aucun tour de boucle : le brouillon est déjà rangé et ouvert.
        self.assertTrue(self.sessions.selectedId, "brouillon ouvert dès le retour")
        self.assertEqual(len(fa.list_sessions_v2()), 1)
        started = [t for t in threading.enumerate() if t not in before and t.is_alive()
                   and "Thread-" in t.name and t.daemon]
        self.assertEqual(started, [], "aucun fil de travail laissé derrière le brouillon")


class X8CalibrationSizeTest(RealThreadsMixin, FingerprintBase):
    def _package(self):
        from src.util import calib_package_io

        return calib_package_io

    def test_taille_des_images_exportee_puis_reprise(self):
        pkg = self._package()
        _write_calibration(self.cam, 0.4)
        (self.cam / "verify").mkdir()
        np.save(self.cam / "verify" / "image_sizes.npy", np.asarray([[2704, 1520], [2704, 1520]]))
        archive = self.root / "calib.zip"
        self.assertIsNone(pkg.export_calibration_package(str(archive)))
        self.assertIn("verify/image_sizes.npy", zipfile.ZipFile(archive).namelist())
        preview = pkg.read_package_preview(str(archive))
        self.assertEqual(preview["imageSizes"], [[2704, 1520], [2704, 1520]])
        self.assertEqual(preview["sizeWarning"], "")
        self.assertIn("Images de la mire : 2704\u00a0×\u00a01520", preview["facts"])
        shutil.rmtree(self.cam / "verify")
        self.assertIsNone(pkg.import_calibration_package(str(archive)))
        from src.util import calib_resolution

        self.assertEqual(calib_resolution.calibration_sizes(self.cam), ((2704, 1520), (2704, 1520)))

    def test_archive_reelle_sans_taille_d_image_alerte(self):
        pkg = self._package()
        real = REAL_VIDEO_DIR / "2026-07-09" / "1_60cm_4deg_petite_mire" / "AquaMeasure_calib.zip"
        if not real.is_file():
            self.skipTest("archive de calibration du client absente de ce poste")
        archive = self.root / "AquaMeasure_calib.zip"
        shutil.copy2(real, archive)  # copie : l'original n'est jamais touché
        preview = pkg.read_package_preview(str(archive))
        self.assertEqual(preview["error"], "")
        self.assertEqual(preview["imageSizes"], [])
        self.assertEqual(preview["sizeWarning"], pkg.IMAGE_SIZES_UNKNOWN_TEXT)
        self.assertIn(pkg.IMAGE_SIZES_UNKNOWN_TEXT, preview["facts"])
        # Une ancienne taille sur l'établi ne doit pas survivre à l'import.
        (self.cam / "verify").mkdir()
        np.save(self.cam / "verify" / "image_sizes.npy", np.asarray([[1920, 1080], [1920, 1080]]))
        self.assertIsNone(pkg.import_calibration_package(str(archive)))
        self.assertFalse((self.cam / "verify" / "image_sizes.npy").exists())


class X9CloudOnlyTest(FingerprintBase):
    """Fichier OneDrive « à la demande » : attribut hors ligne posé sur une copie."""

    def _offline(self, path: str) -> None:
        _set_attributes(Path(path), FILE_ATTRIBUTE_OFFLINE)
        self.addCleanup(_set_attributes, Path(path), FILE_ATTRIBUTE_NORMAL)

    def test_reconnu_sans_ouvrir_et_jamais_lu(self):
        path = self.videos["L2"]
        self._offline(path)
        self.assertTrue(cloud_only(path))
        with patch.object(Path, "open", side_effect=AssertionError("fichier lu")):
            with self.assertRaises(CloudOnlyFile):
                quick_fingerprint(path)

    def test_prise_dite_pas_encore_sur_ce_pc_et_non_ouverte(self):
        sid, (first, second) = self._two_takes()
        self._open_take(first)
        self._offline(self.videos["L2"])
        self.sessions.refresh()
        self._pump()
        take = self._take(second)
        self.assertEqual(take["status"], session_module.TAKE_CLOUD)
        self.assertEqual(take["statusLabel"], "Pas encore sur ce PC")
        self.assertEqual(take["cloudSides"], ["left"])
        self.assertFalse(self.sessions.activateTake(second))
        self.assertEqual(sc.read_active()["pair_id"], first)
        self.assertTrue(any("OneDrive mais pas encore sur ce PC" in t for t in self._notices()))

    def test_fenetre_d_ajout_et_mesure_le_disent(self):
        sid = self._create()
        self._select(sid)
        extra_l = self.disk / "Mada" / "J1" / "L9.mp4"
        extra_r = self.disk / "Mada" / "J1" / "R9.mp4"
        _write_video(extra_l, 30, 12)
        _write_video(extra_r, 30, 99)
        self._offline(str(extra_l))
        rows = self.sessions.proposeTakePairs([str(extra_l)], [str(extra_r)])
        self.assertTrue(rows[0]["blocked"])
        self.assertIn("OneDrive mais pas encore sur ce PC", rows[0]["blockReason"])
        self.assertEqual(self.sessions.addTakes([{"left": str(extra_l), "right": str(extra_r)}]), 0)
        # Mesure ne l'ouvre pas non plus, même par un autre chemin.
        notices: list[tuple] = []
        self.measure.videoNotice.connect(lambda kind, text: notices.append((kind, text)))
        self.measure.refresh(str(extra_l), str(extra_r))
        self._pump()
        self.assertEqual(self.measure.frameCount, 0)
        self.assertTrue(notices and "OneDrive" in notices[-1][1])


class SyncCalibrationPagesTest(unittest.TestCase):
    """D1 remplacée le 27/11 : Synchronisation et Calibration ne chargent rien."""

    def _source(self, name: str) -> str:
        return (APP_ROOT / "qml" / "pages" / name).read_text(encoding="utf-8")

    def test_synchronisation_mene_a_la_fenetre_d_ajout(self):
        source = self._source("SyncPage.qml")
        body = source[source.index("function chooseMissing()"):source.index("function dropFiles(")]
        # 30/11 : la fenêtre Importer (repli : l'ancienne fenêtre d'ajout).
        self.assertLess(body.index('Sessions.requestImport("home")'), body.index("Sync.pickLeftVideo()"))
        self.assertLess(body.index("Sessions.requestVideoPicker()"), body.index("Sync.pickLeftVideo()"))
        self.assertIn("return", body[:body.index("Sync.pickLeftVideo()")])
        drop = source[source.index("onDropped: (drop) =>"):]
        drop = drop[:drop.index("drop.accept()")]
        self.assertLess(drop.index("syncEmpty.dropFiles("), drop.index("Sync.setUserVideo("))

    def test_calibration_mene_a_la_fenetre_mire(self):
        source = self._source("CalibrationPage.qml")
        body = source[source.index("function importMireVideos()"):]
        body = body[:body.index("\n    }\n") + 6]
        self.assertIn("if (root.sessionOpen && Calib.syncImportAvailable)", body)
        self.assertLess(body.index('Sessions.requestImport("mire")'), body.index("Calib.pickLeftVideo()"))
        self.assertLess(body.index("Sessions.requestMireVideos()"), body.index("Calib.pickLeftVideo()"))


class PagesThroughControllerTest(LotFCBase):
    """Les mêmes gestes, rendus par le vrai QML sur le vrai contrôleur."""

    def _load(self, page: str):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlComponent, QQmlEngine

        import main as app_main

        engine = QQmlEngine()
        self._engine = engine
        # Module `AquaMeasure` régénéré depuis les sources, comme l'application.
        engine.addImportPath(str(app_main._prepare_qml_module(APP_ROOT)))
        ctx = engine.rootContext()
        for name, obj in (
            ("App", self.ctrl), ("Sessions", self.sessions), ("Sync", self.ctrl.sync()),
            ("Calib", self.ctrl.calibration()), ("Measure", self.measure),
            ("Data", self.ctrl.data()), ("ProTools", self.ctrl.proTools() if hasattr(self.ctrl, "proTools") else None),
        ):
            if obj is not None:
                ctx.setContextProperty(name, obj)
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(APP_ROOT / "qml" / "pages" / page)))
        self._component = component
        item = component.create()
        self.assertIsNotNone(item, f"{page} ne se charge pas : {component.errorString()}")
        QQmlEngine.setObjectOwnership(item, QQmlEngine.CppOwnership)
        self._item = item
        self.addCleanup(self._drop_page)
        return item

    def _drop_page(self):
        self._item.deleteLater()
        self._pump()
        self._engine.deleteLater()
        self._pump()

    def test_bouton_de_la_synchronisation_ouvre_la_fenetre_importer(self):
        # 30/11 : la fenêtre Importer, ouverte sur la page (barre de session),
        # à son accueil ; la page Synchronisation ne charge toujours rien.
        sid = self._create()
        self._select(sid)
        page_before = self.ctrl.currentPage
        imports: list[str] = []
        self.sessions.importRequested.connect(imports.append)
        page = self._load("SyncPage.qml")
        empties = [o for o in _tree(page) if o.property("sessionApi") is True and hasattr(o, "metaObject")]
        self.assertTrue(empties, "zone de choix des vidéos trouvée")
        from PySide6.QtCore import QMetaObject

        with patch("src.controllers.sync_controller.QFileDialog.getOpenFileName") as picker:
            QMetaObject.invokeMethod(empties[0], "chooseMissing")
            self._pump()
            self.app.processEvents()
            time.sleep(0.05)
            self._pump()
        picker.assert_not_called()
        self.assertEqual(self.ctrl.sync().leftVideo, "", "Synchronisation n'a rien chargé")
        self.assertEqual(imports, [session_module.PICKER_HOME])
        self.assertEqual(self.ctrl.currentPage, page_before, "la fenêtre s'ouvre sur la page")

    def test_bouton_de_la_calibration_ouvre_la_fenetre_importer_en_mode_mire(self):
        sid = self._create()
        self._select(sid)
        imports: list[str] = []
        self.sessions.importRequested.connect(imports.append)
        page = self._load("CalibrationPage.qml")
        from PySide6.QtCore import QMetaObject

        with patch("src.controllers.calibration_controller.QFileDialog.getOpenFileName") as picker:
            QMetaObject.invokeMethod(page, "importMireVideos")
            self._pump()
            time.sleep(0.05)
            self._pump()
        picker.assert_not_called()
        self.assertEqual(self.ctrl.calibration().leftVideo, "")
        self.assertEqual(imports, [session_module.PICKER_MIRE])


def _tree(root):
    out, stack = [], [root]
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(node.children())
        if hasattr(node, "childItems"):
            stack.extend(node.childItems())
    return out


class RealVideoTimingTest(unittest.TestCase):
    """Temps de l'empreinte rapide sur une vraie vidéo du client (lecture seule)."""

    def test_moins_de_100_ms_a_chaud_sur_plusieurs_go(self):
        candidates = sorted(
            (p for p in REAL_VIDEO_DIR.rglob("*.MP4") if p.is_file()),
            key=lambda p: -p.stat().st_size,
        ) if REAL_VIDEO_DIR.is_dir() else []
        if not candidates:
            self.skipTest("vidéos du client absentes de ce poste")
        video = candidates[0]
        size = video.stat().st_size
        self.assertGreater(size, 2 * 1024 ** 3, "vidéo de plusieurs Go")
        if cloud_only(video):
            self.skipTest("vidéo OneDrive pas sur ce PC : jamais téléchargée par un test")
        mtime = video.stat().st_mtime_ns
        start = time.perf_counter()
        first = quick_fingerprint(video)
        cold = (time.perf_counter() - start) * 1000.0
        start = time.perf_counter()
        second = quick_fingerprint(video)
        warm = (time.perf_counter() - start) * 1000.0
        self.assertEqual(first, second)
        self.assertEqual(video.stat().st_mtime_ns, mtime, "fichier jamais modifié")
        print(
            f"\n[empreinte rapide] {video.name} : {size / 1024 ** 3:.2f} Go, "
            f"premier calcul {cold:.1f} ms, second {warm:.1f} ms",
            file=sys.stderr,
        )
        self.assertLess(warm, 100.0)


if __name__ == "__main__":
    unittest.main()
