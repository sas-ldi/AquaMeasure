"""Bilan : une longueur douteuse se voit douteuse aussi au bilan (recette finale du 29/11/2026).

92 926,3 mm, gardée « quand même » dans la fiche, étirait l'histogramme de
400 à 92 800 mm et faussait la moyenne de son espèce sans un mot. Règle : au
bilan, une longueur douteuse (confirmée ou non, règle de la fiche
`measurement_doubt`) est marquée sur sa ligne, comptée à part et exclue par
défaut des statistiques ; les chiffres qui la comprennent sont à côté
(`with_doubtful`).
"""

from __future__ import annotations

import json
import unittest

from annotations import session_fixture as fx
from annotations.helpers import TempDbCase

from src.annodb import session_summary as ss
from src.annodb.connection import init_db, session_scope
from src.annodb.measurement_doubt import MEASUREMENT_CHECK_KEY, PLAUSIBLE_LENGTH_MM
from src.annodb.models import SpatialAnnotation

LEGACY_MM = 92926.3  # recette du 29/11 : hors de la plage plausible
KEPT_MM = 180.0      # gardée malgré un écart entre les vues


def _confirmed_trace(length_mm: float) -> dict:
    """Trace écrite par « Garder cette longueur quand même »."""
    return {
        "doubtful": True, "confirmed": True, "confirmed_by": "Hélène Rakoto",
        "length_mm": length_mm, "gaps_px": {"A": 127.0, "B": 131.0},
        "calibration_error_px": 0.564, "version": 1,
        "reasons": [{"code": "epipolar", "point": "A", "index": 0, "gap_px": 127.0,
                     "text": "Les points A ne désignent pas le même endroit sur les deux vues."}],
    }


class LongueursDouteusesAuBilanTest(TempDbCase):
    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            project = fx.project(db)
            fx.event_types(db)
            taxa = fx.species(db, 2)
            self.sid, pairs = fx.session_with_takes(
                db, project, self.tmp_path, name="Douteuses", takes=1, videos=False)
            left = pairs[0]["left"]
            self.ok = fx.fish(db, left, 10, taxon_id=taxa[0], length=120.0)
            self.kept = fx.fish(db, left, 20, taxon_id=taxa[0], length=KEPT_MM)
            self.legacy = fx.fish(db, left, 30, taxon_id=taxa[1], length=LEGACY_MM)
            self.other = fx.fish(db, left, 40, taxon_id=None, length=95.0, identified=False)
            ann = db.get(SpatialAnnotation, self.kept)
            geometry = json.loads(ann.geometry_json)
            geometry[MEASUREMENT_CHECK_KEY] = _confirmed_trace(KEPT_MM)
            ann.geometry_json = json.dumps(geometry)
            self.taxa = taxa

    def _summary(self) -> dict:
        with session_scope(self.db_path) as db:
            return ss.session_summary(db, self.sid)

    def test_comptees_a_part(self):
        summary = self._summary()
        self.assertEqual(summary["measured_count"], 4)
        self.assertEqual(summary["doubtful_length_count"], 2)

    def test_exclues_des_statistiques_par_defaut(self):
        summary = self._summary()
        # Médiane de 95 et 120 seulement.
        self.assertEqual(summary["median_length_mm"], 107.5)
        bins = summary["histogram"]["bins"]
        self.assertLess(bins[-1]["end"], PLAUSIBLE_LENGTH_MM[1])
        self.assertEqual(sum(b["count"] for b in bins), 2)
        rows = {r["key"]: r for r in summary["species"]}
        first = rows[str(self.taxa[0])]
        self.assertEqual((first["mean_length_mm"], first["min_length_mm"], first["max_length_mm"]),
                         (120.0, 120.0, 120.0))
        self.assertEqual(first["measured_count"], 1)
        self.assertEqual(first["doubtful_count"], 1)
        second = rows[str(self.taxa[1])]
        self.assertIsNone(second["mean_length_mm"])
        self.assertEqual(second["doubtful_count"], 1)
        self.assertEqual(second["count"], 1)

    def test_comprises_sur_demande(self):
        summary = self._summary()
        alt = summary["with_doubtful"]
        self.assertEqual(alt["median_length_mm"], 150.0)
        bins = alt["histogram"]["bins"]
        self.assertEqual(sum(b["count"] for b in bins), 4)
        self.assertEqual(sum(b["doubtful"] for b in bins), 2)
        self.assertGreater(bins[-1]["end"], LEGACY_MM)
        self.assertEqual(alt["species"][str(self.taxa[0])]["mean_length_mm"], 150.0)

    def test_ligne_marquee_avec_sa_raison(self):
        fish = {f["ann_id"]: f for f in self._summary()["fish"]}
        legacy, kept, ok = fish[self.legacy], fish[self.kept], fish[self.ok]
        self.assertTrue(legacy["length_doubtful"])
        self.assertFalse(legacy["length_doubt_confirmed"])
        self.assertIn("plage plausible", legacy["length_doubt_text"])
        self.assertTrue(kept["length_doubtful"])
        self.assertTrue(kept["length_doubt_confirmed"])
        self.assertIn("Hélène Rakoto", kept["length_doubt_text"])
        self.assertFalse(ok["length_doubtful"])
        self.assertEqual(ok["length_doubt_text"], "")
        # La longueur elle-même n'est jamais réécrite.
        self.assertEqual(legacy["length_mm"], LEGACY_MM)

    def test_session_vide_porte_les_cles(self):
        empty = ss.empty_summary("x")
        self.assertEqual(empty["doubtful_length_count"], 0)
        self.assertIsNone(empty["with_doubtful"]["median_length_mm"])


if __name__ == "__main__":
    unittest.main()
