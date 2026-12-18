"""Sessions de terrain - une session contient plusieurs prises stéréo.

Avant cette table, une « session » n'existait que comme quatre colonnes de
métadonnées posées sur un média (`media_assets.site`, `session_title`, `notes`,
`session_date`) - jamais remplies, sans rôle gauche/droite, sans lien de paire.
Impossible dans ces conditions de préparer une sortie terrain à l'avance ni de
rouvrir une session d'un clic.

Deux points structurants :

- une session **planifiée** n'a pas encore de prise : on prépare la sortie ;
- chaque prise garde sa paire, sa synchro et sa calibration propres ;
- les anciennes colonnes de `sessions` pointent vers la dernière paire pour
  préserver la compatibilité avec les versions précédentes.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from sqlalchemy import event, inspect as sa_inspect

from .models import (
    Calibration,
    CaptureSession,
    FrameAbundance,
    MediaAsset,
    SessionCalibration,
    SessionExport,
    SessionMediaFolder,
    SessionMediaPair,
    SpatialAnnotation,
    Track,
)

STATUS_PLANNED = "planned"
STATUS_ACTIVE = "active"
STATUS_DONE = "done"
STATUS_EXPORTED = "exported"

STATUSES = (STATUS_PLANNED, STATUS_ACTIVE, STATUS_DONE, STATUS_EXPORTED)

STATUS_LABELS: Dict[str, str] = {
    STATUS_PLANNED: "À venir",
    STATUS_ACTIVE: "En cours",
    STATUS_DONE: "Terminée",
    STATUS_EXPORTED: "Exportée",
}

# Ordre d'affichage : ce qui reste à faire d'abord.
_STATUS_ORDER = {status: i for i, status in enumerate(STATUSES)}

# Brouillon : la session créée d'office quand des poissons sont enregistrés
# sans session ouverte. Il se reconnaît à son identifiant, que personne ne
# peut renommer, et jamais à son seul nom : une vraie session renommée
# « Brouillon du ... » ne doit pas recevoir de prises. Aucune colonne neuve :
# le modèle n'a pas de champ dédié (à proposer à l'équipe qui tient
# `models.py` : `sessions.kind`).
DRAFT_ID_PREFIX = "brouillon-"


def new_draft_id() -> str:
    """Identifiant d'un brouillon neuf : le marqueur, puis un UUID."""
    return f"{DRAFT_ID_PREFIX}{uuid.uuid4()}"


def is_draft_id(session_id: Optional[str]) -> bool:
    return str(session_id or "").startswith(DRAFT_ID_PREFIX)

_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
    "%d/%m/%Y",
)


