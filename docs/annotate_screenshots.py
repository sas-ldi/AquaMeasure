#!/usr/bin/env python3
"""Annote les captures d'écran AquaMeasure pour la documentation.

À partir des captures brutes de ``docs/images/brut/`` :
  - ``docs/images/<nom>.png`` : la capture annotée, repères numérotés en ambre.
    C'est l'image que citent les manuels ;
  - ``docs/images/annotated/<nom>-zoom.png`` : la planche des détails agrandis ;
  - ``docs/images/annotated/legendes.md`` : les légendes, dans l'ordre des repères.

Un repère désigne un élément par son **nom d'objet QML** (``obj``) ou, à
défaut, par son **libellé exact** (``label``). Sa position est lue dans
``docs/images/brut/geometry.json``, relevé par ``capture_screenshots.py`` dans
la fenêtre au moment de la capture. Un élément déplacé donne un cadre juste ;
un élément renommé ou disparu donne un avertissement et un code de sortie 1,
jamais un cadre posé dans le vide.

``SHOTS`` est aussi la liste des captures à prendre : chaque entrée dit la
page, l'état à préparer et les éléments à numéroter.

Usage :
    python docs/annotate_screenshots.py --liste   (la liste)
    python docs/capture_screenshots.py            (les captures)
    python docs/annotate_screenshots.py           (l'annotation)

Dépendance : pip install pillow
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

DOCS = Path(__file__).resolve().parent
FINAL = DOCS / "images"          # images citées par les manuels
SRC = FINAL / "brut"             # captures brutes et geometry.json
OUT = FINAL / "annotated"        # planches de zoom et légendes
GEOMETRY = SRC / "geometry.json"

MARK = (255, 176, 32)        # ambre : repères
TEXT_ON_MARK = (26, 26, 26)
ZOOM_BG = (12, 22, 36)
ZOOM_FRAME = (43, 217, 198)  # turquoise : planches de zoom
LABEL_FG = (232, 240, 247)

FONT_BOLD = "C:/Windows/Fonts/segoeuib.ttf"
FONT_REG = "C:/Windows/Fonts/segoeui.ttf"

R = 19          # rayon de la pastille numérotée
STROKE = 4      # épaisseur du cadre
PAD = 6         # marge autour de l'élément désigné


def font(size: int, bold: bool = True):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)
    except OSError:
        return ImageFont.load_default()


@dataclass
class Mark:
    """Repère : l'élément visé, et ce qu'on en dit.

    ``obj`` est le nom d'objet QML (``objectName``), stable quand un libellé
    change. ``label`` est le texte affiché, pour un élément sans nom d'objet.
    ``kind`` lève une ambiguïté quand plusieurs éléments portent le même texte.
    ``span`` étend le cadre jusqu'à un second élément (nom d'objet ou
    libellé), pour désigner une rangée entière.
    """
    caption: str
    obj: str = ""
    label: str = ""
    kind: str = ""
    span: str = ""
    zoom: bool = False
    anchor: str = "tl"

    @property
    def target(self) -> str:
        return self.obj or self.label


@dataclass
class Shot:
    """Une capture : son nom de fichier, la page, l'état à préparer, les repères.

    Sans repère, la capture brute est recopiée telle quelle.
    """
    name: str
    title: str
    page: str = ""
    state: str = ""
    used_in: str = ""
    marks: list[Mark] = field(default_factory=list)
    zoom_scale: float = 1.8


# ──────────────────────────────────────────────────────────────────
#  Les captures de la documentation, dans l'ordre du parcours
# ──────────────────────────────────────────────────────────────────
# Données : une vraie session de Madagascar (Rose Garden, 28 septembre 2026 :
# une mire calibrée, deux prises, cinq poissons mesurés, des bouchées et un
# broutage suivi), fenêtre de 1600 × 900. Les légendes des manuels suivent
# l'ordre des repères : une modification ici se reporte dans
# MANUEL_UTILISATEUR.md.

MANUEL = "Manuel"
RAPIDE = "Démarrage rapide"
LISEZ = "README"
MODELES = "Guide des modèles IA"

SHOTS: list[Shot] = [
    Shot("01-session", "Nouvelle session",
         page="Sessions",
         state="Dossier de données vide, fenêtre « Nouvelle session » ouverte, lieu et date saisis",
         used_in=f"{RAPIDE}, {MANUEL} 1",
         marks=[
             Mark("Le lieu, obligatoire", label="Lieu (obligatoire)",
                  span="Rose Garden", zoom=True, anchor="tr"),
             Mark("La date de la sortie, obligatoire",
                  label="Date de la sortie (obligatoire), AAAA-MM-JJ", span="2026-09-28",
                  anchor="tr"),
             Mark("Créer la session", label="Créer la session", zoom=True),
         ]),

    Shot("01b-session-ouverte", "Une session avec sa mire et ses prises",
         page="Sessions",
         state="Session calibrée, deux prises dont une mesurée, onglet Préparation",
         used_in=f"{MANUEL} 1",
         marks=[
             Mark("Le bouton bleu : l'étape suivante", obj="sessionNextStepButton", zoom=True),
             Mark("Importer", obj="sessionImportButton"),
             Mark("La calibration de la session", obj="calibrationBlock"),
             Mark("Les prises, leur statut, leurs poissons", obj="takesTable"),
             Mark("Préparation et Bilan", obj="sessionTabs", zoom=True),
             Mark("Exporter la session", obj="exportSessionButton"),
         ]),

    Shot("02-importer", "Importer les vidéos",
         page="Sessions, fenêtre Importer",
         state="Vidéos d'une sortie déposées sur une session neuve : trois paires, la mire proposée",
         used_in=f"{RAPIDE}, {MANUEL} 2",
         marks=[
             Mark("Le choix des fichiers de chaque caméra", obj="addTakesPickLeft",
                  span="addTakesPickRight"),
             Mark("Les paires formées", obj="addTakesPairList"),
             Mark("La colonne Devient : le rôle de la paire", obj="addTakesRoleHead", zoom=True),
             Mark("Décaler une caméra d'un rang", obj="addTakesShiftLeft",
                  span="addTakesShiftRight"),
             Mark("Le bouton d'import", obj="addTakesConfirmButton", zoom=True),
         ]),

    Shot("02b-barre-session", "La barre de session",
         page="Mesure",
         state="Prise 1 ouverte en Mesure, session de deux prises (toutes les puces tiennent dans la barre)",
         used_in=f"{MANUEL} 2",
         marks=[
             Mark("Le nom de la session et son crayon", obj="sessionBarName",
                  span="sessionBarRenameButton", anchor="bl"),
             Mark("La mire et les prises : un clic en ouvre une", obj="sessionBarChips", zoom=True,
                  anchor="bl"),
             Mark("Importer", obj="sessionBarAddButton", anchor="bl"),
         ]),

    Shot("03a-synchro-avant", "Synchroniser la mire",
         page="Synchronisation",
         state="Mire d'une session neuve, juste importée, avant la détection du flash",
         used_in=RAPIDE,
         marks=[
             Mark("Les poignées de la barre, sous chaque vidéo", obj="syncPlayersArea", anchor="bl"),
             Mark("Détecter le flash", obj="syncStepButton"),
         ]),

    Shot("03-synchronisation", "Synchronisation",
         page="Synchronisation",
         state="Mire ouverte, flash trouvé (niveau sûr), poignées serrées sur la mire",
         used_in=f"{MANUEL} 3",
         marks=[
             Mark("Le résultat de la détection", obj="syncDoneLabel", zoom=True, anchor="bl"),
             Mark("Le décalage retenu", obj="syncOffsetSummary", zoom=True, anchor="tr"),
             Mark("Les poignées de début et de fin utiles", obj="syncPlayersArea",
                  anchor="bl"),
             Mark("L'étape suivante", obj="syncStepButton"),
         ]),

    Shot("03b-synchro-a-verifier", "Flash à vérifier",
         page="Synchronisation",
         state="Prise dont le flash est « à vérifier », première proposition affichée",
         used_in=f"{MANUEL} 3",
         marks=[
             Mark("Autre proposition", obj="syncFlashNextProposal", zoom=True),
             Mark("Valider ce décalage", obj="syncFlashAction", zoom=True),
             Mark("Flash manuel", label="Flash manuel"),
         ]),

    Shot("04-calibration", "Calibration",
         page="Calibration",
         state="Calibration terminée, qualité bonne ou excellente, résultat affiché",
         used_in=f"{RAPIDE}, {MANUEL} 4",
         marks=[
             Mark("La mire choisie", obj="calibMirePlain", zoom=True),
             Mark("L'écartement des caméras", obj="calibBaselineBox", zoom=True),
             Mark("Lancer (ou relancer) la calibration", obj="calibStepButton"),
             Mark("Le résultat : erreur, écartement mesuré, rotation",
                  label="Erreur de calibration, en pixels", span="calibRotationDetail"),
             Mark("Passer à la mesure de la première prise", obj="calibrationGoToMeasureButton"),
         ]),

    Shot("04b-mire", "Réglages de la mire",
         page="Calibration, fenêtre Réglages de la mire",
         state="Petite mire A3 choisie",
         used_in=f"{MANUEL} 4",
         marks=[
             Mark("Le choix de la mire", obj="charucoPresetBox", zoom=True),
             Mark("Les cases en largeur et en hauteur", obj="charucoSquaresXBox",
                  span="charucoSquaresYBox"),
             Mark("La taille d'une case et d'un marqueur", label="Case (mm)",
                  span="37,0", zoom=True),
         ]),

    Shot("04c-parametres-calibration", "Paramètres de calibration",
         page="Calibration, fenêtre Paramètres de calibration",
         state="Préréglage Rapide choisi, durée estimée affichée",
         used_in=f"{MANUEL} 4",
         marks=[
             Mark("Rapide ou Complet", obj="calibrationPreset_fast",
                  span="calibrationPreset_complete", zoom=True),
             Mark("La durée estimée", obj="calibrationDuration", anchor="tr"),
         ]),

    Shot("05-mesure", "Mesurer un poisson",
         page="Mesure",
         state="Vidéo en pause, un poisson encadré à la souris, espèce choisie, avant "
               "« Mesurer » ; cinq poissons au registre",
         used_in=f"{LISEZ}, {RAPIDE}, {MANUEL} 5",
         marks=[
             Mark("La fiche du poisson", obj="measureFicheRail", anchor="tr"),
             Mark("Le champ Espèce", obj="speciesTaxonField", zoom=True),
             Mark("Mesurer", obj="measureSelectedBoxButton", zoom=True),
             Mark("Enregistrer", obj="saveFishButton", zoom=True),
             Mark("La lecture et la frise", obj="measureTransportLine"),
             Mark("Le registre de la prise", obj="measureDockRegistry"),
         ]),

    Shot("05b-fiche", "La fiche d'un poisson",
         page="Mesure, détail de la fiche",
         state="Même poisson après « Mesurer » et l'ajustement de A et B, image recadrée sur la fiche",
         used_in=f"{MANUEL} 5",
         marks=[
             Mark("L'espèce, puis le genre et la famille", obj="speciesTaxonField",
                  span="taxonLine", anchor="tr"),
             Mark("La longueur", obj="draftMeasurementValue", zoom=True, anchor="tr"),
             Mark("L'état de la fiche", obj="fishStateLine", anchor="br"),
             Mark("Autres gestes", obj="fishMoreButton"),
         ]),

    Shot("06-comportement", "Marquer un comportement",
         page="Mesure",
         state="Poisson enregistré, trois bouchées et un broutage suivi dans sa liste, "
               "frise visible sous les vidéos",
         used_in=f"{RAPIDE}, {MANUEL} 6",
         marks=[
             Mark("Marquer un instant", obj="gestureInstant", zoom=True),
             Mark("Suivre", obj="gestureFollow", zoom=True),
             Mark("La liste datée des événements", obj="fishEventList"),
             Mark("La frise", obj="transportLane"),
         ]),

    Shot("06b-registre", "Le registre",
         page="Mesure, détail du registre",
         state="Registre trié par longueur, menu du clic droit ouvert sur une ligne (zone du registre)",
         used_in=f"{MANUEL} 7",
         marks=[
             Mark("Les titres : tri et largeur", label="N°", span="Temps"),
             Mark("La recherche", obj="registrySearchBox", zoom=True),
             Mark("Le menu du clic droit", obj="registryMenuCopy", span="registryMenuGoto",
                  zoom=True),
         ]),

    Shot("07-export", "Exporter",
         page="Données, onglet Export",
         state="Session mesurée ouverte, paquet « Tableaux (CSV) » choisi",
         used_in=f"{RAPIDE}, {MANUEL} 9",
         marks=[
             Mark("Les quatre paquets", obj="sessionExportFormatSelector"),
             Mark("Le bouton d'export", obj="sessionExportButton", zoom=True, anchor="tr"),
             Mark("Exporter vers…", obj="exportDestinationRow", zoom=True, anchor="tr"),
             Mark("Réglages avancés", obj="advancedExportSettingsButton", anchor="bl"),
         ]),

    Shot("08-bilan", "Le bilan d'une session",
         page="Sessions, onglet Bilan",
         state="Session mesurée : cinq poissons, trois espèces, des événements (fenêtre de 1600 × 1600)",
         used_in=f"{MANUEL} 8",
         marks=[
             Mark("Les quatre chiffres", obj="reportTiles", zoom=True),
             Mark("Le tableau des espèces", obj="speciesPanel"),
             Mark("L'histogramme des longueurs", obj="lengthPanel"),
             Mark("Le détail par prise", obj="takesPanel"),
             Mark("Les filtres du tableau des poissons", obj="fishFilters", zoom=True),
             Mark("Le tableau des poissons", obj="fishColumns", span="fishRow"),
         ]),

    Shot("09-comportements", "Les types de comportements",
         page="Préférences, section Comportements",
         state="Bouchée, Broutage et un type personnalisé « Passage de raie »",
         used_in=f"{MANUEL} 10",
         marks=[
             Mark("Le nom du nouveau type", obj="behaviorNameField"),
             Mark("Ponctuel ou Durée", obj="behaviorScopeSelector", zoom=True),
             Mark("Ajouter", obj="addBehaviorButton"),
             Mark("La pastille : couleur et icône", obj="behaviorLookPastille", zoom=True),
             Mark("La touche du type", label="Touche", anchor="tr"),
         ]),

    Shot("09b-sauvegardes", "Emplacement des données et sauvegardes",
         page="Préférences, section Sauvegardes",
         state="Deux sauvegardes dans la liste",
         used_in=f"{MANUEL} 10",
         marks=[
             Mark("Sauvegarder maintenant", obj="backupNowButton", zoom=True),
             Mark("Sauvegarder vers…", obj="backupToButton"),
             Mark("Sauvegarde automatique à la fermeture", obj="autoBackupSwitch"),
             Mark("Les sauvegardes existantes", obj="backupList"),
         ]),

    # Guide des modèles IA : captures de détail, sans repère.
    Shot("11-modeles-detection-detail", "Gestionnaire des modèles",
         page="Outils, Gérer les modèles de détection…", state="Onglet Catalogue",
         used_in=MODELES),
    Shot("11b-ajout-modeles-detail", "Ajouter des poids",
         page="Gestionnaire des modèles", state="Onglet Étendre",
         used_in=MODELES),
    Shot("06c2-exports-galerie-detail", "Bibliothèque Fishial locale",
         page="Données, onglet Fishial", state="Les espèces de la session dans la bibliothèque",
         used_in=MODELES),
    Shot("06d-fishial-transfert", "Transfert du Fishial local",
         page="Données, onglet Fishial", state="Bloc « Passer sur un autre PC » visible",
         used_in=MODELES),
]


# ──────────────────────────────────────────────────────────────────
#  Résolution des repères
# ──────────────────────────────────────────────────────────────────

def _best_match(items: list[dict], target: str, kind: str = "") -> dict | None:
    """Élément de ce nom d'objet, sinon de ce libellé, le plus grand d'abord.

    Un bouton contient un texte : les deux portent le même libellé. Le plus
    grand des deux est le contrôle, c'est celui qu'il faut encadrer.
    """
    hits = [e for e in items if e.get("name") == target]
    if not hits:
        hits = [e for e in items if e.get("text") == target]
    if kind:
        hits = [e for e in hits if e["kind"] == kind]
    if not hits:
        return None
    return max(hits, key=lambda e: e["w"] * e["h"])


def resolve(shot: Shot, items: list[dict],
            size: tuple[int, int]) -> tuple[list[tuple[Mark, tuple]], int]:
    """Boîte de chaque repère, en pixels, et le nombre de repères manqués."""
    width, height = size
    boxes: list[tuple[Mark, tuple]] = []
    lost = 0
    for mark in shot.marks:
        found = _best_match(items, mark.target, mark.kind)
        if found is None:
            print(f"  [!] {shot.name} : élément introuvable « {mark.target} »")
            lost += 1
            continue
        x, y, w, h = found["x"], found["y"], found["w"], found["h"]
        if mark.span:
            other = _best_match(items, mark.span)
            if other is None:
                print(f"  [!] {shot.name} : extension introuvable « {mark.span} »")
                lost += 1
            else:
                x2 = max(x + w, other["x"] + other["w"])
                y2 = max(y + h, other["y"] + other["h"])
                x, y = min(x, other["x"]), min(y, other["y"])
                w, h = x2 - x, y2 - y
        if y + h > height + 1 or x + w > width + 1 or x < -1 or y < -1:
            print(f"  [!] {shot.name} : « {mark.target} » hors de l'image (contenu défilé)")
            lost += 1
            continue
        # La marge reste dans l'image : un panneau collé au bord garde son cadre entier.
        x0, y0 = max(STROKE // 2, x - PAD), max(STROKE // 2, y - PAD)
        x1 = min(width - STROKE // 2 - 1, x + w + PAD)
        y1 = min(height - STROKE // 2 - 1, y + h + PAD)
        box = (x0, y0, x1 - x0, y1 - y0)
        boxes.append((mark, box))
    return boxes, lost


# ─────────────────────────────────────────────────────────────────────────────
#  Dessin
# ─────────────────────────────────────────────────────────────────────────────

def _overlap(r1: tuple, r2: tuple) -> float:
    ax, ay, aw, ah = r1
    bx, by, bw, bh = r2
    return max(0.0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0.0, min(ay + ah, by + bh) - max(ay, by))


def detail_of(img):
    """Mesure du détail sous un disque : écart moyen entre pixels voisins.

    Un libellé, une icône ou un trait en ont beaucoup, un fond uni presque
    pas. Rattrape ce que le relevé des éléments ne nomme pas (texte d'un
    paragraphe, image d'une vidéo).
    """
    import numpy as np

    gray = np.asarray(img.convert("L"), dtype=np.float32)
    grad = np.zeros_like(gray)
    grad[:, 1:] += np.abs(np.diff(gray, axis=1))
    grad[1:, :] += np.abs(np.diff(gray, axis=0))

    def detail(rect: tuple) -> float:
        x, y, w, h = (int(round(v)) for v in rect)
        part = grad[max(0, y):max(0, y + h), max(0, x):max(0, x + w)]
        return float(part.mean()) if part.size else 0.0
    return detail


# Poids du détail (écart moyen de 0 à ~60) face au recouvrement en px² :
# couvrir un libellé coûte plus que mordre sur le trait d'un autre cadre.
DETAIL_WEIGHT = 80.0


def badge_center(box: tuple, anchor: str, size: tuple[int, int],
                 avoid: list[tuple] = (), detail=None) -> tuple[float, float]:
    """Centre de la pastille : hors du cadre et hors du texte.

    Posée sur le coin, la pastille cachait le début du libellé désigné
    (« pèce » pour « Espèce »). Règle : la pastille se pose au coin extérieur
    du cadre, en diagonale, sans toucher le trait ; le coin demandé d'abord,
    puis les trois autres, puis les coins intérieurs (un grand cadre a ses
    coins vides), puis le milieu d'un côté, dehors. L'emporte la place qui
    couvre le moins : boutons relevés, cadres des autres repères et
    pastilles déjà posées (`avoid`), détail de l'image sous elle, libellés
    compris (`detail`) ; à égalité, la première de cet ordre.
    """
    x, y, w, h = box
    width, height = size
    # Distance diagonale : le disque (rayon R) ne touche pas le trait du cadre.
    d = math.ceil((R + STROKE / 2 + 1) / math.sqrt(2))
    inner = R + STROKE + 2
    outer = {
        "tl": (x - d, y - d), "tr": (x + w + d, y - d),
        "bl": (x - d, y + h + d), "br": (x + w + d, y + h + d),
    }
    inside = {
        "tl": (x + inner, y + inner), "tr": (x + w - inner, y + inner),
        "bl": (x + inner, y + h - inner), "br": (x + w - inner, y + h - inner),
    }
    order = [anchor] + [c for c in ("tl", "tr", "bl", "br") if c != anchor]
    # Puis le milieu d'un côté, dehors : au-dessus, dessous, à gauche, à droite.
    gap = R + STROKE / 2 + 1
    sides = [(x + w / 2, y - gap), (x + w / 2, y + h + gap), (x - gap, y + h / 2), (x + w + gap, y + h / 2)]
    candidates = [outer[c] for c in order]
    if w > 6 * R and h > 4 * R:
        candidates += [inside[c] for c in order]
    candidates += sides
    best, best_cost = None, None
    interior = (x + STROKE, y + STROKE, w - 2 * STROKE, h - 2 * STROKE)
    inner_spots = set(inside.values())
    for rank, spot in enumerate(candidates):
        # Au bord de l'image, la place est rentrée juste ce qu'il faut ; elle
        # mord alors sur le cadre, ce que son coût compte (sauf aux coins
        # intérieurs, choisis pour être dedans).
        cx, cy = max(R, min(width - R, spot[0])), max(R, min(height - R, spot[1]))
        disk = (cx - R, cy - R, 2 * R, 2 * R)
        cost = sum(_overlap(disk, rect) for rect in avoid) + 2.0 * rank
        if spot not in inner_spots:
            cost += 4.0 * _overlap(disk, interior)
        if detail is not None:
            cost += DETAIL_WEIGHT * detail(disk)
        if best_cost is None or cost < best_cost:
            best, best_cost = (cx, cy), cost
    if best is not None:
        return best
    cx, cy = outer[anchor]
    return max(R, min(width - R, cx)), max(R, min(height - R, cy))


def draw_marker(img, number: int, box: tuple, center: tuple[float, float]) -> None:
    from PIL import Image, ImageDraw
    x, y, w, h = box
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    # Halo sombre sous le trait ambre : lisible sur fond clair comme sur fond sombre.
    od.rounded_rectangle([x - 2, y - 2, x + w + 2, y + h + 2], radius=8,
                         outline=(0, 0, 0, 130), width=STROKE + 4)
    od.rounded_rectangle([x, y, x + w, y + h], radius=6,
                         outline=MARK + (255,), width=STROKE)
    img.alpha_composite(overlay)

    cx, cy = center
    d = ImageDraw.Draw(img)
    d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=(0, 0, 0, 150))
    d.ellipse([cx - R + 3, cy - R + 3, cx + R - 3, cy + R - 3], fill=MARK)
    f = font(20)
    text = str(number)
    bbox = d.textbbox((0, 0), text, font=f)
    d.text((cx - (bbox[2] - bbox[0]) / 2, cy - (bbox[3] - bbox[1]) / 2 - 2),
           text, font=f, fill=TEXT_ON_MARK)


def build_zoom_sheet(base, shot: Shot, boxes: list[tuple[Mark, tuple]]):
    from PIL import Image, ImageDraw
    zooms = [(i + 1, m, b) for i, (m, b) in enumerate(boxes) if m.zoom]
    if not zooms:
        return None

    scale = shot.zoom_scale
    pad, gap, cap_h = 18, 16, 34
    tiles = []
    for number, mark, (x, y, w, h) in zooms:
        crop = base.crop((max(0, x), max(0, y),
                          min(base.width, x + w), min(base.height, y + h)))
        crop = crop.resize((int(crop.width * scale), int(crop.height * scale)),
                           Image.LANCZOS)
        tiles.append((number, mark, crop))

    total_w = pad * 2 + sum(t.width for _, _, t in tiles) + gap * (len(tiles) - 1)
    total_h = pad * 2 + cap_h + max(t.height for _, _, t in tiles)

    sheet = Image.new("RGBA", (total_w, total_h), ZOOM_BG + (255,))
    d = ImageDraw.Draw(sheet)
    fx = pad
    for number, mark, tile in tiles:
        ty = pad + cap_h
        sheet.paste(tile, (fx, ty))
        d.rounded_rectangle([fx - 2, ty - 2, fx + tile.width + 2, ty + tile.height + 2],
                            radius=6, outline=ZOOM_FRAME, width=3)
        cx, cy = fx + R + 2, pad + cap_h // 2 - 2
        d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=MARK)
        f = font(20)
        bb = d.textbbox((0, 0), str(number), font=f)
        d.text((cx - (bb[2] - bb[0]) / 2, cy - (bb[3] - bb[1]) / 2 - 2),
               str(number), font=f, fill=TEXT_ON_MARK)
        d.text((cx + R + 10, cy - 10), mark.caption[:60], font=font(16), fill=LABEL_FG)
        fx += tile.width + gap
    return sheet


def shot_list() -> str:
    """La liste des captures à prendre, en tableau Markdown."""
    lines = ["| Fichier | Page | État à préparer | Repères, dans l'ordre | Cité dans |",
             "|---|---|---|---|---|"]
    for shot in SHOTS:
        marks = " ; ".join(f"{i}. {m.caption}" for i, m in enumerate(shot.marks, start=1))
        lines.append(f"| `images/{shot.name}.png` | {shot.page} | {shot.state} | "
                     f"{marks or 'aucun, capture telle quelle'} | {shot.used_in} |")
    return "\n".join(lines)


def _raw(shot: Shot) -> Path | None:
    for suffix in (".png", ".jpg"):
        path = SRC / f"{shot.name}{suffix}"
        if path.is_file():
            return path
    return None


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Annote les captures de la documentation.")
    parser.add_argument("--liste", action="store_true",
                        help="affiche la liste des captures à prendre et s'arrête")
    args = parser.parse_args()
    if args.liste:
        print(shot_list())
        return 0

    from PIL import Image

    if not GEOMETRY.is_file():
        print(f"[!] {GEOMETRY} absent : lancez d'abord capture_screenshots.py")
        return 1
    geometry = json.loads(GEOMETRY.read_text(encoding="utf-8"))

    OUT.mkdir(parents=True, exist_ok=True)
    legend_lines = ["# Légendes des captures annotées", "",
                    "Généré par `annotate_screenshots.py`. Même ordre que dans le manuel.",
                    ""]
    missing = 0

    for shot in SHOTS:
        src = _raw(shot)
        if src is None:
            print(f"[!] Capture absente : brut/{shot.name}.png")
            missing += 1
            continue
        final = FINAL / f"{shot.name}.png"
        if not shot.marks:
            if src.suffix == ".png":
                shutil.copyfile(src, final)
            else:
                Image.open(src).convert("RGB").save(final, optimize=True)
            print(f"  -> {final.name}  (sans repère)")
            continue
        items = geometry.get(shot.name)
        if not items:
            print(f"[!] Aucun repère relevé pour {shot.name}")
            missing += 1
            continue

        base = Image.open(src).convert("RGBA")
        boxes, lost = resolve(shot, items, base.size)
        missing += lost
        if not boxes:
            print(f"[!] {shot.name} : aucun repère résolu")
            continue

        annotated = base.copy()
        detail = detail_of(base)
        # Ce qu'une pastille ne doit pas couvrir : les boutons relevés (une
        # icône seule n'a pas de texte), les cadres des autres repères et les
        # pastilles déjà posées. Les libellés se voient au détail de l'image
        # (`detail_of`) : leur rectangle relevé occupe souvent toute la
        # largeur de la ligne, vide compris.
        texts = [(float(i["x"]), float(i["y"]), float(i["w"]), float(i["h"])) for i in items
                 if "Button" in str(i.get("kind") or "")
                 and 0 < float(i["w"]) * float(i["h"]) < 60000]
        placed: list[tuple] = []
        for index, (mark, box) in enumerate(boxes, start=1):
            others = [b for j, (_, b) in enumerate(boxes, start=1) if j != index]
            frames = [edge for bx, by, bw, bh in others for edge in (
                (bx - STROKE, by - STROKE, bw + 2 * STROKE, 2 * STROKE),
                (bx - STROKE, by + bh - STROKE, bw + 2 * STROKE, 2 * STROKE),
                (bx - STROKE, by - STROKE, 2 * STROKE, bh + 2 * STROKE),
                (bx + bw - STROKE, by - STROKE, 2 * STROKE, bh + 2 * STROKE))]
            avoid = texts + frames + placed
            cx, cy = badge_center(box, mark.anchor, annotated.size, avoid, detail)
            draw_marker(annotated, index, box, (cx, cy))
            placed.append((cx - R, cy - R, 2 * R, 2 * R))
        annotated.convert("RGB").save(final, optimize=True)

        sheet = build_zoom_sheet(base, shot, boxes)
        if sheet is not None:
            sheet.convert("RGB").save(OUT / f"{shot.name}-zoom.png", optimize=True)

        legend_lines.append(f"## {shot.title} (`{shot.name}`)")
        legend_lines.append("")
        legend_lines.extend(f"{i}. {m.caption}" for i, (m, _) in enumerate(boxes, start=1))
        legend_lines.append("")
        print(f"  -> {final.name}  ({len(boxes)} repère(s))")

    (OUT / "legendes.md").write_text("\n".join(legend_lines) + "\n", encoding="utf-8")
    print(f"Captures annotées dans {FINAL}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
