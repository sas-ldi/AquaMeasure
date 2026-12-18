"""Faux contexte QML `Sessions` pour tester et capturer les écrans de session.

Il suit le contrat de l'API en cours de construction (renameSession,
selectedTakes, selectedCalibration, nextStep, activeContext, contextChips,
proposeTakePairs, addTakes…) avec des données de terrain denses : une session
à cinq prises dont deux mesurées, une calibration RMSE 0,42 px, et une session
vide juste créée. Il note chaque appel pour que les tests vérifient ce que
l'interface a demandé.
"""

from __future__ import annotations

import copy
from pathlib import PurePath

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QModelIndex,
    QObject,
    Qt,
    Signal,
    Slot,
)

from src.util import session_rules


ROLE_NAMES = (
    "sessionId", "name", "site", "sessionDate", "status", "statusLabel",
    "observationCount", "measurementCount", "eventCount", "videosLabel",
    "hasPair", "filesReady", "pairCount", "measuredPairCount",
)


class FakeSessionRows(QAbstractListModel):
    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self._rows = list(rows)

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self._rows):
            return None
        offset = role - Qt.UserRole - 1
        if 0 <= offset < len(ROLE_NAMES):
            return self._rows[index.row()].get(ROLE_NAMES[offset])
        return None

    def roleNames(self):  # noqa: N802
        return {Qt.UserRole + 1 + i: name.encode() for i, name in enumerate(ROLE_NAMES)}

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def rows(self):
        return self._rows


# Vidéo changée, introuvable, pas encore sur ce PC : les codes et les mots du
# contrôleur (`session_controller.TAKE_PROBLEMS`).
FILE_PROBLEMS = (("changedSides", "changed", "Vidéo changée"),
                 ("missingSides", "missing", "Vidéo introuvable"),
                 ("cloudSides", "cloud", "Pas encore sur ce PC"))


def ruled_take(take, calibrated=True):
    """La prise du faux, avec l'état, la cause et le remède de la vraie règle
    (`session_rules.take_rule`), relus à chaque lecture."""
    problem = next(((code, label) for key, code, label in FILE_PROBLEMS if take.get(key)), None)
    rule = session_rules.take_rule(measures=take.get("measurementCount", 0), synced=take.get("synced"),
                                   calibrated=calibrated, file_problem=problem)
    return {**take, "state": rule["state"], "cause": rule["cause"], "remedy": rule["remedy"],
            "status": rule["status"], "statusLabel": rule["label"]}


def ruled_calibration(calib):
    """La calibration du faux, avec l'état, le mot, la cause et le remède de
    la vraie règle (`session_rules.calibration_rule`)."""
    rule = session_rules.calibration_rule(bool(calib.get("calibrated")), bool(calib.get("hasVideos", True)),
                                          bool(calib.get("synced")), str(calib.get("rmseText") or ""))
    return {**calib, "statusLabel": rule["label"],
            **{key: rule[key] for key in ("state", "cause", "remedy")}}


def _take(pair_id, position, minutes, seconds, synced, measures, observations):
    number = 10 + position
    return ruled_take({
        "pairId": pair_id,
        "position": position,
        "label": f"Prise {position + 1}",
        "number": position + 1,
        "name": "",
        "defaultName": f"Prise {position + 1}",
        "leftName": f"LEFT_Runcam6_00{number}.MP4",
        "rightName": f"RIGHT_Runcam6_00{number - 2:02d}.MP4",
        "leftAvailable": True,
        "rightAvailable": True,
        "durationText": f"{minutes} min {seconds:02d} s",
        "synced": synced,
        "offsetText": "+37 images" if synced else "",
        "measurementCount": measures,
        "observationCount": observations,
        "resolutionDetail": "",
    })