def parse_date(value: Any) -> Optional[datetime]:
    """Date de session tolérante à la saisie (ISO, `JJ/MM/AAAA`, avec heure)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    for candidate in (text, text[:19].replace("T", " "), text[:10]):
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt)
            except ValueError:
                continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def date_iso(value: Optional[datetime]) -> str:
    if value is None:
        return ""
    return value.isoformat(sep=" ", timespec="seconds")


def status_label(status: Optional[str]) -> str:
    return STATUS_LABELS.get((status or "").strip(), STATUS_LABELS[STATUS_PLANNED])


def is_due_to_start(status: Optional[str], session_date: Any, today: Any = None) -> bool:
    """Une session « À venir » dont le jour est arrivé (aujourd'hui ou passé).

    Au premier travail réel (vidéos de la mire chargées, prise ajoutée), une
    telle session passe « En cours » : la laisser « À venir » la classait
    parmi les sorties à préparer alors qu'on est en train de la traiter. Une
    session datée d'un jour futur reste « À venir » (préparation anticipée).
    """
    if (status or "").strip() != STATUS_PLANNED:
        return False
    when = parse_date(session_date)
    if when is None:
        return True
    day = parse_date(today) if today is not None else datetime.now()
    if day is None:
        day = datetime.now()
    return when.date() <= day.date()


def _record_export_stamps(db: Session, _flush_context: Any, _instances: Any) -> None:
    """Date du passage d'une session à « Exportée » (`session_exports`).

    Le noyau d'export pose le statut lui-même (`export_core`) : ce crochet de
    la base note le moment, sans toucher aux exporteurs. Une session déjà
    exportée qui a changé depuis repasse « En cours » (`reopen_modified_exports`),
    l'export suivant la remet « Exportée » et la date suit. Une suppression ne
    laisse aucune date : un poisson ou un événement retiré d'une session
    exportée la repasse « En cours » ici, au moment même.
    """
    _reopen_on_deletions(db)
    for obj in list(db.dirty):
        if not isinstance(obj, CaptureSession) or obj.status != STATUS_EXPORTED:
            continue
        if not sa_inspect(obj).attrs.status.history.has_changes():
            continue
        with db.no_autoflush:
            stamp = db.get(SessionExport, obj.id)
        now = datetime.utcnow()
        if stamp is None:
            db.add(SessionExport(session_id=obj.id, exported_at=now))
        else:
            stamp.exported_at = now


def _deleted_media_id(db: Session, obj: Any) -> Optional[str]:
    """Vidéo d'un poisson ou d'un événement supprimé (None : autre chose)."""
    from .fish_events import FishEvent
    from .models import SpatialBehaviorFlag, TemporalEvent

    if isinstance(obj, (SpatialAnnotation, FishEvent)):
        return obj.media_id
    if isinstance(obj, TemporalEvent):
        track = db.get(Track, obj.track_id) if obj.track_id else None
        return track.media_id if track is not None else None
    if isinstance(obj, SpatialBehaviorFlag):
        ann = db.get(SpatialAnnotation, obj.spatial_annotation_id)
        return ann.media_id if ann is not None else None
    return None


def _reopen_on_deletions(db: Session) -> None:
    """Session exportée dont un poisson ou un événement part : « En cours » (F7)."""
    if not db.deleted:
        return
    with db.no_autoflush:
        media_ids = {m for m in (_deleted_media_id(db, obj) for obj in list(db.deleted)) if m}
        for media_id in media_ids:
            capture = find_session_for_media(db, media_id)
            if capture is not None and capture.status == STATUS_EXPORTED:
                capture.status = STATUS_ACTIVE
                capture.updated_at = datetime.utcnow()


event.listen(Session, "before_flush", _record_export_stamps)


def last_modification(db: Session, media_ids: List[str]) -> Optional[datetime]:
    """Dernier poisson posé ou corrigé, ou dernier événement posé, sur ces vidéos."""
    if not media_ids:
        return None
    from .fish_events import FishEvent

    stamps = list(db.execute(
        select(func.max(SpatialAnnotation.created_at), func.max(SpatialAnnotation.updated_at))
        .where(SpatialAnnotation.media_id.in_(media_ids))
    ).one())
    try:
        stamps.append(db.scalar(
            select(func.max(FishEvent.created_at)).where(FishEvent.media_id.in_(media_ids))
        ))
    except Exception:  # noqa: BLE001 - table absente d'une base ancienne
        pass
    known = [s for s in stamps if isinstance(s, datetime)]
    return max(known) if known else None


def reopen_modified_exports(db: Session) -> List[str]:
    """Sessions « Exportées » modifiées depuis leur export : « En cours » (F7).

    Un poisson ajouté ou corrigé, ou un événement posé, après l'export rend
    l'export incomplet : la session ne doit plus dire « Exportée ». Sans date
    d'export notée (base d'avant le 07/12/2026), la date de modification de
    la session, que l'export pose, en tient lieu. Rend les sessions rouvertes.
    """
    reopened: List[str] = []
    for capture in db.scalars(select(CaptureSession).where(CaptureSession.status == STATUS_EXPORTED)):
        stamp_row = db.get(SessionExport, capture.id)
        stamp = stamp_row.exported_at if stamp_row is not None else capture.updated_at
        newest = last_modification(db, session_media_ids(db, capture))
        if stamp is None or newest is None or newest <= stamp:
            continue
        capture.status = STATUS_ACTIVE
        capture.updated_at = datetime.utcnow()
        reopened.append(capture.id)
    if reopened:
        db.flush()
    return reopened


def _require(text: Any, field_label: str) -> str:
    value = str(text or "").strip()
    if not value:
        raise ValueError(f"{field_label} est obligatoire")
    return value


def create_session(
    db: Session,
    *,
    name: str,
    site: str,
    session_date: Any,
    operator: Optional[str] = None,
    notes: Optional[str] = None,
    status: str = STATUS_PLANNED,
    left_media_id: Optional[str] = None,
    right_media_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> CaptureSession:
    """Crée une session. **Site et date sont obligatoires** (règle produit).

    Sans lieu ni date, une observation n'est pas exploitable en écologie et ne
    peut être ni retrouvée ni publiée : la contrainte est posée ici, à
    l'écriture, pas seulement dans le formulaire.
    """
    site = _require(site, "Le lieu (site)")
    when = parse_date(session_date)
    if when is None:
        raise ValueError("La date de la session est obligatoire (AAAA-MM-JJ)")
    if status not in STATUSES:
        raise ValueError(f"Statut inconnu : {status}")
    label = str(name or "").strip() or f"{site} - {when:%Y-%m-%d}"

    row = CaptureSession(
        id=session_id or str(uuid.uuid4()),
        name=label,
        site=site,
        session_date=when,
        operator=(operator or "").strip() or None,
        status=status,
        left_media_id=left_media_id,
        right_media_id=right_media_id,
        notes=(notes or "").strip() or None,
    )
    db.add(row)
    db.flush()
    return row


def update_session(db: Session, session_id: str, **fields: Any) -> Optional[CaptureSession]:
    """Met à jour une session. Un champ absent n'est pas touché."""
    row = db.get(CaptureSession, session_id)
    if row is None:
        return None
    if "name" in fields and str(fields["name"] or "").strip():
        row.name = str(fields["name"]).strip()
    if "site" in fields:
        row.site = _require(fields["site"], "Le lieu (site)")
    if "session_date" in fields:
        when = parse_date(fields["session_date"])
        if when is None:
            raise ValueError("La date de la session est obligatoire (AAAA-MM-JJ)")
        row.session_date = when
    if "operator" in fields:
        row.operator = str(fields["operator"] or "").strip() or None
    if "notes" in fields:
        row.notes = str(fields["notes"] or "").strip() or None
    if "status" in fields and fields["status"]:
        status = str(fields["status"])
        if status not in STATUSES:
            raise ValueError(f"Statut inconnu : {status}")
        row.status = status
    for key in ("calibration_profile", "calibration_sha256", "calibration_id",
                "frame_offset"):
        if key in fields:
            setattr(row, key, fields[key])
    # Rattacher un média passe par `attach_media_pair` : c'est là que vit la
    # garde d'unicité média↔session, on ne la contourne pas par un update.
    for key in ("left_media_id", "right_media_id"):
        if key in fields:
            assert_media_free(
                db, fields[key], session_id=row.id,
                role="vidéo gauche" if key.startswith("left") else "vidéo droite",
            )
            setattr(row, key, fields[key])
    row.updated_at = datetime.utcnow()
    db.flush()
    return row


class MediaAlreadyAttachedError(ValueError):
    """Un média est déjà rattaché à une autre session.

    Décision superviseur (2026-08-17) : un même média n'appartient qu'à **une
    seule** session. Sans cette règle, le même fichier pouvait être annoté sous
    deux sessions aux offsets de synchro différents - les annotations des deux
    univers désignant alors des images différentes du même film.
    """


