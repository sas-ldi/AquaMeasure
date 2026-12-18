#!/usr/bin/env python3
"""Un bouton, un paquet autonome pour une ou plusieurs sessions AquaMeasure.

Quatre paquets (`--format`) :

- ``csv`` : tableaux de la session, pour Excel et R ;
- ``coco`` : jeu d'entraînement **détection** : images, COCO et son dérivé
  YOLO (`yolo/` et `data.yaml`), espèces validées comme classes ;
- ``tracking`` : jeu d'entraînement **suivi et comportements** : COCO-VID
  (pistes et événements datés, y compris ceux posés sur la fiche d'un
  poisson, sans piste), MOT par séquence, `track_events.jsonl`, images ;
- ``grazing`` : **jeu broutage**, pour entraîner un détecteur de broutage :
  le jeu de suivi, un exemple par broutage, bouchée ou type personnalisé
  rattaché à sa piste, des exemples négatifs, et ce qui n'a pas pu entrer
  (`src/annodb/export_grazing.py`).

Plusieurs ``--session`` : un seul jeu fusionné, découpé par session quand il
y en a assez (sinon par prise, sinon par blocs d'images).

Écrit d'abord dans un dossier temporaire caché (`.<nom>.en-cours`), renommé
à la fin : aucun paquet à moitié écrit ne porte un nom d'export terminé. La
place libre est vérifiée avant de commencer. La progression est écrite sur
la sortie standard (`PROGRESSION <pourcentage> <texte>`), le dossier
temporaire aussi (`DOSSIER_TEMPORAIRE <chemin>`) pour qu'une annulation le
retire.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from src.annodb.connection import get_db_path, session_scope  # noqa: E402
from src.annodb.export_behavior import (  # noqa: E402
    EVENTS_JSONL as BEHAVIOR_EVENTS_JSONL,
    ORIGIN_FISH,
    ORIGIN_FLAG,
    ORIGIN_TRACK,
    SPLIT_UNIT as BEHAVIOR_SPLIT_UNIT,
)
from src.annodb.export_core import (  # noqa: E402
    CROISSANT_NAME,
    EVENT_IMAGES_DIR,
    EVENT_IMAGES_KEY,
    EVENT_SPLIT_RULE,
    FORMAT_MOT,
    FORMAT_YOLO,
    MANIFEST_NAME,
    REPORT_NAME,
    SPLIT_BY_AUTO,
    SPLIT_BY_BLOCK,
    SPLIT_BY_MEDIA,
    SPLIT_BY_SESSION,
    SPLIT_BY_SITE,
    SPLIT_BY_TAKE,
    SPLIT_NAMES,
    SPLITS_NAME,
    export_dataset,
)
from src.annodb import export_grazing  # noqa: E402
from src.annodb.fish_events import count_events  # noqa: E402
from src.annodb.export_tracking import (  # noqa: E402
    COCO_VID_NAME,
    FORM_FICHE,
    FORM_TRACK,
    FRAMES_MAP_NAME,
    MOT_ROOT,
    TRACK_EVENTS_NAME,
)
from src.annodb.models import (  # noqa: E402
    CaptureSession,
    MediaAsset,
    SpatialAnnotation,
    Track,
    TrackSample,
)
from src.annodb.export_session_tables import CSV_README, export_session_tables  # noqa: E402
from src.annodb.xlsx_tables import WORKBOOK_NAME, write_workbook  # noqa: E402
from src.annodb.sessions import (  # noqa: E402
    STATUS_EXPORTED,
    session_as_dict,
    session_media_ids,
    session_operator,
)
from src.annodb.rectify import IMAGE_SPACE_RAW  # noqa: E402
from src.annodb.rename_retry import remove_tree_with_retry, rename_with_retry  # noqa: E402
from src.annodb.storage_config import exports_dir  # noqa: E402

FORMAT_GRAZING = export_grazing.FORMAT_GRAZING
FORMATS = ("coco", "tracking", "csv", FORMAT_GRAZING)
# Paquets faits d'images de piste : même estimation de place.
TRACK_IMAGE_FORMATS = ("tracking", FORMAT_GRAZING)
# Mot du nom de dossier quand il diffère de l'identifiant du format.
FOLDER_WORDS = {FORMAT_GRAZING: "broutage"}
TEMP_SUFFIX = ".en-cours"
# Estimation de place : une image JPEG pèse environ 0,15 octet par pixel ;
# marge de 20 % et 50 Mo pour les fichiers d'annotation.
JPEG_BYTES_PER_PIXEL = 0.15
SPACE_MARGIN = 1.2
SPACE_FIXED_BYTES = 50 * 1024 * 1024
SPLIT_LABELS = {"train": "entraînement", "val": "validation", "test": "test"}
# Nom du tableau des événements du paquet CSV (`export_session_tables`).
CSV_EVENTS_NAME = "evenements.csv"
# Début de la phrase d'un export dont un sous-ensemble est vide ; la fenêtre
# de fin d'export (`pro_tools_controller.INCOMPLETE_TEXT`) dit la même.
INCOMPLETE_PREFIX = "Export incomplet"
NOTHING_TO_TRACK_TEXT = (
    "Ni piste ni événement dans ces vidéos : rien à exporter pour le suivi et les comportements"
)


# Caractères refusés par Windows dans un nom de fichier (et le séparateur de
# Linux) : seuls eux sont remplacés ; accents, espaces et apostrophes restent
# (« Sortie d'Hélène - récif » sortait « Sortie_d_H_l_ne_-_r_cif »).
FORBIDDEN_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
# Noms de périphériques réservés par Windows, avec ou sans extension.
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                  *(f"LPT{i}" for i in range(1, 10))}
# Longueur gardée du nom de session : le chemin complet d'une image du paquet
# doit rester sous la limite historique de Windows (260 caractères).
NAME_MAX_CHARS = 80
DEFAULT_NAME = "session"


def _safe_name(value: str) -> str:
    """Nom de dossier lisible : accents gardés, caractères interdits remplacés."""
    text = FORBIDDEN_NAME_CHARS.sub("_", str(value or "").strip())
    # Windows retire en silence un point ou une espace finale.
    text = text[:NAME_MAX_CHARS].strip(" .")
    if text.split(".")[0].upper() in RESERVED_NAMES:
        text = f"{text}_"
    return text or DEFAULT_NAME


def _dataset_token(value: str) -> str:
    """Nom du jeu de données (`export_dataset`) : lettres, chiffres, `._+-`.

    Les lettres accentuées restent ; espaces et apostrophes deviennent `_`.
    """
    text = re.sub(r"[^\w.+-]+", "_", str(value or "").strip())
    text = text[:NAME_MAX_CHARS].strip("_.+-")
    return text or DEFAULT_NAME


def _progress(percent: float, text: str) -> None:
    print(f"PROGRESSION {int(max(0, min(100, percent)))} {text}", flush=True)


def _available_media(preview: dict) -> tuple[list[dict], list[dict]]:
    items: list[dict] = []
    for pair in preview.get("pairs") or []:
        for role in ("left", "right"):
            media = dict(pair.get(role) or {})
            if not media.get("media_id"):
                continue
            media["pair_number"] = int(pair.get("position", 0)) + 1
            media["role"] = "gauche" if role == "left" else "droite"
            media["session_name"] = preview.get("name") or ""
            items.append(media)
    return (
        [row for row in items if row.get("available")],
        [row for row in items if not row.get("available")],
    )


def _gib(value: float) -> str:
    return f"{value / 1024 ** 3:.1f}".replace(".", ",") + " Go"


def check_free_space(db, root: Path, media_ids: list[str], export_format: str,
                     images_per_second: float = export_grazing.DEFAULT_IMAGES_PER_SECOND) -> dict:
    """Place nécessaire (estimée) contre place libre ; OSError si elle manque.

    Jeu broutage : les extraits (`extraits/`) s'ajoutent aux images de piste,
    selon la densité choisie (`export_grazing.estimate_extract_frames`).
    """
    if export_format == "csv" or not media_ids:
        needed = SPACE_FIXED_BYTES
    else:
        sizes = {
            mid: (int(w or 1920), int(h or 1080))
            for mid, w, h in db.execute(
                select(MediaAsset.id, MediaAsset.width, MediaAsset.height)
                .where(MediaAsset.id.in_(media_ids))
            ).all()
        }
        if export_format in TRACK_IMAGE_FORMATS:
            rows = db.execute(
                select(Track.media_id, func.count(func.distinct(TrackSample.frame_index)))
                .join(TrackSample, TrackSample.track_id == Track.id)
                .where(Track.media_id.in_(media_ids)).group_by(Track.media_id)
            ).all()
        else:
            rows = db.execute(
                select(SpatialAnnotation.media_id, func.count(func.distinct(SpatialAnnotation.frame_index)))
                .where(SpatialAnnotation.media_id.in_(media_ids)).group_by(SpatialAnnotation.media_id)
            ).all()
        counts = Counter({mid: int(count) for mid, count in rows})
        if export_format == FORMAT_GRAZING:
            counts.update(export_grazing.estimate_extract_frames(db, media_ids, images_per_second))
        pixels = sum(count * sizes.get(mid, (1920, 1080))[0] * sizes.get(mid, (1920, 1080))[1]
                     for mid, count in counts.items())
        needed = int(pixels * JPEG_BYTES_PER_PIXEL * SPACE_MARGIN) + SPACE_FIXED_BYTES
    root.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(root).free
    if free < needed:
        raise OSError(
            f"Place insuffisante sur le disque de destination : il faut environ {_gib(needed)}, "
            f"il reste {_gib(free)}. Libérez de la place ou choisissez un autre dossier."
        )
    return {"needed_bytes": needed, "free_bytes": free}


def _class_names(result) -> list[str]:
    stats = result.manifest.get("class_stats") or {}
    names = stats.get("names") if isinstance(stats, dict) else None
    if names:
        return [str(n) for n in names]
    yolo = result.manifest.get("yolo") or {}
    return list((yolo.get("instances_per_class") or {}).keys())


def _split_lines(result) -> list[str]:
    composition = (result.report.get("split") or {}).get("composition") or {}
    return [
        f"  {SPLIT_LABELS[name]} ({name}) : {composition.get(name, {}).get('images', 0)} image(s), "
        f"{composition.get(name, {}).get('annotations', 0)} cadre(s)"
        for name in SPLIT_NAMES
    ]


def _tracking_split_lines(result) -> list[str]:
    """Comptes du jeu de suivi par sous-ensemble, relus dans sa composition."""
    composition = (result.report.get("split") or {}).get("composition") or {}
    lines = []
    for name in SPLIT_NAMES:
        row = composition.get(name, {})
        lines.append(
            f"  {SPLIT_LABELS[name]} ({name}) : {row.get('images', 0)} image(s) de piste, "
            f"{row.get('annotations', 0)} cadre(s), {row.get('event_images', 0)} image(s) "
            f"d'événement, {row.get('events', 0)} événement(s)"
        )
    without = int((result.report.get("events") or {}).get("without_split", 0) or 0)
    if without:
        lines.append(f"  sans sous-ensemble : {without} événement(s) daté(s) hors de la vidéo, sans image")
    return lines


def _decision(result) -> dict:
    return dict((result.splits or {}).get("decision") or {})


def _join_fr(words: list[str]) -> str:
    """« a », « a et b », « a, b et c »."""
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} et {words[-1]}"


def _empty_subsets(counts: dict) -> list[str]:
    return [name for name in SPLIT_NAMES if not int(counts.get(name, 0) or 0)]


def _empty_phrase(names: list[str]) -> str:
    labels = [SPLIT_LABELS[name] for name in names]
    return f"{_join_fr(labels)} {'vide' if len(labels) == 1 else 'vides'}"


def coco_split_images(result) -> dict:
    composition = (result.report.get("split") or {}).get("composition") or {}
    return {name: int(composition.get(name, {}).get("images", 0) or 0) for name in SPLIT_NAMES}


def _composition_counts(result, key: str) -> dict:
    composition = (result.report.get("split") or {}).get("composition") or {}
    return {name: int(composition.get(name, {}).get(key, 0) or 0) for name in SPLIT_NAMES}


def tracking_split_event_images(result) -> dict:
    """Images d'événement (`event_images/<sous-ensemble>/`) par sous-ensemble."""
    return _composition_counts(result, "event_images")


