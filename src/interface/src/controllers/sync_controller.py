from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Qt, Signal, Slot
from PySide6.QtWidgets import QFileDialog

from src.backend.sync_service import (
    SEARCH_END, SEARCH_START, SIDE_LEFT, SIDE_RIGHT, SyncService, roi_where,
)
from src.backend.video_probe import probe_video
from src.controllers import session_context
from src.controllers.notices import NOTICE_WARNING
from src.util import npy_io, paths
from src.util.human_errors import human_error_text
from src.util.log_model import LogModel
from src.util.wording import decimal, images_word, offset_label, offset_sense, offset_text

# Bouton de l'encart « Reprendre le décalage de la prise précédente » : une
# fois le décalage déduit appliqué, le même bouton le valide (cas terrain 17).
DERIVE_APPLY_LABEL = "Appliquer"
DERIVE_VALIDATE_LABEL = "Valider le décalage"

# État de la détection du flash quand il n'y a rien à dire ; les autres
# valeurs viennent du moteur (`aquameasure.FLASH_LEVEL_*`). Seul un flash sûr
# s'enregistre seul.
FLASH_STATE_NONE = ""

VIDEO_FILTER = "Vidéos (*.mp4 *.avi *.mov *.mkv);;Tous (*.*)"


def _offset_text(offset: int) -> str:
    """Décalage signé (`wording.offset_text`, la convention unique)."""
    return offset_text(offset)


