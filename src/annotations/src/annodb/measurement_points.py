"""Points A et B d'une mesure stéréo : ce qui est gardé, et comment le relire.

Jusqu'au 07/12/2026, une mesure ne gardait que sa longueur et la trace de son
doute (`measurement_doubt`) : on ne pouvait ni revoir une mesure sur l'image,
ni la recalculer après une nouvelle calibration, et l'écart gauche/droite
d'une prise rouverte était perdu (`fish_controller._prise_shifts`).

Ce qui est gardé, dans `spatial_annotations.measurement_points_json` (colonne
ajoutée par une migration douce : une base ancienne s'ouvre, ses mesures
restent sans points et le disent) :

- `raw` : les quatre points (A et B, vue gauche et vue droite) en pixels de
  l'image SOURCE de chaque vidéo, non rectifiée. Ils ne dépendent d'aucune
  calibration : c'est d'eux qu'on repart pour recalculer une longueur avec une
  autre calibration (`recompute_length_mm`) ;
- `rectified` : les mêmes points en pixels de la vue rectifiée où la personne
  les a posés, avec l'empreinte de la calibration qui a fait cette vue
  (`calibration_sha256`) : c'est ce que montrait l'écran, et ce que lit
  l'écart gauche/droite d'une prise ;
- `left_frame_index` / `right_frame_index` : l'image absolue de chaque vidéo ;
- `image_size` et `length_mm` : la taille des images et la longueur que ces
  points ont donnée. Une longueur changée sans nouveaux points (saisie à la
  main) ne se fait jamais passer pour mesurée sur ces points : la lecture
  compare les deux.

Seules dépendances : la bibliothèque standard, et numpy / OpenCV pour le seul
recalcul.
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, Iterable, Optional, Sequence, Tuple

from .measurement_doubt import LENGTH_MATCH_MM

# Colonne de `spatial_annotations` (voir `connection._migrate_measurement_points`).
POINTS_COLUMN = "measurement_points_json"
POINTS_VERSION = 1
SPACE_RAW = "raw"
SPACE_RECTIFIED = "rectified"
VIEWS = ("left", "right")
LABELS = ("A", "B")

# États lus pour une mesure (colonne `measurement_points_status` des CSV).
STATUS_NONE = ""                    # pas de longueur
STATUS_STORED = "stored"            # points gardés, ceux de cette longueur
STATUS_NOT_STORED = "not_stored"    # longueur enregistrée avant le 07/12/2026
STATUS_OTHER_LENGTH = "other_length"  # longueur changée sans nouveaux points

STATUS_TEXTS = {
    STATUS_NONE: "",
    STATUS_STORED: "",
    STATUS_NOT_STORED: ("Points A et B non enregistrés : longueur enregistrée avant que "
                        "l'application garde les points (07/12/2026)."),
    STATUS_OTHER_LENGTH: ("Points A et B d'une autre longueur : la longueur a été "
                          "changée sans nouveaux points."),
}

Point = Tuple[float, float]


def _pair(points: Sequence[Sequence[float]]) -> list:
    a, b = points
    return [[round(float(a[0]), 2), round(float(a[1]), 2)],
            [round(float(b[0]), 2), round(float(b[1]), 2)]]


def build_points(*, raw_left: Sequence[Point], raw_right: Sequence[Point],
                 rect_left: Sequence[Point], rect_right: Sequence[Point],
                 left_frame_index: Optional[int], right_frame_index: Optional[int],
                 image_size: Tuple[int, int], length_mm: float,
                 calibration_sha256: str = "", calibration_profile: str = "") -> Dict[str, Any]:
    """Le dictionnaire gardé avec une mesure. Chaque vue : ((xA, yA), (xB, yB))."""
    return {
        "version": POINTS_VERSION,
        "raw": {"left": _pair(raw_left), "right": _pair(raw_right)},
        "rectified": {"left": _pair(rect_left), "right": _pair(rect_right)},
        "left_frame_index": None if left_frame_index is None else int(left_frame_index),
        "right_frame_index": None if right_frame_index is None else int(right_frame_index),
        "image_size": [int(image_size[0]), int(image_size[1])],
        "length_mm": round(float(length_mm), 1),
        "calibration_sha256": str(calibration_sha256 or ""),
        "calibration_profile": str(calibration_profile or ""),
    }


def _valid_view(value: Any) -> bool:
    try:
        return len(value) == 2 and all(len(p) == 2 and all(math.isfinite(float(c)) for c in p)
                                       for p in value)
    except (TypeError, ValueError):
        return False


def parse_points(value: Any) -> Optional[Dict[str, Any]]:
    """Points relus (texte JSON ou dict), ou None s'ils manquent ou sont illisibles."""
    if value in (None, ""):
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, dict):
        return None
    raw = value.get("raw") or {}
    if not all(_valid_view(raw.get(view)) for view in VIEWS):
        return None
    return value


