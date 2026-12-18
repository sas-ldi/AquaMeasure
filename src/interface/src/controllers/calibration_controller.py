from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtWidgets import QFileDialog

from src.backend.calib_service import (
    ACTION_APPLY_BOARD,
    ACTION_BOARD_SETTINGS,
    ACTION_NONE,
    ACTION_SYNC,
    CAUSE_STOPPED,
    CalibJobParams,
    CalibService,
    PREVIEW_SLOT_LEFT,
    PREVIEW_SLOT_RIGHT,
    explain_calibration_failure,
)
from src.backend.video_probe import probe_video
from src.controllers.notices import NOTICE_ERROR, NOTICE_SUCCESS, NOTICE_WARNING
from src.controllers.settings_controller import CALIB_QUALITY_PRESETS, SettingsController
from src.util import npy_io, paths, session_rules
from src.util.calib_file_logger import CalibFileLogger
from src.util.calib_package_io import CALIBRATION_ERROR_LABEL, calibration_error_text
from src.util.human_errors import human_error_text
from src.util.log_model import CalibLogModel
from src.util.wording import (
    RMSE_DIGITS,
    decimal,
    duration_text,
    images_word,
    offset_label,
    offset_text,
    plural,
)


def _rotation_angles(r) -> tuple[float, str]:
    """Angle total entre les deux cameras et sa decomposition par axe.

    Le total melange tout : sur un support fixe, seule la part horizontale
    doit porter l'ecartement prevu, le vertical et le roulis restent pres
    de zero. Axes OpenCV de la camera gauche : x (tangage), y (lacet),
    z (roulis).
    """
    import cv2

    rm = np.asarray(r, dtype=np.float64).reshape(3, 3)
    total = math.degrees(
        math.acos(max(-1.0, min(1.0, (float(np.trace(rm)) - 1.0) / 2.0)))
    )
    pitch, yaw, roll = cv2.RQDecomp3x3(rm)[0]
    detail = (
        f"horizontal {decimal(abs(yaw), 2)}° · vertical {decimal(abs(pitch), 2)}°"
        f" · roulis {decimal(abs(roll), 2)}°"
    )
    return float(total), detail


# Une seule échelle de l'erreur de calibration (px), un seul mot par palier :
# la qualité globale, la pastille de chaque ligne et la légende de la page
# disent la même chose. Recette finale du 29/11/2026 : « Qualité globale :
# Excellente » pour 0,564 px, que la légende de la même page classe
# « bonne » (la globale avait sa propre échelle, < 1 px = excellente).
# Paliers du plus faible au meilleur ; une erreur sous la borne d'indice i
# atteint au moins le palier i + 1.
RMSE_TIER_LIMITS_PX = (2.0, 1.0, 0.5)
RMSE_TIER_LABELS = ("Faible", "Moyenne", "Bonne", "Excellente")
RMSE_TIER_HINTS = (
    "Calibration peu fiable : revoyez la mire, l'éclairage et les réglages de la mire.",
    "Utilisable ; vérifiez la couverture de la mire sur toute l'image.",
    "Bonne précision : mesure fiable en conditions normales.",
    "Erreur de calibration très faible : prête pour la mesure.",
)
RMSE_TIER_COLORS = ("#f87171", "#fbbf24", "#4ade80", "#22c55e")
RMSE_TIER_BGS = ("#2A1416", "#2A2210", "#143322", "#143322")


# Phases et messages du moteur, dits à l'écran en mots simples (D5 du jeu par
# profil : « scan v2 + détection ChArUco », « OpenCV calcule en silence »).
_PHASE_WORDS = (
    ("étape 1", "Lecture de la synchronisation, du début et de la fin"),
    ("étape 2", "Recherche de la mire dans les vidéos"),
    ("intrinsèque gauche", "Objectif de la caméra gauche"),
    ("intrinsèque droite", "Objectif de la caméra droite"),
    ("étape 4", "Position des deux caméras"),
)
_LIVE_WORDS = (
    ("⏳ ", ""),
    ("stereoCalibrate", "Position des deux caméras"),
    ("calibrateCamera", "Objectif d'une caméra"),
    ("(OpenCV calcule en silence, soyez patient)", "(calcul sans avancement affiché, normal si long)"),
    ("(OpenCV calcule en silence)", "(calcul sans avancement affiché, normal si long)"),
)


# Format des aperçus quand la vidéo n'est pas encore lue (caméras du montage).
DEFAULT_VIDEO_ASPECT = 4 / 3
# Au-delà, la fenêtre début/fin est dite longue (en secondes, pas en images).
LONG_SEQUENCE_SECONDS = 300
# Phase du moteur pendant laquelle les images défilent (« Image n / N »).
_SCAN_PHASE_KEY = "étape 2"
# Temps restant de la lecture : dit seulement après ce temps et cette part de
# la fenêtre lus (avant, le rythme mesuré ne vaut rien).
ETA_MIN_SECONDS = 10.0
ETA_MIN_SHARE = 0.05
# Le temps passé avance à l'écran même quand le moteur ne dit rien (saut dans
# une longue vidéo, calcul OpenCV).
ELAPSED_TICK_MS = 1000
# Préréglage retiré de la fenêtre (lot T : plus long et moins bon à l'essai).
RETIRED_SCAN_PRESETS = ("precise",)
VIDEO_FILTER = "Vidéos (*.mp4 *.avi *.mov *.mkv);;Tous (*.*)"


def thousands(n: int) -> str:
    """« 9 629 » : milliers séparés par une espace insécable."""
    return f"{int(n):,}".replace(",", "\u00a0")


def plain_phase(phase: str) -> str:
    low = str(phase or "").lower()
    for key, words in _PHASE_WORDS:
        if key in low:
            return words
    return str(phase or "")


def plain_live_status(text: str) -> str:
    out = str(text or "")
    for raw, words in _LIVE_WORDS:
        out = out.replace(raw, words)
    return out


def rmse_tier(rmse_px: float) -> int:
    """Palier d'une erreur de calibration : 0 faible … 3 excellente, -1 sans
    mesure."""
    if rmse_px < 0:
        return -1
    tier = 0
    for limit in RMSE_TIER_LIMITS_PX:
        if rmse_px < limit:
            tier += 1
    return tier


