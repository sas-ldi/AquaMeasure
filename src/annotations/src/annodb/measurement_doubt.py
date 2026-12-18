"""Doute d'une longueur mesurée : la règle unique, sans Qt.

Déplacé de `interface/src/backend/measure_service.py` le 29/11/2026
(recette finale) : le bilan de session (`session_summary`) devait lire la
MÊME règle que la fiche et le registre pour marquer, compter à part et
exclure des statistiques une longueur douteuse. `measure_service` réexporte
tous ces noms : ses appelants n'ont pas changé.

Seule dépendance : la bibliothèque standard.
"""

from __future__ import annotations

# Clé de la trace dans `spatial_annotations.geometry_json`, la même que
# `fish_annotate.MEASUREMENT_CHECK_KEY` qui l'écrit (un test garde l'accord).
MEASUREMENT_CHECK_KEY = "measurement_check"

# ── Contrôles d'une mesure (recette du 29/11/2026) ─────────────────────────
# 92 926 mm et 590 mm avaient été enregistrés sans un mot, avec 126 à 156 px
# d'écart vertical entre le point gauche et le point droit d'une même
# extrémité. Ces contrôles n'interdisent rien : ils disent le doute, la
# personne confirme et la mesure en garde la trace.
#
# Contrôle épipolaire. Après rectification, un même point du poisson est sur
# la MÊME ligne dans les deux vues, à l'erreur de calibration près (erreur
# moyenne de reprojection de la session, 0,3 à 1 px pour une bonne mire).
# S'y ajoute le pointé : un clic soigneux tombe à 2 ou 3 px du museau ou de
# la fourche dans chaque vue, soit jusqu'à 6 px d'écart entre les deux.
# Tolérance : 8 px, ou 5 fois l'erreur de calibration si elle est plus forte
# (une mire médiocre à 2 px donne 10 px). Les 126 px de la recette en sont à
# plus de quinze fois.
EPIPOLAR_MIN_TOLERANCE_PX = 8.0
EPIPOLAR_CALIBRATION_FACTOR = 5.0
# Vraisemblance. Aucun réglage de longueur n'existe : plage fixe, qui couvre
# du juvénile de 2 cm au mérou ou au requin de récif de 2 m vus en plongée.
# En dessous, le pointé ne se distingue plus du bruit ; au-delà, ce n'est pas
# un poisson de récif filmé à quelques mètres.
PLAUSIBLE_LENGTH_MM = (15.0, 2000.0)

# Codes des doutes, repris dans la trace enregistrée avec la mesure.
CHECK_EPIPOLAR = "epipolar"
CHECK_LENGTH = "length"
CHECK_CALIBRATION = "calibration"
# Version des règles, gardée dans la trace : un seuil qui change plus tard ne
# rend pas illisibles les doutes déjà enregistrés.
MEASURE_CHECK_VERSION = 1


def epipolar_tolerance_px(calibration_error_px: float | None) -> float:
    """Écart vertical toléré entre le point gauche et le point droit (px)."""
    if calibration_error_px is None or calibration_error_px <= 0:
        return EPIPOLAR_MIN_TOLERANCE_PX
    return max(EPIPOLAR_MIN_TOLERANCE_PX,
               EPIPOLAR_CALIBRATION_FACTOR * float(calibration_error_px))


def _mm_text(mm: float) -> str:
    """« 92 926 mm », « 590 mm », « 12,5 mm » : lisible d'un coup d'œil."""
    value = float(mm)
    if abs(value) >= 100 or value == int(value):
        return f"{value:,.0f}".replace(",", " ") + " mm"
    return f"{value:.1f}".replace(".", ",") + " mm"


def _epipolar_reason(label: str, index: int, gap: float, tolerance: float) -> dict:
    """Doute épipolaire d'un point (A ou B), en mots de qui mesure."""
    return {
        "code": CHECK_EPIPOLAR,
        "point": label,
        "index": index,
        "gap_px": round(float(gap), 1),
        "text": (f"Les points {label} ne désignent pas le même endroit sur les "
                 f"deux vues : écart de {float(gap):.0f} px (tolérance {tolerance:.0f} px)."),
        "gesture": (f"Reprenez le point {label} sur la vue droite, sur la même "
                    f"ligne que celui de gauche."),
    }


