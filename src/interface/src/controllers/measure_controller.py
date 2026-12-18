from __future__ import annotations

import contextlib
import re
import threading
import time
from pathlib import Path

import cv2
from PySide6.QtCore import (
    Property, QCoreApplication, QEvent, QObject, QPointF, QTimer, Qt, Signal, Slot,
)
from PySide6.QtWidgets import QFileDialog

from src.backend.measure_service import (
    CHECK_EPIPOLAR, IDENTITY_AFFINE, DisplayFrameWorker, MeasureService,
    check_measurement,
)
from src.imaging.rect_mapping import RectMapping
from src.util import calib_resolution, paths
from src.util.human_errors import human_error
from src.util.log_model import LogModel
from src.util.wording import images_word, offset_text

# Pendant un glissement de la barre, au plus une image demandee par fenetre :
# au-dela, le decodage ne suit pas et l'on ne fait qu'empiler du retard.
SCRUB_INTERVAL_MS = 60

# Lecture image par image (sans redressement par la carte graphique) : une
# image d'arrêt demandée au plus à ce rythme, la dernière demande gagne.
FRAME_PLAY_INTERVAL_MS = 33

# « 10330 » (image), « 5:44.33 », « 05:44 », « 1:02:03.5 » (temps),
# « 344.3s » ou « 344,3 s » (secondes). Espaces ignores (« 10 330 »).
_JUMP_FRAME_RE = re.compile(r"^\d+$")
_JUMP_SECONDS_RE = re.compile(r"^(\d+(?:\.\d*)?|\.\d+)s$")
_JUMP_CLOCK_RE = re.compile(r"^(?:(\d+):)?(\d+):(\d+(?:\.\d*)?)$")


# Commandes vidéo de Mesure passées à `set_video_command_hook`.
VIDEO_PICK_LEFT = "pick_left"
VIDEO_PICK_RIGHT = "pick_right"
VIDEO_FROM_SYNC = "from_sync"
VIDEO_RELOAD = "reload"

# Ligne d'attente de l'ouverture d'une prise (R-ATTENTE), sans nom de prise.
OPENING_TEXT = "Ouverture des vidéos"
# À la fermeture, attente bornée de l'ouverture en vol (ses fichiers rendus).
OPEN_CLOSE_WAIT_S = 5.0
VIDEO_FILTER = "Vidéos (*.mp4 *.avi *.mov *.mkv);;Tous (*.*)"

# Chemins de vidéos déjà résolus (`Path.resolve`). Sur un lecteur Google Drive
# ou réseau, chaque résolution coûte 20 à 50 ms, et l'ouverture d'une prise en
# faisait une dizaine sur le fil de l'interface (18/12/2026). Un chemin donné
# se résout toujours de la même façon pendant une séance.
_RESOLVED: dict[str, str] = {}
_RESOLVED_MAX = 256


def _resolved(path: str) -> str:
    known = _RESOLVED.get(path)
    if known is not None:
        return known
    found = str(Path(path).resolve())
    if len(_RESOLVED) >= _RESOLVED_MAX:
        _RESOLVED.clear()
    _RESOLVED[path] = found
    return found


def parse_jump_text(text: str, fps: float):
    """Analyse une saisie « aller à ». Renvoie le numero d'image vise, ou None.

    Un entier est un numero d'image ; un temps (avec « : » ou suffixe « s »)
    est converti a la cadence `fps`, arrondi a l'image la plus proche. Le
    numero rendu n'est pas borne : c'est le role de l'appelant.
    """
    if text is None:
        return None
    s = re.sub(r"\s+", "", str(text)).lower().replace(",", ".")
    if s.startswith("image"):
        s = s[len("image"):]
    if not s:
        return None
    fps = float(fps) if fps and fps > 0 else 30.0
    if _JUMP_FRAME_RE.match(s):
        return int(s)
    m = _JUMP_SECONDS_RE.match(s)
    if m:
        return int(round(float(m.group(1)) * fps))
    m = _JUMP_CLOCK_RE.match(s)
    if m:
        hours = int(m.group(1) or 0)
        minutes = int(m.group(2))
        seconds = float(m.group(3))
        if seconds >= 60 or (m.group(1) is not None and minutes >= 60):
            return None
        return int(round((hours * 3600 + minutes * 60 + seconds) * fps))
    return None