def _media_label(db: Session, media_id: str) -> str:
    media = db.get(MediaAsset, media_id)
    return Path(media.rel_path).name if media is not None else media_id


def assert_media_free(
    db: Session,
    media_id: Optional[str],
    *,
    session_id: str,
    role: str = "vidéo",
) -> None:
    """Refuse d'attacher un média déjà pris par une autre session."""
    if not media_id:
        return
    owner = find_session_for_media(db, media_id)
    if owner is None or owner.id == session_id:
        return
    raise MediaAlreadyAttachedError(
        f"La {role} « {_media_label(db, media_id)} » appartient déjà à la "
        f"session « {owner.name} » ({owner.site}, {date_iso(owner.session_date)[:10]}). "
        "Un même média ne peut appartenir qu'à une seule session : ouvrez "
        "cette session-là, ou détachez-en la vidéo avant."
    )


def take_number(position: Any) -> int:
    """Numéro d'une prise : sa position figée à l'ajout, plus un.

    Il ne change jamais (F12, 07/12/2026) : retirer ou déplacer une prise
    laisse un trou visible plutôt que de renuméroter les suivantes. C'est
    aussi le `pair_number` des exports.
    """
    return int(position or 0) + 1


# Nom libre d'une prise : borné, sur une ligne (barre, listes, bilan).
TAKE_NAME_MAX = 60
# Entre le nom d'une prise et l'heure de début de sa vidéo.
TAKE_TIME_SEPARATOR = " · "
TAKE_TIME_FORMAT = "%H:%M"


def clean_take_name(name: Any) -> str:
    """Nom saisi, sur une ligne et borné ; "" rend la prise à son numéro."""
    return " ".join(str(name or "").split())[:TAKE_NAME_MAX].strip()


def take_start_text(started_at: Any) -> str:
    """« 08:52 » : l'heure de début de la vidéo, "" si elle n'est pas connue."""
    when = parse_date(started_at) if started_at else None
    return when.strftime(TAKE_TIME_FORMAT) if when is not None else ""


def take_label(position: Any, name: Any = "", started_at: Any = None) -> str:
    """Nom d'une prise, le même partout : « Prise 3 · 08:52 ».

    « Prise 3 » vient du bilan (`session_summary.take_label`) ; un nom donné
    le remplace, l'heure de début de la vidéo reste ajoutée quand elle est
    connue (elle départage deux prises du même nom).
    """
    from .session_summary import take_label as summary_label

    base = clean_take_name(name) or summary_label(int(position or 0))
    hour = take_start_text(started_at)
    return f"{base}{TAKE_TIME_SEPARATOR}{hour}" if hour else base


def pair_label(pair: SessionMediaPair) -> str:
    """Nom affiché d'une prise enregistrée (`take_label`)."""
    return take_label(pair.position, getattr(pair, "name", ""), getattr(pair, "started_at", None))


def rename_media_pair(db: Session, pair_id: str, name: Any) -> Optional[CaptureSession]:
    """Nomme une prise ; un nom vide lui rend son numéro. None : prise partie."""
    pair = db.get(SessionMediaPair, pair_id)
    if pair is None:
        return None
    pair.name = clean_take_name(name) or None
    pair.updated_at = datetime.utcnow()
    db.flush()
    return db.get(CaptureSession, pair.session_id)


def set_pair_start(db: Session, pair_id: str, started_at: Optional[datetime]) -> bool:
    """Retient l'heure de début de la vidéo d'une prise ; vrai si elle change."""
    pair = db.get(SessionMediaPair, pair_id)
    if pair is None or pair.started_at == started_at:
        return False
    pair.started_at = started_at
    db.flush()
    return True


def label_summary_takes(db: Session, summary: Dict[str, Any]) -> Dict[str, Any]:
    """Pose le nom des prises (`pair_label`) sur un bilan, prises et poissons.

    Bilan de plusieurs sessions : ``take_label`` y est le nom de la session,
    le nom de la prise est dans ``pair_label``.
    """
    labels: Dict[str, str] = {}

    def label_of(pair_id: Any) -> str:
        key = str(pair_id or "")
        if key and key not in labels:
            pair = db.get(SessionMediaPair, key)
            labels[key] = pair_label(pair) if pair is not None else ""
        return labels.get(key, "")

    for take in summary.get("takes") or []:
        label = label_of(take.get("pair_id"))
        if label:
            take["label"] = label
    for fish in summary.get("fish") or []:
        label = label_of(fish.get("pair_id"))
        if label:
            fish["pair_label" if "pair_label" in fish else "take_label"] = label
    return summary


def media_pairs(db: Session, session_id: str) -> List[SessionMediaPair]:
    """Prises d'une session dans leur ordre d'ajout."""
    return list(db.scalars(
        select(SessionMediaPair)
        .where(SessionMediaPair.session_id == session_id)
        .order_by(SessionMediaPair.position, SessionMediaPair.created_at)
    ))


def session_media_ids(db: Session, session_or_id: CaptureSession | str) -> List[str]:
    """Tous les médias d'une session, sans doublon et dans l'ordre des prises."""
    session_id = (
        session_or_id.id
        if isinstance(session_or_id, CaptureSession)
        else str(session_or_id)
    )
    out: List[str] = []
    seen: set[str] = set()
    for pair in media_pairs(db, session_id):
        for media_id in (pair.left_media_id, pair.right_media_id):
            if media_id and media_id not in seen:
                seen.add(media_id)
                out.append(media_id)
    # Compatibilité défensive pour une base partiellement migrée.
    row = db.get(CaptureSession, session_id)
    if row is not None:
        for media_id in (row.left_media_id, row.right_media_id):
            if media_id and media_id not in seen:
                seen.add(media_id)
                out.append(media_id)
    return out


