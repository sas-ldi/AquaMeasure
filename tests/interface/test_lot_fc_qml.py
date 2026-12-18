"""Lots F et C côté écran : bandeau des vidéos introuvables, « Relier… », appariement.

Thème réel, faux contexte `Sessions` (contrat de l'API). Le bandeau ambre
apparaît en tête de « Vidéos du site » quand des vidéos manquent, il porte le
geste qui répare tout d'un coup, chaque prise en défaut propose « Relier… »,
et la mire a le même bandeau. La fenêtre d'ajout dit comment les paires ont
été formées et montre une vidéo sans partenaire à sa place dans la série.
"""

from __future__ import annotations

import unittest

from PySide6.QtCore import QMetaObject, QObject, QPointF
from PySide6.QtTest import QTest

from interface.test_sessions_ui_qml import SessionsUiQmlTest, tree, visible_items

WARN = "#fbbf24"
ACCENT = "#2563eb"
FORBIDDEN_GLYPHS = "✓●▾⚠"


class MissingVideosBannerTest(SessionsUiQmlTest):
    def visible(self, window, name):
        return [o for o in tree(window) if o.objectName() == name and o.isVisible()]

    def inside(self, parent, name):
        return [o for o in tree_of(parent) if o.objectName() == name and o.isVisible()]

    def test_aucun_bandeau_quand_toutes_les_videos_sont_la(self):
        window = self.page()
        self.assertEqual(self.visible(window, "takesMissingBanner"), [])
        self.assertEqual(self.visible(window, "mireMissingBanner"), [])
        self.assertEqual(self.visible(window, "takeRelinkLink"), [])
        self.assertEqual(self.warnings, [])

    def test_bandeau_ambre_en_tete_des_videos_du_site(self):
        window = self.page()
        self.sessions.lose_videos("s-recif", ("p3", "p4"), sides=("left", "right"))
        QTest.qWait(450)
        banner = self.one(window, "takesMissingBanner")
        text = self.inside(banner, "missingBannerText")[0]
        self.assertEqual(
            text.property("text"),
            "4 vidéos introuvables : le disque a peut-être changé de lettre.",
        )
        self.assertEqual(text.property("color").name(), WARN)
        self.assertFalse(text.property("truncated"))
        # En tête du bloc : au-dessus de l'en-tête du tableau et des lignes.
        rows = self.visible(window, "takeRow")
        banner_bottom = banner.mapToScene(QPointF(0, banner.height())).y()
        self.assertLess(banner_bottom, min(r.mapToScene(QPointF(0, 0)).y() for r in rows))
        button = self.inside(banner, "relinkFolderButton")[0]
        self.assertEqual(button.property("text"), "Indiquer le dossier des vidéos")
        self.assertGreaterEqual(button.height(), 40)
        # Relier est l'étape suivante : le bandeau porte le seul bouton plein.
        self.assertEqual(button.property("color").name(), ACCENT)
        primaries = visible_items(window, lambda i: i.property("isPrimaryAction") is True)
        self.assertEqual(primaries, [], "le même geste n'apparaît pas deux fois")
        self.click(window, button)
        self.assertIn(("relinkFromFolder",), self.sessions.calls)
        self.assertEqual(self.warnings, [])

    def test_chaque_prise_en_defaut_propose_relier(self):
        window = self.page()
        self.sessions.lose_videos("s-recif", ("p2",), sides=("right",))
        QTest.qWait(450)
        links = self.visible(window, "takeRelinkLink")
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].property("text"), "Relier…")
        rows = self.visible(window, "takeRow")
        row = next(r for r in rows if r.isAncestorOf(links[0]))
        texts = [t.property("text") for t in tree_of(row)
                 if t.inherits("QQuickText") and t.isVisible()]
        self.assertIn("Prise 2", texts)
        self.assertIn("Vidéo introuvable", texts)
        # La vidéo introuvable est nommée : c'est la droite, pas la gauche.
        self.assertIn("RIGHT_Runcam6_0009.MP4", texts)
        # « Mesurer » ne s'offre pas sur une prise sans vidéo.
        self.assertEqual(
            [o for o in tree_of(row) if o.objectName() == "takeActionButton" and o.isVisible()], [],
        )
        self.click(window, links[0])
        self.assertIn(("relinkTake", "p2", ""), self.sessions.calls)
        self.assertEqual(
            self.inside(self.one(window, "takesMissingBanner"), "missingBannerText")[0].property("text"),
            "1 vidéo introuvable : le disque a peut-être changé de lettre.",
        )
        self.assertEqual(self.warnings, [])

    def test_meme_bandeau_pour_la_mire(self):
        window = self.page()
        self.sessions.lose_videos("s-recif", (), mire=2)
        QTest.qWait(450)
        banner = self.one(window, "mireMissingBanner")
        self.assertEqual(self.visible(window, "takesMissingBanner"), [])
        text = self.inside(banner, "missingBannerText")[0]
        self.assertIn("2 vidéos de la mire introuvables", text.property("text"))
        block = self.one(window, "calibrationBlock")
        self.assertTrue(block.isAncestorOf(banner))
        self.click(window, self.inside(banner, "relinkFolderButton")[0])
        self.assertIn(("relinkFromFolder",), self.sessions.calls)
        self.assertEqual(self.warnings, [])

    def test_recherche_en_cours_montre_l_avancement_et_bloque_le_bouton(self):
        window = self.page()
        self.sessions.lose_videos("s-recif", ("p3",))
        self.sessions.set_relink(True, 0.5, "Vérification de LEFT_Runcam6_0012.MP4 (2 sur 4)")
        QTest.qWait(450)
        banner = self.one(window, "takesMissingBanner")
        self.assertEqual(
            self.inside(banner, "missingBannerText")[0].property("text"),
            "Vérification de LEFT_Runcam6_0012.MP4 (2 sur 4)",
        )
        track = self.inside(banner, "relinkProgressTrack")[0]
        fill = track.childItems()[0]
        self.assertAlmostEqual(fill.width() / track.width(), 0.5, delta=0.05)
        button = self.inside(banner, "relinkFolderButton")[0]
        self.assertFalse(button.property("actionable"))
        self.click(window, button)
        self.assertNotIn(("relinkFromFolder",), self.sessions.calls)
        self.sessions.set_relink(False)
        QTest.qWait(300)
        self.assertEqual(self.inside(banner, "relinkProgressTrack"), [])
        self.assertTrue(self.inside(banner, "relinkFolderButton")[0].property("actionable"))
        self.assertEqual(self.warnings, [])

    def test_aucun_signe_absent_de_la_police_dans_les_textes(self):
        window = self.page()
        self.sessions.lose_videos("s-recif", ("p1", "p3"), mire=1)
        QTest.qWait(450)
        for item in tree(window):
            if item.inherits("QQuickText") and item.isVisible():
                text = str(item.property("text") or "")
                self.assertFalse(set(text) & set(FORBIDDEN_GLYPHS), text)
                self.assertNotIn("\u2014", text)