class SyncController(QObject):
    stepChanged = Signal()
    progressChanged = Signal()
    busyChanged = Signal()
    leftVideoChanged = Signal()
    rightVideoChanged = Signal()
    syncOffsetChanged = Signal()
    previewUpdated = Signal(str)
    curvesChanged = Signal()
    leftMetaChanged = Signal()
    rightMetaChanged = Signal()
    leftCurrentFrameChanged = Signal()
    leftInFrameChanged = Signal()
    leftOutFrameChanged = Signal()
    leftPinFrameChanged = Signal()
    leftPlayingChanged = Signal()
    rightCurrentFrameChanged = Signal()
    rightInFrameChanged = Signal()
    rightOutFrameChanged = Signal()
    rightPinFrameChanged = Signal()
    rightPlayingChanged = Signal()
    videosReadyChanged = Signal()
    bothVideosSelectedChanged = Signal()
    detectWindowSChanged = Signal()
    roiModeChanged = Signal()
    leftRoiChanged = Signal()
    rightRoiChanged = Signal()
    trimDirtyChanged = Signal()
    syncDirtyChanged = Signal()
    # Synchro appliquee (sync_frames.npy ecrit) pour la paire (gauche, droite).
    syncApplied = Signal(str, str)
    # L'utilisateur a choisi lui-meme une paire complete (selecteurs de fichiers).
    userPairPicked = Signal(str, str)
    deriveChanged = Signal()
    flashVerdictChanged = Signal()
    flashViewsChanged = Signal()
    # Zones du flash : posées, à (re)tracer, ayant servi (point 8 du 07/12/2026).
    flashRoiChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._logs = LogModel(self)
        self._service = SyncService(self)
        self._service.logLine.connect(self._logs.append, Qt.ConnectionType.QueuedConnection)
        self._service.progress.connect(self._on_progress)
        self._service.stage.connect(self._on_stage)
        self._service.finished.connect(self._on_finished)
        self._service.error.connect(self._on_sync_error)
        self._service.syncResult.connect(self._on_sync_result)
        self._service.flashVerdict.connect(self._on_flash_verdict)
        self._service.previewImageReady.connect(self._on_preview)
        for sig in (self.leftRoiChanged, self.rightRoiChanged, self.roiModeChanged,
                    self.flashVerdictChanged):
            sig.connect(self.flashRoiChanged)

        self._images = None
        self._step = 0
        self._progress = 0
        self._progress_text = ""
        self._busy = False
        self._left = ""
        self._right = ""
        self._sync_offset = 0
        self._left_fc = 0
        self._left_fps = 30.0
        self._left_w = 0
        self._left_h = 0
        self._left_cur = -1
        self._left_in = 0
        self._left_out = 0
        self._left_pin = 0
        self._left_playing = False
        self._right_fc = 0
        self._right_fps = 30.0
        self._right_w = 0
        self._right_h = 0
        self._right_cur = -1
        self._right_in = 0
        self._right_out = 0
        self._right_pin = 0
        self._right_playing = False
        self._curves_available = False
        self._curves_tick = 0
        self._detect_window_s = 5.0
        self._roi_mode = False
        self._left_roi: tuple[float, float, float, float] | None = None
        self._right_roi: tuple[float, float, float, float] | None = None
        # « Encadrer le flash » : vues encore à tracer avant de relancer seul.
        self._roi_redraw: set[str] = set()
        # Vues encadrées lors de la dernière détection (même sûre).
        self._last_roi_sides: list[str] = []
        # Derniers reglages reellement ecrits sur disque : c'est la reference
        # qui permet de dire << modifie, pas encore enregistre >>.
        self._saved_trim: tuple[int, int, int, int] | None = None
        self._trim_dirty = False
        self._sync_dirty = False
        self._shown_pending: int | None = None
        # Une poignee glissee emet a chaque image : n'ecrire qu'au repos.
        self._trim_timer = QTimer(self)
        self._trim_timer.setSingleShot(True)
        self._trim_timer.setInterval(400)
        self._trim_timer.timeout.connect(self._flush_trim)
        # Branches posees par SessionController (etabli par contexte) :
        # - appele juste avant qu'un selecteur de fichier change une video ;
        # - renvoie {"delta", "source_label"} pour deriver la synchro, ou None.
        self._before_user_pick = None
        self._derive_provider = None
        self._derive_info: dict | None = None
        # Côtés choisis par l'utilisateur depuis le dernier chargement du
        # contexte : une prise n'est remplacée qu'une fois les deux choisis.
        self._picked_sides: set[str] = set()
        # Synchro en cours d'application déduite de la prise précédente (lue
        # par SessionController.onSyncApplied), None pour une synchro validée.
        self._applying_derived: dict | None = None
        # Dernière détection douteuse (à vérifier) ou vaine (introuvable) :
        # rien n'est écrit tant que la personne n'a pas validé ou calé.
        self._flash_verdict: dict | None = None
        self._proposal_index = 0
        # Images des lecteurs quand la proposition a été montrée : la
        # personne les a-t-elle déplacées depuis ?
        self._verdict_views: tuple[int, int] | None = None
        # Images de la synchro enregistrée (sync_frames.npy), jamais celles
        # d'une proposition à vérifier.
        self._saved_frames: tuple[int, int] | None = None

        for signal in (
            self.leftInFrameChanged,
            self.leftOutFrameChanged,
            self.rightInFrameChanged,
            self.rightOutFrameChanged,
        ):
            signal.connect(self._refresh_trim_dirty)
        for signal in (
            self.leftCurrentFrameChanged,
            self.rightCurrentFrameChanged,
            self.syncOffsetChanged,
            self.stepChanged,
        ):
            signal.connect(self._refresh_sync_dirty)
        self.leftCurrentFrameChanged.connect(self._on_views_moved)
        self.rightCurrentFrameChanged.connect(self._on_views_moved)

        QTimer.singleShot(0, self.reloadSavedVideos)

    def set_image_provider(self, provider):
        self._images = provider
        self._load_saved_curves()

    # ── Reglages modifies mais pas encore enregistres ────────────────────

    def _current_trim(self) -> tuple[int, int, int, int]:
        return (self._left_in, self._left_out, self._right_in, self._right_out)

    def _refresh_trim_dirty(self) -> None:
        """Les poignees In/Out ont bouge depuis le dernier enregistrement."""
        if self._left_fc <= 0 or self._right_fc <= 0:
            dirty = False
        elif self._saved_trim is None:
            # Rien n'a jamais ete enregistre : seule une decoupe reelle compte,
            # sinon le bouton clignoterait des l'ouverture d'une paire.
            dirty = self._current_trim() != (
                0, max(0, self._left_fc - 1), 0, max(0, self._right_fc - 1)
            )
        else:
            dirty = self._current_trim() != self._saved_trim
        if dirty != self._trim_dirty:
            self._trim_dirty = dirty
            self.trimDirtyChanged.emit()

    def _refresh_sync_dirty(self) -> None:
        """Les deux vues ne sont plus sur le decalage enregistre.

        On compare le decalage qu'appliquerait << Appliquer sync >> maintenant
        au decalage deja retenu : avancer les deux vues du meme nombre
        d'images ne change rien, seul un decalage relatif compte.
        """
        dirty = bool(
            self._step >= 2
            and self._left_cur >= 0
            and self._right_cur >= 0
            and (self._right_cur - self._left_cur) != self._sync_offset
        )
        # Le décalage affiché (`pendingSyncOffset`) change aussi quand l'état
        # « déplacé » ne change pas : sans ce signal, le panneau gardait un
        # ancien chiffre (« −66 images » pour un écart affiché de −3).
        pending = self.pendingSyncOffset
        if dirty != self._sync_dirty or pending != self._shown_pending:
            self._sync_dirty = dirty
            self._shown_pending = pending
            self.syncDirtyChanged.emit()

    @Property(bool, notify=trimDirtyChanged)
    def trimDirty(self):
        return self._trim_dirty

    @Property(bool, notify=syncDirtyChanged)
    def syncDirty(self):
        return self._sync_dirty

    @Property(int, notify=syncDirtyChanged)
    def pendingSyncOffset(self):
        """Decalage qu'appliquerait << Appliquer sync >> avec les vues actuelles."""
        if self._left_cur < 0 or self._right_cur < 0:
            return self._sync_offset
        return self._right_cur - self._left_cur

    @Property(int, notify=stepChanged)
    def step(self):
        return self._step

    @Property(int, notify=progressChanged)
    def progress(self):
        return self._progress

    @Property(str, notify=progressChanged)
    def progressText(self):  # noqa: N802 - API QML
        """Ce que lit la détection, pour la ligne d'attente (`ProgressLine`)."""
        return self._progress_text

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Slot()
    def cancelDetect(self):  # noqa: N802 - API QML
        """« Annuler » de la ligne d'attente : rien n'est enregistré."""
        self._service.cancel()

    @Property(str, notify=leftVideoChanged)
    def leftVideo(self):
        return self._left

    @Property(str, notify=rightVideoChanged)
    def rightVideo(self):
        return self._right

    @Property(int, notify=syncOffsetChanged)
    def syncOffset(self):
        return self._sync_offset

    @Property(str, notify=syncOffsetChanged)
    def syncOffsetText(self):  # noqa: N802 - API QML
        """Décalage enregistré, signé : « +3 images » (`wording.offset_text`)."""
        return offset_text(self._sync_offset)

    @Property(str, notify=syncOffsetChanged)
    def syncOffsetSense(self):  # noqa: N802 - API QML
        """Son sens : « la droite est en retard de 3 images »."""
        return offset_sense(self._sync_offset)

    @Property(str, notify=syncOffsetChanged)
    def syncOffsetLabel(self):  # noqa: N802 - API QML
        """Signe et sens : « +3 images (la droite est en retard de 3 images) »."""
        return offset_label(self._sync_offset)

    @Property(str, notify=syncDirtyChanged)
    def pendingSyncOffsetText(self):  # noqa: N802 - API QML
        """Décalage des vues affichées, signé, même convention."""
        return offset_text(self.pendingSyncOffset)

    @Slot(int, result=str)
    def offsetLabel(self, delta: int) -> str:  # noqa: N802 - API QML
        """La convention unique pour un décalage quelconque (QML)."""
        return offset_label(int(delta))

    @Property(QObject, constant=True)
    def logs(self):
        return self._logs

    @Property(int, notify=leftMetaChanged)
    def leftFrameCount(self):
        return self._left_fc

    @Property(float, notify=leftMetaChanged)
    def leftFps(self):
        return self._left_fps

    @Property(int, notify=leftMetaChanged)
    def leftVideoWidth(self):
        return self._left_w

    @Property(int, notify=leftMetaChanged)
    def leftVideoHeight(self):
        return self._left_h

    @Property(int, notify=leftCurrentFrameChanged)
    def leftCurrentFrame(self):
        return self._left_cur

    @Property(int, notify=leftInFrameChanged)
    def leftInFrame(self):
        return self._left_in

    @Property(int, notify=leftOutFrameChanged)
    def leftOutFrame(self):
        return self._left_out

    @Property(int, notify=leftPinFrameChanged)
    def leftPinFrame(self):
        return self._left_pin

    @Property(bool, notify=leftPlayingChanged)
    def leftPlaying(self):
        return self._left_playing

    @Property(int, notify=rightMetaChanged)
    def rightFrameCount(self):
        return self._right_fc

    @Property(float, notify=rightMetaChanged)
    def rightFps(self):
        return self._right_fps

    @Property(int, notify=rightMetaChanged)
    def rightVideoWidth(self):
        return self._right_w

    @Property(int, notify=rightMetaChanged)
    def rightVideoHeight(self):
        return self._right_h

    @Property(int, notify=rightCurrentFrameChanged)
    def rightCurrentFrame(self):
        return self._right_cur

    @Property(int, notify=rightInFrameChanged)
    def rightInFrame(self):
        return self._right_in

    @Property(int, notify=rightOutFrameChanged)
    def rightOutFrame(self):
        return self._right_out

    @Property(int, notify=rightPinFrameChanged)
    def rightPinFrame(self):
        return self._right_pin

    @Property(bool, notify=rightPlayingChanged)
    def rightPlaying(self):
        return self._right_playing

    @Property(bool, notify=videosReadyChanged)
    def videosReady(self):
        return self._left_fc > 0 and self._right_fc > 0

    @Property(bool, notify=bothVideosSelectedChanged)
    def bothVideosSelected(self):
        return bool(self._left and self._right)

    @Property(float, notify=detectWindowSChanged)
    def detectWindowS(self):
        return self._detect_window_s

    @detectWindowS.setter  # type: ignore[misc]
    def detectWindowS(self, value: float):
        self.setDetectWindowS(value)

    @Slot(float)
    def setDetectWindowS(self, value: float):
        v = max(0.5, min(120.0, float(value)))
        if abs(self._detect_window_s - v) > 1e-9:
            self._detect_window_s = v
            self.detectWindowSChanged.emit()

    @Property(bool, notify=roiModeChanged)
    def roiModeEnabled(self):
        return self._roi_mode

    @Property("QVariantList", notify=leftRoiChanged)
    def leftRoi(self):
        if self._left_roi is None:
            return []
        return list(self._left_roi)

    @Property("QVariantList", notify=rightRoiChanged)
    def rightRoi(self):
        if self._right_roi is None:
            return []
        return list(self._right_roi)

    def _pack_roi(self, roi: tuple[float, float, float, float] | None):
        if roi is None:
            return None
        x, y, w, h = roi
        x = max(0.0, min(1.0, float(x)))
        y = max(0.0, min(1.0, float(y)))
        w = max(0.0, min(1.0 - x, float(w)))
        h = max(0.0, min(1.0 - y, float(h)))
        if w < 0.01 or h < 0.01:
            return None
        return (x, y, w, h)

    def _save_rois(self) -> None:
        if self._workbench_moving():
            return
        try:
            from aquameasure import save_flash_roi

            paths.bind_engine_root()

            save_flash_roi(self._left_roi, self._right_roi)
        except Exception as exc:  # noqa: BLE001
            self._logs.append(f"[!] Enregistrement des cadres du flash : {exc}")

    def _load_persisted_roi(self) -> None:
        try:
            from aquameasure import load_flash_roi

            paths.bind_engine_root()

            left_roi, right_roi = load_flash_roi()
        except Exception:
            return
        if left_roi is None and right_roi is None:
            return
        self._left_roi = self._pack_roi(left_roi)
        self._right_roi = self._pack_roi(right_roi)
        self.leftRoiChanged.emit()
        self.rightRoiChanged.emit()
        if self._left_roi or self._right_roi:
            self._roi_mode = True
            self.roiModeChanged.emit()
            self._logs.append("Cadres de détection du flash restaurés depuis le disque.")

    @Slot(bool)
    def setRoiMode(self, on: bool):
        on = bool(on)
        if self._roi_mode == on:
            return
        self._roi_mode = on
        if not on:
            self._roi_redraw.clear()
        self.roiModeChanged.emit()
        if on:
            self._logs.append(
                "Mode cadre activé : tracez un rectangle autour du flash sur G et D."
            )

    @Slot()
    def clearFlashRois(self):
        self._left_roi = None
        self._right_roi = None
        self.leftRoiChanged.emit()
        self.rightRoiChanged.emit()
        try:
            from aquameasure import clear_flash_roi

            paths.bind_engine_root()

            clear_flash_roi()
        except Exception:
            pass
        self._logs.append("Cadres de détection effacés : image entière utilisée.")

    @Slot(float, float, float, float)
    def setLeftRoi(self, x: float, y: float, w: float, h: float):
        roi = self._pack_roi((x, y, w, h))
        if self._left_roi != roi:
            self._left_roi = roi
            self.leftRoiChanged.emit()
            self._save_rois()
        self._roi_drawn(SIDE_LEFT, roi)

    @Slot(float, float, float, float)
    def setRightRoi(self, x: float, y: float, w: float, h: float):
        roi = self._pack_roi((x, y, w, h))
        if self._right_roi != roi:
            self._right_roi = roi
            self.rightRoiChanged.emit()
            self._save_rois()
        self._roi_drawn(SIDE_RIGHT, roi)

    # ── « Encadrer le flash » (bandeau ambre, point 8 du 07/12/2026) ─────
    # Le geste le plus sûr quand le flash est douteux ou introuvable : une
    # zone par vue, la luminosité n'est mesurée que là (une personne qui
    # passe ailleurs ne compte plus). Les deux zones tracées, la détection
    # repart seule, sur la même fenêtre de temps (repères ± fenêtre).

    @Slot()
    def frameFlash(self):  # noqa: N802 - API QML
        self._roi_redraw = {SIDE_LEFT, SIDE_RIGHT}
        if not self._roi_mode:
            self.setRoiMode(True)
        self.flashRoiChanged.emit()
        self._logs.append(
            "Encadrez le flash sur la vue gauche puis sur la droite : "
            "la détection repart dès que les deux zones sont posées."
        )

    def _roi_drawn(self, side: str, roi) -> None:
        if roi is None or side not in self._roi_redraw:
            return
        self._roi_redraw.discard(side)
        self.flashRoiChanged.emit()
        if not self._roi_redraw:
            self._logs.append("Zones du flash posées : détection relancée dans ces zones.")
            self.runDetectFromUi()

    @Property(bool, notify=flashRoiChanged)
    def flashRoisSet(self):  # noqa: N802 - API QML
        """Une zone posée sur chaque vue, et le mode zone actif."""
        return bool(self._roi_mode and self._left_roi and self._right_roi)

    @Property(bool, notify=flashRoiChanged)
    def flashRoiPending(self):  # noqa: N802 - API QML
        return bool(self._roi_redraw)

    @Property(str, notify=flashRoiChanged)
    def flashRoiActionLabel(self):  # noqa: N802 - API QML
        return "Recadrer le flash" if self.flashRoisSet else "Encadrer le flash"

    @Property(str, notify=flashRoiChanged)
    def flashRoiNote(self):  # noqa: N802 - API QML
        """Ce que le bandeau dit des zones : à tracer, ayant servi, posées."""
        if self._roi_redraw:
            todo = [s for s in (SIDE_LEFT, SIDE_RIGHT) if s in self._roi_redraw]
            views = " puis sur la vue ".join(todo)
            return (f"Tracez un rectangle autour du flash sur la vue {views} : "
                    f"la détection repart seule.")
        if self._flash_verdict is not None and self._last_roi_sides:
            # Le titre le dit déjà (« Flash à vérifier dans la zone encadrée »).
            return ""
        if self.flashRoisSet:
            return "Zones du flash posées sur les deux vues : la détection ne mesure que là."
        return ""

    @Property(bool, notify=flashRoiChanged)
    def lastDetectUsedRoi(self):  # noqa: N802 - API QML
        """La dernière détection (sûre comprise) n'a lu que les zones encadrées."""
        return bool(self._last_roi_sides)

    @Slot("QVariantList")
    def setLeftRoiFromList(self, roi):
        if not roi or len(roi) < 4:
            self.setLeftRoi(0, 0, 0, 0)
            return
        self.setLeftRoi(float(roi[0]), float(roi[1]), float(roi[2]), float(roi[3]))

    @Slot("QVariantList")
    def setRightRoiFromList(self, roi):
        if not roi or len(roi) < 4:
            self.setRightRoi(0, 0, 0, 0)
            return
        self.setRightRoi(float(roi[0]), float(roi[1]), float(roi[2]), float(roi[3]))

    def _set_step(self, s: int):
        if self._step != s:
            self._step = s
            self.stepChanged.emit()

    def _on_progress(self, p: int):
        self._progress = p
        self.progressChanged.emit()

    def _on_stage(self, text: str):
        self._progress_text = text
        self.progressChanged.emit()

    def _on_finished(self):
        if self._step == 1:
            # Détection annulée ou en échec : l'étape redevient celle du disque.
            self._set_step(2 if self._has_saved_sync() else 0)
        self._busy = False
        self.busyChanged.emit()

    def _on_sync_error(self, msg: str):
        # Le détail technique reste au journal ; l'écran dit la cause et le
        # remède par le traducteur commun (règle R-ERREUR du lot T).
        self._logs.append(msg)
        gone = [p for p in (self._left, self._right) if p and not Path(p).is_file()]
        self._warn(human_error_text(FileNotFoundError(gone[0]) if gone else msg))
        self._on_finished()

    # ── Verdict de la détection du flash ─────────────────────────────────

    def _warn(self, text: str) -> None:
        """Échec d'un geste : au journal et à l'écran (`App.notify`).

        Lot S2 : la console de la page est partie (lot S) ; ce qui n'allait
        que dans `Sync.logs` se dit maintenant en bas de l'écran."""
        self._logs.append(f"[!] {text}")
        notify = getattr(self.parent(), "notify", None)
        if callable(notify):
            notify(NOTICE_WARNING, text, "")

    def _workbench_moving(self, say: bool = False) -> bool:
        """L'établi change de prise (copie hors du fil de l'interface) : rien
        ne s'y écrit, la page va relire la prise qui arrive. `say` : le geste
        est explicite, son refus se dit."""
        if not session_context.in_transit():
            return False
        if say:
            self._warn(session_context.BUSY_SWITCH_TEXT)
        return True

    def _clear_flash_verdict(self) -> None:
        if self._flash_verdict is not None:
            self._flash_verdict = None
            self.flashVerdictChanged.emit()
            self.flashViewsChanged.emit()

    # Le verdict porte ses drapeaux (`is_sure`, `is_check`, `is_missing`) :
    # importer le moteur ici chargerait PyQt6 pendant le chargement du QML
    # (liaisons de l'écran), et ses bibliothèques Qt cassent alors les
    # greffons de PySide6 (images SVG, boîtes de dialogue).

    def _flag(self, name: str) -> bool:
        return bool((self._flash_verdict or {}).get(name))

    def _on_flash_verdict(self, verdict) -> None:
        verdict = dict(verdict or {})
        self._last_roi_sides = list(verdict.get("roi_sides") or [])
        self.flashRoiChanged.emit()
        if verdict.get("is_sure"):
            # `syncResult` suit et enregistre.
            self._clear_flash_verdict()
            return
        self._flash_verdict = verdict
        self._proposal_index = 0
        # Ce qui est enregistré ne bouge pas : étape, décalage, images
        # retenues et repères restent ceux de la synchro enregistrée (s'il y
        # en a une). Seuls les lecteurs montrent la proposition.
        self._set_step(2 if self._has_saved_sync() else 0)
        if verdict.get("is_check"):
            self._show_proposal()
        self._verdict_views = (self._left_cur, self._right_cur)
        self.flashVerdictChanged.emit()
        self.flashViewsChanged.emit()

    def _proposals(self) -> list[dict]:
        v = self._flash_verdict or {}
        props = [dict(p) for p in (v.get("proposals") or [])]
        if not props and v.get("left_frame") is not None:
            props = [{"left_frame": v["left_frame"], "right_frame": v["right_frame"],
                      "offset": v.get("offset", 0)}]
        return props

    def _proposal(self) -> dict:
        props = self._proposals()
        if not props:
            return {}
        return props[min(self._proposal_index, len(props) - 1)]

    def _show_proposal(self) -> None:
        """Les deux lecteurs sur les deux images proposées, côte à côte."""
        p = self._proposal()
        if not p:
            return
        self.seekLeft(int(p["left_frame"]))
        self.seekRight(int(p["right_frame"]))
        self._verdict_views = (self._left_cur, self._right_cur)

    def _on_views_moved(self) -> None:
        if self._flash_verdict is not None:
            self.flashViewsChanged.emit()

    def _has_saved_sync(self) -> bool:
        return paths.cam_param("sync_frames.npy").is_file() and self._is_saved_pair()

    def _set_saved_frames(self, frames) -> None:
        self._saved_frames = tuple(int(f) for f in frames) if frames else None
        self.syncOffsetChanged.emit()

    @Property(int, notify=syncOffsetChanged)
    def savedLeftFrame(self):  # noqa: N802 - API QML
        """Image gauche de la synchro enregistrée (-1 sans synchro)."""
        return self._saved_frames[0] if self._saved_frames else -1

    @Property(int, notify=syncOffsetChanged)
    def savedRightFrame(self):  # noqa: N802 - API QML
        """Image droite de la synchro enregistrée (-1 sans synchro)."""
        return self._saved_frames[1] if self._saved_frames else -1

    @Property(str, notify=flashVerdictChanged)
    def flashState(self):  # noqa: N802 - API QML
        """« » (rien à dire), « a_verifier » ou « introuvable »."""
        return str((self._flash_verdict or {}).get("level") or FLASH_STATE_NONE)

    @Property(bool, notify=flashVerdictChanged)
    def flashNeedsCheck(self):  # noqa: N802 - API QML
        """Un flash trouvé avec un doute attend le regard de la personne."""
        return self._flag("is_check")

    @Property(bool, notify=flashVerdictChanged)
    def flashMissing(self):  # noqa: N802 - API QML
        """Aucun éclair net : la synchro se fait à la main."""
        return self._flag("is_missing")

    @Property(int, notify=flashVerdictChanged)
    def flashLeftFrame(self):  # noqa: N802 - API QML
        v = self._proposal().get("left_frame")
        return -1 if v is None else int(v)

    @Property(int, notify=flashVerdictChanged)
    def flashRightFrame(self):  # noqa: N802 - API QML
        v = self._proposal().get("right_frame")
        return -1 if v is None else int(v)

    @Property(int, notify=flashVerdictChanged)
    def flashProposalCount(self):  # noqa: N802 - API QML
        return len(self._proposals()) if self._flag("is_check") else 0

    @Property(int, notify=flashVerdictChanged)
    def flashProposalIndex(self):  # noqa: N802 - API QML
        return self._proposal_index

    @Slot()
    def nextFlashProposal(self):  # noqa: N802 - API QML
        """Montre la proposition suivante (la plus probable vient d'abord)."""
        n = self.flashProposalCount
        if n <= 1:
            return
        self._proposal_index = (self._proposal_index + 1) % n
        self._show_proposal()
        self.flashVerdictChanged.emit()
        self.flashViewsChanged.emit()

    @Property(bool, notify=flashViewsChanged)
    def flashViewsMoved(self):  # noqa: N802 - API QML
        """Les lecteurs ne sont plus sur les images montrées par la détection."""
        if self._flash_verdict is None:
            return False
        return (self._left_cur, self._right_cur) != tuple(self._verdict_views or ())

    @Property(str, notify=flashVerdictChanged)
    def flashTitle(self):  # noqa: N802 - API QML
        v = self._flash_verdict or {}
        where = roi_where(v)
        if v.get("is_missing"):
            missing = list(v.get("missing") or [])
            if len(missing) == 1:
                return f"Flash non trouvé{where} sur la vidéo {missing[0]}"
            return f"Flash non trouvé{where}"
        if v.get("is_check"):
            p = self._proposal()
            return f"Flash à vérifier{where} : décalage {offset_label(int(p.get('offset') or 0))}"
        return ""

    @Property(str, notify=flashViewsChanged)
    def flashDetail(self):  # noqa: N802 - API QML
        v = self._flash_verdict or {}
        kept = ""
        if self._has_saved_sync():
            kept = f" La synchro enregistrée ({_offset_text(self._sync_offset)}) reste en place."
        if v.get("is_missing"):
            if self.flashViewsMoved:
                return (f"Vidéos déplacées : décalage affiché "
                        f"{_offset_text(self._right_cur - self._left_cur)}. Calez-les s'il s'agit "
                        f"du même instant.{kept}")
            window = decimal(self._detect_window_s, 0 if self._detect_window_s % 1 == 0 else 1)
            searched = v.get("searched") or []
            also = "".join(text for where, text in ((SEARCH_START, ", ni au début"),
                                                     (SEARCH_END, ", ni à la fin"))
                           if where in searched)
            return (f"Aucun éclair net à ± {window} s du repère{also}. Placez les deux vidéos "
                    f"sur un même instant, puis calez-les.{kept}")
        if v.get("is_check"):
            if self.flashViewsMoved:
                return (f"Vidéos déplacées : c'est le décalage affiché "
                        f"({_offset_text(self._right_cur - self._left_cur)}) qui sera enregistré.{kept}")
            p = self._proposal()
            n = self.flashProposalCount
            which = f"Proposition {self._proposal_index + 1} sur {n} : " if n > 1 else ""
            return (f"{which}les vidéos montrent l'éclair trouvé (gauche image {p.get('left_frame')}, "
                    f"droite image {p.get('right_frame')}) ; validez s'il est le même, sinon "
                    f"placez-les sur un même instant.{kept}")
        return ""

    @Property(str, notify=flashVerdictChanged)
    def flashReasons(self):  # noqa: N802 - API QML
        """Pourquoi le résultat est douteux, pour l'infobulle."""
        reasons = list((self._flash_verdict or {}).get("reasons") or [])
        if not reasons:
            return ""
        text = " ; ".join(reasons)
        return text[0].upper() + text[1:] + "."

    @Slot()
    def validateFlash(self):  # noqa: N802 - API QML
        """Enregistre les deux images affichées par les lecteurs.

        Sans geste, ce sont les images de l'éclair proposé ; si la personne a
        déplacé les vidéos, ce sont celles qu'elle voit (le bandeau le dit).
        """
        v = self._flash_verdict or {}
        if not v.get("is_check"):
            return
        how = "Calé sur les images affichées" if self.flashViewsMoved else "Flash vérifié et validé"
        self._apply_frames(self._left_cur, self._right_cur, how)

    def _on_sync_result(self, lf: int, rf: int, offset: int):
        self._sync_offset = offset
        self._set_saved_frames((lf, rf))
        self.setLeftPin(lf)
        self.setRightPin(rf)
        self.seekLeft(lf)
        self.seekRight(rf)
        self._set_step(2)
        # Le service a deja ecrit sync_frames.npy et videos.txt.
        self.syncApplied.emit(self._left, self._right)

    def _on_preview(self, image_id: str, qimg):
        if self._images:
            self._images.set_image(image_id, qimg)
        if image_id == "sync_curves":
            self._curves_available = True
            self._curves_tick += 1
            self.curvesChanged.emit()
        self.previewUpdated.emit(image_id)

    def _load_saved_curves(self):
        png = paths.cam_param("sync_curves.png")
        if not png.is_file() or self._images is None:
            return
        from PySide6.QtGui import QImage

        img = QImage(str(png))
        if img.isNull():
            return
        if img.format() != QImage.Format_RGB32:
            img = img.convertToFormat(QImage.Format_RGB32)
        self._images.set_image("sync_curves", img)
        self._curves_available = True
        self._curves_tick += 1
        self.curvesChanged.emit()

    @Property(bool, notify=curvesChanged)
    def curvesAvailable(self):
        return self._curves_available

    @Property(int, notify=curvesChanged)
    def curvesTick(self):
        return self._curves_tick

    def _refresh_left_meta(self):
        meta = probe_video(self._left)
        if not meta.valid and self._left:
            if Path(self._left).is_file():
                # Fichier présent mais illisible ; absent, la session le dit déjà.
                self._warn(f"Impossible d'ouvrir la vidéo gauche : {self._left}")
            else:
                self._logs.append(f"[!] Impossible d'ouvrir la vidéo gauche : {self._left}")
        self._left_fc = meta.frame_count
        self._left_fps = meta.fps
        self._left_w = meta.width
        self._left_h = meta.height
        self._left_in = 0
        self._left_out = max(0, meta.frame_count - 1)
        self._left_pin = 0
        self._left_cur = 0 if meta.frame_count > 0 else -1
        self.leftMetaChanged.emit()
        self.leftCurrentFrameChanged.emit()
        self.leftInFrameChanged.emit()
        self.leftOutFrameChanged.emit()
        self.leftPinFrameChanged.emit()
        self.videosReadyChanged.emit()
        self._check_pair_after_left_change(meta.valid)

    def _refresh_right_meta(self):
        meta = probe_video(self._right)
        if not meta.valid and self._right:
            if Path(self._right).is_file():
                self._warn(f"Impossible d'ouvrir la vidéo droite : {self._right}")
            else:
                self._logs.append(f"[!] Impossible d'ouvrir la vidéo droite : {self._right}")
        self._right_fc = meta.frame_count
        self._right_fps = meta.fps
        self._right_w = meta.width
        self._right_h = meta.height
        self._right_in = 0
        self._right_out = max(0, meta.frame_count - 1)
        self._right_pin = 0
        self._right_cur = 0 if meta.frame_count > 0 else -1
        self.rightMetaChanged.emit()
        self.rightCurrentFrameChanged.emit()
        self.rightInFrameChanged.emit()
        self.rightOutFrameChanged.emit()
        self.rightPinFrameChanged.emit()
        self.videosReadyChanged.emit()
        if meta.valid:
            self._load_persisted_trim()
            self._load_persisted_roi()

    def _check_pair_after_left_change(self, valid: bool) -> None:
        # Changer la seule video gauche change aussi la paire : meme controle
        # que pour la droite, avant que saveCurrentVideos reecrive videos.txt.
        if valid and self._right_fc > 0:
            self._load_persisted_trim()

    def _is_saved_pair(self) -> bool:
        """La paire chargee est-elle celle que decrivent trim/sync sur disque ?"""
        p = paths.cam_param("videos.txt")
        if not p.is_file():
            return True
        saved = [s.strip() for s in p.read_text(encoding="utf-8").splitlines()[:2]]
        norm = lambda s: str(Path(s).resolve()).lower() if s else ""  # noqa: E731
        return [norm(s) for s in saved] == [norm(self._left), norm(self._right)]

    def _load_persisted_trim(self):
        self._saved_trim = None
        if not self._is_saved_pair():
            # Fenetre et synchro decrivent l'ancienne paire : les reprendre
            # sur une autre video (ex. extrait d'un seul passage de mire)
            # tronquait la fenetre et faussait le decalage.
            paths.cam_param("sync_frames.npy").unlink(missing_ok=True)
            self._sync_offset = 0
            self._set_saved_frames(None)
            self._set_step(0)
            # Fenetre complete des deux cotes, pas seulement du cote change.
            self._left_in, self._left_out = 0, max(0, self._left_fc - 1)
            self._right_in, self._right_out = 0, max(0, self._right_fc - 1)
            for signal in (self.leftInFrameChanged, self.leftOutFrameChanged,
                           self.rightInFrameChanged, self.rightOutFrameChanged):
                signal.emit()
            self.saveTrim()
            self._refresh_sync_dirty()
            return
        trim = paths.cam_param("trim_frames.npy")
        if trim.is_file():
            try:
                t = npy_io.load_int1d(str(trim))
                if len(t) >= 4:
                    if self._left_fc > 0:
                        self._left_in = max(0, min(t[0], self._left_fc - 1))
                        self._left_out = (
                            max(0, min(t[1], self._left_fc - 1)) if t[1] > 0 else self._left_fc - 1
                        )
                    if self._right_fc > 0:
                        self._right_in = max(0, min(t[2], self._right_fc - 1))
                        self._right_out = (
                            max(0, min(t[3], self._right_fc - 1))
                            if t[3] > 0
                            else self._right_fc - 1
                        )
                    self._saved_trim = self._current_trim()
                    self.leftInFrameChanged.emit()
                    self.leftOutFrameChanged.emit()
                    self.rightInFrameChanged.emit()
                    self.rightOutFrameChanged.emit()
            except OSError:
                pass
        sync = paths.cam_param("sync_frames.npy")
        if sync.is_file():
            try:
                s = npy_io.load_int1d(str(sync))
                if len(s) >= 2:
                    lf = int(s[0])
                    rf = int(s[1])
                    self._sync_offset = rf - lf
                    self._set_saved_frames((lf, rf))
                    self.setLeftPin(lf)
                    self.setRightPin(rf)
                    if self._left_fc > 0:
                        self.seekLeft(max(0, min(lf, self._left_fc - 1)))
                    if self._right_fc > 0:
                        self.seekRight(max(0, min(rf, self._right_fc - 1)))
                    self._set_step(2)
            except OSError:
                pass
        self._refresh_trim_dirty()
        self._refresh_sync_dirty()

    # Tout choix de vidéos s'ouvre sur le dossier commun de l'application, qui
    # retient celui du fichier choisi (lot T, E1 : `Sessions.videoStartFolder`).

    def _sessions(self):
        getter = getattr(self.parent(), "sessions", None)
        return getter() if callable(getter) else None

    def _video_start_folder(self) -> str:
        sessions = self._sessions()
        return sessions.videoStartFolder() if sessions is not None else ""

    def _user_picked(self, left: bool, path: str) -> None:
        if not path:
            return
        sessions = self._sessions()
        if sessions is not None:
            sessions.rememberVideoFolder(path)
        self.setUserVideo(left, path)

    @Slot()
    def pickLeftVideo(self):
        path, _ = QFileDialog.getOpenFileName(
            None, "Vidéo gauche", self._video_start_folder(), VIDEO_FILTER
        )
        self._user_picked(True, path)

    @Slot()
    def pickRightVideo(self):
        path, _ = QFileDialog.getOpenFileName(
            None, "Vidéo droite", self._video_start_folder(), VIDEO_FILTER
        )
        self._user_picked(False, path)

    @Slot(bool, str)
    def setUserVideo(self, left: bool, path: str):
        """Video choisie par l'utilisateur (selecteur, glisser-deposer).

        La session est prevenue avant (elle range l'etabli du contexte
        courant) puis apres, une fois la paire complete enregistree.
        """
        if not path:
            return
        # La session peut refuser le choix (attache en cours, prise mesurée) :
        # rien ne change alors, ni la vidéo affichée ni l'établi.
        if callable(self._before_user_pick) and self._before_user_pick(left, path) is False:
            return
        self._picked_sides.add("left" if left else "right")
        self._clear_flash_verdict()
        if left:
            self._left = path
            self.leftVideoChanged.emit()
            self.bothVideosSelectedChanged.emit()
            self._refresh_left_meta()
        else:
            self._right = path
            self.rightVideoChanged.emit()
            self.bothVideosSelectedChanged.emit()
            self._refresh_right_meta()
        if self._left and self._right:
            self.saveCurrentVideos()
            self.userPairPicked.emit(self._left, self._right)

    # ── Etabli par contexte (voir session_context.py) ───────────────────

    @Slot()
    def flushPending(self):
        """Ecrit la fenetre In/Out en attente : avant de ranger l'etabli."""
        self._flush_trim()

    def _reset_state(self) -> None:
        """Oublie tout ce qui decrivait le contexte precedent."""
        self._trim_timer.stop()
        self._picked_sides = set()
        self._left = ""
        self._right = ""
        self._sync_offset = 0
        self._left_fc = self._right_fc = 0
        self._left_fps = self._right_fps = 30.0
        self._left_w = self._left_h = self._right_w = self._right_h = 0
        self._left_cur = self._right_cur = -1
        self._left_in = self._left_out = self._left_pin = 0
        self._right_in = self._right_out = self._right_pin = 0
        self._left_playing = self._right_playing = False
        self._left_roi = self._right_roi = None
        self._roi_mode = False
        self._saved_trim = None
        self._progress = 0
        self._progress_text = ""
        self._step = 0
        self._flash_verdict = None
        self._verdict_views = None
        self._saved_frames = None
        self._curves_available = False
        self._curves_tick += 1
        if self._images is not None:
            from PySide6.QtGui import QImage

            self._images.set_image("sync_curves", QImage())
        for signal in (
            self.leftVideoChanged, self.rightVideoChanged, self.syncOffsetChanged,
            self.leftMetaChanged, self.rightMetaChanged,
            self.leftCurrentFrameChanged, self.rightCurrentFrameChanged,
            self.leftInFrameChanged, self.leftOutFrameChanged, self.leftPinFrameChanged,
            self.rightInFrameChanged, self.rightOutFrameChanged, self.rightPinFrameChanged,
            self.leftPlayingChanged, self.rightPlayingChanged,
            self.leftRoiChanged, self.rightRoiChanged, self.roiModeChanged,
            self.videosReadyChanged, self.bothVideosSelectedChanged,
            self.progressChanged, self.stepChanged, self.curvesChanged,
            self.flashVerdictChanged, self.flashViewsChanged,
        ):
            signal.emit()
        self._refresh_trim_dirty()
        self._refresh_sync_dirty()

    @Slot()
    def reloadForContext(self):
        """L'etabli vient de changer de contexte : tout relire depuis lui."""
        self._reset_state()
        self.reloadSavedVideos()
        self._load_saved_curves()
        self.refreshDerive()

    def set_context_hooks(self, before_user_pick=None, derive_provider=None) -> None:
        self._before_user_pick = before_user_pick
        self._derive_provider = derive_provider
        self.refreshDerive()

    def picked_sides(self) -> set[str]:
        """Côtés (« left », « right ») choisis depuis le dernier chargement."""
        return set(self._picked_sides)

    def picked_both_sides(self) -> bool:
        """Les deux vidéos ont-elles été choisies depuis le dernier chargement ?"""
        return {"left", "right"} <= self._picked_sides

    def clear_picked_sides(self) -> None:
        self._picked_sides = set()

    def applying_derived(self) -> dict | None:
        """Synchro déduite en cours d'application (pendant `syncApplied`)."""
        return dict(self._applying_derived) if self._applying_derived else None

    @Slot()
    def refreshDerive(self):
        info = None
        if callable(self._derive_provider):
            try:
                info = self._derive_provider()
            except Exception as exc:  # noqa: BLE001 - l'aide ne bloque jamais Sync
                self._logs.append(f"[!] Synchro déduite : {exc}")
                info = None
        if info != self._derive_info:
            self._derive_info = info
            self.deriveChanged.emit()

    @Property(bool, notify=deriveChanged)
    def canDeriveOffset(self):
        """La prise precedente, synchronisee, permet de deduire celle-ci."""
        return bool(self._derive_info)

    @Property(bool, notify=deriveChanged)
    def derivedSyncPending(self):
        """La synchro de la prise est déduite et attend d'être vérifiée."""
        return bool((self._derive_info or {}).get("pending"))

    @Property(str, notify=deriveChanged)
    def deriveActionLabel(self):  # noqa: N802 - API QML
        """« Appliquer », puis « Valider le décalage » une fois le décalage appliqué."""
        return DERIVE_VALIDATE_LABEL if self.derivedSyncPending else DERIVE_APPLY_LABEL

    @Property(str, notify=deriveChanged)
    def derivedOffsetText(self):
        """« +37 images d'apres la prise 2 », ou vide.

        Une fois appliquée, la synchro déduite reste « à vérifier » tant que
        l'utilisateur ne l'a pas validée d'un geste (bouton Appliquer de la
        carte, ou synchro manuelle).
        """
        info = self._derive_info or {}
        if not info:
            return ""
        delta = int(info.get("delta", 0))
        source = info.get("source_label", "la prise précédente")
        if info.get("pending"):
            return f"{offset_text(delta)}, synchro déduite de {source}, à vérifier"
        return f"{offset_text(delta)} d'après {source}"

    @Slot()
    def validateDerivedSync(self):
        """L'utilisateur a vérifié la synchro déduite : elle devient validée."""
        if not self.derivedSyncPending or self._workbench_moving(say=True):
            return
        self._applying_derived = None
        self.syncApplied.emit(self._left, self._right)
        self._logs.append("Synchro déduite vérifiée et validée.")
        self.refreshDerive()

    @Slot()
    def deriveOffsetFromPreviousTake(self):
        """Applique la synchro deduite, enregistree « a verifier ».

        Second appui sur la meme synchro deduite : elle est validee.
        """
        self.refreshDerive()
        info = self._derive_info
        if not info:
            self._warn("Aucune prise précédente synchronisée pour déduire le décalage.")
            return
        if info.get("pending") and int(info.get("delta", 0)) == self._sync_offset:
            self.validateDerivedSync()
            return
        if self._workbench_moving(say=True):
            return
        left_frame, right_frame = session_context.sync_frames_for_delta(int(info["delta"]))
        if self._left_fc > 0 and self._right_fc > 0 and (
            left_frame >= self._left_fc or right_frame >= self._right_fc
        ):
            self._warn("Décalage déduit hors des vidéos : synchronisez à la main.")
            return
        self._applying_derived = dict(info)
        self._clear_flash_verdict()
        try:
            if self._left_fc <= 0 or self._right_fc <= 0:
                # Videos pas encore sondees : meme ecriture que applyManual.
                paths.ensure_camera_params_dir()
                npy_io.save_int1d(
                    str(paths.cam_param("sync_frames.npy")), [left_frame, right_frame]
                )
                if self._left and self._right:
                    self._service.save_videos_list(self._left, self._right)
                self._sync_offset = right_frame - left_frame
                self._set_saved_frames((left_frame, right_frame))
                self._set_step(2)
                self.syncApplied.emit(self._left, self._right)
            else:
                self.applyManual(left_frame, right_frame)
        finally:
            self._applying_derived = None
        self.refreshDerive()
        self._logs.append(f"Synchro déduite : {self.derivedOffsetText}")

    @Slot()
    def saveCurrentVideos(self):
        # Appele au passage vers la calibration : rien ne doit rester en attente.
        self._flush_trim()
        if self._left and self._right and not self._workbench_moving():
            self._service.save_videos_list(self._left, self._right)

    @Slot()
    def reloadSavedVideos(self):
        p = paths.cam_param("videos.txt")
        if not p.is_file():
            return
        lines = p.read_text(encoding="utf-8").splitlines()
        # Les deux chemins d'abord : la paire comparee a videos.txt doit etre
        # la paire enregistree, jamais un melange ancienne droite / gauche lue.
        if len(lines) > 1 and lines[1].strip():
            self._right = lines[1].strip()
        if lines and lines[0].strip():
            self._left = lines[0].strip()
            self.leftVideoChanged.emit()
            self._refresh_left_meta()
        if len(lines) > 1 and lines[1].strip():
            self.rightVideoChanged.emit()
            self._refresh_right_meta()
        self.bothVideosSelectedChanged.emit()
        if self._left and self._right:
            self._load_persisted_roi()

    @Slot(float, float, float)
    def runDetect(self, left_center_s: float, right_center_s: float, window_s: float):
        if not self._left or not self._right:
            self._warn("Sélectionnez les deux vidéos")
            return
        if self._workbench_moving(say=True):
            return
        self._busy = True
        self.busyChanged.emit()
        self._progress = 0
        self._progress_text = ""
        self.progressChanged.emit()
        self._clear_flash_verdict()
        self._set_step(1)
        left_roi = self._left_roi if self._roi_mode else None
        right_roi = self._right_roi if self._roi_mode else None
        if self._roi_mode:
            if left_roi is None:
                self._logs.append("[!] Cadre gauche manquant : image entière utilisée.")
            if right_roi is None:
                self._logs.append("[!] Cadre droite manquant : image entière utilisée.")
        self._service.run_sync(
            self._left,
            self._right,
            left_center_s,
            right_center_s,
            window_s,
            left_roi=left_roi,
            right_roi=right_roi,
        )

    @Slot()
    def runDetectFromUi(self):
        lfps = max(self._left_fps, 1e-6)
        rfps = max(self._right_fps, 1e-6)
        lc = self._left_pin / lfps
        rc = self._right_pin / rfps
        self.runDetect(lc, rc, self._detect_window_s)

    @Slot(int, int)
    def applyManual(self, left_frame: int, right_frame: int):
        self._apply_frames(left_frame, right_frame, "Synchro manuelle")

    def _apply_frames(self, left_frame: int, right_frame: int, how: str) -> None:
        if self._left_fc <= 0 or self._right_fc <= 0:
            self._warn("Vidéos pas encore prêtes : attendez la fin du chargement.")
            return
        if self._workbench_moving(say=True):
            return
        self._clear_flash_verdict()
        left_frame = max(0, min(int(left_frame), self._left_fc - 1))
        right_frame = max(0, min(int(right_frame), self._right_fc - 1))
        paths.ensure_camera_params_dir()
        npy_io.save_int1d(str(paths.cam_param("sync_frames.npy")), [left_frame, right_frame])
        if self._left and self._right:
            self._service.save_videos_list(self._left, self._right)
        self._sync_offset = right_frame - left_frame
        self._set_saved_frames((left_frame, right_frame))
        self.setLeftPin(left_frame)
        self.setRightPin(right_frame)
        self.seekLeft(left_frame)
        self.seekRight(right_frame)
        self._set_step(2)
        self.syncApplied.emit(self._left, self._right)
        self._logs.append(
            f"{how} : décalage {_offset_text(self._sync_offset)} "
            f"(gauche image {left_frame}, droite image {right_frame})"
        )

    @Slot()
    def applyManualFromCurrent(self):
        if self._left_fc <= 0 or self._right_fc <= 0:
            self._warn("Vidéos pas encore prêtes : attendez la fin du chargement.")
            return
        left_frame = self._left_cur if self._left_cur >= 0 else 0
        right_frame = self._right_cur if self._right_cur >= 0 else 0
        self.applyManual(left_frame, right_frame)

    @Slot()
    def saveTrim(self):
        if self._workbench_moving():
            return
        self._service.save_trim(self._left_in, self._left_out, self._right_in, self._right_out)
        self._saved_trim = self._current_trim()
        self._refresh_trim_dirty()

    @Slot(int)
    def seekLeft(self, frame: int):
        if self._left_fc <= 0:
            return
        frame = max(0, min(frame, self._left_fc - 1))
        if self._left_cur != frame:
            self._left_cur = frame
            self.leftCurrentFrameChanged.emit()

    @Slot(int)
    def seekRight(self, frame: int):
        if self._right_fc <= 0:
            return
        frame = max(0, min(frame, self._right_fc - 1))
        if self._right_cur != frame:
            self._right_cur = frame
            self.rightCurrentFrameChanged.emit()

    @Slot(int)
    def stepLeft(self, delta: int):
        self.seekLeft(self._left_cur + delta)

    @Slot(int)
    def stepRight(self, delta: int):
        self.seekRight(self._right_cur + delta)

    def _autosave_trim(self) -> None:
        # La calibration ne lit que trim_frames.npy : une poignee deplacee
        # sans « Enregistrer In-Out » faisait calibrer sur l'ancienne fenetre.
        if self._left_fc > 0 and self._right_fc > 0:
            self._trim_timer.start()

    def _flush_trim(self) -> None:
        self._trim_timer.stop()
        if self._trim_dirty and self._left_fc > 0 and self._right_fc > 0:
            self.saveTrim()

    @Slot(int)
    def setLeftIn(self, frame: int):
        self._left_in = frame
        self.leftInFrameChanged.emit()
        self._autosave_trim()

    @Slot(int)
    def setLeftOut(self, frame: int):
        self._left_out = frame
        self.leftOutFrameChanged.emit()
        self._autosave_trim()

    @Slot(int)
    def setLeftPin(self, frame: int):
        self._left_pin = frame
        self.leftPinFrameChanged.emit()

    @Slot(int)
    def setRightIn(self, frame: int):
        self._right_in = frame
        self.rightInFrameChanged.emit()
        self._autosave_trim()

    @Slot(int)
    def setRightOut(self, frame: int):
        self._right_out = frame
        self.rightOutFrameChanged.emit()
        self._autosave_trim()

    @Slot(int)
    def setRightPin(self, frame: int):
        self._right_pin = frame
        self.rightPinFrameChanged.emit()

    @Slot()
    def toggleLeftPlay(self):
        self._left_playing = not self._left_playing
        self.leftPlayingChanged.emit()

    @Slot()
    def toggleRightPlay(self):
        self._right_playing = not self._right_playing
        self.rightPlayingChanged.emit()

    @Slot()
    def setLeftInAtCurrent(self):
        self.setLeftIn(self._left_cur)

    @Slot()
    def setLeftOutAtCurrent(self):
        self.setLeftOut(self._left_cur)

    @Slot()
    def setRightInAtCurrent(self):
        self.setRightIn(self._right_cur)

    @Slot()
    def setRightOutAtCurrent(self):
        self.setRightOut(self._right_cur)

    @Slot()
    def setLeftPinAtCurrent(self):
        self.setLeftPin(self._left_cur)

    @Slot()
    def setRightPinAtCurrent(self):
        self.setRightPin(self._right_cur)

    @Slot(int, float, result=str)
    def formatTimecode(self, frame: int, fps: float) -> str:
        if fps <= 0:
            fps = 30.0
        t = frame / fps
        m = int(t // 60)
        s = t - m * 60
        return f"{m:02d}:{s:05.2f}"
