"""Liste des sessions de terrain : lignes, recherche, filtres et tri.

`SessionRowsModel` porte les sessions lues en base (une ligne = une sortie).
`SessionFilterModel` est la liste que montre la page Sessions : la même,
réduite par la recherche et les filtres, puis triée. Tout se passe en
mémoire, sur des faits calculés une fois par chargement de la liste
(`row_facts`) : aucune requête en base à la frappe.

Contrat exposé au QML (`Sessions.list`)
=======================================
- rôles des lignes : ceux de `SessionRowsModel`, plus ``sourceIndex`` (rang
  de la session pour `Sessions.selectSession`) et ``group`` (« active »,
  « planned », « done ») pour les titres de groupe ;
- recherche : ``search`` (texte libre, sans casse ni accents, sur le nom, le
  lieu, l'opérateur, les notes et les noms des fichiers vidéo des prises) ;
- filtres, combinables : ``statuses`` (liste parmi « active », « planned »,
  « done »), `toggleStatus(status)`, ``missingOnly`` (une vidéo est
  introuvable), ``uncalibratedOnly``, ``toMeasureOnly`` (une prise reste à
  mesurer), ``site`` (un lieu de ``sites``), ``period`` (« », « week »,
  « month », « custom » avec ``dateFrom`` et ``dateTo`` en AAAA-MM-JJ) ;
- tri : ``sortKey`` (« date », « name », « site », « modified », « fish »,
  « progress »), ``descending`` ; `setSort(key)` choisit une clé et son sens
  habituel, `toggleDirection()` l'inverse ;
- ``count``, ``total``, ``counterText`` (« 12 sur 40 »), ``filterActive``,
  ``filtered`` (recherche ou filtre actif), ``grouped`` (titres « En cours »,
  « À venir », « Terminées » : tri par date sans filtre de statut) ;
- `clearSearch()`, `clearAll()` (recherche et filtres ; le tri reste).
- signal ``changed`` : une de ces valeurs, ou la liste, a changé.
"""

from __future__ import annotations

import unicodedata
from datetime import date, datetime, timedelta

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
    Slot,
)

GROUP_ACTIVE = "active"
GROUP_PLANNED = "planned"
GROUP_DONE = "done"
GROUPS = (GROUP_ACTIVE, GROUP_PLANNED, GROUP_DONE)
# Statuts en base rangés sous « Terminées ».
_DONE_STATUSES = frozenset({"done", "exported"})

PERIOD_ALL = ""
PERIOD_WEEK = "week"
PERIOD_MONTH = "month"
PERIOD_CUSTOM = "custom"
PERIODS = (PERIOD_ALL, PERIOD_WEEK, PERIOD_MONTH, PERIOD_CUSTOM)

SORT_DATE = "date"
SORT_NAME = "name"
SORT_SITE = "site"
SORT_MODIFIED = "modified"
SORT_FISH = "fish"
SORT_PROGRESS = "progress"
# Clé de tri : sens habituel (True = décroissant, le plus récent ou le plus
# grand en haut).
SORT_DEFAULT_DESCENDING = {
    SORT_DATE: True,
    SORT_NAME: False,
    SORT_SITE: False,
    SORT_MODIFIED: True,
    SORT_FISH: True,
    SORT_PROGRESS: True,
}
DATE_FORMAT = "%Y-%m-%d"


def fold(text) -> str:
    """Texte comparable : sans accents ni majuscules (« Récif » = « recif »)."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def parse_day(value) -> date | None:
    """Jour d'une date AAAA-MM-JJ (le reste de la chaîne est ignoré)."""
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, DATE_FORMAT).date()
    except ValueError:
        return None


def _sides(row: dict):
    """Vidéos d'une session : celles de ses prises, sinon l'ancienne paire."""
    pairs = row.get("pairs") or []
    if pairs:
        for pair in pairs:
            yield pair.get("left") or {}
            yield pair.get("right") or {}
    else:
        yield row.get("left") or {}
        yield row.get("right") or {}


