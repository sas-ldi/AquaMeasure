"""La déduction du décalage n'est proposée que pour des morceaux successifs.

La recette a montré « -1786 images » proposées entre deux prises sans lien :
la règle doit exiger que chaque caméra passe à son morceau suivant.
"""

from __future__ import annotations

import unittest

from src.controllers import session_context as sc


class TakesFollowTest(unittest.TestCase):
    def test_morceaux_successifs_des_deux_cotes(self):
        self.assertTrue(sc.takes_follow(
            "D:/plongee/LEFT_Runcam6_0010.MP4", "D:/plongee/RIGHT_Runcam6_0008.MP4",
            "D:/plongee/LEFT_Runcam6_0011.MP4", "D:/plongee/RIGHT_Runcam6_0009.MP4"))

    def test_prises_sans_lien(self):
        self.assertFalse(sc.takes_follow(
            "LEFT_Runcam6_0010.MP4", "RIGHT_Runcam6_0008.MP4",
            "gauche.MP4", "droite.MP4"))

    def test_une_seule_camera_avance(self):
        self.assertFalse(sc.takes_follow(
            "LEFT_Runcam6_0010.MP4", "RIGHT_Runcam6_0008.MP4",
            "LEFT_Runcam6_0011.MP4", "RIGHT_Runcam6_0010.MP4"))

    def test_autre_prefixe(self):
        self.assertFalse(sc.takes_follow(
            "LEFT_Runcam6_0010.MP4", "RIGHT_Runcam6_0008.MP4",
            "LEFT_Gopro_0011.MP4", "RIGHT_Runcam6_0009.MP4"))


if __name__ == "__main__":
    unittest.main()
