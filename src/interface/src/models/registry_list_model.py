from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt

from src.util import storage_config as _fish_vision_on_path  # noqa: F401 - rend `src.annodb` importable

from src.annodb.event_types import icon_from  # noqa: E402
from src.annodb.session_summary import registration_numbers  # noqa: E402


class RegistryListModel(QAbstractListModel):
    FrameRole = Qt.UserRole + 1
    FamilyRole = Qt.UserRole + 2
    GenusRole = Qt.UserRole + 3
    SpeciesRole = Qt.UserRole + 4
    MeasurementRole = Qt.UserRole + 5
    AnnIdRole = Qt.UserRole + 6
    TrackIdRole = Qt.UserRole + 7
    ConfidenceRole = Qt.UserRole + 8
    MediaIdRole = Qt.UserRole + 9
    MediaNameRole = Qt.UserRole + 10
    # Comportements ponctuels posés sur l'observation : le registre affichait
    # le taxon et la longueur, jamais l'événement, alors qu'il est enregistré
    # sur la même ligne en base.
    BehaviorSymbolsRole = Qt.UserRole + 11
    BehaviorLabelsRole = Qt.UserRole + 12
    BehaviorColorRole = Qt.UserRole + 13

    EventSummaryRole = Qt.UserRole + 14
    # Colonne « Événements » du tiroir : un logo par type (symbole et couleur
    # du catalogue), avec son nombre. Même compte que `eventSummary`.
    EventBadgesRole = Qt.UserRole + 15
    # Longueur douteuse jamais confirmée (relue à l'affichage, voir
    # measure_service.stored_measurement_doubt) : la colonne Longueur prend
    # la couleur d'alerte ; la note dit pourquoi, ou garde la trace d'un
    # doute confirmé.
    LengthDoubtfulRole = Qt.UserRole + 16
    LengthNoteRole = Qt.UserRole + 17
    # Numéro du poisson : son rang d'enregistrement dans la liste (1 pour le
    # premier enregistré), quel que soit l'ordre d'affichage. Recette finale
    # du 29/11/2026 : le registre numérotait les lignes, le plus récent en
    # tête, et le poisson 1 devenait le n° 3 à chaque ajout.
    FishNumberRole = Qt.UserRole + 18
    # Colonne « Événements » du registre de Mesure (lot U) : trois types au
    # plus, instants puis suivis, puis « +n » ; rien n'y est jamais coupé.
    EventChipsRole = Qt.UserRole + 19
    # « Prise 1 · 00:30 » : la prise et l'instant, comme au bilan ; lu pour
    # un poisson d'une autre prise que celle ouverte ("" hors session).
    TakeTimeRole = Qt.UserRole + 20
    EVENT_CHIPS_SHOWN = 3
    INTERVAL_SCOPE = "interval"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []
        # Doute relu de chaque ligne, calculé une fois par ligne reçue.
        self._doubts: list[dict | None] = []
        # ann_id -> numéro d'enregistrement (voir FishNumberRole).
        self._numbers: dict[str, int] = {}

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._rows)

    @staticmethod
    def _rank_text(row: dict, key: str) -> str:
        """« NA » sur une ligne validee, « - » tant qu'elle ne l'est pas.

        Le rang vide d'une observation validee est un choix de l'observateur
        (non identifiable a ce niveau), pas un champ oublie.
        """
        value = (row.get(key) or "").strip()
        if value:
            return value
        if row.get(f"{key}_is_na") is True:
            return "NA"
        if row.get("identification_status") == "unidentifiable":
            return "NA"
        return "-"

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self._rows):
            return None
        row = self._rows[index.row()]
        if role == self.FrameRole:
            # Index absolu du fichier source quand il est calculable : c'est la
            # convention affichee partout ailleurs (statut, lecteur, export).
            abs_frame = row.get("frame_index_abs")
            if abs_frame is not None:
                return abs_frame
            return row.get("frame_index", 0)
        if role == self.FamilyRole:
            return self._rank_text(row, "family")
        if role == self.GenusRole:
            return self._rank_text(row, "genus")
        if role == self.SpeciesRole:
            return self._rank_text(row, "species")
        if role == self.MeasurementRole:
            mm = row.get("measurement_mm")
            return float(mm) if mm is not None else 0.0
        if role == self.AnnIdRole:
            return row.get("ann_id", "")
        if role == self.TrackIdRole:
            tid = row.get("track_id")
            return str(tid) if tid is not None else ""
        if role == self.ConfidenceRole:
            c = row.get("confidence")
            return float(c) if c is not None else 0.0
        if role == self.MediaIdRole:
            return row.get("media_id", "") or ""
        if role == self.MediaNameRole:
            return row.get("media_name", "") or ""
        if role == self.EventSummaryRole:
            return self._event_summary(row)
        if role == self.EventBadgesRole:
            return self._event_badges(row)
        if role == self.LengthDoubtfulRole:
            # Lot S : un seul état par mesure. Gardée ou non, une longueur
            # douteuse reste en couleur d'alerte, comme sur la fiche et le Bilan.
            doubt = self.length_doubt(index.row())
            return bool(doubt.get("doubtful") or doubt.get("confirmed"))
        if role == self.LengthNoteRole:
            return str(self.length_doubt(index.row()).get("tooltip") or "")
        if role == self.FishNumberRole:
            return self.fish_number(index.row())
        if role == self.EventChipsRole:
            return self._event_chips(row)
        if role == self.TakeTimeRole:
            parts = (str(row.get("take_label") or ""), str(row.get("time_text") or ""))
            return " · ".join(part for part in parts if part)
        if role == self.BehaviorSymbolsRole:
            return "".join(self._behavior_symbols(row))
        if role == self.BehaviorLabelsRole:
            return " · ".join(
                str(flag.get("label") or flag.get("key") or "?")
                for flag in (row.get("behaviors") or [])
            )
        if role == self.BehaviorColorRole:
            # La couleur du premier flag suffit a teinter la colonne : le
            # detail rang par rang se lit sur la fiche de la ligne selectionnee.
            for flag in row.get("behaviors") or []:
                return str(flag.get("color") or "") or "#f59e0b"
            return ""
        return None

    def length_doubt(self, position: int) -> dict:
        """Doute relu de la longueur de la ligne `position` (vide sinon)."""
        if not 0 <= position < len(self._rows):
            return {}
        if self._doubts[position] is None:
            from src.backend.measure_service import stored_measurement_doubt

            row = self._rows[position]
            self._doubts[position] = stored_measurement_doubt(
                row.get("measurement_mm"), row.get("measurement_check"))
        return self._doubts[position] or {}

    @staticmethod
    def _event_summary(row: dict) -> str:
        # Compte unique (lot E1) : `event_tally` vient de la même lecture que
        # la fiche, la frise et le bilan (fish_events.count_events). Les
        # anciennes lignes sans ce champ gardent leur présentation.
        if row.get("event_tally") is not None:
            parts = [
                f"{event.get('label') or event.get('key') or 'Événement'} × {event['count']}"
                for event in row.get("event_tally") or []
            ]
            if row.get("track_id"):
                parts.append("Suivi × 1")
            return "\n".join(parts)
        # Les étiquettes de fiche restent distinctes des occurrences datées :
        # une étiquette Bouchée ne doit pas gonfler le compteur de la piste.
        parts = [
            f"{event.get('label') or event.get('key') or 'Événement'} × {event['count']}"
            for event in row.get("track_events") or []
        ]
        parts.extend(
            f"{flag.get('label') or flag.get('key') or 'Événement'} × 1 (fiche)"
            for flag in row.get("behaviors") or []
        )
        if row.get("track_id"):
            parts.append("Suivi × 1")
        return "\n".join(parts)

    @staticmethod
    def _event_badges(row: dict) -> list[dict]:
        """Un élément par type d'événement du poisson, dans l'ordre du compte.

        Chaque élément : `key, label, symbol, color, scope, count, frames`.
        Le suivi (piste liée) ferme la liste avec le symbole « suivi ».
        Lit la même source que `_event_summary` : les deux disent le même total.
        """
        badges: list[dict] = []

        def add(event: dict, count: int, *, sheet: bool = False) -> None:
            badges.append({
                "key": str(event.get("key") or ""),
                "label": str(event.get("label") or event.get("key") or "Événement"),
                "symbol": str(event.get("symbol") or "") or "●",
                "icon": icon_from(event),
                "color": str(event.get("color") or "") or "#f59e0b",
                "scope": str(event.get("scope") or "instant"),
                "count": int(count),
                "frames": int(event.get("frames") or 0),
                "sheet": sheet,
            })

        if row.get("event_tally") is not None:
            for event in row.get("event_tally") or []:
                add(event, event.get("count") or 0)
        else:
            for event in row.get("track_events") or []:
                add(event, event.get("count") or 0)
            for flag in row.get("behaviors") or []:
                add(flag, 1, sheet=True)
        if row.get("track_id"):
            badges.append({
                "key": "track", "label": "Suivi", "symbol": "suivi", "icon": "suivi",
                "color": "", "scope": "track", "count": 1, "frames": 0,
                "sheet": False,
            })
        return badges

    @classmethod
    def _event_chips(cls, row: dict) -> list[dict]:
        """Ce que la colonne « Événements » écrit : `kind, label, count, text`
        et la pastille du type (`icon, symbol, tint` : la même icône partout).

        `kind` vaut « instant », « suivi » ou « plus » (sans pastille).
        Ordre fixe : les instants, puis les suivis, chacun dans l'ordre du
        compte. Un trajet sans type n'est dit (« Trajet ») que tant que le
        poisson n'a aucun suivi typé : c'est alors sa seule trace. Au-delà de
        `EVENT_CHIPS_SHOWN` types, un dernier élément « +n » porte dans
        `detail` ce qu'il résume, pour l'infobulle de la ligne.
        """
        badges = cls._event_badges(row)
        typed = [b for b in badges if b["scope"] != "track"]
        follows = [b for b in typed if b["scope"] == cls.INTERVAL_SCOPE]
        def chip(kind: str, badge: dict) -> dict:
            return {"kind": kind, "label": badge["label"], "count": badge["count"],
                    "icon": badge["icon"], "symbol": badge["symbol"], "tint": badge["color"]}

        chips = [
            chip("instant", b) for b in typed if b["scope"] != cls.INTERVAL_SCOPE
        ] + [chip("suivi", b) for b in follows]
        if not follows and len(typed) < len(badges):
            # Le trajet nu : le repère de la piste liée, sans couleur de type.
            chips.append(chip("suivi", dict(badges[-1], label="Trajet", count=1)))
        for chip in chips:
            chip["text"] = f"{chip['label']} {chip['count']}"
            chip["detail"] = ""
        shown, hidden = chips[:cls.EVENT_CHIPS_SHOWN], chips[cls.EVENT_CHIPS_SHOWN:]
        if hidden:
            shown.append({
                "kind": "plus", "label": "", "count": len(hidden),
                "icon": "", "symbol": "", "tint": "",
                "text": f"+{len(hidden)}",
                "detail": " · ".join(chip["text"] for chip in hidden),
            })
        return shown

    @staticmethod
    def _behavior_symbols(row: dict) -> list[str]:
        return [
            str(flag.get("symbol") or "") or "●"
            for flag in (row.get("behaviors") or [])
        ]

    def roleNames(self):
        return {
            self.FrameRole: b"frameIndex",
            self.FamilyRole: b"family",
            self.GenusRole: b"genus",
            self.SpeciesRole: b"species",
            self.MeasurementRole: b"measurementMm",
            self.AnnIdRole: b"annId",
            self.TrackIdRole: b"trackId",
            self.ConfidenceRole: b"confidence",
            self.MediaIdRole: b"mediaId",
            self.MediaNameRole: b"mediaName",
            self.EventSummaryRole: b"eventSummary",
            self.EventBadgesRole: b"eventBadges",
            self.BehaviorSymbolsRole: b"behaviorSymbols",
            self.BehaviorLabelsRole: b"behaviorLabels",
            self.BehaviorColorRole: b"behaviorColor",
            self.LengthDoubtfulRole: b"lengthDoubtful",
            self.LengthNoteRole: b"lengthNote",
            self.FishNumberRole: b"fishNumber",
            self.EventChipsRole: b"eventChips",
            self.TakeTimeRole: b"takeTime",
        }

    def fish_number(self, position: int) -> int:
        if not 0 <= position < len(self._rows):
            return 0
        return self.number_of(self._rows[position].get("ann_id") or position)

    def number_of(self, ann_id) -> int:
        """Numéro du registre d'un poisson (0 : inconnu)."""
        return int(self._numbers.get(str(ann_id), 0))

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self._doubts = [None] * len(self._rows)
        self._numbers = registration_numbers(self._rows)
        self.endResetModel()

    def update_row_by_ann_id(self, ann_id: str, row: dict) -> bool:
        """Remplace une seule ligne et notifie uniquement ses delegates."""
        target = str(ann_id)
        for position, current in enumerate(self._rows):
            if str(current.get("ann_id") or "") != target:
                continue
            self._rows[position] = dict(row)
            self._doubts[position] = None
            index = self.index(position, 0)
            self.dataChanged.emit(index, index, list(self.roleNames()))
            return True
        return False

    def row_at(self, row: int) -> dict | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None
