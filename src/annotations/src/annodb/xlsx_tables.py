"""Classeur Excel des tableaux CSV d'une session, sans dépendance.

Les CSV restent la référence lue par R et par les autres outils (séparateur
virgule, UTF-8) : Excel en français les ouvre mal au double-clic (tout dans
une colonne). Le classeur porte les mêmes tables, une feuille par fichier,
la ligne de titres figée. Écrit avec la bibliothèque standard : un classeur
`.xlsx` est une archive ZIP de fichiers XML (aucun `openpyxl` à installer
ni à embarquer dans l'installateur).
"""

from __future__ import annotations

import csv
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

WORKBOOK_NAME = "tableaux.xlsx"
# Limites d'Excel : nom de feuille, caractères par cellule, lignes par feuille.
SHEET_NAME_MAX = 31
CELL_TEXT_MAX = 32767
SHEET_ROWS_MAX = 1048576
# Largeur des colonnes, en caractères : celle du contenu, entre ces bornes.
COLUMN_WIDTH_MIN = 8
COLUMN_WIDTH_MAX = 48
# Lignes lues pour estimer la largeur d'une colonne.
WIDTH_SAMPLE_ROWS = 200
# Un nombre garde 15 chiffres dans Excel : au-delà (identifiants), du texte.
_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,15})?(?:[eE][-+]?\d{1,3})?\Z")
_FORBIDDEN_IN_SHEET_NAME = re.compile(r"[\[\]:*?/\\]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
    "{sheets}</Types>"
)
_SHEET_TYPE = (
    '<Override PartName="/xl/worksheets/sheet{n}.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
)
_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="xl/workbook.xml"/></Relationships>'
)
# Deux styles : 0 = cellule, 1 = titre de colonne (gras).
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    "</styleSheet>"
)
HEADER_STYLE = 1


def _column_letters(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def sheet_name(stem: str, taken: set[str]) -> str:
    """Nom de feuille accepté par Excel, unique dans le classeur."""
    base = _FORBIDDEN_IN_SHEET_NAME.sub("_", stem).strip("'") or "table"
    name = base[:SHEET_NAME_MAX]
    number = 2
    while name.lower() in taken:
        suffix = f"_{number}"
        name = base[:SHEET_NAME_MAX - len(suffix)] + suffix
        number += 1
    taken.add(name.lower())
    return name


def _cell(ref: str, value: str, style: int) -> str:
    if value == "":
        return ""
    style_attr = f' s="{style}"' if style else ""
    if not style and _NUMBER.match(value):
        return f'<c r="{ref}"><v>{value}</v></c>'
    text = escape(_CONTROL.sub("", value)[:CELL_TEXT_MAX])
    return f'<c r="{ref}"{style_attr} t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _sheet_xml(rows: list[list[str]]) -> str:
    widths: list[int] = []
    for row in rows[:WIDTH_SAMPLE_ROWS]:
        for column, value in enumerate(row):
            if column >= len(widths):
                widths.append(COLUMN_WIDTH_MIN)
            widths[column] = max(widths[column], min(COLUMN_WIDTH_MAX, len(value) + 2))
    cols = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{width}" customWidth="1"/>' for i, width in enumerate(widths)
    )
    lines = []
    for number, row in enumerate(rows[:SHEET_ROWS_MAX], start=1):
        style = HEADER_STYLE if number == 1 else 0
        cells = "".join(_cell(f"{_column_letters(i)}{number}", value, style) for i, value in enumerate(row))
        lines.append(f'<row r="{number}">{cells}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>"
        + (f"<cols>{cols}</cols>" if cols else "")
        + f'<sheetData>{"".join(lines)}</sheetData></worksheet>'
    )


def write_workbook(folder: Path, csv_names: list[str], *, encoding: str = "utf-8-sig",
                   name: str = WORKBOOK_NAME) -> Path:
    """Écrit `folder/name` : une feuille par CSV de `csv_names`, dans cet ordre.

    Les CSV ne sont que lus. Renvoie le chemin du classeur.
    """
    folder = Path(folder)
    taken: set[str] = set()
    sheets: list[tuple[str, str]] = []
    for csv_name in csv_names:
        with (folder / csv_name).open(encoding=encoding, newline="") as handle:
            rows = [list(row) for row in csv.reader(handle)]
        sheets.append((sheet_name(Path(csv_name).stem, taken), _sheet_xml(rows)))
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
        + "".join(
            f'<sheet name="{escape(title, {chr(34): "&quot;"})}" sheetId="{n}" r:id="rId{n}"/>'
            for n, (title, _xml) in enumerate(sheets, start=1)
        )
        + "</sheets></workbook>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{n}.xml"/>'
            for n in range(1, len(sheets) + 1)
        )
        + f'<Relationship Id="rId{len(sheets) + 1}" '
          'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )
    path = folder / name
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES.format(
            sheets="".join(_SHEET_TYPE.format(n=n) for n in range(1, len(sheets) + 1))))
        archive.writestr("_rels/.rels", _ROOT_RELS)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/styles.xml", _STYLES)
        for n, (_title, xml) in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{n}.xml", xml)
    return path