def tracking_split_events(result) -> dict:
    """Événements par sous-ensemble (champ `split` de chaque événement)."""
    return _composition_counts(result, "events")


def yolo_split_images(result) -> dict:
    images = (result.manifest.get("yolo") or {}).get("images") or {}
    return {name: int(images.get(name, 0) or 0) for name in SPLIT_NAMES}


def yolo_excluded_images(result) -> int:
    return int((result.manifest.get("yolo") or {}).get("excluded_image_count", 0) or 0)


def yolo_excluded_text(count: int) -> str:
    """Images retirées du dérivé YOLO, dites avec leur raison (vide si aucune)."""
    if not count:
        return ""
    images = "1 image écartée" if count == 1 else f"{count} images écartées"
    return f"{images} de YOLO : un poisson n'y est pas identifié."


def incomplete_reasons(export_format: str, result, track_count: int) -> list[str]:
    """Sous-ensembles vides, en phrases courtes (« validation vide en YOLO »).

    Jeu de suivi : un sous-ensemble est vide sans image de piste quand il y a
    des pistes, sans image d'événement sinon ; un sous-ensemble sans aucun
    événement le dit aussi (« aucun événement en test »), car le jeu sert à
    réentraîner un modèle d'événements.
    """
    if result is None or export_format not in ("coco", "tracking"):
        return []
    coco = _empty_subsets(coco_split_images(result))
    if export_format == "tracking":
        events = tracking_split_events(result)
        empty = coco if track_count else _empty_subsets(tracking_split_event_images(result))
        parts = [_empty_phrase(empty)] if empty else []
        if sum(events.values()):
            without = [name for name in _empty_subsets(events) if name not in empty]
            if without:
                parts.append(f"aucun événement en {_join_fr([SPLIT_LABELS[n] for n in without])}")
        return parts
    yolo = _empty_subsets(yolo_split_images(result))
    parts = []
    if coco:
        parts.append(_empty_phrase(coco) + (" (COCO et YOLO)" if yolo == coco else " en COCO"))
    only_yolo = [name for name in yolo if name not in coco]
    if only_yolo:
        parts.append(f"{_empty_phrase(only_yolo)} en YOLO")
    return parts


