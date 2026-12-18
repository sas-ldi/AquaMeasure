"""Provenance de calibration - quelle géométrie a produit quelles boîtes.

Avant cette table, le profil actif ne vivait que sur disque
(`camera_parameters/active_profile.txt` + les `.npy`) : rien en base ne disait
avec quelle calibration une boîte avait été tracée. Une recalibration
invalidait donc silencieusement tout l'historique, sans qu'aucun contrôle ne
puisse le détecter a posteriori.

Règle structurante : **une calibration = un sha256**. Le condensé porte le jeu
complet de `.npy` (cf. `rectify.CALIB_FILES`), donc deux sessions calibrées à
l'identique partagent une seule ligne, et le moindre recalibrage en crée une
nouvelle.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import CaptureSession, Calibration, MediaAsset, SessionCalibration, SessionMediaPair

# Calibration par défaut d'une session : la 1, celle de `sessions.calibration_id`
# (dossier `calibration/`). Les suivantes vivent dans `session_calibrations`.
DEFAULT_NUMBER = 1
CALIBRATION_LABEL = "Calibration {number}"
# Prise qui garde une calibration qu'aucune calibration de la session ne porte
# plus (mesurée avant une recalibration, ou venue d'une autre session).
OLD_CALIBRATION_LABEL = "Calibration d'origine"


def find_by_sha256(db: Session, sha256: Optional[str]) -> Optional[Calibration]:
    """Calibration déjà enregistrée pour ce condensé, ou None."""
    sha = (sha256 or "").strip()
    if not sha:
        return None
    return db.scalar(select(Calibration).where(Calibration.sha256 == sha))


def register_calibration(
    db: Session,
    *,
    profile_name: str,
    sha256: str,
    alpha: Optional[float] = None,
    image_width: Optional[int] = None,
    image_height: Optional[int] = None,
    baseline_mm: Optional[float] = None,
    stereo_rmse: Optional[float] = None,
    calibration_id: Optional[str] = None,
) -> Optional[Calibration]:
    """Retrouve (par sha256) ou enregistre la calibration ; None sans condensé.

    Le dédoublonnage est fait ici **et** garanti par l'index unique sur
    `sha256` : deux appels concurrents ne peuvent pas créer deux lignes.

    Une ligne existante n'est complétée que sur ses champs vides : on ne
    réécrit jamais une taille d'image ou une RMSE déjà connues sous une session
    qui s'en sert.
    """
    sha = (sha256 or "").strip()
    if not sha:
        return None

    existing = find_by_sha256(db, sha)
    if existing is not None:
        if image_width and not existing.image_width:
            existing.image_width = int(image_width)
        if image_height and not existing.image_height:
            existing.image_height = int(image_height)
        if baseline_mm is not None and existing.baseline_mm is None:
            existing.baseline_mm = float(baseline_mm)
        if stereo_rmse is not None and existing.stereo_rmse is None:
            existing.stereo_rmse = float(stereo_rmse)
        if alpha is not None and existing.alpha is None:
            existing.alpha = float(alpha)
        db.flush()
        return existing

    row = Calibration(
        id=calibration_id or str(uuid.uuid4()),
        profile_name=(profile_name or "").strip() or "classic",
        sha256=sha,
        alpha=None if alpha is None else float(alpha),
        image_width=int(image_width) if image_width else None,
        image_height=int(image_height) if image_height else None,
        baseline_mm=None if baseline_mm is None else float(baseline_mm),
        stereo_rmse=None if stereo_rmse is None else float(stereo_rmse),
    )
    db.add(row)
    db.flush()
    return row


def register_active_calibration(
    db: Session,
    *,
    image_width: Optional[int] = None,
    image_height: Optional[int] = None,
    stereo_rmse: Optional[float] = None,
) -> Optional[Calibration]:
    """Enregistre le profil de calibration **actif** sur disque, ou None.

    `stereo_rmse` peut être imposé par l'appelant (l'application Qt le connaît
    déjà via `paths.stereo_rmse_if_exists`) ; à défaut il est relu dans le
    profil.
    """
    from .rectify import load_calibration_profile

    calib = load_calibration_profile()
    if calib is None:
        return None
    summary = calib.summary()
    return register_calibration(
        db,
        profile_name=summary["profile_name"],
        sha256=summary["calibration_sha256"],
        alpha=summary.get("alpha"),
        image_width=image_width,
        image_height=image_height,
        baseline_mm=summary.get("baseline_mm"),
        stereo_rmse=stereo_rmse if stereo_rmse is not None else summary.get("stereo_rmse"),
    )


def calibration_as_dict(row: Optional[Calibration]) -> Dict[str, Any]:
    if row is None:
        return {}
    return {
        "calibration_id": row.id,
        "profile_name": row.profile_name,
        "sha256": row.sha256,
        "alpha": row.alpha,
        "image_width": row.image_width,
        "image_height": row.image_height,
        "baseline_mm": row.baseline_mm,
        "stereo_rmse": row.stereo_rmse,
    }


def calibration_label(number: int) -> str:
    """« Calibration 2 » ; « Calibration d'origine » pour 0 (voir plus haut)."""
    return CALIBRATION_LABEL.format(number=int(number)) if int(number) > 0 else OLD_CALIBRATION_LABEL