def row_facts(row: dict) -> dict:
    """Ce que la recherche, les filtres et le tri lisent d'une session.

    Calculé une fois par chargement de la liste, jamais à la frappe.
    """
    pairs = row.get("pairs") or []
    sides = list(_sides(row))
    words = [row.get("name"), row.get("site"), row.get("operator"), row.get("notes")]
    words += [side.get("name") for side in sides]
    pair_count = int(row.get("pair_count", 0) or 0)
    measured = sum(1 for pair in pairs if int(pair.get("measurement_count", 0) or 0) > 0)
    status = str(row.get("status") or GROUP_PLANNED)
    group = GROUP_DONE if status in _DONE_STATUSES else (
        status if status in GROUPS else GROUP_PLANNED
    )
    calibrated = row.get("calibrated")
    if calibrated is None:
        calibrated = bool(row.get("calibration_sha256")) or any(
            pair.get("calibration_sha256") for pair in pairs
        )
    return {
        "haystack": fold(" ".join(str(word) for word in words if word)),
        "group": group,
        "missing": any(side.get("media_id") and not side.get("available") for side in sides),
        "calibrated": bool(calibrated),
        "to_measure": group != GROUP_DONE and pair_count > measured,
        "site": str(row.get("site") or "").strip(),
        "site_fold": fold(row.get("site")),
        "name_fold": fold(row.get("name")),
        "day": parse_day(row.get("session_date")),
        "modified": str(row.get("updated_at") or ""),
        "fish": int(row.get("observation_count", 0) or 0),
        "progress": (measured / pair_count) if pair_count else 0.0,
    }


class SessionRowsModel(QAbstractListModel):
    """Sessions de terrain - une ligne = une sortie avec plusieurs prises.

    À distinguer de `SessionsListModel`, qui liste des **médias** pour
    l'explorateur de la page Données.
    """

    SessionIdRole = Qt.UserRole + 1
    NameRole = Qt.UserRole + 2
    SiteRole = Qt.UserRole + 3
    SessionDateRole = Qt.UserRole + 4
    StatusRole = Qt.UserRole + 5
    StatusLabelRole = Qt.UserRole + 6
    ObservationCountRole = Qt.UserRole + 7
    MeasurementCountRole = Qt.UserRole + 8
    EventCountRole = Qt.UserRole + 9
    HasPairRole = Qt.UserRole + 10
    FilesReadyRole = Qt.UserRole + 11
    VideosLabelRole = Qt.UserRole + 12
    PairCountRole = Qt.UserRole + 13
    MediaCountRole = Qt.UserRole + 14
    MeasuredPairCountRole = Qt.UserRole + 15
    GroupRole = Qt.UserRole + 16

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []
        self._facts: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self._rows):
            return None
        row = self._rows[index.row()]
        if role == self.SessionIdRole:
            return row.get("session_id", "")
        if role == self.NameRole:
            return row.get("name") or "(sans nom)"
        if role == self.SiteRole:
            return row.get("site") or "-"
        if role == self.SessionDateRole:
            return (row.get("session_date") or "")[:10] or "-"
        if role == self.StatusRole:
            return row.get("status", "planned")
        if role == self.StatusLabelRole:
            return row.get("status_label", "")
        if role == self.ObservationCountRole:
            return int(row.get("observation_count", 0) or 0)
        if role == self.MeasurementCountRole:
            return int(row.get("measurement_count", 0) or 0)
        if role == self.EventCountRole:
            return int(row.get("event_count", 0) or 0)
        if role == self.HasPairRole:
            return bool(row.get("has_pair"))
        if role == self.FilesReadyRole:
            # Les fichiers sont-ils encore là ? Une session reste consultable
            # sans ses vidéos, mais on ne peut plus revoir les images.
            return bool(row.get("left_available")) and bool(row.get("right_available"))
        if role == self.VideosLabelRole:
            return self._videos_label(row)
        if role == self.PairCountRole:
            return int(row.get("pair_count", 0) or 0)
        if role == self.MediaCountRole:
            return int(row.get("media_count", 0) or 0)
        if role == self.MeasuredPairCountRole:
            # « 2/5 prises mesurées » : une prise compte dès sa première mesure.
            return sum(
                1 for pair in (row.get("pairs") or [])
                if int(pair.get("measurement_count", 0) or 0) > 0
            )
        if role == self.GroupRole:
            return self._facts[index.row()]["group"]
        return None

    def facts(self, row: int) -> dict | None:
        """Faits de recherche, de filtre et de tri de la ligne `row`."""
        if 0 <= row < len(self._facts):
            return self._facts[row]
        return None

    def sites(self) -> list[str]:
        """Lieux des sessions, sans doublon, dans l'ordre alphabétique."""
        seen: dict[str, str] = {}
        for facts in self._facts:
            if facts["site"]:
                seen.setdefault(facts["site_fold"], facts["site"])
        return [seen[key] for key in sorted(seen)]

    @staticmethod
    def _videos_label(row: dict) -> str:
        pair_count = int(row.get("pair_count", 0) or 0)
        if pair_count > 1:
            missing = sum(
                int(not bool(side.get("available")))
                for pair in (row.get("pairs") or [])
                for side in (pair.get("left") or {}, pair.get("right") or {})
                if side.get("media_id")
            )
            suffix = f" · {missing} fichier(s) manquant(s)" if missing else ""
            return f"{pair_count} paires vidéo{suffix}"
        left = (row.get("left") or {}).get("name", "")
        right = (row.get("right") or {}).get("name", "")
        if not left and not right:
            return "Aucune vidéo pour l'instant"
        if left and right:
            return f"{left}  ·  {right}"
        return left or right

    def roleNames(self):  # noqa: N802
        return {
            self.SessionIdRole: b"sessionId",
            self.NameRole: b"name",
            self.SiteRole: b"site",
            self.SessionDateRole: b"sessionDate",
            self.StatusRole: b"status",
            self.StatusLabelRole: b"statusLabel",
            self.ObservationCountRole: b"observationCount",
            self.MeasurementCountRole: b"measurementCount",
            self.EventCountRole: b"eventCount",
            self.HasPairRole: b"hasPair",
            self.FilesReadyRole: b"filesReady",
            self.VideosLabelRole: b"videosLabel",
            self.PairCountRole: b"pairCount",
            self.MediaCountRole: b"mediaCount",
            self.MeasuredPairCountRole: b"measuredPairCount",
            self.GroupRole: b"group",
        }

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self._facts = [row_facts(row) for row in self._rows]
        self.endResetModel()

    def row_at(self, row: int) -> dict | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def index_of(self, session_id: str) -> int:
        for i, row in enumerate(self._rows):
            if row.get("session_id") == session_id:
                return i
        return -1