def incomplete_text(reasons: list[str]) -> str:
    return f"{INCOMPLETE_PREFIX} : {' ; '.join(reasons)}." if reasons else ""


def tracking_without_tracks_text(event_count: int) -> str:
    return (f"Aucune piste dans ces vidéos : le paquet porte {event_count} événement(s) "
            f"posé(s) sur la fiche des poissons et leurs images ({EVENT_IMAGES_DIR}/<sous-ensemble>/), "
            "découpées en entraînement / validation / test par groupe, comme toute image du jeu.")


def package_notes(export_format: str, result, track_count: int, grazing: dict | None = None) -> dict:
    """Ce que le paquet ne contient pas ou pas en entier, en phrases.

    Jeu broutage (`grazing`, le bilan d'`export_grazing`) : ce qu'il contient
    (`grazing_note`), les événements restés hors du jeu et les
    sous-ensembles sans exemple (`incomplete_reasons`).
    """
    notes = {"incomplete": "", "incomplete_reasons": [], "yolo_excluded_images": 0, "yolo_excluded_text": "",
             "yolo_split_images": {}, "split_warning": "", "tracking_note": "", "grazing_note": ""}
    if result is None:
        return notes
    if export_format == FORMAT_GRAZING:
        summary = grazing or {}
        notes["incomplete_reasons"] = export_grazing.incomplete_reasons(summary)
        notes["incomplete"] = incomplete_text(notes["incomplete_reasons"])
        notes["split_warning"] = str((summary.get("split") or {}).get("warning") or "")
        notes["grazing_note"] = export_grazing.end_note(summary)
        return notes
    notes["incomplete_reasons"] = incomplete_reasons(export_format, result, track_count)
    notes["incomplete"] = incomplete_text(notes["incomplete_reasons"])
    notes["split_warning"] = str(_decision(result).get("warning") or "")
    if export_format == "coco":
        notes["yolo_split_images"] = yolo_split_images(result)
        notes["yolo_excluded_images"] = yolo_excluded_images(result)
        notes["yolo_excluded_text"] = yolo_excluded_text(notes["yolo_excluded_images"])
    if export_format == "tracking" and not track_count:
        # Les images d'événement sont découpées comme les autres : le « trop
        # peu d'images » du découpage reste vrai et reste dit.
        notes["tracking_note"] = tracking_without_tracks_text(
            int((result.report.get("events") or {}).get("count", 0) or 0)
        )
    return notes