def dense_dataset():
    """Quatre sessions : trois sorties réelles et une juste créée, vide."""
    sessions = [
        {"sessionId": "s-recif", "name": "Récif Nord - matin", "site": "Récif Nord",
         "sessionDate": "2026-10-14", "status": "active", "statusLabel": "En cours",
         "observationCount": 18, "measurementCount": 32, "eventCount": 4,
         "videosLabel": "5 paires vidéo", "hasPair": True, "filesReady": True,
         "pairCount": 5, "measuredPairCount": 2},
        {"sessionId": "s-toliara", "name": "Passe de Toliara", "site": "Toliara",
         "sessionDate": "2026-10-13", "status": "active", "statusLabel": "En cours",
         "observationCount": 9, "measurementCount": 11, "eventCount": 0,
         "videosLabel": "4 paires vidéo", "hasPair": True, "filesReady": True,
         "pairCount": 4, "measuredPairCount": 1},
        {"sessionId": "s-lagon", "name": "Lagon Sud - après-midi", "site": "Lagon Sud",
         "sessionDate": "2026-10-16", "status": "planned", "statusLabel": "À venir",
         "observationCount": 0, "measurementCount": 0, "eventCount": 0,
         "videosLabel": "Aucune vidéo pour l'instant", "hasPair": False, "filesReady": False,
         "pairCount": 0, "measuredPairCount": 0},
        {"sessionId": "s-herbier", "name": "Herbier de Sarodrano", "site": "Sarodrano",
         "sessionDate": "2026-10-12", "status": "done", "statusLabel": "Terminée",
         "observationCount": 40, "measurementCount": 57, "eventCount": 2,
         "videosLabel": "4 paires vidéo", "hasPair": True, "filesReady": True,
         "pairCount": 4, "measuredPairCount": 4},
    ]
    takes = [
        _take("p1", 0, 13, 30, True, 24, 12),
        _take("p2", 1, 13, 30, True, 8, 6),
        _take("p3", 2, 13, 30, False, 0, 0),
        _take("p4", 3, 13, 30, False, 0, 0),
        _take("p5", 4, 7, 12, False, 0, 0),
    ]
    details = {
        "s-recif": {
            "takes": takes,
            "calibration": {"hasVideos": True, "leftName": "LEFT_Runcam6_0010.MP4",
                            "rightName": "RIGHT_Runcam6_0008.MP4", "synced": True,
                            "calibrated": True, "rmseText": "RMSE 0,42 px",
                            "statusLabel": "Calibrée"},
            "next": {"label": "Synchroniser la prise 3", "kind": "sync_take",
                     "pairId": "p3"},
            "active": {"kind": "prise", "pairId": "p3", "label": "Prise 3"},
        },
        "s-lagon": {
            "takes": [],
            "calibration": {"hasVideos": False, "leftName": "", "rightName": "",
                            "synced": False, "calibrated": False, "rmseText": "",
                            "statusLabel": "À faire"},
            "next": {"label": "Importer la vidéo de la mire", "kind": "load_calibration_videos",
                     "isImport": True, "importMode": "mire",
                     "pairId": ""},
            "active": {"kind": "calibration", "pairId": "", "label": "Calibration"},
        },
    }
    for sid in ("s-toliara", "s-herbier"):
        details[sid] = copy.deepcopy(details["s-recif"])
    return sessions, details


# Durées « mesurées » des fichiers proposés à l'ajout, en secondes.
DURATIONS = {
    "LEFT_Runcam6_0015.MP4": 810, "RIGHT_Runcam6_0013.MP4": 810,
    "LEFT_Runcam6_0016.MP4": 810, "RIGHT_Runcam6_0014.MP4": 810,
    "LEFT_Runcam6_0017.MP4": 432, "RIGHT_Runcam6_0015.MP4": 429,
}


def _duration_text(seconds):
    return f"{seconds // 60} min {seconds % 60:02d} s"