def _length_reason(length_mm: float,
                   plausible_mm: tuple[float, float] = PLAUSIBLE_LENGTH_MM) -> dict | None:
    """Doute de vraisemblance d'une longueur, ou None si elle est plausible."""
    low, high = plausible_mm
    if not length_mm or float(length_mm) <= 0 or low <= float(length_mm) <= high:
        return None
    return {
        "code": CHECK_LENGTH,
        "text": (f"Longueur de {_mm_text(length_mm)} hors de la plage plausible "
                 f"({_mm_text(low)} à {_mm_text(high)})."),
        "gesture": "Vérifiez les quatre points avant d'enregistrer.",
    }


def check_measurement(points, length_mm: float, *,
                      calibration_error_px: float | None = None,
                      plausible_mm: tuple[float, float] = PLAUSIBLE_LENGTH_MM,
                      calibration_mismatch: str = "") -> dict:
    """Doutes d'une mesure stéréo, en mots de la personne qui mesure.

    `points` : ((xA, yA) gauche, (xB, yB) gauche, (xA, yA) droite,
    (xB, yB) droite), en pixels de MESURE (rectifiés). Rend un dictionnaire
    sérialisable : `doubtful`, `reasons` (code, texte, geste, et pour
    l'épipolaire le point et l'écart), `tolerance_px`, `gaps_px`, les bornes
    et la version des règles. Rien n'est bloqué ici.
    """
    tolerance = epipolar_tolerance_px(calibration_error_px)
    reasons: list[dict] = []
    gaps: dict[str, float] = {}
    left_a, left_b, right_a, right_b = points
    for label, left, right, index in (("A", left_a, right_a, 0), ("B", left_b, right_b, 1)):
        gap = abs(float(left[1]) - float(right[1]))
        gaps[label] = round(gap, 1)
        if gap > tolerance:
            reasons.append(_epipolar_reason(label, index, gap, tolerance))
    length_reason = _length_reason(length_mm, plausible_mm)
    if length_reason:
        reasons.append(length_reason)
    low, high = plausible_mm
    if calibration_mismatch:
        reasons.append({
            "code": CHECK_CALIBRATION,
            "text": calibration_mismatch,
            "gesture": "Refaites la calibration à la résolution de ces vidéos.",
        })
    return {
        "doubtful": bool(reasons),
        "reasons": reasons,
        "tolerance_px": round(tolerance, 1),
        "gaps_px": gaps,
        "plausible_mm": [float(low), float(high)],
        "calibration_error_px": (
            None if calibration_error_px is None or calibration_error_px < 0
            else round(float(calibration_error_px), 3)),
        "length_mm": round(float(length_mm), 1),
        "version": MEASURE_CHECK_VERSION,
    }


# ── Longueur automatique par cadre (lot T) ─────────────────────────────────
# La mesure automatique prend les deux bouts du cadre, souvent posés sur
# l'eau ou le fond, et cherche chacun à droite séparément, dans une vignette
# de 16 px, sans vérifier que les deux réponses vont ensemble : sur une zone
# unie la meilleure ressemblance tombe au hasard, un bout à 0,5 m, l'autre à
# 9 m, et la « longueur » est leur écart de distance (80 longueurs sur 239
# au-delà de 600 mm, jusqu'à 8,7 m, essai Madagascar). Le contrôle épipolaire
# ne voit rien : le point droit est cherché sur la ligne du point gauche.
# Les deux bouts d'un même poisson sont presque à la même distance de la
# caméra : au-delà de cette pente (écart de distance / écart dans l'image),
# l'appariement est incohérent et la longueur n'est pas proposée.
AUTO_DEPTH_SLOPE_MAX = 1.0
CHECK_AUTO_PAIRING = "auto_pairing"
AUTO_GESTURE = "Placez les quatre points à la main."


