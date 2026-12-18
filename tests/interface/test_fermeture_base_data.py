"""La fermeture rend la base (30/11/2026).

Fait : quatre suites (pastilles de contexte, écritures au changement de
contexte, retours du lot B, entrée en Mesure) finissaient en `WinError 32`,
la base « utilisée par un autre processus » au nettoyage. Le fil encore
vivant : la synchronisation du référentiel Fishial lancée à l'entrée dans
Mesure, une seule longue écriture (des milliers d'espèces sur une base
neuve), que rien n'arrêtait ni n'attendait. La même fuite empêchait la
relance de remplacer la base et laissait copier une base en pleine écriture.

Règle : la fermeture (aboutToQuit, relance, déplacement des données) arrête
les longs travaux au pas suivant, les attend, rend la base ; la
synchronisation interrompue reprend à la prochaine entrée dans Mesure.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
REPO_ROOT = APP_ROOT.parent
for path in (APP_ROOT, REPO_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from src.controllers import data_controller as dc  # noqa: E402

LONG_SYNC_S = 30.0
STOP_WITHIN_S = 3.0


class FermetureRendLaBaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.controllers.app_controller import AppController

        self.ctrl = AppController()
        self.data = self.ctrl.data()
        self.data._db_ok = True
        self.addCleanup(dc.stop_workers, 10.0)

    def _long_sync(self, started: threading.Event, calls: list):
        def sync(should_stop=None):
            calls.append(should_stop)
            started.set()
            end = time.monotonic() + LONG_SYNC_S
            while time.monotonic() < end:
                if callable(should_stop) and should_stop():
                    return 12
                time.sleep(0.01)
            return 0
        return sync

    def test_la_fermeture_arrete_la_synchronisation_et_rend_la_base(self):
        started, calls = threading.Event(), []
        index = {"nodes": {}, "children": {}, "families": [], "by_name": {}}
        with patch("fish_annotate.ensure_fishial_taxonomy_if_needed",
                   side_effect=self._long_sync(started, calls)), \
                patch("fish_annotate.build_taxon_index", return_value=index):
            self.data.ensureTaxonomy()
            self.assertTrue(started.wait(5), "la synchronisation est partie")
            begin = time.monotonic()
            self.data.shutdown()              # aboutToQuit
            took = time.monotonic() - begin
        self.assertLess(took, STOP_WITHIN_S, f"fermeture attendue {took:.1f} s")
        self.assertTrue(dc.wait_for_workers(0.1), "plus aucun fil ne tient la base")
        self.assertTrue(callable(calls[0]), "la synchronisation sait qu'on ferme")
        self.assertTrue(self.data._taxonomy_interrupted, "elle reprendra plus tard")

    def test_la_synchronisation_interrompue_reprend_a_l_entree_suivante(self):
        index = {"nodes": {"t": {}}, "children": {}, "families": [], "by_name": {}}
        self.data._taxon_index = index
        self.data._taxonomy_interrupted = True
        with patch("fish_annotate.ensure_fishial_taxonomy_if_needed", return_value=0) as sync, \
                patch("fish_annotate.build_taxon_index", return_value=index):
            self.data.ensureTaxonomy()
            self.assertTrue(dc.wait_for_workers(5))
        self.assertEqual(sync.call_count, 1)
        self.assertFalse(self.data._taxonomy_interrupted)

    def test_le_referentiel_s_arrete_entre_deux_especes(self):
        """`seed_fishial` : arrêt au pas suivant, ce qui est fait reste."""
        from src.annodb import seed_fishial

        labels = {str(i): f"Genus{i} species{i}" for i in range(50)}
        seen = []

        def find(_session, name):
            seen.append(name)
            return object()   # déjà là : aucune écriture

        with patch.object(seed_fishial, "load_fishial_labels", return_value=labels), \
                patch("src.annodb.seed_madagascar.sync_madagascar_taxonomy", return_value=0), \
                patch.object(seed_fishial, "sync_supplemental_species", return_value=0), \
                patch.object(seed_fishial, "ensure_misc_family"), \
                patch.object(seed_fishial, "_ensure_extra_families"), \
                patch.object(seed_fishial, "_find_species_ci", side_effect=find):
            seed_fishial.ensure_fishial_taxonomy(
                SimpleNamespace(flush=lambda: None), Path("labels.json"),
                should_stop=lambda: len(seen) >= 5)
        self.assertEqual(len(seen), 5)


if __name__ == "__main__":
    unittest.main()
