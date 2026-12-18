from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QObject, QThread, Qt, Signal
from PySide6.QtGui import QImage

from src.backend import model_threads
from src.backend.video_probe import probe_video
from src.imaging.qimage_util import bgr_array_to_qimage
from src.util import npy_io, paths


class _Interrupted(Exception):
    """Arrêt demandé (fermeture, « Annuler ») : rien n'est écrit."""


# Où le flash se cherche : autour du repère ; sinon au début et à la fin des
# vidéos (essai Madagascar du 17/12/2026 : flash à la fin d'une prise de 3 min).
SEARCH_PIN = "repère"
SEARCH_START = "début"
SEARCH_END = "fin"
SEARCH_TEXT = {
    SEARCH_PIN: "Recherche du flash autour du repère",
    SEARCH_START: "Recherche du flash au début des vidéos",
    SEARCH_END: "Recherche du flash à la fin des vidéos",
}


def search_windows(left_center_s: float, right_center_s: float, window_s: float,
                   left_duration_s: float, right_duration_s: float) -> list[tuple[str, float, float]]:
    """Fenêtres de recherche, dans l'ordre : (où, centre gauche, centre droite).

    Le début et la fin ne s'ajoutent que s'ils ne sont pas déjà lus autour du
    repère ; la fin demande la durée des deux vidéos.
    """
    out = [(SEARCH_PIN, float(left_center_s), float(right_center_s))]
    if max(left_center_s, right_center_s) > window_s:
        out.append((SEARCH_START, float(window_s), float(window_s)))
    if left_duration_s > 0 and right_duration_s > 0 and (
            left_center_s + window_s < left_duration_s
            or right_center_s + window_s < right_duration_s):
        out.append((SEARCH_END, max(0.0, left_duration_s - window_s),
                    max(0.0, right_duration_s - window_s)))
    return out