def dumps_points(points: Optional[Dict[str, Any]]) -> Optional[str]:
    """Texte à écrire en base (None efface)."""
    return json.dumps(points, ensure_ascii=False) if points else None


def stored_points(length_mm: Any, points_json: Any) -> Dict[str, Any]:
    """Les points d'une mesure en base, et ce qu'on peut en dire.

    Rend `status` (voir `STATUS_*`), `text` (la phrase honnête, vide quand
    tout va bien ou sans mesure) et `points` (le dict, seulement s'il est
    bien celui de cette longueur).
    """
    try:
        mm = float(length_mm) if length_mm is not None else 0.0
    except (TypeError, ValueError):
        mm = 0.0
    if mm <= 0:
        return {"status": STATUS_NONE, "text": "", "points": None}
    points = parse_points(points_json)
    if points is None:
        status = STATUS_NOT_STORED
    else:
        try:
            same = abs(float(points.get("length_mm")) - mm) <= LENGTH_MATCH_MM
        except (TypeError, ValueError):
            same = False
        status = STATUS_STORED if same else STATUS_OTHER_LENGTH
    return {"status": status, "text": STATUS_TEXTS[status],
            "points": points if status == STATUS_STORED else None}


def rectified_shift_px(points: Optional[Dict[str, Any]]) -> Optional[float]:
    """Écart gauche/droite d'une mesure (vues rectifiées) : la moyenne, pour A
    et B, de « x gauche moins x droite ». Même calcul que
    `fish_controller._remember_measured_shift`."""
    rect = (points or {}).get("rectified") or {}
    left, right = rect.get("left"), rect.get("right")
    if not (_valid_view(left) and _valid_view(right)):
        return None
    return ((float(left[0][0]) - float(right[0][0]))
            + (float(left[1][0]) - float(right[1][0]))) / 2.0


def rectified_xs(points: Optional[Dict[str, Any]]) -> Optional[Tuple[float, float, float, float]]:
    """x de A et B à gauche, puis à droite (vues rectifiées) : ce qui
    reconnaît une mesure de la séance une fois relue en base."""
    rect = (points or {}).get("rectified") or {}
    left, right = rect.get("left"), rect.get("right")
    if not (_valid_view(left) and _valid_view(right)):
        return None
    return (float(left[0][0]), float(left[1][0]), float(right[0][0]), float(right[1][0]))


def measured_shifts_by_calibration(db, media_id: str,
                                   with_xs: bool = False) -> Dict[str, Dict[tuple, float]]:
    """Écarts gauche/droite des poissons mesurés d'une prise (vue gauche
    `media_id`), rangés par empreinte de la calibration de leurs vues
    rectifiées : `{calibration_sha256: {("mesure", ann_id): écart}}`. Avec
    `with_xs`, la clé porte aussi `rectified_xs` : `("mesure", ann_id, xs)`.

    Lus hors du fil de l'interface à l'ouverture d'une prise, choisis au
    moment de servir : la calibration d'une prise se charge après ses vidéos
    et peut changer sans elles (`fish_controller._stored_prise_shifts`).
    Seules comptent les mesures dont les points sont ceux de leur longueur ;
    un écart nul ou négatif est écarté, comme à la mesure.
    """
    from sqlalchemy import select

    from .models import SpatialAnnotation

    out: Dict[str, Dict[tuple, float]] = {}
    if not media_id:
        return out
    rows = db.execute(
        select(SpatialAnnotation.id, SpatialAnnotation.measurement_mm,
               getattr(SpatialAnnotation, POINTS_COLUMN))
        .where(SpatialAnnotation.media_id == str(media_id))
        .where(SpatialAnnotation.measurement_mm.isnot(None))
    ).all()
    for ann_id, mm, text in rows:
        points = stored_points(mm, text)["points"]
        if points is None:
            continue
        shift = rectified_shift_px(points)
        if shift is not None and shift > 0:
            sha = str(points.get("calibration_sha256") or "")
            key = ("mesure", str(ann_id), rectified_xs(points)) if with_xs else ("mesure", str(ann_id))
            out.setdefault(sha, {})[key] = float(shift)
    return out


