"""Ajout des prises : deux jeux de caméras ajoutés ensemble (N4, recette du 29/11/2026).

Une paire 16:9 (1920 × 1080, 27 mai, horloges à 3 s l'une de l'autre) et une
paire 4:3 (1920 × 1440, Runcam, horloges à plus d'un jour l'une de l'autre)
ajoutées ensemble ne donnaient qu'une paire complète : l'appariement cherche
UN décalage d'horloge pour toutes les vidéos. Les vidéos se rangent d'abord
par format d'image, chaque format s'apparie avec sa propre horloge, et la
fenêtre le dit. Un format présent d'un seul côté ne se devine pas : la
vidéo reste de côté avec la raison, ou l'appariement d'ensemble est gardé.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from src.util import take_pairing as tp  # noqa: E402
from interface.test_lot_fc_videos import LotFCBase, _write_video  # noqa: E402

DAY = 86400.0
# Heures de début réelles des vidéos de la recette (atome mvhd).
GD_L, GD_R = 1779863706.0, 1779863709.0           # 27/05/2026 06:35:06 et :09
RC_L, RC_R = 1783559656.0, 1783456493.0           # 09/07 01:14 et 07/07 20:34
F169 = tp.format_key(1920, 1080, 30.0)
F43 = tp.format_key(1920, 1440, 30.0)


def _clip(name, start, duration):
    return tp.Clip(name, duration, start, tp.SOURCE_CONTAINER)


class AppariementParFormatTest(unittest.TestCase):
    def setUp(self):
        # Ordre des noms : le dossier du 9 juillet passe avant « left ».
        self.lefts = [_clip("2026-07-09/LEFT_Runcam6_0010.MP4", RC_L, 638.2),
                      _clip("left/gauche.MP4", GD_L, 810.5)]
        self.rights = [_clip("2026-07-09/RIGHT_Runcam6_0008.MP4", RC_R, 584.5),
                       _clip("right/droite.MP4", GD_R, 870.5)]

    def test_un_seul_decalage_ne_donnait_qu_une_paire(self):
        # Ce que faisait l'ajout jusqu'ici : une paire, deux vidéos seules.
        alone = tp.pair_clips(self.lefts, self.rights)
        self.assertEqual(sum(1 for i, j in alone.pairs if i is not None and j is not None), 1)

    def test_chaque_format_s_apparie_avec_son_horloge(self):
        out = tp.pair_by_format(self.lefts, self.rights, [F43, F169], [F43, F169])
        self.assertEqual(out.method, tp.METHOD_FORMAT)
        # 16:9 (mai) d'abord, puis 4:3 (juillet) : l'ordre du terrain.
        self.assertEqual(out.pairs, [(1, 1), (0, 0)])
        self.assertEqual([g["format"] for g in out.groups], [F169, F43])
        self.assertTrue(all(g["single"] for g in out.groups))

    def test_un_format_seul_d_un_cote_ne_se_devine_pas(self):
        # Caméra droite mal réglée : aucun rangement, l'appariement d'ensemble
        # reste (la paire dira « Résolutions différentes »).
        out = tp.pair_by_format(self.lefts[:1], self.rights[:1], [F43], [F169])
        self.assertEqual(out.method, tp.METHOD_RANK)
        out = tp.pair_by_format(self.lefts, self.rights, [F43, F169], [F169, F169])
        self.assertNotEqual(out.method, tp.METHOD_FORMAT)

    def test_format_pas_encore_lu(self):
        out = tp.pair_by_format(self.lefts, self.rights, [F43, None], [F43, F169])
        self.assertNotEqual(out.method, tp.METHOD_FORMAT)

    def test_dans_un_format_plusieurs_prises_par_l_heure(self):
        lefts = self.lefts + [_clip("left/gauche2.MP4", GD_L + 900, 600.0)]
        rights = self.rights + [_clip("right/droite2.MP4", GD_R + 900, 600.0)]
        out = tp.pair_by_format(lefts, rights, [F43, F169, F169], [F43, F169, F169])
        self.assertEqual(out.pairs, [(1, 1), (2, 2), (0, 0)])
        self.assertEqual(out.groups[0]["method"], tp.METHOD_TIME)


class FenetreDAjoutTest(LotFCBase):
    """Vrai contrôleur, vraies vidéos : deux formats ajoutés ensemble."""

    def _pair(self, name: str, size, start: float) -> tuple[str, str]:
        out = []
        for side, shift in (("G", 0.0), ("D", 0.0)):
            path = self.disk / name / f"{side}_{name}.mp4"
            _write_video(path, 40, 40, size=size)
            os.utime(path, (start + shift, start + shift))
            out.append(str(path))
        return out[0], out[1]

    def test_deux_formats_deux_paires_et_la_fenetre_le_dit(self):
        a_l, a_r = self._pair("seize_neuf", (64, 48), GD_L)
        b_l, b_r = self._pair("quatre_tiers", (64, 64), RC_L)
        # Horloges des deux Runcam à plus d'un jour d'écart.
        os.utime(b_r, (RC_R, RC_R))
        sessions = self.ctrl.sessions()
        sessions.proposeTakePairs([a_l, b_l], [a_r, b_r])
        self.assertTrue(sessions.waitProbes(20))
        rows = sessions.proposeTakePairs([a_l, b_l], [a_r, b_r])
        complete = [(Path(r["left"]).name, Path(r["right"]).name) for r in rows if r["complete"]]
        self.assertEqual(complete, [("G_seize_neuf.mp4", "D_seize_neuf.mp4"),
                                    ("G_quatre_tiers.mp4", "D_quatre_tiers.mp4")])
        note = rows[0]["pairingNote"]
        self.assertIn("format par format", note)
        self.assertIn("64\u00a0×\u00a048", note)
        self.assertIn("64\u00a0×\u00a064", note)
        self.assertEqual(rows[0]["pairing"], tp.METHOD_FORMAT)

    def test_une_video_sans_partenaire_de_son_format_le_dit(self):
        a_l, a_r = self._pair("seize_neuf", (64, 48), GD_L)
        b_l, b_r = self._pair("quatre_tiers", (64, 64), RC_L)
        extra = self.disk / "quatre_tiers" / "G_bis.mp4"
        _write_video(extra, 40, 90, size=(64, 64))
        os.utime(extra, (RC_L + 3600, RC_L + 3600))
        sessions = self.ctrl.sessions()
        lefts = [a_l, b_l, str(extra)]
        sessions.proposeTakePairs(lefts, [a_r, b_r])
        self.assertTrue(sessions.waitProbes(20))
        rows = sessions.proposeTakePairs(lefts, [a_r, b_r])
        alone = [r for r in rows if not r["complete"]]
        self.assertEqual(len(alone), 1)
        self.assertIn("Aucune vidéo droite au format 64\u00a0×\u00a064", alone[0]["warning"])
        self.assertEqual(alone[0]["position"], -1)
        self.assertIn("Une caméra a plus de vidéos", rows[0]["pairingNote"])


if __name__ == "__main__":
    unittest.main()