def session_annotations_query(db: Session, session_or_id: CaptureSession | str):
    """Les observations d'une session : toutes celles de ses vidéos, quel que
    soit le projet de la vidéo, sans plafond. LA règle de comptage : le bilan
    (`session_summary`), le registre (`fish_annotate.list_observations`) et
    la page Données la lisent ; rend None pour une session sans vidéo."""
    from .models import SpatialAnnotation

    media_ids = session_media_ids(db, session_or_id)
    if not media_ids:
        return None
    return select(SpatialAnnotation).where(SpatialAnnotation.media_id.in_(media_ids))


def session_operator(db: Session, session_or_id: CaptureSession | str) -> str:
    """Opérateur d'une session pour les exports.

    Celui de la session (l'annotateur identifié à sa création), sinon
    l'annotateur ou les annotateurs qui ont écrit ses observations, dans
    l'ordre où ils sont arrivés (« Alice ; Bruno »). Vide si personne ne
    s'est identifié : aucun nom n'est inventé.
    """
    from .models import SpatialAnnotation

    row = (session_or_id if isinstance(session_or_id, CaptureSession)
           else db.get(CaptureSession, str(session_or_id)))
    if row is None:
        return ""
    if (row.operator or "").strip():
        return row.operator.strip()
    query = session_annotations_query(db, row)
    if query is None:
        return ""
    authors = db.scalars(
        query.with_only_columns(SpatialAnnotation.author)
        .where(SpatialAnnotation.author.isnot(None))
        .order_by(SpatialAnnotation.created_at, SpatialAnnotation.id)
    ).all()
    names: List[str] = []
    for name in authors:
        name = str(name or "").strip()
        if name and name not in names:
            names.append(name)
    return " ; ".join(names)


def pair_for_media(
    db: Session, media_id: str,
) -> Optional[SessionMediaPair | CaptureSession]:
    """Retourne la prise contenant le média.

    Une ``CaptureSession`` historique est renvoyée en repli lorsque la ligne
    ``session_media_pairs`` n'existe pas encore. Les deux modèles exposent les
    champs de paire utilisés par les appelants ; ce repli garde donc les bases
    et les imports de tests antérieurs à la migration pleinement lisibles.
    """
    if not media_id:
        return None
    pair = db.scalars(
        select(SessionMediaPair)
        .where(or_(
            SessionMediaPair.left_media_id == media_id,
            SessionMediaPair.right_media_id == media_id,
        ))
        .order_by(SessionMediaPair.updated_at.desc())
        .limit(1)
    ).first()
    if pair is not None:
        return pair
    return db.scalars(
        select(CaptureSession)
        .where(or_(
            CaptureSession.left_media_id == media_id,
            CaptureSession.right_media_id == media_id,
        ))
        .order_by(CaptureSession.updated_at.desc())
        .limit(1)
    ).first()


def attach_media_pair(
    db: Session,
    session_id: str,
    *,
    left_media_id: Optional[str],
    right_media_id: Optional[str] = None,
    frame_offset: Optional[int] = None,
    calibration_profile: Optional[str] = None,
    calibration_sha256: Optional[str] = None,
    calibration_id: Optional[str] = None,
    activate: bool = True,
    refreeze_offset: bool = False,
    sync_delta: Optional[int] = None,
) -> Optional[CaptureSession]:
    """Ajoute une prise à la session et **fige** sa synchro.

    C'est le moment où une session planifiée devient active : les deux médias
    sont connus, la synchro courante est celle qui a servi à les aligner. On la
    grave ici - plus tard, `sync_frames.npy` aura peut-être changé. La
    calibration active est enregistrée au même instant, pour la même raison.

    Lève `MediaAlreadyAttachedError` si l'une des vidéos appartient déjà à une
    autre session : la vérification a lieu **avant** toute écriture, la session
    reste donc intacte en cas de refus.
    """
    row = db.get(CaptureSession, session_id)
    if row is None:
        return None

    assert_media_free(db, left_media_id, session_id=session_id, role="vidéo gauche")
    assert_media_free(db, right_media_id, session_id=session_id, role="vidéo droite")
    if left_media_id and right_media_id and left_media_id == right_media_id:
        raise MediaAlreadyAttachedError(
            "La même vidéo est proposée comme gauche et droite : vérifiez les "
            "deux fichiers chargés."
        )

    existing = None
    for candidate in media_pairs(db, session_id):
        if (
            candidate.left_media_id == left_media_id
            and candidate.right_media_id == right_media_id
        ):
            existing = candidate
            break
    if existing is None:
        current_max = db.scalar(
            select(func.max(SessionMediaPair.position)).where(
                SessionMediaPair.session_id == session_id
            )
        )
        next_position = (int(current_max) + 1) if current_max is not None else 0
        existing = SessionMediaPair(
            id=str(uuid.uuid4()),
            session_id=session_id,
            position=next_position,
            left_media_id=left_media_id,
            right_media_id=right_media_id,
        )
        db.add(existing)
    # Une prise déjà attachée garde la synchro et la calibration figées à sa
    # première attache : rouvrir la paire ne les réécrit pas. Seul un offset
    # donné explicitement (`refreeze_offset`) remplace l'offset figé.
    if frame_offset is not None and (refreeze_offset or existing.frame_offset is None):
        existing.frame_offset = int(frame_offset)
        existing.sync_delta = None if sync_delta is None else int(sync_delta)
    calibration_written = calibration_id is not None and existing.calibration_id is None
    if calibration_profile is not None and existing.calibration_profile is None:
        existing.calibration_profile = calibration_profile
    if calibration_sha256 is not None and existing.calibration_sha256 is None:
        existing.calibration_sha256 = calibration_sha256
    if calibration_written:
        existing.calibration_id = calibration_id
    existing.updated_at = datetime.utcnow()

    # Pointeur compatible vers la prise courante.
    _point_legacy_to(row, existing, adopt_calibration=True)
    if calibration_written:
        for media_id in (left_media_id, right_media_id):
            media = db.get(MediaAsset, media_id) if media_id else None
            if media is not None:
                media.calibration_id = calibration_id
    if activate and left_media_id and row.status == STATUS_PLANNED:
        row.status = STATUS_ACTIVE
    row.updated_at = datetime.utcnow()
    db.flush()
    return row