def auto_length_refusal(end_a_mm, end_b_mm, length_mm: float, *,
                        plausible_mm: tuple[float, float] = PLAUSIBLE_LENGTH_MM) -> dict | None:
    """Pourquoi une longueur automatique n'est pas proposée, ou None.

    `end_a_mm`, `end_b_mm` : les deux bouts triangulés (x, y, z) en mm, repère
    de la caméra gauche. Même forme de raison que `check_measurement`.
    """
    try:
        ax, ay, az = (float(v) for v in tuple(end_a_mm)[:3])
        bx, by, bz = (float(v) for v in tuple(end_b_mm)[:3])
        length = float(length_mm)
    except (TypeError, ValueError):
        return {"code": CHECK_AUTO_PAIRING, "gesture": AUTO_GESTURE,
                "text": "Mesure automatique impossible sur ce cadre."}
    depth_gap = abs(az - bz)
    lateral = ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
    if depth_gap > AUTO_DEPTH_SLOPE_MAX * lateral:
        return {
            "code": CHECK_AUTO_PAIRING,
            "depth_gap_mm": round(depth_gap, 1),
            "text": ("Mesure automatique écartée : les deux bouts du cadre ne sont pas "
                     f"trouvés à la même distance ({_mm_text(round(az))} et {_mm_text(round(bz))})."),
            "gesture": AUTO_GESTURE,
        }
    reason = _length_reason(length, plausible_mm)
    if reason or length <= 0:
        return {
            "code": CHECK_LENGTH,
            "text": ("Mesure automatique écartée : "
                     + (reason["text"][0].lower() + reason["text"][1:] if reason
                        else "aucune longueur trouvée.")),
            "gesture": AUTO_GESTURE,
        }
    return None


# ── Doute d'une longueur déjà en base ──────────────────────────────────────
# Les contrôles ci-dessus ne jouent qu'au moment de mesurer. Une longueur
# enregistrée avant eux (92 926,3 mm de la recette du 29/11/2026) s'affichait
# sans un mot. Elle est relue à chaque affichage, sans rien réécrire : la
# vraisemblance toujours, l'écart entre les vues quand la trace garde les
# écarts mesurés (les points eux-mêmes ne sont pas en base), la calibration
# telle que la trace l'a notée. Seul un geste de la personne (« Garder cette
# longueur ») écrit une confirmation.
LENGTH_MATCH_MM = 0.051  # la trace arrondit la longueur au dixième


def _trace_matches(length_mm: float, trace: dict) -> bool:
    """La trace parle bien de CETTE longueur (pas d'une valeur d'avant)."""
    try:
        return abs(float(trace.get("length_mm")) - float(length_mm)) <= LENGTH_MATCH_MM
    except (TypeError, ValueError):
        return False


def stored_measurement_doubt(length_mm, trace: dict | None = None, *,
                             plausible_mm: tuple[float, float] = PLAUSIBLE_LENGTH_MM) -> dict:
    """Doute d'une longueur enregistrée, relu à l'affichage.

    Rend `doubtful` (doute non confirmé, à montrer en alerte), `confirmed`
    (gardée malgré un doute : plus d'alerte, la trace reste lisible),
    `confirmed_by`, `reasons` (même forme que `check_measurement`), `text`
    (les raisons, une par ligne) et `tooltip` (la phrase de l'infobulle du
    registre, vide sans doute). Ne lit ni n'écrit la base.
    """
    try:
        mm = float(length_mm or 0.0)
    except (TypeError, ValueError):
        mm = 0.0
    trace = dict(trace) if isinstance(trace, dict) else {}
    empty = {"doubtful": False, "confirmed": False, "confirmed_by": "",
             "reasons": [], "text": "", "tooltip": ""}
    if mm <= 0:
        return empty
    same = _trace_matches(mm, trace)
    reasons: list[dict] = []
    gaps = trace.get("gaps_px") if same else None
    if isinstance(gaps, dict):
        calib = trace.get("calibration_error_px")
        tolerance = epipolar_tolerance_px(
            float(calib) if isinstance(calib, (int, float)) else None)
        for label, index in (("A", 0), ("B", 1)):
            gap = gaps.get(label)
            if isinstance(gap, (int, float)) and float(gap) > tolerance:
                reasons.append(_epipolar_reason(label, index, float(gap), tolerance))
    length_reason = _length_reason(mm, plausible_mm)
    if length_reason:
        reasons.append(length_reason)
    if same:
        reasons.extend(dict(r) for r in (trace.get("reasons") or [])
                       if isinstance(r, dict) and r.get("code") == CHECK_CALIBRATION)
    who = str(trace.get("confirmed_by") or "").strip() if same else ""
    confirmed = same and bool(trace.get("doubtful")) and (
        trace.get("confirmed") is True or bool(who))
    if confirmed:
        kept = [dict(r) for r in (trace.get("reasons") or []) if isinstance(r, dict)]
        reasons = kept or reasons
    text = "\n".join(str(r.get("text", "")) for r in reasons if r.get("text"))
    if not text:
        return empty
    if confirmed:
        lead = (f"Longueur gardée malgré un doute, confirmé par {who} :" if who
                else "Longueur gardée malgré un doute :")
    else:
        lead = "Longueur douteuse :"
    return {
        "doubtful": not confirmed,
        "confirmed": confirmed,
        "confirmed_by": who,
        "reasons": reasons,
        "text": text,
        "tooltip": lead + "\n" + text,
    }


