"""Gestes de Synchronisation juste après un clic de pastille (revue du 28/10).

La bascule copiait l'établi sur un fil à part : une fenêtre In/Out ou une
synchro enregistrée pendant la copie tombait dans la mauvaise prise ou se
perdait. Elle est redevenue synchrone, différée d'une image : ce qui est
enregistré avant la copie appartient à la prise affichée.
"""

from __future__ import annotations

import json
import unittest

import numpy as np

from interface.test_context_chip_switch import ContextChipSwitchTest
from src.controllers import session_context as sc


class _Base(ContextChipSwitchTest):
    # On réutilise la mise en place (deux prises, vidéos factices) sans
    # rejouer ici les tests du module voisin.
    for _name in [n for n in dir(ContextChipSwitchTest) if n.startswith("test_")]:
        locals()[_name] = None


class ContextSwitchWritesTest(_Base):
    def test_in_out_enregistre_apres_le_clic_reste_dans_la_prise_affichee(self):
        S, sync = self.sessions, self.ctrl.sync()
        self.assertTrue(self._click("Prise 2"))
        # Sync montre toujours la prise 1 : la poignée In/Out s'enregistre.
        sync._left_in, sync._left_out, sync._right_in, sync._right_out = 5, 25, 6, 26
        sync.saveTrim()
        self.assertTrue(S.waitContextLoaded(10))
        self.app.processEvents()
        active = json.loads((self.cam / sc.CONTEXT_FILE).read_text(encoding="utf-8"))
        self.assertEqual(active["pair_id"], self.take_2)
        self.assertEqual(active["state"], sc.STATE_READY)
        t1 = sc.take_dir(self.sid, self.take_1) / "trim_frames.npy"
        t2 = sc.take_dir(self.sid, self.take_2) / "trim_frames.npy"
        self.assertTrue(t1.exists())
        self.assertEqual(np.load(t1).tolist(), [5, 25, 6, 26])
        self.assertFalse(t2.exists(), "In/Out de la prise 1 rangés dans la prise 2")

    def test_synchro_validee_apres_le_clic_reste_a_la_prise_affichee(self):
        import fish_annotate as fa

        S, sync = self.sessions, self.ctrl.sync()
        before = next(p for p in fa.get_session(self.sid)["pairs"]
                      if p["pair_id"] == self.take_1).get("frame_offset")
        self.assertTrue(self._click("Prise 2"))
        sync.applyManual(4, 9)  # synchro manuelle de la prise 1, affichée
        self.assertTrue(S.waitContextLoaded(10))
        self.app.processEvents()
        self.assertEqual(sc.read_sync_frames(sc.take_dir(self.sid, self.take_1)), (4, 9))
        pair = next(p for p in fa.get_session(self.sid)["pairs"] if p["pair_id"] == self.take_1)
        self.assertIsNotNone(pair.get("frame_offset"))
        self.assertNotEqual(pair.get("frame_offset"), before, "décalage de la prise 1 non mis à jour")


del ContextChipSwitchTest
del _Base

if __name__ == "__main__":
    unittest.main()