def _notes_lines(notes: dict) -> list[str]:
    lines = [notes[key] for key in ("incomplete", "tracking_note", "yolo_excluded_text", "split_warning")
             if notes.get(key)]
    if not lines:
        return []
    return ["À savoir sur ce paquet", *(f"- {line}" for line in lines), ""]


# Ce que donne chacun des trois boutons d'export : écrit en tête de chaque
# LISEZ-MOI, pour que le chercheur sache aussi ce qu'il n'a pas dans les mains.
PACKAGE_OVERVIEW = (
    "Les quatre exports de session",
    "- Tableaux CSV : les données de la session pour Excel ou R (observations et mesures,",
    "  espèces, pistes et positions, événements datés, comptages, vidéos). Aucune image.",
    "- Détection (COCO avec images, et YOLO) : les images extraites des vidéos et un cadre",
    "  par poisson, pour entraîner un détecteur d'espèces. Aucun événement.",
    "- Suivi et comportements (COCO-VID, MOT) : les images des pistes, les pistes image par",
    "  image et tous les événements datés, y compris ceux posés sur un poisson sans piste.",
    "- Jeu broutage : le suivi, plus un exemple par broutage, bouchée ou autre événement rattaché",
    "  à sa piste, et des exemples négatifs, pour entraîner un détecteur de broutage.",
)

# Les trois tables d'où sortent les événements, dites dans les mots du terrain.
EVENT_TABLE_LABELS = {
    ORIGIN_TRACK: "daté sur une piste (instant ou intervalle posé dans la frise de la piste)",
    ORIGIN_FISH: "posé sur la fiche d'un poisson, instant ou durée datés (par exemple une bouchée)",
    ORIGIN_FLAG: "ancien drapeau de comportement coché sur la fiche, daté par l'image du poisson",
}

# Grain de découpage (`splits.json`, champ `split_by`) en clair.
GRAIN_LABELS = {
    SPLIT_BY_SESSION: "la session entière",
    SPLIT_BY_TAKE: "la prise (une paire de vidéos)",
    SPLIT_BY_BLOCK: "un bloc d'images contiguës d'une prise",
    SPLIT_BY_MEDIA: "la vidéo",
    SPLIT_BY_SITE: "le site",
}


def _overview(current: str) -> list[str]:
    return [*PACKAGE_OVERVIEW, f"Ce paquet-ci : {current}.", ""]


def _event_source_lines(counts: dict) -> list[str]:
    """Provenance réelle des événements : la table de la base, et combien."""
    lines = ["Provenance des événements (champ `source_table`, une table de la base) :"]
    for table, label in EVENT_TABLE_LABELS.items():
        lines.append(f"- {table} ({int(counts.get(table, 0))}) : {label}.")
    lines.append("  Chaque événement sort une seule fois, quelle que soit sa table.")
    return lines


def _image_space_line(result) -> str:
    frame = result.report.get("coordinate_frame") or {}
    counts = frame.get("image_space_counts") or {}
    raw = int(counts.get(IMAGE_SPACE_RAW, 0))
    total = sum(int(v) for v in counts.values())
    if total and raw == total:
        return ("  Images BRUTES : aucune calibration exploitable, elles ne sont pas corrigées "
                f"(image_space = {IMAGE_SPACE_RAW} dans {REPORT_NAME}).")
    if raw:
        return (f"  {total - raw} image(s) corrigées par la calibration, {raw} brute(s) faute de "
                "calibration (détail par vidéo dans session.json, videos_without_calibration).")
    return "  Images corrigées par la calibration de la session."


def _grain_lines(decision: dict, unit: str) -> list[str]:
    grain = str(decision.get("grain") or "?")
    lines = [
        f"- Unité de découpage : {unit}, regroupée par {GRAIN_LABELS.get(grain, grain)} "
        f"(grain `{grain}`) : tout un groupe va dans le même sous-ensemble, jamais à cheval.",
    ]
    if decision.get("reason"):
        lines.append(f"- Raison du grain : {decision['reason']}.")
    return lines