class SessionFilterModel(QSortFilterProxyModel):
    """La liste montrée par la page Sessions : recherchée, filtrée, triée.

    Voir le contrat en tête de fichier. La sélection n'est jamais changée
    ici : une session masquée par un filtre reste la session ouverte.
    """

    changed = Signal()
    # Sessions cochées pour un export groupé (lot X).
    checkedChanged = Signal()

    SourceIndexRole = Qt.UserRole + 200
    CheckedRole = Qt.UserRole + 201

    def __init__(self, source: SessionRowsModel, parent=None):
        super().__init__(parent)
        self._search = ""
        self._needle = ""
        self._statuses: list[str] = []
        self._missing = False
        self._uncalibrated = False
        self._to_measure = False
        self._site = ""
        self._site_fold = ""
        self._period = PERIOD_ALL
        self._date_from = ""
        self._date_to = ""
        self._sort_key = SORT_DATE
        self._descending = SORT_DEFAULT_DESCENDING[SORT_DATE]
        # Jour de référence de « cette semaine » et « ce mois » (tests).
        self._today: date | None = None
        self._bounds: tuple[date | None, date | None] = (None, None)
        # Dernier ordre appliqué : (clé, sens, groupes).
        self._order: tuple = (self._sort_key, self._descending, True)
        self._checked: list[str] = []
        self.setSourceModel(source)
        self.setDynamicSortFilter(True)
        self.sort(0, Qt.AscendingOrder)
        source.modelReset.connect(self._on_source_reset)

    # ── modèle ───────────────────────────────────────────────────────────

    def roleNames(self):  # noqa: N802
        names = dict(super().roleNames())
        names[self.SourceIndexRole] = b"sourceIndex"
        names[self.CheckedRole] = b"checked"
        return names

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if role == self.SourceIndexRole:
            return self.mapToSource(index).row()
        if role == self.CheckedRole:
            row = self.sourceModel().row_at(self.mapToSource(index).row()) or {}
            return str(row.get("session_id") or "") in self._checked
        return super().data(index, role)

    # ── export groupé ────────────────────────────────────────────────────

    def _visible_ids(self) -> list[str]:
        out = []
        for row in range(self.rowCount()):
            data = self.sourceModel().row_at(self.mapToSource(self.index(row, 0)).row()) or {}
            if data.get("session_id"):
                out.append(str(data["session_id"]))
        return out

    @Slot(int, result=int)
    def viewRowOf(self, source_row: int) -> int:  # noqa: N802 - API QML
        """Rang affiché d'une session (rang de la liste complète), -1 si
        elle est masquée par la recherche ou un filtre."""
        source = self.sourceModel()
        if source is None or source_row < 0 or source_row >= source.rowCount():
            return -1
        return self.mapFromSource(source.index(int(source_row), 0)).row()

    @Slot(str)
    def toggleChecked(self, session_id: str) -> None:  # noqa: N802 - API QML
        session_id = str(session_id or "")
        if not session_id:
            return
        if session_id in self._checked:
            self._checked.remove(session_id)
        else:
            self._checked.append(session_id)
        if self.rowCount():
            self.dataChanged.emit(
                self.index(0, 0), self.index(self.rowCount() - 1, 0), [self.CheckedRole],
            )
        self.checkedChanged.emit()

    @Slot()
    def clearChecked(self) -> None:  # noqa: N802 - API QML
        if self._checked:
            self._checked = []
            if self.rowCount():
                self.dataChanged.emit(
                    self.index(0, 0), self.index(self.rowCount() - 1, 0), [self.CheckedRole],
                )
            self.checkedChanged.emit()

    @Property("QVariantList", notify=checkedChanged)
    def checkedIds(self):  # noqa: N802 - API QML
        known = set(self._visible_ids()) | {
            str((self.sourceModel().row_at(r) or {}).get("session_id") or "")
            for r in range(self.sourceModel().rowCount())
        }
        return [sid for sid in self._checked if sid in known]

    @Property("QVariantList", notify=checkedChanged)
    def exportIds(self):  # noqa: N802 - API QML
        """Sessions de « Exporter ces sessions » : les cochées, sinon celles du filtre."""
        checked = self.checkedIds
        if checked:
            return checked
        return self._visible_ids() if self.filtered else []

    @Property(str, notify=checkedChanged)
    def exportScope(self):  # noqa: N802 - API QML
        """« checked » (cochées), « filtered » (filtre actif) ou ""."""
        if self.checkedIds:
            return "checked"
        return "filtered" if self.filtered and self._visible_ids() else ""

    def _facts(self, source_row: int) -> dict | None:
        return self.sourceModel().facts(source_row)

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:  # noqa: N802
        facts = self._facts(source_row)
        if facts is None:
            return False
        if self._needle and not all(word in facts["haystack"] for word in self._needle.split()):
            return False
        if self._statuses and facts["group"] not in self._statuses:
            return False
        if self._missing and not facts["missing"]:
            return False
        if self._uncalibrated and facts["calibrated"]:
            return False
        if self._to_measure and not facts["to_measure"]:
            return False
        if self._site_fold and facts["site_fold"] != self._site_fold:
            return False
        first, last = self._bounds
        if first is not None or last is not None:
            day = facts["day"]
            if day is None or (first is not None and day < first) or (last is not None and day > last):
                return False
        return True

    def _sort_value(self, facts: dict):
        key = self._sort_key
        if key == SORT_NAME:
            return facts["name_fold"]
        if key == SORT_SITE:
            return facts["site_fold"]
        if key == SORT_MODIFIED:
            return facts["modified"]
        if key == SORT_FISH:
            return facts["fish"]
        if key == SORT_PROGRESS:
            return facts["progress"]
        return facts["day"] or date.min

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:  # noqa: N802
        a, b = self._facts(left.row()), self._facts(right.row())
        if a is None or b is None:
            return left.row() < right.row()
        if self.grouped and a["group"] != b["group"]:
            # Les groupes gardent leur ordre, quel que soit le sens du tri.
            return GROUPS.index(a["group"]) < GROUPS.index(b["group"])
        va, vb = self._sort_value(a), self._sort_value(b)
        if va != vb:
            return va > vb if self._descending else va < vb
        if a["name_fold"] != b["name_fold"]:
            return a["name_fold"] < b["name_fold"]
        return left.row() < right.row()

    # ── état ─────────────────────────────────────────────────────────────

    def _period_bounds(self) -> tuple[date | None, date | None]:
        today = self._today or datetime.now().date()
        if self._period == PERIOD_WEEK:
            monday = today - timedelta(days=today.weekday())
            return monday, monday + timedelta(days=6)
        if self._period == PERIOD_MONTH:
            first = today.replace(day=1)
            following = (first + timedelta(days=32)).replace(day=1)
            return first, following - timedelta(days=1)
        if self._period == PERIOD_CUSTOM:
            return parse_day(self._date_from), parse_day(self._date_to)
        return None, None

    def _apply(self) -> None:
        """Les critères ont changé : la liste est refaite, le QML prévenu.

        Le tri n'est refait que s'il a changé (clé, sens, groupes) : une
        frappe dans la recherche ne fait que filtrer.
        """
        self._needle = fold(self._search).strip()
        self._site_fold = fold(self._site)
        self._bounds = self._period_bounds()
        order = (self._sort_key, self._descending, self.grouped)
        if order != self._order:
            self._order = order
            self.invalidate()
        else:
            self._refilter()
        self.changed.emit()
        # La liste filtrée change : les sessions à exporter aussi.
        if hasattr(self, "_checked"):
            self.checkedChanged.emit()

    def _refilter(self) -> None:
        """Refait le filtre sans retrier (API de Qt 6.10, sinon l'ancienne)."""
        begin = getattr(self, "beginFilterChange", None)
        if callable(begin):
            begin()
            self.endFilterChange()
        else:
            self.invalidateFilter()

    def _on_source_reset(self) -> None:
        if self._site and self._site_fold not in {fold(site) for site in self.sites}:
            # Le lieu filtré n'existe plus (session renommée ou supprimée).
            self._site = ""
        self._apply()

    def set_today(self, today: date | None) -> None:
        self._today = today
        self._apply()

    def state(self) -> dict:
        """Recherche, filtres et tri, tels qu'ils sont mémorisés."""
        return {
            "search": self._search,
            "statuses": list(self._statuses),
            "missing": self._missing,
            "uncalibrated": self._uncalibrated,
            "to_measure": self._to_measure,
            "site": self._site,
            "period": self._period,
            "date_from": self._date_from,
            "date_to": self._date_to,
            "sort": self._sort_key,
            "descending": self._descending,
        }

    def restore(self, state: dict | None) -> None:
        """Reprend un état mémorisé ; une valeur inconnue garde le défaut."""
        data = state if isinstance(state, dict) else {}
        self._search = str(data.get("search") or "")
        self._statuses = [s for s in GROUPS if s in (data.get("statuses") or [])]
        self._missing = bool(data.get("missing"))
        self._uncalibrated = bool(data.get("uncalibrated"))
        self._to_measure = bool(data.get("to_measure"))
        self._site = str(data.get("site") or "")
        period = str(data.get("period") or "")
        self._period = period if period in PERIODS else PERIOD_ALL
        self._date_from = str(data.get("date_from") or "") if parse_day(data.get("date_from")) else ""
        self._date_to = str(data.get("date_to") or "") if parse_day(data.get("date_to")) else ""
        sort = str(data.get("sort") or "")
        self._sort_key = sort if sort in SORT_DEFAULT_DESCENDING else SORT_DATE
        self._descending = bool(data.get("descending", SORT_DEFAULT_DESCENDING[self._sort_key]))
        self._apply()

    def shows_source_row(self, source_row: int) -> bool:
        """La session de rang `source_row` est-elle dans la liste montrée ?"""
        source = self.sourceModel()
        if not 0 <= source_row < source.rowCount():
            return False
        return self.mapFromSource(source.index(source_row, 0)).isValid()

    # ── propriétés ───────────────────────────────────────────────────────

    def _get_search(self) -> str:
        return self._search

    def _set_search(self, value: str) -> None:
        value = str(value or "")
        if value != self._search:
            self._search = value
            self._apply()

    search = Property(str, _get_search, _set_search, notify=changed)

    @Property("QVariantList", notify=changed)
    def statuses(self):
        return list(self._statuses)

    def _flag(name: str, notify):  # noqa: N805 - fabrique de propriétés booléennes
        def getter(self) -> bool:
            return bool(getattr(self, name))

        def setter(self, value: bool) -> None:
            if bool(value) != bool(getattr(self, name)):
                setattr(self, name, bool(value))
                self._apply()

        return Property(bool, getter, setter, notify=notify)

    missingOnly = _flag("_missing", changed)  # noqa: N815
    uncalibratedOnly = _flag("_uncalibrated", changed)  # noqa: N815
    toMeasureOnly = _flag("_to_measure", changed)  # noqa: N815
    descending = _flag("_descending", changed)
    del _flag

    def _get_site(self) -> str:
        return self._site

    def _set_site(self, value: str) -> None:
        value = str(value or "").strip()
        if value != self._site:
            self._site = value
            self._apply()

    site = Property(str, _get_site, _set_site, notify=changed)

    @Property("QVariantList", notify=changed)
    def sites(self):
        return self.sourceModel().sites()

    def _get_period(self) -> str:
        return self._period

    def _set_period(self, value: str) -> None:
        value = str(value or "")
        if value in PERIODS and value != self._period:
            self._period = value
            self._apply()

    period = Property(str, _get_period, _set_period, notify=changed)

    def _get_date_from(self) -> str:
        return self._date_from

    def _set_date_from(self, value: str) -> None:
        value = str(value or "").strip()
        if value and parse_day(value) is None:
            return
        if value != self._date_from:
            self._date_from = value
            self._apply()

    dateFrom = Property(str, _get_date_from, _set_date_from, notify=changed)  # noqa: N815

    def _get_date_to(self) -> str:
        return self._date_to

    def _set_date_to(self, value: str) -> None:
        value = str(value or "").strip()
        if value and parse_day(value) is None:
            return
        if value != self._date_to:
            self._date_to = value
            self._apply()

    dateTo = Property(str, _get_date_to, _set_date_to, notify=changed)  # noqa: N815

    @Property(str, notify=changed)
    def sortKey(self):  # noqa: N802
        return self._sort_key

    @Property(int, notify=changed)
    def count(self):
        return self.rowCount()

    @Property(int, notify=changed)
    def total(self):
        return self.sourceModel().rowCount()

    @Property(bool, notify=changed)
    def filterActive(self):  # noqa: N802
        """Un filtre est posé (la recherche ne compte pas)."""
        return bool(
            self._statuses or self._missing or self._uncalibrated or self._to_measure
            or self._site or self._period != PERIOD_ALL
        )

    @Property(bool, notify=changed)
    def filtered(self):
        """La liste est réduite : par la recherche ou par un filtre."""
        return bool(self._needle) or self.filterActive

    @Property(bool, notify=changed)
    def grouped(self):
        """Titres de groupe : tri par date, sans filtre de statut."""
        return self._sort_key == SORT_DATE and not self._statuses

    @Property(str, notify=changed)
    def counterText(self):  # noqa: N802
        total = self.total
        if self.filtered:
            return f"{self.count} sur {total}"
        return f"{total} session{'s' if total > 1 else ''}"

    # ── gestes ───────────────────────────────────────────────────────────

    @Slot(str)
    def toggleStatus(self, status: str) -> None:  # noqa: N802
        if status not in GROUPS:
            return
        chosen = set(self._statuses) ^ {status}
        self._statuses = [s for s in GROUPS if s in chosen]
        self._apply()

    @Slot(str)
    def setSort(self, key: str) -> None:  # noqa: N802
        """Choisit une clé de tri, dans son sens habituel."""
        if key not in SORT_DEFAULT_DESCENDING:
            return
        if key != self._sort_key:
            self._sort_key = key
            self._descending = SORT_DEFAULT_DESCENDING[key]
            self._apply()

    @Slot()
    def toggleDirection(self) -> None:  # noqa: N802
        self._descending = not self._descending
        self._apply()

    @Slot(str, str)
    def setCustomPeriod(self, first: str, last: str) -> None:  # noqa: N802
        """Période choisie : du `first` au `last` inclus (l'un ou l'autre peut être vide)."""
        first, last = str(first or "").strip(), str(last or "").strip()
        if (first and parse_day(first) is None) or (last and parse_day(last) is None):
            return
        self._date_from, self._date_to = first, last
        self._period = PERIOD_CUSTOM if (first or last) else PERIOD_ALL
        self._apply()

    @Slot()
    def clearSearch(self) -> None:  # noqa: N802
        self._set_search("")

    @Slot()
    def clearAll(self) -> None:  # noqa: N802
        """Retire la recherche et tous les filtres ; le tri reste."""
        self._search = ""
        self._statuses = []
        self._missing = self._uncalibrated = self._to_measure = False
        self._site = ""
        self._period = PERIOD_ALL
        self._date_from = self._date_to = ""
        self._apply()
