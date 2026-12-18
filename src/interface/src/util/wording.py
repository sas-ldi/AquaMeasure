"""Accords des textes affichés : « 0 image », « 1 image », « 3 images ».

En français, 0 et 1 restent au singulier ; jamais de « (s) » à l'écran.
"""

from __future__ import annotations


def images_word(n: int) -> str:
    """« image » ou « images » selon le nombre (signe ignoré)."""
    return "image" if abs(int(n)) <= 1 else "images"


def decimal(value: float, digits: int) -> str:
    """Nombre affiché à la française : « 0,564 », jamais « 0.564 ».

    Affichage seulement : les exports CSV gardent le point décimal.
    """
    return f"{float(value):.{int(digits)}f}".replace(".", ",")


# Erreur de calibration : le même arrondi sur tous les écrans (lot R).
RMSE_DIGITS = 2


def plural(n: int, one: str, many: str = "") -> str:
    """« 0 observation », « 3 observations » (`many` par défaut : `one` + s)."""
    word = one if abs(int(n)) <= 1 else (many or f"{one}s")
    return f"{int(n)} {word}"


def duration_text(seconds: float) -> str:
    """« 45 s », « 2 min 10 s », « 1 h 05 min » : une durée écoulée ou restante."""
    total = max(0, int(round(float(seconds))))
    if total < 60:
        return f"{total} s"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} min {secs:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


# ── Décalage de synchronisation : une seule convention ─────────────────────
# Décalage = image droite - image gauche du même instant (flash, ou instant
# calé à la main ; `aquameasure.detect_flash`, `sync_frames.npy`). « +3 » : le
# même instant arrive 3 images plus tard dans la vidéo droite, la droite est
# en retard de 3 images ; « -3 » : elle est en avance. Tous les écrans
# (Synchronisation, panneau latéral, Calibration, Sessions, Importer) et les
# messages passent par ces trois fonctions (jeu du 07/12/2026 : « +3 images »
# en tête, « 3 images » sur la carte verte, « -3 » à la proposition).

def offset_text(delta: int) -> str:
    """« 0 image », « +1 image », « -14 images » : toujours signé."""
    delta = int(delta)
    if delta == 0:
        return "0 image"
    return f"{delta:+d} {images_word(delta)}"


def offset_sense(delta: int) -> str:
    """Le sens, en mots : « la droite est en retard de 3 images »."""
    delta = int(delta)
    if delta == 0:
        return "les deux vidéos sont calées sur la même image"
    word = "en retard" if delta > 0 else "en avance"
    return f"la droite est {word} de {abs(delta)} {images_word(delta)}"


def offset_label(delta: int) -> str:
    """Signe et sens ensemble : « +3 images (la droite est en retard de 3 images) »."""
    delta = int(delta)
    if delta == 0:
        return offset_text(delta)
    return f"{offset_text(delta)} ({offset_sense(delta)})"
