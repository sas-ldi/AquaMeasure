"""Fils de calcul (modèles IA, calibration, synchronisation) : jamais détruits en marche.

Un `QThread` détruit pendant qu'il tourne tue le processus : Qt écrit
« QThread: Destroyed while thread is still running » puis appelle `qFatal`,
donc `abort()`, que Windows termine par un fast-fail 0xC0000409, sans trace
Python ni faulthandler. Ces fils étaient tenus par leur contrôleur ou leur
service : la fin de `main()` les détruisait avec lui. Fermer la fenêtre
pendant une détection, avec le suivi activé (sa boucle ne s'arrête jamais
d'elle-même), pendant une calibration ou une synchronisation plantait à la
sortie (banc en vraie fenêtre, 30/11/2026).

La règle : ces fils n'ont pas de parent Qt. Ce registre les garde en vie
jusqu'à leur fin, quel que soit le sort de qui les a lancés.

Fermeture bornée (décision du 30/11/2026) : à `aboutToQuit`, chaque fil
reçoit sa demande d'arrêt (`request_stop`), sans attendre. `main()` appelle
ensuite `finish_close` : au plus `CLOSE_WAIT_S` secondes depuis la demande,
avec une petite fenêtre qui dit ce qui s'arrête. Au-delà, `abandon` sort du
processus sans détruire les fils (`os._exit`) : plus de processus qui survit
sans limite à sa fenêtre, et plus de plantage. Ce qui ne s'interrompt pas
(chargement de Fishial, calcul stéréo d'OpenCV) est coupé à ce moment ; la
calibration protège ses fichiers elle-même (`calib_service`).
"""

from __future__ import annotations

import atexit
import os
import sys
import threading
import time
from typing import Callable

from PySide6.QtCore import QCoreApplication, QEventLoop, QThread, QTimer

# Attente maximale à la fermeture, depuis la demande d'arrêt. Mesures sur le
# PC de développement : chargement à froid de Fishial 7,75 s (le plus long
# des calculs qui ne s'interrompent pas et qui finissent d'eux-mêmes),
# détection interrompue entre deux cadres (~1 s par cadre sur processeur),
# suivi arrêté et dernier lot écrit en moins d'une seconde, synchronisation
# arrêtée à l'image suivante. 15 s laissent finir un chargement normal, même
# sur un PC deux fois plus lent, sans laisser la personne attendre.
CLOSE_WAIT_S = 15.0
# La fenêtre « Fermeture… » ne s'affiche que si l'arrêt n'est pas immédiat.
NOTICE_DELAY_S = 0.3

_lock = threading.Lock()
# (fil, geste d'arrêt, ce qu'il fait) ; geste par défaut `requestInterruption`.
_threads: list[tuple[QThread, Callable[[], None] | None, str]] = []
# Fils finis, gardés jusqu'au prochain tour de la boucle d'événements.
_retired: list[QThread] = []
_HOOK_PROPERTY = "_aquameasureModelThreadsHooked"
# Instant de la demande d'arrêt de la fermeture (time.monotonic), ou None.
_close_started: float | None = None
# Fils à qui l'arrêt a déjà été demandé (id) : un fil lancé après la demande
# la reçoit aussi, une seule fois.
_asked: set[int] = set()
# Ordre de ce qu'on nomme quand plusieurs fils tournent : le plus lourd de
# conséquences d'abord.
_LABEL_PRIORITY = ("la calibration", "la synchronisation", "la détection", "le suivi")


def _release_retired(batch: list[QThread]) -> None:
    # Seulement ce lot : un fil retiré plus tard a peut-être encore des
    # signaux en file derrière ce QTimer.
    with _lock:
        _retired[:] = [worker for worker in _retired
                       if not any(worker is done for done in batch)]


def _prune_locked() -> None:
    # Seul le fil d'interface appelle ceci. Lâcher la dernière référence d'un
    # fil fini détruit son objet C++ (sûr une fois `run` rendu) et, avec lui,
    # ses signaux encore en file vers des lambdas : on attend donc un tour de
    # boucle, les événements postés avant ce QTimer passent d'abord.
    # Un seul relevé : un fil qui finirait entre deux lectures serait lâché
    # sans passer par `_retired`.
    done = [entry[0].isFinished() for entry in _threads]
    finished = [entry[0] for entry, over in zip(_threads, done) if over]
    if not finished:
        return
    _threads[:] = [entry for entry, over in zip(_threads, done) if not over]
    _retired.extend(finished)
    if QCoreApplication.instance() is not None:
        QTimer.singleShot(0, lambda batch=finished: _release_retired(batch))