def measured_prise_shifts(db, media_id: str, calibration_sha256: str = "") -> Dict[tuple, float]:
    """Écarts gauche/droite des poissons mesurés d'une prise, à verser dans
    `fish_controller._prise_shifts` à la réouverture de la prise.

    Clé : `("mesure", ann_id)`. Si `calibration_sha256` est donné, seules
    comptent les mesures posées sur la vue rectifiée de cette calibration (une
    autre calibration donne d'autres vues rectifiées, donc un autre écart).
    """
    grouped = measured_shifts_by_calibration(db, media_id)
    if calibration_sha256:
        return dict(grouped.get(calibration_sha256, {}))
    out: Dict[tuple, float] = {}
    for shifts in grouped.values():
        out.update(shifts)
    return out


# ── Revoir et recalculer ────────────────────────────────────────────────────

def _stereo_rectify(matrices: Dict[str, Any], image_size: Tuple[int, int]):
    import cv2

    # alpha=0 : le réglage de toute l'application (rectify._build_maps).
    return cv2.stereoRectify(
        matrices["mtx1"], matrices["dist1"], matrices["mtx2"], matrices["dist2"],
        (int(image_size[0]), int(image_size[1])), matrices["R"], matrices["T"], alpha=0)


def rectify_raw_points(points: Dict[str, Any], matrices: Dict[str, Any]) -> Dict[str, list]:
    """Les points bruts portés dans les vues rectifiées d'une calibration
    (celle de `matrices` : mtx1, dist1, mtx2, dist2, R, T)."""
    import cv2
    import numpy as np

    size = tuple(points.get("image_size") or (0, 0))
    r1, r2, p1, p2, *_ = _stereo_rectify(matrices, size)
    out = {}
    for view, mtx, dist, rot, proj in (("left", "mtx1", "dist1", r1, p1),
                                       ("right", "mtx2", "dist2", r2, p2)):
        pts = np.asarray(points["raw"][view], dtype=np.float64).reshape(-1, 1, 2)
        rect = cv2.undistortPoints(pts, matrices[mtx], matrices[dist], R=rot, P=proj)
        out[view] = [[float(x), float(y)] for x, y in rect.reshape(-1, 2)]
    out["P1"], out["P2"] = p1, p2
    return out


def recompute_length_mm(points: Dict[str, Any], matrices: Dict[str, Any]) -> float:
    """Longueur A→B recalculée depuis les points bruts avec une calibration
    (`matrices`), par la même triangulation que la mesure à l'écran."""
    import cv2
    import numpy as np

    rect = rectify_raw_points(points, matrices)
    ends = []
    for index in range(2):
        left = np.asarray([[rect["left"][index][0]], [rect["left"][index][1]]], dtype=np.float64)
        right = np.asarray([[rect["right"][index][0]], [rect["right"][index][1]]], dtype=np.float64)
        hom = cv2.triangulatePoints(rect["P1"], rect["P2"], left, right)
        ends.append(hom[:3, 0] / float(hom[3, 0]))
    return float(np.linalg.norm(ends[1] - ends[0]))


# ── Exports ─────────────────────────────────────────────────────────────────

