"""Données : le bilan et le total disent la base (recette du 29/11/2026).

Faits : une bouchée et un broutage posés sur la fiche d'un poisson ; le bilan
de l'onglet Données affichait « Durées 0 · Points isolés 0 » (anciens champs :
broutages sur piste, drapeaux du registre). Et « N en base » valait 0 sur la
page Sessions tant que Mesure n'avait pas relu son registre.

Règles : le bilan lit LA fonction de comptage (`fish_events.count_events`),
la même que la fiche, la frise et le registre, sur toutes les prises de la
session ; le total se compte dès l'ouverture de la session.
"""

from __future__ import annotations

import unittest

from interface.test_lot_fc_empreintes import FingerprintBase  # noqa: E402


class BilanEtTotalTest(FingerprintBase):
    def setUp(self):
        super().setUp()
        import fish_annotate as fa

        self.sid, _pairs = self._two_takes()
        box = {"x1": 4.0, "y1": 4.0, "x2": 24.0, "y2": 20.0}
        self.fish1 = fa.add_observation(self.videos["L1"], 5, box, source="manual",
                                        frame_ref="absolute", measurement_mm=92.0)["ann_id"]
        self.fish2 = fa.add_observation(self.videos["L2"], 12, box, source="manual",
                                        frame_ref="absolute", measurement_mm=55.0)["ann_id"]
        self.data = self.ctrl.data()
        self.data._db_ok = True

    def _events(self):
        from src.annodb.connection import session_scope
        from src.annodb.fish_events import add_fish_event

        with session_scope() as db:
            # Prise 1 : une bouchée et un broutage sur la fiche, sans piste.
            add_fish_event(db, annotation_id=self.fish1, event_type="bite", frame_start=5)
            add_fish_event(db, annotation_id=self.fish1, event_type="grazing",
                           frame_start=5, frame_end=65)
            # Prise 2 : une bouchée.
            add_fish_event(db, annotation_id=self.fish2, event_type="bite", frame_start=12)

    def test_bilan_compte_durees_et_instants_de_toute_la_session(self):
        import fish_annotate as fa

        self._events()
        data = self.data
        data._apply_session_row(fa.get_session(self.sid))
        data._media_id = fa.resolve_media_id(self.videos["L1"], create=False)
        data._refresh_session_stats(wait=True)

        self.assertEqual(data.sessionIntervalCount, 1, "le broutage posé sur la fiche")
        self.assertEqual(data.sessionInstantCount, 2, "les deux bouchées, prise 2 comprise")
        self.assertEqual(data.sessionEventTotal, 3)
        self.assertIn("2 bouchées", data.sessionEventsLine)
        self.assertIn("1 broutage", data.sessionEventsLine)

    def test_bilan_affiche_par_l_onglet_donnees(self):
        """Lot S : le second registre de Données est retiré, le bilan vit dans
        Sessions. Aucun écran ne relit les anciens champs."""
        from pathlib import Path

        root = Path(__file__).resolve().parents[2] / "src" / "interface" / "qml"
        self.assertFalse((root / "pages" / "data" / "DataRegistryTab.qml").exists())
        for path in root.rglob("*.qml"):
            qml = path.read_text(encoding="utf-8")
            self.assertNotIn("Data.sessionGrazingCount", qml, path.name)
            self.assertNotIn("Data.sessionFlagCount", qml, path.name)

    def test_max_vus_ensemble_une_seule_source_et_tiret_sans_comptage(self):
        """Juge final du 07/12/2026 : « Max. vus ensemble - » à gauche et
        « Max. vus ensemble 0 » à droite du même écran. Les deux cartes de
        Données lisent `Sessions.selectedMaxN` (toute la session), qui vaut
        -1 tant qu'aucune image n'est validée, affiché « - »."""
        import fish_annotate as fa
        import fish_db_stats as fdb
        from pathlib import Path

        sessions = self.ctrl.sessions()
        self._select(self.sid)
        self.assertEqual(sessions.selectedMaxN, -1, "rien de compté : -1, pas 0")
        # Un comptage validé sur la prise 2 vaut pour la session.
        media2 = fa.resolve_media_id(self.videos["L2"], create=False)
        fdb.validate_frame_abundance(media2, 12, 5, ai_count=4)
        self._select(self.sid)
        self.assertEqual(sessions.selectedMaxN, 5)
        # Lot S : Données est l'écran d'export, sans bilan. Plus aucune carte
        # n'y montre ce nombre, donc plus de « - » d'un côté et « 0 » de l'autre.
        root = Path(__file__).resolve().parents[2] / "src" / "interface" / "qml" / "pages"
        for path in list((root / "data").glob("*.qml")) + [root / "DataPage.qml"]:
            qml = path.read_text(encoding="utf-8")
            self.assertNotIn("Data.sessionMaxVisibleFish", qml, f"{path.name} : une seule source")
            self.assertNotIn("selectedMaxN", qml, path.name)

    def test_total_en_base_des_l_ouverture_de_la_session(self):
        import fish_annotate as fa

        data = self.data
        data._registry_total = 0
        # Page Sessions : la session s'ouvre, Mesure n'a rien relu.
        data._apply_session_row(fa.get_session(self.sid))
        self.assertEqual(data.registryTotalCount, 2)


    def test_total_illisible_au_demarrage_n_affiche_pas_zero(self):
        """Relance (recette du 30/11 : « lu 0, avant 3ʺ) : une base occupée au
        moment de compter ne pose pas un 0 en silence ; la lecture se refait."""
        import time
        from unittest.mock import patch

        import fish_annotate as fa
        from src.controllers import data_controller as dc

        data = self.data
        data._registry_total = 0          # application qui démarre
        answers = [RuntimeError("database is locked"), 2]

        def count(*_args, **_kwargs):
            # Le total se lit sur toute la base (`project=None`, relecture du
            # lot H) : la fausse lecture accepte l'argument, sans rien changer
            # à ce qui est vérifié.
            value = answers.pop(0)
            if isinstance(value, Exception):
                raise value
            return value

        with patch.object(fa, "count_observations", side_effect=count):
            data._apply_session_row(fa.get_session(self.sid))
            end = time.monotonic() + dc.REGISTRY_TOTAL_RETRY_MS / 1000.0 + 3.0
            while time.monotonic() < end and data.registryTotalCount != 2:
                self.app.processEvents()
                time.sleep(0.05)
        self.assertEqual(data.registryTotalCount, 2, "la lecture ratée a été refaite")


if __name__ == "__main__":
    unittest.main()
