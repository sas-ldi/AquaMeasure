from __future__ import annotations

import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QObject, QPointF, Signal, Slot

from src.backend.frame_reader import SequentialFrameReader
from src.imaging.qimage_util import bgr_array_to_qimage
from src.util import npy_io, paths

# Une frame 1080p brute pèse ~6 Mo : ce budget couvre une soixantaine de frames
# par vidéo, soit deux bonnes secondes d'aller-retour sans re-décodage.
_READER_BUDGET_MB = 384

# Paires rectifiées de MESURE (détection, projection droite) : demandées à
# l'image près, rarement en rafale. On en garde peu.
_RECT_CACHE_FRAMES = 12

# Paires d'AFFICHAGE (tout le champ), déjà converties pour l'écran : ce sont
# elles que le défilement réclame. 48 paires 1080p tiennent dans le budget ;
# en 4K le budget, lui, borne le nombre.
_DISPLAY_CACHE_FRAMES = 48
_DISPLAY_CACHE_BUDGET_MB = 600

# Attente bornée de la fermeture des lecteurs quittés (fin d'application, tests).
_CLOSE_WAIT_S = 5.0

# Détail technique d'une vidéo qu'OpenCV n'ouvre pas : le traducteur d'erreurs
# (`human_errors`) en fait « Vidéo illisible ».
OPEN_FAILED = "cannot open video"

# Paramètres d'une vue sans calibration : l'affichage EST la mesure.
IDENTITY_AFFINE = (1.0, 1.0, 0.0, 0.0)

# ── Contrôles d'une mesure (recette du 29/11/2026) ─────────────────────────
# La règle vit dans `src.annodb.measurement_doubt` (sans Qt) : le bilan de
# session la lit aussi. Les noms restent importables d'ici.
from src.util import storage_config as _fish_vision_path  # noqa: E402,F401  (rend src.annodb importable)
from src.annodb.measurement_doubt import (  # noqa: E402,F401
    EPIPOLAR_MIN_TOLERANCE_PX,
    EPIPOLAR_CALIBRATION_FACTOR,
    PLAUSIBLE_LENGTH_MM,
    CHECK_EPIPOLAR,
    CHECK_LENGTH,
    CHECK_CALIBRATION,
    MEASURE_CHECK_VERSION,
    LENGTH_MATCH_MM,
    epipolar_tolerance_px,
    _mm_text,
    _epipolar_reason,
    _length_reason,
    check_measurement,
    _trace_matches,
    stored_measurement_doubt,
    confirmed_stored_check,
)


def _alive(thread) -> bool:
    """Fil encore en vol (un fil de test exécuté sur-le-champ ne l'est jamais)."""
    return bool(getattr(thread, "is_alive", lambda: False)())


def display_frame_rects(cache: dict, size: tuple[int, int]):
    """Cadres des deux vues, en pixels de MESURE : (x, y, largeur, hauteur).

    L'image « tout le champ » a les dimensions de la video mais le champ
    redresse n'en occupe qu'une partie (le reste est noir). Le cadre de
    chaque vue englobe ce champ, au format de la video (le lecteur brut,
    pose dessus en lecture, garde ses proportions) et avec la MEME echelle et
    la MEME bande verticale pour les deux cameras : les vues rectifiees
    restent alignees ligne a ligne, a l'ecran comme dans la mesure.
    """
    w, h = size
    boxes = []
    for affine_key, roi_key in (("disp_affine1", "disp_roi1"), ("disp_affine2", "disp_roi2")):
        ax, ay, bx, by = cache[affine_key]
        x0, y0, x1, y1 = cache[roi_key]
        boxes.append(((x0 - bx) / ax, (y0 - by) / ay, (x1 - bx) / ax, (y1 - by) / ay))
    top = min(b[1] for b in boxes)
    bottom = max(b[3] for b in boxes)
    width = max(max(b[2] - b[0] for b in boxes), (bottom - top) * w / float(h))
    height = width * h / float(w)
    yc = (top + bottom) / 2.0
    return tuple(
        ((b[0] + b[2]) / 2.0 - width / 2.0, yc - height / 2.0, width, height)
        for b in boxes
    )


# Redressement de la vidéo pendant la lecture (lot T5) : la carte graphique
# refait, par pixel, le calcul de `cv2.initUndistortRectifyMap`. Elle porte les
# huit premiers coefficients du modèle de distorsion d'OpenCV (k1 k2 p1 p2 k3
# k4 k5 k6) ; une calibration qui en utilise d'autres garde l'ancienne lecture.
WARP_DIST_COEFFS = 8
# Largeur, hauteur ; fx, fy, cx, cy ; les coefficients ; l'inverse de
# (P d'affichage × rotation de rectification), ligne par ligne ; la matrice
# des couleurs, ligne par ligne.
WARP_LENGTH = 2 + 4 + WARP_DIST_COEFFS + 9 + 9

# Teinte : l'image d'arrêt (OpenCV) convertit la vidéo en RVB avec les
# coefficients BT.601, le lecteur natif avec ceux de BT.709 dès que la vidéo
# est en haute définition. La même image sortait plus bleue en lecture qu'en
# pause (retour du 17/12/2026, prise 1920 × 1440 : écart moyen de 9 niveaux
# sur 255, ramené à 6 par cette matrice, le reste étant du grain). La lecture
# reprend donc les couleurs de l'image d'arrêt, celles que voient aussi la
# détection et les exports.
LUMA_BT601 = (0.299, 0.114)   # (Kr, Kb)
LUMA_BT709 = (0.2126, 0.0722)
NATIVE_BT709_MIN_HEIGHT = 720
IDENTITY_COLOR = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