def detection_readme(result, package_root: Path, ratios: dict, seed: int, notes: dict) -> str:
    rel = result.output_dir.relative_to(package_root).as_posix()
    decision = _decision(result)
    names = _class_names(result)
    excluded = notes.get("yolo_excluded_images", 0)
    lines = [
        "Jeu d'entraînement détection (AquaMeasure)",
        "",
        *_overview("détection, COCO avec images et YOLO"),
        *_notes_lines(notes),
        "Contenu",
        f"- {rel}/images/<sous-ensemble>/ : les images (JPEG) extraites des vidéos, rangées par",
        "  sous-ensemble (train, val, test).",
        _image_space_line(result),
        f"- {rel}/instances_species.json : annotations COCO, un cadre par poisson, classe = espèce",
        "  validée. Les poissons sans espèce validée restent dans l'image avec ignore=1 : ils ne",
        "  comptent ni comme fond ni comme erreur.",
        f"- {rel}/instances_fish.json : les mêmes images et cadres en une seule classe « fish »,",
        "  pour un détecteur de poissons sans espèce.",
        f"- {rel}/yolo/ : le même jeu au format YOLO (images/, labels/, data.yaml). YOLO n'a pas de",
        "  zone neutre : une image qui contient un poisson non validé en est retirée, sinon le",
        "  modèle apprendrait que ce poisson est du fond (faux négatif). Le découpage garde",
        "  toujours en entraînement au moins une image sans poisson non identifié, s'il en existe.",
        f"  Images écartées de YOLO dans ce paquet : {excluded}"
        + (" (un poisson n'y est pas identifié ; COCO les garde, ce poisson y porte ignore=1)."
           if excluded else "."),
        f"- {rel}/annotations_meta.json : pour chaque cadre, sa vidéo, son image, sa piste, son",
        "  sous-ensemble et son groupe de découpage ; aussi les cadres exclus et pourquoi.",
        f"- {rel}/{SPLITS_NAME} : le découpage entraînement / validation / test, groupe par groupe,",
        "  et sa raison.",
        f"- {rel}/{REPORT_NAME} : le bilan chiffré (images, cadres, exclusions et leurs raisons).",
        f"- {rel}/{MANIFEST_NAME} et {CROISSANT_NAME} : empreintes de chaque fichier, base et réglages",
        "  pour refaire le même jeu ; description du jeu pour les catalogues de données.",
        "Les événements (comportements) ne sont pas dans ce paquet : voir l'export Suivi et",
        f"comportements, ou {CSV_EVENTS_NAME} dans l'export CSV.",
        "",
        f"Classes ({len(names)}, espèces validées seulement) :",
    ]
    lines += [f"  {index} : {name}" for index, name in enumerate(names)] or ["  aucune"]
    lines += [
        "",
        "Images par sous-ensemble (COCO) :",
        *_split_lines(result),
        "Images YOLO par sous-ensemble :",
        *(f"  {SPLIT_LABELS[name]} ({name}) : {count} image(s)"
          for name, count in (notes.get("yolo_split_images") or {}).items()),
        "",
        "Découpage entraînement / validation / test",
        *_grain_lines(decision, "l'image"),
        "- Une piste n'est jamais coupée entre deux sous-ensembles.",
        f"- Proportions demandées : {round(ratios['train'] * 100)} / {round(ratios['val'] * 100)} / "
        f"{round(ratios['test'] * 100)} ; graine {seed}.",
    ]
    if notes.get("split_warning"):
        lines.append(f"- Attention : {notes['split_warning']}")
    lines += [
        "",
        "Réentraîner YOLO (Ultralytics)",
        "  pip install ultralytics",
        f"  yolo detect train data=\"{rel}/yolo/data.yaml\" model=yolov8n.pt epochs=100 imgsz=640",
        "  Puis évaluer sur le test : yolo detect val data=... split=test model=runs/detect/train/weights/best.pt",
        "",
    ]
    return "\n".join(lines)


def tracking_readme(result, package_root: Path, ratios: dict, seed: int, notes: dict) -> str:
    rel = result.output_dir.relative_to(package_root).as_posix()
    events = result.report.get("events") or {}
    decision = _decision(result)
    forms = events.get("by_form") or {}
    lines = [
        "Jeu d'entraînement suivi et comportements (AquaMeasure)",
        "",
        *_overview("suivi et comportements, COCO-VID et MOT"),
        *_notes_lines(notes),
        "Contenu",
        f"- {rel}/{COCO_VID_NAME} : vidéos, images, pistes (tracks) et cadres par image (COCO-VID / TAO),",
        "  plus la liste `events` : tous les événements datés.",
        f"- {rel}/{TRACK_EVENTS_NAME} : les mêmes événements, un par ligne. Deux formes (champ `form`) :",
        f"  {FORM_TRACK} (instant ou intervalle posé sur une piste) et {FORM_FICHE} (posé sur la",
        "  fiche d'un poisson, avec son cadre `fish_bbox` ; un ancien drapeau est daté par l'image",
        "  du poisson). Un poisson suivi nomme sa piste (`track_id`) ; sans piste, `track_id` est vide.",
        f"- {rel}/{MOT_ROOT}/<séquence>/ : chaque vidéo au format MOTChallenge (img1/, gt/gt.txt,",
        f"  seqinfo.ini) ; {FRAMES_MAP_NAME} relie les numéros MOT aux images de la vidéo.",
        f"- {rel}/images/<sous-ensemble>/ : les images des pistes, rangées par sous-ensemble.",
        _image_space_line(result),
        f"- {rel}/{EVENT_IMAGES_DIR}/<sous-ensemble>/ : l'image de chaque événement posé hors des",
        "  images de piste, rangée elle aussi par sous-ensemble (train, val, test). Elle est listée",
        f"  une fois dans {COCO_VID_NAME} (`{EVENT_IMAGES_KEY}`, avec son `split`), à part de `images` :",
        "  elle n'a pas de cadre de piste et ne doit pas compter comme une image sans poisson.",
        f"- {rel}/{SPLITS_NAME} : le découpage entraînement / validation / test et sa raison.",
        f"- {rel}/{REPORT_NAME} : le bilan chiffré, dont les événements par table, forme et type.",
        f"- {rel}/{MANIFEST_NAME} et {CROISSANT_NAME} : empreintes et description du jeu.",
        "",
        f"Pistes : {result.report.get('track_count', 0)} ; événements : {events.get('count', 0)} "
        f"({', '.join(f'{k} : {v}' for k, v in forms.items()) or 'aucun'}).",
        f"Par type : {json.dumps(events.get('by_type') or {}, ensure_ascii=False)}",
        *_event_source_lines(events.get("by_source_table") or {}),
        "",
        "Images et événements par sous-ensemble :",
        *_tracking_split_lines(result),
        "",
        "Découpage entraînement / validation / test",
        *_grain_lines(decision, "l'image (de piste ou d'événement)"),
        "- Une piste n'est jamais coupée entre deux sous-ensembles, un intervalle d'événement non plus.",
        "- Chaque image du paquet appartient à un seul sous-ensemble : images/<sous-ensemble>/ ou",
        f"  {EVENT_IMAGES_DIR}/<sous-ensemble>/. Les images d'événement sont découpées avec les images",
        "  de piste : celles d'une même vidéo (ou du même groupe) vont du même côté.",
        "- Chaque événement porte son sous-ensemble (champ `split`), celui de ses images :",
        f"  `start_image_id` renvoie à images/, `start_event_image_id` à {EVENT_IMAGES_DIR}/.",
        "  Un événement posé sur un poisson sans piste suit la même règle.",
        "  Filtrer sur `split` suffit : aucun événement imagé ne reste à répartir soi-même.",
        f"- Dans l'export « comportement » ({BEHAVIOR_EVENTS_JSONL}, AVA), {SPLITS_NAME} porte",
        f"  unit = \"{BEHAVIOR_SPLIT_UNIT}\". Ce nom est gardé pour les scripts qui le lisent déjà ;",
        "  l'unité réelle est l'événement daté, quelle que soit sa table (les trois ci-dessus),",
        "  et un groupe entier (vidéo, session ou site, selon --split-by) va d'un seul côté.",
        f"- Proportions demandées : {round(ratios['train'] * 100)} / {round(ratios['val'] * 100)} / "
        f"{round(ratios['test'] * 100)} ; graine {seed}.",
    ]
    if notes.get("split_warning"):
        lines.append(f"- Attention : {notes['split_warning']}")
    lines += [
        "",
        "Réentraîner",
        "- Suivi : les séquences mot/ se lisent avec TrackEval ou les outils MOTChallenge ;",
        f"  {COCO_VID_NAME} avec les chargeurs TAO / COCO-VID (mmtracking, ByteTrack).",
        f"- Comportements : {TRACK_EVENTS_NAME} relie chaque événement à sa vidéo, son image et sa piste.",
        "",
    ]
    return "\n".join(lines)


