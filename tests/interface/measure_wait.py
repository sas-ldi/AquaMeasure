"""Aide commune des tests : attendre la fin de l'ouverture d'une prise.

Depuis le lot T (E11), entrer dans Mesure affiche l'onglet tout de suite et
ouvre les vidéos hors du fil de l'interface : `frameCount` ne vaut plus rien
juste après le changement d'onglet. Un test qui lit la paire ouverte attend
d'abord ici.
"""

from __future__ import annotations

import time

from PySide6.QtTest import QTest

OPEN_TIMEOUT_S = 15.0


def wait_measure_open(measure, timeout: float = OPEN_TIMEOUT_S) -> bool:
    """Attend la fin de l'ouverture en tâche de fond ; vrai si une paire est ouverte.

    `QTest.qWait` seul ne suffit pas : il garde la main sur l'interpréteur et
    le fil d'ouverture n'avance pas. La courte pause la lui rend.
    """
    def opening() -> bool:
        # Un contrôleur déjà détruit (fin de test) ne rend plus un booléen.
        return getattr(measure, "opening", False) is True

    end = time.monotonic() + timeout
    while opening() and time.monotonic() < end:
        time.sleep(0.005)
        QTest.qWait(5)
    # Le résultat d'une ouverture périmée arrive aussi : ses lecteurs sont rendus.
    QTest.qWait(1)
    count = getattr(measure, "frameCount", 0)
    return isinstance(count, int) and count > 0


def wait_measure_entry(app, timeout: float = OPEN_TIMEOUT_S) -> bool:
    """Attend la fin d'une entrée dans Mesure ; vrai si une paire est ouverte.

    Depuis le lot T5, entrer dans Mesure depuis la mire affiche d'abord la
    ligne d'attente : la vérification des vidéos de la prise, la copie de
    l'établi puis l'ouverture des vidéos s'enchaînent ensuite, chacune rendant
    la main à l'écran. `app` est l'`AppController`.
    """
    sessions, measure = app.sessions(), app.measure()
    end = time.monotonic() + timeout
    quiet_since = None
    while time.monotonic() < end:
        busy = (bool(getattr(sessions, "contextLoading", False))
                or bool(getattr(sessions, "checkingPairId", ""))
                or getattr(measure, "opening", False) is True)
        if busy:
            quiet_since = None
        elif getattr(measure, "frameCount", 0) > 0:
            break
        else:
            quiet_since = quiet_since or time.monotonic()
            if time.monotonic() - quiet_since > 0.5:
                break
        time.sleep(0.005)
        QTest.qWait(5)
    return wait_measure_open(measure, max(0.1, end - time.monotonic()))