def _point_legacy_to(
    row: CaptureSession, pair: Optional[SessionMediaPair], *, adopt_calibration: bool = False,
) -> None:
    """Recopie une prise dans les anciennes colonnes de `sessions`.

    Les colonnes de calibration de `sessions` sont la **calibration 1** de la
    session (D17) : elle ne change que par un geste explicite
    (`set_session_calibration`). Retirer, remplacer ou déplacer une prise n'y
    touche jamais ; seule l'attache d'une prise (`adopt_calibration`) remplit
    une session qui n'avait encore aucune calibration, sans jamais l'écraser.
    """
    row.left_media_id = pair.left_media_id if pair else None
    row.right_media_id = pair.right_media_id if pair else None
    row.frame_offset = pair.frame_offset if pair else None
    if adopt_calibration and pair is not None and not row.calibration_id:
        if pair.calibration_id:
            row.calibration_profile = pair.calibration_profile
            row.calibration_sha256 = pair.calibration_sha256
            row.calibration_id = pair.calibration_id
        elif pair.calibration_sha256:
            row.calibration_profile = pair.calibration_profile
            row.calibration_sha256 = pair.calibration_sha256
    row.updated_at = datetime.utcnow()


def rename_session(db: Session, session_id: str, name: Any) -> Optional[CaptureSession]:
    """Renomme la session et recopie le nom sur ses médias (exports)."""
    label = _require(name, "Le nom de la session")
    row = db.get(CaptureSession, session_id)
    if row is None:
        return None
    row.name = label
    row.updated_at = datetime.utcnow()
    for media_id in session_media_ids(db, row):
        media = db.get(MediaAsset, media_id)
        if media is not None:
            media.session_title = label
    db.flush()
    return row


def set_pair_frame_offset(
    db: Session, pair_id: str, frame_offset: Optional[int], sync_delta: Optional[int] = None,
) -> Optional[CaptureSession]:
    """Pose l'offset figé d'UNE prise (synchro validée sur son établi) et son
    décalage de synchro (droite moins gauche, None si inconnu)."""
    pair = db.get(SessionMediaPair, pair_id)
    if pair is None:
        return None
    pair.frame_offset = None if frame_offset is None else int(frame_offset)
    pair.sync_delta = None if sync_delta is None else int(sync_delta)
    pair.updated_at = datetime.utcnow()
    row = db.get(CaptureSession, pair.session_id)
    if row is not None and (
        row.left_media_id == pair.left_media_id
        and row.right_media_id == pair.right_media_id
    ):
        row.frame_offset = pair.frame_offset
        row.updated_at = datetime.utcnow()
    db.flush()
    return row


def set_session_calibration(
    db: Session,
    session_id: str,
    *,
    calibration_id: Optional[str],
    calibration_profile: Optional[str],
    calibration_sha256: Optional[str],
) -> Optional[CaptureSession]:
    """Rattache une calibration à la session et à ses prises non mesurées.

    Une prise qui porte des observations ou des pistes garde sa calibration :
    ses boîtes et ses mesures ont été faites avec (l'application en garde
    l'archive, `camera_parameters/sessions/<id>/calibrations/<sha12>/`). Les
    autres passent à la nouvelle calibration de la session.
    """
    row = db.get(CaptureSession, session_id)
    if row is None:
        return None
    # D17 : une prise qui suit une autre calibration de la session (la 2, la
    # 3...) ne suit pas la calibration 1 quand elle change.
    others = {
        cid for cid in db.scalars(
            select(SessionCalibration.calibration_id).where(
                SessionCalibration.session_id == session_id)
        ) if cid
    }
    row.calibration_id = calibration_id
    row.calibration_profile = calibration_profile
    row.calibration_sha256 = calibration_sha256
    for pair in media_pairs(db, session_id):
        if pair.calibration_id == calibration_id and calibration_id:
            continue
        if pair.calibration_id and pair.calibration_id in others:
            continue
        if pair.calibration_id and pair_has_lengths(db, pair):
            continue
        pair.calibration_id = calibration_id
        pair.calibration_profile = calibration_profile
        pair.calibration_sha256 = calibration_sha256
        pair.updated_at = datetime.utcnow()
        for media_id in (pair.left_media_id, pair.right_media_id):
            media = db.get(MediaAsset, media_id) if media_id else None
            if media is not None:
                media.calibration_id = calibration_id
    row.updated_at = datetime.utcnow()
    db.flush()
    return row


class TakeHasMeasurementsError(ValueError):
    """Une prise mesurée ne se détache pas : ses mesures en dépendent."""


def detach_media_pair(db: Session, pair_id: str) -> Optional[CaptureSession]:
    """Retire une prise **sans annotation** de sa session.

    Seule la ligne de prise disparaît : les médias restent en base, libres
    d'être rattachés ailleurs. Refus (`TakeHasMeasurementsError`) dès qu'une
    observation, une piste ou un événement porte sur l'une de ses vidéos.
    """
    pair = db.get(SessionMediaPair, pair_id)
    if pair is None:
        return None
    counts = pair_counts(db, pair)
    if counts["observation_count"] or counts["track_count"]:
        detail = _carried_text(counts)
        raise TakeHasMeasurementsError(
            f"Cette prise porte {detail} : elle ne peut pas être retirée. "
            "Déplacez-la vers une autre session si elle n'est pas à sa place."
        )
    row = db.get(CaptureSession, pair.session_id)
    db.delete(pair)
    db.flush()
    if row is not None:
        remaining = media_pairs(db, row.id)
        _point_legacy_to(row, remaining[-1] if remaining else None)
        db.flush()
    return row


