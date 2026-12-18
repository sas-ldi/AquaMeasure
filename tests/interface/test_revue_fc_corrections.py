"""Corrections de la relecture indépendante du lot sessions et vidéos (7bd08b5).

Preuves d'origine : `scratchpad/revue-fc/proof/` (ouverture de prise devenue
asynchrone, fichier OneDrive lu par la fenêtre d'ajout). Ici, en vrais tests,
sur le vrai `SessionController`, données isolées (voir `test_lot_fc_videos`).

1. Ouvrir une prise dont les vidéos doivent être relues (date changée, base
   sans empreinte rapide) : la ligne dit « Vérification de la vidéo… », puis
   la page passe à Mesure toute seule ; rouvrir la session rouvre la prise
   mémorisée après vérification. Avec le vrai fil de travail.
2. Fenêtre d'ajout : aucun fichier « en ligne seulement » n'est lu ; les
   autres sont sondés hors du fil de l'interface.
3. Mineurs : brouillon repris seulement s'il est ouvert ; `.tmp` coupé en
   pleine copie gardé à part ; tous les `export_report.json` lus.
"""

from __future__ import annotations

import builtins
import json
import os
import sqlite3
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from interface.test_lot_fc_empreintes import (  # noqa: E402
    APP_ROOT,
    REAL_THREAD,
    FingerprintBase,
    sc,
    session_module,
)
from src.controllers.app_controller import PAGE_MEASURE, PAGE_SESSIONS  # noqa: E402


class AsyncTakeOpeningTest(FingerprintBase):
    def _checked_open(self, prep) -> tuple[str, str]:
        sid, (first, second) = self._two_takes()
        self._open_take(first)
        prep(second)
        self.sessions.refresh()
        self._pump()
        self.ctrl.currentPage = PAGE_SESSIONS
        seen = []
        self.sessions.checkingChanged.connect(lambda: seen.append(self.sessions.checkingPairId))
        with patch("src.controllers.session_controller.threading.Thread", REAL_THREAD):
            opened = self.sessions.openTakeOnPage(second, PAGE_MEASURE)
            self.assertFalse(opened, "vérification en cours : la prise n'est pas encore ouverte")
            self.assertEqual(self.sessions.checkingPairId, second)
            self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
            self.assertTrue(self.sessions.waitTakeVerified(20))
            self._pump()
        self.assertEqual(sc.read_active()["pair_id"], second)
        self.assertEqual(self.ctrl.currentPage, PAGE_MEASURE, "la page suit toute seule")
        self.assertEqual(self.sessions.checkingPairId, "")
        self.assertEqual(seen, [second, ""])
        return sid, second

    def test_date_changee_la_page_passe_a_mesure_apres_verification(self):
        def prep(_second):
            path = self.videos["L2"]
            st = os.stat(path)
            os.utime(path, (st.st_atime, st.st_mtime + 60))

        self._checked_open(prep)

    def test_base_sans_empreinte_rapide_la_page_passe_a_mesure(self):
        def prep(_second):
            con = sqlite3.connect(str(self.root / "annotations.db"))
            con.execute("UPDATE media_assets SET quick_sha256=NULL, quick_size=NULL, quick_mtime=NULL")
            con.commit()
            con.close()

        self._checked_open(prep)

    def test_video_changee_la_page_reste_et_dit_pourquoi(self):
        sid, (first, second) = self._two_takes()
        self._open_take(first)
        path = Path(self.videos["L2"])
        path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])
        self.sessions.refresh()
        self._pump()
        self.ctrl.currentPage = PAGE_SESSIONS
        with patch("src.controllers.session_controller.threading.Thread", REAL_THREAD):
            self.assertFalse(self.sessions.openTakeOnPage(second, PAGE_MEASURE))
            self.assertTrue(self.sessions.waitTakeVerified(20))
            self._pump()
        self.assertEqual(sc.read_active()["pair_id"], first)
        self.assertEqual(self.ctrl.currentPage, PAGE_SESSIONS)
        self.assertTrue(any("n'est plus la vidéo de la prise" in t for t in self._notices()))

    def test_rouvrir_la_session_rouvre_la_prise_memorisee_apres_verification(self):
        sid, (first, second) = self._two_takes()
        self._open_take(second)
        other = self._create("Récif B")
        self._select(other)
        path = self.videos["L2"]
        st = os.stat(path)
        os.utime(path, (st.st_atime, st.st_mtime + 60))
        with patch("src.controllers.session_controller.threading.Thread", REAL_THREAD):
            self._select(sid)
            self.assertTrue(self.sessions.waitTakeVerified(20))
            self._pump()
        active = sc.read_active()
        self.assertEqual(active["session_id"], sid)
        self.assertEqual(active["pair_id"], second, "la prise mémorisée est rouverte")

    def test_la_page_sessions_passe_par_l_ouverture_verifiee(self):
        source = (APP_ROOT / "qml" / "pages" / "SessionsPage.qml").read_text(encoding="utf-8")
        body = source[source.index("function openTake(take, page)"):]
        body = body[:body.index("\n    }\n") if "\n    }\n" in body else 600]
        self.assertIn("Sessions.openTakeOnPage(take.pairId, page)", body)
        self.assertIn('qsTr("Vérification de la vidéo…")', source)