CSV_POINT_FIELDS = [
    f"point_{label.lower()}_{view}_{axis}"
    for view in VIEWS for label in LABELS for axis in ("x", "y")
]
CSV_FIELDS = ["measurement_points_status", *CSV_POINT_FIELDS,
              "points_left_frame_index", "points_right_frame_index", "measurement_points_json"]

CSV_DESCRIPTIONS = {
    "measurement_points_status": (
        "stored : points A et B gardés avec cette longueur ; not_stored : mesure enregistrée "
        "avant que l'application garde les points (07/12/2026) ; other_length : longueur changée "
        "sans nouveaux points ; vide sans longueur"),
    "points_left_frame_index": "Image absolue de la vidéo gauche où les points ont été posés",
    "points_right_frame_index": "Image absolue de la vidéo droite où les points ont été posés",
    "measurement_points_json": (
        "Points complets : raw (image source), rectified (vue rectifiée), calibration_sha256 "
        "de la calibration de ces vues, taille d'image et longueur obtenue"),
}
for _view, _word in (("left", "gauche"), ("right", "droite")):
    for _label in LABELS:
        for _axis in ("x", "y"):
            CSV_DESCRIPTIONS[f"point_{_label.lower()}_{_view}_{_axis}"] = (
                f"Point {_label}, vue {_word}, coordonnée {_axis} en pixels de l'image source "
                f"(non rectifiée) ; vide sans points")


def csv_values(length_mm: Any, points_json: Any) -> Dict[str, Any]:
    """Colonnes des points d'une mesure pour `session.csv`."""
    read = stored_points(length_mm, points_json)
    out: Dict[str, Any] = {key: None for key in CSV_FIELDS}
    out["measurement_points_status"] = read["status"]
    points = read["points"]
    if points is None:
        return out
    for view in VIEWS:
        for index, label in enumerate(LABELS):
            x, y = points["raw"][view][index]
            out[f"point_{label.lower()}_{view}_x"] = x
            out[f"point_{label.lower()}_{view}_y"] = y
    out["points_left_frame_index"] = points.get("left_frame_index")
    out["points_right_frame_index"] = points.get("right_frame_index")
    out["measurement_points_json"] = json.dumps(points, ensure_ascii=False)
    return out


COCO_KEYPOINT_NAMES = ["A", "B"]
COCO_SKELETON = [[1, 2]]


def left_keypoints(points: Optional[Dict[str, Any]], image_space: str, *,
                   image_size: Optional[Tuple[int, int]] = None,
                   calibration_sha256: str = "",
                   matrices_loader=None) -> Optional[list]:
    """Points A et B de la vue gauche dans l'espace de l'image exportée, ou None.

    `image_space` « raw » : les points bruts. Rectifiée : les points posés à
    l'écran si la calibration de l'image est la leur (même empreinte), sinon
    les points bruts portés dans cette calibration (`matrices_loader()` rend
    ses matrices) ; None si rien de sûr ne peut être dit.
    """
    if points is None:
        return None
    if image_space == "raw":
        left = points["raw"]["left"]
    else:
        rect = (points.get("rectified") or {}).get("left")
        if rect and calibration_sha256 and points.get("calibration_sha256") == calibration_sha256:
            left = rect
        elif matrices_loader is not None:
            try:
                left = rectify_raw_points(points, matrices_loader())["left"]
            except Exception:  # noqa: BLE001 - calibration illisible : rien plutôt que faux
                return None
        else:
            return None
    stored = points.get("image_size") or []
    sx = sy = 1.0
    if image_size and len(stored) == 2 and stored[0] and stored[1]:
        sx = float(image_size[0]) / float(stored[0])
        sy = float(image_size[1]) / float(stored[1])
    return [[float(x) * sx, float(y) * sy] for x, y in left]


def coco_fields(keypoints: Optional[Iterable[Sequence[float]]]) -> Dict[str, Any]:
    """`keypoints` et `num_keypoints` d'une annotation COCO (A puis B)."""
    if not keypoints:
        return {"keypoints": [0, 0, 0, 0, 0, 0], "num_keypoints": 0}
    flat: list = []
    for x, y in keypoints:
        flat.extend([round(float(x), 2), round(float(y), 2), 2])
    return {"keypoints": flat, "num_keypoints": 2}
