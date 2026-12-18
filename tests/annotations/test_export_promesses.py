"""Chaque export de session contient ce qu'il promet, et le dit (recette du 29/11).

Sessions fictives qui rejouent les cas de la recette de bout en bout :
- événements posés sur la fiche, sans aucune piste : l'export de suivi passe ;
- un poisson validé et un poisson non identifié sur la même image : YOLO
  retire l'image, l'entraînement n'est jamais vide s'il reste une image
  utilisable, et le paquet dit ce qu'il a écarté et ce qui est vide ;
- poisson enregistré sans espèce : espèce vide, « à identifier », jamais « NA » ;
- nom de session accentué : le dossier garde ses accents.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import shutil
from pathlib import Path

from annotations import session_fixture as fx
from annotations.test_training_export import SCRIPT, TrainingExportCase, _result

from src.annodb import export_core
from src.annodb.connection import session_scope
from src.annodb.identification import (
    STATE_IDENTIFIED,
    STATE_TO_IDENTIFY,
    STATE_UNIDENTIFIABLE,
)
from src.annodb.models import (
    GENERIC_TAXON_ID,
    STATUS_UNIDENTIFIABLE,
    SpatialAnnotation,
    TaxonNode,
)

RECETTE_NAME = "Sortie d'Hélène - récif"


def _script():
    spec = importlib.util.spec_from_file_location("export_session_promesses", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PromesseCase(TrainingExportCase):
    def setUp(self):
        super().setUp()
        self.out = self.tmp_path / "exports"
        # Disque presque plein : chaque paquet repart avec le test.
        self.addCleanup(shutil.rmtree, self.out, True)

    def _recette_session(self, *, lone_validated: bool = True) -> tuple[str, list[dict], dict]:
        """Une prise : image 10 = poisson validé + poisson sans espèce ; image 40 = validé seul."""
        with session_scope(self.db_path) as db:
            sid, pairs = fx.session_with_takes(
                db, self.project, self.tmp_path / "videos", name=RECETTE_NAME, takes=1, frames=60,
            )
            left = pairs[0]["left"]
            ids = {
                "valide": fx.fish(db, left, 10, taxon_id=self.taxa[0], length=120.0,
                                  box=(10, 10, 50, 40)),
                "sans_espece": fx.fish(db, left, 10, taxon_id=None, length=90.0,
                                       box=(90, 60, 140, 100), identified=False),
            }
            if lone_validated:
                ids["seul"] = fx.fish(db, left, 40, taxon_id=self.taxa[1], length=110.0)
        return sid, pairs, ids


class SuiviSansPisteTest(PromesseCase):
    def test_evenements_de_fiche_sans_piste_rendent_le_suivi_exportable(self):
        from src.annodb.fish_events import add_fish_event

        sid, _pairs, ids = self._recette_session()
        with session_scope(self.db_path) as db:
            bouchee = add_fish_event(db, annotation_id=ids["valide"], event_type="bite",
                                     frame_start=10, author="test").id
            broutage = add_fish_event(db, annotation_id=ids["seul"], event_type="grazing",
                                      frame_start=40, frame_end=45, author="test").id
        process = self._run(self.out, [sid], "--format", "tracking")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertNotIn("Ni piste ni événement", process.stdout + process.stderr)
        result = _result(process.stdout)
        self.assertEqual(result["tracking_event_count"], 2)
        package = Path(result["output_path"])
        dataset = self._dataset(package, "tracking")
        payload = json.loads((dataset / "coco_vid.json").read_text(encoding="utf-8"))
        self.assertEqual({e["id"] for e in payload["events"]}, {bouchee, broutage})
        for event in payload["events"]:
            self.assertTrue((dataset / event["start_image_file_name"]).is_file(), event)
            # Sans piste aussi, chaque image d'événement a son sous-ensemble.
            self.assertTrue(event["start_image_file_name"].startswith(f"event_images/{event['split']}/"),
                            event)
        # Deux instants d'une seule prise ne remplissent pas trois
        # sous-ensembles : le paquet le dit, et dit pourquoi.
        self.assertTrue(result["incomplete"].startswith("Export incomplet : "), result["incomplete"])
        self.assertIn("vide", result["incomplete"])
        self.assertIn("Aucune piste", result["tracking_note"])
        self.assertIn("Trop peu d'images", result["split_warning"])
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        self.assertIn("Aucune piste dans ces vidéos", readme)
        self.assertIn(result["incomplete"], readme)
        self.assertNotIn("sans découpage", readme)
        self.assertNotIn("—", readme)

    def test_sans_aucun_evenement_ni_piste_le_refus_reste(self):
        sid, _pairs, _ids = self._recette_session()
        process = self._run(self.out, [sid], "--format", "tracking")
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("Ni piste ni événement", process.stdout + process.stderr)


class YoloJamaisVideEnSilenceTest(PromesseCase):
    def _yolo_counts(self, dataset: Path) -> dict:
        return {name: len(list((dataset / "yolo" / "images" / name).glob("*.jpg")))
                for name in ("train", "val", "test")}

    def test_poisson_valide_et_non_identifie_sur_la_meme_image(self):
        sid, _pairs, _ids = self._recette_session()
        process = self._run(self.out, [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result = _result(process.stdout)
        package = Path(result["output_path"])
        dataset = self._dataset(package, "coco")
        counts = self._yolo_counts(dataset)
        # L'image partagée est écartée (règle de prudence gardée)…
        self.assertEqual(sum(counts.values()), 1)
        self.assertEqual(result["yolo_excluded_images"], 1)
        # … mais l'entraînement garde l'image utilisable.
        self.assertEqual(counts["train"], 1, counts)
        self.assertEqual(result["yolo_split_images"]["train"], 1)
        # Ce qui est vide est dit, avec sa raison.
        self.assertTrue(result["incomplete"].startswith("Export incomplet"), result["incomplete"])
        self.assertIn("validation", result["incomplete"])
        self.assertIn("1 image écartée de YOLO : un poisson n'y est pas identifié",
                      result["yolo_excluded_text"])
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        for text in ("À savoir sur ce paquet", result["incomplete"], result["yolo_excluded_text"],
                     "Images écartées de YOLO dans ce paquet : 1", "faux négatif"):
            self.assertIn(text, readme)
        self.assertNotIn("—", readme)
        summary = json.loads((package / "session.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["incomplete"], result["incomplete"])
        # La règle NA tient toujours : rien d'ignoré en validation ni en test.
        splits = json.loads((dataset / "splits.json").read_text(encoding="utf-8"))
        for name in ("val", "test"):
            self.assertEqual(splits["composition"][name]["ignored_annotations"], 0)

    def test_seule_image_partagee_yolo_vide_et_dit(self):
        sid, _pairs, _ids = self._recette_session(lone_validated=False)
        process = self._run(self.out, [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result = _result(process.stdout)
        self.assertEqual(sum(result["yolo_split_images"].values()), 0)
        self.assertIn("entraînement", result["incomplete"])
        self.assertIn("en YOLO", result["incomplete"])
        self.assertTrue(result["yolo_excluded_text"])

    def test_assez_d_images_rien_d_incomplet(self):
        sid, _pairs = self._session("Trois prises", takes=3, frames_per_take=8)
        process = self._run(self.out, [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        result = _result(process.stdout)
        self.assertEqual(result["incomplete"], "")
        self.assertEqual(result["yolo_excluded_text"], "")
        readme = (Path(result["output_path"]) / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        self.assertNotIn("À savoir sur ce paquet", readme)

    def test_le_decoupage_ne_laisse_jamais_l_entrainement_sans_image_utilisable(self):
        frames = [export_core.ExportFrame(media_id="m", frame_index=i, media_type="video")
                  for i in range(2)]
        groups = {f.key: f"g{i}" for i, f in enumerate(frames)}
        for fill in (True, False):
            with self.subTest(fill_empty=fill):
                plan = export_core.plan_splits(
                    frames, groups, split_by="block", seed=42, ratios=export_core.DEFAULT_RATIOS,
                    classes_of_group={"g1": {"a"}}, class_weight={"a": 1}, na_groups={"g0"},
                    fill_empty=fill,
                )
                self.assertEqual(plan.split_of_group["g0"], "train")
                self.assertEqual(plan.split_of_group["g1"], "train", plan.split_of_group)


class EspeceVideEtStatutTest(PromesseCase):
    def test_sans_espece_vide_et_a_identifier_na_choisi_non_identifiable(self):
        sid, _pairs, ids = self._recette_session()
        with session_scope(self.db_path) as db:
            if db.get(TaxonNode, GENERIC_TAXON_ID) is None:
                db.add(TaxonNode(id=GENERIC_TAXON_ID, rank="provisional", scientific_name="fish"))
                db.flush()
            left = db.get(SpatialAnnotation, ids["valide"]).media_id
            na = fx.fish(db, left, 50, taxon_id=GENERIC_TAXON_ID, length=70.0)
            row = db.get(SpatialAnnotation, na)
            row.identification_status = STATUS_UNIDENTIFIABLE
            row.family_is_na = row.genus_is_na = row.species_is_na = True
            ids["na"] = na
        process = self._run(self.out, [sid], "--format", "csv")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        package = Path(_result(process.stdout)["output_path"])
        with (package / "session.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = {row["annotation_id"]: row for row in csv.DictReader(handle)}
        expected = {
            "valide": STATE_IDENTIFIED, "seul": STATE_IDENTIFIED,
            "sans_espece": STATE_TO_IDENTIFY, "na": STATE_UNIDENTIFIABLE,
        }
        for key, state in expected.items():
            with self.subTest(fiche=key):
                self.assertEqual(rows[ids[key]]["identification_state"], state)
        for key in ("sans_espece", "na"):
            for rank in ("family", "genus", "species", "common_name"):
                self.assertEqual(rows[ids[key]][rank], "", (key, rank))
        self.assertEqual(rows[ids["valide"]]["species"], "Pisces exemplum00")
        self.assertEqual(rows[ids["na"]]["species_is_na"], "1")
        all_cells = [cell for row in rows.values() for cell in row.values()]
        self.assertNotIn("NA", all_cells)
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        for text in ("identification_state", "à identifier", "non identifiable", "read.csv",
                     "pandas.read_csv"):
            self.assertIn(text, readme)
        dictionary = (package / "dictionnaire.csv").read_text(encoding="utf-8-sig")
        self.assertIn("identification_state", dictionary)

    def test_chronologie_espece_vide_et_statut(self):
        from src.annodb.models import MediaAsset
        from src.annodb.session_stats import TIMELINE_CSV_FIELDS, iter_session_timeline_rows

        _sid, pairs, ids = self._recette_session()
        with session_scope(self.db_path) as db:
            media = db.get(MediaAsset, pairs[0]["left"])
            rows = list(iter_session_timeline_rows(db, media))
        self.assertIn("identification_state", TIMELINE_CSV_FIELDS)
        states = sorted(row["identification_state"] for row in rows)
        self.assertEqual(states, sorted([STATE_IDENTIFIED, STATE_IDENTIFIED, STATE_TO_IDENTIFY]))
        unknown = [row for row in rows if row["identification_state"] == STATE_TO_IDENTIFY]
        self.assertEqual(unknown[0]["species"], "")
        self.assertNotIn("NA", [row["species"] for row in rows])

    def test_coco_dit_l_etat_lisible(self):
        sid, _pairs, ids = self._recette_session()
        process = self._run(self.out, [sid])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        dataset = self._dataset(Path(_result(process.stdout)["output_path"]), "coco")
        coco = json.loads((dataset / "instances_species.json").read_text(encoding="utf-8"))
        states = {ann["attributes"]["spatial_annotation_id"]: ann["attributes"]["identification_state"]
                  for ann in coco["annotations"]}
        self.assertEqual(states[ids["sans_espece"]], STATE_TO_IDENTIFY)
        self.assertEqual(states[ids["valide"]], STATE_IDENTIFIED)


class NomAccentueTest(PromesseCase):
    def test_dossier_garde_les_accents(self):
        sid, _pairs = self._session(RECETTE_NAME, takes=1, frames_per_take=2)
        for fmt in ("csv", "coco"):
            with self.subTest(format=fmt):
                process = self._run(self.out, [sid], "--format", fmt)
                self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
                package = Path(_result(process.stdout)["output_path"])
                self.assertTrue(package.is_dir())
                self.assertTrue(package.name.startswith(f"session_{RECETTE_NAME}_{fmt}_"), package.name)
                if fmt == "coco":
                    self.assertIn("Hélène", self._dataset(package, "coco").name)

    def test_seuls_les_caracteres_interdits_sont_remplaces(self):
        module = _script()
        self.assertEqual(module._safe_name(RECETTE_NAME), RECETTE_NAME)
        self.assertEqual(module._safe_name('a<b>c:d"e/f\\g|h?i*j'), "a_b_c_d_e_f_g_h_i_j")
        self.assertEqual(module._safe_name("récif. "), "récif")
        self.assertEqual(module._safe_name("CON"), "CON_")
        self.assertEqual(module._safe_name("  "), module.DEFAULT_NAME)
        self.assertEqual(module._dataset_token(RECETTE_NAME), "Sortie_d_Hélène_-_récif")
        self.assertTrue(export_core._SAFE_TOKEN.match(module._dataset_token(RECETTE_NAME)))
        for hostile in ("../x", "/x", "\\x", "_x"):
            self.assertIsNone(export_core._SAFE_TOKEN.match(hostile), hostile)


if __name__ == "__main__":
    import unittest

    unittest.main()
