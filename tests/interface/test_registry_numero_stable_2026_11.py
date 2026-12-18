"""Registre : un poisson garde son numéro (recette finale du 29/11/2026).

Capture `03d-registre` : la colonne N° numérotait les lignes, le plus récent
en tête ; à chaque ajout, le poisson 1 devenait le n° 2 puis le n° 3. Le
numéro est désormais le rang d'enregistrement du poisson (`created_at`) dans
la liste du registre, quel que soit l'ordre d'affichage.
"""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for path in (APP_ROOT, Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from src.models.registry_list_model import RegistryListModel  # noqa: E402
from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402


def _numbers(model: RegistryListModel) -> dict[str, int]:
    role = model.FishNumberRole
    return {model.row_at(i)["ann_id"]: model.data(model.index(i, 0), role)
            for i in range(model.rowCount())}


class NumeroDuModeleTest(unittest.TestCase):
    def test_le_numero_suit_l_enregistrement_pas_la_ligne(self):
        model = RegistryListModel()
        # Lecture du registre : le plus récent en tête.
        rows = [{"ann_id": "c", "created_at": "2026-11-29T10:03:00"},
                {"ann_id": "b", "created_at": "2026-11-29T10:02:00"},
                {"ann_id": "a", "created_at": "2026-11-29T10:01:00"}]
        model.set_rows(rows)
        self.assertEqual(_numbers(model), {"a": 1, "b": 2, "c": 3})
        model.set_rows([{"ann_id": "d", "created_at": "2026-11-29T10:04:00"}] + rows)
        self.assertEqual(_numbers(model), {"a": 1, "b": 2, "c": 3, "d": 4})
        # Un autre ordre d'affichage ne change aucun numéro.
        model.set_rows(list(reversed(rows)))
        self.assertEqual(_numbers(model), {"a": 1, "b": 2, "c": 3})

    def test_sans_date_l_ordre_de_lecture_inverse(self):
        model = RegistryListModel()
        model.set_rows([{"ann_id": "c"}, {"ann_id": "b"}, {"ann_id": "a"}])
        self.assertEqual(_numbers(model), {"a": 1, "b": 2, "c": 3})

    def test_une_ligne_relue_garde_son_numero(self):
        model = RegistryListModel()
        rows = [{"ann_id": "b", "created_at": "2026-11-29T10:02:00"},
                {"ann_id": "a", "created_at": "2026-11-29T10:01:00", "measurement_mm": 590.3}]
        model.set_rows(rows)
        model.update_row_by_ann_id("a", dict(rows[1], measurement_mm=554.1))
        self.assertEqual(_numbers(model), {"a": 1, "b": 2})


class NumeroDuRegistreReelTest(FingerprintBase):
    """Vraie base, vrai `Data.refreshRegistry` : trois poissons sur deux
    prises, puis un quatrième ; le premier reste le n° 1."""

    def _add(self, video: str, frame: int, mm: float) -> str:
        import fish_annotate as fa

        ann = fa.add_observation(
            self.videos[video], frame, {"x1": 10.0, "y1": 8.0, "x2": 40.0, "y2": 30.0},
            source="manual", frame_ref="absolute", measurement_mm=mm)["ann_id"]
        time.sleep(0.01)   # dates d'enregistrement distinctes
        return ann

    def test_ajouter_un_poisson_ne_renumerote_pas(self):
        import fish_annotate as fa

        fa.create_annotator("Mesureuse Test")
        self._two_takes()
        data = self.ctrl.data()
        data._db_ok = True
        first = self._add("L1", 5, 92926.3)
        second = self._add("L1", 6, 590.3)
        third = self._add("L2", 7, 554.1)
        data.refreshRegistry()
        self._pump()
        model = data._registry
        self.assertEqual(model.row_at(0)["ann_id"], third, "le plus récent reste en tête")
        self.assertEqual(_numbers(model), {first: 1, second: 2, third: 3})
        fourth = self._add("L1", 8, 400.0)
        data.refreshRegistry()
        self._pump()
        self.assertEqual(_numbers(data._registry), {first: 1, second: 2, third: 3, fourth: 4})


if __name__ == "__main__":
    unittest.main()
