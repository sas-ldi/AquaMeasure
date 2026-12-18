"""État d'identification : le bilan dit ce que dit l'export (29/11).

Session fictive : un poisson identifié à l'espèce, un à identifier (espèce
proposée par le modèle, jamais relue), un identifié au genre seulement, un
non identifiable (NA posé sur la fiche). Avant, les trois derniers tombaient
dans un seul groupe « Sans espèce validée ». Le bilan, la liste des sessions
et session.csv doivent donner les mêmes nombres, avec les mêmes mots.
"""

from __future__ import annotations

import csv
from collections import Counter

from annotations import session_fixture as fx
from annotations.helpers import TempDbCase

from src.annodb import session_summary as ss
from src.annodb import sessions as sessions_mod
from src.annodb.connection import init_db, session_scope
from src.annodb.export_session_tables import export_session_tables
from src.annodb.identification import (
    IDENTIFICATION_STATES,
    STATE_IDENTIFIED,
    STATE_TO_IDENTIFY,
    STATE_UNIDENTIFIABLE,
)
from src.annodb.models import CaptureSession, SpatialAnnotation, TaxonNode

GENUS_ID = "genus-epinephelus"
GENUS_NAME = "Epinephelus"


class BilanEtatIdentificationTest(TempDbCase):
    def setUp(self):
        super().setUp()
        init_db(self.db_path, seed=False)
        with session_scope(self.db_path) as db:
            project = fx.project(db)
            fx.event_types(db)
            (species_id,) = fx.species(db, 1)
            db.add(TaxonNode(id=GENUS_ID, rank="genus", scientific_name=GENUS_NAME))
            db.flush()
            self.session_id, pairs = fx.session_with_takes(
                db, project, self.tmp_path, name="Quatre poissons", takes=1, videos=False,
            )
            left = pairs[0]["left"]
            self.species_id = species_id
            self.identified = fx.fish(db, left, 2, taxon_id=species_id, length=120.0)
            # Espèce proposée par le modèle, jamais relue : à identifier.
            self.proposed = fx.fish(db, left, 4, taxon_id=species_id, length=130.0, identified=False)
            self.genus = fx.fish(db, left, 6, taxon_id=GENUS_ID, length=140.0)
            self.na = fx.fish(db, left, 8, taxon_id=None, length=None, identified=False)
            row = db.get(SpatialAnnotation, self.na)
            row.identification_status = "unidentifiable"
            row.species_is_na = True

    def _summary(self) -> dict:
        with session_scope(self.db_path) as db:
            return ss.session_summary(db, self.session_id)

    def _csv_states(self) -> Counter:
        output = self.tmp_path / "export"
        with session_scope(self.db_path) as db:
            capture = db.get(CaptureSession, self.session_id)
            preview = sessions_mod.session_as_dict(db, capture)
            media = [
                {**pair[role], "pair_number": pair["position"] + 1, "role": role}
                for pair in preview["pairs"] for role in ("left", "right")
            ]
            export_session_tables(db, capture, preview, media, output)
        with (output / "session.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.csv_rows = {row["annotation_id"]: row for row in rows}
        return Counter(row["identification_state"] for row in rows)

    def test_quatre_groupes_separes_avec_les_mots_de_l_export(self):
        summary = self._summary()
        by_key = {row["key"]: row for row in summary["species"]}
        self.assertEqual(
            sorted(by_key),
            sorted([self.species_id, GENUS_ID, STATE_TO_IDENTIFY, STATE_UNIDENTIFIABLE]),
            "quatre lignes : espèce, genre, à identifier, non identifiable",
        )
        self.assertEqual([row["count"] for row in summary["species"]], [1, 1, 1, 1])
        # Ordre : espèce, genre, à identifier, non identifiable.
        self.assertEqual(
            [row["key"] for row in summary["species"]],
            [self.species_id, GENUS_ID, STATE_TO_IDENTIFY, STATE_UNIDENTIFIABLE],
        )
        genus = by_key[GENUS_ID]
        self.assertEqual(genus["identification_state"], STATE_IDENTIFIED)
        self.assertEqual((genus["rank"], genus["rank_note"]), ("genus", ss.RANK_NOTES["genus"]))
        self.assertEqual(genus["scientific_name"], GENUS_NAME, "clé de couleur : le nom latin du genre")
        self.assertFalse(genus["validated"], "un genre n'est pas une espèce validée")
        self.assertTrue(genus["identified"])
        self.assertEqual(by_key[STATE_TO_IDENTIFY]["label"], ss.UNIDENTIFIED_LABEL)
        self.assertEqual(by_key[STATE_UNIDENTIFIABLE]["label"], ss.UNIDENTIFIABLE_LABEL)
        self.assertTrue(by_key[STATE_UNIDENTIFIABLE]["unidentifiable"])
        self.assertFalse(by_key[STATE_TO_IDENTIFY]["unidentifiable"])
        self.assertEqual(summary["species_count"], 1, "la tuile « espèces » ne compte que l'espèce")
        fish = {row["ann_id"]: row for row in summary["fish"]}
        self.assertEqual(fish[self.proposed]["identification_state"], STATE_TO_IDENTIFY)
        self.assertEqual(fish[self.proposed]["taxon_id"], "", "une proposition non relue n'est pas retenue")
        self.assertEqual(fish[self.genus]["species_key"], GENUS_ID)
        self.assertEqual(fish[self.na]["species_label"], ss.UNIDENTIFIABLE_LABEL)

    def test_bilan_liste_et_csv_disent_les_memes_nombres(self):
        summary = self._summary()
        groups = {group["state"]: group for group in summary["identification"]}
        self.assertEqual([g["state"] for g in summary["identification"]], list(IDENTIFICATION_STATES))
        bilan = Counter({state: groups[state]["count"] for state in IDENTIFICATION_STATES})
        self.assertEqual(bilan, Counter({STATE_IDENTIFIED: 2, STATE_TO_IDENTIFY: 1, STATE_UNIDENTIFIABLE: 1}))
        self.assertEqual(groups[STATE_IDENTIFIED]["genus_count"], 1)
        self.assertEqual(groups[STATE_IDENTIFIED]["species_count"], 1)
        self.assertEqual(
            groups[STATE_IDENTIFIED]["above_species"],
            [{"rank": "genus", "note": ss.RANK_NOTES["genus"], "count": 1}],
        )
        # session.csv : la même règle, le même mot, le même nombre.
        self.assertEqual(self._csv_states(), bilan)
        fish = {row["ann_id"]: row for row in summary["fish"]}
        for ann_id, row in self.csv_rows.items():
            self.assertEqual(row["identification_state"], fish[ann_id]["identification_state"], ann_id)
        self.assertEqual(self.csv_rows[self.genus]["genus"], GENUS_NAME)
        self.assertEqual(self.csv_rows[self.genus]["species"], "", "genre seul : espèce vide à l'export")
        # La ligne du bilan, avec ces mots-là.
        text = summary["identification_text"]
        self.assertEqual(
            text.replace(ss.NBSP, " "),
            "2 identifiés, dont 1 au genre seulement · 1 à identifier · 1 non identifiable",
        )
        # « 1 à identifier » ne se coupe jamais en fin de ligne.
        self.assertIn(f"1{ss.NBSP}à{ss.NBSP}identifier", text)
        # Liste des sessions (et résumé de Données) : mêmes poissons, mêmes espèces.
        with session_scope(self.db_path) as db:
            card = sessions_mod.session_as_dict(db, db.get(CaptureSession, self.session_id))
        self.assertEqual(card["observation_count"], summary["fish_count"])
        self.assertEqual(
            [(r["taxon_id"], r["count"]) for r in card["species_summary"]],
            [(r["taxon_id"], r["count"]) for r in summary["species"] if r["validated"]],
        )

    def test_famille_seulement_dite_avec_le_mot_de_sa_ligne(self):
        groups = ss.identification_groups(
            Counter({STATE_IDENTIFIED: 3}), Counter({"species": 1, "genus": 1, "family": 1}),
        )
        self.assertEqual(
            ss.identification_text(groups).replace(ss.NBSP, " "),
            "3 identifiés, dont 1 au genre seulement et 1 à la famille seulement",
        )
        self.assertEqual(ss.rank_note("family"), ss.RANK_NOTES["family"])

    def test_session_vide_sans_ligne_d_identification(self):
        summary = ss.empty_summary("vide")
        self.assertEqual(summary["identification_text"], "")
        self.assertEqual([g["count"] for g in summary["identification"]], [0, 0, 0])


if __name__ == "__main__":
    import unittest

    unittest.main()