def _carried_text(counts: Dict[str, int]) -> str:
    """Ce qu'une prise porte, en un mot de l'écran : des poissons (mesurés ou
    non, jamais comptés deux fois), sinon des pistes."""
    n = max(counts["observation_count"], counts["measurement_count"])
    return f"{n} poisson{'s' if n > 1 else ''}" if n else "des pistes"


def pair_counts(db: Session, pair: SessionMediaPair) -> Dict[str, int]:
    """Observations, mesures et pistes d'une seule prise."""
    media_ids = [m for m in (pair.left_media_id, pair.right_media_id) if m]
    if not media_ids:
        return {"observation_count": 0, "measurement_count": 0, "track_count": 0}
    observations = db.scalar(
        select(func.count(SpatialAnnotation.id))
        .where(SpatialAnnotation.media_id.in_(media_ids))
    ) or 0
    measurements = db.scalar(
        select(func.count(SpatialAnnotation.id))
        .where(
            SpatialAnnotation.media_id.in_(media_ids),
            SpatialAnnotation.measurement_mm.isnot(None),
        )
    ) or 0
    tracks = db.scalar(
        select(func.count(Track.id)).where(Track.media_id.in_(media_ids))
    ) or 0
    return {
        "observation_count": int(observations),
        "measurement_count": int(measurements),
        "track_count": int(tracks),
    }


def pair_has_lengths(db: Session, pair: SessionMediaPair) -> bool:
    """La prise porte-t-elle au moins une longueur ? Seule une longueur dépend
    de la calibration (D17) : une prise qui n'a que des cadres ou des pistes
    peut encore en changer."""
    return bool(pair_counts(db, pair)["measurement_count"])


def pair_is_measured(db: Session, pair: SessionMediaPair) -> bool:
    """La prise porte-t-elle des observations, des mesures ou des pistes ?"""
    counts = pair_counts(db, pair)
    return bool(counts["observation_count"] or counts["track_count"])


def measured_pair_message(db: Session, pair: SessionMediaPair) -> str:
    counts = pair_counts(db, pair)
    detail = _carried_text(counts)
    return (
        f"Cette prise porte {detail} : ses vidéos ne peuvent pas être remplacées. "
        "Pour mesurer d'autres vidéos du site, importez-les avec « Importer », en tête "
        "de la session."
    )


def replace_pair_media(
    db: Session,
    pair: SessionMediaPair,
    *,
    left_media_id: Optional[str] = None,
    right_media_id: Optional[str] = None,
    frame_offset: Optional[int] = None,
    sync_delta: Optional[int] = None,
) -> CaptureSession:
    """Change une vidéo d'une prise et pose son offset (None si inconnu).

    L'ancien offset décrivait l'ancienne paire : il n'est jamais gardé.
    Une prise mesurée ne change jamais de vidéo (`TakeHasMeasurementsError`) :
    ses mesures sortiraient de la session.
    """
    changes_media = bool(
        (left_media_id and left_media_id != pair.left_media_id)
        or (right_media_id and right_media_id != pair.right_media_id)
    )
    if changes_media and pair_is_measured(db, pair):
        raise TakeHasMeasurementsError(measured_pair_message(db, pair))
    if left_media_id:
        pair.left_media_id = left_media_id
    if right_media_id:
        pair.right_media_id = right_media_id
    if changes_media:
        # Autre vidéo, autre heure de début : elle sera relue.
        pair.started_at = None
    pair.frame_offset = None if frame_offset is None else int(frame_offset)
    pair.sync_delta = None if sync_delta is None else int(sync_delta)
    pair.updated_at = datetime.utcnow()
    row = db.get(CaptureSession, pair.session_id)
    _point_legacy_to(row, pair)
    db.flush()
    return row


def _stamp_media(db: Session, row: CaptureSession, media_ids: tuple) -> None:
    """Recopie lieu, titre, notes et date de la session sur ses médias."""
    for media_id in media_ids:
        media = db.get(MediaAsset, media_id) if media_id else None
        if media is not None:
            media.site = row.site
            media.session_title = row.name
            media.notes = row.notes
            media.session_date = row.session_date


def move_media_pair(
    db: Session, pair_id: str, target_session_id: str,
) -> Optional[CaptureSession]:
    """Déplace une prise, avec sa synchro figée, vers une autre session.

    Les annotations suivent d'elles-mêmes : elles sont liées aux médias. Les
    pointeurs de compatibilité des deux sessions sont recalés sur leur
    dernière prise, sinon la migration recréerait la prise partie.
    """
    pair = db.get(SessionMediaPair, pair_id)
    target = db.get(CaptureSession, target_session_id)
    if pair is None or target is None:
        return None
    if pair.session_id == target.id:
        return target
    source = db.get(CaptureSession, pair.session_id)
    current_max = db.scalar(
        select(func.max(SessionMediaPair.position)).where(
            SessionMediaPair.session_id == target.id
        )
    )
    pair.session_id = target.id
    pair.position = (int(current_max) + 1) if current_max is not None else 0
    pair.updated_at = datetime.utcnow()
    db.flush()
    for row in (source, target):
        if row is not None:
            remaining = media_pairs(db, row.id)
            _point_legacy_to(row, remaining[-1] if remaining else None)
    if pair.left_media_id and target.status == STATUS_PLANNED:
        target.status = STATUS_ACTIVE
    # L'export d'abondance lit lieu et date sur les médias.
    _stamp_media(db, target, (pair.left_media_id, pair.right_media_id))
    db.flush()
    return target


