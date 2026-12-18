"""Ce que la bibliothèque Fishial a appris, session par session (lot H3).

Quand la personne enregistre un poisson dont elle a validé l'espèce, son image
rejoint la bibliothèque locale (`taxon_reference_embeddings`, source
« validated ») sans autre geste. Ce journal dit, pour chaque référence ajoutée
ainsi, de quelle session elle vient : c'est lui qui donne le récapitulatif
« Appris dans cette session : 12 images pour 4 espèces » et son « Annuler ».

Table neuve créée par ce module (aucune colonne ajoutée ailleurs). Une
référence retirée par ailleurs (correction d'espèce, suppression du poisson)
disparaît du récapitulatif : on ne compte que les références encore là.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import DateTime, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .models import Base, TaxonNode, TaxonReferenceEmbedding


class FishialLearning(Base):
    __tablename__ = "fishial_learning_log"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    reference_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    spatial_annotation_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    taxon_node_id: Mapped[str] = mapped_column(String, nullable=False)
    capture_session_id: Mapped[Optional[str]] = mapped_column(String, index=True)
    media_id: Mapped[Optional[str]] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FishialLearningSkip(Base):
    """Poisson que la bibliothèque n'a pas pu apprendre (image inexploitable...).

    Il ne compte plus dans « Apprendre de cette session (N) » tant qu'il n'a
    pas changé : une boîte ou une espèce corrigée après l'échec le rend de
    nouveau proposable.
    """

    __tablename__ = "fishial_learning_skips"

    spatial_annotation_id: Mapped[str] = mapped_column(String, primary_key=True)
    taxon_node_id: Mapped[Optional[str]] = mapped_column(String)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


def ensure_table(session: Session) -> None:
    FishialLearning.__table__.create(bind=session.connection(), checkfirst=True)
    FishialLearningSkip.__table__.create(bind=session.connection(), checkfirst=True)


def record_skip(session: Session, *, annotation_id: str, reason: str) -> None:
    """Note qu'un poisson ne peut pas être appris, pour son espèce du moment."""
    from .models import SpatialAnnotation

    ensure_table(session)
    ann = session.get(SpatialAnnotation, str(annotation_id or ""))
    if ann is None:
        return
    row = session.get(FishialLearningSkip, ann.id)
    if row is None:
        row = FishialLearningSkip(spatial_annotation_id=ann.id, reason=str(reason or ""))
        session.add(row)
    row.taxon_node_id = ann.taxon_node_id
    row.reason = str(reason or "")
    row.created_at = datetime.utcnow()
    session.flush()


def record(
    session: Session,
    *,
    reference_id: str,
    annotation_id: str,
    taxon_id: str,
    capture_session_id: Optional[str],
    media_id: Optional[str],
) -> None:
    ensure_table(session)
    for old in session.scalars(
        select(FishialLearning).where(FishialLearning.spatial_annotation_id == annotation_id)
    ):
        session.delete(old)
    session.add(FishialLearning(
        id=str(uuid.uuid4()), reference_id=reference_id, spatial_annotation_id=annotation_id,
        taxon_node_id=taxon_id, capture_session_id=capture_session_id or None,
        media_id=media_id,
    ))
    session.flush()


def _live_entries(session: Session, capture_session_id: str) -> List[tuple]:
    ensure_table(session)
    rows = session.execute(
        select(FishialLearning, TaxonReferenceEmbedding)
        .join(TaxonReferenceEmbedding, TaxonReferenceEmbedding.id == FishialLearning.reference_id)
        .where(FishialLearning.capture_session_id == capture_session_id)
    ).all()
    # Référence encore portée par la même espèce : sinon elle a été corrigée.
    return [(log, ref) for log, ref in rows if ref.taxon_node_id == log.taxon_node_id]


def session_summary(session: Session, capture_session_id: str) -> Dict[str, Any]:
    """« 12 images pour 4 espèces » : ce qui a été appris dans cette session."""
    if not capture_session_id:
        return {"images": 0, "species": 0, "names": [], "text": ""}
    entries = _live_entries(session, capture_session_id)
    taxa = sorted({log.taxon_node_id for log, _ref in entries})
    names = []
    for taxon_id in taxa:
        node = session.get(TaxonNode, taxon_id)
        names.append(node.scientific_name if node is not None else taxon_id)
    images = len(entries)
    return {
        "images": images,
        "species": len(taxa),
        "names": names,
        "text": summary_text(images, len(taxa)),
    }


