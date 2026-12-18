"""Classeur Excel joint aux tableaux CSV d'une session (lot Y3).

Excel en français ouvre mal un CSV à virgules au double-clic : le paquet
porte aussi `tableaux.xlsx`, mêmes tables, une feuille par fichier. Les CSV,
lus par R et d'autres outils, ne changent pas d'un octet.
"""

import csv
import hashlib
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from annotations.test_session_export_workflow import SessionExportFixture, _json_result
from annotations.helpers import TempDbCase
from src.annodb import xlsx_tables
from src.annodb.export_session_tables import TABLES

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def read_workbook(path):
    """Feuilles du classeur : {nom: [[cellule, …], …]}, type de chaque cellule gardé."""
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        for part in names:
            if part.endswith((".xml", ".rels")):
                ElementTree.fromstring(archive.read(part))  # XML bien formé
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        rels = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {rel.get("Id"): rel.get("Target") for rel in rels}
        content_types = archive.read("[Content_Types].xml").decode("utf-8")
        sheets = {}
        for sheet in workbook.find("m:sheets", NS):
            target = targets[sheet.get(REL)]
            assert f"/xl/{target}" in content_types
            root = ElementTree.fromstring(archive.read(f"xl/{target}"))
            rows = []
            for row in root.find("m:sheetData", NS):
                cells = {}
                for cell in row:
                    column = re.match(r"[A-Z]+", cell.get("r")).group(0)
                    index = 0
                    for letter in column:
                        index = index * 26 + ord(letter) - 64
                    if cell.get("t") == "inlineStr":
                        value = ("text", "".join(t.text or "" for t in cell.iter(f"{{{NS['m']}}}t")))
                    else:
                        value = ("number", cell.find("m:v", NS).text)
                    cells[index - 1] = value
                rows.append(cells)
            sheets[sheet.get("name")] = {"rows": rows, "frozen": root.find(".//m:pane", NS) is not None}
        return sheets


class XlsxWriterTest(TempDbCase):
    def write(self, name, rows):
        with (self.tmp_path / name).open("w", encoding="utf-8-sig", newline="") as handle:
            csv.writer(handle).writerows(rows)

    def test_une_feuille_par_csv_nombres_et_textes_gardes(self):
        self.write("session.csv", [
            ["annotation_id", "species", "measurement_mm", "frame_index", "note"],
            ["a-1", "Naso unicornis", "231.5", "1200", "'=SOMME(A1)"],
            ["0012", "Élagatis <bipinnulata> & co", "", "-3", "ligne\ncoupée"],
            ["1234567890123456789", "x", "1e3", "007", "True"],
        ])
        self.write("resume_session.csv", [["site", "max_n_session"], ["Rose Garden", "4"]])
        before = {n: (self.tmp_path / n).read_bytes() for n in ("session.csv", "resume_session.csv")}
        path = xlsx_tables.write_workbook(self.tmp_path, ["session.csv", "resume_session.csv"])
        self.assertEqual(path.name, xlsx_tables.WORKBOOK_NAME)
        self.assertEqual(before, {n: (self.tmp_path / n).read_bytes() for n in before}, "les CSV ne sont que lus")
        sheets = read_workbook(path)
        self.assertEqual(list(sheets), ["session", "resume_session"], "une feuille par fichier, dans l'ordre")
        rows = sheets["session"]["rows"]
        self.assertTrue(sheets["session"]["frozen"], "la ligne de titres reste visible")
        self.assertEqual([rows[0][i] for i in range(5)],
                         [("text", t) for t in ("annotation_id", "species", "measurement_mm", "frame_index", "note")])
        self.assertEqual(rows[1][2], ("number", "231.5"))
        self.assertEqual(rows[1][3], ("number", "1200"))
        self.assertEqual(rows[1][4], ("text", "'=SOMME(A1)"), "jamais une formule")
        # Zéros de tête et identifiants longs : du texte, rien n'est arrondi.
        self.assertEqual(rows[2][0], ("text", "0012"))
        self.assertEqual(rows[3][0], ("text", "1234567890123456789"))
        self.assertEqual(rows[3][3], ("text", "007"))
        self.assertEqual(rows[2][1], ("text", "Élagatis <bipinnulata> & co"))
        self.assertNotIn(2, rows[2], "une cellule vide reste vide")
        self.assertEqual(rows[2][3], ("number", "-3"))
        self.assertEqual(rows[2][4], ("text", "ligne\ncoupée"))
        self.assertEqual(rows[3][2], ("number", "1e3"))
        self.assertEqual(rows[3][4], ("text", "True"))
        self.assertEqual(sheets["resume_session"]["rows"][1], {0: ("text", "Rose Garden"), 1: ("number", "4")})

    def test_noms_de_feuille_acceptes_par_excel(self):
        taken = set()
        long_name = "positions_des_pistes_de_la_session_complete"
        first = xlsx_tables.sheet_name(long_name, taken)
        second = xlsx_tables.sheet_name(long_name, taken)
        self.assertLessEqual(len(first), xlsx_tables.SHEET_NAME_MAX)
        self.assertLessEqual(len(second), xlsx_tables.SHEET_NAME_MAX)
        self.assertNotEqual(first.lower(), second.lower())
        self.assertEqual(xlsx_tables.sheet_name("a/b:c*d?e[f]", set()), "a_b_c_d_e_f_")

    def test_caracteres_interdits_en_xml_retires(self):
        self.write("t.csv", [["note"], ["avant\x01\x0bapres"]])
        sheets = read_workbook(xlsx_tables.write_workbook(self.tmp_path, ["t.csv"]))
        self.assertEqual(sheets["t"]["rows"][1][0], ("text", "avantapres"))


