"""Contrôles globaux d'une session (lot G, 12/12/2026) : une règle, un calcul.

Trois règles, calculées ici et nulle part ailleurs ; les écrans (onglets,
pastilles, page Sessions, fenêtre Importer, Mesure vide, étape suivante) ne
font que lire `state`, `cause` et `remedy`.

- R1 Synchro (mire, chaque prise) : synchronisée ou à synchroniser. Une
  synchro déduite de la prise précédente compte comme synchronisée.
- R2 Calibration de la session : présente ou absente ; son écartement
  mesuré contre celui réglé au calcul (`baseline_rule`).
- R3 Prise : à faire, prête, mesurée ou vidéo introuvable ; sa cause est
  celle de R1, de R2, ou la vidéo.

La résolution des vidéos n'entre dans aucune règle : c'est un détail
(`calib_resolution.describe`). Le doute d'une longueur (R4) reste dans
`src.annodb.measurement_doubt`. Aucune dépendance à Qt.
"""

from __future__ import annotations

# ── R1 ──────────────────────────────────────────────────────────────────────
SYNC_DONE = "synced"
SYNC_TODO = "to_sync"
SYNC_DONE_LABEL = "Synchronisée"
SYNC_TODO_LABEL = "À synchroniser"
CAUSE_NOT_SYNCED = "pas synchronisée"
REMEDY_SYNC = {"label": "Synchroniser", "kind": "sync"}
# Le même mot sur la ligne d'une prise quand c'est la mire qui l'attend.
REMEDY_SYNC_MIRE = {**REMEDY_SYNC, "kind": "sync_mire"}

# ── R2 ──────────────────────────────────────────────────────────────────────
CALIBRATION_PRESENT = "present"
CALIBRATION_ABSENT = "absent"
CALIBRATED_LABEL = "Calibrée"
MIRE_TO_LOAD_LABEL = "Vidéos de la mire à charger"
MIRE_TO_SYNC_LABEL = "Mire à synchroniser"
TO_CALIBRATE_LABEL = "À calibrer"
CAUSE_NO_CALIBRATION = "pas de calibration"
NO_CALIBRATION_LABEL = "Pas de calibration"
REMEDY_CALIBRATE = {"label": "Calibrer", "kind": "calibrate"}
REMEDY_IMPORT_MIRE = {"label": "Importer la mire", "kind": "import_mire"}

# Écartement des caméras (E5 du lot T) : la valeur réglée au moment du calcul
# est gravée avec la calibration ; au-delà de cet écart relatif, la qualité
# globale de la calibration le dit, sans rien bloquer.
BASELINE_TOLERANCE = 0.10

# ── R3 ──────────────────────────────────────────────────────────────────────
TAKE_TODO = "todo"
TAKE_READY = "ready"
TAKE_MEASURED = "measured"
TAKE_MISSING = "missing"
TAKE_READY_LABEL = "Prête à mesurer"
TAKE_MEASURED_LABEL = "Mesurée"
CAUSE_VIDEO_MISSING = "vidéo introuvable"
REMEDY_RELINK = {"label": "Relier…", "kind": "relink"}
REMEDY_MEASURE = {"label": "Mesurer", "kind": "measure"}
NO_REMEDY = {"label": "", "kind": ""}

# Code détaillé d'une prise (`status`) : le même qu'avant le lot G pour ce
# qui est resté, sans le cas « autre format que la mire ».
STATUS_TODO_SYNC = "todo_sync"
STATUS_TODO_CALIBRATION = "todo_calibration"


def sync_rule(synced: bool) -> dict:
    """R1 : la paire (mire ou prise) est-elle synchronisée ?"""
    if synced:
        return {"state": SYNC_DONE, "label": SYNC_DONE_LABEL, "cause": "", "remedy": dict(NO_REMEDY)}
    return {"state": SYNC_TODO, "label": SYNC_TODO_LABEL, "cause": CAUSE_NOT_SYNCED,
            "remedy": dict(REMEDY_SYNC)}


def calibration_rule(calibrated: bool, has_videos: bool = True, synced: bool = True,
                     rmse_text: str = "") -> dict:
    """R2 : la calibration est-elle là ? Sans vidéo de mire, le geste est de
    l'importer ; mire pas synchronisée, R1 d'abord ; sinon calibrer.
    ``label`` : le mot de sa pastille (l'erreur de la calibration à la suite)."""
    if calibrated:
        label = f"{CALIBRATED_LABEL} · {rmse_text}" if rmse_text else CALIBRATED_LABEL
        return {"state": CALIBRATION_PRESENT, "label": label, "cause": "", "remedy": dict(NO_REMEDY)}
    if not has_videos:
        return {"state": CALIBRATION_ABSENT, "label": MIRE_TO_LOAD_LABEL,
                "cause": CAUSE_NO_CALIBRATION, "remedy": dict(REMEDY_IMPORT_MIRE)}
    if not synced:
        return {"state": CALIBRATION_ABSENT, "label": MIRE_TO_SYNC_LABEL,
                **{k: sync_rule(False)[k] for k in ("cause", "remedy")}}
    return {"state": CALIBRATION_ABSENT, "label": TO_CALIBRATE_LABEL,
            "cause": CAUSE_NO_CALIBRATION, "remedy": dict(REMEDY_CALIBRATE)}