def find_session_for_media(db: Session, media_id: str) -> Optional[CaptureSession]:
    """Session portant ce média dans l'une de ses prises."""
    if not media_id:
        return None
    pair = pair_for_media(db, media_id)
    if pair is not None:
        if isinstance(pair, CaptureSession):
            return pair
        return db.get(CaptureSession, pair.session_id)
    # Base ancienne ou migration interrompue : ne rend pas les données
    # inaccessibles.
    return db.scalars(
        select(CaptureSession).where(or_(
            CaptureSession.left_media_id == media_id,
            CaptureSession.right_media_id == media_id,
        )).order_by(CaptureSession.updated_at.desc()).limit(1)
    ).first()


def frame_offset_for_media(db: Session, media_id: Optional[str]) -> Optional[int]:
    """Offset de synchro **figé** pour ce média, ou None s'il n'y en a pas.

    None ne veut pas dire « zéro » : l'appelant doit alors retomber sur
    `frame_ref.timeline_offset()` (le `sync_frames.npy` courant) et signaler
    l'approximation, comme avant l'existence des sessions.
    """
    if not media_id:
        return None
    pair = pair_for_media(db, media_id)
    if pair is not None and pair.frame_offset is not None:
        return int(pair.frame_offset)
    row = find_session_for_media(db, media_id)
    return None if row is None or row.frame_offset is None else int(row.frame_offset)


def _media_summary(db: Session, media_id: Optional[str]) -> Dict[str, Any]:
    """Chemin et disponibilité d'un média : « la vidéo est-elle accessible ? »."""
    from .projects import FILE_MISSING, FILE_SAME, FILE_UNVERIFIED, media_file_state, resolve_media_path

    empty = {
        "media_id": "",
        "name": "",
        "path": "",
        "sha256": "",
        "available": False,
        "state": FILE_MISSING,
    }
    if not media_id:
        return empty
    media = db.get(MediaAsset, media_id)
    if media is None:
        return empty

    try:
        path = resolve_media_path(media)
    except OSError:
        path = Path(media.rel_path)
    # D15 : « disponible » veut dire « présent, et c'est bien cette vidéo »
    # (simple `stat`, aucune lecture). `state` dit pourquoi sinon :
    # introuvable, changée (autre taille), ou OneDrive pas encore sur ce PC.
    state = media_file_state(media, path)
    return {
        "media_id": media.id,
        "name": Path(media.rel_path).name,
        "path": str(path),
        "sha256": media.sha256 or "",
        "available": state in (FILE_SAME, FILE_UNVERIFIED),
        "state": state,
    }


def session_as_dict(db: Session, row: CaptureSession, *, with_stats: bool = True) -> Dict[str, Any]:
    """Ligne de la page Sessions : identité, fichiers, effectifs annotés."""
    from .calibrations import calibration_label, session_calibration_slots, slot_number_for

    pair_rows = media_pairs(db, row.id)
    slots = session_calibration_slots(db, row.id)
    pairs: List[Dict[str, Any]] = []
    for pair in pair_rows:
        pair_left = _media_summary(db, pair.left_media_id)
        pair_right = _media_summary(db, pair.right_media_id)
        counts = pair_counts(db, pair) if with_stats else {
            "observation_count": 0, "measurement_count": 0, "track_count": 0,
        }
        calib_row = db.get(Calibration, pair.calibration_id) if pair.calibration_id else None
        number = slot_number_for(slots, pair.calibration_id, pair.calibration_sha256)
        pairs.append({
            **counts,
            "pair_id": pair.id,
            "position": int(pair.position),
            # Numéro de la prise : sa position figée, jamais son rang (un
            # déplacement ou un retrait laisse un trou visible, F12).
            "number": take_number(pair.position),
            "label": pair_label(pair),
            # Nom donné à la prise ("" : son numéro) et heure de début de sa vidéo.
            "name": pair.name or "",
            "start_text": take_start_text(pair.started_at),
            # D17 : la calibration que suit la prise, et son format connu.
            "calibration_number": number,
            "calibration_label": calibration_label(number),
            "calibration_width": calib_row.image_width if calib_row is not None else None,
            "calibration_height": calib_row.image_height if calib_row is not None else None,
            "left_media_id": pair.left_media_id or "",
            "right_media_id": pair.right_media_id or "",
            "left": pair_left,
            "right": pair_right,
            "left_path": pair_left["path"],
            "right_path": pair_right["path"],
            "left_available": pair_left["available"],
            "right_available": pair_right["available"],
            "left_state": pair_left["state"],
            "right_state": pair_right["state"],
            "frame_offset": pair.frame_offset,
            "sync_delta": getattr(pair, "sync_delta", None),
            "calibration_profile": pair.calibration_profile or "",
            "calibration_sha256": pair.calibration_sha256 or "",
            "calibration_id": pair.calibration_id or "",
        })
    current = pairs[-1] if pairs else None
    folder_row = db.get(SessionMediaFolder, row.id)
    left = current["left"] if current else _media_summary(db, row.left_media_id)
    right = current["right"] if current else _media_summary(db, row.right_media_id)
    out: Dict[str, Any] = {
        "session_id": row.id,
        # Créée d'office pour des mesures hors session (voir DRAFT_ID_PREFIX).
        "is_draft": is_draft_id(row.id),
        "name": row.name,
        "site": row.site,
        "session_date": date_iso(row.session_date),
        "operator": row.operator or "",
        "status": row.status,
        "status_label": status_label(row.status),
        "status_order": _STATUS_ORDER.get(row.status, len(STATUSES)),
        "notes": row.notes or "",
        "left_media_id": (current or {}).get("left_media_id", row.left_media_id or ""),
        "right_media_id": (current or {}).get("right_media_id", row.right_media_id or ""),
        "left": left,
        "right": right,
        "left_path": left["path"],
        "right_path": right["path"],
        "left_available": left["available"],
        "right_available": right["available"],
        "has_pair": bool(pairs or row.left_media_id or row.right_media_id),
        "pair_count": len(pairs) if pairs else int(bool(row.left_media_id or row.right_media_id)),
        "media_count": len(session_media_ids(db, row)),
        "pairs": pairs,
        # Dossier des vidéos de la sortie (lot C) : sert à les relier d'un geste
        # quand le disque change de lettre (voir `relink.py`).
        "media_folder": folder_row.folder if folder_row is not None else "",
        "calibration_profile": row.calibration_profile or "",
        "calibration_sha256": row.calibration_sha256 or "",
        "calibration_id": row.calibration_id or "",
        # D17 : toutes les calibrations de la session, la 1 d'abord.
        "calibrations": slots,
        "frame_offset": row.frame_offset,
        "observation_count": 0,
        "measurement_count": 0,
        "event_count": 0,
        # Dernière modification de la sortie : sa fiche, ses prises et (avec
        # les effectifs) ses annotations. Sert au tri de la liste.
        "updated_at": _latest_iso(
            [row.updated_at, row.created_at] + [pair.updated_at for pair in pair_rows]
        ),
    }
    if with_stats:
        counts = session_counts(db, row)
        last_activity = counts.pop("last_activity", "")
        out.update(counts)
        out["updated_at"] = max(out["updated_at"], last_activity)
    return out