def session_calibration_slots(db: Session, session_id: str) -> List[Dict[str, Any]]:
    """Calibrations de la session, la 1 d'abord : numéro, identifiant, empreinte,
    taille d'image et erreur connues en base (vides tant que non calibrée)."""
    capture = db.get(CaptureSession, session_id)
    if capture is None:
        return []

    def entry(number: int, calibration_id: Optional[str], sha: Optional[str]) -> Dict[str, Any]:
        row = db.get(Calibration, calibration_id) if calibration_id else None
        return {
            "number": number,
            "label": calibration_label(number),
            "default": number == DEFAULT_NUMBER,
            "calibration_id": calibration_id or "",
            "sha256": (row.sha256 if row is not None else (sha or "")) or "",
            "image_width": row.image_width if row is not None else None,
            "image_height": row.image_height if row is not None else None,
            "stereo_rmse": row.stereo_rmse if row is not None else None,
        }

    out = [entry(DEFAULT_NUMBER, capture.calibration_id, capture.calibration_sha256)]
    for row in db.scalars(
        select(SessionCalibration)
        .where(SessionCalibration.session_id == session_id)
        .order_by(SessionCalibration.number)
    ):
        out.append(entry(int(row.number), row.calibration_id, None))
    return out


def slot_number_for(slots: List[Dict[str, Any]], calibration_id: Optional[str],
                    sha256: Optional[str] = None) -> int:
    """Numéro de la calibration de la session que suit une prise.

    Même identifiant (ou même empreinte) : la plus petite gagne (deux
    calibrations identiques). Sans calibration : la 1 (celle par défaut).
    Calibration inconnue de la session : 0 (« Calibration d'origine »).
    """
    if not calibration_id and not sha256:
        return DEFAULT_NUMBER
    for slot in slots:
        if calibration_id and slot["calibration_id"] == calibration_id:
            return int(slot["number"])
    for slot in slots:
        if sha256 and slot["sha256"] == sha256:
            return int(slot["number"])
    return 0


def add_session_calibration(db: Session, session_id: str) -> int:
    """Ajoute une calibration (autre réglage des caméras) ; rend son numéro."""
    if db.get(CaptureSession, session_id) is None:
        raise ValueError("Session introuvable")
    current = db.scalar(
        select(func.max(SessionCalibration.number)).where(SessionCalibration.session_id == session_id)
    )
    number = max(DEFAULT_NUMBER, int(current or DEFAULT_NUMBER)) + 1
    db.add(SessionCalibration(id=str(uuid.uuid4()), session_id=session_id, number=number))
    db.flush()
    return number


def _pairs_following(db: Session, session_id: str, calibration_id: Optional[str]) -> List[SessionMediaPair]:
    if not calibration_id:
        return []
    return list(db.scalars(
        select(SessionMediaPair).where(
            SessionMediaPair.session_id == session_id,
            SessionMediaPair.calibration_id == calibration_id,
        )
    ))


