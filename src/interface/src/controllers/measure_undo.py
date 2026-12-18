"""La pile unique « Annuler / Rétablir » de la page Mesure (lot Y1).

Une seule pile pour tous les gestes de la page : points A et B, espèce
choisie, enregistrement, événement posé ou retiré, suppression d'un poisson.
Ctrl+Z défait le dernier, Ctrl+Y (ou Ctrl+Maj+Z) le rétablit.

Règle globale de durée de vie : la pile suit le poisson ouvert. Ouvrir un
autre poisson, changer de prise ou fermer rend définitif ce qui précède ; un
poisson supprimé reste « Annuler »-able jusque-là.

Les points A et B vivent dans la page (leur historique fin, glisser compris,
y est déjà) : la pile n'en garde qu'un jalon, et demande à la page de le
défaire ou de le refaire.
"""
from __future__ import annotations

POINTS = "points"
SPECIES = "species"
SAVE = "save"
CREATE = "create"
DELETE = "delete"
EVENT_ADD = "event_add"
EVENT_REMOVE = "event_remove"

DEPTH = 100

# Ce que dit chaque entrée, après « Annuler » ou « Rétablir » (menu Édition).
LABELS = {
    POINTS: "le dernier point",
    SPECIES: "l'espèce choisie",
    SAVE: "l'enregistrement",
    CREATE: "l'enregistrement du poisson",
    DELETE: "la suppression du poisson",
    EVENT_ADD: "l'événement posé",
    EVENT_REMOVE: "le retrait de l'événement",
}

NOTHING_TO_UNDO_TEXT = "Rien à annuler"
NOTHING_TO_REDO_TEXT = "Rien à rétablir"
BUSY_TEXT = "Attendez la fin du travail en cours pour annuler"
FOLLOW_TEXT = "Arrêtez d'abord le suivi en cours"
FISH_GONE_TEXT = "Ce poisson n'existe plus"


def fish_label(number: int) -> str:
    return f"Poisson {number}" if int(number or 0) > 0 else "Poisson"