class SyncWorker(QThread):
    logLine = Signal(str)
    progress = Signal(int)
    # Ce qui se lit (« Recherche du flash à la fin des vidéos, caméra droite »).
    stage = Signal(str)
    finished_ok = Signal()
    error = Signal(str)
    syncResult = Signal(int, int, int)
    # Verdict de la détection (dict de `assess_flash_sync`) : émis à chaque
    # détection, avant `syncResult` qui ne part que pour un flash sûr.
    flashVerdict = Signal(object)
    previewImageReady = Signal(str, QImage)

    def __init__(
        self,
        left_video: str,
        right_video: str,
        left_center_s: float,
        right_center_s: float,
        window_s: float,
        left_roi=None,
        right_roi=None,
        parent=None,
    ):
        super().__init__(parent)
        self._left = left_video
        self._right = right_video
        self._lc = left_center_s
        self._rc = right_center_s
        self._window = window_s
        self._left_roi = left_roi
        self._right_roi = right_roi

    def _progress(self, value) -> None:
        # Appelé à chaque image lue : la fermeture arrête la lecture ici,
        # avant que `sync_frames.npy` soit écrit.
        if self.isInterruptionRequested():
            raise _Interrupted()
        self.progress.emit(value)

    def run(self):
        self.progress.emit(1)
        root = str(paths.app_root())
        if root not in sys.path:
            sys.path.insert(0, root)
        try:
            from aquameasure import _draw_brightness_curves, detect_flash_frame

            paths.bind_engine_root()
        except ImportError as exc:
            self.error.emit(f"Import aquameasure : {exc}")
            self.finished_ok.emit()
            return

        try:
            windows = search_windows(
                self._lc, self._rc, self._window,
                _video_duration_s(self._left), _video_duration_s(self._right))
            verdict, idx_l, idx_r = None, None, None
            searched = []
            for where, lc, rc in windows:
                try:
                    found = self._search(detect_flash_frame, where, lc, rc)
                except _Interrupted:
                    raise
                except Exception as exc:  # noqa: BLE001
                    if verdict is None:
                        raise  # autour du repère : l'erreur se dit
                    self.logLine.emit(f"[!] {SEARCH_TEXT[where]} : {exc}")
                    continue
                searched.append(where)
                # Un flash sûr l'emporte ; à défaut, le premier doute trouvé.
                if (verdict is None or found[0].get("is_sure")
                        or (verdict.get("is_missing") and not found[0].get("is_missing"))):
                    verdict, idx_l, idx_r = found
                # Quelque chose autour du repère, ou un flash sûr ailleurs : fini.
                if not verdict.get("is_missing") and (where == SEARCH_PIN or verdict.get("is_sure")):
                    break
            b_l, b_r = verdict.pop("curves")
            verdict["searched"] = searched
            # Le verdict dit si une zone encadrée a servi (point 8 du 07/12/2026).
            verdict["roi_sides"] = roi_sides(self._left_roi, self._right_roi)
            sure = bool(verdict.get("is_sure"))
            if sure:
                lf, rf = int(verdict["left_frame"]), int(verdict["right_frame"])
                paths.ensure_camera_params_dir()
                npy_io.save_int1d(str(paths.cam_param("sync_frames.npy")), [lf, rf])
            try:
                curves = _draw_brightness_curves(
                    idx_l, b_l, idx_r, b_r, verdict.get("left_frame"), verdict.get("right_frame")
                )
                if curves is not None:
                    qimg = bgr_array_to_qimage(curves)
                    if not qimg.isNull():
                        self.previewImageReady.emit("sync_curves", qimg)
                    if sure:
                        out = paths.cam_param("sync_curves.png")
                        paths.ensure_camera_params_dir()
                        cv2.imwrite(str(out), curves)
            except Exception as exc:
                self.logLine.emit(f"[!] Courbes de luminosité : {exc}")
            self.progress.emit(100)
            self.flashVerdict.emit(dict(verdict))
            self.logLine.emit(verdict_log_line(verdict))
            if sure:
                self.syncResult.emit(lf, rf, rf - lf)
            self.finished_ok.emit()
        except _Interrupted:
            self.logLine.emit("Synchronisation arrêtée : rien n'est enregistré.")
            self.finished_ok.emit()
        except Exception as exc:  # noqa: BLE001
            self.error.emit(f"[!] Synchronisation : {exc}")
            self.finished_ok.emit()

    def _search(self, detect, where: str, left_center_s: float, right_center_s: float):
        """Lit les deux vidéos autour de ces instants et juge : (verdict, images G, images D)."""
        read = []
        for side, path, center, roi, start in (
            (SIDE_LEFT, self._left, left_center_s, self._left_roi, 0),
            (SIDE_RIGHT, self._right, right_center_s, self._right_roi, 50),
        ):
            self.stage.emit(f"{SEARCH_TEXT[where]}, caméra {side}")
            self.logLine.emit(f"{SEARCH_TEXT[where]}, caméra {side}…")
            # Sans cadre, la luminosité est aussi lue par zones (lampe petite).
            _, idx, b, *zones = detect(
                path,
                search_center_s=center,
                window_s=self._window,
                roi=roi,
                log_fn=self.logLine.emit,
                progress_fn=self._progress,
                progress_start=start,
                progress_end=start + 50,
                zones=True,
            )
            read.append((idx, b, zones[0] if zones else None))
        if self.isInterruptionRequested():
            raise _Interrupted()
        # Le plus fort front montant existe toujours, même sans flash
        # (copies du 07/12/2026 : « −18 images » sur du bruit). Seul un
        # flash sûr s'enregistre ; un doute attend le regard de la personne.
        # Importé après la lecture : un arrêt pendant la lecture n'en a pas besoin.
        from aquameasure import assess_flash_sync

        (idx_l, b_l, zones_l), (idx_r, b_r, zones_r) = read
        verdict = assess_flash_sync(
            idx_l, b_l, idx_r, b_r, _video_fps(self._left), _video_fps(self._right),
            zones_l, zones_r,
        )
        return verdict, idx_l, idx_r


def _video_duration_s(path: str) -> float:
    """Durée de la vidéo en secondes, 0 si elle ne s'ouvre pas."""
    meta = probe_video(path)
    return meta.frame_count / meta.fps if meta.valid and meta.fps > 0 else 0.0


def _video_fps(path: str) -> float:
    cap = cv2.VideoCapture(path)
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    finally:
        cap.release()
    return fps if fps > 0 else 30.0


SIDE_LEFT = "gauche"
SIDE_RIGHT = "droite"


