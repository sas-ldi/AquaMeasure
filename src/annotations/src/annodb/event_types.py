"""Catalogue des types d'événements comportementaux."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import EventType, SpatialBehaviorFlag, TemporalEvent

GLYPHS = ["●", "◆", "■", "▲", "★", "✚", "▼", "◐", "❋", "⬢"]

PALETTE = [
    "#f59e0b", "#4ade80", "#60c8ff", "#c084fc",
    "#fb7185", "#facc15", "#2dd4bf", "#f97316",
]

# Pictogrammes intégrés de la pastille d'un type. Chaque nom a son dessin dans
# `qml/components/EventSymbol.qml` (seul endroit qui dessine un type).
ICON_BITE = "bite"
ICON_GRAZE = "graze"
ICON_DEFAULT = "circle"
ICONS = [
    ICON_BITE, ICON_GRAZE, "star", "bolt", "heart", "alert", "eye", "arrow",
    "flag", ICON_DEFAULT,
]
# Un type sans pictogramme choisi garde la forme de son ancien caractère.
GLYPH_ICONS = {
    "●": ICON_DEFAULT, "◆": "diamond", "■": "square", "▲": "triangle",
    "★": "star", "✚": "cross", "▼": "triangle_down", "◐": "half",
    "❋": "spark", "⬢": "hexagon",
}
_BUILTIN_ICONS = {"grazing": ICON_GRAZE, "bite": ICON_BITE}
# Image déposée par la personne : « image:<fichier> », rangée à côté de la base.
ICON_IMAGE_PREFIX = "image:"
ICON_DIR_NAME = "event_icons"
# Côté, en pixels, de l'image réduite à l'import (pastille nette jusqu'à 64 px).
ICON_IMAGE_SIZE = 128

# Couleur livrée jusqu'au 07/12/2026 pour les deux types intégrés : bouchée et
# broutage étaient alors indiscernables (fiche, frise, registre, bilan).
LEGACY_BUILTIN_COLOR = PALETTE[0]
# Une couleur franche par type intégré : orange la bouchée, vert le broutage.
BITE_COLOR = PALETTE[0]
GRAZING_COLOR = PALETTE[1]
# Touche de la bouchée (lot U) : le geste « marquer un instant » du clavier.
BITE_SHORTCUT = "M"
BITE_LABEL = "Bouchée"

_BUILTIN = (
    {
        "key": "grazing",
        "label": "Broutage",
        "color": GRAZING_COLOR,
        "symbol": "◆",
        "shortcut": "B",
        "scope": "interval",
        "description": "Le poisson broute le substrat.",
        "sort_order": 0,
    },
    {
        "key": "bite",
        "label": BITE_LABEL,
        "color": BITE_COLOR,
        "symbol": "●",
        "shortcut": BITE_SHORTCUT,
        "scope": "instant",
        "description": "Un coup de bouche, marqué à l'image où il se produit.",
        "sort_order": 1,
    },
)

_KEY_RE = re.compile(r"[^a-z0-9_]+")

# Vocabulaire des portées. Le chantier « bouchées » parle de portée « point » ;
# la base, elle, écrit « instant » depuis le premier jour et c'est cette valeur
# que pousse le formulaire des réglages. Un type créé par script avec
# scope="point" serait donc invisible pour tout le code qui filtre sur
# "instant" : on accepte les deux mots en entrée, on n'en écrit jamais qu'un.
SCOPE_INTERVAL = "interval"
SCOPE_POINT = "instant"

_SCOPE_ALIASES = {
    SCOPE_INTERVAL: SCOPE_INTERVAL,
    "intervalle": SCOPE_INTERVAL,
    SCOPE_POINT: SCOPE_POINT,
    "point": SCOPE_POINT,
    "ponctuel": SCOPE_POINT,
}


def normalize_scope(scope: Optional[str]) -> str:
    """Portée canonique (« interval » ou « instant »), sinon ValueError."""
    resolved = _SCOPE_ALIASES.get((scope or "").strip().lower())
    if resolved is None:
        raise ValueError("Le type doit être ponctuel ou intervalle")
    return resolved


def is_point_scope(scope: Optional[str]) -> bool:
    """True pour une portée ponctuelle, quel que soit le mot employé."""
    return _SCOPE_ALIASES.get((scope or "").strip().lower()) == SCOPE_POINT


def normalize_key(text: str) -> str:
    key = _KEY_RE.sub("_", (text or "").strip().lower()).strip("_")
    return key or "event"


def ensure_builtin_types(session: Session) -> int:
    """Insère les types livrés avec l'app s'ils manquent. Retourne le nombre créé.

    Idempotent et sûr en concurrence : le fil de l'interface et un worker
    peuvent l'appeler en même temps sur deux connexions. Ce que l'appelant a
    déjà posé dans la session est écrit d'abord (une suppression en attente
    compte), puis chaque type part par un `INSERT ... ON CONFLICT DO NOTHING`
    exécuté aussitôt : aucun objet en attente qu'un autoflush viendrait
    écrire en double si l'autre connexion l'a inséré entre-temps.
    """
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    session.flush()
    created = 0
    with session.no_autoflush:
        for spec in _BUILTIN:
            exists = session.scalar(select(EventType.id).where(EventType.key == spec["key"]))
            if exists:
                continue
            if spec["key"] == "bite":
                # Réutiliser un type ponctuel déjà créé par l'utilisateur.
                # Une ancienne « Bouchée » à intervalle garde sa portée et ses données.
                points = session.scalars(select(EventType).where(
                    EventType.scope.in_(("instant", "point", "ponctuel"))
                ))
                if any(row.label.strip().casefold() == BITE_LABEL.casefold() for row in points):
                    continue
            result = session.execute(
                sqlite_insert(EventType)
                .values(id=str(uuid.uuid4()), is_builtin=True, **spec)
                .on_conflict_do_nothing()
            )
            created += max(0, int(result.rowcount or 0))
        created += _separate_legacy_builtin_colors(session)
        created += _give_bite_its_key(session)
    return created


def _give_bite_its_key(session: Session) -> int:
    """Base d'avant le lot U : la bouchée n'a aucune touche. Elle reçoit M
    quand M est libre. Une touche déjà choisie (la sienne ou M sur un autre
    type) n'est jamais écrasée."""
    rows = list(session.scalars(select(EventType)))
    if any((row.shortcut or "").upper() == BITE_SHORTCUT for row in rows):
        return 0
    bite = next((row for row in rows if row.key == "bite" and row.is_builtin), None)
    if bite is None:
        # La bouchée ponctuelle créée par la personne tient lieu d'intégrée.
        bite = next((row for row in rows if is_point_scope(row.scope)
                     and row.label.strip().casefold() == BITE_LABEL.casefold()), None)
    if bite is None or (bite.shortcut or "").strip():
        return 0
    bite.shortcut = BITE_SHORTCUT
    session.flush()
    return 1