def confirmed_stored_check(length_mm: float, trace: dict | None, doubt: dict, *,
                           confirmed_by: str, confirmed_at: str) -> dict:
    """Trace à écrire quand la personne garde une longueur douteuse déjà en
    base : la trace d'avant (écarts, calibration), les raisons relues, et qui
    a confirmé, quand. Même forme que la trace écrite à la mesure."""
    check = dict(trace) if isinstance(trace, dict) and _trace_matches(length_mm, trace) else {}
    low, high = PLAUSIBLE_LENGTH_MM
    check.setdefault("plausible_mm", [float(low), float(high)])
    check.update(
        doubtful=True,
        reasons=[dict(r) for r in doubt.get("reasons") or []],
        length_mm=round(float(length_mm), 1),
        version=MEASURE_CHECK_VERSION,
        confirmed=True,
        confirmed_at=confirmed_at,
        confirmed_by=confirmed_by,
        # Confirmée à la relecture, pas au moment de mesurer.
        confirmed_on_review=True,
    )
    return check


def length_doubt(length_mm, trace: dict | None = None) -> dict:
    """Doute d'une longueur pour le BILAN : `stored_measurement_doubt`, plus
    `flagged`, vrai pour toute longueur douteuse, confirmée (« gardée quand
    même ») ou non. Le bilan la marque, la compte à part et l'exclut par
    défaut de ses statistiques : la garder valait pour l'enregistrer, pas
    pour la mêler à la moyenne."""
    doubt = stored_measurement_doubt(length_mm, trace)
    doubt["flagged"] = bool(doubt.get("doubtful") or doubt.get("confirmed"))
    return doubt


# ── Doute d'une longueur dans les exports CSV ──────────────────────────────
CSV_DOUBT_FIELDS = ["measurement_doubtful", "measurement_doubt_reason"]
CSV_DOUBT_DESCRIPTIONS = {
    "measurement_doubtful": (
        "1 si la longueur est douteuse (gardée ou non malgré le doute), 0 si elle ne l'est pas, "
        "vide sans longueur ; le bilan exclut ces longueurs de ses statistiques, faites de même"),
    "measurement_doubt_reason": (
        "Pourquoi la longueur est douteuse, et qui l'a gardée malgré le doute ; vide sinon"),
}


def csv_doubt_values(length_mm, geometry_json) -> dict:
    """Colonnes du doute d'une longueur pour `session.csv` : la règle du
    bilan (`length_doubt`, `flagged`), relue sur la trace gardée dans
    `geometry_json`."""
    import json

    try:
        mm = float(length_mm) if length_mm is not None else 0.0
    except (TypeError, ValueError):
        mm = 0.0
    if mm <= 0:
        return {"measurement_doubtful": None, "measurement_doubt_reason": None}
    try:
        geometry = json.loads(geometry_json or "{}")
    except (TypeError, ValueError):
        geometry = {}
    trace = geometry.get(MEASUREMENT_CHECK_KEY) if isinstance(geometry, dict) else None
    doubt = length_doubt(mm, trace if isinstance(trace, dict) else None)
    flagged = bool(doubt.get("flagged"))
    reason = " ".join(str(doubt.get("tooltip") or "").split()) if flagged else ""
    return {"measurement_doubtful": int(flagged), "measurement_doubt_reason": reason or None}