def _latest_iso(stamps: List[Any]) -> str:
    """La plus récente de ces dates, en texte ISO ("" s'il n'y en a aucune)."""
    known = [
        stamp.isoformat() if isinstance(stamp, datetime) else str(stamp).replace(" ", "T")
        for stamp in stamps if stamp
    ]
    return max(known) if known else ""


def session_counts(db: Session, row: CaptureSession) -> Dict[str, Any]:
    """Effectifs annotés cumulés sur toutes les prises de la session."""
    media_ids = session_media_ids(db, row)
    if not media_ids:
        return {
            "observation_count": 0, "measurement_count": 0,
            "event_count": 0, "track_count": 0, "max_n": 0, "max_n_known": False,
            "species_summary": [], "last_activity": "",
        }

    observations = db.scalar(
        select(func.count(SpatialAnnotation.id))
        .where(SpatialAnnotation.media_id.in_(media_ids))
    ) or 0
    measurements = db.scalar(
        select(func.count(SpatialAnnotation.id))
        .where(
            SpatialAnnotation.media_id.in_(media_ids),
            SpatialAnnotation.measurement_mm.isnot(None),
        )
    ) or 0
    # Événements et espèces : la source unique du bilan (`session_summary`),
    # pour que la liste, le bilan et la fiche disent le même nombre.
    from .session_summary import count_events, species_counts

    events = count_events(db, media_ids)
    tracks = db.scalar(
        select(func.count(Track.id)).where(Track.media_id.in_(media_ids))
    ) or 0
    # Même définition que la barre de comptage de Mesure : seules les images
    # validées contribuent. Le nombre de fiches ou de pistes n'est pas un MaxN.
    max_n = db.scalar(select(func.max(func.coalesce(
        FrameAbundance.manual_count, FrameAbundance.ai_count,
    ))).where(FrameAbundance.media_id.in_(media_ids), FrameAbundance.validated.is_(True)))
    newest = db.execute(
        select(func.max(SpatialAnnotation.created_at), func.max(SpatialAnnotation.updated_at))
        .where(SpatialAnnotation.media_id.in_(media_ids))
    ).one()
    return {
        # Dernière annotation posée ou corrigée sur les vidéos de la session.
        "last_activity": _latest_iso(list(newest)),
        "observation_count": int(observations),
        "measurement_count": int(measurements),
        "event_count": int(events.total),
        "track_count": int(tracks),
        "max_n": int(max_n) if max_n is not None else 0,
        # Aucune image validée : rien n'a été compté (l'écran dit « - »,
        # pas 0, qui serait un comptage).
        "max_n_known": max_n is not None,
        "species_summary": species_counts(db, media_ids),
    }


def list_sessions(
    db: Session,
    *,
    status: Optional[str] = None,
    site: Optional[str] = None,
    with_stats: bool = True,
) -> List[Dict[str, Any]]:
    """Sessions triées par statut (à venir, en cours, terminées) puis date."""
    stmt = select(CaptureSession)
    if status:
        stmt = stmt.where(CaptureSession.status == status)
    if site:
        stmt = stmt.where(CaptureSession.site == site)
    rows = list(db.scalars(stmt))
    out = [session_as_dict(db, row, with_stats=with_stats) for row in rows]
    out.sort(key=lambda r: (r["status_order"], r["session_date"] or "", r["name"]))
    return out


def delete_session(db: Session, session_id: str) -> bool:
    """Retire une session **planifiée** créée par erreur.

    Refuse dès qu'une vidéo est attachée : la session est alors le seul endroit
    où le lien de paire et l'offset de synchro sont enregistrés. Les médias et
    les annotations, eux, ne sont jamais supprimés.
    """
    row = db.get(CaptureSession, session_id)
    if row is None:
        return False
    if session_media_ids(db, row):
        raise ValueError(
            "Session avec vidéos attachées : marquez-la terminée plutôt que "
            "de la supprimer"
        )
    folder_row = db.get(SessionMediaFolder, row.id)
    if folder_row is not None:
        # Écrit avant la session : sinon la suppression en cascade de la base
        # passe la première et celle-ci ne trouve plus sa ligne.
        db.delete(folder_row)
        db.flush()
    db.delete(row)
    db.flush()
    return True
