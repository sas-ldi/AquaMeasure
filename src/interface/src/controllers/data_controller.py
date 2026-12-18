from __future__ import annotations

import os
import sys
import threading
from collections import Counter, OrderedDict
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Signal, Slot

from src.controllers.measure_controller import MeasureController
from src.controllers.measure_undo import CREATE, EVENT_ADD, EVENT_REMOVE, POINTS, SAVE, SPECIES, MeasureUndo
from src.models.gallery_list_model import GalleryListModel
from src.models.grazing_list_model import GrazingListModel
from src.models.registry_list_model import RegistryListModel
from src.util import paths
from src.util.log_model import LogModel
from src.util.wording import decimal, plural

def _icon(row) -> str:
    """Pictogramme de pastille d'une ligne d'événement ou de type."""
    from src.annodb.event_types import icon_from

    return icon_from(row)


# Deux sens qu'on ne mélange plus :
# - « non identifiable » (NA) : l'observateur a regardé et tranché, on ne
#   descendra pas plus bas à ce rang. C'est un résultat, un choix explicite.
# - « non identifié » : rien n'est encore décidé, le poisson reste à
#   identifier plus tard. C'est un rang vide, jamais NA.
NA_LABEL = "NA"
_NA_TOKENS = frozenset({
    "na", "n/a", "n.a.", "nd", "n.d.",
    "non identifiable",
    "indetermine", "indéterminé",
    "inconnu",
})
# Saisies qui disent « plus tard » : elles valent un rang vide.
_TO_IDENTIFY_TOKENS = frozenset({
    "non identifie", "non identifié",
    "a identifier", "à identifier",
})
# Libellé du bilan de comptage, le même que la frise et l'onglet Registre.
MAX_SEEN_TOGETHER_LABEL = "Max. vus ensemble"
UNIDENTIFIABLE_TEXT = "non identifiable (NA)"
# Refus de changer de prise ou de session tant qu'un poisson n'est pas
# enregistré. Le message s'efface dès que la fiche est enregistrée ou
# abandonnée (huitième retour : il restait après « Abandonner »).
UNSAVED_FISH_TEXT = (
    "Le poisson en cours n'est pas enregistré : enregistrez-le ou "
    "abandonnez-le dans sa fiche (page Mesure), puis changez de prise"
)
TO_IDENTIFY_TEXT = "non identifié"
# Le geste de la fiche qui rend un poisson enregistré « à identifier ».
RESET_IDENTIFICATION_LABEL = "Remettre à identifier"
EMPTY_IDENTIFICATION_TEXT = (
    "Aucun rang renseigné : choisissez Famille, Genre ou Espèce, NA si non "
    f"identifiable, ou « {RESET_IDENTIFICATION_LABEL} » pour l'identifier plus tard"
)
# Seuils de préremplissage de l'espèce (jeu par profil du 07/12/2026). Une
# proposition plus faible n'entre pas dans le champ : la fiche la montre comme
# une suggestion, acceptée d'un geste (Entrée dans le champ vide, ou clic).
# Sur les vidéos du client, les six propositions vues étaient toutes sous 60 %
# (30 à 56 % pour Fishial, cinq fausses dont une à 56 % ; 59 % pour la seule
# de la bibliothèque, juste) : aucun seuil sous 60 % ne sépare le vrai du faux.
# Un préremplissage faux coûte une espèce fausse enregistrée et apprise ; une
# suggestion juste coûte une touche. D'où un seuil haut, le même pour la
# bibliothèque, qui a appris des noms faux pendant le même essai : elle n'est
# pas encore assez sûre pour un seuil plus bas.
FISHIAL_PREFILL_MIN_CONF = 0.80
LIBRARY_PREFILL_MIN_CONF = 0.80
# Rang plus large que l'espèce sans que la personne l'ait choisi : refusé
# (jeu par profil : « Acantharchus, au genre seulement » après une correction).
COARSE_RANK_REFUSAL = {
    1: ("Sans espèce, ce poisson passerait au genre « {name} » seulement : choisissez "
        "l'espèce dans la liste, ou confirmez ce genre dans « Préciser famille / genre »."),
    0: ("Sans espèce, ce poisson passerait à la famille « {name} » seulement : choisissez "
        "l'espèce dans la liste, ou confirmez cette famille dans « Préciser famille / genre »."),
}
# Fiche refermée : vrai tant qu'aucun autre poisson n'est ouvert.
SELECTION_CLEARED_TEXTS = (
    "Sélection retirée - clic droit sur le poisson suivant",
    "Sélection retirée - modifications non enregistrées abandonnées",
)
# Message de la fiche quand Ctrl+Entrée est retenu par une longueur douteuse :
# la file des messages le reconnaît et le retire dès que le doute est levé.
DOUBT_SAVE_TEXTS = (
    "Longueur douteuse, rien n'est enregistré : reprenez les points, ou "
    "« Garder cette longueur quand même » dans la fiche.",
    "Longueur douteuse, rien n'est enregistré : reprenez les points, ou "
    "« Enregistrer cette longueur quand même » dans la fiche.",
)


def prefill_min_conf(source: str) -> float:
    """Confiance à partir de laquelle une proposition remplit le champ."""
    return LIBRARY_PREFILL_MIN_CONF if source == "library" else FISHIAL_PREFILL_MIN_CONF


# Sources d'une proposition de taxon faite par la machine.
PROPOSAL_FISHIAL = "fishial"
PROPOSAL_LIBRARY = "library"
PROPOSAL_DETECTOR = "detector"
# Identité posée par une personne sur la piste : elle n'a pas de confiance.
PROPOSAL_PERSON = "person"


def proposal_goes_in_field(source: str, confidence: float) -> bool:
    """LA règle, pour toute proposition de la machine (classe du détecteur,
    Fishial, bibliothèque) : elle entre dans le champ à partir de son seuil,
    sinon elle reste une suggestion à accepter d'un geste. Une identité posée
    par une personne entre toujours."""
    if source == PROPOSAL_PERSON:
        return True
    return float(confidence or 0.0) >= prefill_min_conf(source)


def _friendly_save_error(exc: Exception) -> str:
    """Message d'échec d'un enregistrement, sans terme du moteur."""
    text = str(exc)
    if "Binome invalide" in text or "Binôme invalide" in text:
        return ("Espèce inconnue : choisissez-la dans la liste, "
                "ou enregistrez sans espèce")
    return text


def _reset_identification_in_db(ann_id: str) -> bool:
    """Rend une observation « à identifier » ; vrai si une référence apprise est retirée.

    Même état qu'un poisson enregistré sans espèce : aucun taxon, statut
    `unreviewed`, aucun rang NA, plus de trace de relecture. La piste
    recalcule son espèce sans cette observation. Rien d'autre ne bouge :
    mesure, position, cadre, piste, événements, provenance du détecteur.
    """
    from datetime import datetime as _dt

    from src.annodb.connection import get_db_path, init_db, session_scope
    from src.annodb.models import STATUS_UNREVIEWED, SpatialAnnotation, TaxonReferenceEmbedding
    from src.annodb.tracks import recompute_track_taxonomy

    db_path = get_db_path()
    if not db_path.exists():
        init_db(db_path)
    with session_scope(db_path) as session:
        ann = session.get(SpatialAnnotation, ann_id)
        if ann is None:
            raise ValueError("poisson introuvable dans la base")
        refs = session.query(TaxonReferenceEmbedding).filter_by(
            spatial_annotation_id=ann_id
        ).all()
        for ref in refs:
            session.delete(ref)
        ann.taxon_node_id = None
        ann.identification_status = STATUS_UNREVIEWED
        ann.family_is_na = False
        ann.genus_is_na = False
        ann.species_is_na = False
        ann.reviewed_by = None
        ann.reviewed_at = None
        ann.updated_at = _dt.utcnow()
        session.flush()
        recompute_track_taxonomy(session, ann.track_id)
    return bool(refs)


def _is_na(text: str) -> bool:
    return (text or "").strip().casefold() in _NA_TOKENS


def _normalize_rank_text(text: str) -> str:
    """Harmonise les variantes saisies (« na », « inconnu »…) sur « NA ».

    « non identifié » ou « à identifier » tapés dans un rang le laissent
    vide : le poisson reste à identifier, il n'est pas déclaré NA.
    """
    text = (text or "").strip()
    if text.casefold() in _TO_IDENTIFY_TOKENS:
        return ""
    return NA_LABEL if _is_na(text) else text


# Rangs du plus large au plus fin - l'ordre est ce qui rend _na_conflict lisible.
_RANK_LABELS = ("Famille", "Genre", "Espèce")


def _na_conflict(na_flags: list[bool], texts: list[str]) -> str:
    """Refuse « rang parent NA » + « rang plus fin renseigné », qui est faux.

    Un binôme porte son genre et un genre porte sa famille : déclarer
    « Genre = NA » tout en retenant « Trachinotus goodei » revient à dire
    deux choses contradictoires. Sans ce garde-fou, `ensure_taxon_from_ui`
    redéduit silencieusement le genre depuis le binôme, et la base se
    retrouve avec un `genus_id` réel ET `genus_is_na = True` - un NA que
    l'interface n'affiche jamais et qu'aucun export ne peut interpréter.

    Laisser un rang VIDE reste permis : c'est « la base le déduira », alors
    que NA est une affirmation d'annotateur.
    """
    for parent in range(len(texts) - 1):
        if not na_flags[parent]:
            continue
        for child in range(parent + 1, len(texts)):
            if not texts[child]:
                continue
            wide = _RANK_LABELS[parent]
            fine = _RANK_LABELS[child].lower()
            return (
                f"{wide} « NA » est incompatible avec {fine} "
                f"« {texts[child]} » : le taxon impose son rang parent. "
                f"Mettez {fine} à NA, ou laissez {wide.lower()} vide "
                f"pour que la base le déduise."
            )
    return ""


# Referentiels d'index de frame - voir annotations/src/annodb/frame_ref.py.
# Toutes les ecritures de ce controleur sont desormais en index ABSOLU du
# fichier video source, comme les echantillons de piste.
FRAME_REF_ABSOLUTE = "absolute"

# Comptage d'une image : l'écriture en base ne retient jamais l'interface
# plus longtemps que cela (la base peut être tenue 30 s par un autre
# programme : seconde fenêtre, sauvegarde, antivirus, synchronisation).
# Base libre, l'écriture et la relecture d'une image prennent 3 à 20 ms
# (mesuré le 29/11/2026) : 100 ms laissent de la marge et gardent la
# première image d'une base qui se bloque sous les 200 ms de gel (200 ms
# d'attente, plus le reste du geste, les dépassaient).
DB_UI_WAIT_S = 0.1
# Référentiel taxonomique : l'entrée dans Mesure ne l'attend pas du tout. Il
# arrive quand il est prêt (index de la base ~150 ms, synchronisation Fishial
# 1 à 8 s mesurées le 29/11/2026), les listes d'espèces se remplissent alors.
# L'ancienne attente bornée de 100 ms ne servait jamais à la première entrée
# (l'index n'est pas prêt en 100 ms) et figeait l'interface 0,13 à 0,35 s sur
# un PC chargé, le réveil du fil de l'interface arrivant en retard (mesuré le
# 30/11/2026 : `test_gels_mesure`, entrée dans Mesure figée 0,30 à 0,49 s).
# Enregistrer ou ajouter un poisson a besoin du référentiel : ce geste attend
# la lecture en cours (bornée), comme il l'attendait avant.
TAXONOMY_SAVE_WAIT_S = 30.0
DB_BUSY_RETRY_S = 1.0
# Lot S3 : échec d'écriture des champs de session autre qu'un refus de règle.
SESSION_FIELDS_REFUSED_TEXT = "Enregistrement refusé."
DB_BUSY_TEXT = "Base occupée par un autre programme : comptage en attente, l'enregistrement sera réessayé"
DB_FREE_TEXT = "Base de nouveau disponible : comptage enregistré"
DB_FAIL_TEXT = "Comptage de l'image {frame} non enregistré : {error}"


def _default_min_refs() -> int:
    """Seuil par défaut de la bibliothèque Fishial (réglages de annotations)."""
    from src.annodb.app_settings import DEFAULT_FISHIAL_MIN_REFS

    return int(DEFAULT_FISHIAL_MIN_REFS)



def _is_db_busy(exc: Exception) -> bool:
    text = str(exc).lower()
    return "locked" in text or "busy" in text


# ── Fils de travail du contrôleur ──────────────────────────────────────────
# Chaque fil lancé ici rend la base en partant : sa connexion SQLite revient
# au pool, qui garde le fichier ouvert (sous Windows, impossible ensuite de
# le déplacer ou de l'effacer : WinError 32 relevé par l'équipe sessions sur
# `test_measure_to_coco_journey`). On ferme donc les connexions libres du
# moteur courant à la fin de chaque fil, et la fermeture de l'application
# (ou un test) attend les fils encore en vol, pour une durée bornée.
_WORKERS: list[threading.Thread] = []
_WORKERS_LOCK = threading.Lock()
WORKER_JOIN_TIMEOUT_S = 5.0
# Total du registre illisible (base occupée au démarrage) : une seconde lecture.
REGISTRY_TOTAL_RETRY_MS = 1000


def _release_db_connections(seen_pool=None) -> None:
    """Ferme les connexions au repos du pool en place (celle du fil comprise).

    Le pool est vidé, jamais remplacé. `engine.dispose()` en créait un neuf :
    une connexion tenue au même moment par un autre fil revenait ensuite dans
    l'ancien pool, que plus rien ne vidait, et y restait ouverte dans un cycle
    d'objets jusqu'au passage du ramasse-miettes (WinError 32 sur
    `test_measure_to_coco_journey`, cause retrouvée le 29/11/2026). Le
    `gc.collect()` posé contre ce symptôme tenait le fil de l'interface 45 à
    50 ms à chaque fin de fil, sept fois par changement de prise.

    Si un autre fil tient encore une connexion, on ne touche à rien : le
    dernier fil qui finit, ou `wait_for_workers`, videra le pool.

    `seen_pool` : le pool en place quand le fil a commencé sa lecture. Si
    quelqu'un a jeté le moteur entre-temps (fermeture, changement de base,
    test qui efface sa base), la connexion du fil est revenue à cet ancien
    pool : on le vide aussi.
    """
    try:
        from src.annodb import connection

        engine = connection._engine
        if seen_pool is not None and (engine is None or engine.pool is not seen_pool):
            seen_pool.dispose()
        if engine is None:
            return
        pool = engine.pool
        checked_out = getattr(pool, "checkedout", None)
        if callable(checked_out) and checked_out() > 0:
            return
        pool.dispose()
    except Exception:  # noqa: BLE001 - un nettoyage ne doit jamais lever
        pass


def _current_pool():
    """Pool du moteur en place, ou None (aucun moteur encore créé)."""
    try:
        from src.annodb import connection

        engine = connection._engine
        return engine.pool if engine is not None else None
    except Exception:  # noqa: BLE001 - simple relevé
        return None


def _start_worker(target) -> threading.Thread:
    """Lance `target` dans un fil suivi, qui rend la base en sortant.

    Le fil retient le pool en place à son départ : si le moteur est jeté
    pendant sa lecture (fermeture, relance, changement ou déplacement de la
    base), sa connexion revient dans ce pool abandonné, que plus rien ne
    vidait, et y gardait le fichier ouvert jusqu'au ramasse-miettes
    (WinError 32 au nettoyage de `test_session_workbench`, 30/11/2026 :
    fil du bilan de session lancé après `stop_workers`, moteur jeté avant
    sa fin). En sortant, il vide donc aussi ce pool-là.
    """
    def run():
        seen_pool = _current_pool()
        try:
            target()
        finally:
            _release_db_connections(seen_pool)

    thread = threading.Thread(target=run, daemon=True)
    with _WORKERS_LOCK:
        _WORKERS[:] = [t for t in _WORKERS if getattr(t, "is_alive", lambda: False)()]
        _WORKERS.append(thread)
    thread.start()
    return thread


def wait_for_workers(timeout: float = WORKER_JOIN_TIMEOUT_S) -> bool:
    """Attend (au plus `timeout` s en tout) les fils encore en vol.

    Vrai si tous sont finis. Appelé à la fermeture de l'application et par
    les tests avant d'effacer leur base.
    """
    import time

    deadline = time.monotonic() + max(0.0, float(timeout))
    with _WORKERS_LOCK:
        pending = list(_WORKERS)
    for thread in pending:
        join = getattr(thread, "join", None)
        if callable(join):
            join(max(0.0, deadline - time.monotonic()))
    with _WORKERS_LOCK:
        _WORKERS[:] = [t for t in _WORKERS if getattr(t, "is_alive", lambda: False)()]
        done = not _WORKERS
    _release_db_connections()
    return done


# Fermeture demandée : les longs travaux de fond s'arrêtent au prochain pas.
# La synchronisation du référentiel Fishial écrit plusieurs milliers
# d'espèces sur une base neuve (des dizaines de secondes sous charge) : sans
# arrêt, elle tenait encore la base après la fermeture (WinError 32 au
# nettoyage de quatre suites de tests, 30/11/2026), et pouvait être copiée
# en pleine écriture par « déplacer les données ».
_STOP_WORKERS = threading.Event()


def stop_workers(timeout: float = WORKER_JOIN_TIMEOUT_S) -> bool:
    """Arrête puis attend les fils de la base, et rend ses connexions.

    Fermeture de l'application, relance, déplacement des données. Vrai si
    tous sont finis. Les fils lancés ensuite repartent normalement.
    """
    _STOP_WORKERS.set()
    try:
        return wait_for_workers(timeout)
    finally:
        _STOP_WORKERS.clear()


FRAME_REF_TIMELINE_LEGACY = "timeline_legacy"