def _hook_quit() -> None:
    app = QCoreApplication.instance()
    if app is None or app.property(_HOOK_PROPERTY):
        return
    app.setProperty(_HOOK_PROPERTY, True)
    app.aboutToQuit.connect(request_stop)


def keep(worker: QThread, stop: Callable[[], None] | None = None, label: str = "") -> QThread:
    """Inscrit `worker` (sans parent Qt) avant son `start()`.

    `stop` demande l'arrêt (par exemple `TrackingWorker.stop`) ; sans lui,
    `requestInterruption`. `label` dit ce qu'il fait, avec son article
    (« la détection ») : la fenêtre de fermeture le nomme. Rend `worker`.
    """
    if worker.parent() is not None:
        # Un parent le détruirait avec lui, en marche : c'est le plantage.
        worker.setParent(None)
    with _lock:
        _prune_locked()
        _threads.append((worker, stop, label))
    _hook_quit()
    return worker


def running() -> int:
    """Nombre de fils inscrits encore en marche."""
    with _lock:
        return sum(1 for worker, _stop, _label in _threads if worker.isRunning())


def running_labels() -> list[str]:
    """Ce que font les fils encore en marche, le plus lourd d'abord."""
    with _lock:
        labels = [label or "un calcul" for worker, _stop, label in _threads
                  if worker.isRunning()]
    unique = list(dict.fromkeys(labels))
    rank = {label: i for i, label in enumerate(_LABEL_PRIORITY)}
    return sorted(unique, key=lambda label: rank.get(label, len(rank)))


def _ask_stop(entries, once: bool = False) -> None:
    for worker, stop, _label in entries:
        if worker.isFinished():
            continue
        if once:
            if id(worker) in _asked:
                continue
            _asked.add(id(worker))
        try:
            (stop or worker.requestInterruption)()
        except Exception:  # noqa: BLE001 - l'attente qui suit reste due
            worker.requestInterruption()


def request_stop() -> None:
    """Fermeture : demande à chaque fil de s'arrêter, sans attendre.

    Branchée sur `aboutToQuit`. Le délai de `finish_close` part d'ici.
    """
    global _close_started
    if _close_started is None:
        _close_started = time.monotonic()
    with _lock:
        entries = list(_threads)
    _ask_stop(entries, once=True)


def close_requested() -> bool:
    return _close_started is not None


def stop_all(timeout_s: float | None = None) -> bool:
    """Demande l'arrêt de chaque fil inscrit, puis l'attend (tests, outils).

    Sans `timeout_s`, attend sans limite. Rend True quand plus aucun fil ne
    tourne. L'application, elle, passe par `finish_close`, borné.
    """
    with _lock:
        entries = list(_threads)
    _ask_stop(entries)
    deadline = None if timeout_s is None else time.monotonic() + max(0.0, timeout_s)
    for worker, _stop, _label in entries:
        while not worker.isFinished():
            if deadline is None:
                step = 500
            else:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                step = max(1, min(500, int(remaining * 1000)))
            if worker.wait(step):
                break
    with _lock:
        _prune_locked()
        return not any(worker.isRunning() for worker, _stop, _label in _threads)


def _of(label: str) -> str:
    """« de » contracté : « du chargement », « de la détection », « de l'analyse »."""
    if label.startswith("le "):
        return "du " + label[3:]
    if label.startswith("les "):
        return "des " + label[4:]
    return "de " + label


def notice_text(labels: list[str]) -> tuple[str, str]:
    """Titre et détail de la fenêtre de fermeture."""
    what = labels[0] if labels else "un calcul"
    title = f"Fermeture : arrêt {_of(what)} en cours…"
    if "la calibration" in labels:
        detail = "La calibration interrompue n'est pas enregistrée : la précédente reste en place."
    else:
        detail = "AquaMeasure se ferme dès que c'est fini."
    return title, detail


