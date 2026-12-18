from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Qt, Signal
from PySide6.QtGui import QImage

from src.backend import model_threads
from src.imaging.qimage_util import bgr_array_to_qimage
from src.util import paths
from src.util.human_errors import human_error

# ── Une calibration interrompue n'écrit rien ─────────────────────────────
# Le moteur écrit des étapes intermédiaires sur l'établi (mtx1/dist1 après la
# caméra gauche, mtx2/dist2 après la droite) avant R/T. Une calibration
# arrêtée pendant le calcul stéréo laissait de nouvelles intrinsèques avec
# l'ancienne stéréo, et ce mélange restait à la relance (banc en vraie
# fenêtre du 30/11/2026, fermeture pendant l'étape 4). Avant chaque calcul,
# les fichiers de calibration de l'établi sont copiés à part ; s'il ne va
# pas au bout, ils sont remis tels quels. Le repère survit à un arrêt brutal
# (coupure, sortie après le délai de fermeture) : le service suivant remet
# l'établi en place à son démarrage.
SNAPSHOT_DIR = ".calibration_precedente"
MARKER_FILE = ".calibration_en_cours.json"


def _calib_names() -> tuple[str, ...]:
    from src.controllers.session_context import CALIB_SET

    return tuple(CALIB_SET)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def _copy(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)