class MeasureUndo:
    """Pile des gestes de Mesure. `controller` est le `DataController`."""

    def __init__(self, controller):
        self._c = controller
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        # Vrai pendant qu'un geste de la pile s'applique : ce qu'il écrit
        # n'est pas un nouveau geste.
        self.applying = False

    # ── Lecture ──────────────────────────────────────────────────────────

    def _text(self, stack: list[dict], verb: str) -> str:
        if not stack:
            return verb
        entry = stack[-1]
        text = f"{verb} {LABELS[entry['kind']]}"
        if entry["kind"] in (CREATE, DELETE) and entry.get("number"):
            text += f" {entry['number']}"
        return text

    def undo_text(self) -> str:
        return self._text(self.undo_stack, "Annuler")

    def redo_text(self) -> str:
        return self._text(self.redo_stack, "Rétablir")

    def _removed(self, entry: dict) -> bool:
        """Cette entrée de la pile « Annuler » est-elle un poisson retiré ?"""
        return entry["kind"] == DELETE

    def deleted_entry(self) -> dict | None:
        """Le dernier poisson supprimé encore « Annuler »-able."""
        for entry in reversed(self.undo_stack):
            if self._removed(entry):
                return entry
        return None

    def deleted_text(self) -> str:
        entry = self.deleted_entry()
        return f"{fish_label(entry.get('number', 0))} supprimé" if entry else ""

    # ── Écriture ─────────────────────────────────────────────────────────

    def push(self, kind: str, **values) -> None:
        if self.applying:
            return
        self.undo_stack.append({"kind": kind, **values})
        del self.undo_stack[:-DEPTH]
        self.redo_stack.clear()
        self._c.measureUndoChanged.emit()

    def clear(self) -> None:
        if self.undo_stack or self.redo_stack:
            self.undo_stack.clear()
            self.redo_stack.clear()
            self._c.measureUndoChanged.emit()

    def forget_last(self, kind: str, match=None) -> bool:
        """Retire de la pile le dernier geste de ce type, défait ailleurs
        (Retour arrière sur un point, « Annuler » de la ligne d'un retrait)."""
        for i in range(len(self.undo_stack) - 1, -1, -1):
            entry = self.undo_stack[i]
            if entry["kind"] == kind and (match is None or match(entry)):
                del self.undo_stack[i]
                self._c.measureUndoChanged.emit()
                return True
        return False

    def trim(self) -> None:
        """Le poisson ouvert a changé : ce qui ne le concerne plus devient
        définitif. Fiche fermée, un poisson supprimé reste récupérable."""
        if self.applying:
            return
        c = self._c
        ann_id = str(c._selected_ann_id or "")
        owner = c._fish_key()

        def keep(entry: dict) -> bool:
            kind = entry["kind"]
            if kind == POINTS:
                return True
            if kind == SPECIES:
                return bool(owner) and entry.get("owner") == owner
            if c._draft_active:
                return False            # un autre poisson est commencé
            if not ann_id:
                return kind in (DELETE, CREATE) and entry.get("taken") is not None
            return entry.get("ann_id") == ann_id

        before = len(self.undo_stack) + len(self.redo_stack)
        self.undo_stack[:] = [e for e in self.undo_stack if keep(e)]
        self.redo_stack[:] = [e for e in self.redo_stack if keep(e)]
        if len(self.undo_stack) + len(self.redo_stack) != before:
            c.measureUndoChanged.emit()

    # ── Annuler, Rétablir ────────────────────────────────────────────────

    def _refusal(self) -> str:
        c = self._c
        if c._busy:
            return BUSY_TEXT
        if str(c._follow("followState") or ""):
            return FOLLOW_TEXT
        return ""

    def undo(self) -> bool:
        return self._step(self.undo_stack, self.redo_stack, False)

    def redo(self) -> bool:
        return self._step(self.redo_stack, self.undo_stack, True)

    def undo_deletion(self) -> bool:
        """« Annuler » de la ligne « Poisson N supprimé » : ce poisson-là,
        où qu'il soit dans la pile."""
        entry = self.deleted_entry()
        if entry is None:
            return False
        refusal = self._refusal()
        if refusal:
            self._c._set_status(refusal)
            return False
        self.undo_stack.remove(entry)
        return self._run(entry, self.redo_stack, False)

    def _step(self, source: list[dict], target: list[dict], forward: bool) -> bool:
        c = self._c
        if not source:
            c._set_status(NOTHING_TO_REDO_TEXT if forward else NOTHING_TO_UNDO_TEXT)
            return False
        refusal = self._refusal()
        if refusal:
            c._set_status(refusal)
            return False
        if (not forward and c._row_dirty and source[-1]["kind"] not in (POINTS, SPECIES)):
            # Fiche « Modifié » : le dernier geste est cette modification.
            c.discardRowEdits()
            c.measureUndoChanged.emit()
            return True
        return self._run(source.pop(), target, forward)

    def _run(self, entry: dict, target: list[dict], forward: bool) -> bool:
        c = self._c
        self.applying = True
        try:
            done = getattr(self, f"_apply_{entry['kind']}")(entry, forward)
        except Exception as exc:  # noqa: BLE001 - le geste est dit, rien n'est perdu
            c._set_status(str(exc))
            c._logs.append(f"[!] Annuler : {exc}")
            done = False
        finally:
            self.applying = False
        if done:
            target.append(entry)
        c.measureUndoChanged.emit()
        if not done and entry["kind"] == POINTS:
            # Jalon périmé (points effacés entre-temps) : le geste d'avant.
            source = self.redo_stack if forward else self.undo_stack
            if source:
                return self._step(source, target, forward)
        return bool(done)

    # ── Un geste par type : `forward` faux défait, vrai refait ───────────

    def _apply_points(self, entry: dict, forward: bool) -> bool:
        c = self._c
        c._point_undo_done = False
        (c.pointRedoRequested if forward else c.pointUndoRequested).emit()
        return bool(c._point_undo_done)

    def _apply_species(self, entry: dict, forward: bool) -> bool:
        c = self._c
        if entry.get("owner") != c._fish_key():
            return False
        c.editFamily, c.editGenus, c.editSpecies = entry["after" if forward else "before"]
        c._rebuild_taxon_option_lists()
        c._recompute_row_dirty()
        c._set_status("Espèce rétablie" if forward else "Choix de l'espèce annulé")
        return True

    def _fa(self):
        import fish_annotate as fa

        self._c._ensure_fv()
        self._c._ensure_repo()
        return fa

    def _reopen(self, ann_id: str) -> None:
        c = self._c
        idx = c._registry_index_by_ann_id(ann_id)
        if idx >= 0:
            c.loadRegistryRow(idx)
        c.selectedIdentificationChanged.emit()

    def _apply_save(self, entry: dict, forward: bool) -> bool:
        c = self._c
        fa = self._fa()
        ann_id = entry["ann_id"]
        if forward:
            state = entry["after"]
        else:
            entry["after"] = fa.observation_values(ann_id)
            state = entry["before"]
        if not state or not fa.set_observation_values(ann_id, state):
            c._set_status(FISH_GONE_TEXT)
            return False
        message = "Enregistrement rétabli" if forward else "Enregistrement annulé"
        c._after_fish_event_write(message)
        self._reopen(ann_id)
        c.refreshLearning()
        c._set_status(message)
        return True

    def _take_fish(self, entry: dict, message: str = "{fish} supprimé") -> bool:
        c = self._c
        ann_id = entry["ann_id"]
        entry["number"] = c._registry.number_of(ann_id) or entry.get("number", 0)
        taken = self._fa().take_observation(ann_id)
        if taken is None:
            c._set_status(FISH_GONE_TEXT)
            return False
        entry["taken"] = taken
        if str(c._selected_ann_id or "") == ann_id:
            c._clear_selected_row()
            if c._fish is not None:
                c._fish.clearFocusBox()
        if taken.get("track") is not None:
            c._forget_trajectory({"track": taken["track"], "external": taken["external"]})
        c.refreshBehaviorPoints()
        c._after_fish_event_write(message.format(fish=fish_label(entry["number"])))
        return True

    def _restore_fish(self, entry: dict) -> bool:
        c = self._c
        taken = entry.get("taken")
        if taken is None:
            return False
        restored = self._fa().restore_observation(taken)
        entry["taken"] = None
        message = fish_label(entry.get("number", 0)) + (" remis" if restored else " déjà remis")
        c.refreshBehaviorPoints()
        c._after_fish_event_write(message)
        self._reopen(entry["ann_id"])
        c.refreshLearning()
        c._set_status(message)
        return True

    def delete_fish(self, ann_id: str) -> bool:
        """« Supprimer ce poisson » : il part, et la pile garde de quoi le
        remettre à l'identique (événements et trajet compris)."""
        entry = {"kind": DELETE, "ann_id": str(ann_id), "number": 0, "taken": None}
        self.applying = True
        try:
            done = self._take_fish(entry)
        finally:
            self.applying = False
        if done:
            self.push(DELETE, **{k: v for k, v in entry.items() if k != "kind"})
        return done

    def _apply_delete(self, entry: dict, forward: bool) -> bool:
        return self._take_fish(entry) if forward else self._restore_fish(entry)

    def _apply_create(self, entry: dict, forward: bool) -> bool:
        return (self._restore_fish(entry) if forward
                else self._take_fish(entry, "Enregistrement du poisson annulé"))

    def _apply_event_add(self, entry: dict, forward: bool) -> bool:
        c = self._c
        if forward:
            return self._restore_event(entry)
        taken = self._fa().take_fish_event(entry["event_id"], entry["event_kind"], entry["ann_id"])
        if taken is None:
            c._set_status("Événement déjà retiré")
            c._reload_fish_events()
            return False
        entry["taken"] = taken
        c._event_taken(taken, "Événement retiré")
        return True

    def _restore_event(self, entry: dict) -> bool:
        taken = entry.get("taken")
        if taken is None:
            return False
        c = self._c
        if c._last_removed_event is taken:
            c._last_removed_event = None
        c._restore_taken_event(taken)
        return True

    def _apply_event_remove(self, entry: dict, forward: bool) -> bool:
        if not forward:
            return self._restore_event(entry)
        from src.annodb.fish_events import STATE_BARE

        c = self._c
        old = entry["taken"]
        fa = self._fa()
        if old["kind"] == STATE_BARE:
            if not old.get("trajectory"):
                return False     # poisson seulement détaché : pas de reprise
            trajectory = fa.take_bare_track(str(old["track_id"]))
            if trajectory is None:
                return False
            entry["taken"] = {**old, "trajectory": trajectory}
            c._forget_trajectory(trajectory)
            c.refreshBehaviorPoints()
            c._after_fish_event_write(c.TRAJECTORY_REMOVED_TEXT)
            return True
        taken = fa.take_fish_event(old["event_id"], old["kind"], old.get("ann_id", ""))
        if taken is None:
            return False
        entry["taken"] = taken
        c._event_taken(taken, "Événement retiré")
        return True