class CloudProbeTest(FingerprintBase):
    def test_fichier_en_ligne_seulement_jamais_lu(self):
        sid = self._create()
        self._select(sid)
        session_module._PROBE_CACHE.clear()
        probed, opened = [], []
        real_probe = session_module.probe_video
        real_open = builtins.open

        def spy_open(f, *a, **k):
            if str(f).lower().endswith(".mp4"):
                opened.append(str(f))
            return real_open(f, *a, **k)

        def spy_probe(p):
            probed.append(p)
            return real_probe(p)

        with patch.object(session_module, "cloud_only", lambda p: True), \
                patch.object(session_module, "probe_video", spy_probe), \
                patch("builtins.open", spy_open):
            rows = self.sessions.proposeTakePairs(
                [self.videos["L1"], self.videos["L2"]], [self.videos["R1"], self.videos["R2"]],
            )
        self.assertEqual(probed, [])
        self.assertEqual(opened, [])
        self.assertTrue(rows and all(r["blocked"] for r in rows))
        self.assertTrue(all("OneDrive" in r["blockReason"] for r in rows))

    def test_sondes_hors_du_fil_de_l_interface(self):
        sid = self._create()
        self._select(sid)
        session_module._PROBE_CACHE.clear()
        threads = []
        real_probe = session_module.probe_video

        def spy_probe(p):
            threads.append(threading.current_thread() is threading.main_thread())
            return real_probe(p)

        ready = []
        self.sessions.probesReady.connect(lambda: ready.append(True))
        with patch("src.controllers.session_controller.threading.Thread", REAL_THREAD), \
                patch.object(session_module, "probe_video", spy_probe):
            first = self.sessions.proposeTakePairs([self.videos["L1"]], [self.videos["R1"]])
            self.assertTrue(self.sessions.waitProbes(20))
            self._pump()
            second = self.sessions.proposeTakePairs([self.videos["L1"]], [self.videos["R1"]])
        self.assertTrue(threads, "les vidéos ont été sondées")
        self.assertFalse(any(threads), "aucune sonde sur le fil de l'interface")
        self.assertTrue(ready, "la fenêtre est prévenue")
        self.assertTrue(first[0]["pending"] or first[0]["durationText"])
        self.assertFalse(second[0]["pending"])
        self.assertFalse(second[0]["blocked"])
        self.assertTrue(second[0]["durationText"])
        dialog = (APP_ROOT / "qml" / "components" / "AddTakesDialog.qml").read_text(encoding="utf-8")
        self.assertIn("function onProbesReady()", dialog)