def begin_protected_run(base: Path | None = None) -> None:
    """Met de côté la calibration de l'établi avant un calcul."""
    base = Path(base or paths.camera_params_dir())
    base.mkdir(parents=True, exist_ok=True)
    recover_interrupted_run(base)
    snapshot = base / SNAPSHOT_DIR
    if snapshot.exists():
        _remove(snapshot)
    snapshot.mkdir()
    present = []
    for name in _calib_names():
        if (base / name).exists():
            _copy(base / name, snapshot / name)
            present.append(name)
    marker = base / MARKER_FILE
    tmp = marker.with_suffix(".tmp")
    tmp.write_text(json.dumps({"present": present}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, marker)  # repère posé seulement une fois la copie complète


def end_protected_run(complete: bool, base: Path | None = None) -> bool:
    """Calcul fini : garde ses fichiers s'il est allé au bout, sinon remet
    l'établi d'avant. Rend True quand l'établi a été remis."""
    base = Path(base or paths.camera_params_dir())
    marker = base / MARKER_FILE
    if not marker.is_file():
        return False
    if complete:
        marker.unlink()
        _remove(base / SNAPSHOT_DIR)
        return False
    return recover_interrupted_run(base)


def recover_interrupted_run(base: Path | None = None) -> bool:
    """Remet l'établi d'avant un calcul qui n'est pas allé au bout.

    Rejouable : le repère n'est retiré qu'une fois tout remis.
    """
    base = Path(base or paths.camera_params_dir())
    marker = base / MARKER_FILE
    if not marker.is_file():
        return False
    try:
        present = set(json.loads(marker.read_text(encoding="utf-8")).get("present") or [])
    except (OSError, ValueError):
        present = set()
    snapshot = base / SNAPSHOT_DIR
    for name in _calib_names():
        _remove(base / name)
        if name in present and (snapshot / name).exists():
            _copy(snapshot / name, base / name)
    marker.unlink()
    _remove(snapshot)
    return True


# ── Cause d'une calibration refusée, dite à l'écran ──────────────────────
# Retour terrain du 07/12/2026 (F4) : l'écran disait « Cause dans le journal »
# alors que le moteur l'avait écrite (« Calibration stéréo rejetée : RMSE
# 18.9 px »). Chaque message du moteur devient une phrase et un geste. Les
# seuils sont lus dans le message : jamais recopiés ici.
CAUSE_STOPPED = "arret"
CAUSE_VIEWS = "vues"
CAUSE_CAMERA = "camera"
CAUSE_FEW_PAIRS = "peu_d_images"
CAUSE_NO_BOARD = "mire_introuvable"
CAUSE_BOARD_FORMAT = "format_mire"
CAUSE_NO_OVERLAP = "plage_vide"
CAUSE_VIDEO = "video"
CAUSE_DISK = "disque"
CAUSE_UNKNOWN = "inconnue"

# Gestes proposés avec la cause (bouton du bandeau de la page Calibration).
ACTION_NONE = ""
ACTION_SYNC = "synchro"           # ouvrir la synchronisation de la mire
ACTION_APPLY_BOARD = "appliquer_mire"  # appliquer le format de mire détecté
ACTION_BOARD_SETTINGS = "reglages_mire"  # ouvrir les réglages de la mire

_NUM = r"([0-9]+(?:[.,][0-9]+)?(?:e[+-]?[0-9]+)?)"


def _fr(value: str, digits: int = 1) -> str:
    try:
        return f"{float(value.replace(',', '.')):.{digits}f}".replace(".", ",")
    except ValueError:
        return value


def explain_calibration_failure(error_text: str, *, cancelled: bool = False,
                                board_suggestion: str = "") -> dict:
    """Voir `_explain` ; une seconde cause possible suit la première.

    Relecture du 07/12/2026 : un format de mire proposé passait devant un
    refus dû à une synchro fausse. Un refus « les deux vues ne correspondent
    pas » ou « ne se recouvrent pas » vient d'abord de la synchro : il est dit
    en premier, le format de mire vu en second.
    """
    why = _explain(error_text, cancelled=cancelled, board_suggestion=board_suggestion)
    if board_suggestion and why["cause"] in (CAUSE_VIEWS, CAUSE_NO_OVERLAP):
        why["detail"] += (f" Autre cause possible : la vidéo montre une mire de {board_suggestion}"
                          " cases, les réglages en décrivent une autre.")
    return why


def _explain(error_text: str, *, cancelled: bool = False, board_suggestion: str = "") -> dict:
    """Cause d'une calibration sans résultat : titre, phrase, geste.

    `error_text` : premier message d'erreur du moteur (vide s'il n'en a pas
    envoyé) ; `board_suggestion` : format de mire vu dans la vidéo
    (« 7×5 »), quand il diffère des réglages.
    Rend {"cause", "title", "detail", "action", "action_label"}.
    """
    import re

    text = str(error_text or "").strip()
    first = text.splitlines()[0].strip() if text else ""

    def result(cause, title, detail, action=ACTION_NONE, label=""):
        return {"cause": cause, "title": title, "detail": detail,
                "action": action, "action_label": label}

    if cancelled:
        return result(CAUSE_STOPPED, "Calibration arrêtée", "Arrêtée avant la fin : rien n'est enregistré.")
    # Le format de mire passe d'abord seulement pour un refus lié à la mire
    # elle-même (mire non vue, objectif d'une caméra, trop peu de coins).
    board_error = (not first or "ChArUco" in first or "No valid stereo pairs" in first
                   or re.search(r"Calibration (gauche|droite) rejetée", first)
                   or "count >= 6" in text or "6 points" in text)
    if board_suggestion and board_error:
        return result(
            CAUSE_BOARD_FORMAT, "Format de mire différent",
            f"La vidéo montre une mire de {board_suggestion} cases, les réglages en décrivent une autre.",
            ACTION_APPLY_BOARD, f"Appliquer {board_suggestion}")
    m = re.search(r"stéréo rejetée : RMSE " + _NUM + r" px \(max " + _NUM, first)
    if m:
        return result(
            CAUSE_VIEWS, "Les deux vues ne correspondent pas",
            f"Erreur de {_fr(m.group(1))} px entre les deux caméras, au plus {_fr(m.group(2), 0)} px : "
            "le plus souvent, la synchronisation est fausse.",
            ACTION_SYNC, "Vérifier la synchronisation")
    m = re.search(r"alignement rectifié " + _NUM + r" px \(max " + _NUM, first)
    if m:
        return result(
            CAUSE_VIEWS, "Les deux vues ne correspondent pas",
            f"Écart vertical de {_fr(m.group(1))} px entre les deux images, au plus {_fr(m.group(2), 0)} px : "
            "le plus souvent, la synchronisation est fausse.",
            ACTION_SYNC, "Vérifier la synchronisation")
    m = re.search(r"Calibration (gauche|droite) rejetée : RMSE " + _NUM + r" px \(max " + _NUM, first)
    if m:
        try:
            too_big = float(m.group(2)) > float(m.group(3))
        except ValueError:
            too_big = True
        # Sous le seuil, c'est l'objectif calculé qui n'est pas plausible.
        what = (f"Erreur de {_fr(m.group(2))} px sur cette caméra, au plus {_fr(m.group(3), 0)} px"
                if too_big else "Déformation de l'objectif impossible pour cette caméra")
        return result(
            CAUSE_CAMERA, f"Mire mal vue par la caméra {m.group(1)}",
            f"{what} : vérifiez que le format de la mire décrit bien la planche filmée.",
            ACTION_BOARD_SETTINGS, "Régler la mire")
    m = re.search(r"Pas assez de paires stéréo \((\d+) < (\d+)\)", first)
    if m:
        return result(
            CAUSE_FEW_PAIRS, "Trop peu d'images de la mire",
            f"La mire est vue par les deux caméras à la fois sur {m.group(1)} images, il en faut "
            f"{m.group(2)} : élargissez le début et la fin autour de son passage.",
            ACTION_SYNC, "Revoir le début et la fin")
    if "ChArUco" in first or "No valid stereo pairs" in first:
        return result(
            CAUSE_NO_BOARD, "Mire non trouvée dans les vidéos",
            "Aucune image ne montre la mire entre le début et la fin choisis : "
            "placez-les autour de son passage, ou vérifiez le format de la mire.",
            ACTION_SYNC, "Revoir le début et la fin")
    if "Plage commune vide" in first or "hors limites" in first:
        return result(
            CAUSE_NO_OVERLAP, "Les deux vidéos ne se recouvrent pas",
            "Avec ce décalage et ce début et fin, aucun instant n'est filmé par les deux caméras.",
            ACTION_SYNC, "Vérifier la synchronisation")
    if "count >= 6" in text or "6 points" in text:
        return result(
            CAUSE_BOARD_FORMAT, "Format de mire à vérifier",
            "Trop peu de cases reconnues sur certaines images : vérifiez colonnes, lignes et tailles de la mire.",
            ACTION_BOARD_SETTINGS, "Régler la mire")
    if "Impossible d'ouvrir" in first or "Aucune image lisible" in first:
        return result(CAUSE_VIDEO, "Vidéo illisible",
                      "Une des deux vidéos de la mire ne s'ouvre pas : vérifiez qu'elle est toujours sur le disque.")
    if "copie de la calibration actuelle impossible" in first:
        return result(CAUSE_DISK, "Calibration non lancée",
                      "La calibration actuelle n'a pas pu être mise de côté : vérifiez la place sur le disque.")
    # Tout le reste passe par le traducteur commun (R-ERREUR) : jamais le
    # message brut d'OpenCV ou de Python à l'écran, il reste au journal.
    cause, remedy = human_error(text)
    return result(CAUSE_UNKNOWN, cause, remedy)


# Emplacements d'image de l'aperçu, par côté dit par le moteur
# (`aquameasure.PREVIEW_LEFT`, `PREVIEW_RIGHT`).
PREVIEW_SLOT_LEFT = "calib_left"
PREVIEW_SLOT_RIGHT = "calib_right"
PREVIEW_SLOTS = {"left": PREVIEW_SLOT_LEFT, "right": PREVIEW_SLOT_RIGHT}


class _CallbackSignal:
    """Pont emit() PyQt6 → callback Python (PySide6)."""

    def __init__(self, callback):
        self._callback = callback

    def emit(self, *args):
        self._callback(*args)

    def connect(self, _slot):
        return None


@dataclass
class CalibJobParams:
    left_video: str
    right_video: str
    squares_x: int
    squares_y: int
    square_length_mm: float
    marker_length_mm: float
    aruco_dict_name: str
    max_intrinsic_views: int
    max_stereo_pairs: int
    scan_stride: int
    dense_window: int
    dense_stride: int = 1
    calib_camera_scale: float = 1.0
    # Écartement des caméras réglé au lancement (mm) : gravé avec le résultat.
    nominal_baseline_mm: float = 0.0


class CalibWorker(QThread):
    logLine = Signal(str)
    progress = Signal(int)
    phaseChanged = Signal(str)
    liveStatus = Signal(str)
    opencvBusy = Signal(bool)
    scanCountsUpdated = Signal(int, int, int)
    # Image gauche en cours d'analyse, dernière image gauche de la fenêtre.
    scanPosition = Signal(int, int)
    stereoReady = Signal(object)
    verifyReady = Signal(object)
    previewImageReady = Signal(str, QImage)
    suggestConfig = Signal(int, int)
    finished_ok = Signal()
    error = Signal(str)

    def __init__(self, params: CalibJobParams, parent=None):
        super().__init__(parent)
        self._params = params
        self._cancelled = False
        self._worker = None
        # Vrai quand le moteur a tout écrit (son dernier signal, verify_ready).
        self._complete = False
        self.restored = False

    def cancel(self):
        self._cancelled = True
        if self._worker is not None:
            self._worker._cancelled = True

    def _wire_worker(self, worker) -> None:
        worker.log = _CallbackSignal(self.logLine.emit)
        worker.progress = _CallbackSignal(self.progress.emit)
        worker.error = _CallbackSignal(self._on_worker_error)
        worker.phase = _CallbackSignal(self.phaseChanged.emit)
        worker.live_status = _CallbackSignal(self.liveStatus.emit)
        worker.opencv_busy = _CallbackSignal(self.opencvBusy.emit)
        worker.scan_counts = _CallbackSignal(
            lambda left, right, pairs: self.scanCountsUpdated.emit(
                int(left), int(right), int(pairs)
            )
        )
        worker.stereo_ready = _CallbackSignal(self.stereoReady.emit)
        worker.verify_ready = _CallbackSignal(self._on_verify_ready)
        worker.suggest_config = _CallbackSignal(
            lambda sx, sy: self.suggestConfig.emit(int(sx), int(sy))
        )
        worker.finished = _CallbackSignal(self._on_worker_finished)
        worker.frame_preview = _CallbackSignal(self._on_frame_preview)
        worker.scan_position = _CallbackSignal(
            lambda frame, last: self.scanPosition.emit(int(frame), int(last)))
        self._worker = worker

    def _on_verify_ready(self, payload) -> None:
        # Émis après la dernière écriture du moteur : la calibration est
        # complète et cohérente, même si l'arrêt a été demandé pendant le
        # calcul stéréo (qui ne s'interrompt pas). L'écran la montre comme
        # terminée et la session la range : on la garde.
        self._complete = True
        self.verifyReady.emit(payload)

    def _on_worker_error(self, text: str) -> None:
        self.logLine.emit(text)
        self.error.emit(text)

    def _on_worker_finished(self) -> None:
        # Le signal de fin part une seule fois, de `run`, après la remise en
        # place de l'établi : l'écran et la session (qui remet sa calibration
        # rangée) ne doivent pas toucher ces fichiers pendant qu'on les remet.
        pass

    def _on_frame_preview(self, payload) -> None:
        try:
            # Le moteur dit le côté (`PREVIEW_LEFT` / `PREVIEW_RIGHT`) : il
            # n'est plus deviné dans le libellé (« Probe frame » partait à droite).
            frame_bgr, _label, side = payload
            qimg = bgr_array_to_qimage(frame_bgr)
            if qimg.isNull():
                return
            self.previewImageReady.emit(PREVIEW_SLOTS[side], qimg)
        except Exception as exc:  # noqa: BLE001
            self.logLine.emit(f"[!] Apercu calibration : {exc}")

    def run(self) -> None:
        try:
            # Copie de la calibration actuelle ici, hors du fil de l'interface
            # (les images de contrôle `verify/` pèsent jusqu'à des centaines de Mo).
            begin_protected_run()
        except OSError as exc:
            self.error.emit(
                f"[!] Calibration non lancée : copie de la calibration actuelle impossible ({exc})")
            self.finished_ok.emit()
            return
        try:
            self._run_engine()
        finally:
            # Avant le signal de fin : l'écran relit un établi déjà remis.
            try:
                self.restored = end_protected_run(self._complete)
            except OSError as exc:
                self.logLine.emit(f"[!] Calibration précédente non remise : {exc}")
            if self.restored:
                self.logLine.emit(
                    "Calibration interrompue : rien n'est enregistré, "
                    "la calibration précédente reste en place."
                )
            self.finished_ok.emit()

    def _run_engine(self) -> None:
        root = str(paths.app_root())
        if root not in sys.path:
            sys.path.insert(0, root)
        try:
            import cv2 as cv
            from aquameasure import CHARUCO_DICT_MAP, CalibrationWorkerFast

            paths.bind_engine_root()
        except ImportError as exc:
            self.error.emit(f"Import aquameasure : {exc}")
            return

        p = self._params
        dict_id = CHARUCO_DICT_MAP.get(p.aruco_dict_name, cv.aruco.DICT_5X5_100)

        worker = CalibrationWorkerFast.__new__(CalibrationWorkerFast)
        worker.scan_stride_idle = p.scan_stride
        worker.dense_window = p.dense_window
        worker.dense_stride = p.dense_stride

        worker._cancelled = False
        worker.left_video = p.left_video
        worker.right_video = p.right_video
        worker.squares_x = p.squares_x
        worker.squares_y = p.squares_y
        worker.square_length_mm = p.square_length_mm
        worker.marker_length_mm = p.marker_length_mm
        worker.aruco_dict_id = dict_id
        worker.max_intrinsic_views = p.max_intrinsic_views
        worker.max_stereo_pairs = p.max_stereo_pairs
        worker.calib_camera_scale = p.calib_camera_scale
        worker.nominal_baseline_mm = float(p.nominal_baseline_mm)

        self._wire_worker(worker)
        self.logLine.emit(
            f"  Scan : saut sans mire={p.scan_stride}, "
            f"rafale={p.dense_window} pas, pas rafale={p.dense_stride}"
        )
        self.logLine.emit(
            f"  Precisions : {p.max_intrinsic_views} vues/cam, "
            f"{p.max_stereo_pairs} paires stereo"
        )
        self.logLine.emit(
            f"Démarrage calibration - {p.max_intrinsic_views} vues/cam, "
            f"{p.max_stereo_pairs} paires"
        )
        try:
            worker.run()
        except Exception as exc:  # noqa: BLE001
            import traceback

            tb = traceback.format_exc()
            self.logLine.emit(f"[ERREUR]\n{tb}")
            self.error.emit(f"{exc}\n\n{tb}")


class CalibService(QObject):
    logLine = Signal(str)
    progress = Signal(int)
    phaseChanged = Signal(str)
    liveStatus = Signal(str)
    opencvBusy = Signal(bool)
    scanCountsUpdated = Signal(int, int, int)
    scanPosition = Signal(int, int)
    stereoReady = Signal(object)
    verifyReady = Signal(object)
    previewImageReady = Signal(str, QImage)
    suggestConfig = Signal(int, int)
    finished = Signal()
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: CalibWorker | None = None
        # Calibration coupée à la fermeture précédente (délai dépassé,
        # coupure) : l'établi retrouve la calibration d'avant.
        try:
            self.recovered_at_start = recover_interrupted_run()
        except OSError as exc:
            self.recovered_at_start = False
            print(f"[!] Calibration interrompue non réparée : {exc}", file=sys.stderr, flush=True)

    def is_running(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def run_calibration(self, params: CalibJobParams) -> None:
        if self.is_running():
            self.error.emit("[!] Calibration deja en cours")
            return
        paths.ensure_camera_params_dir()
        paths.cam_param("videos.txt").write_text(
            f"{params.left_video}\n{params.right_video}\n", encoding="utf-8"
        )
        # Sans parent Qt, inscrit au registre : jamais détruit en marche, arrêté
        # et attendu (borné) à la fermeture.
        self._worker = CalibWorker(params)
        model_threads.keep(self._worker, stop=self._worker.cancel, label="la calibration")
        w = self._worker
        w.logLine.connect(self.logLine, Qt.ConnectionType.QueuedConnection)
        w.progress.connect(self.progress, Qt.ConnectionType.QueuedConnection)
        w.phaseChanged.connect(self.phaseChanged, Qt.ConnectionType.QueuedConnection)
        w.liveStatus.connect(self.liveStatus, Qt.ConnectionType.QueuedConnection)
        w.opencvBusy.connect(self.opencvBusy, Qt.ConnectionType.QueuedConnection)
        w.scanCountsUpdated.connect(self.scanCountsUpdated, Qt.ConnectionType.QueuedConnection)
        w.scanPosition.connect(self.scanPosition, Qt.ConnectionType.QueuedConnection)
        w.stereoReady.connect(self.stereoReady, Qt.ConnectionType.QueuedConnection)
        w.verifyReady.connect(self.verifyReady, Qt.ConnectionType.QueuedConnection)
        w.previewImageReady.connect(self.previewImageReady, Qt.ConnectionType.QueuedConnection)
        w.suggestConfig.connect(self.suggestConfig, Qt.ConnectionType.QueuedConnection)
        w.error.connect(self.error, Qt.ConnectionType.QueuedConnection)
        w.finished_ok.connect(self.finished, Qt.ConnectionType.QueuedConnection)
        w.start()

    def cancel(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