class FakeSessions(QObject):
    sessionsChanged = Signal()
    selectedChanged = Signal()
    activeSessionChanged = Signal()
    formChanged = Signal()
    statusTextChanged = Signal()
    busyChanged = Signal()
    moveTargetsChanged = Signal()
    addTakesRequested = Signal()
    # Contrat réel : fin d'un `addTakes` (0 = refus, le message dit pourquoi).
    takesAdded = Signal(int, str)
    # Contrat réel : un message du bas devenu faux est retiré (07/12/2026).
    noticeWithdrawn = Signal(str)
    # Vidéos à relier (lot C) : recherche en cours et avancement.
    relinkChanged = Signal()
    # Contrat réel (lot Y3) : vidéos déposées sur la fenêtre.
    importFilesRequested = Signal("QVariantList", "QVariantList")

    def __init__(self, parent=None, *, with_active=True):
        super().__init__(parent)
        rows, self._details = dense_dataset()
        self._model = FakeSessionRows(rows, self)
        self._selected_row = -1
        self._active_id = ""
        self._with_active = with_active
        self.calls: list[tuple] = []
        # Bascules refusées (calcul en cours) : `activateTake` et
        # `activateCalibration` rendent False, comme le vrai contrôleur.
        self.refuse_context = False
        # Résultat du prochain `addTakes` : None = succès différé ; un texte
        # = refus différé avec ce message ; "manuel" = le test émet lui-même.
        self.add_takes_outcome = None
        # Option « Réutiliser la vidéo de la mire comme prise » (vide : absente).
        self.mire_take_offer: dict = {}
        self._form = {"name": "", "site": "", "date": "", "notes": ""}
        self._relink = {"busy": False, "progress": 0.0, "text": ""}
        self.selectSession(0)

    # ── utilitaires de test ──────────────────────────────────────────────
    def row(self, session_id):
        for i, row in enumerate(self._model.rows()):
            if row["sessionId"] == session_id:
                return i
        return -1

    def set_active(self, session_id):
        self._active_id = session_id
        self.activeSessionChanged.emit()

    def warn_resolution(self, session_id, pair_id, text):
        """Prise filmée à une autre résolution que la mire de la calibration."""
        for take in self._details[session_id]["takes"]:
            if take["pairId"] == pair_id:
                take["resolutionDetail"] = text
        self.selectedChanged.emit()

    def lose_videos(self, session_id, pair_ids, sides=("left", "right"), mire=0):
        """Le disque a changé de lettre : ces prises n'ont plus leurs vidéos."""
        detail = self._details[session_id]
        for take in detail["takes"]:
            if take["pairId"] in pair_ids:
                take["missingSides"] = list(sides)
                take["leftAvailable"] = "left" not in sides
                take["rightAvailable"] = "right" not in sides
        detail["calibration"]["missingCount"] = mire
        detail["calibration"]["missingText"] = (
            f"{mire} vidéos de la mire introuvables : le disque a peut-être changé de lettre."
            if mire else ""
        )
        detail["next"] = {"label": "Indiquer le dossier des vidéos", "kind": "relink",
                          "pairId": "", "page": 7}
        self.selectedChanged.emit()

    def set_relink(self, busy, progress=0.0, text=""):
        self._relink = {"busy": busy, "progress": progress, "text": text}
        self.relinkChanged.emit()

    def inflate_takes(self, session_id, count):
        """Session à beaucoup de prises : la barre doit défiler, pas déborder."""
        takes = [_take(f"p{i + 1}", i, 59, 58, i < 3, 10 if i < 2 else 0, 4 if i < 2 else 0)
                 for i in range(count)]
        self._details[session_id]["takes"] = takes
        self.selectedChanged.emit()
        self.activeSessionChanged.emit()

    def _sel(self):
        if 0 <= self._selected_row < len(self._model.rows()):
            return self._model.rows()[self._selected_row]
        return {}

    def _detail(self):
        return self._details.get(self._sel().get("sessionId", ""), {})

    # ── propriétés existantes ────────────────────────────────────────────
    @Property(QObject, constant=True)
    def sessions(self):
        return self._model

    @Property(int, notify=sessionsChanged)
    def sessionCount(self):
        return self._model.rowCount()

    @Property(bool, constant=True)
    def dbAvailable(self):
        return True

    @Property(bool, notify=busyChanged)
    def busy(self):
        return False

    @Property(str, notify=statusTextChanged)
    def statusText(self):
        return ""

    @Property(int, notify=selectedChanged)
    def selectedRow(self):
        return self._selected_row

    @Property(str, notify=selectedChanged)
    def selectedId(self):
        return self._sel().get("sessionId", "")

    @Property(str, notify=selectedChanged)
    def selectedName(self):
        return self._sel().get("name", "")

    @Property(str, notify=selectedChanged)
    def selectedStatus(self):
        return self._sel().get("status", "")

    @Property(str, notify=selectedChanged)
    def selectedLeftPath(self):
        takes = self._detail().get("takes") or []
        return "D:/terrain/recif-nord/left/" + takes[0]["leftName"] if takes else ""

    @Property(int, notify=selectedChanged)
    def selectedMeasurementCount(self):
        return int(self._sel().get("measurementCount", 0))

    @Property(int, notify=selectedChanged)
    def selectedObservationCount(self):
        return int(self._sel().get("observationCount", 0))

    @Property(int, notify=selectedChanged)
    def selectedPairCount(self):
        return len(self._detail().get("takes") or [])

    @Property(int, notify=selectedChanged)
    def selectedEventCount(self):
        return int(self._sel().get("eventCount", 0))

    @Property(int, notify=selectedChanged)
    def selectedTrackCount(self):
        return 0

    @Property(int, notify=selectedChanged)
    def selectedMaxN(self):
        return 0

    @Property("QVariantList", notify=selectedChanged)
    def selectedSpeciesSummary(self):
        return []

    @Property(bool, notify=activeSessionChanged)
    def hasActiveSession(self):
        return bool(self._active_id)

    @Property(str, notify=activeSessionChanged)
    def activeSessionName(self):
        return self.selectedName

    @Property("QVariantList", notify=moveTargetsChanged)
    def moveTargets(self):
        if getattr(self, "no_move_targets", False):
            return []  # aucune autre session : rien où déplacer une prise
        return [{"session_id": r["sessionId"], "name": r["name"],
                 "calibrated": r["sessionId"] != "s-lagon"}
                for r in self._model.rows() if r["sessionId"] != self.selectedId]

    # ── nouvelles propriétés du contrat ──────────────────────────────────
    @Property("QVariantList", notify=selectedChanged)
    def selectedTakes(self):
        calibrated = bool((self._detail().get("calibration") or {}).get("calibrated"))
        return [ruled_take(t, calibrated) for t in copy.deepcopy(self._detail().get("takes") or [])]

    @Property("QVariantMap", notify=selectedChanged)
    def selectedCalibration(self):
        return ruled_calibration(self._detail().get("calibration") or {})

    @Property("QVariantList", notify=selectedChanged)
    def selectedCalibrations(self):  # noqa: N802
        """Lot R : la carte lit la liste des calibrations : la 1, puis celles
        qu'un test ajoute dans ``extraCalibrations``."""
        extras = [ruled_calibration(c) for c in self._detail().get("extraCalibrations") or []]
        return [{"number": 1, "label": "Calibration 1", "isDefault": True, **self.selectedCalibration}] + extras

    @Property("QVariantMap", notify=selectedChanged)
    def takeToMeasure(self):  # noqa: N802
        # Le choix du contrôleur : la prise ouverte, sinon la première prête,
        # sinon la première qui reste à faire, sinon la première.
        takes = self.selectedTakes
        active = (self._detail().get("active") or {}).get("pairId") if self._active_id == self.selectedId else ""
        pending = [t for t in takes if t["state"] != session_rules.TAKE_MEASURED]
        pending.sort(key=lambda t: (t["state"] != session_rules.TAKE_READY,
                                    t["state"] == session_rules.TAKE_MISSING))
        return next((t for t in takes if t["pairId"] == active), None) or (pending or takes or [{}])[0]

    @Property("QVariantMap", notify=selectedChanged)
    def measureCalibration(self):  # noqa: N802
        return dict(self._detail().get("measureCalibration") or {"visible": False})

    @Slot(str, int, result=bool)
    def setTakeCalibration(self, pair_id, number):  # noqa: N802
        self.calls.append(("setTakeCalibration", pair_id, number))
        return True

    @Property("QVariantMap", notify=selectedChanged)
    def nextStep(self):
        return dict(self._detail().get("next") or {})

    @Property("QVariantMap", notify=selectedChanged)
    def afterCalibrationStep(self):
        # La règle réelle du contrôleur, sur les données du faux.
        from src.controllers.session_controller import SessionController

        return SessionController._after_calibration_step(
            dict(self._detail().get("next") or {}), list(self._detail().get("takes") or []))

    @Property("QVariantMap", notify=selectedChanged)
    def mireTakeOffer(self):
        return dict(self.mire_take_offer)

    @Property("QVariantMap", notify=activeSessionChanged)
    def activeContext(self):
        if not self._active_id:
            return {}
        row = self._model.rows()[self.row(self._active_id)]
        active = self._details[self._active_id]["active"]
        return {"sessionId": self._active_id, "sessionName": row["name"], **active}

    @Property("QVariantList", notify=activeSessionChanged)
    def contextChips(self):
        if not self._active_id:
            return []
        detail = self._details[self._active_id]
        active = detail["active"]
        calib = detail["calibration"]
        calibrated = bool(calib.get("calibrated"))
        ruled = ruled_calibration(calib)
        chips = [{
            "kind": "calibration", "pairId": "", "label": "Mire",
            **session_rules.chip_fields(ruled["state"], ruled["statusLabel"],
                                        active=active["kind"] == "calibration",
                                        done_state=session_rules.CALIBRATION_PRESENT),
        }]
        for take in (ruled_take(t, calibrated) for t in detail["takes"]):
            chips.append({"kind": "prise", "pairId": take["pairId"], "label": take["label"],
                          "name": take.get("name", ""),
                          "defaultName": f"Prise {int(take.get('position', 0)) + 1}",
                          **session_rules.chip_fields(
                              take["state"], take["statusLabel"],
                              active=active.get("pairId") == take["pairId"],
                              done_state=session_rules.TAKE_MEASURED)})
        return chips

    # ── formulaire ───────────────────────────────────────────────────────
    def _form_prop(key):  # noqa: N805
        def getter(self):
            return self._form[key]

        def setter(self, value):
            self._form[key] = value
            self.formChanged.emit()
        return getter, setter

    formName = Property(str, *_form_prop("name"), notify=formChanged)
    formSite = Property(str, *_form_prop("site"), notify=formChanged)
    formDate = Property(str, *_form_prop("date"), notify=formChanged)
    formNotes = Property(str, *_form_prop("notes"), notify=formChanged)
    del _form_prop

    @Property(bool, notify=formChanged)
    def formValid(self):
        return bool(self._form["site"].strip() and self._form["date"].strip())

    @Property(str, notify=formChanged)
    def formHint(self):
        if not self._form["site"].strip():
            return "Indiquez le lieu : sans lui, les observations ne sont pas exploitables."
        if not self._form["date"].strip():
            return "Indiquez la date de la sortie (AAAA-MM-JJ)."
        return ""

    # ── actions ──────────────────────────────────────────────────────────
    @Slot()
    def refresh(self):
        self.calls.append(("refresh",))

    @Slot(int)
    def selectSession(self, row):
        self._selected_row = row
        if self._with_active:
            self._active_id = self.selectedId
        self.selectedChanged.emit()
        self.activeSessionChanged.emit()
        self.moveTargetsChanged.emit()

    @Slot(str, result=bool)
    def renameSelected(self, name):
        self.calls.append(("renameSelected", name))
        if not name.strip():
            return False
        rows = self._model.rows()
        rows[self._selected_row]["name"] = name.strip()
        self._model.set_rows(rows)
        self.sessionsChanged.emit()
        self.selectedChanged.emit()
        self.activeSessionChanged.emit()
        return True

    @Slot(str, str, result=bool)
    def renameTake(self, pair_id, name):  # noqa: N802
        """Lot V : le nom donné remplace « Prise N » (vide : il revient)."""
        self.calls.append(("renameTake", pair_id, name))
        for take in self._detail().get("takes") or []:
            if take["pairId"] == pair_id:
                take["name"] = name.strip()
                take["label"] = take["name"] or f"Prise {int(take.get('position', 0)) + 1}"
                self.selectedChanged.emit()
                self.activeSessionChanged.emit()
                return True
        return False

    @Slot(str, str, result=bool)
    def renameSession(self, session_id, name):
        self.calls.append(("renameSession", session_id, name))
        index = self.row(session_id)
        if index < 0 or not name.strip():
            return False
        rows = self._model.rows()
        rows[index]["name"] = name.strip()
        self._model.set_rows(rows)
        self.selectedChanged.emit()
        self.activeSessionChanged.emit()
        return True

    @Slot()
    def runNextStep(self):
        self.calls.append(("runNextStep",))

    @Slot()
    def runAfterCalibrationStep(self):
        self.calls.append(("runAfterCalibrationStep",))

    @Slot()
    def requestAddTakes(self):
        self.calls.append(("requestAddTakes",))

    @Slot(result=bool)
    def activateCalibration(self):
        self.calls.append(("activateCalibration",))
        return not self.refuse_context

    @Slot("QVariant", result=bool)
    def activateTake(self, pair_id):
        self.calls.append(("activateTake", pair_id))
        return not self.refuse_context

    @Slot("QVariant")
    def detachTake(self, pair_id):
        self.calls.append(("detachTake", pair_id))

    @Slot(str)
    def copyCalibrationFrom(self, session_id):
        self.calls.append(("copyCalibrationFrom", session_id))

    # ── lieu et date de la session ouverte (en-tête de la page) ──────────
    @Property(str, notify=selectedChanged)
    def selectedSite(self):
        return str(self._sel().get("site", "") or "")

    @Property(str, notify=selectedChanged)
    def selectedDate(self):
        return str(self._sel().get("sessionDate", "") or "")

    @Property(str, notify=selectedChanged)
    def selectedNotes(self):
        return str(self._sel().get("notes", "") or "")

    @Slot(str, str, result=str)
    def checkSelectedFields(self, site, date):
        """Même contrat que le contrôleur : vérifie sans écrire."""
        self.calls.append(("checkSelectedFields", site, date))
        if not site.strip() or not date.strip():
            return "Le lieu et la date sont obligatoires."
        return "" if date.strip()[:4].isdigit() else "Date illisible (jj/mm/aaaa)"

    @Slot(str, str, str, result=str)
    def saveSelectedFields(self, site, date, notes):
        """Même contrat que le contrôleur : phrase du refus, ou vide."""
        self.calls.append(("saveSelectedFields", site, date, notes))
        if not site.strip() or not date.strip():
            return "Le lieu et la date sont obligatoires."
        rows = self._model.rows()
        rows[self._selected_row].update(site=site.strip(), sessionDate=date.strip(), notes=notes.strip())
        self._model.set_rows(rows)
        self.selectedChanged.emit()
        return ""

    # ── vidéos à relier ──────────────────────────────────────────────────
    @Property(int, notify=selectedChanged)
    def missingCount(self):
        return sum(len(t.get("missingSides") or []) for t in self._detail().get("takes") or [])

    @Property(str, notify=selectedChanged)
    def missingText(self):
        count = self.missingCount
        if count <= 0:
            return ""
        word = "vidéo introuvable" if count == 1 else "vidéos introuvables"
        return f"{count} {word} : le disque a peut-être changé de lettre."

    @Property(bool, notify=relinkChanged)
    def relinkBusy(self):
        return bool(self._relink["busy"])

    @Property(float, notify=relinkChanged)
    def relinkProgress(self):
        return float(self._relink["progress"])

    @Property(str, notify=relinkChanged)
    def relinkProgressText(self):
        return str(self._relink["text"])

    @Slot()
    def relinkFromFolder(self):
        self.calls.append(("relinkFromFolder",))

    @Slot(str, str)
    def relinkTake(self, pair_id, side):
        self.calls.append(("relinkTake", pair_id, side))

    @Slot("QVariantList", "QVariantList", result="QVariantList")
    def proposeTakePairs(self, left_paths, right_paths):
        start = len(self._detail().get("takes") or [])
        pairs = []
        for i, (left, right) in enumerate(zip(left_paths, right_paths)):
            left_name, right_name = PurePath(left).name, PurePath(right).name
            dl, dr = DURATIONS.get(left_name, 810), DURATIONS.get(right_name, 810)
            warning = ""
            if dl != dr:
                warning = f"Durées différentes : {_duration_text(dl)} / {_duration_text(dr)}"
            pairs.append({"position": start + i, "leftPath": left, "rightPath": right,
                          "leftName": left_name, "rightName": right_name,
                          "durationText": _duration_text(min(dl, dr)), "warning": warning})
        self.calls.append(("proposeTakePairs", len(pairs)))
        return pairs

    @Slot("QVariantList", result=int)
    def addTakes(self, pairs):
        self.calls.append(("addTakes", len(pairs)))
        outcome = self.add_takes_outcome
        if outcome != "manuel":
            from PySide6.QtCore import QTimer

            # Le vrai contrôleur rattache en tâche de fond puis émet
            # `takesAdded` : jamais pendant l'appel.
            if outcome is None:
                QTimer.singleShot(200, lambda: self.takesAdded.emit(
                    len(pairs), f"{len(pairs)} prises ajoutées à la session"))
            else:
                QTimer.singleShot(200, lambda: self.takesAdded.emit(0, str(outcome)))
        return len(pairs)

    @Slot(str, result="QVariantMap")
    def calibrationChangePreview(self, source_id):
        self.calls.append(("calibrationChangePreview", source_id))
        return {
            "title": "Reprendre la calibration de « Passe de Toliara » ?",
            "text": "« Récif Nord - matin » prendra la calibration de « Passe de Toliara » "
                    "(RMSE 0,52 px). Elle remplacera la calibration actuelle (RMSE 0,42 px), "
                    "qui reste archivée. Les prises 3, 4 et 5 la suivront. "
                    "Les prises 1 et 2 déjà mesurées gardent la leur.",
            "keep": "Les vidéos et les synchronisations de « Récif Nord - matin » ne changent pas.",
        }

    @Slot()
    def reopenSelectedSession(self):
        self.calls.append(("reopenSelectedSession",))

    def set_status(self, session_id, status):
        """Statut d'une session (terminée : « Rouvrir la session » s'affiche)."""
        rows = self._model.rows()
        rows[self.row(session_id)]["status"] = status
        self._model.set_rows(rows)
        self.selectedChanged.emit()

    def set_calibration(self, session_id, **fields):
        """Calibration affichée (importée : calibrée sans vidéos de mire)."""
        self._details[session_id]["calibration"].update(fields)
        self.selectedChanged.emit()

    @Slot()
    def createSession(self):
        self.calls.append(("createSession",))

    @Slot(str)
    def setSelectedStatus(self, status):
        self.calls.append(("setSelectedStatus", status))

    @Slot()
    def deleteSelectedSession(self):
        self.calls.append(("deleteSelectedSession",))

    @Slot(int, str)
    def movePairTo(self, index, session_id):
        self.calls.append(("movePairTo", index, session_id))

    @Slot()
    def openSelectedFolder(self):
        self.calls.append(("openSelectedFolder",))

    @Slot("QVariantList")
    def requestImportFiles(self, paths):
        from src.util import dropped_videos

        files = [dropped_videos.local_path(p) for p in paths]
        self.calls.append(("requestImportFiles", tuple(files)))
        lefts, rights = dropped_videos.split_sides(files)
        self.importFilesRequested.emit(lefts, rights)


class FakeAnnotator(QObject):
    changed = Signal()
    openDialogRequested = Signal(bool)

    @Property(bool, notify=changed)
    def needsIdentity(self):
        return False

    @Property("QVariantList", notify=changed)
    def names(self):
        return ["Camille Martin"]

    @Property(int, notify=changed)
    def currentIndex(self):
        return 0

    @Property(str, notify=changed)
    def currentName(self):
        return "Camille Martin"

    @Property(int, notify=changed)
    def count(self):
        return 1

    @Slot()
    def requestDialog(self):
        pass


class FakeApp(QObject):
    currentPageChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._page = 7

    def _get(self):
        return self._page

    def _set(self, value):
        if value != self._page:
            self._page = value
            self.currentPageChanged.emit()

    currentPage = Property(int, _get, _set, notify=currentPageChanged)

    @Property(str, constant=True)
    def continueHint(self):
        return "Session « Récif Nord - matin » : étape suivante, synchroniser la prise 3."


class FakeData(QObject):
    subTabChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sub = 1

    def _get(self):
        return self._sub

    def _set(self, value):
        self._sub = value
        self.subTabChanged.emit()

    subTab = Property(int, _get, _set, notify=subTabChanged)
