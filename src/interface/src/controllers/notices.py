"""Messages de retour affichés en bas de l'écran (lot B, « dire ce qui se passe »).

Un seul canal : `AppController.notified(kind, text, details)`, relayé par
`AppController.notify()`. Le QML (`NoticeHost`, hébergé par `Main.qml`) montre
un message à la fois, au-dessus de tout, sur toutes les pages.

- ``success`` et ``info`` partent seuls après quelques secondes ;
- ``warning`` et ``error`` restent jusqu'à ce qu'on les ferme.

Le texte est en français clair, sans jargon : il dit ce qui s'est passé et, s'il
y a lieu, ce qu'il faut faire. Les détails techniques vont dans ``details``.
"""

from __future__ import annotations

NOTICE_SUCCESS = "success"
NOTICE_INFO = "info"
NOTICE_WARNING = "warning"
NOTICE_ERROR = "error"
NOTICE_KINDS: tuple[str, ...] = (NOTICE_SUCCESS, NOTICE_INFO, NOTICE_WARNING, NOTICE_ERROR)

# Messages qui partent seuls (les autres attendent qu'on les ferme).
NOTICE_TRANSIENT: tuple[str, ...] = (NOTICE_SUCCESS, NOTICE_INFO)


def normalize_kind(kind: str) -> str:
    """Genre connu, ou ``info`` par défaut (un message n'est jamais perdu)."""
    value = str(kind or "").strip().lower()
    return value if value in NOTICE_KINDS else NOTICE_INFO


# R-ENREG : un réglage enregistré le dit d'une seule forme, « Enregistré »,
# bref, une fois par rafale de changements (`SAVED_GROUP_MS` sans nouvelle
# écriture). `SettingsController` porte le signal ; tout autre contrôleur de
# réglages appelle `report_saved()` après avoir écrit.
SAVED_TEXT = "Enregistré"
SAVED_GROUP_MS = 600

_saved_sink = None


def set_saved_sink(callback) -> None:
    """Branche `report_saved` sur le contrôleur de réglages vivant."""
    global _saved_sink
    _saved_sink = callback


def report_saved() -> None:
    """Un réglage persistant vient d'être écrit sur le disque."""
    if _saved_sink is None:
        return
    try:
        _saved_sink()
    except RuntimeError:
        # Contrôleur détruit (fermeture, tests) : rien à dire.
        set_saved_sink(None)