def _rgb_to_ycc(kr: float, kb: float) -> np.ndarray:
    kg = 1.0 - kr - kb
    return np.array([
        [kr, kg, kb],
        [-kr / (2 * (1 - kb)), -kg / (2 * (1 - kb)), 0.5],
        [0.5, -kg / (2 * (1 - kr)), -kb / (2 * (1 - kr))],
    ])


def playback_color(height: int) -> tuple[float, ...]:
    """Matrice RVB (ligne par ligne) qui donne à la vidéo du lecteur natif les
    couleurs de l'image d'arrêt ; l'identité sous la haute définition."""
    if int(height) < NATIVE_BT709_MIN_HEIGHT:
        return IDENTITY_COLOR
    matrix = np.linalg.inv(_rgb_to_ycc(*LUMA_BT601)) @ _rgb_to_ycc(*LUMA_BT709)
    return tuple(float(v) for v in matrix.ravel())


def playback_warp(mtx, dist, r_rect, p_display, size,
                  color=IDENTITY_COLOR) -> tuple[float, ...] | None:
    """Paramètres du redressement à la volée d'une caméra, ou None.

    Pour un pixel (u, v) de l'image d'arrêt « tout le champ », ils donnent le
    pixel de la vidéo brute que `cv2.remap` y aurait posé : la lecture montre
    alors exactement le cadrage de la pause (retour terrain du 17/12/2026,
    « pause : ça zoome et dézoome »). None quand le modèle de la calibration
    sort de ce que le calcul sait refaire.
    """
    k = np.asarray(mtx, dtype=np.float64)
    d = np.asarray(dist, dtype=np.float64).ravel()
    if k.shape != (3, 3) or abs(k[0, 1]) > 1e-9 or np.any(d[WARP_DIST_COEFFS:] != 0):
        return None
    coeffs = np.zeros(WARP_DIST_COEFFS, dtype=np.float64)
    coeffs[:min(WARP_DIST_COEFFS, d.size)] = d[:WARP_DIST_COEFFS]
    try:
        inverse = np.linalg.inv(
            np.asarray(p_display, dtype=np.float64)[:3, :3]
            @ np.asarray(r_rect, dtype=np.float64))
    except np.linalg.LinAlgError:
        return None
    w, h = size
    values = (float(w), float(h), k[0, 0], k[1, 1], k[0, 2], k[1, 2],
              *coeffs, *inverse.ravel(), *color)
    if not all(np.isfinite(v) for v in values):
        return None
    return tuple(float(v) for v in values)