class CalibrationController(QObject):
    stepChanged = Signal()
    progressChanged = Signal()
    progressActiveChanged = Signal()
    workStageChanged = Signal()
    detailChanged = Signal()
    busyChanged = Signal()
    phaseChanged = Signal()
    leftVideoChanged = Signal()
    rightVideoChanged = Signal()
    bothVideosSelectedChanged = Signal()
    rmseStereoChanged = Signal()
    rmseLeftChanged = Signal()
    rmseRightChanged = Signal()
    baselineMmChanged = Signal()
    rotationDegChanged = Signal()
    focalLeftPxChanged = Signal()
    focalRightPxChanged = Signal()
    calibSummaryChanged = Signal()
    calibrationStatsChanged = Signal()
    overallQualityChanged = Signal()
    calibrationComplete = Signal()
    calibrationCancelled = Signal()
    # Lancement termine sans nouvelle calibration ecrite (echec ou arret).
    calibrationFailed = Signal()
    # Archive ZIP importee avec succes sur l'etabli.
    calibrationImported = Signal()
    savedCalibrationChanged = Signal()
    previewTickChanged = Signal()
    lastCalibLogPathChanged = Signal()
    syncImportChanged = Signal()
    charucoSuggestionChanged = Signal()
    lastRunErrorChanged = Signal()
    # Écartement montré par le champ de la page.
    nominalBaselineChanged = Signal()
    # Texte et compteur de la ligne d'attente (`ProgressLine`).
    progressLineChanged = Signal()

    def __init__(self, settings: SettingsController, parent=None):
        super().__init__(parent)
        self._settings = settings
        self._file_logger = CalibFileLogger()
        self._logs = CalibLogModel(self._file_logger, self)
        self._last_calib_log = ""
        self._service = CalibService(self)
        self._service.logLine.connect(self._logs.append, Qt.ConnectionType.QueuedConnection)
        self._service.progress.connect(self._on_progress)
        self._service.phaseChanged.connect(self._on_phase)
        self._service.liveStatus.connect(self._on_live_status)
        self._service.opencvBusy.connect(self._on_opencv_busy)
        self._service.scanCountsUpdated.connect(self._on_scan_counts)
        self._service.scanPosition.connect(self._on_scan_position)
        self._service.stereoReady.connect(self._on_stereo_ready)
        self._service.verifyReady.connect(self._on_verify_ready)
        self._service.previewImageReady.connect(self._on_preview)
        self._service.suggestConfig.connect(self._on_suggest_config)
        self._service.error.connect(self._on_error)
        self._service.finished.connect(self._on_finished)
        if self._service.recovered_at_start:
            self._logs.append(
                "Calibration interrompue à la fermeture précédente : rien n'a été "
                "enregistré, la calibration d'avant a été remise en place."
            )
        self._images = None
        self._step = 0
        self._progress = 0
        self._progress_active = False
        self._work_stage = 0
        self._detail = ""
        self._busy = False
        self._phase = ""
        self._last_run_error = ""
        # Cause du dernier lancement sans résultat (`explain_calibration_failure`)
        # et ce qui reste en place, dits à l'écran (F4 du 07/12/2026).
        self._last_run: dict = {}
        self._engine_error = ""
        self._cancel_requested = False
        self._r_stamp = None
        self._left = ""
        self._right = ""
        self._rmse_stereo = -1.0
        self._rmse_left = -1.0
        self._rmse_right = -1.0
        self._baseline = -1.0
        # Écartement réglé au moment du calcul, gravé avec la calibration
        # (`calib_meta.json`) : 0 pour une calibration qui ne le porte pas.
        self._baseline_nominal = 0.0
        self._rotation = -1.0
        self._rotation_detail = ""
        self._focal_l = -1.0
        self._focal_r = -1.0
        self._summary = ""
        self._scan_frame = -1
        self._scan_last = -1
        # Horloge de la ligne d'attente : début du calcul, puis première
        # image lue (instant, numéro) pour le rythme de la lecture.
        self._clock = time.monotonic
        self._run_started = 0.0
        self._scan_origin = None
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(ELAPSED_TICK_MS)
        self._elapsed_timer.timeout.connect(self._on_elapsed_tick)
        self._video_aspect = DEFAULT_VIDEO_ASPECT
        self._det_l = -1
        self._det_r = -1
        self._pairs = -1
        self._quality_tier = 0
        self._quality_label = ""
        self._quality_hint = ""
        self._quality_color = ""
        self._quality_bg = ""
        self._preview_tick = 0
        self._videos_from_sync = False
        self._sync_delta = 0
        self._sync_left_frames = 0
        self._sync_right_frames = 0
        self._sync_available = False
        self._sequence_fps = 0.0
        self._suggested_sx = 0
        self._suggested_sy = 0
        # Pose par SessionController : avant tout geste qui ecrit sur l'etabli
        # (choix des videos de mire, lancement, import), bascule sur le
        # contexte calibration de la session. Renvoie False si c'est refuse.
        self._ensure_calibration_context = None
        # Poses par SessionController (lot B) : avant de remplacer la
        # calibration d'une session (recalculer, importer une archive), une
        # confirmation qui dit ce qui change. Chaque crochet rend True s'il a
        # demandé (le geste reprend alors par le rappel), False pour agir.
        self._confirm_recalibration = None
        self._confirm_import = None
        self._origin_provider = None
        self._recalibration_confirmed = False
        self._settings.charucoSettingsChanged.connect(self._drop_matching_suggestion)
        self._settings.calibSettingsChanged.connect(self.nominalBaselineChanged)
        self._refresh_saved_state()
        self._refresh_sync_state()

    def set_image_provider(self, provider):
        self._images = provider

    @Property(int, notify=stepChanged)
    def step(self):
        return self._step

    @Property(int, notify=progressChanged)
    def progress(self):
        return self._progress

    @Property(bool, notify=progressActiveChanged)
    def progressActive(self):
        return self._progress_active

    @Property(int, notify=workStageChanged)
    def workStage(self):
        return self._work_stage

    @Property(str, notify=detailChanged)
    def detail(self):
        return self._detail

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(str, notify=phaseChanged)
    def phase(self):
        return self._phase

    @Property(str, notify=leftVideoChanged)
    def leftVideo(self):
        return self._left

    @Property(str, notify=rightVideoChanged)
    def rightVideo(self):
        return self._right

    @Property(bool, notify=bothVideosSelectedChanged)
    def bothVideosSelected(self):
        return bool(self._left and self._right)

    # ── Import « depuis Synchronisation » ────────────────────────────────
    # La paire synchronisée est écrite par l'étape Synchronisation dans
    # videos.txt (chemins) + sync_frames.npy (frame du flash de chaque
    # caméra). Le décalage est la différence entre ces deux frames.

    @Property(bool, notify=syncImportChanged)
    def syncImportAvailable(self):
        """Une paire synchronisée existe et ses deux fichiers sont lisibles."""
        return self._sync_available

    @Property(bool, notify=syncImportChanged)
    def videosFromSync(self):
        """La paire actuellement chargée est bien celle de la synchronisation."""
        return self._videos_from_sync

    @Property(str, notify=syncImportChanged)
    def syncOffsetLabel(self):
        """Décalage entre les deux caméras (« +12 images », « 0 image »)."""
        return offset_text(self._sync_delta)

    @Property(str, notify=syncImportChanged)
    def syncOffsetDetail(self):  # noqa: N802 - API QML
        """Signe et sens : « +12 images (la droite est en retard de 12 images) »."""
        return offset_label(self._sync_delta)

    def _launch_rule(self) -> dict:
        """R2 de la session, calibration pas encore faite : sans les vidéos de
        la mire le geste est de les importer, sans synchro R1 d'abord."""
        return session_rules.calibration_rule(False, self.bothVideosSelected, self._videos_from_sync)

    @Property(str, notify=syncImportChanged)
    def launchBlockReason(self):  # noqa: N802 - API QML
        """Pourquoi « Lancer la calibration » est grisé (« Mire à
        synchroniser »), vide quand le lancement est possible."""
        rule = self._launch_rule()
        return "" if rule["remedy"] == session_rules.REMEDY_CALIBRATE else str(rule["label"])

    @Property(str, notify=syncImportChanged)
    def launchRemedyLabel(self):  # noqa: N802 - API QML
        """Le geste qui lève la cause (« Synchroniser »), vide sinon."""
        return str(self._launch_rule()["remedy"]["label"]) if self.launchBlockReason else ""

    @Property(str, notify=syncImportChanged)
    def originLabel(self):  # noqa: N802 - API QML
        """D'où viennent les images : « Mire synchronisée · décalage -1 image »,
        ou la cause qui retient le lancement."""
        if self._videos_from_sync:
            return (f"Mire {session_rules.SYNC_DONE_LABEL.lower()} · "
                    f"décalage {offset_text(self._sync_delta)}")
        return self.launchBlockReason

    @Property(float, notify=syncImportChanged)
    def videoAspect(self):  # noqa: N802 - API QML
        """Largeur / hauteur des vidéos de la mire (4/3 tant qu'on ne sait pas)."""
        return self._video_aspect

    @Property(float, notify=nominalBaselineChanged)
    def nominalBaselineMm(self):  # noqa: N802 - API QML
        """Écartement du champ de la page : celui gravé avec la calibration
        active quand elle en porte un, sinon la valeur par défaut des
        prochaines calibrations : la dernière réglée par la personne."""
        if self._baseline_nominal > 0:
            return self._baseline_nominal
        return float(self._settings.stereoNominalBaselineMm)

    @Slot(float)
    def setNominalBaselineMm(self, value: float):  # noqa: N802 - API QML
        """Le champ de la page : corrige l'écartement gravé de la calibration
        active (l'avertissement se relève aussitôt). La valeur est retenue :
        c'est celle des prochaines calibrations. Une calibration non active
        garde la sienne."""
        if self._busy or not self._calibration_context_ok():
            return
        value = float(value)
        self._settings.stereoNominalBaselineMm = value
        if not paths.calibration_exists():
            self.nominalBaselineChanged.emit()
            return
        meta = paths.load_calib_meta()
        meta["nominal_baseline_mm"] = value
        target = paths.cam_param("calib_meta.json")
        tmp = target.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
            os.replace(tmp, target)
        except OSError as exc:
            self._logs.append(f"Écartement de la calibration, détail technique : {exc}")
            self._warn("L'écartement n'a pas pu être enregistré.", NOTICE_ERROR, human_error_text(exc))
            return
        self._baseline_nominal = value
        self.nominalBaselineChanged.emit()
        self._update_overall_quality()

    @Property(int, constant=True)
    def longSequenceSeconds(self):  # noqa: N802 - API QML
        return LONG_SEQUENCE_SECONDS

    @Property(str, notify=syncImportChanged)
    def syncFramesLabel(self):
        """Nombre total d'images des deux vidéos (« 20000 images » ou « G/D »)."""
        left, right = self._sync_left_frames, self._sync_right_frames
        if left <= 0 and right <= 0:
            return ""
        if left == right:
            return f"{left} {images_word(left)}"
        return f"{left} / {right} images (G/D)"

    @Property(float, notify=rmseStereoChanged)
    def rmseStereo(self):
        return self._rmse_stereo

    @Property(float, notify=rmseLeftChanged)
    def rmseLeft(self):
        return self._rmse_left

    @Property(float, notify=rmseRightChanged)
    def rmseRight(self):
        return self._rmse_right

    @Property(float, notify=baselineMmChanged)
    def baselineMm(self):
        return self._baseline

    @Property(str, notify=lastRunErrorChanged)
    def lastRunError(self):
        """Dernier lancement sans nouvelle calibration : cause et ce qui reste, en une phrase."""
        return self._last_run_error

    @Property(str, notify=lastRunErrorChanged)
    def lastRunTitle(self):  # noqa: N802 - API QML
        """« Calibration refusée : les deux vues ne correspondent pas », ou vide."""
        return str(self._last_run.get("headline", ""))

    @Property(str, notify=lastRunErrorChanged)
    def lastRunDetail(self):  # noqa: N802 - API QML
        """La cause chiffrée, puis la calibration qui reste en place (ou aucune)."""
        return str(self._last_run.get("full_detail", ""))

    @Property(str, notify=lastRunErrorChanged)
    def lastRunAction(self):  # noqa: N802 - API QML
        """Geste qui corrige (`calib_service.ACTION_*`), vide s'il n'y en a pas."""
        return str(self._last_run.get("action", ACTION_NONE))

    @Property(str, notify=lastRunErrorChanged)
    def lastRunActionLabel(self):  # noqa: N802 - API QML
        return str(self._last_run.get("action_label", ""))

    # Les gestes, lus par l'écran (jamais recopiés en QML).
    @Property(str, constant=True)
    def actionSync(self):  # noqa: N802 - API QML
        return ACTION_SYNC

    @Property(str, constant=True)
    def actionApplyBoard(self):  # noqa: N802 - API QML
        return ACTION_APPLY_BOARD

    @Property(str, constant=True)
    def actionBoardSettings(self):  # noqa: N802 - API QML
        return ACTION_BOARD_SETTINGS

    @Property(str, notify=lastRunErrorChanged)
    def lastRunNotice(self):  # noqa: N802 - API QML
        """Message du bas de l'écran pour ce lancement, en une ligne."""
        return str(self._last_run.get("notice", ""))

    def _set_last_run(self, info: dict | None) -> None:
        info = dict(info or {})
        text = str(info.get("error_text", ""))
        if info == self._last_run and text == self._last_run_error:
            return
        self._last_run = info
        self._last_run_error = text
        self.lastRunErrorChanged.emit()

    def _previous_calibration_text(self) -> str:
        """Ce que la mesure utilise après un échec : la calibration remise, ou rien.

        Lu sur l'établi, que le service a déjà remis dans l'état d'avant le
        calcul : on ne parle d'une calibration précédente que si elle existe.
        """
        if not paths.calibration_exists():
            return "Aucune calibration n'est enregistrée pour l'instant."
        rmse = paths.stereo_rmse_if_exists()
        if rmse >= 0:
            return (f"La calibration précédente (erreur {decimal(rmse, RMSE_DIGITS)} px) reste celle "
                    "de la mesure.")
        return "La calibration précédente reste celle de la mesure."

    def _explain_failure(self) -> dict:
        why = explain_calibration_failure(
            self._engine_error,
            cancelled=self._cancel_requested,
            board_suggestion=self.charucoSuggestionLabel,
        )
        previous = self._previous_calibration_text()
        stopped = why["cause"] == CAUSE_STOPPED
        headline = why["title"] if stopped else f"Calibration refusée : {why['title'][0].lower()}{why['title'][1:]}"
        full = f"{why['detail']} {previous}"
        return {
            **why,
            "headline": headline,
            "full_detail": full,
            "error_text": f"Calibration non enregistrée : {why['title'][0].lower()}{why['title'][1:]}. {full}",
            "notice": f"{headline}. {previous}",
        }

    def _r_file_stamp(self):
        r = paths.cam_param("R.npy")
        return r.stat().st_mtime_ns if r.is_file() else None

    @Property(float, notify=rotationDegChanged)
    def rotationDeg(self):
        return self._rotation

    @Property(str, notify=rotationDegChanged)
    def rotationDetail(self):
        return self._rotation_detail

    @Property(float, notify=focalLeftPxChanged)
    def focalLeftPx(self):
        return self._focal_l

    @Property(float, notify=focalRightPxChanged)
    def focalRightPx(self):
        return self._focal_r

    @Property(str, notify=calibSummaryChanged)
    def calibSummary(self):
        return self._summary

    @Property(int, notify=calibrationStatsChanged)
    def detectionsLeft(self):
        return self._det_l

    @Property(int, notify=calibrationStatsChanged)
    def detectionsRight(self):
        return self._det_r

    @Property(int, notify=calibrationStatsChanged)
    def pairsSynced(self):
        return self._pairs

    @Property(str, notify=progressLineChanged)
    def progressText(self):  # noqa: N802 - API QML
        """Ce qui se fait, pour la ligne d'attente, et le temps passé. Pendant
        la lecture des vidéos : combien de fois la mire est vue par chaque
        caméra et par paire, et le temps de lecture restant quand le rythme
        mesuré le permet."""
        if self._scan_last >= 0 and max(self._det_l, self._det_r) > 0:
            parts = [f"Mire vue : gauche {thousands(self._det_l)}",
                     f"droite {thousands(self._det_r)}",
                     f"{thousands(self._pairs)} {plural(self._pairs, 'paire').split(' ', 1)[1]}"]
        else:
            parts = [self._phase or "Calibration en cours…"]
        now = self._clock()
        if self._run_started > 0:
            parts.append(duration_text(now - self._run_started))
        remaining = self._scan_remaining_s(now)
        if remaining is not None:
            parts.append(f"reste environ {duration_text(remaining)}")
        return " · ".join(parts)

    def _scan_remaining_s(self, now: float) -> float | None:
        """Temps de lecture restant, au rythme mesuré depuis la première image
        lue ; None tant que la mesure est trop courte pour être fiable."""
        if self._scan_origin is None:
            return None
        started, first = self._scan_origin
        spent, done = now - started, self._scan_frame - first
        if spent < ETA_MIN_SECONDS or done <= 0 or done < ETA_MIN_SHARE * (self._scan_last - first):
            return None
        return max(0.0, (self._scan_last - self._scan_frame) * spent / done)

    @Property(str, notify=overallQualityChanged)
    def baselineWarning(self):  # noqa: N802 - API QML
        """« Écartement mesuré 603 mm, réglé 800 mm. » quand ils diffèrent de
        plus de la tolérance ; simple avertissement, la qualité n'en dépend pas."""
        return session_rules.baseline_rule(self._baseline, self._baseline_nominal)["cause"]

    @Property(str, notify=progressLineChanged)
    def progressCount(self):  # noqa: N802 - API QML
        """« Image 1 234 / 9 629 » pendant l'analyse : numéro de l'image
        gauche (la droite suit par le décalage), sur la dernière de la
        fenêtre début/fin ; vide hors de l'analyse."""
        if self._scan_last < 0:
            return ""
        return f"Image {thousands(self._scan_frame)} / {thousands(self._scan_last)}"

    @Property(int, notify=overallQualityChanged)
    def overallQualityTier(self):
        return self._quality_tier

    @Property(str, notify=overallQualityChanged)
    def overallQualityLabel(self):
        return self._quality_label

    @Property(str, notify=overallQualityChanged)
    def overallQualityHint(self):
        return self._quality_hint

    @Property(str, notify=overallQualityChanged)
    def overallQualityColor(self):
        return self._quality_color

    @Property(str, notify=overallQualityChanged)
    def overallQualityBg(self):
        return self._quality_bg

    @Property(bool, notify=savedCalibrationChanged)
    def hasSavedCalibration(self):
        return paths.calibration_exists()

    @Property(int, notify=previewTickChanged)
    def previewTick(self):
        return self._preview_tick

    @Property(str, constant=True)
    def previewSlotLeft(self):  # noqa: N802 - API QML
        return PREVIEW_SLOT_LEFT

    @Property(str, constant=True)
    def previewSlotRight(self):  # noqa: N802 - API QML
        return PREVIEW_SLOT_RIGHT

    @Property("QVariantList", constant=True)
    def scanPresets(self):  # noqa: N802 - API QML
        """Les préréglages proposés, lus tels quels dans les réglages."""
        return [{"key": key, "label": preset["label"]}
                for key, preset in CALIB_QUALITY_PRESETS.items() if key not in RETIRED_SCAN_PRESETS]

    @Property(QObject, constant=True)
    def logs(self):
        return self._logs

    @Property(str, notify=lastCalibLogPathChanged)
    def lastCalibLogPath(self):
        return self._last_calib_log

    @Slot()
    def openCalibLogsFolder(self):
        folder = paths.calib_logs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))

    def _refresh_saved_state(self):
        if self._busy:
            self.savedCalibrationChanged.emit()
            return

        changed = False
        rmse_s = paths.stereo_rmse_if_exists()
        if rmse_s >= 0 and self._rmse_stereo != rmse_s:
            self._rmse_stereo = rmse_s
            self.rmseStereoChanged.emit()
            changed = True

        rmse_l = paths.npy_scalar_if_exists("left_rmse.npy")
        if rmse_l >= 0 and self._rmse_left != rmse_l:
            self._rmse_left = rmse_l
            self.rmseLeftChanged.emit()
            changed = True

        rmse_r = paths.npy_scalar_if_exists("right_rmse.npy")
        if rmse_r >= 0 and self._rmse_right != rmse_r:
            self._rmse_right = rmse_r
            self.rmseRightChanged.emit()
            changed = True

        meta = paths.load_calib_meta()
        # Gravé au calcul ; jamais relu du réglage global pour une calibration passée.
        self._baseline_nominal = float(meta.get("nominal_baseline_mm") or 0.0) if meta else 0.0
        self.nominalBaselineChanged.emit()
        if meta:
            for key, attr, sig in (
                ("rmse_left", "_rmse_left", self.rmseLeftChanged),
                ("rmse_right", "_rmse_right", self.rmseRightChanged),
                ("stereo_rmse", "_rmse_stereo", self.rmseStereoChanged),
                ("baseline_mm", "_baseline", self.baselineMmChanged),
            ):
                val = meta.get(key)
                if val is None:
                    continue
                fval = float(val)
                if getattr(self, attr) != fval:
                    setattr(self, attr, fval)
                    sig.emit()
                    changed = True
            det_l = meta.get("calib_left", meta.get("scan_left"))
            det_r = meta.get("calib_right", meta.get("scan_right"))
            pairs = meta.get("stereo_pairs_used", meta.get("pairs_stereo"))
            stats_changed = False
            if det_l is not None and self._det_l != int(det_l):
                self._det_l = int(det_l)
                stats_changed = True
            if det_r is not None and self._det_r != int(det_r):
                self._det_r = int(det_r)
                stats_changed = True
            if pairs is not None and self._pairs != int(pairs):
                self._pairs = int(pairs)
                stats_changed = True
            if stats_changed:
                self.calibrationStatsChanged.emit()
                changed = True

        if paths.calibration_exists():
            self._load_geometry_from_disk()
            changed = True

        if rmse_s >= 0:
            summary = f"Calibration enregistrée. {calibration_error_text(rmse_s)}"
            if self._summary != summary:
                self._summary = summary
                self.calibSummaryChanged.emit()
                changed = True
        elif self.hasSavedCalibration and not self._summary:
            self._summary = "Calibration enregistrée sur ce poste"
            self.calibSummaryChanged.emit()
            changed = True

        if changed:
            self._update_overall_quality()
            if self._step < 5 and self.hasSavedCalibration:
                self._step = 5
                self.stepChanged.emit()

        self.savedCalibrationChanged.emit()

    def _load_geometry_from_disk(self) -> None:
        base = paths.camera_params_dir()
        try:
            r = np.load(base / "R.npy")
            t = np.load(base / "T.npy")
            t_vec = np.asarray(t).reshape(-1)
            baseline = float(np.linalg.norm(t_vec))
            rotation, detail = _rotation_angles(r)
            if self._baseline != baseline:
                self._baseline = baseline
                self.baselineMmChanged.emit()
            if self._rotation != rotation or self._rotation_detail != detail:
                self._rotation = rotation
                self._rotation_detail = detail
                self.rotationDegChanged.emit()
        except OSError:
            pass

        for fname, attr, sig in (
            ("mtx1.npy", "_focal_l", self.focalLeftPxChanged),
            ("mtx2.npy", "_focal_r", self.focalRightPxChanged),
        ):
            try:
                mtx = np.load(base / fname)
                focal = float((float(mtx[0, 0]) + float(mtx[1, 1])) / 2.0)
                if getattr(self, attr) != focal:
                    setattr(self, attr, focal)
                    sig.emit()
            except OSError:
                pass

    def _update_overall_quality(self) -> None:
        """Qualité globale : le palier de la plus forte erreur mesurée, sur
        l'échelle des lignes (`rmse_tier`), avec le même mot."""
        tiers = [rmse_tier(rmse) for rmse in (self._rmse_left, self._rmse_right, self._rmse_stereo)]
        tiers = [tier for tier in tiers if tier >= 0]
        if not tiers:
            self._quality_tier = 0
            self._quality_label = ""
            self._quality_hint = ""
            self._quality_color = "#B8C5D6"
            self._quality_bg = "#1A2030"
            self.overallQualityChanged.emit()
            return

        # L'écart d'écartement ne change pas la qualité : il a son propre
        # avertissement (`baselineWarning`).
        worst = min(tiers)
        hint = RMSE_TIER_HINTS[worst]
        # `overallQualityTier` : 1 = excellente … 4 = faible, 0 sans mesure.
        self._quality_tier = len(RMSE_TIER_LABELS) - worst
        self._quality_label = RMSE_TIER_LABELS[worst]
        self._quality_hint = hint
        self._quality_color = RMSE_TIER_COLORS[worst]
        self._quality_bg = RMSE_TIER_BGS[worst]
        self.overallQualityChanged.emit()

    def _clear_live_results(self) -> None:
        """Remet à zéro les métriques affichées (nouvelle calibration)."""
        self._rmse_stereo = -1.0
        self._rmse_left = -1.0
        self._rmse_right = -1.0
        self._baseline = -1.0
        self._rotation = -1.0
        self._rotation_detail = ""
        self._focal_l = -1.0
        self._focal_r = -1.0
        self._det_l = -1
        self._det_r = -1
        self._pairs = -1
        self._summary = ""
        self.rmseStereoChanged.emit()
        self.rmseLeftChanged.emit()
        self.rmseRightChanged.emit()
        self.baselineMmChanged.emit()
        self.rotationDegChanged.emit()
        self.focalLeftPxChanged.emit()
        self.focalRightPxChanged.emit()
        self.calibrationStatsChanged.emit()
        self.calibSummaryChanged.emit()
        self._update_overall_quality()

    # ── Etat de l'import « depuis Synchronisation » ─────────────────────

    @staticmethod
    def _normalize_path(path: str) -> str:
        if not path:
            return ""
        try:
            return str(Path(path).resolve())
        except OSError:
            return path

    def _saved_sync_paths(self) -> tuple[str, str]:
        """Paire enregistree par l'etape Synchronisation (videos.txt)."""
        p = paths.cam_param("videos.txt")
        if not p.is_file():
            return "", ""
        try:
            lines = [
                ln.strip()
                for ln in p.read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
        except OSError:
            return "", ""
        left = lines[0] if lines else ""
        right = lines[1] if len(lines) > 1 else ""
        return left, right

    def _read_sync_delta(self) -> int:
        """Decalage droite - gauche, en frames, lu depuis sync_frames.npy."""
        sync = paths.cam_param("sync_frames.npy")
        if not sync.is_file():
            return 0
        try:
            values = npy_io.load_int1d(str(sync))
        except (OSError, ValueError):
            return 0
        if len(values) < 2:
            return 0
        return int(values[1]) - int(values[0])

    def _refresh_sync_state(self) -> None:
        """Recalcule disponibilite de l'import, decalage et nombre de frames.

        Appele a chaque changement de paire video : c'est ce qui alimente le
        bandeau « Paire synchronisee » du panneau lateral.
        """
        saved_left, saved_right = self._saved_sync_paths()
        has_sync = paths.cam_param("sync_frames.npy").is_file()
        self._sync_available = bool(
            saved_left
            and saved_right
            and Path(saved_left).is_file()
            and Path(saved_right).is_file()
        )
        self._sync_delta = self._read_sync_delta()

        cur_left = self._normalize_path(self._left)
        cur_right = self._normalize_path(self._right)
        self._videos_from_sync = bool(
            cur_left
            and cur_right
            and has_sync
            and cur_left == self._normalize_path(saved_left)
            and cur_right == self._normalize_path(saved_right)
        )

        meta_l = probe_video(self._left) if self._left and Path(self._left).is_file() else None
        if self._videos_from_sync:
            meta_r = probe_video(self._right)
            self._sync_left_frames = meta_l.frame_count if meta_l is not None and meta_l.valid else 0
            self._sync_right_frames = meta_r.frame_count if meta_r.valid else 0
        else:
            self._sync_left_frames = 0
            self._sync_right_frames = 0
        known = meta_l is not None and meta_l.valid and meta_l.width > 0 and meta_l.height > 0
        self._video_aspect = meta_l.width / meta_l.height if known else DEFAULT_VIDEO_ASPECT
        self._sequence_fps = float(meta_l.fps) if known and meta_l.fps > 0 else 0.0

        self.syncImportChanged.emit()

    def _set_video_pair(self, left: str, right: str) -> None:
        """Point de passage unique : evite d'oublier un signal quelque part."""
        if left:
            self._left = left
            self.leftVideoChanged.emit()
        if right:
            self._right = right
            self.rightVideoChanged.emit()
        self.bothVideosSelectedChanged.emit()
        self._refresh_sync_state()

    @Slot(str, str)
    def importFromSync(self, left: str, right: str):
        self._set_video_pair(left, right)
        self._logs.append("Vidéos importées depuis la synchronisation")

    @Slot()
    def loadVideosFromSync(self):
        """Bouton « Importer les videos » du panneau lateral Calibration.

        Reprend la paire enregistree a l'etape Synchronisation, en disant
        explicitement pourquoi ca echoue le cas echeant : l'ancien menu
        « Recharger derniere paire » sortait sans un mot quand videos.txt
        etait absent.
        """
        if not self._calibration_context_ok():
            return
        left, right = self._saved_sync_paths()
        if not left or not right:
            self._warn(
                "Aucune paire synchronisée : terminez l'étape "
                "Synchronisation (Caler sur les images affichées, Enregistrer le début et la fin)."
            )
            return
        missing = [p for p in (left, right) if not Path(p).is_file()]
        if missing:
            details = "\n".join(f"  {p}" for p in missing)
            self._warn("Fichier vidéo introuvable", details=details)
            return
        self._set_video_pair(left, right)
        frames_label = self.syncFramesLabel or "nombre d'images inconnu"
        self._logs.append(
            f"Vidéos importées depuis la synchronisation : décalage {self.syncOffsetDetail}"
            f" | {frames_label}"
        )

    @Slot()
    def reloadSavedVideos(self):
        left, right = self._saved_sync_paths()
        if not left and not right:
            return
        self._set_video_pair(left, right)

    def _estimate_trim_span(self) -> int:
        if not self._left or not self._right:
            return 0
        meta_l = probe_video(self._left)
        meta_r = probe_video(self._right)
        if not meta_l.valid or not meta_r.valid:
            return 0
        left_in, left_out = 0, max(0, meta_l.frame_count - 1)
        right_in, right_out = 0, max(0, meta_r.frame_count - 1)
        trim = paths.cam_param("trim_frames.npy")
        if trim.is_file():
            try:
                t = npy_io.load_int1d(str(trim))
                if len(t) >= 4:
                    left_in = max(0, min(int(t[0]), left_out))
                    left_out = (
                        max(0, min(int(t[1]), meta_l.frame_count - 1))
                        if int(t[1]) > 0
                        else left_out
                    )
                    right_in = max(0, min(int(t[2]), right_out))
                    right_out = (
                        max(0, min(int(t[3]), meta_r.frame_count - 1))
                        if int(t[3]) > 0
                        else right_out
                    )
            except OSError:
                pass
        span_l = max(0, left_out - left_in + 1)
        span_r = max(0, right_out - right_in + 1)
        if span_l <= 0 and span_r <= 0:
            return 0
        if span_l <= 0:
            return span_r
        if span_r <= 0:
            return span_l
        return min(span_l, span_r)

    # Tout choix de vidéos s'ouvre sur le dossier commun de l'application
    # (`Sessions.videoStartFolder`, E1 du lot T) et le retient pour le suivant.
    def _sessions_api(self):
        getter = getattr(self.parent(), "sessions", None)
        return getter() if callable(getter) else None

    def _video_start_folder(self) -> str:
        start = getattr(self._sessions_api(), "videoStartFolder", None)
        return str(start() or "") if callable(start) else ""

    def _remember_video_folder(self, path: str) -> None:
        remember = getattr(self._sessions_api(), "rememberVideoFolder", None)
        if callable(remember):
            remember(path)

    def _pick_video(self, title: str) -> str:
        path, _ = QFileDialog.getOpenFileName(None, title, self._video_start_folder(), VIDEO_FILTER)
        if path:
            self._remember_video_folder(path)
        return path

    @Slot()
    def pickLeftVideo(self):
        path = self._pick_video("Vidéo gauche")
        if path and self._calibration_context_ok():
            self._left = path
            self.leftVideoChanged.emit()
            self.bothVideosSelectedChanged.emit()
            self._refresh_sync_state()

    @Slot()
    def pickRightVideo(self):
        path = self._pick_video("Vidéo droite")
        if path and self._calibration_context_ok():
            self._right = path
            self.rightVideoChanged.emit()
            self.bothVideosSelectedChanged.emit()
            self._refresh_sync_state()

    # ── Etabli par contexte (voir session_context.py) ───────────────────

    def set_context_hook(self, ensure_calibration_context) -> None:
        self._ensure_calibration_context = ensure_calibration_context

    def set_confirm_hooks(self, recalibrate=None, import_package=None, origin=None) -> None:
        """Confirmations avant de remplacer la calibration d'une session.

        `recalibrate(proceed)` et `import_package(preview, proceed)` rendent
        True s'ils ont demandé confirmation : `proceed()` n'est alors appelé
        que si l'utilisateur accepte. `origin()` : session d'où part une
        calibration exportée (nom, lieu, date), écrite dans le manifeste.
        """
        self._confirm_recalibration = recalibrate
        self._confirm_import = import_package
        self._origin_provider = origin

    def _package_origin(self) -> dict:
        provider = self._origin_provider
        try:
            return dict(provider() or {}) if callable(provider) else {}
        except Exception:  # noqa: BLE001 - l'origine n'empêche jamais l'export
            return {}

    def _notify(self, kind: str, text: str, details: str = "") -> None:
        """Message à l'écran par le canal de l'application (`App.notify`)."""
        notify = getattr(self.parent(), "notify", None)
        if callable(notify):
            notify(kind, text, details)

    def _warn(self, text: str, kind: str = NOTICE_WARNING, details: str = "") -> None:
        """Échec d'un geste : au journal et à l'écran.

        Lot S2 : la console de la page est partie (lot S) ; ce qui n'allait
        que dans `Calib.logs` se dit maintenant en bas de l'écran."""
        self._logs.append(f"[!] {text}" + (f" : {details}" if details else ""))
        self._notify(kind, text, details)

    def _calibration_context_ok(self) -> bool:
        if not callable(self._ensure_calibration_context):
            return True
        return bool(self._ensure_calibration_context())

    @Slot(str, str)
    def reloadForContext(self, left: str = "", right: str = ""):
        """Nouveau contexte : rien de l'ancien ne reste affiche (retour R1).

        `left`/`right` = videos de la mire de la session (vides s'il n'y en
        a pas encore). Les resultats sont relus depuis l'etabli, qui porte
        la calibration de la session active.
        """
        if self._service.is_running():
            return
        self._left = left or ""
        self._right = right or ""
        self.leftVideoChanged.emit()
        self.rightVideoChanged.emit()
        self.bothVideosSelectedChanged.emit()
        self._clear_live_results()
        self._clear_charuco_suggestion()
        self._step = 0
        self._progress = 0
        self._work_stage = 0
        self._phase = ""
        self._detail = ""
        self._scan_frame = self._scan_last = -1
        self._set_last_run(None)
        self._clear_preview_images()
        for signal in (
            self.stepChanged, self.progressChanged, self.workStageChanged,
            self.phaseChanged, self.detailChanged, self.progressLineChanged,
        ):
            signal.emit()
        self._refresh_saved_state()
        self._refresh_sync_state()

    def _clear_preview_images(self) -> None:
        """Sans ça, l'aperçu réaffiche la dernière image du calcul précédent
        (autre paire vidéo) jusqu'à la première du nouveau."""
        if self._images is not None:
            self._images.set_image(PREVIEW_SLOT_LEFT, QImage())
            self._images.set_image(PREVIEW_SLOT_RIGHT, QImage())
        self._preview_tick += 1
        self.previewTickChanged.emit()

    @Slot()
    def runCalibration(self):
        if not self._calibration_context_ok():
            return
        blocked = self.launchBlockReason
        if blocked:
            # Même cause que le bouton grisé : la règle de la session.
            self._warn(f"{blocked} : la calibration n'est pas lancée.")
            return
        if self._service.is_running():
            self._warn("Calibration déjà en cours.")
            return
        confirmed, self._recalibration_confirmed = self._recalibration_confirmed, False
        if not confirmed and callable(self._confirm_recalibration):
            # Recalibrer remplace la calibration de la session : la fenêtre
            # dit quelles prises suivent et lesquelles gardent la leur.
            if self._confirm_recalibration(self._run_confirmed):
                return

        s = self._settings
        self._clear_charuco_suggestion()
        self._busy = True
        self._progress = 0
        self._progress_active = True
        self._work_stage = 0
        self._step = 1
        self._phase = "Démarrage…"
        self._r_stamp = self._r_file_stamp()
        self._engine_error = ""
        self._cancel_requested = False
        self._set_last_run(None)
        self._detail = ""
        self._scan_frame = self._scan_last = -1
        self._run_started = self._clock()
        self._scan_origin = None
        self._elapsed_timer.start()
        self._clear_preview_images()
        self._clear_live_results()
        # L'écartement que montre le champ est celui de ce calcul.
        self._baseline_nominal = float(self.nominalBaselineMm)
        self.nominalBaselineChanged.emit()
        self._det_l = 0
        self._det_r = 0
        self._pairs = 0
        self.calibrationStatsChanged.emit()
        self.busyChanged.emit()
        self.progressChanged.emit()
        self.progressActiveChanged.emit()
        self.workStageChanged.emit()
        self.stepChanged.emit()
        self.phaseChanged.emit()
        self.detailChanged.emit()
        self.progressLineChanged.emit()

        params = CalibJobParams(
            left_video=self._left,
            right_video=self._right,
            squares_x=s.charucoSquaresX,
            squares_y=s.charucoSquaresY,
            square_length_mm=s.charucoSquareLengthMm,
            marker_length_mm=s.charucoMarkerLengthMm,
            aruco_dict_name=s.charucoDictName,
            max_intrinsic_views=s.maxCalibViews,
            max_stereo_pairs=s.maxStereoPairs,
            scan_stride=s.calibScanStride,
            dense_window=s.calibDenseWindow,
            dense_stride=s.calibDenseStride,
            calib_camera_scale=s.calibCameraScale,
            nominal_baseline_mm=self._baseline_nominal,
        )
        log_path = self._file_logger.start_session(
            {
                "Preregle": s.calibQualityPresetLabel,
                "Dossier": str(paths.camera_params_dir()),
                "Video gauche": self._left,
                "Video droite": self._right,
                "Mire (cases)": f"{s.charucoSquaresX}x{s.charucoSquaresY}",
                "Cote carre (mm)": s.charucoSquareLengthMm,
                "Marqueur (mm)": s.charucoMarkerLengthMm,
                "Dictionnaire": s.charucoDictName,
                "Vues max": s.maxCalibViews,
                "Paires stereo max": s.maxStereoPairs,
                "Saut sans mire": s.calibScanStride,
                "Rafale apres mire": s.calibDenseWindow,
                "Pas rafale": s.calibDenseStride,
                "Echelle OpenCV": s.calibCameraScale,
                "Ecartement regle (mm)": self._baseline_nominal,
            }
        )
        self._last_calib_log = str(log_path)
        self.lastCalibLogPathChanged.emit()
        self._service.run_calibration(params)
        span = self._estimate_trim_span()
        self._logs.append(
            f"Préréglage {s.calibQualityPresetLabel} - "
            f"{s.maxCalibViews} vues, {s.maxStereoPairs} paires, "
            f"pas={s.calibScanStride}, rafale={s.calibDenseWindow}, "
            f"pas rafale={s.calibDenseStride}"
        )
        if span > 0:
            seconds = span / self._sequence_fps if self._sequence_fps > 0 else 0.0
            self._logs.append(
                f"Plage retenue dans la synchronisation : ~{span} images"
                + (f" ({seconds:.0f} s) : séquence longue, resserrez le début et la fin"
                   if seconds > LONG_SEQUENCE_SECONDS else "")
            )
        else:
            self._logs.append(
                "[!] Début et fin non enregistrés dans la synchronisation : la calibration lira toute la vidéo (lent)."
            )

    def _run_confirmed(self) -> None:
        """Recalibration acceptée dans la fenêtre de confirmation.

        L'accord ne vaut que pour ce lancement : si `runCalibration` s'arrête
        avant de le consommer (vidéos manquantes, calcul déjà en cours), il ne
        doit pas dispenser le lancement suivant de sa confirmation."""
        self._recalibration_confirmed = True
        try:
            self.runCalibration()
        finally:
            self._recalibration_confirmed = False

    @Slot()
    def cancel(self):
        if self._service.is_running():
            self._cancel_requested = True
            self._service.cancel()
            self._logs.append("Annulation demandée : arrêt après l'image en cours…")
        self.calibrationCancelled.emit()

    def _on_progress(self, value: int) -> None:
        self._progress = max(0, min(100, int(value)))
        self._progress_active = True
        self._work_stage = self._stage_from_progress(self._progress)
        self.progressChanged.emit()
        self.progressActiveChanged.emit()
        self.workStageChanged.emit()

    def _on_phase(self, phase: str) -> None:
        self._phase = plain_phase(phase)
        self._work_stage = self._stage_from_phase(phase, self._progress)
        if _SCAN_PHASE_KEY not in str(phase or "").lower():
            # Les images ne défilent plus : le compteur laisse la place au %.
            self._scan_frame = self._scan_last = -1
        self.phaseChanged.emit()
        self.workStageChanged.emit()
        self.progressLineChanged.emit()

    def _on_scan_position(self, frame: int, last: int) -> None:
        self._scan_frame, self._scan_last = int(frame), int(last)
        if self._scan_origin is None and self._scan_last >= 0:
            self._scan_origin = (self._clock(), self._scan_frame)
        self.progressLineChanged.emit()

    def _on_elapsed_tick(self) -> None:
        if not self._busy:
            self._elapsed_timer.stop()
            self._run_started = 0.0
        self.progressLineChanged.emit()

    def _on_live_status(self, text: str) -> None:
        self._detail = plain_live_status(text)
        self.detailChanged.emit()

    def _on_scan_counts(self, left: int, right: int, pairs: int) -> None:
        changed = False
        if self._det_l != left:
            self._det_l = left
            changed = True
        if self._det_r != right:
            self._det_r = right
            changed = True
        if self._pairs != pairs:
            self._pairs = pairs
            changed = True
        if changed:
            self.calibrationStatsChanged.emit()
            self.progressLineChanged.emit()

    def _on_opencv_busy(self, busy: bool) -> None:
        self._progress_active = not busy
        self.progressActiveChanged.emit()

    def _on_stereo_ready(self, data: dict) -> None:
        self._apply_stereo_data(data)

    def _on_verify_ready(self, data: dict) -> None:
        self._apply_stereo_data(data)
        stats = data.get("stats") or {}
        self._det_l = int(stats.get("calib_left", stats.get("scan_left", -1)))
        self._det_r = int(stats.get("calib_right", stats.get("scan_right", -1)))
        self._pairs = int(stats.get("stereo_pairs_used", stats.get("pairs_stereo", -1)))
        self._step = 5
        self._work_stage = 5
        self._progress = 100
        self._summary = (
            f"Calibration terminée. {calibration_error_text(self._rmse_stereo)}"
            if self._rmse_stereo >= 0
            else "Calibration terminée"
        )
        self.calibrationStatsChanged.emit()
        self.stepChanged.emit()
        self.workStageChanged.emit()
        self.progressChanged.emit()
        self.calibSummaryChanged.emit()
        self._refresh_saved_state()
        self.calibrationComplete.emit()

    def _on_preview(self, slot_id: str, image: QImage) -> None:
        if self._images is not None:
            self._images.set_image(slot_id, image)
        self._preview_tick += 1
        self.previewTickChanged.emit()

    def _on_suggest_config(self, sx: int, sy: int) -> None:
        """La sonde a trouve une grille qui marche mieux que celle saisie.

        L'analyse teste d'abord la configuration saisie sur une frame sonde.
        Si elle n'y voit pas assez de coins, elle balaie les grilles de 3 a 13
        colonnes sur 3 a 9 lignes - a taille de case et dictionnaire ArUco
        inchanges - et retient celle dont le nombre de marqueurs attendus
        correspond aux identifiants ArUco reellement vus.

        Le resultat n'etait qu'une ligne de console, noyee dans le journal :
        la calibration continuait avec la mauvaise grille sans que personne
        ne s'en apercoive. Il est desormais publie a l'ecran, avec un bouton
        pour l'appliquer.
        """
        cur_x = self._settings.charucoSquaresX
        cur_y = self._settings.charucoSquaresY
        if sx == cur_x and sy == cur_y:
            return
        self._suggested_sx = int(sx)
        self._suggested_sy = int(sy)
        self.charucoSuggestionChanged.emit()
        self._logs.append(
            f"[!] Mire détectée {sx}x{sy}, réglage actuel {cur_x}x{cur_y}. "
            "Voir « Mire » dans le panneau de gauche pour l'appliquer."
        )

    def _drop_matching_suggestion(self) -> None:
        """La suggestion disparait des que les reglages la rejoignent."""
        if not self._suggested_sx:
            return
        if (
            self._suggested_sx == self._settings.charucoSquaresX
            and self._suggested_sy == self._settings.charucoSquaresY
        ):
            self._clear_charuco_suggestion()

    def _clear_charuco_suggestion(self) -> None:
        if not self._suggested_sx and not self._suggested_sy:
            return
        self._suggested_sx = 0
        self._suggested_sy = 0
        self.charucoSuggestionChanged.emit()

    @Property(bool, notify=charucoSuggestionChanged)
    def charucoSuggestionAvailable(self):
        return bool(self._suggested_sx and self._suggested_sy)

    @Property(str, notify=charucoSuggestionChanged)
    def charucoSuggestionLabel(self):
        if not self.charucoSuggestionAvailable:
            return ""
        # Écrit comme la mire des réglages (« 7 × 5 cases ») : grand côté d'abord.
        return (f"{max(self._suggested_sx, self._suggested_sy)} × "
                f"{min(self._suggested_sx, self._suggested_sy)}")

    @Slot()
    def applyCharucoSuggestion(self):
        if not self.charucoSuggestionAvailable:
            return
        sx, sy = self._suggested_sx, self._suggested_sy
        self._settings.charucoSquaresX = sx
        self._settings.charucoSquaresY = sy
        self._logs.append(f"Mire réglée sur {sx} × {sy} cases : relancez la calibration.")
        self._clear_charuco_suggestion()

    @Slot()
    def dismissCharucoSuggestion(self):
        self._clear_charuco_suggestion()

    def _on_error(self, text: str) -> None:
        # Le premier message du moteur porte la cause (les suivants en découlent).
        if text and not self._engine_error:
            self._engine_error = str(text)
        if text and not text.startswith("[!]"):
            self._logs.append(text)

    def _on_finished(self) -> None:
        self._busy = False
        self._progress_active = False
        self._scan_frame = self._scan_last = -1
        self.progressLineChanged.emit()
        if self._progress < 100 and self._step < 5:
            self._phase = "Arrêtée ou en erreur"
        failed = self._r_file_stamp() == self._r_stamp
        if failed:
            # Plage vide, calibration rejetee ou arret : rien d'ecrit. Les
            # chiffres du calcul interrompu partent ; ceux de la calibration
            # valide remise sur l'etabli reviennent plus bas (c'est elle
            # qu'utilise la mesure, le bandeau d'etape le dit).
            self._clear_live_results()
            if self._step >= 5:
                self._step = 0
                self.stepChanged.emit()
            # L'écartement redevient celui de la calibration remise en place.
            self._baseline_nominal = float(paths.load_calib_meta().get("nominal_baseline_mm") or 0.0)
            self.nominalBaselineChanged.emit()
            info = self._explain_failure()
            self._phase = info["headline"]
            self._set_last_run(info)
            self._logs.append(info["error_text"])
        self.busyChanged.emit()
        self.progressActiveChanged.emit()
        self.phaseChanged.emit()
        self._finalize_calib_log()
        if not failed:
            # Focales et rotation : relues sur le disque une fois le calcul
            # fini (pendant le calcul, `_refresh_saved_state` ne relit rien).
            self._refresh_saved_state()
        if failed:
            # La session remet sa calibration rangee sur l'etabli : le moteur a
            # pu ecrire mtx1.npy puis s'arreter avant R.npy.
            self.calibrationFailed.emit()
            # Le panneau Résultat montre la calibration qui reste en place.
            self._refresh_saved_state()

    def _finalize_calib_log(self) -> None:
        if not self._file_logger.is_active():
            return
        if self._step >= 5 and self._progress >= 100:
            status = "succes"
            parts = [self._summary or "Calibration terminée."]
            # Journal relu par l'utilisateur : ses mots, l'arrondi du bilan.
            if self._rmse_left >= 0:
                parts.append(
                    f"{CALIBRATION_ERROR_LABEL}, caméra gauche : "
                    f"{decimal(self._rmse_left, RMSE_DIGITS)} px."
                )
            if self._rmse_right >= 0:
                parts.append(
                    f"{CALIBRATION_ERROR_LABEL}, caméra droite : "
                    f"{decimal(self._rmse_right, RMSE_DIGITS)} px."
                )
            if self._rmse_stereo >= 0:
                parts.append(
                    f"{CALIBRATION_ERROR_LABEL}, les deux caméras : "
                    f"{decimal(self._rmse_stereo, RMSE_DIGITS)} px."
                )
            summary = " ".join(parts)
        else:
            status = "interrompu"
            summary = self._phase or "Calibration arrêtée."
        path = self._file_logger.end_session(status, summary)
        if path is None:
            return
        self._last_calib_log = str(path)
        self.lastCalibLogPathChanged.emit()
        rel = self._rel_log_path(path)
        self._logs.append(f"Journal enregistré : {rel}")
        self._logs.append(
            f"Dernier log (copie) : {self._rel_log_path(paths.calib_logs_dir() / 'calib_latest.log')}"
        )

    @staticmethod
    def _rel_log_path(path) -> str:
        try:
            return str(path.relative_to(paths.app_data_root()))
        except ValueError:
            return str(path)

    def _apply_stereo_data(self, data: dict) -> None:
        if data.get("rmse_left") is not None:
            self._rmse_left = float(data["rmse_left"])
            self.rmseLeftChanged.emit()
        if data.get("rmse_right") is not None:
            self._rmse_right = float(data["rmse_right"])
            self.rmseRightChanged.emit()
        if data.get("rmse_stereo") is not None:
            self._rmse_stereo = float(data["rmse_stereo"])
            self.rmseStereoChanged.emit()
        if data.get("baseline_mm") is not None:
            self._baseline = float(data["baseline_mm"])
            self.baselineMmChanged.emit()
        r = data.get("R")
        t = data.get("T")
        if r is not None and t is not None and data.get("baseline_mm") is None:
            t_vec = np.asarray(t).reshape(-1)
            self._baseline = float(np.linalg.norm(t_vec))
            self._rotation, self._rotation_detail = _rotation_angles(r)
            self.baselineMmChanged.emit()
            self.rotationDegChanged.emit()
        for key, attr, sig in (
            ("mtx1", "_focal_l", self.focalLeftPxChanged),
            ("mtx2", "_focal_r", self.focalRightPxChanged),
        ):
            mtx = data.get(key)
            if mtx is None:
                continue
            m = np.asarray(mtx)
            focal = float((float(m[0, 0]) + float(m[1, 1])) / 2.0)
            if getattr(self, attr) != focal:
                setattr(self, attr, focal)
                sig.emit()
        self._update_overall_quality()

    @staticmethod
    def _stage_from_progress(progress: int) -> int:
        if progress < 10:
            return 0
        if progress < 55:
            return 1
        if progress < 68:
            return 2
        if progress < 82:
            return 3
        if progress < 93:
            return 4
        return 5

    @staticmethod
    def _stage_from_phase(phase: str, progress: int) -> int:
        p = phase.lower()
        if "step 1" in p or "etape 1" in p or "sync" in p:
            return 0
        if "step 2" in p or "etape 2" in p or "scan" in p:
            return 1
        if "intrinsic" in p or "focal" in p or "calibratecamera" in p:
            if "droite" in p or "right" in p or " d" in p:
                return 3
            return 2
        if "stereo" in p or "step 4" in p:
            return 4
        if "saving" in p or "step 5" in p or "step 6" in p or "verify" in p:
            return 5
        return CalibrationController._stage_from_progress(progress)

    @Slot()
    def exportCalibrationPackage(self):
        path, _ = QFileDialog.getSaveFileName(
            None,
            "Exporter la calibration",
            "AquaMeasure_calib.zip",
            "Archive ZIP (*.zip);;Tous (*.*)",
        )
        if not path:
            return
        from src.util import calib_package_io

        err = calib_package_io.export_calibration_package(path, self._package_origin())
        if err:
            self._warn("L'export de la calibration a échoué.", NOTICE_ERROR, str(err))
        else:
            self._logs.append(f"Calibration exportee : {path}")
            self._notify(NOTICE_SUCCESS, f"Calibration exportée : {path}")

    @Slot()
    def importCalibrationPackage(self):
        # Même dossier de départ que les vidéos (l'archive voyage avec
        # elles) ; son dossier n'est pas retenu comme dossier de vidéos.
        path, _ = QFileDialog.getOpenFileName(
            None,
            "Importer une configuration",
            self._video_start_folder(),
            "Archive ZIP (*.zip);;Tous (*.*)",
        )
        if not path:
            return
        self.importCalibrationFile(path)

    @Slot(str, result=bool)
    def importCalibrationFile(self, path: str) -> bool:
        """Importe la calibration d'une archive `.zip`, après aperçu et confirmation.

        Seuls les fichiers de calibration sont repris (matrices, distorsions,
        R, T, F, RMSE, manifeste) : jamais les vidéos ni la synchro de la
        sortie d'origine (`calib_package_io`). Rend True si l'import est fait
        ou attend la confirmation.
        """
        from src.util import calib_package_io

        if not path or not self._calibration_context_ok():
            return False
        preview = calib_package_io.read_package_preview(path)
        if preview.get("error"):
            self._logs.append(f"[!] Import calibration : {preview['error']}")
            self._notify(NOTICE_ERROR, "Archive de calibration illisible : rien n'a été importé.",
                         str(preview["error"]))
            return False
        if callable(self._confirm_import) and self._confirm_import(
            preview, lambda: self._apply_import(path)
        ):
            return True
        return self._apply_import(path)

    def _apply_import(self, path: str) -> bool:
        from src.util import calib_package_io

        if self._service.is_running():
            self._warn("Calibration déjà en cours.")
            return False
        err = calib_package_io.import_calibration_package(path)
        if err:
            self._logs.append(f"[!] Import calibration : {err}")
            # L'archive est vérifiée et copiée à part avant de remplacer quoi
            # que ce soit (`calib_package_io`) : la calibration d'avant reste.
            self._notify(NOTICE_ERROR, "L'import de la calibration a échoué : "
                         "la calibration précédente est conservée.", err)
            return False
        self._refresh_saved_state()
        self._logs.append(f"Calibration importee depuis {path}")
        self.calibrationImported.emit()
        return True

    @Slot()
    def saveCalibrationBackup(self):
        path, _ = QFileDialog.getSaveFileName(
            None,
            "Enregistrer la calibration",
            "AquaMeasure_calib_backup.zip",
            "Archive ZIP (*.zip);;Tous (*.*)",
        )
        if not path:
            return
        from src.util import calib_package_io

        err = calib_package_io.export_calibration_package(path, self._package_origin())
        if err:
            self._warn("La sauvegarde de la calibration a échoué.", NOTICE_ERROR, str(err))
        else:
            self._logs.append(f"Calibration sauvegardee : {path}")
            self._notify(NOTICE_SUCCESS, f"Calibration sauvegardée : {path}")

    @Slot(float, float, int)
    def exportCharucoBoardPng(self, page_w_mm: float, page_h_mm: float, dpi: int):
        folder = QFileDialog.getExistingDirectory(
            None,
            "Choisir le dossier de téléchargement",
        )
        if not folder:
            return
        s = self._settings
        try:
            from charuco_board_export import write_charuco_board_png

            path, dict_used = write_charuco_board_png(
                folder,
                cols=s.charucoSquaresX,
                rows=s.charucoSquaresY,
                square_mm=s.charucoSquareLengthMm,
                marker_mm=s.charucoMarkerLengthMm,
                page_w_mm=page_w_mm,
                page_h_mm=page_h_mm,
                dpi=dpi,
                dict_name=s.charucoDictName,
                auto_dict=True,
            )
            self._logs.append(f"Mire enregistrée : {path}")
            self._notify(NOTICE_SUCCESS, f"Mire enregistrée : {path}")
            if dict_used != s.charucoDictName:
                self._logs.append(
                    f"[!] Dictionnaire utilisé : {dict_used} "
                    f"(grille trop grande pour {s.charucoDictName} : mettez à jour la calibration)")
        except Exception as exc:
            # À l'écran, la cause en mots (R-ERREUR) ; le message brut au journal.
            self._logs.append(f"Export de la mire, détail technique : {exc}")
            self._warn("L'export de la mire a échoué.", NOTICE_ERROR, human_error_text(exc))

    @Slot(str, bool, float, int)
    def printCharucoBoard(self, page_format: str, landscape: bool, margin_mm: float, dpi: int):
        """Compatibilité - délégué vers export PNG si encore appelé."""
        _ = page_format, landscape, margin_mm
        w, h = 297.0, 420.0
        if page_format == "A4":
            w, h = (297.0, 210.0) if landscape else (210.0, 297.0)
        elif page_format == "A3":
            w, h = (420.0, 297.0) if landscape else (297.0, 420.0)
        elif page_format == "A2":
            w, h = (594.0, 420.0) if landscape else (420.0, 594.0)
        elif page_format == "Letter":
            w, h = (279.4, 215.9) if landscape else (215.9, 279.4)
        avail_w = max(1.0, w - 2 * margin_mm)
        avail_h = max(1.0, h - 2 * margin_mm)
        self.exportCharucoBoardPng(avail_w, avail_h, dpi)

    @Slot()
    def reloadSavedCalibration(self):
        self._refresh_saved_state()
        self._logs.append("Etat calibration recharge")

    @Slot(float, result=int)
    def rmseQualityTier(self, rmse_px: float) -> int:
        """Palier de l'échelle unique (`rmse_tier`), 0 sans mesure."""
        return max(0, rmse_tier(rmse_px))

    @Slot(float, result=str)
    def rmseQualityLabel(self, rmse_px: float) -> str:
        """Le mot de la qualité globale et de la légende (« Bonne »)."""
        return RMSE_TIER_LABELS[self.rmseQualityTier(rmse_px)]

    @Slot(float, result=str)
    def rmseText(self, rmse_px: float) -> str:
        """« 0,93 » : l'erreur de calibration, au même arrondi partout."""
        return decimal(rmse_px, RMSE_DIGITS)

    @Slot(float, result=str)
    def rmseQualityHint(self, rmse_px: float) -> str:
        return ""

    @Slot(float, result=str)
    def rmseQualityColor(self, rmse_px: float) -> str:
        return RMSE_TIER_COLORS[self.rmseQualityTier(rmse_px)]

    @Slot(float, result=str)
    def rmseQualityBg(self, rmse_px: float) -> str:
        return "#1a2030"
