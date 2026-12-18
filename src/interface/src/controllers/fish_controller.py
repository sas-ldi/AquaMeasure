from __future__ import annotations

from bisect import bisect_left, bisect_right
import sys
import threading
import time
from pathlib import Path
import weakref

import cv2
import numpy as np
from PySide6.QtCore import QCoreApplication, Property, QObject, QThread, QTimer, Signal, Slot
from shiboken6 import isValid as _qt_alive

from src.backend import model_threads
from src.backend.tracking_worker import ORIGIN_KEYFRAME, TrackingWorker
from src.controllers.measure_controller import MeasureController
from src.util import paths
from src.util import storage_config as _fish_vision_path  # noqa: F401  (rend src.annodb importable)
from src.util.log_model import LogModel
from src.util.wording import decimal
from src.annodb.event_types import icon_from  # noqa: E402
from src.annodb.measurement_doubt import auto_length_refusal  # noqa: E402
from src.annodb.seed_madagascar import madagascar_proposal  # noqa: E402


# ── Suivi d'un poisson (lot U) ────────────────────────────────────────────────
# Un seul geste, `toggleFollow(type)` : il ouvre le suivi, le même le ferme.
# Le calcul du trajet part à la fermeture ; le poisson perdu, il s'arrête à la
# dernière image sûre et la durée bornée est écrite quand même. Plus aucune
# attente de reprise : pour prolonger, on rouvre un suivi plus loin.
ASSIST_IDLE = "idle"
ASSIST_RUNNING = "running"
# Ancien nom gardé jusqu'à la dernière fusion du lot U : plus aucun état ne
# le prend.
ASSIST_WAITING = "waiting"

# Ce que lit tout l'écran (`Fish.followState`).
FOLLOW_NONE = ""
FOLLOW_OPEN = "ouvert"
FOLLOW_COMPUTING = "calcul"
# Un autre geste pendant un suivi (même phrase que la fiche).
FOLLOW_ENGAGED_TEXT = "Arrêtez d'abord le suivi en cours."
FOLLOW_END_BEFORE_START_TEXT = "« Fin » doit être après « Début » : avancez dans la vidéo"

# Recouvrement minimal pour considérer qu'une bbox de l'image et la bbox
# enregistrée d'une observation désignent le même poisson.
FOCUS_MATCH_IOU = 0.3
# Cadre d'un poisson enregistré déjà présent sur l'image (tracé dans cette
# séance) : recouvrement au-delà duquel on ne le pose pas une seconde fois.
SAVED_BOX_MATCH_IOU = 0.9

# Report d'un cadre d'une vue sur l'autre (images rectifiées : mêmes lignes).
# Le décalage horizontal se cherche sur toute la ligne (un poisson proche des
# caméras est décalé de plus du tiers de l'image : 622 px sur 1920 à l'essai
# du 17/12/2026) ; score de corrélation minimal, et nombre de cadres reportés
# par image.
STEREO_BOX_MIN_SCORE = 0.35
# Recouvrement au-delà duquel un cadre détecté est le même poisson que celui
# de la fiche ouverte (il n'est alors pas ajouté une seconde fois).
SAME_FISH_IOU = 0.5
# Espèces arrivées en rafale après la détection : un affichage par période.
SPECIES_PUBLISH_MS = 100
# Écart-type minimal (niveaux de gris) d'un cadre pour chercher son double.
STEREO_BOX_MIN_TEXTURE = 2.0
STEREO_BOX_PATCH_PX = 64
STEREO_BOX_MAX_PROJECTED = 40
# Une mesure de la séance (x arrondis au dixième de pixel) et la même relue en
# base (au centième) : mêmes x de A et B, à cet écart près.
SAME_MEASURE_PX = 0.1

# Comete des pistes non travaillees : trois secondes a 30 img/s. Au-dela,
# l'ecran devient illisible des qu'il y a plusieurs poissons.
TRAIL_SPAN_FRAMES = 90
# Plafond de points d'un trajet peint. La piste travaillee montre tout son
# parcours ; a 30 img/s cela fait 400 points au bout de treize secondes, et
# repeindre plus que cela soixante fois par seconde coute plus cher que le
# decodage video lui-meme.
TRAIL_MAX_POINTS = 400


def _reference_species_name(name: str) -> str:
    """Nom d'espèce proposé par l'IA, passé par la liste de référence : le
    même nom, son genre ou sa famille, ou vide s'il est écarté. Même règle
    que la fiche (`madagascar_proposal`)."""
    name = str(name or "").strip()
    kept = madagascar_proposal("", "", name) if name else None
    return (kept[2] or kept[1] or kept[0]) if kept else ""


def _empty_focus_box() -> dict:
    return {
        "valid": False,
        "x1": 0.0,
        "y1": 0.0,
        "x2": 0.0,
        "y2": 0.0,
        "frame": -1,
        "label": "",
        "annId": "",
    }


def _image_print(image) -> tuple:
    """Empreinte légère d'une image : forme et un pixel sur 32 en tous sens."""
    import hashlib

    sample = np.ascontiguousarray(image[::32, ::32])
    return (tuple(image.shape), hashlib.blake2b(sample.tobytes(), digest_size=8).hexdigest())


def _strip_disparity(src, dst, box: dict, *, to_right: bool) -> float | None:
    """Décalage horizontal (>= 0) du contenu d'un cadre entre deux vues rectifiées.

    `src` porte le cadre ; on cherche son centre dans `dst`, sur les mêmes
    lignes : vers la gauche de l'image quand on va de la vue gauche à la vue
    droite (`to_right`), vers la droite dans l'autre sens. Une seule
    corrélation sur une bande réduite : quelques dixièmes de milliseconde par
    cadre, là où l'appariement point par point de la mesure en coûtait des
    centaines. `None` si rien ne ressemble assez.
    """
    if src is None or dst is None:
        return None
    height, width = src.shape[:2]
    x1 = int(max(0, min(width, round(float(box["x1"])))))
    x2 = int(max(0, min(width, round(float(box["x2"])))))
    y1 = int(max(0, min(height, round(float(box["y1"])))))
    y2 = int(max(0, min(height, round(float(box["y2"])))))
    if x2 - x1 < 6 or y2 - y1 < 6 or dst.shape[:2] != (height, width):
        return None
    # Cœur du cadre : moins de fond, qui lui ne se décale pas comme le poisson.
    mx, my = int((x2 - x1) * 0.15), int((y2 - y1) * 0.15)
    px1, px2, py1, py2 = x1 + mx, x2 - mx, y1 + my, y2 - my
    # Toute la ligne du côté où le poisson peut être : rien à gauche de 0,
    # rien à droite du bord.
    sx1, sx2 = (0, px2) if to_right else (px1, width)
    patch = src[py1:py2, px1:px2]
    strip = dst[py1:py2, sx1:sx2]
    if patch.ndim == 3:
        patch = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        strip = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
    scale = min(1.0, STEREO_BOX_PATCH_PX / float(max(px2 - px1, py2 - py1)))
    if scale < 1.0:
        patch = cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        strip = cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    if (patch.shape[0] < 3 or patch.shape[1] < 3 or strip.shape[0] != patch.shape[0]
            or strip.shape[1] < patch.shape[1]):
        return None
    # Cadre sans texture (eau uniforme, image saturée) : OpenCV le dit
    # « ressemblant à 100 % » partout, et le premier endroit gagnait, un
    # décalage faux de toute la bande (530 px au banc du 30/11).
    if float(patch.std()) < STEREO_BOX_MIN_TEXTURE:
        return None
    scores = cv2.matchTemplate(strip, patch, cv2.TM_CCOEFF_NORMED)
    scores = np.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
    _low, best, _low_at, best_at = cv2.minMaxLoc(scores)
    if best < STEREO_BOX_MIN_SCORE:
        return None
    found = sx1 + best_at[0] / scale
    shift = (px1 - found) if to_right else (found - px1)
    return float(max(0.0, shift))


def _box_iou(a: dict, b: dict) -> float:
    ix1 = max(float(a["x1"]), float(b["x1"]))
    iy1 = max(float(a["y1"]), float(b["y1"]))
    ix2 = min(float(a["x2"]), float(b["x2"]))
    iy2 = min(float(a["y2"]), float(b["y2"]))
    iw = ix2 - ix1
    ih = iy2 - iy1
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    area_a = max(0.0, float(a["x2"]) - float(a["x1"])) * max(0.0, float(a["y2"]) - float(a["y1"]))
    area_b = max(0.0, float(b["x2"]) - float(b["x1"])) * max(0.0, float(b["y2"]) - float(b["y1"]))
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


NO_FRAME_TEXT = "Pas de frame"
# Cadre tracé à droite, non retrouvé à gauche, sans aucun écart connu entre
# les vues sur la prise. Les points A et B d'une mesure ne sont pas en base
# (measurement_doubt.py) : après une réouverture, les poissons déjà mesurés
# ne redonnent pas cet écart, le texte ne dit donc pas qu'il n'y en a aucun.
NO_SHIFT_REFERENCE_TEXT = (
    "Poisson non retrouvé sur la vue de gauche, et aucun repère d'écart "
    "entre les vues sur cette prise : tracez son cadre sur la vue de gauche"
)


def worker_db_pool():
    """Pool de la base au début d'une lecture de fil (voir `_release_db_connections`).

    Ne crée rien : ni moteur, ni dossier.
    """
    try:
        from src.annodb import connection

        engine = connection._engine
        return engine.pool if engine is not None else None
    except Exception:  # noqa: BLE001 - la lecture dira elle-même la panne
        return None


def worker_db_ready() -> bool:
    """La base existe-t-elle encore ? Un fil de lecture ne la recrée jamais.

    Une relecture partie juste avant la fermeture (ou la fin d'un test qui
    efface sa base) recréait le fichier et son dossier en passant par
    `_ensure_db` : la base restait tenue, le dossier ne s'effaçait plus.
    """
    try:
        from src.annodb.connection import get_db_path

        return get_db_path().is_file()
    except Exception:  # noqa: BLE001
        return False


class _DetectWorker(QThread):
    """Détection d'une image : les cadres d'abord, puis l'espèce de chacun.

    Sur processeur, classer 17 poissons prenait ~18 s avant qu'un seul cadre
    s'affiche (constat de l'équipe IA, 30/11/2026), alors que la détection
    seule en prend ~0,1 s (ONNX). Les cadres partent donc dès la détection
    (`finished_ok`), puis Fishial classe chaque cadre l'un après l'autre
    (`species_ready`), dans ce fil : l'interface ne gèle jamais, et une
    nouvelle détection (ou la lecture) interrompt les espèces encore à venir.
    """

    finished_ok = Signal(list, object)
    # Index du cadre dans la liste de `finished_ok`, et le cadre enrichi.
    species_ready = Signal(int, dict)
    # Cadres classés, et secondes passées à les classer.
    species_done = Signal(int, float)
    failed = Signal(str)

    def __init__(self, frame_bgr, conf: float, parent=None):
        """`frame_bgr` : l'image, ou une fonction qui la lit dans ce fil."""
        super().__init__(parent)
        self._frame = frame_bgr
        self._conf = conf

    def run(self):
        try:
            if callable(self._frame):
                self._frame = self._frame()
            if self._frame is None:
                self.failed.emit(NO_FRAME_TEXT)
                return
            import fish_detect
            import fish_detectors as fd

            reg = fd.registry()
            if not reg.is_available():
                spec = reg.active_spec()
                label = spec.label if spec else "Aucun modele"
                self.failed.emit(f"{label} - {reg.unavailable_reason()}")
                return
            # Chaine produit complete : detecteur actif, puis classification
            # Fishial de chaque crop. Appeler directement reg.detect() ici
            # court-circuitait silencieusement tout le second etage ; il
            # tourne toujours, mais APRES l'affichage des cadres.
            boxes = fish_detect.detect_fish(
                self._frame,
                conf=self._conf,
                classify_species=False,
            )
            boxes = [dict(box, _detect_id=index) for index, box in enumerate(boxes or [])]
            self.finished_ok.emit(boxes, self._frame)
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        if self.isInterruptionRequested():
            return
        self._classify(boxes)

    def _classify(self, boxes: list[dict]) -> None:
        """Second étage Fishial, un cadre à la fois, interruptible."""
        if not boxes:
            return
        try:
            import fishial_classify as fc

            if not fc.is_available():
                return
        except Exception:  # noqa: BLE001 - la détection reste valable sans espèces
            return
        import time

        start = time.perf_counter()
        done = 0
        for index, box in enumerate(boxes):
            if self.isInterruptionRequested():
                break
            try:
                enriched = fc.classify_boxes(self._frame, [box])
                enriched = dict(enriched[0]) if enriched else dict(box)
            except Exception as exc:  # noqa: BLE001 - cause gardée sur le cadre
                enriched = dict(box, species_error=str(exc))
            self.species_ready.emit(index, enriched)
            done += 1
        self.species_done.emit(done, time.perf_counter() - start)