def learnable_annotation_ids(session: Session, capture_session_id: str) -> List[str]:
    """Poissons de la session que la bibliothèque n'a pas encore appris (D20).

    Seule une espèce choisie ou confirmée par la personne compte :
    identification relue (`authoritative_identification_clause`, jamais une
    proposition de Fishial non relue) et au rang espèce, comme à
    l'enregistrement (`fishial_gallery.learn_from_observation`, qui refait le
    contrôle poisson par poisson). Un poisson déjà appris sous la même espèce
    est sauté ; appris sous une autre espèce (corrigé depuis), il est repris.
    Un poisson qui n'a pas pu être appris (`record_skip`) est sauté tant
    qu'il n'a changé ni d'espèce ni de boîte.
    """
    if not capture_session_id:
        return []
    from .identification import authoritative_identification_clause
    from .models import SpatialAnnotation
    from .sessions import session_media_ids

    ensure_table(session)
    media_ids = session_media_ids(session, capture_session_id)
    if not media_ids:
        return []
    rows = session.execute(
        select(SpatialAnnotation.id, SpatialAnnotation.taxon_node_id, SpatialAnnotation.updated_at)
        .join(TaxonNode, TaxonNode.id == SpatialAnnotation.taxon_node_id)
        .where(
            SpatialAnnotation.media_id.in_(media_ids),
            authoritative_identification_clause(SpatialAnnotation),
            TaxonNode.rank == "species",
        )
        .order_by(SpatialAnnotation.frame_index, SpatialAnnotation.id)
    ).all()
    learned = {
        (ref.spatial_annotation_id, ref.taxon_node_id)
        for ref in session.scalars(
            select(TaxonReferenceEmbedding).where(
                TaxonReferenceEmbedding.spatial_annotation_id.in_([r[0] for r in rows]))
        )
    } if rows else set()
    skips = {
        row.spatial_annotation_id: row
        for row in session.scalars(
            select(FishialLearningSkip).where(
                FishialLearningSkip.spatial_annotation_id.in_([r[0] for r in rows]))
        )
    } if rows else {}

    def skipped(ann_id: str, taxon_id: str, updated_at: Any) -> bool:
        skip = skips.get(ann_id)
        if skip is None or skip.taxon_node_id != taxon_id:
            return False
        return updated_at is None or skip.created_at is None or updated_at <= skip.created_at

    return [ann_id for ann_id, taxon_id, updated_at in rows
            if (ann_id, taxon_id) not in learned and not skipped(ann_id, taxon_id, updated_at)]


def learning_state(session: Session, capture_session_id: str) -> Dict[str, Any]:
    """Récapitulatif du bilan : ce qui a été appris, et ce qui peut l'être."""
    out = session_summary(session, capture_session_id)
    out["learnable"] = len(learnable_annotation_ids(session, capture_session_id))
    return out


def summary_text(images: int, species: int) -> str:
    if images <= 0:
        return ""
    image_word = "image" if images == 1 else "images"
    species_word = "espèce" if species == 1 else "espèces"
    return f"Appris dans cette session : {images} {image_word} pour {species} {species_word}"


def undo_session(session: Session, capture_session_id: str) -> Dict[str, Any]:
    """Retire les références apprises dans cette session ; renvoie le compte."""
    if not capture_session_id:
        return {"removed": 0, "taxa": []}
    ensure_table(session)
    entries = _live_entries(session, capture_session_id)
    taxa = sorted({log.taxon_node_id for log, _ref in entries})
    for _log, ref in entries:
        session.delete(ref)
    for log in session.scalars(
        select(FishialLearning).where(FishialLearning.capture_session_id == capture_session_id)
    ):
        session.delete(log)
    session.flush()
    return {"removed": len(entries), "taxa": taxa}


__all__ = ["FishialLearning", "ensure_table", "learnable_annotation_ids", "learning_state",
           "record", "session_summary", "summary_text", "undo_session"]