class MeasureController(QObject):
    distanceMmChanged = Signal()
    frameIndexChanged = Signal()
    # Images absolues gauche/droite : elles dépendent de l'index ET de la
    # synchro de la paire chargée. Changer de prise sans changer d'index
    # (0 -> 0) laissait les étiquettes des vues et les lecteurs sur les
    # images de la prise d'avant (troisième juge, 30/11/2026).
    absFrameChanged = Signal()
    frameCountChanged = Signal()
    leftVideoChanged = Signal()
    rightVideoChanged = Signal()
    framesUpdated = Signal()
    previewTickChanged = Signal()
    videoMetaChanged = Signal()
    measureStepChanged = Signal()
    pointsChanged = Signal()
    playingChanged = Signal()
    epipolarChanged = Signal()
    epipolarLinesChanged = Signal()
    # « L'image affichee est-elle l'image rectifiee ? » change quand on lance
    # la lecture, quand la calibration change, et quand la rectification
    # cesse d'etre disponible. Tout ce qui peint par-dessus la video ecoute
    # ce signal-la, pas trois signaux mal correles.
    overlaySpaceChanged = Signal()
    # Glissement de la barre en cours / position survolee.
    scrubChanged = Signal()
    # Parametres de pose de l'image d'affichage (rectification tout le champ).
    displayGeometryChanged = Signal()
    gpuPlaybackChanged = Signal()
    displayedFrameChanged = Signal()
    # Numerotation affichee (image du fichier gauche) : suit la frame, le
    # glissement, la longueur de la timeline et la synchro.
    numberingChanged = Signal()
    # Message à dire à l'écran (genre, texte) : vidéo OneDrive pas encore sur
    # ce PC, qu'on n'ouvre pas (X9). Relayé par la session (`App.notify`).
    videoNotice = Signal(str, str)
    # Doutes de la mesure affichée (écart épipolaire, longueur, calibration).
    measureCheckChanged = Signal()
    # Ouverture d'une prise hors du fil de l'interface (lot T, E11) : état de
    # la ligne d'attente et cause d'un échec, lus par l'état vide de Mesure.
    openingChanged = Signal()
    # (jeton de la demande, gauche, droite, lecteurs ouverts ou erreur).
    _openDone = Signal(int, str, str, object)

    _INVALID = -1.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._logs = LogModel(self)
        self._service = MeasureService(self)
        self._service.distanceMm.connect(self._on_distance)
        self._service.logLine.connect(self._logs.append, Qt.ConnectionType.QueuedConnection)
        self._service.error.connect(self._on_service_error, Qt.ConnectionType.QueuedConnection)
        self._images = None
        self._distance_mm = 0.0
        self._measure_check: dict = {}
        # Textes des messages envoyés par `notify` (prise ouverte) : la file
        # des messages les rattache à cette prise (NoticeHost.scopeOf).
        self._take_notice_texts: list[str] = []
        # Calibration déjà chargée par `loadCalibration` (voir là).
        self._loaded_calibration_signature: tuple | None = None
        self._frame_index = 0
        self._frame_count = 0
        self._left = ""
        self._right = ""
        self._left_source_hint = ""
        self._right_source_hint = ""
        self._videos_from_sync = False
        # Commandes vidéo de Mesure (menu Fichier, volet) : avec une session
        # ouverte, c'est elle qui décide (voir `set_video_command_hook`).
        self._video_command_hook = None
        # Dossier de départ des choix de vidéos et sa mémoire (E1) : la
        # session les branche (`set_video_folder_hooks`).
        self._video_start_folder = lambda: ""
        self._remember_video_folder = lambda _path: None
        # Demande d'ouverture en cours. Le jeton change à chaque demande, à
        # chaque chargement direct et à chaque fermeture : une ouverture finie
        # après coup (autre prise, autre onglet, autre session) est ignorée.
        self._open_token = 0
        self._opening = False
        self._opening_text = ""
        self._open_pending: tuple[str, str] | None = None
        self._open_callbacks: list = []
        self._open_scope = None
        self._open_error = ("", "")
        self._openDone.connect(self._on_open_done, Qt.ConnectionType.QueuedConnection)
        # Fiche d'un poisson non enregistré (DataController) : changer
        # d'image ou lancer la lecture la quitterait. `guard(action, but)`
        # dit si le geste peut se faire ; sinon la fiche demande quoi faire
        # et rejoue `action` après la décision.
        self._leave_guard = None
        self._loading_videos = False
        self._measure_step = 0
        self._left_a = QPointF(self._INVALID, self._INVALID)
        self._left_b = QPointF(self._INVALID, self._INVALID)
        self._right_a = QPointF(self._INVALID, self._INVALID)
        self._right_b = QPointF(self._INVALID, self._INVALID)
        self._playing = False
        self._epipolar = False
        self._epipolar_ys: list[float] = []
        self._preview_tick = 0
        self._frames_ready = False
        # ── Affichage asynchrone ──────────────────────────────────────
        # Le decodage et le remap de l'image d'arret tournent dans un fil de
        # travail : avant, chaque deplacement de la barre bloquait
        # l'interface 50 a 150 ms. `_display_gen` periment les images en vol
        # quand la video ou la calibration change.
        self._display_worker: DisplayFrameWorker | None = None
        # Fil de l'ouverture en vol (`refresh_async`) : attendu à la fermeture.
        self._open_thread = None
        self._display_gen = 0
        self._display_inflight = False
        self._display_want: int | None = None
        self._display_shown = -1
        self._display_last_send = 0.0
        self._scrubbing = False
        self._scrub_index = 0
        self._scrub_timer = QTimer(self)
        self._scrub_timer.setSingleShot(True)
        self._scrub_timer.timeout.connect(self._pump_display)
        # Pose de l'image d'affichage et cadre de chaque vue, calcules une
        # fois par (paire, calibration).
        self._display_affine: dict = {}
        self._gpu_playback = False
        # Lecture image par image (lot U, E21) : quand la carte graphique ne
        # peut pas redresser la vidéo (rendu logiciel, modèle de calibration
        # hors du calcul), la lecture montre les images d'arrêt elles-mêmes,
        # à l'heure. Le cadrage de la lecture est alors celui de la pause par
        # construction ; la vidéo brute n'est plus jamais posée sur la vue
        # d'une prise calibrée.
        self._frame_play = False
        self._frame_play_start = (0.0, 0)
        self._frame_play_timer = QTimer(self)
        self._frame_play_timer.setInterval(FRAME_PLAY_INTERVAL_MS)
        self._frame_play_timer.timeout.connect(self._frame_play_tick)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)
        # Cartes rectifie -> brut, construites a la demande et jetees des que
        # la calibration ou la paire de videos change. Le jeton sert aux
        # caches d'overlay : ils savent ainsi que leurs coordonnees converties
        # ne valent plus rien, sans avoir a comparer des tableaux numpy.
        self._rect_mapping: dict[bool, RectMapping | None] = {True: None, False: None}
        self._rect_mapping_token = 0
        self.frameIndexChanged.connect(self._refresh_frames)
        self.frameIndexChanged.connect(self.absFrameChanged)
        for signal in (
            self.frameIndexChanged, self.frameCountChanged,
            self.videoMetaChanged, self.scrubChanged,
        ):
            signal.connect(self.numberingChanged)

    def set_image_provider(self, provider):
        self._images = provider

    def _on_distance(self, d: float):
        self._distance_mm = d
        self._update_measure_check()
        self.distanceMmChanged.emit()

    @Slot(str)
    def _on_service_error(self, msg: str):
        self._logs.append(msg)

    @Property(float, notify=distanceMmChanged)
    def distanceMm(self):
        return self._distance_mm

    @Property(int, notify=frameIndexChanged)
    def frameIndex(self):
        return self._frame_index

    @frameIndex.setter
    def frameIndex(self, i: int):
        if self._frame_count <= 0:
            return
        i = max(0, min(i, self._frame_count - 1))
        if self._frame_index != i:
            if not self._move_allowed(lambda: setattr(self, "frameIndex", i), "changer d'image"):
                # La barre et le compteur suivent `frameIndex`, resté le même.
                return
            self._frame_index = i
            self.frameIndexChanged.emit()

    def set_leave_guard(self, guard) -> None:
        """Branche la fiche du poisson sur les gestes qui changent d'image."""
        self._leave_guard = guard

    def _move_allowed(self, action, goal: str) -> bool:
        guard = self._leave_guard
        if self._loading_videos or not callable(guard):
            return True
        return bool(guard(action, goal))

    @Property(int, notify=frameCountChanged)
    def frameCount(self):
        return self._frame_count

    @Property(int, notify=previewTickChanged)
    def previewTick(self):
        return self._preview_tick

    @Property(bool, notify=previewTickChanged)
    def rectifiedReady(self):
        return self._frames_ready

    @Property(str, notify=leftVideoChanged)
    def leftVideo(self):
        return self._left

    @Property(str, notify=rightVideoChanged)
    def rightVideo(self):
        return self._right

    @Property(QObject, constant=True)
    def logs(self):
        return self._logs

    @Property(float, notify=videoMetaChanged)
    def leftFps(self):
        return self._service.left_fps()

    @Property(float, notify=videoMetaChanged)
    def rightFps(self):
        return self._service.right_fps()

    @Property(int, notify=absFrameChanged)
    def leftAbsFrame(self):
        return self._service.left_abs_frame(self._frame_index)

    @Slot(int, result=int)
    def leftAbsFrameAt(self, index: int) -> int:
        return self._service.left_abs_frame(index)

    @Slot(int, result=int)
    def alignedIndexFromLeftAbs(self, abs_frame: int) -> int:
        """Index timeline correspondant a une frame absolue du fichier gauche.

        Conversion inverse de leftAbsFrameAt, bornee a la timeline courante :
        c'est ce qui permet de rejouer une annotation enregistree en index
        absolu sans deplacer la lecture (seekFromLeftAbsFrame, lui, deplace).
        """
        return self._service.aligned_index_from_left_abs(abs_frame)

    @Property(int, notify=absFrameChanged)
    def rightAbsFrame(self):
        return self._service.right_abs_frame(self._frame_index)

    @Property(int, notify=videoMetaChanged)
    def leftSyncFrame(self):
        return self._service.left_sync_frame()

    @Property(int, notify=videoMetaChanged)
    def rightSyncFrame(self):
        return self._service.right_sync_frame()

    @Property(int, notify=videoMetaChanged)
    def syncOffset(self):
        return self._service.sync_offset()

    @Property(str, notify=videoMetaChanged)
    def syncOffsetLabel(self):
        return offset_text(self._service.sync_offset())

    @Property(bool, notify=videoMetaChanged)
    def videosFromSync(self):
        return self._videos_from_sync

    @Property(str, notify=videoMetaChanged)
    def leftVideoSourceHint(self):
        return self._left_source_hint

    @Property(str, notify=videoMetaChanged)
    def rightVideoSourceHint(self):
        return self._right_source_hint

    @Property(int, notify=videoMetaChanged)
    def frameWidth(self):
        return self._service.frame_width()

    @Property(int, notify=videoMetaChanged)
    def frameHeight(self):
        return self._service.frame_height()

    @Property(str, notify=videoMetaChanged)
    def resolutionDetail(self):
        """Détail derrière le « i » de Mesure : vidéos à une autre résolution
        que la mire de la calibration (`calib_resolution.describe`), vide si
        tout concorde. Ni alerte, ni doute : un détail (lot G)."""
        if not self._left or not self._right or self._frame_count <= 0:
            return ""
        # La calibration de la prise ouverte est toujours sur l'établi (D2).
        found = calib_resolution.describe(paths.camera_params_dir(), self._left, self._right)
        return found["detail"] if found else ""

    # ── Contrôle de la mesure ────────────────────────────────────────────
    def _update_measure_check(self) -> None:
        """Recalcule les doutes de la mesure affichée, AVANT d'annoncer la
        longueur : qui écoute `distanceMmChanged` lit un contrôle à jour."""
        check: dict = {}
        if self._distance_mm > 0 and self.canCompute:
            check = check_measurement(
                tuple((float(p.x()), float(p.y())) for p in (
                    self._left_a, self._left_b, self._right_a, self._right_b)),
                self._distance_mm,
                calibration_error_px=self._service.calibration_error_px(),
            )
        if check != self._measure_check:
            self._measure_check = check
            self.measureCheckChanged.emit()

    def measure_check(self) -> dict:
        """Contrôle de la mesure affichée (copie), vide sans mesure."""
        import copy

        return copy.deepcopy(self._measure_check)

    def calibration_sha256(self) -> str:
        """Empreinte de la calibration chargée (celle des vues rectifiées),
        vide sans calibration. Calculée une fois par calibration chargée."""
        signature = self._loaded_calibration_signature
        cached = getattr(self, "_calib_sha_cache", None)
        if cached is not None and cached[0] == signature and signature is not None:
            return cached[1]
        sha = ""
        if self._service.calibration_loaded() and self._service.calibration_dir():
            try:
                from src.annodb.rectify import calibration_sha256_of

                sha = calibration_sha256_of(Path(self._service.calibration_dir()))
            except Exception:  # noqa: BLE001 - calibration illisible : pas d'empreinte
                sha = ""
        self._calib_sha_cache = (signature, sha)
        return sha

    def prefetch_rectified(self, frame_index: int) -> bool:
        """La paire rectifiée de cette image est-elle prête ?

        Sinon, elle est lue et rectifiée dans un fil à part (une fois par
        image) et la réponse est non : l'appelant revient plus tard
        (« Ouvrir dans la vidéo », `session_controller._try_focus_fish`).
        Le fil de l'interface ne décode alors jamais l'image visée (200 ms
        sur les vidéos du client, profil du 07/12/2026). Sans calibration,
        le fil finit tout de suite et la réponse devient oui.
        """
        index = int(frame_index)
        if self._service.has_rectified(index):
            return True
        job = getattr(self, "_prefetch_job", None)
        if job is not None and job[0] == index:
            return not job[1].is_alive()
        thread = threading.Thread(target=self._service.get_rectified_pair, args=(index,),
                                  name="prefetch-rectified", daemon=True)
        self._prefetch_job = (index, thread)
        thread.start()
        return False

    def measure_points(self) -> dict:
        """Points A et B de la mesure affichée, à garder avec sa longueur
        (`annodb.measurement_points.build_points`), vide sans mesure.

        Les poignées sont en pixels de la vue rectifiée (là où elles ont été
        posées) ; les cartes de rectification les ramènent en pixels de
        l'image source de chaque vidéo, sans calibration : ce sont eux qui
        permettent de recalculer la longueur avec une autre calibration.
        """
        if self._distance_mm <= 0 or not self.canCompute:
            return {}
        from src.annodb.measurement_points import build_points

        rect_left = ((self._left_a.x(), self._left_a.y()), (self._left_b.x(), self._left_b.y()))
        rect_right = ((self._right_a.x(), self._right_a.y()), (self._right_b.x(), self._right_b.y()))
        size = (self._service.frame_width(), self._service.frame_height())
        raw = {}
        for left, rect in ((True, rect_left), (False, rect_right)):
            maps = self._service.left_rect_maps() if left else self._service.right_rect_maps()
            if maps is None:
                return {}
            # Sans pose d'affichage : la carte rend le pixel de l'image source.
            raw[left] = RectMapping(maps[0], maps[1], frame_size=size).map_points(list(rect))
        return build_points(
            raw_left=raw[True], raw_right=raw[False], rect_left=rect_left, rect_right=rect_right,
            left_frame_index=self._service.left_abs_frame(self._frame_index),
            right_frame_index=self._service.right_abs_frame(self._frame_index),
            image_size=size, length_mm=self._distance_mm,
            calibration_sha256=self.calibration_sha256(),
        )

    @Property("QVariantMap", notify=measureCheckChanged)
    def measureCheck(self):
        """Doutes, tolérance et écarts de la mesure affichée (pour la fiche)."""
        return self._measure_check

    @Property(bool, notify=measureCheckChanged)
    def measureDoubtful(self):
        return bool(self._measure_check.get("doubtful"))

    @Property(str, notify=measureCheckChanged)
    def measureDoubtText(self):
        """Les doutes, un par ligne, chacun avec son geste, ou vide."""
        reasons = self._measure_check.get("reasons") or []
        return "\n".join(f"{r['text']} {r['gesture']}" for r in reasons)

    @Property(int, notify=measureCheckChanged)
    def measureDoubtRightPoint(self):
        """Index (0 = A, 1 = B) du premier point droit à reprendre, ou -1."""
        for reason in self._measure_check.get("reasons") or []:
            if reason.get("code") == CHECK_EPIPOLAR:
                return int(reason.get("index", -1))
        return -1

    @Slot(int)
    def retakeRightPoint(self, idx: int) -> None:
        """« Reprendre le point A à droite » : retire ce point droit, le
        prochain clic sur la vue droite le repose."""
        self.removePoint(False, int(idx))

    def notify(self, kind: str, text: str) -> None:
        """Message en bas de l'écran (relayé par la session, `App.notify`).

        Il parle de la prise ouverte : il n'est montré que sur elle, et part
        quand on la quitte (jeu par profil du 07/12/2026 : « Poisson non
        retrouvé sur la vue de gauche » suivait sur Sessions et le bilan).
        """
        message = str(text or "").strip()
        if message and message not in self._take_notice_texts:
            self._take_notice_texts.append(message)
            del self._take_notice_texts[:-50]
        self.videoNotice.emit(kind, text)

    @Slot(str, result=bool)
    def isTakeNotice(self, text: str) -> bool:
        """Vrai si ce message a été envoyé par `notify` : il est propre à la
        prise ouverte (lu par `NoticeHost.scopeOf` à son arrivée)."""
        return str(text or "").strip() in self._take_notice_texts

    @Property(int, notify=videoMetaChanged)
    def leftVideoFrameCount(self):
        return self._service.left_video_frame_count()

    @Property(int, notify=videoMetaChanged)
    def rightVideoFrameCount(self):
        return self._service.right_video_frame_count()

    @Property(int, notify=measureStepChanged)
    def measureStep(self):
        return self._measure_step

    @Property(str, notify=measureStepChanged)
    def measureHint(self):
        hints = [
            "Cliquez le point A sur l'image gauche rectifiée",
            "Cliquez le point B sur l'image gauche rectifiée",
            "Cliquez le point A sur l'image droite rectifiée",
            "Cliquez le point B sur l'image droite rectifiée",
            "Faites glisser les poignées A/B pour ajuster la mesure",
        ]
        idx = min(self._measure_step, len(hints) - 1)
        return hints[idx]

    @Property(QPointF, notify=pointsChanged)
    def leftPointA(self):
        return self._left_a

    @Property(QPointF, notify=pointsChanged)
    def leftPointB(self):
        return self._left_b

    @Property(QPointF, notify=pointsChanged)
    def rightPointA(self):
        return self._right_a

    @Property(QPointF, notify=pointsChanged)
    def rightPointB(self):
        return self._right_b

    @Property(bool, notify=pointsChanged)
    def canCompute(self):
        return self._point_valid(self._left_a) and self._point_valid(self._left_b) and (
            self._point_valid(self._right_a) and self._point_valid(self._right_b)
        )

    @Property(bool, notify=playingChanged)
    def playing(self):
        return self._playing

    @Property(bool, notify=epipolarChanged)
    def epipolar(self):
        return self._epipolar

    @epipolar.setter
    def epipolar(self, v: bool):
        if self._epipolar != v:
            self._epipolar = v
            self._refresh_epipolar_lines()
            self.epipolarChanged.emit()

    def _refresh_epipolar_lines(self):
        ys: list[float] = []
        if self._epipolar:
            if self._point_valid(self._left_a):
                ys.append(float(self._left_a.y()))
            if self._point_valid(self._left_b):
                ys.append(float(self._left_b.y()))
        if ys != self._epipolar_ys:
            self._epipolar_ys = ys
            self.epipolarLinesChanged.emit()

    @Property(list, notify=epipolarLinesChanged)
    def epipolarLinesY(self):
        return self._epipolar_ys

    def _point_valid(self, p: QPointF) -> bool:
        return p.x() >= 0 and p.y() >= 0

    def _next_measure_step(self) -> int:
        """Return the first missing stereo point in placement order."""
        points = (self._left_a, self._left_b, self._right_a, self._right_b)
        for index, point in enumerate(points):
            if not self._point_valid(point):
                return index
        return 4

    def _clamp_right_y(self, idx: int, x: float, y: float) -> QPointF:
        if self._epipolar:
            if idx == 0 and self._point_valid(self._left_a):
                y = float(self._left_a.y())
            elif idx == 1 and self._point_valid(self._left_b):
                y = float(self._left_b.y())
        return QPointF(x, y)

    def _sync_right_y_from_left(self) -> None:
        if not self._epipolar:
            return
        if self._point_valid(self._left_a) and self._point_valid(self._right_a):
            self._right_a = QPointF(self._right_a.x(), self._left_a.y())
        if self._point_valid(self._left_b) and self._point_valid(self._right_b):
            self._right_b = QPointF(self._right_b.x(), self._left_b.y())

    def _refresh_frames(self) -> None:
        """Demande l'image d'arret de la frame courante, sans bloquer.

        Lecture : video brute (SyncVideoPlayer), aucun remap par frame. A
        l'arret, l'image « tout le champ » est decodee et rectifiee par le
        fil de travail ; la vue garde l'image precedente jusqu'a son arrivee.
        """
        if self._playing:
            return
        if self._images is None or self._frame_count <= 0 or not self._service.calibration_loaded():
            self._display_want = None
            self._set_frames_ready(False)
            return
        self._request_display(self._frame_index)

    def _set_frames_ready(self, ready: bool) -> None:
        if self._frames_ready == ready:
            return
        self._frames_ready = ready
        self.previewTickChanged.emit()
        self.framesUpdated.emit()
        # Perdre la rectification a l'arret bascule la vue sur la video brute :
        # l'overlay change d'espace exactement comme au lancement du play.
        self.overlaySpaceChanged.emit()
        self.pointsChanged.emit()

    def _request_display(self, index: int) -> None:
        self._display_want = int(index)
        self._pump_display()

    def _pump_display(self) -> None:
        """Envoie la derniere demande au fil de travail, une a la fois.

        Pendant un glissement, une demande au plus par SCRUB_INTERVAL_MS ;
        hors glissement (fleches, saisie, relachement), tout de suite.
        """
        if self._display_inflight or self._display_want is None:
            return
        if self._scrubbing:
            elapsed_ms = (time.perf_counter() - self._display_last_send) * 1000.0
            wait = SCRUB_INTERVAL_MS - elapsed_ms
            if wait > 0:
                if not self._scrub_timer.isActive():
                    self._scrub_timer.start(int(wait) + 1)
                return
        self._scrub_timer.stop()
        index = self._display_want
        self._display_want = None
        self._display_inflight = True
        self._display_last_send = time.perf_counter()
        if self._display_worker is None:
            self._display_worker = DisplayFrameWorker(self._service, self)
            self._display_worker.frameReady.connect(
                self._on_display_ready, Qt.ConnectionType.QueuedConnection)
        self._display_worker.request(self._display_gen, index)

    def _display_pending(self) -> bool:
        return self._display_inflight or self._display_want is not None

    @Slot(int, int, object, object)
    def _on_display_ready(self, generation: int, index: int, left, right) -> None:
        self._display_inflight = False
        current = generation == self._display_gen and (not self._playing or self._frame_play)
        if current and self._images is not None and left is not None and right is not None:
            self._images.set_image("measure_left", left)
            self._images.set_image("measure_right", right)
            was_ready = self._frames_ready
            self._frames_ready = True
            self._display_shown = int(index)
            self._preview_tick += 1
            self.previewTickChanged.emit()
            self.displayedFrameChanged.emit()
            # Le travail par image (detection IA, comptages) ne part que sur
            # l'image exacte, jamais sur une image de passage du glissement,
            # et une seule fois : si une demande attend encore, c'est elle
            # qui le declenchera.
            if (index == self._frame_index and not self._scrubbing
                    and self._display_want is None and not self._playing):
                self.framesUpdated.emit()
            if not was_ready:
                self.overlaySpaceChanged.emit()
                self.pointsChanged.emit()
        elif current and index == self._frame_index and not self._scrubbing:
            # Lecture ratee a l'arret : la vue retombe sur la video brute.
            self._set_frames_ready(False)
        self._pump_display()

    @Property(int, notify=displayedFrameChanged)
    def displayedFrameIndex(self):
        """Index timeline de l'image d'arret a l'ecran (-1 : aucune)."""
        return self._display_shown

    # ── Glissement de la barre de transport ──────────────────────────────

    @Property(bool, notify=scrubChanged)
    def scrubbing(self):
        return self._scrubbing

    @Property(int, notify=numberingChanged)
    def scrubLeftAbsFrame(self):
        return self._service.left_abs_frame(
            self._scrub_index if self._scrubbing else self._frame_index)

    def _clamp_index(self, index: int) -> int:
        return max(0, min(int(index), self._frame_count - 1))

    @Slot()
    def beginScrub(self) -> None:
        """Debut de glissement : l'image suit, la frame courante ne bouge pas.

        Tant que le bouton est tenu, `frameIndex` reste inchange : aucun
        comptage SQLite, aucune detection, aucun recalage des lecteurs caches.
        """
        if self._frame_count <= 0:
            return
        if not self._playing and not self._move_allowed(None, "changer d'image"):
            return
        if self._playing:
            self.togglePlay()
        self._scrubbing = True
        self._scrub_index = self._frame_index
        self.scrubChanged.emit()

    @Slot(int)
    def scrubTo(self, index: int) -> None:
        if self._frame_count <= 0:
            return
        index = self._clamp_index(index)
        if not self._scrubbing or not self._service.calibration_loaded():
            # Sans calibration, l'arret montre la video brute : seule la
            # frame courante la fait bouger (comportement d'avant).
            self.frameIndex = index
            return
        if index == self._scrub_index:
            return
        self._scrub_index = index
        self.scrubChanged.emit()
        if self._images is not None:
            self._request_display(index)

    @Slot(int)
    def endScrub(self, index: int) -> None:
        """Relachement : l'image exacte, puis le travail par image."""
        if self._frame_count <= 0:
            return
        index = self._clamp_index(index)
        self._scrubbing = False
        self._scrub_timer.stop()
        self.scrubChanged.emit()
        if self._frame_index != index:
            self.frameIndex = index
            if self._frame_index != index:
                # Refusé (fiche non enregistrée) : l'image de la fiche revient.
                self._refresh_frames()
        else:
            self._refresh_frames()

    # ── Aller a une image ou a un temps ────────────────────────────────

    @Property(int, notify=numberingChanged)
    def firstLeftAbsFrame(self):
        return self._service.left_abs_frame(0) if self._frame_count > 0 else 0

    @Property(int, notify=numberingChanged)
    def lastLeftAbsFrame(self):
        if self._frame_count <= 0:
            return 0
        return self._service.left_abs_frame(self._frame_count - 1)

    @Slot(str, result=int)
    def jumpTargetIndex(self, text: str) -> int:
        """Index timeline d'une saisie « aller a », borne ; -1 si illisible.

        Numerotation affichee partout en Mesure : numero d'image du fichier
        gauche a partir de 0 (celui de la base et des exports), temps du
        fichier gauche. « 10330 », « 5:44.33 », « 05:44 », « 344.3s ».
        """
        if self._frame_count <= 0:
            return -1
        target = parse_jump_text(text, self._service.left_fps())
        if target is None:
            return -1
        return self._service.aligned_index_from_left_abs(target)

    # ── Pose de l'image d'affichage ────────────────────────────────────

    def display_affine(self, left: bool) -> tuple:
        left = bool(left)
        cached = self._display_affine.get(left)
        if cached is None:
            if self._frame_count <= 0:
                return IDENTITY_AFFINE
            cached = tuple(float(v) for v in self._service.display_affine(left))
            self._display_affine[left] = cached
        return cached

    def display_frame(self, left: bool):
        """Cadre de la vue (x, y, l, h) en pixels de mesure, ou None."""
        left = bool(left)
        key = ("frame", left)
        if key not in self._display_affine:
            if self._frame_count <= 0:
                # Paire pas encore ouverte : rien à retenir, comme
                # display_affine. Retenir « aucun cadre » ici le gardait après
                # l'ouverture (juge final du 07/12/2026, cadres décalés).
                return None
            frame = self._service.display_frame(left)
            self._display_affine[key] = (
                tuple(float(v) for v in frame) if frame is not None else None)
        return self._display_affine[key]

    def display_home(self, left: bool):
        """Cadrage d'arrivee de la vue (x, y, l, h) en pixels de mesure, ou None."""
        left = bool(left)
        key = ("home", left)
        if key not in self._display_affine:
            if self._frame_count <= 0:
                return None
            home = self._service.display_home(left)
            self._display_affine[key] = (
                tuple(float(v) for v in home) if home is not None else None)
        return self._display_affine[key]

    # ── Lecture redressée par la carte graphique (lot T5) ───────────────

    @Property(bool, notify=gpuPlaybackChanged)
    def gpuPlayback(self):
        """L'écran sait redresser la vidéo pendant la lecture (rendu matériel).
        Posé par la page ; faux en rendu logiciel et par défaut."""
        return self._gpu_playback

    @gpuPlayback.setter
    def gpuPlayback(self, value: bool) -> None:
        value = bool(value)
        if value == self._gpu_playback:
            return
        self._gpu_playback = value
        self.gpuPlaybackChanged.emit()
        # La vidéo en lecture change d'espace : repères et cadres suivent.
        self._invalidate_rect_mapping()

    def playback_warp(self, left: bool):
        """Paramètres du redressement de la lecture pour une vue, ou None."""
        if not self._gpu_playback:
            return None
        key = ("warp", bool(left))
        if key not in self._display_affine:
            if self._frame_count <= 0:
                return None
            self._display_affine[key] = self._service.playback_warp(bool(left))
        return self._display_affine[key]

    def playback_rectified(self) -> bool:
        """La lecture montre la vidéo redressée, au cadrage exact de la pause :
        les repères n'ont alors rien à recaler."""
        return (self._gpu_playback and self.playback_warp(True) is not None
                and self.playback_warp(False) is not None)

    @Property(list, notify=displayGeometryChanged)
    def leftPlaybackWarp(self):
        """Paramètres du redressement de la vue gauche en lecture, ou []."""
        return list(self.playback_warp(True) or ()) if self.playback_rectified() else []

    @Property(list, notify=displayGeometryChanged)
    def rightPlaybackWarp(self):
        return list(self.playback_warp(False) or ()) if self.playback_rectified() else []

    def player_affine(self, left: bool):
        """Pose de la video brute : pixel brut = a * pixel de mesure + b.

        Le lecteur occupe le cadre de la vue (meme zone que l'image d'arret) ;
        None sans calibration (lecteur pose sur le cadre de mesure).
        """
        frame = self.display_frame(left)
        width = self._service.frame_width()
        height = self._service.frame_height()
        if frame is None or width <= 0 or height <= 0:
            return None
        x0, y0, fw, fh = frame
        ax = width / fw
        ay = height / fh
        return (ax, ay, -x0 * ax, -y0 * ay)

    @Property(list, notify=displayGeometryChanged)
    def leftDisplayAffine(self):
        """[ax, ay, bx, by] : pixel d'affichage = a * pixel de mesure + b."""
        return list(self.display_affine(True))

    @Property(list, notify=displayGeometryChanged)
    def rightDisplayAffine(self):
        return list(self.display_affine(False))

    @Property(list, notify=displayGeometryChanged)
    def leftDisplayFrame(self):
        """[x, y, largeur, hauteur] du cadre de la vue gauche, ou []."""
        frame = self.display_frame(True)
        return list(frame) if frame is not None else []

    @Property(list, notify=displayGeometryChanged)
    def rightDisplayFrame(self):
        frame = self.display_frame(False)
        return list(frame) if frame is not None else []

    @Property(list, notify=displayGeometryChanged)
    def leftDisplayHome(self):
        """[x, y, largeur, hauteur] du cadrage d'arrivee sans coins noirs, ou []."""
        home = self.display_home(True)
        return list(home) if home is not None else []

    @Property(list, notify=displayGeometryChanged)
    def rightDisplayHome(self):
        home = self.display_home(False)
        return list(home) if home is not None else []

    @Slot()
    def shutdown(self) -> None:
        """Fermeture de l'application : les vidéos sont rendues.

        Les lecteurs de la prise ouverte (gardés d'un onglet à l'autre, lot
        T1) sont fermés, et une ouverture en vol est attendue : ses lecteurs
        ne seront posés nulle part, son fil les ferme lui-même. Sous Windows,
        une vidéo encore ouverte ne peut être ni déplacée ni effacée
        (« WinError 32 » au nettoyage de trois modules de tests, 18/12/2026).
        """
        if self._display_worker is not None:
            self._display_worker.stop()
        self._cancel_opening()
        opener, self._open_thread = self._open_thread, None
        if opener is not None and getattr(opener, "is_alive", lambda: False)():
            opener.join(OPEN_CLOSE_WAIT_S)
        # Une ouverture finie juste avant, dont le résultat attend encore dans
        # la file : il est reçu ici (périmé, ses lecteurs sont rendus).
        QCoreApplication.sendPostedEvents(self, QEvent.Type.MetaCall)
        self._service.clear_videos()

    def _saved_sync_paths(self) -> tuple[str, str]:
        p = paths.cam_param("videos.txt")
        if not p.is_file():
            return "", ""
        lines = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        left = lines[0] if lines else ""
        right = lines[1] if len(lines) > 1 else ""
        return left, right

    def _has_sync_metadata(self) -> bool:
        return paths.cam_param("sync_frames.npy").is_file()

    def _normalize_path(self, path: str) -> str:
        if not path:
            return ""
        try:
            return _resolved(str(path))
        except OSError:
            return path

    def _resolve_video_path(self, path: str) -> str:
        if not path:
            return ""
        candidates = [Path(path)]
        if not candidates[0].is_absolute():
            candidates.append(paths.app_data_root() / path)
            candidates.append(paths.app_root() / path)
        for cand in candidates:
            try:
                if cand.is_file():
                    return _resolved(str(cand))
            except OSError:
                continue
        return path

    def _read_videos_txt(self) -> tuple[str, str]:
        left, right = self._saved_sync_paths()
        return self._resolve_video_path(left), self._resolve_video_path(right)

    def _update_video_source_hints(self) -> None:
        saved_left, saved_right = self._saved_sync_paths()
        has_sync = self._has_sync_metadata()
        cur_left = self._normalize_path(self._left)
        cur_right = self._normalize_path(self._right)
        saved_left_n = self._normalize_path(saved_left)
        saved_right_n = self._normalize_path(saved_right)

        left_from_sync = bool(cur_left and saved_left_n and cur_left == saved_left_n and has_sync)
        right_from_sync = bool(cur_right and saved_right_n and cur_right == saved_right_n and has_sync)
        both_sync = left_from_sync and right_from_sync and bool(cur_left and cur_right)
        self._videos_from_sync = both_sync

        if left_from_sync:
            self._left_source_hint = "" if both_sync else "Importée depuis Sync"
        elif cur_left:
            self._left_source_hint = "Import manuel (PC)"
        else:
            self._left_source_hint = ""

        if right_from_sync:
            self._right_source_hint = "" if both_sync else "Importée depuis Sync"
        elif cur_right:
            self._right_source_hint = "Import manuel (PC)"
        else:
            self._right_source_hint = ""

    def _cloud_only_video(self, *videos: str) -> str:
        """Première vidéo OneDrive « à la demande » pas encore sur ce PC, ou ""."""
        try:
            from src.util import storage_config as _fish_vision_on_path  # noqa: F401
            from src.annodb.fingerprint import cloud_only
        except ImportError:
            return ""
        for path in videos:
            if path and cloud_only(path):
                return path
        return ""

    def _apply_videos(self, opened: dict | None = None):
        if not self._left or not self._right:
            return
        left = self._resolve_video_path(self._left)
        right = self._resolve_video_path(self._right)
        self._left = left
        self._right = right
        cloud = self._cloud_only_video(left, right)
        if cloud:
            # Ouvrir téléchargerait plusieurs Go sur le fil de l'interface, ou
            # échouerait hors connexion (X9) : on le dit, on n'ouvre pas.
            from src.annodb.fingerprint import cloud_only_text
            from src.controllers.notices import NOTICE_WARNING

            text = cloud_only_text(cloud)
            self._logs.append(f"[!] {text}")
            self._service.clear_videos()
            if self._frame_count != 0:
                self._frame_count = 0
                self.frameCountChanged.emit()
            self.videoMetaChanged.emit()
            self.videoNotice.emit(NOTICE_WARNING, text)
            return
        self._logs.append("── Chargement des vidéos de mesure ──")
        self._service.set_videos(left, right, opened)
        self._set_open_error(self._service.open_error())
        count = self._service.frame_count()
        if count != self._frame_count:
            self._frame_count = count
            self.frameCountChanged.emit()
        # Les cartes dependent de la taille de l'image : changer de paire les
        # perime autant que changer de calibration. Apres la mise a jour du
        # nombre d'images : la vue relit aussitot la pose de l'image, et
        # l'aurait lue « sans paire » (identite) sans plus etre prevenue.
        self._invalidate_rect_mapping()
        if count <= 0:
            self._logs.append(
                "[!] Frise vide ou vidéos illisibles : vérifiez sync_frames.npy "
                "et les chemins dans videos.txt")
        self.videoMetaChanged.emit()
        # Nouvelle paire = nouvelle synchro : les images absolues changent
        # même si l'index reste le même.
        self.absFrameChanged.emit()
        if self._frame_count > 0 and self._frame_index >= self._frame_count:
            self._loading_videos = True
            try:
                self.frameIndex = 0
            finally:
                self._loading_videos = False
        self._update_video_source_hints()
        self._refresh_frames()

    def _log_video_origin(self) -> None:
        """Journalise la paire chargee et sa provenance.

        « Quelle video est chargee, d'ou, de sync ? d'avant, genre une
        ancienne session ? » - la console ne le disait nulle part.
        """
        saved_left, saved_right = self._saved_sync_paths()
        has_sync = self._has_sync_metadata()
        for side, current, saved in (
            ("G", self._left, saved_left),
            ("D", self._right, saved_right),
        ):
            same = bool(
                current
                and saved
                and self._normalize_path(current) == self._normalize_path(saved)
            )
            if same and has_sync:
                origin = "paire synchronisée (videos.txt + sync_frames.npy)"
            elif same:
                origin = "videos.txt, mais aucune synchro enregistrée"
            else:
                origin = "choix manuel, hors paire synchronisée"
            self._logs.append(f"  Vidéo {side} : {current or '(aucune)'}")
            self._logs.append(f"    provenance : {origin}")

    @Property(str, notify=videoMetaChanged)
    def calibrationSummary(self):
        """« 19/08/2026 19:03 · calcul local · Erreur de calibration : 0,54 px », ou vide.

        Le texte vient de `paths.calibration_summary` (même ligne qu'en
        Préférences) : c'est là que se choisissent ses mots.
        """
        return self._service.calibration_summary()

    @Property(str, notify=videoMetaChanged)
    def calibrationDir(self):
        return self._service.calibration_dir()

    def _calibration_signature(self) -> tuple | None:
        """Empreinte légère des fichiers de calibration de l'établi (chemin,
        taille, date) : 20 lectures de dossier, pas une ligne de numpy."""
        try:
            from src.util import paths

            base = paths.camera_params_dir()
            files = (sorted(base.glob("*.npy")) + sorted((base / "verify").glob("*.npy"))
                     + [f for f in (base / "manifest.json", base / "calib_meta.json") if f.is_file()])
            return (str(base),) + tuple(
                (f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files
            )
        except OSError:
            return None

    @Slot()
    def loadCalibration(self):
        # Entrée dans Mesure (page ou « Ouvrir dans la vidéo ») : la même
        # calibration, déjà en mémoire, n'est pas relue. La relire vidait les
        # cartes de rectification, recalculées aussitôt sur le fil de
        # l'interface (70 ms par entrée, profil du 07/12/2026). Une autre
        # calibration (fichiers changés) est relue comme avant.
        signature = self._calibration_signature()
        if (signature is not None and signature == self._loaded_calibration_signature
                and self._service.calibration_loaded()):
            # Les contrôles de la mesure et l'image affichée suivent la paire
            # ouverte (une autre prise peut être sous la même calibration) ;
            # seules la relecture et les cartes, inchangées, sont épargnées.
            self._update_measure_check()
            self._refresh_frames()
            return
        self._service.load_calibration()
        self._loaded_calibration_signature = (
            signature if self._service.calibration_loaded() else None
        )
        # Nouvelle calibration = nouvelles cartes de rectification. Sans cette
        # invalidation, l'overlay serait recale avec les cartes de la
        # calibration precedente - une erreur silencieuse de quelques pixels.
        self._invalidate_rect_mapping()
        self.videoMetaChanged.emit()
        self._update_measure_check()
        self._refresh_frames()

    @Slot()
    def togglePlay(self):
        if self._playing and self._frame_play:
            # Lecture image par image : l'image à l'écran est déjà une image
            # d'arrêt ; on demande seulement celle de la position exacte.
            self._frame_play_timer.stop()
            self._frame_play = False
            self._playing = False
            self._refresh_frames()
        elif self._playing:
            self._playing = False
            # L'image d'arret d'avant la lecture est perimee : la vue garde la
            # video redressee (meme cadrage) jusqu'a l'arrivee de l'image de
            # la position atteinte, plutot que de montrer un instant
            # l'ancienne image.
            self._frames_ready = False
            self._display_shown = -1
            self._refresh_frames()
            self.previewTickChanged.emit()
        elif self._frame_count > 0:
            if not self._move_allowed(self.togglePlay, "lancer la lecture"):
                return
            self._playing = True
            self._display_want = None
            self._scrub_timer.stop()
            if self._service.calibration_loaded() and not self.playback_rectified():
                self._frame_play = True
                self._frame_play_start = (time.perf_counter(), self._frame_index)
                self._frame_play_timer.start()
        self.playingChanged.emit()
        # Lecture et arret n'affichent pas la meme image : les poignees A/B
        # dessinees changent d'espace, l'overlay aussi. Sans ces deux
        # notifications, les liaisons QML gardaient les coordonnees de l'etat
        # precedent et les marqueurs restaient a cote du poisson.
        self.overlaySpaceChanged.emit()
        self.pointsChanged.emit()

    @Property(bool, notify=playingChanged)
    def framePlayback(self):
        """Lecture en cours, montrée par les images d'arrêt (pas de vidéo
        redressée possible) : l'écran garde l'image d'arrêt affichée."""
        return self._playing and self._frame_play

    def _frame_play_tick(self) -> None:
        if not (self._playing and self._frame_play):
            self._frame_play_timer.stop()
            return
        started, first = self._frame_play_start
        fps = float(self._service.left_fps() or 0.0) or 30.0
        target = first + int((time.perf_counter() - started) * fps)
        last = self._frame_count - 1
        if target >= last:
            self._frame_index = last
            self.frameIndexChanged.emit()
            self.togglePlay()
            return
        if target == self._frame_index:
            return
        self._frame_index = target
        self.frameIndexChanged.emit()
        self._request_display(target)

    @Slot(int)
    def seekFromLeftAbsFrame(self, abs_frame: int) -> None:
        """Sync timeline depuis le lecteur vidéo (frame absolue fichier gauche)."""
        if self._frame_count <= 0:
            return
        idx = self._service.aligned_index_from_left_abs(abs_frame)
        if self._frame_index == idx:
            return
        self._frame_index = idx
        self.frameIndexChanged.emit()
        if not self._playing:
            self._refresh_frames()

    @Slot(int)
    def stepFrame(self, delta: int):
        if self._playing:
            self.togglePlay()
        self.frameIndex = self._frame_index + delta

    @Slot()
    def toggleEpipolar(self):
        self.epipolar = not self._epipolar

    def set_video_command_hook(self, hook) -> None:
        """Branche la session sur les commandes vidéo de Mesure.

        `hook(command) -> bool` reçoit `VIDEO_PICK_LEFT`, `VIDEO_PICK_RIGHT`,
        `VIDEO_FROM_SYNC` ou `VIDEO_RELOAD` et renvoie True s'il a traité la
        commande. Avec une session ouverte, aucune de ces commandes ne charge
        de vidéo ici : les vidéos du site s'ajoutent par la session, seul
        chemin qui crée une prise (lot F). Sans session, le comportement
        d'origine est gardé.
        """
        self._video_command_hook = hook

    def _video_command_handled(self, command: str) -> bool:
        hook = self._video_command_hook
        return bool(callable(hook) and hook(command))

    def set_video_folder_hooks(self, start, remember) -> None:
        """Dossier où s'ouvre le choix d'une vidéo, et sa mémoire (E1) :
        `Sessions.videoStartFolder` et `Sessions.rememberVideoFolder`."""
        self._video_start_folder = start
        self._remember_video_folder = remember

    def _pick_video(self, title: str) -> str:
        path, _ = QFileDialog.getOpenFileName(
            None, title, str(self._video_start_folder() or ""), VIDEO_FILTER)
        if path:
            self._remember_video_folder(path)
        return path

    @Slot()
    def pickLeftVideo(self):
        if self._video_command_handled(VIDEO_PICK_LEFT):
            return
        path = self._pick_video("Vidéo gauche")
        if path:
            self._cancel_opening()
            self._left = path
            self.leftVideoChanged.emit()
            self._apply_videos()

    @Slot()
    def pickRightVideo(self):
        if self._video_command_handled(VIDEO_PICK_RIGHT):
            return
        path = self._pick_video("Vidéo droite")
        if path:
            self._cancel_opening()
            self._right = path
            self.rightVideoChanged.emit()
            self._apply_videos()

    @Slot()
    def reloadActivePair(self):  # noqa: N802 - API QML
        """« Recharger dernière paire » : la prise active, sans rien rattacher."""
        if self._video_command_handled(VIDEO_RELOAD):
            return
        self.refresh("", "")

    @Slot()
    def loadVideosFromSync(self):
        if self._video_command_handled(VIDEO_FROM_SYNC):
            return
        left, right = self._read_videos_txt()
        if not left or not right:
            self._logs.append(
                "[!] videos.txt absent ou incomplet : enregistrez la synchro "
                "(Caler sur les images affichées, Enregistrer le début et la fin)")
            return
        if not Path(left).is_file() or not Path(right).is_file():
            self._logs.append(
                f"[!] Fichier vidéo introuvable :\n  G : {left}\n  D : {right}")
            return
        self.refresh(left, right)

    def set_distance_mm(self, mm: float):
        self._distance_mm = mm
        self._update_measure_check()
        self.distanceMmChanged.emit()

    @Slot(
        float, float, float, float,
        float, float, float, float, float,
    )
    def applySparseBBoxMeasure(
        self,
        left_ax: float,
        left_ay: float,
        left_bx: float,
        left_by: float,
        right_ax: float,
        right_ay: float,
        right_bx: float,
        right_by: float,
        length_mm: float,
    ):
        self._left_a = QPointF(left_ax, left_ay)
        self._left_b = QPointF(left_bx, left_by)
        self._right_a = QPointF(right_ax, right_ay)
        self._right_b = QPointF(right_bx, right_by)
        self._measure_step = 4
        self._distance_mm = float(length_mm)
        self.measureStepChanged.emit()
        self.pointsChanged.emit()
        self._refresh_epipolar_lines()
        self._update_measure_check()
        self.distanceMmChanged.emit()
        self._logs.append(f"Mesure : {length_mm:.1f} mm")

    def rectified_pair(self, frame_index: int):
        return self._service.get_rectified_pair(frame_index)

    def raw_pair(self, frame_index: int):
        return self._service.get_raw_pair(frame_index)

    def left_rectifier(self):
        """Fonction de rectification de la vue gauche, ou None sans calibration.

        Utilisable depuis un autre thread : les cartes sont en lecture seule.
        """
        maps = self._service.left_rect_maps()
        if maps is None:
            return None
        map_x, map_y = maps

        def rectify(frame):
            return cv2.remap(frame, map_x, map_y, cv2.INTER_LINEAR)

        return rectify

    # ── Recalage de l'overlay entre image rectifiee et image brute ─────

    def _invalidate_rect_mapping(self) -> None:
        self._rect_mapping = {True: None, False: None}
        self._rect_mapping_token += 1
        # Memes declencheurs pour l'image d'affichage : une image en vol ou
        # deja montree appartient a l'ancienne paire ou calibration.
        self._display_gen += 1
        self._display_shown = -1
        self._display_affine = {}
        self.displayGeometryChanged.emit()
        self.overlaySpaceChanged.emit()
        self.pointsChanged.emit()

    def rect_mapping(self, left: bool = True) -> RectMapping:
        """Conversion rectifie -> image affichee pour une vue, jamais None.

        Sans calibration ou sans video, elle est l'identite exacte : l'image
        affichee est alors la meme dans les deux etats et il n'y a rien a
        recaler. C'est la seule fabrique de cette conversion dans
        l'application - tout le reste s'appuie dessus.
        """
        left = bool(left)
        cached = self._rect_mapping.get(left)
        if cached is not None:
            return cached
        mapping = RectMapping.identity()
        try:
            # Lecture redressée par la carte graphique : la vidéo est déjà
            # dans le repère de la pause, la conversion est l'identité.
            maps = None if self.playback_rectified() else (
                self._service.left_rect_maps() if left
                else self._service.right_rect_maps()
            )
            if maps is not None:
                # La video brute est posee sur le cadre de la vue (celui de
                # l'image tout le champ) : on y ramene le point par
                # l'affinite inverse de cette pose.
                mapping = RectMapping(
                    maps[0], maps[1],
                    frame_size=(
                        self._service.frame_width(), self._service.frame_height(),
                    ),
                    display_affine=self.player_affine(left),
                )
        except Exception as exc:
            # Une calibration illisible ne doit pas emporter l'affichage avec
            # elle : sans cartes, on retombe sur l'identite et l'overlay reste
            # peint - au mauvais endroit pendant la lecture, mais visible, et
            # la console dit pourquoi.
            self._logs.append(f"[!] Recalage des repères indisponible : {exc}")
        self._rect_mapping[left] = mapping
        return mapping

    def rect_mapping_token(self) -> int:
        """Change des que les cartes changent - clef de cache pour l'overlay."""
        return self._rect_mapping_token

    def overlay_remap_active(self) -> bool:
        """Vrai quand l'overlay doit etre recale sur l'image brute affichee.

        La vue affiche l'image rectifiee seulement a l'arret et quand elle est
        prete : `showRectified = rectifiedReady && !playing`. Dans tous les
        autres cas c'est la video brute qui est a l'ecran, et l'overlay, lui,
        raisonne en pixels rectifies.
        """
        if self._frames_ready and (not self._playing or self._frame_play):
            # Image rectifiee a l'ecran : rien a recaler, et surtout aucune
            # carte a construire. Cette sortie precoce est ce qui garde le
            # chemin d'arret exactement aussi rapide qu'avant.
            return False
        if self._frame_count <= 0 or not self._service.calibration_loaded():
            # Sans paire de videos ou sans calibration il n'existe pas de
            # cartes : l'image affichee est la meme dans les deux etats.
            return False
        return not self.rect_mapping(True).is_identity

    @Property(bool, notify=overlaySpaceChanged)
    def overlayRemapActive(self):
        return self.overlay_remap_active()

    @Slot(bool, float, float, result=QPointF)
    def mapRectToDisplay(self, left: bool, x: float, y: float) -> QPointF:
        """Un point rectifie dans l'espace de l'image affichee, ou lui-meme."""
        if not self.overlay_remap_active():
            return QPointF(float(x), float(y))
        dx, dy = self.rect_mapping(left).map_point(float(x), float(y))
        return QPointF(dx, dy)

    def _display_point(self, left: bool, point: QPointF) -> QPointF:
        if not self._point_valid(point) or not self.overlay_remap_active():
            return point
        dx, dy = self.rect_mapping(left).map_point(point.x(), point.y())
        return QPointF(dx, dy)

    # Les quatre poignees de mesure restent stockees en rectifie - c'est
    # l'espace ou l'operateur les a posees et ou la triangulation les lit.
    # Seul le dessin passe par ces proprietes-la, pour que les points ne
    # glissent pas hors du poisson quand la lecture montre l'image brute.
    @Property(QPointF, notify=pointsChanged)
    def leftPointADisplay(self):
        return self._display_point(True, self._left_a)

    @Property(QPointF, notify=pointsChanged)
    def leftPointBDisplay(self):
        return self._display_point(True, self._left_b)

    @Property(QPointF, notify=pointsChanged)
    def rightPointADisplay(self):
        return self._display_point(False, self._right_a)

    @Property(QPointF, notify=pointsChanged)
    def rightPointBDisplay(self):
        return self._display_point(False, self._right_b)

    @Slot()
    def clearPoints(self):
        self._measure_step = 0
        inv = QPointF(self._INVALID, self._INVALID)
        self._left_a = self._left_b = self._right_a = self._right_b = inv
        self._distance_mm = 0.0
        self.measureStepChanged.emit()
        self.pointsChanged.emit()
        self._refresh_epipolar_lines()
        self._update_measure_check()
        self.distanceMmChanged.emit()
        self._logs.append("Points effacés")

    @Slot(bool, float, float)
    def placePoint(self, left: bool, x: float, y: float):
        if self._frame_count <= 0 or self._playing:
            return
        idx = 0
        if left:
            if self._measure_step == 0:
                idx = 0
            elif self._measure_step == 1:
                idx = 1
            else:
                return
        elif self._measure_step == 2:
            idx = 0
        elif self._measure_step == 3:
            idx = 1
        else:
            return
        pt = self._clamp_right_y(idx, x, y) if not left else QPointF(x, y)
        if left:
            if self._measure_step == 0:
                self._left_a = pt
            elif self._measure_step == 1:
                self._left_b = pt
            else:
                return
            self._sync_right_y_from_left()
        elif self._measure_step == 2:
            self._right_a = pt
        elif self._measure_step == 3:
            self._right_b = pt
        else:
            return
        self._measure_step = self._next_measure_step()
        self.measureStepChanged.emit()
        self.pointsChanged.emit()
        self._refresh_epipolar_lines()
        side = "gauche" if left else "droite"
        label = "A" if self._measure_step <= 2 else "B"
        self._logs.append(f"Point {side} {label} : ({pt.x():.1f}, {pt.y():.1f})")
        if self._measure_step == 4:
            self.computeMeasure()

    @Slot(bool, int)
    def removePoint(self, left: bool, idx: int):
        if self._frame_count <= 0 or self._playing or idx not in (0, 1):
            return
        current = (
            (self._left_a, self._left_b) if left else (self._right_a, self._right_b)
        )[idx]
        if not self._point_valid(current):
            return
        invalid = QPointF(self._INVALID, self._INVALID)
        if left and idx == 0:
            self._left_a = invalid
        elif left:
            self._left_b = invalid
        elif idx == 0:
            self._right_a = invalid
        else:
            self._right_b = invalid
        self._measure_step = self._next_measure_step()
        self._distance_mm = 0.0
        self.measureStepChanged.emit()
        self.pointsChanged.emit()
        self._refresh_epipolar_lines()
        self._update_measure_check()
        self.distanceMmChanged.emit()
        side = "gauche" if left else "droite"
        label = "A" if idx == 0 else "B"
        self._logs.append(f"Point {side} {label} effacé")

    @Slot(bool, int, float, float)
    def movePoint(self, left: bool, idx: int, x: float, y: float):
        if self._frame_count <= 0 or self._playing:
            return
        if idx not in (0, 1):
            return
        current = (
            (self._left_a, self._left_b) if left else (self._right_a, self._right_b)
        )[idx]
        if not self._point_valid(current):
            return
        pt = self._clamp_right_y(idx, x, y) if not left else QPointF(x, y)
        if left:
            if idx == 0:
                self._left_a = pt
            else:
                self._left_b = pt
            self._sync_right_y_from_left()
        elif idx == 0:
            self._right_a = pt
        else:
            self._right_b = pt
        self.pointsChanged.emit()
        self._refresh_epipolar_lines()

    @Slot()
    def finishPointDrag(self):
        if not self.canCompute:
            return
        self._sync_right_y_from_left()
        self.pointsChanged.emit()
        self._refresh_epipolar_lines()
        self.computeMeasure()

    @Slot()
    def computeMeasure(self):
        if not self.canCompute:
            self._logs.append("[!] Placez les 4 points (A et B sur chaque vue)")
            return
        self._logs.append("── Calcul longueur 3D ──")
        self._service.measure_segment(self._left_a, self._left_b, self._right_a, self._right_b)

    # ── Ouverture hors du fil de l'interface (lot T, E11) ────────────────

    @Property(bool, notify=openingChanged)
    def opening(self):
        """Vrai pendant l'ouverture des vidéos d'une prise, en tâche de fond."""
        return self._opening

    @Property(str, notify=openingChanged)
    def openingText(self):
        """Ce que dit la ligne d'attente (« Ouverture de la prise 1 »)."""
        return self._opening_text

    @Property(str, notify=openingChanged)
    def openError(self):
        """Cause du dernier échec d'ouverture, en mots, avec le fichier ; "" sinon."""
        return self._open_error[0]

    @Property(str, notify=openingChanged)
    def openErrorRemedy(self):
        """Ce qu'il faut faire après cet échec."""
        return self._open_error[1]

    def _set_open_error(self, detail: str) -> None:
        """Traduit le détail technique d'un échec (R-ERREUR) ; "" l'efface."""
        error = ("", "")
        if detail:
            cause, remedy = human_error(detail)
            named = Path(str(detail).split(": ", 1)[-1])
            error = (f"{cause} : « {named.name} »" if named.suffix else cause, remedy)
        if error != self._open_error:
            self._open_error = error
            self.openingChanged.emit()

    def _cancel_opening(self) -> None:
        """Périme l'ouverture en vol : son résultat ne sera appliqué nulle part."""
        self._open_token += 1
        self._open_pending = None
        self._open_callbacks = []
        self._open_scope = None
        if self._opening:
            self._opening = False
            self.openingChanged.emit()

    @Slot()
    def cancelOpening(self) -> None:  # noqa: N802 - API QML
        """Autre onglet, autre prise, autre session : l'ouverture demandée
        n'a plus lieu d'être."""
        self._cancel_opening()

    def _wanted_pair(self, left_fallback: str, right_fallback: str) -> tuple[str, str]:
        txt_left, txt_right = self._read_videos_txt()
        return (self._resolve_video_path(left_fallback) or txt_left or self._left,
                self._resolve_video_path(right_fallback) or txt_right or self._right)

    def refresh_async(self, left_fallback: str = "", right_fallback: str = "", *,
                      label: str = "", on_done=None, scope=None) -> None:
        """`refresh`, les vidéos ouvertes hors du fil de l'interface.

        L'écran montre la ligne d'attente tout de suite ; `on_done(ouverte)`
        est rappelé sur le fil de l'interface quand la prise est affichée, ou
        son échec dit. Une demande plus récente, un chargement direct ou une
        fermeture périme celle-ci : son rappel n'est alors jamais appelé et
        ses lecteurs sont rendus. La même paire redemandée pendant son
        ouverture ne repart pas de zéro. `scope` : contexte dans lequel la
        paire est posée à l'arrivée (`Sessions.quietLoads` : rien n'est
        rattaché), le même qu'à la demande.
        """
        left, right = self._wanted_pair(left_fallback, right_fallback)
        if self._opening and self._open_pending == (left, right):
            if on_done is not None:
                self._open_callbacks.append(on_done)
            return
        if (not left or not right or self._cloud_only_video(left, right)
                or self._service.has_pair_open(left, right)):
            # Rien à attendre : pas de vidéos, vidéo restée dans le nuage, ou
            # lecteurs déjà ouverts sur cette paire (ils sont gardés).
            self.refresh(left_fallback, right_fallback)
            if on_done is not None:
                on_done(self._frame_count > 0)
            return
        self._cancel_opening()
        if self._left or self._frame_count > 0:
            # Une autre paire est à l'écran : elle ne reste pas affichée sous
            # la synchro et la calibration de la nouvelle.
            self._reset_view()
        token = self._open_token
        self._open_pending = (left, right)
        self._open_callbacks = [on_done] if on_done is not None else []
        self._open_scope = scope
        self._opening_text = label or OPENING_TEXT
        self._opening = True
        self._open_error = ("", "")
        self.openingChanged.emit()
        service = self._service

        def work() -> None:
            try:
                opened = service.open_readers(left, right)
            except Exception as exc:  # noqa: BLE001 - dit en mots par R-ERREUR
                opened = {"left": None, "right": None,
                          "error": f"{type(exc).__name__}: {exc}"}
            try:
                if token == self._open_token:
                    self._openDone.emit(token, left, right, opened)
                    return
            except RuntimeError:  # contrôleur détruit (fermeture)
                pass
            # Demande périmée ou application fermée : personne ne recevra ces
            # lecteurs, ils sont fermés ici (fichiers rendus).
            for reader in (opened.get("left"), opened.get("right")):
                if reader is not None:
                    reader.close()

        self._open_thread = threading.Thread(target=work, daemon=True)
        self._open_thread.start()

    @Slot(int, str, str, object)
    def _on_open_done(self, token: int, left: str, right: str, opened) -> None:
        if token != self._open_token or not self._opening:
            # Demande périmée : rien n'est appliqué, les lecteurs sont rendus.
            self._service._retire_readers([opened.get("left"), opened.get("right")])
            return
        callbacks, self._open_callbacks = self._open_callbacks, []
        scope, self._open_scope = self._open_scope, None
        self._open_pending = None
        self._opening = False
        with scope() if scope is not None else contextlib.nullcontext():
            self._refresh(left, right, opened)
        self.openingChanged.emit()
        for callback in callbacks:
            callback(self._frame_count > 0)

    @Slot(str, str)
    def refresh(self, left_fallback: str = "", right_fallback: str = ""):
        # Chargement direct : une ouverture en vol est périmée.
        self._cancel_opening()
        self._refresh(left_fallback, right_fallback)

    def _refresh(self, left_fallback: str = "", right_fallback: str = "",
                 opened: dict | None = None) -> None:
        self._logs.append("═══ Préparation de l'onglet Mesure ═══")
        # Des lecteurs déjà ouverts sont ceux de la paire demandée.
        left, right = ((left_fallback, right_fallback) if opened is not None
                       else self._wanted_pair(left_fallback, right_fallback))
        if not left or not right:
            self._logs.append("[!] Aucune vidéo : importez-les depuis la synchronisation ou la calibration")
            self._frame_count = 0
            self.frameCountChanged.emit()
            self._update_video_source_hints()
            self.videoMetaChanged.emit()
            return
        same = left == self._left and right == self._right
        prev = self._frame_index
        if left != self._left:
            self._left = left
            self.leftVideoChanged.emit()
        if right != self._right:
            self._right = right
            self.rightVideoChanged.emit()
        self._apply_videos(opened)
        self._log_video_origin()
        self.loadCalibration()
        if not same:
            self.clearPoints()
        if self._frame_count > 0:
            # Autre paire : la fiche d'avant a déjà été tranchée par la
            # session (changement de prise) ; rien à demander ici.
            self._loading_videos = True
            try:
                self.frameIndex = prev if same else 0
            finally:
                self._loading_videos = False

    @Slot()
    def resetForNewSession(self):
        """Vide l'écran de travail ; ne supprime ni vidéo ni annotation."""
        self._cancel_opening()
        self._set_open_error("")
        self._reset_view()

    def _reset_view(self) -> None:
        self._frame_play_timer.stop()
        self._frame_play = False
        if self._playing:
            self._playing = False
            self.playingChanged.emit()
        if self._scrubbing:
            self._scrubbing = False
            self.scrubChanged.emit()
        self._service.clear_videos()
        self._invalidate_rect_mapping()
        self._left = ""
        self._right = ""
        self._frame_index = 0
        self._frame_count = 0
        self._frames_ready = False
        self.clearPoints()
        self.leftVideoChanged.emit()
        self.rightVideoChanged.emit()
        self.frameIndexChanged.emit()
        self.frameCountChanged.emit()
        self.previewTickChanged.emit()
        self.videoMetaChanged.emit()
