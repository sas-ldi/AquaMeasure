"""Résolution des vidéos comparée à celle de la calibration.

La calibration enregistre la taille des images de la mire
(`verify/image_sizes.npy`, [[largeur, hauteur] gauche, [largeur, hauteur]
droite], écrit par `aquameasure.py`). Une autre résolution est un simple
détail (lot G, 12/12/2026) : `describe` le dit, sans état ni alerte.

Une archive de calibration d'une ancienne version n'a pas ce fichier (panne
X8, recette du 29/11/2026 : calibration 2704 × 1520 appliquée sans un mot à
des vidéos 1920 × 1080). La taille se déduit alors du centre optique des
matrices (`mtx1.npy`, `mtx2.npy`) : il tombe toujours près du milieu de
l'image de la mire.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

# Fichier écrit par la calibration, relatif au dossier de calibration.
IMAGE_SIZES_FILE = Path("verify") / "image_sizes.npy"

SIDE_LEFT = "caméra gauche"
SIDE_RIGHT = "caméra droite"
SIDES_BOTH = "caméras gauche et droite"

# Écart toléré entre le centre optique et le milieu de l'image, en part de la
# largeur ou de la hauteur. Les caméras de plongée (GoPro, Runcam) ont leur
# centre optique à moins de 6 % du milieu (cx = 977, cy = 482 en 1920 × 1080
# dans X8) ; une calibration 2704 × 1520 lue sur du 1920 × 1080 le place à
# 20 % du milieu, une calibration 1920 × 1080 lue sur du 1920 × 1440 à 17 %.
PRINCIPAL_POINT_TOLERANCE = 0.10

# Résolutions courantes des caméras de plongée : la taille déduite du centre
# optique (deux fois cx, deux fois cy) se range sur la plus proche, à 15 % près
# (un centre à 6 % du milieu double son écart : cy = 482 donne 963 pour 1080).
_COMMON_SIZES: tuple[tuple[int, int], ...] = (
    (1280, 720), (1440, 1080), (1920, 1080), (1920, 1440), (2560, 1440),
    (2704, 1520), (2704, 2028), (2720, 1530), (2880, 2160), (3840, 2160),
    (4000, 3000), (5312, 2988), (5312, 3984),
)
_SNAP_TOLERANCE = 0.15

Size = tuple[int, int]

_SIZE_CACHE: dict[tuple, Optional[Size]] = {}


# Un format d'image ne se coupe jamais au retour à la ligne (septième juge à
# froid : « 1920 × » en fin de titre, « 1080 » à la ligne suivante) : les
# deux espaces autour du signe sont insécables, partout où un format s'affiche.
SIZE_SEP = "\u00a0×\u00a0"


def format_size(size: Size) -> str:
    """« 2704 × 1520 », espaces insécables."""
    return f"{int(size[0])}{SIZE_SEP}{int(size[1])}"


def calibration_sizes(calib_dir: Path) -> Optional[tuple[Size, Size]]:
    """Tailles (gauche, droite) des images de la calibration, ou None."""
    path = Path(calib_dir) / IMAGE_SIZES_FILE
    if not path.is_file():
        return None
    try:
        import numpy as np

        arr = np.asarray(np.load(path)).astype(int).reshape(-1)
    except (OSError, ValueError):
        return None
    if arr.size < 4 or min(arr[:4]) <= 0:
        return None
    return (int(arr[0]), int(arr[1])), (int(arr[2]), int(arr[3]))


def video_size(path: str) -> Optional[Size]:
    """Largeur et hauteur d'une vidéo, mémorisées (chemin, taille, date)."""
    if not path:
        return None
    try:
        st = Path(path).stat()
    except OSError:
        return None
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _SIZE_CACHE:
        return _SIZE_CACHE[key]
    from src.backend.video_probe import probe_video

    meta = probe_video(str(path))
    size = (int(meta.width), int(meta.height)) if meta.valid and meta.width > 0 else None
    _SIZE_CACHE[key] = size
    return size


def principal_points(calib_dir: Path):
    """Centres optiques ((cx, cy) gauche, (cx, cy) droit) de la calibration, ou None."""
    out = []
    for name in ("mtx1.npy", "mtx2.npy"):
        path = Path(calib_dir) / name
        if not path.is_file():
            return None
        try:
            import numpy as np

            mtx = np.asarray(np.load(path), dtype=float)
        except (OSError, ValueError):
            return None
        if mtx.shape != (3, 3) or not (mtx[0, 2] > 0 and mtx[1, 2] > 0):
            return None
        out.append((float(mtx[0, 2]), float(mtx[1, 2])))
    return out[0], out[1]