def _fishial_absent_reason() -> str:
    """`fishial_classify.ABSENT_REASON`, la phrase que l'écran reconnaît."""
    root = str(paths.app_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        import fishial_classify

        return fishial_classify.ABSENT_REASON
    except Exception:  # noqa: BLE001 - module absent : l'état dira « en panne »
        return ""


# Nom gardé pour les appelants ; la phrase vit dans fishial_classify.
FISHIAL_ABSENT_REASON = _fishial_absent_reason()
# Échec passager de Fishial (mémoire, chargement) : nouvel essai au prochain
# besoin, au plus une fois par minute ; « en panne » après deux échecs de
# suite seulement (lot T, E12). Un manque définitif (modèle ou composants
# absents) est dit tout de suite.
FISHIAL_RETRY_S = 60.0
FISHIAL_FAILURES_MAX = 2


class _FishialWarmupWorker(QThread):
    """Charge le second etage Fishial hors du fil d'interface, une fois.

    Mesure dans ce venv : 7,75 s au PREMIER appel (chargement du modele),
    0,02 s ensuite. Payer ces huit secondes au milieu d'un lasso etait
    inacceptable ; on les paie ici, pendant que l'utilisateur cale sa video.

    Le worker ne fait rien d'autre que classer une vignette noire : c'est la
    meme chaine que la detection (`fishial_classify.classify_boxes`, galerie
    comprise), donc le meme moteur reste en cache derriere.
    """

    finished_ok = Signal(bool, str)

    def run(self):
        try:
            import fishial_classify as fc

            if not fc.is_available():
                self.finished_ok.emit(False, fc.unavailable_reason() or fc.ABSENT_REASON)
                return
            if self.isInterruptionRequested():
                # Fermeture demandée avant le chargement : ne pas le commencer.
                return
            probe = np.zeros((64, 64, 3), dtype=np.uint8)
            result = fc.classify_boxes(
                probe, [{"x1": 0.0, "y1": 0.0, "x2": 63.0, "y2": 63.0}],
            )
            error = str(result[0].get("species_error") or "") if result else ""
            self.finished_ok.emit(not error, error)
        except Exception as exc:
            # Un prechauffage rate ne doit jamais empecher l'application de
            # servir : on retient la cause et on continue sans proposition.
            self.finished_ok.emit(False, str(exc))


def _initial_confidence() -> float:
    """Seuil par defaut du modele actif, avec repli si le registre echoue."""
    try:
        import fish_detectors as fd

        return float(fd.registry().confidence_for_active())
    except Exception:
        return 0.25


class FishController(QObject):
    fishIaEnabledChanged = Signal()
    autoOnPauseChanged = Signal()
    trackingEnabledChanged = Signal()
    showTrailsChanged = Signal()
    confidenceChanged = Signal()
    fishCountChanged = Signal()
    frameCountReadyChanged = Signal()
    statusTextChanged = Signal()
    busyChanged = Signal()
    detectionChanged = Signal()
    overlayChanged = Signal()
    selectedFishIndexChanged = Signal()
    focusBoxChanged = Signal()
    trackSelected = Signal(int)
    followingChanged = Signal()
    assistChanged = Signal()
    grazingWorkflowChanged = Signal()
    behaviorSeedChanged = Signal()
    # État du modèle d'espèces Fishial, pour la ligne « IA » (lot H1).
    fishialStatusChanged = Signal()
    trackingAvailabilityChanged = Signal()
    # Annotations et intervalles de la vidéo, relus hors du fil de l'interface.
    _overlayDataRead = Signal(object)

    def __init__(self, measure: MeasureController, parent=None):
        super().__init__(parent)
        self._measure = measure
        self._logs = LogModel(self)
        self._fish_ia = True
        self._auto_pause = True
        self._tracking = False
        # Suivi possible sur ce poste (module et modèle YOLO), lu au premier
        # besoin puis à chaque changement de modèle : la fiche le dit avant
        # « Fin », pas seulement quand le calcul échoue.
        self._tracking_available: bool | None = None
        self._tracking_unavailable_reason = ""
        self._show_trails = True
        self._confidence = _initial_confidence()
        self._fish_count = 0
        # Dernier comptage notifié : (vidéo, image absolue, nombre, prêt).
        self._count_key: tuple | None = None
        self._frame_count_ready = False
        self._status = ""
        self._busy = False
        self._last_boxes: list = []
        self._manual_by_frame: dict[int, list] = {}
        self._manual_boxes: list = []
        # Cadres des poissons enregistrés de la vidéo ouverte, par image
        # ABSOLUE, lus dans le registre. Ils rejoignent les cadres manuels de
        # leur image quand elle s'affiche (une fois par observation) : rouvrir
        # une prise ou relancer l'application les remet sous les yeux.
        self._saved_by_abs: dict[int, list[dict]] = {}
        self._saved_consumed: set[str] = set()
        self._saved_armed = False
        # Corrections de cadres IA, limitées à leur image et à la paire ouverte.
        # None masque une proposition supprimée ; un dict conserve sa taxonomie.
        self._auto_box_edits: dict[int, dict[tuple, dict | None]] = {}
        self._selected_fish_index = -1
        self._overlay_boxes: list[dict] = []
        self._overlay_boxes_right: list[dict] = []
        # Décalages gauche -> droite déjà cherchés pour l'image affichée.
        self._right_shift_token: tuple | None = None
        self._right_shift_cache: dict[tuple, float | None] = {}
        # Décalages gauche/droite déjà sûrs sur la prise ouverte (poissons
        # retrouvés sur les deux vues, poissons mesurés) : un poisson tracé à
        # droite et non retrouvé à gauche y prend la médiane, plutôt que les
        # coordonnées de la vue droite (recette du 29/11 : cadre gauche
        # 1592, 1046, 1729, 1117, le même qu'à droite, donc à côté).
        self._prise_shifts: dict[tuple, float] = {}
        # Écarts des poissons déjà mesurés de la prise, relus en base (points A
        # et B, lot H) dans le fil de l'overlay et rangés par empreinte de
        # calibration : une prise rouverte retrouve son écart gauche/droite.
        self._stored_prise_shifts: dict[str, dict[tuple, float]] = {}
        self._stored_prise_shifts_path = ""
        self._overlay_trails: list[dict] = []
        self._overlay_behavior_markers: list[dict] = []
        self._overlay_frame = -1
        self._focus_box: dict = _empty_focus_box()
        # (clé image + cadre, écart) du dernier report à droite du cadre ouvert.
        self._focus_right_shift: tuple = (None, None)
        self._grazing_cache: list[dict] | None = None
        self._grazing_cache_path = ""
        self._grazing_index: dict[tuple[str, object], list[dict]] = {}
        self._grazing_index_source: list[dict] | None = None
        self._annotation_overlay_cache: dict | None = None
        self._annotation_overlay_cache_path = ""
        # Meme index, mais recale sur l'image brute affichee pendant la
        # lecture. Il est construit une fois par (video, calibration) et
        # jamais image par image : convertir des dizaines de milliers
        # d'echantillons soixante fois par seconde etait exclu.
        self._display_overlay_cache: dict | None = None
        self._display_overlay_token: tuple | None = None
        # Les deux caches ci-dessus se relisent hors du fil de l'interface
        # (changement de prise, écriture d'un comportement) : ~270 ms par
        # bascule sur le fil, relevé du 29/11/2026. Une relecture à la fois,
        # la dernière demande gagne ; `_overlay_gen` dit laquelle est la bonne.
        # Pendant la lecture, l'affichage garde l'index précédent de la même
        # vidéo (ou rien pour une vidéo neuve) ; qui a besoin de l'index juste
        # (`_boxes_for_qml` hors affichage, tests) attend la relecture.
        self._overlay_gen = 0
        self._overlay_pending_gen = -1
        self._overlay_cv = threading.Condition()
        self._overlay_wanted: tuple[int, str, bool] | None = None
        self._overlay_running = False
        self._overlay_done: dict | None = None
        self._overlay_thread = None
        self._overlay_stale: dict | None = None
        self._publishing_overlay = False
        self._overlayDataRead.connect(self._on_overlay_data_read)
        # Piste travaillee : son trajet reste visible pendant la lecture meme
        # sur les images ou elle n'a pas d'echantillon. Sans cela le trajet
        # clignotait des que le suivi avait un trou.
        self._pinned_track_key = ""
        self._following = False
        self._follow_lost_frame = -1
        self._follow_frames = 0
        # Suivi assiste In -> Out : machine a etats (voir _assist_*).
        self._assist_state = ASSIST_IDLE
        self._assist_start = -1
        self._assist_end = -1
        self._assist_cursor = -1
        self._assist_corrections = 0
        self._assist_message = ""
        self._assist_track_external_id = -1
        # Tous les suivis demandés pour ce passage (Début -> Fin et reprises),
        # retenus dès la demande : « Arrêter » garde et rattache sa partie
        # sûre, « Annuler » la retire ; une reprise annulée aussitôt, ou partie
        # d'une image illisible, ne fait pas oublier la piste du passage.
        self._assist_follow_generations: list[int] = []
        # Une seule machine à états, une seule issue. Il y en avait deux, que
        # départageait un drapeau `_track_only` : « Début / Fin et analyser »
        # écrivait toujours un intervalle de comportement, « In / Out » ne
        # rattachait que la piste. Le client n'a jamais voulu du premier
        # (« il fallait inventer une broute pour obtenir une piste ») : le
        # cycle et son drapeau ont disparu, le suivi ne fait plus qu'une
        # chose, produire la piste et la donner au poisson du registre.
        self._graze_state = "idle"
        self._graze_message = ""
        self._graze_behavior: tuple[str, str] | None = None
        # Poisson qui a déjà une piste : le suivi la prolonge (positions en
        # base, jamais réécrites) au lieu d'en ouvrir une seconde.
        self._graze_prolong: dict | None = None
        # Prise du suivi ouvert et sa dernière image affichée : un suivi clos
        # par une autre prise ou la fermeture est borné là, jamais à une
        # image de la prise suivante.
        self._graze_video = ""
        self._graze_last_abs = -1
        self._graze_seed_box: dict | None = None
        # Observation du registre figée en même temps que la bbox d'amorce :
        # c'est elle qui recevra la piste produite par le suivi. La sélection
        # peut changer entre « Début » et « Fin », le lien ne doit pas suivre.
        self._graze_seed_ann_id = ""
        self._graze_start_abs = -1
        self._graze_end_abs = -1
        self._tracker = None
        self._worker: _DetectWorker | None = None
        self._species_publish_pending = False
        self._boxes_seconds = 0.0
        # Second etage Fishial pour les bbox tracees a la main. None tant que
        # le prechauffage n'a pas repondu, True/False ensuite.
        self._fishial_ready: bool | None = None
        self._fishial_reason = ""
        self._fishial_warmup: _FishialWarmupWorker | None = None
        self._fishial_warmup_done = False
        # Échecs passagers de suite et heure du dernier essai (voir
        # FISHIAL_RETRY_S).
        self._fishial_failures = 0
        self._fishial_last_try = 0.0
        # Fils des modèles (préchauffage, détection, suivi) : sans parent Qt,
        # inscrits dans `model_threads`, arrêtés et attendus à `aboutToQuit`.
        # Enfants de ce contrôleur, ils étaient détruits en marche avec lui
        # (fermeture pendant une détection, suivi actif, fin d'un test) :
        # qFatal, fast-fail 0xC0000409.
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)
        # « La fiche le dit une fois » : repeter l'absence de Fishial a chaque
        # rectangle transformerait un avertissement utile en bruit.
        self._fishial_notice_shown = False
        self._detect_seq = 0
        self._active_detect_seq = -1
        self._active_detect_frame: tuple[int, int] | None = None
        self._detect_rerun_pending = False
        self._active_follow_generation = -1
        self._active_worker_generation = -1
        self._active_persistence_generation = -1
        self._persistence_error_generation = -1
        self._active_range_generation = -1
        self._data = None
        self._auto_detect_timer = QTimer(self)
        self._auto_detect_timer.setSingleShot(True)
        self._auto_detect_timer.setInterval(350)
        self._auto_detect_timer.timeout.connect(self._run_auto_detect)
        # « Un poisson est-il désigné ? » se déduit de trois sources (bbox
        # choisie, bbox unique, ligne du registre affichée) : les boutons QML
        # ont besoin d'une seule notification, pas de recopier la règle.
        self.overlayChanged.connect(self.behaviorSeedChanged)
        self.selectedFishIndexChanged.connect(self.behaviorSeedChanged)
        self.focusBoxChanged.connect(self.behaviorSeedChanged)
        measure.frameIndexChanged.connect(self._on_frame_changed)
        measure.playingChanged.connect(self._on_play_state_changed)
        measure.leftVideoChanged.connect(self._on_videos_changed)
        measure.rightVideoChanged.connect(self._on_videos_changed)
        measure.framesUpdated.connect(self._on_measure_frames_updated)
        distance_changed = getattr(measure, "distanceMmChanged", None)
        if distance_changed is not None:
            distance_changed.connect(self._remember_measured_shift)
        # La frise (taille, synchro) n'est connue qu'une fois les vidéos
        # ouvertes : c'est là que les cadres enregistrés trouvent leur image.
        for name in ("frameCountChanged", "videoMetaChanged"):
            signal = getattr(measure, name, None)
            if signal is not None:
                signal.connect(self._on_frise_ready)

    @Property(QObject, constant=True)
    def logs(self):
        return self._logs

    def set_data_controller(self, data) -> None:
        self._data = data
        signal = getattr(data, "grazingOverlayChanged", None)
        if signal is not None:
            signal.connect(self.invalidateGrazingCache)
        signal = getattr(data, "registryChanged", None)
        if signal is not None:
            signal.connect(self.invalidateGrazingCache)
            signal.connect(self._on_registry_changed)

    def _invalidate_box_selection(self) -> None:
        """Invalide Fish et Data avant de remplacer une collection de bbox."""
        if self._selected_fish_index >= 0:
            self.setSelectedFishIndex(-1)
        if self._data is not None and self._data.selectedBoxIndex >= 0:
            self._data.selectBoxIndex(-1)

    def _fiche_box_index(self) -> int:
        """Index du cadre sous la fiche ouverte (nouvelle ou enregistrée), -1 sinon."""
        data = self._data
        # Suivi ou tracking : le cadre suit le poisson, il doit bouger.
        if data is None or self._following or self._tracking:
            return -1
        if not (getattr(data, "draftActive", False) or getattr(data, "selectedAnnId", "")):
            return -1
        index = int(getattr(data, "selectedBoxIndex", -1))
        return index if 0 <= index < len(self._combined_boxes()) else -1

    def _replace_last_boxes(self, boxes: list) -> None:
        """Remplace les cadres proposés par l'IA.

        Fiche ouverte (recette du 30/11 : une détection arrivée fiche ouverte
        la fermait, ses points avec) : le cadre du poisson en cours reste, à
        sa place, et la fiche le suit ; seuls les autres cadres changent. Un
        cadre de l'IA sous la fiche n'est pas remplacé par son double de la
        nouvelle détection.
        """
        here = (str(self._measure.leftVideo or ""), int(self._measure.frameIndex))
        same_image = here == getattr(self, "_boxes_image", None)
        self._boxes_image = here
        index = self._fiche_box_index() if same_image else -1
        if index < 0:
            # Autre image, autre vidéo, ou aucune fiche : rien à garder.
            self._invalidate_box_selection()
            self._last_boxes = self._apply_auto_box_edits(boxes)
            return
        old_count = len(self._last_boxes)
        fresh = self._apply_auto_box_edits(boxes)
        if index < old_count:
            kept = {k: v for k, v in self._last_boxes[index].items() if k != "_detect_id"}
            fresh = [b for b in fresh if _box_iou(b, kept) < SAME_FISH_IOU]
            new_index = min(index, len(fresh))
            fresh.insert(new_index, kept)
        else:
            new_index = len(fresh) + (index - old_count)   # cadre tracé à la main
        self._last_boxes = fresh
        if new_index != index:
            if self._selected_fish_index >= 0:
                self.setSelectedFishIndex(new_index)
            self._data.follow_box_index(new_index)

    @staticmethod
    def _auto_box_key(box: dict) -> tuple:
        # Le nom proposé peut varier lors d'une nouvelle détection. Il ne fait
        # donc pas partie de l'identité du cadre dont l'utilisateur a pris la main.
        return tuple(box.get("_edit_source_key") or (
            str(box.get("db_track_id") or ""),
            int(box.get("track_id", -1) if box.get("track_id") is not None else -1),
            *(round(float(box.get(axis, 0)), 3) for axis in ("x1", "y1", "x2", "y2")),
        ))

    def _apply_auto_box_edits(self, boxes: list) -> list:
        edits = self._auto_box_edits.get(int(self._measure.frameIndex), {})
        if not edits:
            return list(boxes)
        result = []
        for box in boxes:
            corrected = edits.get(self._auto_box_key(box), box)
            if corrected is not None:
                result.append(dict(corrected))
        return result

    @Slot(int)
    def annotateBoxAtIndex(self, box_index: int):
        """Clic droit sur bbox - ajout au registre session (vue gauche, pause)."""
        if self._measure.playing:
            self._set_status("Mettez en pause pour ajouter au registre")
            return
        if box_index < 0:
            self._set_status("Aucune bbox sous le curseur")
            return
        self.setSelectedFishIndex(box_index)
        self._logs.append(f"Clic droit → registre (bbox #{box_index})")
        self._set_status(f"Ajout bbox #{box_index}…")
        if self._data is None:
            self._set_status("Registre indisponible")
            return
        self._data.addObservationAtBoxIndex(box_index)

    @Property(bool, notify=fishIaEnabledChanged)
    def fishIaEnabled(self):
        return self._fish_ia

    @fishIaEnabled.setter
    def fishIaEnabled(self, v: bool):
        if self._fish_ia != v:
            self._fish_ia = v
            self._auto_detect_timer.stop()
            self._detect_seq += 1
            if not v:
                self._replace_last_boxes([])
                self._publish_overlay()
                self._set_status("IA desactivee")
            self.fishIaEnabledChanged.emit()
            if v:
                self._schedule_auto_detect()

    @Property(bool, notify=autoOnPauseChanged)
    def autoOnPause(self):
        return self._auto_pause

    @autoOnPause.setter
    def autoOnPause(self, v: bool):
        if self._auto_pause != v:
            self._auto_pause = v
            self.autoOnPauseChanged.emit()
            if v:
                self._schedule_auto_detect()

    @Property(bool, notify=trackingEnabledChanged)
    def trackingEnabled(self):
        return self._tracking

    @trackingEnabled.setter
    def trackingEnabled(self, v: bool):
        if self._tracking != v:
            self._tracking = v
            self.trackingEnabledChanged.emit()
            if v:
                self._init_tracker()
            else:
                self._shutdown_tracker()

    @Property(bool, notify=showTrailsChanged)
    def showTrails(self):
        return self._show_trails

    @showTrails.setter
    def showTrails(self, v: bool):
        if self._show_trails != v:
            self._show_trails = v
            self.showTrailsChanged.emit()
            self._publish_overlay()

    @Property(float, notify=confidenceChanged)
    def confidence(self):
        return self._confidence

    @confidence.setter
    def confidence(self, v: float):
        v = max(0.05, min(0.95, float(v)))
        if abs(self._confidence - v) > 1e-6:
            self._confidence = v
            self.confidenceChanged.emit()

    @Property(int, notify=fishCountChanged)
    def fishCount(self):
        return self._fish_count

    @Property(bool, notify=frameCountReadyChanged)
    def frameCountReady(self):
        return self._frame_count_ready

    def _set_frame_count_ready(self, value: bool) -> None:
        value = bool(value)
        if self._frame_count_ready != value:
            self._frame_count_ready = value
            self.frameCountReadyChanged.emit()

    @Property(str, notify=statusTextChanged)
    def statusText(self):
        return self._status

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(int, notify=overlayChanged)
    def lastBoxCount(self):
        return len(self._overlay_boxes)

    @Property(list, notify=overlayChanged)
    def overlayBoxes(self):
        return self._overlay_boxes

    @Property(list, notify=overlayChanged)
    def overlayBoxesRight(self):
        return self._overlay_boxes_right

    @Property(list, notify=overlayChanged)
    def overlayTrails(self):
        return self._overlay_trails

    @Property(list, notify=overlayChanged)
    def overlayBehaviorMarkers(self):
        """Pictogrammes ponctuels sans bbox interactive correspondante."""
        return self._overlay_behavior_markers

    @Property(int, notify=selectedFishIndexChanged)
    def selectedFishIndex(self):
        return self._selected_fish_index

    @Property("QVariantMap", notify=focusBoxChanged)
    def focusBox(self):
        """BBox de l'observation ouverte depuis le registre - repere visuel persistant."""
        return self._focus_box

    @Property("QVariantMap", notify=overlayChanged)
    def focusBoxRight(self):
        """Le cadre du poisson ouvert, reporté sur la vue de droite (même
        ligne, décalé de l'écart du poisson) ; non valide en lecture, pendant
        un suivi, hors de son image ou quand il n'y est pas retrouvé."""
        focus = self._focus_box
        if (not focus.get("valid") or self._measure.playing or self._following
                or int(focus.get("frame", -1)) != int(self._measure.frameIndex)):
            return _empty_focus_box()
        # Poisson mesuré : l'écart exact de ses points A et B.
        ann_id = str(focus.get("annId") or "")
        shift = next((value for key, value in self._measured_prise_shifts().items()
                      if len(key) >= 2 and ann_id and str(key[1]) == ann_id), None)
        if shift is None:
            rect_l, rect_r, token = self._rectified_now()
            if token is None:
                return _empty_focus_box()
            key = (token, self._shift_key(focus))
            if self._focus_right_shift[0] != key:
                self._focus_right_shift = (
                    key, _strip_disparity(rect_l, rect_r, focus, to_right=True))
            shift = self._focus_right_shift[1]
        if shift is None:
            return _empty_focus_box()
        return dict(focus, x1=float(focus["x1"]) - shift, x2=float(focus["x2"]) - shift)

    @Slot(str, int, float, float, float, float, str)
    def focusAnnotationBox(
        self,
        ann_id: str,
        frame: int,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        label: str,
    ):
        self._focus_box = {
            "valid": True,
            "x1": float(min(x1, x2)),
            "y1": float(min(y1, y2)),
            "x2": float(max(x1, x2)),
            "y2": float(max(y1, y2)),
            "frame": int(frame),
            "label": str(label),
            "annId": str(ann_id),
        }
        self.focusBoxChanged.emit()
        self.overlayChanged.emit()
        self._apply_focus_selection()

    @Slot()
    def clearFocusBox(self):
        if not self._focus_box.get("valid"):
            return
        self._focus_box = _empty_focus_box()
        self.focusBoxChanged.emit()
        self.overlayChanged.emit()

    def _apply_focus_selection(self):
        """Aligne la selection courante sur la bbox de la base quand l'IA a detecte le poisson."""
        if not self._focus_box.get("valid"):
            return
        if self._overlay_frame != self._focus_box.get("frame"):
            return
        best_idx = -1
        best_iou = 0.0
        for i, box in enumerate(self._overlay_boxes):
            iou = _box_iou(self._focus_box, box)
            if iou > best_iou:
                best_idx, best_iou = i, iou
        if best_idx < 0 or best_iou < FOCUS_MATCH_IOU:
            self._invalidate_box_selection()
            return
        self.setSelectedFishIndex(best_idx)
        if self._data is not None:
            self._data.selectBoxIndex(best_idx)

    @Slot()
    def invalidateGrazingCache(self):
        """À appeler après toute écriture de comportement, ponctuel ou suivi."""
        path = self._measure.leftVideo
        if path and self._annotation_overlay_cache_path == path and (
            self._annotation_overlay_cache is not None or self._grazing_cache is not None
        ):
            # Affiché pendant la relecture, jamais servi à qui attend l'index juste.
            self._overlay_stale = {
                "path": path,
                "cache": self._annotation_overlay_cache,
                "grazing": self._grazing_cache if self._grazing_cache_path == path else None,
            }
        self._grazing_cache = None
        self._grazing_index = {}
        self._grazing_index_source = None
        self._annotation_overlay_cache = None
        # Le miroir recale derive de ce cache-la : le laisser en place aurait
        # rejoue les positions d'avant l'ecriture, recalees mais perimees.
        self._display_overlay_cache = None
        self._display_overlay_token = None
        self._request_overlay_data()
        self._publish_overlay()

    # ── Relecture des annotations hors du fil de l'interface ───────────

    def forgetTrackPositions(self, external_id: int, frames=None) -> None:  # noqa: N802
        """Un suivi vient d'être supprimé en base : ses positions quittent
        aussi la mémoire d'affichage (sinon le tracé reste à l'écran)."""
        tracker = self._tracker
        if tracker is None or int(external_id) < 0:
            return
        tracker.forget_positions(int(external_id), frames)
        tracker.flush_now()     # barrière : la commande est passée
        self._boxes_image = None
        self._replace_last_boxes([
            box for box in self._last_boxes
            if int(box.get("track_id", box.get("trackId", -1)) or -1) != int(external_id)])

    def _request_overlay_data(self, purge: bool = False) -> None:
        """Relit annotations et intervalles de la vidéo dans un fil de travail.

        `purge` (ouverture d'une prise seulement, jamais pendant un suivi) :
        les pistes que rien ne porte sont d'abord retirées."""
        self._overlay_gen += 1
        path = self._measure.leftVideo
        if not path:
            self._overlay_pending_gen = -1
            return
        self._ensure_fv_path()
        self._overlay_pending_gen = self._overlay_gen
        with self._overlay_cv:
            pending = self._overlay_wanted
            purge = purge or bool(pending and pending[1] == path and pending[2])
            self._overlay_wanted = (self._overlay_gen, path, purge)
            if self._overlay_running:
                return
            self._overlay_running = True
        from src.controllers.data_controller import _start_worker

        self._overlay_thread = _start_worker(self._overlay_worker)

    def _overlay_worker(self) -> None:
        while True:
            with self._overlay_cv:
                wanted, self._overlay_wanted = self._overlay_wanted, None
                if wanted is None:
                    self._overlay_running = False
                    self._overlay_cv.notify_all()
                    return
            pool = worker_db_pool()
            try:
                gen, path, purge = wanted
                # Le ménage ne se demande qu'à l'ouverture d'une prise.
                purged = self._purge_orphan_tracks(path) if purge else 0
                result = self._read_overlay_data(gen, path)
                if purged:
                    result["purged_tracks"] = purged
            except Exception as exc:  # noqa: BLE001 - le fil ne meurt jamais en vol
                gen, path = wanted[:2]
                result = {"gen": gen, "path": path, "overlay_error": str(exc),
                          "cache": self._build_overlay_cache({}), "grazing": []}
            finally:
                from src.controllers.data_controller import _release_db_connections

                _release_db_connections(pool)
            with self._overlay_cv:
                self._overlay_done = result
                self._overlay_cv.notify_all()
            try:
                self._overlayDataRead.emit(result)
            except RuntimeError:  # contrôleur détruit entre-temps
                with self._overlay_cv:
                    self._overlay_running = False
                    self._overlay_cv.notify_all()
                return

    @staticmethod
    def _purge_orphan_tracks(path: str) -> int:
        """Retire les trajets de la prise que plus rien ne porte (ni poisson,
        ni événement) ; nombre retiré. Hors du fil de l'interface."""
        if not worker_db_ready():
            return 0
        try:
            import fish_annotate as fa

            return int(fa.purge_orphan_tracks(path))
        except Exception:  # noqa: BLE001 - le ménage ne bloque jamais l'ouverture
            return 0

    @staticmethod
    def _read_overlay_data(gen: int, path: str) -> dict:
        """Lectures en base de l'overlay, sans rien toucher à l'écran."""
        out: dict = {"gen": gen, "path": path}
        if not worker_db_ready():
            out["cache"] = FishController._build_overlay_cache({})
            out["grazing"] = []
            return out
        try:
            import fish_annotate as fa

            payload = fa.list_video_annotation_overlays(path)
        except Exception as exc:  # noqa: BLE001 - rendu à l'interface
            out["overlay_error"] = str(exc)
            payload = {}
        # L'index aussi se construit ici : des milliers d'échantillons de piste.
        out["cache"] = FishController._build_overlay_cache(payload)
        try:
            import fish_annotate as fa

            out["grazing"] = fa.list_grazing_intervals(path)
        except Exception:  # noqa: BLE001 - même repli que la lecture directe
            out["grazing"] = []
        try:
            import fish_annotate as fa

            out["measured_shifts"] = fa.measured_shifts_by_calibration(path)
        except Exception:  # noqa: BLE001 - sans écart relu, la prise repart de rien
            out["measured_shifts"] = {}
        return out

    def _overlay_loading(self, path: str) -> bool:
        return bool(path) and self._overlay_pending_gen >= 0 \
            and self._overlay_pending_gen == self._overlay_gen

    def _install_overlay_result(self, result: dict) -> bool:
        """Pose la relecture si elle est la dernière demandée pour cette vidéo."""
        path = self._measure.leftVideo
        if (
            result.get("gen") != self._overlay_gen
            or result.get("path") != path
            or self._overlay_pending_gen != self._overlay_gen
        ):
            return False
        self._overlay_pending_gen = -1
        self._overlay_stale = None
        if "overlay_error" in result:
            self._logs.append(f"[!] Relecture annotations : {result['overlay_error']}")
            # Lot S2 : dit aussi à l'écran (la console est partie).
            self._set_status(self.OVERLAY_UNREADABLE_TEXT)
        self._annotation_overlay_cache = result.get("cache") or self._build_overlay_cache({})
        self._annotation_overlay_cache_path = path
        self._grazing_cache = list(result.get("grazing") or [])
        self._grazing_cache_path = path
        if result.get("purged_tracks"):
            self._logs.append(
                f"{result['purged_tracks']} trajet(s) sans poisson ni événement retiré(s)")
        self._stored_prise_shifts = dict(result.get("measured_shifts") or {})
        self._stored_prise_shifts_path = path
        self._grazing_index = {}
        self._grazing_index_source = None
        self._display_overlay_cache = None
        self._display_overlay_token = None
        return True

    @Slot(object)
    def _on_overlay_data_read(self, result: dict) -> None:
        if self._install_overlay_result(result):
            self._publish_overlay()

    def _wait_overlay_data(self, timeout: float = 5.0) -> bool:
        """Attend la relecture en vol pour la vidéo affichée, puis la pose."""
        gen = self._overlay_gen
        with self._overlay_cv:
            self._overlay_cv.wait_for(
                lambda: (self._overlay_done or {}).get("gen") == gen
                or not self._overlay_running,
                timeout,
            )
            result = self._overlay_done
        return bool(result) and self._install_overlay_result(result)

    def waitOverlayData(self, timeout: float = 5.0) -> bool:  # noqa: N802
        """Relecture de l'overlay finie et posée (tests, captures)."""
        if not self._overlay_loading(self._measure.leftVideo):
            return True
        return self._wait_overlay_data(timeout)

    def _shown_while_loading(self, key: str):
        """Ce que l'affichage montre pendant la relecture : l'ancien index."""
        stale = self._overlay_stale or {}
        if stale.get("path") == self._measure.leftVideo:
            return stale.get(key)
        return None

    def tracking_flusher(self):
        """Callable forçant l'écriture des pistes en attente, ou None.

        Le worker de tracking écrit par lots : au moment où l'opérateur ajoute
        une observation, la piste n'est pas encore en base et l'annotation
        partait sans `track_id`. On remet ce déclencheur au thread qui écrit
        l'observation, pour qu'il flushe juste avant d'insérer.
        """
        worker = self._tracker
        if worker is None or not worker.isRunning():
            return None
        return worker.flush_now

    def _grazing_intervals(self) -> list[dict]:
        """Intervalles de broute de la vidéo courante, relus au minimum.

        Cette liste était rechargée depuis SQLite à chaque publication
        d'overlay, donc à chaque frame.
        """
        path = self._measure.leftVideo
        if not path:
            return []
        if self._grazing_cache is not None and self._grazing_cache_path == path:
            return self._grazing_cache
        if self._overlay_loading(path):
            if self._publishing_overlay:
                return self._shown_while_loading("grazing") or []
            if self._wait_overlay_data() and self._grazing_cache is not None:
                return self._grazing_cache
        try:
            import fish_annotate as fa

            self._ensure_fv_path()
            rows = fa.list_grazing_intervals(path)
        except Exception:
            rows = []
        self._grazing_cache = rows
        self._grazing_cache_path = path
        return rows

    @staticmethod
    def _grazing_covers(row: dict, abs_frame: int) -> bool:
        """Intervalle de broute couvrant cette frame ABSOLUE.

        Les intervalles historiques (index timeline) sont convertis en amont
        par fish_annotate ; ceux qui ne sont pas convertibles ne sont pas
        compares, faute de quoi la surbrillance porterait sur une autre image.
        """
        start = row.get("frame_start_abs")
        end = row.get("frame_end_abs")
        if start is None or end is None:
            return False
        return start <= abs_frame <= end

    @staticmethod
    def _behavior_badge(row: dict) -> dict:
        """Format minimal et stable consommé par le Canvas QML."""
        return {
            "key": str(row.get("event_type", row.get("key", "")) or ""),
            "label": str(row.get("event_label", row.get("label", "")) or ""),
            "symbol": str(row.get("event_symbol", row.get("symbol", "●")) or "●"),
            "icon": icon_from(row),
            "color": str(row.get("event_color", row.get("color", "#f59e0b")) or "#f59e0b"),
            "scope": str(row.get("scope", "interval") or "interval"),
        }

    def _active_interval_badges(
        self, db_track_id: str, external_track_id: int, abs_frame: int,
    ) -> list[dict]:
        badges: list[dict] = []
        seen: set[str] = set()
        rows = self._grazing_intervals()
        if self._grazing_index_source is not rows:
            index: dict[tuple[str, object], list[dict]] = {}
            for row in rows:
                track_db_id = str(row.get("track_db_id", "") or "")
                if track_db_id:
                    index.setdefault(("db", track_db_id), []).append(row)
                track_id = row.get("external_track_id")
                if track_id is not None:
                    index.setdefault(("external", int(track_id)), []).append(row)
            self._grazing_index = index
            self._grazing_index_source = rows
        candidates = self._grazing_index.get(("db", db_track_id), [])
        if not candidates and external_track_id >= 0:
            candidates = self._grazing_index.get(("external", external_track_id), [])
        for row in candidates:
            if not self._grazing_covers(row, abs_frame):
                continue
            badge = self._behavior_badge(row)
            key = badge["key"] or badge["label"]
            if key in seen:
                continue
            seen.add(key)
            badges.append(badge)
        return badges

    def _annotation_overlays(self) -> dict:
        """Index en mémoire pour une relecture fluide, sans SQL par frame."""
        path = self._measure.leftVideo
        if (
            self._annotation_overlay_cache is not None
            and self._annotation_overlay_cache_path == path
        ):
            return self._annotation_overlay_cache
        if self._overlay_loading(path):
            if self._publishing_overlay:
                # L'affichage n'attend pas la base : l'ancien index de cette
                # vidéo, ou rien pour une vidéo qui vient de s'ouvrir.
                return self._shown_while_loading("cache") or self._build_overlay_cache({})
            if self._wait_overlay_data() and self._annotation_overlay_cache is not None:
                return self._annotation_overlay_cache

        cache = self._build_overlay_cache({})
        self._annotation_overlay_cache = cache
        self._annotation_overlay_cache_path = path
        if not path:
            return cache
        try:
            import fish_annotate as fa

            self._ensure_fv_path()
            payload = fa.list_video_annotation_overlays(path)
        except Exception as exc:
            self._logs.append(f"[!] Relecture annotations : {exc}")
            self._set_status(self.OVERLAY_UNREADABLE_TEXT)
            return cache
        cache = self._build_overlay_cache(payload)
        self._annotation_overlay_cache = cache
        return cache

    @staticmethod
    def _build_overlay_cache(payload: dict) -> dict:
        """Index en mémoire de ce que `list_video_annotation_overlays` a lu."""
        cache = {
            "tracksByFrame": {},
            "instantByFrame": {},
            "trackPoints": {},
            "identificationsByDb": {},
            "identificationsByExternal": {},
        }
        for identity in payload.get("trackIdentifications", []):
            cache["identificationsByDb"][identity["trackDbId"]] = identity
            cache["identificationsByExternal"][identity["trackId"]] = identity

        for sample in payload.get("trackSamples", []):
            frame = int(sample.get("frameIndexAbs", -1))
            if frame < 0:
                continue
            box = {
                "x1": float(sample.get("x1", 0.0)),
                "y1": float(sample.get("y1", 0.0)),
                "x2": float(sample.get("x2", 0.0)),
                "y2": float(sample.get("y2", 0.0)),
                "track_id": int(sample.get("trackId", -1)),
                "db_track_id": str(sample.get("trackDbId", "") or ""),
                "cls_name": "fish",
                "conf": 0.0,
                "replay_track": True,
            }
            cache["tracksByFrame"].setdefault(frame, []).append(box)
            track_key = box["db_track_id"] or f"external:{box['track_id']}"
            points = cache["trackPoints"].setdefault(track_key, {
                "trackId": box["track_id"], "frames": [], "points": [],
            })
            points["frames"].append(frame)
            points["points"].append({
                "x": (box["x1"] + box["x2"]) * 0.5,
                "y": (box["y1"] + box["y2"]) * 0.5,
            })

        for marker in payload.get("instantAnnotations", []):
            frame = int(marker.get("frameIndexAbs", -1))
            if frame >= 0:
                cache["instantByFrame"].setdefault(frame, []).append(marker)
        return cache

    def _geometry_bbox_pixels(self, geometry: dict) -> tuple[float, float, float, float] | None:
        if not geometry:
            return None
        width = float(self._measure.frameWidth or 0)
        height = float(self._measure.frameHeight or 0)
        if width <= 0 or height <= 0:
            return None
        if "x_min" in geometry:
            values = (
                geometry.get("x_min"), geometry.get("y_min"),
                geometry.get("x_max"), geometry.get("y_max"),
            )
        elif "cx" in geometry:
            cx, cy = float(geometry.get("cx", 0)), float(geometry.get("cy", 0))
            bw, bh = float(geometry.get("w", 0)), float(geometry.get("h", 0))
            values = (cx - bw * 0.5, cy - bh * 0.5, cx + bw * 0.5, cy + bh * 0.5)
        else:
            return None
        if any(value is None for value in values):
            return None
        x1, y1, x2, y2 = (float(value) for value in values)
        units = str(geometry.get("units", "") or "").lower()
        normalized = units == "normalized" or (
            not units and max(abs(x1), abs(y1), abs(x2), abs(y2)) <= 1.5
        )
        if normalized:
            x1, x2 = x1 * width, x2 * width
            y1, y2 = y1 * height, y2 * height
        else:
            ref_width = float(geometry.get("ref_width", 0) or 0)
            ref_height = float(geometry.get("ref_height", 0) or 0)
            if ref_width > 0 and ref_height > 0:
                x1, x2 = x1 * width / ref_width, x2 * width / ref_width
                y1, y2 = y1 * height / ref_height, y2 * height / ref_height
        return self._clamp_to_frame(x1, y1, x2, y2)

    def _instant_behavior_markers(
        self, boxes: list[dict], cache: dict, abs_frame: int,
    ) -> list[dict]:
        """Colle un picto à la bbox suivie, sinon garde la bbox annotée."""
        markers: list[dict] = []
        rows = cache["instantByFrame"].get(abs_frame, [])
        if not rows:
            # Rien à poser : surtout ne pas construire les cartes de
            # rectification pour rien (50 ms sur le fil de l'interface juste
            # après un changement de prise, avant que l'image soit prête).
            return markers
        remap = (
            self._measure.rect_mapping(True)
            if self._measure.overlay_remap_active() else None
        )
        for row in rows:
            bbox = self._geometry_bbox_pixels(row.get("geometry", {}))
            if bbox is None:
                continue
            x1, y1, x2, y2 = bbox
            if remap is not None:
                # Les annotations ponctuelles sont enregistrees en pixels
                # rectifies comme le reste. Il y en a au plus deux ou trois
                # par image : les convertir ici coute moins que d'en tenir un
                # second index, et l'appariement par recouvrement avec les
                # boites deja recalees ne marcherait pas autrement.
                x1, y1, x2, y2 = remap.map_box(x1, y1, x2, y2)
            candidate = {
                "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                "trackId": int(row.get("trackId", -1)),
                "dbTrackId": str(row.get("trackDbId", "") or ""),
                "annotationId": str(row.get("annotationId", "") or ""),
            }
            match = -1
            for index, box in enumerate(boxes):
                same_db = candidate["dbTrackId"] and (
                    candidate["dbTrackId"] == box.get("dbTrackId", "")
                )
                same_external = (
                    candidate["trackId"] >= 0
                    and candidate["trackId"] == box.get("trackId", -1)
                    and not (candidate["dbTrackId"] and box.get("dbTrackId", ""))
                )
                if same_db or same_external or _box_iou(candidate, box) >= 0.35:
                    match = index
                    break
            badge = self._behavior_badge(row.get("behavior", {}))
            if match >= 0:
                current = list(boxes[match].get("behaviorBadges", []))
                if not any(item.get("key") == badge["key"] for item in current):
                    current.append(badge)
                boxes[match]["behaviorBadges"] = current
                continue
            marker_match = next((
                marker for marker in markers
                if (
                    candidate["annotationId"]
                    and candidate["annotationId"] == marker.get("annotationId", "")
                ) or _box_iou(candidate, marker) >= 0.9
            ), None)
            if marker_match is not None:
                current = list(marker_match.get("behaviorBadges", []))
                if not any(item.get("key") == badge["key"] for item in current):
                    current.append(badge)
                marker_match["behaviorBadges"] = current
            else:
                markers.append({**candidate, "behaviorBadges": [badge]})
        return markers

    @staticmethod
    def _persisted_trails(
        cache: dict, boxes: list[dict], abs_frame: int, span: int = TRAIL_SPAN_FRAMES,
        pinned_key: str = "", max_points: int = TRAIL_MAX_POINTS,
    ) -> list[dict]:
        start = int(abs_frame) - max(0, int(span))
        trails: list[dict] = []
        visible_keys = {
            str(box.get("db_track_id", "") or "")
            for box in boxes
            if box.get("db_track_id")
        }
        pinned_key = str(pinned_key or "")
        # La piste travaillee reste dans la liste meme sans echantillon sur
        # cette image : le suivi a des trous, et le trajet ne doit pas
        # clignoter a chacun d'eux pendant la lecture.
        if pinned_key:
            visible_keys.add(pinned_key)
        for track_key in visible_keys:
            row = cache["trackPoints"].get(track_key)
            if row is None:
                continue
            frames = row["frames"]
            # « Qu'on voie le trajet s'afficher en live » : la piste travaillee
            # montre tout son parcours depuis son debut, qui se prolonge image
            # apres image. Les autres gardent la comete de trois secondes,
            # sinon l'ecran devient illisible des qu'il y a du monde.
            left = 0 if track_key == pinned_key else bisect_left(frames, start)
            right = bisect_right(frames, int(abs_frame))
            points = row["points"][left:right]
            if len(points) < 2:
                continue
            if len(points) > max_points:
                # Un trajet de plusieurs milliers de points repeint soixante
                # fois par seconde couterait plus cher que le decodage video.
                # On garde la forme, pas chaque point - et toujours le
                # dernier, celui qui dit ou est le poisson maintenant.
                stride = (len(points) + max_points - 1) // max_points
                sampled = points[::stride]
                if sampled[-1] is not points[-1]:
                    sampled.append(points[-1])
                points = sampled
            trails.append({"trackId": row["trackId"], "points": points})
        return trails

    # ── Overlay recale sur l'image reellement affichee ─────────────────

    def _display_overlays(self) -> dict:
        """L'index d'annotations, dans l'espace de l'image affichee.

        A l'arret la vue montre l'image rectifiee : c'est deja le bon espace,
        on rend l'index tel quel, sans copie ni conversion. Pendant la lecture
        elle montre la video brute, et il faut le meme index recale. Il est
        construit une fois par (video, calibration), jamais par image.
        """
        cache = self._annotation_overlays()
        if not self._measure.overlay_remap_active():
            return cache
        token = (
            self._annotation_overlay_cache_path,
            int(self._measure.rect_mapping_token()),
        )
        if (
            self._display_overlay_cache is not None
            and self._display_overlay_token == token
        ):
            return self._display_overlay_cache
        built = self._build_display_overlays(cache)
        self._display_overlay_cache = built
        self._display_overlay_token = token
        return built

    def _build_display_overlays(self, cache: dict) -> dict:
        mapping = self._measure.rect_mapping(True)
        flat: list[dict] = []
        for frame_boxes in cache["tracksByFrame"].values():
            flat.extend(frame_boxes)
        converted = mapping.map_boxes(
            [(b["x1"], b["y1"], b["x2"], b["y2"]) for b in flat]
        ) if flat else []
        tracks_by_frame: dict[int, list[dict]] = {}
        cursor = 0
        for frame, frame_boxes in cache["tracksByFrame"].items():
            rows = []
            for box in frame_boxes:
                x1, y1, x2, y2 = converted[cursor]
                cursor += 1
                rows.append({**box, "x1": x1, "y1": y1, "x2": x2, "y2": y2})
            tracks_by_frame[frame] = rows
        track_points: dict[str, dict] = {}
        for key, row in cache["trackPoints"].items():
            moved = mapping.map_points([(p["x"], p["y"]) for p in row["points"]])
            track_points[key] = {
                "trackId": row["trackId"],
                "frames": row["frames"],
                "points": [{"x": x, "y": y} for x, y in moved],
            }
        # Les annotations ponctuelles gardent leur geometrie d'origine : elles
        # sont peu nombreuses par image et converties au moment de peindre.
        return {
            "tracksByFrame": tracks_by_frame,
            "instantByFrame": cache["instantByFrame"],
            "trackPoints": track_points,
        }

    @Slot(str)
    def pinTrackTrail(self, db_track_id: str):
        """Designe la piste dont le trajet reste visible pendant la lecture."""
        key = str(db_track_id or "")
        if key == self._pinned_track_key:
            return
        self._pinned_track_key = key
        if self._measure.playing:
            self._publish_playback_overlay()

    @Property(str, notify=overlayChanged)
    def pinnedTrackId(self):
        return self._pinned_track_key

    def _validated_track_label(self, db_id: str, external_id: int) -> tuple[str, str]:
        # Les identifications relues sont chargees avec les pistes, jamais en
        # SQL par image. Une prediction Fishial ne remplace pas cette autorite.
        cache = self._annotation_overlays()
        identity = (
            cache.get("identificationsByDb", {}).get(db_id) if db_id
            else cache.get("identificationsByExternal", {}).get(external_id)
        )
        if identity:
            if identity.get("status") == "ambiguous":
                return "Identification à revoir", "ambiguous"
            if identity.get("name"):
                return str(identity["name"]), "validated"
        # Pendant le calcul du suivi, la piste n'est pas encore rattachee en
        # base. Seul l'identifiant logique du poisson engage recoit son taxon.
        if (self._graze_seed_ann_id and self._data is not None
                and self._graze_state == "tracking"
                and external_id >= 0 and external_id == self._assist_track_external_id):
            from types import SimpleNamespace
            from src.annodb.identification import is_authoritative_identification
            index = self._data._registry_index_by_ann_id(self._graze_seed_ann_id)
            row = self._data.registry.row_at(index) if index >= 0 else {}
            if is_authoritative_identification(SimpleNamespace(**row)):
                name = row.get("species") or row.get("genus") or row.get("family")
                if name:
                    return str(name), "validated"
        return "", ""

    def _boxes_for_qml(self, boxes: list) -> list[dict]:
        frame = self._measure.leftAbsFrame

        out = []
        for b in boxes:
            db_id = str(b.get("db_track_id", "") or "")
            external_id = b.get("track_id", b.get("trackId", -1))
            external_id = int(external_id) if external_id is not None else -1
            identity_name, identity_source = self._validated_track_label(db_id, external_id)
            behavior_badges = self._active_interval_badges(db_id, external_id, frame)
            manual_grazing = any(
                badge.get("key") == "grazing" for badge in behavior_badges
            )
            out.append({
                "x1": float(b.get("x1", 0)),
                "y1": float(b.get("y1", 0)),
                "x2": float(b.get("x2", 0)),
                "y2": float(b.get("y2", 0)),
                "trackId": external_id,
                "conf": float(b.get("conf", 0) or 0),
                "clsName": str(b.get("cls_name", b.get("clsName", "fish"))),
                "dbTrackId": db_id,
                "speciesName": identity_name or _reference_species_name(
                    b.get("species_name", b.get("speciesName", ""))),
                "identificationSource": identity_source,
                "speciesConf": 0.0 if identity_source else float(b.get("species_conf", b.get("speciesConf", 0)) or 0),
                "speciesError": str(b.get("species_error", b.get("speciesError", "")) or ""),
                "manualGrazing": manual_grazing,
                "manualDraw": bool(b.get("manual_draw", False)),
                "stereoProjected": bool(b.get("stereo_projected", False)),
                # Tracé sur la vue droite sans que le poisson soit retrouvé à
                # gauche : le cadre gauche est estimé (la fiche le dit).
                "leftEstimated": bool(b.get("left_estimated", False)),
                # D'où vient l'estimation : "image" (poissons de cette
                # image) ou "prise" (poissons déjà mesurés de la prise) ;
                # sans repère, aucun cadre n'est créé.
                "leftEstimateSource": str(b.get("left_estimate_source", "") or ""),
                "replayTrack": bool(b.get("replay_track", False)),
                "behaviorBadges": behavior_badges,
                # Observation du registre dont c'est le cadre ("" = à enregistrer).
                "savedAnnId": str(b.get("saved_ann_id", "") or ""),
            })
        return out

    def _ensure_repo_path(self):
        root = paths.app_root()
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))

    def _combined_boxes(self) -> list:
        return list(self._last_boxes) + list(self._manual_boxes)

    def _load_manual_boxes_for_frame(self):
        fi = self._measure.frameIndex
        self._merge_saved_boxes(fi, int(self._measure.leftAbsFrame))
        self._manual_boxes = list(self._manual_by_frame.get(fi, []))

    def _merge_saved_boxes(self, fi: int, abs_frame: int) -> None:
        """Pose sur l'image `fi` les cadres enregistrés de son image absolue.

        Chaque observation n'est posée qu'une fois par ouverture de la vidéo :
        ensuite c'est un cadre comme un autre (déplacé, retiré), et un cadre
        déjà présent (tracé dans cette séance) n'est pas doublé.
        """
        pending = self._saved_by_abs.pop(abs_frame, None)
        if not pending:
            return
        rows = list(self._manual_by_frame.get(fi, []))
        for box in pending:
            ann_id = str(box.get("saved_ann_id", ""))
            self._saved_consumed.add(ann_id)
            # Le cadre d'une autre observation n'est jamais pris pour le sien
            # (deux poissons l'un devant l'autre).
            twin = next(
                (row for row in rows
                 if row.get("saved_ann_id", ann_id) == ann_id
                 and _box_iou(row, box) >= SAVED_BOX_MATCH_IOU), None,
            )
            if twin is not None:
                twin.setdefault("saved_ann_id", ann_id)
                continue
            rows.append(dict(box))
        self._manual_by_frame[fi] = rows

    @Slot()
    def _on_frise_ready(self):
        """Vidéo (r)ouverte, frise prête : ses cadres enregistrés sont à poser."""
        if self._measure.leftVideo and int(self._measure.frameCount or 0) > 0:
            self._saved_armed = True
        self.refreshSavedBoxes()

    @Slot()
    def _on_registry_changed(self):
        self.refreshSavedBoxes()
        # Le registre a été relu depuis l'ouverture : un poisson enregistré
        # ensuite a déjà son cadre en mémoire (celui qu'on vient de tracer).
        self._saved_armed = False

    @Slot()
    def refreshSavedBoxes(self):
        """Relit les cadres des poissons enregistrés de la vidéo ouverte.

        À l'ouverture d'une vidéo, et jusqu'à la relecture suivante du
        registre, les observations de cette vidéo sont notées pour être
        posées à leur image ; ensuite seules les suppressions comptent. Sans
        cela, un poisson enregistré n'avait de cadre que tant que la vidéo
        restait ouverte : rouvrir la prise (ou relancer) le laissait au
        registre, sans rien à son image.
        """
        provider = getattr(self._data, "saved_boxes_for_current_media", None)
        if (
            not callable(provider) or not self._measure.leftVideo
            or int(self._measure.frameCount or 0) <= 0
        ):
            return
        try:
            items = list(provider() or [])
        except Exception as exc:  # noqa: BLE001 - l'affichage ne bloque jamais
            self._logs.append(f"[!] Cadres enregistrés : {exc}")
            self._set_status(self.OVERLAY_UNREADABLE_TEXT)
            return
        known = {str(item.get("ann_id", "")) for item in items}
        # Une observation supprimée du registre ne garde pas son cadre.
        removed = False
        for fi, rows in list(self._manual_by_frame.items()):
            kept = [
                row for row in rows
                if not row.get("saved_ann_id") or row["saved_ann_id"] in known
            ]
            if len(kept) != len(rows):
                removed = True
                if kept:
                    self._manual_by_frame[fi] = kept
                else:
                    self._manual_by_frame.pop(fi, None)
        by_abs: dict[int, list[dict]] = {}
        for frame, boxes in self._saved_by_abs.items():
            alive = [box for box in boxes if box.get("saved_ann_id") in known]
            if alive:
                by_abs[frame] = alive
        current = int(self._measure.leftAbsFrame)
        on_screen = [box for box in self._combined_boxes() if not box.get("saved_ann_id")]
        pending = {
            str(box.get("saved_ann_id")) for boxes in by_abs.values() for box in boxes
        }
        for item in items:
            ann_id = str(item.get("ann_id", ""))
            if not ann_id or ann_id in self._saved_consumed or ann_id in pending:
                continue
            # Hors ouverture, seul le poisson qu'on vient d'enregistrer est à
            # poser : son cadre, déjà à l'écran sur l'image affichée, devient
            # celui de l'observation (numéro, clic qui rouvre sa fiche).
            just_saved = int(item["frame_abs"]) == current and any(
                _box_iou(box, item) >= SAVED_BOX_MATCH_IOU for box in on_screen)
            if self._saved_armed or just_saved:
                by_abs.setdefault(int(item["frame_abs"]), []).append({
                    "x1": float(item["x1"]),
                    "y1": float(item["y1"]),
                    "x2": float(item["x2"]),
                    "y2": float(item["y2"]),
                    "track_id": int(item.get("track_id", -1)),
                    "db_track_id": str(item.get("db_track_id", "") or ""),
                    "cls_name": "fish",
                    "conf": 0.0,
                    "manual_draw": True,
                    "species_name": str(item.get("label", "") or ""),
                    "saved_ann_id": ann_id,
                })
        self._saved_by_abs = by_abs
        if self._measure.playing:
            return
        if removed or current in by_abs:
            self._load_manual_boxes_for_frame()
            self._publish_overlay()

    @Slot(int, result=bool)
    def isManualBoxIndex(self, index: int) -> bool:
        return 0 <= index < len(self._combined_boxes()) and index >= len(self._last_boxes)

    def _clamp_to_frame(
        self, x1: float, y1: float, x2: float, y2: float
    ) -> tuple[float, float, float, float]:
        """Borne une bbox aux dimensions de la frame affichee.

        Un glisser-deposer qui sort du cadre produisait des coordonnees
        negatives ou superieures a la taille de l'image : la base gardait une
        boite qui n'existe pas, et c'est l'export qui la rattrapait - trop tard
        pour que quiconque le remarque. L'audit `audit_bbox_bounds.py` a montre
        que la saisie manuelle n'etait pas la cause des cas historiques, mais
        rien n'empechait qu'elle le devienne.

        Sans dimensions connues (aucune video chargee), on ne borne pas :
        inventer une taille serait pire que ne rien faire.
        """
        width = int(self._measure.frameWidth or 0)
        height = int(self._measure.frameHeight or 0)
        if width <= 0 or height <= 0:
            return x1, y1, x2, y2
        return (
            min(max(x1, 0.0), float(width)),
            min(max(y1, 0.0), float(height)),
            min(max(x2, 0.0), float(width)),
            min(max(y2, 0.0), float(height)),
        )

    # ── Espece proposee sur une bbox tracee a la main ────────────
    # Une bbox au lasso ne passe pas par `fish_detect.detect_fish`, donc jamais
    # par le second etage Fishial : sa fiche n'avait aucune proposition. C'est
    # pourtant le cas « poisson rate par l'IA », celui ou la proposition sert
    # le plus. On rejoue donc ici exactement ce que fait `detect_fish` apres le
    # detecteur - `fishial_classify.classify_boxes`, galerie comprise - et rien
    # de plus : surtout pas `propose_taxon_from_box`, qui appelle
    # `ensure_fishial_taxonomy_if_needed()` et peut partir TELECHARGER un
    # referentiel au milieu d'un geste.

    def warm_fishial(self) -> None:
        """Charge le modele Fishial en tache de fond, une seule fois.

        Declenche a l'ouverture d'une paire de videos : le premier appel coute
        pres de 8 s, personne ne doit les payer en tracant un rectangle. Un
        echec n'interrompt rien, il retire seulement la proposition d'espece.
        """
        if self._fishial_warmup_done or not self._fishial_retry_due():
            return
        self._fishial_warmup_done = True
        self._fishial_last_try = time.monotonic()
        self.fishialStatusChanged.emit()
        worker = model_threads.keep(_FishialWarmupWorker(),
                                    label="le chargement du modèle d'espèces")
        worker.finished_ok.connect(self._on_fishial_warm)
        self._fishial_warmup = worker
        worker.start()

    @Slot()
    def shutdown(self) -> None:
        """Fermeture : demande l'arrêt du suivi et de la détection, sans attendre.

        Branchée sur `aboutToQuit`. Le suivi tourne en boucle jusqu'à ce qu'on
        l'arrête (son dernier lot de pistes s'écrit à l'arrêt) ; la détection
        s'interrompt entre deux cadres. L'attente, bornée, est celle de
        `model_threads.finish_close`, après `app.exec()` : attendre ici
        retardait les autres gestes de fermeture.
        """
        self._auto_detect_timer.stop()
        self._close_engaged("Fenêtre fermée", opened=True)
        tracker = self._tracker
        if tracker is not None:
            tracker.stop()
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
        model_threads.request_stop()

    def _fishial_retry_due(self) -> bool:
        """Un nouvel essai est-il permis ? Toujours, sauf dans la minute qui
        suit un échec passager."""
        return (self._fishial_failures == 0
                or time.monotonic() - self._fishial_last_try >= FISHIAL_RETRY_S)

    def _fishial_missing_for_good(self, reason: str) -> bool:
        """Manque définitif : modèle absent ou composants à installer."""
        if reason == FISHIAL_ABSENT_REASON or "absent" in reason:
            return True
        try:
            import fishial_classify as fc

            return bool(fc.missing_packages())
        except Exception:  # noqa: BLE001
            return False

    def _set_fishial_result(self, ready: bool, reason: str = "") -> None:
        """Un essai de Fishial vient de répondre : le seul endroit qui décide
        entre prêt, nouvel essai plus tard et en panne."""
        before = (self._fishial_ready, self._fishial_reason, self._fishial_warmup_done)
        self._fishial_reason = str(reason or "")
        if ready:
            self._fishial_failures = 0
            self._fishial_ready = True
        elif self._fishial_missing_for_good(self._fishial_reason):
            self._fishial_ready = False
        else:
            self._fishial_failures += 1
            self._fishial_last_try = time.monotonic()
            if self._fishial_failures >= FISHIAL_FAILURES_MAX:
                self._fishial_ready = False
            else:
                # Passager : ni prêt ni en panne, le prochain besoin réessaie.
                self._fishial_ready = None
                self._fishial_warmup_done = False
        if before != (self._fishial_ready, self._fishial_reason, self._fishial_warmup_done):
            self.fishialStatusChanged.emit()

    def _on_fishial_warm(self, ready: bool, reason: str) -> None:
        self._set_fishial_result(bool(ready), reason)
        if ready:
            self._logs.append("Fishial prêt pour les bbox tracées à la main")
        elif self._fishial_ready is None:
            self._logs.append(f"[!] Fishial : essai manqué ({self._fishial_reason}), nouvel essai plus tard")
        else:
            self._logs.append(f"[!] Fishial indisponible : {self._fishial_reason}")

    def _frame_for_classification(self) -> np.ndarray | None:
        """Image gauche courante, sans rouvrir la video si on peut l'eviter.

        `_read_left_frame` retombe sur un `cv2.VideoCapture` neuf quand il n'y
        a pas de calibration : ouvrir et repositionner un fichier de plusieurs
        Go dans un geste interactif se sent. Le service, lui, garde ses
        lecteurs ouverts et son cache de paires rectifiees.
        """
        index = self._measure.frameIndex
        try:
            rect_l, _r, _p1, _p2 = self._measure.rectified_pair(index)
            if rect_l is not None:
                return rect_l
        except Exception:
            pass
        raw_pair = getattr(self._measure, "raw_pair", None)
        if callable(raw_pair):
            try:
                left, _right = raw_pair(index)
                if left is not None:
                    return left
            except Exception:
                pass
        try:
            return self._read_left_frame()
        except Exception:
            # Aucune image lisible : la bbox reste utilisable, simplement sans
            # proposition d'espece. Un lasso ne doit jamais lever.
            return None

    def _classify_manual_box(self, box: dict) -> dict:
        """Enrichit une bbox manuelle de son espece proposee - aucune ecriture.

        La boite reste un brouillon jusqu'a « Enregistrer le poisson » : ici on
        ne touche ni la base, ni le referentiel de taxonomie.
        """
        if self._fishial_ready is False or not self._fishial_retry_due():
            return box
        frame = self._frame_for_classification()
        if frame is None:
            return box
        try:
            import fishial_classify as fc

            if not fc.is_available():
                self._set_fishial_result(False, fc.unavailable_reason() or fc.ABSENT_REASON)
                return box
            enriched = fc.classify_boxes(frame, [box])
        except Exception as exc:
            self._set_fishial_result(False, str(exc))
            self._logs.append(f"[!] Espèce proposée (bbox manuelle) : {exc}")
            return box
        if not enriched:
            self._set_fishial_result(True)
            return box
        out = dict(enriched[0])
        self._set_fishial_result(not out.get("species_error"), str(out.get("species_error") or ""))
        species = str(out.get("species_name") or "").strip()
        if species:
            self._logs.append(
                f"BBox manuelle : espèce proposée « {species} » "
                f"({float(out.get('species_conf') or 0):.2f})"
            )
        return out

    # ── État du modèle d'espèces, exposé à l'écran (lot H1) ─────────────

    @Property(bool, notify=fishialStatusChanged)
    def fishialReady(self):
        """Vrai quand Fishial a répondu au préchauffage."""
        return self._fishial_ready is True

    @Property(str, notify=fishialStatusChanged)
    def fishialState(self):
        """« ready », « warming » (en préparation), « absent », « missing »
        (composants à installer sur ce PC) ou « error » (en panne)."""
        if self._fishial_ready is True:
            return "ready"
        if self._fishial_ready is None:
            return "warming" if self._fishial_warmup_done else "idle"
        reason = self._fishial_reason or ""
        if reason == FISHIAL_ABSENT_REASON or "absent" in reason:
            return "absent"
        # Un paquet du moteur manque (torch, albumentations) : à installer,
        # pas en panne. Relu sur le poste, jamais deviné dans la phrase.
        if self._fishial_missing_for_good(reason):
            return "missing"
        return "error"

    @Property(str, notify=fishialStatusChanged)
    def fishialReason(self):
        return self._fishial_reason

    @Property(str, notify=fishialStatusChanged)
    def fishialVersion(self):
        try:
            import fishial_classify as fc

            return str(fc.status().get("version") or "")
        except Exception:
            return ""

    @Property(str, notify=fishialStatusChanged)
    def fishialDevice(self):
        """« carte graphique » ou « processeur », vide tant que rien n'est chargé."""
        try:
            import fishial_classify as fc

            device = fc.engine_device()
        except Exception:
            device = ""
        if device.startswith("cuda"):
            return "carte graphique"
        return "processeur" if device else ""

    def _fishial_notice(self) -> str:
        """Avertissement d'indisponibilite, une seule fois par session."""
        if self._fishial_ready is not False or self._fishial_notice_shown:
            return ""
        self._fishial_notice_shown = True
        reason = self._fishial_reason or "moteur indisponible"
        return f" · Fishial indisponible ({reason}) : aucune espèce proposée"

    @Slot(float, float, float, float)
    def addManualBox(self, x1: float, y1: float, x2: float, y2: float):
        if self._measure.playing:
            self._set_status("Mettez en pause pour encadrer un poisson")
            return
        x1, x2 = sorted((float(x1), float(x2)))
        y1, y2 = sorted((float(y1), float(y2)))
        x1, y1, x2, y2 = self._clamp_to_frame(x1, y1, x2, y2)
        if x2 - x1 < 6 or y2 - y1 < 6:
            return
        box = {
            "x1": x1,
            "y1": y1,
            "x2": x2,
            "y2": y2,
            "track_id": -1,
            "cls_name": "fish",
            "conf": 0.0,
            "manual_draw": True,
        }
        # Plus de classification ici, dans le fil de l'interface (lot H2 :
        # jusqu'à 8 s au premier appel). La fiche qui s'ouvre sur ce cadre
        # lance Fishial en arrière-plan, par le même chemin que le clic droit
        # (DataController._start_draft_fishial).
        fi = self._measure.frameIndex
        rows = list(self._manual_by_frame.get(fi, []))
        rows.append(box)
        self._manual_by_frame[fi] = rows
        self._manual_boxes = rows
        self._set_frame_count_ready(True)
        idx = len(self._last_boxes) + len(rows) - 1
        self.setSelectedFishIndex(idx)
        self._publish_overlay()
        self._logs.append(f"BBox manuelle frame {fi} : ({x1:.0f},{y1:.0f})-({x2:.0f},{y2:.0f})")
        self._set_status(
            "Cadre tracé - l'espèce se cherche en arrière-plan, mesurez puis enregistrez"
            f"{self._fishial_notice()}"
        )

    def _manual_row_index(self, box_index: int) -> int:
        """Convertit l'index de l'overlay en index de bbox manuelle."""
        manual_index = int(box_index) - len(self._last_boxes)
        if 0 <= manual_index < len(self._manual_boxes):
            return manual_index
        return -1

    @Slot(int, float, float, float, float, result=bool)
    def updateManualBox(
        self, box_index: int, x1: float, y1: float, x2: float, y2: float
    ) -> bool:
        """Entrée historique, réservée aux cadres tracés à la main."""
        if self._manual_row_index(box_index) < 0:
            return False
        return self.updateBox(box_index, x1, y1, x2, y2)

    @Slot(int, float, float, float, float, result=bool)
    def updateBox(
        self, box_index: int, x1: float, y1: float, x2: float, y2: float
    ) -> bool:
        """Corrige la géométrie du cadre sans relancer son identification."""
        if self._measure.playing:
            self._set_status("Mettez en pause pour modifier une bbox")
            return False
        boxes = self._combined_boxes()
        if not 0 <= box_index < len(boxes):
            return False

        if not all(np.isfinite(value) for value in (x1, y1, x2, y2)):
            return False
        x1, x2 = sorted((float(x1), float(x2)))
        y1, y2 = sorted((float(y1), float(y2)))
        x1, y1, x2, y2 = self._clamp_to_frame(x1, y1, x2, y2)
        if x2 - x1 < 6 or y2 - y1 < 6:
            self._set_status("BBox trop petite - modification annulee")
            return False

        fi = self._measure.frameIndex
        box = dict(boxes[box_index])
        source_key = self._auto_box_key(box)
        box.update({"x1": x1, "y1": y1, "x2": x2, "y2": y2})
        if self._data is not None:
            self._data.invalidateMeasurementForBoxEdit(int(box_index), box)
        manual_index = self._manual_row_index(box_index)
        if manual_index >= 0:
            rows = list(self._manual_boxes)
            rows[manual_index] = box
            self._manual_by_frame[fi] = rows
            self._manual_boxes = rows
        else:
            box["_edit_source_key"] = source_key
            self._auto_box_edits.setdefault(fi, {})[source_key] = box
            self._last_boxes = list(self._last_boxes)
            self._last_boxes[box_index] = box
        self._set_frame_count_ready(True)
        self.setSelectedFishIndex(int(box_index))
        self._publish_overlay()
        self._logs.append(
            f"BBox modifiee frame {fi} (identification conservee) : "
            f"({x1:.0f},{y1:.0f})-({x2:.0f},{y2:.0f})"
        )
        self._set_status("Bbox modifiée - mesurez à nouveau")
        return True

    @Slot(int, result=bool)
    def removeManualBox(self, box_index: int) -> bool:
        """Entrée historique, réservée aux cadres tracés à la main."""
        if self._manual_row_index(box_index) < 0:
            return False
        return self.removeBox(box_index)

    @Slot(int, result=bool)
    def removeBox(self, box_index: int) -> bool:
        """Retire un cadre de l'image, comme pour un rectangle manuel."""
        if self._measure.playing:
            self._set_status("Mettez en pause pour supprimer une bbox")
            return False
        boxes = self._combined_boxes()
        if not 0 <= box_index < len(boxes):
            return False

        fi = self._measure.frameIndex
        self._invalidate_box_selection()
        manual_index = self._manual_row_index(box_index)
        if manual_index >= 0:
            rows = list(self._manual_boxes)
            rows.pop(manual_index)
            if rows:
                self._manual_by_frame[fi] = rows
            else:
                self._manual_by_frame.pop(fi, None)
            self._manual_boxes = rows
        else:
            key = self._auto_box_key(boxes[box_index])
            self._auto_box_edits.setdefault(fi, {})[key] = None
            self._last_boxes = list(self._last_boxes)
            self._last_boxes.pop(box_index)
        self._set_frame_count_ready(True)
        self.setSelectedFishIndex(-1)
        self._publish_overlay()
        self._logs.append(f"BBox supprimee frame {fi}")
        self._set_status("BBox supprimée")
        return True

    @Slot()
    def refreshOverlay(self):
        self._publish_overlay()

    @Slot(str)
    def onDetectorChanged(self, detector_id: str):
        """Le modele actif a change : on repart d'une detection propre."""
        import fish_detectors as fd

        self._auto_detect_timer.stop()
        self._detect_seq += 1
        self._replace_last_boxes([])
        self._shutdown_tracker()
        self._publish_overlay()
        self.refreshTrackingAvailability()

        spec = fd.registry().spec(detector_id)
        if spec is not None:
            self.confidence = spec.default_conf
            self._set_status(f"Modele « {spec.label} » actif")
            self._logs.append(f"Detecteur : {spec.label} ({spec.backend})")
        if self._tracking:
            self._init_tracker()
        self._schedule_auto_detect()

    @Slot(int, result="QVariantMap")
    def lastBoxAtIndex(self, index: int):
        boxes = self._combined_boxes()
        if 0 <= index < len(boxes):
            return self._boxes_for_qml([boxes[index]])[0]
        return {}

    def _publish_overlay(self):
        if self._measure.playing:
            self._publish_playback_overlay()
            return
        # L'affichage ne lit jamais la base sur le fil de l'interface : une
        # relecture en vol rendra l'index juste et republiera.
        nested = self._publishing_overlay
        self._publishing_overlay = True
        try:
            self._publish_paused_overlay()
        finally:
            self._publishing_overlay = nested

    def _publish_paused_overlay(self):
        abs_frame = int(self._measure.leftAbsFrame)
        annotation_cache = self._annotation_overlays()
        boxes = self._last_boxes
        cached = None
        if self._tracker is not None and (
            self._tracking
            or self._following
            or self._assist_state != ASSIST_IDLE
        ):
            cached = self._tracker.cached_boxes(abs_frame)
        if cached:
            if self._apply_auto_box_edits(cached) != self._last_boxes:
                self._replace_last_boxes(cached)
            boxes = self._last_boxes
        saved = [b for b in self._manual_boxes if b.get("saved_ann_id")]
        if saved and boxes:
            # Le cadre posé depuis le registre et la détection du même poisson
            # ne font qu'un : on garde celui qui porte l'observation.
            kept = [
                b for b in boxes
                if not any(_box_iou(b, s) >= SAVED_BOX_MATCH_IOU for s in saved)
            ]
            if len(kept) != len(boxes):
                self._last_boxes = kept
                boxes = kept
        combined = list(boxes) + list(self._manual_boxes)
        qml_boxes = self._boxes_for_qml(combined)
        self._overlay_behavior_markers = self._instant_behavior_markers(
            qml_boxes, annotation_cache, abs_frame,
        )
        self._overlay_boxes = qml_boxes
        # Les mêmes cadres sur la vue droite, index pour index : on y choisit
        # le poisson là où il se voit le mieux (retour terrain du 16/11/2026).
        # Une corrélation par cadre (`_strip_disparity`), pas l'appariement
        # point par point qui ralentissait l'affichage.
        self._overlay_boxes_right = self._project_boxes_right(qml_boxes)
        trails_out: list[dict] = []
        if self._tracker is not None and self._show_trails:
            trails_out = self._tracker.trails(abs_frame)
        self._overlay_trails = trails_out
        self._overlay_frame = self._measure.frameIndex
        self._fish_count = len(self._overlay_boxes)
        # Data réécrit le comptage de l'image à chaque notification (une
        # écriture en base attendue jusqu'à 200 ms) : seulement quand ce qu'il
        # écrit change, pas à chaque republication du même overlay (cinq à
        # sept par changement de prise, relevé du 29/11/2026).
        count_key = (
            self._measure.leftVideo, abs_frame, self._fish_count, self._frame_count_ready,
        )
        if count_key != self._count_key:
            self._count_key = count_key
            self.fishCountChanged.emit()
        self.overlayChanged.emit()
        self._apply_focus_selection()

    def _publish_playback_overlay(self):
        """Rejoue le cache persistant sans toucher aux chemins d'analyse.

        Cette voie courte est appelée par le playhead natif : aucune lecture
        SQLite, aucun accès au worker de tracking, aucune image OpenCV et aucun
        calcul de rectification ne doivent s'y produire.
        """
        abs_frame = int(self._measure.leftAbsFrame)
        # L'image affichee pendant la lecture est la video brute, pas l'image
        # rectifiee : les coordonnees enregistrees doivent etre recalees, sans
        # quoi tout l'overlay tombe a cote du poisson.
        annotation_cache = self._display_overlays()
        boxes = annotation_cache["tracksByFrame"].get(abs_frame, [])
        qml_boxes = self._boxes_for_qml(boxes)
        self._overlay_behavior_markers = self._instant_behavior_markers(
            qml_boxes, annotation_cache, abs_frame,
        )
        self._overlay_boxes = qml_boxes
        self._overlay_boxes_right = []
        self._overlay_trails = (
            self._persisted_trails(
                annotation_cache, boxes, abs_frame,
                pinned_key=self._pinned_track_key,
            )
            if self._show_trails else []
        )
        self._overlay_frame = self._measure.frameIndex
        fish_count = len(qml_boxes)
        if fish_count != self._fish_count:
            self._fish_count = fish_count
            self._count_key = None
            self.fishCountChanged.emit()
        self.overlayChanged.emit()

    # ── Vue droite : cadres reportés, tracé reporté à gauche ─────────────
    # Un cadre appartient à la vidéo GAUCHE (pixels rectifiés gauche) : c'est
    # là que vivent le recadrage Fishial, la mesure et les exports. La vue
    # droite n'en montre donc qu'un report, et un cadre qu'on y trace est
    # reporté à gauche avant d'être créé.

    @staticmethod
    def _shift_key(box: dict) -> tuple:
        return tuple(round(float(box.get(k, 0.0)), 1) for k in ("x1", "y1", "x2", "y2"))

    def _rectified_now(self):
        """Paire rectifiée de l'image affichée et jeton de cache, ou (None, None, None)."""
        getter = getattr(self._measure, "rectified_pair", None)
        if not callable(getter):
            return None, None, None
        index = int(self._measure.frameIndex)
        try:
            rect_l, rect_r, _p1, _p2 = getter(index)
        except Exception:
            return None, None, None
        if rect_l is None or rect_r is None:
            return None, None, None
        # Clé par empreinte, jamais par `id()` : après une recalibration, un
        # nouveau tableau peut reprendre l'adresse de l'ancien et le cache
        # aurait servi les décalages de l'ancienne calibration. Le jeton des
        # cartes de rectification change à chaque calibration, et un
        # échantillon des pixels distingue deux images au même index.
        token_getter = getattr(self._measure, "rect_mapping_token", None)
        calibration = token_getter() if callable(token_getter) else None
        return rect_l, rect_r, (
            str(getattr(self._measure, "leftVideo", "") or ""), index, calibration,
            _image_print(rect_l), _image_print(rect_r),
        )

    def _project_boxes_right(self, qml_boxes: list[dict]) -> list[dict]:
        """Cadres de la vue gauche reportés sur la vue droite, index pour index.

        `stereoProjected` vaut vrai quand le poisson a été retrouvé à droite ;
        faux, l'entrée garde sa place (les index restent ceux de la vue
        gauche) mais n'est ni peinte ni cliquable. Liste vide sans
        calibration, pendant un suivi, ou au-delà de quarante cadres.
        """
        if not qml_boxes or len(qml_boxes) > STEREO_BOX_MAX_PROJECTED:
            return []
        if self._tracking or self._following or self._assist_state != ASSIST_IDLE:
            return []
        rect_l, rect_r, token = self._rectified_now()
        if token is None:
            return []
        if token != self._right_shift_token:
            self._right_shift_token = token
            self._right_shift_cache = {}
        # Un poisson déjà mesuré : l'écart exact de ses points A et B, pas
        # une ressemblance d'image.
        measured = {str(key[1]): shift for key, shift in self._measured_prise_shifts().items()
                    if len(key) >= 2}
        out = []
        for box in qml_boxes:
            key = self._shift_key(box)
            known = measured.get(str(box.get("savedAnnId", "") or "")) if measured else None
            if known is not None:
                self._right_shift_cache[key] = float(known)
            elif key not in self._right_shift_cache:
                self._right_shift_cache[key] = _strip_disparity(rect_l, rect_r, box, to_right=True)
            shift = self._right_shift_cache[key]
            if shift is not None:
                self._remember_prise_shift(("cadre", token[1], key), shift)
            right = dict(box)
            if shift is None:
                right["stereoProjected"] = False
            else:
                right["x1"] = float(box["x1"]) - shift
                right["x2"] = float(box["x2"]) - shift
                right["stereoProjected"] = True
            out.append(right)
        return out

    def _say(self, kind: str, text: str) -> None:
        """Statut ET message en bas de l'écran : un geste refusé se dit."""
        self._set_status(text)
        notify = getattr(self._measure, "notify", None)
        if callable(notify):
            notify(kind, text)

    @staticmethod
    def _median(values) -> float | None:
        shifts = sorted(float(v) for v in values if v is not None)
        if not shifts:
            return None
        return float(shifts[len(shifts) // 2])

    def _known_right_shift(self) -> tuple[float | None, str]:
        """Décalage estimé d'un poisson non retrouvé à gauche, et sa source.

        D'abord les poissons retrouvés sur les deux vues de cette image (à la
        même distance des caméras, un voisin est décalé d'autant), sinon la
        médiane des poissons déjà mesurés ou retrouvés sur la prise ; None
        sans aucun repère.
        """
        here = self._median(self._right_shift_cache.values())
        if here is not None:
            return here, "image"
        stored = self._measured_prise_shifts()
        prise = self._median([*(shift for key, shift in self._prise_shifts.items()
                                if not self._stored_again(key, stored)),
                              *stored.values()])
        if prise is not None:
            return prise, "prise"
        return None, "aucun"

    @staticmethod
    def _stored_again(key: tuple, stored: dict) -> bool:
        """Un poisson mesuré pendant la séance, `("mesure", image, xs)`, déjà
        relu en base, `("mesure", ann_id, xs)` : il ne compte qu'une fois."""
        if len(key) != 3 or key[0] != "mesure":
            return False
        return any(len(other) == 3 and other[2] is not None
                   and all(abs(float(a) - float(b)) <= SAME_MEASURE_PX
                           for a, b in zip(key[2], other[2]))
                   for other in stored)

    def _measured_prise_shifts(self) -> dict[tuple, float]:
        """Écarts relus en base pour la prise ouverte, ceux de la calibration
        chargée maintenant : elle se charge après les vidéos
        (`MeasureController.refresh`) et peut changer sans elles (D17).
        Lus à l'ouverture dans le fil de l'overlay, jamais sur celui-ci."""
        if (not self._stored_prise_shifts
                or self._stored_prise_shifts_path != self._measure.leftVideo):
            return {}
        sha = self._measure.calibration_sha256()
        return dict(self._stored_prise_shifts.get(sha, {})) if sha else {}

    def _remember_prise_shift(self, key: tuple, shift: float) -> None:
        if shift is not None and shift >= 0:
            self._prise_shifts[key] = float(shift)

    def _remember_measured_shift(self) -> None:
        """Un poisson mesuré donne le décalage exact de son endroit : la
        moyenne, pour A et B, de « x gauche moins x droite » (vues rectifiées)."""
        try:
            if float(getattr(self._measure, "distanceMm", 0.0) or 0.0) <= 0:
                return
            points = [getattr(self._measure, name) for name in
                      ("leftPointA", "leftPointB", "rightPointA", "rightPointB")]
            xs = [float(pt.x()) for pt in points]
            if any(x < 0 for x in xs):
                return
        except (AttributeError, TypeError, ValueError):
            return
        shift = ((xs[0] - xs[2]) + (xs[1] - xs[3])) / 2.0
        if shift > 0:
            frame = int(getattr(self._measure, "frameIndex", 0) or 0)
            self._remember_prise_shift(("mesure", frame, tuple(round(x, 1) for x in xs)), shift)

    @Slot(float, float, float, float, result=bool)
    def addManualBoxFromRight(self, x1: float, y1: float, x2: float, y2: float) -> bool:
        """Cadre tracé sur la vue de droite : le poisson est créé.

        Le cadre gauche est cherché sur la même ligne (vues rectifiées). Pas
        retrouvé (poisson mieux visible à droite, K8) : le poisson est créé
        quand même, son cadre gauche estimé par le décalage d'un poisson de
        l'image ou de la prise, et marqué `left_estimated` ; la fiche le dit.
        Sans aucun repère, ou si le cadre estimé sort de la vue de gauche,
        rien n'est créé : un cadre posé au hasard (même place qu'à droite,
        ou écrasé contre le bord) serait faux. Faux aussi en lecture ou sans
        calibration ; chaque refus se dit en bas de l'écran.
        """
        from src.controllers.notices import NOTICE_INFO, NOTICE_WARNING

        if self._measure.playing:
            self._say(NOTICE_INFO, "Mettez en pause pour encadrer un poisson")
            return False
        x1, x2 = sorted((float(x1), float(x2)))
        y1, y2 = sorted((float(y1), float(y2)))
        x1, y1, x2, y2 = self._clamp_to_frame(x1, y1, x2, y2)
        if x2 - x1 < 6 or y2 - y1 < 6:
            return False
        rect_l, rect_r, token = self._rectified_now()
        if token is None:
            self._say(
                NOTICE_WARNING,
                "Sans calibration, les deux vues ne se correspondent pas : "
                "tracez le cadre sur la vue de gauche",
            )
            return False
        if token != self._right_shift_token:
            self._right_shift_token = token
            self._right_shift_cache = {}
        shift = _strip_disparity(
            rect_r, rect_l, {"x1": x1, "y1": y1, "x2": x2, "y2": y2}, to_right=False,
        )
        estimated = shift is None
        source = ""
        if estimated:
            shift, source = self._known_right_shift()
            if shift is None:
                self._say(NOTICE_WARNING, NO_SHIFT_REFERENCE_TEXT)
                return False
        # Largeur de la vue rectifiée, où vivent ces coordonnées (le bornage
        # à l'image affichée ne sait rien faire sans vidéo connue).
        view_w = float(rect_l.shape[1]) if getattr(rect_l, "shape", None) is not None else 0.0
        inside = (min(x2 + shift, view_w) - max(x1 + shift, 0.0)) if view_w > 0 else (x2 - x1)
        left = self._clamp_to_frame(x1 + shift, y1, x2 + shift, y2)
        if estimated and inside < 0.5 * (x2 - x1):
            # Décalé de `shift`, le poisson sortirait de la vue de gauche :
            # le cadre ramené au bord ne le désignerait pas.
            self._say(
                NOTICE_WARNING,
                "À l'écart des poissons déjà mesurés, ce poisson sortirait de la vue "
                "de gauche : tracez son cadre sur la vue de gauche",
            )
            return False
        # Le cadre tracé à droite reste exactement où on l'a tracé.
        self._right_shift_cache[self._shift_key(
            {"x1": left[0], "y1": left[1], "x2": left[2], "y2": left[3]})] = left[0] - x1
        before = len(self._combined_boxes())
        self.addManualBox(*left)
        created = len(self._combined_boxes()) > before
        if created and estimated:
            fi = self._measure.frameIndex
            rows = list(self._manual_by_frame.get(fi, []))
            if rows:
                rows[-1] = dict(rows[-1], left_estimated=True, left_estimate_source=source)
                self._manual_by_frame[fi] = rows
                self._manual_boxes = rows
                self._publish_overlay()
            self._logs.append(
                f"Cadre tracé à droite, poisson non retrouvé à gauche : cadre gauche "
                f"estimé (décalage {shift:.0f} px, repère : {source})")
            self._set_status(
                "Poisson non retrouvé sur la vue de gauche : son cadre gauche est estimé, "
                "vérifiez-le avant de mesurer")
        return created

    @Slot(int)
    def setSelectedFishIndex(self, index: int):
        idx = int(index)
        if self._selected_fish_index != idx:
            self._selected_fish_index = idx
            self.selectedFishIndexChanged.emit()
            self.overlayChanged.emit()

    @Slot(int, int)
    def selectTrackFromBox(self, track_id: int, box_index: int):
        self.setSelectedFishIndex(box_index)
        track_id = int(track_id)
        self.trackSelected.emit(track_id)
        self._set_status(
            f"Piste #{track_id} selectionnee"
            if track_id >= 0 else "Cadre selectionne (sans piste)"
        )

    def _set_busy(self, v: bool):
        if self._busy != v:
            self._busy = v
            self.busyChanged.emit()

    def _set_status(self, msg: str):
        self._status = msg
        self.statusTextChanged.emit()

    def _repo(self) -> Path:
        return paths.app_root()

    def _ensure_fv_path(self):
        fv = self._repo() / "annotations"
        if fv.is_dir() and str(fv) not in sys.path:
            sys.path.insert(0, str(fv))

    def current_frame(self) -> np.ndarray | None:
        """Frame gauche courante (rectifiee si la calibration est chargee)."""
        return self._read_left_frame()

    def _read_left_frame(self) -> np.ndarray | None:
        return self._read_left_frame_at(
            int(self._measure.frameIndex), self._measure.leftVideo,
            int(self._measure.leftAbsFrame),
        )

    def _read_left_frame_at(
        self, frame_index: int, left: str, abs_f: int,
    ) -> np.ndarray | None:
        """Image gauche d'un index donné ; utilisable depuis un fil de travail
        (le service de mesure protège ses lecteurs par ses verrous)."""
        rect_l, _, _, _ = self._measure.rectified_pair(frame_index)
        if rect_l is not None:
            return rect_l
        if not left:
            return None
        cap = cv2.VideoCapture(left)
        if not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, abs_f))
        ok, frame = cap.read()
        cap.release()
        return frame if ok else None

    def _on_videos_changed(self):
        # Le passage de suivi engagé sur la prise d'avant se clôt d'abord.
        self._close_engaged("Autre prise ouverte", opened=True)
        # Une paire de videos vient de s'ouvrir : c'est le moment de charger le
        # modele Fishial, pendant que l'utilisateur cale sa lecture. Sinon la
        # premiere bbox tracee a la main paierait les 8 s de chargement.
        if self._measure.leftVideo:
            self.warm_fishial()
        self._auto_detect_timer.stop()
        self._detect_seq += 1
        self._replace_last_boxes([])
        self._manual_by_frame = {}
        self._manual_boxes = []
        # Autre prise : autres distances, les décalages appris ne valent plus.
        # Ceux de ses poissons déjà mesurés sont relus en base avec l'overlay
        # (`_request_overlay_data`, `_measured_prise_shifts`).
        self._prise_shifts = {}
        self._stored_prise_shifts = {}
        self._stored_prise_shifts_path = ""
        # La vidéo ouverte n'est plus la même : ses cadres enregistrés sont
        # relus quand sa frise est prête (refreshSavedBoxes).
        self._saved_by_abs = {}
        self._saved_consumed = set()
        self._saved_armed = False
        self._auto_box_edits = {}
        self._grazing_cache = None
        self._grazing_cache_path = ""
        self._grazing_index = {}
        self._grazing_index_source = None
        self._annotation_overlay_cache = None
        self._annotation_overlay_cache_path = ""
        self._display_overlay_cache = None
        self._display_overlay_token = None
        self._overlay_stale = None
        self._pinned_track_key = ""
        self._shutdown_tracker()
        self.clearFocusBox()
        # Annotations de la vidéo qui s'ouvre : lues hors du fil, posées
        # seulement si elle est encore affichée à leur arrivée. Les trajets
        # que plus rien ne porte (suivi supprimé avant le 17/12/2026) sont
        # retirés d'abord : ils se dessinaient encore en lecture.
        self._request_overlay_data(purge=True)
        self._publish_overlay()

    def _on_measure_frames_updated(self):
        if self._fish_ia and not self._measure.playing and not self._tracking:
            self._schedule_auto_detect()

    def _schedule_auto_detect(self):
        if (
            not self._fish_ia
            or self._measure.playing
            or self._tracking
            or not self._auto_pause
            or not self._measure.leftVideo
        ):
            return
        self._auto_detect_timer.start()

    def _on_play_state_changed(self):
        self._auto_detect_timer.stop()
        self._detect_seq += 1
        self._set_frame_count_ready(False)
        self._detect_rerun_pending = False
        if self._measure.playing:
            # Play est un transport pur : aucune analyse standard ne continue
            # et aucun résultat déjà lancé ne peut repeupler l'overlay.
            if self._worker is not None and self._worker.isRunning():
                self._worker.requestInterruption()
            self._active_detect_seq = -1
            if self._tracker is not None:
                self._tracker.cancel()
            self._invalidate_tracking_generations()
            if self._tracking:
                self._tracking = False
                self.trackingEnabledChanged.emit()
            if self._following or self._assist_state != ASSIST_IDLE:
                self._following = False
                self.followingChanged.emit()
                self._set_assist(ASSIST_IDLE, "")
            self._close_engaged("Lecture lancée")
            self._set_busy(False)
            # Comme aquameasure.py : pas de bbox IA en lecture → fluide.
            self._replace_last_boxes([])
            self._publish_overlay()
            self._set_status("")
            return
        # Retour en pause : la frame d'arrivee n'a rien recalcule pendant la
        # lecture, il faut donc rejouer ici ce que _on_frame_changed a saute.
        self._load_manual_boxes_for_frame()
        if (
            self._focus_box.get("valid")
            and self._focus_box.get("frame") != self._measure.frameIndex
        ):
            self.clearFocusBox()
        self._publish_overlay()
        if not self._fish_ia:
            return
        if self._tracking and self._tracker is not None:
            self._run_track_frame()
        else:
            self._schedule_auto_detect()

    def _run_auto_detect(self):
        if self._busy:
            self._detect_rerun_pending = True
            return
        if not self._fish_ia or self._measure.playing or self._tracking:
            return
        self.detectCurrentFrame()

    # ── Suivi possible sur ce poste ? ────────────────────────────────────
    # Raisons courtes, en mots de terrain : elles suivent « Suivi
    # indisponible : » sous « Suivre le poisson » (FishEventsPanel).
    TRACKING_NO_MODULE_REASON = "module de suivi absent de ce poste"
    # Lot S2 : relecture des cadres enregistrés en échec, dite à l'écran.
    OVERLAY_UNREADABLE_TEXT = "Les cadres enregistrés de cette vidéo n'ont pas pu être relus."
    TRACKING_NO_MODEL_REASON = "aucun modèle de détection YOLO installé"
    TRACKING_ERROR_REASON = "module de suivi en erreur, voir le journal"
    # Modules que le suivi d'Ultralytics n'importe qu'au premier suivi : absent,
    # le suivi échouait après « Fin » (« No module named 'lap' », jeu par
    # profil du 07/12/2026), et Ultralytics tentait de l'installer par le
    # réseau. On le dit avant, en clair.
    TRACKING_REQUIRED_MODULES = ("lap",)
    TRACKING_MISSING_MODULE_REASON = (
        "module Python « {name} » absent de ce poste, réinstallez AquaMeasure"
    )

    @classmethod
    def _missing_tracking_module(cls) -> str:
        import importlib.util

        for name in cls.TRACKING_REQUIRED_MODULES:
            try:
                if importlib.util.find_spec(name) is None:
                    return name
            except (ImportError, ValueError):
                return name
        return ""

    def _probe_tracking(self) -> tuple[bool, str]:
        """(suivi possible, raison courte sinon). Lecture légère : modules
        présents et poids sur disque, aucun modèle chargé."""
        try:
            self._ensure_fv_path()
            from fish_track import is_available
        except Exception as exc:  # noqa: BLE001
            self._logs.append(f"[!] Tracking : {exc}")
            return False, self.TRACKING_NO_MODULE_REASON
        missing = self._missing_tracking_module()
        if missing:
            self._logs.append(f"[!] Tracking : module Python {missing} absent")
            return False, self.TRACKING_MISSING_MODULE_REASON.format(name=missing)
        try:
            if not is_available():
                from fish_track import unavailable_reason

                return False, unavailable_reason() or self.TRACKING_NO_MODEL_REASON
        except Exception as exc:  # noqa: BLE001
            self._logs.append(f"[!] Tracking : {exc}")
            return False, self.TRACKING_ERROR_REASON
        return True, ""

    def _set_tracking_availability(self, available: bool, reason: str) -> None:
        reason = "" if available else str(reason or self.TRACKING_ERROR_REASON)
        if (available, reason) == (self._tracking_available, self._tracking_unavailable_reason):
            return
        self._tracking_available = bool(available)
        self._tracking_unavailable_reason = reason
        self.trackingAvailabilityChanged.emit()

    @Slot()
    def refreshTrackingAvailability(self):
        """Relit si le suivi est possible (modèle installé ou changé)."""
        self._set_tracking_availability(*self._probe_tracking())

    def _ensure_tracking_known(self) -> None:
        if self._tracking_available is None:
            # Première lecture depuis une liaison QML : pas de signal émis
            # pendant l'évaluation, la valeur est simplement posée.
            self._tracking_available, self._tracking_unavailable_reason = self._probe_tracking()

    @Property(bool, notify=trackingAvailabilityChanged)
    def trackingAvailable(self):
        """Vrai si « Suivre le poisson » peut calculer un trajet sur ce poste."""
        self._ensure_tracking_known()
        return bool(self._tracking_available)

    @Property(str, notify=trackingAvailabilityChanged)
    def trackingUnavailableReason(self):
        """Raison courte, vide quand le suivi est possible."""
        self._ensure_tracking_known()
        return "" if self._tracking_available else self._tracking_unavailable_reason

    @Property(str, notify=trackingAvailabilityChanged)
    def trackingUnavailableText(self):
        """Phrase affichée (« Suivi indisponible : … »), vide si possible.
        Une seule source pour la fiche, le panneau de suivi et l'échec."""
        self._ensure_tracking_known()
        return "" if self._tracking_available else self.tracking_unavailable_message()

    def tracking_unavailable_message(self) -> str:
        """« Suivi indisponible : <raison>. », mots affichés dans la fiche."""
        self._ensure_tracking_known()
        return f"Suivi indisponible : {self._tracking_unavailable_reason or self.TRACKING_ERROR_REASON}."

    def _init_tracker(self):
        if self._tracker is not None:
            return
        left = self._measure.leftVideo
        if not left:
            self._logs.append("[!] Chargez les videos avant d'activer le tracking")
            return
        available, reason = self._probe_tracking()
        self._set_tracking_availability(available, reason)
        if not available:
            self._logs.append(f"[!] Tracking indisponible : {reason}")
            return

        self._ensure_fv_path()
        # Les bbox doivent tomber sur l'image rectifiée affichée, pas sur la
        # frame brute : sans calibration chargée elles seraient décalées.
        rectifier = self._measure.left_rectifier()
        if rectifier is None:
            self._measure.loadCalibration()
            rectifier = self._measure.left_rectifier()
        if rectifier is None:
            self._logs.append("[!] Sans calibration, les bbox suivent l'image brute")

        worker = TrackingWorker()
        model_threads.keep(worker, stop=worker.stop, label="le suivi")
        worker.frameTracked.connect(self._on_frame_tracked)
        worker.trackerReset.connect(self._on_tracker_reset)
        worker.rangeProgress.connect(self._on_range_progress)
        worker.rangeFinished.connect(self._on_range_finished)
        worker.followProgress.connect(self._on_follow_progress)
        worker.followLost.connect(self._on_follow_lost)
        worker.followFinished.connect(self._on_follow_finished)
        worker.followJoined.connect(self._on_follow_joined)
        worker.failed.connect(self._on_track_failed)
        worker.persistenceFinished.connect(self._on_persistence_finished)
        worker.start()
        self._active_worker_generation = worker.configure(
            left,
            conf=self._confidence,
            persist_db=True,
            transform=rectifier,
        )
        self._tracker = worker
        self._logs.append("Tracking demarre (thread dedie, ecriture par lot)")

    def _shutdown_tracker(self):
        self._close_engaged("Suivi arrêté")
        worker = self._tracker
        self._tracker = None
        self._active_follow_generation = -1
        self._active_worker_generation = -1
        self._active_range_generation = -1
        self._active_persistence_generation = -1
        self._persistence_error_generation = -1
        if worker is None:
            return
        worker.stop()
        if not worker.wait(4000):
            self._logs.append("[!] Arret du tracking plus long que prevu")

    def _on_frame_tracked(self, generation: int, abs_frame: int, boxes: list):
        if generation != self._active_worker_generation:
            return
        self._active_worker_generation = -1
        if self._measure.playing or not self._tracking:
            return
        if abs_frame != self._measure.leftAbsFrame:
            # L'utilisateur a bougé entre-temps : le résultat reste en cache
            # pour un retour, et on réaffiche ce qui correspond à la frame vue.
            self._publish_overlay()
            return
        self._set_frame_count_ready(True)
        self._replace_last_boxes(boxes)
        self._publish_overlay()
        self._set_status(f"{len(boxes)} piste(s) suivie(s)")

    def _on_tracker_reset(self, generation: int, abs_frame: int):
        if generation != self._active_worker_generation:
            return
        self._logs.append(
            f"Saut dans la timeline - tracking reinitialise a la frame {abs_frame}"
        )

    def _on_range_progress(self, generation: int, done: int, total: int):
        if generation != self._active_range_generation or self._measure.playing:
            return
        self._set_status(f"Analyse {done}/{total} frames…")

    def _on_range_finished(self, generation: int, frames: int, tracks: int):
        if generation != self._active_range_generation:
            return
        self._finalize_tracking_generation(generation)
        if self._measure.playing:
            return
        self._publish_overlay()
        self._set_status(f"Segment analyse : {frames} frames, {tracks} piste(s)")
        self._logs.append(f"Analyse tracking : {frames} frames, {tracks} pistes")

    def _finalize_tracking_generation(self, generation: int) -> None:
        """Ferme exactement les états portés par une génération terminale."""
        if generation == self._active_worker_generation:
            self._active_worker_generation = -1
        if generation == self._active_range_generation:
            self._active_range_generation = -1
        if generation == self._active_follow_generation:
            self._active_follow_generation = -1
            if self._following:
                self._following = False
                self.followingChanged.emit()
        self._set_busy(False)

    def _invalidate_tracking_generations(self) -> None:
        """Révoque toutes les sorties d'une intention de tracking abandonnée."""
        self._active_worker_generation = -1
        self._active_range_generation = -1
        self._active_follow_generation = -1
        self._active_persistence_generation = -1
        self._persistence_error_generation = -1

    @staticmethod
    def _friendly_track_error(msg: str) -> str:
        """Cause d'un échec du suivi, en mots de terrain quand on la connaît."""
        import re

        found = re.search(r"No module named '([^']+)'", str(msg))
        if found:
            return FishController.TRACKING_MISSING_MODULE_REASON.format(name=found.group(1).split(".")[0]) + "."
        return str(msg)

    def _on_track_failed(self, generation: int, msg: str):
        persistence_failure = (
            generation == self._active_persistence_generation
            and msg.startswith("Ecriture pistes :")
        )
        if generation != self._active_worker_generation and not persistence_failure:
            return
        if persistence_failure:
            self._persistence_error_generation = generation
            if generation in (
                self._active_worker_generation,
                self._active_range_generation,
                self._active_follow_generation,
            ):
                # Le calcul long est terminé même si son lot reste à écrire.
                # L'identité de persistance demeure active pour un retry ciblé.
                self._finalize_tracking_generation(generation)
        else:
            self._finalize_tracking_generation(generation)
            if generation == self._active_persistence_generation:
                self._active_persistence_generation = -1
        if not persistence_failure and self._assist_state != ASSIST_IDLE:
            # Le suivi s'est arrêté : plus de « Suivi en cours (0 %) » affiché
            # après l'échec, ni sur le poisson suivant (jeu par profil, 07/12).
            self._set_assist(ASSIST_IDLE, "")
        self._logs.append(f"[!] Tracking : {msg}")
        self._ensure_fv_path()
        from fish_detectors.registry import FOLLOW_UNREADABLE_REASON

        unreadable = not persistence_failure and msg == FOLLOW_UNREADABLE_REASON
        if unreadable:
            # Aucun détecteur de contrôle ne se charge (fichier abîmé) : le
            # suivi devient indisponible, dit sans chemin ni code.
            self._set_tracking_availability(False, FOLLOW_UNREADABLE_REASON)
            msg = self.tracking_unavailable_message()
        if not self._measure.playing:
            self._set_status(msg)
        if self._graze_state == "tracking":
            if persistence_failure:
                # Les écritures en attente sont abandonnées et ce qui est
                # déjà écrit pour le passage est retiré.
                detail = msg.split(":", 1)[-1].strip()
                self._close_pass(False, f"Écriture en base impossible : {detail}", failed=True)
            else:
                self._close_pass(
                    True, msg if unreadable else f"Suivi impossible : {self._friendly_track_error(msg)}",
                    failed=True,
                )

    def _on_persistence_finished(self, generation: int):
        if generation != self._active_persistence_generation:
            return
        self._active_persistence_generation = -1
        if generation == self._persistence_error_generation:
            self._persistence_error_generation = -1
            if not self._measure.playing:
                self._set_status("Pistes enregistrées")

    def _on_frame_changed(self):
        if self._graze_state == "marked" and str(self._measure.leftVideo or "") == self._graze_video:
            self._graze_last_abs = int(self._measure.leftAbsFrame)
        self._auto_detect_timer.stop()
        self._detect_seq += 1
        if self._active_detect_seq >= 0:
            self._detect_rerun_pending = True
        # L'identité de frame invalide immédiatement toute sortie IA. Les
        # rectangles manuels sont rechargés séparément pour la frame courante.
        self._set_frame_count_ready(False)
        self._replace_last_boxes([])
        if self._measure.playing:
            # Recharger les bbox puis republier l'overlay complet a chaque
            # notification du lecteur natif coutait plus cher que le decodage
            # video lui-meme : c'est ce qui saccadait la lecture. D'ou la voie
            # d'affichage seule ci-dessous - dictionnaires deja en memoire et
            # Canvas, sans SQLite ni OpenCV. Le traitement complet reste
            # reporte au retour en pause.
            self._publish_playback_overlay()
            return
        self._load_manual_boxes_for_frame()
        if self._focus_box.get("valid") and self._focus_box.get("frame") != self._measure.frameIndex:
            self.clearFocusBox()
        if self._selected_fish_index >= 0:
            self.setSelectedFishIndex(-1)
        self._publish_overlay()
        if not self._fish_ia:
            return
        if self._tracking and self._tracker is not None:
            self._run_track_frame()
            return
        if self._auto_pause:
            self._schedule_auto_detect()

    @Slot()
    def detectCurrentFrame(self):
        if self._busy or self._following:
            return
        if not self._fish_ia or self._measure.playing:
            return
        left = self._measure.leftVideo
        if not left:
            self._set_status(NO_FRAME_TEXT)
            return
        self._detect_seq += 1
        seq = self._detect_seq
        frame_identity = (
            int(self._measure.frameIndex), int(self._measure.leftAbsFrame),
        )
        self._active_detect_seq = seq
        self._active_detect_frame = frame_identity
        self._detect_rerun_pending = False
        self._set_busy(True)
        self._set_status("Detection en cours…")
        # L'image se décode dans le fil de la détection : ~100 ms sur le fil
        # de l'interface à chaque arrêt sur image (relevé du 29/11/2026).
        index, abs_frame = frame_identity
        previous = self._worker
        if previous is not None and getattr(previous, "isRunning", lambda: False)():
            # Espèces encore en cours pour l'image d'avant : elles s'arrêtent.
            previous.requestInterruption()
        import time

        self._detect_started = time.perf_counter()
        self._worker = model_threads.keep(_DetectWorker(
            self._weak_slot("_read_left_frame_at", 0, index, left, abs_frame),
            self._confidence,
        ), label="la détection")
        self._worker.finished_ok.connect(
            self._weak_slot("_on_detect_ok", 1, seq, frame_identity))
        # Cadres affichés : le geste suivant est libre, même si les espèces
        # sont encore en route.
        self._worker.finished_ok.connect(self._weak_slot("_finish_detect", 0, seq))
        species_ready = getattr(self._worker, "species_ready", None)
        if species_ready is not None:
            species_ready.connect(
                self._weak_slot("_on_species_ready", 2, seq, frame_identity))
            self._worker.species_done.connect(
                self._weak_slot("_on_species_done", 2, seq))
        self._worker.failed.connect(
            self._weak_slot("_on_detect_fail", 1, seq, frame_identity))
        self._worker.finished.connect(self._weak_slot("_finish_detect", 0, seq))
        self._worker.start()

    def _weak_slot(self, name: str, kept: int, *extra):
        """Relie le fil de détection au contrôleur sans le retenir.

        Le fil peut finir après la fermeture : il ne garde qu'une référence
        faible, et n'appelle plus rien une fois le contrôleur détruit. Garde
        les `kept` premiers arguments du signal, puis ajoute `extra`.
        """
        owner_ref = weakref.ref(self)

        def call(*args):
            owner = owner_ref()
            if owner is None or not _qt_alive(owner):
                return None
            return getattr(owner, name)(*args[:kept], *extra)

        return call

    def _finish_detect(self, seq: int) -> None:
        if seq != self._active_detect_seq:
            return
        self._active_detect_seq = -1
        self._active_detect_frame = None
        self._set_busy(False)
        if self._detect_rerun_pending:
            self._detect_rerun_pending = False
            self._schedule_auto_detect()

    def _on_detect_ok(
        self, boxes: list, seq: int, frame_identity: tuple[int, int],
    ):
        current_identity = (
            int(self._measure.frameIndex), int(self._measure.leftAbsFrame),
        )
        if (
            seq != self._detect_seq
            or frame_identity != current_identity
            or self._measure.playing
            or not self._fish_ia
        ):
            if not self._measure.playing and self._fish_ia:
                self._detect_rerun_pending = True
            return
        # Même cardinalité ne signifie pas même ordre : les deux sélections
        # sont annulées avant que QML ne voie la nouvelle collection.
        self._replace_last_boxes(boxes)
        self._set_frame_count_ready(True)
        self.detectionChanged.emit()
        self._publish_overlay()
        import time

        self._boxes_seconds = time.perf_counter() - getattr(self, "_detect_started", time.perf_counter())
        self._set_status(
            f"{len(boxes)} poisson(s) detecte(s)"
            + (" · espèces en cours…" if boxes and self._fishial_ready is not False else "")
        )
        self._logs.append(
            f"Detection frame {self._measure.frameIndex} : {len(boxes)} bbox "
            f"en {self._boxes_seconds:.2f} s")

    def _detect_result_current(self, seq: int, frame_identity: tuple[int, int]) -> bool:
        current_identity = (
            int(self._measure.frameIndex), int(self._measure.leftAbsFrame),
        )
        return (
            seq == self._detect_seq
            and frame_identity == current_identity
            and not self._measure.playing
            and self._fish_ia
        )

    def _on_species_ready(
        self, index: int, box: dict, seq: int, frame_identity: tuple[int, int],
    ) -> None:
        """L'espèce d'un cadre arrive : elle se pose sur CE cadre, s'il est
        toujours là (même détection, même image, géométrie inchangée)."""
        if not self._detect_result_current(seq, frame_identity):
            return
        geometry = ("x1", "y1", "x2", "y2")
        for current in self._last_boxes:
            if current.get("_detect_id") != int(index):
                continue
            if any(abs(float(current.get(k, 0)) - float(box.get(k, 0))) > 1e-6 for k in geometry):
                return  # cadre corrigé à la main entre-temps : il garde son état
            current.update({k: v for k, v in box.items() if k not in geometry and k != "_detect_id"})
            break
        else:
            return
        # Les espèces arrivent en rafale : un seul affichage par 100 ms.
        if not self._species_publish_pending:
            self._species_publish_pending = True
            QTimer.singleShot(SPECIES_PUBLISH_MS, self._publish_species)

    def _publish_species(self) -> None:
        self._species_publish_pending = False
        self._publish_overlay()

    def _on_species_done(self, count: int, seconds: float, seq: int) -> None:
        if seq != self._detect_seq:
            return
        if self._species_publish_pending:
            self._publish_species()
        boxes_s = float(getattr(self, "_boxes_seconds", 0.0) or 0.0)
        self._logs.append(
            f"Espèces : {count} cadre(s) classé(s) en {seconds:.2f} s "
            f"(cadres affichés en {boxes_s:.2f} s)")
        self._set_status(
            f"{len(self._last_boxes)} poisson(s) detecte(s) · espèces proposées")

    def _on_detect_fail(
        self,
        msg: str,
        seq: int | None = None,
        frame_identity: tuple[int, int] | None = None,
    ):
        current_identity = (
            int(self._measure.frameIndex), int(self._measure.leftAbsFrame),
        )
        if (
            seq is not None
            and (
                seq != self._detect_seq
                or seq != self._active_detect_seq
                or frame_identity != current_identity
                or self._measure.playing
            )
        ):
            if not self._measure.playing and self._fish_ia:
                self._detect_rerun_pending = True
            return
        self._set_status(msg)
        self._logs.append(f"[!] {msg}")

    def _run_track_frame(self):
        if self._tracker is None:
            return
        cached = self._tracker.cached_boxes(self._measure.leftAbsFrame)
        if cached is not None:
            self._replace_last_boxes(cached)
            self._publish_overlay()
            return
        self._active_worker_generation = self._tracker.request_frame(
            self._measure.leftAbsFrame
        )
        self._active_persistence_generation = self._active_worker_generation

    # Il y avait ici quatre chemins de suivi concurrents : le segment
    # multi-poissons « Suivi automatique (comptage) », le cycle d'intervalle de
    # comportement en double, le suivi assisté du menu, et le suivi In / Out.
    # Le client n'en veut qu'un, celui qui rattache la piste à la fiche du
    # poisson : les autres sont partis avec leurs sections, leur entrée de menu
    # et leurs bornes `_track_in` / `_track_out`, qui n'etaient plus lues.

    @Slot()
    def cancelTracking(self):
        """Menu « Interrompre l'analyse en cours », visible hors Mesure.

        Pendant un passage de suivi, c'est « Arrêter » : la partie sûre est
        rattachée au poisson, sinon retirée, et l'écran le dit. Sans quoi le
        fil s'arrêtait seul, le bandeau restait « en cours » et la partie
        sûre partait à l'export sans poisson.
        """
        if self._graze_state == "tracking":
            self._close_pass(True, "Analyse interrompue")
            return
        if self._tracker is not None:
            self._tracker.cancel()
        self._invalidate_tracking_generations()
        self._set_busy(False)
        self._set_status("Analyse interrompue")

    # --- suivi d'un seul poisson ------------------------------------------

    @Property(bool, notify=followingChanged)
    def following(self):
        return self._following

    @Property(int, notify=followingChanged)
    def followLostFrame(self):
        return self._follow_lost_frame

    @Slot()
    def stopFollow(self):
        if self._tracker is not None:
            self._tracker.cancel()
        self._invalidate_tracking_generations()
        self._following = False
        # Abandonner le suivi ferme aussi l'incident : sans cette remise a -1,
        # le bandeau « suivi perdu » restait affiche indefiniment.
        self._follow_lost_frame = -1
        self.followingChanged.emit()
        self._set_busy(False)

    # --- suivi assiste In -> Out ------------------------------------------

    @Property(str, notify=assistChanged)
    def assistState(self):
        return self._assist_state

    @Property(bool, notify=assistChanged)
    def assistActive(self):
        return self._assist_state != ASSIST_IDLE

    @Property(bool, notify=assistChanged)
    def assistWaiting(self):
        """Ancien nom (alias, lot U) : il n'y a plus d'attente de reprise."""
        return False

    @Property(str, notify=assistChanged)
    def assistMessage(self):
        return self._assist_message

    @Property(int, notify=assistChanged)
    def assistCorrections(self):
        return self._assist_corrections

    @Property(int, notify=assistChanged)
    def assistProgress(self):
        span = self._assist_end - self._assist_start
        if span <= 0 or self._assist_cursor < 0:
            return 0
        done = self._assist_cursor - self._assist_start
        return max(0, min(100, int(100 * done / span)))

    @Property(str, notify=grazingWorkflowChanged)
    def grazingWorkflowState(self):
        return self._graze_state

    @Property(str, notify=grazingWorkflowChanged)
    def grazingWorkflowMessage(self):
        return self._graze_message

    # Un seul état lu par tout l'écran (lot U, DP4). Les anciens noms
    # ci-dessous n'ont aucune règle propre : ils le relisent.

    @Property(str, notify=grazingWorkflowChanged)
    def followState(self):
        """« » (rien), « ouvert » (début posé) ou « calcul » (trajet en cours)."""
        return {"marked": FOLLOW_OPEN, "tracking": FOLLOW_COMPUTING}.get(
            self._graze_state, FOLLOW_NONE)

    @Property(str, notify=grazingWorkflowChanged)
    def followKey(self):
        """Type du suivi engagé, figé à l'ouverture."""
        return self._graze_behavior[0] if self._graze_behavior and self.followState else ""

    @Property(str, notify=grazingWorkflowChanged)
    def followAnnId(self):
        """Poisson du suivi engagé, figé à l'ouverture."""
        return self._graze_seed_ann_id if self.followState else ""

    @Property(int, notify=grazingWorkflowChanged)
    def followStartFrame(self):
        """Image (index absolu, comme `frameStart` des lignes) du début, -1 sinon."""
        return self._graze_start_abs if self.followState else -1

    @Property(bool, notify=grazingWorkflowChanged)
    def trackFollowStartMarked(self):
        """Ancien nom (alias) de `followState == « ouvert »`."""
        return self.followState == FOLLOW_OPEN

    @Property(bool, notify=grazingWorkflowChanged)
    def trackFollowActive(self):
        """Ancien nom (alias) de `followState` non vide."""
        return bool(self.followState)

    @Property(str, notify=grazingWorkflowChanged)
    def trackFollowBehaviorKey(self):
        """Ancien nom (alias) de `followKey`."""
        return self.followKey

    @Property(int, notify=grazingWorkflowChanged)
    def grazingStartFrame(self):
        return self._graze_start_abs

    def _set_grazing_workflow(self, state: str, message: str) -> None:
        self._graze_state = state
        self._graze_message = message
        self.grazingWorkflowChanged.emit()

    def _chosen_box(self) -> dict | None:
        """Cadre que la personne a désigné sur l'image affichée, sinon rien."""
        boxes = self._combined_boxes()
        idx = self._selected_fish_index
        return boxes[idx] if 0 <= idx < len(boxes) else None

    def _follow_seed(self, ann_id: str, prolong: dict | None) -> dict | None:
        """Cadre d'amorce du suivi du poisson `ann_id` sur l'image affichée
        (R-DÉPART), dans cet ordre : son cadre d'enregistrement si l'image
        est la sienne ; la position de son trajet à cette image ; un cadre
        que la personne a choisi sur cette image. Aucun : None."""
        focus = self._focus_box
        chosen = self._chosen_box()
        if (
            bool(focus.get("valid"))
            and int(focus.get("frame", -1)) == int(self._measure.frameIndex)
            and str(focus.get("annId") or "") == ann_id
        ):
            focus_box = {
                "x1": float(focus["x1"]), "y1": float(focus["y1"]),
                "x2": float(focus["x2"]), "y2": float(focus["y2"]),
                "track_id": -1, "cls_name": "fish", "conf": 0.0,
            }
            # Le cadre choisi amorce mieux le suivi quand c'est bien ce
            # poisson-là ; sinon le cadre d'enregistrement fait foi.
            if chosen is not None and _box_iou(focus_box, chosen) >= FOCUS_MATCH_IOU:
                return dict(chosen)
            return focus_box
        # Revenu à son image sans repasser par le registre : son cadre
        # d'enregistrement est à l'écran, il porte son observation.
        own = next((box for box in self._combined_boxes()
                    if str(box.get("saved_ann_id") or "") == ann_id), None)
        if own is not None:
            return dict(own)
        kept = (prolong or {}).get("boxes", {}).get(int(self._measure.leftAbsFrame))
        if kept is not None:
            return {**kept, "track_id": int(prolong["external"]), "cls_name": "fish", "conf": 1.0}
        return dict(chosen) if chosen is not None else None

    @Property(bool, notify=behaviorSeedChanged)
    def behaviorSeedReady(self):
        """Un cadre est désigné sur l'image : choisi, ou celui du poisson ouvert."""
        focus = self._focus_box
        return self._chosen_box() is not None or (
            bool(focus.get("valid"))
            and int(focus.get("frame", -1)) == int(self._measure.frameIndex))

    @Slot(str, result=bool)
    def toggleFollow(self, event_key: str) -> bool:
        """LE geste du suivi (R-SUIVRE) : ouvre un suivi de ce type sur le
        poisson choisi, ou arrête celui qui est ouvert si c'est le même type.
        Faux quand rien ne change ; la raison est dite (statut, ou
        `grazingWorkflowMessage` pour un départ refusé)."""
        key = str(event_key or "")
        if self._graze_state == "tracking":
            return False  # la ligne d'attente du calcul le dit déjà
        if self._graze_state == "marked":
            if key != self.followKey:
                self._set_status(FOLLOW_ENGAGED_TEXT)
                return False
            return self._finish_follow()
        return self.beginBehaviorFollow(key)

    @Slot(str, result=bool)
    def beginBehaviorFollow(self, event_key: str) -> bool:
        """Ouvre un suivi : type, poisson, cadre et image de début figés ici."""
        if self._graze_state in ("marked", "tracking"):
            self._set_status(FOLLOW_ENGAGED_TEXT)
            return False
        types = getattr(self._data, "behaviorTypes", [])
        event = next((row for row in types
                      if row.get("key") == event_key
                      and row.get("scope") == "interval"
                      and row.get("isActive", True)), None)
        if event is None:
            self._set_status("Choisissez un comportement sur une durée.")
            return False
        # Sans poisson enregistré ouvert, rien n'est posé et le statut le dit.
        ann_id = str(self._data._fish_event_target() or "")
        if not ann_id:
            self._set_status(self._data.statusText)
            return False
        if self._measure.playing:
            self._measure.togglePlay()
        try:
            prolong = self._fish_track_extent(ann_id)
        except Exception as exc:  # noqa: BLE001 - base injoignable : dit, rien n'est engagé
            self._set_grazing_workflow("error", f"Lecture de la fiche impossible : {exc}")
            self._set_status(self._graze_message)
            return False
        # Sans cadre du poisson sur cette image, le suivi s'ouvre quand même
        # (décision du 17/12/2026) : à l'arrêt, la durée s'écrit sans trajet.
        box = self._follow_seed(ann_id, prolong)
        self._graze_behavior = (event_key, str(event["label"]))
        self._graze_prolong = prolong
        # Nouveau passage : « Abandonner » ne touche jamais une piste d'avant.
        self._assist_follow_generations = []
        self._graze_seed_box = dict(box) if box is not None else None
        self._graze_seed_ann_id = ann_id
        self._graze_video = str(self._measure.leftVideo or "")
        self._graze_start_abs = int(self._measure.leftAbsFrame)
        self._graze_last_abs = self._graze_start_abs
        self._graze_end_abs = -1
        self._set_grazing_workflow(
            "marked", f"{event['label']} : début à l'image {self._graze_start_abs}.")
        self._set_status(self._graze_message)
        return True

    @Slot()
    def beginTrackFollow(self):
        """Ancien nom (alias) : `toggleFollow` du premier type de durée."""
        self.toggleFollow(str(getattr(self._data, "durationKey", "") or ""))

    @staticmethod
    def _fish_track_extent(ann_id: str) -> dict | None:
        """Piste que porte déjà le poisson `ann_id`, et ses images en base :
        toutes (`frames`), celles posées par la personne (`keyframes`) et le
        cadre gardé de chacune (`boxes`)."""
        import json

        from sqlalchemy import select
        from src.annodb.connection import session_scope
        from src.annodb.models import SpatialAnnotation, Track, TrackSample

        with session_scope(paths.annotations_db_path()) as session:
            ann = session.get(SpatialAnnotation, ann_id)
            track = session.get(Track, ann.track_id) if ann is not None and ann.track_id else None
            if track is None:
                return None
            rows = session.execute(
                select(TrackSample.frame_index, TrackSample.origin, TrackSample.bbox_json)
                .where(TrackSample.track_id == track.id)).all()
            boxes = {}
            for frame, _origin, text in rows:
                try:
                    bbox = json.loads(text or "{}")
                    boxes[int(frame)] = {"x1": float(bbox["x_min"]), "y1": float(bbox["y_min"]),
                                         "x2": float(bbox["x_max"]), "y2": float(bbox["y_max"])}
                except (TypeError, ValueError, KeyError):
                    continue
            return {"ann_id": ann_id, "db_id": track.id,
                    "external": int(track.external_track_id),
                    "frames": sorted(int(frame) for frame, _o, _t in rows),
                    "keyframes": sorted(int(frame) for frame, origin, _t in rows
                                        if origin == ORIGIN_KEYFRAME),
                    "boxes": boxes}

    @staticmethod
    def _track_frames(db_track_id: str) -> list[int]:
        """Images de la piste `db_track_id` en base, dans l'ordre."""
        from sqlalchemy import select
        from src.annodb.connection import session_scope
        from src.annodb.models import TrackSample

        with session_scope(paths.annotations_db_path()) as session:
            return sorted(int(frame) for frame in session.scalars(
                select(TrackSample.frame_index).where(TrackSample.track_id == db_track_id)))

    @staticmethod
    def _frames_span(frames: list[int]) -> str:
        """« images a–b », et ses trous quand la piste n'est pas continue :
        un contrôle manqué laisse un trou (« images 3–20, avec des trous :
        15 images suivies sur 18 »)."""
        frames = sorted(set(int(f) for f in frames))
        if not frames:
            return ""
        first, last = frames[0], frames[-1]
        span = f"images {first}–{last}"
        total = last - first + 1
        if len(frames) < total:
            span += f", avec des trous : {len(frames)} images suivies sur {total}"
        return span

    @classmethod
    def _prolong_span(cls, prolong: dict) -> str:
        """« (images a–b) » du suivi existant, rien s'il est vide."""
        frames = prolong.get("frames") or []
        return f" ({cls._frames_span(frames)})" if frames else ""

    @Slot()
    def finishTrackFollow(self):
        """Arrête le suivi ouvert (le second appui de `toggleFollow`)."""
        self._finish_follow()

    def _finish_follow(self) -> bool:
        """Fin posée à l'image affichée : la durée est bornée. Le trajet se
        calcule de là, sauf plage déjà suivie ou suivi indisponible ; dans
        tous les cas la durée est écrite (R-DURÉE-GARDÉE)."""
        if self._graze_state != "marked":
            self._set_status("Aucun suivi ouvert")
            return False
        if self._measure.playing:
            self._measure.togglePlay()
        end_abs = int(self._measure.leftAbsFrame)
        if end_abs <= self._graze_start_abs:
            self._set_status(FOLLOW_END_BEFORE_START_TEXT)
            return False
        if self._data.hasFollowDuration(
                self._graze_seed_ann_id, self._graze_behavior[0], self._graze_start_abs, end_abs):
            # Deux fois la même plage ne font pas deux durées.
            self._set_status(f"{self._graze_behavior[1]} déjà marqué sur cette plage")
            return False
        self._graze_end_abs = self._graze_last_abs = end_abs
        if self._tracker is None:
            self._init_tracker()
        tracker = self._tracker
        try:
            if tracker is not None:
                # Positions relues une fois tout écrit : ce sont celles que
                # le passage ne réécrit ni ne traverse.
                tracker.flush_now()
            prolong = self._fish_track_extent(self._graze_seed_ann_id)
        except Exception as exc:  # noqa: BLE001 - rien n'est encore lancé
            self._close_pass(True, f"Lecture de la fiche impossible : {exc}", failed=True)
            return True
        self._graze_prolong = prolong
        if prolong is not None and set(range(self._graze_start_abs, end_abs + 1)) <= set(
                prolong["frames"]):
            # Plage déjà entièrement suivie : la durée s'écrit, sans recalcul.
            self._assist_track_external_id = int(prolong["external"])
            self._finish_track_follow(prolong["db_id"])
            return True
        if self._graze_seed_box is None:
            # Ouvert sans cadre du poisson : rien à suivre, la durée reste.
            self._close_pass(True)
            return True
        if tracker is None:
            # Suivi indisponible sur ce poste : la durée bornée reste.
            self._close_pass(True, self.tracking_unavailable_message())
            return True
        if prolong is not None:
            tracker.protect_track(
                prolong["external"], prolong["frames"], prolong["db_id"],
                keyframes=prolong.get("keyframes", ()), boxes=prolong.get("boxes"))
        self._assist_start = self._graze_start_abs
        self._assist_end = self._graze_end_abs
        self._assist_cursor = self._assist_start
        self._assist_corrections = 0
        self._assist_follow_generations = []
        self._assist_track_external_id = -1 if prolong is None else int(prolong["external"])
        self._follow_lost_frame = -1
        self._set_grazing_workflow(
            "tracking",
            f"Suivi du poisson f{self._graze_start_abs}→{self._graze_end_abs}…",
        )
        self._launch_assist_segment(self._graze_seed_box, self._assist_start)
        return True

    @Slot()
    def cancelGrazingAnalysis(self):
        """« Abandonner » : rien du suivi engagé n'est gardé, ni durée ni
        trajet. Sans suivi engagé, rien ne bouge."""
        if self._graze_state in ("marked", "tracking"):
            self._close_pass(False)

    def _close_engaged(self, reason: str, opened: bool = False) -> None:
        """Le passage engagé s'arrête sans geste de la personne (lecture,
        autre prise, fermeture) : comme « Arrêter », et dit pourquoi. Avec
        `opened` (autre prise, fermeture), un suivi seulement ouvert se clôt
        aussi : sa durée, bornée à la dernière image affichée, est écrite
        sans trajet."""
        if self._graze_state == "tracking" or (opened and self._graze_state == "marked"):
            self._close_pass(True, reason)

    def _save_bounded_duration(self, behavior: tuple[str, str] | None, ann_id: str) -> str:
        """R-DURÉE-GARDÉE : ce que la personne a borné est écrit même sans
        trajet neuf (`Data.saveFollowDuration` : sur la piste du poisson s'il
        en a une, sinon comme durée sans trajet). Rend la phrase, vide si
        rien n'a pu être écrit (poisson supprimé entre-temps)."""
        start, end = self._graze_start_abs, self._graze_end_abs
        if not behavior or not ann_id or end <= start:
            return ""
        if not self._data.saveFollowDuration(ann_id, behavior[0], start, end):
            return ""
        return f"{behavior[1]} · images {start}–{end}"

    def _close_pass(self, keep: bool, reason: str = "", *, failed: bool = False,
                    finished: bool = False) -> None:
        """Seule sortie d'un suivi, quelle qu'en soit la cause.

        `keep` (fin, « Arrêter », poisson perdu, échec du suivi, lecture,
        autre prise, fermeture) : la partie sûre du trajet est écrite et
        rattachée au poisson engagé à l'ouverture, avec la durée bornée ;
        sans partie sûre, la durée est écrite quand même, sans trajet. Sans
        poisson qui les reçoive, tout ce que le passage a écrit est retiré.
        Sinon (« Abandonner », écriture en base impossible) : rien n'est
        gardé. Jamais de piste du passage sans poisson : elle partirait dans
        les exports de suivi. Le message dit pourquoi le passage s'arrête
        (`reason`), puis ce qui est gardé ou retiré.
        """
        prolong = self._graze_prolong
        behavior, ann_id = self._graze_behavior, self._graze_seed_ann_id
        if self._graze_state == "marked":
            # Clos avant « Arrêter » : la fin est la dernière image affichée
            # de cette prise.
            self._graze_end_abs = self._graze_last_abs
        generations, self._assist_follow_generations = self._assist_follow_generations, []
        tracker = self._tracker
        if tracker is not None:
            tracker.cancel()
        self._invalidate_tracking_generations()
        if self._following:
            self._following = False
            self.followingChanged.emit()
        self._set_busy(False)
        self._set_assist(ASSIST_IDLE, "")
        cause = reason.rstrip(".")
        why = ""
        unattached = False   # partie sûre là, mais aucun poisson ne la reçoit
        if keep and tracker is not None and generations:
            # Le suivi s'arrête à l'image en cours puis écrit ce qui est sûr :
            # la piste n'a son identifiant en base qu'une fois écrite.
            tracker.flush_now()
            kept = next((found for found in map(tracker.follow_track, reversed(generations))
                         if found is not None), None)
            if kept is not None and not self._graze_seed_ann_id:
                why, unattached = "Plus de poisson à qui rattacher la piste.", True
            elif kept is not None:
                self._assist_track_external_id = int(kept[0])
                linked, why = self._finish_track_follow(
                    tracker.db_track_id(int(kept[0])), None if finished else int(kept[1]),
                )
                unattached = not linked
                if linked:
                    if cause:
                        self._set_grazing_workflow(
                            "warning", f"{cause}. Partie sûre gardée : {self._graze_message}",
                        )
                        self._set_status(self._graze_message)
                    return
        # Aucun trajet neuf n'est gardé : positions, images clés, piste du
        # passage ; en base aussi, écritures en attente comprises.
        if tracker is not None and generations:
            for generation in generations:
                tracker.discard_follow(generation)
            tracker.flush_now()
            # Après le retour au repos : l'affichage ne relit plus les cadres
            # du suivi, que le fil retire ensuite. Même celui que la fiche
            # tenait pour le sien (calcul arrêté sur l'image du poisson).
            self._boxes_image = None
            self._replace_last_boxes([])
            self._publish_overlay()
        saved = self._save_bounded_duration(behavior, ann_id) if keep else ""
        self._graze_behavior = None
        self._graze_prolong = None
        self._graze_seed_box = None
        self._graze_seed_ann_id = ""
        if not keep and not cause:
            message = "Suivi abandonné : rien n'est gardé."
            if prolong:
                message = (f"Suivi abandonné : le suivi existant{self._prolong_span(prolong)}"
                           " reste tel quel.")
            self._set_grazing_workflow("idle", message)
            return
        if saved:
            kept_text = saved + (
                f" · rien n'a été ajouté au suivi existant{self._prolong_span(prolong)}"
                if prolong else " · sans trajet") + "."
        elif prolong:
            kept_text = f"Rien n'a été ajouté au suivi existant{self._prolong_span(prolong)}."
        else:
            kept_text = "Rien n'a été gardé." if generations else ""
        parts = [f"{cause}." if cause else "", why, kept_text]
        message = " ".join(part for part in parts if part) or "Suivi arrêté."
        state = ("error" if failed and not saved
                 else "warning" if saved or unattached else "cancelled")
        self._set_grazing_workflow(state, message)
        self._set_status(self._graze_message)

    def _set_assist(self, state: str, message: str = "") -> None:
        self._assist_state = state
        self._assist_message = message
        self.assistChanged.emit()

    def _launch_assist_segment(self, box: dict, start_abs: int) -> None:
        """Lance (ou relance) le tracker de start_abs jusqu'a la fin du segment."""
        self._following = True
        self._follow_lost_frame = -1
        self._follow_frames = 0
        self.followingChanged.emit()
        self._set_busy(True)
        self._set_assist(ASSIST_RUNNING, "Suivi en cours…")
        self._set_status("Suivi en cours…")
        logical_id = (
            self._assist_track_external_id
            if self._assist_track_external_id >= 0
            else None
        )
        generation = self._tracker.request_follow(
            box, start_abs, self._assist_end, logical_id,
        )
        self._active_follow_generation = generation
        self._active_worker_generation = generation
        self._active_persistence_generation = generation
        self._assist_follow_generations.append(generation)

    @Slot()
    def stopAssistedTracking(self):
        """« Arrêter » le calcul : la durée et la partie sûre du trajet sont
        gardées et rattachées au poisson engagé à l'ouverture. « Abandonner »
        est l'autre geste, qui ne garde rien (cancelGrazingAnalysis).
        """
        if self._graze_state == "tracking":
            self._close_pass(True)
            return
        if self._tracker is not None:
            self._tracker.cancel()
        self._invalidate_tracking_generations()
        self._following = False
        self.followingChanged.emit()
        self._set_busy(False)
        done = self._assist_cursor - self._assist_start
        self._set_assist(ASSIST_IDLE, "")
        self._set_status(f"Suivi assiste arrete ({max(0, done)} frames)")

    @Slot(result=bool)
    @Slot(int, result=bool)
    def resumeAssistFromBox(self, box_index: int = -1):
        """Ancien nom (alias, lot U) : plus aucun cadre ne relance une piste."""
        return False

    def _assist_on_finished(self) -> None:
        """Fin de segment sans perte : la borne de fin est atteinte."""
        if self._assist_state == ASSIST_IDLE or self._follow_lost_frame >= 0:
            return
        self._assist_cursor = self._assist_end
        self._set_assist(ASSIST_IDLE, "")
        self._logs.append("Suivi terminé jusqu'à l'image de fin")
        if self._graze_state == "tracking":
            self._close_pass(True, finished=True)

    def _finish_track_follow(
        self, db_track_id: str, kept_until: int | None = None,
    ) -> tuple[bool, str]:
        """Rattache la piste puis enregistre uniquement la durée demandée à In.

        `kept_until` : dernière image gardée quand le suivi a été arrêté avant
        « Fin » ; la durée marquée reste celle demandée, la piste s'arrête là.
        Rend (rattachée au poisson, sinon pourquoi en une phrase) : une piste
        non rattachée est retirée par `_close_pass`.
        """
        behavior = self._graze_behavior
        prolong = self._graze_prolong
        self._graze_behavior = None
        self._graze_prolong = None
        self._graze_seed_box = None
        if not db_track_id:
            self._graze_seed_ann_id = ""
            self._set_grazing_workflow(
                "error", "Aucune piste produite : recommencez le suivi.",
            )
            self._set_status(self._graze_message)
            return False, "Aucune piste écrite en base."
        outcome, link = self._link_seed_observation(db_track_id)
        self._graze_seed_ann_id = ""
        linked = outcome in ("linked", "already")
        event_saved = True
        if behavior and linked:
            event_saved = self._data.completeAssistedBehavior(
                self._assist_track_external_id, db_track_id,
                self._graze_start_abs, self._graze_end_abs,
                behavior[0], behavior[1],
            )
        if not linked:
            message = f"Piste produite mais non rattachée.{link}"
        elif not event_saved:
            message = "Piste enregistrée, mais le comportement n'a pas été enregistré."
        else:
            label = behavior[1] if behavior else "Trajectoire"
            short = kept_until is not None and kept_until < self._graze_end_abs
            last = kept_until if short else self._graze_end_abs
            span = f"images {self._graze_start_abs}–{last}"
            if prolong:
                try:
                    grown = self._fish_track_extent(prolong["ann_id"]) or prolong
                except Exception:  # noqa: BLE001 - l'étendue d'avant reste vraie
                    grown = prolong
                frames = grown["frames"] or [self._graze_start_abs, last]
                span = f"suivi prolongé, {self._frames_span(frames)}"
            else:
                # La piste peut avoir des trous (contrôle manqué) : dits.
                try:
                    kept = [f for f in self._track_frames(db_track_id)
                            if self._graze_start_abs <= f <= last]
                except Exception:  # noqa: BLE001 - l'étendue demandée reste dite
                    kept = []
                if kept:
                    span = self._frames_span(kept)
            message = (f"{label} · {span}"
                       f" · piste #{self._assist_track_external_id}")
            if short:
                message += f" · suivi arrêté avant l'image {self._graze_end_abs}"
        self._set_grazing_workflow(
            "success" if linked and event_saved else "warning", message,
        )
        self._set_status(self._graze_message)
        return linked, "" if linked else f"Piste non rattachée au poisson.{link}"

    # Ce que dit la fin du suivi selon le sort de l'observation engagée.
    _LINK_MESSAGES = {
        "linked": " Le poisson du registre porte désormais cette piste.",
        "already": " Le poisson du registre portait déjà cette piste.",
        "conflict": (
            " Attention : le poisson du registre appartient déjà à une autre "
            "piste, rien n'a été modifié sur sa fiche."
        ),
        "missing": "",
        "error": " Le poisson du registre n'a pas pu être rattaché à cette piste.",
    }

    def _link_seed_observation(self, track_db_id: str) -> tuple[str, str]:
        """Donne la piste produite au poisson du registre engagé au « Début ».

        C'est le geste qui manquait : on mesurait et identifiait un poisson
        d'un côté, on analysait une broute de l'autre, et les deux ne se
        rejoignaient nulle part. Une observation déjà rattachée à une AUTRE
        piste n'est pas réécrite : l'utilisateur doit le savoir, pas le
        découvrir plus tard dans un export faux.

        Retourne (sort, fragment de phrase à coller au message de fin).
        """
        if not self._graze_seed_ann_id or self._data is None:
            return "missing", ""
        attach = getattr(self._data, "attachObservationToTrack", None)
        if attach is None:
            return "missing", ""
        outcome = str(attach(self._graze_seed_ann_id, track_db_id) or "error")
        return outcome, self._LINK_MESSAGES.get(
            outcome, self._LINK_MESSAGES["error"],
        )

    def _on_follow_progress(self, generation: int, abs_frame: int, box: dict):
        if generation != self._active_follow_generation or self._measure.playing:
            return
        self._follow_frames += 1
        external_id = box.get("track_id")
        self._assist_track_external_id = int(external_id) if external_id is not None else -1
        self._replace_last_boxes([box])
        self._measure.seekFromLeftAbsFrame(abs_frame)
        self._publish_overlay()
        if self._assist_state == ASSIST_RUNNING:
            self._assist_cursor = abs_frame
            # La barre de progression suit le curseur.
            self.assistChanged.emit()

    def _on_follow_lost(self, generation: int, abs_frame: int, reason: str):
        """R-PERTE : le poisson perdu, le calcul s'arrête à la dernière image
        sûre ; la durée bornée est écrite et le trajet partiel gardé."""
        if generation != self._active_follow_generation or self._measure.playing:
            return
        self._follow_lost_frame = abs_frame
        self._measure.seekFromLeftAbsFrame(abs_frame)
        self._set_status(reason)
        self._logs.append(f"Suivi perdu frame {abs_frame} : {reason}")
        self._finalize_tracking_generation(generation)
        if self._graze_state == "tracking":
            self._close_pass(True, str(reason))

    def _on_follow_joined(self, generation: int, key_frame: int, message: str):
        """Le passage a rejoint un tronçon déjà suivi du poisson (DP7) : ses
        images restent telles quelles, le calcul saute par-dessus et repart
        du cadre de sa dernière image, jusqu'à la borne de fin."""
        if generation != self._active_follow_generation:
            return
        self._finalize_tracking_generation(generation)
        if self._measure.playing or self._graze_state != "tracking":
            return
        prolong = self._graze_prolong or {}
        frames = set(prolong.get("frames") or ())
        resume = int(key_frame)
        while resume + 1 in frames:
            resume += 1
        self._assist_cursor = min(resume, self._assist_end)
        self._logs.append(f"Tronçon déjà suivi f{key_frame}–f{resume} : gardé tel quel")
        box = (prolong.get("boxes") or {}).get(resume)
        if resume >= self._assist_end:
            self._close_pass(True, finished=True)
        elif box is None:
            self._close_pass(True, "Tronçon déjà suivi illisible")
        else:
            self._launch_assist_segment(
                {**box, "track_id": int(prolong["external"]), "cls_name": "fish", "conf": 1.0},
                resume)

    def _on_follow_finished(self, generation: int, frames: int, last_frame: int):
        if generation != self._active_follow_generation:
            return
        self._finalize_tracking_generation(generation)
        if self._measure.playing:
            return
        self._publish_overlay()
        if self._assist_state != ASSIST_IDLE:
            self._assist_on_finished()
        elif self._follow_lost_frame < 0:
            self._set_status(f"Suivi termine : {frames} frames")
        self._logs.append(f"Suivi : {frames} frames jusqu'a f{last_frame}")

    def _measure_target_box(self) -> tuple[dict | None, int]:
        """BBox à mesurer : ligne focalisée, sinon sélection explicite ou bbox unique."""
        boxes = self._combined_boxes()
        focus = self._focus_box
        if focus.get("valid") and focus.get("frame") == self._measure.frameIndex:
            return {
                "x1": focus["x1"],
                "y1": focus["y1"],
                "x2": focus["x2"],
                "y2": focus["y2"],
                "track_id": -1,
                "cls_name": "fish",
                "conf": 0.0,
            }, -1
        idx = self._selected_fish_index
        if 0 <= idx < len(boxes):
            return dict(boxes[idx]), idx
        if len(boxes) == 1:
            return dict(boxes[0]), 0
        return None, -1

    @Slot()
    def measureSelectedBoxLength(self):
        if self._measure.playing:
            self._set_status("Mettez en pause pour mesurer la bbox")
            return
        bbox, idx = self._measure_target_box()
        if bbox is None:
            self._set_status(
                "Selectionnez une ligne du registre, encadrez ou detectez un poisson"
            )
            return
        try:
            import fish_sparse_measure as fsm
        except ImportError:
            self._logs.append("[!] fish_sparse_measure indisponible")
            self._set_status("Module mesure sparse indisponible")
            return
        # Utiliser la calibration de l'image affichée. La recharger ici
        # rafraîchissait les images et relançait la détection automatique :
        # ses nouveaux cadres effaçaient le brouillon juste après la mesure.
        rect_l, rect_r, P1, P2 = self._measure.rectified_pair(self._measure.frameIndex)
        if rect_l is None or rect_r is None or P1 is None or P2 is None:
            self._set_status("Calibration / frames indisponibles")
            return
        result = fsm.measure_bbox_length_mm(rect_l, rect_r, bbox, P1, P2)
        if result is None:
            self._set_status("Echec mesure - baissez seuil IA ou verifiez sync")
            self._logs.append("[!] Mesure sparse echouee")
            return
        pa = result["pixel_a"]
        pb = result["pixel_b"]
        length = float(result["length_mm"])
        # Appariement incohérent ou longueur hors bornes : jamais proposée
        # comme valeur. La règle et sa phrase vivent dans `measurement_doubt`.
        refusal = auto_length_refusal(result["end_a_mm"], result["end_b_mm"], length)
        if refusal is not None:
            self._set_status(f"{refusal['text']} {refusal['gesture']}")
            self._logs.append(
                f"[!] Mesure automatique écartée ({refusal['code']}) : {decimal(length, 1)} mm, "
                f"bouts {result['end_a_mm']} et {result['end_b_mm']}")
            return
        # Le signal distance est synchrone : fixer la cible avant de l'émettre
        # permet à Data de persister ou d'attacher la mesure au bon cadre.
        if idx >= 0:
            self.setSelectedFishIndex(idx)
            if self._data is not None:
                self._data.selectBoxIndex(idx)
        try:
            self._ensure_repo_path()
            from stereo_utils import stereo_match_disparity_rect

            ma = stereo_match_disparity_rect(rect_l, rect_r, pa[0], pa[1])
            mb = stereo_match_disparity_rect(rect_l, rect_r, pb[0], pb[1])
            if ma is None or mb is None:
                self._measure.set_distance_mm(length)
                self._set_status(f"Longueur {decimal(length, 1)} mm - points droits non trouves")
                return
            ra_pt, _score_a = ma
            rb_pt, _score_b = mb
            self._measure.applySparseBBoxMeasure(
                pa[0], pa[1], pb[0], pb[1],
                ra_pt[0], ra_pt[1], rb_pt[0], rb_pt[1],
                length,
            )
        except Exception:
            self._measure.set_distance_mm(length)
        if self._data is not None and self._data.pendingStereoMeasureMm > 0:
            self._set_status(
                f"Mesure {decimal(length, 1)} mm - liée au cadre à ajouter"
            )
        else:
            self._set_status(f"Mesure {decimal(length, 1)} mm - enregistrée")

    @Slot()
    def runSparseLength(self):
        self.measureSelectedBoxLength()

    def best_bbox(self) -> dict | None:
        return self._last_boxes[0] if self._last_boxes else None
