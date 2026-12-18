"""Tracking poisson exécuté hors du thread d'interface.

Trois garanties que l'appel direct depuis un Slot ne donnait pas :

- ByteTrack ne reçoit jamais de frames dans le désordre. Un saut dans la
  timeline réinitialise explicitement son état plutôt que de le laisser
  associer des positions incohérentes (première cause des décrochages).
- les demandes de frame sont fusionnées : pendant un scrub, seule la dernière
  position demandée est calculée.
- l'écriture en base se fait par lots, pas une transaction par frame.

Le suivi d'UN poisson (« Suivre le poisson », `request_follow`) ne passe plus
par ByteTrack depuis décembre 2026 : sur processeur, YOLOv12x mettait 244 s
pour un court passage et décrochait au bout de 9 images. Il part du cadre posé
par la personne et suit ce poisson seul (`fish_track.SingleFishFollower`,
plusieurs dizaines d'images par seconde). Une image n'est gardée que confirmée
par le détecteur ; quand le poisson est perdu, le suivi s'arrête net sur la
dernière image sûre et le dit. Mesures : design/retours-terrain-2026-10/
24-suivi-rapide.md.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Any, Callable

import numpy as np
from PySide6.QtCore import QThread, Signal

from src.backend.frame_reader import SequentialFrameReader

# Seuil volontairement haut : sur une scène chargée une frame produit déjà
# 30 lignes. Le retour au repos déclenche de toute façon un flush, donc en
# usage interactif rien n'attend ce seuil.
_FLUSH_EVERY = 1500
_PROGRESS_EVERY = 10

# Le suivi d'un poisson calcule plusieurs dizaines d'images par seconde :
# l'interface n'en reçoit qu'une par dixième de seconde (elle déplace la
# vidéo à chaque position reçue).
_FOLLOW_PROGRESS_MIN_S = 0.1

# Origine des positions en base (`track_samples.origin`) : le cadre posé par
# la personne n'est jamais réécrit par un calcul (`add_track_samples_bulk`).
ORIGIN_AUTO = "auto"
ORIGIN_KEYFRAME = "keyframe"

# Ce que dit l'arrêt du suivi, l'heure de l'image en tête.
# Plus aucun cadre ne relance le trajet (lot U) : il s'arrête là, et la ligne
# de la fiche dit jusqu'où il va.
FOLLOW_LOST_MESSAGE = "Poisson perdu à {clock} : le trajet s'arrête là."
FOLLOW_UNREADABLE_MESSAGE = "Image illisible à {clock} : le trajet s'arrête là."
FOLLOW_TWINS_MESSAGE = "Deux poissons semblables à {clock} : le trajet s'arrête là."
# Le passage a rejoint l'image clé suivante, posée plus tôt par la personne.
FOLLOW_JOINED_MESSAGE = "Raccordé à votre cadre de {clock} : la suite est gardée."
# Suivi prolongé : le passage a rejoint une position calculée d'un suivi
# d'avant (pas un cadre posé par la personne) ; il dit où reprendre, après la
# dernière image de ce suivi.
FOLLOW_JOINED_EXISTING_MESSAGE = (
    "Rejoint le suivi existant à l'image {frame} : reprenez après l'image {resume}."
)
# Même raccord, mais ce suivi d'avant a un trou plus loin : on reprend à sa
# première image manquante, pas après sa dernière image.
FOLLOW_JOINED_HOLE_MESSAGE = (
    "Rejoint le suivi existant à l'image {frame} : reprenez à l'image {resume}."
)
# Images retirées par requête quand « Annuler » défait un suivi prolongé
# (limite de variables d'une requête SQLite).
_TRIM_CHUNK = 500


class _PersistenceError(RuntimeError):
    def __init__(self, generation: int, message: str):
        super().__init__(message)
        self.generation = int(generation)


class TrackingWorker(QThread):
    """Boucle de tracking pilotée par une file de commandes."""

    frameTracked = Signal(int, int, list)
    trackerReset = Signal(int, int)
    rangeProgress = Signal(int, int, int)
    rangeFinished = Signal(int, int, int)
    followProgress = Signal(int, int, dict)
    followLost = Signal(int, int, str)
    followFinished = Signal(int, int, int)
    # Passage arrêté sur l'image clé suivante (génération, image clé, phrase).
    followJoined = Signal(int, int, str)
    videoOpened = Signal(int, int, int, int)
    failed = Signal(int, str)
    persistenceFinished = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._queue: queue.Queue[tuple] = queue.Queue()
        self._stop = threading.Event()
        self._command_lock = threading.Lock()
        self._command_generation = 0
        self._executing_cancel: threading.Event | None = None
        self._pending_long_cancel: threading.Event | None = None

        self._video_path = ""
        self._conf = 0.25
        self._tracker_cfg = "bytetrack.yaml"
        self._persist_db = False
        self._project = "madagascar_measure"
        self._transform: Callable[[np.ndarray], np.ndarray] | None = None

        self._model = None
        self._imgsz = 0
        self._reader: SequentialFrameReader | None = None
        self._last_frame = -1
        self._id_offset = 0
        self._max_seen_id = 0

        self._frame_tracks: dict[int, list[dict[str, Any]]] = {}
        self._pending_rows: list[tuple] = []
        # Corrections par image clé en attente d'écriture :
        # (piste, première image remplacée, image clé suivante ou None).
        self._pending_discards: list[tuple[int, int, int | None]] = []
        # Images clés (cadres posés par la personne), par piste.
        self._keyframes: dict[int, set[int]] = {}
        # Suivi demandé (génération) -> (piste, dernière image sûre gardée).
        self._follow_tracks: dict[int, tuple[int, int]] = {}
        # Reprise demandée (génération) -> piste du passage, retenue dès que
        # le fil prend la demande, avant toute lecture d'image : une reprise
        # annulée tout de suite, ou partie d'une image illisible, appartient
        # quand même au passage (Annuler, Arrêter). La file étant dans
        # l'ordre, « Annuler » et « Arrêter » passent toujours après.
        self._requested_tracks: dict[int, int] = {}
        # « Annuler » : pistes de suivi à retirer entières de la base.
        self._pending_drops: list[int] = []
        # Suivi prolongé : positions déjà en base de la piste (images clés,
        # jamais réécrites), et images que le passage y ajoute.
        self._protected: dict[int, set[int]] = {}
        # Parmi elles, les cadres posés par la personne (`origin = keyframe`),
        # et la position gardée de chacune, montrée telle quelle à l'écran
        # quand un passage repart de l'une d'elles.
        self._protected_keyframes: dict[int, set[int]] = {}
        self._protected_boxes: dict[int, dict[int, dict]] = {}
        self._added: dict[int, set[int]] = {}
        # « Annuler » sur un suivi prolongé : (piste en base, images ajoutées).
        self._pending_trims: list[tuple[str, list[int]]] = []
        self._follow_detect: Callable[[np.ndarray], list] | None = None
        self._follower = None
        self._pending_generation = -1
        self._db_track_ids: dict[int, str] = {}
        self._db_path = None
        self._media_id: str | None = None

    # --- API appelée depuis le thread UI (jamais bloquante) ----------------

    def configure(
        self,
        video_path: str,
        *,
        conf: float = 0.25,
        tracker_cfg: str = "bytetrack.yaml",
        persist_db: bool = False,
        project: str = "madagascar_measure",
        transform: Callable[[np.ndarray], np.ndarray] | None = None,
    ) -> int:
        generation, token = self._new_command_token()
        self._queue.put((
            "configure", generation, token, video_path, conf, tracker_cfg,
            persist_db, project, transform,
        ))
        return generation

    def request_frame(self, abs_frame: int) -> int:
        generation, token = self._new_command_token()
        self._queue.put(("frame", generation, token, int(abs_frame)))
        return generation

    def _new_command_token(self) -> tuple[int, threading.Event]:
        with self._command_lock:
            self._command_generation += 1
            generation = self._command_generation
            token = threading.Event()
        return generation, token

    def request_range(self, start: int, end: int) -> int:
        generation, token = self._new_command_token()
        with self._command_lock:
            self._pending_long_cancel = token
        self._queue.put(("range", generation, token, int(start), int(end)))
        return generation

    def request_follow(
        self,
        seed_box: dict,
        start: int,
        end: int,
        logical_track_id: int | None = None,
    ) -> int:
        """Suit un seul poisson, désigné par le cadre posé sur l'image `start`.

        Ce cadre est une image clé. Avec `logical_track_id` (reprise après
        une perte, ou cadre replacé plus tôt), la piste repart de `start` :
        les positions calculées à partir de cette image sont remplacées,
        celles d'avant et les autres images clés restent.
        """
        generation, token = self._new_command_token()
        with self._command_lock:
            self._pending_long_cancel = token
        self._queue.put((
            "follow", generation, token, dict(seed_box), int(start), int(end),
            logical_track_id,
        ))
        return generation

    def _passage_track(self, generation: int) -> int | None:
        """Piste du passage auquel appartient le suivi `generation`."""
        found = self._follow_tracks.get(int(generation))
        if found is not None:
            return int(found[0])
        with self._command_lock:
            requested = self._requested_tracks.get(int(generation))
        return None if requested is None else int(requested)

    def _last_kept(self, track_id: int) -> int | None:
        """Dernière image gardée de la piste, trous compris."""
        frames = [frame for frame, boxes in list(self._frame_tracks.items())
                  if any(int(b.get("track_id", -1)) == track_id for b in boxes)]
        return max(frames) if frames else None

    def follow_track(self, generation: int) -> tuple[int, int] | None:
        """(piste, dernière image sûre) du passage du suivi `generation`, ou
        None si rien de sûr n'y est gardé.

        Toute la partie sûre du passage compte, même quand la dernière
        reprise n'a pas démarré (image illisible, annulée aussitôt) ou s'est
        raccordée à une image clé plus loin.
        """
        track_id = self._passage_track(generation)
        if track_id is None:
            return None
        added = self._added.get(track_id)
        if added is not None:
            # Suivi prolongé : seul ce que le passage a ajouté compte.
            return (track_id, max(added)) if added else None
        last = self._last_kept(track_id)
        return None if last is None else (track_id, last)

    def discard_follow(self, generation: int) -> int:
        """« Annuler » : rien du passage de suivi `generation` ne reste.

        La piste que ce suivi a ouverte (et ses reprises) est retirée entière :
        affichage, lot en attente et base, images clés comprises. À demander
        après `cancel()` : la file l'exécute une fois le suivi arrêté.
        """
        command_generation, token = self._new_command_token()
        self._queue.put(("discard", command_generation, token, int(generation)))
        return command_generation

    def forget_positions(self, track_id: int, frames=None) -> int:
        """La base vient de perdre des positions de la piste `track_id` (un
        suivi supprimé) : la mémoire d'affichage les perd aussi, sans rien
        écrire. `frames` None : la piste entière."""
        generation, token = self._new_command_token()
        self._queue.put(("forget", generation, token, int(track_id),
                         None if frames is None else {int(f) for f in frames}))
        return generation

    def protect_track(self, track_id: int, frames, db_track_id: str,
                      keyframes=(), boxes: dict | None = None) -> int:
        """Le passage suivant prolonge la piste `track_id`, déjà en base.

        Ses positions `frames` deviennent des images clés : jamais réécrites,
        jamais traversées, le passage s'y raccorde. Seules les images qu'il
        ajoute comptent pour « Arrêter », et « Annuler » ne retire qu'elles.
        `keyframes` : celles posées par la personne (le raccord le dit
        autrement) ; `boxes` : {image: cadre} gardés en base, montrés quand un
        passage repart de l'une d'elles.
        """
        generation, token = self._new_command_token()
        self._queue.put((
            "protect", generation, token, int(track_id),
            sorted({int(f) for f in frames}), str(db_track_id or ""),
            sorted({int(f) for f in keyframes or ()}),
            {int(f): dict(box) for f, box in (boxes or {}).items()},
        ))
        return generation

    def cancel(self) -> None:
        with self._command_lock:
            token = self._executing_cancel or self._pending_long_cancel
        if token is not None:
            token.set()

    def reset_state(self) -> int:
        generation, token = self._new_command_token()
        self._queue.put(("reset", generation, token))
        return generation

    def flush(self) -> int:
        generation, token = self._new_command_token()
        self._queue.put(("flush", generation, token, None))
        return generation

    def flush_now(self, timeout: float = 5.0) -> bool:
        """Écrit tout de suite les pistes en attente et attend la fin.

        Le lot n'était vidé qu'à 1500 lignes ou au repos : au moment où
        l'opérateur ajoutait une observation, la piste n'existait pas encore en
        base et le lien annotation↔piste était perdu (`track_id` NULL à 100 %).
        Appelable depuis un autre thread : file de commandes + Event, aucun
        objet Qt touché. Retourne False si le flush n'a pas abouti dans le
        délai - l'appelant enregistre alors sans lien plutôt que de bloquer.
        """
        if not self.isRunning() or self._stop.is_set():
            return False
        done = threading.Event()
        result: list[bool] = []
        generation, token = self._new_command_token()
        self._queue.put(("flush", generation, token, done, result))
        return done.wait(timeout) and result == [True]

    def stop(self) -> None:
        self.cancel()
        self._stop.set()
        generation, token = self._new_command_token()
        self._queue.put(("stop", generation, token))

    def db_track_id(self, external_track_id: int) -> str:
        """UUID base de la piste, connu seulement après écriture (flush)."""
        return self._db_track_ids.get(int(external_track_id), "") or ""

    def cached_boxes(self, abs_frame: int) -> list[dict[str, Any]] | None:
        """Lecture depuis l'UI - le dict n'est muté que par remplacement de clé."""
        cached = self._frame_tracks.get(int(abs_frame))
        if not cached:
            return None
        # Les identifiants base n'existent qu'après le flush : on les recolle
        # ici, sinon une bbox détectée avant l'écriture resterait à jamais
        # « sans piste » à l'écran.
        return [self._with_db_id(box) for box in cached]

    def _with_db_id(self, box: dict[str, Any]) -> dict[str, Any]:
        out = dict(box)
        if not out.get("db_track_id"):
            out["db_track_id"] = self._db_track_ids.get(int(out.get("track_id", -1)))
        return out

    @property
    def cached_frame_count(self) -> int:
        return len(self._frame_tracks)

    @property
    def unique_track_count(self) -> int:
        return len({
            box["track_id"]
            for boxes in self._frame_tracks.values()
            for box in boxes
        })

    def trails(
        self, abs_frame: int, *, span: int = 90, visible_only: bool = False
    ) -> list[dict[str, Any]]:
        """Trainée autour de la frame courante, keyframes de perte incluses.

        Contrairement à l'ancien calcul, la trainée d'une piste qui vient de
        décrocher reste affichée : c'est justement l'information utile.
        """
        end = int(abs_frame)
        start = end - max(0, int(span))
        visible = {
            box["track_id"] for box in self._frame_tracks.get(end, [])
        } if visible_only else None

        points: dict[int, list[tuple[int, float, float]]] = {}
        for frame in range(start, end + 1):
            for box in self._frame_tracks.get(frame, ()):
                tid = int(box["track_id"])
                if visible is not None and tid not in visible:
                    continue
                cx = (float(box["x1"]) + float(box["x2"])) * 0.5
                cy = (float(box["y1"]) + float(box["y2"])) * 0.5
                points.setdefault(tid, []).append((frame, cx, cy))

        out = []
        for tid, pts in points.items():
            out.append({
                "trackId": tid,
                "lost": pts[-1][0] < end,
                "lastFrame": pts[-1][0],
                "points": [{"x": x, "y": y} for _f, x, y in pts],
            })
        return out

    # --- boucle worker -----------------------------------------------------

    def run(self) -> None:
        while not self._stop.is_set():
            command = self._next_command()
            if command is None:
                continue
            try:
                self._dispatch(command)
            except Exception as exc:
                generation = int(getattr(exc, "generation", command[1]))
                self.failed.emit(generation, str(exc))
        try:
            self._flush_pending()
        except Exception as exc:
            if self._pending_generation >= 0:
                self.failed.emit(self._pending_generation, str(exc))
        self._close_reader()

    def _next_command(self, timeout: float = 0.2) -> tuple | None:
        try:
            command = self._queue.get(timeout=timeout)
        except queue.Empty:
            try:
                self._flush_pending()
            except Exception as exc:
                if self._pending_generation >= 0:
                    self.failed.emit(self._pending_generation, str(exc))
            return None
        if command[0] != "frame":
            return command

        latest = command
        deferred: list[tuple] = []
        while True:
            try:
                pending = self._queue.get_nowait()
            except queue.Empty:
                break
            if pending[0] == "frame":
                latest = pending
            else:
                deferred.append(pending)
        for item in deferred:
            self._queue.put(item)
        return latest

    def _dispatch(self, command: tuple) -> None:
        kind = command[0]
        generation = int(command[1])
        token = command[2]
        long_running = kind in ("range", "follow")
        if long_running:
            with self._command_lock:
                self._executing_cancel = token
                if self._pending_long_cancel is token:
                    self._pending_long_cancel = None
        try:
            if kind == "stop":
                self._stop.set()
            elif kind == "configure":
                self._apply_configure(generation, *command[3:])
            elif kind == "frame":
                self._track_single(command[3], generation)
            elif kind == "range":
                self._track_range(command[3], command[4], generation, token)
            elif kind == "follow":
                self._follow_track(
                    command[3], command[4], command[5], command[6], generation, token,
                )
            elif kind == "reset":
                self._reset_tracker_state()
            elif kind == "discard":
                self._drop_follow(command[3], generation)
            elif kind == "protect":
                self._apply_protect(*command[3:])
            elif kind == "forget":
                self._forget_positions(command[3], command[4])
            elif kind == "flush":
                done = command[3] if len(command) > 3 else None
                result = command[4] if len(command) > 4 else None
                try:
                    self._flush_pending(generation)
                    if result is not None:
                        result.append(True)
                except Exception:
                    if result is not None:
                        result.append(False)
                    raise
                finally:
                    # Réveil et succès sont distincts : l'appelant reçoit False
                    # après une erreur d'écriture, sans attendre le timeout.
                    if done is not None:
                        done.set()
        finally:
            if long_running:
                with self._command_lock:
                    if self._executing_cancel is token:
                        self._executing_cancel = None

    def _apply_configure(
        self, generation, video_path, conf, tracker_cfg, persist_db, project, transform
    ) -> None:
        self._flush_pending()
        changed = video_path != self._video_path
        self._video_path = video_path
        self._conf = float(conf)
        self._tracker_cfg = tracker_cfg
        self._persist_db = bool(persist_db)
        self._project = project
        self._transform = transform
        if changed:
            self._close_reader()
            self._frame_tracks.clear()
            self._keyframes.clear()
            self._follow_tracks.clear()
            with self._command_lock:
                self._requested_tracks.clear()
            self._db_track_ids.clear()
            self._protected.clear()
            self._added.clear()
            self._media_id = None
            self._id_offset = 0
            self._max_seen_id = 0
        self._reset_tracker_state()
        if self._ensure_reader(generation):
            reader = self._reader
            self.videoOpened.emit(generation, reader.frame_count, reader.width, reader.height)

    def _ensure_reader(self, generation: int = 0) -> bool:
        if self._reader is not None and self._reader.is_open:
            return True
        if not self._video_path:
            return False
        reader = SequentialFrameReader(self._video_path)
        if not reader.open():
            raise RuntimeError(f"Video illisible : {self._video_path}")
        self._reader = reader
        return True

    def _close_reader(self) -> None:
        if self._reader is not None:
            self._reader.close()
            self._reader = None

    def _ensure_model(self, generation: int = 0) -> bool:
        """Charge une instance de modèle réservée à ce thread.

        Partager celle du registre ferait tourner deux inférences concurrentes
        sur le même objet (crash natif), et un simple predict() de la détection
        réinitialiserait l'état ByteTrack qui vit dans ce même modèle.
        """
        if self._model is not None:
            return True
        import fish_detectors as fd
        from ultralytics import YOLO

        registry = fd.registry()
        _shared, spec = registry.tracking_model()
        weights = registry.weights_path(spec.id)
        if weights is None:
            raise RuntimeError("Poids du modele de tracking introuvables")
        self._model = YOLO(str(weights))
        self._imgsz = int(spec.imgsz or 0)
        return True

    def _reset_tracker_state(self) -> None:
        """Repart d'un état vierge, en décalant les identifiants déjà émis.

        Sans ce décalage, ByteTrack renumérote à partir de 1 et les nouvelles
        pistes viendraient se confondre avec celles déjà écrites en base.
        """
        predictor = getattr(self._model, "predictor", None)
        trackers = getattr(predictor, "trackers", None) if predictor else None
        for tracker in trackers or ():
            if hasattr(tracker, "reset"):
                tracker.reset()
        self._id_offset = self._max_seen_id
        self._last_frame = -1

    def _read_frame(
        self, abs_frame: int, generation: int = 0,
    ) -> np.ndarray | None:
        if not self._ensure_reader(generation):
            return None
        frame = self._reader.read(abs_frame)
        if frame is None:
            return None
        return self._transform(frame) if self._transform else frame

    def _track_single(self, abs_frame: int, generation: int) -> None:
        # Une frame demandee par l'interface doit suivre la meme chaine que la
        # detection simple : localisation/tracking, puis identification
        # Fishial. Les analyses de longues plages restent, elles, consacrees
        # au suivi pour ne pas lancer le lourd classifieur sur chaque frame.
        boxes = self._process(
            abs_frame,
            generation=generation,
            classify_species=True,
        )
        if boxes is not None:
            self.frameTracked.emit(generation, abs_frame, boxes)

    def _track_range(
        self,
        start: int,
        end: int,
        generation: int,
        cancel_token: threading.Event,
    ) -> None:
        start, end = min(start, end), max(start, end)
        total = end - start + 1
        self._reset_tracker_state()
        done = 0
        for frame in range(start, end + 1):
            if cancel_token.is_set() or self._stop.is_set():
                return
            boxes = self._process(frame, persist=False, generation=generation)
            if cancel_token.is_set() or self._stop.is_set():
                return
            if boxes is None:
                continue
            self._commit_frame(frame, boxes, generation)
            done += 1
            if done % _PROGRESS_EVERY == 0:
                self.rangeProgress.emit(generation, done, total)
        self._flush_pending(generation)
        self.rangeProgress.emit(generation, done, total)
        if not cancel_token.is_set() and not self._stop.is_set():
            self.rangeFinished.emit(generation, done, self.unique_track_count)

    def _follow_track(
        self,
        seed_box: dict,
        start: int,
        end: int,
        logical_track_id: int | None = None,
        generation: int = 0,
        cancel_token: threading.Event | None = None,
    ) -> None:
        """Suit un poisson de `start` à `end`, ou jusqu'à sa perte.

        Le cadre de `start` est posé par la personne : image clé. Une image
        suivante n'est gardée (affichée, écrite) qu'une fois confirmée ; un
        contrôle manqué jette ce qui l'attendait. À la perte, tout ce qui suit
        la dernière image sûre est jeté et le suivi s'arrête net sur l'image où
        replacer le cadre. Le passage ne dépasse jamais l'image clé suivante
        de la piste : il s'arrête juste avant et s'y raccorde, tout ce qui
        suit reste tel quel. Annulable à chaque image, et rien de ce qui n'est
        pas sûr n'est écrit.
        """
        from fish_track import FOLLOW_AMBIGUOUS, FOLLOW_LOST, FOLLOW_SURE

        token = cancel_token or threading.Event()
        start, end = int(start), int(end)
        if logical_track_id is not None:
            with self._command_lock:
                self._requested_tracks[generation] = int(logical_track_id)

        def stopped() -> bool:
            return token.is_set() or self._stop.is_set()

        # Reprise sur une position déjà en base (suivi prolongé) : elle est
        # gardée, et c'est elle que l'écran montre et que le suivi amorce,
        # pas le cadre d'où la personne est partie.
        kept_box = None
        if logical_track_id is not None and start in self._protected.get(int(logical_track_id), ()):
            kept_box = self._protected_boxes.get(int(logical_track_id), {}).get(start)
        if kept_box is not None:
            seed_box = {**dict(seed_box),
                        **{key: float(kept_box[key]) for key in ("x1", "y1", "x2", "y2")}}

        if not self._follow_begin(start, dict(seed_box), generation):
            if not stopped():
                self._flush_pending(generation)
                self.followLost.emit(
                    generation, start,
                    self._follow_message(FOLLOW_UNREADABLE_MESSAGE, start),
                )
            return
        if stopped():
            return
        # Suivi prolongé parti d'une position déjà en base : elle reste telle
        # quelle, le passage ne fait que s'en servir d'amorce.
        existing_start = False
        if logical_track_id is None:
            logical_track_id = self._new_track_id()
        elif start in self._protected.get(int(logical_track_id), ()):
            existing_start = True
        else:
            self._discard_from(int(logical_track_id), start)
        logical_track_id = int(logical_track_id)
        later = [k for k in self._keyframes.get(logical_track_id, ()) if k > start]
        joined_at = min(later) if later and min(later) <= end else None
        if joined_at is not None:
            end = joined_at - 1
        self._keyframes.setdefault(logical_track_id, set()).add(start)
        self._follow_tracks[generation] = (logical_track_id, start)

        if existing_start:
            kept = 0
            last_kept = self._follow_match(start, seed_box, logical_track_id, ORIGIN_KEYFRAME)
        else:
            kept = 1
            last_kept = self._follow_commit(
                start, seed_box, logical_track_id, generation, ORIGIN_KEYFRAME,
            )
        self.followProgress.emit(generation, start, dict(last_kept))
        emitted_at = time.monotonic()
        emitted_frame = start

        pending: list[tuple[int, dict]] = []
        lost_terminal: tuple[int, str] | None = None
        frame = start + 1
        while frame <= end:
            if stopped():
                break
            step = self._follow_next(frame, generation, frame == end)
            if stopped():
                break
            if step is None or step.state in (FOLLOW_LOST, FOLLOW_AMBIGUOUS):
                # L'arrêt se fait sur la première image non sûre : c'est là
                # que la personne replace le cadre.
                lost_at = int(last_kept["frame"]) + 1
                template = (
                    FOLLOW_UNREADABLE_MESSAGE if step is None
                    else FOLLOW_TWINS_MESSAGE if step.state == FOLLOW_AMBIGUOUS
                    else FOLLOW_LOST_MESSAGE
                )
                lost_terminal = (lost_at, template)
                break
            if step.missed:
                # Contrôle manqué : ni cette image ni celles qui l'attendaient
                # ne seront sûres, même si le poisson est retrouvé ensuite.
                pending.clear()
                frame += 1
                continue
            pending.append((frame, step.box))
            if step.state == FOLLOW_SURE:
                for sure_frame, box in pending:
                    last_kept = self._follow_commit(
                        sure_frame, box, logical_track_id, generation, ORIGIN_AUTO,
                    )
                    kept += 1
                pending.clear()
                now = time.monotonic()
                if now - emitted_at >= _FOLLOW_PROGRESS_MIN_S:
                    emitted_frame, emitted_at = int(frame), now
                    self.followProgress.emit(generation, emitted_frame, dict(last_kept))
            frame += 1

        # Positions non confirmées : jamais gardées, même à l'annulation.
        pending.clear()
        self._flush_pending(generation)
        if stopped():
            return
        last_frame = int(last_kept["frame"])
        if last_frame != emitted_frame:
            self.followProgress.emit(generation, last_frame, dict(last_kept))
        if lost_terminal is not None:
            lost_frame, template = lost_terminal
            self.followLost.emit(
                generation, lost_frame, self._follow_message(template, lost_frame),
            )
        elif joined_at is not None:
            # La piste continue au-delà de l'image clé : « Arrêter » garde et
            # rattache jusqu'à la dernière image gardée de ce qui suit, trous
            # compris, pas jusqu'à l'image clé.
            tail = self._last_kept(logical_track_id)
            self._follow_tracks[generation] = (logical_track_id, max(joined_at, tail or 0))
            self.followJoined.emit(
                generation, joined_at, self._joined_message(logical_track_id, joined_at, tail),
            )
        else:
            self.followFinished.emit(generation, kept, last_frame)

    # --- suivi d'un poisson : coutures ------------------------------------

    def _follow_begin(self, frame: int, box: dict, generation: int = 0) -> bool:
        """Amorce le suivi sur le cadre posé. False si l'image est illisible."""
        image = self._read_frame(frame, generation)
        if image is None:
            return False
        self._follower = self._new_follower()
        self._follower.start(image, box)
        return True

    def _follow_next(self, frame: int, generation: int = 0, last: bool = False):
        """`FollowStep` de l'image suivante, None si elle est illisible."""
        image = self._read_frame(frame, generation)
        if image is None:
            return None
        return self._follower.step(image, force_check=last)

    def _new_follower(self):
        from fish_track import SingleFishFollower

        if self._follow_detect is None:
            self._follow_detect = self._registry_follow_detect()
        # La tolérance avant « perdu » est un temps : il faut la cadence.
        fps = float(getattr(self._reader, "fps", 0.0) or 0.0)
        return SingleFishFollower(self._follow_detect, fps=fps)

    @staticmethod
    def _registry_follow_detect() -> Callable[[np.ndarray], list]:
        """Détecteur de contrôle du registre, avec repli.

        Une exception passagère est retentée une fois sur la même image. Un
        modèle qui plante deux fois de suite a le même sort qu'un fichier
        abîmé : écarté, le suivant reprend la même image ;
        s'il n'en reste aucun, `FollowDetectorUnreadable` et sa phrase simple,
        jamais le message brut du moteur.
        """
        import fish_detectors as fd
        from fish_detectors.registry import FollowDetectorUnreadable

        registry = fd.registry()
        current = list(registry.follow_detector())
        failed: set[str] = set()

        def detect(bgr: np.ndarray) -> list:
            while True:
                backend, spec = current
                conf = float(spec.default_conf)
                try:
                    return backend.detect(bgr, conf)
                except Exception:  # noqa: BLE001 - peut-être passager : même image, une fois
                    pass
                try:
                    return backend.detect(bgr, conf)
                except Exception:  # noqa: BLE001 - deux échecs de suite : modèle suivant
                    failed.add(spec.id)
                    registry.follow_detector_failed(spec.id)
                    current[:] = registry.follow_detector()
                    if current[1].id in failed:
                        raise FollowDetectorUnreadable() from None

        return detect

    def _follow_commit(
        self, frame: int, box: dict, track_id: int, generation: int, origin: str,
    ) -> dict[str, Any]:
        """Garde une position sûre : affichage, puis lot d'écriture."""
        reader = self._reader
        width = reader.width if reader is not None else 0
        height = reader.height if reader is not None else 0
        match = self._follow_match(frame, box, track_id, origin)
        self._frame_tracks[int(frame)] = [match]
        self._follow_tracks[int(generation)] = (int(track_id), int(frame))
        added = self._added.get(int(track_id))
        if added is not None:
            added.add(int(frame))
        if self._persist_db:
            self._queue_persist(int(frame), [match], width, height, generation, origin)
        return match

    def _follow_match(
        self, frame: int, box: dict, track_id: int, origin: str,
    ) -> dict[str, Any]:
        """Position d'une image du suivi, telle qu'affichée et écrite."""
        reader = self._reader
        width = reader.width if reader is not None else 0
        height = reader.height if reader is not None else 0
        x1, y1 = float(box["x1"]), float(box["y1"])
        x2, y2 = float(box["x2"]), float(box["y2"])
        return {
            "track_id": int(track_id),
            "db_track_id": self._db_track_ids.get(int(track_id)),
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "cx": (x1 + x2) * 0.5 / width if width else float(box.get("cx", 0.0)),
            "cy": (y1 + y2) * 0.5 / height if height else float(box.get("cy", 0.0)),
            "cls_id": int(box.get("cls_id", 0) or 0),
            "cls_name": str(box.get("cls_name") or "fish"),
            "conf": float(box.get("conf", 1.0)) if origin == ORIGIN_AUTO else 1.0,
            "origin": origin,
            "frame": int(frame),
        }

    def _joined_message(self, track_id: int, joined_at: int, tail: int | None) -> str:
        """Ce que dit le raccord : au cadre posé par la personne, ou à une
        position calculée d'un suivi d'avant (suivi prolongé) ; là, où
        reprendre : à la première image manquante après le raccord, sinon
        après la dernière image de ce suivi."""
        protected = self._protected.get(int(track_id), set())
        if joined_at in protected and joined_at not in self._protected_keyframes.get(
                int(track_id), set()):
            kept = set(protected) | {
                int(frame) for frame, boxes in list(self._frame_tracks.items())
                if any(int(b.get("track_id", -1)) == int(track_id) for b in boxes)}
            end = max([int(joined_at), int(tail or 0), *kept])
            hole = next((frame for frame in range(int(joined_at) + 1, end)
                         if frame not in kept), None)
            if hole is not None:
                return FOLLOW_JOINED_HOLE_MESSAGE.format(frame=int(joined_at), resume=hole)
            return FOLLOW_JOINED_EXISTING_MESSAGE.format(frame=int(joined_at), resume=end)
        return self._follow_message(FOLLOW_JOINED_MESSAGE, joined_at)

    def _follow_message(self, template: str, frame: int) -> str:
        fps = self._reader.fps if self._reader is not None else 0.0
        try:
            from src.annodb.fish_events import format_clock

            clock = format_clock(int(frame), fps)
        except Exception:  # noqa: BLE001 - le message reste lisible sans la base
            clock = f"image {int(frame)}"
        return template.format(clock=clock)

    def _new_track_id(self) -> int:
        """Numéro neuf, jamais celui d'une piste déjà en base pour cette vidéo.

        ByteTrack renumérotait à partir de 1 à chaque lancement : après un
        redémarrage, un nouveau poisson tombait sur la piste n° 1 déjà écrite
        et s'y mêlait.
        """
        highest = self._max_seen_id
        if self._persist_db and self._video_path:
            try:
                highest = max(highest, self._db_max_track_id())
            except Exception:  # noqa: BLE001
                # Base injoignable : l'écriture de la piste échouera de toute
                # façon et le dira (failed) ; le suivi, lui, peut tourner.
                pass
        self._max_seen_id = highest + 1
        return self._max_seen_id

    def _db_max_track_id(self) -> int:
        from sqlalchemy import func, select
        from src.annodb.connection import session_scope
        from src.annodb.models import Track

        self._ensure_db()
        with session_scope(self._db_path) as session:
            media_id = self._ensure_media(session)
            value = session.scalar(
                select(func.max(Track.external_track_id))
                .where(Track.media_id == media_id)
            )
        return int(value or 0)

    def _discard_from(self, track_id: int, start: int) -> None:
        """Correction par image clé : la piste repart de `start`.

        Les positions calculées de `start` jusqu'à l'image clé suivante sont
        retirées (affichage, lot en attente, base) ; celles d'avant `start`
        et toutes les images clés restent.
        """
        later = [k for k in self._keyframes.get(track_id, ()) if k > start]
        stop = min(later) if later else None
        for frame in list(self._frame_tracks):
            if frame < start or (stop is not None and frame >= stop):
                continue
            boxes = self._frame_tracks[frame]
            left = [b for b in boxes if int(b.get("track_id", -1)) != track_id]
            if len(left) == len(boxes):
                continue
            if left:
                self._frame_tracks[frame] = left
            else:
                del self._frame_tracks[frame]
        self._keyframes.get(track_id, set()).discard(start)
        added = self._added.get(track_id)
        if added is not None:
            # Suivi prolongé : les positions d'avant sont toutes des images
            # clés, la plage ne couvre donc que des images ajoutées.
            added.difference_update(
                [f for f in added if f >= start and (stop is None or f < stop)])
        self._pending_rows = [
            row for row in self._pending_rows
            if not (row[1] == track_id and row[0] >= start
                    and (stop is None or row[0] < stop))
        ]
        if self._persist_db:
            self._pending_discards.append((track_id, start, stop))

    def _drop_follow(self, follow_generation: int, generation: int) -> None:
        """Retire entière la piste du passage de `follow_generation`
        (« Annuler »), toutes reprises comprises, même la dernière quand elle
        n'a pas démarré."""
        track_id = self._passage_track(follow_generation)
        if track_id is None:
            return
        for gen in [g for g, (tid, _f) in self._follow_tracks.items() if tid == track_id]:
            del self._follow_tracks[gen]
        with self._command_lock:
            for gen in [g for g, tid in self._requested_tracks.items() if tid == track_id]:
                del self._requested_tracks[gen]
        added = self._added.get(track_id)
        if added is not None:
            self._trim_follow(track_id, added, generation)
            return
        for frame in list(self._frame_tracks):
            boxes = self._frame_tracks[frame]
            left = [b for b in boxes if int(b.get("track_id", -1)) != track_id]
            if len(left) == len(boxes):
                continue
            if left:
                self._frame_tracks[frame] = left
            else:
                del self._frame_tracks[frame]
        self._keyframes.pop(track_id, None)
        self._pending_rows = [row for row in self._pending_rows if row[1] != track_id]
        self._pending_discards = [d for d in self._pending_discards if d[0] != track_id]
        self._db_track_ids.pop(track_id, None)
        if self._persist_db:
            self._pending_drops.append(track_id)
            self._flush_pending(generation)

    def _forget_positions(self, track_id: int, frames: set[int] | None) -> None:
        for frame in list(self._frame_tracks):
            if frames is not None and frame not in frames:
                continue
            boxes = self._frame_tracks[frame]
            left = [b for b in boxes if int(b.get("track_id", -1)) != track_id]
            if len(left) == len(boxes):
                continue
            if left:
                self._frame_tracks[frame] = left
            else:
                del self._frame_tracks[frame]
        if frames is None:
            self._keyframes.pop(track_id, None)
            self._added.pop(track_id, None)
            self._db_track_ids.pop(track_id, None)
            for gen in [g for g, (tid, _f) in self._follow_tracks.items() if tid == track_id]:
                del self._follow_tracks[gen]
        elif track_id in self._keyframes:
            kept = self._keyframes[track_id]
            self._keyframes[track_id] = type(kept)(f for f in kept if f not in frames)

    def _apply_protect(self, track_id: int, frames: list[int], db_track_id: str,
                       keyframes=(), boxes: dict | None = None) -> None:
        self._protected[track_id] = set(frames)
        self._protected_keyframes[track_id] = set(keyframes or ())
        self._protected_boxes[track_id] = dict(boxes or {})
        self._added[track_id] = set()
        self._keyframes.setdefault(track_id, set()).update(frames)
        if db_track_id:
            self._db_track_ids[track_id] = db_track_id
        self._max_seen_id = max(self._max_seen_id, track_id)

    def _trim_follow(self, track_id: int, added: set[int], generation: int) -> None:
        """« Annuler » sur un suivi prolongé : seules les images ajoutées par
        le passage partent ; la piste et ses positions d'avant restent."""
        frames = sorted(added)
        added.clear()
        for frame in frames:
            boxes = self._frame_tracks.get(frame)
            if boxes is None:
                continue
            left = [b for b in boxes if int(b.get("track_id", -1)) != track_id]
            if left:
                self._frame_tracks[frame] = left
            else:
                del self._frame_tracks[frame]
        self._keyframes.get(track_id, set()).difference_update(frames)
        dropped = set(frames)
        self._pending_rows = [row for row in self._pending_rows
                              if not (row[1] == track_id and row[0] in dropped)]
        db_track_id = self._db_track_ids.get(track_id)
        if self._persist_db and db_track_id and frames:
            self._pending_trims.append((db_track_id, frames))
            self._flush_pending(generation)

    def _process(
        self,
        abs_frame: int,
        *,
        persist: bool = True,
        generation: int = 0,
        classify_species: bool = False,
    ) -> list[dict[str, Any]] | None:
        if not self._ensure_model(generation):
            return None
        frame = self._read_frame(abs_frame, generation)
        if frame is None:
            return None

        if self._last_frame >= 0 and abs_frame != self._last_frame + 1:
            self._reset_tracker_state()
            self.trackerReset.emit(generation, abs_frame)

        height, width = frame.shape[:2]
        track_options: dict[str, Any] = {
            "persist": True,
            "tracker": self._tracker_cfg,
            "conf": self._conf,
            "verbose": False,
        }
        if self._imgsz:
            track_options["imgsz"] = self._imgsz
        results = self._model.track(frame, **track_options)
        self._last_frame = abs_frame
        boxes = self._boxes_from_result(results[0] if results else None, width, height)
        published = [self._with_db_id(b) for b in boxes]
        if classify_species and published:
            try:
                import fishial_classify as fc

                if fc.is_available():
                    published = fc.classify_boxes(frame, published)
            except Exception as exc:
                published = [
                    dict(box, species_error=str(exc)) for box in published
                ]
        if persist:
            self._commit_frame(abs_frame, published, generation, width, height)
        return published

    def _commit_frame(
        self,
        abs_frame: int,
        boxes: list[dict[str, Any]],
        generation: int,
        width: int | None = None,
        height: int | None = None,
    ) -> None:
        """Publie et met en persistance un calcul encore annulable."""
        self._frame_tracks[abs_frame] = [dict(box) for box in boxes]
        if not self._persist_db or not boxes:
            return
        reader = self._reader
        self._queue_persist(
            abs_frame,
            boxes,
            int(width if width is not None else (reader.width if reader else 0)),
            int(height if height is not None else (reader.height if reader else 0)),
            generation,
        )

    def _boxes_from_result(self, result, width: int, height: int) -> list[dict[str, Any]]:
        if result is None or result.boxes is None or len(result.boxes) == 0:
            return []
        raw_ids = result.boxes.id
        if raw_ids is None:
            return []
        xyxy = result.boxes.xyxy.cpu().numpy()
        ids = raw_ids.cpu().numpy().astype(int)
        confs = (
            result.boxes.conf.cpu().numpy()
            if result.boxes.conf is not None
            else np.ones(len(xyxy))
        )
        cls_ids = (
            result.boxes.cls.cpu().numpy().astype(int)
            if result.boxes.cls is not None
            else np.zeros(len(xyxy), dtype=int)
        )
        names = getattr(result, "names", None) or {}

        out: list[dict[str, Any]] = []
        for i, box in enumerate(xyxy):
            track_id = int(ids[i]) + self._id_offset
            self._max_seen_id = max(self._max_seen_id, track_id)
            cls_id = int(cls_ids[i])
            # Bornage a la source : ces coordonnees partent telles quelles dans
            # `track_samples`, et de la dans les exports de suivi. Un detecteur
            # qui rend une boite mordant le bord de l'image rectifiee ecrirait
            # sinon en base une position qui n'existe pas.
            x1 = min(max(float(box[0]), 0.0), float(width))
            y1 = min(max(float(box[1]), 0.0), float(height))
            x2 = min(max(float(box[2]), 0.0), float(width))
            y2 = min(max(float(box[3]), 0.0), float(height))
            out.append({
                "track_id": track_id,
                "db_track_id": self._db_track_ids.get(track_id),
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "cx": (x1 + x2) * 0.5 / max(1, width),
                "cy": (y1 + y2) * 0.5 / max(1, height),
                "cls_id": cls_id,
                "cls_name": names.get(cls_id, "fish") if isinstance(names, dict) else "fish",
                "conf": float(confs[i]),
            })
        return out

    # --- persistance -------------------------------------------------------

    def _queue_persist(
        self,
        abs_frame: int,
        boxes: list[dict[str, Any]],
        width: int,
        height: int,
        generation: int = 0,
        origin: str = ORIGIN_AUTO,
    ) -> None:
        self._pending_generation = generation
        for box in boxes:
            self._pending_rows.append((
                abs_frame,
                int(box["track_id"]),
                float(box["cx"]),
                float(box["cy"]),
                (box["x1"], box["y1"], box["x2"], box["y2"]),
                origin,
            ))
        if len(self._pending_rows) >= _FLUSH_EVERY:
            self._flush_pending(generation)

    def _flush_pending(self, generation: int | None = None) -> None:
        failure_generation = self._pending_generation
        if failure_generation < 0 and generation is not None:
            failure_generation = int(generation)
        if not self._persist_db or not self._video_path:
            self._pending_rows.clear()
            self._pending_discards.clear()
            self._pending_drops.clear()
            self._pending_trims.clear()
            self._pending_generation = -1
            return
        if not (self._pending_rows or self._pending_discards or self._pending_drops
                or self._pending_trims):
            return
        rows, self._pending_rows = self._pending_rows, []
        discards, self._pending_discards = self._pending_discards, []
        drops, self._pending_drops = self._pending_drops, []
        trims, self._pending_trims = self._pending_trims, []
        try:
            # D'abord retirer ce qu'« Annuler » ou une image clé remplace,
            # puis écrire.
            if drops:
                self._drop_rows(drops)
                drops = []
            if discards:
                self._discard_rows(discards)
                discards = []
            if trims:
                self._trim_rows(trims)
                trims = []
            self._write_rows(rows)
        except Exception as exc:
            self._pending_drops = drops + self._pending_drops
            self._pending_trims = trims + self._pending_trims
            self._pending_discards = discards + self._pending_discards
            self._pending_rows = rows + self._pending_rows
            self._pending_generation = failure_generation
            raise _PersistenceError(
                failure_generation, f"Ecriture pistes : {exc}",
            ) from exc
        self._pending_generation = -1
        self.persistenceFinished.emit(failure_generation)

    def _ensure_db(self) -> None:
        if self._db_path is None:
            from src.annodb.connection import ensure_schema, get_db_path

            self._db_path = get_db_path()
            ensure_schema(self._db_path)

    def _ensure_media(self, session) -> str:
        if self._media_id is None:
            from pathlib import Path

            from src.annodb.projects import get_or_create_project, register_media

            project = get_or_create_project(session, self._project)
            media = register_media(
                session,
                project_id=project.id,
                file_path=Path(self._video_path),
                copy_into_store=False,
            )
            self._media_id = media.id
        return self._media_id

    def _discard_rows(self, discards: list[tuple[int, int, int | None]]) -> None:
        """Retire en base les positions calculées qu'une image clé remplace."""
        from sqlalchemy import delete, func, select
        from src.annodb.connection import session_scope
        from src.annodb.models import Track, TrackSample

        self._ensure_db()
        with session_scope(self._db_path) as session:
            media_id = self._ensure_media(session)
            for ext_id, start, stop in discards:
                track = session.scalar(select(Track).where(
                    Track.media_id == media_id,
                    Track.external_track_id == int(ext_id),
                ))
                if track is None:
                    continue
                condition = [
                    TrackSample.track_id == track.id,
                    TrackSample.frame_index >= int(start),
                    TrackSample.origin != ORIGIN_KEYFRAME,
                ]
                if stop is not None:
                    condition.append(TrackSample.frame_index < int(stop))
                session.execute(delete(TrackSample).where(*condition))
                first, last = session.execute(select(
                    func.min(TrackSample.frame_index),
                    func.max(TrackSample.frame_index),
                ).where(TrackSample.track_id == track.id)).one()
                track.first_frame = int(first or 0)
                track.last_frame = int(last or 0)

    def _trim_rows(self, trims: list[tuple[str, list[int]]]) -> None:
        """Retire en base les images qu'un suivi prolongé puis annulé avait
        ajoutées ; la piste et ses positions d'avant restent."""
        from sqlalchemy import delete, func, select
        from src.annodb.connection import session_scope
        from src.annodb.models import Track, TrackSample

        self._ensure_db()
        with session_scope(self._db_path) as session:
            for db_track_id, frames in trims:
                track = session.get(Track, db_track_id)
                if track is None:
                    continue
                for begin in range(0, len(frames), _TRIM_CHUNK):
                    session.execute(delete(TrackSample).where(
                        TrackSample.track_id == track.id,
                        TrackSample.frame_index.in_(frames[begin:begin + _TRIM_CHUNK]),
                    ))
                first, last = session.execute(select(
                    func.min(TrackSample.frame_index),
                    func.max(TrackSample.frame_index),
                ).where(TrackSample.track_id == track.id)).one()
                track.first_frame = int(first or 0)
                track.last_frame = int(last or 0)

    def _drop_rows(self, track_ids: list[int]) -> None:
        """Retire en base les pistes d'un suivi annulé, positions comprises.

        La ligne de piste ne part que si rien d'autre ne s'y rattache (fiche
        ou durée) : une piste annulée n'a jamais été rattachée, mais une base
        tierce ne doit pas perdre une référence.
        """
        from sqlalchemy import delete, exists, select
        from src.annodb.connection import session_scope
        from src.annodb.models import SpatialAnnotation, TemporalEvent, Track, TrackSample

        self._ensure_db()
        with session_scope(self._db_path) as session:
            media_id = self._ensure_media(session)
            for ext_id in track_ids:
                track = session.scalar(select(Track).where(
                    Track.media_id == media_id,
                    Track.external_track_id == int(ext_id),
                ))
                if track is None:
                    continue
                session.execute(delete(TrackSample).where(TrackSample.track_id == track.id))
                referenced = session.scalar(select(
                    exists().where(SpatialAnnotation.track_id == track.id)
                    | exists().where(TemporalEvent.track_id == track.id)
                ))
                if referenced:
                    track.first_frame = track.last_frame = 0
                else:
                    session.delete(track)

    def _write_rows(self, rows: list[tuple]) -> None:
        from src.annodb.connection import session_scope
        from src.annodb.tracks import add_track_samples_bulk, get_or_create_track

        self._ensure_db()
        # Une ligne : (image, piste, cx, cy, cadre[, origine]).
        by_track: dict[tuple[int, str], list] = {}
        for row in rows:
            frame_index, ext_id, cx, cy, bbox = row[:5]
            origin = row[5] if len(row) > 5 else ORIGIN_AUTO
            by_track.setdefault((ext_id, origin), []).append(
                (frame_index, cx, cy, bbox)
            )

        with session_scope(self._db_path) as session:
            self._ensure_media(session)
            for (ext_id, origin), samples in by_track.items():
                db_id = self._db_track_ids.get(ext_id)
                if db_id is None:
                    db_id = get_or_create_track(
                        session,
                        media_id=self._media_id,
                        external_track_id=ext_id,
                        source="bytetrack",
                    ).id
                    self._db_track_ids[ext_id] = db_id
                add_track_samples_bulk(
                    session, track_id=db_id, rows=samples, origin=origin
                )