class MinorFixesTest(FingerprintBase):
    def test_brouillon_termine_ne_recoit_plus_de_prise(self):
        import fish_annotate as fa

        first = fa.ensure_draft_session()
        self.assertTrue(first["created"])
        again = fa.ensure_draft_session()
        self.assertEqual(again["session_id"], first["session_id"], "brouillon ouvert repris")
        for status in ("done", "exported"):
            fa.update_session(first["session_id"], status=status)
            fresh = fa.ensure_draft_session()
            self.assertTrue(fresh["created"], status)
            self.assertNotEqual(fresh["session_id"], first["session_id"], status)
            fa.update_session(fresh["session_id"], status="done")

    def test_session_renommee_brouillon_ne_recoit_pas_de_prise(self):
        """Relecture du 29/11 : le brouillon était cherché par son seul nom.

        Une vraie session ouverte renommée « Brouillon du JJ/MM/AAAA »
        recevait les prises hors session. Le brouillon se reconnaît à son
        identifiant ; un brouillon renommé par l'utilisateur n'en est plus un.
        """
        import fish_annotate as fa

        name = fa.draft_session_name()
        real = fa.create_session(name="Plongée récif", site="Récif", status="active",
                                 session_date="2026-11-29")
        fa.update_session(real["session_id"], name=name)
        self.assertFalse(fa.get_session(real["session_id"])["is_draft"])
        draft = fa.ensure_draft_session()
        self.assertTrue(draft["created"], "un vrai brouillon est créé")
        self.assertNotEqual(draft["session_id"], real["session_id"])
        self.assertTrue(draft["is_draft"])
        again = fa.ensure_draft_session()
        self.assertEqual(again["session_id"], draft["session_id"], "le vrai brouillon est repris")
        # Renommé par l'utilisateur : c'est devenu une vraie session.
        fa.update_session(draft["session_id"], name="Lagon nord")
        fresh = fa.ensure_draft_session()
        self.assertTrue(fresh["created"])
        self.assertNotIn(fresh["session_id"], (draft["session_id"], real["session_id"]))

    def test_tmp_coupe_en_pleine_copie_garde_a_part(self):
        base = self.root / "contextes"
        dest = base / "prise-1"
        tmp = base / ".prise-1.tmp"
        tmp.mkdir(parents=True)
        (tmp / "videos.txt").write_text("moitié", encoding="utf-8")
        self.assertEqual(sc.recover_dir(dest), "incomplete")
        self.assertFalse(dest.exists(), "rien n'est remis en place")
        aside = list(base.glob(".prise-1" + sc.INCOMPLETE_SUFFIX + "-*"))
        self.assertEqual(len(aside), 1)
        self.assertEqual((aside[0] / "videos.txt").read_text(encoding="utf-8"), "moitié")
        # Une copie complète porte sa marque : elle est reprise, sans la marque.
        tmp.mkdir()
        (tmp / "videos.txt").write_text("complet", encoding="utf-8")
        (tmp / sc.COMPLETE_MARKER).write_text("ok", encoding="utf-8")
        self.assertEqual(sc.recover_dir(dest), "tmp")
        self.assertEqual((dest / "videos.txt").read_text(encoding="utf-8"), "complet")
        self.assertFalse((dest / sc.COMPLETE_MARKER).exists())

    def test_tmp_incomplet_signale_au_demarrage(self):
        root = self.root / "sessions-racine"
        tmp = root / "S1" / ".prise-9.tmp"
        tmp.mkdir(parents=True)
        found = sc.recover_orphans(root)
        self.assertEqual(len(found), 1)
        self.assertIn("copie interrompue, gardée à part", found[0])
        self.assertFalse((root / "S1" / "prise-9").exists())

    def test_rangement_normal_ne_laisse_pas_la_marque(self):
        dest = self.root / "range" / "prise-2"
        src = self.root / "source.txt"
        src.write_text("x", encoding="utf-8")
        sc._replace_dir(dest, {"videos.txt": src})
        self.assertTrue((dest / "videos.txt").is_file())
        self.assertFalse((dest / sc.COMPLETE_MARKER).exists())
        sc._replace_dir(dest, {"videos.txt": src})
        self.assertFalse((dest / sc.COMPLETE_MARKER).exists())

    def test_neuvieme_rapport_incomplet_n_est_pas_annonce_reussi(self):
        out = self.root / "export_multi"
        for index in range(9):
            folder = out / f"jeu_{index}"
            folder.mkdir(parents=True)
            report = {"image_count": 10, "exclusions": {}}
            if index == 8:
                report["exclusions"] = {"frames_not_written": 4,
                                        "frames_by_reason": {"fichier_media_introuvable": 4}}
            (folder / "export_report.json").write_text(json.dumps(report), encoding="utf-8")
        pro = self.ctrl.proTools()
        pro._record_export_result(0, json.dumps({"output_path": str(out)}))
        self.assertEqual(pro.lastExport["status"], "success")
        self.assertIn("Export incomplet : 90 images sur 94", pro.lastExport["warning"])


def load_tests(loader, tests, pattern):  # noqa: ARG001 - protocole unittest
    suite = unittest.TestSuite()
    for case in (AsyncTakeOpeningTest, CloudProbeTest, MinorFixesTest):
        names = [n for n in loader.getTestCaseNames(case) if n in case.__dict__]
        suite.addTests(case(n) for n in names)
    return suite


if __name__ == "__main__":
    unittest.main()