class AddTakesPairingNoteTest(SessionsUiQmlTest):
    def dialog(self, window):
        self.sessions.addTakesRequested.emit()
        QTest.qWait(300)
        dialog = window.findChild(QObject, "addTakesDialog")
        self.assertTrue(dialog.property("opened"))
        return dialog

    def test_la_fenetre_dit_comment_les_paires_sont_formees(self):
        window = self.page()
        dialog = self.dialog(window)
        note = [o for o in tree(window) if o.objectName() == "addTakesPairingNote"][0]
        self.assertIn("ordre des noms", note.property("text"))

        def by_time(left, right):
            # Le contrôleur a vu que la caméra gauche n'a pas filmé la 2e prise.
            text = "Paires formées d'après l'heure de début enregistrée dans les vidéos."
            base = {"pairing": "time", "pairingNote": text, "toCheck": False, "warning": ""}
            return [
                dict(base, position=5, complete=True, left=left[0], right=right[0],
                     leftName="G001.MP4", rightName="D001.MP4", durationText="10 min"),
                dict(base, position=-1, complete=False, missingSide="left", left="", right=right[1],
                     leftName="", rightName="D002.MP4", warning="Aucune vidéo gauche : restera de côté"),
                dict(base, position=6, complete=True, left=left[1], right=right[2],
                     leftName="G003.MP4", rightName="D003.MP4", durationText="10 min"),
            ]

        self.sessions.proposeTakePairs = by_time
        dialog.setProperty("leftPaths", ["D:/t/G001.MP4", "D:/t/G003.MP4"])
        dialog.setProperty("rightPaths", ["D:/t/D001.MP4", "D:/t/D002.MP4", "D:/t/D003.MP4"])
        QMetaObject.invokeMethod(dialog, "recompute")
        QTest.qWait(250)
        rows = visible_items(window, lambda i: i.objectName() in ("addTakesPairRow", "addTakesSoloRow"))
        rows.sort(key=lambda r: r.mapToScene(QPointF(0, 0)).y())
        self.assertEqual(
            [r.objectName() for r in rows],
            ["addTakesPairRow", "addTakesSoloRow", "addTakesPairRow"],
            "la vidéo seule est à sa place dans la série, pas en fin de liste",
        )
        self.assertIn("heure de début", note.property("text"))
        self.assertEqual(self.one(window, "addTakesConfirmButton").property("text"), "Importer 2 prises")
        self.assertEqual(self.warnings, [])


def tree_of(item):
    """Éléments visuels sous `item` (lui compris)."""
    out, stack = [], [item]
    while stack:
        current = stack.pop()
        out.append(current)
        stack.extend(current.childItems())
    return out


if __name__ == "__main__":
    unittest.main()