def size_from_principal_point(cx: float, cy: float) -> Size:
    """Taille de la mire déduite du centre optique, rangée sur une résolution
    courante quand elle en est proche."""
    width, height = 2.0 * float(cx), 2.0 * float(cy)

    def gap(common: Size) -> float:
        return max(abs(width - common[0]) / common[0], abs(height - common[1]) / common[1])

    best = min(_COMMON_SIZES, key=gap)
    if gap(best) <= _SNAP_TOLERANCE:
        return best
    return int(round(width)), int(round(height))


def principal_point_fits(center: tuple[float, float], size: Size) -> bool:
    """Vrai si ce centre optique est plausible pour des images de cette taille."""
    cx, cy = center
    width, height = size
    return (abs(cx - width / 2.0) <= PRINCIPAL_POINT_TOLERANCE * width
            and abs(cy - height / 2.0) <= PRINCIPAL_POINT_TOLERANCE * height)


def side_mismatches(calib_dir: Path, left: str, right: str) -> list[tuple[str, Size, Size]]:
    """Chaque côté qui ne va pas : (côté, taille de la calibration, taille de
    la vidéo), gauche puis droite ; vide si tout concorde ou si l'on ne sait
    pas comparer.

    Sans taille enregistrée (archive d'une ancienne version), la taille de la
    mire est déduite du centre optique de ce côté."""
    sizes = calibration_sizes(calib_dir)
    out: list[tuple[str, Size, Size]] = []
    if sizes is None:
        centers = principal_points(calib_dir)
        if centers is None:
            return out
        for side, center, path in ((SIDE_LEFT, centers[0], left), (SIDE_RIGHT, centers[1], right)):
            actual = video_size(path)
            if actual is not None and not principal_point_fits(center, actual):
                out.append((side, size_from_principal_point(*center), actual))
        return out
    for side, expected, path in ((SIDE_LEFT, sizes[0], left), (SIDE_RIGHT, sizes[1], right)):
        actual = video_size(path)
        if actual is not None and actual != expected:
            out.append((side, expected, actual))
    return out


def pair_mismatch(left: str, right: str) -> Optional[tuple[Size, Size]]:
    """(taille gauche, taille droite) si les deux vidéos diffèrent, ou None."""
    size_l, size_r = video_size(left), video_size(right)
    if size_l is None or size_r is None or size_l == size_r:
        return None
    return size_l, size_r


def _other_side(side: str) -> str:
    return SIDE_RIGHT if side == SIDE_LEFT else SIDE_LEFT


def _sides_detail(found: list[tuple[str, Size, Size]], inferred: bool) -> str:
    """Les tailles comparées, côté par côté nommé.

    « Calibration de la caméra droite faite vers 2280 × 784 (d'après son
    centre optique), vidéos 1920 × 1080 ; la caméra gauche concorde ».
    Gauche et droite à l'écran ont toujours la même taille ici (sinon c'est
    le cas « pair »)."""
    video = format_size(found[0][2])
    made = "faite vers " if inferred else "en "
    if len(found) == 1:
        side, calib, _ = found[0]
        origin = " (d'après son centre optique)" if inferred else ""
        return (f"Calibration de la {side} {made}{format_size(calib)}{origin}, vidéos {video} ; "
                f"la {_other_side(side)} concorde")
    origin = " d'après ses centres optiques" if inferred else ""
    (_, calib_l, _), (_, calib_r, _) = found[0], found[1]
    if calib_l == calib_r:
        return f"Calibration {made}{format_size(calib_l)} ({SIDES_BOTH}){origin}, vidéos {video}"
    return (f"Calibration {made}{format_size(calib_l)} ({SIDE_LEFT}) et {format_size(calib_r)} "
            f"({SIDE_RIGHT}){origin}, vidéos {video}")


def describe(calib_dir: Path, left: str, right: str) -> Optional[dict]:
    """Détail d'une résolution différente de celle de la mire, ou None.

    `kind` : « calibration » (taille de la mire enregistrée), « inferred »
    (déduite du centre optique) ou « pair » (gauche et droite diffèrent) ;
    `detail` : les tailles comparées, chaque côté nommé ; `sides` : les côtés.
    """
    pair = pair_mismatch(left, right)
    if pair is not None:
        return {
            "kind": "pair",
            "detail": f"Vidéo gauche {format_size(pair[0])}, vidéo droite {format_size(pair[1])}",
            "sides": [SIDE_LEFT, SIDE_RIGHT],
        }
    known = calibration_sizes(calib_dir) is not None
    found = side_mismatches(calib_dir, left, right)
    if not found:
        return None
    return {
        "kind": "calibration" if known else "inferred",
        "detail": _sides_detail(found, inferred=not known),
        "sides": [side for side, _calib, _video in found],
    }
