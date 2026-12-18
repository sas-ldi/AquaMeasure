"""Traducteur d'erreurs commun (règle R-ERREUR, lot T).

Un message technique brut (OpenCV, Python, système) n'arrive jamais à
l'écran : calibration, synchronisation, ouverture et import passent par
`human_error`, qui rend une cause en mots et un remède. Le détail technique
reste au journal, chez l'appelant.
"""

from __future__ import annotations

import re

GENERIC_CAUSE = "Une erreur inattendue s'est produite"
GENERIC_REMEDY = "Réessayez ; si cela recommence, le détail est dans le journal."

# (motif cherché dans le texte de l'erreur, cause, remède), du plus précis
# au plus général. Ajouter ici, jamais dans un écran.
_RULES: tuple[tuple[str, str, str], ...] = (
    (r"insufficient memory|out of memory|memoryerror|bad_alloc|failed to allocate",
     "Mémoire insuffisante",
     "Fermez d'autres applications puis relancez."),
    (r"no space left|disk full|espace insuffisant",
     "Disque plein",
     "Libérez de la place sur le disque puis relancez."),
    (r"partial file|moov atom not found|invalid data found|truncated",
     "Vidéo incomplète",
     "La copie ou le téléchargement a été interrompu : recopiez la vidéo."),
    (r"cannot open video|could not open|can't open",
     "Vidéo illisible",
     "Le fichier est abîmé ou son format n'est pas lu : recopiez la vidéo depuis la caméra."),
    (r"permission denied|access is denied|accès refusé",
     "Accès refusé au fichier",
     "Vérifiez que le fichier n'est pas ouvert ailleurs et que le dossier est accessible."),
    (r"no such file|cannot find|introuvable|filenotfounderror",
     "Fichier introuvable",
     "Le fichier a été déplacé ou renommé : reliez-le depuis la session."),
)


def human_error(exc_or_text: object) -> tuple[str, str]:
    """Rend `(cause, remède)` en mots pour une exception ou un texte d'erreur."""
    if isinstance(exc_or_text, BaseException):
        text = f"{type(exc_or_text).__name__}: {exc_or_text}"
    else:
        text = str(exc_or_text or "")
    low = text.lower()
    for pattern, cause, remedy in _RULES:
        if re.search(pattern, low):
            return cause, remedy
    return GENERIC_CAUSE, GENERIC_REMEDY


def human_error_text(exc_or_text: object) -> str:
    """La même chose en une phrase : « Cause : remède »."""
    cause, remedy = human_error(exc_or_text)
    return f"{cause} : {remedy[0].lower()}{remedy[1:]}" if remedy else cause