def roi_sides(left_roi, right_roi) -> list[str]:
    """Vues dont la luminosité n'a été mesurée que dans une zone encadrée."""
    return [side for side, roi in ((SIDE_LEFT, left_roi), (SIDE_RIGHT, right_roi)) if roi]


def roi_where(verdict: dict) -> str:
    """« dans la zone encadrée » quand une zone a servi, sinon rien.

    Une seule vue encadrée : on le dit (l'autre vue a été lue en entier)."""
    sides = list((verdict or {}).get("roi_sides") or [])
    if not sides:
        return ""
    if len(sides) == 1:
        return f" dans la zone encadrée (vue {sides[0]} seulement)"
    return " dans la zone encadrée"


def verdict_log_line(verdict: dict) -> str:
    """Ligne du journal pour un verdict de détection, en mots simples."""
    where = roi_where(verdict)
    if verdict.get("is_missing"):
        sides = " et ".join(verdict.get("missing") or []) or "gauche et droite"
        return f"Flash non trouvé{where} (vidéo {sides}) : rien n'est enregistré."
    from src.util.wording import offset_label

    lf, rf, off = verdict.get("left_frame"), verdict.get("right_frame"), verdict.get("offset")
    if verdict.get("is_sure"):
        return (f"Flash trouvé{where} : gauche image {lf}, droite image {rf}, "
                f"décalage {offset_label(off)}.")
    why = " ; ".join(verdict.get("reasons") or [])
    return (f"Flash à vérifier{where} : gauche image {lf}, droite image {rf}, "
            f"décalage {offset_label(off)} ({why}). Rien n'est enregistré avant validation.")


class SyncService(QObject):
    logLine = Signal(str)
    progress = Signal(int)
    stage = Signal(str)
    finished = Signal()
    error = Signal(str)
    syncResult = Signal(int, int, int)
    flashVerdict = Signal(object)
    previewImageReady = Signal(str, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: SyncWorker | None = None

    def save_videos_list(self, left: str, right: str) -> None:
        paths.ensure_camera_params_dir()
        p = paths.cam_param("videos.txt")
        p.write_text(f"{left}\n{right}\n", encoding="utf-8")

    def run_sync(
        self,
        left_video: str,
        right_video: str,
        left_center_s: float,
        right_center_s: float,
        window_s: float,
        left_roi=None,
        right_roi=None,
    ) -> None:
        if self._worker and self._worker.isRunning():
            self.error.emit("[!] Synchronisation déjà en cours")
            return
        self._worker = SyncWorker(
            left_video,
            right_video,
            left_center_s,
            right_center_s,
            window_s,
            left_roi=left_roi,
            right_roi=right_roi,
        )
        # Sans parent Qt, inscrit au registre : jamais détruit en marche,
        # interrompu à l'image suivante à la fermeture.
        model_threads.keep(self._worker, label="la synchronisation")
        self._worker.logLine.connect(self.logLine, Qt.ConnectionType.QueuedConnection)
        self._worker.progress.connect(self.progress, Qt.ConnectionType.QueuedConnection)
        self._worker.stage.connect(self.stage, Qt.ConnectionType.QueuedConnection)
        self._worker.error.connect(self.error, Qt.ConnectionType.QueuedConnection)
        self._worker.syncResult.connect(self.syncResult, Qt.ConnectionType.QueuedConnection)
        self._worker.flashVerdict.connect(self.flashVerdict, Qt.ConnectionType.QueuedConnection)
        self._worker.previewImageReady.connect(
            self.previewImageReady, Qt.ConnectionType.QueuedConnection
        )
        self._worker.finished_ok.connect(self.finished, Qt.ConnectionType.QueuedConnection)
        self._worker.start()

    def cancel(self) -> None:
        """« Annuler » : la lecture s'arrête à l'image suivante, rien n'est écrit."""
        if self._worker and self._worker.isRunning():
            self._worker.requestInterruption()

    def save_trim(
        self,
        left_in: int,
        left_out: int,
        right_in: int,
        right_out: int,
    ) -> None:
        paths.ensure_camera_params_dir()
        npy_io.save_int1d(
            str(paths.cam_param("trim_frames.npy")),
            [left_in, left_out, right_in, right_out],
        )
        self.logLine.emit("Début et fin enregistrés")