def _separate_legacy_builtin_colors(session: Session) -> int:
    """Base d'avant le 07/12/2026 : broutage et bouchée intégrés portent tous
    deux encore la couleur livrée (orange). Le broutage prend sa couleur
    franche. Dès que l'un des deux a une autre couleur, c'est un choix de
    l'utilisateur : rien ne change."""
    rows = {
        row.key: row for row in session.scalars(
            select(EventType).where(EventType.key.in_(("grazing", "bite")),
                                    EventType.is_builtin.is_(True)))
    }
    grazing, bite = rows.get("grazing"), rows.get("bite")
    if grazing is None or bite is None:
        return 0
    same = {str(grazing.color or "").lower(), str(bite.color or "").lower()}
    if same != {LEGACY_BUILTIN_COLOR}:
        return 0
    grazing.color = GRAZING_COLOR
    session.flush()
    return 1


def icons_dir() -> Path:
    """Dossier des images de type, dans le dossier de données (à côté de la base)."""
    from .connection import get_db_path

    return get_db_path().parent / ICON_DIR_NAME


def icon_token(et: Optional[EventType]) -> str:
    """Pictogramme retenu pour un type : son choix, sinon celui de sa clé
    (bouchée, broutage), sinon la forme de son ancien caractère."""
    if et is None:
        return ICON_DEFAULT
    chosen = str(et.icon or "").strip()
    if chosen:
        return chosen
    return _BUILTIN_ICONS.get(et.key) or GLYPH_ICONS.get(et.symbol or "", ICON_DEFAULT)


def _resolved(token: str) -> str:
    """Ce que lit l'écran : un nom de pictogramme ou l'adresse d'une image.
    Une image disparue du disque retombe sur le pictogramme par défaut."""
    if not token.startswith(ICON_IMAGE_PREFIX):
        return token
    path = icons_dir() / Path(token[len(ICON_IMAGE_PREFIX):]).name
    return path.resolve().as_uri() if path.is_file() else ICON_DEFAULT


def icon_of(et: Optional[EventType]) -> str:
    return _resolved(icon_token(et))


def icon_from(row: Optional[Mapping[str, Any]]) -> str:
    """Pictogramme d'une ligne déjà lue (dictionnaire) : celui qu'elle porte,
    sinon la forme de son caractère."""
    row = row or {}
    carried = str(row.get("icon") or row.get("event_icon") or "").strip()
    if carried:
        return carried
    glyph = str(row.get("symbol") or row.get("event_symbol") or "")
    return GLYPH_ICONS.get(glyph, ICON_DEFAULT)


def as_dict(et: EventType, *, usage: int = 0) -> Dict[str, Any]:
    return {
        "id": et.id,
        "key": et.key,
        "label": et.label,
        "color": et.color,
        "symbol": et.symbol,
        "icon": icon_of(et),
        "iconToken": icon_token(et),
        "shortcut": et.shortcut or "",
        "scope": et.scope,
        "description": et.description or "",
        "isBuiltin": bool(et.is_builtin),
        "isActive": bool(et.is_active),
        "sortOrder": et.sort_order,
        "usage": usage,
    }