class ClasseurDansLePaquetTest(SessionExportFixture):
    def test_le_paquet_csv_porte_le_classeur_des_memes_tables(self):
        process = self._run(self.tmp_path / "exports-csv", "--format", "csv")
        self.assertEqual(process.returncode, 0, process.stderr + process.stdout)
        package = Path(_json_result(process.stdout)["output_path"])
        workbook = package / xlsx_tables.WORKBOOK_NAME
        self.assertTrue(workbook.is_file())
        sheets = read_workbook(workbook)
        tables = [*TABLES, "dictionnaire.csv"]
        self.assertEqual(list(sheets), [name[:-len(".csv")] for name in tables])
        for name in tables:
            with (package / name).open(encoding="utf-8-sig", newline="") as handle:
                expected = list(csv.reader(handle))
            got = sheets[name[:-len(".csv")]]["rows"]
            self.assertEqual(len(got), len(expected), name)
            for row, cells in zip(expected, got):
                self.assertEqual({i: v for i, v in enumerate(row) if v != ""},
                                 {i: value for i, (_kind, value) in cells.items()}, name)
        readme = (package / "LISEZ-MOI.txt").read_text(encoding="utf-8")
        self.assertIn(f"{xlsx_tables.WORKBOOK_NAME} : les mêmes tables en classeur Excel", readme)

    def test_le_classeur_ne_touche_pas_aux_csv(self):
        # Mêmes octets avant et après : le classeur est écrit à côté, les
        # CSV restent ceux que R et les autres outils lisent.
        process = self._run(self.tmp_path / "exports-csv", "--format", "csv")
        self.assertEqual(process.returncode, 0, process.stderr + process.stdout)
        package = Path(_json_result(process.stdout)["output_path"])
        names = [*TABLES, "dictionnaire.csv"]
        before = {n: hashlib.sha256((package / n).read_bytes()).hexdigest() for n in names}
        (package / xlsx_tables.WORKBOOK_NAME).unlink()
        xlsx_tables.write_workbook(package, names)
        self.assertEqual(before, {n: hashlib.sha256((package / n).read_bytes()).hexdigest() for n in names})
        first = (package / "session.csv").read_bytes()
        self.assertTrue(first.startswith(b"\xef\xbb\xbf"), "UTF-8 avec BOM, comme avant")
        self.assertIn(b",", first.splitlines()[0], "séparateur virgule, comme avant")