def remove_session_calibration(db: Session, session_id: str, number: int) -> bool:
    """Retire une calibration ajoutée (jamais la 1) qu'aucune prise ne suit."""
    if int(number) <= DEFAULT_NUMBER:
        raise ValueError("La calibration 1 est celle de la session : elle ne se retire pas")
    row = db.scalar(select(SessionCalibration).where(
        SessionCalibration.session_id == session_id, SessionCalibration.number == int(number)))
    if row is None:
        return False
    users = _pairs_following(db, session_id, row.calibration_id)
    if users:
        raise ValueError(
            f"La {calibration_label(number).lower()} sert à {len(users)} "
            f"prise{'s' if len(users) > 1 else ''} : changez d'abord leur calibration"
        )
    db.delete(row)
    db.flush()
    return True


def apply_calibration_to_pair(db: Session, pair: SessionMediaPair,
                              calibration: Optional[Calibration]) -> None:
    """Écrit la calibration sur la prise et sur ses deux vidéos (exports)."""
    pair.calibration_id = calibration.id if calibration is not None else None
    pair.calibration_profile = calibration.profile_name if calibration is not None else None
    pair.calibration_sha256 = calibration.sha256 if calibration is not None else None
    for media_id in (pair.left_media_id, pair.right_media_id):
        media = db.get(MediaAsset, media_id) if media_id else None
        if media is not None:
            media.calibration_id = pair.calibration_id


def set_slot_calibration(db: Session, session_id: str, number: int,
                         calibration_id: Optional[str]) -> List[str]:
    """Pose la calibration calculée de la calibration `number` (≥ 2).

    Les prises non mesurées qui suivaient l'ancienne calibration de ce numéro
    prennent la nouvelle ; une prise mesurée garde la sienne (ses mesures ont
    été faites avec). Rend les identifiants des prises qui la suivent.
    """
    from .sessions import pair_has_lengths

    row = db.scalar(select(SessionCalibration).where(
        SessionCalibration.session_id == session_id, SessionCalibration.number == int(number)))
    if row is None:
        raise ValueError(f"{calibration_label(number)} introuvable dans la session")
    old = row.calibration_id
    row.calibration_id = calibration_id
    calibration = db.get(Calibration, calibration_id) if calibration_id else None
    moved: List[str] = []
    if old and old != calibration_id:
        for pair in _pairs_following(db, session_id, old):
            if pair_has_lengths(db, pair):
                continue
            apply_calibration_to_pair(db, pair, calibration)
            moved.append(pair.id)
    db.flush()
    return moved


def set_pair_calibration(db: Session, pair_id: str, calibration_id: Optional[str]) -> SessionMediaPair:
    """Change la calibration d'une prise, seulement tant qu'elle n'a aucune mesure.

    Une mesure ne change jamais en silence (D17) : une prise mesurée garde la
    calibration de ses mesures (`TakeHasMeasurementsError`).
    """
    from .sessions import TakeHasMeasurementsError, pair_has_lengths

    pair = db.get(SessionMediaPair, pair_id)
    if pair is None:
        raise ValueError("Prise introuvable")
    if (pair.calibration_id or None) == (calibration_id or None):
        return pair
    if pair_has_lengths(db, pair):
        raise TakeHasMeasurementsError(MEASURED_KEEPS_TEXT)
    calibration = db.get(Calibration, calibration_id) if calibration_id else None
    if calibration_id and calibration is None:
        raise ValueError("Calibration introuvable")
    apply_calibration_to_pair(db, pair, calibration)
    db.flush()
    return pair


# Refus de `set_pair_calibration` : la même phrase dans le menu de la prise.
MEASURED_KEEPS_TEXT = (
    "Prise mesurée : elle garde la calibration de ses mesures. Pour une autre, "
    "retirez d'abord ses poissons dans Mesure."
)


__all__ = [
    "CALIBRATION_LABEL",
    "DEFAULT_NUMBER",
    "MEASURED_KEEPS_TEXT",
    "OLD_CALIBRATION_LABEL",
    "add_session_calibration",
    "apply_calibration_to_pair",
    "calibration_label",
    "remove_session_calibration",
    "session_calibration_slots",
    "set_pair_calibration",
    "set_slot_calibration",
    "slot_number_for",
    "calibration_as_dict",
    "find_by_sha256",
    "register_active_calibration",
    "register_calibration",
]