def baseline_rule(measured_mm: float, nominal_mm: float) -> dict:
    """L'écartement mesuré par la calibration contre celui réglé à son calcul.

    Sans l'une des deux valeurs (calibration d'avant le lot T, calcul en
    cours), rien à dire. ``cause`` : l'avertissement du résultat (orange).
    Il ne juge pas la calibration : sa qualité reste celle de l'erreur en
    pixels, c'est à la personne de régler la bonne valeur (17/12/2026).
    """
    measured, nominal = float(measured_mm or 0.0), float(nominal_mm or 0.0)
    if measured <= 0 or nominal <= 0:
        return {"ok": True, "cause": ""}
    if abs(measured - nominal) <= BASELINE_TOLERANCE * nominal:
        return {"ok": True, "cause": ""}
    return {"ok": False,
            "cause": f"Écartement mesuré {measured:.0f} mm, réglé {nominal:.0f} mm."}


def take_rule(*, measures: int, synced: bool, calibrated: bool, mire_videos: bool = True,
              mire_synced: bool = True, file_problem: tuple[str, str] | None = None) -> dict:
    """R3 : l'état d'une prise, sa cause et son remède.

    ``file_problem`` : (code, libellé) quand une vidéo est changée,
    introuvable ou pas encore sur ce PC ; il passe avant tout. ``calibrated`` :
    R2 de la session ; son remède suit l'ordre (importer la mire, la
    synchroniser, calibrer). Rend aussi ``status`` (code détaillé) et ``label`` (le
    mot du badge).
    """
    if file_problem is not None:
        code, label = file_problem
        return {"state": TAKE_MISSING, "status": code, "label": label,
                "cause": label[:1].lower() + label[1:], "remedy": dict(REMEDY_RELINK)}
    if int(measures or 0) > 0:
        return {"state": TAKE_MEASURED, "status": TAKE_MEASURED, "label": TAKE_MEASURED_LABEL,
                "cause": "", "remedy": dict(REMEDY_MEASURE)}
    sync = sync_rule(synced)
    if sync["state"] != SYNC_DONE:
        return {"state": TAKE_TODO, "status": STATUS_TODO_SYNC, "label": sync["label"],
                "cause": sync["cause"], "remedy": sync["remedy"]}
    calibration = calibration_rule(calibrated, mire_videos, mire_synced)
    if calibration["state"] != CALIBRATION_PRESENT:
        remedy = REMEDY_SYNC_MIRE if calibration["remedy"] == REMEDY_SYNC else calibration["remedy"]
        return {"state": TAKE_TODO, "status": STATUS_TODO_CALIBRATION, "label": NO_CALIBRATION_LABEL,
                "cause": CAUSE_NO_CALIBRATION, "remedy": dict(remedy)}
    return {"state": TAKE_READY, "status": TAKE_READY, "label": TAKE_READY_LABEL,
            "cause": "", "remedy": dict(REMEDY_MEASURE)}


# ── Pastilles de la barre du haut : déduites de l'état, jamais recalculées ──
CHIP_DONE = "done"
CHIP_TODO = "todo"
CHIP_ACTIVE = "active"
CHIP_ACTIVE_WORD = "en cours"
CHIP_DONE_WORD = "fait"
CHIP_TODO_WORD = "À faire"


def chip_fields(state: str, label: str, *, active: bool, done_state: str) -> dict:
    """``state`` (en cours, fait, à faire), ``word`` (le mot au survol),
    ``ready`` (prise prête : bleu) et ``pending`` d'une pastille, lus dans la
    règle. Ouverte, une pastille qui reste à faire (prise à synchroniser,
    sans calibration…) garde son mot au lieu de « en cours » : l'ouvrir ne
    la rend pas prête (``pending``)."""
    done = state == done_state
    pending = active and not done and state != TAKE_READY
    if active:
        word = (label or CHIP_TODO_WORD) if pending else CHIP_ACTIVE_WORD
    else:
        word = CHIP_DONE_WORD if done else (label or CHIP_TODO_WORD)
    return {"state": CHIP_ACTIVE if active else (CHIP_DONE if done else CHIP_TODO),
            "word": word, "ready": not active and state == TAKE_READY, "pending": pending}