def list_event_types(
    session: Session, *, active_only: bool = False, with_usage: bool = False
) -> List[Dict[str, Any]]:
    stmt = select(EventType).order_by(EventType.sort_order, EventType.label)
    if active_only:
        stmt = stmt.where(EventType.is_active.is_(True))
    rows = list(session.scalars(stmt))

    usage: Dict[str, int] = {}
    if with_usage and rows:
        interval_counts = session.execute(
            select(TemporalEvent.event_type, func.count(TemporalEvent.id))
            .group_by(TemporalEvent.event_type)
        ).all()
        instant_counts = session.execute(
            select(SpatialBehaviorFlag.event_type, func.count())
            .group_by(SpatialBehaviorFlag.event_type)
        ).all()
        for key, count in (*interval_counts, *instant_counts):
            usage[key] = usage.get(key, 0) + int(count)
        # Instants et durées posés sur un poisson sans piste.
        from .fish_events import count_by_type

        for key, count in count_by_type(session).items():
            usage[key] = usage.get(key, 0) + int(count)
    return [as_dict(et, usage=usage.get(et.key, 0)) for et in rows]


def get_by_key(session: Session, key: str) -> Optional[EventType]:
    return session.scalar(select(EventType).where(EventType.key == key))


def _next_sort_order(session: Session) -> int:
    current = session.scalar(select(func.max(EventType.sort_order)))
    return int(current or 0) + 1


def _free_key(session: Session, base: str) -> str:
    key = base
    suffix = 2
    while get_by_key(session, key) is not None:
        key = f"{base}_{suffix}"
        suffix += 1
    return key


def create_event_type(
    session: Session,
    *,
    label: str,
    color: str = "#f59e0b",
    symbol: str = "●",
    icon: Optional[str] = None,
    shortcut: Optional[str] = None,
    scope: str = "interval",
    description: Optional[str] = None,
    key: Optional[str] = None,
) -> EventType:
    label = (label or "").strip()
    if not label:
        raise ValueError("Le nom de l'événement est obligatoire")
    scope = normalize_scope(scope)
    et = EventType(
        id=str(uuid.uuid4()),
        key=_free_key(session, normalize_key(key or label)),
        label=label,
        color=color or "#f59e0b",
        symbol=symbol or "●",
        icon=_checked_icon(icon),
        shortcut=(shortcut or "").strip().upper()[:1] or None,
        scope=scope,
        description=description,
        is_builtin=False,
        is_active=True,
        sort_order=_next_sort_order(session),
    )
    session.add(et)
    session.flush()
    return et


def _checked_icon(icon: Optional[str]) -> Optional[str]:
    """Un pictogramme du jeu intégré ou une image importée ; rien d'autre."""
    token = str(icon or "").strip()
    if not token:
        return None
    if token.startswith(ICON_IMAGE_PREFIX):
        name = token[len(ICON_IMAGE_PREFIX):]
        if name and name == Path(name).name:
            return token
    elif token in ICONS or token in GLYPH_ICONS.values():
        return token
    raise ValueError("Pictogramme inconnu")


def _checked_color(color: Any) -> str:
    text = str(color or "").strip().lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", text):
        raise ValueError("Couleur attendue au format #rrggbb")
    return text


def update_event_type(session: Session, type_id: str, **fields: Any) -> Optional[EventType]:
    et = session.get(EventType, type_id)
    if et is None:
        return None
    if fields.get("icon") is not None:
        et.icon = _checked_icon(fields["icon"])
    for name in ("label", "color", "symbol", "description", "scope", "sort_order"):
        if name in fields and fields[name] is not None:
            value = fields[name]
            if name == "scope":
                value = normalize_scope(value)
            if name == "color":
                value = _checked_color(value)
            setattr(et, name, value)
    if "shortcut" in fields:
        raw = (fields["shortcut"] or "").strip().upper()
        et.shortcut = raw[:1] or None
    if "is_active" in fields:
        et.is_active = bool(fields["is_active"])
    session.flush()
    return et


def delete_event_type(session: Session, type_id: str) -> bool:
    """Retire un type personnalisé ; un type utilisé est seulement désactivé."""
    et = session.get(EventType, type_id)
    if et is None:
        return False
    if et.is_builtin:
        return False
    interval_usage = session.scalar(
        select(func.count(TemporalEvent.id)).where(TemporalEvent.event_type == et.key)
    )
    instant_usage = session.scalar(
        select(func.count()).select_from(SpatialBehaviorFlag).where(
            SpatialBehaviorFlag.event_type == et.key
        )
    )
    from .fish_events import count_by_type

    fish_usage = count_by_type(session).get(et.key, 0)
    if int(interval_usage or 0) + int(instant_usage or 0) + int(fish_usage) > 0:
        et.is_active = False
        session.flush()
        return False
    session.delete(et)
    session.flush()
    return True