def make_notice(engine, budget_s: float = CLOSE_WAIT_S):
    """Fenêtre `ClosingNotice` (cachée), ou None sans moteur QML.

    Sert à la fermeture et à la relance qui attend la fin d'une fermeture.
    """
    if engine is None:
        return None
    try:
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlComponent

        component = QQmlComponent(engine)
        component.setData(b"import AquaMeasure\nClosingNotice {}\n", QUrl("inline:fermeture.qml"))
        # Le module se charge en tâche de fond : `create` rendrait None.
        app = QCoreApplication.instance()
        until = time.monotonic() + 3.0
        while component.isLoading() and app is not None and time.monotonic() < until:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        notice = component.create()
        if notice is None:
            print("[AquaMeasure] Fenêtre de fermeture : "
                  + "; ".join(e.toString() for e in component.errors()), file=sys.stderr, flush=True)
            return None
        notice.setProperty("budgetMs", int(budget_s * 1000))
        notice._component = component  # garde le composant en vie
        return notice
    except Exception as exc:  # noqa: BLE001 - la fermeture passe avant la fenêtre
        print(f"[AquaMeasure] Fenêtre de fermeture : {exc}", file=sys.stderr, flush=True)
        return None


def finish_close(engine=None, budget_s: float = CLOSE_WAIT_S, on_notice=None) -> bool:
    """Après `app.exec()` : attend les fils au plus `budget_s` depuis la demande.

    Affiche la fenêtre « Fermeture : arrêt de … en cours… » (moteur QML
    `engine`) si l'arrêt n'est pas immédiat. Rend True quand plus rien ne
    tourne ; False si le délai est dépassé (voir `abandon`). `on_notice`
    reçoit la fenêtre une fois affichée (banc, captures).
    """
    request_stop()
    deadline = _close_started + max(0.0, budget_s)
    notice = None
    tried = False
    app = QCoreApplication.instance()
    # La fenêtre principale peut rester affichée (« Redémarrer » quitte sans
    # la fermer) : cachée, et clavier/souris ignorés pendant l'attente, rien
    # ne peut lancer un nouveau calcul.
    try:
        from PySide6.QtGui import QGuiApplication

        for window in QGuiApplication.topLevelWindows():
            window.hide()
    except Exception:  # noqa: BLE001 - jamais bloquant
        pass
    flags = QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
    while running():
        request_stop()  # un fil lancé entre-temps reçoit aussi l'arrêt
        now = time.monotonic()
        if now >= deadline:
            break
        if not tried and now - _close_started >= NOTICE_DELAY_S:
            tried = True
            notice = make_notice(engine, budget_s)
            if notice is not None:
                title, detail = notice_text(running_labels())
                notice.setProperty("heading", title)
                notice.setProperty("detail", detail)
                notice.setProperty("visible", True)
                if on_notice is not None:
                    on_notice(notice)
        elif notice is not None:
            title, detail = notice_text(running_labels())
            notice.setProperty("heading", title)
            notice.setProperty("detail", detail)
        if notice is not None:
            notice.setProperty("elapsedMs", (time.monotonic() - _close_started) * 1000.0)
        if app is not None:
            app.processEvents(flags, 50)
        with _lock:
            alive = [w for w, _s, _l in _threads if w.isRunning()]
        if alive:
            alive[0].wait(50)
    if notice is not None:
        notice.setProperty("visible", False)
        if app is not None:
            app.processEvents()
        notice.deleteLater()
    done = running() == 0
    with _lock:
        _prune_locked()
    return done


def abandon(code: int = 0) -> None:
    """Sort du processus sans détruire les fils encore en marche.

    Seul moyen de ne pas planter quand un calcul ne s'interrompt pas : la
    destruction normale de l'interpréteur détruirait leurs `QThread`. Les
    gestes de fermeture (`aboutToQuit` : base, sauvegarde) sont déjà faits.
    """
    labels = ", ".join(running_labels()) or "un calcul"
    print(f"[AquaMeasure] Fermeture : {labels} n'a pas fini en {CLOSE_WAIT_S:.0f} s, "
          "sortie sans l'attendre.", file=sys.stderr, flush=True)
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(code)


def _at_exit() -> None:
    # Filet de sécurité hors de `main()` (tests, outils) : attendre, puis ne
    # jamais laisser l'interpréteur détruire un fil en marche.
    if not running():
        return
    if _close_started is not None:
        budget = max(0.0, _close_started + CLOSE_WAIT_S - time.monotonic())
    else:
        budget = CLOSE_WAIT_S
    if not stop_all(budget):
        abandon(1)


atexit.register(_at_exit)