def warp_raw_pixel(warp, u, v):
    """Pixel brut montré au pixel d'affichage (u, v) : le calcul du shader
    `rectify.frag`, en clair (tests, et référence de ce que fait l'écran)."""
    w = np.asarray(warp, dtype=np.float64)
    fx, fy, cx, cy = w[2:6]
    k1, k2, p1, p2, k3, k4, k5, k6 = w[6:6 + WARP_DIST_COEFFS]
    inv = w[6 + WARP_DIST_COEFFS:6 + WARP_DIST_COEFFS + 9].reshape(3, 3)
    u = np.asarray(u, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    rx = inv[0, 0] * u + inv[0, 1] * v + inv[0, 2]
    ry = inv[1, 0] * u + inv[1, 1] * v + inv[1, 2]
    rz = inv[2, 0] * u + inv[2, 1] * v + inv[2, 2]
    x, y = rx / rz, ry / rz
    r2 = x * x + y * y
    radial = ((1 + k1 * r2 + k2 * r2 ** 2 + k3 * r2 ** 3)
              / (1 + k4 * r2 + k5 * r2 ** 2 + k6 * r2 ** 3))
    xd = x * radial + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
    yd = y * radial + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
    return fx * xd + cx, fy * yd + cy


def _inner_valid_rect(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    """(x0, y0, x1, y1) inscrit dans les pixels vrais de ``mask``.

    On part du rectangle englobant et on retire, une ligne ou une colonne a
    la fois, le bord qui porte le plus de pixels faux, jusqu'a ce que les
    quatre bords soient entierement vrais. Le champ redresse est convexe a
    peu de chose pres : ce rongement suffit et reste rapide.
    """
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if rows.size == 0 or cols.size == 0:
        return None
    y0, y1 = int(rows[0]), int(rows[-1])
    x0, x1 = int(cols[0]), int(cols[-1])
    while x0 < x1 and y0 < y1:
        bad = (
            int((~mask[y0, x0:x1 + 1]).sum()) / (x1 - x0 + 1),
            int((~mask[y1, x0:x1 + 1]).sum()) / (x1 - x0 + 1),
            int((~mask[y0:y1 + 1, x0]).sum()) / (y1 - y0 + 1),
            int((~mask[y0:y1 + 1, x1]).sum()) / (y1 - y0 + 1),
        )
        worst = max(range(4), key=lambda i: bad[i])
        if bad[worst] <= 0.0:
            return x0, y0, x1 + 1, y1 + 1
        if worst == 0:
            y0 += 1
        elif worst == 1:
            y1 -= 1
        elif worst == 2:
            x0 += 1
        else:
            x1 -= 1
    return None


def display_home_rects(cache: dict, size: tuple[int, int], step: int = 4):
    """Cadrage d'arrivee des deux vues, en pixels de MESURE : (x, y, l, h).

    Le cadre des vues (``display_frame_rects``) englobe tout le champ
    redresse : ses coins sont noirs (rotation de la rectification, et bande
    verticale commune aux deux cameras). Le cadrage d'arrivee est le plus
    grand rectangle au format de la video ou les DEUX cameras ont des pixels
    filmes, exprime par rapport au centre du cadre de chaque vue : les deux
    vues l'atteignent avec le meme zoom et le meme deplacement, donc les
    vues liees restent alignees ligne a ligne. None si ce rectangle n'apporte
    rien (moins de 2 % de recadrage) ou devient trop petit (moins de 45 % de
    la largeur du cadre) : la vue garde alors tout le champ.
    """
    w, h = size
    frames = display_frame_rects(cache, size)
    rel = []
    for (affine_key, mx, my), frame in zip(
            (("disp_affine1", "disp_map1x", "disp_map1y"),
             ("disp_affine2", "disp_map2x", "disp_map2y")), frames):
        ax, ay, bx, by = cache[affine_key]
        map_x = np.asarray(cache[mx])[::step, ::step]
        map_y = np.asarray(cache[my])[::step, ::step]
        mask = (map_x >= 0) & (map_x <= w - 1) & (map_y >= 0) & (map_y <= h - 1)
        inner = _inner_valid_rect(mask)
        if inner is None:
            return None
        # Dernier echantillon vrai (bornes hautes exclusives) : jamais au-dela
        # de ce qui a ete verifie.
        u0, v0 = inner[0] * step, inner[1] * step
        u1, v1 = (inner[2] - 1) * step, (inner[3] - 1) * step
        cx = frame[0] + frame[2] / 2.0
        cy = frame[1] + frame[3] / 2.0
        rel.append(((u0 - bx) / ax - cx, (v0 - by) / ay - cy,
                    (u1 - bx) / ax - cx, (v1 - by) / ay - cy))
    x0 = max(r[0] for r in rel)
    y0 = max(r[1] for r in rel)
    x1 = min(r[2] for r in rel)
    y1 = min(r[3] for r in rel)
    if x1 <= x0 or y1 <= y0:
        return None
    ratio = w / float(h)
    cw = min(x1 - x0, (y1 - y0) * ratio)
    ch = cw / ratio
    fw = frames[0][2]
    if cw >= 0.98 * fw or cw < 0.45 * fw:
        return None
    rx = (x0 + x1) / 2.0 - cw / 2.0
    ry = (y0 + y1) / 2.0 - ch / 2.0
    return tuple(
        (f[0] + f[2] / 2.0 + rx, f[1] + f[3] / 2.0 + ry, cw, ch) for f in frames
    )


class MeasureService(QObject):
    distanceMm = Signal(float)
    logLine = Signal(str)
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._left_path = ""
        self._right_path = ""
        self._left_cap: SequentialFrameReader | None = None
        self._right_cap: SequentialFrameReader | None = None
        self._left_fps = 30.0
        self._right_fps = 30.0
        self._left_fc = 0
        self._right_fc = 0
        self._width = 0
        self._height = 0
        self._left_sync = 0
        self._right_sync = 0
        self._sync_delta = 0
        self._left_start = 0
        self._total_frames = 0
        self._calib_ok = False
        # Resume de la calibration reellement en memoire - pas celle qui est
        # sur le disque a l'instant ou l'on regarde. Sans cela, l'ecran
        # affichait la nouvelle calibration alors que les matrices utilisees
        # etaient encore les anciennes.
        self._calib_summary = ""
        self._calib_dir = ""
        self._calib_error_px = -1.0
        self._rect_maps: dict | None = None
        self._rect_cache: OrderedDict[int, tuple] = OrderedDict()
        # Paires d'affichage deja converties en QImage, bornees en nombre et
        # en memoire (voir _DISPLAY_CACHE_*).
        self._display_cache: OrderedDict[int, tuple] = OrderedDict()
        self._display_cache_bytes = 0
        # Change a chaque vidage des caches (video ou calibration) : une image
        # calculee avant ce changement n'entre jamais dans le cache.
        self._frames_epoch = 0
        # Le decodage de l'affichage tourne dans un fil de travail, la
        # detection et la triangulation dans le fil de l'interface. Trois
        # verrous, toujours pris dans cet ordre, jamais dans l'autre :
        # - `_read_lock` : decodage par les lecteurs OpenCV (non partageables) ;
        # - `_maps_lock` : calcul des cartes de rectification ;
        # - `_io_lock` : etat (lecteurs, caches, epoques), tenu un instant.
        # Changer de prise ou relire la geometrie d'affichage ne prend que
        # `_io_lock` : le fil de l'interface n'attend plus la fin d'une image
        # en cours de decodage (gel au changement de prise, 29/11/2026).
        self._io_lock = threading.RLock()
        self._read_lock = threading.RLock()
        self._maps_lock = threading.RLock()
        # Change a chaque calibration chargee : des cartes calculees avant ne
        # sont jamais publiees.
        self._calib_epoch = 0
        # Lecteurs de la prise quittee, fermes hors du fil de l'interface :
        # fermer une video de plusieurs Go prend des centaines de ms.
        self._closers: list[threading.Thread] = []
        self._pool: ThreadPoolExecutor | None = None
        # Signature des fichiers des lecteurs ouverts (voir `has_pair_open`) et
        # détail technique du dernier échec d'ouverture.
        self._open_signature: tuple | None = None
        self._open_error = ""

    def _repo_root(self) -> Path:
        return paths.app_root()

    def _ensure_aquameasure_import(self):
        root = str(self._repo_root())
        if root not in sys.path:
            sys.path.insert(0, root)

    def _load_sync(self) -> None:
        """Charge sync_frames.npy - le trim In/Out reste réservé à la calibration."""
        self._left_sync = self._right_sync = 0
        sync = paths.cam_param("sync_frames.npy")
        if sync.is_file():
            try:
                s = npy_io.load_int1d(str(sync))
                if len(s) >= 2:
                    self._left_sync, self._right_sync = int(s[0]), int(s[1])
            except OSError:
                pass

    def _recompute_timeline(self) -> None:
        """Ligne de temps couplée : tout le recouvrement des deux vidéos.

        Seul le décalage compte (image droite = image gauche + décalage) : la
        première image mesurable est la première où les deux caméras filment,
        la dernière celle où l'une des deux s'arrête. Avant (lot T), la ligne
        de temps commençait à l'image du repère de synchro : un flash donné en
        fin de prise ne laissait que 67 images mesurables sur 8 730. Les
        lignes de la base sont en image absolue du fichier ; le début figé sur
        une prise (`frame_offset`, lignes historiques) garde son calcul.
        """
        self._sync_delta = self._right_sync - self._left_sync
        self._left_start = max(0, -self._sync_delta)
        t_end = min(self._left_fc - 1, self._right_fc - 1 - self._sync_delta)
        self._total_frames = max(0, t_end - self._left_start + 1)

    @staticmethod
    def _file_signature(path: str) -> tuple:
        """(chemin, taille, date) : dit si un lecteur ouvert lit encore CE fichier."""
        try:
            st = Path(path).stat()
            return (str(path), int(st.st_size), int(st.st_mtime_ns))
        except OSError:
            return (str(path), -1, -1)

    def has_pair_open(self, left: str, right: str) -> bool:
        """Cette paire est-elle déjà ouverte, fichiers inchangés ?"""
        with self._io_lock:
            return bool(
                left and right and self._left_cap is not None and self._right_cap is not None
                and self._open_signature == (self._file_signature(left), self._file_signature(right))
            )

    def open_readers(self, left: str, right: str) -> dict:
        """Ouvre les deux vidéos sans toucher à l'état : appelable hors du fil
        de l'interface. Rend `{"left", "right", "signature", "error"}` ;
        `error` est le détail technique d'un échec (les lecteurs valent None).
        """
        signature = (self._file_signature(left), self._file_signature(right))
        new_left = SequentialFrameReader(left, memory_budget_mb=_READER_BUDGET_MB)
        new_right = SequentialFrameReader(right, memory_budget_mb=_READER_BUDGET_MB)
        # Les deux vidéos s'ouvrent en même temps (OpenCV rend la main
        # pendant l'ouverture) : on n'attend que la plus lente des deux.
        right_opened: list[bool] = []
        opener = threading.Thread(
            target=lambda: right_opened.append(new_right.open()), daemon=True,
        )
        opener.start()
        left_ok = new_left.open()
        if hasattr(opener, "join"):
            opener.join()
        right_ok = bool(right_opened and right_opened[0])
        if left_ok and right_ok:
            return {"left": new_left, "right": new_right, "signature": signature, "error": ""}
        for reader in (new_left, new_right):
            reader.close()
        failed = left if not left_ok else right
        kind = "FileNotFoundError" if not Path(failed).is_file() else OPEN_FAILED
        return {"left": None, "right": None, "signature": signature,
                "error": f"{kind}: {failed}"}

    def set_videos(self, left: str, right: str, opened: dict | None = None) -> None:
        """Charge la paire. `opened` : lecteurs déjà ouverts par `open_readers`
        (ouverture hors du fil de l'interface). Une paire déjà ouverte, aux
        fichiers inchangés, garde ses lecteurs : seule la synchro est relue.
        """
        self._open_error = ""
        if opened is None and self.has_pair_open(left, right):
            with self._io_lock:
                self._clear_frame_caches()
                self._load_sync()
                self._recompute_timeline()
            self._log_loaded()
            return
        # Les nouveaux lecteurs s'ouvrent sans verrou (rien n'est encore
        # partage) : une image de la prise quittee en cours de decodage ne
        # retient plus le fil de l'interface.
        if opened is None:
            opened = self.open_readers(left, right)
        new_left, new_right = opened.get("left"), opened.get("right")
        ok = new_left is not None and new_right is not None
        with self._io_lock:
            retired = [self._left_cap, self._right_cap]
            self._left_cap = self._right_cap = None
            self._open_signature = None
            self._left_path = left
            self._right_path = right
            self._left_fc = self._right_fc = 0
            self._total_frames = 0
            self._clear_frame_caches()
            if ok:
                self._left_cap, self._right_cap = new_left, new_right
                self._open_signature = opened.get("signature")
                self._left_fc = new_left.frame_count
                self._right_fc = new_right.frame_count
                self._left_fps = new_left.fps or 30.0
                self._right_fps = new_right.fps or 30.0
                self._width = new_left.width
                self._height = new_left.height
                self._load_sync()
                self._recompute_timeline()
        self._retire_readers(retired)
        if not ok:
            self._open_error = str(opened.get("error") or OPEN_FAILED)
            self.error.emit(
                f"Impossible d'ouvrir les videos ({self._open_error}) :\n  G: {left}\n  D: {right}")
            return
        self._log_loaded()

    def open_error(self) -> str:
        """Détail technique du dernier échec d'ouverture ("" = ouverte)."""
        return self._open_error

    def _log_loaded(self) -> None:
        self.logLine.emit(
            f"Videos chargees - {self._total_frames} frames alignees "
            f"(G sync f{self._left_sync}, D sync f{self._right_sync}, "
            f"offset {self._sync_delta:+d})"
        )

    def clear_videos(self) -> None:
        """Ferme la prise courante sans toucher aux fichiers sur disque."""
        with self._io_lock:
            retired = [self._left_cap, self._right_cap]
            self._left_cap = self._right_cap = None
            self._open_signature = None
            self._left_path = ""
            self._right_path = ""
            self._left_fc = self._right_fc = 0
            self._total_frames = 0
            self._width = self._height = 0
            self._clear_frame_caches()
        self._retire_readers(retired)
        # Fermer la prise, c'est rendre ses fichiers (fin de session, fin
        # d'application, tests qui effacent leurs videos) : on attend ici que
        # les lecteurs soient fermes. Changer de prise (`set_videos`), lui,
        # n'attend pas.
        self.wait_closed()

    def _retire_readers(self, readers) -> None:
        """Ferme ces lecteurs hors du fil de l'interface, apres la lecture en cours."""
        readers = [r for r in readers if r is not None]
        if not readers:
            return

        def close() -> None:
            with self._read_lock:
                for reader in readers:
                    reader.close()

        # Signature minimale (cible, demon) : des tests remplacent
        # `threading.Thread` par un fil exécuté sur-le-champ.
        thread = threading.Thread(target=close, daemon=True)
        with self._io_lock:
            self._closers = [t for t in self._closers if _alive(t)]
            self._closers.append(thread)
        thread.start()

    def wait_closed(self, timeout: float = _CLOSE_WAIT_S) -> bool:
        """Attend la fermeture des lecteurs quittes (fin d'application, tests).

        Sous Windows, une video encore ouverte ne peut etre ni deplacee ni
        effacee : qui libere les fichiers attend ici, pour une duree bornee.
        """
        with self._io_lock:
            closers = list(self._closers)
        end = time.perf_counter() + max(0.0, float(timeout))
        for thread in closers:
            if _alive(thread):
                thread.join(max(0.0, end - time.perf_counter()))
        with self._io_lock:
            self._closers = [t for t in self._closers if _alive(t)]
            return not self._closers

    def _clear_frame_caches(self) -> None:
        self._frames_epoch += 1
        self._rect_cache.clear()
        self._display_cache.clear()
        self._display_cache_bytes = 0

    def _calib_paths(self) -> tuple[str, Path]:
        return "", paths.camera_params_dir()

    def load_calibration(self) -> bool:
        profile, base = self._calib_paths()
        if not paths.calib_profile_complete(profile):
            self.error.emit(
                f"Calibration incomplete dans {base} - lancez l'onglet Calibration")
            self._calib_ok = False
            self._calib_summary = ""
            self._calib_dir = ""
            self._calib_error_px = -1.0
            return False
        with self._io_lock:
            self._calib_ok = True
            self._calib_epoch += 1
            self._rect_maps = None
            self._clear_frame_caches()
        # Tracabilite : sans la date et le dossier, deux calibrations pour la
        # meme paire de videos etaient impossibles a distinguer a l'ecran.
        summary = paths.calibration_summary(profile)
        self._calib_summary = summary
        self._calib_dir = str(base)
        # Erreur de la calibration en mémoire : elle fixe la tolérance du
        # contrôle épipolaire (voir `epipolar_tolerance_px`).
        self._calib_error_px = paths.stereo_rmse_if_exists(profile)
        self.logLine.emit(
            f"Calibration chargee - {summary}" if summary else "Calibration chargee"
        )
        self.logLine.emit(f"  dossier : {base}")
        return True

    def calibration_summary(self) -> str:
        return self._calib_summary

    def calibration_dir(self) -> str:
        return self._calib_dir

    def calibration_error_px(self) -> float:
        """Erreur de la calibration chargée (px), -1 si inconnue."""
        return self._calib_error_px

    def frame_count(self) -> int:
        return self._total_frames

    def left_abs_frame(self, index: int) -> int:
        return self._left_start + max(0, index)

    def aligned_index_from_left_abs(self, abs_frame: int) -> int:
        if self._total_frames <= 0:
            return 0
        idx = int(abs_frame) - self._left_start
        return max(0, min(self._total_frames - 1, idx))

    def right_abs_frame(self, index: int) -> int:
        return self._left_start + max(0, index) + self._sync_delta

    def left_sync_frame(self) -> int:
        return self._left_sync

    def right_sync_frame(self) -> int:
        return self._right_sync

    def sync_offset(self) -> int:
        return self._sync_delta

    def left_fps(self) -> float:
        return self._left_fps

    def right_fps(self) -> float:
        return self._right_fps

    def frame_width(self) -> int:
        return self._width

    def frame_height(self) -> int:
        return self._height

    def left_video_frame_count(self) -> int:
        return self._left_fc

    def right_video_frame_count(self) -> int:
        return self._right_fc

    @Slot("QPointF", "QPointF", "QPointF", "QPointF")
    def measure_segment(self, left_a: QPointF, left_b: QPointF, right_a: QPointF, right_b: QPointF):
        if not self._calib_ok:
            self.error.emit("Calibration non chargee")
            return
        self._ensure_aquameasure_import()
        try:
            from aquameasure import _ensure_stereo_rect_cache, _triangulate_rect_pixels

            paths.bind_engine_root()
        except ImportError as exc:
            self.error.emit(f"Import aquameasure echoue : {exc}")
            return

        _, base = self._calib_paths()
        mtx1 = np.load(base / "mtx1.npy")
        dist1 = np.load(base / "dist1.npy")
        mtx2 = np.load(base / "mtx2.npy")
        dist2 = np.load(base / "dist2.npy")
        R = np.load(base / "R.npy")
        T = np.load(base / "T.npy")
        img_sz = (self._width, self._height)
        # Cartes deja publiees pour cette calibration et cette taille : les
        # memes que l'affichage et la detection, rien a recalculer.
        cache = self._stereo_cache()
        if cache is None or cache.get("size") != img_sz:
            cache = _ensure_stereo_rect_cache(
                mtx1, dist1, mtx2, dist2, R, T, img_sz, {}
            )
        P1, P2 = cache["P1"], cache["P2"]

        def pt(qp: QPointF) -> tuple[float, float]:
            return float(qp.x()), float(qp.y())

        p3d_a = _triangulate_rect_pixels(pt(left_a), pt(right_a), P1, P2)
        p3d_b = _triangulate_rect_pixels(pt(left_b), pt(right_b), P1, P2)
        dist = float(np.linalg.norm(p3d_b - p3d_a))
        self.distanceMm.emit(dist)
        self.logLine.emit(f"Distance A→B : {dist:.1f} mm")


    def _calibration_arrays(self):
        _, base = self._calib_paths()
        return tuple(
            np.load(base / f"{name}.npy")
            for name in ("mtx1", "dist1", "mtx2", "dist2", "R", "T")
        )

    def _published_maps(self, size) -> dict | None:
        """Cartes publiees pour cette taille d'image (appel sous `_io_lock`)."""
        maps = self._rect_maps
        if maps is not None and maps.get("size") == size:
            return maps
        return None

    def _publish_maps(self, maps: dict, size, epoch: int) -> dict:
        """Publie des cartes calculees hors verrou, si rien n'a change entre-temps."""
        with self._io_lock:
            if epoch == self._calib_epoch and size == (self._width, self._height):
                self._rect_maps = maps
        return maps

    def _stereo_cache(self) -> dict | None:
        with self._io_lock:
            if not self._calib_ok:
                return None
            maps = self._published_maps((self._width, self._height))
            if maps is not None:
                return maps
        # Calcul sous `_maps_lock` seulement : un fil qui ne veut que l'etat
        # (paire chargee, caches) n'attend pas les cartes.
        with self._maps_lock:
            with self._io_lock:
                if not self._calib_ok:
                    return None
                size = (self._width, self._height)
                maps = self._published_maps(size)
                if maps is not None:
                    return maps
                epoch = self._calib_epoch
            self._ensure_aquameasure_import()
            from aquameasure import _ensure_stereo_rect_cache

            paths.bind_engine_root()
            # Dictionnaire neuf : qui lit encore les cartes precedentes ne les
            # voit jamais a moitie videes.
            maps = _ensure_stereo_rect_cache(*self._calibration_arrays(), size, {})
            return self._publish_maps(maps, size, epoch)

    def _display_maps(self) -> dict | None:
        """Cache de mesure complete de la rectification « tout le champ »."""
        cache = self._stereo_cache()
        if cache is None or "disp_map1x" in cache:
            return cache
        with self._maps_lock:
            with self._io_lock:
                # Epoque lue AVANT les cartes : une calibration rechargee entre
                # les deux empeche la publication, jamais l'inverse.
                epoch = self._calib_epoch
            cache = self._stereo_cache()
            if cache is None or "disp_map1x" in cache:
                return cache
            from aquameasure import _ensure_stereo_display_cache

            # Copie completee puis publiee : les cartes de mesure deja lues
            # ailleurs ne changent pas sous les yeux de leur lecteur.
            full = dict(cache)
            size = full["size"]
            arrays = self._calibration_arrays()
            _ensure_stereo_display_cache(*arrays, size, full)
            color = playback_color(size[1])
            full["warp1"] = playback_warp(
                arrays[0], arrays[1], full["R1"], full["disp_P1"], size, color)
            full["warp2"] = playback_warp(
                arrays[2], arrays[3], full["R2"], full["disp_P2"], size, color)
            return self._publish_maps(full, size, epoch)

    def display_affine(self, left: bool) -> tuple[float, float, float, float]:
        """(ax, ay, bx, by) : pixel d'affichage = a * pixel de mesure + b.

        Identite sans calibration ou sans video : l'image affichee est alors
        la video brute, posee telle quelle sur le cadre de mesure.
        """
        if not self._calib_ok or self._width <= 0 or self._height <= 0:
            return IDENTITY_AFFINE
        try:
            cache = self._display_maps()
        except Exception as exc:  # calibration illisible : on n'emporte pas l'ecran
            self.error.emit(f"[!] Rectification d'affichage indisponible : {exc}")
            return IDENTITY_AFFINE
        if cache is None:
            return IDENTITY_AFFINE
        return tuple(cache["disp_affine1" if left else "disp_affine2"])

    def display_frame(self, left: bool) -> tuple[float, float, float, float] | None:
        """Cadre (x, y, largeur, hauteur) de la vue, en pixels de MESURE.

        C'est la zone que l'ajustement remplit et ou se pose la video brute
        en lecture. None sans calibration (la vue prend alors le cadre de
        l'image affichee).
        """
        if not self._calib_ok or self._width <= 0 or self._height <= 0:
            return None
        try:
            cache = self._display_maps()
        except Exception:  # deja signale par display_affine
            return None
        if cache is None:
            return None
        frames = display_frame_rects(cache, (self._width, self._height))
        return frames[0] if left else frames[1]

    def display_home(self, left: bool) -> tuple[float, float, float, float] | None:
        """Cadrage d'arrivee de la vue (sans coins noirs), en pixels de MESURE.

        None sans calibration, ou quand tout le champ est deja net : la vue
        s'ouvre alors sur son cadre entier.
        """
        if not self._calib_ok or self._width <= 0 or self._height <= 0:
            return None
        try:
            cache = self._display_maps()
        except Exception:  # deja signale par display_affine
            return None
        if cache is None:
            return None
        homes = display_home_rects(cache, (self._width, self._height))
        if homes is None:
            return None
        return homes[0] if left else homes[1]

    def playback_warp(self, left: bool) -> tuple[float, ...] | None:
        """Redressement à la volée de la vidéo en lecture (`playback_warp`), ou
        None : sans calibration, sans vidéo, ou modèle non pris en charge."""
        if not self._calib_ok or self._width <= 0 or self._height <= 0:
            return None
        try:
            cache = self._display_maps()
        except Exception:  # deja signale par display_affine
            return None
        if cache is None:
            return None
        return cache.get("warp1" if left else "warp2")

    def get_display_pair(self, frame_index: int):
        """Paire d'AFFICHAGE (tout le champ, alpha = 1) en QImage, ou (None, None).

        Reservee a l'ecran : la detection, la projection droite et la mesure
        passent par `get_rectified_pair`, en pixels de mesure. Appelable
        depuis le fil de travail de l'affichage.
        """
        with self._io_lock:
            if not self._left_cap or not self._right_cap or not self._calib_ok:
                return None, None
            cached = self._display_cache.get(frame_index)
            if cached is not None:
                self._display_cache.move_to_end(frame_index)
                return cached
        cache = self._display_maps()
        if cache is None:
            return None, None
        with self._read_lock:
            with self._io_lock:
                left_cap, right_cap = self._left_cap, self._right_cap
                if not left_cap or not right_cap:
                    return None, None
                epoch = self._frames_epoch
                left_abs = self.left_abs_frame(frame_index)
                right_abs = self.right_abs_frame(frame_index)
            # Les deux videos sont independantes (deux VideoCapture) : on les
            # decode en parallele, OpenCV relache le GIL. C'est ce qui divise
            # par deux le temps d'une image pendant le defilement. Hors de
            # `_io_lock` : l'interface peut changer de prise pendant ce temps,
            # l'image est alors jetee (epoque changee).
            pool = self._read_pool()
            left_job = pool.submit(left_cap.read, left_abs)
            right_job = pool.submit(right_cap.read, right_abs)
            raw_l, raw_r = left_job.result(), right_job.result()
        if raw_l is None or raw_r is None:
            return None, None
        # Remap et conversion hors verrou : les cartes sont en lecture seule
        # et les images lues ne sont plus modifiees par le lecteur.
        left_job = pool.submit(
            self._remap_to_qimage, raw_l, cache["disp_map1x"], cache["disp_map1y"])
        right_job = pool.submit(
            self._remap_to_qimage, raw_r, cache["disp_map2x"], cache["disp_map2y"])
        pair = (left_job.result(), right_job.result())
        with self._io_lock:
            # Video ou calibration changee pendant le remap : l'image est
            # rendue a l'appelant (qui la jettera), jamais mise en cache.
            if epoch == self._frames_epoch:
                self._store_display(frame_index, pair)
        return pair

    def _read_pool(self) -> ThreadPoolExecutor:
        if self._pool is None:
            self._pool = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="measure-read")
        return self._pool

    @staticmethod
    def _remap_to_qimage(raw, map_x, map_y):
        return bgr_array_to_qimage(cv2.remap(raw, map_x, map_y, cv2.INTER_LINEAR))

    def _store_display(self, frame_index: int, pair) -> None:
        size = sum(int(img.sizeInBytes()) for img in pair)
        old = self._display_cache.pop(frame_index, None)
        if old is not None:
            self._display_cache_bytes -= sum(int(img.sizeInBytes()) for img in old)
        self._display_cache[frame_index] = pair
        self._display_cache_bytes += size
        budget = _DISPLAY_CACHE_BUDGET_MB * 1024 * 1024
        while self._display_cache and (
            len(self._display_cache) > _DISPLAY_CACHE_FRAMES
            or (self._display_cache_bytes > budget and len(self._display_cache) > 1)
        ):
            _, dropped = self._display_cache.popitem(last=False)
            self._display_cache_bytes -= sum(int(img.sizeInBytes()) for img in dropped)

    def display_cache_size(self) -> tuple[int, int]:
        """(paires, octets) du cache d'affichage - pour les tests et la console."""
        with self._io_lock:
            return len(self._display_cache), self._display_cache_bytes

    def get_rectified_pair(self, frame_index: int):
        """Retourne (rect_l, rect_r, P1, P2) ou (None, None, None, None).

        Pixels de MESURE (alpha = 0) : c'est l'espace des points, des boites
        et de la triangulation. La detection IA et la projection droite
        partagent ce cache ; l'ecran, lui, lit `get_display_pair`.
        """
        with self._io_lock:
            if not self._left_cap or not self._right_cap:
                return None, None, None, None
            cached = self._rect_cache.get(frame_index)
            if cached is not None:
                self._rect_cache.move_to_end(frame_index)
                rect_l, rect_r, P1, P2 = cached
                return rect_l, rect_r, P1, P2
        cache = self._stereo_cache()
        if cache is None:
            return None, None, None, None
        with self._read_lock:
            with self._io_lock:
                left_cap, right_cap = self._left_cap, self._right_cap
                if not left_cap or not right_cap:
                    return None, None, None, None
                epoch = self._frames_epoch
                left_abs = self.left_abs_frame(frame_index)
                right_abs = self.right_abs_frame(frame_index)
            raw_l = left_cap.read(left_abs)
            raw_r = right_cap.read(right_abs)
        if raw_l is None or raw_r is None:
            return None, None, None, None
        rect_l = cv2.remap(raw_l, cache["map1x"], cache["map1y"], cv2.INTER_LINEAR)
        rect_r = cv2.remap(raw_r, cache["map2x"], cache["map2y"], cv2.INTER_LINEAR)
        with self._io_lock:
            # Prise ou calibration changee pendant la lecture : rendue, jamais
            # mise en cache.
            if epoch == self._frames_epoch:
                self._store_rect(frame_index, rect_l, rect_r, cache["P1"], cache["P2"])
        return rect_l, rect_r, cache["P1"], cache["P2"]

    def has_rectified(self, frame_index: int) -> bool:
        """La paire rectifiée de cette image est-elle déjà en cache ?"""
        with self._io_lock:
            return int(frame_index) in self._rect_cache

    def get_raw_pair(self, frame_index: int):
        """Retourne la paire brute, y compris quand aucune calibration n'existe."""
        with self._read_lock:
            with self._io_lock:
                left_cap, right_cap = self._left_cap, self._right_cap
                if not left_cap or not right_cap:
                    return None, None
                left_abs = self.left_abs_frame(frame_index)
                right_abs = self.right_abs_frame(frame_index)
            return left_cap.read(left_abs), right_cap.read(right_abs)

    def _store_rect(self, frame_index: int, rect_l, rect_r, P1, P2) -> None:
        self._rect_cache[frame_index] = (rect_l, rect_r, P1, P2)
        self._rect_cache.move_to_end(frame_index)
        while len(self._rect_cache) > _RECT_CACHE_FRAMES:
            self._rect_cache.popitem(last=False)

    def left_rect_maps(self):
        """Cartes de rectification gauche, ou None si la calibration manque.

        Exposées pour que le tracking, exécuté dans son propre thread, puisse
        rectifier ses frames sans repasser par le cache de paire du service.
        """
        cache = self._stereo_cache()
        if cache is None:
            return None
        return cache["map1x"], cache["map1y"]

    def right_rect_maps(self):
        """Cartes de rectification droite, ou None si la calibration manque.

        Meme role que `left_rect_maps` pour la vue droite : le recalage de
        l'overlay pendant la lecture s'applique aux deux vues, chacune ayant
        sa propre carte.
        """
        cache = self._stereo_cache()
        if cache is None:
            return None
        return cache["map2x"], cache["map2y"]

    def calibration_loaded(self) -> bool:
        return self._calib_ok


class DisplayFrameWorker(QObject):
    """Decode et rectifie l'image d'affichage hors du fil de l'interface.

    Une seule demande en attente : la derniere gagne. Un glissement de la
    barre qui produit soixante positions par seconde ne fait donc decoder que
    ce que la machine peut suivre, jamais une file de retard.

    Fil Python demon plutot que QThread : un QThread detruit en cours
    d'execution arrete le processus, et les controleurs de test sont crees et
    jetes par dizaines. Le resultat revient dans le fil de l'interface par le
    signal `frameReady` (connexion mise en file automatiquement).
    """

    frameReady = Signal(int, int, object, object)

    def __init__(self, service: MeasureService, parent=None):
        super().__init__(parent)
        self._service = service
        self._cond = threading.Condition()
        self._pending: tuple[int, int] | None = None
        self._stopped = False
        self._thread: threading.Thread | None = None

    def request(self, generation: int, frame_index: int) -> None:
        with self._cond:
            if self._stopped:
                return
            self._pending = (int(generation), int(frame_index))
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name="measure-display", daemon=True)
                self._thread.start()
            self._cond.notify()

    def stop(self, timeout: float = 2.0) -> None:
        with self._cond:
            self._stopped = True
            self._pending = None
            self._cond.notify()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    def _run(self) -> None:
        while True:
            with self._cond:
                while self._pending is None and not self._stopped:
                    self._cond.wait()
                if self._stopped:
                    return
                generation, index = self._pending
                self._pending = None
            try:
                left, right = self._service.get_display_pair(index)
            except Exception:  # lecture ratee : l'ecran garde l'image precedente
                left = right = None
            with self._cond:
                if self._stopped:
                    return
            try:
                self.frameReady.emit(generation, index, left, right)
            except RuntimeError:
                # Objet Qt deja detruit (fin d'application ou de test).
                return