def _csv_event_counts(root: Path) -> dict:
    """Événements écrits par table, relus dans le ou les `evenements.csv`."""
    counts: Counter = Counter()
    for path in sorted(root.rglob(CSV_EVENTS_NAME)):
        with path.open(encoding="utf-8-sig", newline="") as handle:
            counts.update(row.get("source_table") or "" for row in csv.DictReader(handle))
    return dict(counts)


def csv_readme(event_counts: dict) -> str:
    lines = [
        "Tableaux de session AquaMeasure",
        "",
        *_overview("tableaux CSV"),
        CSV_README.rstrip("\n"),
        f"{WORKBOOK_NAME} : les mêmes tables en classeur Excel, une feuille par fichier CSV "
        "(les CSV restent la référence pour R et les autres outils).",
        "",
        f"{CSV_EVENTS_NAME} : un événement daté par ligne, y compris ceux posés sur un poisson sans piste.",
        "Les colonnes source_table, track_id et annotation_id disent d'où il vient et à quoi il est posé.",
        *_event_source_lines(event_counts),
        "Pas de découpage entraînement / validation / test dans ce paquet : il n'est pas un jeu",
        "d'entraînement.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    # Sortie lue par l'application en UTF-8 (progression, messages accentués).
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Exporte une ou plusieurs sessions")
    parser.add_argument("--session", required=True, action="append")
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument(
        "--format", choices=FORMATS, default="coco",
        help="coco = détection (COCO + YOLO), tracking = suivi et comportements "
             "(COCO-VID + MOT), csv = tableaux, grazing = jeu broutage",
    )
    parser.add_argument("--train", type=float, default=70.0)
    parser.add_argument("--val", type=float, default=15.0)
    parser.add_argument("--test", type=float, default=15.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--images-par-seconde", type=float, default=export_grazing.DEFAULT_IMAGES_PER_SECOND,
        help="jeu broutage : images par seconde de chaque exemple, sur toute sa durée",
    )
    # Compatibilité avec l'ancien bouton.
    parser.add_argument("--include-tracking", action="store_true")
    parser.add_argument("--allow-missing", action="store_true")
    args = parser.parse_args()

    ratios_raw = {"train": args.train, "val": args.val, "test": args.test}
    if min(ratios_raw.values()) <= 0:
        raise ValueError("Les proportions entraînement, validation et test doivent être positives")
    total = sum(ratios_raw.values())
    ratios = {key: value / total for key, value in ratios_raw.items()}
    session_ids = list(dict.fromkeys(args.session))
    export_format = "tracking" if args.include_tracking else args.format
    needs_source_video = export_format in ("coco", "tracking", FORMAT_GRAZING)

    _progress(1, "Préparation")
    db_path = args.db or get_db_path()
    with session_scope(db_path) as db:
        captures, previews, available, missing = [], [], [], []
        for sid in session_ids:
            capture = db.get(CaptureSession, sid)
            if capture is None:
                raise ValueError(f"Session introuvable : {sid}")
            preview = session_as_dict(db, capture, with_stats=True)
            # Même règle que la colonne operator des tableaux CSV.
            preview["operator"] = session_operator(db, capture)
            if not session_media_ids(db, capture):
                if len(session_ids) == 1:
                    raise ValueError("Cette session ne contient encore aucune vidéo")
                continue
            ok, ko = _available_media(preview)
            captures.append(capture)
            previews.append(preview)
            available += ok
            missing += ko
        if not captures:
            raise ValueError("Aucune de ces sessions ne contient de vidéo")
        if needs_source_video and missing and not args.allow_missing:
            names = ", ".join(row.get("name") or row["media_id"] for row in missing)
            raise FileNotFoundError(
                f"Vidéo(s) manquante(s) : {names}. Replacez-les ou autorisez "
                "explicitement l'export des vidéos disponibles."
            )
        if needs_source_video and not available:
            raise FileNotFoundError("Aucune vidéo de ces sessions n'est accessible")
        selected = available if needs_source_video else available + missing
        media_ids = [str(row["media_id"]) for row in selected]
        track_count = 0
        if export_format == "tracking":
            # Un événement daté, sur une piste ou sur la fiche d'un poisson
            # sans piste (`fish_events`, anciens drapeaux), rend l'export
            # possible : compté par LA fonction de compte des événements.
            track_count = db.scalar(select(func.count(Track.id)).where(Track.media_id.in_(media_ids))) or 0
            events = count_events(db, media_ids=media_ids)["total"]
            if not (track_count or events):
                raise ValueError(NOTHING_TO_TRACK_TEXT)

        out_root = args.out or exports_dir()
        space = check_free_space(db, out_root, media_ids, export_format, args.images_par_seconde)
        stamp = datetime.now()
        multi = len(captures) > 1
        label = f"{len(captures)}_sessions" if multi else (previews[0].get("name") or DEFAULT_NAME)
        safe = _safe_name(label)
        token = _dataset_token(label)
        final_name = f"session_{safe}_{FOLDER_WORDS.get(export_format, export_format)}_{stamp:%Y%m%d_%H%M%S}"
        package_root = out_root / final_name
        temp_root = out_root / f".{final_name}{TEMP_SUFFIX}"
        if package_root.exists() or temp_root.exists():
            raise FileExistsError(f"Un export porte déjà ce nom : {package_root}")
        temp_root.mkdir(parents=True)
        print(f"DOSSIER_TEMPORAIRE {temp_root}", flush=True)

        def image_progress(done: int, total_images: int) -> None:
            if done == 1 or done == total_images or done % 5 == 0:
                _progress(5 + 85 * done / max(1, total_images), f"Images : {done} sur {total_images}")

        result = None
        grazing_summary = None
        try:
            csv_tables = None
            csv_row_count = 0
            notes = package_notes(export_format, None, track_count)
            if export_format == "coco":
                _progress(4, "Jeu de détection : images et cadres")
                result = export_dataset(
                    db, temp_root / "coco",
                    split_by=SPLIT_BY_AUTO, taxonomy_rank="species", fmt=FORMAT_YOLO,
                    media_ids=media_ids, dataset_name=token, dataset_version=args.version,
                    seed=args.seed, ratios=ratios, min_instances=1, min_media=1,
                    strict_grouping=None, mark_sessions_exported=False, progress=image_progress,
                )
                notes = package_notes(export_format, result, track_count)
                readme = detection_readme(result, temp_root, ratios, args.seed, notes)
            elif export_format == "tracking":
                _progress(4, "Jeu de suivi : images, pistes et événements")
                result = export_dataset(
                    db, temp_root / "tracking",
                    split_by=SPLIT_BY_AUTO, taxonomy_rank="fish", fmt=FORMAT_MOT,
                    media_ids=media_ids, dataset_name=f"{token}_tracking", dataset_version=args.version,
                    seed=args.seed, ratios=ratios, min_instances=1, min_media=1,
                    strict_grouping=None, mark_sessions_exported=False, progress=image_progress,
                    observation_events=True,
                )
                notes = package_notes(export_format, result, track_count)
                readme = tracking_readme(result, temp_root, ratios, args.seed, notes)
            elif export_format == FORMAT_GRAZING:
                _progress(4, "Jeu broutage : exemples, pistes et images")
                grazing = export_grazing.build_package(
                    db, temp_root, media_ids=media_ids,
                    missing_media_ids=[str(row["media_id"]) for row in missing],
                    ratios=ratios, seed=args.seed, dataset_name=f"{token}_broutage",
                    dataset_version=args.version, progress=image_progress,
                    images_per_second=args.images_par_seconde,
                    extract_progress=lambda done, total: (
                        _progress(90 + 4 * done / max(1, total), f"Extraits : {done} sur {total}")
                        if done == 1 or done == total or done % 20 == 0 else None
                    ),
                    clip_progress=lambda done, total: _progress(
                        94 + 5 * done / max(1, total), f"Extraits vidéo : {done} sur {total}"),
                )
                result = grazing.result
                grazing_summary = grazing.summary
                notes = package_notes(export_format, result, track_count, grazing_summary)
                # Images corrigées ou brutes : dit comme pour les autres jeux.
                readme = "\n".join([*_overview("jeu broutage"), grazing.readme,
                                    "Images des pistes", _image_space_line(result), ""])
            else:
                _progress(10, "Tableaux CSV")
                for capture, preview in zip(captures, previews):
                    rows = [r for r in selected if r.get("session_name") == (preview.get("name") or "")]
                    target = temp_root if not multi else temp_root / _safe_name(preview.get("name") or capture.id)
                    tables = export_session_tables(db, capture, preview, rows, target)
                    # Les mêmes tables en classeur, pour Excel en français
                    # (les CSV ne changent pas : d'autres outils les lisent).
                    write_workbook(target, [*tables["files"], tables["dictionary"]],
                                   encoding=tables["encoding"])
                    csv_row_count += tables["files"]["session.csv"]
                    csv_tables = tables if not multi else {**(csv_tables or {}), capture.id: tables}
                readme = csv_readme(_csv_event_counts(temp_root))

            _progress(95, "Bilan et LISEZ-MOI")
            uncalibrated = {}
            if result is not None:
                for item in result.report.get("uncalibrated_media") or []:
                    uncalibrated[item["media_id"]] = item
            uncalibrated_media = [uncalibrated[key] for key in sorted(uncalibrated)]
            decision = _decision(result) if result is not None else {}
            summary_keys = (
                "session_id", "name", "site", "session_date", "operator",
                "notes", "pair_count", "media_count", "observation_count",
                "measurement_count", "event_count", "track_count", "max_n",
                "species_summary",
            )
            sessions_payload = [{key: p.get(key) for key in summary_keys} for p in previews]
            summary = {
                "format": "AquaMeasure session package v2",
                "export_type": export_format,
                "session": sessions_payload[0],
                "sessions": sessions_payload,
                "videos_available": available,
                "videos_skipped": missing if needs_source_video else [],
                "videos_without_calibration": uncalibrated_media,
                "coco_directory": (
                    str(result.output_dir.relative_to(temp_root)) if result and export_format == "coco" else None
                ),
                "tracking_directory": (
                    str(result.output_dir.relative_to(temp_root))
                    if result and export_format in TRACK_IMAGE_FORMATS else None
                ),
                # Jeu broutage : exemples, découpage et hors jeu (bilan_broutage.json).
                "grazing": grazing_summary,
                "grazing_note": notes["grazing_note"],
                "tracking_event_count": (result.report.get("events") or {}).get("count", 0) if result and export_format == "tracking" else 0,
                "tracking_event_images_missing": (result.report.get("events") or {}).get("missing_images", []) if result and export_format == "tracking" else [],
                "split": {
                    "ratios": ratios, "seed": args.seed, "decision": decision,
                    "composition": (result.report.get("split") or {}).get("composition") if result else None,
                    # Jeu de suivi : les images d'événement sont découpées avec les autres.
                    **({"event_rule": EVENT_SPLIT_RULE,
                        "events": tracking_split_events(result),
                        "event_images": tracking_split_event_images(result),
                        "events_without_split": int((result.report.get("events") or {})
                                                    .get("without_split", 0) or 0)}
                       if result and export_format == "tracking" else {}),
                },
                "split_warning": notes["split_warning"],
                "incomplete": notes["incomplete"],
                "incomplete_reasons": notes["incomplete_reasons"],
                "yolo_split_images": notes["yolo_split_images"],
                "yolo_excluded_images": notes["yolo_excluded_images"],
                "yolo_excluded_text": notes["yolo_excluded_text"],
                "tracking_note": notes["tracking_note"],
                "disk_space": space,
                "csv_file": "session.csv" if export_format == "csv" and not multi else None,
                "csv_row_count": csv_row_count,
                "csv_tables": csv_tables,
                "created_at": stamp.isoformat(timespec="seconds"),
            }
            (temp_root / "session.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8",
            )
            (temp_root / "LISEZ-MOI.txt").write_text(
                readme + "\nsession.json : bilan des sessions et liste des vidéos couvertes.\n",
                encoding="utf-8",
            )
            if needs_source_video:
                for capture in captures:
                    capture.status = STATUS_EXPORTED
            for capture in captures:
                capture.updated_at = datetime.utcnow()
            db.flush()
            # Dernier geste : le dossier prend son nom d'export terminé, et la
            # trace en base (`export_runs`) suit le nouveau chemin.
            attempts = rename_with_retry(temp_root, package_root)
            if attempts > 1:
                print(f"[i] Dossier tenu un instant par un autre programme : renommé au "
                      f"{attempts}e essai.", flush=True)
            if result is not None:
                try:
                    result.run.output_path = str(
                        (package_root / Path(result.run.output_path).resolve()
                         .relative_to(temp_root.resolve())).resolve()
                    )
                    db.add(result.run)
                except (ValueError, OSError) as exc:
                    print(f"[!] Trace de l'export non mise à jour : {exc}", flush=True)
        except BaseException:
            # Un dossier à moitié écrit ne reste jamais, ni sous son nom
            # temporaire ni sous un nom d'export terminé.
            for leftover in (temp_root, package_root):
                if not remove_tree_with_retry(leftover):
                    print(f"[!] Dossier d'export inachevé non retiré (tenu par un autre programme) : "
                          f"{leftover}", flush=True)
            raise

    output_dir = (
        package_root / result.output_dir.relative_to(temp_root) if result is not None else package_root
    )
    _progress(100, "Terminé")
    print(json.dumps({
        "output_path": str(package_root.resolve()),
        "dataset_path": str(output_dir.resolve()),
        "session": previews[0].get("name"),
        "sessions": [p.get("name") for p in previews],
        "export_type": export_format,
        "image_count": result.report.get("coco_image_count", result.report.get("image_count", 0)) if result else 0,
        "annotation_count": result.report.get("coco_annotation_count", result.report.get("annotation_count", 0)) if result else csv_row_count,
        "split_images": {
            name: ((result.report.get("split") or {}).get("composition") or {}).get(name, {}).get("images", 0)
            for name in SPLIT_NAMES
        } if result else {},
        "split_warning": notes["split_warning"],
        # Bilan pour la fenêtre de fin : vide quand tout est là.
        "incomplete": notes["incomplete"],
        "incomplete_reasons": notes["incomplete_reasons"],
        "yolo_split_images": notes["yolo_split_images"],
        "yolo_excluded_images": notes["yolo_excluded_images"],
        "yolo_excluded_text": notes["yolo_excluded_text"],
        "tracking_note": notes["tracking_note"],
        "grazing_note": notes["grazing_note"],
        "grazing": {key: (grazing_summary or {}).get(key) for key in (
            "positives", "negatives", "positives_by_label", "positives_by_split",
            "negatives_by_split", "outside", "outside_lost")} if grazing_summary else None,
        "tracking_included": export_format in TRACK_IMAGE_FORMATS,
        "tracking_event_count": summary["tracking_event_count"],
        "csv_row_count": csv_row_count,
        "csv_tables": csv_tables,
        "missing_media_count": len(missing) if needs_source_video else 0,
        "uncalibrated_media": uncalibrated_media,
    # Échappé en ASCII : le chemin garde ses accents (« Hélène ») et se relit
    # juste quel que soit l'encodage du lecteur de la sortie (console
    # Windows en cp1252, application en UTF-8).
    }, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