class DataController(QObject):
    subTabChanged = Signal()
    sessionSiteChanged = Signal()
    sessionTitleChanged = Signal()
    sessionNotesChanged = Signal()
    sessionDateChanged = Signal()
    mediaIdChanged = Signal()
    statusTextChanged = Signal()
    selectedTrackLabelChanged = Signal()
    selectedBoxIndexChanged = Signal()
    selectedAnnIdChanged = Signal()
    # Pile « Annuler / Rétablir » de Mesure (lot Y1). Les points A et B
    # vivent dans la page : elle répond à ces deux demandes.
    measureUndoChanged = Signal()
    pointUndoRequested = Signal()
    pointRedoRequested = Signal()
    selectedObservationChanged = Signal()
    # L'identification du poisson ouvert (posée, NA ou à faire) a changé.
    selectedIdentificationChanged = Signal()
    editFamilyChanged = Signal()
    editGenusChanged = Signal()
    editSpeciesChanged = Signal()
    editMeasurementMmChanged = Signal()
    registryRowDirtyChanged = Signal()
    draftChanged = Signal()
    dbAvailableChanged = Signal()
    busyChanged = Signal()
    videoPathChanged = Signal()
    # Une observation de poisson vient d'être ajoutée à la base (charge utile
    # de `_db_add_observation` : `out`, `manual`, `identification`…). Émis
    # par le fil de travail, donc reçu en file d'attente côté interface,
    # après la mise à jour du registre faite ici.
    observationAdded = Signal(dict)
    # Ancien nom, gardé : le même signal.
    _observationAdded = observationAdded
    # « Enregistrer le poisson » a abouti : identifiant de l'observation et
    # phrase de réussite à montrer (« Poisson enregistré : … »).
    fishSaved = Signal(str, str)
    # Comptage d'une image écrit et relu hors du fil de l'interface.
    _frameAbundanceDone = Signal(dict)
    # Référentiel taxonomique et bilan de session lus hors du fil de l'interface.
    # `object` : la demande elle-même revient (son identité dit si elle est
    # encore la bonne), pas une copie convertie.
    _taxonomyLoaded = Signal(object)
    _sessionStatsRead = Signal(object)
    # La base est tenue par un autre programme (vrai), puis libérée (faux).
    databaseBusyChanged = Signal(bool)
    # La fiche vient d'être refermée (`clearSelection`) : les vues lâchent
    # leur cadre choisi et toute modification de cadre en cours.
    selectionCleared = Signal()
    # La fiche ouverte porte un travail non enregistré et un geste voulait la
    # quitter : elle demande « Enregistrer / Abandonner / Annuler ».
    leaveAskChanged = Signal()
    _observationFailed = Signal(str)
    sessionFieldsSaved = Signal()
    _measurementPersisted = Signal(dict)
    _measurementPersistFailed = Signal(dict)
    _fishialPreviewReady = Signal(dict)
    _fishialPromotionReady = Signal(dict)
    _fishialProjectPromotionReady = Signal(dict)
    _fishialProjectProgress = Signal(dict)
    _draftFishialReady = Signal(dict)
    _learnedReady = Signal(dict)
    _learningSummaryReady = Signal(dict)
    learningChanged = Signal()
    taxonTouchedChanged = Signal()
    grazingOverlayChanged = Signal()
    galleryChanged = Signal()
    frameAiCountChanged = Signal()
    frameManualCountChanged = Signal()
    frameCountValidatedChanged = Signal()
    frameCountCurrentChanged = Signal()
    pendingStereoMeasureMmChanged = Signal()
    sessionStatsSummaryChanged = Signal()
    sessionMaxVisibleFishChanged = Signal()
    sessionRegistryStatsChanged = Signal()
    registryTotalCountChanged = Signal()
    # Longueur douteuse sur la fiche (à confirmer) ou déjà enregistrée avec
    # son doute (ligne choisie).
    measureDoubtChanged = Signal()
    registryChanged = Signal()
    familyOptionsChanged = Signal()
    genusOptionsChanged = Signal()
    speciesOptionsChanged = Signal()
    taxonomyReadyChanged = Signal()
    fishialMinRefsChanged = Signal()
    fishialSessionChanged = Signal()
    fishialProjectChanged = Signal()
    currentFrameIndexChanged = Signal()
    eventTypesChanged = Signal()
    eventTypeIndexChanged = Signal()
    behaviorTypesChanged = Signal()
    behaviorFlagChanged = Signal()
    # Evenements portes par la ligne selectionnee : flags ponctuels de
    # l'observation ET intervalles de sa piste. Deux sources, donc un signal
    # distinct de `behaviorFlagChanged`, qui ne connait que les flags.
    selectedEventsChanged = Signal()
    # Événements du poisson ouvert (lot E1) : liste datée, compte, durée en
    # cours. `fishEventsWritten` prévient les autres vues (marqueurs de piste).
    fishEventsChanged = Signal()
    fishEventsWritten = Signal()
    typesCatalogChanged = Signal()
    sessionIdChanged = Signal()

    def __init__(self, measure: MeasureController, fish: QObject | None = None, parent=None):
        super().__init__(parent)
        self._measure = measure
        self._fish = fish
        self._logs = LogModel(self)
        self._registry = RegistryListModel(self)
        self._grazing = GrazingListModel(self)
        self._gallery = GalleryListModel(self)
        self._site = ""
        # Phrase du dernier refus de `saveSessionFields` (vide : enregistré).
        self.sessionFieldsRefusal = ""
        self._title = ""
        self._notes = ""
        self._date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._media_id = ""
        self._status = ""
        self._selected_track = ""
        self._selected_box_index = -1
        self._selected_ann_id = ""
        self._selected_row_data: dict = {}
        self._selected_frame_index = -1
        self._selected_label = ""
        self._selected_registry_row = -1
        self._edit_family = ""
        self._edit_genus = ""
        self._edit_species = ""
        self._edit_measurement_mm = 0.0
        self._saved_family = ""
        self._saved_genus = ""
        self._saved_species = ""
        self._saved_measurement_mm = 0.0
        self._row_dirty = False
        # Brouillon de poisson : un cadre choisi, sa taxonomie proposee et sa
        # longueur, AVANT toute ecriture. Le client decrivait le workflow comme
        # « a l'envers » parce qu'il fallait creer la ligne pour voir la
        # proposition du modele ; ici rien n'est ecrit tant que
        # « Enregistrer le poisson » n'a pas ete clique.
        self._draft_active = False
        self._draft_target: dict = {}
        self._draft_taxon_origin = ""
        # Fishial à la sélection (lot H2) : génération, état, proposition.
        self._draft_fishial_generation = 0
        self._draft_fishial_state = "idle"
        self._draft_fishial: dict = {}
        self._draft_prefill: tuple[str, str, str] = ("", "", "")
        # Rangs (famille, genre, espèce) que la PERSONNE a tapés ou choisis
        # depuis l'ouverture de la fiche. Seuls ceux-là filtrent les listes et
        # peuvent fixer un rang plus large que l'espèce ; ce que la machine ou
        # la base a mis dans les champs n'est qu'un point de départ.
        self._taxon_touched = [False, False, False]
        # Proposition de la détection restée sous son seuil (suggestion).
        self._draft_seed_suggestion: dict = {}
        # Fiche neuve en cours d'écriture (sa cible figée au geste), ou None.
        self._saving_draft_target: dict | None = None
        self._draft_fishial_warned = False
        # Classifieur injectable (tests) : None = bibliothèque puis Fishial.
        self._species_classifier = None
        # Apprentissage (lot H3) : injectable aussi, bibliothèque et session.
        self._learner = None
        self._library: dict = {}
        self._session_learning: dict = {}
        self._busy = False
        self._taxon_index: dict | None = None
        # Le référentiel chargé est à relire (un enregistrement a pu créer
        # un taxon, la galerie Fishial a changé).
        self._taxonomy_stale = False
        self._family_options: list[str] = []
        self._genus_options: list[str] = []
        self._species_options: list[str] = []
        self._ensure_repo()
        self._ensure_fv()
        self._db_ok = self._check_db()
        self._sub_tab = 0
        self._frame_ai_count = 0
        self._frame_manual_count = 0
        self._frame_count_validated = False
        self._frame_count_current = False
        self._pending_stereo_mm = 0.0
        self._pending_stereo_target: dict | None = None
        # Contrôle de la longueur en attente (`MeasureController.measure_check`)
        # et sa confirmation par la personne : jamais de doute enregistré en
        # silence, jamais de doute oublié en route.
        self._pending_measure_check: dict = {}
        self._measure_doubt_confirmed = False
        # Points A et B de la longueur en attente
        # (`MeasureController.measure_points`) : ils partent avec elle.
        self._pending_measure_points: dict = {}
        # Trace du doute de la ligne choisie, telle qu'enregistrée.
        self._selected_measure_check: dict = {}
        # Doute de la longueur enregistrée de cette ligne, relu à l'affichage
        # (`measure_service.stored_measurement_doubt`) : une longueur d'avant
        # les contrôles se voit aussi douteuse.
        self._selected_measure_doubt: dict = {}
        self._measurement_generation = 0
        self._measurement_in_flight_generation = 0
        self._measurement_lock = threading.Lock()
        self._measurement_queues: dict[str, dict] = {}
        self._measurement_latest_seq: dict[str, int] = {}
        self._measurement_pending_ann_ids: set[str] = set()
        self._session_max_fish: int | None = None
        self._session_stats_summary = ""
        self._session_grazing_count = 0
        self._session_has_tracking = False
        self._session_flag_count = 0
        self._session_flagged_count = 0
        self._session_flag_summary = ""
        self._session_tracked_count = 0
        self._session_event_summary = ""
        self._registry_total = 0
        # Bilan des événements par la fonction de comptage unique
        # (`fish_events.count_events`) : durées et instants de la session.
        self._session_interval_count = 0
        self._session_instant_count = 0
        self._session_event_total = 0
        self._session_events_line = ""
        # Un poisson à la fois (voir « Un poisson à la fois ») : à qui sont
        # les points posés, le cadre de la fiche a-t-il été corrigé, et la
        # question posée quand un geste voulait quitter une fiche non
        # enregistrée.
        self._points_owner = ""
        self._draft_box_edited = False
        self._leave_ask: dict = {}
        self._just_saved_ann_id = ""
        self._fishial_min_refs = _default_min_refs()
        self._fishial_session_state = "idle"
        self._fishial_preview_state = "idle"
        self._fishial_session_result: dict = {}
        self._fishial_generation = 0
        self._fishial_project_state = "idle"
        self._fishial_project_result: dict = {}
        self._fishial_project_generation = 0
        self._current_frame_index = 0
        # False = pas encore calcule ; None = offset indeterminable.
        self._frame_offset_cached: int | None | bool = False
        self._session_id = ""
        self._event_types: list[dict] = []
        self._all_event_types: list[dict] = []
        self._event_type_index = 0
        # Marqueurs ponctuels (bouchees) de la video courante, tous types et
        # toutes pistes confondus. Le bandeau les comptait deja via `Pecks`,
        # mais les pastilles de la fiche ne les voyaient pas : l'utilisateur
        # lisait « 3 bouchee(s) » en haut et « Aucun comportement marque » plus
        # bas. On les relit ici, a la source, plutot que de faire dependre la
        # fiche de la piste que `Pecks` a sous la main a cet instant.
        self._behavior_points: list[dict] = []
        self._fish_event_overview: dict = {"events": [], "tally": [], "total": 0}
        self._fish_events_reload_pending = False
        # Dernier événement retiré de la liste datée : de quoi l'annuler.
        self._last_removed_event: dict | None = None
        # Tous les gestes de Mesure, dans l'ordre : Ctrl+Z, Ctrl+Y.
        self._undo = MeasureUndo(self)
        self._point_undo_done = False
        self._events_seen: tuple[str, frozenset] | None = None
        self._taxon_search_cache: tuple = (None, [])
        # Le suivi ouvert se lit dans `FishController` ; ses anciens noms
        # d'ici (durationPending…) suivent son signal.
        follow_changed = getattr(fish, "grazingWorkflowChanged", None)
        if follow_changed is not None:
            follow_changed.connect(self.fishEventsChanged)
        self.selectedAnnIdChanged.connect(self._reload_fish_events)
        self.selectedAnnIdChanged.connect(self._undo.trim)
        self.draftChanged.connect(self._undo.trim)
        # « Annuler » vaut aussi pour une fiche « Modifié ».
        self.registryRowDirtyChanged.connect(self.measureUndoChanged)
        self.selectedEventsChanged.connect(self._on_selected_events_changed)
        measure.playingChanged.connect(self.fishEventsChanged)
        # Lecture simple : tout le travail par frame est reporte a la pause.
        self._frame_refresh_pending = False
        self._abundance_after_follow = False
        following_changed = getattr(fish, "followingChanged", None)
        if following_changed is not None:
            following_changed.connect(self._on_following_changed)
        measure.leftVideoChanged.connect(self._on_video_changed)
        measure.frameIndexChanged.connect(self._emit_grazing_overlay)
        measure.frameIndexChanged.connect(self._on_measure_frame_changed)
        measure.playingChanged.connect(self._on_measure_playing_changed)
        points_changed = getattr(measure, "pointsChanged", None)
        if points_changed is not None:
            points_changed.connect(self._on_measure_points_changed)
        set_guard = getattr(measure, "set_leave_guard", None)
        if callable(set_guard):
            set_guard(self._guard_measure_move)
        self._observationAdded.connect(self._finish_observation_added)
        self._frameAbundanceDone.connect(self._finish_frame_abundance)
        self._abundance_lock = threading.Lock()
        self._abundance_running = False
        # Écritures de comptage en attente, une par image : passer N, N+1,
        # N+2 base occupée ne perd plus N+1 (une seule place avant la
        # relecture du lot M). La même image redemandée remplace sa demande.
        self._abundance_queue: OrderedDict = OrderedDict()
        self._db_busy = False
        # Référentiel taxonomique lu hors du fil de l'interface (lecture en
        # cours, ou None).
        self._taxonomyLoaded.connect(self._finish_taxonomy)
        self._taxonomy_job: dict | None = None
        self._taxonomy_interrupted = False
        self._taxonomy_thread: threading.Thread | None = None
        self._stats_thread: threading.Thread | None = None
        # Bilan de session relu en rafale (chaque image, chaque changement de
        # prise) : un seul fil, la dernière demande gagne, et une relecture
        # synchrone plus récente l'emporte sur un résultat en vol.
        self._sessionStatsRead.connect(self._finish_session_stats)
        self._stats_lock = threading.Lock()
        self._stats_running = False
        self._stats_wanted: tuple[str, int, str] | None = None
        self._stats_generation = 0
        self._observationFailed.connect(self._finish_observation_failed)
        self._measurementPersisted.connect(self._finish_measurement_persisted)
        self._measurementPersistFailed.connect(self._finish_measurement_failed)
        self._fishialPreviewReady.connect(self._finish_fishial_preview)
        self._fishialPromotionReady.connect(self._finish_fishial_promotion)
        self._fishialProjectPromotionReady.connect(
            self._finish_fishial_project_promotion
        )
        self._fishialProjectProgress.connect(self._update_fishial_project_progress)
        self._draftFishialReady.connect(self._finish_draft_fishial)
        self._learnedReady.connect(self._finish_learning)
        self._learningSummaryReady.connect(self._apply_learning_summary)
        self.draftChanged.connect(self.selectedIdentificationChanged)
        # Toute sélection repose `_selected_row_data` puis émet
        # `behaviorFlagChanged` : le geste « Remettre à identifier » suit.
        self.behaviorFlagChanged.connect(self.selectedIdentificationChanged)
        self.selectedAnnIdChanged.connect(self.selectedIdentificationChanged)
        self.sessionIdChanged.connect(self.refreshLearning)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

    @Slot()
    def shutdown(self):
        """Fermeture : arrête les longs travaux, attend (borné) les fils
        encore en vol, et rend la base."""
        stop_workers()

    def _repo(self) -> Path:
        return paths.app_root()

    def _ensure_fv(self):
        fv = self._repo() / "annotations"
        fv_src = fv / "src"
        for p in (fv_src, fv):
            # Déjà sur le chemin : pas de `stat` (4 à 7 ms sur un dossier
            # synchronisé, 30 appels par changement de prise).
            if str(p) not in sys.path and p.is_dir():
                sys.path.insert(0, str(p))

    def _ensure_repo(self):
        root = self._repo()
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))

    def _check_db(self) -> bool:
        try:
            self._ensure_fv()
            import fish_annotate as fa

            if fa.is_available():
                return True
            # Premier démarrage : utiliser exactement le même chemin que les
            # lectures suivantes (préférence de stockage ou FISH_VISION_DB).
            # Le repli historique créait une seconde base près de l'exe.
            from src.annodb.connection import ensure_schema

            return ensure_schema().is_file()
        except ImportError as exc:
            self._logs.append(f"[!] DB annotations : import impossible ({exc})")
            return False
        except Exception as exc:
            self._logs.append(f"[!] DB annotations : {exc}")
            return False

    @staticmethod
    def _node_label(node: dict) -> str:
        vern = (node.get("common_name") or node.get("vernacular_name") or "").strip()
        sci = (node.get("scientific_name") or "").strip()
        if vern and sci:
            return f"{vern} ({sci})"
        return sci or vern or str(node.get("id", ""))

    @staticmethod
    def _taxon_order_key(node: dict, label: str) -> tuple:
        """Ordre des propositions : Madagascar d'abord, noms français en tête.

        0 : espèce de la liste de Madagascar portant un nom français ; 1 : le
        reste de cette liste (nom anglais seul, genre, famille) ; 2 : taxon
        hors Madagascar (étiquettes Fishial), toujours trouvable par son nom.
        Dans chaque groupe, l'ordre alphabétique du libellé, sans les accents.
        Un nom commun corrigé dans la base du poste compte comme français.
        """
        import unicodedata

        from src.annodb.seed_madagascar import madagascar_reference_names

        known = madagascar_reference_names().get((node.get("scientific_name") or "").strip().casefold())
        common = (node.get("common_name") or node.get("vernacular_name") or "").strip()
        if known is None:
            group = 2
        elif common and (known["language"] == "fr" or common != known["common_name"]):
            group = 0
        else:
            group = 1
        plain = unicodedata.normalize("NFD", label)
        return group, "".join(c for c in plain if not unicodedata.combining(c)).casefold()

    def _filter_node_labels(self, nodes: list[dict], filter_text: str) -> list[str]:
        ft = filter_text.strip().lower()
        labels = [self._node_label(node) for node in nodes]
        if not ft:
            return sorted(labels, key=str.lower)
        scored: list[tuple[int, str]] = []
        for node in nodes:
            label = self._node_label(node)
            vern = (node.get("common_name") or node.get("vernacular_name") or "").strip().lower()
            sci = (node.get("scientific_name") or "").strip().lower()
            rank: int | None = None
            if vern.startswith(ft):
                rank = 0
            elif sci.startswith(ft):
                rank = 0
            elif ft in vern:
                rank = 1
            if rank is None:
                continue
            scored.append((rank, label))
        scored.sort(key=lambda row: (row[0], row[1].lower()))
        return [label for _, label in scored]

    def _snapshot_row_state(self):
        self._saved_family = self._edit_family
        self._saved_genus = self._edit_genus
        self._saved_species = self._edit_species
        self._saved_measurement_mm = self._edit_measurement_mm
        self._recompute_row_dirty()

    def _recompute_row_dirty(self):
        measurement_in_flight = self._selected_ann_id in self._measurement_pending_ann_ids
        dirty = bool(
            self._selected_ann_id
            and (
                measurement_in_flight
                or self._edit_family != self._saved_family
                or self._edit_genus != self._saved_genus
                or self._edit_species != self._saved_species
                or abs(self._edit_measurement_mm - self._saved_measurement_mm) > 0.05
            )
        )
        if self._row_dirty != dirty:
            self._row_dirty = dirty
            self.registryRowDirtyChanged.emit()

    def _family_id_for_text(self, text: str) -> str | None:
        if not self._taxon_index or not text.strip() or _is_na(text):
            return None
        import fish_annotate as fa

        parsed = fa.parse_taxon_label(text)
        # Index déjà chargé : `fa.find_taxon_id` relisait tout le référentiel
        # (90 ms, quatre fois par enregistrement, profil du 07/12/2026).
        tid = self._indexed_taxon_id(parsed, "family")
        if tid:
            return tid
        ft = text.strip().lower()
        for node in self._taxon_index.get("families", []):
            if self._node_label(node).lower() == ft:
                return node["id"]
            if (node.get("scientific_name") or "").lower() == ft:
                return node["id"]
            vern = (node.get("common_name") or node.get("vernacular_name") or "").strip().lower()
            if vern and vern == ft:
                return node["id"]
        return None

    def _genus_nodes_for_family(self, family_id: str | None) -> list[dict]:
        if not self._taxon_index:
            return []
        if family_id:
            return [
                n for n in self._taxon_index["children"].get(family_id, [])
                if n.get("rank") == "genus"
            ]
        return [n for n in self._taxon_index["nodes"].values() if n.get("rank") == "genus"]

    def _species_nodes_for(self, family_id: str | None, genus_id: str | None) -> list[dict]:
        if not self._taxon_index:
            return []
        if genus_id:
            return [
                n for n in self._taxon_index["children"].get(genus_id, [])
                if n.get("rank") == "species"
            ]
        if family_id:
            out: list[dict] = []
            for gen in self._genus_nodes_for_family(family_id):
                out.extend(self._species_nodes_for(family_id, gen["id"]))
            return out
        return [n for n in self._taxon_index["nodes"].values() if n.get("rank") == "species"]

    def _rebuild_taxon_option_lists(self):
        # NA en tete de chaque liste : le rang non identifie doit se choisir
        # aussi vite qu'un taxon, sans avoir a le taper.
        families = (self._taxon_index or {}).get("families", [])
        self._family_options = [NA_LABEL] + sorted(
            (self._node_label(n) for n in families),
            key=str.lower,
        )
        # Seuls une famille ou un genre CHOISIS par la personne dans cette
        # fiche restreignent les listes. Ceux que la machine a proposés
        # (recette du 30/11 : « chromis » ne donnait plus rien sous un genre
        # « Echeneis ») ou que la base a relus d'un poisson enregistré (jeu
        # par profil du 07/12 : corriger « Acantharchus pomotis » en
        # « chromis » ne proposait plus que NA) ne filtrent rien.
        family_id = self._family_id_for_text(self._edit_family) if self._taxon_touched[0] else None
        self._genus_options = [NA_LABEL] + sorted(
            (self._node_label(n) for n in self._genus_nodes_for_family(family_id)),
            key=str.lower,
        )
        genus_id = None
        if (self._edit_genus.strip() and not _is_na(self._edit_genus) and self._taxon_index
                and self._taxon_touched[1]):
            import fish_annotate as fa

            # Index déjà chargé : `fa.find_taxon_id` le reconstruirait en
            # entier à chaque frappe dans le champ genre.
            genus_id = self._indexed_taxon_id(
                fa.parse_taxon_label(self._edit_genus), "genus",
            )
        self._species_options = [NA_LABEL] + sorted(
            (
                self._node_label(n)
                for n in self._species_nodes_for(family_id, genus_id)
            ),
            key=str.lower,
        )
        self.familyOptionsChanged.emit()
        self.genusOptionsChanged.emit()
        self.speciesOptionsChanged.emit()

    @Slot()
    def ensureTaxonomy(self):
        if not self._db_ok:
            return
        # Le référentiel se lit une fois : le relire à chaque entrée dans
        # Mesure et à chaque enregistrement gelait la fenêtre plusieurs
        # secondes sur la base Fishial (chasse aux pannes du 27/11/2026).
        if self._taxon_index and not self._taxonomy_stale and not self._taxonomy_interrupted:
            return
        if self._taxonomy_job is not None:
            # Lecture déjà en cours : une relecture demandée entre-temps
            # (`_taxonomy_stale`) repartira à son arrivée.
            return
        # L'index et la synchronisation Fishial se lisent hors du fil de
        # l'interface (1 à 8 s à la première entrée dans Mesure, mesuré le
        # 29/11/2026). L'index de la base arrive d'abord (les listes se
        # remplissent en ~150 ms), la synchronisation ensuite, et l'index
        # n'est relu que si elle a ajouté des taxons. Rien n'est attendu
        # ici : `_finish_taxonomy` pose chaque étape à son arrivée ; un geste
        # qui en a besoin tout de suite passe par `_ensure_taxonomy_now`.
        self._ensure_repo()
        self._ensure_fv()
        self._taxonomy_stale = False
        self._taxonomy_interrupted = False
        job = {"done": threading.Event(), "index": None, "shown": None, "error": ""}
        self._taxonomy_job = job

        def emit() -> None:
            try:
                self._taxonomyLoaded.emit(job)
            except RuntimeError:
                pass  # contrôleur détruit entre-temps

        def work():
            try:
                import fish_annotate as fa

                job["index"] = fa.build_taxon_index()
                emit()
                added = fa.ensure_fishial_taxonomy_if_needed(should_stop=_STOP_WORKERS.is_set)
                if _STOP_WORKERS.is_set():
                    # Interrompue à la fermeture : elle reprendra à la
                    # prochaine entrée dans Mesure, pas tout de suite.
                    self._taxonomy_interrupted = True
                elif isinstance(added, int) and added > 0:
                    job["index"] = fa.build_taxon_index()
            except Exception as exc:  # noqa: BLE001 - rendu à l'interface
                job["error"] = str(exc)
            job["done"].set()
            emit()

        self._taxonomy_thread = _start_worker(work)

    @Slot(object)
    def _finish_taxonomy(self, job: dict) -> None:
        """Référentiel lu (fil de l'interface) : listes d'espèces, puis relecture due.

        Appelé à chaque étape d'une lecture (index de la base, puis fin) ;
        un index déjà posé ne l'est pas deux fois, une lecture remplacée
        n'est jamais posée.
        """
        if job is not self._taxonomy_job:
            return
        index = job.get("index")
        if index is not None and index is not job.get("shown"):
            job["shown"] = index
            self._taxon_index = index
            self._rebuild_taxon_option_lists()
            self.taxonomyReadyChanged.emit()
        if not job["done"].is_set():
            return
        self._taxonomy_job = None
        if job.get("error"):
            self._logs.append(f"[!] Taxonomie : {job['error']}")
        if self._taxonomy_stale:
            self.ensureTaxonomy()

    def _ensure_taxonomy_now(self) -> None:
        """Référentiel requis tout de suite (enregistrement, ajout) : lecture attendue.

        Un enregistrement résout et vérifie ses rangs avec le référentiel :
        dans ce geste, on attend la lecture en cours, comme avant, plutôt
        que de valider contre une liste vide. Rien en cours, rien à relire :
        aucune attente. Seule l'entrée dans Mesure (`ensureTaxonomy`) ne
        l'attend pas.
        """
        import time

        self.ensureTaxonomy()
        deadline = time.monotonic() + TAXONOMY_SAVE_WAIT_S
        while self._taxonomy_job is not None:
            job = self._taxonomy_job
            finished = job["done"].wait(max(0.0, deadline - time.monotonic()))
            self._finish_taxonomy(job)
            if not finished:
                return  # au moins l'index de la base, s'il est déjà lu

    def waitTaxonomy(self, timeout: float = 10.0) -> bool:  # noqa: N802
        """Attend la fin d'une lecture du référentiel (tests et captures)."""
        import time

        end = time.perf_counter() + timeout
        while self._taxonomy_job is not None and time.perf_counter() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        return self._taxonomy_job is None

    @Property(str, constant=True)
    def naLabel(self):
        """Libelle du rang non identifie - epingle en tete des listes."""
        return NA_LABEL

    @Property(list, notify=familyOptionsChanged)
    def familyOptions(self):
        return self._family_options

    @Property(list, notify=genusOptionsChanged)
    def genusOptions(self):
        return self._genus_options

    @Property(list, notify=speciesOptionsChanged)
    def speciesOptions(self):
        return self._species_options

    @Property(list, notify=taxonomyReadyChanged)
    def taxonSearchOptions(self):
        """Une seule liste pour la recherche, sur les trois rangs.

        Chaque ligne : `label` (le texte à passer à `chooseTaxonRank`), `rank`
        (0 famille, 1 genre, 2 espèce), `rankLabel` et `path`, la taxonomie
        remplie d'elle-même (« Famille › Genre espèce »). Jamais restreinte
        par un rang déjà saisi. Refaite seulement quand le référentiel change.
        """
        index = self._taxon_index or {}
        if self._taxon_search_cache[0] is not index:
            nodes = index.get("nodes", {})
            ranks = {"family": (0, "Famille"), "genus": (1, "Genre"), "species": (2, "Espèce")}
            rows = []
            for node in nodes.values():
                if node.get("rank") not in ranks:
                    continue
                lineage, current = {}, node
                while current is not None and current.get("rank") not in lineage:
                    lineage[current.get("rank")] = (current.get("scientific_name") or "").strip()
                    current = nodes.get(current.get("parent_id"))
                rank, rank_label = ranks[node["rank"]]
                family = lineage.get("family", "")
                finest = lineage.get("species") or lineage.get("genus") or ""
                label = self._node_label(node)
                rows.append({"label": label, "rank": rank, "rankLabel": rank_label,
                             "path": " › ".join(part for part in (family, finest) if part),
                             "_order": self._taxon_order_key(node, label)})
            rows.sort(key=lambda row: row.pop("_order"))
            self._taxon_search_cache = (index, rows)
        return self._taxon_search_cache[1]

    @Slot(str)
    def setFamilyFilter(self, text: str):
        if self._edit_family != text:
            self._edit_family = text
            self._touch_rank(0)
            self.editFamilyChanged.emit()
        self._rebuild_taxon_option_lists()
        self._recompute_row_dirty()

    @Slot(str)
    def setGenusFilter(self, text: str):
        if self._edit_genus != text:
            self._edit_genus = text
            self._touch_rank(1)
            self.editGenusChanged.emit()
        self._rebuild_taxon_option_lists()
        self._recompute_row_dirty()

    @Slot(str)
    def setSpeciesFilter(self, text: str):
        if self._edit_species != text:
            self._edit_species = text
            self._touch_rank(2)
            self.editSpeciesChanged.emit()
            self._align_ranks_on_species(text)
        self._recompute_row_dirty()

    @Slot(int, str)
    def chooseTaxonRank(self, rank: int, text: str):
        """Un rang choisi dans sa liste (clic, ou flèches et Entrée) : même
        valeur qu'avant ou non, c'est désormais le choix de la personne (le
        genre seul ne s'enregistre que choisi ainsi, ou tapé)."""
        rank = int(rank)
        if rank not in (0, 1, 2):
            return
        (self.setFamilyFilter, self.setGenusFilter, self.setSpeciesFilter)[rank](text)
        self._touch_rank(rank)
        if rank == 2:
            self._align_ranks_on_species(text)
        self._rebuild_taxon_option_lists()

    def _touch_rank(self, rank: int) -> None:
        """La personne a tapé ou choisi ce rang (0 famille, 1 genre, 2 espèce)."""
        if not self._taxon_touched[rank]:
            self._taxon_touched[rank] = True
            self.taxonTouchedChanged.emit()

    def _reset_taxon_touched(self) -> None:
        """Nouvelle fiche (ou refermée) : rien n'est encore choisi."""
        if any(self._taxon_touched):
            self._taxon_touched = [False, False, False]
            self.taxonTouchedChanged.emit()

    @Property(bool, notify=taxonTouchedChanged)
    def taxonEditedByPerson(self):
        """Un rang de la fiche a été tapé ou choisi par la personne : seule
        une telle modification fait dire « Espèce modifiée » à la fiche."""
        return any(self._taxon_touched)

    def _align_ranks_on_species(self, text: str) -> None:
        """Espèce choisie par la mesureuse : famille et genre qu'elle n'a pas
        choisis (proposés par la machine, ou relus d'un poisson enregistré)
        prennent ceux de CETTE espèce ; jamais ceux qu'elle a saisis."""
        if not (self._draft_active or self._selected_ann_id) or not self._taxon_index \
                or not str(text).strip():
            return
        if not self._taxon_touched[2]:
            return
        try:
            import fish_annotate as fa

            taxon_id = self._indexed_taxon_id(fa.parse_taxon_label(text), "species")
            if not taxon_id:
                return
            hier = fa.resolve_hierarchy(taxon_id)
        except Exception as exc:  # noqa: BLE001 - la saisie reste telle quelle
            self._logs.append(f"[!] Rangs de l'espèce choisie : {exc}")
            return
        changed = False
        prefill = list(self._draft_prefill)
        for rank, attr, signal, key in (
            (0, "_edit_family", "editFamilyChanged", "family"),
            (1, "_edit_genus", "editGenusChanged", "genus"),
        ):
            current = getattr(self, attr)
            if current.strip() and self._taxon_touched[rank]:
                continue  # rang choisi par la personne : il reste
            value = self._taxon_display(hier.get(key, "") or "", key)
            if value and value != current:
                setattr(self, attr, value)
                # Déduit de l'espèce, pas choisi : il reste une proposition
                # (ne filtre rien, suit une autre espèce choisie ensuite).
                prefill[rank] = value
                getattr(self, signal).emit()
                changed = True
        if self._draft_active:
            self._draft_prefill = (prefill[0], prefill[1], prefill[2])
        if changed:
            self._rebuild_taxon_option_lists()

    @Property(int, notify=subTabChanged)
    def subTab(self):
        return self._sub_tab

    # Une session de travail, puis la bibliothèque Fishial locale.
    SUB_TAB_MAX = 1

    @subTab.setter
    def subTab(self, v: int):
        v = max(0, min(int(v), self.SUB_TAB_MAX))
        if self._sub_tab != v:
            self._sub_tab = v
            self.subTabChanged.emit()

    @Property(QObject, constant=True)
    def logs(self):
        return self._logs

    @Property(QObject, constant=True)
    def registry(self):
        return self._registry

    @Property(QObject, constant=True)
    def grazing(self):
        return self._grazing

    @Property(QObject, constant=True)
    def gallery(self):
        return self._gallery

    @Property(str, notify=sessionSiteChanged)
    def sessionSite(self):
        return self._site

    @sessionSite.setter
    def sessionSite(self, v: str):
        if self._site != v:
            self._site = v
            self.sessionSiteChanged.emit()

    @Property(str, notify=sessionTitleChanged)
    def sessionTitle(self):
        return self._title

    @sessionTitle.setter
    def sessionTitle(self, v: str):
        if self._title != v:
            self._title = v
            self.sessionTitleChanged.emit()

    @Property(str, notify=sessionNotesChanged)
    def sessionNotes(self):
        return self._notes

    @sessionNotes.setter
    def sessionNotes(self, v: str):
        if self._notes != v:
            self._notes = v
            self.sessionNotesChanged.emit()

    @Property(str, notify=sessionDateChanged)
    def sessionDate(self):
        return self._date

    @sessionDate.setter
    def sessionDate(self, v: str):
        if self._date != v:
            self._date = v
            self.sessionDateChanged.emit()

    @Property(str, notify=mediaIdChanged)
    def mediaId(self):
        return self._media_id

    @Property(str, notify=statusTextChanged)
    def statusText(self):
        return self._status

    @Slot(str)
    def appendStatusText(self, msg: str):
        """Ajoute une precision SANS effacer le statut deja pose.

        La vue stereo ecrasait le statut du controleur juste apres l'avoir
        declenche : le message qui expliquait le preremplissage disparaissait
        avant d'avoir ete lu.
        """
        extra = str(msg).strip()
        if not extra:
            return
        self._set_status(f"{self._status} · {extra}" if self._status else extra)

    @Slot(str)
    def setStatusText(self, msg: str):
        self._set_status(msg)

    @Property(str, notify=selectedTrackLabelChanged)
    def selectedTrackLabel(self):
        return self._selected_track

    @selectedTrackLabel.setter
    def selectedTrackLabel(self, v: str):
        if self._selected_track != v:
            self._selected_track = v
            self.selectedTrackLabelChanged.emit()

    @Property(int, notify=selectedBoxIndexChanged)
    def selectedBoxIndex(self):
        return self._selected_box_index

    @Property(str, notify=selectedAnnIdChanged)
    def selectedAnnId(self):
        return self._selected_ann_id

    @Property(str, notify=editFamilyChanged)
    def editFamily(self):
        return self._edit_family

    @editFamily.setter
    def editFamily(self, v: str):
        if self._edit_family != v:
            self._edit_family = v
            self.editFamilyChanged.emit()

    @Property(str, notify=editGenusChanged)
    def editGenus(self):
        return self._edit_genus

    @editGenus.setter
    def editGenus(self, v: str):
        if self._edit_genus != v:
            self._edit_genus = v
            self.editGenusChanged.emit()

    @Property(str, notify=editSpeciesChanged)
    def editSpecies(self):
        return self._edit_species

    @editSpecies.setter
    def editSpecies(self, v: str):
        if self._edit_species != v:
            self._edit_species = v
            self.editSpeciesChanged.emit()

    @Property(bool, notify=dbAvailableChanged)
    def dbAvailable(self):
        return self._db_ok

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(str, notify=videoPathChanged)
    def videoPath(self):
        return self._measure.leftVideo

    @Property(int, notify=registryChanged)
    def registryCount(self):
        return self._registry.rowCount()

    @Property(bool, notify=registryChanged)
    def registryIsSession(self):
        """Vrai si le registre montre toute la session (sa règle de comptage
        est celle du bilan, `sessions.session_annotations_query`) ; faux s'il
        ne montre que la vidéo ouverte, faute de session."""
        return bool(self._session_id)

    @Property(int, notify=galleryChanged)
    def galleryCount(self):
        return self._gallery.rowCount()

    def _set_status(self, msg: str):
        self._status = msg
        self.statusTextChanged.emit()

    def _set_busy(self, v: bool):
        if self._busy != v:
            self._busy = v
            self.busyChanged.emit()

    def _emit_grazing_overlay(self):
        if self._measure.playing:
            self._frame_refresh_pending = True
            return
        self.grazingOverlayChanged.emit()

    def _on_measure_playing_changed(self):
        """Reprend a la pause le travail par frame saute pendant la lecture."""
        if self._measure.playing or not self._frame_refresh_pending:
            return
        self._frame_refresh_pending = False
        self._on_measure_frame_changed()
        self.grazingOverlayChanged.emit()

    def _on_following_changed(self):
        """Fin du suivi : le comptage de l'image atteinte, relu une fois."""
        if not self._abundance_after_follow or bool(getattr(self._fish, "following", False)):
            return
        self._abundance_after_follow = False
        self.refreshFrameAbundance()

    def _on_video_changed(self):
        self._invalidate_pending_stereo_measure()
        self.videoPathChanged.emit()
        # Autre prise : la fiche nouvelle désignait un cadre de l'ancienne
        # vidéo. La session a déjà demandé quoi en faire (`ask_unsaved_fish`).
        self._drop_leave_ask()
        self._clear_draft()
        self._points_owner = ""
        self._clear_selected_row()
        # Autre prise : ce qui précède est définitif.
        self._undo.clear()
        # Une autre paire peut venir avec une autre synchro.
        self._frame_offset_cached = False
        self.loadSessionMetadata()
        if not self._measure.leftVideo:
            # Prise fermée (fin de session, fermeture, tests qui effacent leur
            # base) : les lectures d'écran encore en vol rendent la base.
            # Sous Windows, une connexion ouverte empêche de déplacer ou
            # d'effacer le fichier (WinError 32).
            self._join_screen_reads()

    def _join_screen_reads(self) -> bool:
        """Attend (bornée) le référentiel et le bilan en cours de lecture."""
        import time

        deadline = time.monotonic() + WORKER_JOIN_TIMEOUT_S
        for thread in (self._taxonomy_thread, self._stats_thread):
            if thread is not None and getattr(thread, "is_alive", lambda: False)():
                thread.join(max(0.0, deadline - time.monotonic()))
        return not any(
            t is not None and getattr(t, "is_alive", lambda: False)()
            for t in (self._taxonomy_thread, self._stats_thread)
        )

    @Slot()
    def loadSessionMetadata(self):
        """Relit le média chargé et, s'il en a une, sa session.

        Une vidéo sans session ne touche ni aux champs ni à la session active :
        c'est elle qui va la recevoir (voir SessionController).
        """
        path = self._measure.leftVideo
        if not path or not self._db_ok:
            self._media_id = ""
            self.mediaIdChanged.emit()
            return
        try:
            import fish_annotate as fa

            self._ensure_fv()
            mid = fa.resolve_media_id(path, create=False) or ""
            self._media_id = mid
            found = fa.find_session_for_media(mid) if mid else None
            if found:
                # La session de la vidéo devient la session active.
                self._apply_session_row(found)
            self.mediaIdChanged.emit()
        except Exception as exc:
            self._logs.append(f"[!] Session : {exc}")

    def _apply_session_row(self, row: dict) -> None:
        """Aligne la session courante et ses quatre champs sur `row`."""
        self._set_session_id(str(row.get("session_id", "")))
        # « N en base » se lit dès l'ouverture de la session (page
        # Sessions), pas seulement quand Mesure relit son registre.
        self._refresh_registry_total()
        self.sessionTitle = str(row.get("name", "") or "")
        self.sessionSite = str(row.get("site", "") or "")
        self.sessionDate = str(row.get("session_date", "") or "")[:10]
        self.sessionNotes = str(row.get("notes", "") or "")

    @Slot()
    def saveSessionFields(self):
        """Enregistre lieu, titre, date et notes dans la session active.

        Ces champs sont recopiés sur les médias de la session : l'export
        d'abondance les lit là.
        """
        self.sessionFieldsRefusal = ""
        if not self._session_id or not self._db_ok:
            return
        fa = None
        try:
            import fish_annotate as fa
            import fish_db_stats as fdb

            self._ensure_fv()
            if not self._site.strip() or not self._date.strip():
                self.sessionFieldsRefusal = "Lieu et date obligatoires"
                self._set_status("Lieu et date obligatoires")
                stored = fa.get_session(self._session_id)
                if stored:
                    self._apply_session_row(stored)
                return
            row = fa.update_session(
                self._session_id,
                name=self._title,
                site=self._site,
                session_date=self._date,
                notes=self._notes,
            )
            if not row:
                return
            self._apply_session_row(row)
            fields = {
                "site": self._site,
                "session_title": self._title,
                "notes": self._notes,
                "session_date": self._date,
            }
            media_ids = {row.get("left_media_id"), row.get("right_media_id")}
            for pair in row.get("pairs") or []:
                media_ids.update((pair.get("left_media_id"), pair.get("right_media_id")))
            for media_id in media_ids - {None, ""}:
                fdb.update_session_metadata(media_id, **fields)
            self.sessionFieldsSaved.emit()
        except ValueError as exc:
            self.sessionFieldsRefusal = str(exc)
            self._set_status(str(exc))
            stored = fa.get_session(self._session_id)
            if stored:
                self._apply_session_row(stored)
        except Exception as exc:
            # Lot S3 : un échec d'écriture se dit, et les champs reviennent à
            # la ligne stockée (ils gardaient la valeur non écrite).
            self.sessionFieldsRefusal = SESSION_FIELDS_REFUSED_TEXT
            self._logs.append(f"[!] Session : {exc}")
            try:
                stored = fa.get_session(self._session_id) if fa is not None else None
            except Exception:  # noqa: BLE001 - base illisible : rien à réappliquer
                stored = None
            if stored:
                self._apply_session_row(stored)

    def _set_session_id(self, session_id: str) -> None:
        if self._session_id != session_id:
            self._session_id = session_id
            # Une autre session veut dire un autre offset de synchro fige.
            self._frame_offset_cached = False
            self.sessionIdChanged.emit()

    @Property(str, notify=sessionIdChanged)
    def sessionId(self):
        """Session active (journée multi-prises) - vide si aucune."""
        return self._session_id

    @Slot(int)
    def setSelectedTrackFromId(self, track_id: int):
        track_id = int(track_id)
        self.selectedTrackLabel = str(track_id) if track_id >= 0 else ""

    @Slot(int)
    def selectBoxIndex(self, box_index: int):
        index = int(box_index)
        if self._fish is not None:
            count = int(self._fish.lastBoxCount)
            if index < 0 or index >= count:
                index = -1
        if (
            index != self._selected_box_index
            and self._draft_box_index_now() >= 0
            and not self._ask_before_leaving(self._box_action(index), "choisir un autre cadre")
        ):
            # Clic gauche sur un autre cadre, clic droit dans le vide : la
            # fiche en cours reste, la vue rend son cadre.
            self._restore_view_selection()
            return
        if self._fish is not None and int(self._fish.selectedFishIndex) != index:
            self._fish.setSelectedFishIndex(index)
        if self._selected_box_index != index:
            self._invalidate_pending_stereo_measure()
            # Changer de cadre ferme le brouillon (sans travail, ou après la
            # décision de la fiche) : sa taxonomie et ses points ne valent
            # que pour le poisson qu'on quitte.
            was_draft = self._draft_active
            self._clear_draft()
            self._selected_box_index = index
            self.selectedBoxIndexChanged.emit()
            if was_draft:
                self._release_points(self._fish_key())

    @Slot(int)
    def selectBoxExplicit(self, box_index: int):
        """Dernier clic utilisateur : la bbox remplace toute ancienne cible.

        C'est aussi le geste qui ouvre le brouillon : le panneau de droite est
        prerempli ICI, avant toute ecriture. Le client tenait a cet ordre -
        on clique le poisson, la taxonomie se propose, on corrige, on mesure,
        puis un seul bouton enregistre.
        """
        index = int(box_index)
        box = (
            self._fish.lastBoxAtIndex(index)
            if self._fish is not None and index >= 0
            else {}
        )
        if not self._same_fish_as_box(index, box) and not self._ask_before_leaving(
            self._box_action(index, explicit=True), "ouvrir l'autre poisson",
        ):
            self._restore_view_selection()
            return
        same_observation = bool(
            box
            and self._selected_ann_id
            and self._selected_row_abs_frame() == self._current_abs_frame()
            and self._row_bbox_signature(self._selected_row_data)
            == self._bbox_signature(box)
        )
        saved_ann_id = str(box.get("savedAnnId", "") or "") if box else ""
        saved_row = self._registry_index_by_ann_id(saved_ann_id)
        if (
            not same_observation and saved_row >= 0 and not self._row_dirty
            and saved_ann_id != self._selected_ann_id
        ):
            # Cadre d'un poisson déjà enregistré : on rouvre sa ligne, comme
            # au registre, au lieu d'ouvrir une fiche qui le doublerait.
            self.focusRegistryRow(saved_row)
            return
        if not same_observation:
            if self._row_dirty:
                # Le brouillon reecrit les trois champs de taxon : abandonner
                # sans un mot une identification en cours de saisie serait
                # exactement la perte de donnees que le verrou d'ajout evite.
                self._set_status(
                    "Identification non enregistrée sur la ligne sélectionnée - "
                    "validez-la ou annulez avant de passer au poisson suivant"
                )
                return
            self._clear_selected_row()
            if self._fish is not None:
                self._fish.clearFocusBox()
        self.selectBoxIndex(index)
        if not same_observation and index >= 0 and box:
            self._begin_draft(index, box)

    def _clear_draft(self) -> None:
        if not self._draft_active:
            return
        self._draft_active = False
        self._draft_target = {}
        self._draft_box_edited = False
        self._draft_taxon_origin = ""
        # Fermer la fiche périme la classification en vol.
        self._draft_fishial_generation += 1
        self._draft_fishial_state = "idle"
        self._draft_fishial = {}
        self._draft_prefill = ("", "", "")
        self.draftChanged.emit()

    # ── Un poisson à la fois (recette du 29/11/2026) ─────────────────────
    # Encadrer le poisson 2 jetait sans un mot la fiche du poisson 1 et lui
    # laissait ses points : la fiche 2 affichait la longueur du 1, ses
    # propres clics étaient ignorés (quatre points déjà posés) et il partait
    # « non mesuré ». Deux règles :
    # (a) les points de mesure appartiennent au poisson ouvert quand on les a
    #     posés ; quitter ce poisson les retire. Posés sans poisson ouvert,
    #     ils vont au nouveau poisson qu'on encadre ;
    # (b) une fiche qui porte un travail non enregistré (points, longueur,
    #     espèce choisie, cadre corrigé, identification modifiée) ne se
    #     quitte jamais en silence : elle demande « Enregistrer / Abandonner /
    #     Annuler », et le geste qui attendait reprend après le choix.
    # Une question plutôt qu'un brouillon mis de côté : sur 200 poissons par
    # jour, le geste normal (Ctrl+Entrée, puis le poisson suivant) ne la voit
    # jamais ; elle ne paraît que sur un oubli ou un enregistrement retenu
    # (longueur douteuse), là où il faut décider. Des brouillons parqués
    # multiplieraient les fiches ouvertes et les jeux de points, sans
    # endroit où les retrouver.

    def _fish_key(self) -> str:
        """Le poisson ouvert : ligne enregistrée, fiche nouvelle, ou rien."""
        if self._selected_ann_id:
            return f"ann:{self._selected_ann_id}"
        if self._draft_active:
            t = self._draft_target
            return f"draft:{t.get('video')}|{t.get('frame_index')}|{t.get('box_index')}"
        return ""

    def _measure_step(self) -> int:
        try:
            return int(getattr(self._measure, "measureStep", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _on_measure_points_changed(self) -> None:
        """Le premier point posé désigne le poisson à qui sont les points."""
        if self._measure_step() <= 0:
            self._points_owner = ""
        elif not self._points_owner:
            self._points_owner = self._fish_key()

    def _clear_measure_points(self) -> None:
        self._points_owner = ""
        clear_points = getattr(self._measure, "clearPoints", None)
        if callable(clear_points):
            clear_points()

    def _release_points(self, new_key: str, *, adopt: bool = False) -> bool:
        """Règle (a) : retire les points d'un autre poisson que `new_key`.

        `adopt` : des points posés sans poisson ouvert passent à `new_key`
        (on a pointé, puis encadré). Vrai si des points sont adoptés.
        """
        if self._measure_step() <= 0:
            self._points_owner = ""
            return False
        owner = self._points_owner
        if owner == new_key:
            return False
        if not owner and adopt and new_key:
            self._points_owner = new_key
            return True
        self._clear_measure_points()
        return False

    def _draft_box_index_now(self) -> int:
        """Index actuel du cadre de la fiche nouvelle, -1 s'il n'existe plus."""
        if not self._draft_active or self._fish is None:
            return -1
        signature = self._draft_target.get("bbox")
        count = int(self._fish.lastBoxCount)
        index = int(self._draft_target.get("box_index", -1))
        if 0 <= index < count and self._bbox_signature(self._fish.lastBoxAtIndex(index)) == signature:
            return index
        for i in range(count):
            if self._bbox_signature(self._fish.lastBoxAtIndex(i)) == signature:
                return i
        return -1

    def _same_fish_as_box(self, index: int, box: dict) -> bool:
        """Le cadre `index` est-il celui du poisson déjà ouvert ?"""
        if index < 0 or not box:
            return not self._fish_key()
        if self._draft_active:
            return index == self._draft_box_index_now()
        if self._selected_ann_id:
            if str(box.get("savedAnnId", "") or "") == self._selected_ann_id:
                return True
            return (
                self._selected_row_abs_frame() == self._current_abs_frame()
                and self._row_bbox_signature(self._selected_row_data) == self._bbox_signature(box)
            )
        return True

    def _box_action(self, index: int, *, explicit: bool = False):
        """Geste à rejouer après la décision : le cadre est retrouvé par sa
        géométrie (l'enregistrement peut changer l'ordre des cadres)."""
        box = self._fish.lastBoxAtIndex(index) if self._fish is not None and index >= 0 else {}
        signature = self._bbox_signature(box) if box else None
        frame = self._measure.frameIndex

        def replay():
            if self._fish is None or self._measure.frameIndex != frame:
                return
            target = -1
            if signature is not None:
                for i in range(int(self._fish.lastBoxCount)):
                    if self._bbox_signature(self._fish.lastBoxAtIndex(i)) == signature:
                        target = i
                        break
                if target < 0:
                    return
            if explicit and target >= 0:
                self.selectBoxExplicit(target)
            else:
                self.selectBoxIndex(target)

        return replay

    def _unsaved_work(self) -> list[str]:
        """Ce que la fiche ouverte perdrait, en mots de l'écran ([] : rien)."""
        if (self._draft_active and self._saving_draft_target is not None
                and self._draft_target == self._saving_draft_target):
            # Ce poisson est en train de s'écrire : rien n'est perdu, la
            # question « Abandonner ? » serait fausse (revue du 07/12/2026).
            return []
        if self._selected_ann_id:
            parts = []
            if self._row_dirty:
                parts.append("son identification modifiée")
            if self._measure_doubt_waiting():
                parts.append("sa nouvelle longueur, douteuse")
            return parts
        if not self._draft_active or self._draft_box_index_now() < 0:
            return []
        parts = []
        if self._measure_step() > 0:
            parts.append("ses points")
        elif self._edit_measurement_mm > 0:
            parts.append("sa longueur")
        if (self._edit_family, self._edit_genus, self._edit_species) != self._draft_prefill:
            parts.append("son espèce")
        if self._draft_box_edited:
            parts.append("son cadre corrigé")
        return parts

    @staticmethod
    def _leave_text(parts: list[str], goal: str) -> str:
        what = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " et " + parts[-1]
        # « avant d'ouvrir », « avant de changer » : élision devant une voyelle.
        before = "avant d'" if goal[:1].lower() in "aâàeéèêiîoôuûy" else "avant de "
        return f"Sa fiche porte {what}. Enregistrez-le ou abandonnez-le {before}{goal}."

    def _ask_before_leaving(self, action, goal: str, *, close: bool = False) -> bool:
        """Règle (b). Vrai : rien à perdre, le geste peut se faire.

        Faux : la fiche demande quoi faire, le geste `action` attend (None :
        rien à rejouer). Échap (`close`) sur la question la referme.
        """
        parts = self._unsaved_work()
        if not parts:
            self._drop_leave_ask()
            return True
        if close and self._leave_ask:
            self.leaveCancel()
            return False
        self._leave_ask = {"action": action, "goal": goal,
                           "text": self._leave_text(parts, goal), "saved": False}
        status = (
            "Identification non enregistrée sur la ligne sélectionnée"
            if self._selected_ann_id else "Poisson en cours non enregistré"
        )
        self._set_status(f"{status} : Enregistrer, Abandonner ou Annuler dans la fiche")
        self.leaveAskChanged.emit()
        return False

    def ask_unsaved_fish(self) -> str:
        """Changement de prise ou de session : raison de refuser, "" sinon."""
        if self._ask_before_leaving(None, "changer de prise ou de session"):
            return ""
        return UNSAVED_FISH_TEXT

    def ask_before_quit(self, action, goal: str) -> bool:
        """Fermeture de la fenêtre : la même question que pour tout autre
        geste qui quitte le poisson ; `action` ferme après la réponse."""
        return self._ask_before_leaving(action, goal)

    @Property(str, constant=True)
    def unsavedFishText(self):
        """Le refus ci-dessus, pour que la file des messages le reconnaisse."""
        return UNSAVED_FISH_TEXT

    @Slot(result=bool)
    def hasUnsavedFish(self) -> bool:
        """Un poisson attend encore « Enregistrer » ou « Abandonner »."""
        return bool(self._leave_ask) or bool(self._unsaved_work())

    def _guard_measure_move(self, action, goal: str) -> bool:
        """Crochet de Mesure (autre image, lecture) : seule une fiche
        NOUVELLE est liée à son image ; une ligne enregistrée reste ouverte
        d'une image à l'autre."""
        if not self._draft_active:
            return True
        return self._ask_before_leaving(action, goal)

    def follow_box_index(self, index: int) -> None:
        """Les cadres de l'image ont été renumérotés (nouvelle détection) :
        la fiche suit son cadre, rien ne se ferme, ses points restent les
        siens, et les vues lâchent l'ancien numéro (`selectionCleared`)."""
        index = int(index)
        if index == self._selected_box_index:
            return
        old_key = self._fish_key()
        self._selected_box_index = index
        if self._draft_active:
            self._draft_target["box_index"] = index
        if self._points_owner and self._points_owner == old_key:
            self._points_owner = self._fish_key()
        self.selectedBoxIndexChanged.emit()
        self.selectionCleared.emit()

    def _restore_view_selection(self) -> None:
        """Geste retenu : les vues lâchent le cadre cliqué et remontrent celui
        de la fiche (`selectionCleared` ne ferme rien côté données)."""
        if self._fish is not None and int(self._fish.selectedFishIndex) != self._selected_box_index:
            self._fish.setSelectedFishIndex(self._selected_box_index)
        self.selectionCleared.emit()

    def _drop_leave_ask(self) -> None:
        if self._leave_ask:
            self._leave_ask = {}
            self.leaveAskChanged.emit()

    def _emit_fish_saved(self, ann_id: str, message: str, created: bool = True) -> None:
        """« Poisson enregistré » : seul chemin de `fishSaved`.

        La fiche de la page Mesure se referme PENDANT ce signal (son
        gestionnaire QML passe avant tout slot Python) : ce `clearSelection`
        suit un enregistrement réussi, il ne demande rien, et reprend le
        geste qui attendait la décision. Sans la page Mesure, la reprise se
        fait au tour suivant.
        """
        self._just_saved_ann_id = str(ann_id or "")
        QTimer.singleShot(0, self._forget_just_saved)
        if created and ann_id and str(ann_id) == self._selected_ann_id:
            self._undo.push(CREATE, ann_id=str(ann_id), taken=None,
                            number=self._registry.number_of(ann_id))
        if self._leave_ask:
            self._leave_ask["saved"] = True
            QTimer.singleShot(0, self._resume_after_save)
        self.fishSaved.emit(ann_id, message)

    def _forget_just_saved(self) -> None:
        self._just_saved_ann_id = ""

    def _resume_after_save(self) -> None:
        ask = self._leave_ask
        if not ask.get("saved") or self._unsaved_work():
            return
        self._close_fiche()
        self._resume_leave(ask)

    def _resume_leave(self, ask: dict) -> None:
        if self._leave_ask is ask:
            self._leave_ask = {}
            self.leaveAskChanged.emit()
        action = ask.get("action")
        if callable(action):
            action()

    @Property(bool, notify=leaveAskChanged)
    def leaveAsked(self):
        """La fiche demande « Enregistrer / Abandonner / Annuler »."""
        return bool(self._leave_ask)

    @Property(str, notify=leaveAskChanged)
    def leaveAskText(self):
        return str(self._leave_ask.get("text", ""))

    @Slot()
    def leaveDiscard(self):
        """« Abandonner » : la fiche est oubliée, puis le geste se fait."""
        ask = self._leave_ask
        if self._selected_ann_id:
            self._invalidate_pending_stereo_measure()
            self.discardRowEdits()
            self._clear_measure_points()
        self._close_fiche()
        self._resume_leave(ask)

    @Slot()
    def leaveCancel(self):
        """« Annuler » : on reste sur le poisson, rien ne change."""
        self._drop_leave_ask()
        self._restore_view_selection()
        self._set_status("Le poisson en cours reste ouvert")

    # ── Fishial à la sélection (lot H2) ─────────────────────────────────
    # Repris du brouillon du 06/09 (commit b3b48e2) : la classification du
    # cadre part en arrière-plan dès que la fiche s'ouvre (clic droit, ou
    # cadre tracé puis choisi), sans geler l'interface. Une réponse qui
    # arrive après un changement de poisson est jetée (compteur de
    # génération) ; elle ne remplit que les rangs que la personne n'a pas
    # touchés (`_apply_draft_prefill`). L'image est la rectifiée quand elle
    # existe : les coordonnées du cadre sont celles-là.

    def _draft_crop_source(self):
        """Image d'où découper le poisson - fil de l'interface, comme OpenCV."""
        index = int(self._measure.frameIndex)
        getter = getattr(self._measure, "rectified_pair", None)
        if callable(getter):
            try:
                rect_l = getter(index)[0]
                if rect_l is not None:
                    return rect_l
            except Exception:
                pass
        raw_pair = getattr(self._measure, "raw_pair", None)
        if callable(raw_pair):
            try:
                left, _right = raw_pair(index)
                return left
            except Exception as exc:
                self._logs.append(f"[!] Image pour Fishial : {exc}")
        return None

    def _fishial_unavailable(self) -> bool:
        state = str(getattr(self._fish, "fishialState", "") or "") if self._fish is not None else ""
        return state in ("absent", "missing", "error")

    def _classify_species(self, frame, box: dict) -> dict:
        """Fil de travail : bibliothèque du poste d'abord, puis Fishial."""
        if self._species_classifier is not None:
            return self._species_classifier(frame, box)
        self._ensure_repo()
        self._ensure_fv()
        import fishial_gallery as fg

        return fg.classify_with_gallery(frame, box)

    def _start_draft_fishial(self, box: dict) -> None:
        self._draft_fishial_generation += 1
        generation = self._draft_fishial_generation
        # Proposition de la détection restée sous le seuil : suggestion tout
        # de suite, que la réponse de Fishial remplacera.
        self._draft_fishial = dict(self._draft_seed_suggestion)
        if self._draft_fishial:
            self._draft_fishial_state = "done"
        if not self._db_ok or str(box.get("identificationSource") or ""):
            # Identité déjà validée sur la piste : une personne a tranché.
            self.draftChanged.emit()
            return
        if self._fishial_unavailable():
            self._draft_fishial_state = "unavailable"
            if not self._draft_fishial_warned:
                self._draft_fishial_warned = True
                state = str(getattr(self._fish, "fishialState", "") or "")
                cause = {
                    "missing": "Modèle d'espèces Fishial : composants à installer sur ce PC",
                    "error": "Modèle d'espèces Fishial en panne",
                }.get(state, "Modèle d'espèces Fishial non installé")
                self._set_status(
                    f"{cause} : aucune espèce proposée "
                    "(la mesure et l'enregistrement marchent)"
                )
            self.draftChanged.emit()
            return
        frame = self._draft_crop_source()
        crop_box = {k: float(box.get(k, 0) or 0) for k in ("x1", "y1", "x2", "y2")}
        if frame is None or crop_box["x2"] <= crop_box["x1"] or crop_box["y2"] <= crop_box["y1"]:
            self._draft_fishial_state = "idle"
            self.draftChanged.emit()
            return
        self._draft_fishial_state = "running"
        self.draftChanged.emit()

        def worker():
            payload: dict = {"generation": generation}
            try:
                result = self._classify_species(frame, crop_box) or {}
                payload["species_name"] = str(result.get("species_name") or "")
                payload["taxon_node_id"] = str(result.get("taxon_node_id") or "")
                payload["confidence"] = float(result.get("species_conf") or 0.0)
                payload["gallery"] = bool(result.get("gallery_match"))
                payload["top3"] = list(result.get("species_top3") or [])
                payload["error"] = str(result.get("species_error") or "")
                payload["state"] = "done" if payload["species_name"] else "empty"
            except Exception as exc:
                payload["state"] = "unavailable"
                payload["error"] = str(exc)
            self._draftFishialReady.emit(payload)

        _start_worker(worker)

    def _hierarchy_for(self, species: str, taxon_id: str = "", *,
                       reference: bool = True) -> tuple[str, str, str] | None:
        """Rangs affichés (famille, genre, espèce) d'une proposition de l'IA.

        `reference` : la proposition passe par `ai_proposal` : telle quelle,
        ou, si le réglage « Limiter les propositions de l'IA aux espèces de
        Madagascar » est coché, gardée, remontée au genre ou à la famille, ou
        écartée (None). La bibliothèque du poste (`reference=False`) n'y passe
        pas : elle ne connaît que les noms choisis par une personne.
        """
        from src.annodb.seed_madagascar import ai_proposal

        species = (species or "").strip()
        taxon_id = taxon_id or (self._indexed_taxon_id(species, "species") or "")
        raw = ("", "", species)
        if taxon_id:
            try:
                import fish_annotate as fa

                hier = fa.resolve_hierarchy(taxon_id)
                # Taxon au rang du genre (« Acanthurus sp. ») : le nom reste ;
                # la liste de référence, si elle est active, le remonte.
                raw = (hier.get("family", "") or "", hier.get("genus", "") or "",
                       hier.get("species", "") or species)
            except Exception as exc:
                self._logs.append(f"[!] Fishial (hiérarchie) : {exc}")
        kept = ai_proposal(*raw) if reference else raw
        if kept is None:
            return None
        return (
            self._taxon_display(kept[0], "family"),
            self._taxon_display(kept[1], "genus"),
            self._taxon_display(kept[2], "species"),
        )

    def _finish_draft_fishial(self, payload: dict) -> None:
        """Fil de l'interface : applique la proposition si elle vise encore ce poisson."""
        if int(payload.get("generation", -1)) != self._draft_fishial_generation:
            return  # réponse d'un poisson quitté : jamais appliquée au suivant
        if not self._draft_active:
            return
        state = str(payload.get("state") or "unavailable")
        self._draft_fishial_state = state
        if state != "done":
            if state == "unavailable":
                if payload.get("error"):
                    self._logs.append(f"[!] Fishial (fiche) : {payload['error']}")
                if not self._draft_fishial_warned:
                    self._draft_fishial_warned = True
                    self._set_status("Fishial indisponible : aucune espèce proposée")
            self.draftChanged.emit()
            return
        gallery = bool(payload.get("gallery"))
        source = "library" if gallery else "fishial"
        # Toutes les propositions (la première, puis les suivantes) passent la
        # même règle (`ai_proposal` : telles quelles, ou liste de référence si
        # le réglage est coché), une seule fois chacune. Rien ne reste :
        # « Fishial hésite », sans nom.
        raw = [(str(payload.get("species_name") or "").strip(),
                str(payload.get("taxon_node_id") or ""), float(payload.get("confidence") or 0.0))]
        raw += [(str(item.get("species_name") or "").strip(), str(item.get("taxon_node_id") or ""),
                 float(item.get("species_conf") or 0.0)) for item in payload.get("top3") or []]
        kept: list[dict] = []
        for name, taxon_id, confidence in raw:
            ranks = self._hierarchy_for(name, taxon_id, reference=not gallery) if name else None
            finest = ranks and (ranks[2] or ranks[1] or ranks[0])
            if not finest or any(p["species"] == finest for p in kept):
                continue
            kept.append({"species": finest, "family": ranks[0], "genus": ranks[1],
                         "rank_species": ranks[2], "confidence": confidence})
        if not kept:
            self._draft_fishial = {"species": "", "source": source,
                                   "confidence": float(payload.get("confidence") or 0.0),
                                   "alternatives": []}
            self.draftChanged.emit()
            return
        first = kept[0]
        family, genus, species = first["family"], first["genus"], first["rank_species"]
        confidence = first["confidence"]
        self._draft_fishial = {
            "species": first["species"],
            "family": family,
            "genus": genus,
            "source": source,
            "confidence": confidence,
            "alternatives": kept[1:3],
        }
        # Sous le seuil : suggestion seulement, le champ reste à la personne.
        if proposal_goes_in_field(source, confidence):
            applied = self._apply_draft_prefill(family, genus, species)
            self._draft_fishial["applied"] = (
                (self._edit_family, self._edit_genus, self._edit_species) == (family, genus, species))
            if applied:
                self._draft_taxon_origin = self.draftFishialSourceText
                self._rebuild_taxon_option_lists()
                self._snapshot_row_state()
        self.draftChanged.emit()

    def _apply_draft_prefill(self, family: str, genus: str, species: str) -> bool:
        """Écrit les rangs que la personne n'a pas touchés. Vrai si un a bougé.

        « Ne jamais écraser une saisie » se vérifie rang par rang : le champ
        vaut-il encore ce que le contrôleur y avait mis ? Sinon il appartient
        à la personne, même si Fishial est plus sûr de lui.
        """
        changed = False
        current = (self._edit_family, self._edit_genus, self._edit_species)
        proposals = (family, genus, species)
        setters = (
            ("editFamilyChanged", "_edit_family"),
            ("editGenusChanged", "_edit_genus"),
            ("editSpeciesChanged", "_edit_species"),
        )
        kept = list(self._draft_prefill)
        for index, (signal_name, attr) in enumerate(setters):
            if current[index] != self._draft_prefill[index]:
                continue  # saisie de la personne : ce rang est à elle
            value = proposals[index]
            if not value or value == current[index]:
                continue
            setattr(self, attr, value)
            kept[index] = value
            getattr(self, signal_name).emit()
            changed = True
        self._draft_prefill = (kept[0], kept[1], kept[2])
        return changed

    @Slot(int, result=bool)
    def applyFishialAlternative(self, index: int) -> bool:
        """« Les deux autres propositions en un clic » : la personne choisit."""
        alternatives = list(self._draft_fishial.get("alternatives") or [])
        if not 0 <= int(index) < len(alternatives):
            return False
        return self._choose_proposal(alternatives[int(index)])

    @Slot(result=bool)
    def acceptFishialSuggestion(self) -> bool:
        """La suggestion (proposition sous le seuil) acceptée d'un geste."""
        if not self.draftFishialSuggestion:
            return False
        self._draft_fishial["applied"] = True
        return self._choose_proposal(self._draft_fishial)

    def _choose_proposal(self, proposal: dict) -> bool:
        """Une proposition choisie par la personne : l'espèce est la sienne,
        famille et genre suivent cette espèce (ils ne filtrent rien)."""
        family = str(proposal.get("family") or "")
        genus = str(proposal.get("genus") or "")
        species = str(proposal.get("species") or "")
        if species in (genus, family):
            species = ""  # proposition au genre ou à la famille
        if not (species or genus or family):
            return False
        self.editFamily = family
        self.editGenus = genus
        self.editSpecies = species
        self._taxon_touched = [False, False, False]
        self._touch_rank(2 if species else (1 if genus else 0))
        self._rebuild_taxon_option_lists()
        self._recompute_row_dirty()
        self.draftChanged.emit()
        return True

    @Property(str, notify=draftChanged)
    def draftFishialSuggestion(self):
        """Proposition de la fiche neuve qui n'est PAS entrée dans le champ
        (sous le seuil, ou champ déjà rempli par la personne) : elle reste à
        accepter d'un geste tant que la personne ne l'a pas prise."""
        species = str(self._draft_fishial.get("species") or "")
        if not self._draft_active or not species or self._draft_fishial.get("applied"):
            return ""
        return species

    @Property(bool, notify=draftChanged)
    def draftFishialUnsure(self):
        """La proposition est sous son seuil : elle n'a rien prérempli.
        Une réponse dont rien n'a été gardé (liste de référence) hésite aussi."""
        if not self._draft_fishial.get("species"):
            return bool(self._draft_fishial.get("source"))
        source = str(self._draft_fishial.get("source") or "")
        return not proposal_goes_in_field(source, float(self._draft_fishial.get("confidence") or 0.0))

    @Property(str, notify=draftChanged)
    def draftFishialState(self):
        """« idle », « running », « done », « empty » ou « unavailable »."""
        return self._draft_fishial_state

    @Property(str, notify=draftChanged)
    def draftFishialSource(self):
        """« library » (bibliothèque du poste), « fishial » ou vide."""
        return str(self._draft_fishial.get("source") or "")

    @Property(float, notify=draftChanged)
    def draftFishialConfidence(self):
        return float(self._draft_fishial.get("confidence") or 0.0)

    @Property(str, notify=draftChanged)
    def draftFishialSpecies(self):
        return str(self._draft_fishial.get("species") or "")

    @Property(str, notify=draftChanged)
    def draftFishialSourceText(self):
        """« Proposé par votre bibliothèque · 92 % » ou « Proposé par Fishial · 61 % »."""
        source = self._draft_fishial.get("source")
        if not source:
            return ""
        who = {PROPOSAL_LIBRARY: "votre bibliothèque", PROPOSAL_DETECTOR: "le détecteur"}.get(source, "Fishial")
        return f"Proposé par {who} · {round(100 * self.draftFishialConfidence)} %"

    @Property(list, notify=draftChanged)
    def draftFishialAlternatives(self):
        return [
            {"species": alt["species"], "confidence": alt["confidence"],
             "text": f"{alt['species']} · {round(100 * alt['confidence'])} %"}
            for alt in self._draft_fishial.get("alternatives") or []
        ]

    # ── La bibliothèque apprend à l'enregistrement (lot H3) ─────────────

    def _learn_in_background(self, ann_id: str) -> None:
        """Image du poisson validé -> bibliothèque du poste, hors du fil de l'interface."""
        if not ann_id or not self._db_ok:
            return
        session_id = self._session_id or None
        learner = self._learner

        def worker():
            try:
                if learner is not None:
                    result = learner(ann_id, session_id)
                else:
                    self._ensure_repo()
                    self._ensure_fv()
                    import fishial_gallery as fg

                    result = fg.learn_from_observation(ann_id, capture_session_id=session_id)
            except Exception as exc:
                result = {"ok": False, "reason": str(exc)}
            result["ann_id"] = ann_id
            self._learnedReady.emit(result)

        _start_worker(worker)

    def _finish_learning(self, result: dict) -> None:
        if result.get("ok"):
            self._logs.append(
                f"Bibliothèque Fishial : image ajoutée pour {result.get('taxon_name', '')}"
            )
        elif result.get("reason") not in ("espece_non_validee", "rang_espece_requis"):
            self._logs.append(f"[!] Bibliothèque Fishial : {result.get('reason')}")
        self.refreshLearning()

    @Slot()
    def refreshLearning(self):
        """Relit le récapitulatif de la session et l'état de la bibliothèque.

        Deux comptages SQL, sans vecteur décodé : faits ici même, dans le fil
        de l'interface, plutôt qu'un fil de plus qui tiendrait la base.
        """
        if not self._db_ok:
            return
        session_id = self._session_id
        payload: dict = {"session_id": session_id}
        try:
            self._ensure_repo()
            self._ensure_fv()
            import fishial_gallery as fg

            payload["library"] = fg.library_summary()
            payload["learning"] = fg.learning_summary(session_id) if session_id else {}
        except Exception as exc:
            payload["error"] = str(exc)
        self._apply_learning_summary(payload)

    def _apply_learning_summary(self, payload: dict) -> None:
        if payload.get("error"):
            self._logs.append(f"[!] Bibliothèque Fishial : {payload['error']}")
            return
        library = payload.get("library") or {}
        self._library = library
        if payload.get("session_id") == self._session_id:
            self._session_learning = payload.get("learning") or {}
        self.learningChanged.emit()

    @Property(int, notify=learningChanged)
    def fishialLibraryReferences(self):
        """Images de référence apprises sur ce poste (toutes sessions)."""
        return int(self._library.get("references", 0) or 0)

    @Property(int, notify=learningChanged)
    def fishialLibrarySpecies(self):
        """Espèces que la bibliothèque propose (au moins `fishial_min_refs` images)."""
        return int(self._library.get("proposable_species", 0) or 0)

    @Property(int, notify=learningChanged)
    def sessionLearnedImages(self):
        return int(self._session_learning.get("images", 0) or 0)

    @Property(int, notify=learningChanged)
    def sessionLearnedSpecies(self):
        return int(self._session_learning.get("species", 0) or 0)

    @Property(str, notify=learningChanged)
    def sessionLearningText(self):
        """« Appris dans cette session : 12 images pour 4 espèces », vide sinon."""
        return str(self._session_learning.get("text", "") or "")

    @Slot(result=int)
    def undoSessionLearning(self) -> int:
        """« Annuler » : retire de la bibliothèque ce que la session a appris."""
        if not self._session_id:
            return 0
        try:
            self._ensure_repo()
            self._ensure_fv()
            import fishial_gallery as fg

            result = fg.undo_session_learning(self._session_id)
        except Exception as exc:
            self._set_status(str(exc))
            return 0
        removed = int(result.get("removed", 0))
        self._set_status(
            f"Bibliothèque : {removed} image(s) apprise(s) dans cette session retirée(s)"
            if removed else "Rien à retirer de la bibliothèque pour cette session"
        )
        self.refreshLearning()
        return removed

    def _indexed_taxon_id(self, scientific: str, rank: str) -> str | None:
        """Cherche un noeud dans l'index deja charge, sinon en base.

        `fish_annotate.find_taxon_id` reconstruit tout l'index de taxonomie a
        chaque appel : acceptable pour une validation, pas pour un clic droit.
        """
        name = (scientific or "").strip().lower()
        if not name:
            return None
        if self._taxon_index:
            for node in self._taxon_index.get("by_name", {}).get(name, []):
                if node.get("rank") == rank:
                    return node["id"]
            return None
        import fish_annotate as fa

        return fa.find_taxon_id(scientific, rank)

    def _draft_taxon_proposal(self, box: dict) -> tuple[str, str, str, str]:
        """Taxon propose pour un cadre - lecture seule, aucune observation ecrite.

        On reste volontairement sur les chemins bon marche : le nom d'espece
        que la detection porte deja, sinon la classe du modele. La resolution
        complete de `fish_annotate.propose_taxon_from_box` synchronise le
        referentiel Fishial (et peut aller le telecharger) : inacceptable a
        chaque clic droit. Ce que l'utilisateur laisse dans les champs fait
        foi de toute facon au moment de l'enregistrement.
        """
        self._draft_seed_suggestion = {}
        species = str(box.get("speciesName") or box.get("species_name") or "").strip()
        cls_name = str(box.get("clsName") or box.get("cls_name") or "").strip()
        if not self._db_ok:
            return "", "", "", ""
        # Qui propose, et avec quelle confiance : une identité posée par une
        # personne sur la piste, l'espèce de Fishial à la détection, ou la
        # classe du détecteur (sa confiance de détection).
        if species:
            source = PROPOSAL_PERSON if str(box.get("identificationSource") or "") else PROPOSAL_FISHIAL
            confidence = float(box.get("speciesConf") or box.get("species_conf") or 0.0)
        else:
            source = PROPOSAL_DETECTOR
            confidence = float(box.get("conf") or 0.0)
        try:
            import fish_annotate as fa

            self._ensure_fv()
            taxon_id = self._indexed_taxon_id(species, "species") if species else None
            origin = "espèce proposée par le modèle" if taxon_id else ""
            if not taxon_id and not species and cls_name and cls_name not in ("fish", "poisson"):
                taxon_id = fa.propose_taxon_from_detection(cls_name)
                origin = f"classe du détecteur « {cls_name} »" if taxon_id else ""
            if not taxon_id and species:
                # Espece proposee mais absente du referentiel local : la
                # validation la resoudra (ou la creera) au moment de l'ecriture.
                origin = "espèce proposée, hors référentiel local"
            elif not taxon_id:
                return "", "", "", ""
            # Proposition de l'IA : la règle `ai_proposal`, la même
            # que pour la réponse de Fishial à la sélection. Une identité posée
            # par une personne n'y passe pas.
            ranks = self._hierarchy_for(species, taxon_id or "", reference=source != PROPOSAL_PERSON)
            if ranks is None:
                return "", "", "", ""
        except Exception as exc:
            self._logs.append(f"[!] Proposition de taxon : {exc}")
            return "", "", "", ""
        if proposal_goes_in_field(source, confidence):
            return ranks[0], ranks[1], ranks[2], origin
        # Sous le seuil : suggestion de la fiche, champ vide (la recherche de
        # Fishial à la sélection la remplace si elle répond).
        self._draft_seed_suggestion = {
            "species": ranks[2] or ranks[1] or ranks[0], "family": ranks[0], "genus": ranks[1],
            "source": source, "confidence": confidence, "alternatives": [],
        }
        return "", "", "", ""

    def _begin_draft(self, index: int, box: dict) -> None:
        """Prepare la fiche du poisson choisi, sans ecrire une seule ligne."""
        path = str(self._measure.leftVideo or "")
        abs_frame = self._current_abs_frame() if path else -1
        signature = self._bbox_signature(box)
        if (
            self._draft_active
            and self._draft_target.get("bbox") == signature
            and self._draft_target.get("frame_index") == abs_frame
        ):
            # Re-cliquer le meme poisson ne doit pas ecraser ce qui vient
            # d'etre corrige a la main dans les trois champs.
            return
        family, genus, species, origin = self._draft_taxon_proposal(box)
        self.editFamily = family
        self.editGenus = genus
        self.editSpecies = species
        self._reset_taxon_touched()
        mm = self._pending_measurement_for_box(path, abs_frame, box) or 0.0
        if abs(self._edit_measurement_mm - mm) > 0.001:
            self._edit_measurement_mm = mm
            self.editMeasurementMmChanged.emit()
        self._rebuild_taxon_option_lists()
        self._snapshot_row_state()
        self._draft_active = True
        self._draft_target = {
            "video": path,
            "frame_index": abs_frame,
            "bbox": signature,
            "box_index": int(index),
        }
        self._draft_taxon_origin = origin
        self._draft_prefill = (family, genus, species)
        self._draft_box_edited = False
        # Les listes se refont une fois la proposition connue comme telle :
        # elle ne restreint pas les espèces que la mesureuse cherche.
        self._rebuild_taxon_option_lists()
        self.draftChanged.emit()
        # Les points d'un autre poisson ne passent jamais sur celui-ci ; ceux
        # posés sans poisson ouvert lui reviennent, et la fiche montre alors
        # leur longueur (la même que celle qui partira à l'enregistrement).
        if self._release_points(self._fish_key(), adopt=True) and mm <= 0:
            if float(getattr(self._measure, "distanceMm", 0.0) or 0.0) > 0:
                self.onStereoMeasureChanged()
        if family or genus or species:
            self._set_status(
                f"Taxonomie préremplie ({origin}) - corrigez si besoin, "
                "mesurez, puis « Enregistrer le poisson »"
            )
        else:
            self._set_status(
                "Poisson sélectionné, aucune proposition du modèle - "
                "identifiez, mesurez, puis « Enregistrer le poisson »"
            )
        # En dernier : la fiche est déjà affichée, la classification ne fait
        # que l'affiner quand elle répond (et peut dire, une fois, que
        # Fishial manque).
        self._start_draft_fishial(box)

    @Property(bool, notify=draftChanged)
    def draftActive(self):
        """Une fiche est ouverte pour un cadre encore absent de la base."""
        return self._draft_active

    @Property(str, notify=draftChanged)
    def draftTaxonOrigin(self):
        return self._draft_taxon_origin

    def _taxon_display(self, scientific: str, rank: str) -> str:
        sci = (scientific or "").strip()
        if not sci or not self._taxon_index:
            return sci
        key = sci.lower()
        for node in self._taxon_index.get("nodes", {}).values():
            if node.get("rank") != rank:
                continue
            if (node.get("scientific_name") or "").strip().lower() == key:
                return self._node_label(node)
        return sci

    def _rank_edit_text(self, data: dict, key: str, rank: str) -> str:
        """Texte du champ : le taxon, ou NA si la ligne a ete validee sans lui."""
        text = self._taxon_display(data.get(key, "") or "", rank)
        if text:
            return text
        if data.get(f"{key}_is_na") is True:
            return NA_LABEL
        return (
            NA_LABEL
            if str(data.get("identification_status", "")) == "unidentifiable"
            else ""
        )

    @Slot(int)
    def loadRegistryRow(self, row: int):
        data = self._registry.row_at(row)
        if not data:
            return
        self._select_observation_data(data, row)

    def _select_observation_data(self, data: dict, row: int = -1) -> None:
        """Unique point d'entrée d'une sélection et de son aperçu Fishial."""
        # « Sélection retirée » ne vaut plus dès qu'un poisson est ouvert
        # (captures du 07/12/2026 : la vue le disait, fiche ouverte) : la
        # ligne dit le poisson ouvert (vide, elle laissait voir un ancien
        # message de la vue).
        selection_was_cleared = self._status in SELECTION_CLEARED_TEXTS
        # Ouvrir une ligne deja enregistree ferme la fiche en cours : les deux
        # modes partagent les memes champs, ils ne peuvent pas coexister.
        self._clear_draft()
        next_ann_id = str(data.get("ann_id", ""))
        if self._selected_ann_id != next_ann_id:
            self._invalidate_pending_stereo_measure()
            self.selectBoxIndex(-1)
        self._selected_ann_id = next_ann_id
        self.selectedAnnIdChanged.emit()
        # Ses points sont les siens : ceux d'un autre poisson, ou posés sans
        # poisson ouvert, ne lui sont jamais attribués en silence.
        self._release_points(self._fish_key())
        self._remember_selected_row(data, row)
        if selection_was_cleared:
            self._set_status(f"{self._selected_label} · image {self._selected_frame_index}")
        self.editFamily = self._rank_edit_text(data, "family", "family")
        self.editGenus = self._rank_edit_text(data, "genus", "genus")
        self.editSpecies = self._rank_edit_text(data, "species", "species")
        self._reset_taxon_touched()
        mm = data.get("measurement_mm")
        self._edit_measurement_mm = float(mm) if mm is not None else 0.0
        self.editMeasurementMmChanged.emit()
        self._rebuild_taxon_option_lists()
        tid = data.get("track_id")
        if tid is not None:
            self.selectedTrackLabel = str(tid)
        self._snapshot_row_state()
        self._set_selected_measure_check(data)
        self.refreshFishialSessionPreview()

    @Property(int, notify=selectedObservationChanged)
    def selectedFrameIndex(self):
        return self._selected_frame_index

    @Property(str, notify=selectedObservationChanged)
    def selectedLabel(self):
        return self._selected_label

    @Property(int, notify=selectedObservationChanged)
    def selectedRegistryRow(self):
        return self._selected_registry_row

    # Statuts d'identification tels qu'affiches : la base parle anglais, l'UI
    # parle francais et dit ce que le mot veut dire.
    _STATUS_LABELS = {
        "unreviewed": "Non relu",
        "identified": "Identifié",
        "ambiguous": "Ambigu",
        "unidentifiable": "Non identifiable",
    }

    @Property(str, notify=selectedObservationChanged)
    def selectedIdentificationStatus(self):
        """Statut de relecture de la ligne selectionnee, en clair."""
        status = str(self._selected_row_data.get("identification_status") or "")
        if not status and self._selected_row_data:
            try:
                from src.annodb.identification import is_authoritative_identification

                class _RowView:
                    pass

                view = _RowView()
                for key in ("taxon_node_id", "identification_status", "source"):
                    setattr(view, key, self._selected_row_data.get(key))
                if is_authoritative_identification(view):
                    return "Identifié (legacy)"
            except ImportError:
                pass
        return self._STATUS_LABELS.get(status, "")

    @Property(str, notify=selectedObservationChanged)
    def selectedProvenance(self):
        """Origine de la boite : modele + seuil, ou saisie manuelle.

        Cette ligne survit a la validation : c'est tout l'interet de la
        provenance immuable par ajout.
        """
        data = self._selected_row_data
        if not data:
            return ""
        parts: list[str] = []
        model = str(data.get("model_id") or "")
        if model:
            conf = data.get("confidence")
            threshold = data.get("model_conf_threshold")
            detail = f"modèle « {model} »"
            if conf:
                detail += f", confiance {float(conf):.2f}"
            if threshold:
                detail += f" (seuil {float(threshold):.2f})"
            parts.append(detail)
        elif str(data.get("source") or "") == "manual":
            parts.append("boîte tracée à la main")
        reviewer = str(data.get("reviewed_by") or "")
        if reviewer:
            parts.append(f"relu par {reviewer}")
        return " · ".join(parts)

    @staticmethod
    def _observation_label(data: dict) -> str:
        for key in ("species", "genus", "family"):
            value = (data.get(key) or "").strip()
            if value:
                return value
        # Sans taxon : les deux états de l'application, nommés comme la fiche,
        # le registre et les exports (identification_state) ; c'est ce nom
        # qui s'affiche sur le cadre du poisson et dans la bulle de la vue.
        if str(data.get("identification_status", "")) == "unidentifiable" or any(
            data.get(f"{rank}_is_na") is True for rank in ("family", "genus", "species")
        ):
            return DataController._STATUS_LABELS["unidentifiable"]
        return TO_IDENTIFY_TEXT[:1].upper() + TO_IDENTIFY_TEXT[1:]

    def _box_label(self, data: dict) -> str:
        """Nom du poisson ouvert, pour son étiquette sur l'image. Son numéro
        du registre (lot R) est posé devant par l'image elle-même, comme sur
        tout cadre enregistré (lot U) : « 2 · chirurgien brun », jamais
        « 2 · 2 »."""
        return self._observation_label(data)

    def _remember_selected_row(self, data: dict, row: int = -1) -> None:
        self._selected_row_data = dict(data)
        self.behaviorFlagChanged.emit()
        self.selectedEventsChanged.emit()
        # Affichage en index absolu, comme partout ailleurs.
        _timeline, frame, _warning = self._timeline_index_for_row(data)
        label = self._observation_label(data)
        if (
            frame == self._selected_frame_index
            and label == self._selected_label
            and row == self._selected_registry_row
        ):
            return
        self._selected_frame_index = frame
        self._selected_label = label
        self._selected_registry_row = row
        self.selectedObservationChanged.emit()

    def _clear_selected_row(self) -> None:
        self._invalidate_pending_stereo_measure()
        if self._selected_ann_id:
            self._selected_ann_id = ""
            self.selectedAnnIdChanged.emit()
            # Sans ce recalcul, le verrou « identification non enregistrée »
            # restait arme alors qu'il ne designait plus aucune ligne : plus
            # aucun ajout n'etait possible jusqu'au redemarrage.
            self._recompute_row_dirty()
        self._selected_row_data = {}
        self.behaviorFlagChanged.emit()
        self.selectedEventsChanged.emit()
        self._fishial_generation += 1
        self._fishial_session_state = "idle"
        self._fishial_preview_state = "idle"
        self._fishial_session_result = {}
        self.fishialSessionChanged.emit()
        if self._selected_frame_index == -1 and not self._selected_label:
            return
        self._selected_frame_index = -1
        self._selected_label = ""
        self._selected_registry_row = -1
        self.selectedObservationChanged.emit()

    def _bbox_pixels(self, geom: dict) -> tuple[float, float, float, float] | None:
        """Geometrie base -> bbox pixels de l'image affichee.

        Les champs declares (`units`, `ref_width`, `ref_height`) priment ; le
        reniflage de magnitude ne sert plus qu'aux lignes historiques.
        """
        if not geom:
            return None
        width = float(self._measure.frameWidth or 0)
        height = float(self._measure.frameHeight or 0)

        if "units" in geom:
            ref_w = float(geom.get("ref_width") or 0) or width
            ref_h = float(geom.get("ref_height") or 0) or height
            if "x_min" in geom:
                x1, y1 = float(geom["x_min"]), float(geom["y_min"])
                x2, y2 = float(geom["x_max"]), float(geom["y_max"])
            elif "cx" in geom:
                cx, cy = float(geom["cx"]), float(geom["cy"])
                bw, bh = float(geom.get("w", 0.0)), float(geom.get("h", 0.0))
                x1, y1, x2, y2 = cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2
            else:
                return None
            if geom.get("units") == "normalized":
                if width <= 0 or height <= 0:
                    return None
                return (x1 * width, y1 * height, x2 * width, y2 * height)
            if ref_w > 0 and width > 0 and abs(ref_w - width) > 0.5:
                # Boite tracee sur une image d'une autre taille : on remet a
                # l'echelle plutot que d'afficher un cadre decale.
                sx, sy = width / ref_w, height / (ref_h or height)
                return (x1 * sx, y1 * sy, x2 * sx, y2 * sy)
            return (x1, y1, x2, y2)

        if "x_min" in geom:
            return (
                float(geom["x_min"]),
                float(geom["y_min"]),
                float(geom["x_max"]),
                float(geom["y_max"]),
            )
        if "cx" not in geom:
            return None
        cx = float(geom.get("cx", 0.0))
        cy = float(geom.get("cy", 0.0))
        bw = float(geom.get("w", 0.0))
        bh = float(geom.get("h", 0.0))
        if geom.get("normalized", True):
            if width <= 0 or height <= 0:
                return None
            cx, cy, bw, bh = cx * width, cy * height, bw * width, bh * height
        return (cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)

    def _timeline_offset(self) -> int | None:
        """Decalage timeline -> absolu, mis en cache.

        L'offset **fige** sur la session de ce media prime : c'est celui avec
        lequel ses lignes ont ete ecrites. A defaut seulement, on relit le
        sync_frames.npy courant - qui peut decrire une autre synchro.
        """
        if self._frame_offset_cached is not False:
            return self._frame_offset_cached
        try:
            import fish_annotate as fa

            self._ensure_fv()
            self._frame_offset_cached = fa.timeline_frame_offset(self._media_id or None)
        except Exception as exc:
            self._logs.append(f"[!] Offset de synchro : {exc}")
            self._frame_offset_cached = None
        return self._frame_offset_cached

    def _timeline_index_for_row(self, data: dict) -> tuple[int | None, int, str]:
        """(index timeline, index absolu, avertissement) d'une ligne du registre.

        Les lignes recentes sont en index absolu ; les lignes historiques sont
        converties via l'offset de sync, et signalees quand elles ne le sont
        pas - jamais rejouees en silence sur la mauvaise image.
        """
        stored = int(data.get("frame_index") or 0)
        row_ref = str(data.get("frame_ref") or FRAME_REF_TIMELINE_LEGACY)
        if row_ref == FRAME_REF_ABSOLUTE:
            return self._measure.alignedIndexFromLeftAbs(stored), stored, ""
        offset = self._timeline_offset()
        abs_frame = None if offset is None else stored + offset
        if abs_frame is None:
            return None, stored, "index historique non convertible (sync absente)"
        return (
            self._measure.alignedIndexFromLeftAbs(abs_frame),
            abs_frame,
            "index historique converti",
        )

    def saved_boxes_for_current_media(self) -> list[dict]:
        """Cadres des poissons du registre filmés par la vidéo gauche ouverte.

        Un élément par observation : ``ann_id``, ``frame_abs`` (image absolue
        du fichier), ``x1..y2`` (pixels de l'image affichée, comme le cadre
        surligné depuis le registre), ``label``, ``track_id``,
        ``db_track_id``. Le registre couvre toute la session : seules les
        lignes de cette vidéo sont rendues, et jamais une ligne historique
        dont l'image ne peut pas être retrouvée.
        """
        path = str(self._measure.leftVideo or "")
        if not path or int(self._measure.frameCount or 0) <= 0:
            return []
        media_id = self._media_id
        try:
            wanted_path = os.path.normcase(os.path.abspath(path))
        except (OSError, ValueError):
            wanted_path = ""
        out: list[dict] = []
        for i in range(self._registry.rowCount()):
            row = self._registry.row_at(i) or {}
            row_media = str(row.get("media_id") or "")
            if media_id and row_media:
                if row_media != media_id:
                    continue
            else:
                try:
                    row_path = os.path.normcase(os.path.abspath(str(row.get("media_path") or "")))
                except (OSError, ValueError):
                    continue
                if not wanted_path or row_path != wanted_path:
                    continue
            timeline_idx, abs_frame, _warning = self._timeline_index_for_row(row)
            if timeline_idx is None:
                continue
            box = self._bbox_pixels(row.get("geometry") or {})
            if box is None:
                continue
            external = row.get("external_track_id")
            out.append({
                "ann_id": str(row.get("ann_id") or ""),
                "frame_abs": int(abs_frame),
                "x1": box[0], "y1": box[1], "x2": box[2], "y2": box[3],
                "label": str(
                    row.get("species") or row.get("genus") or row.get("family") or ""
                ),
                "track_id": int(external) if external is not None else -1,
                "db_track_id": str(row.get("track_id") or ""),
            })
        return out

    def _focus_observation(self, data: dict) -> None:
        label = self._observation_label(data)
        row_media_id = str(data.get("media_id") or "")
        current_media_id = self._media_id
        if row_media_id and not current_media_id and self._measure.leftVideo:
            try:
                import fish_annotate as fa

                self._ensure_fv()
                current_media_id = str(
                    fa.resolve_media_id(self._measure.leftVideo, create=False) or ""
                )
            except Exception:
                current_media_id = ""
        different_media = bool(
            row_media_id and current_media_id and row_media_id != current_media_id
        )
        if row_media_id and not current_media_id:
            current_name = Path(self._measure.leftVideo or "").name
            row_name = str(data.get("media_name") or "")
            different_media = bool(
                row_name and current_name and row_name != current_name
            )
        if different_media:
            self._set_status(
                f"{label} appartient à « {data.get('media_name') or 'une autre vidéo'} ». "
                "Chargez cette vidéo depuis la session pour l'afficher."
            )
            return
        timeline_idx, abs_frame, warning = self._timeline_index_for_row(data)
        note = f" · {warning}" if warning else ""
        if self._measure.frameCount <= 0:
            self._set_status(
                f"{label} · image {abs_frame} · chargez les vidéos pour l'afficher{note}"
            )
            return
        if timeline_idx is None:
            self._set_status(f"{label} · image {abs_frame} · {warning}")
            self._logs.append(f"[!] {label} : {warning}")
            return
        if self._measure.playing:
            self._measure.togglePlay()
        self._measure.frameIndex = timeline_idx
        # La timeline peut etre plus courte que la session d'origine (setter borne l'index).
        reached = self._measure.frameIndex
        reached_abs = self._measure.leftAbsFrameAt(reached)
        box = self._bbox_pixels(data.get("geometry") or {})
        if self._fish is None or box is None:
            self._set_status(f"{label} · image {abs_frame} (cadre non enregistré){note}")
            return
        self._fish.focusAnnotationBox(
            str(data.get("ann_id", "")), reached, box[0], box[1], box[2], box[3],
            self._box_label(data),
        )
        if reached_abs != abs_frame:
            self._set_status(
                f"{label} · image {abs_frame} hors de la frise, affichée à {reached_abs}{note}"
            )
            return
        mm = data.get("measurement_mm")
        suffix = f" · {decimal(mm, 1)} mm" if mm else ""
        if mm:
            from src.backend.measure_service import stored_measurement_doubt

            # Même règle que la fiche et le registre : une longueur douteuse
            # non confirmée ne s'affiche jamais seule.
            if stored_measurement_doubt(mm, data.get("measurement_check")).get("doubtful"):
                suffix += ", longueur douteuse"
        self._set_status(f"{label} · image {abs_frame}{suffix}{note}")

    @Slot(int)
    def focusRegistryRow(self, row: int):
        """Clic registre : selection + retour a la frame + surbrillance de la bbox."""
        data = self._registry.row_at(row)
        if not data:
            return
        ann_id = str(data.get("ann_id", "") or "")
        if ann_id != self._selected_ann_id and not self._ask_before_leaving(
            lambda: self.focusObservationById(ann_id), "ouvrir ce poisson du registre",
        ):
            return
        self.loadRegistryRow(row)
        # La ligne et sa fiche s'affichent d'abord ; l'image du poisson est
        # décodée ensuite (0,3 à 0,6 s sur le fil de l'interface, 17/12/2026).
        after_paint = getattr(self.parent(), "after_paint", None)
        if not callable(after_paint):
            self._focus_observation(data)
            return

        def show_frame() -> None:
            # Une autre ligne a été choisie entre-temps : elle a la sienne.
            if self._selected_ann_id == ann_id:
                self._focus_observation(data)

        after_paint(show_frame)

    @Slot()
    def focusSelectedObservation(self):
        if self._selected_row_data:
            self._focus_observation(self._selected_row_data)

    def _resync_selected_registry_row(self) -> None:
        """Le rechargement du registre peut deplacer la ligne selectionnee."""
        idx = self._registry_index_by_ann_id(self._selected_ann_id)
        if idx < 0:
            if self._selected_registry_row != -1:
                self._selected_registry_row = -1
                self.selectedObservationChanged.emit()
            return
        row = self._registry.row_at(idx)
        if row:
            self._remember_selected_row(row, idx)

    def _registry_index_by_ann_id(self, ann_id: str) -> int:
        if not ann_id:
            return -1
        for i in range(self._registry.rowCount()):
            row = self._registry.row_at(i)
            if row and str(row.get("ann_id")) == ann_id:
                return i
        return -1

    def observation_frame_ready(self, ann_id: str) -> bool:
        """L'image de ce poisson est-elle décodée (paire rectifiée en cache) ?

        Non : elle est lue dans un fil à part (`MeasureController.prefetch_rectified`)
        et « Ouvrir dans la vidéo » attend sa minuterie, au lieu de décoder
        sur le fil de l'interface. Oui aussi quand rien n'est à attendre
        (poisson hors du registre, pas de vidéo, image hors de la frise)."""
        idx = self._registry_index_by_ann_id((ann_id or "").strip())
        if idx < 0 or self._measure.frameCount <= 0:
            return True
        try:
            timeline_idx, _abs, _warning = self._timeline_index_for_row(self._registry.row_at(idx))
        except Exception:  # noqa: BLE001 - la suite dira ce qui ne va pas
            return True
        prefetch = getattr(self._measure, "prefetch_rectified", None)
        if timeline_idx is None or not callable(prefetch):
            return True
        return bool(prefetch(int(timeline_idx)))

    @Slot(str, result=bool)
    def focusObservationById(self, ann_id: str) -> bool:
        idx = self._registry_index_by_ann_id((ann_id or "").strip())
        if idx < 0:
            return False
        self.focusRegistryRow(idx)
        return True

    def focus_observation_row(self, data: dict) -> None:
        """Observation venant de l'explorateur global (hors registre de la session)."""
        ann_id = str(data.get("ann_id", "") or "")
        if ann_id != self._selected_ann_id and not self._ask_before_leaving(
            lambda: self.focus_observation_row(data), "ouvrir ce poisson",
        ):
            return
        self._select_observation_data(data)
        self._focus_observation(data)

    @Slot()
    def refreshAll(self):
        for step in self.refresh_steps():
            step()

    def refresh_steps(self, stats_wait: bool = True) -> list:
        """Les relectures de `refreshAll`, dans l'ordre, chacune sous 0,1 s :
        l'entrée dans Données les fait une par tour de boucle (l'écran reste
        vivant). ``stats_wait=False`` : le bilan de la session se lit dans un
        fil."""
        def rest() -> None:
            self.refreshGallery()
            self._refresh_registry_total()
            self._refresh_session_stats(wait=stats_wait)
            self.loadFishialSettings()
            self.loadEventTypes()
            self._emit_grazing_overlay()

        return [self.refreshRegistry, self.refreshGrazing, rest]

    @Slot()
    def resetForNewSession(self):
        """Réinitialise uniquement l'affichage, jamais la base locale."""
        self._clear_draft()
        self._clear_selected_row()
        self.selectBoxIndex(-1)
        self.selectedTrackLabel = ""
        if self._fish is not None:
            self._fish.clearFocusBox()
        self._media_id = ""
        self._session_id = ""
        self._frame_offset_cached = False
        self._registry.set_rows([])
        self._grazing.set_rows([])
        self._refresh_registry_stats([])
        self._frame_ai_count = 0
        self._frame_manual_count = 0
        self._frame_count_validated = False
        self._set_frame_count_current(False)
        self._current_frame_index = 0
        self._session_max_fish = None
        self._session_stats_summary = ""
        self._session_grazing_count = 0
        self._session_has_tracking = False
        self._session_flag_count = 0
        self._session_flagged_count = 0
        self._session_flag_summary = ""
        self._session_tracked_count = 0
        self.mediaIdChanged.emit()
        self.sessionIdChanged.emit()
        self.registryChanged.emit()
        self.grazingOverlayChanged.emit()
        self.frameAiCountChanged.emit()
        self.frameManualCountChanged.emit()
        self.frameCountValidatedChanged.emit()
        self.currentFrameIndexChanged.emit()
        self.sessionMaxVisibleFishChanged.emit()
        self.sessionStatsSummaryChanged.emit()
        self.sessionRegistryStatsChanged.emit()
        self._set_status("Nouvelle session - chargez une première paire de vidéos")

    @Slot()
    def reloadImportedFishial(self):
        """Le processus d'import a enrichi la base : oublier aussi le cache IA."""
        import fishial_gallery

        fishial_gallery.invalidate_cache()
        self._taxonomy_stale = True
        self._ensure_taxonomy_now()
        self.refreshGallery()

    @Slot()
    def refreshGallery(self):
        if not self._db_ok:
            self._gallery.set_rows([])
            self.galleryChanged.emit()
            return
        try:
            import fish_db_stats as fdb

            self._ensure_fv()
            # Bibliothèque de tout le PC : elle agrège toutes les sessions et
            # ne change pas quand on ouvre une autre vidéo ou un autre site.
            rows = fdb.list_species_summary(site=None)
            self._gallery.set_rows(rows)
            self.galleryChanged.emit()
        except Exception as exc:
            self._logs.append(f"[!] Galerie : {exc}")
            self._gallery.set_rows([])
            self.galleryChanged.emit()

    @Slot()
    def refreshRegistry(self):
        if not self._db_ok:
            self._registry.set_rows([])
            self._refresh_registry_stats([])
            return
        try:
            import fish_annotate as fa

            self._ensure_fv()
            rows = fa.list_observations(
                capture_session_id=self._session_id or None,
                media_path=(self._measure.leftVideo or None) if not self._session_id else None,
            )
            self._registry.set_rows(rows)
            self._refresh_registry_stats(rows)
            self._resync_selected_registry_row()
            # Le total en base suit la liste qu'il résume : sans cela, il
            # restait à 0 après une relance tant que la page Données
            # n'avait pas été ouverte (recette du 29/11/2026).
            self._refresh_registry_total()
            self.registryChanged.emit()
            # Le registre dit déjà son compte : plus de message (lot R).
            self._set_status("")
        except Exception as exc:
            self._logs.append(f"[!] Registre : {exc}")
            self._registry.set_rows([])
            self._refresh_registry_stats([])

    @Slot()
    def refreshGrazing(self):
        path = self._measure.leftVideo
        if not path or not self._db_ok:
            self._grazing.set_rows([])
            self.refreshBehaviorPoints()
            self.selectedEventsChanged.emit()
            self._emit_grazing_overlay()
            return
        try:
            import fish_annotate as fa

            self._ensure_fv()
            rows = fa.list_grazing_intervals(path)
            self._grazing.set_rows(rows)
            self.refreshBehaviorPoints()
            self.selectedEventsChanged.emit()
            self._emit_grazing_overlay()
        except Exception as exc:
            self._logs.append(f"[!] Broute : {exc}")
            self._grazing.set_rows([])
            self.selectedEventsChanged.emit()

    @Slot()
    def refreshBehaviorPoints(self):
        """Relit les marqueurs ponctuels de la video - la source des bouchees.

        Branche sur `Pecks.markersChanged` par `AppController` : sans cela, la
        pastille de la fiche resterait sur le compte d'avant la derniere
        bouchee posee, alors que le bandeau, lui, se remet a jour.
        """
        path = self._measure.leftVideo
        if not path or not self._db_ok:
            if self._behavior_points:
                self._behavior_points = []
                self.selectedEventsChanged.emit()
            return
        try:
            import fish_annotate as fa

            self._ensure_fv()
            rows = fa.list_behavior_points(path)
        except Exception as exc:
            self._logs.append(f"[!] Bouchées : {exc}")
            rows = []
        changed = rows != self._behavior_points
        self._behavior_points = rows
        if changed:
            self.refreshRegistry()
        self.selectedEventsChanged.emit()

    @Slot()
    def addObservationFromSelectedBox(self):
        if self._measure.playing:
            self._set_status("Mettez la lecture en pause pour ajouter un poisson")
            return
        if self._fish is None:
            self._set_status("Controleur IA indisponible")
            return
        count = int(self._fish.lastBoxCount)
        if count <= 0:
            self.selectBoxIndex(-1)
            self._set_status("Encadrez ou détectez d'abord un poisson")
            return
        index = self._selected_box_index
        if index < 0 and count == 1:
            # Un seul choix possible : le sélectionner ici rend le bouton
            # déterministe, y compris après une détection IA sans clic préalable.
            index = 0
            self.selectBoxIndex(index)
        if index < 0 or index >= count:
            self.selectBoxIndex(-1)
            self._set_status(
                "Plusieurs cadres : choisissez le poisson dans « Cadre à ajouter »"
            )
            return
        self._add_observation_at_index(index)

    @Slot(int)
    def addObservationAtBoxIndex(self, box_index: int):
        if self._measure.playing:
            self._set_status("Mettez en pause pour annoter (clic droit)")
            return
        if not self._db_ok:
            self._ensure_fv()
            self._db_ok = self._check_db()
            if self._db_ok:
                self.dbAvailableChanged.emit()
                self._ensure_taxonomy_now()
        if not self._db_ok:
            self._set_status("Base d'annotations indisponible")
            return
        if box_index < 0:
            return
        self._selected_box_index = box_index
        self.selectedBoxIndexChanged.emit()
        if self._fish is not None:
            self._fish.setSelectedFishIndex(box_index)
        self._set_status("Ajout au registre en cours…")
        self._logs.append(f"Clic droit bbox #{box_index} - enregistrement…")
        self._add_observation_at_index(box_index)

    @Slot()
    def beginDraftFromSelectedBox(self):
        """Ouvre la fiche du cadre courant sans passer par le clic droit."""
        if self._measure.playing:
            self._set_status("Mettez la lecture en pause pour choisir un poisson")
            return
        if self._fish is None:
            self._set_status("Controleur IA indisponible")
            return
        count = int(self._fish.lastBoxCount)
        if count <= 0:
            self.selectBoxIndex(-1)
            self._set_status("Encadrez ou détectez d'abord un poisson")
            return
        index = self._selected_box_index
        if index < 0 and count == 1:
            index = 0
        if index < 0 or index >= count:
            self.selectBoxIndex(-1)
            self._set_status(
                "Plusieurs cadres : choisissez le poisson dans « Cadre à ajouter »"
            )
            return
        self.selectBoxExplicit(index)
        if not self._draft_active and self._selected_ann_id:
            # Ce cadre porte deja une observation : ouvrir une fiche creerait
            # un doublon. Le dire, plutot que de laisser le bouton sans effet
            # visible juste apres un enregistrement.
            self._set_status(
                "Ce poisson est déjà enregistré - corrigez son identification, "
                "ou « Désélectionner » pour passer au suivant"
            )

    def _coarse_rank_refusal(self, family: str, genus: str, species: str) -> str:
        """Refus d'un rang plus large que l'espèce que personne n'a choisi.

        Un poisson « au genre seulement » (ou « à la famille seulement ») ne
        s'écrit que si la personne a choisi ce rang dans cette fiche, ou s'il
        était déjà enregistré tel quel. Sinon c'est une descente silencieuse :
        l'espèce vidée (ou NA) laisse un genre relu de la base ou proposé par
        Fishial (jeu par profil du 07/12 : « Acantharchus, au genre seulement »).
        "" : rien à refuser.
        """
        ranks = [_normalize_rank_text(t) for t in (family, genus, species)]
        texts = ["" if _is_na(t) else t.strip() for t in ranks]
        if texts[2]:
            return ""
        finest = 1 if texts[1] else (0 if texts[0] else -1)
        if finest < 0 or self._taxon_touched[finest]:
            return ""
        # Un texte qui n'est pas celui que la fiche portait vient de la
        # personne (ses champs), même sans frappe relayée.
        shown = (self._edit_family, self._edit_genus, self._edit_species)[finest]
        if _normalize_rank_text(shown).strip().lower() != texts[finest].lower():
            return ""
        if self._selected_ann_id:
            stored = [_normalize_rank_text(t) for t in
                      (self._saved_family, self._saved_genus, self._saved_species)]
            stored_texts = ["" if _is_na(t) else t.strip() for t in stored]
            stored_finest = 2 if stored_texts[2] else (1 if stored_texts[1] else (0 if stored_texts[0] else -1))
            if stored_finest == finest and stored_texts[finest].lower() == texts[finest].lower():
                return ""  # déjà enregistré à ce rang : rien ne descend
        return COARSE_RANK_REFUSAL[finest].format(name=texts[finest])

    @Slot(str, str, str)
    def saveFish(self, family: str, genus: str, species: str):
        """Enregistre la fiche courante, nouvelle ou deja existante."""
        if not self._db_ok:
            self._set_status("Base d'annotations indisponible")
            return
        if self._busy:
            self._set_status("Un enregistrement est déjà en cours")
            return
        if self._measure.playing:
            self._set_status("Mettez la lecture en pause pour enregistrer le poisson")
            return
        if self._measure_doubt_waiting():
            self._set_status(
                "Longueur douteuse : reprenez les points, ou confirmez-la dans la fiche "
                "(« Enregistrer quand même »)")
            self.measureDoubtChanged.emit()
            return
        refusal = self._coarse_rank_refusal(family, genus, species)
        if refusal:
            # Rien n'est écrit : le genre (ou la famille) seul n'a été choisi
            # par personne. Le message dit le geste qui le confirme.
            self._set_status(refusal)
            notify = getattr(self._measure, "notify", None)
            if callable(notify):
                from src.controllers.notices import NOTICE_WARNING

                notify(NOTICE_WARNING, refusal)
            return
        if self._draft_active:
            if any(str(t).strip() for t in (family, genus, species)):
                # Un conflit (NA au-dessus d'un rang précis) se dit AVANT
                # d'écrire la ligne, pas après.
                _kwargs, _texts, refusal = self._identification_kwargs(family, genus, species)
                if refusal:
                    self._set_status(refusal)
                    self._logs.append(f"[!] {refusal}")
                    return
            self.editFamily = _normalize_rank_text(family)
            self.editGenus = _normalize_rank_text(genus)
            self.editSpecies = _normalize_rank_text(species)
            self.saveDraftObservation()
        elif self._selected_ann_id:
            if not any(str(value).strip() for value in (family, genus, species)) and not self._row_dirty:
                self._set_status("Poisson déjà enregistré, identification à faire")
                self._clear_saved_measurement_handles()
                return
            saved_id = self._selected_ann_id
            if self._save_selected_row(family, genus, species):
                self._emit_fish_saved(saved_id, self._saved_notice(), created=False)
        else:
            self._set_status("Sélectionnez le poisson pour ouvrir sa fiche")

    @Slot()
    def saveDraftObservation(self):
        """Le geste unique : ecrit la ligne AVEC son taxon et sa longueur.

        L'ancien ordre creait la ligne d'abord et n'identifiait qu'ensuite,
        en deux boutons. Ici « Enregistrer le poisson » commit l'observation,
        puis pose immediatement l'identification affichee (donc relue par un
        humain, qui l'avait sous les yeux) et la longueur du brouillon.
        """
        if not self._draft_active:
            self._set_status(
                "Clic droit sur le cadre du poisson pour ouvrir sa fiche"
            )
            return
        index = int(self._draft_target.get("box_index", -1))
        count = int(self._fish.lastBoxCount) if self._fish is not None else 0
        if index < 0 or index >= count:
            self._clear_draft()
            self._set_status(
                "Le cadre de la fiche n'existe plus - resélectionnez le poisson"
            )
            return
        self._add_observation_at_index(
            index, (self._edit_family, self._edit_genus, self._edit_species),
        )

    @Slot()
    def clearDraftMeasurement(self):
        """Oublie la longueur de la fiche en cours et les points A / B.

        Ne touche jamais une ligne deja enregistree : la longueur d'une
        observation en base se corrige en remesurant, pas en l'effacant depuis
        un bouton de brouillon.
        """
        if not self._draft_active:
            self._set_status("Aucune fiche ouverte - rien à retirer")
            return
        self._invalidate_pending_stereo_measure()
        if self._edit_measurement_mm:
            self._edit_measurement_mm = 0.0
            self.editMeasurementMmChanged.emit()
        self._snapshot_row_state()
        clear_points = getattr(self._measure, "clearPoints", None)
        if callable(clear_points):
            clear_points()
        self._set_status("Longueur retirée de la fiche - « Mesurer » pour recommencer")

    def _clear_saved_measurement_handles(self):
        """Retire les points de travail après succès, sans effacer la longueur enregistrée."""
        clear_points = getattr(self._measure, "clearPoints", None)
        if callable(clear_points):
            clear_points()

    @Slot()
    def clearSelection(self):
        """Referme la fiche : ni ligne, ni cadre, ni mesure a l'ecran.

        C'est la sortie demandee apres un enregistrement : le poisson suivant
        ne doit hériter ni du taxon, ni des points A/B du precedent.

        Échap y mène aussi : une fiche qui porte un travail non enregistré
        demande d'abord quoi en faire (Échap sur la question l'annule).
        Après un enregistrement demandé par cette question, le geste qui
        attendait reprend ici.
        """
        resume = self._leave_ask if self._leave_ask.get("saved") else {}
        just_saved = bool(self._just_saved_ann_id) and self._just_saved_ann_id == self._selected_ann_id
        self._just_saved_ann_id = ""
        if (not resume and not just_saved
                and not self._ask_before_leaving(None, "fermer la fiche", close=True)):
            return
        self._close_fiche()
        if resume:
            self._resume_leave(resume)

    @Slot()
    def abandonFiche(self):
        """« Fermer la fiche sans enregistrer » : le geste dit déjà ce qu'il fait."""
        self._drop_leave_ask()
        self._close_fiche()

    def _close_fiche(self) -> None:
        was_dirty = self._row_dirty
        self._clear_draft()
        self._clear_selected_row()
        if self._fish is not None:
            self._fish.clearFocusBox()
        self.selectBoxIndex(-1)
        self.editFamily = ""
        self.editGenus = ""
        self.editSpecies = ""
        self._reset_taxon_touched()
        if self._edit_measurement_mm:
            self._edit_measurement_mm = 0.0
            self.editMeasurementMmChanged.emit()
        self._rebuild_taxon_option_lists()
        self._snapshot_row_state()
        clear_points = getattr(self._measure, "clearPoints", None)
        if callable(clear_points):
            clear_points()
        self._set_status(
            SELECTION_CLEARED_TEXTS[1] if was_dirty else SELECTION_CLEARED_TEXTS[0]
        )
        self.selectionCleared.emit()

    def _add_observation_at_index(
        self, idx: int, identification: tuple[str, str, str] | None = None,
    ):
        # Tous les appelants (bouton, clic droit et Python) passent ici : le
        # verrou est donc acquis une seule fois, avant tout lancement de worker.
        #
        # `identification` porte le taxon affiche dans le brouillon. Il voyage
        # avec le payload pour que `_finish_observation_added` sache qu'il ne
        # doit PAS le remplacer par la proposition relue sur la nouvelle ligne.
        #
        # Ajouter une ligne selectionne la NOUVELLE observation et repeuple les
        # champs de taxon depuis celle-ci (voir _finish_observation_added) : une
        # saisie non enregistree serait donc effacee sans un mot, remplacee par
        # la proposition du modele. On refuse plutot, et l'utilisateur tranche.
        if self._row_dirty:
            self._set_status(
                "Identification non enregistrée sur la ligne sélectionnée - "
                "validez-la ou annulez avant d'ajouter un autre poisson"
            )
            return
        if self._busy:
            self._set_status("Un enregistrement est déjà en cours")
            return
        if not self._db_ok:
            self._set_status("Base indisponible")
            return
        if self._fish is None:
            self._set_status("Controleur IA indisponible")
            return
        path = self._measure.leftVideo
        if not path:
            self._set_status("Chargez une vidéo")
            return
        box = self._fish.lastBoxAtIndex(idx)
        if not box:
            self._set_status("Cadre introuvable : lancez d'abord la détection")
            return
        manual = bool(self._fish.isManualBoxIndex(idx))
        # L'UI travaille en index timeline ; la base, elle, ne stocke plus que
        # l'index ABSOLU du fichier source - le meme referentiel que les pistes.
        timeline_index = self._measure.frameIndex
        abs_frame = self._measure.leftAbsFrameAt(timeline_index)
        try:
            raw = self._enrich_observation_raw(
                {
                    "x1": float(box.get("x1", 0)),
                    "y1": float(box.get("y1", 0)),
                    "x2": float(box.get("x2", 0)),
                    "y2": float(box.get("y2", 0)),
                    "track_id": box.get("trackId", -1),
                    "db_track_id": box.get("dbTrackId", ""),
                    "cls_name": box.get("clsName", "fish"),
                    "species_name": box.get("speciesName", ""),
                    "species_conf": box.get("speciesConf", 0),
                    "conf": box.get("conf", 0),
                },
                timeline_index,
                manual,
            )
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] {exc}")
            return
        if identification is not None and not any(str(t).strip() for t in identification):
            # « Enregistrer sans espèce » : la proposition du modèle n'est pas
            # écrite comme taxon du poisson (recette du 30/11 : « Diplodus, au
            # genre seulement »). Il reste « non identifié », à identifier.
            raw["species_name"] = ""
            raw.pop("taxon_node_id", None)
            if isinstance(raw.get("_deferred"), dict):
                raw["_deferred"]["gallery"] = False
        # Ajout sans fiche (clic droit) : la proposition de la détection suit
        # la même règle que la fiche (`proposal_goes_in_field`).
        detector_in_field = True
        if identification is None and not manual:
            species_ia = str(raw.get("species_name") or "").strip()
            if species_ia and not str(box.get("identificationSource") or ""):
                if not proposal_goes_in_field(PROPOSAL_FISHIAL, float(raw.get("species_conf") or 0.0)):
                    raw["species_name"] = ""
                    raw.pop("taxon_node_id", None)
                    if isinstance(raw.get("_deferred"), dict):
                        raw["_deferred"]["gallery"] = False
                    detector_in_field = False
            elif not species_ia:
                detector_in_field = proposal_goes_in_field(PROPOSAL_DETECTOR, float(raw.get("conf") or 0.0))
        pending_measurement = self._pending_measurement_for_box(path, abs_frame, box)
        payload = {
            "path": path,
            "frame_index": abs_frame,
            "timeline_index": timeline_index,
            "manual": manual,
            "raw": raw,
            # Numero ByteTrack + declencheur d'ecriture des pistes en attente :
            # sans eux, l'observation partait sans lien vers sa piste.
            "external_track_id": int(box.get("trackId", -1) or -1),
            "flush_tracks": self._fish.tracking_flusher(),
            # Seuil de confiance effectivement applique a la detection : lu ici,
            # sur le thread UI, ou vit la propriete.
            "model_conf_threshold": (
                None if manual else float(self._fish.confidence)
            ),
            # Une mesure n'est jointe que si elle vise exactement cette vidéo,
            # cette frame absolue et cette bbox. Une valeur globale serait une
            # corruption silencieuse dès qu'un autre poisson est sélectionné.
            "measurement_mm": pending_measurement,
            "measurement_target": (
                dict(self._pending_stereo_target)
                if pending_measurement is not None
                else None
            ),
            "measurement_check": (
                self._confirmed_check() if pending_measurement is not None else {}
            ),
            # Points A et B qui ont donné cette longueur (revoir, recalculer).
            "measurement_points": (
                self._measure_points_for(pending_measurement)
                if pending_measurement is not None else None
            ),
            "identification": (
                tuple(str(text) for text in identification)
                if identification is not None
                else None
            ),
            # Fiche neuve qui s'écrit : sa cible, figée au geste. La fin de
            # l'écriture ne touche la fiche que si c'est encore elle.
            "draft_target": (
                dict(self._draft_target)
                if identification is not None and self._draft_active
                else None
            ),
            "detector_in_field": detector_in_field,
        }
        self._saving_draft_target = payload["draft_target"]
        self._set_busy(True)

        def worker():
            try:
                notes = self._complete_enrichment(payload["raw"])
                result = self._db_add_observation(payload)
                result = dict(
                    result, enrich_notes=notes, draft_target=payload["draft_target"],
                    frozen_mm=payload["measurement_mm"],
                    proposal_in_field=bool(payload["detector_in_field"])
                    or bool(str(payload["raw"].get("species_name") or "").strip()),
                )
                self._observationAdded.emit(result)
            except Exception as exc:
                self._observationFailed.emit(str(exc))

        _start_worker(worker)

    def _enrich_observation_raw(
        self, raw: dict, frame_index: int, manual: bool,
    ) -> dict:
        """Repère et images du poisson - fil de l'interface (accès Qt/OpenCV).

        `frame_index` est ici l'index TIMELINE (celui que comprend le service
        de mesure). L'espace image des coordonnees est deduit de l'image
        reellement utilisee : rectifiee si la calibration a repondu, brute
        sinon - jamais suppose.

        Seule la LECTURE des images reste ici. La copie du poisson, la
        triangulation et la galerie Fishial (130 ms par Ctrl+Entrée sur le fil
        de l'interface, profil du 07/12/2026) passent au fil d'écriture
        (`_complete_enrichment`), sur une copie des images.
        """
        raw = dict(raw)
        # Garder le repère et les images utilisés par la mesure courante.
        # Un rechargement déclencherait une redétection au milieu de
        # l'enregistrement et pourrait détacher la longueur du brouillon.
        rect_l, rect_r, P1, P2 = self._measure.rectified_pair(frame_index)
        crop_source = rect_l
        if rect_l is not None:
            raw["image_space"] = "stereo_rectified_left"
            raw["ref_height"], raw["ref_width"] = int(rect_l.shape[0]), int(rect_l.shape[1])
        else:
            raw["image_space"] = "raw"
            raw["ref_width"] = int(self._measure.frameWidth or 0)
            raw["ref_height"] = int(self._measure.frameHeight or 0)
            raw_pair = getattr(self._measure, "raw_pair", None)
            if callable(raw_pair):
                try:
                    crop_source, _ = raw_pair(frame_index)
                except Exception as exc:
                    # La bbox reste enregistrable si un lecteur ponctuellement
                    # indisponible empêche seulement la copie Fishial.
                    self._logs.append(f"[!] Copie locale du poisson : {exc}")
        stereo = None
        if rect_l is not None and rect_r is not None and P1 is not None and P2 is not None:
            stereo = (rect_l.copy(), rect_r.copy(), P1, P2)
        raw["_deferred"] = {
            "crop_source": crop_source.copy() if crop_source is not None else None,
            "stereo": stereo,
            "gallery": not manual and not raw.get("species_name"),
        }
        return raw

    def _complete_enrichment(self, raw: dict) -> list[str]:
        """Fil d'écriture : copie du poisson, position 3D, galerie Fishial.

        Le crop est conservé immédiatement, même sans calibration : Fishial ne
        dépendra donc plus de la vidéo plusieurs mois plus tard. Rend les
        incidents à écrire au journal (le journal vit sur le fil de
        l'interface : `_finish_observation_added` les y pose).
        """
        notes: list[str] = []
        deferred = raw.pop("_deferred", None) or {}
        crop_source = deferred.get("crop_source")
        if crop_source is not None:
            try:
                import cv2

                h, w = crop_source.shape[:2]
                x1 = max(0, min(w - 1, int(float(raw.get("x1", 0)))))
                y1 = max(0, min(h - 1, int(float(raw.get("y1", 0)))))
                x2 = max(x1 + 1, min(w, int(float(raw.get("x2", 0)))))
                y2 = max(y1 + 1, min(h, int(float(raw.get("y2", 0)))))
                pad_x = int((x2 - x1) * 0.08)
                pad_y = int((y2 - y1) * 0.08)
                crop = crop_source[
                    max(0, y1 - pad_y):min(h, y2 + pad_y),
                    max(0, x1 - pad_x):min(w, x2 + pad_x),
                ]
                ok, encoded = cv2.imencode(
                    ".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 94],
                )
                if ok:
                    raw["_crop_jpeg"] = encoded.tobytes()
            except Exception as exc:
                notes.append(f"[!] Copie locale du poisson : {exc}")
        stereo = deferred.get("stereo")
        if stereo is not None:
            rect_l, rect_r, P1, P2 = stereo
            try:
                self._ensure_repo()
                from stereo_utils import project_boxes_to_right_rect, triangulate_bbox_rect_mm

                right_boxes = project_boxes_to_right_rect([raw], rect_l, rect_r)
                tri = triangulate_bbox_rect_mm(
                    rect_l, rect_r, raw, P1, P2, right_boxes=right_boxes,
                )
                if tri is not None:
                    raw["position_x_mm"] = tri[0]
                    raw["position_y_mm"] = tri[1]
                    raw["position_z_mm"] = tri[2]
            except Exception:
                pass
        if deferred.get("gallery") and not raw.get("species_name") and crop_source is not None:
            try:
                import fishial_gallery as _fg

                res = _fg.classify_with_gallery(crop_source, raw)
                sp = (res.get("species_name") or "").strip()
                tid = (res.get("taxon_node_id") or "").strip()
                source = PROPOSAL_LIBRARY if res.get("gallery_match") else PROPOSAL_FISHIAL
                if sp and proposal_goes_in_field(source, float(res.get("species_conf") or 0.0)):
                    raw["species_name"] = sp
                    if tid:
                        raw["taxon_node_id"] = tid
            except Exception:
                pass
        return notes

    def _resolve_db_track_id(self, payload: dict) -> str:
        """UUID de la piste en base pour cette bbox - thread d'ecriture.

        Le worker de tracking ecrit par lots de 1500 : au moment du clic, la
        piste n'existe generalement pas encore en base et `track_id` restait
        NULL (100 % des lignes a l'audit). On force donc l'ecriture du lot en
        attente, puis on resout le numero ByteTrack en identifiant base.
        """
        import fish_annotate as fa

        existing = str(payload["raw"].get("db_track_id") or "").strip()
        if existing:
            return existing
        external = int(payload.get("external_track_id", -1) or -1)
        flusher = payload.get("flush_tracks")
        if external < 0 or flusher is None:
            return ""
        try:
            if not flusher():
                raise RuntimeError(
                    "Piste en cours d'enregistrement - réessayez dans un instant"
                )
            resolved = fa.resolve_track_db_id(payload["path"], external) or ""
            if not resolved:
                raise RuntimeError(
                    "Piste introuvable après enregistrement - réessayez"
                )
            return resolved
        except Exception as exc:
            self._logs.append(f"[!] Lien observation/piste : {exc}")
            raise

    def _detector_provenance(self) -> dict:
        """Identite du detecteur actif - thread d'ecriture (peut lire les poids).

        Sans elle, impossible de savoir plus tard quel modele avait propose une
        boite, ni de mesurer s'il avait raison.
        """
        try:
            self._ensure_repo()
            import fish_detectors as fd

            return fd.registry().provenance()
        except Exception as exc:
            self._logs.append(f"[!] Provenance du modele : {exc}")
            return {"model_id": None, "model_sha256": None}

    def _db_add_observation(self, payload: dict) -> dict:
        """Insertion DB seule - safe depuis un worker thread (pas d'appels Qt)."""
        import fish_annotate as fa

        self._ensure_fv()
        raw = payload["raw"]
        manual = payload["manual"]
        db_track_id = self._resolve_db_track_id(payload)
        if db_track_id:
            raw["db_track_id"] = db_track_id
        provenance = {} if manual else self._detector_provenance()
        out = fa.add_observation(
            payload["path"],
            payload["frame_index"],
            raw,
            confidence=float(raw.get("conf") or 0) or None,
            track_id=db_track_id or None,
            source="manual" if manual else "model",
            image_space=raw.get("image_space"),
            ref_width=raw.get("ref_width") or None,
            ref_height=raw.get("ref_height") or None,
            frame_ref=FRAME_REF_ABSOLUTE,
            model_id=provenance.get("model_id"),
            model_sha256=provenance.get("model_sha256"),
            model_conf_threshold=payload.get("model_conf_threshold"),
            measurement_mm=payload.get("measurement_mm"),
        )
        if payload.get("measurement_check"):
            fa.set_measurement_check(str(out.get("ann_id", "")), payload["measurement_check"])
            out["measurement_check"] = dict(payload["measurement_check"])
        if payload.get("measurement_points"):
            fa.set_measurement_points(str(out.get("ann_id", "")), payload["measurement_points"])
        crop_bytes = raw.pop("_crop_jpeg", None)
        if crop_bytes:
            try:
                out["crop_path"] = fa.save_annotation_crop(
                    str(out.get("ann_id", "")), crop_bytes,
                )
            except Exception as exc:
                # L'observation est déjà commitée : ne pas faire croire que
                # l'ajout a échoué (et provoquer un doublon au prochain clic).
                out["crop_warning"] = str(exc)
                self._logs.append(f"[!] Copie locale du poisson : {exc}")
        return {
            "out": out,
            "manual": manual,
            "species": raw.get("species_name") or out.get("species") or "?",
            "measurement_target": payload.get("measurement_target"),
            "identification": payload.get("identification"),
        }

    def _finish_identified_draft(self, ann_id: str, identification) -> None:
        """Fin du geste unique, fiche toujours ouverte sur ce poisson (fil de
        l'interface) : le taxon sous les yeux de la personne au geste fait foi.
        L'identification s'écrit avec ces seules valeurs figées ; la longueur
        est déjà partie avec la ligne (`payload["measurement_mm"]`)."""
        self.editFamily = identification[0]
        self.editGenus = identification[1]
        self.editSpecies = identification[2]
        self._clear_draft()
        self._selected_ann_id = ann_id
        ok, texts = self._write_identification(ann_id, *identification)
        status = self._status
        # Une seule relecture du registre, puis la ligne choisie.
        self.refreshRegistry()
        idx = self._registry_index_by_ann_id(ann_id)
        row = self._registry.row_at(idx) if idx >= 0 else None
        if row:
            self._select_observation_data(row, idx)
        if not ok:
            # Refus (conflit NA, base occupée) : la ligne est déjà écrite, elle
            # reste ouverte pour que le message vise le bon poisson.
            self._set_status(status)
            self._logs.append(self._status)
            return
        self.selectedIdentificationChanged.emit()
        self._clear_saved_measurement_handles()
        # Le panneau dit ce qui vient d'être ÉCRIT : la relecture vient d'être
        # posée au nom de l'annotateur.
        self._set_status(self._draft_saved_status(identification))
        self._logs.append(self._status)
        if texts[2]:
            self._learn_in_background(ann_id)
        if row:
            try:
                self._focus_observation(row)
            except Exception as exc:  # noqa: BLE001 - la ligne est écrite
                self._logs.append(f"[!] Focalisation de la nouvelle ligne : {exc}")
        self._emit_fish_saved(ann_id, self._saved_notice())

    def _finish_draft_elsewhere(self, ann_id: str, identification, frozen_mm) -> None:
        """Fin d'écriture d'un poisson que la fiche a quitté : rien que ses
        valeurs figées au geste, et la fiche ouverte (autre poisson) intacte."""
        posed = any(str(t).strip() for t in identification)
        ok, texts = self._write_identification(ann_id, *identification) if posed else (True, ["", "", ""])
        status = self._status
        self.refreshRegistry()
        if not ok:
            self._set_status(status)
            self._logs.append(f"[!] {status}")
            notify = getattr(self._measure, "notify", None)
            if callable(notify):
                from src.controllers.notices import NOTICE_ERROR

                notify(NOTICE_ERROR, status)
            return
        name = next((t for t in (texts[2], texts[1], texts[0]) if t), "")
        if not name and posed:
            name = UNIDENTIFIABLE_TEXT
        cut = name.find(" (")
        name = name[:cut] if cut > 0 and name.endswith(")") else name
        parts = [name or TO_IDENTIFY_TEXT]
        if frozen_mm:
            parts.append(f"{decimal(float(frozen_mm), 1)} mm")
        message = "Poisson enregistré : " + ", ".join(parts)
        self._set_status(message)
        self._logs.append(message)
        if texts[2]:
            self._learn_in_background(ann_id)
        self._emit_fish_saved(ann_id, message)

    def _identification_kwargs(self, family: str, genus: str, species: str):
        """Arguments d'écriture d'une identification, ou le refus en clair.

        Rend (kwargs ou None, textes des rangs, refus). NA vaut saisie : le rang
        est déclaré non identifiable, pas laissé vide. Trois rangs vides
        n'effacent pas une identification en douce."""
        ranks = tuple(_normalize_rank_text(t) for t in (family, genus, species))
        na_flags = [_is_na(t) for t in ranks]
        texts = ["" if na else t.strip() for na, t in zip(na_flags, ranks)]
        if not any(texts) and not any(na_flags):
            return None, texts, EMPTY_IDENTIFICATION_TEXT
        conflict = _na_conflict(na_flags, texts)
        if conflict:
            return None, texts, conflict
        import fish_annotate as fa

        kwargs: dict = {}
        if any(texts):
            kwargs["family_text"] = texts[0]
            kwargs["genus_text"] = texts[1]
            kwargs["species_text"] = texts[2]
        else:
            # Tout en NA : on rattache au noeud « poisson generique » pour
            # que la ligne compte comme validee non identifiee.
            na_id = fa.unidentified_taxon_id()
            if not na_id:
                return None, texts, "Taxon « non identifié » absent de la base"
            kwargs["taxon_node_id"] = na_id
        kwargs["family_is_na"] = na_flags[0]
        kwargs["genus_is_na"] = na_flags[1]
        kwargs["species_is_na"] = na_flags[2]
        return kwargs, texts, ""

    def _write_identification(self, ann_id: str, family: str, genus: str, species: str,
                              **extra) -> tuple[bool, list]:
        """Écrit l'identification de `ann_id` avec ces valeurs, et elles seules
        (plus `extra` : longueur d'une ligne enregistrée). (réussi, textes)."""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            self._ensure_repo()
            kwargs, texts, refusal = self._identification_kwargs(family, genus, species)
            if refusal:
                self._set_status(refusal)
                self._logs.append(f"[!] {refusal}")
                return False, texts
            self._ensure_taxonomy_now()
            fa.update_observation(ann_id, **kwargs, **extra)
            # Relecture seulement si l'enregistrement a pu créer un taxon :
            # un nom déjà au référentiel n'y change rien.
            known = (self._taxon_index or {}).get("by_name", {})
            if any(
                text and fa.parse_taxon_label(text).strip().lower() not in known
                for text in texts
            ):
                self._taxonomy_stale = True
            self._ensure_taxonomy_now()
            return True, texts
        except Exception as exc:
            self._set_status(_friendly_save_error(exc))
            self._logs.append(f"[!] {exc}")
            return False, ["", "", ""]

    def _finish_observation_added(self, result: dict):
        self._set_busy(False)
        for note in result.get("enrich_notes") or ():
            self._logs.append(note)
        out = result.get("out") or {}
        manual = bool(result.get("manual"))
        try:
            # Consommer avant de focaliser la nouvelle ligne : la focalisation
            # peut réaligner la sélection sur une bbox IA proche et changer la
            # cible courante, alors que le payload porte l'identité exacte qui
            # vient d'être commitée.
            self._consume_pending_stereo_measure(result.get("measurement_target"))
            ann_id = str(out.get("ann_id", ""))
            identification = result.get("identification")
            target = result.get("draft_target")
            self._saving_draft_target = None
            if (ann_id and identification is not None and target is not None
                    and not (self._draft_active and self._draft_target == target)):
                # La personne est passée à un autre poisson pendant l'écriture :
                # l'identification figée au geste s'écrit, la fiche ouverte ne
                # bouge pas (revue du 07/12/2026 : la longueur du poisson B
                # s'écrivait sur A, et la fiche de B se fermait).
                self._finish_draft_elsewhere(ann_id, identification, result.get("frozen_mm"))
                return
            if ann_id and identification is not None and any(str(t).strip() for t in identification):
                # Fiche avec une espèce : l'identification s'écrit tout de
                # suite, puis le registre est relu UNE fois (il l'était deux
                # fois, avec la ligne choisie deux fois : 390 ms sur le fil de
                # l'interface après Ctrl+Entrée, profil du 07/12/2026).
                self._finish_identified_draft(ann_id, identification)
                return
            self.refreshRegistry()
            idx = self._registry_index_by_ann_id(ann_id)
            if idx >= 0:
                selected_row = self._registry.row_at(idx) or {}
                self._select_observation_data(selected_row, idx)
                # L'action principale crée une seule observation, puis place
                # immédiatement l'utilisateur sur cette ligne et sa bbox.
                try:
                    self._focus_observation(selected_row)
                except Exception as exc:
                    # La ligne est DÉJÀ commitée. Annoncer un échec d'ajout
                    # ferait cliquer une seconde fois (donc un doublon), et
                    # ferait surtout perdre l'identification du brouillon qui
                    # reste à écrire juste en dessous.
                    self._logs.append(
                        f"[!] Focalisation de la nouvelle ligne : {exc}"
                    )
            # `identification` vaut None au clic droit, et un triplet (parfois
            # tout vide) quand le geste vient de la fiche : c'est ce qui
            # distingue les deux, pas le fait qu'un rang soit rempli.
            identification = result.get("identification")
            from_draft = identification is not None
            posed_taxon = from_draft and any(
                str(text).strip() for text in identification
            )
            if idx >= 0 and posed_taxon:
                # Chemin brouillon : le taxon qui était SOUS LES YEUX de
                # l'utilisateur au moment du clic fait foi. La sélection de la
                # nouvelle ligne vient de repeupler les champs avec la
                # proposition du modèle : la corriger ici évite d'enregistrer
                # autre chose que ce qui était affiché.
                self.editFamily = identification[0]
                self.editGenus = identification[1]
                self.editSpecies = identification[2]
                self._rebuild_taxon_option_lists()
                self._clear_draft()
                if self._save_selected_row(*identification):
                    # Le panneau doit dire ce qui vient d'être ÉCRIT, pas ce
                    # qu'il reste à faire : « Ligne enregistree - <taxon> »
                    # laissait croire à une simple insertion alors que la
                    # relecture, elle, venait d'être posée au nom de
                    # l'annotateur.
                    self._set_status(self._draft_saved_status(identification))
                    self._logs.append(self._status)
                    self._emit_fish_saved(ann_id, self._saved_notice())
                    return
                self._logs.append(self._status)
                return
            self._clear_draft()
            if manual:
                self.editFamily = ""
                self.editGenus = ""
                self.editSpecies = ""
                mm = out.get("measurement_mm")
                self._edit_measurement_mm = float(mm) if mm is not None else 0.0
                self.editMeasurementMmChanged.emit()
                measure_suffix = (
                    f" · mesure {decimal(self._edit_measurement_mm, 1)} mm conservee"
                    if self._edit_measurement_mm > 0 else ""
                )
                self._set_status(
                    "Ligne ajoutée au registre"
                    f"{measure_suffix} - identifiez Famille / Genre / Espèce "
                    "(NA accepté par rang), puis « Enregistrer le poisson »"
                )
            elif not from_draft and not result.get("proposal_in_field", True):
                # Proposition de la détection sous son seuil : elle ne remplit
                # pas le champ (même règle que la fiche, `proposal_goes_in_field`).
                self.editFamily = ""
                self.editGenus = ""
                self.editSpecies = ""
                mm = out.get("measurement_mm")
                self._edit_measurement_mm = float(mm) if mm is not None else 0.0
                self.editMeasurementMmChanged.emit()
                self._set_status(
                    "Ligne ajoutée au registre - proposition du modèle trop peu sûre, "
                    "à identifier · choisissez l'espèce, puis « Enregistrer le poisson »"
                )
            else:
                self.editFamily = out.get("family", "") or ""
                self.editGenus = out.get("genus", "") or ""
                self.editSpecies = out.get("species", "") or out.get("suggested_species", "") or ""
                mm = out.get("measurement_mm")
                self._edit_measurement_mm = float(mm) if mm is not None else 0.0
                self.editMeasurementMmChanged.emit()
                sp = result.get("species") or "?"
                self._set_status(
                    f"Ligne ajoutée au registre - proposition du modèle : {sp}, "
                    "pas encore validée · corrigez ou choisissez NA, "
                    "puis « Enregistrer le poisson »"
                )
            self._rebuild_taxon_option_lists()
            self._snapshot_row_state()
            if from_draft:
                # Trois rangs vides : rien n'a été affirmé, la ligne reste
                # « Non relu ». Le dire ici évite que l'utilisateur croie son
                # poisson identifié parce qu'il a cliqué « Enregistrer ».
                self._set_status(
                    "Poisson enregistré, identification à faire"
                    f"{self._measurement_suffix()}"
                )
                self._clear_saved_measurement_handles()
            self._logs.append(self._status)
            if from_draft and idx >= 0:
                # Espèce vidée dans la fiche : la ligne est « non relue » en
                # base. Le message ne reprend pas la proposition de l'IA que
                # les champs affichent de nouveau (relecture du lot M).
                self._emit_fish_saved(ann_id, self._saved_notice(identified=False))
        except Exception as exc:
            self._finish_observation_failed(str(exc))

    def _saved_notice(self, identified: bool = True) -> str:
        """Phrase de réussite d'un enregistrement : ce qui est en base.

        `identified=False` : aucune identification n'a été posée ; le nom
        affiché dans les champs n'est qu'une proposition, il n'est pas cité.
        """
        name = ""
        ranks = (self._edit_species, self._edit_genus, self._edit_family)
        for text in (ranks if identified else ()):
            value = str(text or "").strip()
            if value and not _is_na(value):
                cut = value.find(" (")
                name = value[:cut] if cut > 0 and value.endswith(")") else value
                break
        # Tout en NA : tranché « non identifiable », pas laissé à identifier.
        all_na = identified and all(_is_na(str(text or "")) for text in ranks)
        parts = [name or (UNIDENTIFIABLE_TEXT if all_na else TO_IDENTIFY_TEXT)]
        if self._edit_measurement_mm > 0:
            parts.append(f"{decimal(self._edit_measurement_mm, 1)} mm")
        return "Poisson enregistré : " + ", ".join(parts)

    def _draft_saved_status(self, identification: tuple) -> str:
        """Ce que « Enregistrer le poisson » vient d'écrire, en une phrase.

        Trois issues, trois phrases : un taxon posé, « tout NA » (quelqu'un a
        regardé et tranché : non identifiable, ce n'est pas un oubli), et les
        rangs vides traités par l'appelant.
        """
        texts = [str(item or "").strip() for item in identification]
        if texts and all(_is_na(text) or not text for text in texts):
            head = "Poisson enregistré, non identifiable (NA)"
        else:
            finest = next(
                (text for text in reversed(texts) if text and not _is_na(text)),
                "non identifié",
            )
            head = f"Poisson enregistré et identifié : {finest}"
        return f"{head}{self._measurement_suffix()}"

    def _measurement_suffix(self) -> str:
        if self._edit_measurement_mm > 0:
            return f" · {decimal(self._edit_measurement_mm, 1)} mm"
        return ""

    def _finish_observation_failed(self, msg: str):
        self._set_busy(False)
        self._saving_draft_target = None
        if "FOREIGN KEY constraint failed" in msg:
            msg = (
                "Enregistrement refuse - taxon ou piste invalide en base. "
                "Reessayez apres « Actualiser » ou validez le taxon manuellement."
            )
        elif "IntegrityError" in msg:
            msg = "Enregistrement refuse - donnees incoherentes en base."
        self._set_status(msg)
        self._logs.append(f"[!] {msg}")

    @Property(bool, notify=registryRowDirtyChanged)
    def registryRowDirty(self):
        return self._row_dirty

    @Property(bool, notify=registryRowDirtyChanged)
    def measurementPersisting(self):
        return self._selected_ann_id in self._measurement_pending_ann_ids

    @Slot()
    def saveSelectedObservation(self):
        self.saveSelectedRow(self._edit_family, self._edit_genus, self._edit_species)

    @Slot(str, str, str)
    def saveSelectedRow(self, family: str, genus: str, species: str):
        self._save_selected_row(family, genus, species)

    def _observation_values(self, ann_id: str) -> dict | None:
        """État écrit du poisson avant une écriture, pour « Annuler »."""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            self._ensure_repo()
            return fa.observation_values(ann_id)
        except Exception as exc:  # noqa: BLE001 - l'écriture passe quand même
            self._logs.append(f"[!] Annuler indisponible pour cet enregistrement : {exc}")
            return None

    def _save_selected_row(self, family: str, genus: str, species: str) -> bool:
        """Écrit l'identification et dit si elle est bien partie en base.

        Le booléen n'est pas cosmétique : l'appelant du brouillon annonce
        « Poisson enregistré et identifié ». Sans lui, un conflit NA refusé ici
        laissait l'annonce s'afficher par-dessus le message d'erreur, et la
        ligne restait « Non relu » sans que personne le sache.
        """
        self._edit_family = _normalize_rank_text(family)
        self._edit_genus = _normalize_rank_text(genus)
        self._edit_species = _normalize_rank_text(species)
        self.editFamilyChanged.emit()
        self.editGenusChanged.emit()
        self.editSpeciesChanged.emit()
        if not self._selected_ann_id:
            self._set_status("Sélectionnez une ligne du registre")
            return False
        # La remettre à faire est un geste à part (`resetSelectedIdentification`).
        saved_id = self._selected_ann_id
        extra: dict = {}
        if self._edit_measurement_mm > 0:
            extra["measurement_mm"] = self._edit_measurement_mm
            target = self._pending_stereo_target or {}
            if (self._pending_stereo_mm > 0 and target.get("ann_id") == saved_id
                    and abs(self._pending_stereo_mm - self._edit_measurement_mm) < 0.05):
                # Longueur neuve de cette ligne : son doute (ou {}) avec.
                extra["measurement_check"] = self._confirmed_check()
                points = self._measure_points_for(self._edit_measurement_mm, saved_id)
                if points is not None:
                    extra["measurement_points"] = points
        before = self._observation_values(saved_id)
        ok, texts = self._write_identification(
            saved_id, self._edit_family, self._edit_genus, self._edit_species, **extra)
        if not ok:
            return False
        if before:
            self._undo.push(SAVE, ann_id=saved_id, before=before, after=None)
        try:
            self.refreshRegistry()
            for i in range(self._registry.rowCount()):
                row = self._registry.row_at(i)
                if row and str(row.get("ann_id")) == saved_id:
                    self.loadRegistryRow(i)
                    break
            # Ici au moins un rang est posé ou NA : sans nom, c'est NA.
            parts = [texts[2] or texts[1] or texts[0] or UNIDENTIFIABLE_TEXT]
            if self._edit_measurement_mm > 0:
                parts.append(f"{decimal(self._edit_measurement_mm, 1)} mm")
            self._set_status(f"Ligne enregistrée : {' · '.join(parts)}")
            self._logs.append(self._status)
            self._clear_saved_measurement_handles()
            self.selectedIdentificationChanged.emit()
            # Espèce validée par la personne : son image rejoint la
            # bibliothèque du poste, en arrière-plan (lot H3). Une correction
            # a déjà retiré l'ancienne référence (`update_observation`).
            if texts[2]:
                self._learn_in_background(saved_id)
            return True
        except Exception as exc:
            self._set_status(_friendly_save_error(exc))
            self._logs.append(f"[!] {exc}")
            return False

    @Slot()
    def discardRowEdits(self):
        """Rend les champs a leur etat enregistre - la sortie du verrou d'ajout."""
        if not self._selected_ann_id:
            return
        self.editFamily = self._saved_family
        self.editGenus = self._saved_genus
        self.editSpecies = self._saved_species
        self._edit_measurement_mm = self._saved_measurement_mm
        self.editMeasurementMmChanged.emit()
        self._rebuild_taxon_option_lists()
        self._recompute_row_dirty()
        if self._row_dirty:
            # Seule une ecriture de mesure encore en vol peut maintenir l'etat
            # « modifie » : le dire, plutot que d'annoncer une annulation fausse.
            self._set_status("Mesure en cours d'enregistrement - patientez")
        else:
            self._set_status("Modifications de la ligne annulées")

    # ── Remettre un poisson « à identifier » ────────────────────────────

    @Property(bool, notify=selectedIdentificationChanged)
    def selectedIdentificationDecided(self):
        """Le poisson enregistré ouvert porte une identification tranchée.

        Vrai pour une espèce, un genre ou une famille validés, comme pour un
        « non identifiable » (NA) : ce sont des décisions de l'observateur, que
        « Remettre à identifier » peut défaire. Faux pour un brouillon, et pour
        un poisson déjà à identifier (rien à défaire).
        """
        if self._draft_active or not self._selected_ann_id:
            return False
        data = self._selected_row_data or {}
        if str(data.get("ann_id", "")) != self._selected_ann_id:
            return False
        status = str(data.get("identification_status") or "")
        if status in ("identified", "unidentifiable", "ambiguous"):
            return True
        return any(data.get(f"{rank}_is_na") is True for rank in ("family", "genus", "species"))

    @Property(str, constant=True)
    def resetIdentificationLabel(self):
        return RESET_IDENTIFICATION_LABEL

    @Slot(result=bool)
    def resetSelectedIdentification(self) -> bool:
        """« Remettre à identifier » : l'espèce redevient à faire, rien d'autre.

        Défait l'identification posée par une personne (taxon, NA, relecture)
        et retire l'image que la bibliothèque du poste en avait apprise. La
        longueur, la position, le cadre, la piste et les événements du poisson
        restent tels quels ; la provenance du détecteur aussi.
        """
        if not self._db_ok:
            self._set_status("Base d'annotations indisponible")
            return False
        if self._busy:
            self._set_status("Un enregistrement est déjà en cours")
            return False
        ann_id = self._selected_ann_id
        if not ann_id or self._draft_active:
            self._set_status("Ouvrez la fiche d'un poisson enregistré")
            return False
        if not self.selectedIdentificationDecided:
            self._set_status("Ce poisson est déjà à identifier")
            return False
        try:
            self._ensure_fv()
            self._ensure_repo()
            revoked = _reset_identification_in_db(ann_id)
            if revoked:
                import fishial_gallery as fg

                fg.rebuild_centroids()
        except Exception as exc:
            self._set_status(f"Identification non remise à faire : {exc}")
            self._logs.append(f"[!] {self._status}")
            return False
        self.refreshRegistry()
        idx = self._registry_index_by_ann_id(ann_id)
        if idx >= 0:
            self.loadRegistryRow(idx)
        self.selectedIdentificationChanged.emit()
        self.refreshLearning()
        self._refresh_session_stats(wait=False)
        self._set_status("Poisson remis à identifier : sa mesure et ses événements sont gardés")
        self._logs.append(self._status)
        return True

    @Slot()
    def deleteSelectedObservation(self):
        """« Supprimer ce poisson » : il part tout de suite, et reste
        récupérable (« Poisson N supprimé · Annuler », Ctrl+Z) tant qu'un
        autre poisson n'est pas ouvert, ni la prise changée."""
        if not self._selected_ann_id:
            return
        try:
            self._undo.delete_fish(self._selected_ann_id)
            self._undo.trim()
        except Exception as exc:
            self._set_status(f"Poisson non supprimé : {exc}")
            self._logs.append(f"[!] {exc}")

    # ── Annuler / Rétablir de Mesure (lot Y1) ───────────────────────────
    # Une pile, tous les gestes (`measure_undo`). Le menu Édition et les
    # raccourcis appellent `undoMeasure` et `redoMeasure`, rien d'autre.

    @Slot(result=bool)
    def undoMeasure(self) -> bool:
        """Ctrl+Z : défait le dernier geste de Mesure."""
        done = self._undo.undo()
        self._undo.trim()
        return done

    @Slot(result=bool)
    def redoMeasure(self) -> bool:
        """Ctrl+Y, Ctrl+Maj+Z : refait le dernier geste défait."""
        done = self._undo.redo()
        self._undo.trim()
        return done

    @Slot(result=bool)
    def undoFishDeletion(self) -> bool:
        """« Annuler » de la ligne « Poisson N supprimé »."""
        done = self._undo.undo_deletion()
        self._undo.trim()
        return done

    @Property(bool, notify=measureUndoChanged)
    def canUndoMeasure(self):
        return bool(self._undo.undo_stack) or self._row_dirty

    @Property(bool, notify=measureUndoChanged)
    def canRedoMeasure(self):
        return bool(self._undo.redo_stack)

    @Property(str, notify=measureUndoChanged)
    def undoMeasureText(self):
        """« Annuler la suppression du poisson 3 » : libellé du menu."""
        return self._undo.undo_text()

    @Property(str, notify=measureUndoChanged)
    def redoMeasureText(self):
        return self._undo.redo_text()

    @Property(str, notify=measureUndoChanged)
    def deletedFishText(self):
        """« Poisson 3 supprimé » tant que « Annuler » peut le remettre."""
        return self._undo.deleted_text()

    @Slot()
    def notePointUndoable(self):
        """La page a relevé un geste sur les points A et B."""
        self._undo.push(POINTS)

    @Slot()
    def forgetPointUndo(self):
        """Geste sur les points défait hors pile (Retour arrière)."""
        self._undo.forget_last(POINTS)

    @Slot(bool)
    def reportPointUndo(self, done: bool):
        """Réponse de la page à `pointUndoRequested` / `pointRedoRequested`."""
        self._point_undo_done = bool(done)

    @Slot(str, str, str)
    def noteSpeciesChoice(self, family: str, genus: str, species: str):
        """La fiche vient de changer d'espèce : les trois rangs d'avant."""
        before = (str(family or ""), str(genus or ""), str(species or ""))
        after = (self._edit_family, self._edit_genus, self._edit_species)
        owner = self._fish_key()
        if owner and before != after:
            self._undo.push(SPECIES, owner=owner, before=before, after=after)

    @Slot()
    def promoteSelectedToGallery(self):
        """Ancien nom conservé pour les appels existants, même action par session."""
        self.promoteSelectedSessionToGallery()

    @Property(str, notify=fishialSessionChanged)
    def fishialSessionState(self):
        return self._fishial_session_state

    @Property(str, notify=fishialSessionChanged)
    def fishialSessionPreviewState(self):
        return self._fishial_preview_state

    @Property(bool, notify=fishialSessionChanged)
    def fishialSessionEligible(self):
        return bool(self._fishial_session_result.get("eligible"))

    @Property(str, notify=fishialSessionChanged)
    def fishialSessionSpecies(self):
        return str(self._fishial_session_result.get("taxon_name") or "")

    @Property(str, notify=fishialSessionChanged)
    def fishialSessionScope(self):
        return str(self._fishial_session_result.get("scope_label") or "")

    @Property(int, notify=fishialSessionChanged)
    def fishialSessionCandidates(self):
        return int(self._fishial_session_result.get("candidates") or 0)

    @Property(int, notify=fishialSessionChanged)
    def fishialSessionExploitable(self):
        return int(self._fishial_session_result.get("exploitable") or 0)

    @Property(int, notify=fishialSessionChanged)
    def fishialSessionExisting(self):
        return int(self._fishial_session_result.get("existing") or 0)

    @Property(int, notify=fishialSessionChanged)
    def fishialSessionRejected(self):
        return int(self._fishial_session_result.get("rejected") or 0)

    @Property(int, notify=fishialSessionChanged)
    def fishialSessionAdded(self):
        return int(self._fishial_session_result.get("added") or 0)

    @Property(str, notify=fishialSessionChanged)
    def fishialSessionMessage(self):
        error = str(self._fishial_session_result.get("error") or "")
        if error:
            return error
        reasons = self._fishial_session_result.get("rejection_reasons") or {}
        if reasons:
            labels = {
                "media_absent": "média absent",
                "media_inaccessible": "média inaccessible",
                "frame_inaccessible": "frame inaccessible",
                "image_illisible": "image illisible",
                "crop_invalide": "bbox/crop invalide",
                "embedding_invalide": "embedding invalide",
                "photo_espace_rectifie_incompatible": "photo déclarée rectifiée : utilisez une géométrie brute",
                "media_droit_non_pris_en_charge": "média droit non pris en charge : utilisez le média gauche",
                "espace_geometrie_incompatible": "espace de géométrie incompatible avec Fishial",
                "media_gauche_session_requise": "média gauche de la session requis",
                "calibration_annotation_absente": "calibration de l'annotation absente",
                "calibration_indisponible": "calibration indisponible : rechargez le profil",
                "calibration_incompatible": "calibration incompatible : rectifiez avec le profil enregistré",
            }
            return ", ".join(
                f"{count} {labels.get(key, key)}"
                for key, count in sorted(reasons.items())
            )
        if self._fishial_session_result.get("is_provisional"):
            return "Espèce provisoire validée : classe locale few-shot autorisée."
        return "Enrichissement few-shot local : aucun réentraînement du modèle Fishial."

    def _fishial_request_payload(self, ann_id: str, generation: int) -> dict:
        return {
            "selected_annotation_id": ann_id,
            "capture_session_id": self._session_id or None,
            "fallback_media_id": self._media_id or None,
            "generation": generation,
        }

    @Slot()
    def refreshFishialSessionPreview(self):
        ann_id = self._selected_ann_id
        self._fishial_generation += 1
        generation = self._fishial_generation
        self._fishial_session_state = "idle"
        self._fishial_preview_state = "running" if ann_id else "idle"
        self._fishial_session_result = (
            {"selected_annotation_id": ann_id} if ann_id else {}
        )
        self.fishialSessionChanged.emit()
        if not ann_id:
            return
        status = str(self._selected_row_data.get("identification_status") or "")
        species_id = str(self._selected_row_data.get("species_id") or "")
        if status and status != "identified":
            self._fishial_preview_state = "error"
            self._fishial_session_result = {
                "eligible": False,
                "error": "Observation non relue : validez humainement une espèce avant Fishial",
            }
            self.fishialSessionChanged.emit()
            return
        if not species_id:
            self._fishial_preview_state = "error"
            self._fishial_session_result = {
                "eligible": False,
                "error": "Taxon partiel : une espèce validée est requise",
            }
            self.fishialSessionChanged.emit()
            return
        payload = self._fishial_request_payload(ann_id, generation)

        def worker():
            try:
                import fishial_gallery as fg

                self._ensure_repo()
                self._ensure_fv()
                result = fg.inspect_session_references(
                    payload["selected_annotation_id"],
                    capture_session_id=payload["capture_session_id"],
                    fallback_media_id=payload["fallback_media_id"],
                )
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
            result["generation"] = generation
            result["selected_annotation_id"] = ann_id
            self._fishialPreviewReady.emit(result)

        _start_worker(worker)

    def _finish_fishial_preview(self, result: dict):
        if (
            int(result.get("generation", -1)) != self._fishial_generation
            or str(result.get("selected_annotation_id") or "") != self._selected_ann_id
        ):
            return
        self._fishial_session_result = dict(result)
        if not result.get("ok"):
            self._fishial_preview_state = "error"
        elif result.get("eligible"):
            self._fishial_preview_state = "idle"
        else:
            self._fishial_preview_state = "unavailable"
        self.fishialSessionChanged.emit()

    @Slot()
    def promoteSelectedSessionToGallery(self):
        if not self._selected_ann_id:
            self._set_status("Sélectionnez une observation validée")
            return
        if self._fishial_session_state == "running":
            return
        self._fishial_generation += 1
        generation = self._fishial_generation
        ann_id = self._selected_ann_id
        payload = self._fishial_request_payload(ann_id, generation)
        self._fishial_session_state = "running"
        self._fishial_preview_state = "idle"
        self._fishial_session_result = {
            **self._fishial_session_result,
            "selected_annotation_id": ann_id,
        }
        self.fishialSessionChanged.emit()
        self._set_status("Calcul des références Fishial de la session…")

        def worker():
            try:
                import fishial_gallery as fg

                self._ensure_repo()
                self._ensure_fv()
                result = fg.promote_session_references(
                    payload["selected_annotation_id"],
                    capture_session_id=payload["capture_session_id"],
                    fallback_media_id=payload["fallback_media_id"],
                )
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
            result["generation"] = generation
            result["selected_annotation_id"] = ann_id
            self._fishialPromotionReady.emit(result)

        _start_worker(worker)

    def _finish_fishial_promotion(self, result: dict):
        if (
            int(result.get("generation", -1)) != self._fishial_generation
            or str(result.get("selected_annotation_id") or "") != self._selected_ann_id
        ):
            return
        # Une indisponibilité de l'embedder ne remet pas en cause le contexte
        # taxonomique déjà inspecté pour cette même génération.
        self._fishial_session_result = {
            **self._fishial_session_result,
            **result,
        }
        active = int(result.get("added") or 0) + int(result.get("existing") or 0)
        if result.get("ok") and active > 0:
            self._fishial_session_state = "success"
            added = int(result.get("added") or 0)
            existing = int(result.get("existing") or 0)
            rejected = int(result.get("rejected") or 0)
            self._set_status(
                f"Fishial session : {added} ajoutée(s), "
                f"{existing} déjà présente(s), {rejected} ignorée(s)"
            )
            self.refreshGallery()
        else:
            self._fishial_session_state = "error"
            self._set_status(str(
                result.get("error")
                or "Aucune référence Fishial active : tous les éléments ont été rejetés"
            ))
        self._logs.append(self._status)
        self.fishialSessionChanged.emit()

    @Slot(int)
    def promoteGalleryTaxonAt(self, row: int):
        taxon_id = self._gallery.taxon_id_at(row)
        if taxon_id:
            self._start_fishial_project_promotion(taxon_id)

    @Slot()
    def promoteAllNewFishialImages(self):
        self._start_fishial_project_promotion()

    @Property(int, notify=galleryChanged)
    def fishialPendingImages(self):
        return self._gallery.pending_totals()[0]

    @Property(int, notify=galleryChanged)
    def fishialPendingSpecies(self):
        return self._gallery.pending_totals()[1]

    def _start_fishial_project_promotion(self, taxon_id: str | None = None):
        if self._fishial_project_state == "running":
            return
        self._fishial_project_generation += 1
        generation = self._fishial_project_generation
        self._fishial_project_state = "running"
        self._fishial_project_result = {
            "taxon_id": taxon_id,
            "message": "Calcul des nouvelles références Fishial…",
        }
        self.fishialProjectChanged.emit()
        self._set_status(self.fishialProjectMessage)

        def worker():
            try:
                import fishial_gallery as fg

                self._ensure_repo()
                self._ensure_fv()
                if taxon_id:
                    result = fg.promote_taxon_to_gallery(taxon_id)
                else:
                    def progress(current, total, species):
                        self._fishialProjectProgress.emit({
                            "generation": generation,
                            "message": f"Ajout Fishial {current}/{total} — {species}",
                        })
                    result = fg.promote_all_new_references(progress=progress)
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
            result["generation"] = generation
            result["taxon_id"] = taxon_id
            self._fishialProjectPromotionReady.emit(result)

        _start_worker(worker)

    def _update_fishial_project_progress(self, result: dict):
        if (int(result.get("generation", -1)) != self._fishial_project_generation
                or self._fishial_project_state != "running"):
            return
        self._fishial_project_result["message"] = str(result.get("message") or "")
        self._set_status(self.fishialProjectMessage)
        self.fishialProjectChanged.emit()

    def _finish_fishial_project_promotion(self, result: dict):
        if int(result.get("generation", -1)) != self._fishial_project_generation:
            return
        self._fishial_project_result = dict(result)
        summary = (
            "Fishial mis à jour : "
            f"{int(result.get('added') or 0)} ajoutée(s), "
            f"{int(result.get('existing') or 0)} déjà présente(s), "
            f"{int(result.get('rejected') or 0)} ignorée(s)."
        )
        below = int(result.get("species_below_threshold") or 0)
        if below:
            summary += f" {below} espèce(s) sous le seuil, laissée(s) en attente."
        if result.get("ok"):
            self._fishial_project_state = "success"
            message = summary
        else:
            self._fishial_project_state = "error"
            message = str(result.get("error") or "Échec Fishial projet")
            if result.get("added") or result.get("species_processed"):
                message = summary + " " + message
        self._fishial_project_result["message"] = message
        self._set_status(message)
        # Un lot peut avoir réussi en partie : ses nouveaux compteurs doivent
        # aussi se voir lorsque l'une des espèces a échoué.
        self.refreshGallery()
        self._logs.append(self._status)
        self.fishialProjectChanged.emit()

    @Property(str, notify=fishialProjectChanged)
    def fishialProjectState(self):
        return self._fishial_project_state

    @Property(int, notify=fishialProjectChanged)
    def fishialProjectAdded(self):
        return int(self._fishial_project_result.get("added") or 0)

    @Property(int, notify=fishialProjectChanged)
    def fishialProjectExisting(self):
        return int(self._fishial_project_result.get("existing") or 0)

    @Property(int, notify=fishialProjectChanged)
    def fishialProjectRejected(self):
        return int(self._fishial_project_result.get("rejected") or 0)

    @Property(str, notify=fishialProjectChanged)
    def fishialProjectMessage(self):
        return str(self._fishial_project_result.get("message")
                   or self._fishial_project_result.get("error") or "")

    # ── Événements (broute et autres types du catalogue) ────────────────

    @Slot()
    def loadEventTypes(self):
        """Catalogue des comportements annotables (table `event_types`)."""
        if not self._db_ok:
            return
        try:
            import fish_annotate as fa

            self._ensure_fv()
            selected_key = self._current_event_key() if self._event_types else ""
            all_rows = fa.list_event_types(active_only=False, with_usage=True)
            rows = [row for row in all_rows if row.get("isActive")]
            if not rows:
                return
            selected_index = next(
                (i for i, row in enumerate(rows) if row.get("key") == selected_key),
                0,
            )
            if all_rows == self._all_event_types and selected_index == self._event_type_index:
                # Rien n'a changé : aucune liaison à relire (chaque entrée dans
                # Mesure relisait tout le catalogue, pages gardées comprises :
                # 100 ms par visite, profil du 07/12/2026).
                return
            self._all_event_types = all_rows
            self._event_types = rows
            self._event_type_index = selected_index
            # Le contenu à un même index peut avoir changé après suppression
            # ou désactivation : les propriétés label/scope doivent se relire.
            self.eventTypeIndexChanged.emit()
            self.behaviorFlagChanged.emit()
            self.selectedEventsChanged.emit()
            self.behaviorTypesChanged.emit()
            self.eventTypesChanged.emit()
        except Exception as exc:
            self._logs.append(f"[!] Types d'événements : {exc}")

    @Property(list, notify=eventTypesChanged)
    def eventTypeOptions(self):
        """Pictogramme + libellé des types actifs, dans l'ordre du catalogue."""
        return [
            f"{row.get('symbol') or '●'} {row.get('label', row.get('key', ''))}"
            for row in self._event_types
        ]

    @Property(list, notify=behaviorTypesChanged)
    def behaviorTypes(self):
        """Catalogue complet pour Préférences, y compris les types désactivés."""
        return list(self._all_event_types)

    @Property(int, notify=eventTypeIndexChanged)
    def eventTypeIndex(self):
        return self._event_type_index

    @Slot(int)
    def setEventTypeIndex(self, index: int):
        index = max(0, int(index))
        if index >= len(self._event_types):
            return
        if self._event_type_index != index:
            self._event_type_index = index
            self.eventTypeIndexChanged.emit()
            self.behaviorFlagChanged.emit()

    @Property(str, notify=eventTypeIndexChanged)
    def eventTypeLabel(self):
        row = self._current_event_type()
        return row.get("label", "") if row else "Broutage"

    @Property(str, notify=eventTypeIndexChanged)
    def eventTypeScope(self):
        return self._current_event_type().get("scope", "interval")

    @Property(str, notify=eventTypeIndexChanged)
    def eventTypeKey(self):
        return self._current_event_key()

    @Property(str, notify=eventTypeIndexChanged)
    def eventTypeSymbol(self):
        return self._current_event_type().get("symbol", "●") or "●"

    @Property(str, notify=eventTypeIndexChanged)
    def eventTypeColor(self):
        return self._current_event_type().get("color", "#f59e0b") or "#f59e0b"

    @Property(bool, notify=behaviorFlagChanged)
    def currentBehaviorFlagged(self):
        key = self._current_event_key()
        return any(
            row.get("key") == key
            for row in self._selected_row_data.get("behaviors", [])
        )

    # `selectedEventsChanged` est émis exactement quand la ligne sélectionnée
    # est (re)lue : `_remember_selected_row`, `_clear_selected_row`, et le
    # rattachement à une piste. C'est donc la notification juste pour tout ce
    # qui décrit la piste du poisson, sans ajouter un signal de plus à tenir
    # à jour dans les mêmes six endroits.
    @Property(str, notify=selectedEventsChanged)
    def selectedTrackDbId(self):
        """Identité en base de la piste du poisson sélectionné, sinon vide."""
        return str(self._selected_row_data.get("track_id") or "")

    @Property(int, notify=selectedEventsChanged)
    def selectedTrackNumber(self):
        """Numéro de piste tel qu'affiché partout ailleurs (#7), -1 si aucune.

        Une piste rattachée mais sans numéro lisible vaut -1 : mieux vaut un
        jalon éteint qu'un « Piste #0 » qui n'existe nulle part.
        """
        if not self.selectedTrackDbId:
            return -1
        external = self._selected_row_data.get("external_track_id")
        try:
            return int(external)
        except (TypeError, ValueError):
            return -1

    @Property(list, notify=selectedEventsChanged)
    def selectedObservationEvents(self):
        """Tous les événements du poisson sélectionné, en une seule liste.

        Trois origines qui ne se rejoignaient nulle part dans l'interface : le
        comportement ponctuel est posé sur l'observation elle-même, le
        comportement à intervalle sur la piste à laquelle elle est rattachée,
        et la bouchée sur une image précise de cette même piste. La fiche du
        registre doit montrer les trois, sinon un poisson marqué semble ne rien
        porter - c'est exactement ce que lisait l'utilisateur : « 3 bouchées »
        dans le bandeau, « Aucun comportement marqué » deux blocs plus bas.

        Les bouchées arrivent AGRÉGÉES (« ● Bouchée × 3 ») : une pastille par
        marqueur remplirait le volet dès la dizaine, et le chercheur compte des
        bouchées, il ne les liste pas ici - c'est le bloc « Bouchées sur piste »
        qui les date une par une.
        """
        data = self._selected_row_data
        if not data:
            return []
        events: list[dict] = [
            {
                "key": str(flag.get("key") or ""),
                "frameAbs": self._selected_row_abs_frame(),
                "label": str(flag.get("label") or flag.get("key") or "?"),
                "symbol": str(flag.get("symbol") or "") or "●",
                "icon": _icon(flag),
                "color": str(flag.get("color") or "") or "#f59e0b",
                "detail": "",
                "count": 1,
                "scope": "instant",
            }
            for flag in (data.get("behaviors") or [])
        ]
        track_id = str(data.get("track_id") or "")
        if not track_id:
            return events
        # Un compteur par type ponctuel, dans l'ordre de première apparition :
        # l'ordre du catalogue changerait sous les yeux de l'utilisateur au
        # moindre ajout de type.
        counted: dict[str, dict] = {}
        for row in self._behavior_points:
            if str(row.get("track_db_id") or "") != track_id:
                continue
            key = str(row.get("event_type") or "")
            entry = counted.get(key)
            if entry is None:
                counted[key] = {
                    "label": str(row.get("event_label") or key or "?"),
                    "symbol": str(row.get("event_symbol") or "") or "●",
                    "icon": _icon(row),
                    "color": str(row.get("event_color") or "") or "#f59e0b",
                    "detail": "",
                    "count": 1,
                    "scope": "point",
                }
            else:
                entry["count"] += 1
        events.extend(counted.values())
        for row in self._grazing.rows():
            if str(row.get("track_db_id") or "") != track_id:
                continue
            start = row.get("frame_start_abs")
            end = row.get("frame_end_abs")
            if start is None:
                start = row.get("frame_start")
            if end is None:
                end = row.get("frame_end")
            events.append({
                "eventId": str(row.get("event_id") or ""),
                "label": str(row.get("event_label") or row.get("event_type") or "?"),
                "symbol": str(row.get("event_symbol") or "") or "●",
                "icon": _icon(row),
                "color": str(row.get("event_color") or "") or "#f59e0b",
                "detail": f"f{start}→f{end}",
                "count": 1,
                "scope": "interval",
            })
        return events

    # ── Événements du poisson ouvert (lot E1) ───────────────────────────
    # Trois gestes indépendants dans la fiche d'un poisson enregistré :
    # « Marquer un instant », « Marquer une durée » (Début / Fin, sans suivi
    # obligatoire) et « Suivre le poisson » (facultatif). Tout événement est
    # daté ; la liste et les comptes viennent de la lecture unique
    # `fish_events.count_events`, la même que le registre et le bilan.

    NO_FISH_TEXT = "Choisissez d'abord un poisson"
    UNSAVED_FISH_TEXT = "Enregistrez d'abord ce poisson pour y poser des événements"

    def _event_type_rows(self, point: bool) -> list[dict]:
        out = []
        for row in self._event_types:
            if not row.get("isActive", True):
                continue
            is_point = str(row.get("scope") or "") in ("instant", "point", "ponctuel")
            if is_point == point:
                out.append({
                    "key": str(row.get("key") or ""),
                    "label": str(row.get("label") or row.get("key") or ""),
                    "symbol": str(row.get("symbol") or "") or "●",
                    "icon": _icon(row),
                    "color": str(row.get("color") or "") or "#f59e0b",
                    "shortcut": str(row.get("shortcut") or "").upper()[:1],
                    "id": str(row.get("id") or ""),
                })
        return out

    @Property(list, notify=eventTypesChanged)
    def pointEventTypes(self):
        """Types ponctuels actifs (puces de « Marquer un instant »)."""
        return self._event_type_rows(True)

    @Property(list, notify=eventTypesChanged)
    def durationEventTypes(self):
        """Types à durée actifs (choix de « Marquer une durée »)."""
        return self._event_type_rows(False)

    # Les touches Début / Fin (I et O) ont disparu avec la durée sans trajet
    # (lot U). Anciens noms gardés en alias jusqu'à la dernière fusion.

    @Property(str, constant=True)
    def durationStartKey(self):
        return ""

    @Property(str, constant=True)
    def durationEndKey(self):
        return ""

    def _reserved_keys(self) -> set[str]:
        """Lettres déjà prises par la page Mesure."""
        return {"Z"}

    @Slot(str, str, result=bool)
    def setDurationKeys(self, start: str, end: str) -> bool:
        return False

    def _fish_event_target(self) -> str:
        """Poisson enregistré ouvert, sinon vide (et le statut dit pourquoi)."""
        ann_id = str(self._selected_ann_id or "")
        if ann_id:
            return ann_id
        self._set_status(self.UNSAVED_FISH_TEXT if self._draft_active else self.NO_FISH_TEXT)
        return ""

    @Property(str, notify=fishEventsChanged)
    def fishEventsBlockedReason(self):
        """Pourquoi les gestes d'événement sont grisés (vide s'ils marchent)."""
        if not self._selected_ann_id:
            return self.UNSAVED_FISH_TEXT if self._draft_active else self.NO_FISH_TEXT
        if self._busy:
            return "Un enregistrement est en cours"
        return ""

    def _reload_fish_events(self) -> None:
        ann_id = str(self._selected_ann_id or "")
        if self._last_removed_event and self._last_removed_event.get("ann_id") != ann_id:
            self._last_removed_event = None  # « Annuler » ne vaut que sur sa fiche
        overview = {"events": [], "tally": [], "total": 0}
        if ann_id and self._db_ok:
            try:
                import fish_annotate as fa
                from src.annodb.export_behavior import DEFAULT_AVA_MAX_GAP_S

                self._ensure_fv()
                # Trou de suivi toléré : la règle du jeu de broutage.
                max_gap = max(1, int(round(DEFAULT_AVA_MAX_GAP_S * self._fps())))
                overview = fa.fish_event_overview([ann_id], max_gap=max_gap).get(ann_id, overview)
            except Exception as exc:
                self._logs.append(f"[!] Événements du poisson : {exc}")
        self._fish_event_overview = overview
        self._note_new_events(ann_id, overview)
        self.fishEventsChanged.emit()

    def _note_new_events(self, ann_id: str, overview: dict) -> None:
        """Un événement apparu sur le poisson ouvert, d'où qu'il vienne
        (lettre, puce, fin d'un suivi), entre dans la pile « Annuler »."""
        seen = self._events_seen
        ids = frozenset((str(e["id"]), str(e["kind"])) for e in overview.get("events", []))
        self._events_seen = (ann_id, ids)
        if not ann_id or seen is None or seen[0] != ann_id or self._undo.applying:
            return
        for event_id, kind in sorted(ids - seen[1]):
            self._undo.push(EVENT_ADD, ann_id=ann_id, event_id=event_id, event_kind=kind, taken=None)

    def _fps(self) -> float:
        try:
            return float(getattr(self._measure, "leftFps", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @Property(list, notify=fishEventsChanged)
    def selectedFishEvents(self):
        """Liste datée de tout ce qui est posé sur le poisson ouvert.

        `state` : « » (rien à dire), « sans trajet », « partiel » (le trajet
        s'arrête à `trackEndFrame`, dit par `trackEndTime`) ou « trajet »
        (ligne d'un trajet sans durée, dont la croix détache le trajet).
        """
        from src.annodb.fish_events import (
            SCOPE_INTERVAL, STATE_BARE, describe_time, format_clock, format_duration_s,
        )

        fps = self._fps()

        def clocks(start, end) -> dict:
            """Début et durée d'une ligne, tels que la fiche les écrit."""
            seconds = (abs(int(end) - int(start)) + 1) / fps if fps > 0 and None not in (start, end) else 0
            return {"startTime": format_clock(start, fps, cents=False),
                    "durationText": format_duration_s(seconds) if seconds else ""}

        rows = []
        bare = self._fish_event_overview.get("bare_track")
        if bare:
            rows.append({
                "eventId": bare["track_id"], "kind": STATE_BARE, "key": "", "label": "Trajet",
                "symbol": "", "icon": "", "color": "", "scope": SCOPE_INTERVAL,
                "frameStart": bare["frame_start"], "frameEnd": bare["frame_end"],
                "time": describe_time({**bare, "scope": SCOPE_INTERVAL}, fps),
                "legacy": False, "onTrack": True, "state": STATE_BARE,
                "trackEndFrame": bare["frame_end"], "trackEndTime": "",
                **clocks(bare["frame_start"], bare["frame_end"]),
            })
        for event in self._fish_event_overview.get("events", []):
            track_end = event.get("track_end")
            interval = event["scope"] == SCOPE_INTERVAL
            rows.append({
                "state": str(event.get("state") or ""),
                "trackEndFrame": -1 if track_end is None else int(track_end),
                "trackEndTime": format_clock(track_end, fps, cents=False),
                **(clocks(event["frame_start"], event["frame_end"]) if interval
                   else {"startTime": format_clock(event["frame_start"], fps), "durationText": ""}),
                "eventId": event["id"],
                "kind": event["kind"],
                "key": event["key"],
                "label": event["label"],
                "symbol": event["symbol"],
                "icon": _icon(event),
                "color": event["color"],
                "scope": event["scope"],
                "frameStart": -1 if event["frame_start"] is None else int(event["frame_start"]),
                "frameEnd": -1 if event["frame_end"] is None else int(event["frame_end"]),
                "time": describe_time(event, fps),
                "legacy": bool(event.get("legacy")),
                "onTrack": event["kind"] == "track",
            })
        return rows

    @Property(list, notify=fishEventsChanged)
    def selectedFishEventMarkers(self):
        """Repères de la frise sous les vidéos : mêmes événements que la fiche."""
        out = []
        for event in self._fish_event_overview.get("events", []):
            start = event["frame_start"]
            if start is None:
                continue
            out.append({
                "eventId": event["id"],
                "frameAbs": int(start),
                "frame": int(self._measure.alignedIndexFromLeftAbs(int(start))),
                "typeKey": event["key"],
                "label": event["label"],
                "symbol": event["symbol"],
                "icon": _icon(event),
                "color": event["color"],
                "scope": event["scope"],
            })
        return out

    @Property(int, notify=fishEventsChanged)
    def selectedFishEventTotal(self):
        return int(self._fish_event_overview.get("total", 0))

    @Property(str, notify=fishEventsChanged)
    def selectedFishEventSummary(self):
        """« 2 bouchées · 1 broutage (7 s) · 1 fuite », vide sans événement."""
        from src.annodb.fish_events import summary_line

        return summary_line(self._fish_event_overview.get("tally", []), self._fps())

    @Property(list, notify=fishEventsChanged)
    def selectedFishEventTally(self):
        return list(self._fish_event_overview.get("tally", []))

    def _after_fish_event_write(self, message: str) -> None:
        self._reload_fish_events()
        self.refreshRegistry()
        self._refresh_session_stats()
        self.selectedEventsChanged.emit()
        self._emit_grazing_overlay()
        if self._fish is not None:
            invalidate = getattr(self._fish, "invalidateGrazingCache", None)
            if callable(invalidate):
                try:
                    invalidate()
                except Exception:
                    pass
        self.fishEventsWritten.emit()
        self._set_status(message)
        self._logs.append(message)

    def _event_label(self, key: str) -> str:
        for row in self._event_types:
            if row.get("key") == key:
                return str(row.get("label") or key)
        return key

    @Slot(str, result=bool)
    def markFishInstant(self, key: str) -> bool:
        """Pose un instant daté (image affichée) sur le poisson ouvert."""
        from src.controllers.fish_controller import FOLLOW_COMPUTING

        if self._follow("followState") == FOLLOW_COMPUTING:
            return False  # pendant le calcul d'un trajet, la ligne d'attente le dit
        ann_id = self._fish_event_target()
        if not ann_id:
            return False
        # En lecture comme en pause : l'instant est daté à l'image affichée.
        frame = self._current_abs_frame()
        try:
            import fish_annotate as fa

            self._ensure_fv()
            fa.add_fish_instant(ann_id, key, frame)
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Instant : {exc}")
            return False
        from src.annodb.fish_events import format_clock

        self._after_fish_event_write(
            f"{self._event_label(key)} marquée à {format_clock(frame, self._fps())}"
        )
        return True

    @Slot(str, result=bool)
    def removeFishInstantHere(self, key: str) -> bool:
        """Retire l'instant de ce type posé sur l'image affichée (Maj + lettre)."""
        if not self._fish_event_target():
            return False
        frame = self._current_abs_frame()
        for event in self._fish_event_overview.get("events", []):
            if event["key"] == key and event["frame_start"] == frame and event["scope"] == "instant":
                return self.removeFishEvent(event["id"], event["kind"])
        self._set_status(f"Aucune {self._event_label(key).lower()} sur cette image")
        return False

    # La durée n'a plus de machine ici (lot U) : c'est le suivi de
    # `FishController`. Les noms ci-dessous sont des alias sans règle propre,
    # gardés jusqu'à la dernière fusion.

    def _follow(self, name: str, default=""):
        return getattr(self._fish, name, default)

    @Property(bool, notify=fishEventsChanged)
    def durationPending(self):
        from src.controllers.fish_controller import FOLLOW_OPEN

        return self._follow("followState") == FOLLOW_OPEN

    @Property(str, notify=fishEventsChanged)
    def durationPendingKey(self):
        return str(self._follow("followKey")) if self.durationPending else ""

    @Property(str, notify=fishEventsChanged)
    def durationPendingText(self):
        """« Broutage depuis 05:04 » tant qu'un suivi est ouvert."""
        if not self.durationPending:
            return ""
        from src.annodb.fish_events import format_clock

        start = format_clock(int(self._follow("followStartFrame", -1)), self._fps(), cents=False)
        return f"{self._event_label(self.durationPendingKey)} depuis {start}"

    @Property(str, notify=fishEventsChanged)
    def durationKey(self):
        """Type du suivi ouvert, sinon le premier type de durée."""
        rows = self._event_type_rows(False)
        return str(self._follow("followKey")) or (rows[0]["key"] if rows else "")

    @Slot(str)
    def setDurationKey(self, key: str):
        return

    @Slot(result=bool)
    @Slot(str, result=bool)
    def startFishDuration(self, key: str = "") -> bool:
        if self.durationPending or self._fish is None:
            return False
        return bool(self._fish.toggleFollow(str(key or "") or self.durationKey))

    @Slot(result=bool)
    def endFishDuration(self) -> bool:
        return bool(self.durationPending and self._fish.toggleFollow(self.durationPendingKey))

    @Slot()
    def cancelFishDuration(self):
        if self.durationPending:
            self._fish.cancelGrazingAnalysis()

    def hasFollowDuration(self, ann_id: str, key: str, frame_start: int, frame_end: int) -> bool:
        """Cette durée (même type, mêmes bornes) est-elle déjà sur ce poisson ?"""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            events = fa.fish_event_overview([ann_id]).get(ann_id, {}).get("events", [])
        except Exception as exc:  # noqa: BLE001 - l'écriture dira ce qui ne va pas
            self._logs.append(f"[!] Durées du poisson : {exc}")
            return False
        return any(e["key"] == key and e["frame_start"] == int(frame_start)
                   and e["frame_end"] == int(frame_end) for e in events)

    def saveFollowDuration(self, ann_id: str, key: str, frame_start: int, frame_end: int) -> bool:
        """Durée bornée par un suivi qui n'a pas produit de trajet neuf : sur
        la piste du poisson s'il en a une, sinon comme durée sans trajet."""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            fa.add_fish_duration(ann_id, key, int(frame_start), int(frame_end))
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Durée : {exc}")
            return False
        self._after_fish_event_write(f"{self._event_label(key)} enregistré")
        return True

    @Slot(str, str, result=bool)
    def removeFishEvent(self, event_id: str, kind: str) -> bool:
        """Croix d'une ligne de la liste datée. Ce qui est retiré est gardé
        de côté : `restoreLastRemovedEvent` le remet tel quel. Un suivi part
        avec son trajet (positions nées de lui, et la piste quand plus rien
        ne la porte) ; la ligne d'un trajet sans durée retire la piste, ou
        détache seulement le poisson quand autre chose la porte."""
        from src.annodb.fish_events import STATE_BARE

        ann_id = str(self._selected_ann_id or "")
        if not ann_id:
            return False
        if kind == STATE_BARE:
            import fish_annotate as fa

            try:
                self._ensure_fv()
                trajectory = fa.take_bare_track(str(event_id))
            except Exception as exc:
                self._set_status(str(exc))
                return False
            if trajectory is None:
                if self.detachSelectedObservationFromTrack() != fa.LINK_DETACHED:
                    return False
                self._note_removed_event({
                    "kind": kind, "ann_id": ann_id, "track_id": str(event_id)})
                self._set_status(self.TRAJECTORY_REMOVED_TEXT)
                self._reload_fish_events()
                return True
            self._note_removed_event({"kind": kind, "ann_id": ann_id,
                                      "track_id": str(event_id), "trajectory": trajectory})
            self._forget_trajectory(trajectory)
            self.refreshBehaviorPoints()
            self._after_fish_event_write(self.TRAJECTORY_REMOVED_TEXT)
            return True
        try:
            import fish_annotate as fa

            self._ensure_fv()
            taken = fa.take_fish_event(event_id, kind, ann_id)
        except Exception as exc:
            self._set_status(str(exc))
            return False
        if taken is None:
            self._set_status("Événement déjà retiré")
            self._reload_fish_events()
            return False
        self._note_removed_event(taken)
        self._event_taken(taken, "Événement retiré")
        return True

    def _note_removed_event(self, taken: dict) -> None:
        """Retrait fait : la ligne « Retiré · Annuler » et la pile le gardent."""
        self._last_removed_event = taken
        self._undo.push(EVENT_REMOVE, ann_id=str(taken.get("ann_id") or ""), taken=taken)

    def _event_taken(self, taken: dict, message: str) -> None:
        """Un événement vient de quitter la base : l'écran suit."""
        if taken.get("kind") == "flag":
            self.refreshRegistry()
        if taken.get("trajectory"):
            self._forget_trajectory(taken["trajectory"])
        self._after_fish_event_write(message)

    TRAJECTORY_REMOVED_TEXT = "Trajet retiré"

    def _forget_trajectory(self, trajectory: dict) -> None:
        """Le trajet retiré en base quitte aussi la mémoire d'affichage."""
        forget = getattr(self._fish, "forgetTrackPositions", None)
        if not callable(forget):
            return
        whole = trajectory.get("track") is not None
        frames = None if whole else [int(s["frame_index"]) for s in trajectory.get("samples", [])]
        if whole or frames:
            try:
                forget(int(trajectory.get("external", -1)), frames)
            except Exception as exc:  # noqa: BLE001 - l'affichage se relira de la base
                self._logs.append(f"[!] Trajet encore en mémoire : {exc}")

    @Property(bool, notify=fishEventsChanged)
    def canRestoreRemovedEvent(self):
        """Un retrait de ce poisson peut encore être annulé."""
        return self._last_removed_event is not None

    @Slot(result=bool)
    def restoreLastRemovedEvent(self) -> bool:
        """« Annuler » après un retrait : la base redevient identique."""
        taken, self._last_removed_event = self._last_removed_event, None
        if taken is None:
            return False
        # Défait ici : ce retrait quitte la pile « Annuler ».
        self._undo.forget_last(EVENT_REMOVE, lambda entry: entry.get("taken") is taken)
        self._undo.applying = True
        try:
            return self._restore_taken_event(taken)
        finally:
            self._undo.applying = False

    def _restore_taken_event(self, taken: dict) -> bool:
        from src.annodb.fish_events import STATE_BARE

        try:
            import fish_annotate as fa

            self._ensure_fv()
            if taken["kind"] == STATE_BARE and taken.get("trajectory"):
                restored = fa.restore_bare_track(taken["trajectory"])
            elif taken["kind"] == STATE_BARE:
                restored = self.attachObservationToTrack(
                    taken["ann_id"], taken["track_id"]) in (fa.LINK_LINKED, fa.LINK_ALREADY)
            else:
                restored = fa.restore_fish_event(taken)
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Événement non remis : {exc}")
            self.fishEventsChanged.emit()
            return False
        if taken["kind"] == "flag":
            self.refreshRegistry()
        self._after_fish_event_write("Événement remis" if restored else "Événement déjà remis")
        return bool(restored)

    @Slot(int)
    def seekFishEvent(self, frame_abs: int):
        """Clic sur une ligne de la liste datée : la vidéo va à cette image."""
        if int(frame_abs) < 0 or int(self._measure.frameCount) <= 0:
            return
        if self._measure.playing:
            self._measure.togglePlay()
        self._measure.frameIndex = int(self._measure.alignedIndexFromLeftAbs(int(frame_abs)))

    @Slot(str, bool, result=bool)
    def handleEventKey(self, text: str, remove: bool = False) -> bool:
        """Lettre tapée sur la page Mesure. Vrai si elle est un geste d'événement.

        Sans poisson ouvert, la lettre d'un type ne pose RIEN (relevé du
        27/11 : le marquage restait armé sur l'ancienne piste après
        « Fermer la fiche ») ; elle dit « Choisissez d'abord un poisson ».
        """
        letter = str(text or "").strip().upper()[:1]
        if not letter:
            return False
        for row in self._event_type_rows(True):
            if row["shortcut"] == letter:
                if remove:
                    self.removeFishInstantHere(row["key"])
                else:
                    self.markFishInstant(row["key"])
                return True
        for row in self._event_type_rows(False):
            if row["shortcut"] == letter:
                # La lettre d'un type de durée ouvre son suivi, puis l'arrête.
                toggle = getattr(self._fish, "toggleFollow", None)
                if callable(toggle):
                    toggle(row["key"])
                return True
        return False

    @Slot(str, str, result=str)
    def createEventTypeQuick(self, label: str, scope: str) -> str:
        """« + type » : crée un type sur place, avec une lettre libre."""
        label = str(label or "").strip()
        if not label:
            self._set_status("Donnez un nom au nouveau type")
            return ""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            created = fa.create_behavior_type(label, scope, "●")
            used = {row["shortcut"] for row in self._event_type_rows(True) + self._event_type_rows(False)}
            used |= self._reserved_keys()
            letter = next((c for c in label.upper() if c.isalpha() and c.isascii() and c not in used), "")
            if not letter:
                letter = next((c for c in "ABCDEFGHJKLMNPQRSTUVWXY" if c not in used), "")
            if letter:
                fa.set_behavior_shortcut(created["id"], letter)
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Nouveau type : {exc}")
            return ""
        self.loadEventTypes()
        self.typesCatalogChanged.emit()
        self._set_status(
            f"Type « {label} » créé" + (f", touche {letter}" if letter else "")
        )
        return str(created.get("key") or "")

    def _on_selected_events_changed(self) -> None:
        # Relecture paresseuse : le signal part souvent en rafale.
        if not self._fish_events_reload_pending:
            self._fish_events_reload_pending = True
            QTimer.singleShot(0, self._flush_fish_events_reload)

    def _flush_fish_events_reload(self) -> None:
        self._fish_events_reload_pending = False
        self._reload_fish_events()

    def _current_event_type(self) -> dict:
        if 0 <= self._event_type_index < len(self._event_types):
            return self._event_types[self._event_type_index]
        return {}

    def _current_event_key(self) -> str:
        return self._current_event_type().get("key", "grazing") or "grazing"

    @Slot(str, str, result=bool)
    @Slot(str, str, str, result=bool)
    def addBehaviorType(self, label: str, scope: str, symbol: str = "●") -> bool:
        try:
            import fish_annotate as fa

            self._ensure_fv()
            from src.annodb.event_types import ICONS

            # Le troisième argument est un pictogramme du catalogue, ou un
            # ancien caractère (formulaires et scripts d'avant les pastilles).
            if symbol in ICONS:
                created = fa.create_behavior_type(label, scope, icon=symbol)
            else:
                created = fa.create_behavior_type(label, scope, symbol)
            self.loadEventTypes()
            for index, row in enumerate(self._event_types):
                if row.get("key") == created.get("key"):
                    self.setEventTypeIndex(index)
                    break
            self._set_status(f"Comportement « {created['label']} » ajouté")
            return True
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Comportement : {exc}")
            return False

    @Property(list, constant=True)
    def behaviorPalette(self):
        """Couleurs franches proposées pour la pastille d'un type."""
        from src.annodb.event_types import PALETTE

        return list(PALETTE)

    @Property(list, constant=True)
    def behaviorIcons(self):
        """Pictogrammes intégrés proposés pour la pastille d'un type."""
        from src.annodb.event_types import ICONS

        return list(ICONS)

    @Property(str, constant=True)
    def behaviorDefaultIcon(self):
        from src.annodb.event_types import ICON_DEFAULT

        return ICON_DEFAULT

    def _set_behavior_look(self, type_id: str, **look) -> bool:
        try:
            import fish_annotate as fa

            self._ensure_fv()
            fa.set_behavior_look(str(type_id or ""), **look)
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Comportement : {exc}")
            return False
        # La pastille est lue par la fiche, la frise, l'image, le registre et
        # le Bilan : tout se relit depuis le catalogue.
        self.loadEventTypes()
        self.typesCatalogChanged.emit()
        self.selectedEventsChanged.emit()
        try:
            self.refreshRegistry()
        except Exception:
            pass
        return True

    @Slot(str, str, result=bool)
    def setBehaviorColor(self, type_id: str, color: str) -> bool:
        return self._set_behavior_look(type_id, color=str(color or ""))

    @Slot(str, str, result=bool)
    def setBehaviorIcon(self, type_id: str, icon: str) -> bool:
        return self._set_behavior_look(type_id, icon=str(icon or ""))

    @Slot(str, str, result=bool)
    def importBehaviorIcon(self, type_id: str, source: str) -> bool:
        """Image choisie ou déposée sur la pastille : copiée dans le dossier
        de données, réduite, puis retenue comme pictogramme du type."""
        from PySide6.QtCore import QUrl

        text = str(source or "").strip()
        path = QUrl(text).toLocalFile() if "://" in text else text
        try:
            from src.annodb.event_types import (
                ICON_IMAGE_PREFIX, ICON_IMAGE_SIZE, icons_dir,
            )
            from src.util.event_icon import import_icon_image

            self._ensure_fv()
            name = import_icon_image(path, icons_dir(), ICON_IMAGE_SIZE)
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Image du comportement : {exc}")
            return False
        return self._set_behavior_look(type_id, icon=ICON_IMAGE_PREFIX + name)

    @Slot(str, result=bool)
    def removeBehaviorType(self, type_id: str) -> bool:
        row = next(
            (item for item in self._all_event_types if item.get("id") == type_id),
            None,
        )
        if row is None or row.get("isBuiltin"):
            self._set_status("Un comportement intégré ne peut pas être retiré")
            return False
        # Il y avait ici un garde-fou « ce comportement est figé par le suivi
        # en cours » : le cycle « Début / Fin et analyser » figeait un type
        # d'événement entre son début et sa fin. Ce cycle a été retiré, le
        # suivi conservé ne fige plus aucun comportement, il ne produit qu'une
        # piste. Le garde-fou ne protégeait donc plus rien.
        try:
            import fish_annotate as fa

            deleted = fa.remove_behavior_type(type_id)
            self.loadEventTypes()
            self._set_status(
                "Comportement supprimé" if deleted
                else "Comportement utilisé : désactivé, historique conservé"
            )
            return True
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Comportement : {exc}")
            return False

    @Property(list, notify=selectedEventsChanged)
    def selectedPointEventKeys(self):
        return [str(row.get("key") or "")
                for row in self._selected_row_data.get("behaviors", [])]

    @Slot(str, result=bool)
    def toggleSelectedPointEvent(self, key: str) -> bool:
        """Point isolé depuis le même catalogue que les marqueurs sur piste."""
        if self._busy or not self._selected_ann_id:
            self._set_status("Enregistrez et sélectionnez d'abord le poisson.")
            return False
        if key not in self.selectedPointEventKeys and self._selected_row_abs_frame() != self._current_abs_frame():
            self._set_status("Revenez à l'image du poisson enregistré pour y poser le point.")
            return False
        index = next((i for i, row in enumerate(self._event_types)
                      if row.get("key") == key and row.get("scope") == "instant"), -1)
        if index < 0:
            self._set_status("Choisissez un événement dans la liste.")
            return False
        self.setEventTypeIndex(index)
        return self.toggleSelectedBehavior()

    @Slot(result=bool)
    def toggleSelectedBehavior(self) -> bool:
        if not self._selected_ann_id:
            self._set_status("Enregistrez et sélectionnez d'abord un poisson")
            return False
        if self.eventTypeScope != "instant":
            self._set_status("Ce comportement utilise obligatoirement le tracking")
            return False
        try:
            import fish_annotate as fa

            enabled = fa.toggle_observation_behavior(
                self._selected_ann_id, self._current_event_key()
            )
            self.refreshRegistry()
            self.behaviorFlagChanged.emit()
            self.selectedEventsChanged.emit()
            self._emit_grazing_overlay()
            action = "posé" if enabled else "retiré"
            self._set_status(f"{self.eventTypeLabel} {action} sur l'observation")
            return enabled
        except Exception as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] Comportement ponctuel : {exc}")
            return False

    # ── Écriture d'un intervalle de comportement ────────────────────────
    # FishController appelle completeAssistedBehavior uniquement quand le
    # mode Comportement sur une durée a été choisi au début du suivi.

    @Slot(int, str, int, int, result=bool)
    def completeAssistedGrazing(
        self,
        external_track_id: int,
        track_db_id: str,
        frame_start_abs: int,
        frame_end_abs: int,
    ) -> bool:
        """Crée le TemporalEvent lié, avec le type d'événement courant."""
        return self._complete_assisted_behavior(
            external_track_id,
            track_db_id,
            frame_start_abs,
            frame_end_abs,
            self._current_event_key(),
            self.eventTypeLabel,
        )

    @Slot(int, str, int, int, str, str, result=bool)
    def completeAssistedBehavior(
        self,
        external_track_id: int,
        track_db_id: str,
        frame_start_abs: int,
        frame_end_abs: int,
        event_type: str,
        event_label: str,
    ) -> bool:
        """Enregistre le type reçu, jamais le choix courant du sélecteur."""
        return self._complete_assisted_behavior(
            external_track_id,
            track_db_id,
            frame_start_abs,
            frame_end_abs,
            event_type,
            event_label,
        )

    def _complete_assisted_behavior(
        self,
        external_track_id: int,
        track_db_id: str,
        frame_start_abs: int,
        frame_end_abs: int,
        event_type: str,
        event_label: str,
    ) -> bool:
        db_id = str(track_db_id or "").strip()
        if not db_id:
            self._logs.append("[!] Comportement : identité de piste absente")
            return False
        try:
            import fish_annotate as fa

            self._ensure_fv()
            start, end = sorted((int(frame_start_abs), int(frame_end_abs)))
            fa.add_grazing_interval(
                db_id,
                start,
                end,
                frame_ref=FRAME_REF_ABSOLUTE,
                event_type=(event_type or "grazing").strip() or "grazing",
            )
            self.refreshRegistry()
            if self.selectedTrackDbId == db_id:
                # Seulement si la fiche ouverte est celle du poisson suivi :
                # la fin d'un calcul n'écrit rien sur la fiche d'un autre.
                self.selectedTrackLabel = str(int(external_track_id))
            self._reload_fish_events()
            self.refreshGrazing()
            self._refresh_session_stats()
            self._logs.append(
                f"{event_label or event_type} enregistré : piste "
                f"#{external_track_id}, f{start}→f{end}"
            )
            return True
        except Exception as exc:
            self._logs.append(f"[!] Comportement piste {external_track_id} : {exc}")
            return False

    @Slot(str, str, result=str)
    def attachObservationToTrack(self, ann_id: str, track_db_id: str) -> str:
        """Donne au poisson du registre la piste que le suivi vient de produire.

        L'intervalle s'écrit sur la piste, jamais sur l'observation : tant que
        l'observation n'en porte aucune, le poisson mesuré et sa broute restent
        deux objets étrangers, à l'écran comme à l'export. On ne réécrit
        cependant jamais un rattachement existant : rediriger en silence une
        observation vers une autre piste fausserait le comptage d'individus.

        Retourne « linked », « already », « conflict », « missing » (rien à
        rattacher) ou « error ».
        """
        ann_id = str(ann_id or "").strip()
        track_db_id = str(track_db_id or "").strip()
        if not ann_id or not track_db_id:
            return "missing"
        try:
            import fish_annotate as fa

            self._ensure_fv()
            outcome = fa.attach_observation_to_track(ann_id, track_db_id)
        except Exception as exc:
            self._logs.append(f"[!] Rattachement observation/piste : {exc}")
            return "error"
        if outcome == fa.LINK_LINKED:
            # La ligne sélectionnée doit relire sa piste : c'est elle que
            # selectedObservationEvents compare aux intervalles enregistrés.
            # refreshRegistry écrit son propre statut, d'où l'ordre.
            self.refreshRegistry()
            self._refresh_session_stats()
            self.selectedEventsChanged.emit()
            self._logs.append(
                f"Observation {ann_id} rattachée à la piste {track_db_id}"
            )
            self._set_status("Poisson du registre rattaché à la piste suivie")
        elif outcome == fa.LINK_CONFLICT:
            self._logs.append(
                f"[!] Observation {ann_id} déjà rattachée à une autre piste : "
                "rattachement refusé"
            )
            self._set_status(
                "Ce poisson appartient déjà à une autre piste : sa fiche n'a "
                "pas été modifiée"
            )
        return outcome

    @Slot(result=str)
    def detachCostSummary(self) -> str:
        """Ce que le détachement coûte, en une phrase, AVANT de le faire.

        Le refus d'écraser un rattachement prévenait l'utilisateur sans lui
        laisser d'issue. L'issue existe maintenant, mais elle ne doit pas être
        un bouton muet : la piste et ses événements survivent, ce sont leurs
        liens avec CE poisson qui sautent, et c'est exactement ce qu'il faut
        annoncer avant le clic.
        """
        if not self._selected_ann_id:
            return ""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            summary = fa.track_link_summary(self._selected_ann_id)
        except Exception as exc:
            self._logs.append(f"[!] Coût du détachement : {exc}")
            return ""
        if not summary.get("track_db_id"):
            return ""
        external = summary.get("external_track_id")
        piste = f"la piste #{external}" if external is not None else "sa piste"
        points = int(summary.get("point_count") or 0)
        intervals = int(summary.get("interval_count") or 0)
        if points <= 0 and intervals <= 0:
            return (
                f"Ce poisson quittera {piste}. Aucun événement n'y est "
                "enregistré : rien d'autre ne change."
            )
        parts = []
        if points > 0:
            parts.append(f"{points} bouchée(s)")
        if intervals > 0:
            parts.append(f"{intervals} intervalle(s)")
        return (
            f"Ce poisson quittera {piste} : {' et '.join(parts)} ne seront "
            "plus rattaché(e)s à lui, à l'écran comme à l'export. Ni la piste "
            "ni ces événements ne sont supprimés."
        )

    @Slot(result=str)
    def detachSelectedObservationFromTrack(self) -> str:
        """Défait le lien poisson / piste de la ligne sélectionnée.

        Retourne « detached », « not_linked », « missing » (aucune ligne
        sélectionnée) ou « error ».
        """
        ann_id = str(self._selected_ann_id or "").strip()
        if not ann_id:
            self._set_status("Sélectionnez d'abord une ligne du registre")
            return "missing"
        try:
            import fish_annotate as fa

            self._ensure_fv()
            outcome = fa.detach_observation_from_track(ann_id)
        except Exception as exc:
            self._logs.append(f"[!] Détachement observation/piste : {exc}")
            self._set_status(str(exc))
            return "error"
        if outcome == fa.LINK_NOT_LINKED:
            self._set_status("Ce poisson n'est rattaché à aucune piste")
            return outcome
        # Même ordre qu'au rattachement : refreshRegistry écrit son propre
        # statut, on pose le nôtre après.
        self.refreshRegistry()
        self.refreshBehaviorPoints()
        self._refresh_session_stats()
        self.selectedEventsChanged.emit()
        self._logs.append(f"Observation {ann_id} détachée de sa piste")
        self._set_status("Trajet détaché")
        return outcome

    @Slot(int)
    def deleteGrazingAt(self, row: int):
        eid = self._grazing.event_id_at(row)
        if not eid:
            return
        try:
            import fish_annotate as fa

            fa.delete_grazing_interval(eid)
            self.refreshRegistry()
            self.refreshGrazing()
        except Exception as exc:
            self._logs.append(f"[!] {exc}")

    @Slot(str, result=bool)
    def deleteSelectedDurationEvent(self, event_id: str) -> bool:
        """Retire cette durée du poisson sélectionné, en gardant piste et points."""
        if self._busy:
            return False
        for index, row in enumerate(self._grazing.rows()):
            if (str(row.get("event_id") or "") == event_id
                    and str(row.get("track_db_id") or "") == self.selectedTrackDbId):
                self.deleteGrazingAt(index)
                return not any(str(r.get("event_id") or "") == event_id
                               for r in self._grazing.rows())
        return False

    @Slot()
    def openDbFolder(self):
        """Ouvre le dossier de la base **effective** (racine configurée comprise)."""
        db = paths.annotations_db_path().parent
        if db.is_dir():
            os.startfile(str(db))

    # `exportGrazingDataset` a été retiré (07/12/2026) : sans bouton, il
    # écrivait les intervalles d'une seule vidéo dans `exports/grazing`, en
    # doublon du jeu broutage d'une session (`ProTools.exportSession`, choix
    # « Jeu broutage »), seul chemin restant. La ligne de commande garde
    # `annotations/scripts/export_grazing_dataset.py`.

    @Slot(str)
    def exportTimelineCsv(self, rank: str = "family"):
        if not self._media_id:
            self._set_status("Enregistrez la session d'abord")
            return
        out_dir = paths.exports_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            import fish_db_stats as fdb

            self._ensure_fv()
            result = fdb.export_session_timeline_auto_path(self._media_id, out_dir)
            self._set_status(
                f"Chronologie exportée ({result.get('row_count', 0)} lignes)"
            )
            self._logs.append(str(result.get("output_path", out_dir)))
        except Exception as exc:
            self._set_status(str(exc))

    @Slot()
    def exportAbundanceCsv(self):
        """Comptages image par image (MaxN).

        Le bouton « Abondance par image » appelait `exportTimelineCsv` : il
        livrait la chronologie détaillée, pas des comptages. Le format
        `csv_abundance` était déclaré dans le catalogue mais n'était jamais
        écrit - il l'est maintenant, descripteur Frictionless compris.
        """
        if not self._media_id:
            self._set_status("Enregistrez la session d'abord")
            return
        out_dir = paths.exports_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            import fish_db_stats as fdb

            self._ensure_fv()
            result = fdb.export_abundance_auto_path(self._media_id, out_dir)
            self._set_status(
                f"Abondance exportée ({plural(int(result.get('row_count', 0) or 0), 'image comptée', 'images comptées')})"
            )
            self._logs.append(str(result.get("output_path", out_dir)))
        except Exception as exc:
            self._set_status(str(exc))

    # `exportAndRetrain` a été supprimé en phase 7 : le slot n'exportait ni ne
    # réentraînait rien - il affichait « voir Hub Pro » et rendait la main. Le
    # réentraînement réel passe par `annotations/scripts/retrain_from_db.py`,
    # qui vise l'export scellé du noyau. Aucun appelant QML.

    @Property(int, notify=frameAiCountChanged)
    def frameAiCount(self):
        return self._frame_ai_count

    @Property(int, notify=frameManualCountChanged)
    def frameManualCount(self):
        return self._frame_manual_count

    @frameManualCount.setter
    def frameManualCount(self, v: int):
        v = max(0, int(v))
        self._set_frame_count_current(True)
        if self._frame_manual_count != v:
            self._frame_manual_count = v
            self.frameManualCountChanged.emit()

    @Property(bool, notify=frameCountValidatedChanged)
    def frameCountValidated(self):
        return self._frame_count_validated

    @Property(bool, notify=frameCountCurrentChanged)
    def frameCountCurrent(self):
        return self._frame_count_current

    def _set_frame_count_current(self, value: bool) -> None:
        value = bool(value)
        if self._frame_count_current != value:
            self._frame_count_current = value
            self.frameCountCurrentChanged.emit()

    @Property(float, notify=pendingStereoMeasureMmChanged)
    def pendingStereoMeasureMm(self):
        return self._pending_stereo_mm

    @Property(int, notify=sessionMaxVisibleFishChanged)
    def sessionMaxVisibleFish(self):
        return self._session_max_fish if self._session_max_fish is not None else -1

    @Property(str, notify=sessionStatsSummaryChanged)
    def sessionEventSummary(self):
        """Bilan des événements de la prise : « 12 bouchées · 3 broutages (41 s) »."""
        return self._session_event_summary

    @Property(str, notify=sessionStatsSummaryChanged)
    def sessionStatsSummary(self):
        return self._session_stats_summary

    @Property(int, notify=registryTotalCountChanged)
    def registryTotalCount(self):
        return self._registry_total

    @Property(int, notify=sessionRegistryStatsChanged)
    def sessionGrazingCount(self):
        return self._session_grazing_count

    @Property(int, notify=sessionRegistryStatsChanged)
    def sessionIntervalCount(self):
        """Durées de la session (début et fin), tous poissons et pistes."""
        return self._session_interval_count

    @Property(int, notify=sessionRegistryStatsChanged)
    def sessionInstantCount(self):
        """Instants de la session (une bouchée, une fuite)."""
        return self._session_instant_count

    @Property(int, notify=sessionRegistryStatsChanged)
    def sessionEventTotal(self):
        return self._session_event_total

    @Property(str, notify=sessionRegistryStatsChanged)
    def sessionEventsLine(self):
        """« 1 bouchée · 1 broutage » sur toute la session, ou vide."""
        return self._session_events_line

    @Property(bool, notify=sessionRegistryStatsChanged)
    def sessionHasTracking(self):
        return self._session_has_tracking

    @Property(int, notify=sessionRegistryStatsChanged)
    def sessionTrackedCount(self):
        return self._session_tracked_count

    @Property(int, notify=sessionRegistryStatsChanged)
    def sessionFlagCount(self):
        return self._session_flag_count

    @Property(int, notify=sessionRegistryStatsChanged)
    def sessionFlaggedCount(self):
        return self._session_flagged_count

    @Property(str, notify=sessionRegistryStatsChanged)
    def sessionFlagSummary(self):
        return self._session_flag_summary

    @Property(int, notify=fishialMinRefsChanged)
    def fishialMinRefs(self):
        return self._fishial_min_refs

    @fishialMinRefs.setter
    def fishialMinRefs(self, v: int):
        v = max(1, min(50, int(v)))
        if self._fishial_min_refs != v:
            try:
                import fish_db_stats as fdb

                self._ensure_fv()
                fdb.set_app_settings(fishial_min_refs=v)
            except Exception as exc:
                self._set_status(f"Impossible d'enregistrer le seuil Fishial : {exc}")
                return
            self._fishial_min_refs = v
            self.fishialMinRefsChanged.emit()
            self.refreshGallery()

    @Property(int, notify=currentFrameIndexChanged)
    def currentFrameIndex(self):
        return self._current_frame_index

    def _on_measure_frame_changed(self):
        if self._measure.playing:
            # Lecture simple : ni invalidation de sélection ni comptage
            # d'abondance (deux requêtes SQLite) par notification de position.
            self._frame_refresh_pending = True
            return
        # Une sélection est propre à une frame. Conserver seulement son index
        # pourrait désigner silencieusement un autre poisson après navigation.
        self._invalidate_pending_stereo_measure()
        self.selectBoxIndex(-1)
        self._set_frame_count_current(False)
        self.refreshFrameAbundance()

    @Property(float, notify=editMeasurementMmChanged)
    def editMeasurementMm(self):
        return self._edit_measurement_mm

    @editMeasurementMm.setter
    def editMeasurementMm(self, v: float):
        v = max(0.0, float(v))
        if abs(self._edit_measurement_mm - v) > 0.001:
            self._edit_measurement_mm = v
            self.editMeasurementMmChanged.emit()
            self._recompute_row_dirty()

    @Slot(float)
    def setEditMeasurementMm(self, v: float):
        self.editMeasurementMm = v

    @Slot(float)
    def applyMeasurementToSelectedRow(self, mm: float):
        if not self._selected_ann_id:
            self._set_status("Sélectionnez une ligne du registre")
            return
        if self._measure_doubt_waiting():
            self._set_status("Longueur douteuse : confirmez-la dans la fiche")
            return
        self.editMeasurementMm = mm
        self._persist_measurement(self._selected_ann_id, mm)

    def _persist_measurement(self, ann_id: str, mm: float, check: dict | None = None) -> bool:
        """Sérialise et coalesce les mesures par ``ann_id``.

        Une ligne n'a jamais deux transactions concurrentes : si 200 mm est
        demandé pendant l'écriture de 100 mm, le même worker termine 100 puis
        écrit 200. Ainsi la dernière valeur demandée est aussi la dernière
        commitée, quel que soit le temps pris par chaque transaction SQLite.
        Les lignes différentes restent indépendantes.
        """
        mm = max(0.0, float(mm))
        saved_id = str(ann_id)
        if not saved_id:
            return False
        self._measurement_generation += 1
        sequence = self._measurement_generation
        target = dict(self._pending_stereo_target or {})
        media_path = str(self._measure.leftVideo or "")
        request = {
            "sequence": sequence,
            "ann_id": saved_id,
            "measurement_mm": mm,
            # Doute confirmé, ou {} : une longueur sans doute efface la trace.
            # `check` : trace déjà faite (longueur en base gardée telle quelle).
            "measurement_check": dict(check) if check is not None else self._confirmed_check(),
            # Points de cette longueur, ou None (longueur gardée telle quelle,
            # ou saisie sans points) : les points en base restent alors, et
            # leur lecture dit qu'ils sont d'une autre longueur.
            "measurement_points": None if check is not None else self._measure_points_for(mm, saved_id),
            "target": target,
            "media_path": media_path,
        }
        self._measurement_latest_seq[saved_id] = sequence
        was_pending = saved_id in self._measurement_pending_ann_ids
        self._measurement_pending_ann_ids.add(saved_id)
        if not was_pending and saved_id == self._selected_ann_id:
            self.registryRowDirtyChanged.emit()
        self._recompute_row_dirty()

        start_worker = False
        with self._measurement_lock:
            state = self._measurement_queues.get(saved_id)
            if state is None:
                state = {"latest": request}
                self._measurement_queues[saved_id] = state
                start_worker = True
            else:
                # Une seule requête en attente suffit : seule la plus récente
                # a une valeur scientifique encore pertinente.
                state["latest"] = request

        if start_worker:
            _start_worker(lambda: self._run_measurement_queue(saved_id))
        return True

    def _run_measurement_queue(self, ann_id: str) -> None:
        """Worker unique d'une ligne. Ne touche jamais d'objet Qt."""
        while True:
            with self._measurement_lock:
                state = self._measurement_queues.get(ann_id)
                request = state.get("latest") if state else None
                if state is not None:
                    state["latest"] = None
            if request is None:
                return
            try:
                import fish_annotate as fa

                self._ensure_fv()
                fa.update_observation(
                    ann_id,
                    measurement_mm=float(request["measurement_mm"]),
                    measurement_check=dict(request.get("measurement_check") or {}),
                    measurement_points=request.get("measurement_points"),
                )
                result = dict(request)
                result["queue_empty"] = self._measurement_queue_is_empty(ann_id)
                self._measurementPersisted.emit(result)
            except Exception as exc:
                result = dict(request)
                result["error"] = str(exc)
                result["queue_empty"] = self._measurement_queue_is_empty(ann_id)
                self._measurementPersistFailed.emit(result)
            if result["queue_empty"]:
                return

    def _measurement_queue_is_empty(self, ann_id: str) -> bool:
        with self._measurement_lock:
            state = self._measurement_queues.get(ann_id)
            if state is None or state.get("latest") is None:
                self._measurement_queues.pop(ann_id, None)
                return True
            return False

    def _invalidate_measurement_operation(self) -> None:
        """Ne détache que l'état d'édition ; une transaction lancée va au bout."""
        self._recompute_row_dirty()

    def _reload_registry_after_measurement(self, ann_id: str) -> None:
        """Actualise une ligne ; reset complet uniquement si elle est introuvable."""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            rows = fa.list_observations(
                media_path=self._measure.leftVideo or None,
                ann_id=ann_id,
                limit=1,
            )
            updated = bool(rows) and self._registry.update_row_by_ann_id(ann_id, rows[0])
            if not updated:
                rows = fa.list_observations(media_path=self._measure.leftVideo or None)
                self._registry.set_rows(rows)
            self._resync_selected_registry_row()
            self.registryChanged.emit()
        except Exception as exc:
            self._logs.append(f"[!] Rafraîchissement mesure : {exc}")

    def _finish_measurement_persisted(self, result: dict) -> None:
        sequence = int(result.get("sequence", -1))
        ann_id = str(result.get("ann_id") or "")
        latest = self._measurement_latest_seq.get(ann_id) == sequence
        if latest and result.get("queue_empty"):
            self._measurement_pending_ann_ids.discard(ann_id)
            if ann_id == self._selected_ann_id:
                self.registryRowDirtyChanged.emit()
        self._reload_registry_after_measurement(ann_id)
        mm = float(result.get("measurement_mm") or 0.0)
        message = f"Mesure {decimal(mm, 1)} mm enregistrée sur la ligne {ann_id[:8]}"
        if (result.get("measurement_check") or {}).get("confirmed_on_review"):
            message = f"Longueur {decimal(mm, 1)} mm gardée malgré son doute, noté avec elle"
        self._logs.append(message)
        if latest and ann_id == self._selected_ann_id:
            idx = self._registry_index_by_ann_id(ann_id)
            if idx >= 0:
                self.loadRegistryRow(idx)
            self._consume_pending_stereo_measure(result.get("target") or None)
            self._set_status(message)
        else:
            self._recompute_row_dirty()

    def _finish_measurement_failed(self, result: dict) -> None:
        sequence = int(result.get("sequence", -1))
        ann_id = str(result.get("ann_id") or "")
        latest = self._measurement_latest_seq.get(ann_id) == sequence
        if latest and result.get("queue_empty"):
            self._measurement_pending_ann_ids.discard(ann_id)
            if ann_id == self._selected_ann_id:
                self.registryRowDirtyChanged.emit()
        self._reload_registry_after_measurement(ann_id)
        self._recompute_row_dirty()
        message = str(result.get("error") or "Échec de l'enregistrement de la mesure")
        contextual = f"Mesure ligne {ann_id[:8]} : {message}"
        self._logs.append(f"[!] {contextual}")
        if latest and ann_id == self._selected_ann_id:
            self._set_status(contextual)

    @staticmethod
    def _bbox_signature(box: dict) -> tuple[float, float, float, float]:
        return tuple(
            round(float(box.get(key, 0.0)), 4)
            for key in ("x1", "y1", "x2", "y2")
        )

    @staticmethod
    def _row_bbox_signature(data: dict) -> tuple[float, float, float, float] | None:
        geom = data.get("geometry") or {}
        if not all(key in geom for key in ("x_min", "y_min", "x_max", "y_max")):
            return None
        return tuple(
            round(float(geom[key]), 4)
            for key in ("x_min", "y_min", "x_max", "y_max")
        )

    def _current_abs_frame(self) -> int:
        return int(self._measure.leftAbsFrameAt(self._measure.frameIndex))

    def _selected_row_abs_frame(self) -> int | None:
        if not self._selected_row_data:
            return None
        value = self._selected_row_data.get("frame_index_abs")
        if value is not None:
            return int(value)
        if self._selected_row_data.get("frame_ref") == FRAME_REF_ABSOLUTE:
            return int(self._selected_row_data.get("frame_index", 0))
        return None

    def _current_stereo_target(self) -> dict | None:
        """Cible scientifique de la distance courante, jamais un index seul."""
        path = str(self._measure.leftVideo or "")
        if not path:
            return None
        abs_frame = self._current_abs_frame()
        # Une ligne explicitement focalisée est la cible scientifique, même
        # si une redétection proche (IoU) a aussi sélectionné une bbox IA dont
        # les coordonnées diffèrent de quelques pixels.
        if self._selected_ann_id and self._selected_row_abs_frame() == abs_frame:
            focus = getattr(self._fish, "focusBox", {}) if self._fish is not None else {}
            if focus and str(focus.get("annId") or "") == self._selected_ann_id:
                return {
                    "video": path,
                    "frame_index": abs_frame,
                    "bbox": self._row_bbox_signature(self._selected_row_data),
                    "ann_id": self._selected_ann_id,
                }
        box = None
        if self._fish is not None and self._selected_box_index >= 0:
            box = self._fish.lastBoxAtIndex(self._selected_box_index)
        if box:
            signature = self._bbox_signature(box)
            target = {
                "video": path,
                "frame_index": abs_frame,
                "bbox": signature,
            }
            if (
                self._selected_ann_id
                and self._selected_row_abs_frame() == abs_frame
                and self._row_bbox_signature(self._selected_row_data) == signature
            ):
                target["ann_id"] = self._selected_ann_id
            return target
        if self._selected_ann_id and self._selected_row_abs_frame() == abs_frame:
            return {
                "video": path,
                "frame_index": abs_frame,
                "bbox": self._row_bbox_signature(self._selected_row_data),
                "ann_id": self._selected_ann_id,
            }
        return None

    def _pending_measurement_for_box(
        self, path: str, abs_frame: int, box: dict,
    ) -> float | None:
        target = self._pending_stereo_target
        if self._pending_stereo_mm <= 0 or not target:
            return None
        if (
            target.get("video") != str(path)
            or target.get("frame_index") != int(abs_frame)
            or target.get("bbox") != self._bbox_signature(box)
        ):
            return None
        return self._pending_stereo_mm

    def _measure_points_for(self, mm, ann_id: str = "") -> dict | None:
        """Points A et B de la mesure stéréo en attente, si `mm` est bien sa
        longueur (et `ann_id` sa ligne) ; sinon None : rien n'est écrit, une
        longueur saisie à la main ne prend jamais les points d'une autre."""
        points = self._pending_measure_points
        if not points or self._pending_stereo_mm <= 0 or mm is None:
            return None
        if abs(float(self._pending_stereo_mm) - float(mm)) >= 0.05:
            return None
        target = self._pending_stereo_target or {}
        if ann_id and str(target.get("ann_id") or "") != str(ann_id):
            return None
        return dict(points)

    def _invalidate_pending_stereo_measure(self) -> None:
        self._set_pending_measure_check({})
        self._pending_measure_points = {}
        if self._pending_stereo_mm <= 0 and self._pending_stereo_target is None:
            return
        self._pending_stereo_mm = 0.0
        self._pending_stereo_target = None
        self.pendingStereoMeasureMmChanged.emit()

    # ── Doute d'une longueur ─────────────────────────────────────────────
    # La machine contrôle (écart entre les vues, vraisemblance, calibration),
    # la personne décide : une longueur douteuse ne s'écrit qu'après une
    # confirmation explicite, et elle garde la trace du doute. Une longueur
    # sans doute efface la trace d'avant.

    def _set_pending_measure_check(self, check: dict) -> None:
        check = dict(check or {})
        if check == self._pending_measure_check:
            # Même contrôle (même mesure) : la confirmation déjà donnée tient.
            if not check and self._measure_doubt_confirmed:
                self._measure_doubt_confirmed = False
            return
        self._pending_measure_check = check
        self._measure_doubt_confirmed = False
        self.measureDoubtChanged.emit()

    def _measure_doubt_waiting(self) -> bool:
        """Vrai si la longueur de la fiche est douteuse et pas encore confirmée."""
        return bool(self._pending_measure_check.get("doubtful")) and not self._measure_doubt_confirmed

    def _confirmed_check(self) -> dict:
        """Trace à écrire avec la longueur en attente : son doute, ou `{}`
        (longueur sans doute, qui efface l'ancienne trace). `confirmed` dit si
        la personne l'a confirmé ; les gardes n'écrivent jamais un doute qui
        ne l'est pas."""
        if not self._pending_measure_check.get("doubtful"):
            return {}
        from datetime import datetime, timezone

        check = dict(self._pending_measure_check)
        check["confirmed"] = bool(self._measure_doubt_confirmed)
        check["confirmed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        check["confirmed_by"] = ""
        try:
            from src.annodb.annotators import current_author_name
            from src.annodb.connection import session_scope

            with session_scope() as session:
                check["confirmed_by"] = current_author_name(session) or ""
        except Exception:
            pass
        return check

    def _set_selected_measure_check(self, data: dict) -> None:
        from src.backend.measure_service import stored_measurement_doubt

        # Appelé après `_snapshot_row_state` : `_saved_measurement_mm` est la
        # longueur enregistrée de CETTE ligne. Deux lignes sans trace mais de
        # longueurs différentes n'ont pas le même doute : on compare les deux.
        check = dict((data or {}).get("measurement_check") or {})
        doubt = stored_measurement_doubt(self._saved_measurement_mm, check)
        if check != self._selected_measure_check or doubt != self._selected_measure_doubt:
            self._selected_measure_check = check
            self._selected_measure_doubt = doubt
            self.measureDoubtChanged.emit()

    def _stored_doubt(self) -> dict:
        """Doute relu de la longueur enregistrée de la ligne ouverte, ou {}."""
        if not self._selected_ann_id:
            return {}
        if self._pending_measure_check.get("doubtful"):
            # Une mesure neuve en cours parle à sa place.
            return {}
        from src.backend.measure_service import stored_measurement_doubt

        return stored_measurement_doubt(self._saved_measurement_mm, self._selected_measure_check)

    @staticmethod
    def _doubt_sentences(check: dict) -> str:
        return "\n".join(str(r.get("text", "")) for r in (check.get("reasons") or []))

    @Property(list, constant=True)
    def doubtSaveTexts(self):
        """Message de Ctrl+Entrée retenu par le doute : [fiche neuve, poisson
        enregistré]. La file des messages le retire dès que le doute est levé."""
        return list(DOUBT_SAVE_TEXTS)

    @Property(bool, notify=measureDoubtChanged)
    def measureDoubt(self):
        """La longueur de la fiche est douteuse et attend une confirmation."""
        return self._measure_doubt_waiting()

    @Property(str, notify=measureDoubtChanged)
    def measureDoubtText(self):
        """Pourquoi la longueur de la fiche est douteuse, ou vide."""
        if not self._pending_measure_check.get("doubtful"):
            return ""
        return self._doubt_sentences(self._pending_measure_check)

    @Property(str, notify=measureDoubtChanged)
    def selectedMeasureDoubtText(self):
        """« Longueur enregistrée malgré un doute : … », ou vide.

        Seulement pour un doute confirmé : un doute qui ne l'est pas se dit
        dans le bloc d'alerte (`selectedMeasureDoubt`)."""
        doubt = self._stored_doubt()
        if not doubt.get("confirmed"):
            return ""
        who = str(doubt.get("confirmed_by") or "").strip()
        lead = (f"Longueur enregistrée malgré un doute, confirmé par {who} :" if who
                else "Longueur enregistrée malgré un doute :")
        return lead + "\n" + str(doubt.get("text") or "")

    @Property(bool, notify=measureDoubtChanged)
    def selectedMeasureDoubt(self):
        """La longueur ENREGISTRÉE de la ligne ouverte est douteuse et personne
        ne l'a confirmée (mesure d'avant les contrôles, par exemple)."""
        return bool(self._stored_doubt().get("doubtful"))

    @Property(str, notify=measureDoubtChanged)
    def selectedMeasureDoubtReasons(self):
        """Pourquoi la longueur enregistrée est douteuse, une raison par ligne."""
        doubt = self._stored_doubt()
        return str(doubt.get("text") or "") if doubt.get("doubtful") else ""

    @Slot(result=bool)
    def keepSelectedMeasurement(self) -> bool:
        """« Garder cette longueur » : la personne confirme une longueur
        douteuse déjà en base. Seul ce geste écrit la confirmation (qui,
        quand, pourquoi) ; la longueur elle-même ne change pas."""
        doubt = self._stored_doubt()
        mm = float(self._saved_measurement_mm or 0.0)
        if not doubt.get("doubtful") or mm <= 0:
            return False
        from datetime import datetime, timezone

        from src.backend.measure_service import confirmed_stored_check

        who = ""
        try:
            from src.annodb.annotators import current_author_name
            from src.annodb.connection import session_scope

            with session_scope() as session:
                who = current_author_name(session) or ""
        except Exception:
            pass
        check = confirmed_stored_check(
            mm, self._selected_measure_check, doubt, confirmed_by=who,
            confirmed_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        if not self._persist_measurement(self._selected_ann_id, mm, check=check):
            return False
        self._logs.append(f"Longueur douteuse gardée : {doubt.get('text', '')}")
        return True

    @Slot(result=bool)
    def confirmMeasureDoubt(self) -> bool:
        """« Enregistrer quand même » : la personne garde la longueur douteuse.

        Poisson déjà enregistré : la longueur s'écrit tout de suite, avec sa
        trace. Nouvelle fiche : elle partira avec le poisson, au prochain
        « Enregistrer le poisson ».
        """
        if not self._pending_measure_check.get("doubtful"):
            return False
        self._measure_doubt_confirmed = True
        self.measureDoubtChanged.emit()
        target = self._pending_stereo_target or {}
        ann_id = str(target.get("ann_id") or "")
        if ann_id and self._pending_stereo_mm > 0:
            self.editMeasurementMm = self._pending_stereo_mm
            self._persist_measurement(ann_id, self._pending_stereo_mm)
        else:
            self._set_status("Longueur douteuse gardée : elle sera enregistrée avec son doute")
        self._logs.append(
            f"Longueur douteuse confirmée : {self._doubt_sentences(self._pending_measure_check)}")
        return True

    @Slot(int)
    def invalidateMeasurementForBoxEdit(self, box_index: int, box: dict | None = None) -> None:
        """Oublie la longueur attachée à la géométrie avant sa mutation."""
        if int(box_index) != self._selected_box_index:
            return
        self._invalidate_measurement_operation()
        self._invalidate_pending_stereo_measure()
        if self._draft_active and box is not None:
            # Le cadre corrigé reste le même poisson : un second clic droit ne
            # doit pas rouvrir une fiche et écraser la taxonomie déjà saisie.
            self._draft_target["bbox"] = self._bbox_signature(box)
            self._draft_box_edited = True
            self.draftChanged.emit()
        if self._draft_active and self._edit_measurement_mm:
            # La fiche affichait encore la longueur de l'ancienne géométrie :
            # l'enregistrement ne l'écrira pas, le panneau ne doit donc plus
            # la montrer.
            self._edit_measurement_mm = 0.0
            self.editMeasurementMmChanged.emit()
            self._snapshot_row_state()
        self._set_status("Bbox modifiée - mesurez à nouveau")

    def _consume_pending_stereo_measure(self, target: dict | None) -> None:
        if target and target == self._pending_stereo_target:
            self._invalidate_pending_stereo_measure()

    @Slot()
    def onStereoMeasureChanged(self):
        mm = float(self._measure.distanceMm)
        if mm <= 0:
            self._invalidate_pending_stereo_measure()
            return
        target = self._current_stereo_target()
        if target is None:
            self._invalidate_pending_stereo_measure()
            self._set_status("Sélectionnez le cadre ou la ligne à mesurer")
            return
        self._pending_stereo_mm = mm
        self._pending_stereo_target = target
        checker = getattr(self._measure, "measure_check", None)
        self._set_pending_measure_check(checker() if callable(checker) else {})
        pointer = getattr(self._measure, "measure_points", None)
        try:
            self._pending_measure_points = dict(pointer() if callable(pointer) else {})
        except Exception as exc:  # noqa: BLE001 - la longueur reste, sans points
            self._pending_measure_points = {}
            self._logs.append(f"[!] Points de la mesure non gardés : {exc}")
        self.pendingStereoMeasureMmChanged.emit()
        ann_id = str(target.get("ann_id") or "")
        if ann_id and self._measure_doubt_waiting():
            # Poisson déjà enregistré : sa longueur ne change pas tant que la
            # personne n'a pas confirmé le doute (fiche, « Enregistrer quand
            # même »). L'ancienne valeur reste en base.
            self.editMeasurementMm = mm
            self._set_status(
                f"Longueur {decimal(mm, 1)} mm douteuse : reprenez les points ou "
                "confirmez-la dans la fiche")
        elif ann_id:
            self.editMeasurementMm = mm
            self._persist_measurement(ann_id, mm)
        elif (
            self._draft_active
            # On compare le CADRE, pas sa géométrie : redimensionner la bbox
            # avant de mesurer ne doit pas détacher la longueur de la fiche.
            and self._selected_box_index == self._draft_target.get("box_index")
            and target.get("frame_index") == self._draft_target.get("frame_index")
        ):
            # La fiche ouverte porte la longueur : « Enregistrer le poisson »
            # ecrira taxon ET mesure en une seule ecriture, sans passer par
            # une ligne d'abord vide.
            self.editMeasurementMm = mm
            self._snapshot_row_state()
            self._set_status(
                f"Longueur {decimal(mm, 1)} mm préremplie - vérifiez la taxonomie "
                "puis « Enregistrer le poisson »"
            )
        else:
            self._set_status(
                f"Mesure {decimal(mm, 1)} mm liée au cadre - ajoutez-le au registre"
            )

    def _refresh_session_stats(self, wait: bool = True):
        """Relit le bilan de la session (MaxN, images validées, événements).

        `wait=False` (chaque image, chaque changement de prise : 5 à 14 fois
        par geste, ~100 ms chacune) : la lecture part dans un fil, une seule
        à la fois, et seule la dernière demande est posée.
        """
        with self._stats_lock:
            self._stats_generation += 1
            generation = self._stats_generation
        if not self._media_id or not self._db_ok:
            self._session_max_fish = None
            self._session_stats_summary = ""
            self._session_grazing_count = 0
            self._session_interval_count = 0
            self._session_instant_count = 0
            self._session_event_total = 0
            self._session_events_line = ""
            self._session_has_tracking = False
            self.sessionMaxVisibleFishChanged.emit()
            self.sessionStatsSummaryChanged.emit()
            self.sessionRegistryStatsChanged.emit()
            return
        self._ensure_fv()
        if wait:
            self._finish_session_stats(
                self._read_session_stats(self._media_id, generation, self._session_id))
            return
        with self._stats_lock:
            self._stats_wanted = (self._media_id, generation, self._session_id)
            if self._stats_running:
                return
            self._stats_running = True
        self._stats_thread = _start_worker(self._session_stats_worker)

    def _session_stats_worker(self) -> None:
        """Fil de travail : relit le bilan tant qu'une demande attend."""
        while True:
            with self._stats_lock:
                wanted, self._stats_wanted = self._stats_wanted, None
                if wanted is None:
                    self._stats_running = False
                    return
            result = self._read_session_stats(*wanted)
            try:
                self._sessionStatsRead.emit(result)
            except RuntimeError:
                with self._stats_lock:
                    self._stats_running = False
                return  # contrôleur détruit entre-temps

    @staticmethod
    def _read_session_stats(media_id: str, generation: int, session_id: str = "") -> dict:
        """Lectures en base du bilan, sans rien toucher à l'écran."""
        out = {"media": media_id, "generation": generation}
        try:
            import fish_db_stats as fdb

            out["max"] = fdb.session_max_visible_fish(media_id)
            out["validated"] = fdb.count_validated_frames(media_id)
            out["detail"] = fdb.get_session_detail(media_id) or {}
            out["events"] = DataController._read_event_counts(session_id, media_id)
        except Exception as exc:  # noqa: BLE001 - rendu à l'interface
            out["error"] = str(exc)
        return out

    @staticmethod
    def _read_event_counts(session_id: str, media_id: str) -> dict:
        """Durées et instants de la session (toutes ses prises), par LA
        fonction de comptage (`fish_events.count_events`) : le bilan dit le
        même nombre que la fiche, la frise et le registre. Sans session : la
        prise ouverte."""
        from src.annodb import fish_events as fe
        from src.annodb.connection import session_scope
        from src.annodb.event_types import SCOPE_INTERVAL
        from src.annodb.sessions import session_media_ids

        with session_scope() as db:
            ids = session_media_ids(db, session_id) if session_id else []
            if not ids and media_id:
                ids = [media_id]
            if not ids:
                return {"total": 0, "interval": 0, "instant": 0, "summary": ""}
            counted = fe.count_events(db, media_ids=ids)
        intervals = sum(int(row.get("count") or 0) for row in counted["tally"]
                        if row.get("scope") == SCOPE_INTERVAL)
        total = int(counted["total"])
        return {"total": total, "interval": intervals, "instant": total - intervals,
                "summary": str(counted.get("summary") or "")}

    @Slot(object)
    def _finish_session_stats(self, result: dict) -> None:
        """Pose le bilan s'il est le plus récent et toujours celui de la vidéo."""
        if result.get("generation") != self._stats_generation:
            return  # une demande plus récente arrive ou est déjà posée
        if result.get("media") != self._media_id:
            return
        if result.get("error"):
            self._logs.append(f"[!] Stats session : {result['error']}")
            return
        try:
            mx = result.get("max")
            self._session_max_fish = mx
            validated_frames = result.get("validated", 0)
            detail = result.get("detail") or {}
            grazing = detail.get("grazing_count", 0)
            species = detail.get("species_count", 0)
            # Bilan : le compte unique des événements (lot E1), le même que
            # la fiche, la frise et le registre ; l'ancien compte des seuls
            # broutages sur piste reste le repli d'un détail sans ce champ.
            events = int(detail.get("event_total", grazing) or 0)
            self._session_event_summary = str(detail.get("event_summary") or "")
            # Mots de l'écran (P13) : « Max. vus ensemble », pas « MaxN » ;
            # « image », pas « frame » ; accords sans « (s) ».
            parts = []
            if mx is not None:
                parts.append(f"{MAX_SEEN_TOGETHER_LABEL} : {mx}")
            parts.append(plural(int(validated_frames or 0), "image validée", "images validées"))
            if events:
                parts.append(plural(events, "événement"))
            if species:
                parts.append(plural(int(species), "espèce"))
            self._session_stats_summary = " · ".join(parts) if parts else ""
            self._session_grazing_count = int(grazing or 0)
            counted = result.get("events") or {}
            self._session_interval_count = int(counted.get("interval", 0) or 0)
            self._session_instant_count = int(counted.get("instant", 0) or 0)
            self._session_event_total = int(counted.get("total", 0) or 0)
            self._session_events_line = str(counted.get("summary", "") or "")
            self._session_has_tracking = bool(detail.get("has_tracking"))
            self.sessionMaxVisibleFishChanged.emit()
            self.sessionStatsSummaryChanged.emit()
            self.sessionRegistryStatsChanged.emit()
        except Exception as exc:
            self._logs.append(f"[!] Stats session : {exc}")

    def _refresh_registry_stats(self, rows: list[dict]):
        """Flags posés et lien aux pistes, sur le périmètre du registre.

        Les deux se lisent dans les lignes déjà chargées : les recompter en
        base ferait une requête de plus pour la même vérité.
        """
        labels: Counter[str] = Counter()
        flagged = 0
        tracked = 0
        for row in rows:
            behaviors = row.get("behaviors") or []
            if behaviors:
                flagged += 1
                for flag in behaviors:
                    labels[str(flag.get("label") or flag.get("key") or "?")] += 1
            if row.get("track_id"):
                tracked += 1
        self._session_flag_count = sum(labels.values())
        self._session_flagged_count = flagged
        self._session_tracked_count = tracked
        self._session_flag_summary = " · ".join(
            f"{label} {count}" for label, count in labels.most_common()
        )
        self.sessionRegistryStatsChanged.emit()

    def _refresh_registry_total(self, retry: bool = True):
        total = 0
        if self._db_ok:
            try:
                import fish_annotate as fa

                self._ensure_fv()
                # Même portée que le compte d'une session (tous projets) :
                # le compte affiché ne dépasse jamais le total.
                total = int(fa.count_observations(project=None))
            except Exception as exc:  # noqa: BLE001 - base occupée au démarrage
                # Un 0 posé en silence restait affiché après la relance
                # (recette du 30/11) : la lecture ratée se dit et se refait.
                self._logs.append(f"[!] Total du registre : {exc}")
                if retry:
                    QTimer.singleShot(REGISTRY_TOTAL_RETRY_MS,
                                      lambda: self._refresh_registry_total(False))
                return
        if total != self._registry_total:
            self._registry_total = total
            self.registryTotalCountChanged.emit()

    @Slot()
    def refreshFrameAbundance(self):
        if self._measure.playing:
            # Les compteurs de la frame courante n'ont pas de sens pendant la
            # lecture, et chaque appel fait un upsert + un select SQLite.
            self._frame_refresh_pending = True
            return
        # Comptage indexe sur la frame ABSOLUE du fichier source. L'image
        # affichée et ce que l'IA y voit se disent toujours, base ou pas :
        # sans média en base (vidéos ouvertes hors session), la ligne restait
        # à « image 0 · IA 0 » sous 12 cadres détectés (capture B2, 30/11).
        frame = max(0, int(self._measure.leftAbsFrame))
        if frame != self._current_frame_index:
            self._current_frame_index = frame
            self.currentFrameIndexChanged.emit()
        ai_ready = bool(
            getattr(self._fish, "frameCountReady", False)
        ) if self._fish else False
        ai = (
            int(getattr(self._fish, "fishCount", 0) or 0)
            if ai_ready else 0
        )
        if not self._db_ok or not self._media_id:
            # Rien à écrire : la validation reste refusée, et le dit.
            self._frame_ai_count = ai
            self._frame_manual_count = ai
            self._frame_count_validated = False
            self._set_frame_count_current(False)
            self.frameAiCountChanged.emit()
            self.frameManualCountChanged.emit()
            self.frameCountValidatedChanged.emit()
            return
        if self._fish is not None and bool(getattr(self._fish, "following", False)):
            # Suivi en cours : le suiveur avance l'image dix fois par seconde
            # et écrit ses cadres en base. Attendre la base à chaque image
            # gelait l'interface 200 à 390 ms (juge du 07/12/2026). Le
            # comptage de l'image où le suivi s'arrête est relu à la fin.
            self._abundance_after_follow = True
            return
        # L'écriture et la relecture partent dans un fil de travail. Base
        # libre, on les attend au plus 200 ms : tout est posé ici même, comme
        # avant. Une écriture attend déjà la base : on n'attend plus du tout,
        # l'image avancée ne coûte rien au fil de l'interface, sa demande
        # rejoint la file et passera dès que la base se libère.
        job = {
            "media": self._media_id, "frame": frame, "ai": ai, "ai_ready": ai_ready,
            "done": threading.Event(), "applied": False, "row": None, "error": "",
        }
        self._ensure_fv()
        with self._abundance_lock:
            waiting = self._abundance_running
            if waiting:
                self._abundance_queue[(job["media"], job["frame"])] = job
            else:
                self._abundance_running = True
        if not waiting:
            _start_worker(lambda: self._abundance_worker(job))
        if not waiting and job["done"].wait(DB_UI_WAIT_S):
            job["applied"] = True
            self._apply_frame_abundance(job)
            return
        self._set_frame_count_current(ai_ready)
        self._frame_ai_count = ai
        self.frameAiCountChanged.emit()
        self._set_db_busy(True)

    def _abundance_worker(self, job: dict) -> None:
        """Fil de travail : écrit puis relit le comptage, réessaie si la base est tenue."""
        import time

        while job is not None:
            try:
                import fish_db_stats as fdb

                if job["ai_ready"]:
                    fdb.upsert_frame_abundance_ai(
                        job["media"], job["frame"], job["ai"], frame_ref=FRAME_REF_ABSOLUTE,
                    )
                job["row"] = fdb.get_frame_abundance(job["media"], job["frame"])
            except Exception as exc:
                if _is_db_busy(exc):
                    # Rien n'est perdu : la même écriture repart.
                    time.sleep(DB_BUSY_RETRY_S)
                    continue
                job["error"] = str(exc)
            with self._abundance_lock:
                job["pending_after"] = len(self._abundance_queue)
            job["done"].set()
            self._frameAbundanceDone.emit(job)
            with self._abundance_lock:
                if self._abundance_queue:
                    _key, job = self._abundance_queue.popitem(last=False)
                else:
                    job = None
                    self._abundance_running = False

    def _set_db_busy(self, busy: bool) -> None:
        if busy == self._db_busy:
            return
        self._db_busy = busy
        # Base de nouveau libre : dit au journal, plus sur l'image (lot R).
        self._set_status(DB_BUSY_TEXT if busy else "")
        self._logs.append(DB_BUSY_TEXT if busy else DB_FREE_TEXT)
        self.databaseBusyChanged.emit(busy)

    def _finish_frame_abundance(self, job: dict) -> None:
        """Résultat d'une écriture (fil de l'interface) : le message dit vrai.

        « enregistré » seulement quand l'écriture a réussi et que plus rien
        n'attend ; « en attente » tant que d'autres images attendent la base ;
        « échec », avec la raison, quand elle a été refusée.
        """
        if job.get("error"):
            if self._db_busy:
                self._db_busy = False
                self.databaseBusyChanged.emit(False)
            self._set_status(DB_FAIL_TEXT.format(frame=job["frame"], error=job["error"]))
            self._logs.append(f"[!] {self._status}")
        elif not job.get("pending_after"):
            self._set_db_busy(False)
        if job.get("applied"):
            return
        job["applied"] = True
        if job["media"] != self._media_id or job["frame"] != self._current_frame_index:
            return
        self._apply_frame_abundance(job)

    def _apply_frame_abundance(self, job: dict) -> None:
        if job.get("error"):
            self._logs.append(f"[!] Comptage frame : {job['error']}")
            return
        try:
            row = job.get("row") or {}
            ai, ai_ready = job["ai"], job["ai_ready"]
            has_current_row = bool(row.get("exists"))
            self._set_frame_count_current(ai_ready or has_current_row)
            self._frame_ai_count = int(row.get("ai_count", ai) or 0) if row else ai
            if row.get("validated"):
                self._frame_manual_count = int(
                    row.get("manual_count") if row.get("manual_count") is not None else row.get("effective_count", ai)
                )
            else:
                self._frame_manual_count = int(row.get("manual_count") or self._frame_ai_count or ai)
            self._frame_count_validated = bool(row.get("validated"))
            self.frameAiCountChanged.emit()
            self.frameManualCountChanged.emit()
            self.frameCountValidatedChanged.emit()
            # Chaque image et chaque changement de prise passent ici, 5 à 14
            # fois par geste : le bilan se relit hors du fil de l'interface.
            self._refresh_session_stats(wait=False)
        except Exception as exc:
            self._logs.append(f"[!] Comptage frame : {exc}")

    @Slot(int)
    def validateFrameCount(self, manual_count: int = -1):
        if not self._media_id:
            self._set_status("Enregistrez la session d'abord")
            return
        if not self._frame_count_current:
            self._set_status(
                "Attendez le comptage de cette image ou saisissez une valeur"
            )
            return
        count = manual_count if manual_count >= 0 else self._frame_manual_count
        frame = self._current_frame_index
        try:
            import fish_db_stats as fdb

            self._ensure_fv()
            row = fdb.validate_frame_abundance(
                self._media_id,
                frame,
                count,
                ai_count=self._frame_ai_count,
                frame_ref=FRAME_REF_ABSOLUTE,
            )
            self._frame_manual_count = int(row.get("effective_count", count))
            self._frame_count_validated = True
            self.frameManualCountChanged.emit()
            self.frameCountValidatedChanged.emit()
            self._refresh_session_stats()
            self._set_status(f"Image {frame} : {plural(self._frame_manual_count, 'spécimen validé', 'spécimens validés')}")
            self._logs.append(self._status)
        except Exception as exc:
            self._set_status(str(exc))

    @Slot()
    def applyStereoMeasureToSelected(self):
        if not self._selected_ann_id:
            self._set_status("Sélectionnez une ligne du registre")
            return
        if self._pending_stereo_mm <= 0:
            self._set_status("Faites d'abord une mesure stéréo A→B")
            return
        target = self._pending_stereo_target
        if not target or target.get("ann_id") != self._selected_ann_id:
            self._set_status("La mesure ne correspond pas à la ligne sélectionnée")
            return
        if self._measure_doubt_waiting():
            self._set_status("Longueur douteuse : confirmez-la dans la fiche")
            return
        self.editMeasurementMm = self._pending_stereo_mm
        self._persist_measurement(self._selected_ann_id, self._pending_stereo_mm)

    # `validateSessionAnnotations` a ete SUPPRIME (phase 1, decision superviseur).
    # Il passait en masse a `validated` toute observation dont un rang etait non
    # vide - y compris les taxons **pre-remplis par l'IA et jamais relus**. La
    # base affichait donc de la vérité terrain qui n'en etait pas, et un
    # reentrainement se serait nourri des erreurs du modele.
    # La validation se fait desormais ligne a ligne (bouton « Valider
    # l'identification », `saveSelectedRow`), qui pose `identification_status`,
    # `reviewed_by` et `reviewed_at`.

    @Slot()
    def loadFishialSettings(self):
        try:
            import fish_db_stats as fdb

            self._ensure_fv()
            settings = fdb.get_app_settings()
            self.fishialMinRefs = int(settings.get("fishial_min_refs", _default_min_refs()))
        except Exception:
            pass

    @Slot()
    def exportSessionCsvForCurrent(self):
        if not self._media_id:
            self._set_status("Session non enregistrée")
            return
        out_dir = paths.exports_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            import fish_db_stats as fdb

            self._ensure_fv()
            result = fdb.export_session_timeline_auto_path(self._media_id, out_dir)
            self._set_status(f"CSV exporté ({result.get('row_count', 0)} lignes)")
            self._logs.append(str(result.get("output_path", "")))
        except Exception as exc:
            self._set_status(str(exc))
