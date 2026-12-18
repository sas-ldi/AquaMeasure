"""Juge final du 07/12/2026 : « 209.5 » dans le registre de Données, la bulle
« 164.9 mm » en Mesure. À l'écran, la virgule partout (les CSV gardent le
point) ; le registre de Données est en police de l'interface, pas en chasse
fixe.

Lancement : python -m unittest tests.test_virgule_a_l_ecran
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from src.util.wording import decimal  # noqa: E402

# Une longueur écrite avec le point dans un texte destiné à l'écran.
DOTTED_MM = re.compile(r":\.\df\}\s*mm")


class VirguleALEcranTest(unittest.TestCase):
    def test_longueurs_des_messages_a_la_virgule(self):
        offenders = []
        for path in sorted((APP_ROOT / "src" / "controllers").glob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                # Le journal (console) garde son format technique.
                if DOTTED_MM.search(line) and "_logs.append" not in line:
                    offenders.append(f"{path.name}:{number}: {line.strip()}")
        self.assertEqual(offenders, [])
        self.assertEqual(decimal(164.9, 1), "164,9")

    def test_registre_de_donnees_virgule_et_police_normale(self):
        # Lot S : le second registre (Données) est retiré ; celui de Mesure,
        # le seul, garde la virgule.
        self.assertFalse((APP_ROOT / "qml" / "pages" / "data" / "DataRegistryTab.qml").exists())
        self.assertFalse((APP_ROOT / "qml" / "components" / "DataTableRow.qml").exists())
        tab = (APP_ROOT / "qml" / "components" / "CompactRegistryPanel.qml").read_text(encoding="utf-8")
        self.assertNotIn("measurementMm.toFixed", tab)
        self.assertIn('toLocaleString(Qt.locale("fr_FR"), "f", 1)', tab)


if __name__ == "__main__":
    unittest.main()
