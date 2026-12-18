"""Page Sessions - une sortie sur un site : une calibration, plusieurs prises.

Spécification : `design/retours-terrain-2026-10/decisions.md` (D1 à D4).

Une session contient **une calibration** (paire de vidéos de la mire, sa
synchro, sa fenêtre In/Out, ses fichiers de calibration ; jamais une prise) et
**des prises** (paires horaires du site, chacune avec sa synchro et ses
mesures). `camera_parameters/` est l'**établi** : il porte toujours les
fichiers du contexte actif (voir `session_context.py`).

Contrat exposé au QML (objet de contexte `Sessions`)
====================================================

Signaux
-------
- ``contextChanged()`` : l'établi vient de changer de contexte (calibration ou
  prise). Synchronisation et Calibration sont déjà relues ; Mesure est relue
  par `AppController` (ou par `MeasureController.onContextChanged()` s'il
  existe, point d'accroche laissé au contrôleur de mesure).
- ``overviewChanged()`` : notification de `activeContext`, `contextChips`,
  `nextStep`, `selectedTakes`, `selectedCalibration`, `calibrationSources`.
- ``addTakesRequested()`` : `runNextStep()` demande d'ouvrir le dialogue
  d'ajout des prises (page Sessions).
- ``takesAdded(int added, str message)`` : fin d'un `addTakes()` (0 = refus,
  `message` dit pourquoi).
- signaux historiques conservés : `sessionsChanged`, `selectedChanged`,
  `activeSessionChanged`, `statusTextChanged`, `busyChanged`, `formChanged`,
  `moveTargetsChanged`.

Propriétés (lecture seule)
--------------------------
- ``activeContext`` (dict) : ``sessionId, sessionName, kind`` (``""``,
  ``"calibration"`` ou ``"prise"``), ``pairId, label`` (« Calibration »,
  « Prise 2 »).
- ``contextChips`` (list[dict]) : barre de session, dans l'ordre : la
  calibration puis les prises ; ``kind, pairId, label, state`` avec ``state``
  ∈ ``done | todo | active``, ``word`` (le mot d'état) et ``ready`` (prise
  prête), tous lus dans les règles de `src/util/session_rules.py`.
- ``renameTake(pairId: str, name: str) -> bool`` : nomme une prise (vide : elle
  reprend « Prise N ») ; ``label`` porte partout ce nom suivi de l'heure de
  début de la vidéo quand elle est connue (« Prise 3 · 08:52 »), ``name`` le
  nom donné seul, ``defaultName`` « Prise N ».
- ``selectedTakes`` (list[dict]) : ``pairId, position, label, leftName,
  rightName, leftAvailable, rightAvailable, durationText`` (« 13 min 30 s »,
  vide si la vidéo est inaccessible), ``synced`` (bool), ``offsetText``,
  ``measurementCount, observationCount``, ``state`` ∈ ``todo | ready |
  measured | missing``, ``cause`` et ``remedy`` (règle R3, lot G), ``status``
  (code détaillé), ``statusLabel`` (« À synchroniser », « Prête à mesurer »,
  « Mesurée »), ``resolutionDetail`` (les tailles comparées quand la vidéo
  n'a pas la résolution de la mire, vide sinon : un détail, sans état ni
  alerte), ``thumbnailUrl``
  (adresse ``file:`` de la vignette de la vidéo gauche, vide tant qu'elle
  n'est pas encore écrite : elle est faite hors du fil de l'interface, puis
  `overviewChanged` est émis).
- ``selectedCalibration`` (dict) : ``hasVideos, leftName, rightName, synced,
  calibrated, rmseText`` (« erreur de calibration 0,42 px »), ``statusLabel``,
  ``state, cause, remedy`` (règle R2). (Remplace
  l'ancienne chaîne « profil · sha » : elle reste en
  ``selectedCalibrationText``.)
- ``nextStep`` (dict) : ``label`` (texte du bouton principal), ``kind`` ∈
  ``none | load_calibration_videos | sync_calibration | calibrate | add_takes
  | sync_take | measure_take | export``, ``pairId``, ``page`` (index de page).
- ``calibrationSources`` (list[dict]) : autres sessions dont la calibration
  peut être reprise : ``sessionId, name, rmseText``.
- ``calibrationBackups`` (list[dict]) : établis d'avant les sessions qui
  portent une calibration, ``session_id`` (nom du dossier de sauvegarde),
  ``name`` (« Calibration d'avant la mise à jour (27/10) »),
  ``calibrated`` ; `copyCalibrationFrom(session_id)` les reprend.

Règles de bascule
-----------------
- Aucun changement de contexte (prise, calibration, session, création,
  suppression) ni choix de vidéo dans Sync pendant une attache, un ajout de
  prises, une synchro ou une calibration : refus et message (« Patientez :
  la vidéo est en cours d'enregistrement »). La sélection ne change que si
  l'établi a suivi.
- L'établi n'est rangé dans un contexte que si son `videos.txt` le décrit ;
  sinon il est sauvegardé à part (`sessions/_etabli-non-range-<date>/`).
- La calibration terminée revient à la session qui l'a lancée.
- Recalibrer archive l'ancienne calibration
  (`sessions/<id>/calibrations/<sha12>/`) : les prises mesurées la gardent
  (base, établi en Mesure, export), les autres prennent la nouvelle.

Slots
-----
- ``renameSession(session_id: str, name: str) -> bool`` et
  ``renameSelected(name: str) -> bool`` : nom non vide, liste et nom affiché
  rafraîchis partout (données, contexte actif, médias pour l'export).
- ``activateCalibration() -> bool``, ``activateTake(pairId: str) -> bool`` :
  changent de contexte (refus si une synchro ou une calibration tourne).
- ``requestContext(kind: str, pairId: str) -> bool`` (pastilles de la barre) :
  `activeContext` et `contextChips` passent tout de suite au contexte choisi
  avec ``loading`` vrai (`contextLoading`), l'établi est copié hors du fil de
  l'interface (seul ce qui a changé, établi « en transit » : rien d'autre n'y
  écrit), puis les écrans relisent ; des clics rapprochés : le dernier
  gagne. `waitContextLoaded()` attend la fin (tests, captures).
- Liste des sessions : une sortie « À venir » dont la date est passée est
  affichée « En cours » (`status`), la base garde ``db_status``.
- ``runNextStep()`` : active le bon contexte puis règle `App.currentPage`
  (2 Synchronisation, 3 Calibration, 4 Mesure, 5 Données, 7 Sessions avec
  `addTakesRequested()`).
- ``openNextTakeToMeasure() -> bool`` (relayé par `App.goToMeasureNextTake()`):
  première prise non mesurée (de préférence synchronisée) dans Mesure, sinon
  page Sessions. Sert au bouton « Passer à la mesure » de la Calibration : les
  vidéos de la mire ne deviennent jamais une prise EN SILENCE (F9) ; un geste
  explicite (`measureMireToo`, rôle « Mire et prise » à l'import) le fait.
- ``proposeTakePairs(leftPaths: list, rightPaths: list) -> list`` : paires
  formées d'après l'heure de début des vidéos quand elle est lisible
  (`util/take_pairing.py`), sinon dans l'ordre naturel des noms ; chaque
  élément : ``position`` (rang de la future prise, à la suite des prises
  existantes ; -1 pour une vidéo seule), ``complete`` (bool), ``missingSide``
  (« left », « right » ou vide), ``left, right, leftName, rightName,
  leftDurationText, rightDurationText, durationText`` (la plus courte des
  deux), ``warning`` (durées écartées de plus de 2 s, vidéo seule qui restera
  de côté, vidéo déjà dans une autre session, vidéo de la mire), ``toCheck``
  (paire à vérifier), ``pairing`` (« time » ou « rank ») et ``pairingNote``
  (phrase dite par la fenêtre d'ajout). ``proposeTakePairsByRank`` : l'ordre
  des noms seul (décalage manuel d'une caméra).
- ``addTakes(pairs: list) -> int`` : rattache dans l'ordre, à la suite
  (éléments `{left, right}` ou `[left, right]`). Les lignes sans vidéo d'un
  côté restent de côté (nommées dans le message final), les paires complètes
  sont ajoutées. Une vidéo déjà dans une autre session fait refuser le lot
  avec un message clair. Renvoie le nombre de prises soumises (le
  rattachement calcule les empreintes en tâche de fond ; fin signalée par
  `takesAdded`, y compris pour un refus immédiat).
- ``reopenSelectedSession()`` : une session terminée repasse « En cours »
  (``selectedIsClosed``).
- ``calibrationChangePreview(sourceId: str) -> dict`` et ``resyncPreview() ->
  dict`` : textes des fenêtres de confirmation (reprendre, recalculer ou
  importer une calibration ; resynchroniser une prise mesurée,
  ``activeTakeMeasures``).
- Messages à l'écran : `_set_status(texte, genre)` les passe à
  `App.notify(genre, texte, détails)` (voir `notices.py`).
- ``detachTake(pairId: str) -> bool`` : retire une prise sans annotation ;
  refus clair si elle porte des mesures.
- ``copyCalibrationFrom(session_id: str) -> bool`` : reprend la calibration
  rangée d'une autre session pour la session active.
- slots historiques conservés : `refresh`, `selectSession`, `createSession`,
  `attachCurrentPair`, `openSelectedSession` (= `runNextStep`), `openPairAt`,
  `openSessionAt`, `deleteSelectedSession`, `movePairTo`, `setSelectedStatus`,
  `refreezePairOffset`, `openSelectedFolder`, `openDatabaseFolder`.

Côté Synchronisation (`Sync`) : ``canDeriveOffset`` (bool),
``derivedOffsetText`` (str), ``derivedSyncPending`` (bool : synchro déduite
enregistrée « à vérifier »), ``deriveOffsetFromPreviousTake()`` (second appui
= validation), ``validateDerivedSync()``, ``setUserVideo(left: bool, path:
str)`` (sélecteur ou glisser-déposer). La synchro déduite compte exactement
les images de la prise précédente (l'en-tête est approximatif).

Vidéos choisies par l'utilisateur
---------------------------------
- Sync en contexte calibration : ce sont les vidéos de la mire, jamais une
  prise (D1).
- Sync en contexte prise : la prise n'est remplacée qu'une fois les deux
  vidéos choisies (une vidéo déjà rangée ailleurs est traitée tout de suite) ;
  une prise mesurée ne change jamais de vidéo (refus, « Ajouter les vidéos du
  site » à la place). `fa.join_loaded_pair` : une vidéo changée remplace celle
  de la prise active, une paire d'une autre session y emmène, et le contexte
  bascule sur la prise obtenue. Un refus rend à la prise son établi.
- Entrer dans Mesure ou changer de contexte ne rattache rien (F5).

Un seul chemin d'ajout (lot F, 27/11/2026)
------------------------------------------
- Les prises se créent par la fenêtre d'ajout de la session (`addTakes`),
  et là seulement. Dans Mesure, avec une session ouverte, « Choisir la vidéo
  gauche/droite… » ouvre cette fenêtre ; « Charger les vidéos de la
  Synchronisation » et « Recharger dernière paire » relisent la prise
  active, sans rien rattacher (`MeasureController.set_video_command_hook`).
- Une paire chargée dans Mesure par un autre chemin : si elle est déjà
  rangée, sa session et sa prise s'ouvrent ; si elle est libre, Mesure revient
  à la prise d'avant et la fenêtre d'ajout s'ouvre avec ces deux vidéos
  (fermer la fenêtre ne crée rien) ; si une seule des deux vidéos appartient
  à une prise, rien n'est changé et Mesure revient à la prise d'avant.
  Aucune prise existante n'est modifiée depuis Mesure.
- La mire se choisit dans la même fenêtre, en mode « mire » (une paire) :
  `requestMireVideos()`, `proposeMirePair(left, right)`, `setMireVideos(left,
  right)`. ``videoPickerRequested(mode, left, right)`` demande à la page
  d'ouvrir la fenêtre (« takes » ou « mire », vidéos déjà choisies) ;
  `requestVideoPicker()` choisit le mode d'après le contexte actif.
- Voir avant de valider : chaque ligne de `proposeTakePairs` porte
  ``leftMeta / rightMeta`` (durée, résolution, images par seconde),
  ``leftPreview / rightPreview`` (adresse de l'aperçu, vide tant qu'il n'est
  pas décodé : ``previewReady(path, url, ok)`` l'annonce, depuis un fil à
  part) et ``blocked`` avec ``blockReason`` (« Vidéo illisible : … » pour un
  fichier vide, sans index ou au codec non lu) : une ligne bloquée n'est pas
  ajoutée, et `addTakes` la refuse aussi.
- La mire de la session ne devient jamais une prise en silence (défaut du
  27/10 : la charger dans Mesure la rattachait comme prise 1). Le terrain
  filme la mire puis les poissons dans le même fichier (décision de Thomas du
  30/11/2026) : un geste explicite fait de la paire de la mire AUSSI une
  prise, `measureMireToo()` (« Mesurer aussi sur ces vidéos »), la ligne de
  la fenêtre d'ajout qui porte la paire complète de la mire, ou le rôle
  « Mire et prise » d'`importPairs(rows)`. La prise reprend la synchro de la
  mire (`session_context.seed_take_from_mire`), jamais sa fenêtre In/Out :
  toute la vidéo se mesure, la calibration garde ses poignées. Une seule
  vidéo de la mire mariée à une autre reste refusée.
- Fenêtre Importer (`AddTakesDialog`, bouton de la barre de session) :
  `mireTakeOffer` (l'option « Réutiliser la vidéo de la mire comme prise »),
  `importPairs(rows)` (rôle de chaque paire), `openSessionById(id)` (rouvrir
  une autre session) ; `pairOrigin` dit d'où vient la paire de l'établi.
- Sans session ouverte, enregistrer un poisson range la paire chargée dans la
  session « Brouillon du JJ/MM/AAAA » (créée une fois, « En cours »), qui
  s'ouvre ; un message le dit.

Vidéos à relier (lot C)
-----------------------
- ``missingCount`` (int), ``missingText`` (« 3 vidéos introuvables : le
  disque a peut-être changé de lettre. »), ``mediaFolder`` (dossier des vidéos
  retenu pour la session), ``relinkBusy`` (bool), ``relinkProgress`` (0 à 1),
  ``relinkProgressText`` ; notification ``relinkChanged`` pour les trois
  dernières. ``selectedTakes[i].missingSides`` (« left », « right ») et
  ``selectedCalibration.missingCount / missingText`` pour la mire.
- ``relinkFromFolder()`` (sélecteur de dossier) puis ``relinkFolder(folder)
  -> bool`` : cherche sous le dossier, sous-dossiers compris, par fin de
  chemin, nom, puis taille et empreinte ; relie d'un coup toutes les vidéos
  d'empreinte identique ; demande une confirmation explicite pour un fichier
  de même nom mais de contenu différent (jamais relié sinon).
- ``relinkTake(pairId, side)`` (sélecteur de fichier ; ``side`` vide = premier
  côté introuvable) puis ``relinkTakeFile(pairId, side, path) -> bool``.
- ``nextStep.kind == "relink"`` quand la prochaine prise à traiter (ou la mire
  à calibrer) n'a plus ses vidéos.
- ``applyRelinkedPaths(session_id, mapping)`` : les `videos.txt` rangés
  suivent (aussi appelé par le bouton de l'export).

Une vidéo est reconnue par son contenu (D15, 27/11/2026)
--------------------------------------------------------
- Identité : empreinte rapide (`annodb/fingerprint.py`, 12 Mo lus), gardée en
  base avec la taille et la date du fichier ; l'empreinte complète reste la
  preuve, refaite en tâche de fond (`waitProofs()` pour les tests).
- ``selectedTakes[i].status`` vaut aussi ``changed`` (« Vidéo changée » : un
  autre contenu à la place du fichier), ``missing`` (« Vidéo introuvable »)
  ou ``cloud`` (« Pas encore sur ce PC », OneDrive à la demande), avec
  ``changedSides`` et ``cloudSides`` à côté de ``missingSides``. Jamais
  « Prête à mesurer » pour une prise sans ses vidéos.
- Ouvrir une prise (`activateTake`, `requestContext`, `openPairAt`,
  `runNextStep`, `openNextTakeToMeasure`) : taille et date inchangées, elle
  s'ouvre ; taille différente, refus « vidéo changée » ; date changée ou
  fichier absent, vérification hors du fil de l'interface (empreinte relue,
  vidéo absente cherchée près de la session et reliée si l'empreinte
  concorde), puis ouverture ou refus. `waitTakeVerified()` attend la fin.
- ``requestVideoPickerWith(left, right)`` : fichiers déposés sur une page,
  fenêtre d'ajout préremplie (D1 remplacée le 27/11).
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import queue
import re
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

from src.backend import take_thumbnails
from src.backend.video_probe import probe_video
from src.controllers import session_context as sc
from src.controllers.notices import (
    NOTICE_ERROR,
    NOTICE_INFO,
    NOTICE_SUCCESS,
    NOTICE_WARNING,
)
from src.controllers.data_controller import SESSION_FIELDS_REFUSED_TEXT, DataController
from src.controllers.measure_controller import (
    VIDEO_FROM_SYNC,
    VIDEO_PICK_LEFT,
    VIDEO_PICK_RIGHT,
    VIDEO_RELOAD,
    MeasureController,
)
from src.models.session_rows_model import SessionFilterModel, SessionRowsModel
from src.util import calib_resolution, paths, session_rules, take_pairing
from src.util import storage_config as _fish_vision_on_path  # noqa: F401 - rend `src.annodb` importable
from src.util.human_errors import human_error_text
from src.util.log_model import LogModel
from src.util.wording import RMSE_DIGITS, decimal

from src.annodb.calibrations import (  # noqa: E402
    CALIBRATION_LABEL,
    MEASURED_KEEPS_TEXT,
    calibration_label,
)
from src.annodb.fingerprint import cloud_only, cloud_only_text  # noqa: E402
from src.annodb.projects import (  # noqa: E402
    FILE_CHANGED,
    FILE_CLOUD,
    FILE_MISSING,
    FILE_SAME,
    FILE_UNVERIFIED,
)

# ── D17 : plusieurs calibrations dans une session (07/12/2026) ──────────────
# « Ajouter une calibration » : la fenêtre Importer en mode mire, pour une
# calibration de plus (`newCalib`).
PICKER_NEW_CALIBRATION = "newCalib"
ADD_CALIBRATION_ACTION = "Ajouter une calibration (autre réglage des caméras)"
CALIBRATION_ADDED_TEXT = "{label} ajoutée : {name}. Étape suivante : {step}."
CALIBRATION_REMOVED_TEXT = "{label} retirée de la session"
TAKE_CALIBRATION_SET_TEXT = "{take} : mesurée avec la {label}"
CALIBRATION_NOT_READY_TEXT = "La {label} n'est pas encore calibrée"
CALIBRATION_SYNC_STEP = "Synchroniser la mire {number}"
CALIBRATION_CALIBRATE_STEP = "Calibrer la mire {number}"
MEASURE_TAKE_STEP = "Mesurer la prise {number}"
# Infobulle de la calibration d'une prise : format et erreur.
# `rmse` porte déjà ses mots (`format_rmse` : « erreur de calibration 0,42 px »).
CALIBRATION_TIP = "{label} · {size} · {rmse}"
# Ligne d'attente de Mesure pendant l'ouverture d'une prise (R-ATTENTE).
OPENING_TAKE_TEXT = "Ouverture de la {label}"
# Ligne d'attente de l'import (E2) : l'empreinte complète d'une vidéo nouvelle
# est lue en entier, la ligne dit laquelle et où en est la lecture du lot.
FINGERPRINT_TEXT = "Empreinte de {name}"
IMPORT_PROGRESS_INTERVAL_S = 0.1
_GIB = float(1 << 30)
_MIB = float(1 << 20)


def bytes_progress_text(done: float, total: float) -> str:
    """« 1,2 / 3,8 Go » (« 120 / 850 Mo » sous 1 Go)."""
    if total >= _GIB:
        return f"{decimal(done / _GIB, 1)} / {decimal(total / _GIB, 1)} Go"
    return f"{decimal(done / _MIB, 0)} / {decimal(total / _MIB, 0)} Mo"


def import_error_text(exc: BaseException) -> str:
    """Échec d'un import, en mots (R-ERREUR).

    Les refus du domaine (vidéo déjà dans une autre session, incomplète,
    changée, restée dans le nuage) portent déjà leur phrase ; tout le reste
    (système, base, mémoire) passe par le traducteur commun.
    """
    text = str(exc)
    if text and (isinstance(exc, ValueError) or text.startswith("Vidéo")
                 or getattr(exc, "path", None) is not None):
        return text
    return human_error_text(exc)
# ── D18 : bilan de plusieurs sessions ───────────────────────────────────────
MULTI_REPORT_MIN = 2
MULTI_REPORT_TOO_FEW_TEXT = "Cochez au moins deux sessions pour leur bilan"
# ── D20 : Fishial apprend d'une session ─────────────────────────────────────
LEARN_RUNNING_TEXT = "Apprentissage de la session : {done} sur {total}"
LEARN_DONE_TEXT = "Bibliothèque Fishial : {images} apprise{plural} dans « {name} »"
LEARN_NOTHING_TEXT = "Aucun poisson validé à apprendre dans « {name} »"
# Poissons non appris : une phrase par cause, jamais le code interne de
# `fishial_gallery.learn_from_observation` (« crop_invalide »...). `{s}` porte
# le pluriel. Une cause inconnue dit « sans image exploitable ».
LEARN_REASON_NO_IMAGE = "sans image exploitable"
LEARN_REASONS = {
    "crop_invalide": LEARN_REASON_NO_IMAGE,
    "image_illisible": LEARN_REASON_NO_IMAGE,
    "embedding_invalide": LEARN_REASON_NO_IMAGE,
    "media_absent": "dont la vidéo est introuvable",
    "media_inaccessible": "dont la vidéo est introuvable",
    "frame_inaccessible": "dont la vidéo est introuvable",
    "espece_non_validee": "sans espèce relue",
    "rang_espece_requis": "sans espèce relue",
    "poisson_introuvable": "supprimé{s} entre-temps",
}
LEARN_REASON_ERROR = "non appris : erreur notée au journal"
# Vidéo absente ou erreur : le poisson reste proposé (il le sera de nouveau
# quand la vidéo sera là). Les autres causes l'écartent du compte du bouton.
LEARN_RETRY_REASONS = ("media_absent", "media_inaccessible", "frame_inaccessible")
LEARN_FAILED_TEXT = "{fish} {why}"
LEARN_UNDONE_TEXT = "Bibliothèque Fishial : {count} image{plural} de « {name} » retirée{plural}"
LEARN_NOTHING_TO_UNDO_TEXT = "Rien à retirer de la bibliothèque pour « {name} »"
# ── F7 : session exportée puis modifiée ─────────────────────────────────────
EXPORT_REOPENED_TEXT = "« {name} » modifiée depuis son export : elle repasse « En cours »"
# Aperçu avant de calibrer ou d'importer : la calibration visée (1, 2...).
RECALIBRATION_REPLACES_TEXT = "Elle remplacera la {label} actuelle{current}, qui reste archivée."
RECALIBRATION_FIRST_TEXT = "La {label} n'a pas encore été calculée : ce sera sa première calibration."
# Calibration en échec sans cause donnée par le calcul (`Calib.lastRunNotice`).
CALIBRATION_FAILED_TEXT = "La calibration n'a pas abouti : rien n'a été enregistré."

# Session active mémorisée entre deux lancements (camera_parameters/).
ACTIVE_SESSION_FILE = "active_session.json"
# Recherche, filtres et tri de la liste des sessions : réglage d'interface,
# rangé à côté des autres (`ui_settings.json`), dans son propre fichier.
LIST_STATE_FILE = "sessions_list.json"
LIST_STATE_SAVE_MS = 300

def _pages():
    """Index de page de `app_controller` (import tardif : pas de cycle)."""
    from src.controllers import app_controller

    return app_controller


# Codes d'une prise (`status`) : ceux de la règle R3 (`session_rules`).
TAKE_TODO_SYNC = session_rules.STATUS_TODO_SYNC
TAKE_READY = session_rules.TAKE_READY
TAKE_MEASURED = session_rules.TAKE_MEASURED
# D15 : la prise ne s'ouvre pas, ses vidéos ne sont pas les bonnes ou pas là.
TAKE_MISSING = session_rules.TAKE_MISSING
TAKE_CHANGED = "changed"
TAKE_CLOUD = "cloud"

# Statut de la prise selon l'état de ses vidéos, du plus grave au moins grave.
TAKE_PROBLEMS = (
    (FILE_CHANGED, TAKE_CHANGED, "Vidéo changée"),
    (FILE_MISSING, TAKE_MISSING, "Vidéo introuvable"),
    (FILE_CLOUD, TAKE_CLOUD, "Pas encore sur ce PC"),
)
TAKE_CHANGED_TEXT = (
    "{label} : « {name} » n'est plus la vidéo de la prise (le fichier a été "
    "remplacé, tronqué ou réencodé). La prise ne s'ouvre pas, rien n'a été "
    "écrit. « Relier… » pour indiquer la vidéo d'origine."
)
TAKE_MISSING_TEXT = (
    "{label} : « {name} » est introuvable, y compris près du dossier de la "
    "session. Rebranchez le disque, ou « Relier… » pour indiquer où elle est."
)
TAKE_CHECKING_TEXT = "Vérification des vidéos de la {label}…"
TAKE_VERIFY_LEFT_TEXT = (
    "{label} de « {session} » non ouverte : la session a changé pendant la "
    "vérification de ses vidéos. Rouvrez-la depuis sa session si besoin."
)
TAKE_RELINKED_TEXT = "« {name} » retrouvée par son contenu : {path}"

CHIP_DONE = session_rules.CHIP_DONE
CHIP_TODO = session_rules.CHIP_TODO
CHIP_ACTIVE = session_rules.CHIP_ACTIVE
# Lot S3 : refus des champs de session (crayon du nom, page Sessions).
SESSION_FIELDS_REQUIRED_TEXT = "Le lieu et la date sont obligatoires."
SESSION_DATE_UNREADABLE_TEXT = "Date illisible (jj/mm/aaaa)"
# Lot S3 : la pastille de la barre du haut, à côté de « Prise 1 / Prise 2 ».
# « Calibration » y doublait l'onglet du même nom.
CHIP_CALIBRATION_LABEL = "Mire"

# Écart de durée au-delà duquel deux vidéos d'une même prise sont signalées.
DURATION_TOLERANCE_S = 2.0
# Et seulement au-delà d'un quart de la plus longue (30/11/2026) : les deux
# caméras sont lancées et arrêtées à la main l'une après l'autre, une minute
# d'écart sur 14 min est la règle sur le terrain (prises du 9 juillet : 60 s
# sur 14 min 30 s, 54 s sur 10 min 38 s) et la synchro la rattrape. Au-delà
# d'un quart, une caméra s'est arrêtée tôt ou la paire est peut-être fausse.
DURATION_NOTE_RATIO = 0.25

# Refus d'un changement de contexte pendant un travail en tâche de fond.
BUSY_ATTACH_TEXT = "Patientez : la vidéo est en cours d'enregistrement"
BUSY_TAKES_TEXT = "Patientez : les prises sont en cours d'enregistrement"
BUSY_CALIBRATION_TEXT = (
    "Calibration en cours : attendez sa fin avant de changer de prise ou de session"
)
BUSY_SYNC_TEXT = (
    "Synchronisation en cours : attendez sa fin avant de changer de prise ou de session"
)
BUSY_SWITCH_TEXT = sc.BUSY_SWITCH_TEXT
BUSY_RELINK_TEXT = "Patientez : recherche des vidéos en cours"

# Étapes d'un rangement de paire demandé depuis Mesure (`_join_loaded`).
PHASE_CHECK = "check"      # à qui est cette paire ? Rien n'est écrit.
PHASE_DRAFT = "draft"      # mesure hors session : la paire va au brouillon.

# Signaux de `DataController` émis quand un poisson vient d'être enregistré :
# le nom public, puis le nom d'origine.
OBSERVATION_SIGNALS = ("observationAdded", "_observationAdded")
# Nouvel essai du brouillon quand un autre travail occupe le contrôleur.
DRAFT_RETRY_MS = 400
DRAFT_RETRY_MAX = 25

# Messages des commandes vidéo de Mesure quand une session est ouverte.
# La mire et ses poissons dans le même fichier (décision de Thomas du
# 30/11/2026) : la paire de la mire peut AUSSI devenir une prise, par un
# geste explicite, jamais en silence (le défaut du 27/10 : charger la mire
# dans Mesure la rattachait comme prise 1).
MIRE_TAKE_ACTION = "Réutiliser la vidéo de la mire comme prise"
# Le même geste quand la place manque (septième juge à froid : jamais
# d'ellipse dans un bouton) ; le libellé entier reste en infobulle.
MIRE_TAKE_ACTION_SHORT = "Réutiliser comme prise"
MIRE_NOT_A_TAKE_TEXT = (
    "Ce sont les vidéos de la mire : rien n'est ajouté sans votre accord. "
    f"Pour mesurer aussi sur elles : Importer, « {MIRE_TAKE_ACTION} »."
)
# Fenêtre d'ajout : la paire complète de la mire est une proposition.
MIRE_TAKE_ROW_TEXT = (
    "Vidéos de la mire : la prise reprend leur synchronisation, "
    "toute la vidéo se mesure"
)
MIRE_HALF_TEXT = (
    "« {name} » est une vidéo de la mire : seule la paire complète de la "
    "mire peut devenir une prise"
)
MIRE_TAKE_NO_VIDEOS_TEXT = "Chargez d'abord les vidéos de la mire de la session"
MIRE_TAKE_EXISTS_TEXT = "La paire de la mire est déjà la {label} de la session"
MIRE_TAKE_WAITS_SYNC_TEXT = (
    "Prise créée sur les vidéos de la mire : elle prendra la synchronisation "
    "de la mire dès qu'elle sera faite"
)
# Rôle d'une paire à l'import (fenêtre Importer, option « Depuis le PC »).
ROLE_TAKE = "take"
ROLE_MIRE = "mire"
ROLE_BOTH = "both"
IMPORT_ROLES = (ROLE_TAKE, ROLE_MIRE, ROLE_BOTH)
NO_TAKE_OPEN_TEXT = (
    "Aucune prise n'est ouverte : choisissez une prise de la session ou "
    "ajoutez les vidéos du site."
)
ADD_FROM_SESSION_TEXT = (
    "Les vidéos du site s'ajoutent à la session : choisissez les fichiers "
    "gauche et droite, les prises sont créées à la validation."
)
NO_DROPPED_VIDEO_TEXT = "Aucune vidéo dans ce dépôt : déposez des fichiers vidéo ou leur dossier."
NO_SESSION_TEXT = (
    "Créez d'abord la session de la sortie : les vidéos s'ajoutent ensuite, "
    "depuis la session."
)
# Un seul verbe pour faire entrer des vidéos (décision du 30/11/2026) : les
# boutons de chaque page disent « Importer… » et ouvrent la fenêtre Importer
# sur la bonne option.
IMPORT_MIRE_LABEL = "Importer la vidéo de la mire"
IMPORT_TAKES_LABEL = "Importer des prises"
IMPORT_STEP_KINDS = ("load_calibration_videos", "add_takes")
MIXED_PAIR_TEXT = (
    "Une de ces vidéos appartient déjà à une prise : rien n'a été changé. "
    f"Pour ajouter des vidéos, passez par « {IMPORT_TAKES_LABEL} »."
)

# Bilan de la session : délai de regroupement des recalculs, et signaux du
# contrôleur de données qui disent qu'un poisson ou un événement a changé.
REPORT_DEBOUNCE_MS = 250
REPORT_DATA_SIGNALS = (
    "_observationAdded", "registryChanged", "behaviorFlagChanged",
    "selectedEventsChanged", "sessionRegistryStatsChanged", "grazingOverlayChanged",
)
# « Ouvrir dans la vidéo » : Mesure charge la prise, puis le registre ; le
# poisson est sélectionné dès qu'il y figure (essais espacés).
FISH_FOCUS_RETRY_MS = 120
FISH_FOCUS_REGISTRY_TRIES = 15
FISH_FOCUS_MAX_TRIES = 60

# Fenêtre d'ajout : ce qu'elle charge (`videoPickerRequested`).
PICKER_TAKES = "takes"
PICKER_MIRE = "mire"
# Fenêtre Importer : l'accueil (les trois façons d'importer) et l'option
# « Réutiliser la vidéo de la mire comme prise » (`importRequested`).
PICKER_HOME = "home"
PICKER_MIRE_TAKE = "mireTake"
PICKER_OPEN = "open"
# « Depuis le PC », la mire attendue (``pcMire``).
PICKER_PC_MIRE = "pcMire"
# Fin de la lecture « la mire se voit-elle ? », vérifiée depuis l'interface.
BOARD_POLL_MS = 100
IMPORT_MODES = (PICKER_HOME, PICKER_TAKES, PICKER_MIRE, PICKER_MIRE_TAKE, PICKER_OPEN, PICKER_PC_MIRE,
                PICKER_NEW_CALIBRATION)
UNREADABLE_LABEL = "Vidéo illisible"
PROBE_PENDING_TEXT = "Lecture de la vidéo…"
FREE_PAIR_TEXT = (
    "Ces deux vidéos ne sont dans aucune prise : vérifiez-les dans la fenêtre "
    "d'ajout, la prise sera créée à la validation."
)
# Aperçu d'une vidéo avant l'ajout : image du début, assez grande pour être
# agrandie au survol. Cache jetable, hors des données de l'utilisateur.
PREVIEW_WIDTH = 480
PREVIEW_HEIGHT = 270
PREVIEW_DIRNAME = "aquameasure-apercus"


def preview_dir() -> Path:
    """Dossier des aperçus de la fenêtre d'ajout (cache du système)."""
    return Path(tempfile.gettempdir()) / PREVIEW_DIRNAME


def preview_path(video: str) -> Path | None:
    """Fichier d'aperçu d'une vidéo, propre à son contenu (taille et date)."""
    try:
        st = Path(video).stat()
    except OSError:
        return None
    key = hashlib.sha1(f"{video}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")).hexdigest()
    return preview_dir() / f"{key}.jpg"


def format_fps(fps: float) -> str:
    """« 30 img/s », « 59,94 img/s »."""
    if fps is None or fps <= 0:
        return ""
    text = f"{fps:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{text} img/s"


# Bandeau « vidéos introuvables » de la page Sessions.
MISSING_HINT = "le disque a peut-être changé de lettre."
RELINK_ACTION_LABEL = "Indiquer le dossier des vidéos"
STEP_RELINK = "relink"

# Appariement des vidéos à l'ajout : ce que dit la fenêtre.
PAIRING_NOTES = {
    (take_pairing.METHOD_TIME, take_pairing.SOURCE_CONTAINER):
        "Paires formées d'après l'heure de début enregistrée dans les vidéos.",
    (take_pairing.METHOD_TIME, take_pairing.SOURCE_FILE):
        "Paires formées d'après la date des fichiers (heure de début estimée).",
    (take_pairing.METHOD_RANK, take_pairing.REASON_AMBIGUOUS):
        "Les heures de début ne permettent pas de dire quelle vidéo manque : "
        "paires formées dans l'ordre des noms.",
    (take_pairing.METHOD_RANK, take_pairing.REASON_NO_MATCH):
        "Les heures de début des deux caméras ne se recoupent pas : "
        "paires formées dans l'ordre des noms.",
    (take_pairing.METHOD_RANK, take_pairing.REASON_UNREADABLE):
        "Heures de début illisibles : paires formées dans l'ordre des noms.",
    (take_pairing.METHOD_RANK, take_pairing.REASON_OVERLAP):
        "Heures de début incohérentes (fichiers recopiés ?) : "
        "paires formées dans l'ordre des noms.",
}
PAIRING_MANUAL_NOTE = "Paires décalées à la main, dans l'ordre des noms."
PAIRING_UNEVEN_NOTE = (
    "Une caméra a plus de vidéos que l'autre : vérifiez chaque paire avant d'ajouter."
)
PAIRING_UNEVEN_WARNING = "À vérifier : paire formée par l'ordre des noms, une vidéo manque d'un côté"
# Plusieurs formats d'image dans un même ajout (N4, 29/11) : chaque format
# s'apparie à part ; la fenêtre dit les formats et, par format, comment.
PAIRING_FORMAT_NOTE = "Paires formées format par format ({formats}) : {how}."
PAIRING_FORMAT_HOW = {
    (take_pairing.METHOD_TIME, take_pairing.SOURCE_CONTAINER): "heure de début des vidéos",
    (take_pairing.METHOD_TIME, take_pairing.SOURCE_FILE): "date des fichiers",
    take_pairing.METHOD_RANK: "ordre des noms",
}
PAIRING_ALONE_FORMAT_TEXT = "Aucune vidéo {side} au format {fmt} : restera de côté"


# Repères après « Mettre dans une nouvelle session » (septième juge à froid) :
# la session d'origine dit où sont parties ses prises, la nouvelle d'où elle
# vient ; chaque nom ouvre l'autre session.
MOVED_OUT_TEXT = "{count} prise{plural} déplacée{plural} vers « {name} »"
MOVED_IN_TEXT = "Venue de « {name} »"
# F12 (07/12/2026) : le numéro d'une prise est sa position figée à l'ajout
# (`sessions.take_number`, celui des exports) ; un déplacement ou un retrait
# laisse un trou visible et ne renumérote plus les suivantes.


def format_size(key) -> str:
    """« 1920 × 1080 » pour une clé `take_pairing.format_key` (taille seule)."""
    return f"{key[0]}{calib_resolution.SIZE_SEP}{key[1]}"


def format_label(key) -> str:
    """« 1920 × 1440, 30 img/s » pour une clé `take_pairing.format_key`."""
    width, height, fps = key
    rate = f" à {format_fps(fps)}" if fps else ""
    return f"{width}{calib_resolution.SIZE_SEP}{height}{rate}"


def pairing_format_note(groups: list[dict]) -> str:
    """Note de la fenêtre d'ajout quand les vidéos ont été rangées par format."""
    formats = ", ".join(format_label(g["format"]) for g in groups)
    hows = []
    for g in groups:
        if g.get("single"):
            hows.append(f"{format_label(g['format'])}, une vidéo de chaque côté")
            continue
        how = PAIRING_FORMAT_HOW.get(
            g["method"] if g["method"] == take_pairing.METHOD_RANK else (g["method"], g["source"]),
            "ordre des noms")
        hows.append(f"{format_label(g['format'])} par {how}")
    note = PAIRING_FORMAT_NOTE.format(formats=formats, how=" ; ".join(hows))
    if any(g["uneven"] for g in groups):
        note = f"{note} {PAIRING_UNEVEN_NOTE}"
    return note
# Échec d'un changement de prise, de calibration ou de session (fichiers).
SWITCH_FAILED_TEXT = "Impossible d'ouvrir la prise ou la calibration demandée"

# Bascule par une pastille : l'état « chargement » (pastille active + indicateur)
# reste au moins ce temps à l'écran avant que les écrans ne relisent l'établi,
# pour qu'il soit peint (deux images à 60 Hz) avant le travail du fil de
# l'interface.
LOADING_FIRST_PAINT_MS = 40
# Avec une fenêtre à l'écran, on attend ses images plutôt qu'un délai : la
# première peut être partie avant le changement d'état, la deuxième le montre
# à coup sûr. Fenêtre qui ne présente rien (réduite, masquée) : ce délai-ci.
LOADING_PAINT_FRAMES = 2
LOADING_PAINT_TIMEOUT_MS = 400


def _exposed_quick_window():
    """La fenêtre de l'application à l'écran (elle présente des images), ou None."""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickWindow

    return next((w for w in QGuiApplication.topLevelWindows()
                 if isinstance(w, QQuickWindow) and w.isExposed()), None)

# Fermeture du contrôleur : attente maximale des fils qui lisent des vidéos
# (sondes, aperçus, vignettes, preuves d'empreinte), par famille de fils.
SHUTDOWN_WAIT_S = 10.0

# Libellé d'un établi d'avant les sessions dans « Reprendre la calibration ».
LEGACY_CALIBRATION_LABEL = "Calibration d'avant la mise à jour"
LEGACY_STAMP_FORMAT = "%Y%m%d-%H%M%S"

# Nombre d'images annoncé par l'en-tête (CAP_PROP_FRAME_COUNT) : souvent
# approximatif. On relit la fin de la vidéo à partir de cette marge avant le
# nombre annoncé pour obtenir le nombre exact.
FRAME_COUNT_TAIL_MARGIN = 64

_PROBE_CACHE: dict[tuple, object] = {}
_FRAME_COUNT_CACHE: dict[tuple, int] = {}


def _probe(path: str):
    """Sonde vidéo mémorisée (chemin, taille, date) : relire un en-tête de
    plusieurs Go à chaque rafraîchissement de la liste serait trop lent."""
    try:
        st = Path(path).stat()
        key = (str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return None
    cached = _PROBE_CACHE.get(key)
    if cached is None:
        cached = probe_video(path)
        _PROBE_CACHE[key] = cached
    return cached if getattr(cached, "valid", False) else None


def _cached_probe(path: str):
    """(connue, sonde) sans rien lire : la sonde mémorisée de cette version du fichier."""
    try:
        st = Path(path).stat()
        key = (str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return True, None
    if key not in _PROBE_CACHE:
        return False, None
    cached = _PROBE_CACHE[key]
    return True, (cached if getattr(cached, "valid", False) else None)


def _duration_s(path: str) -> float:
    meta = _probe(path) if path else None
    if meta is None or meta.fps <= 0:
        return -1.0
    return float(meta.frame_count) / float(meta.fps)


def _count_from(path: str, start: int) -> int:
    """Images lisibles à partir de `start` (-1 si la position est refusée)."""
    import cv2

    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return -1
    try:
        if start > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start)
            if int(round(cap.get(cv2.CAP_PROP_POS_FRAMES))) != start:
                return -1
        count = 0
        while cap.grab():
            count += 1
        return count
    finally:
        cap.release()


def exact_frame_count(path: str, announced: int) -> int:
    """Nombre exact d'images de la vidéo (-1 si illisible), mémorisé.

    `announced` (CAP_PROP_FRAME_COUNT) n'est qu'une estimation tirée de la
    durée et du débit : on relit la fin de la vidéo depuis
    `announced - FRAME_COUNT_TAIL_MARGIN` ; si la vidéo est plus courte
    que cela (ou si la position est refusée), on compte depuis le début.
    """
    try:
        st = Path(path).stat()
        key = (str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return -1
    cached = _FRAME_COUNT_CACHE.get(key)
    if cached is not None:
        return cached
    total = -1
    start = max(0, int(announced) - FRAME_COUNT_TAIL_MARGIN)
    if start > 0:
        tail = _count_from(path, start)
        if tail > 0:
            total = start + tail
    if total < 0:
        total = _count_from(path, 0)
    _FRAME_COUNT_CACHE[key] = total
    return total


def format_duration(seconds: float) -> str:
    """« 13 min 30 s », « 45 s », « 1 h 02 min » ; vide si inconnue."""
    if seconds is None or seconds < 0:
        return ""
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    if minutes:
        return f"{minutes} min {secs:02d} s" if secs else f"{minutes} min"
    return f"{secs} s"


@functools.lru_cache(maxsize=4096)
def _resolved(path: str) -> str:
    """Chemin absolu résolu, gardé : les liaisons de la page Sessions
    comparent les mêmes chemins des dizaines de fois par retour sur l'onglet
    (`_is_mire_pair`, profil du 07/12/2026 : 40 ms de `Path.resolve` à chaque
    visite)."""
    try:
        return str(Path(path).resolve())
    except OSError:
        return path


def format_offset(delta: int) -> str:
    """Décalage de synchro : « 0 image », « +1 image », « -14 images ».

    La convention unique (`wording.offset_text`) ; le sens s'ajoute avec
    `wording.offset_label` là où la phrase le porte."""
    from src.util.wording import offset_text

    return offset_text(delta)


def format_offset_label(delta: int) -> str:
    """Décalage de synchro avec son sens, comme la page Synchronisation :
    « -35 images (la gauche est en retard de 35 images) »."""
    from src.util.wording import offset_label

    return offset_label(delta)


def format_rmse(rmse: float) -> str:
    if rmse is None or rmse < 0:
        return ""
    # « Erreur de calibration », pas « RMSE » : le mot de l'utilisateur.
    return f"erreur de calibration {decimal(rmse, RMSE_DIGITS)} px"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n > 1 else ''}"


def _learn_reason_code(reason: str) -> bool:
    """Cause rendue par l'apprentissage (code) ; sinon le texte d'une erreur."""
    return bool(re.fullmatch(r"[a-z_]+", str(reason or "")))


def _learn_failures_text(failures: dict) -> str:
    """« 1 poisson sans image exploitable, 2 poissons dont la vidéo est introuvable »."""
    by_why: Counter = Counter()
    for reason, count in failures.items():
        if _learn_reason_code(reason):
            why = LEARN_REASONS.get(reason, LEARN_REASON_NO_IMAGE)
        else:
            why = LEARN_REASON_ERROR
        by_why[why] += int(count)
    return ", ".join(
        LEARN_FAILED_TEXT.format(fish=_plural(n, "poisson"), why=why.format(s="s" if n > 1 else ""))
        for why, n in sorted(by_why.items(), key=lambda item: (-item[1], item[0]))
    )


def _natural_key(path: str) -> list:
    name = Path(path).name
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", name)]


def _local_path(value) -> str:
    text = str(value or "").strip()
    if text.startswith("file:"):
        return QUrl(text).toLocalFile()
    return text


class SessionController(QObject):
    sessionsChanged = Signal()
    statusTextChanged = Signal()
    selectedChanged = Signal()
    moveTargetsChanged = Signal()
    activeSessionChanged = Signal()
    formChanged = Signal()
    busyChanged = Signal()
    contextChanged = Signal()
    overviewChanged = Signal()
    addTakesRequested = Signal()
    takesAdded = Signal(int, str)
    # Avancement de l'import en cours (ligne d'attente de la fenêtre d'import).
    importProgressChanged = Signal()
    _importProgress = Signal(str, float, float)
    _pairAttached = Signal(dict)
    _pairFailed = Signal(str)
    _takesDone = Signal(dict)
    _thumbnailReady = Signal(str)
    _switchFilesDone = Signal(dict)
    # Vidéos à relier : `relinkBusy`, `relinkProgress`, `relinkProgressText`.
    relinkChanged = Signal()
    _relinkProgressed = Signal(int, int, str)
    _relinkDone = Signal(dict)
    # La session ouverte est-elle encore dans la liste filtrée ?
    selectedHiddenChanged = Signal()
    # Vérification des vidéos d'une prise (début ou fin) : `checkingPairId`.
    checkingChanged = Signal()
    # Bilan de la session (lot I) : calculé hors du fil de l'interface.
    reportChanged = Signal()
    _reportReady = Signal(dict)
    # D18 : bilan de plusieurs sessions ; D20 : apprentissage d'une session.
    multiReportChanged = Signal()
    _multiReportReady = Signal(dict)
    learningChanged = Signal()
    _learnProgressed = Signal(int, int)
    _learnFinished = Signal(dict)
    # Message du bas devenu faux (calibration en échec puis réussie) : le
    # canal des messages le retire (`NoticeHost`).
    noticeWithdrawn = Signal(str)
    # Un import a été demandé sans session ouverte : la page Sessions ouvre
    # « Nouvelle session ».
    newSessionRequested = Signal()
    # Ouvrir la fenêtre d'ajout : mode (« takes » ou « mire »), puis une
    # vidéo gauche et une droite déjà choisies (vides sinon).
    videoPickerRequested = Signal(str, str, str)
    # Ouvrir la fenêtre Importer à une option (`IMPORT_MODES`), depuis un
    # volet ou une page : la barre de session (ou la page Sessions) l'ouvre.
    importRequested = Signal(str)
    # Vidéos déposées sur la fenêtre : la fenêtre Importer préremplie
    # (caméra gauche, caméra droite).
    importFilesRequested = Signal("QVariantList", "QVariantList")
    # Fenêtre Importer : la mire se voit-elle dans ces vidéos ? (`boardHints`)
    boardHintsChanged = Signal()
    # Aperçu d'une vidéo prêt (chemin, adresse de l'image, lisible ?). Émis
    # depuis le fil de travail : Qt le remet sur le fil de l'interface.
    previewReady = Signal(str, str, bool)
    # D15 : vidéos d'une prise vérifiées hors du fil de l'interface (résultat
    # de `fa.verify_take_media`), et preuve par l'empreinte complète finie.
    _takeVerified = Signal(dict)
    # Sondes des vidéos de la fenêtre d'ajout terminées (hors du fil de
    # l'interface) : la fenêtre refait sa proposition.
    probesReady = Signal()
    _proofDone = Signal(dict)

    def __init__(
        self,
        measure: MeasureController,
        data: DataController | None = None,
        app: QObject | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._measure = measure
        self._data = data
        self._app = app
        self._logs = LogModel(self)
        self._sessions = SessionRowsModel(self)
        # Liste montrée par la page : recherche, filtres et tri, repris de la
        # dernière fois (voir `session_rows_model.py`).
        self._list = SessionFilterModel(self._sessions, self)
        self._list.restore(self._read_list_state())
        # Attente de l'affichage de l'état « chargement » (`_after_loading_painted`).
        self._paint_gen = 0
        self._paint_work = None
        self._paint_frames = 0
        self._paint_window = None
        self._list_save = QTimer(self)
        self._list_save.setSingleShot(True)
        self._list_save.setInterval(LIST_STATE_SAVE_MS)
        self._list_save.timeout.connect(self._write_list_state)
        # Dernier état écrit : un simple rechargement de la liste n'écrit rien.
        self._list_saved = self._list.state()
        self._list.changed.connect(self._on_list_changed)
        self._list.changed.connect(self.selectedHiddenChanged)
        self.selectedChanged.connect(self.selectedHiddenChanged)
        from PySide6.QtCore import QCoreApplication

        running = QCoreApplication.instance()
        if running is not None:
            # Un réglage changé juste avant de quitter est écrit quand même, et
            # les lectures de vidéos en cours rendent leurs fichiers.
            running.aboutToQuit.connect(self.shutdown)
        self._status = ""
        self._busy = False
        # Ce que `busy` protège, dit à l'utilisateur qui veut changer de contexte.
        self._busy_text = ""
        # Session du contexte qui a lancé la calibration (ou l'import) en
        # cours : c'est elle qui la reçoit, quelle que soit la sélection.
        self._calibration_owner = ""
        # Message à ajouter au prochain statut (sauvegarde de l'ancien établi).
        self._pending_notice = ""
        self._selected_row = -1
        self._selected: dict = {}
        self._form_name = ""
        self._form_site = ""
        self._form_date = datetime.now().strftime("%Y-%m-%d")
        self._form_notes = ""
        self._db_ok = self._check_db()
        self._auto_attach_scheduled = False
        # > 0 pendant un chargement de paire décidé par l'application (entrée
        # dans Mesure, bascule de contexte) : ce n'est pas un geste de
        # l'utilisateur, rien n'est rattaché ni rebasculé (F5).
        self._quiet_loads = 0
        # Bascule demandée par une pastille (voir `requestContext`) : le
        # contexte dont l'établi est en train d'être copié, le dernier demandé
        # pendant ce temps (il gagne), et ce que montrent pastille et titre.
        self._switching = False
        self._switch_target: dict | None = None
        self._queued_target: dict | None = None
        # La copie de l'établi tourne sur un fil à part : son jeton dit à
        # quelle bascule appartient un résultat (un résultat d'une bascule
        # abandonnée, fermeture comprise, est ignoré).
        self._switch_thread: threading.Thread | None = None
        self._switch_token = 0
        # Vidéos dont la fenêtre Importer a demandé si la mire s'y voit.
        self._board_paths: set[str] = set()
        self._board_thread = None
        self._shown_target: dict | None = None
        self._switch_started = 0.0
        self._overview: dict | None = None
        # Dernier état lu hors bascule (prises, calibration) : affiché tant que
        # l'établi est en cours de copie.
        self._stable_overview: dict | None = None
        # Le cache est vidé AVANT d'émettre (`_overview_dirty`) : les liaisons
        # QML sont prévenues avant tout slot branché sur le signal, et
        # relisaient donc l'état précédent (barre en retard d'une bascule).
        # Ce branchement reste en garde pour un émetteur extérieur.
        self.overviewChanged.connect(self._drop_overview)
        self.selectedChanged.connect(self._overview_dirty)
        self.contextChanged.connect(self._overview_dirty)
        self._pairAttached.connect(self._finish_pair_attached)
        self._pairFailed.connect(self._finish_pair_failed)
        self._takesDone.connect(self._finish_takes)
        self._import_progress = {"text": "", "count": "", "value": -1.0}
        self._importProgress.connect(self._on_import_progress)
        self._switchFilesDone.connect(self._on_switch_files_done)
        # Vignettes des prises : lues sur un fil à part, annoncées ici par un
        # signal (donc sur le fil de l'interface), regroupées en un seul
        # `overviewChanged` quand plusieurs arrivent à la suite.
        self._thumbs = take_thumbnails.ThumbnailWorker(on_ready=self._thumbnailReady.emit)
        self._missing_thumbs: list[tuple[str, Path]] = []
        self._thumbs_refresh = QTimer(self)
        self._thumbs_refresh.setSingleShot(True)
        self._thumbs_refresh.setInterval(120)
        self._thumbs_refresh.timeout.connect(self._overview_dirty)
        self._thumbnailReady.connect(self._on_thumbnail_ready)
        # « Cette paire appartient-elle a la session active ? » depend
        # autant de la session choisie que de la paire chargee.
        self._measure.leftVideoChanged.connect(self.activeSessionChanged)
        self._measure.rightVideoChanged.connect(self.activeSessionChanged)
        self._measure.leftVideoChanged.connect(self._on_measure_video_closed)
        self._measure.leftVideoChanged.connect(self._schedule_auto_attach)
        self._measure.rightVideoChanged.connect(self._schedule_auto_attach)
        # Menu Fichier et volet de Mesure : avec une session, plus aucune de
        # ces commandes ne charge une paire qui deviendrait une prise (lot F).
        hook = getattr(self._measure, "set_video_command_hook", None)
        if callable(hook):
            hook(self._on_measure_video_command)
        # Choix d'une vidéo dans Mesure : même dossier de départ qu'ailleurs (E1).
        hook = getattr(self._measure, "set_video_folder_hooks", None)
        if callable(hook):
            hook(self.videoStartFolder, self.rememberVideoFolder)
        # Vidéos à relier (lot C).
        self._relink_busy = False
        self._last_video_folder = ""
        self._relink_done = 0
        self._relink_total = 0
        self._relink_text = ""
        self._relinkProgressed.connect(self._on_relink_progress)
        self._relinkDone.connect(self._finish_relink)
        # Mesure hors session : nombre d'essais du brouillon en attente.
        self._draft_retries = 0
        # Aperçus de la fenêtre d'ajout : file traitée sur un fil à part.
        self._preview_queue: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self._preview_known: set[str] = set()
        self._preview_lock = threading.Lock()
        self._preview_running = False
        self._preview_idle = threading.Event()
        self._preview_idle.set()
        # Vidéos dont l'image n'a pas pu être décodée (codec non lu).
        self._undecodable: set[str] = set()
        # Sondes de la fenêtre d'ajout (en-tête et heure de début), faites sur
        # un fil à part : (chemin, taille, date) -> heure lue dans le conteneur.
        self._clip_starts: dict[tuple, object] = {}
        self._probe_lock = threading.Lock()
        self._probe_todo: list[str] = []
        self._probe_running = False
        self._probe_idle = threading.Event()
        self._probe_idle.set()
        # L'aperçu des prises attend une sonde : il se refait à son arrivée.
        self._overview_probes_pending = False
        self.probesReady.connect(self._on_probes_ready)
        # D15 : verdicts des vidéos relues (empreinte rapide), par média :
        # (taille, date, état). Une vidéo de même taille mais d'autre contenu
        # reste « changée » tant que le fichier ne bouge pas, sans rien écrire
        # en base.
        self._verdicts: dict[str, tuple] = {}
        # Ouverture de prise en attente de la vérification (une à la fois).
        self._verify_pending: dict | None = None
        self._takeVerified.connect(self._finish_take_verify)
        # Preuve par l'empreinte complète, en tâche de fond (un fil à la fois).
        self._proof_queue: list[str] = []
        self._proof_thread: threading.Thread | None = None
        self._proofDone.connect(self._finish_proof)
        notice = getattr(self._measure, "videoNotice", None)
        if notice is not None and hasattr(notice, "connect"):
            notice.connect(self._notify)
        # Bascule interrompue (WinError 5, arrêt brutal) : les dossiers restés
        # en `.old` / `.tmp` sont repris avant tout (X3).
        try:
            for folder in sc.recover_orphans():
                if "copie interrompue" in folder:
                    # Rien n'est remis en place à partir d'une copie coupée :
                    # elle est gardée à part, et on le dit.
                    text = f"Copie de prise interrompue, gardée à part sans être utilisée : {folder}"
                    self._logs.append(f"[!] {text}")
                    QTimer.singleShot(0, self, lambda t=text: self._notify(NOTICE_WARNING, t))
                    continue
                self._logs.append(f"Dossier de prise repris après une bascule interrompue : {folder}")
        except OSError as exc:
            self._logs.append(f"[!] Reprise des dossiers de prise : {exc}")
        if self._data is not None:
            self._data.sessionFieldsSaved.connect(self.refresh)
            for name in OBSERVATION_SIGNALS:
                added = getattr(self._data, name, None)
                if added is not None and hasattr(added, "connect"):
                    added.connect(self._on_observation_added)
                    break
        self._wire_workbench()
        self._init_report()
        # D17 : la prochaine mire importée crée une calibration de plus.
        self._new_calibration_pending = False
        # Dernier message d'échec de calibration, retiré au prochain succès.
        self._calibration_failure_notice = ""
        self._init_multi_report()
        self._init_learning()

    # ── utilitaires ────────────────────────────────────────────────────

    def _repo(self) -> Path:
        return paths.app_root()

    def _ensure_fv(self) -> None:
        fv = self._repo() / "annotations"
        if fv.is_dir() and str(fv) not in sys.path:
            sys.path.insert(0, str(fv))

    def _check_db(self) -> bool:
        try:
            self._ensure_fv()
            import fish_annotate as fa

            return fa.is_available()
        except ImportError:
            return False
        except Exception:
            return False

    def _set_status(self, msg: str, kind: str = "", details: str = "") -> None:
        """Statut de la page ; avec `kind`, aussi montré à l'écran (`notify`).

        Sans `kind`, le texte reste un simple statut (compteurs, progression) :
        seuls les refus, conflits, échecs et résultats d'un geste sont dits à
        l'utilisateur, par le canal unique de l'application.
        """
        self._status = msg
        self.statusTextChanged.emit()
        if kind:
            self._notify(kind, msg, details)

    def _notify(self, kind: str, text: str, details: str = "") -> None:
        notify = getattr(self._app, "notify", None) if self._app is not None else None
        if callable(notify):
            notify(kind, text, details)

    def _set_busy(self, value: bool, text: str = "") -> None:
        self._busy_text = text if value else ""
        if self._busy != value:
            self._busy = value
            self.busyChanged.emit()

    def _app_child(self, name: str):
        getter = getattr(self._app, name, None) if self._app is not None else None
        try:
            return getter() if callable(getter) else None
        except Exception:  # noqa: BLE001
            return None

    def _sync_ctrl(self):
        return self._app_child("sync")

    def _calib_ctrl(self):
        return self._app_child("calibration")

    def _go_to_page(self, page: int) -> None:
        if self._app is not None:
            self._app.currentPage = int(page)

    def _current_page(self) -> int:
        try:
            return int(self._app.currentPage) if self._app is not None else -1
        except Exception:  # noqa: BLE001
            return -1

    @contextlib.contextmanager
    def quietLoads(self):  # noqa: N802 - nom aligné sur le reste de l'API
        """Chargements de paires décidés par l'application, pas l'utilisateur."""
        self._quiet_loads += 1
        try:
            yield
        finally:
            self._quiet_loads -= 1

    # ── propriétés exposées au QML ─────────────────────────────────────

    @Property(QObject, constant=True)
    def logs(self):
        return self._logs

    @Property(QObject, constant=True)
    def sessions(self):
        return self._sessions

    # ── liste : recherche, filtres, tri ────────────────────────────────

    @Property(QObject, constant=True)
    def sessionList(self):  # noqa: N802 - API QML
        """La liste des sessions telle que la page la montre (`SessionFilterModel`)."""
        return self._list

    @Property(bool, notify=selectedHiddenChanged)
    def selectedHidden(self):  # noqa: N802 - API QML
        """La session ouverte est masquée par la recherche ou un filtre.

        Elle reste la session ouverte : la page le dit, rien ne change de
        session en silence.
        """
        return bool(self.selectedId) and not self._list.shows_source_row(self._selected_row)

    @Property(str, notify=selectedChanged)
    def selectedSite(self):  # noqa: N802 - API QML
        return str(self._selected.get("site") or "")

    @Property(str, notify=selectedChanged)
    def selectedDate(self):  # noqa: N802 - API QML
        return str(self._selected.get("session_date") or "")[:10]

    @Property(str, notify=selectedChanged)
    def selectedNotes(self):  # noqa: N802 - API QML
        return str(self._selected.get("notes") or "")

    def _read_list_state(self) -> dict:
        try:
            data = json.loads(paths.cam_param(LIST_STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _on_list_changed(self) -> None:
        if self._list.state() != self._list_saved:
            self._list_save.start()

    def _write_list_state(self) -> None:
        """Mémorise recherche, filtres et tri pour la prochaine ouverture."""
        self._list_save.stop()
        state = self._list.state()
        path = paths.cam_param(LIST_STATE_FILE)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            self._list_saved = state
        except OSError as exc:
            self._logs.append(f"[!] Réglages de la liste des sessions : {exc}")

    def flushListState(self) -> None:  # noqa: N802
        """Écrit tout de suite un réglage en attente (fermeture, tests)."""
        if self._list_save.isActive():
            self._write_list_state()

    def _list_row(self, row: dict) -> dict:
        """Ligne de la liste, avec ce que seul l'établi sait : est-elle calibrée ?"""
        sid = str(row.get("session_id", ""))
        calibrated = bool(row.get("calibration_sha256")) or any(
            pair.get("calibration_sha256") for pair in row.get("pairs") or []
        )
        if not calibrated and sid:
            try:
                calibrated = sc.has_complete_calibration(sc.calibration_source_dir(sid))
            except OSError:
                calibrated = False
        row["calibrated"] = calibrated
        return row

    @Property(int, notify=sessionsChanged)
    def sessionCount(self):
        return self._sessions.rowCount()

    @Property(str, notify=statusTextChanged)
    def statusText(self):
        return self._status

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(bool, constant=True)
    def dbAvailable(self):
        return self._db_ok

    @Property(int, notify=selectedChanged)
    def selectedRow(self):
        return self._selected_row

    @Property(str, notify=selectedChanged)
    def selectedId(self):
        return str(self._selected.get("session_id", ""))

    @Property(str, notify=selectedChanged)
    def selectedName(self):
        return str(self._selected.get("name", ""))

    @Property(str, notify=selectedChanged)
    def selectedStatus(self):
        return str(self._selected.get("status", ""))

    @Property(str, notify=selectedChanged)
    def selectedLeftPath(self):
        return str(self._selected.get("left_path", ""))

    @Property(str, notify=selectedChanged)
    def selectedRightPath(self):
        return str(self._selected.get("right_path", ""))

    @Property(bool, notify=selectedChanged)
    def selectedLeftAvailable(self):
        return bool(self._selected.get("left_available"))

    @Property(bool, notify=selectedChanged)
    def selectedRightAvailable(self):
        return bool(self._selected.get("right_available"))

    @Property(bool, notify=selectedChanged)
    def selectedHasPair(self):
        return bool(self._selected.get("has_pair"))

    @Property(int, notify=selectedChanged)
    def selectedPairCount(self):
        return int(self._selected.get("pair_count", 0) or 0)

    @Property(int, notify=selectedChanged)
    def selectedObservationCount(self):
        return int(self._selected.get("observation_count", 0) or 0)

    @Property(int, notify=selectedChanged)
    def selectedMeasurementCount(self):
        return int(self._selected.get("measurement_count", 0) or 0)

    @Property(int, notify=selectedChanged)
    def selectedEventCount(self):
        return int(self._selected.get("event_count", 0) or 0)

    @Property(int, notify=selectedChanged)
    def selectedTrackCount(self):
        return int(self._selected.get("track_count", 0) or 0)

    @Property(int, notify=selectedChanged)
    def selectedMaxN(self):
        """Max. vus ensemble de la session (toutes ses prises), ou -1 tant
        qu'aucune image n'a été validée : l'écran dit alors « - ». Seule
        source de ce chiffre dans Données (juge final du 07/12/2026)."""
        value = int(self._selected.get("max_n", 0) or 0)
        known = self._selected.get("max_n_known")
        if known is None:  # ligne d'avant ce champ
            known = value > 0
        return value if known else -1

    @Property(list, notify=selectedChanged)
    def selectedSpeciesSummary(self):
        return list(self._selected.get("species_summary") or [])

    @Property(list, notify=selectedChanged)
    def selectedPairs(self):
        return list(self._selected.get("pairs") or [])

    @Property(int, notify=selectedChanged)
    def selectedFrameOffset(self):
        """Décalage de synchro figé, ou -999999 s'il n'y en a pas encore."""
        value = self._selected.get("frame_offset")
        return int(value) if value is not None else -999999

    @Property(str, notify=selectedChanged)
    def selectedCalibrationText(self):
        """Ancienne ligne « profil · sha » de la calibration tracée en base."""
        profile = str(self._selected.get("calibration_profile", ""))
        sha = str(self._selected.get("calibration_sha256", ""))
        if not profile:
            return ""
        return f"{profile} · {sha[:8]}" if sha else profile

    # ── Session active ───────────────────────────────────────────────
    #
    # La session etait auparavant *deduite* de la video chargee
    # (media -> session). On ne pouvait donc pas choisir une session et
    # s'attendre a ce que l'application suive : cliquer une ligne ne
    # remplissait qu'un panneau de detail, et le volet Mesure continuait
    # d'afficher « Pas encore de session pour cette paire de videos ».

    @Property(bool, notify=activeSessionChanged)
    def hasActiveSession(self):
        return bool(self.selectedId)

    @Property(str, notify=activeSessionChanged)
    def activeSessionName(self):
        return self.selectedName

    @Property(bool, notify=activeSessionChanged)
    def activePairLoaded(self):
        """La paire chargée appartient-elle à l'une des prises de la session ?"""
        if not self.selectedId or not self.selectedHasPair:
            return False
        loaded = self._normalize(self._measure.leftVideo)
        if not loaded:
            return False
        return any(
            loaded == self._normalize(str(pair.get("left_path", "")))
            for pair in (self._selected.get("pairs") or [])
        ) or loaded == self._normalize(self.selectedLeftPath)

    @Property(bool, notify=activeSessionChanged)
    def activeSessionHasPair(self):
        """La session active a-t-elle une paire de videos attachee ?"""
        return bool(self.selectedId) and self.selectedHasPair

    @Property(str, notify=activeSessionChanged)
    def activeSessionHint(self):
        """Ce qu'il reste a faire, en clair. Ne sert qu'a l'affichage :
        l'interface se decide sur activeSessionHasPair / activePairLoaded."""
        if not self.selectedId:
            return ""
        if not self.selectedHasPair:
            return "sans paire de vidéos"
        if not self.activePairLoaded:
            return "autre paire chargée"
        return ""

    @staticmethod
    def _normalize(path: str) -> str:
        if not path:
            return ""
        return _resolved(str(path))

    def _owner_of_loaded_video(self) -> dict | None:
        """Session qui porte déjà la vidéo gauche chargée, ou None."""
        import fish_annotate as fa

        self._ensure_fv()
        if self._data is not None:
            media_id = self._data.mediaId
        else:
            media_id = fa.resolve_media_id(self._measure.leftVideo) or ""
        return fa.find_session_for_media(media_id) if media_id else None

    def _follow_session(self, owner: dict) -> None:
        """Rend active la session qui porte déjà les vidéos chargées."""
        owner_id = str(owner.get("session_id", ""))
        if owner_id and owner_id != self.selectedId:
            self._select_by_id(owner_id)
            self._set_status(
                f"Session « {owner.get('name', '')} » ouverte (vidéos déjà rattachées)",
                NOTICE_INFO,
            )

    # ── Commandes vidéo de Mesure (lot F : un seul chemin d'ajout) ─────

    def _mire_videos(self) -> set[str]:
        """Vidéos de la mire de la session active (chemins comparables)."""
        sid = self.selectedId
        if not sid:
            return set()
        mire = sc.read_videos(sc.source_dir(sc.make_context(sid, sc.KIND_CALIBRATION)))
        return {self._normalize(path).lower() for path in mire if path}

    def _is_mire_video(self, path: str) -> bool:
        return bool(path) and self._normalize(path).lower() in self._mire_videos()

    def _mire_pair_paths(self) -> tuple[str, str]:
        """Vidéos (gauche, droite) de la mire de la session choisie."""
        if not self.selectedId:
            return "", ""
        return sc.read_videos(sc.source_dir(sc.make_context(self.selectedId, sc.KIND_CALIBRATION)))

    def _mire_sync_frames(self) -> tuple[int, int] | None:
        """Synchro de la mire (images du flash gauche, droite), ou None."""
        if not self.selectedId:
            return None
        return sc.read_sync_frames(
            sc.source_dir(sc.make_context(self.selectedId, sc.KIND_CALIBRATION)))

    def _is_mire_pair(self, left: str, right: str) -> bool:
        """Vrai si (left, right) est EXACTEMENT la paire de la mire."""
        mire_l, mire_r = self._mire_pair_paths()
        if not (mire_l and mire_r and left and right):
            return False
        norm = lambda p: self._normalize(p).lower()  # noqa: E731
        return norm(left) == norm(mire_l) and norm(right) == norm(mire_r)

    def _mire_take(self) -> dict | None:
        """La prise faite des vidéos de la mire, si elle existe."""
        for pair in self._pairs():
            if self._is_mire_pair(str(pair.get("left_path") or ""), str(pair.get("right_path") or "")):
                return pair
        return None

    def _mire_take_label(self) -> str:
        """« Prise n » quand la paire de la mire est aussi une prise, sinon ""."""
        existing = self._mire_take()
        return self._take_label(str(existing.get("pair_id", ""))) if existing else ""

    def _seed_mire_take(self, pair_id: str, left: str, right: str) -> bool:
        """La prise faite des vidéos de la mire prend la synchro de la mire.

        Même fichier, même décalage : pas de seconde synchronisation. La
        fenêtre In/Out de la calibration (les poignées) n'est pas reprise :
        toute la vidéo se mesure. Faux tant que la mire n'est pas synchronisée.
        """
        if not pair_id:
            return False
        frames = self._mire_sync_frames()
        # Repérée tout de suite comme prise de la mire, même avant la synchro.
        sc.seed_take_from_mire(self.selectedId, pair_id, left, right, frames)
        if frames is None:
            return False
        import fish_annotate as fa

        self._ensure_fv()
        fa.set_pair_frame_offset(pair_id, sc.timeline_offset_from_sync(*frames),
                                 int(frames[1]) - int(frames[0]))
        return True

    def _active_take(self) -> dict | None:
        """Contexte de la prise active de la session choisie, ou None."""
        ctx = sc.read_active()
        if (
            ctx is None or not self.selectedId
            or ctx.get("session_id") != self.selectedId
            or ctx.get("kind") != sc.KIND_TAKE
        ):
            return None
        return ctx

    def _restore_measure_view(self) -> bool:
        """Mesure revient à la prise affichée avant (écran vide s'il n'y en avait pas).

        Les vidéos viennent de la base, pas de l'établi : un choix en cours
        dans Synchronisation ne s'y mêle pas. Rien n'est rattaché.
        """
        ctx = self._active_take()
        left, right = self._context_videos(ctx) if ctx is not None else ("", "")
        with self.quietLoads():
            if left and right and Path(left).is_file() and Path(right).is_file():
                self._measure.refresh(left, right)
                return True
            self._measure.resetForNewSession()
        return False

    def _on_measure_video_command(self, command: str) -> bool:
        """Menu Fichier et volet de Mesure. True : la commande est traitée ici.

        Avec une session ouverte, aucune de ces commandes ne charge de vidéo
        nouvelle : les vidéos du site s'ajoutent par la fenêtre d'ajout de la
        session, la mire ne devient pas une prise en silence, et « recharger » relit la prise
        active. Sans session, Mesure garde son comportement d'origine (les
        mesures iront dans un brouillon, voir `_on_observation_added`).
        """
        if not self.selectedId:
            if command == VIDEO_RELOAD:
                return False
            # Sans session, aucun import : des vidéos chargées ainsi étaient
            # perdues à la création de la session (tour des pages, 27/11/2026).
            self.requestNewSession()
            return True
        if command in (VIDEO_PICK_LEFT, VIDEO_PICK_RIGHT):
            self._open_picker(PICKER_TAKES)
            self._set_status(ADD_FROM_SESSION_TEXT, NOTICE_INFO)
            return True
        if command not in (VIDEO_FROM_SYNC, VIDEO_RELOAD):
            return False
        ctx = self._active_take()
        if ctx is None:
            # Contexte calibration : l'établi porte les vidéos de la mire.
            with self.quietLoads():
                if self._measure.leftVideo or self._measure.frameCount > 0:
                    self._measure.resetForNewSession()
            self._set_status(
                MIRE_NOT_A_TAKE_TEXT if self._mire_videos() else NO_TAKE_OPEN_TEXT,
                NOTICE_WARNING,
            )
            return True
        label = self._take_label(ctx.get("pair_id", ""))
        if self._restore_measure_view():
            self._set_status(f"{label} rechargée", NOTICE_INFO)
        else:
            self._set_status(
                f"{label} : vidéos introuvables. Reliez-les depuis la page Sessions.",
                NOTICE_WARNING,
            )
        return True

    def _schedule_auto_attach(self):
        """Paire chargée dans Mesure par un geste : la session suit la vidéo
        si elle est déjà rangée ; une paire libre ne devient une prise
        qu'après confirmation. Ignoré pour les chargements décidés par
        l'application (entrée dans Mesure, bascule de contexte : F5)."""
        if self._quiet_loads or self._auto_attach_scheduled:
            return
        self._auto_attach_scheduled = True

        def run():
            self._auto_attach_scheduled = False
            left = self._measure.leftVideo
            right = self._measure.rightVideo
            if not left or self._busy or not self._db_ok:
                return
            if right and Path(left).is_file() and Path(right).is_file():
                self.attachCurrentPair()
                return
            # Demi-paire : rien n'est attaché, la session suit la vidéo gauche.
            try:
                owner = self._owner_of_loaded_video()
            except Exception as exc:
                self._logs.append(f"[!] Sessions : {exc}")
                return
            if owner:
                self._follow_session(owner)

        # Les signaux gauche puis droite sont émis pendant un même chargement :
        # attendre le prochain tour évite d'attacher une demi-paire.
        QTimer.singleShot(0, self, run)

    @Property(str, constant=True)
    def databasePath(self):
        return str(paths.annotations_db_path())

    @Property(str, constant=True)
    def exportsPath(self):
        return str(paths.exports_dir())

    # ── formulaire « Nouvelle session » ────────────────────────────────

    @Property(str, notify=formChanged)
    def formName(self):
        return self._form_name

    @formName.setter
    def formName(self, value: str):
        if self._form_name != value:
            self._form_name = value
            self.formChanged.emit()

    @Property(str, notify=formChanged)
    def formSite(self):
        return self._form_site

    @formSite.setter
    def formSite(self, value: str):
        if self._form_site != value:
            self._form_site = value
            self.formChanged.emit()

    @Property(str, notify=formChanged)
    def formDate(self):
        return self._form_date

    @formDate.setter
    def formDate(self, value: str):
        if self._form_date != value:
            self._form_date = value
            self.formChanged.emit()

    @Property(str, notify=formChanged)
    def formNotes(self):
        return self._form_notes

    @formNotes.setter
    def formNotes(self, value: str):
        if self._form_notes != value:
            self._form_notes = value
            self.formChanged.emit()

    @Property(bool, notify=formChanged)
    def formValid(self):
        """Site et date sont obligatoires - règle produit, dite dans le formulaire."""
        return bool(self._form_site.strip()) and bool(self._form_date.strip())

    @Property(str, notify=formChanged)
    def formHint(self):
        if not self._form_site.strip():
            return "Indiquez le lieu : sans lui, les observations ne sont pas exploitables."
        if not self._form_date.strip():
            return "Indiquez la date de la sortie (AAAA-MM-JJ)."
        return ""

    # ── Bilan de la session (lot I) ──────────────────────────────────

    def _init_report(self) -> None:
        """Bilan : une seule source (`annodb.session_summary`), hors du fil de l'interface.

        Recalculé à la sélection d'une session, à l'ajout ou à la correction
        d'un poisson et à chaque événement posé ou retiré (signaux du contrôleur
        de données), regroupés par un court délai.
        """
        self._report: dict = {}
        self._report_for = ""
        self._report_running = False
        self._report_again = False
        self._report_loading = False
        # Calculé seulement une fois le bilan affiché (onglet Bilan ouvert au
        # moins une fois) : personne ne le lit avant, inutile d'occuper la base.
        self._report_wanted = False
        self._report_timer = QTimer(self)
        self._report_timer.setSingleShot(True)
        self._report_timer.setInterval(REPORT_DEBOUNCE_MS)
        self._report_timer.timeout.connect(self._start_report)
        self._reportReady.connect(self._finish_report)
        self.selectedChanged.connect(self._on_selected_for_report)
        # Ouverture d'un poisson dans la vidéo : essais de mise au point.
        self._fish_focus: dict | None = None
        self._fish_timer = QTimer(self)
        self._fish_timer.setInterval(FISH_FOCUS_RETRY_MS)
        self._fish_timer.timeout.connect(self._try_focus_fish)
        if self._data is not None:
            for name in REPORT_DATA_SIGNALS:
                signal = getattr(self._data, name, None)
                if signal is not None and hasattr(signal, "connect"):
                    signal.connect(self.scheduleReport)

    def _on_selected_for_report(self) -> None:
        if self.selectedId != self._report_for:
            self._report = {}
            self._report_for = self.selectedId
            self.reportChanged.emit()
        if self.selectedId:
            self.scheduleReport()

    @Slot()
    def scheduleReport(self) -> None:  # noqa: N802 - API QML
        """Demande un nouveau calcul du bilan (regroupé, hors du fil de l'interface)."""
        if self._report_wanted and self.selectedId and self._db_ok:
            self._report_timer.start()

    @Slot()
    def refreshReport(self) -> None:  # noqa: N802 - API QML
        """Recalcule le bilan tout de suite (affichage de l'onglet Bilan)."""
        self._report_wanted = True
        if self.selectedId and self._db_ok:
            self._report_timer.stop()
            self._start_report()

    def _start_report(self) -> None:
        session_id = self.selectedId
        if not session_id:
            return
        if self._report_running:
            self._report_again = True
            return
        self._report_running = True
        if not self._report_loading:
            self._report_loading = True
            self.reportChanged.emit()

        def worker():
            try:
                from src.annodb.connection import session_scope
                from src.annodb.fishial_learning import learning_state
                from src.annodb.session_summary import session_summary
                from src.annodb.sessions import label_summary_takes

                with session_scope() as db:
                    data = label_summary_takes(db, session_summary(db, session_id))
                    # D20 : ce que la bibliothèque Fishial a appris de la
                    # session, et ce qu'elle peut encore en apprendre.
                    try:
                        data["learning"] = learning_state(db, session_id)
                    except Exception as exc:  # noqa: BLE001 - le bilan reste lisible
                        data["learning"] = {"images": 0, "species": 0, "text": "", "learnable": 0,
                                            "error": str(exc)}
                result = {"session_id": session_id, "data": data}
            except Exception as exc:  # noqa: BLE001 - rendu à l'interface
                result = {"session_id": session_id, "error": str(exc)}
            try:
                self._reportReady.emit(result)
            except RuntimeError:
                pass  # contrôleur détruit entre-temps

        threading.Thread(target=worker, daemon=True).start()

    def _finish_report(self, result: dict) -> None:
        self._report_running = False
        again, self._report_again = self._report_again, False
        if result.get("error"):
            self._logs.append(f"[!] Bilan de la session : {result['error']}")
        elif result.get("session_id") == self.selectedId:
            data = dict(result.get("data") or {})
            for row in data.get("fish") or []:
                crop = str(row.get("crop_path") or "")
                row["thumbUrl"] = QUrl.fromLocalFile(crop).toString() if crop else ""
            self._report = data
            self._report_for = self.selectedId
        if again and self.selectedId:
            self._start_report()
            return
        self._report_loading = False
        self.reportChanged.emit()

    def waitReport(self, timeout: float = 10.0) -> bool:  # noqa: N802
        """Attend la fin du calcul du bilan (tests et captures)."""
        from PySide6.QtCore import QCoreApplication

        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QCoreApplication.processEvents()
            if not self._report_running and not self._report_timer.isActive():
                return True
            time.sleep(0.005)
        return False

    @Property("QVariantMap", notify=reportChanged)
    def report(self):
        """Bilan de la session choisie (voir `annodb.session_summary`), {} avant le calcul."""
        return dict(self._report) if self._report_for == self.selectedId else {}

    @Property(bool, notify=reportChanged)
    def reportLoading(self):  # noqa: N802 - API QML
        return self._report_loading

    @Slot(str, result=bool)
    def openFish(self, annId: str) -> bool:  # noqa: N802,N803 - API QML
        """« Ouvrir dans la vidéo » : la bonne prise, la bonne image, le poisson choisi.

        Passe par les chemins existants : ouverture vérifiée de la prise
        (`_open_take_checked`, D15), page Mesure, puis la sélection du poisson
        par le registre (`Data.focusObservationById` : image et cadre). False :
        refus dit par un message, ou vérification des vidéos en cours (la
        suite se fait toute seule).
        """
        ann_id = str(annId or "").strip()
        row = next(
            (f for f in (self._report.get("fish") or []) if str(f.get("ann_id")) == ann_id), None,
        )
        if row is None and self._multi_ids:
            # D18 : bilan de plusieurs sessions, le poisson ouvre sa session.
            row = next((f for f in (self._multi_report.get("fish") or [])
                        if str(f.get("ann_id")) == ann_id), None)
            if row is not None:
                if not self.openSessionReport(str(row.get("session_id") or "")):
                    return False
                row = dict(row, take_label=row.get("pair_label", ""))
        if row is None or not self.selectedId:
            self._set_status("Poisson introuvable dans cette session", NOTICE_WARNING)
            return False
        return self._open_fish_row(ann_id, row)

    def _open_fish_row(self, ann_id: str, row: dict) -> bool:
        pair_id = str(row.get("pair_id") or "")
        if self._pair_index(pair_id) < 0:
            self._set_status("La prise de ce poisson n'est plus dans la session", NOTICE_WARNING)
            return False
        target = sc.make_context(self.selectedId, sc.KIND_TAKE, pair_id)

        def go() -> bool:
            def focus_later() -> None:
                self._fish_focus = {"ann_id": ann_id, "frame": row.get("frame_abs"), "tries": 0,
                                    "label": f"{row.get('take_label', '')} · {row.get('time_text', '')}"}
                # Le poisson est posé au tour suivant de la boucle : la page
                # Mesure s'affiche d'abord, jamais un seul bloc de plus de 200 ms
                # (profil du 07/12/2026).
                self._fish_timer.start()
                QTimer.singleShot(0, self._try_focus_fish)

            return self._show_take(target, _pages().PAGE_MEASURE, focus_later)

        if sc.same_context(sc.read_active(), target):
            return go()
        return self._open_take_checked(pair_id, go)

    def _try_focus_fish(self) -> None:
        """Pose la vidéo sur l'image du poisson et le sélectionne (quand Mesure est prête)."""
        pending = self._fish_focus
        if pending is None:
            self._fish_timer.stop()
            return
        if self._switching or bool(getattr(self._measure, "opening", False)):
            # Sa prise arrive encore (établi en copie, vidéos en ouverture) :
            # on attend sans compter d'essai, l'ancienne prise n'a pas ce poisson.
            return
        pending["tries"] += 1
        done = False
        if self._data is not None and int(getattr(self._measure, "frameCount", 0) or 0) > 0:
            # L'image visée est décodée hors du fil de l'interface ; la
            # minuterie revient quand elle est prête (jamais au-delà des essais).
            ready = getattr(self._data, "observation_frame_ready", None)
            if (callable(ready) and not pending.get("frame_ready")
                    and pending["tries"] < FISH_FOCUS_MAX_TRIES - 1):
                try:
                    if not ready(pending["ann_id"]):
                        return
                except Exception:  # noqa: BLE001 - on ouvre sans attendre
                    pass
                pending["frame_ready"] = True
            try:
                done = bool(self._data.focusObservationById(pending["ann_id"]))
                if not done and pending["tries"] >= FISH_FOCUS_REGISTRY_TRIES:
                    import fish_annotate as fa

                    rows = fa.list_observations(ann_id=pending["ann_id"], limit=1)
                    if rows:
                        self._data.focus_observation_row(rows[0])
                        done = True
            except Exception as exc:  # noqa: BLE001 - Mesure garde la prise ouverte
                self._logs.append(f"[!] Ouverture du poisson : {exc}")
                done = True
        if done or pending["tries"] >= FISH_FOCUS_MAX_TRIES:
            if not done:
                self._set_status(
                    f"Prise ouverte ; le poisson est à l'image {pending['frame']} ({pending['label']})",
                    NOTICE_INFO,
                )
            self._fish_focus = None
            self._fish_timer.stop()

    def waitFishFocus(self, timeout: float = 10.0) -> bool:  # noqa: N802
        """Attend la fin de « Ouvrir dans la vidéo » (tests et captures)."""
        from PySide6.QtCore import QCoreApplication

        end = time.perf_counter() + timeout
        while (self._fish_focus is not None or self._verify_pending is not None) and time.perf_counter() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        return self._fish_focus is None

    # ── D18 : bilan de plusieurs sessions ─────────────────────────────

    def _init_multi_report(self) -> None:
        """Le même bilan, additionné (`session_summary.multi_session_summary`),
        calculé hors du fil de l'interface. Il ne change pas la session
        choisie : l'établi reste où il est tant qu'on ne choisit pas une
        ligne (« Ouvrir la session »)."""
        self._multi_ids: list[str] = []
        self._multi_report: dict = {}
        self._multi_loading = False
        self._multiReportReady.connect(self._finish_multi_report)

    @Slot("QVariantList", result=bool)
    def openMultiReport(self, ids) -> bool:  # noqa: N802 - API QML
        """« Bilan de ces sessions » : les sessions cochées (ou du filtre)."""
        wanted = [str(i) for i in dict.fromkeys(ids or []) if str(i or "")]
        if len(wanted) < MULTI_REPORT_MIN:
            self._set_status(MULTI_REPORT_TOO_FEW_TEXT, NOTICE_WARNING)
            return False
        if not self._db_ok:
            self._set_status("Base d'annotations indisponible", NOTICE_ERROR)
            return False
        self._multi_ids = wanted
        self._multi_report = {}
        self._multi_loading = True
        self.multiReportChanged.emit()

        def worker():
            try:
                from src.annodb.connection import session_scope
                from src.annodb.session_summary import multi_session_summary
                from src.annodb.sessions import label_summary_takes

                with session_scope() as db:
                    data = label_summary_takes(db, multi_session_summary(db, wanted))
                result = {"ids": wanted, "data": data}
            except Exception as exc:  # noqa: BLE001 - rendu à l'interface
                result = {"ids": wanted, "error": str(exc)}
            try:
                self._multiReportReady.emit(result)
            except RuntimeError:
                pass

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _finish_multi_report(self, result: dict) -> None:
        if result.get("ids") != self._multi_ids:
            return
        self._multi_loading = False
        if result.get("error"):
            self._logs.append(f"[!] Bilan de plusieurs sessions : {result['error']}")
            self._set_status(f"Bilan impossible : {result['error']}", NOTICE_ERROR)
        else:
            data = dict(result.get("data") or {})
            for row in data.get("fish") or []:
                crop = str(row.get("crop_path") or "")
                row["thumbUrl"] = QUrl.fromLocalFile(crop).toString() if crop else ""
            self._multi_report = data
        self.multiReportChanged.emit()

    @Slot()
    def closeMultiReport(self) -> None:  # noqa: N802 - API QML
        if self._multi_ids:
            self._multi_ids = []
            self._multi_report = {}
            self._multi_loading = False
            self.multiReportChanged.emit()

    @Slot(str, result=bool)
    def openSessionReport(self, sessionId: str) -> bool:  # noqa: N802,N803 - API QML
        """Une ligne du bilan de plusieurs sessions : sa session, sur son bilan."""
        if not sessionId:
            return False
        self.closeMultiReport()
        if sessionId != self.selectedId and not self._select_by_id(sessionId):
            self._set_status("Session introuvable", NOTICE_WARNING)
            return False
        if self.selectedId != sessionId:
            return False
        self.refreshReport()
        return True

    def waitMultiReport(self, timeout: float = 10.0) -> bool:  # noqa: N802
        from PySide6.QtCore import QCoreApplication

        end = time.perf_counter() + timeout
        while self._multi_loading and time.perf_counter() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        return not self._multi_loading

    @Property("QVariantMap", notify=multiReportChanged)
    def multiReport(self):  # noqa: N802 - API QML
        return dict(self._multi_report)

    @Property(bool, notify=multiReportChanged)
    def multiReportActive(self):  # noqa: N802 - API QML
        return bool(self._multi_ids)

    @Property(bool, notify=multiReportChanged)
    def multiReportLoading(self):  # noqa: N802 - API QML
        return self._multi_loading

    @Property("QVariantList", notify=multiReportChanged)
    def multiReportIds(self):  # noqa: N802 - API QML
        return list(self._multi_ids)

    # ── D20 : Fishial apprend d'une session ───────────────────────────

    def _init_learning(self) -> None:
        """« Apprendre de cette session » et « Annuler », depuis le bilan.

        Une seule règle d'éligibilité : `fishial_gallery.learn_from_observation`
        (espèce relue par la personne, au rang espèce), appelée poisson par
        poisson hors du fil de l'interface. ``_session_learner`` remplace
        l'apprentissage réel (tests) : ``(ann_id, session_id) -> dict``.
        """
        self._session_learner = None
        self._learning_thread = None
        self._learning_stop = False
        self._learning_busy = False
        self._learning_done = 0
        self._learning_total = 0
        self._learning_for = ""
        self._learnProgressed.connect(self._on_learn_progress)
        self._learnFinished.connect(self._finish_learning_session)

    @Slot(result=bool)
    def learnFromSession(self) -> bool:  # noqa: N802 - API QML
        """Ajoute d'un coup à la bibliothèque les poissons validés de la
        session qu'elle n'a pas encore appris (sessions anciennes)."""
        sid = self.selectedId
        if not sid or not self._db_ok or self._learning_busy:
            return False
        try:
            from src.annodb.connection import session_scope
            from src.annodb.fishial_learning import learnable_annotation_ids

            with session_scope() as db:
                ids = learnable_annotation_ids(db, sid)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"Apprentissage impossible : {exc}", NOTICE_ERROR)
            return False
        name = self.selectedName
        if not ids:
            self._set_status(LEARN_NOTHING_TEXT.format(name=name), NOTICE_INFO)
            return False
        self._learning_busy = True
        self._learning_done = 0
        self._learning_total = len(ids)
        self._learning_for = sid
        self.learningChanged.emit()
        learner = self._session_learner

        self._learning_stop = False

        def worker():
            ok, failures = 0, Counter()
            for index, ann_id in enumerate(ids):
                if self._learning_stop:
                    return
                try:
                    if learner is not None:
                        result = learner(ann_id, sid)
                    else:
                        self._ensure_fv()
                        import fishial_gallery as fg

                        result = fg.learn_from_observation(ann_id, capture_session_id=sid)
                except Exception as exc:  # noqa: BLE001 - une image n'arrête pas le lot
                    result = {"ok": False, "reason": str(exc)}
                if result.get("ok"):
                    ok += 1
                else:
                    reason = str(result.get("reason") or "?")
                    failures[reason] += 1
                    if _learn_reason_code(reason) and reason not in LEARN_RETRY_REASONS:
                        try:
                            from src.annodb.connection import session_scope as _scope
                            from src.annodb.fishial_learning import record_skip

                            with _scope() as db:
                                record_skip(db, annotation_id=ann_id, reason=reason)
                        except Exception:  # noqa: BLE001 - le compte reste juste au pire trop haut
                            pass
                try:
                    self._learnProgressed.emit(index + 1, len(ids))
                except RuntimeError:
                    return
            try:
                self._learnFinished.emit({"session_id": sid, "name": name, "ok": ok,
                                          "failures": dict(failures)})
            except RuntimeError:
                pass

        self._set_status(LEARN_RUNNING_TEXT.format(done=0, total=len(ids)), NOTICE_INFO)
        self._learning_thread = threading.Thread(target=worker, daemon=True)
        self._learning_thread.start()
        return True

    def _on_learn_progress(self, done: int, total: int) -> None:
        self._learning_done, self._learning_total = int(done), int(total)
        self.learningChanged.emit()

    def _finish_learning_session(self, result: dict) -> None:
        self._learning_busy = False
        ok = int(result.get("ok", 0))
        failures = result.get("failures") or {}
        text = LEARN_DONE_TEXT.format(images=_plural(ok, "image"), plural="s" if ok > 1 else "",
                                      name=result.get("name", ""))
        missed = sum(int(v) for v in failures.values())
        if missed:
            text += " ; " + _learn_failures_text(failures)
            for reason in sorted(failures):
                if not _learn_reason_code(reason):
                    self._logs.append(f"[!] Apprentissage Fishial : {reason}")
        self._set_status(text, NOTICE_SUCCESS if ok and not missed else NOTICE_WARNING)
        self._logs.append(text)
        self.learningChanged.emit()
        self._after_learning_change()

    def _after_learning_change(self) -> None:
        if self._data is not None and hasattr(self._data, "refreshLearning"):
            try:
                self._data.refreshLearning()
            except Exception as exc:  # noqa: BLE001
                self._logs.append(f"[!] Bibliothèque Fishial : {exc}")
        self.refreshReport()

    @Slot(result=int)
    def undoSessionLearning(self) -> int:  # noqa: N802 - API QML
        """« Annuler » du bilan : retire de la bibliothèque ce que la session a appris."""
        sid = self.selectedId
        if not sid or self._learning_busy:
            return 0
        try:
            self._ensure_fv()
            import fishial_gallery as fg

            result = fg.undo_session_learning(sid)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"Annulation impossible : {exc}", NOTICE_ERROR)
            return 0
        removed = int(result.get("removed", 0) or 0)
        name = self.selectedName
        self._set_status(
            LEARN_UNDONE_TEXT.format(count=removed, plural="s" if removed > 1 else "", name=name)
            if removed else LEARN_NOTHING_TO_UNDO_TEXT.format(name=name),
            NOTICE_SUCCESS if removed else NOTICE_INFO,
        )
        self._logs.append(self._status)
        self._after_learning_change()
        return removed

    def waitLearning(self, timeout: float = 30.0) -> bool:  # noqa: N802
        from PySide6.QtCore import QCoreApplication

        end = time.perf_counter() + timeout
        while self._learning_busy and time.perf_counter() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        return not self._learning_busy

    @Property(bool, notify=learningChanged)
    def learningBusy(self):  # noqa: N802 - API QML
        return self._learning_busy

    @Property(int, notify=learningChanged)
    def learningDone(self):  # noqa: N802 - API QML
        return self._learning_done

    @Property(int, notify=learningChanged)
    def learningTotal(self):  # noqa: N802 - API QML
        return self._learning_total

    # ── actions ────────────────────────────────────────────────────────

    @Slot()
    def refresh(self):
        for step in self.refresh_steps():
            step()

    def refresh_steps(self) -> list:
        """`refresh` en deux temps (la liste, puis la session choisie relue),
        chacun sous 0,1 s : l'entrée dans Données les fait à deux tours de
        boucle, l'écran vivant entre les deux (tour du 18/12/2026)."""
        read: dict = {}

        def read_list() -> None:
            if not self._db_ok:
                self._db_ok = self._check_db()
            if not self._db_ok:
                self._sessions.set_rows([])
                self.sessionsChanged.emit()
                self._set_status("Base d'annotations indisponible", NOTICE_ERROR)
                return
            try:
                import fish_annotate as fa

                self._ensure_fv()
                # F7 : une session exportée puis modifiée (poisson ajouté ou
                # corrigé, événement posé) repasse « En cours » ; l'export suivant
                # la remet « Exportée ».
                try:
                    reopened = fa.reopen_modified_exports()
                except Exception as exc:  # noqa: BLE001 - la liste reste lisible
                    reopened = []
                    self._logs.append(f"[!] Statut des sessions exportées : {exc}")
                rows = [self._list_row(self._display_row(row)) for row in fa.list_sessions_v2()]
                for row in rows:
                    if str(row.get("session_id", "")) in reopened:
                        self._logs.append(EXPORT_REOPENED_TEXT.format(name=row.get("name", "")))
                self._sessions.set_rows(rows)
                self.sessionsChanged.emit()
                self.moveTargetsChanged.emit()
                read["rows"] = rows
            except Exception as exc:
                self._logs.append(f"[!] Sessions : {exc}")
                self._set_status(str(exc), NOTICE_ERROR)

        def reselect() -> None:
            if "rows" not in read:
                return
            rows = read["rows"]
            try:
                if self.selectedId:
                    idx = self._sessions.index_of(self.selectedId)
                    if idx >= 0:
                        self.selectSession(idx)
                    else:
                        self._clear_selection()
                planned = sum(1 for r in rows if r.get("status") == "planned")
                self._set_status(
                    f"{_plural(len(rows), 'session')} · {planned} à venir"
                    if rows
                    else "Aucune session - créez-en une avec « Nouvelle session »"
                )
            except Exception as exc:
                self._logs.append(f"[!] Sessions : {exc}")
                self._set_status(str(exc), NOTICE_ERROR)

        return [read_list, reselect]

    @staticmethod
    def _display_row(row: dict, today=None) -> dict:
        """Ligne de la liste : une sortie « À venir » dont le jour est passé est « En cours ».

        Elle n'est plus à préparer, elle est à traiter : la laisser sous
        « À venir » la cachait parmi les sorties futures. Seul l'affichage
        change ; la base garde « À venir » (``db_status``) jusqu'au premier
        travail réel (`_start_session_if_due`). Une sortie du jour reste « À
        venir » tant que rien n'est fait.
        """
        try:
            from src.annodb.sessions import (
                STATUS_ACTIVE,
                STATUS_PLANNED,
                parse_date,
                status_label,
            )
        except ImportError:
            return row
        if str(row.get("status") or "").strip() != STATUS_PLANNED:
            return row
        when = parse_date(row.get("session_date"))
        day = parse_date(today) if today is not None else datetime.now()
        if when is None or day is None or when.date() >= day.date():
            return row
        shown = dict(row)
        shown["db_status"] = row.get("status")
        shown["status"] = STATUS_ACTIVE
        shown["status_label"] = status_label(STATUS_ACTIVE)
        return shown

    def _clear_selection(self) -> None:
        self._selected = {}
        self._selected_row = -1
        self.selectedChanged.emit()

    @Slot(int)
    def selectSession(self, row: int):
        data = self._sessions.row_at(row)
        if not data:
            return
        previous = self.selectedId
        changed = str(data.get("session_id", "")) != previous
        if changed:
            # Choisir une autre session quitte le bilan de plusieurs sessions (D18).
            self.closeMultiReport()
        if changed:
            # Changer de session change l'établi : jamais pendant une attache,
            # une synchro ou une calibration (la sélection ne bouge pas).
            reason = self._workers_busy() or self._fish_in_progress()
            if reason:
                self._set_status(reason, NOTICE_WARNING)
                self.selectedChanged.emit()
                return
        self._selected = dict(data)
        self._selected_row = row
        self.selectedChanged.emit()
        self.moveTargetsChanged.emit()
        self._remember_session(self.selectedId)
        if self._data is not None:
            if changed and previous:
                # Changer de session ne laisse aucune trace de l'ancienne.
                self._data.resetForNewSession()
            self._data._apply_session_row(data)
        # Choisir une session la rend active dans toute l'application : son
        # établi (calibration ou dernière prise ouverte) remplace l'ancien.
        # Une paire chargée n'y est plus rattachée sans geste (F5).
        self.activeSessionChanged.emit()
        if changed and not self._activate_session(self.selectedId) and previous:
            # Établi resté à l'ancienne session : la sélection y revient.
            idx = self._sessions.index_of(previous)
            if idx >= 0:
                status = self._status
                self.selectSession(idx)
                self._set_status(status)
        self._remember_take_starts()

    def _select_by_id(self, session_id: str) -> bool:
        idx = self._sessions.index_of(session_id)
        if idx < 0:
            self.refresh()
            idx = self._sessions.index_of(session_id)
        if idx >= 0:
            self.selectSession(idx)
        return idx >= 0

    def _remember_session(self, session_id: str) -> None:
        """Mémorise la session active, ou l'oublie si `session_id` est vide."""
        path = paths.cam_param(ACTIVE_SESSION_FILE)
        try:
            if session_id:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"session_id": session_id}), encoding="utf-8")
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            self._logs.append(f"[!] Session mémorisée : {exc}")

    @Slot()
    def restoreLastSession(self):
        """Rouvre la session active du lancement précédent si elle existe encore.

        L'établi appartient déjà à son contexte (`active_context.json`) : il
        n'est pas recopié.
        """
        session_id = ""
        try:
            saved = json.loads(
                paths.cam_param(ACTIVE_SESSION_FILE).read_text(encoding="utf-8")
            )
            session_id = str(saved.get("session_id", ""))
        except (OSError, ValueError, AttributeError):
            session_id = ""
        if not session_id:
            owner = sc.read_active()
            session_id = str(owner.get("session_id", "")) if owner else ""
        if not session_id:
            return
        self.refresh()
        idx = self._sessions.index_of(session_id) if session_id else -1
        if idx >= 0:
            self.selectSession(idx)

    @Slot()
    def createSession(self):
        """Crée une session planifiée. Site et date sont exigés à l'écriture."""
        if not self._db_ok:
            self._set_status("Base d'annotations indisponible", NOTICE_ERROR)
            return
        reason = self._workers_busy() or self._fish_in_progress()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return
        self._pending_notice = ""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            created = fa.create_session(
                name=self._form_name,
                site=self._form_site,
                session_date=self._form_date,
                notes=self._form_notes,
            )
            self._form_name = ""
            self._form_notes = ""
            self.formChanged.emit()
            self.refresh()
            idx = self._sessions.index_of(str(created.get("session_id", "")))
            if idx >= 0:
                # Devient active avec un établi vide, contexte calibration.
                self.selectSession(idx)
            # « Nouvelle session » signifie un nouveau contexte visible. Les
            # anciennes données restent en base mais ne restent pas affichées.
            with self.quietLoads():
                self._measure.resetForNewSession()
            if self._data is not None:
                self._data.resetForNewSession()
                self._data._apply_session_row(created)
            self._remember_session(str(created.get("session_id", "")))
            self._set_status(
                f"Session « {created.get('name', '')} » créée - étape suivante : "
                f"{self.nextStep.get('label', '').lower()}{self._take_notice()}",
                NOTICE_SUCCESS,
            )
            self._logs.append(self._status)
        except ValueError as exc:
            self._set_status(str(exc), NOTICE_WARNING)
        except Exception as exc:
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Création session : {exc}")

    @Slot(str, str, result=bool)
    def renameSession(self, session_id: str, name: str) -> bool:
        """Renomme une session ; le nouveau nom se voit partout tout de suite."""
        label = str(name or "").strip()
        if not session_id:
            self._set_status("Choisissez une session à renommer", NOTICE_WARNING)
            return False
        if not label:
            self._set_status("Le nom de la session ne peut pas être vide", NOTICE_WARNING)
            return False
        if not self._db_ok:
            self._set_status("Base d'annotations indisponible", NOTICE_ERROR)
            return False
        try:
            import fish_annotate as fa

            self._ensure_fv()
            row = fa.rename_session(session_id, label)
        except ValueError as exc:
            self._set_status(str(exc), NOTICE_WARNING)
            return False
        except Exception as exc:  # noqa: BLE001
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Renommage session : {exc}")
            return False
        if not row:
            self._set_status("Session introuvable", NOTICE_ERROR)
            return False
        self.refresh()
        if session_id == self.selectedId and self._data is not None:
            self._data._apply_session_row(row)
        self.activeSessionChanged.emit()
        self._overview_dirty()
        self._set_status(f"Session renommée « {row.get('name', label)} »", NOTICE_SUCCESS)
        self._logs.append(self._status)
        return True

    @Slot(str, result=bool)
    def renameSelected(self, name: str) -> bool:
        return self.renameSession(self.selectedId, name)

    @Slot(str, str, result=str)
    def checkSelectedFields(self, site: str, date: str) -> str:  # noqa: N802 - API QML
        """Lieu et date du crayon, vérifiés sans rien écrire : la phrase du
        refus, ou une chaîne vide. La page l'appelle avant d'écrire le nom
        (lot S3 : un refus suivi d'Échap laissait le nom changé)."""
        site, date = str(site or "").strip(), str(date or "").strip()
        if not site or not date:
            return SESSION_FIELDS_REQUIRED_TEXT
        try:
            self._ensure_fv()
            from src.annodb.sessions import parse_date
        except Exception:  # noqa: BLE001 - sans la base, l'écriture dira le refus
            return ""
        return "" if parse_date(date) is not None else SESSION_DATE_UNREADABLE_TEXT

    @Slot(str, str, str, result=str)
    def saveSelectedFields(self, site: str, date: str, notes: str) -> str:  # noqa: N802 - API QML
        """Lieu, date et notes de la session ouverte (crayon de son nom).

        Rend la phrase du refus, ou une chaîne vide quand c'est enregistré.
        L'écriture passe par `DataController.saveSessionFields`, qui recopie
        ces champs sur les médias (l'export d'abondance les lit là).
        """
        site, date, notes = (str(v or "").strip() for v in (site, date, notes))
        session_id = self.selectedId
        if not session_id:
            return "Choisissez d'abord une session."
        if self._data is None or not self._db_ok:
            return "Base d'annotations indisponible."
        refusal = self.checkSelectedFields(site, date)
        if refusal:
            return refusal
        data = self._data
        try:
            import fish_annotate as fa

            self._ensure_fv()
            if data.sessionId != session_id:
                stored = fa.get_session(session_id)
                if not stored:
                    return "Session introuvable."
                data._apply_session_row(stored)
        except Exception as exc:  # noqa: BLE001
            return str(exc)
        saved: list[bool] = []

        def _saved() -> None:
            saved.append(True)

        data.sessionSite, data.sessionDate, data.sessionNotes = site, date, notes
        data.sessionFieldsSaved.connect(_saved)
        try:
            data.saveSessionFields()
        finally:
            data.sessionFieldsSaved.disconnect(_saved)
        if not saved:
            # Refus : les champs sont déjà revenus à la valeur enregistrée.
            # La phrase est celle de ce refus (règle de la base), jamais le
            # statut que la page Mesure affichait avant (lot S3).
            return data.sessionFieldsRefusal or SESSION_FIELDS_REFUSED_TEXT
        self.refresh()
        self.activeSessionChanged.emit()
        self._overview_dirty()
        return ""

    @Slot()
    def attachCurrentPair(self):
        """Paire chargée dans Mesure : sa session devient active si elle est
        déjà rangée ; une paire libre ouvre la fenêtre d'ajout de la session,
        seul endroit où une prise se crée.

        Le travail part dans un **thread** : il calcule l'empreinte sha256
        intégrale des deux vidéos (plusieurs Go la première fois) et gelait
        l'interface. Les boutons concernés sont grisés via `busy`.
        """
        self._join_loaded(follow=True)

    def _join_loaded(
        self, follow: bool, left: str = "", right: str = "", origin: str = "measure",
        replace_pair_id: str = "", phase: str = PHASE_CHECK,
    ) -> None:
        """Rangement d'une paire, hors du fil de l'interface.

        Depuis Synchronisation (`origin="sync"`), la règle d'origine est
        gardée : la prise active prend les vidéos choisies. Depuis Mesure
        (`PHASE_CHECK`), rien n'est écrit : une paire libre ouvre la fenêtre
        d'ajout, aucune prise existante n'est modifiée, et la mire ne devient
        jamais une prise en silence (« Mesurer aussi sur ces vidéos » le fait). `PHASE_DRAFT` : mesure hors session, la paire va
        dans le brouillon du jour.
        """
        left = left or self._measure.leftVideo
        right = right or self._measure.rightVideo
        if not left or not right:
            if follow and origin == "measure":
                self._set_status(
                    "Importez d'abord les deux vidéos (bouton « Importer », en haut)",
                    NOTICE_WARNING,
                )
            if origin == "sync":
                sc.mark_ready()
            return
        if not self._db_ok or not (Path(left).is_file() and Path(right).is_file()):
            if origin == "sync":
                self._restore_after_pick()
            return
        if self._busy:
            self._set_status("Attache déjà en cours…", NOTICE_WARNING)
            if origin == "sync":
                self._restore_after_pick()
            return
        from_measure = origin != "sync"
        if from_measure and (self._is_mire_video(left) or self._is_mire_video(right)):
            # Garde : la mire ne devient pas une prise en silence, quel que
            # soit le chemin qui l'a chargée dans Mesure ; le message dit le
            # geste explicite qui le fait (Importer, « Mesurer aussi… »).
            self._restore_measure_view()
            self._set_status(MIRE_NOT_A_TAKE_TEXT, NOTICE_WARNING)
            self._logs.append(f"[!] {MIRE_NOT_A_TAKE_TEXT}")
            return
        payload = {
            "session_id": "" if phase == PHASE_DRAFT else self.selectedId,
            "left": left,
            "right": right,
            "stereo_rmse": paths.stereo_rmse_if_exists(),
            "replace_pair_id": replace_pair_id,
        }
        self._set_busy(True, BUSY_ATTACH_TEXT)

        def worker():
            try:
                import fish_annotate as fa

                self._ensure_fv()
                extra = {}
                result = fa.join_loaded_pair(
                    payload["session_id"], payload["left"], payload["right"],
                    stereo_rmse=payload["stereo_rmse"],
                    replace_pair_id=payload["replace_pair_id"],
                    # Depuis Mesure : aucune prise existante n'est modifiée,
                    # et rien n'est créé (la fenêtre d'ajout s'en charge).
                    allow_replace=not from_measure,
                    attach=not from_measure,
                )
                if phase == PHASE_DRAFT and result.get("action") == "none":
                    # Paire libre, aucune session : le brouillon du jour.
                    draft = fa.ensure_draft_session()
                    result = fa.join_loaded_pair(
                        str(draft.get("session_id", "")), payload["left"], payload["right"],
                        stereo_rmse=payload["stereo_rmse"], allow_replace=False,
                    )
                    extra = {"draft": True, "draft_created": bool(draft.get("created"))}
                self._pairAttached.emit(dict(
                    result, follow=follow, origin=origin, phase=phase,
                    left=payload["left"], right=payload["right"], **extra,
                ))
            except Exception as exc:
                self._pairFailed.emit(json.dumps({"origin": origin, "message": str(exc)}))

        if phase == PHASE_DRAFT:
            # Brouillon : synchrone, fini avant le retour (aucun fil ni
            # connexion laissés ouverts derrière l'enregistrement du poisson).
            # Les deux vidéos viennent d'être résolues par l'enregistrement :
            # leurs empreintes sont en cache, rien de lourd n'est relu.
            worker()
            return
        threading.Thread(target=worker, daemon=True).start()

    def _propose_take(self, left: str, right: str) -> None:
        """Paire libre chargée dans Mesure : la prise n'est créée que sur un oui.

        Mesure revient à la prise affichée avant : l'écran ne montre jamais
        une paire qui n'appartient à aucune prise. La fenêtre d'ajout de la
        session s'ouvre avec les deux vidéos ; fermer cette fenêtre ne crée
        rien.
        """
        if not self.selectedId:
            return
        self._restore_measure_view()
        # Un seul endroit crée une prise : la fenêtre d'ajout. Elle s'ouvre
        # avec ces deux vidéos, que l'on voit avant de valider.
        self._open_picker(PICKER_TAKES, left, right)
        self._set_status(FREE_PAIR_TEXT, NOTICE_INFO)

    def _pair_id_for_paths(self, row: dict, left: str, right: str = "") -> str:
        target_l = self._normalize(left)
        target_r = self._normalize(right)
        for pair in row.get("pairs") or []:
            if self._normalize(str(pair.get("left_path", ""))) == target_l:
                return str(pair.get("pair_id", ""))
        for pair in row.get("pairs") or []:
            if target_r and self._normalize(str(pair.get("right_path", ""))) == target_r:
                return str(pair.get("pair_id", ""))
        return ""

    def _finish_pair_attached(self, result: dict):
        self._set_busy(False)
        action = result.get("action")
        row = result.get("session") or {}
        origin = result.get("origin", "measure")
        left = str(result.get("left", ""))
        right = str(result.get("right", ""))
        if action == "conflict":
            if origin == "sync":
                self._restore_after_pick()
            elif self.selectedId:
                self._restore_measure_view()
            self._set_status(
                "Ces deux vidéos appartiennent à deux prises différentes : rien n'a été changé",
                NOTICE_WARNING,
            )
            return
        if action == "mixed":
            # Une vidéo d'une prise avec une vidéo libre : depuis Mesure, la
            # prise ne change pas de vidéo. Mesure revient à la prise d'avant
            # (sans session ouverte, l'écran reste tel quel).
            if self.selectedId:
                self._restore_measure_view()
            self._set_status(MIXED_PAIR_TEXT, NOTICE_WARNING)
            self._logs.append(f"[!] {MIXED_PAIR_TEXT}")
            return
        if action == "free":
            self._propose_take(left, right)
            return
        if result.get("draft") and row:
            self._finish_draft(result, row, left, right)
            return
        if action == "refused":
            # Prise mesurée : ses vidéos ne changent pas (ses mesures en dépendent).
            if origin == "sync":
                self._restore_after_pick()
            self._set_status(str(result.get("message", "")), NOTICE_WARNING)
            self._logs.append(f"[!] {self._status}")
            return
        if action == "none" or not row:
            if origin == "sync":
                self._restore_after_pick()
            return
        owner_id = str(row.get("session_id", ""))
        pair_id = self._pair_id_for_paths(row, left, right)
        if action == "open":
            if origin == "sync":
                if owner_id != self.selectedId:
                    self._restore_after_pick()
                elif pair_id:
                    self._switch_context(
                        sc.make_context(owner_id, sc.KIND_TAKE, pair_id),
                        store_outgoing=False, load_incoming=True,
                    )
                    return
                else:
                    self._restore_after_pick()
            if result.get("follow", True):
                self._follow_session(row)
                if pair_id and owner_id == self.selectedId:
                    self.activateTake(pair_id)
            return
        self.refresh()
        self._select_by_id(owner_id)
        if self._data is not None:
            # L'offset figé change la lecture des lignes historiques :
            # le contrôleur de données doit relire sa session courante.
            self._data.loadSessionMetadata()
            # Les médias reçoivent le lieu et la date de la session.
            self._data.saveSessionFields()
        self.activeSessionChanged.emit()
        if pair_id:
            target = sc.make_context(owner_id, sc.KIND_TAKE, pair_id)
            if origin == "sync":
                # L'établi décrit déjà la paire choisie (vidéos, synchro remise
                # à zéro si la paire a changé) : il devient cette prise.
                self._switch_context(target, store_outgoing=False, load_incoming=False)
                self._store_active()
            elif action == "replaced":
                if self._switch_context(target):
                    sc.clear_workbench(sc.SYNC_FILES)
                    sc.write_videos(left, right)
                    self._store_active()
                    self._reload_workbench_views()
            else:
                self._switch_context(target)
        # Le décalage de synchro de la prise (droite moins gauche), dit comme
        # la page Synchronisation ; `frame_offset` est le début de la
        # timeline, un autre nombre (relecture du 07/12 : « +40 » contre « -35 »).
        delta = next((p.get("sync_delta") for p in row.get("pairs") or []
                      if str(p.get("pair_id") or "") == str(pair_id)), None)
        detail = f" · décalage figé à {format_offset_label(delta)}" if delta is not None else ""
        calib = row.get("calibration_profile") or ""
        if calib:
            detail += f" · calibration « {calib} » tracée"
        if action == "replaced":
            self._set_status(f"Vidéo remplacée dans la prise{detail}", NOTICE_SUCCESS)
        else:
            created = self._take_label(pair_id) if pair_id else "Prise"
            self._set_status(
                f"{created} créée dans la session « {self.selectedName} »{detail}",
                NOTICE_SUCCESS,
            )
        self._logs.append(self._status)

    # ── Mesures hors session : le brouillon (lot F) ────────────────────

    def _on_observation_added(self, _result=None) -> None:
        """Un poisson vient d'être enregistré : sans session, il va au brouillon.

        La paire chargée devient une prise de la session « Brouillon du
        JJ/MM/AAAA » (créée une seule fois, « En cours »), qui s'ouvre. Si la
        paire appartient déjà à une session, c'est elle qui s'ouvre.
        """
        if self.selectedId or not self._db_ok:
            self._draft_retries = 0
            return
        left, right = self._measure.leftVideo, self._measure.rightVideo
        if not left or not right or not (Path(left).is_file() and Path(right).is_file()):
            return
        if self._workers_busy():
            # Un autre travail tient l'établi : on réessaie un peu plus tard.
            if self._draft_retries < DRAFT_RETRY_MAX:
                self._draft_retries += 1
                QTimer.singleShot(DRAFT_RETRY_MS, self, self._on_observation_added)
            return
        self._draft_retries = 0
        self._join_loaded(follow=True, left=left, right=right, phase=PHASE_DRAFT)

    def _finish_draft(self, result: dict, row: dict, left: str, right: str) -> None:
        """La paire mesurée est rangée dans le brouillon : il s'ouvre, et on le dit."""
        draft_id = str(row.get("session_id", ""))
        name = str(row.get("name", ""))
        pair_id = self._pair_id_for_paths(row, left, right)
        self.refresh()
        if pair_id and sc.read_active() is None:
            # L'établi sans propriétaire portait la paire mesurée : il devient
            # la prise du brouillon, avec sa calibration. Sa synchro n'est
            # gardée que si elle décrit bien ces deux vidéos.
            saved = tuple(self._normalize(p).lower() for p in sc.read_videos(sc.workbench_dir()))
            wanted = (self._normalize(left).lower(), self._normalize(right).lower())
            try:
                if saved != wanted:
                    sc.clear_workbench(sc.SYNC_FILES)
                    sc.write_videos(left, right)
                sc.adopt(sc.make_context(draft_id, sc.KIND_TAKE, pair_id))
            except OSError as exc:
                self._logs.append(f"[!] Établi du brouillon : {exc}")
        self._select_by_id(draft_id)
        if pair_id and self.selectedId == draft_id:
            target = sc.make_context(draft_id, sc.KIND_TAKE, pair_id)
            if sc.same_context(sc.read_active(), target):
                self._after_context_change(reload=True)
            else:
                self._switch_context(target)
        if self._data is not None:
            self._data.loadSessionMetadata()
        self.activeSessionChanged.emit()
        label = self._take_label(pair_id) if pair_id else "prise"
        if result.get("draft_created"):
            text = (
                f"Session « {name} » créée : ces deux vidéos y sont rangées comme "
                f"{label}, avec le poisson enregistré. Renommez-la depuis Sessions."
            )
        else:
            text = f"Ces deux vidéos sont rangées dans la session « {name} » ({label})."
        self._set_status(text, NOTICE_INFO)
        self._logs.append(text)

    @Slot(str, str)
    def refreezePairOffset(self, left: str, right: str):
        """Nouvelle synchro appliquée hors établi : la prise de cette paire la
        reprend si `videos.txt` la décrit (comportement historique)."""
        if not left or not right or not self._db_ok:
            return
        try:
            import fish_annotate as fa

            self._ensure_fv()
            if fa.refreeze_pair_offset(left, right):
                self.refresh()
                if self._data is not None:
                    # L'offset figé vient de changer : le relire au besoin.
                    self._data._frame_offset_cached = False
        except Exception as exc:
            self._logs.append(f"[!] Synchro de la prise : {exc}")

    def _finish_pair_failed(self, msg: str):
        self._set_busy(False)
        try:
            payload = json.loads(msg)
            origin = payload.get("origin", "measure")
            text = str(payload.get("message", msg))
        except (ValueError, AttributeError):
            origin, text = "measure", msg
        if origin == "sync":
            self._restore_after_pick()
        self._set_status(text, NOTICE_ERROR)
        self._logs.append(f"[!] Attache paire : {text}")

    @Slot()
    def openSelectedSession(self):
        """« Ouvrir » une session : son étape suivante (prise à mesurer,
        synchro, calibration…), plus seulement sa dernière prise."""
        if not self._selected:
            self._set_status("Choisissez une session dans la liste", NOTICE_WARNING)
            return
        self.runNextStep()

    @Slot(int)
    def openPairAt(self, index: int):
        """Charge une prise précise d'une session qui en contient plusieurs."""
        pairs = list(self._selected.get("pairs") or [])
        if not 0 <= int(index) < len(pairs):
            return
        pair = pairs[int(index)]
        right = str(pair.get("right_path") or "")
        if not right:
            self._set_status(
                f"{self._pair_phrase(pair, capital=True)} incomplète : vidéo droite absente",
                NOTICE_WARNING,
            )
            return
        pair_id = str(pair.get("pair_id", ""))
        target = sc.make_context(self.selectedId, sc.KIND_TAKE, pair_id)

        def open_in_measure() -> bool:
            # Vidéos vérifiées (D15) : introuvable, changée ou pas encore sur
            # ce PC, la prise ne s'ouvre pas et un message le dit.
            return self._show_take(
                target, _pages().PAGE_MEASURE,
                lambda: self._set_status(
                    f"Session « {self.selectedName} » · {self._pair_phrase(pair)} ouverte"))

        self._open_take_checked(pair_id, open_in_measure)

    @Slot(int)
    def openSessionAt(self, row: int):
        self.selectSession(row)
        self.openSelectedSession()

    @Slot()
    def deleteSelectedSession(self):
        """Supprime une session planifiée créée par erreur (jamais ses données)."""
        if not self.selectedId:
            return
        reason = self._workers_busy()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return
        try:
            import fish_annotate as fa

            self._ensure_fv()
            deleted_id = self.selectedId
            deleted_name = self.selectedName
            if fa.delete_session(deleted_id):
                self._clear_selection()
                self._remember_session("")
                if self._data is not None:
                    self._data._set_session_id("")
                self._release_workbench(deleted_id)
                self.activeSessionChanged.emit()
                self.refresh()
                self._set_status(f"Session « {deleted_name} » supprimée", NOTICE_SUCCESS)
            else:
                self._set_status("Session introuvable", NOTICE_ERROR)
        except ValueError as exc:
            self._set_status(str(exc), NOTICE_WARNING)
        except Exception as exc:
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Suppression session : {exc}")

    @Property(list, notify=moveTargetsChanged)
    def moveTargets(self):
        """Sessions pouvant recevoir une prise de la session choisie."""
        rows = (self._sessions.row_at(i) or {} for i in range(self._sessions.rowCount()))
        # `calibrated` : candidates à « Reprendre la calibration d'une autre session ».
        return [
            {
                "session_id": row.get("session_id", ""),
                "name": row.get("name", ""),
                "calibrated": sc._has_complete_calibration(
                    sc.calibration_dir(row.get("session_id", ""))),
            }
            for row in rows
            if row.get("session_id") != self.selectedId
        ]

    @Slot(int, str)
    def movePairTo(self, pair_index: int, session_id: str):
        """Déplace une prise de la session choisie vers `session_id`."""
        pairs = list(self._selected.get("pairs") or [])
        if not 0 <= int(pair_index) < len(pairs) or not session_id:
            return
        try:
            import fish_annotate as fa

            self._ensure_fv()
            moved = pairs[int(pair_index)]
            pair_id = str(moved["pair_id"])
            source_id = self.selectedId
            active = sc.read_active()
            if active and active.get("pair_id") == pair_id and not self._switch_context(
                sc.make_context(source_id, sc.KIND_CALIBRATION)
            ):
                return
            target = fa.move_media_pair(pair_id, session_id)
            if not target:
                self._set_status("Session introuvable", NOTICE_ERROR)
                return
            self._copy_take_folder(source_id, session_id, pair_id)
            self.refresh()
            loaded = self._data.mediaId if self._data is not None else ""
            if loaded and loaded in (moved.get("left_media_id"), moved.get("right_media_id")):
                # La session suit la vidéo chargée.
                self._select_by_id(session_id)
            self._set_status(
                f"{self._pair_phrase(moved, capital=True)} déplacée vers « {target.get('name', '')} »",
                NOTICE_SUCCESS,
            )
            self._logs.append(self._status)
        except Exception as exc:
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Déplacement prise : {exc}")

    def _copy_take_folder(self, source_id: str, target_id: str, pair_id: str) -> None:
        """La synchro rangée suit la prise (copie : rien n'est supprimé)."""
        import shutil

        src = sc.take_dir(source_id, pair_id)
        dst = sc.take_dir(target_id, pair_id)
        if src.is_dir() and not dst.exists():
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src, dst)
            except OSError as exc:
                self._logs.append(f"[!] Synchro de la prise déplacée : {exc}")

    @Slot(str)
    def setSelectedStatus(self, status: str):
        """Passe la session à « terminée » / « exportée » / « en cours »."""
        if not self.selectedId:
            return
        name = self.selectedName
        try:
            import fish_annotate as fa
            from src.annodb.sessions import STATUS_ACTIVE, STATUS_DONE, status_label

            self._ensure_fv()
            fa.update_session(self.selectedId, status=status)
            self.refresh()
            if status == STATUS_DONE:
                text = f"Session « {name} » marquée terminée"
            elif status == STATUS_ACTIVE:
                text = f"Session « {name} » rouverte : elle est de nouveau en cours"
            else:
                text = f"Session « {name} » : {status_label(status).lower()}"
            self._set_status(text, NOTICE_SUCCESS)
        except Exception as exc:
            self._set_status(str(exc), NOTICE_ERROR)

    @Property(bool, notify=selectedChanged)
    def selectedIsClosed(self):  # noqa: N802 - API QML
        """La session choisie est terminée (ou exportée) : elle peut être rouverte."""
        try:
            from src.annodb.sessions import STATUS_DONE, STATUS_EXPORTED
        except ImportError:
            return False
        return self.selectedStatus in (STATUS_DONE, STATUS_EXPORTED)

    @Slot()
    def reopenSelectedSession(self):  # noqa: N802 - API QML
        """« Rouvrir la session » : une session terminée repasse « En cours »."""
        if not self.selectedId or not self.selectedIsClosed:
            return
        from src.annodb.sessions import STATUS_ACTIVE

        self.setSelectedStatus(STATUS_ACTIVE)

    @Slot()
    def openSelectedFolder(self):
        """Ouvre l'explorateur sur le dossier de la vidéo gauche."""
        target = self.selectedLeftPath
        folder = Path(target).parent if target else Path(self.databasePath).parent
        if folder.is_dir():
            os.startfile(str(folder))
        else:
            self._set_status(f"Dossier introuvable : {folder}", NOTICE_WARNING)

    @Slot()
    def openDatabaseFolder(self):
        folder = Path(self.databasePath).parent
        if folder.is_dir():
            os.startfile(str(folder))

    # ══ Établi par contexte (D2) ═══════════════════════════════════════

    def _wire_workbench(self) -> None:
        sync = self._sync_ctrl()
        calib = self._calib_ctrl()
        if sync is not None and hasattr(sync, "set_context_hooks"):
            sync.set_context_hooks(
                before_user_pick=self._before_sync_pick,
                derive_provider=self._derive_info,
            )
            sync.userPairPicked.connect(self._on_sync_pair_picked)
        if calib is not None and hasattr(calib, "set_context_hook"):
            calib.set_context_hook(self._ensure_calibration_context)
            calib.calibrationComplete.connect(self._on_calibration_saved)
            calib.calibrationImported.connect(lambda: self._on_calibration_saved(imported=True))
            calib.calibrationFailed.connect(self._on_calibration_failed)
        if calib is not None and hasattr(calib, "set_confirm_hooks"):
            # Recalibrer ou importer remplace la calibration de la session :
            # la fenêtre de confirmation dit quelles prises suivent.
            calib.set_confirm_hooks(
                recalibrate=self._confirm_recalibration,
                import_package=self._confirm_import,
                origin=self._calibration_origin,
            )

    def _drop_overview(self) -> None:
        self._overview = None

    def _overview_dirty(self) -> None:
        """Vide la vue d'ensemble puis prévient le QML (dans cet ordre)."""
        self._overview = None
        self.overviewChanged.emit()

    def _on_thumbnail_ready(self, _path: str) -> None:
        self._thumbs_refresh.start()

    def _thumbnail_url(self, session_id: str, pair_id: str, left: str) -> str:
        """Adresse de la vignette d'une prise, ou "" si elle n'est pas encore écrite.

        Une vignette manquante est notée ; c'est la page Sessions qui la
        demande (`requestThumbnails`) quand elle affiche les prises : aucun
        décodage vidéo pour un simple calcul d'étape suivante.
        """
        if not session_id or not pair_id:
            return ""
        dest = take_thumbnails.thumbnail_path(session_id, pair_id)
        try:
            if dest.is_file():
                return QUrl.fromLocalFile(str(dest)).toString()
        except OSError:
            return ""
        if left:
            self._missing_thumbs.append((left, dest))
        return ""

    @Slot()
    def requestThumbnails(self) -> None:  # noqa: N802 - API QML
        """Lance, hors du fil de l'interface, les vignettes des prises affichées."""
        self._build_overview()
        for left, dest in list(self._missing_thumbs):
            self._thumbs.request(left, dest)

    def waitThumbnails(self, timeout: float = 10.0) -> bool:  # noqa: N802
        """Attend la fin des vignettes en cours (tests et captures)."""
        return self._thumbs.wait_idle(timeout)

    @Slot(result=bool)
    def shutdown(self) -> bool:
        """Fermeture du contrôleur : les fils qui lisent des vidéos finissent.

        Sondes, aperçus, vignettes et preuves d'empreinte gardent leur vidéo
        ouverte le temps de la lire ; sous Windows, un fichier ouvert ne peut
        être ni déplacé ni effacé. Attente bornée (`SHUTDOWN_WAIT_S` par
        famille de fils) ; rend vrai si tout est fini.
        """
        self.flushListState()
        done = self._probe_idle.wait(SHUTDOWN_WAIT_S)
        # Une bascule en cours finit sa copie : l'établi n'est jamais laissé à
        # moitié (et si le temps manque, `active_context.json` dit « en
        # cours » : le prochain démarrage la termine, `sc.recover`).
        switch = self._switch_thread
        if switch is not None and switch.is_alive():
            switch.join(SHUTDOWN_WAIT_S)
            done = done and not switch.is_alive()
        self._switch_token += 1
        if switch is None or not switch.is_alive():
            self._switch_thread = None
            sc.set_transit(False)
        done = self._preview_idle.wait(SHUTDOWN_WAIT_S) and done
        done = self._thumbs.wait_idle(SHUTDOWN_WAIT_S) and done
        proof = self._proof_thread
        if proof is not None and getattr(proof, "is_alive", lambda: False)():
            proof.join(SHUTDOWN_WAIT_S)
            done = done and not proof.is_alive()
        # La mire se voit-elle ? (fenêtre Importer) : ce fil lit des vidéos aussi.
        board = self._board_thread
        if board is not None and board.is_alive():
            board.join(SHUTDOWN_WAIT_S)
            done = done and not board.is_alive()
        # Apprentissage d'une session (D20) : il s'arrête à l'image suivante.
        self._learning_stop = True
        learner = getattr(self, "_learning_thread", None)
        if learner is not None and getattr(learner, "is_alive", lambda: False)():
            learner.join(SHUTDOWN_WAIT_S)
            done = done and not learner.is_alive()
        return done

    def _pairs(self) -> list[dict]:
        return list(self._selected.get("pairs") or [])

    def _pair_index(self, pair_id: str) -> int:
        for i, pair in enumerate(self._pairs()):
            if str(pair.get("pair_id", "")) == str(pair_id):
                return i
        return -1

    @staticmethod
    def _pair_number(pair: dict) -> int:
        """Numéro d'une prise : sa position figée plus un (F12), jamais son rang."""
        if pair.get("number"):
            return int(pair["number"])
        return int(pair.get("position", 0) or 0) + 1

    def _take_number(self, pair_id: str) -> int:
        idx = self._pair_index(pair_id)
        return self._pair_number(self._pairs()[idx]) if idx >= 0 else 0

    def _take_label(self, pair_id: str) -> str:
        """Nom affiché d'une prise, celui de la base (`sessions.take_label`) :
        « Prise 3 · 08:52 », ou son nom donné suivi de l'heure."""
        idx = self._pair_index(pair_id)
        if idx < 0:
            return "Prise"
        pair = self._pairs()[idx]
        return str(pair.get("label") or f"Prise {self._pair_number(pair)}")

    def _take_phrase(self, pair_id: str) -> str:
        """La prise dans une phrase : « prise 3 », ou « prise « Banc nord » »."""
        idx = self._pair_index(pair_id)
        if idx < 0:
            return "prise"
        return self._pair_phrase(self._pairs()[idx])

    @staticmethod
    def _step_subject(take: dict) -> str:
        """Ce qui suit « la prise » sur un bouton d'étape : « 3 », ou son nom entre guillemets."""
        name = str(take.get("name") or "")
        return f"« {name} »" if name else str(take.get("number") or take["label"].split()[-1])

    @classmethod
    def _pair_phrase(cls, pair: dict, capital: bool = False) -> str:
        name = str(pair.get("name") or "")
        word = "Prise" if capital else "prise"
        return f"{word} « {name} »" if name else f"{word} {cls._pair_number(pair)}"

    def _remember_take_starts(self) -> None:
        """Heure de début des vidéos déjà sondées, retenue avec leur prise.

        Elle complète le nom des prises (« Prise 3 · 08:52 »). Rien n'est lu
        ici : seules les heures trouvées par le fil des sondes sont posées,
        et jamais pendant un import (la base est alors prise).
        """
        if not self._db_ok or self._workers_busy():
            return
        found: dict[str, datetime] = {}
        for pair in self._pairs():
            if pair.get("start_text"):
                continue
            for side in ("left_path", "right_path"):
                path = str(pair.get(side) or "")
                key = self._start_key(path) if path else None
                stamp = self._clip_starts.get(key) if key is not None else None
                if stamp is not None:
                    # L'heure écrite par la caméra, lue telle quelle.
                    found[str(pair.get("pair_id", ""))] = datetime.fromtimestamp(
                        float(stamp), timezone.utc).replace(tzinfo=None)
                    break
        if not found:
            return
        try:
            from src.annodb.connection import session_scope
            from src.annodb.sessions import set_pair_start, take_label, take_start_text

            with session_scope() as db:
                for pair_id, when in found.items():
                    set_pair_start(db, pair_id, when)
        except Exception as exc:  # noqa: BLE001 - le nom reste « Prise N »
            self._logs.append(f"[!] Heure de début des prises : {exc}")
            return
        for pair in self._selected.get("pairs") or []:
            when = found.get(str(pair.get("pair_id", "")))
            if when is not None:
                pair["start_text"] = take_start_text(when)
                pair["label"] = take_label(pair.get("position"), pair.get("name"), when)
        self._overview_dirty()
        self.selectedChanged.emit()

    @Property(int, constant=True)
    def takeNameMax(self) -> int:  # noqa: N802 - API QML
        """Longueur admise pour le nom d'une prise (`sessions.TAKE_NAME_MAX`)."""
        from src.annodb.sessions import TAKE_NAME_MAX

        return int(TAKE_NAME_MAX)

    @Slot(str, str, result=bool)
    def renameTake(self, pairId: str, name: str) -> bool:  # noqa: N802,N803 - API QML
        """Nomme une prise ; un nom vide lui rend son numéro. Le nom se voit
        partout tout de suite (barre, Sessions, bilan), l'heure reste ajoutée."""
        if self._pair_index(pairId) < 0:
            self._set_status("Prise introuvable dans cette session", NOTICE_WARNING)
            return False
        reason = self._workers_busy()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        try:
            from src.annodb.connection import session_scope
            from src.annodb.sessions import rename_media_pair

            with session_scope() as db:
                row = rename_media_pair(db, pairId, name)
        except Exception as exc:  # noqa: BLE001
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Renommage de prise : {exc}")
            return False
        if row is None:
            self._set_status("Prise introuvable", NOTICE_WARNING)
            return False
        self.refresh()
        self._overview_dirty()
        if self._report_wanted:
            self.refreshReport()
        return True

    def openingTakeText(self) -> str:  # noqa: N802 - nom aligné sur le reste de l'API
        """« Ouverture de la prise 1 » pour la prise active, "" sans prise."""
        ctx = self._active_take()
        if ctx is None:
            return ""
        return OPENING_TAKE_TEXT.format(label=self._take_phrase(str(ctx.get("pair_id", ""))))

    def _context_videos(self, ctx: dict) -> tuple[str, str]:
        """Chemins connus en base pour la prise (posés sur un établi neuf)."""
        if ctx.get("kind") != sc.KIND_TAKE:
            return "", ""
        pairs = self._pairs() if ctx.get("session_id") == self.selectedId else []
        if not pairs and self._db_ok:
            try:
                import fish_annotate as fa

                pairs = (fa.get_session(ctx["session_id"]) or {}).get("pairs") or []
            except Exception:  # noqa: BLE001
                pairs = []
        for pair in pairs:
            if str(pair.get("pair_id", "")) == ctx.get("pair_id"):
                return str(pair.get("left_path") or ""), str(pair.get("right_path") or "")
        return "", ""

    def _context_calibration_sha(self, ctx: dict) -> str:
        """Empreinte de la calibration de la prise en base ("" sinon)."""
        if ctx.get("kind") != sc.KIND_TAKE:
            return ""
        pairs = self._pairs() if ctx.get("session_id") == self.selectedId else []
        for pair in pairs:
            if str(pair.get("pair_id", "")) == ctx.get("pair_id"):
                return str(pair.get("calibration_sha256") or "")
        return ""

    def _fish_in_progress(self) -> str:
        """Poisson non enregistré sur Mesure : raison de ne pas changer de
        prise ni de session ("" = libre). Sa fiche demande alors
        « Enregistrer / Abandonner / Annuler » (DataController)."""
        ask = getattr(self._data, "ask_unsaved_fish", None) if self._data is not None else None
        return str(ask() or "") if callable(ask) else ""

    def _workers_busy(self) -> str:
        """Raison de refuser un changement de contexte ("" = libre)."""
        if self._switching:
            return BUSY_SWITCH_TEXT
        if self._busy:
            return self._busy_text or BUSY_ATTACH_TEXT
        sync = self._sync_ctrl()
        calib = self._calib_ctrl()
        if calib is not None and getattr(calib, "busy", False):
            return BUSY_CALIBRATION_TEXT
        if sync is not None and getattr(sync, "busy", False):
            return BUSY_SYNC_TEXT
        return ""

    def _workbench_mismatch(self, ctx: dict) -> str:
        """Raison de ne pas ranger l'établi dans `ctx` ("" = il le décrit).

        `videos.txt` dit quelle paire l'établi décrit : une prise n'accepte
        que ses propres vidéos (en base), la calibration jamais celles d'une
        prise de sa session.
        """
        left, right = sc.read_videos(sc.workbench_dir())
        if not left and not right:
            return ""
        norm = lambda p: self._normalize(p).lower() if p else ""  # noqa: E731
        current = (norm(left), norm(right))
        if ctx.get("kind") == sc.KIND_TAKE:
            expected = self._context_videos(ctx)
            if expected[0] and expected[1] and (norm(expected[0]), norm(expected[1])) != current:
                return (
                    f"l'établi porte {Path(left).name} / {Path(right).name}, "
                    f"pas les vidéos de la {self._take_phrase(ctx.get('pair_id', ''))}"
                )
            return ""
        if ctx.get("session_id") == self.selectedId:
            for pair in self._pairs():
                # La prise faite, par un geste explicite, des vidéos de la
                # mire (30/11/2026) porte les mêmes fichiers : ce sont bien
                # ceux de la mire.
                if sc.is_mire_take(self.selectedId, str(pair.get("pair_id", ""))):
                    continue
                pair_videos = (
                    norm(str(pair.get("left_path") or "")),
                    norm(str(pair.get("right_path") or "")),
                )
                if pair_videos == current:
                    return (
                        f"l'établi porte les vidéos de la "
                        f"{self._take_phrase(str(pair.get('pair_id', '')))}, "
                        "pas celles de la mire"
                    )
        return ""

    def _switch_context(
        self, target: dict, *, store_outgoing: bool = True, load_incoming: bool = True,
    ) -> bool:
        reason = self._workers_busy() or self._fish_in_progress()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        sync = self._sync_ctrl()
        if sync is not None and store_outgoing:
            # Une poignée In/Out lâchée il y a moins de 400 ms doit être rangée.
            sync.flushPending()
        try:
            report = sc.switch(
                target,
                store_outgoing=store_outgoing,
                load_incoming=load_incoming,
                videos=self._context_videos(target),
                calibration_sha=self._context_calibration_sha(target),
                verify=self._workbench_mismatch,
            )
        except OSError as exc:
            self._set_status(SWITCH_FAILED_TEXT, NOTICE_ERROR, str(exc))
            self._logs.append(f"[!] Établi : {exc}")
            return False
        self._finish_switch(target, report, load_incoming=load_incoming)
        return True

    def _show_take(self, target: dict, page: int = -1, then=None) -> bool:
        """LA façon d'ouvrir une prise sur une page (bouton d'étape, ligne de
        prise, « Mesurer la prise N », poisson du Bilan), une fois ses vidéos
        vérifiées : la même séquence que l'onglet et la pastille.

        La prise est montrée active et la page s'affiche tout de suite, avec
        sa ligne d'attente ; l'établi n'est copié qu'une fois cette image
        présentée (`_begin_switch`), puis la page relit la prise. Faite avant
        le changement de page, la copie figeait la fenêtre sur l'écran d'où
        l'on venait (jusqu'à 2,9 s sur la prise de 12 min, 17/12/2026).
        `then()` : ce qui suit l'affichage (statut, poisson à poser).

        Sans fenêtre à l'écran (scripts, essais sans interface), il n'y a
        rien à montrer d'abord : la bascule reste immédiate.
        """
        def show() -> bool:
            if int(page) >= 0:
                self._go_to_page(int(page))
            if callable(then):
                then()
            return True

        if sc.same_context(sc.read_active(), target) and not self._switching:
            return show()
        if _exposed_quick_window() is None:
            return self._switch_context(target) and show()
        if self._switching:
            # Clics rapprochés : le dernier choisi gagne, sans copie de trop.
            self._queued_target = None if sc.same_context(target, self._switch_target) else dict(target)
            self._shown_target = dict(target)
            self._overview_dirty()
            return show()
        reason = self._workers_busy() or self._fish_in_progress()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        self._begin_switch(target)
        return show()

    def _log_switch_report(self, report: dict) -> None:
        if report.get("refused"):
            self._logs.append(
                f"[!] Établi non rangé : {report['refused']} ; "
                f"sauvegardé dans {report.get('mismatch_backup') or '(vide)'}"
            )
        if report.get("backup"):
            self._logs.append(
                f"Établi précédent (sans session) sauvegardé dans {report['backup']}"
            )
            self._pending_notice = self._legacy_backup_notice(Path(report["backup"]))
            self._set_status(self._pending_notice, NOTICE_INFO)
            self.moveTargetsChanged.emit()  # « Reprendre la calibration » la propose

    def _finish_switch(self, target: dict, report: dict, *, load_incoming: bool = True) -> None:
        """L'établi porte `target` : journal, calibration, puis relecture des écrans."""
        self._log_switch_report(report)
        if load_incoming:
            self._restore_calibration_by_sha(target)
        self._after_context_change(reload=load_incoming)

    # ── bascule par une pastille (sans figer l'écran) ─────────────────

    @Property(bool, notify=overviewChanged)
    def contextLoading(self):  # noqa: N802 - API QML
        """Une pastille vient d'être choisie : son contexte est en chargement."""
        return self._shown_target is not None

    @Property(str, constant=True)
    def takeContextKind(self):  # noqa: N802 - API QML
        """Le genre « prise » d'un contexte, pour `requestContext`."""
        return sc.KIND_TAKE

    @Property(str, notify=overviewChanged)
    def contextLoadingText(self):  # noqa: N802 - API QML
        """Ce que dit la ligne d'attente pendant la bascule vers une prise
        (« Ouverture de la prise 1 ») ; "" hors bascule ou vers la mire."""
        shown = self._shown_target
        if shown is None or shown.get("kind") != sc.KIND_TAKE:
            return ""
        return OPENING_TAKE_TEXT.format(
            label=self._take_phrase(str(shown.get("pair_id", ""))))

    def requestNextTakeToMeasure(self) -> bool:  # noqa: N802
        """La première prise à mesurer, demandée sans figer l'écran (lot T5).

        Même choix que `openNextTakeToMeasure`, par `requestContext` : la
        page et sa ligne d'attente s'affichent d'abord, l'établi est copié
        ensuite. True : bascule ou vérification des vidéos en cours (la prise
        s'ouvrira à la fin) ; False : rien à ouvrir, ou refus dit par un message.
        """
        chosen = self._take_to_measure()
        if chosen is None:
            return False
        self.requestContext(sc.KIND_TAKE, str(chosen["pairId"]))
        return self.contextLoading or bool(self.checkingPairId)

    @Slot(str, str, result=bool)
    def requestContext(self, kind: str, pairId: str) -> bool:  # noqa: N803
        """Pastille de la barre de session : bascule sans figer l'écran.

        La pastille et le titre passent tout de suite au contexte choisi
        (`activeContext.loading`), la copie des fichiers de l'établi se fait
        hors du fil de l'interface, puis les écrans relisent l'établi. Des
        clics rapprochés ne s'empilent pas : le dernier choisi gagne, et l'état
        final est toujours le même partout (pastille, `activeContext`, paire
        chargée dans Mesure). Les autres gestes gardent `activateTake` et
        `activateCalibration`, synchrones.
        """
        if not self.selectedId:
            self._set_status("Choisissez d'abord une session", NOTICE_WARNING)
            return False
        if kind not in sc.KINDS:
            return False
        if kind == sc.KIND_TAKE and self._pair_index(pairId) < 0:
            self._set_status("Prise introuvable dans cette session", NOTICE_WARNING)
            return False
        target = sc.make_context(self.selectedId, kind, pairId)
        if kind == sc.KIND_TAKE:
            self._default_calibration_on_opening(pairId)
        if self._switching:
            if kind == sc.KIND_TAKE:
                # Clics rapprochés : sans relire de fichier, une prise dont une
                # vidéo est déjà connue pour changée ou absente n'est pas mise
                # en file (D15).
                pair = self._pairs()[self._pair_index(pairId)]
                states = {side: self._side_state(pair, side) for side in ("left", "right")}
                if any(state not in (FILE_SAME,) for state in states.values()):
                    self._set_status(BUSY_SWITCH_TEXT, NOTICE_WARNING)
                    return False
            self._queued_target = (
                None if sc.same_context(target, self._switch_target) else target
            )
            self._shown_target = target
            self._overview_dirty()
            return True
        if sc.same_context(sc.read_active(), target):
            return True
        reason = self._workers_busy() or self._fish_in_progress()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        if kind == sc.KIND_TAKE:
            def begin():
                self._begin_switch(target)
                return True

            return self._open_take_checked(pairId, begin)
        self._begin_switch(target)
        return True

    def _begin_switch(self, target: dict, *, flush: bool = True) -> None:
        """Montre `target` comme actif, puis bascule l'établi à l'image suivante.

        On laisse passer une image pour que la pastille et l'indicateur de
        chargement s'affichent ; ce qui est enregistré d'ici là (fenêtre
        In/Out, synchro) appartient encore à la prise affichée. La copie se
        fait ensuite sur un fil à part (`_run_switch`), établi « en transit ».
        """
        if not self._switching:
            self._build_overview()  # états affichés pendant le chargement
        self._switching = True
        self._switch_target = dict(target)
        self._shown_target = dict(target)
        self._queued_target = None
        self._switch_started = time.perf_counter()
        self._overview_dirty()
        self._after_loading_painted(lambda: self._run_switch(dict(target), flush))

    def _after_loading_painted(self, work) -> None:
        """Lance `work` une fois l'état « chargement » réellement à l'écran.

        Un délai fixe ne suffisait pas : quand l'affichage de l'onglet prend
        plus de 40 ms (première visite de Mesure), la copie de l'établi partait
        avant la première image et l'écran se figeait sans ligne d'attente
        (2,9 s mesurées le 17/12/2026). On attend donc que la fenêtre ait
        présenté des images ; sans fenêtre à l'écran (tests, outils), ou si
        elle n'en présente pas, le délai fixe reste la règle.
        """
        self._paint_gen += 1
        gen = self._paint_gen
        self._paint_work = work
        self._paint_frames = 0
        window = _exposed_quick_window()
        if window is None:
            QTimer.singleShot(LOADING_FIRST_PAINT_MS, lambda: self._loading_painted(gen))
            return
        if self._paint_window is not window:
            self._release_paint_window()
            self._paint_window = window
            window.frameSwapped.connect(self._on_loading_frame)
        window.requestUpdate()
        QTimer.singleShot(LOADING_PAINT_TIMEOUT_MS, lambda: self._loading_painted(gen))

    def _release_paint_window(self) -> None:
        window, self._paint_window = self._paint_window, None
        if window is not None:
            try:
                window.frameSwapped.disconnect(self._on_loading_frame)
            except (RuntimeError, TypeError):  # fenêtre déjà détruite
                pass

    @Slot()
    def _on_loading_frame(self) -> None:
        """Une image de la fenêtre vient d'être présentée (fil de l'interface)."""
        if self._paint_work is None:
            self._release_paint_window()
            return
        self._paint_frames += 1
        if self._paint_frames >= LOADING_PAINT_FRAMES:
            self._loading_painted(self._paint_gen)

    def _loading_painted(self, gen: int) -> None:
        if gen != self._paint_gen or self._paint_work is None:
            return
        work, self._paint_work = self._paint_work, None
        self._release_paint_window()
        work()

    def _run_switch(self, target: dict, flush: bool) -> None:
        """Copie l'établi sur un fil à part, l'écran d'ouverture restant animé.

        Faite sur le fil de l'interface, la copie le figeait 2,6 à 3,6 s sur
        la prise de 12 min (18/12/2026). Tout ce qui se lit en base ou se
        décide (vidéos de la prise, empreinte, refus de ranger) est préparé
        ici ; le fil ne touche que des fichiers. Pendant ce temps l'établi est
        « en transit » (`sc.in_transit`) : Synchronisation et Calibration n'y
        écrivent rien (revue du 28/10/2026), et toute autre bascule attend
        (`_switching`). Le résultat revient par `_switchFilesDone`, avec le
        jeton de cette bascule.
        """
        queued = self._queued_target
        if queued is not None:
            # Un autre contexte a été choisi pendant l'attente : seul le
            # dernier compte, sans copier pour rien le précédent.
            self._queued_target = None
            self._switch_target = dict(queued)
            target = dict(queued)
        # La bascule en cours compte elle-même comme « occupée » : on ne
        # vérifie ici que les autres travaux.
        self._switching = False
        reason = self._workers_busy()
        self._switching = True
        if reason:
            # Un travail a démarré pendant l'attente (détection, calibration) :
            # il écrit l'établi du contexte actuel, on ne bascule pas.
            stale = sc.in_transit()  # écrans restés sur un contexte quitté
            self._end_switching()
            if stale:
                self._reload_workbench_views()
            self._set_status(reason, NOTICE_WARNING)
            self._overview_dirty()
            return
        sync = self._sync_ctrl()
        if sync is not None and flush:
            # Une poignée In/Out lâchée il y a moins de 400 ms doit être rangée.
            sync.flushPending()
        current = sc.read_active()
        refusal = self._workbench_mismatch(current) if current is not None else ""
        videos = self._context_videos(target)
        sha = self._context_calibration_sha(target)
        self._switch_token += 1
        token = self._switch_token

        def work() -> None:
            result: dict = {"target": target, "token": token}
            try:
                result["report"] = sc.switch(
                    target, videos=videos, calibration_sha=sha,
                    verify=lambda _ctx: refusal,
                )
            except Exception as exc:  # noqa: BLE001 - rendu à l'interface
                # Bascule interrompue : on termine ce qui peut l'être plutôt
                # que de laisser un établi marqué « en cours ».
                result["error"] = str(exc)
                try:
                    sc.recover(lambda _ctx: videos, lambda _ctx: sha)
                except Exception as again:  # noqa: BLE001
                    result["recover_error"] = str(again)
            try:
                self._switchFilesDone.emit(result)
            except RuntimeError:  # contrôleur détruit (fermeture)
                sc.set_transit(False)

        sc.set_transit(True)
        # Signature minimale (cible, démon) : des tests remplacent
        # `threading.Thread` par un fil exécuté sur-le-champ.
        self._switch_thread = threading.Thread(target=work, daemon=True)
        self._switch_thread.start()

    def _on_switch_files_done(self, result: dict) -> None:
        """La copie est finie (fil de l'interface). L'établi reste « en
        transit » jusqu'à la relecture des écrans : Synchronisation montre
        encore la prise quittée, rien ne doit s'en écrire dans la nouvelle."""
        if result.get("token") != self._switch_token:
            return  # bascule abandonnée depuis : son résultat ne s'applique plus
        self._switch_thread = None
        if result.get("recover_error"):
            self._logs.append(f"[!] Reprise de l'établi : {result.pop('recover_error')}")
        queued = self._queued_target
        if "error" not in result and queued is not None:
            # Un autre contexte a été choisi pendant la copie : on y va tout
            # de suite, sans relire les écrans pour un contexte déjà quitté.
            self._log_switch_report(result.get("report") or {})
            self._begin_switch(queued, flush=False)
            return
        wait = LOADING_FIRST_PAINT_MS - (time.perf_counter() - self._switch_started) * 1000.0
        if wait > 0:
            QTimer.singleShot(int(wait) + 1, lambda: self._complete_switch(result))
            return
        self._complete_switch(result)

    def _complete_switch(self, result: dict) -> None:
        queued = self._queued_target
        if "error" not in result and queued is not None:
            self._on_switch_files_done(result)
            return
        target = result.get("target") or {}
        if "error" in result:
            self._end_switching()
            self._reload_workbench_views()
            self._set_status(SWITCH_FAILED_TEXT, NOTICE_ERROR, str(result["error"]))
            self._logs.append(f"[!] Établi : {result['error']}")
            self._overview_dirty()
            return
        self._finish_switch_in_turns(target, result.get("report") or {})

    def _end_switching(self) -> None:
        self._switching = False
        self._switch_target = None
        self._queued_target = None
        self._shown_target = None
        sc.set_transit(False)

    def _finish_switch_in_turns(self, target: dict, report: dict) -> None:
        """`_finish_switch`, une relecture par tour de la boucle d'événements.

        Relire d'un trait Synchronisation, Calibration puis Mesure tenait le
        fil de l'interface 350 à 570 ms sous l'écran d'ouverture (18/12/2026).
        La bascule reste « en cours » jusqu'au dernier tour, et l'établi « en
        transit » jusqu'à la relecture de Synchronisation ; un autre contexte
        choisi entre deux tours l'emporte, sans finir de relire celui-ci.
        """
        token = self._switch_token
        self._log_switch_report(report)

        def calibration_view() -> None:
            self._restore_calibration_by_sha(target)
            self._reload_calibration_view()

        def sync_view() -> None:
            # L'établi se lit et s'écrit de nouveau : Synchronisation relit
            # dans ce même tour (rien de la prise quittée ne peut s'y écrire).
            sc.set_transit(False)
            self._reload_sync_view()

        def last() -> None:
            self._end_switching()
            self._after_context_change(reload=False)

        turns = [calibration_view, sync_view, last]

        def run() -> None:
            if token != self._switch_token:
                return  # fermeture : plus rien à relire
            queued = self._queued_target
            if queued is not None:
                # En transit, les écrans montrent encore un contexte quitté :
                # rien d'eux n'est rangé (`flush=False`).
                self._begin_switch(queued, flush=not sc.in_transit())
                return
            turns.pop(0)()
            if turns:
                QTimer.singleShot(0, run)

        run()

    def waitContextLoaded(self, timeout: float = 10.0) -> bool:  # noqa: N802
        """Attend la fin d'une bascule par pastille (tests et captures)."""
        from PySide6.QtCore import QCoreApplication

        end = time.perf_counter() + timeout
        while self._switching and time.perf_counter() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        return not self._switching

    def _session_take_sizes(self, row: dict) -> set[tuple[int, int]]:
        """Tailles d'image des prises d'une session (vidéo gauche) : la sonde
        mémorisée, sinon une lecture rapide des propriétés de la vidéo."""
        sizes: set[tuple[int, int]] = set()
        for pair in row.get("pairs") or []:
            left = str(pair.get("left_path") or "")
            if not left:
                continue
            known, meta = _cached_probe(left)
            if known and meta is not None and meta.width and meta.height:
                sizes.add((int(meta.width), int(meta.height)))
                continue
            try:
                import cv2

                cap = cv2.VideoCapture(left)
                w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                cap.release()
                if w > 0 and h > 0:
                    sizes.add((w, h))
            except Exception:  # noqa: BLE001 - un indice de plus, jamais un blocage
                continue
        return sizes

    def _restore_calibration_by_sha(self, target: dict) -> None:
        """Session ancienne sans calibration rangée : la retrouver par son
        empreinte (en base) parmi les calibrations rangées ailleurs."""
        sid = target.get("session_id", "")
        if sc.has_complete_calibration(sc.calibration_dir(sid)):
            return
        row = self._selected if sid == self.selectedId else {}
        wanted = {str(row.get("calibration_sha256") or "")}
        # D17 : seulement les prises de la calibration 1, jamais celles des
        # calibrations ajoutées (elles ont leur propre rangement).
        wanted.update(str(p.get("calibration_sha256") or "") for p in row.get("pairs") or []
                      if int(p.get("calibration_number", 1) or 0) <= sc.DEFAULT_CALIBRATION)
        wanted.discard("")
        if not wanted:
            return
        try:
            from src.annodb.rectify import load_calibration_profile
        except Exception:  # noqa: BLE001
            return
        # Huitième retour : une prise déplacée dans une nouvelle session garde
        # l'empreinte de la calibration avec laquelle elle a été ouverte. Cette
        # calibration n'est jamais reprise si elle est à un autre format que
        # toutes les prises de la session (« Mettre dans une nouvelle session »
        # la faisait hériter de la mire en 1920 × 1440 de la session d'origine).
        take_sizes = self._session_take_sizes(row)
        for cand in sc.calibration_dirs_with_sha():
            profile = load_calibration_profile(cand, profile="classic")
            if profile is not None and profile.sha256 in wanted:
                sizes = calib_resolution.calibration_sizes(cand)
                if sizes and take_sizes and tuple(sizes[0]) not in take_sizes:
                    self._logs.append(
                        f"Calibration {cand} non reprise : autre format que les prises de la session")
                    continue
                entries = {
                    name: (cand / name if (cand / name).exists() else None)
                    for name in sc.CALIB_SET
                }
                try:
                    sc._replace_dir(sc.calibration_dir(sid), entries)
                    sc.restore_calibration(sid)
                    self._logs.append(f"Calibration de la session retrouvée dans {cand}")
                except OSError as exc:
                    self._logs.append(f"[!] Calibration retrouvée : {exc}")
                return

    def _reload_workbench_views(self) -> None:
        self._reload_sync_view()
        self._reload_calibration_view()

    def _reload_sync_view(self) -> None:
        sync = self._sync_ctrl()
        if sync is not None:
            sync.reloadForContext()

    def _reload_calibration_view(self) -> None:
        calib = self._calib_ctrl()
        ctx = sc.read_active()
        if calib is not None:
            if ctx and ctx.get("kind") == sc.KIND_TAKE:
                # La mire de la calibration que suit la prise (D17).
                number = (self._pair_calibration_number(str(ctx.get("pair_id", "")))
                          if ctx.get("session_id") == self.selectedId else sc.DEFAULT_CALIBRATION)
                mire = sc.read_videos(sc.calibration_dir(ctx["session_id"], number))
            else:
                mire = sc.read_videos(sc.workbench_dir()) if ctx else ("", "")
            calib.reloadForContext(*mire)

    def _after_context_change(self, reload: bool = True) -> None:
        # Aucune calibration ne tourne (la bascule l'aurait refusée) : un
        # lancement mémorisé est périmé.
        self._calibration_owner = ""
        if reload:
            self._reload_workbench_views()
        sync = self._sync_ctrl()
        if sync is not None:
            sync.refreshDerive()
        if self._app is not None and hasattr(self._app, "refreshProjectState"):
            self._app.refreshProjectState()
        self.contextChanged.emit()

    def _store_active(self) -> bool:
        """Range l'établi dans son contexte, s'il le décrit bien (sinon refus)."""
        ctx = sc.read_active()
        if ctx is None:
            return False
        reason = self._workbench_mismatch(ctx)
        if reason:
            self._logs.append(f"[!] Rangement refusé : {reason}")
            return False
        try:
            sc.store(ctx)
        except OSError as exc:
            self._logs.append(f"[!] Rangement de l'établi : {exc}")
            return False
        return True

    # ── Sauvegarde de l'établi d'avant les sessions ───────────────────

    @staticmethod
    def _legacy_backup_label(path: Path) -> str:
        """« Calibration d'avant la mise à jour (27/10) » : tient dans le menu.

        L'heure n'est ajoutée que si une autre sauvegarde porte le même jour.
        """
        def stamp_of(item: Path):
            try:
                return datetime.strptime(
                    item.name[len(sc.LEGACY_BACKUP_PREFIX):], LEGACY_STAMP_FORMAT
                )
            except ValueError:
                return None

        when = stamp_of(path)
        if when is None:
            return LEGACY_CALIBRATION_LABEL
        same_day = any(
            other.name != path.name
            and (other_when := stamp_of(other)) is not None
            and other_when.date() == when.date()
            for other in sc.legacy_backups()
        )
        detail = when.strftime("%d/%m %H:%M" if same_day else "%d/%m")
        return f"{LEGACY_CALIBRATION_LABEL} ({detail})"

    def _legacy_backup_notice(self, path: Path) -> str:
        """Où sont les réglages d'avant les sessions, et comment les reprendre."""
        text = f"Réglages d'avant la mise à jour sauvegardés dans {path}"
        if sc.has_complete_calibration(path):
            text += (
                ". Pour reprendre leur calibration : page Sessions, « Reprendre la "
                f"calibration d'une autre session », puis « {self._legacy_backup_label(path)} »"
            )
        return text

    def _take_notice(self) -> str:
        notice, self._pending_notice = self._pending_notice, ""
        return f". {notice}" if notice else ""

    @Property("QVariantList", notify=moveTargetsChanged)
    def calibrationBackups(self):
        """Calibrations d'avant les sessions, proposées à la reprise."""
        return [
            {"session_id": item.name, "name": self._legacy_backup_label(item), "calibrated": True}
            for item in sc.legacy_backups()
        ]

    def _release_workbench(self, session_id: str) -> None:
        ctx = sc.read_active()
        if ctx is None or ctx.get("session_id") != session_id:
            return
        try:
            sc.release()
        except OSError as exc:
            self._logs.append(f"[!] Établi : {exc}")
            return
        with self.quietLoads():
            self._measure.resetForNewSession()
        self._after_context_change(reload=True)

    def _match_workbench_pair(self) -> str:
        """Prise de la session décrite par le `videos.txt` actuel, ou ""."""
        left, right = sc.read_videos(sc.workbench_dir())
        if not left or not right:
            return ""
        left_n, right_n = self._normalize(left).lower(), self._normalize(right).lower()
        for pair in self._pairs():
            if (
                self._normalize(str(pair.get("left_path", ""))).lower() == left_n
                and self._normalize(str(pair.get("right_path", ""))).lower() == right_n
            ):
                return str(pair.get("pair_id", ""))
        return ""

    def _activate_session(self, session_id: str) -> bool:
        """La session choisie prend l'établi (contexte mémorisé, sinon calibration).

        False : l'établi n'a pas pu changer (il appartient toujours à l'autre
        session).
        """
        if not session_id:
            return True
        current = sc.read_active()
        if current is not None and current.get("session_id") == session_id:
            # Au démarrage : l'établi lui appartient déjà, rien n'est copié.
            if current.get("state") != sc.STATE_READY:
                sc.recover(self._context_videos, self._context_calibration_sha)
                self._after_context_change(reload=True)
            else:
                self._overview_dirty()
            return True
        target = sc.remembered_context(session_id)
        if target is not None and target["kind"] == sc.KIND_TAKE and self._pair_index(
            target["pair_id"]
        ) < 0:
            target = None
        reopen_after_check = ""
        if target is not None and target["kind"] == sc.KIND_TAKE:
            # D15 : la prise mémorisée ne se rouvre tout de suite que si ses
            # vidéos sont, sans relecture, les siennes. Sinon la session
            # s'ouvre d'abord sur sa calibration, puis la prise est vérifiée
            # hors du fil de l'interface et rouverte à la fin (ou refusée,
            # avec la raison).
            pair = self._pairs()[self._pair_index(target["pair_id"])]
            if any(self._side_state(pair, side) != FILE_SAME for side in ("left", "right")):
                reopen_after_check = str(target["pair_id"])
                target = None
        if target is None and current is None and not sc.session_dir(session_id).exists():
            # Migration douce : l'établi de la version précédente devient la
            # prise qu'il décrit, s'il en décrit une de cette session.
            pair_id = self._match_workbench_pair()
            if pair_id:
                ctx = sc.make_context(session_id, sc.KIND_TAKE, pair_id)
                try:
                    sc.adopt(ctx)
                except OSError as exc:
                    self._logs.append(f"[!] Établi : {exc}")
                    return False
                self._logs.append(
                    f"Établi repris comme {self._take_phrase(pair_id)} "
                    f"de « {self.selectedName} »"
                )
                self._after_context_change(reload=True)
                return True
        if target is None:
            target = sc.make_context(session_id, sc.KIND_CALIBRATION)
        if not self._switch_context(target):
            return False
        if reopen_after_check:
            take = sc.make_context(session_id, sc.KIND_TAKE, reopen_after_check)
            self._logs.append(
                f"{self._take_label(reopen_after_check)} : vérification de ses vidéos avant de la rouvrir"
            )
            self._open_take_checked(
                reopen_after_check,
                lambda: sc.same_context(sc.read_active(), take) or self._switch_context(take),
            )
        return True

    # ── changer de contexte (gestes) ──────────────────────────────────

    @Slot(result=bool)
    def activateCalibration(self) -> bool:
        """La calibration en cours : celle qui est ouverte, celle de la prise
        ouverte, sinon la 1 (D17)."""
        return self.activateCalibrationNumber(self._current_calibration_number())

    @Slot(int, result=bool)
    def activateCalibrationNumber(self, number: int) -> bool:  # noqa: N802 - API QML
        """Ouvre la calibration `number` de la session (D17 ; 1 par défaut)."""
        if not self.selectedId:
            self._set_status("Choisissez d'abord une session", NOTICE_WARNING)
            return False
        target = sc.make_context(self.selectedId, sc.KIND_CALIBRATION, number=number)
        if sc.same_context(sc.read_active(), target):
            return True
        return self._switch_context(target)

    def _current_calibration_number(self) -> int:
        ctx = sc.read_active()
        if ctx is None or ctx.get("session_id") != self.selectedId:
            return sc.DEFAULT_CALIBRATION
        if ctx.get("kind") == sc.KIND_CALIBRATION:
            return sc.calibration_number(ctx)
        return self._pair_calibration_number(str(ctx.get("pair_id", "")))

    def _pair_calibration_number(self, pair_id: str) -> int:
        """Numéro de la calibration que suit la prise (1 si inconnue)."""
        idx = self._pair_index(pair_id)
        number = int(self._pairs()[idx].get("calibration_number") or 0) if idx >= 0 else 0
        return number if number >= sc.DEFAULT_CALIBRATION else sc.DEFAULT_CALIBRATION

    def _slots(self) -> list[dict]:
        """Calibrations de la session choisie, en base (la 1 d'abord)."""
        return list(self._selected.get("calibrations") or [])

    # ── D17 : ajouter, retirer, choisir une calibration ────────────────

    @Slot()
    def prepareNewCalibration(self) -> None:  # noqa: N802 - API QML
        """Fenêtre Importer ouverte par « Ajouter une calibration » : la
        prochaine mire importée crée la calibration suivante (2, 3...)."""
        self._new_calibration_pending = True

    @Slot()
    def cancelNewCalibration(self) -> None:  # noqa: N802 - API QML
        """Fenêtre Importer fermée : rien n'a été créé."""
        self._new_calibration_pending = False

    def _create_calibration_slot(self) -> int:
        """Crée la calibration suivante de la session ; son numéro, 0 si refus."""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            number = int(fa.add_session_calibration(self.selectedId))
        except Exception as exc:  # noqa: BLE001 - dit à l'écran
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Calibration ajoutée : {exc}")
            return 0
        self.refresh()
        return number

    @Slot(int, result=bool)
    def removeCalibration(self, number: int) -> bool:  # noqa: N802 - API QML
        """Retire une calibration ajoutée qu'aucune prise ne suit. Son dossier
        reste sur le disque (rien n'est effacé)."""
        if not self.selectedId or int(number) <= sc.DEFAULT_CALIBRATION:
            return False
        reason = self._workers_busy()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        active = sc.read_active()
        if (active and active.get("session_id") == self.selectedId
                and active.get("kind") == sc.KIND_CALIBRATION
                and sc.calibration_number(active) == int(number)
                and not self._switch_context(sc.make_context(self.selectedId, sc.KIND_CALIBRATION))):
            return False
        try:
            import fish_annotate as fa

            self._ensure_fv()
            fa.remove_session_calibration(self.selectedId, int(number))
        except ValueError as exc:
            self._set_status(str(exc), NOTICE_WARNING)
            return False
        except Exception as exc:  # noqa: BLE001
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Retrait de calibration : {exc}")
            return False
        self.refresh()
        self._overview_dirty()
        self._set_status(CALIBRATION_REMOVED_TEXT.format(label=CALIBRATION_LABEL.format(number=number)),
                         NOTICE_SUCCESS)
        self._logs.append(self._status)
        return True

    @Slot(str, int, result=bool)
    def setTakeCalibration(self, pairId: str, number: int) -> bool:  # noqa: N802,N803 - API QML
        """Menu « ⋯ » d'une prise : elle suit la calibration `number`.

        Seulement tant qu'elle n'a aucune mesure (une mesure ne change jamais
        en silence) ; la prise ouverte reprend tout de suite cette calibration
        sur l'établi et dans Mesure.
        """
        if self._pair_index(pairId) < 0:
            self._set_status("Prise introuvable dans cette session", NOTICE_WARNING)
            return False
        slot = next((s for s in self._slots() if int(s.get("number") or 0) == int(number)), None)
        label = CALIBRATION_LABEL.format(number=int(number)).lower()
        if slot is None or not slot.get("calibration_id"):
            self._set_status(CALIBRATION_NOT_READY_TEXT.format(label=label), NOTICE_WARNING)
            return False
        reason = self._workers_busy() or self._fish_in_progress()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        take = self._take_label(pairId)
        try:
            import fish_annotate as fa

            self._ensure_fv()
            fa.set_take_calibration(pairId, str(slot["calibration_id"]))
        except ValueError as exc:
            self._set_status(str(exc).replace("Prise mesurée", take, 1), NOTICE_WARNING)
            return False
        except Exception as exc:  # noqa: BLE001
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Calibration de la prise : {exc}")
            return False
        sc.remember_calibration(self.selectedId, int(number))
        self.refresh()
        self._reload_take_calibration(pairId)
        self._overview_dirty()
        self._set_status(TAKE_CALIBRATION_SET_TEXT.format(take=take, label=label), NOTICE_SUCCESS)
        self._logs.append(self._status)
        return True

    def _reload_take_calibration(self, pair_id: str) -> None:
        """La prise ouverte a changé de calibration : l'établi et Mesure la reprennent."""
        active = sc.read_active()
        if not (active and active.get("kind") == sc.KIND_TAKE and active.get("pair_id") == pair_id):
            return
        try:
            sc.restore_calibration(self.selectedId, self._context_calibration_sha(active))
        except OSError as exc:
            self._logs.append(f"[!] Calibration de la prise : {exc}")
            return
        self._reload_workbench_views()
        try:
            self._measure.loadCalibration()
        except Exception as exc:  # noqa: BLE001
            self._logs.append(f"[!] Mesure : {exc}")
        if self._app is not None and hasattr(self._app, "refreshProjectState"):
            self._app.refreshProjectState()

    def _apply_default_calibration(self, pair_ids: list[str] | None = None, *,
                                   force: bool = False) -> None:
        """Lot G : une prise sans longueur prend la dernière calibration
        choisie ou calculée dans la session (`sc.last_calibration`, sinon la
        plus récente). ``force`` : même si la sienne est calculée (prises qui
        viennent d'être ajoutées). Une prise qui a des longueurs garde la sienne."""
        if not self._db_ok or not self.selectedId:
            return
        slots = [s for s in self._slots() if s.get("calibration_id")]
        last = sc.last_calibration(self.selectedId)
        slot = next((s for s in slots if int(s.get("number") or 0) == last), slots[-1] if slots else None)
        if slot is None:
            return
        computed = {str(s["calibration_id"]) for s in slots}
        import fish_annotate as fa

        changed = []
        for pair in self._pairs():
            pair_id = str(pair.get("pair_id", ""))
            own = str(pair.get("calibration_id") or "")
            if (pair_ids is not None and pair_id not in pair_ids) or own == str(slot["calibration_id"]):
                continue
            if own in computed and not force:
                continue
            try:
                fa.set_take_calibration(pair_id, str(slot["calibration_id"]))
            except ValueError:
                continue
            changed.append(pair_id)
        if changed:
            self.refresh()
            for pair_id in changed:
                self._reload_take_calibration(pair_id)
            self._overview_dirty()

    def _default_calibration_on_opening(self, pair_id: str) -> None:
        """À l'ouverture d'une prise, après les contrôles d'occupation : un
        calcul en cours ou un poisson en cours refuse la bascule, la prise
        garde alors sa calibration."""
        if not (self._workers_busy() or self._fish_in_progress()):
            self._apply_default_calibration([pair_id])

    @Slot(str, result=bool)
    def activateTake(self, pairId: str) -> bool:  # noqa: N803
        """Ouvre une prise, si ses deux vidéos sont bien les siennes (D15).

        False : prise refusée (vidéo changée, introuvable, pas encore sur ce
        PC : un message le dit), ou vérification en cours hors du fil de
        l'interface, la prise s'ouvrant à sa fin si tout concorde.
        """
        if not self.selectedId:
            self._set_status("Choisissez d'abord une session", NOTICE_WARNING)
            return False
        if self._pair_index(pairId) < 0:
            self._set_status("Prise introuvable dans cette session", NOTICE_WARNING)
            return False
        target = sc.make_context(self.selectedId, sc.KIND_TAKE, pairId)
        if sc.same_context(sc.read_active(), target):
            # Prise déjà active mais pas à l'écran (ouverture échouée) :
            # recliquer sa pastille relance l'ouverture (E11).
            reopen = getattr(self._app, "loadMeasureFallback", None)
            if callable(reopen) and self._current_page() == _pages().PAGE_MEASURE:
                reopen()
            return True
        self._default_calibration_on_opening(pairId)
        return self._open_take_checked(pairId, lambda: self._switch_context(target))

    @Slot(str, int, result=bool)
    def openTakeOnPage(self, pairId: str, page: int) -> bool:  # noqa: N802,N803 - API QML
        """Ouvre une prise puis affiche `page`, même après une vérification.

        True : la prise est ouverte et la page affichée. False : refus (dit
        par un message) ou vérification en cours (``checkingPairId`` la
        nomme) ; dans ce dernier cas la page change toute seule à la fin si
        les vidéos sont les bonnes, sinon un message dit pourquoi.
        """
        if not self.selectedId:
            self._set_status("Choisissez d'abord une session", NOTICE_WARNING)
            return False
        if self._pair_index(pairId) < 0:
            self._set_status("Prise introuvable dans cette session", NOTICE_WARNING)
            return False
        self._default_calibration_on_opening(pairId)
        target = sc.make_context(self.selectedId, sc.KIND_TAKE, pairId)

        def go() -> bool:
            return self._show_take(target, int(page))

        if sc.same_context(sc.read_active(), target):
            return go()
        return self._open_take_checked(pairId, go)

    @Property(str, notify=checkingChanged)
    def checkingPairId(self):  # noqa: N802 - API QML
        """Prise dont les vidéos sont en cours de vérification ("" sinon)."""
        pending = self._verify_pending
        return str(pending.get("pair_id") or "") if pending else ""

    # ── D15 : une prise ne s'ouvre que sur ses propres vidéos ──────────

    @staticmethod
    def _stat_key(path: str) -> tuple | None:
        try:
            st = Path(path).stat()
        except OSError:
            return None
        return int(st.st_size), int(st.st_mtime_ns)

    def _side_state(self, pair: dict, side: str) -> str:
        """État d'une vidéo de prise : celui de la base (`stat`), ou le verdict
        d'une relecture tant que le fichier n'a pas bougé depuis."""
        state = str(pair.get(f"{side}_state") or "")
        if not state:
            # Ligne sans état (base d'avant, faux contrôleur de test).
            state = FILE_SAME if pair.get(f"{side}_available") else FILE_MISSING
        media_id = str(pair.get(f"{side}_media_id") or "")
        memo = self._verdicts.get(media_id)
        if memo is not None and state in (FILE_SAME, FILE_UNVERIFIED):
            if memo[0] == self._stat_key(str(pair.get(f"{side}_path") or "")):
                return str(memo[1])
        return state

    def _remember_verdict(self, item: dict) -> None:
        media_id = str(item.get("media_id") or "")
        if not media_id:
            return
        state = str(item.get("state") or "")
        if state in (FILE_SAME, FILE_UNVERIFIED, FILE_MISSING, ""):
            self._verdicts.pop(media_id, None)
            return
        self._verdicts[media_id] = (self._stat_key(str(item.get("path") or "")), state)

    def _take_refusal(self, pair_id: str, states: dict, sides: dict) -> str:
        """Pourquoi la prise ne s'ouvre pas ("" = elle peut s'ouvrir)."""
        label = self._take_label(pair_id)
        for wanted in (FILE_CHANGED, FILE_CLOUD, FILE_MISSING):
            for side in ("left", "right"):
                if states.get(side) != wanted:
                    continue
                info = sides.get(side) or {}
                name = str(info.get("name") or Path(str(info.get("path") or "")).name)
                if wanted == FILE_CHANGED:
                    return TAKE_CHANGED_TEXT.format(label=label, name=name)
                if wanted == FILE_CLOUD:
                    return f"{label} : {cloud_only_text(name)}"
                return TAKE_MISSING_TEXT.format(label=label, name=name)
        return ""

    def _refuse_take(self, text: str) -> None:
        """La prise ne s'ouvre pas : on le dit, et la page Sessions montre « Relier… »."""
        self._overview_dirty()
        self._set_status(text, NOTICE_WARNING)
        self._logs.append(f"[!] {text}")
        if self._current_page() not in (-1, _pages().PAGE_SESSIONS):
            self._go_to_page(_pages().PAGE_SESSIONS)

    def _open_take_checked(self, pair_id: str, proceed) -> bool:
        """`proceed()` seulement si les deux vidéos de la prise sont les siennes.

        Taille et date inchangées depuis le dernier calcul d'empreinte :
        `proceed()` tout de suite (un `stat` par vidéo). Taille différente :
        « vidéo changée », refus immédiat. Date changée, vidéo jamais
        vérifiée ou fichier absent : l'empreinte rapide est relue, et la
        vidéo absente cherchée près de la session, hors du fil de
        l'interface ; la prise s'ouvre à la fin si tout concorde. Rend ce que
        rend `proceed()`, False sinon.
        """
        if not self._db_ok:
            return bool(proceed())
        if self._verify_pending is not None:
            self._set_status(
                TAKE_CHECKING_TEXT.format(label=self._take_phrase(self._verify_pending["pair_id"])),
                NOTICE_INFO,
            )
            return False
        try:
            import fish_annotate as fa

            self._ensure_fv()
            status = fa.take_media_status(pair_id)
        except Exception as exc:  # noqa: BLE001 - la base répond mal : on ne bloque pas
            self._logs.append(f"[!] Vidéos de la prise : {exc}")
            return bool(proceed())
        if not status:
            return bool(proceed())
        sides = {side: status.get(side) or {} for side in ("left", "right")}
        states = {}
        for side, info in sides.items():
            state = str(info.get("state") or FILE_MISSING)
            memo = self._verdicts.get(str(info.get("media_id") or ""))
            if memo is not None and state in (FILE_SAME, FILE_UNVERIFIED) and memo[0] == self._stat_key(
                str(info.get("path") or "")
            ):
                state = str(memo[1])
            states[side] = state
        if all(state == FILE_SAME for state in states.values()):
            return bool(proceed())
        if FILE_CHANGED in states.values() or FILE_CLOUD in states.values():
            for info, state in ((sides[s], states[s]) for s in sides):
                self._remember_verdict(dict(info, state=state))
            self._refuse_take(self._take_refusal(pair_id, states, sides))
            return False
        reason = self._workers_busy()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        pending = {"pair_id": pair_id, "proceed": proceed,
                   "session_id": self.selectedId, "result": False,
                   # Dits si la session change pendant la vérification.
                   "label": self._take_label(pair_id), "session_name": self.selectedName}
        self._verify_pending = pending
        self.checkingChanged.emit()
        self._set_busy(True, TAKE_CHECKING_TEXT.format(label=self._take_phrase(pair_id)))
        self._set_status(TAKE_CHECKING_TEXT.format(label=self._take_phrase(pair_id)), NOTICE_INFO)

        def worker():
            try:
                import fish_annotate as fa

                result = fa.verify_take_media(pair_id, search=True)
            except Exception as exc:  # noqa: BLE001 - rendu à l'interface
                result = {"pair_id": pair_id, "ok": False, "error": str(exc)}
            try:
                self._takeVerified.emit(result)
            except RuntimeError:
                pass  # contrôleur détruit entre-temps

        threading.Thread(target=worker, daemon=True).start()
        # Fil remplacé par un appel direct (tests) : déjà fini.
        return bool(pending["result"]) if self._verify_pending is None else False

    def waitTakeVerified(self, timeout: float = 10.0) -> bool:  # noqa: N802
        """Attend la fin d'une vérification de prise (tests et captures)."""
        from PySide6.QtCore import QCoreApplication

        end = time.perf_counter() + timeout
        while self._verify_pending is not None and time.perf_counter() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        return self._verify_pending is None

    def _finish_take_verify(self, result: dict) -> None:
        pending, self._verify_pending = self._verify_pending, None
        self.checkingChanged.emit()
        self._set_busy(False)
        if result.get("error"):
            self._set_status(SWITCH_FAILED_TEXT, NOTICE_ERROR, str(result["error"]))
            self._logs.append(f"[!] Vérification de la prise : {result['error']}")
            return
        session_id = str(result.get("session_id") or "")
        pair_id = str(result.get("pair_id") or "")
        sides = {side: dict(result.get(side) or {}) for side in ("left", "right")}
        mapping = {}
        for side, info in sides.items():
            self._remember_verdict(info)
            if info.get("relinked_from"):
                mapping[str(info["relinked_from"])] = str(info.get("path", ""))
                text = TAKE_RELINKED_TEXT.format(name=info.get("name", ""), path=info.get("path", ""))
                self._logs.append(text)
        if result.get("prove"):
            self._queue_proofs(list(result["prove"]))
        if mapping:
            # Chemin réécrit (empreinte identique) : la base, les `videos.txt`
            # rangés et les écrans suivent.
            self.applyRelinkedPaths(session_id, mapping)
        else:
            self._overview_dirty()
        if pending is None:
            return
        if pending.get("session_id") != self.selectedId:
            # La session a changé pendant la lecture des empreintes : la prise
            # de l'autre session ne s'ouvre pas, et on le dit (relecture du
            # 29/11/2026 : l'abandon était silencieux).
            self._set_status(
                TAKE_VERIFY_LEFT_TEXT.format(
                    label=pending.get("label") or "La prise",
                    session=pending.get("session_name") or "la session précédente",
                ),
                NOTICE_INFO,
            )
            return
        if result.get("ok"):
            if mapping:
                self._set_status(
                    " ; ".join(
                        TAKE_RELINKED_TEXT.format(name=info.get("name", ""), path=info.get("path", ""))
                        for info in sides.values() if info.get("relinked_from")
                    ),
                    NOTICE_INFO,
                )
            pending["result"] = bool(pending["proceed"]())
            return
        states = {side: str(info.get("state") or FILE_MISSING) for side, info in sides.items()}
        self._refuse_take(self._take_refusal(pair_id, states, sides) or SWITCH_FAILED_TEXT)

    # ── Preuve par l'empreinte complète, en tâche de fond ──────────────

    def _queue_proofs(self, media_ids: list[str]) -> None:
        for media_id in media_ids:
            if media_id and media_id not in self._proof_queue:
                self._proof_queue.append(media_id)
        if self._proof_thread is not None and self._proof_thread.is_alive():
            return
        queue_ids, self._proof_queue = list(self._proof_queue), []
        if not queue_ids:
            return

        def worker():
            try:
                import fish_annotate as fa

                verdicts = fa.prove_media_files(queue_ids)
            except Exception as exc:  # noqa: BLE001
                verdicts = {"error": str(exc)}
            try:
                self._proofDone.emit(verdicts)
            except RuntimeError:
                pass

        self._proof_thread = threading.Thread(target=worker, daemon=True)
        self._proof_thread.start()

    def waitProofs(self, timeout: float = 60.0) -> bool:  # noqa: N802
        """Attend la fin des preuves en cours (tests, fermeture)."""
        from PySide6.QtCore import QCoreApplication

        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            thread = self._proof_thread
            if (thread is None or not thread.is_alive()) and not self._proof_queue:
                QCoreApplication.processEvents()
                return True
            QCoreApplication.processEvents()
            time.sleep(0.01)
        return False

    def _finish_proof(self, verdicts: dict) -> None:
        self._proof_thread = None
        if verdicts.get("error"):
            self._logs.append(f"[!] Empreinte complète : {verdicts['error']}")
        different = [media_id for media_id, verdict in verdicts.items() if verdict == "different"]
        if different:
            # Les 12 Mo lus concordaient, le fichier entier non : la vidéo
            # sera relue et dite « changée » à sa prochaine ouverture.
            self._logs.append(
                f"[!] Empreinte complète différente pour {len(different)} vidéo(s) : "
                "elles seront vérifiées à leur prochaine ouverture"
            )
            self.refresh()
        if self._proof_queue:
            self._queue_proofs([])

    def _ensure_calibration_context(self) -> bool:
        """Accroche Calibration : choisir une mire, calibrer, importer.

        Mémorise la session du contexte qui lance : c'est elle qui recevra la
        calibration, même si la sélection a bougé entre-temps.
        """
        if sc.in_transit():
            # L'établi change de prise : rien ne s'y calcule ni ne s'y importe.
            self._set_status(BUSY_SWITCH_TEXT, NOTICE_WARNING)
            return False
        ctx = sc.read_active()
        if self.selectedId and ctx is not None and ctx.get("kind") != sc.KIND_CALIBRATION:
            if not self.activateCalibration():
                return False
            ctx = sc.read_active()
        self._calibration_owner = str(ctx.get("session_id", "")) if ctx else ""
        return True

    def _calibration_session(self) -> str:
        """Session qui reçoit la calibration terminée ("" = aucune).

        Celle qui l'a lancée ; l'établi doit toujours lui appartenir (les
        bascules sont refusées pendant une calibration).
        """
        ctx = sc.read_active()
        owner = self._calibration_owner or (
            str(ctx.get("session_id", "")) if ctx and ctx.get("session_id") == self.selectedId else ""
        )
        if not owner:
            return ""
        if ctx is None or ctx.get("session_id") != owner:
            self._logs.append(
                "[!] Calibration non rattachée : l'établi n'appartient plus à la session qui l'a lancée"
            )
            return ""
        return owner

    def activeContextKind(self) -> str:
        ctx = sc.read_active()
        if ctx is None or not self.selectedId or ctx.get("session_id") != self.selectedId:
            return ""
        return str(ctx.get("kind", ""))

    # ── Synchronisation ───────────────────────────────────────────────

    def _before_sync_pick(self, left: bool = True, path: str = "") -> bool:
        """Avant qu'un sélecteur de Sync ne touche l'établi ; False = refus.

        Refus pendant une attache, une synchro ou une calibration (l'établi
        changerait sous leurs pieds), et sur une prise mesurée : ses vidéos ne
        se remplacent pas, on ajoute les vidéos du site à la place.
        """
        if not self.selectedId:
            # Sans session, aucun import : on mène à « Nouvelle session ».
            self.requestNewSession()
            return False
        reason = self._workers_busy()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        ctx = sc.read_active()
        if ctx is None or ctx.get("kind") != sc.KIND_TAKE:
            return True
        block = self._replacement_block(ctx.get("pair_id", ""), left, path)
        if block:
            self._set_status(block.replace("Cette prise", self._take_label(ctx["pair_id"]), 1), NOTICE_WARNING)
            self._logs.append(f"[!] {self._status}")
            return False
        if ctx.get("state") != sc.STATE_READY:
            return True
        self._store_active()
        sc.mark_pending()
        return True

    def _replacement_block(self, pair_id: str, left: bool, path: str) -> str:
        """Message de refus si choisir `path` remplacerait une prise mesurée."""
        if not self._db_ok or not pair_id:
            return ""
        current = self._context_videos(sc.make_context(self.selectedId, sc.KIND_TAKE, pair_id))
        same = current[0 if left else 1]
        if path and same and self._normalize(path).lower() == self._normalize(same).lower():
            return ""
        try:
            import fish_annotate as fa

            self._ensure_fv()
            return fa.pair_replacement_block(pair_id)
        except Exception as exc:  # noqa: BLE001 - le contrôle ne bloque jamais Sync
            self._logs.append(f"[!] Prise mesurée ? {exc}")
            return ""

    def _restore_after_pick(self) -> None:
        """Paire refusée : la prise retrouve son établi rangé avant le choix."""
        ctx = sc.read_active()
        if ctx is None or ctx.get("state") == sc.STATE_READY:
            return
        self._switch_context(
            sc.make_context(ctx["session_id"], ctx["kind"], ctx.get("pair_id", "")),
            store_outgoing=False, load_incoming=True,
        )

    def _start_session_if_due(self, session_id: str) -> bool:
        """Premier travail réel sur une session du jour : « En cours ».

        Charger les vidéos de la mire ou ajouter une prise, c'est commencer la
        session ; si sa date est aujourd'hui ou passée, elle ne reste pas
        classée « À venir ». True si le statut a changé.
        """
        if not session_id or not self._db_ok:
            return False
        idx = self._sessions.index_of(session_id)
        row = self._sessions.row_at(idx) if idx >= 0 else None
        if not row:
            return False
        try:
            from src.annodb.sessions import STATUS_ACTIVE, is_due_to_start

            # Statut en base : l'affichage range déjà une sortie passée « En cours ».
            stored = row.get("db_status", row.get("status"))
            if not is_due_to_start(stored, row.get("session_date")):
                return False
            import fish_annotate as fa

            self._ensure_fv()
            fa.update_session(session_id, status=STATUS_ACTIVE)
        except Exception as exc:  # noqa: BLE001 - le statut ne bloque jamais le travail
            self._logs.append(f"[!] Statut de la session : {exc}")
            return False
        self.refresh()
        return True

    def _on_sync_pair_picked(self, left: str, right: str) -> None:
        ctx = sc.read_active()
        if ctx is None or ctx.get("kind") != sc.KIND_TAKE:
            # Contexte calibration : ce sont les vidéos de la mire (D1). Les
            # charger, c'est commencer la session.
            if ctx is not None and ctx.get("kind") == sc.KIND_CALIBRATION:
                self._start_session_if_due(str(ctx.get("session_id", "")))
            return
        sync = self._sync_ctrl()
        both = sync is None or not hasattr(sync, "picked_both_sides") or sync.picked_both_sides()
        if not both and not self._any_known_video(left, right, ctx):
            # Une seule vidéo libre choisie : la prise n'est remplacée qu'une
            # fois les deux vidéos choisies (rien n'est écrit en base).
            missing = "droite" if sync is not None and "left" in sync.picked_sides() else "gauche"
            self._set_status(
                f"Choisissez aussi la vidéo {missing} : la "
                f"{self._take_phrase(ctx['pair_id'])} prendra les deux nouvelles vidéos",
                NOTICE_INFO,
            )
            return
        if sync is not None and hasattr(sync, "clear_picked_sides"):
            sync.clear_picked_sides()
        self._join_loaded(
            follow=True, left=left, right=right, origin="sync",
            replace_pair_id=str(ctx.get("pair_id", "")),
        )

    def _any_known_video(self, left: str, right: str, ctx: dict) -> bool:
        """Une des vidéos choisies est-elle déjà rangée ailleurs que dans la prise ?"""
        current = {
            self._normalize(p).lower() for p in self._context_videos(ctx) if p
        }
        for path in (left, right):
            if not path or self._normalize(path).lower() in current:
                continue
            if self._owner_by_path(path):
                return True
        return False

    @Slot(str, str)
    def onSyncApplied(self, left: str, right: str):
        """Synchro enregistrée sur l'établi : la prise active la fige en base."""
        ctx = sc.read_active()
        if ctx is None or not self.selectedId or ctx.get("session_id") != self.selectedId:
            self.refreezePairOffset(left, right)
            return
        if not self._store_active():
            self._set_status(
                "Synchro non enregistrée dans la prise : les vidéos ouvertes ne sont pas les siennes",
                NOTICE_WARNING,
            )
            return
        sync = self._sync_ctrl()
        derived = None
        if ctx.get("kind") == sc.KIND_TAKE:
            derived = sync.applying_derived() if hasattr(sync, "applying_derived") else None
            try:
                if derived:
                    # Déduite des durées : enregistrée, mais « à vérifier ».
                    sc.mark_derived_sync(ctx, derived.get("delta", 0), derived.get("source_label", ""))
                else:
                    sc.clear_derived_sync(ctx)
            except OSError as exc:
                self._logs.append(f"[!] Synchro déduite : {exc}")
        if ctx.get("kind") == sc.KIND_TAKE and self._db_ok:
            frames = sc.read_sync_frames(sc.workbench_dir())
            offset = sc.timeline_offset_from_sync(*frames) if frames else None
            delta = int(frames[1]) - int(frames[0]) if frames else None
            try:
                import fish_annotate as fa

                self._ensure_fv()
                fa.set_pair_frame_offset(ctx["pair_id"], offset, delta)
            except Exception as exc:  # noqa: BLE001
                self._logs.append(f"[!] Synchro de la prise : {exc}")
            self.refresh()
            if self._data is not None:
                self._data._frame_offset_cached = False
        if ctx.get("kind") == sc.KIND_CALIBRATION and self._db_ok:
            # La mire resynchronisée : la prise faite des mêmes vidéos suit
            # (même fichier, même décalage), sans seconde synchronisation.
            mire_take = self._mire_take()
            if mire_take is not None:
                try:
                    self._seed_mire_take(str(mire_take.get("pair_id", "")),
                                         str(mire_take.get("left_path") or ""),
                                         str(mire_take.get("right_path") or ""))
                    self.refresh()
                except Exception as exc:  # noqa: BLE001
                    self._logs.append(f"[!] Synchro de la prise de la mire : {exc}")
        self._overview_dirty()
        sync = self._sync_ctrl()
        if sync is not None:
            sync.refreshDerive()
        self._say_sync_saved(ctx, derived)

    def _say_sync_saved(self, ctx: dict, derived: dict | None) -> None:
        """Synchro enregistrée : le dire, avec le décalage retenu."""
        frames = sc.read_sync_frames(sc.workbench_dir())
        offset = ""
        if frames is not None:
            delta = int(frames[1] - frames[0])
            offset = f" ({format_offset(delta)})"
        if ctx.get("kind") == sc.KIND_TAKE:
            what = self._take_phrase(ctx.get("pair_id", ""))
        else:
            what = "mire"
        if derived:
            self._set_status(
                f"Décalage de la {what} repris de {derived.get('source_label', 'la prise précédente')}"
                f"{offset} : vérifiez-le sur les vidéos, puis « Valider le décalage »",
                NOTICE_INFO,
            )
        else:
            self._set_status(f"Synchro de la {what} enregistrée{offset}", NOTICE_SUCCESS)

    @Property(int, notify=overviewChanged)
    def activeTakeMeasures(self):  # noqa: N802 - API QML
        """Mesures et observations de la prise active (0 hors prise)."""
        ctx = sc.read_active()
        if ctx is None or ctx.get("kind") != sc.KIND_TAKE or ctx.get("session_id") != self.selectedId:
            return 0
        idx = self._pair_index(ctx.get("pair_id", ""))
        if idx < 0:
            return 0
        pair = self._pairs()[idx]
        return int(pair.get("measurement_count", 0) or 0) + int(pair.get("observation_count", 0) or 0)

    @Slot(result="QVariantMap")
    def resyncPreview(self) -> dict:  # noqa: N802 - API QML
        """Confirmation avant de resynchroniser une prise déjà mesurée (cas 16).

        ``needed`` faux : rien à confirmer (mire, prise sans mesure).
        """
        ctx = sc.read_active()
        measures = self.activeTakeMeasures
        if not measures or ctx is None:
            return {"needed": False}
        idx = self._pair_index(ctx.get("pair_id", ""))
        pair = self._pairs()[idx]
        label = self._take_label(ctx.get("pair_id", ""))
        frames = sc.read_sync_frames(sc.source_dir(ctx))
        current = ""
        if frames is not None:
            delta = int(frames[1] - frames[0])
            current = f" ({format_offset(delta)})"
        count = int(pair.get("measurement_count", 0) or 0)
        word = "mesure" if count else "observation"
        count = count or int(pair.get("observation_count", 0) or 0)
        kept = (
            f"Les {_plural(count, word)} déjà faites sur cette prise ne changent pas"
            if count > 1 else f"La {word} déjà faite sur cette prise ne change pas"
        )
        return {
            "needed": True,
            "title": f"Resynchroniser la {label.lower()} ?",
            "text": (
                f"Le décalage enregistré{current} sera remplacé par celui de la nouvelle "
                f"synchro. {kept} : seul le décalage est réécrit."
            ),
            "keep": "Les vidéos et la calibration de la prise ne changent pas.",
            "action": "Resynchroniser",
        }

    def _derive_info(self) -> dict | None:
        """Synchro de la prise active déduite de la prise précédente."""
        ctx = sc.read_active()
        if ctx is None or ctx.get("kind") != sc.KIND_TAKE:
            return None
        if ctx.get("session_id") != self.selectedId:
            return None
        idx = self._pair_index(ctx["pair_id"])
        if idx <= 0:
            return None
        previous = self._pairs()[idx - 1]
        prev_ctx = sc.make_context(ctx["session_id"], sc.KIND_TAKE, previous.get("pair_id", ""))
        frames = sc.read_sync_frames(sc.source_dir(prev_ctx))
        if frames is None:
            return None
        left_path = str(previous.get("left_path") or "")
        right_path = str(previous.get("right_path") or "")
        here = self._pairs()[idx]
        if not sc.takes_follow(left_path, right_path,
                               str(here.get("left_path") or ""),
                               str(here.get("right_path") or "")):
            return None
        left_meta = _probe(left_path)
        right_meta = _probe(right_path)
        if left_meta is None or right_meta is None:
            return None
        # Une image d'écart à la fin d'une prise décale toute la suivante :
        # l'en-tête (approximatif) ne suffit pas, on compte exactement.
        left_count = exact_frame_count(left_path, left_meta.frame_count)
        right_count = exact_frame_count(right_path, right_meta.frame_count)
        if left_count <= 0 or right_count <= 0:
            return None
        delta = sc.derive_sync_delta(frames[1] - frames[0], left_count, right_count)
        marker = sc.derived_sync(ctx)
        current = sc.read_sync_frames(sc.workbench_dir())
        pending = bool(
            marker is not None
            and current is not None
            and int(marker.get("delta", 0)) == int(delta)
            and current[1] - current[0] == int(delta)
        )
        return {"delta": int(delta), "source_label": f"la prise {self._pair_number(previous)}",
                "pending": pending}

    # ── Calibration ───────────────────────────────────────────────────

    @staticmethod
    def _numbers_text(numbers: list[int]) -> str:
        """« 2 », « 2 et 3 », « 2, 3 et 4 »."""
        items = [str(n) for n in numbers]
        if len(items) <= 1:
            return "".join(items)
        return f"{', '.join(items[:-1])} et {items[-1]}"

    @staticmethod
    def _pair_keeps_calibration(pair: dict) -> bool:
        """Règle de `set_session_calibration` : une prise déjà mesurée garde la sienne."""
        measured = int(pair.get("observation_count", 0) or 0) or int(pair.get("track_count", 0) or 0)
        return bool(pair.get("calibration_id") or pair.get("calibration_sha256")) and bool(measured)

    def _follow_keep(self, pairs: list[dict] | None = None,
                     number: int = sc.DEFAULT_CALIBRATION) -> tuple[list[int], list[int]]:
        """Numéros des prises de la calibration `number` qui prendront la
        nouvelle, et de celles qui gardent la leur (déjà mesurées)."""
        follow: list[int] = []
        keep: list[int] = []
        for pair in self._pairs() if pairs is None else pairs:
            # D17 : seules les prises de cette calibration-là la suivent (une
            # prise sans numéro connu suit la calibration 1).
            own = int(pair.get("calibration_number", 1) or 0)
            if max(own, sc.DEFAULT_CALIBRATION) != int(number):
                continue
            (keep if self._pair_keeps_calibration(pair) else follow).append(self._pair_number(pair))
        return follow, keep

    def _follow_keep_text(self, follow: list[int], keep: list[int], *, future: bool) -> str:
        """Phrases dites à l'utilisateur : quelles prises suivent, lesquelles
        gardent la leur."""
        parts = []
        if follow:
            if not keep and len(follow) > 1 and len(follow) == len(self._pairs()):
                subject = f"Les {len(follow)} prises"
            elif len(follow) > 1:
                subject = f"Les prises {self._numbers_text(follow)}"
            else:
                subject = f"La prise {follow[0]}"
            verb = ("la suivront" if future else "la suivent") if len(follow) > 1 else (
                "la suivra" if future else "la suit")
            parts.append(f"{subject} {verb}.")
        if keep:
            if len(keep) > 1:
                parts.append(
                    f"Les prises {self._numbers_text(keep)} déjà mesurées gardent la leur."
                )
            else:
                parts.append(f"La prise {keep[0]} déjà mesurée garde la sienne.")
        return " ".join(parts)

    def _source_name(self, session_id: str) -> str:
        if sc.is_legacy_backup_id(session_id):
            return self._legacy_backup_label(sc.sessions_root() / session_id)
        return next(
            (r.get("name", "") for r in self._all_rows() if r.get("session_id") == session_id),
            "",
        )

    @Slot(str, result="QVariantMap")
    def calibrationChangePreview(self, sourceId: str = "") -> dict:  # noqa: N802,N803
        """Ce que change une nouvelle calibration pour la session choisie.

        `sourceId` : session dont on reprend la calibration ("" = calibrer ou
        importer). Rend ``title, text, keep, action`` pour la fenêtre de
        confirmation, et ``follow, kept`` (numéros des prises), ``hasCalibration``,
        ``rmseText`` (calibration actuelle).
        """
        sid = self.selectedId
        name = self.selectedName
        # D17 : la calibration visée (une reprise d'une autre session va
        # toujours dans la calibration 1), avec son erreur et ses prises.
        number = sc.DEFAULT_CALIBRATION if sourceId else self._target_calibration_number()
        several = len(self._slots()) > 1
        label = CALIBRATION_LABEL.format(number=number).lower() if several else "calibration"
        calib_dir = sc.calibration_source_dir(sid, number) if sid else None
        has_calibration = bool(calib_dir is not None and sc.has_complete_calibration(calib_dir))
        rmse_text = (
            format_rmse(sc.read_scalar(calib_dir, "stereo_rmse.npy")) if has_calibration else ""
        )
        follow, keep = self._follow_keep(number=number)
        takes_text = self._follow_keep_text(follow, keep, future=True)
        current = f" ({rmse_text})" if rmse_text else ""
        if has_calibration:
            replaced = RECALIBRATION_REPLACES_TEXT.format(label=label, current=current)
        elif sid and number != sc.DEFAULT_CALIBRATION:
            replaced = RECALIBRATION_FIRST_TEXT.format(label=label)
        elif sid:
            replaced = f"« {name} » n'a pas encore de calibration : elle prendra celle-ci."
        else:
            replaced = "Elle remplacera la calibration en cours."
        out = {
            "sessionName": name,
            "number": number,
            "label": label,
            "hasCalibration": has_calibration,
            "rmseText": rmse_text,
            "follow": follow,
            "kept": keep,
        }
        if sourceId:
            source = self._source_name(sourceId)
            source_dir = sc.calibration_source_dir(sourceId)
            source_rmse = format_rmse(sc.read_scalar(source_dir, "stereo_rmse.npy"))
            detail = f" ({source_rmse})" if source_rmse else ""
            out.update({
                "title": f"Reprendre la calibration de « {source} » ?",
                "text": " ".join(t for t in (
                    f"« {name} » prendra la calibration de « {source} »{detail}.",
                    replaced if has_calibration else "",
                    takes_text,
                ) if t),
                "keep": "Les vidéos et les synchronisations de « "
                        f"{name} » ne changent pas.",
                "action": "Reprendre la calibration",
            })
        else:
            out.update({
                "title": f"Remplacer la {label} de « {name} » ?" if sid
                else "Remplacer la calibration ?",
                "text": " ".join(t for t in (replaced, takes_text) if t),
                "keep": "Les vidéos de la mire et les synchronisations ne changent pas.",
                "action": "Remplacer la calibration",
            })
        return out

    def _ask(self, spec: dict, on_accept) -> bool:
        ask = getattr(self._app, "ask", None) if self._app is not None else None
        return bool(callable(ask) and ask(spec, on_accept))

    def _confirm_recalibration(self, proceed) -> bool:
        """Avant de recalculer : la session a déjà une calibration, on le dit.

        Renvoie True si une confirmation est demandée (`proceed` viendra si elle
        est donnée), False pour calibrer tout de suite (première calibration,
        ou pas d'interface pour demander).
        """
        sid = self.selectedId
        number = self._target_calibration_number()
        if not sid or not sc.has_complete_calibration(sc.calibration_source_dir(sid, number)):
            return False
        preview = self.calibrationChangePreview("")
        spec = {
            "title": f"Refaire la {preview['label']} de « {self.selectedName} » ?",
            "text": preview["text"],
            "keep": preview["keep"],
            "action": "Lancer la calibration",
            "destructive": False,
        }
        return self._ask(spec, proceed)

    def _target_calibration_number(self) -> int:
        """Calibration que vise un calcul ou une importation : celle qui est
        ouverte (1, 2...), la 1 hors d'une calibration de la session choisie
        (même règle que `_on_calibration_saved`)."""
        ctx = sc.read_active()
        if ctx and ctx.get("kind") == sc.KIND_CALIBRATION and ctx.get("session_id") == self.selectedId:
            return sc.calibration_number(ctx)
        return sc.DEFAULT_CALIBRATION

    def _confirm_import(self, preview: dict, proceed) -> bool:
        """Avant d'importer une calibration `.zip` : aperçu, puis ce qu'elle remplace."""
        change = self.calibrationChangePreview("")
        facts = [line for line in preview.get("facts") or [] if line]
        spec = {
            "title": "Importer cette calibration ?",
            "text": change["text"],
            "facts": facts,
            "keep": "Seule la calibration est importée : les vidéos et la synchronisation "
                    "de l'autre sortie ne le sont pas.",
            "action": "Importer la calibration",
            "destructive": False,
        }
        return self._ask(spec, proceed)

    def _calibration_origin(self) -> dict:
        """Session d'où part une calibration exportée (manifeste de l'archive)."""
        if not self.selectedId:
            return {}
        return {
            "session": self.selectedName,
            "site": str(self._selected.get("site", "") or ""),
            "date": str(self._selected.get("session_date", "") or ""),
        }

    def _on_calibration_saved(self, imported: bool = False) -> None:
        """Calibration réussie (ou importée) : rangée et tracée pour SA session.

        La calibration remplacée est archivée sous son empreinte ; les prises
        mesurées la gardent (base et Mesure), les autres prennent la nouvelle.
        """
        sid = self._calibration_session()
        self._calibration_owner = ""
        # L'échec précédent n'a plus d'objet : son message part.
        failed, self._calibration_failure_notice = self._calibration_failure_notice, ""
        if failed:
            self.noticeWithdrawn.emit(failed)
        if not imported:
            # Calculée ici : le manifeste d'une ancienne archive importée ou
            # d'une reprise ne la décrit plus.
            from src.util.calib_package_io import MANIFEST_NAME

            try:
                (sc.workbench_dir() / MANIFEST_NAME).unlink(missing_ok=True)
            except OSError as exc:
                self._logs.append(f"[!] Manifeste de calibration : {exc}")
        rmse_text = format_rmse(paths.stereo_rmse_if_exists())
        what = "Calibration importée" if imported else "Nouvelle calibration enregistrée"
        if not sid:
            headline = f"{what} ({rmse_text})" if rmse_text else what
            self._set_status(f"{headline}.", NOTICE_SUCCESS)
            return
        ctx = sc.read_active()
        # D17 : la calibration calculée est celle qui est ouverte (1, 2...).
        number = (sc.calibration_number(ctx) if ctx and ctx.get("kind") == sc.KIND_CALIBRATION
                  else sc.DEFAULT_CALIBRATION)
        if len(self._slots()) > 1:
            what = f"{what} pour la {CALIBRATION_LABEL.format(number=number).lower()}"
        headline = f"{what} ({rmse_text})" if rmse_text else what
        try:
            stored = ctx.get("kind") == sc.KIND_CALIBRATION and self._store_active()
            if not stored:
                sc.store_calibration(sid, number)
        except OSError as exc:
            self._logs.append(f"[!] Rangement de la calibration : {exc}")
        follow: list[int] = []
        kept: list[int] = []
        if self._db_ok:
            try:
                import fish_annotate as fa

                self._ensure_fv()
                if number == sc.DEFAULT_CALIBRATION:
                    row = fa.register_session_calibration(sid, str(sc.calibration_dir(sid))) or {}
                    target_sha = row.get("calibration_sha256")
                else:
                    row = fa.register_slot_calibration(sid, number, str(sc.calibration_dir(sid, number))) or {}
                    target_sha = sc.calibration_sha(sc.calibration_dir(sid, number))
                for pair in row.get("pairs") or []:
                    pair_number = self._pair_number(pair)
                    if pair.get("calibration_sha256") == target_sha and target_sha:
                        follow.append(pair_number)
                    elif number == sc.DEFAULT_CALIBRATION and int(pair.get("calibration_number") or 0) <= 1:
                        kept.append(pair_number)
            except Exception as exc:  # noqa: BLE001
                self._logs.append(f"[!] Calibration en base : {exc}")
            if not self._start_session_if_due(sid) and sid == self.selectedId:
                self.refresh()
        takes = self._follow_keep_text(follow, kept, future=False)
        if sid == self.selectedId:
            # Lot G : la dernière calibration calculée est celle que prend une
            # prise sans calibration.
            sc.remember_calibration(sid, number)
            self._apply_default_calibration()
        parts = [f"{headline}.", takes]
        self._set_status(" ".join(p for p in parts if p).strip(), NOTICE_SUCCESS)
        self._logs.append(self._status)
        self._overview_dirty()

    def _on_calibration_failed(self) -> None:
        """Échec : l'établi retrouve la calibration valide rangée (ou aucune)."""
        sid = self._calibration_session()
        self._calibration_owner = ""
        calib = self._calib_ctrl()
        cause = str(getattr(calib, "lastRunError", "") or "") if calib is not None else ""
        ctx = sc.read_active()
        number = (sc.calibration_number(ctx) if ctx and ctx.get("kind") == sc.KIND_CALIBRATION
                  else sc.DEFAULT_CALIBRATION)
        # F4 : le message dit la cause que donne le calcul (`lastRunNotice`),
        # jamais une phrase fixe (« garde sa calibration précédente » quand
        # il n'y en avait pas). Il part à la calibration réussie suivante.
        notice = (str(getattr(calib, "lastRunNotice", "") or "") if calib is not None else "") \
            or CALIBRATION_FAILED_TEXT
        # Dit une seule fois : sur la page Calibration, le bandeau d'étape
        # porte déjà la cause et son geste ; ailleurs, le message du bas.
        on_page = getattr(self._app, "currentPage", None) == _pages().PAGE_CALIB
        self._calibration_failure_notice = "" if on_page else notice
        self._set_status(notice, "" if on_page else NOTICE_WARNING, cause)
        if not sid:
            return
        try:
            sc.restore_calibration(sid, number=number)
        except OSError as exc:
            self._logs.append(f"[!] Calibration de la session : {exc}")
        if calib is not None:
            calib.savedCalibrationChanged.emit()
        if self._app is not None and hasattr(self._app, "refreshProjectState"):
            self._app.refreshProjectState()
        self._overview_dirty()

    @Slot(str, result=bool)
    def copyCalibrationFrom(self, session_id: str) -> bool:
        """Reprend la calibration d'une autre session pour la session active."""
        target = self.selectedId
        if not target:
            self._set_status("Choisissez d'abord la session à calibrer", NOTICE_WARNING)
            return False
        if not session_id or session_id == target:
            return False
        reason = self._workers_busy()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        try:
            ok = sc.copy_calibration(session_id, target)
        except OSError as exc:
            self._set_status(f"Copie de la calibration impossible : {exc}", NOTICE_ERROR)
            return False
        if not ok:
            self._set_status(
                "Cette session n'a pas de calibration complète à reprendre", NOTICE_WARNING,
            )
            return False
        name = self._source_name(session_id)
        sc.remember_calibration(target, sc.DEFAULT_CALIBRATION)
        follow: list[int] = []
        kept: list[int] = []
        if self._db_ok:
            try:
                import fish_annotate as fa

                self._ensure_fv()
                row = fa.register_session_calibration(target, str(sc.calibration_dir(target))) or {}
                for pair in row.get("pairs") or []:
                    # D17 : une prise d'une autre calibration de la session
                    # n'est ni dans l'une ni dans l'autre liste.
                    if int(pair.get("calibration_number", 1) or 0) > sc.DEFAULT_CALIBRATION:
                        continue
                    if (pair.get("calibration_sha256")
                            and pair.get("calibration_sha256") != row.get("calibration_sha256")):
                        kept.append(self._pair_number(pair))
                    else:
                        follow.append(self._pair_number(pair))
            except Exception as exc:  # noqa: BLE001
                self._logs.append(f"[!] Calibration en base : {exc}")
            self.refresh()
        active = sc.read_active()
        if active and active.get("kind") == sc.KIND_TAKE and active.get("session_id") == target:
            # Prise mesurée active : elle garde la calibration de ses mesures.
            try:
                sc.restore_calibration(target, self._context_calibration_sha(active))
            except OSError as exc:
                self._logs.append(f"[!] Calibration de la prise : {exc}")
        self._reload_workbench_views()
        try:
            self._measure.loadCalibration()
        except Exception as exc:  # noqa: BLE001
            self._logs.append(f"[!] Mesure : {exc}")
        if self._app is not None and hasattr(self._app, "refreshProjectState"):
            self._app.refreshProjectState()
        self._overview_dirty()
        takes = self._follow_keep_text(follow, kept, future=False)
        self._set_status(
            f"Calibration reprise de « {name} ». {takes}".strip(), NOTICE_SUCCESS,
        )
        self._logs.append(self._status)
        return True

    def _all_rows(self) -> list[dict]:
        return [self._sessions.row_at(i) or {} for i in range(self._sessions.rowCount())]

    # ── Vue d'ensemble pour l'interface ───────────────────────────────

    def _calibration_overview(self, number: int = sc.DEFAULT_CALIBRATION) -> dict:
        sid = self.selectedId
        number = sc.calibration_number(number)
        if not sid:
            return {
                "hasVideos": False, "leftName": "", "rightName": "", "synced": False,
                "calibrated": False, "rmseText": "", "statusLabel": "",
                **{key: session_rules.calibration_rule(False, False)[key]
                   for key in ("state", "cause", "remedy")},
                "origin": "", "originText": "",
                "leftAvailable": True, "rightAvailable": True,
                "missingCount": 0, "missingText": "",
                "number": number, "label": CALIBRATION_LABEL.format(number=number),
                "formatSize": "", "isDefault": number == sc.DEFAULT_CALIBRATION,
            }
        ctx = sc.make_context(sid, sc.KIND_CALIBRATION, number=number)
        src = sc.source_dir(ctx)
        left, right = sc.read_videos(src)
        calib_dir = sc.calibration_source_dir(sid, number)
        calibrated = sc.has_complete_calibration(calib_dir)
        synced = bool(left and right) and sc.read_sync_frames(src) is not None
        rmse = sc.read_scalar(calib_dir, "stereo_rmse.npy") if calibrated else -1.0
        rmse_text = format_rmse(rmse)
        # R2 (et R1 pour sa mire) : état, mot de la pastille, cause, remède.
        rule = session_rules.calibration_rule(calibrated, bool(left and right), synced, rmse_text)
        origin, origin_label = ("", "")
        if calibrated and number == sc.DEFAULT_CALIBRATION:
            origin, origin_label = self._calibration_origin_text(calib_dir)
        left_ok = bool(left) and Path(left).is_file()
        right_ok = bool(right) and Path(right).is_file()
        missing = int(bool(left) and not left_ok) + int(bool(right) and not right_ok)
        sizes = calib_resolution.calibration_sizes(calib_dir) if calibrated else None
        # Pas encore calculée : son format est celui des vidéos de sa mire.
        mire_size = ""
        if not calibrated and left_ok and self._overview_probe_known(left):
            _known, meta = _cached_probe(left)
            if meta is not None:
                mire_size = format_size((meta.width, meta.height))
        active = sc.read_active()
        return {
            # D17 : numéro et nom court de la calibration, son format (taille
            # des images de sa mire) et si c'est elle qui est sur l'établi.
            "number": number,
            "label": CALIBRATION_LABEL.format(number=number),
            "isDefault": number == sc.DEFAULT_CALIBRATION,
            "formatSize": format_size(sizes[0]) if sizes else "",
            "pendingFormatSize": mire_size,
            "isActive": bool(active) and sc.same_context(active, ctx),
            "hasVideos": bool(left and right),
            "leftName": Path(left).name if left else "",
            "rightName": Path(right).name if right else "",
            # Vidéos de la mire que l'application ne trouve plus (lot C).
            "leftAvailable": left_ok or not left,
            "rightAvailable": right_ok or not right,
            "missingCount": missing,
            "missingText": self._missing_text(missing, mire=True),
            "synced": synced,
            "calibrated": calibrated,
            "rmseText": rmse_text,
            "statusLabel": rule["label"],
            **{key: rule[key] for key in ("state", "cause", "remedy")},
            # D'où vient la calibration quand elle n'a pas été calculée ici :
            # « imported » (archive .zip), « copied » (autre session), sinon "".
            "origin": origin,
            "originText": origin_label,
            # Dossier des vidéos de la mire, et la prise qui les reprend
            # (« Mesurer aussi sur ces vidéos »), vide sinon.
            "folder": str(Path(left or right).parent) if (left or right) else "",
            "alsoTake": (self._mire_take_label()
                         if (left and right) and number == sc.DEFAULT_CALIBRATION else ""),
        }

    @staticmethod
    def _read_manifest(directory: Path) -> dict:
        from src.util.calib_package_io import MANIFEST_NAME

        try:
            data = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _calibration_origin_text(self, calib_dir: Path) -> tuple[str, str]:
        """D'où vient une calibration qui n'a pas été calculée ici.

        Reprise d'une autre session : même empreinte en base que celle d'une
        session qui a ses vidéos de mire (« copied »). Importée d'une archive :
        le manifeste de l'archive est dans le dossier (« imported »). Sinon
        rien de sûr à dire ("").
        """
        from src.util.calib_package_io import origin_text, when_text

        sha = str(self._selected.get("calibration_sha256") or "")
        sharing = [
            row for row in self._all_rows()
            if sha and row.get("session_id") != self.selectedId
            and str(row.get("calibration_sha256") or "") == sha
        ]
        for row in sharing:
            other = str(row.get("session_id", ""))
            mire = sc.read_videos(sc.source_dir(sc.make_context(other, sc.KIND_CALIBRATION)))
            if mire[0] and mire[1]:
                return "copied", f"Calibration reprise de « {row.get('name', '')} »"
        manifest = self._read_manifest(calib_dir)
        if manifest.get("exported_at") or manifest.get("origin"):
            when = when_text(manifest.get("exported_at", "")) if manifest.get("exported_at") else ""
            source = origin_text(manifest.get("origin", ""))
            text = "Calibration importée d'une archive"
            if source:
                text += f" (origine : {source})"
            elif when:
                text += f" exportée le {when}"
            return "imported", text
        if sharing:
            return "copied", f"Calibration reprise de « {sharing[0].get('name', '')} »"
        return "", ""

    def _takes_overview(self, calibrations: list[dict] | None = None) -> list[dict]:
        sid = self.selectedId
        out = []
        self._missing_thumbs = []
        calib_dir = sc.calibration_source_dir(sid) if sid else None
        mire_pair = self._mire_pair_paths() if sid else ("", "")
        # R2 : la calibration de la session, la même pour toutes ses prises.
        calibrated = any(c.get("calibrated") for c in calibrations or [])
        mire_videos = any(c.get("hasVideos") for c in calibrations or [])
        mire_synced = any(c.get("synced") for c in calibrations or [])
        for i, pair in enumerate(self._pairs()):
            pair_id = str(pair.get("pair_id", ""))
            left = str(pair.get("left_path") or "")
            right = str(pair.get("right_path") or "")
            # D15 : une vidéo n'est « là » que si c'est bien elle (simple
            # `stat` ; un verdict d'empreinte relue l'emporte).
            states = {side: self._side_state(pair, side) for side in ("left", "right")}
            left_ok = states["left"] in (FILE_SAME, FILE_UNVERIFIED)
            right_ok = states["right"] in (FILE_SAME, FILE_UNVERIFIED)
            synced = pair.get("frame_offset") is not None
            measures = int(pair.get("measurement_count", 0) or 0)
            observations = int(pair.get("observation_count", 0) or 0)
            frames = sc.read_sync_frames(
                sc.source_dir(sc.make_context(sid, sc.KIND_TAKE, pair_id))
            ) if sid else None
            if frames is not None and synced:
                delta = frames[1] - frames[0]
                offset_text = format_offset(delta)
            elif synced:
                offset_text = "décalage enregistré"
            else:
                offset_text = ""
            derived = sc.derived_sync(sc.make_context(sid, sc.KIND_TAKE, pair_id)) if sid else None
            if derived is not None and synced:
                # R1 : une synchro déduite compte comme synchronisée.
                offset_text = f"{offset_text}, déduite de {derived.get('source_label', 'la prise précédente')}"
            # Vidéo changée, introuvable ou pas encore sur ce PC : avant tout (X2).
            problem = next(((code, label) for file_state, code, label in TAKE_PROBLEMS
                            if file_state in states.values()), None)
            rule = session_rules.take_rule(measures=measures, synced=synced, calibrated=calibrated,
                                           mire_videos=mire_videos, mire_synced=mire_synced,
                                           file_problem=problem)
            # Durée et résolution : sondes mémorisées seulement. Une vidéo
            # jamais lue part sur le fil des sondes, la ligne se complète à
            # son arrivée (gel au premier affichage de Sessions, 29/11/2026).
            probed = {
                side: self._overview_probe_known(path)
                for side, path, ok in (("left", left, left_ok), ("right", right, right_ok))
                if ok and states[side] != FILE_CLOUD
            }
            duration = _duration_s(left) if probed.get("left") else -1.0
            if duration < 0 and probed.get("right"):
                duration = _duration_s(right)
            # Côtés dont la vidéo est introuvable ou changée : la ligne
            # propose « Relier… ».
            missing_sides = [
                side for side, path in (("left", left), ("right", right))
                if path and states[side] == FILE_MISSING
            ]
            changed_sides = [side for side in ("left", "right") if states[side] == FILE_CHANGED]
            cloud_sides = [side for side in ("left", "right") if states[side] == FILE_CLOUD]
            # D17 : la calibration de la prise (la 1, la 2... ou celle de ses
            # mesures), pour le détail de résolution.
            measured = bool(observations or int(pair.get("track_count", 0) or 0))
            number = int(pair.get("calibration_number", sc.DEFAULT_CALIBRATION) or 0)
            uses_own, own_dir = self._take_calibration_dir(pair, number, measured, calib_dir)
            if number == 0 and not measured:
                number = sc.DEFAULT_CALIBRATION
            take_dir = own_dir if uses_own else calib_dir
            detail = calib_resolution.describe(
                take_dir,
                left if probed.get("left") else "",
                right if probed.get("right") else "",
            ) if take_dir is not None else None
            out.append({
                "pairId": pair_id,
                "missingSides": missing_sides,
                "changedSides": changed_sides,
                "cloudSides": cloud_sides,
                "position": int(pair.get("position", i) or 0),
                # F12 : numéro figé à l'ajout (le trou d'une prise partie se voit).
                "number": self._pair_number(pair),
                # Le nom de la base : « Prise 3 · 08:52 », ou le nom donné et l'heure.
                "label": str(pair.get("label") or f"Prise {self._pair_number(pair)}"),
                "name": str(pair.get("name") or ""),
                "phrase": self._pair_phrase(pair),
                "defaultName": self._pair_phrase({**pair, "name": ""}, capital=True),
                "calibrationNumber": number,
                "leftName": (pair.get("left") or {}).get("name") or (Path(left).name if left else ""),
                "rightName": (pair.get("right") or {}).get("name") or (Path(right).name if right else ""),
                "leftAvailable": left_ok,
                "rightAvailable": right_ok,
                "durationText": format_duration(duration),
                "synced": synced,
                "offsetText": offset_text,
                "measurementCount": measures,
                "observationCount": observations,
                # R3 (`session_rules.take_rule`) : état, cause, remède ; `status`
                # en est le code détaillé, `statusLabel` le mot du badge.
                "state": rule["state"],
                "cause": rule["cause"],
                "remedy": rule["remedy"],
                "status": rule["status"],
                "statusLabel": rule["label"],
                # Résolution des vidéos différente de celle de la mire : un
                # simple détail (vide si tout concorde).
                "resolutionDetail": detail["detail"] if detail else "",
                "thumbnailUrl": self._thumbnail_url(sid, pair_id, left if left_ok else ""),
                # D'où vient la paire, en clair : son dossier, et si ce sont
                # les vidéos de la mire (« Mesurer aussi sur ces vidéos »).
                "folder": str(Path(left or right).parent) if (left or right) else "",
                "leftFolder": str(Path(left).parent) if left else "",
                "rightFolder": str(Path(right).parent) if right else "",
                "fromMire": bool(mire_pair[0] and mire_pair[1]) and self._is_mire_pair(left, right),
            })
        # D17 : les calibrations calculées de la session (sélecteur de Mesure).
        computed = [c for c in (calibrations or []) if c.get("calibrated")]
        several = len(computed) > 1
        for take in out:
            self._take_calibration_fields(take, computed, several)
        return out

    def _take_calibration_fields(self, take: dict, calibrated: list[dict], several: bool) -> None:
        """Calibration d'une prise pour sa ligne et son menu « ⋯ » (D17).

        ``calibrationLabel`` (nom court, affiché quand la session en a
        plusieurs), ``calibrationTip`` (format et erreur), ``calibrationChoices``
        (les calibrations calculées de la session, la sienne cochée) et
        ``calibrationLocked`` (prise mesurée : elle garde la sienne, la raison
        dans ``calibrationLockText``).
        """
        number = int(take.get("calibrationNumber") or 0)
        current = next((c for c in calibrated if int(c["number"]) == number), None)
        label = calibration_label(number)
        size = (current or {}).get("formatSize") or ""
        rmse = (current or {}).get("rmseText") or ""
        tip = CALIBRATION_TIP.format(label=label, size=size, rmse=rmse) if size and rmse else (
            f"{label} · {size}" if size else label)
        # Seule une longueur dépend de la calibration : des cadres sans longueur
        # n'empêchent pas d'en changer (`pair_has_lengths`).
        locked = int(take.get("measurementCount") or 0) > 0
        take.update({
            "calibrationLabel": label,
            "calibrationTip": tip,
            "showCalibration": several,
            "calibrationLocked": locked,
            "calibrationLockText": MEASURED_KEEPS_TEXT if locked else "",
            "calibrationChoices": [
                {"number": int(c["number"]), "label": c["label"], "formatSize": c.get("formatSize", ""),
                 "rmseText": c.get("rmseText", ""), "current": int(c["number"]) == number}
                for c in calibrated
            ],
        })

    def _take_calibration_dir(self, pair: dict, number: int, measured: bool,
                              calib_dir: Path | None) -> tuple[bool, Path | None]:
        """(la prise a sa propre calibration, son rangement ou None).

        La 1, quand elle porte bien la calibration de la prise : (False, None),
        la calibration de la session (sur l'établi si elle est active). La 2,
        la 3... : leur rangement. Une prise mesurée dont la calibration n'est
        pas celle-là (mesurée avant une recalibration, ou venue d'une autre
        session qui lui a laissé son empreinte) : son rangement, retrouvé par
        son empreinte partout (None s'il manque : la base dit encore son
        format). Non mesurée, elle attend la calibration de la session.
        """
        sid = self.selectedId
        if number >= 2:
            return True, sc.calibration_source_dir(sid, number)
        sha = str(pair.get("calibration_sha256") or "")
        if not (measured and sha):
            return False, None
        here = sc.cached_calibration_sha(calib_dir) if calib_dir is not None else ""
        if number == 1 and here == sha:
            return False, None
        return True, sc.find_calibration_dir(sha, sid)

    def _overview_probe_known(self, path: str) -> bool:
        """Vrai si la sonde de cette vidéo est mémorisée ; sinon la demande.

        Jamais lue sur le fil de l'interface : la sonde part sur le fil des
        sondes et `probesReady` refait l'aperçu des prises à son arrivée.
        """
        if not path:
            return False
        known, _meta = _cached_probe(path)
        if known:
            return True
        self._overview_probes_pending = True
        self._request_probes([path])
        # Fil remplacé par un appel direct (tests) : déjà connue.
        return _cached_probe(path)[0]

    def _on_measure_video_closed(self) -> None:
        """Prise fermée : les sondes en vol (quelques ms chacune) rendent leurs vidéos.

        Fin de session, fermeture, tests qui effacent leurs vidéos : sous
        Windows, une vidéo encore ouverte par un fil de sonde ne peut être ni
        déplacée ni effacée (WinError 32).
        """
        if not self._measure.leftVideo:
            self._probe_idle.wait(SHUTDOWN_WAIT_S)

    def _on_probes_ready(self) -> None:
        self._remember_take_starts()
        if self._overview_probes_pending:
            self._overview_probes_pending = False
            self._overview_dirty()

    def _next_step(self, calibration: dict, takes: list[dict],
                   calibrations: list[dict] | None = None) -> dict:
        if not self.selectedId:
            return {"label": "", "kind": "none", "pairId": "", "page": -1}
        relink = {"label": RELINK_ACTION_LABEL, "kind": STEP_RELINK,
                  "pairId": "", "page": _pages().PAGE_SESSIONS}
        # R2 : la session a une calibration dès que l'une des siennes est calculée.
        if any(item.get("calibrated") for item in calibrations or [calibration]):
            # D17 : une calibration ajoutée dont la mire est là se termine
            # (synchroniser, calibrer) avant de mesurer.
            for item in calibrations or []:
                number = int(item.get("number") or 0)
                if item.get("calibrated") or not item.get("hasVideos"):
                    continue
                if item.get("missingCount"):
                    return relink
                if not item.get("synced"):
                    return {"label": CALIBRATION_SYNC_STEP.format(number=number),
                            "kind": "sync_calibration", "pairId": "", "number": number,
                            "page": _pages().PAGE_SYNC}
                return {"label": CALIBRATION_CALIBRATE_STEP.format(number=number),
                        "kind": "calibrate", "pairId": "", "number": number,
                        "page": _pages().PAGE_CALIB}
        else:
            if calibration.get("missingCount"):
                # La mire reste à synchroniser ou à calibrer, mais ses vidéos
                # sont introuvables : les relier passe avant.
                return relink
            if not calibration.get("hasVideos"):
                return {"label": IMPORT_MIRE_LABEL,
                        "kind": "load_calibration_videos", "pairId": "",
                        "page": _pages().PAGE_SESSIONS}
            if not calibration.get("synced"):
                return {"label": "Synchroniser la mire",
                        "kind": "sync_calibration", "pairId": "", "page": _pages().PAGE_SYNC}
            return {"label": "Calibrer", "kind": "calibrate", "pairId": "", "page": _pages().PAGE_CALIB}
        if not takes:
            return {"label": IMPORT_TAKES_LABEL, "kind": "add_takes",
                    "pairId": "", "page": _pages().PAGE_SESSIONS}
        for take in takes:
            # Prise mesurée (même si sa vidéo pose problème : son statut le
            # dit sur sa ligne) : l'étape suivante est ailleurs.
            if take["status"] == TAKE_MEASURED or int(take.get("measurementCount", 0) or 0) > 0:
                continue
            if take.get("missingSides") or take.get("changedSides"):
                # La prochaine prise à traiter n'a plus ses vidéos : les
                # relier passe avant tout (Accueil, barre, page Sessions).
                return relink
            number = SessionController._step_subject(take)
            if take["status"] == TAKE_TODO_SYNC:
                return {"label": f"Synchroniser la prise {number}", "kind": "sync_take",
                        "pairId": take["pairId"], "page": _pages().PAGE_SYNC}
            return {"label": MEASURE_TAKE_STEP.format(number=number), "kind": "measure_take",
                    "pairId": take["pairId"], "page": _pages().PAGE_MEASURE}
        return {"label": "Exporter la session", "kind": "export", "pairId": "", "page": _pages().PAGE_DATA}

    @staticmethod
    def _after_calibration_step(step: dict, takes: list[dict]) -> dict:
        """Bouton principal de la page Calibration, une fois calibrée : il mène
        à la mesure (« Passez à la mesure »). Toutes les prises déjà mesurées,
        l'étape de la session serait « Exporter la session » : la page propose
        alors de mesurer la première prise que cette calibration sert (juge
        final du 07/12/2026)."""
        if step.get("kind") != "export":
            return step
        for take in takes:
            if take.get("missingSides") or take.get("changedSides"):
                continue
            number = SessionController._step_subject(take)
            return {"label": MEASURE_TAKE_STEP.format(number=number), "kind": "measure_take",
                    "pairId": take["pairId"], "page": _pages().PAGE_MEASURE,
                    "isImport": False, "importMode": "", "shortLabel": ""}
        return step

    @staticmethod
    def _with_import_flag(step: dict) -> dict:
        """``isImport`` : l'étape est un import ; le bouton « Importer » de la
        session devient alors l'action principale (un seul bouton, 30/11)."""
        is_import = step.get("kind") in IMPORT_STEP_KINDS
        # La mire d'abord : le tableau « Depuis le PC », rôle « Mire » proposé
        # (troisième juge : une seule façon d'importer, le tableau tout de suite).
        mode = "" if not is_import else (
            step.get("importMode") or (PICKER_TAKES if step.get("kind") == "add_takes" else PICKER_PC_MIRE))
        # Libellé court de la barre du haut quand la place manque : le remède
        # de la règle R2, « Importer la mire ».
        short = (session_rules.REMEDY_IMPORT_MIRE["label"]
                 if step.get("kind") == "load_calibration_videos" else str(step.get("label") or ""))
        return {**step, "isImport": is_import, "importMode": mode, "shortLabel": short}

    def _build_overview(self) -> dict:
        if self._overview is not None:
            return self._overview
        stable = self._stable_overview if self._switching else None
        if stable is not None and stable.get("session_id") == self.selectedId:
            # L'établi est en cours de copie : ses fichiers ne disent rien de
            # sûr. États des prises et de la calibration : ceux d'avant.
            calibration, takes = stable["calibration"], stable["takes"]
            calibrations = stable.get("calibrations") or [calibration]
        else:
            stable = None
            calibration = self._calibration_overview()
            # D17 : la 1, puis les calibrations ajoutées (2, 3...).
            calibrations = [calibration] + [
                self._calibration_overview(int(slot.get("number") or 0))
                for slot in self._slots() if int(slot.get("number") or 0) > sc.DEFAULT_CALIBRATION
            ]
            takes = self._takes_overview(calibrations)
        for item in calibrations:
            users = [t for t in takes if int(t.get("calibrationNumber") or 0) == int(item["number"])]
            item["takeCount"] = len(users)
            # Liste d'une ligne : le nom seul, sans l'heure.
            item["takeLabels"] = [t["name"] or t["defaultName"] for t in users]
            # Retirer une calibration ajoutée : tant qu'aucune prise ne la suit.
            item["removable"] = not item.get("isDefault") and not users
        # Pendant une bascule par pastille, pastille et titre montrent déjà le
        # contexte choisi, marqué « en chargement ».
        loading = self._shown_target is not None
        active = dict(self._shown_target) if loading else sc.read_active()
        if active is not None and active.get("session_id") != self.selectedId:
            active = None
        several = len(calibrations) > 1
        if active is not None:
            kind = active["kind"]
            pair_id = active.get("pair_id", "")
            number = sc.calibration_number(active)
            if kind == sc.KIND_CALIBRATION:
                label = CALIBRATION_LABEL.format(number=number) if several else "Calibration"
            else:
                label = self._take_label(pair_id)
            # Prise ouverte sans synchronisation (R1) : son mot suit dans la
            # fiche de Mesure, sans rien bloquer ; ses longueurs seraient fausses.
            open_take = next((t for t in takes if t["pairId"] == pair_id), None) \
                if kind == sc.KIND_TAKE else None
            sync_warning = open_take["statusLabel"] \
                if open_take is not None and open_take["status"] == TAKE_TODO_SYNC else ""
            active_dict = {"sessionId": active["session_id"], "sessionName": self.selectedName,
                           "kind": kind,
                           "pairId": pair_id if kind == sc.KIND_TAKE else (str(number) if several else ""),
                           "label": label, "loading": loading, "syncWarning": sync_warning}
        else:
            active_dict = {"sessionId": self.selectedId, "sessionName": self.selectedName,
                           "kind": "", "pairId": "", "label": "", "loading": False, "syncWarning": ""}
        chips = []
        if self.selectedId:
            # D17 : une pastille par calibration quand la session en a
            # plusieurs (« Calibration 1 », « Calibration 2 ») ; sinon une seule.
            for item in calibrations:
                is_active = (active is not None and active["kind"] == sc.KIND_CALIBRATION
                             and sc.calibration_number(active) == int(item["number"]))
                chips.append({
                    "kind": sc.KIND_CALIBRATION,
                    "pairId": str(item["number"]) if several else "",
                    "label": item["label"] if several else CHIP_CALIBRATION_LABEL,
                    **session_rules.chip_fields(item["state"], item["statusLabel"], active=is_active,
                                                done_state=session_rules.CALIBRATION_PRESENT),
                    "loading": loading and is_active,
                })
            for take in takes:
                is_active = (
                    active is not None and active["kind"] == sc.KIND_TAKE
                    and active.get("pair_id") == take["pairId"]
                )
                chips.append({
                    "kind": sc.KIND_TAKE, "pairId": take["pairId"], "label": take["label"],
                    # Renommer au clic droit : le nom donné, et celui que la prise reprend sans nom.
                    "name": take["name"], "defaultName": take["defaultName"],
                    **session_rules.chip_fields(take["state"], take["statusLabel"], active=is_active,
                                                done_state=session_rules.TAKE_MEASURED),
                    "loading": loading and is_active,
                })
        sources = [] if stable is None else list(stable["sources"])
        for row in (self._all_rows() if stable is None else []):
            other = str(row.get("session_id", ""))
            if not other or other == self.selectedId:
                continue
            cdir = sc.calibration_source_dir(other)
            if sc.has_complete_calibration(cdir):
                sources.append({
                    "sessionId": other, "name": row.get("name", ""),
                    "rmseText": format_rmse(sc.read_scalar(cdir, "stereo_rmse.npy")),
                })
        self._overview = {
            "calibration": calibration,
            "calibrations": calibrations,
            "takes": takes,
            "missing": sum(len(take.get("missingSides") or []) for take in takes),
            "changed": sum(len(take.get("changedSides") or []) for take in takes),
            "active": active_dict,
            "chips": chips,
            "next": self._with_import_flag(self._next_step(calibration, takes, calibrations)),
            "sources": sources,
        }
        self._overview["afterCalibration"] = self._after_calibration_step(
            self._overview["next"], takes)
        if not self._switching:
            self._stable_overview = {
                "session_id": self.selectedId, "calibration": calibration,
                "calibrations": calibrations, "takes": takes, "sources": sources,
            }
        return self._overview

    @Property("QVariantList", notify=overviewChanged)
    def selectedCalibrations(self):  # noqa: N802 - API QML
        """D17 : les calibrations de la session, la 1 d'abord (voir
        `_calibration_overview` : numéro, nom, format, état, prises qui la
        suivent, ``removable``)."""
        return [dict(c) for c in self._build_overview().get("calibrations") or []]

    @Property("QVariantMap", notify=overviewChanged)
    def selectedMoves(self):  # noqa: N802 - API QML
        """Repères des prises mises dans une nouvelle session : ``out`` (liste
        de {text, sessionId, linked}) pour la session d'origine, ``in``
        ({text, sessionId, linked}) pour la nouvelle. ``linked`` : l'autre
        session existe encore, son nom l'ouvre."""
        sid = self.selectedId
        if not sid:
            return {"out": [], "in": {}}
        moves = sc.take_moves(sid)
        names = {str(r.get("sessionId") or r.get("session_id") or ""): str(r.get("name") or "")
                 for r in self._all_rows()}

        def name_of(entry: dict) -> tuple[str, bool]:
            other = str(entry.get("session_id") or "")
            return (names.get(other) or str(entry.get("name") or "")), other in names

        out = []
        for entry in moves["out"]:
            name, linked = name_of(entry)
            count = max(1, int(entry.get("count") or 1))
            out.append({"text": MOVED_OUT_TEXT.format(count=count, plural="s" if count > 1 else "",
                                                      name=name),
                        "name": name, "sessionId": str(entry["session_id"]), "linked": linked})
        came = {}
        if moves["in"]:
            name, linked = name_of(moves["in"])
            came = {"text": MOVED_IN_TEXT.format(name=name), "name": name,
                    "sessionId": str(moves["in"]["session_id"]), "linked": linked}
        return {"out": out, "in": came}

    @Property("QVariantMap", notify=overviewChanged)
    def selectedCalibration(self):
        return dict(self._build_overview()["calibration"])

    def tab_checks(self) -> dict:
        """Coches des onglets, lues dans les règles : ``sync`` (R1 de la mire
        ou de la prise ouverte) et ``calibration`` (R2 de la session). None :
        rien d'ouvert dans une session, l'établi répond."""
        overview = self._build_overview() if self.selectedId else {}
        active = overview.get("active") or {}
        sync = None
        if active.get("kind") == sc.KIND_TAKE:
            sync = any(t["synced"] for t in overview["takes"] if t["pairId"] == active["pairId"])
        elif active.get("kind") == sc.KIND_CALIBRATION:
            number = sc.calibration_number(active.get("pairId") or None)
            sync = any(c["synced"] for c in overview["calibrations"] if int(c["number"]) == number)
        calibration = any(c["state"] == session_rules.CALIBRATION_PRESENT
                          for c in overview["calibrations"]) if active.get("kind") else None
        return {"sync": sync, "calibration": calibration}

    @Property("QVariantMap", notify=overviewChanged)
    def measureCalibration(self):  # noqa: N802 - API QML
        """Sélecteur « Calibration » de Mesure, pour la prise ouverte :
        ``visible`` (la session a au moins deux calibrations), ``labels`` et
        ``numbers`` (ses calibrations calculées), ``index`` (celle de la
        prise), ``locked`` et ``lockText`` (la prise a des longueurs : elle
        garde la sienne). Le choix passe par `setTakeCalibration`."""
        overview = self._build_overview()
        active = overview["active"]
        take = next((t for t in overview["takes"]
                     if active.get("kind") == sc.KIND_TAKE and t["pairId"] == active.get("pairId")), None)
        choices = (take or {}).get("calibrationChoices") or []
        return {
            "visible": bool(take and take["showCalibration"]),
            "pairId": take["pairId"] if take else "",
            "labels": [c["label"] for c in choices],
            "numbers": [c["number"] for c in choices],
            "index": next((i for i, c in enumerate(choices) if c["current"]), -1),
            "locked": bool(take and take["calibrationLocked"]),
            "lockText": take["calibrationLockText"] if take else "",
        }

    @Property("QVariantList", notify=overviewChanged)
    def selectedTakes(self):
        return [dict(t) for t in self._build_overview()["takes"]]

    @Property("QVariantMap", notify=overviewChanged)
    def activeContext(self):
        return dict(self._build_overview()["active"])

    @Property("QVariantList", notify=overviewChanged)
    def contextChips(self):
        return [dict(c) for c in self._build_overview()["chips"]]

    @Property("QVariantMap", notify=overviewChanged)
    def nextStep(self):
        return dict(self._build_overview()["next"])

    @Property("QVariantList", notify=overviewChanged)
    def calibrationSources(self):
        return [dict(s) for s in self._build_overview()["sources"]]

    # ── Vidéos à relier (lot C) ───────────────────────────────────────

    @staticmethod
    def _missing_text(count: int, mire: bool = False) -> str:
        """« 3 vidéos introuvables : le disque a peut-être changé de lettre. »"""
        if count <= 0:
            return ""
        what = "vidéo de la mire" if mire else "vidéo"
        if count == 1:
            return f"1 {what} introuvable : {MISSING_HINT}"
        what = "vidéos de la mire" if mire else "vidéos"
        return f"{count} {what} introuvables : {MISSING_HINT}"

    @Property(int, notify=overviewChanged)
    def missingCount(self):  # noqa: N802 - API QML
        """Vidéos des prises de la session que l'application ne trouve plus."""
        return int(self._build_overview().get("missing", 0))

    @Property(str, notify=overviewChanged)
    def missingText(self):  # noqa: N802 - API QML
        return self._missing_text(self.missingCount)

    @Property(str, notify=selectedChanged)
    def mediaFolder(self):  # noqa: N802 - API QML
        """Dossier des vidéos retenu pour la session ("" s'il n'y en a pas)."""
        return str(self._selected.get("media_folder") or "")

    @Property(bool, notify=relinkChanged)
    def relinkBusy(self):  # noqa: N802 - API QML
        return self._relink_busy

    @Property(float, notify=relinkChanged)
    def relinkProgress(self):  # noqa: N802 - API QML
        """Avancement de la recherche, de 0 à 1 (0 tant qu'il est inconnu)."""
        if self._relink_total <= 0:
            return 0.0
        return max(0.0, min(1.0, self._relink_done / float(self._relink_total)))

    @Property(str, notify=relinkChanged)
    def relinkProgressText(self):  # noqa: N802 - API QML
        return self._relink_text

    def _set_relink_busy(self, value: bool) -> None:
        self._relink_busy = bool(value)
        if not value:
            self._relink_done = self._relink_total = 0
            self._relink_text = ""
        self._set_busy(bool(value), BUSY_RELINK_TEXT)
        self.relinkChanged.emit()

    def _on_relink_progress(self, done: int, total: int, name: str) -> None:
        self._relink_done, self._relink_total = int(done), int(total)
        self._relink_text = (
            f"Vérification de {name} ({min(done + 1, total)} sur {total})" if name
            else "Recherche des vidéos…"
        )
        self.relinkChanged.emit()

    @Slot(result=str)
    def videoStartFolder(self) -> str:  # noqa: N802 - API QML
        """Dossier où s'ouvre tout choix de vidéos (lot T, E1) : celui des
        vidéos de la session choisie (celle qui reçoit l'import), sinon le dernier dossier choisi dans
        l'application, sinon "" (le système décide). Un seul point, lu par
        Synchronisation, Calibration, Mesure et la fenêtre d'import, à relire
        à chaque ouverture du choix (c'est un slot, pas une propriété liée)."""
        start = self._relink_start_dir()
        if start:
            return start
        last = Path(self._last_video_folder) if self._last_video_folder else None
        try:
            return str(last) if last is not None and last.is_dir() else ""
        except OSError:
            return ""

    @Slot(str)
    def rememberVideoFolder(self, path: str) -> None:  # noqa: N802 - API QML
        """Retient le dossier d'une vidéo choisie, pour le prochain choix."""
        text = str(path or "")
        if text.startswith("file:"):
            from PySide6.QtCore import QUrl

            text = QUrl(text).toLocalFile()
        if not text:
            return
        folder = Path(text)
        self._last_video_folder = str(folder if folder.is_dir() else folder.parent)

    def _relink_start_dir(self) -> str:
        """Dossier proposé par le sélecteur : le plus proche qui existe encore."""
        folder = Path(self.mediaFolder) if self.mediaFolder else None
        while folder is not None and str(folder) not in ("", "."):
            try:
                if folder.is_dir():
                    return str(folder)
            except OSError:
                pass
            if folder.parent == folder:
                break
            folder = folder.parent
        return ""

    def _mire_missing(self) -> list[str]:
        """Chemins enregistrés des vidéos de la mire qui sont introuvables."""
        sid = self.selectedId
        if not sid:
            return []
        mire = sc.read_videos(sc.source_dir(sc.make_context(sid, sc.KIND_CALIBRATION)))
        return [path for path in mire if path and not Path(path).is_file()]

    def _relink_refusal(self) -> str:
        if not self.selectedId:
            return "Choisissez d'abord une session"
        if not self._db_ok:
            return "Base d'annotations indisponible"
        return self._workers_busy()

    @Slot()
    def relinkFromFolder(self):  # noqa: N802 - API QML
        """« Indiquer le dossier des vidéos » : un dossier répare toutes les prises."""
        reason = self._relink_refusal()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return
        from PySide6.QtWidgets import QFileDialog

        folder = QFileDialog.getExistingDirectory(
            None, f"Dossier des vidéos de « {self.selectedName} »", self._relink_start_dir(),
        )
        if folder:
            self.relinkFolder(folder)

    @Slot(str, result=bool)
    def relinkFolder(self, folder: str) -> bool:  # noqa: N802 - API QML
        """Cherche sous `folder` les vidéos introuvables de la session et les relie.

        Par la fin de leur ancien chemin (disque qui a changé de lettre,
        dossier déplacé), par leur nom, puis par leur taille et leur
        empreinte (fichier renommé) ; sous-dossiers compris. Seules les
        vidéos d'empreinte identique sont reliées sans rien demander ; les
        autres attendent une confirmation explicite. Le travail se fait hors
        du fil de l'interface (`relinkBusy`, `relinkProgress`).
        """
        reason = self._relink_refusal()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        folder = _local_path(folder)
        if not folder or not Path(folder).is_dir():
            self._set_status(f"Dossier introuvable : {folder}", NOTICE_WARNING)
            return False
        session_id = self.selectedId
        mire = self._mire_missing()
        if self.missingCount <= 0 and not self._build_overview().get("changed") and not mire:
            self._set_status("Toutes les vidéos de la session sont en place", NOTICE_INFO)
            return False
        self._set_relink_busy(True)
        self._on_relink_progress(0, 0, "")

        def worker():
            try:
                import fish_annotate as fa

                self._ensure_fv()
                plan = fa.plan_session_relink(
                    session_id, folder, progress=self._relinkProgressed.emit,
                )
                applied = fa.apply_session_relink(session_id, plan.get("found") or [])
                moved = fa.locate_moved_files(folder, mire) if mire else {}
                self._relinkDone.emit({
                    "ok": True, "session_id": session_id, "folder": folder,
                    "relinked": applied.get("relinked") or [],
                    "refused": applied.get("refused") or [],
                    "different": plan.get("different") or [],
                    "not_found": plan.get("not_found") or [],
                    "mire": moved, "mire_missing": mire,
                })
            except Exception as exc:  # noqa: BLE001 - message rendu à l'interface
                self._relinkDone.emit({"ok": False, "message": str(exc)})

        threading.Thread(target=worker, daemon=True).start()
        return True

    @Slot(str, str)
    def relinkTake(self, pairId: str, side: str):  # noqa: N802,N803 - API QML
        """« Relier… » d'une prise : choisir le fichier d'une vidéo introuvable."""
        reason = self._relink_refusal()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return
        target = self._relink_target(pairId, side)
        if target is None:
            self._set_status("Cette prise n'a pas de vidéo à relier", NOTICE_INFO)
            return
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(
            None,
            f"Retrouver {target['name']} ({target['label']})",
            self._relink_start_dir(),
            "Vidéos (*.mp4 *.avi *.mov *.mkv);;Tous (*.*)",
        )
        if path:
            self.relinkTakeFile(pairId, target["side"], path)

    def _relink_target(self, pair_id: str, side: str) -> dict | None:
        """Vidéo à relier d'une prise : le côté demandé, sinon le premier introuvable."""
        idx = self._pair_index(pair_id)
        if idx < 0:
            return None
        pair = self._pairs()[idx]
        sides = [side] if side in ("left", "right") else ["left", "right"]
        for name in sides:
            media_id = str(pair.get(f"{name}_media_id") or "")
            if not media_id:
                continue
            if side not in ("left", "right") and self._side_state(pair, name) not in (
                FILE_MISSING, FILE_CHANGED,
            ):
                continue
            path = str(pair.get(f"{name}_path") or "")
            return {
                "side": name, "media_id": media_id, "old_path": path,
                "name": (pair.get(name) or {}).get("name") or Path(path).name,
                "label": f"{self._pair_phrase(pair, capital=True)}, vidéo {'gauche' if name == 'left' else 'droite'}",
                "measures": int(pair.get("measurement_count", 0) or 0),
            }
        return None

    @Slot(str, str, str, result=bool)
    def relinkTakeFile(self, pairId: str, side: str, path: str, force: bool = False) -> bool:  # noqa: N802,N803
        """Relie une vidéo d'une prise au fichier `path`.

        Un fichier d'empreinte différente n'est jamais relié sans une
        confirmation explicite qui dit ce que cela change.
        """
        reason = self._relink_refusal()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        target = self._relink_target(pairId, side)
        path = _local_path(path)
        if target is None or not path:
            return False
        session_id = self.selectedId
        self._set_relink_busy(True)
        self._on_relink_progress(0, 1, Path(path).name)

        def worker():
            try:
                import fish_annotate as fa
                from src.annodb.relink import FingerprintMismatch

                self._ensure_fv()
                try:
                    done = fa.relink_session_media(
                        session_id, target["media_id"], path, force=force,
                    )
                except FingerprintMismatch as exc:
                    self._relinkDone.emit({
                        "ok": True, "session_id": session_id, "single": True,
                        "mismatch": str(exc), "target": target, "path": path,
                        "pair_id": pairId,
                    })
                    return
                self._relinkDone.emit({
                    "ok": True, "session_id": session_id, "single": True,
                    "relinked": [dict(done, name=target["name"])], "forced": force,
                })
            except Exception as exc:  # noqa: BLE001 - message rendu à l'interface
                self._relinkDone.emit({"ok": False, "message": str(exc)})

        threading.Thread(target=worker, daemon=True).start()
        return True

    def applyRelinkedPaths(self, session_id: str, mapping: dict[str, str]) -> None:  # noqa: N802
        """Les `videos.txt` de la session suivent, puis les écrans relisent."""
        if mapping:
            try:
                sc.repoint_videos(session_id, mapping)
            except OSError as exc:
                self._logs.append(f"[!] Vidéos reliées, établi non mis à jour : {exc}")
        self.refresh()
        self._overview_dirty()
        active = sc.read_active()
        if mapping and active is not None and active.get("session_id") == session_id:
            # Synchronisation, Calibration et Mesure rouvrent les vidéos retrouvées.
            self._after_context_change(reload=True)

    def _finish_relink(self, result: dict) -> None:
        self._set_relink_busy(False)
        if not result.get("ok"):
            text = str(result.get("message", "Recherche des vidéos interrompue"))
            self._set_status(text, NOTICE_ERROR)
            self._logs.append(f"[!] Vidéos à relier : {text}")
            return
        session_id = str(result.get("session_id", ""))
        if result.get("mismatch"):
            self._confirm_forced_relink(result)
            return
        relinked = list(result.get("relinked") or [])
        mapping = {
            str(item.get("old_path", "")): str(item.get("path", ""))
            for item in relinked if item.get("old_path") and item.get("path")
        }
        mire = dict(result.get("mire") or {})
        mapping.update(mire)
        self.applyRelinkedPaths(session_id, mapping)
        for item in relinked:
            # Reliée par l'empreinte rapide : l'empreinte complète, la
            # preuve, est refaite en tâche de fond (D15).
            self._verdicts.pop(str(item.get("media_id", "")), None)
        self._queue_proofs([str(item.get("media_id", "")) for item in relinked if item.get("media_id")])
        for item in relinked:
            self._logs.append(f"Vidéo reliée : {item.get('old_path', '')} -> {item.get('path', '')}")
        for old, new in mire.items():
            self._logs.append(f"Vidéo de la mire reliée (par son nom) : {old} -> {new}")
        if result.get("single"):
            name = str((relinked[0] if relinked else {}).get("name", ""))
            text = f"Vidéo « {name} » reliée"
            if result.get("forced"):
                text += " au fichier choisi, malgré une empreinte différente"
            self._set_status(text, NOTICE_SUCCESS)
            return
        different = list(result.get("different") or [])
        left_aside = list(result.get("not_found") or []) + list(result.get("refused") or [])
        mire_left = [
            Path(old).name for old in result.get("mire_missing") or [] if old not in mire
        ]
        parts = []
        count = len(relinked) + len(mire)
        if count:
            takes = {str(item.get("pair_id", "")) for item in relinked}
            detail = f" ({_plural(len(takes), 'prise')} réparée{'s' if len(takes) > 1 else ''})" if takes else ""
            parts.append(
                f"{_plural(count, 'vidéo')} reliée{'s' if count > 1 else ''}{detail}"
            )
        names = [str(item.get("name", "")) for item in left_aside] + mire_left
        if names:
            parts.append(
                f"{len(names)} introuvable{'s' if len(names) > 1 else ''} dans ce dossier : "
                + ", ".join(names)
            )
        if different:
            parts.append(
                f"{len(different)} à confirmer : même nom, contenu différent"
            )
        if not parts:
            parts.append("Aucune vidéo de la session n'a été trouvée dans ce dossier")
        kind = NOTICE_SUCCESS if count and not names and not different else NOTICE_WARNING
        self._set_status(" ; ".join(parts), kind)
        self._logs.append(self._status)
        if different:
            self._confirm_different(session_id, different)

    def _different_fact(self, item: dict) -> str:
        side = "gauche" if item.get("side") == "left" else "droite"
        return (
            f"{self._take_label(str(item.get('pair_id', '')))}, vidéo {side} : "
            f"{Path(str(item.get('new_path', ''))).name} ({item.get('reason', '')})"
        )

    def _confirm_different(self, session_id: str, items: list[dict]) -> None:
        """Fichiers du même nom mais d'empreinte différente : jamais reliés sans un oui."""
        count = len(items)

        def force():
            self._force_relink(session_id, items)

        spec = {
            "title": (
                "Relier quand même cette vidéo ?" if count == 1
                else f"Relier quand même ces {count} vidéos ?"
            ),
            "text": (
                "Le fichier trouvé porte le même nom que la vidéo d'origine, mais son "
                "contenu n'est pas le même : ce n'est peut-être pas le même enregistrement."
                if count == 1 else
                "Les fichiers trouvés portent le même nom que les vidéos d'origine, mais "
                "leur contenu n'est pas le même : ce ne sont peut-être pas les mêmes "
                "enregistrements."
            ),
            "facts": [self._different_fact(item) for item in items],
            "keep": "Les mesures déjà faites resteront attachées aux fichiers choisis.",
            "action": "Relier quand même",
            "destructive": True,
        }
        if not self._ask(spec, force):
            self._logs.append(
                "[!] Vidéos d'empreinte différente laissées de côté : personne pour confirmer"
            )

    def _force_relink(self, session_id: str, items: list[dict]) -> None:
        reason = self._workers_busy()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return
        self._set_relink_busy(True)
        self._on_relink_progress(0, len(items), "")

        def worker():
            try:
                import fish_annotate as fa

                self._ensure_fv()
                applied = fa.apply_session_relink(session_id, items, force=True)
                self._relinkDone.emit({
                    "ok": True, "session_id": session_id,
                    "relinked": applied.get("relinked") or [],
                    "refused": applied.get("refused") or [],
                })
            except Exception as exc:  # noqa: BLE001
                self._relinkDone.emit({"ok": False, "message": str(exc)})

        threading.Thread(target=worker, daemon=True).start()

    def _confirm_forced_relink(self, result: dict) -> None:
        """Une vidéo choisie à la main n'a pas l'empreinte attendue : on demande."""
        target = dict(result.get("target") or {})
        path = str(result.get("path", ""))
        pair_id = str(result.get("pair_id", ""))
        measures = int(target.get("measures", 0) or 0)

        def force():
            self.relinkTakeFile(pair_id, str(target.get("side", "")), path, True)

        keep = (
            f"Les {_plural(measures, 'mesure')} de la prise resteront attachées à ce fichier."
            if measures else "La prise n'a pas encore de mesure."
        )
        spec = {
            "title": f"Relier « {target.get('name', '')} » à ce fichier quand même ?",
            "text": str(result.get("mismatch", "")),
            "facts": [f"{target.get('label', '')} : {Path(path).name}"],
            "keep": keep,
            "action": "Relier quand même",
            "destructive": True,
        }
        if not self._ask(spec, force):
            self._set_status(str(result.get("mismatch", "")), NOTICE_WARNING)

    @Slot()
    def runNextStep(self):
        """Bouton principal : bon contexte, bonne page."""
        self._run_step(self.nextStep)

    @Slot()
    def runAfterCalibrationStep(self):
        """Bouton principal de la page Calibration (voir `afterCalibrationStep`)."""
        self._run_step(self.afterCalibrationStep)

    @Property("QVariantMap", notify=overviewChanged)
    def afterCalibrationStep(self):
        return dict(self._build_overview().get("afterCalibration") or self._build_overview()["next"])

    def _run_step(self, step: dict) -> None:
        kind = step.get("kind")
        if kind == "none":
            self._set_status("Choisissez ou créez une session", NOTICE_WARNING)
            return
        if kind == STEP_RELINK:
            # Depuis l'Accueil ou la barre : la page Sessions montre le bandeau ;
            # depuis la page Sessions, le sélecteur de dossier s'ouvre.
            if self._current_page() == _pages().PAGE_SESSIONS:
                self.relinkFromFolder()
            else:
                self._go_to_page(_pages().PAGE_SESSIONS)
                self._set_status(self.missingText, NOTICE_WARNING)
            return
        if kind == "load_calibration_videos":
            # La mire se choisit dans la fenêtre d'ajout, en mode « mire ».
            self.requestMireVideos()
            return
        if kind in ("sync_calibration", "calibrate"):
            if not self.activateCalibrationNumber(int(step.get("number") or sc.DEFAULT_CALIBRATION)):
                return
        elif kind in ("sync_take", "measure_take"):
            pair_id = str(step.get("pairId", ""))
            target = sc.make_context(self.selectedId, sc.KIND_TAKE, pair_id)

            def go() -> bool:
                # Après vérification des vidéos de la prise (D15).
                return self._show_take(
                    target, int(step.get("page", -1)),
                    lambda: self._set_status(f"Session « {self.selectedName} » · {step.get('label', '')}"))

            if self._pair_index(pair_id) < 0:
                self._set_status("Prise introuvable dans cette session", NOTICE_WARNING)
                return
            self._open_take_checked(pair_id, go)
            return
        page = int(step.get("page", -1))
        if page >= 0:
            self._go_to_page(page)
        if kind == "add_takes":
            self.addTakesRequested.emit()
        self._set_status(f"Session « {self.selectedName} » · {step.get('label', '')}")

    @Slot()
    def requestAddTakes(self):
        """Ouvre l'ajout des vidéos du site depuis une autre page (Mesure vide).

        La page Sessions n'existe qu'une fois affichée : on y va, puis on
        demande la fenêtre d'ajout au tour suivant de la boucle d'événements,
        quand la page a été créée (rien ne reste accroché à la page quittée).
        """
        if not self.selectedId:
            self._set_status("Choisissez ou créez une session", NOTICE_WARNING)
            return
        self._go_to_page(_pages().PAGE_SESSIONS)
        QTimer.singleShot(0, self, self.addTakesRequested.emit)

    def _open_picker(self, mode: str, left: str = "", right: str = "") -> None:
        """Ouvre la fenêtre d'ajout de la page Sessions, au bon mode.

        La page n'existe qu'une fois affichée : on y va, puis la fenêtre est
        demandée au tour suivant de la boucle d'événements.
        """
        self._go_to_page(_pages().PAGE_SESSIONS)
        QTimer.singleShot(
            0, self, lambda: self.videoPickerRequested.emit(mode, left or "", right or "")
        )
        if mode == PICKER_TAKES and not (left or right):
            QTimer.singleShot(0, self, self.addTakesRequested.emit)

    @Slot()
    def requestNewSession(self):  # noqa: N802 - API QML
        """Un import demandé sans session : la page Sessions ouvre « Nouvelle session »."""
        self._go_to_page(_pages().PAGE_SESSIONS)
        QTimer.singleShot(0, self, self.newSessionRequested.emit)
        self._set_status(NO_SESSION_TEXT, NOTICE_INFO)

    @Slot()
    def requestMireVideos(self):  # noqa: N802 - API QML
        """Bloc Calibration : choisir les deux vidéos de la mire de la session."""
        if not self.selectedId:
            self.requestNewSession()
            return
        self._open_picker(PICKER_MIRE)

    @Slot(str)
    def requestImport(self, mode: str = PICKER_HOME):  # noqa: N802 - API QML
        """Le bouton « Importer… » d'un volet ou d'une page : la fenêtre
        Importer, sur la page affichée (barre de session) ou sur Sessions.

        ``mode`` : une option de `IMPORT_MODES` (l'accueil par défaut).
        Sans session : « Nouvelle session ».
        """
        if not self.selectedId:
            self.requestNewSession()
            return
        mode = mode if str(mode).split(":")[0] in IMPORT_MODES else PICKER_HOME
        QTimer.singleShot(0, self, lambda: self.importRequested.emit(mode))

    @Property("QVariantMap", notify=boardHintsChanged)
    def boardHints(self):  # noqa: N802 - API QML
        """Chemin -> nombre d'images où la mire se voit (`board_hint`), pour
        les vidéos déjà lues. La fenêtre Importer s'en sert quand le format ne
        suffit pas à dire quelle paire est la mire."""
        from src.util import board_hint

        out = {}
        for path in list(self._board_paths):
            value = board_hint.cached(path)
            if value is not None:
                out[path] = int(value)
        return out

    @Slot("QVariantList")
    def requestBoardHints(self, paths) -> None:  # noqa: N802 - API QML
        """Lit, hors du fil de l'interface, les vidéos pas encore lues ;
        `boardHintsChanged` à la fin."""
        import threading

        from src.util import board_hint

        wanted = [str(p) for p in (paths or []) if p]
        self._board_paths.update(wanted)
        todo = [p for p in wanted if board_hint.cached(p) is None]
        if not todo:
            self.boardHintsChanged.emit()
            return

        previous = self._board_thread

        def work():
            # Une seule lecture à la fois : la précédente finit d'abord.
            if previous is not None and previous.is_alive():
                previous.join()
            for path in todo:
                try:
                    board_hint.board_samples(path)
                except Exception:  # noqa: BLE001 - un indice, jamais un blocage
                    continue

        thread = threading.Thread(target=work, name="board-hints", daemon=True)
        self._board_thread = thread
        thread.start()

        # La fin est dite depuis le fil de l'interface : un signal émis par le
        # fil de lecture n'arrivait pas toujours à la fenêtre.
        def check():
            if thread.is_alive():
                QTimer.singleShot(BOARD_POLL_MS, self, check)
            else:
                self.boardHintsChanged.emit()

        QTimer.singleShot(BOARD_POLL_MS, self, check)

    @Slot()
    def requestVideoPicker(self):  # noqa: N802 - API QML
        """Un sélecteur de vidéo d'une autre page : la fenêtre du contexte actif.

        Contexte calibration : la mire. Prise ouverte : les vidéos du site.
        Sans session : « Nouvelle session ».
        """
        if not self.selectedId:
            self.requestNewSession()
            return
        if self.activeContextKind() == sc.KIND_TAKE:
            self._open_picker(PICKER_TAKES)
            self._set_status(ADD_FROM_SESSION_TEXT, NOTICE_INFO)
        else:
            self._open_picker(PICKER_MIRE)

    @Slot(str, str)
    def requestVideoPickerWith(self, left: str, right: str):  # noqa: N802 - API QML
        """Fichiers déposés sur une page : la fenêtre d'ajout, préremplie.

        Même règle que `requestVideoPicker` (mire en contexte calibration,
        vidéos du site sur une prise, « Nouvelle session » sans session) :
        la page qui reçoit le dépôt ne charge rien elle-même.
        """
        if not self.selectedId:
            self.requestNewSession()
            return
        left, right = _local_path(left), _local_path(right)
        if self.activeContextKind() == sc.KIND_TAKE:
            self._open_picker(PICKER_TAKES, left, right)
            self._set_status(ADD_FROM_SESSION_TEXT, NOTICE_INFO)
        else:
            self._open_picker(PICKER_MIRE, left, right)

    @Slot("QVariantList")
    def requestImportFiles(self, paths):  # noqa: N802 - API QML
        """Vidéos (ou dossiers) déposés n'importe où sur la fenêtre.

        Une seule règle (`util.dropped_videos`) et un seul chemin, quel que
        soit le nombre de paires : le tableau « Depuis le PC » de la fenêtre
        Importer, prérempli, avec sa colonne « Devient » (la mire n'y est
        proposée que si la session n'en a pas). Rien n'est ajouté avant sa
        validation. Sans session : « Nouvelle session ».
        """
        from src.util import dropped_videos

        files = dropped_videos.dropped_videos(paths)
        if not files:
            self._set_status(NO_DROPPED_VIDEO_TEXT, NOTICE_WARNING)
            return
        lefts, rights = dropped_videos.split_sides(files)
        if not self.selectedId:
            self.requestNewSession()
            return
        self._go_to_page(_pages().PAGE_SESSIONS)
        QTimer.singleShot(0, self, lambda: self.importFilesRequested.emit(lefts, rights))

    # ── Voir une vidéo avant de l'ajouter ──────────────────────────────

    def _video_info(self, path: str, wait: bool = False) -> dict:
        """Ce que la fenêtre d'ajout dit d'une vidéo, lu dans son en-tête.

        ``readable`` est faux pour un fichier vide, sans index, ou dont
        l'image n'a pas pu être décodée (codec non lu).
        """
        info = {"readable": False, "size": None, "meta": "", "preview": "", "duration": -1.0,
                "cloud": False, "pending": False}
        if not path:
            return info
        try:
            empty = Path(path).stat().st_size <= 0
        except OSError:
            return info
        if cloud_only(path):
            # OneDrive « à la demande » : lire l'en-tête téléchargerait toute
            # la vidéo sur le fil de l'interface (X9). Dit, jamais lu.
            info["cloud"] = True
            info["meta"] = "Pas encore sur ce PC (OneDrive)"
            return info
        if empty:
            return info
        if wait:
            meta = _probe(path)
        else:
            known, meta = _cached_probe(path)
            if not known:
                # Jamais lue sur le fil de l'interface : la sonde part sur un
                # fil à part, la ligne dit « lecture » en attendant.
                self._request_probes([path])
                known, meta = _cached_probe(path)
                if not known:
                    info["pending"] = True
                    info["meta"] = PROBE_PENDING_TEXT
                    return info
        if meta is None or meta.frame_count <= 0 or meta.width <= 0 or meta.height <= 0:
            return info
        info["size"] = (int(meta.width), int(meta.height))
        info["duration"] = float(meta.frame_count) / float(meta.fps) if meta.fps > 0 else -1.0
        info["meta"] = " · ".join(
            part for part in (
                format_duration(info["duration"]),
                calib_resolution.format_size(info["size"]),
                format_fps(meta.fps),
            ) if part
        )
        info["readable"] = path not in self._undecodable
        info["preview"] = self._preview_url(path)
        return info

    def _request_probes(self, paths: list[str]) -> None:
        """Sonde ces vidéos sur un fil à part (jamais un fichier OneDrive « en ligne »)."""
        todo = []
        for path in paths:
            if not path or cloud_only(path):
                continue
            known, _meta = _cached_probe(path)
            key = self._start_key(path)
            if known and (key is None or key in self._clip_starts):
                continue
            todo.append(path)
        if not todo:
            return
        with self._probe_lock:
            for path in todo:
                if path not in self._probe_todo:
                    self._probe_todo.append(path)
            start = not self._probe_running
            if start:
                self._probe_running = True
                self._probe_idle.clear()
        if start:
            threading.Thread(target=self._run_probes, daemon=True).start()

    @staticmethod
    def _start_key(path: str) -> tuple | None:
        try:
            st = Path(path).stat()
        except OSError:
            return None
        return (str(path), st.st_size, st.st_mtime_ns)

    def _run_probes(self) -> None:
        """Fil de travail : en-tête (durée, taille) et heure de début de chaque vidéo."""
        while True:
            with self._probe_lock:
                if not self._probe_todo:
                    self._probe_running = False
                    self._probe_idle.set()
                    break
                path = self._probe_todo.pop(0)
            try:
                # Taille d'abord, en-tête ensuite : une sonde mémorisée
                # (`_cached_probe`) garantit que la résolution l'est aussi, et
                # l'aperçu des prises ne relit rien sur le fil de l'interface.
                calib_resolution.video_size(path)
                _probe(path)
                key = self._start_key(path)
                if key is not None:
                    self._clip_starts[key] = take_pairing.container_start(path)
            except Exception:  # noqa: BLE001 - une vidéo abîmée ne casse rien
                pass
        try:
            self.probesReady.emit()
        except RuntimeError:
            pass  # contrôleur détruit entre-temps

    def waitProbes(self, timeout: float = 10.0) -> bool:  # noqa: N802
        """Attend la fin des sondes de la fenêtre d'ajout (tests et captures)."""
        from PySide6.QtCore import QCoreApplication

        end = time.perf_counter() + timeout
        while not self._probe_idle.is_set() and time.perf_counter() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        QCoreApplication.processEvents()
        return self._probe_idle.is_set()

    def _preview_url(self, path: str) -> str:
        """Adresse de l'aperçu s'il existe ; sinon il est demandé et "" est rendu."""
        dest = preview_path(path)
        if dest is None:
            return ""
        try:
            if dest.is_file():
                return QUrl.fromLocalFile(str(dest)).toString()
        except OSError:
            return ""
        with self._preview_lock:
            if path in self._preview_known:
                return ""
            self._preview_known.add(path)
            self._preview_queue.put((path, str(dest)))
            start = not self._preview_running
            if start:
                self._preview_running = True
                self._preview_idle.clear()
        if start:
            threading.Thread(target=self._run_previews, daemon=True).start()
        return ""

    def _run_previews(self) -> None:
        """Fil de travail : une image par vidéo, avec le décodeur des vignettes."""
        while True:
            with self._preview_lock:
                try:
                    video, dest = self._preview_queue.get_nowait()
                except queue.Empty:
                    self._preview_running = False
                    self._preview_idle.set()
                    return
            try:
                ok = take_thumbnails.generate_thumbnail(
                    video, Path(dest), width=PREVIEW_WIDTH, height=PREVIEW_HEIGHT,
                )
            except Exception:  # noqa: BLE001 - une vidéo abîmée ne casse rien
                ok = False
            if not ok:
                self._undecodable.add(video)
            url = QUrl.fromLocalFile(dest).toString() if ok else ""
            try:
                self.previewReady.emit(video, url, ok)
            except RuntimeError:
                return  # le contrôleur a été détruit entre-temps

    def waitPreviews(self, timeout: float = 10.0) -> bool:  # noqa: N802
        """Attend la fin des aperçus en cours (tests et captures)."""
        return self._preview_idle.wait(timeout)

    def _pair_video_notes(self, left: str, right: str, info_l: dict, info_r: dict) -> tuple[list, list]:
        """(vidéos illisibles, avertissements de résolution) d'une paire."""
        unreadable = [
            Path(path).name for path, info in ((left, info_l), (right, info_r))
            if path and not info["readable"] and not info.get("cloud") and not info.get("pending")
        ]
        notes = []
        size_l, size_r = info_l["size"], info_r["size"]
        if size_l and size_r and size_l != size_r:
            notes.append(
                f"Résolutions différentes : {calib_resolution.format_size(size_l)} à gauche, "
                f"{calib_resolution.format_size(size_r)} à droite"
            )
        return unreadable, notes

    @Slot(str, str, result="QVariantMap")
    def proposeMirePair(self, left: str, right: str):  # noqa: N802 - API QML
        """La paire de la mire telle que la fenêtre la montre avant de valider."""
        return self._mire_pair(left, right, wait=False)

    def _mire_pair(self, left: str, right: str, *, wait: bool) -> dict:
        """Ligne de la mire ; `wait` : sonder ici (validation) plutôt qu'à part."""
        left, right = _local_path(left), _local_path(right)
        info_l, info_r = self._video_info(left, wait=wait), self._video_info(right, wait=wait)
        unreadable, warnings = self._pair_video_notes(left, right, info_l, info_r)
        blocked = ""
        if unreadable:
            blocked = f"{UNREADABLE_LABEL} : {', '.join(unreadable)}"
        for path, info in ((left, info_l), (right, info_r)):
            if path and info.get("cloud") and not blocked:
                blocked = cloud_only_text(path)
        pending = [Path(p).name for p, info in ((left, info_l), (right, info_r)) if p and info.get("pending")]
        if pending and not blocked:
            blocked = f"{PROBE_PENDING_TEXT} : {', '.join(pending)}"
        # La prise faite des vidéos de la mire (décision du 30/11/2026) : ses
        # vidéos restent celles de la mire (remplacer une seule caméra de la
        # mire garde l'autre). Toute autre prise garde ses vidéos.
        mire_take = self._mire_take() if self.selectedId else None
        own = {
            self._normalize(str(mire_take.get(key) or "")).lower()
            for key in ("left_path", "right_path")
        } if mire_take else set()
        for path in (left, right):
            owner = self._owner_by_path(path)
            if owner and self._normalize(path).lower() in own and owner.get("session_id") == self.selectedId:
                continue
            if owner and not blocked:
                blocked = (
                    f"« {Path(path).name} » est déjà une vidéo d'une prise "
                    f"de la session « {owner.get('name', '')} »"
                )
        if left and right and self._normalize(left).lower() == self._normalize(right).lower():
            blocked = blocked or "La même vidéo est choisie à gauche et à droite"
        durations = [d for d in (info_l["duration"], info_r["duration"]) if d >= 0]
        return {
            "position": -1, "mire": True,
            "complete": bool(left and right),
            "missingSide": "" if (left and right) else ("left" if not left else "right"),
            "left": left, "right": right,
            "leftName": Path(left).name if left else "",
            "rightName": Path(right).name if right else "",
            "leftDurationText": format_duration(info_l["duration"]),
            "rightDurationText": format_duration(info_r["duration"]),
            "durationText": format_duration(min(durations)) if durations else "",
            "leftMeta": info_l["meta"], "rightMeta": info_r["meta"],
            "leftPreview": info_l["preview"], "rightPreview": info_r["preview"],
            "warning": " · ".join(([blocked] if blocked else []) + warnings),
            "toCheck": bool(warnings),
            "blocked": bool(blocked), "blockReason": blocked,
            "unreadable": bool(unreadable),
            "pairing": "", "pairingNote": "",
        }

    @Slot(str, str, result=bool)
    def setMireVideos(self, left: str, right: str) -> bool:  # noqa: N802 - API QML
        """Charge les deux vidéos de la mire de la session (bloc Calibration).

        Le contexte passe à la calibration, les vidéos sont posées dans
        Synchronisation comme si elles y avaient été choisies : la suite est
        « Synchroniser la mire ». Une vidéo illisible ou déjà rangée dans
        une prise est refusée.
        """
        row = self._mire_pair(left, right, wait=True)
        if not self.selectedId:
            self._set_status("Choisissez ou créez une session", NOTICE_WARNING)
            return False
        if not row["complete"]:
            self._set_status("La mire demande une vidéo gauche et une vidéo droite", NOTICE_WARNING)
            return False
        if row["blocked"]:
            self._set_status(row["blockReason"], NOTICE_WARNING)
            return False
        sync = self._sync_ctrl()
        if sync is None:
            return False
        # D17 : « Ajouter une calibration » : cette mire ouvre la calibration
        # suivante (2, 3...) ; sinon la calibration en cours.
        added = 0
        if self._new_calibration_pending:
            reason = self._workers_busy() or self._fish_in_progress()
            if reason:
                self._set_status(reason, NOTICE_WARNING)
                return False
            added = self._create_calibration_slot()
            if not added:
                return False
            self._new_calibration_pending = False
        number = added or self._current_calibration_number()
        if not self.activateCalibrationNumber(number):
            return False
        sync.setUserVideo(True, row["left"])
        sync.setUserVideo(False, row["right"])
        self._overview_dirty()
        step = str(self.nextStep.get("label", "")).lower()
        if added:
            self._set_status(CALIBRATION_ADDED_TEXT.format(
                label=CALIBRATION_LABEL.format(number=added),
                name=f"{row['leftName']} et {row['rightName']}", step=step), NOTICE_SUCCESS)
        else:
            self._set_status(
                f"Vidéos de la mire chargées : {row['leftName']} et {row['rightName']}. "
                f"Étape suivante : {step}.",
                NOTICE_SUCCESS,
            )
        self._logs.append(self._status)
        return True

    def _take_to_measure(self) -> dict | None:
        """La prise à mesurer, lue dans la règle R3 : la première prête, sinon
        la première qui reste à faire ; une prise dont la vidéo pose problème
        ne passe qu'en dernier (son ouverture le dira, D15)."""
        pending = [t for t in self._build_overview()["takes"]
                   if t["state"] != session_rules.TAKE_MEASURED and not t["measurementCount"]]
        pending.sort(key=lambda t: (t["state"] != session_rules.TAKE_READY,
                                    t["state"] == session_rules.TAKE_MISSING))
        return dict(pending[0]) if pending else None

    @Property("QVariantMap", notify=overviewChanged)
    def takeToMeasure(self):  # noqa: N802 - API QML
        """Mesure sans vidéo à l'écran : la prise ouverte (sa vidéo manque),
        sinon la prise à mesurer, sinon la première ; vide sans prise."""
        overview = self._build_overview()
        takes, active = overview["takes"], overview["active"]
        current = next((t for t in takes if active.get("kind") == sc.KIND_TAKE
                        and t["pairId"] == active.get("pairId")), None)
        return dict(current or self._take_to_measure() or (takes[0] if takes else {}))

    @Slot(result=bool)
    def openNextTakeToMeasure(self, navigate: bool = True) -> bool:
        """Première prise à mesurer dans Mesure, sinon la page Sessions."""
        takes = self.selectedTakes
        chosen = self._take_to_measure()
        if chosen is None:
            if navigate:
                self._go_to_page(_pages().PAGE_SESSIONS)
                self._set_status(
                    "Aucune prise à mesurer : ajoutez les vidéos du site"
                    if not takes else "Toutes les prises sont mesurées",
                    NOTICE_INFO,
                )
            return False
        target = sc.make_context(self.selectedId, sc.KIND_TAKE, chosen["pairId"])

        def go() -> bool:
            return self._show_take(
                target, _pages().PAGE_MEASURE if navigate else -1,
                lambda: self._set_status(f"Session « {self.selectedName} » · {chosen['label']} dans Mesure"))

        # Vidéos vérifiées avant d'ouvrir (D15) ; False tant que la
        # vérification tourne, la prise s'ouvrant ensuite si tout concorde.
        return self._open_take_checked(chosen["pairId"], go)

    # ── Ajout de prises en lot ────────────────────────────────────────

    @Slot("QVariantList", "QVariantList", result="QVariantList")
    def proposeTakePairs(self, leftPaths, rightPaths):  # noqa: N803
        """Paires gauche/droite proposées avant l'ajout (rien n'est écrit).

        Quand l'heure de début des vidéos est lisible (conteneur, sinon date
        du fichier), les paires se forment par recouvrement dans le temps :
        un fichier qui manque au milieu d'une série ne décale plus les paires
        suivantes (`take_pairing`). Sinon l'ordre des noms est gardé, et la
        fenêtre le dit (``pairingNote``).

        Chaque ligne dit si la paire est complète (``complete``) ; une ligne
        incomplète porte ``missingSide`` (« left » ou « right ») et ``position``
        -1 : elle restera de côté. Les paires complètes sont numérotées à la
        suite des prises existantes. ``toCheck`` : paire à vérifier avant
        d'ajouter (durées écartées de plus de 2 s, ou paire formée par le
        rang alors qu'une vidéo manque d'un côté). ``pairing`` vaut « time »
        ou « rank ».
        """
        return self._propose_take_pairs(leftPaths, rightPaths, manual=False)

    @Slot("QVariantList", "QVariantList", result="QVariantList")
    def proposeTakePairsByRank(self, leftPaths, rightPaths):  # noqa: N802,N803
        """Paires dans l'ordre des noms, sans regarder les heures.

        Sert quand l'utilisateur décale lui-même une caméra d'un cran dans la
        fenêtre d'ajout : son choix l'emporte sur la proposition.
        """
        return self._propose_take_pairs(leftPaths, rightPaths, manual=True)

    def _propose_take_pairs(self, leftPaths, rightPaths, *, manual: bool) -> list:  # noqa: N803
        lefts = sorted((_local_path(p) for p in (leftPaths or []) if _local_path(p)), key=_natural_key)
        rights = sorted((_local_path(p) for p in (rightPaths or []) if _local_path(p)), key=_natural_key)
        # OneDrive « en ligne seulement » d'abord : ces fichiers ne sont jamais
        # lus (X9). Les autres sont sondés sur un fil à part ; tant qu'une
        # sonde manque, la ligne dit « lecture » et n'est pas ajoutable.
        self._request_probes(lefts + rights)

        def known_duration(path: str) -> float:
            known, meta = _cached_probe(path)
            if not known or meta is None or meta.fps <= 0:
                return -1.0
            return float(meta.frame_count) / float(meta.fps)

        def known_format(path: str):
            known, meta = _cached_probe(path)
            if not known or meta is None:
                return None
            return take_pairing.format_key(meta.width, meta.height, meta.fps)

        left_durations = [known_duration(path) for path in lefts]
        right_durations = [known_duration(path) for path in rights]
        if manual:
            pairing = take_pairing.by_rank(len(lefts), len(rights))
        else:
            paths_all = lefts + rights
            stamps = [self._clip_starts.get(self._start_key(path)) for path in paths_all]
            clips = take_pairing.describe(
                paths_all, left_durations + right_durations, stamps=stamps,
            )
            # Deux jeux de caméras (16:9 et 4:3) ajoutés ensemble : chacun
            # s'apparie à son format, avec sa propre horloge (N4).
            pairing = take_pairing.pair_by_format(
                clips[:len(lefts)], clips[len(lefts):],
                [known_format(path) for path in lefts], [known_format(path) for path in rights],
            )
        uneven = len(lefts) != len(rights)
        by_rank = pairing.method == take_pairing.METHOD_RANK
        grouped = pairing.method == take_pairing.METHOD_FORMAT
        if manual:
            note = PAIRING_MANUAL_NOTE
        elif grouped:
            note = pairing_format_note(pairing.groups)
        else:
            note = PAIRING_NOTES.get(
                (pairing.method, pairing.reason if by_rank else pairing.source), "",
            )
        if by_rank and uneven and lefts and rights:
            # Indécidable : rien ne dit quelle vidéo manque. On le dit, et
            # chaque paire est marquée à vérifier.
            note = f"{note} {PAIRING_UNEVEN_NOTE}".strip()
        mire = self._mire_videos()
        # Les prises s'ajoutent à la suite : la modale numérote à partir de là.
        # F12 : la prochaine prise prend la position qui suit la plus haute
        # (un retrait laisse un trou, jamais réutilisé), comme en base.
        position = max((int(p.get("position", 0) or 0) + 1 for p in self._pairs()),
                       default=int(self._selected.get("pair_count", 0) or 0))
        out = []
        for row_index, (left_index, right_index) in enumerate(pairing.pairs):
            # Ligne d'un groupe de format : son appariement à lui dit si la
            # paire tient à l'ordre des noms alors qu'une vidéo manque.
            group = pairing.groups[pairing.group_of[row_index]] if grouped else None
            row_by_rank = group["method"] == take_pairing.METHOD_RANK if group else by_rank
            row_uneven = group["uneven"] if group else uneven
            left = lefts[left_index] if left_index is not None else ""
            right = rights[right_index] if right_index is not None else ""
            complete = bool(left and right)
            dl = left_durations[left_index] if left_index is not None else -1.0
            dr = right_durations[right_index] if right_index is not None else -1.0
            info_l, info_r = self._video_info(left), self._video_info(right)
            unreadable, size_notes = self._pair_video_notes(left, right, info_l, info_r)
            warnings = []
            # Ambre : ce qui fausserait la mesure (format, paire peut-être
            # fausse). Gris : une information (durées). Décision du 30/11.
            cautions: list[str] = []
            notes: list[str] = []
            if unreadable:
                # Fichier vide, sans index ou au codec non lu : dit ici, et la
                # ligne ne peut pas être ajoutée.
                warnings.append(f"{UNREADABLE_LABEL} : {', '.join(unreadable)}")
            row_format = known_format(left) if left else None
            if complete and not unreadable:
                # Gauche et droite de tailles différentes : un détail (lot G).
                notes.extend(size_notes)
            if not complete:
                side = "gauche" if not left else "droite"
                warnings.append(
                    PAIRING_ALONE_FORMAT_TEXT.format(side=side, fmt=format_label(group["format"]))
                    if group else f"Aucune vidéo {side} : restera de côté"
                )
            elif dl >= 0 and dr >= 0 and abs(dl - dr) > max(
                    DURATION_TOLERANCE_S, DURATION_NOTE_RATIO * max(dl, dr)):
                notes.append(
                    f"Durées différentes : {format_duration(dl)} à gauche, "
                    f"{format_duration(dr)} à droite"
                )
            if complete and row_by_rank and row_uneven:
                cautions.append(PAIRING_UNEVEN_WARNING)
            warnings.extend(cautions + notes)
            to_check = bool(cautions)
            # La paire complète de la mire peut devenir une prise (geste
            # explicite : la ligne le propose) ; une seule de ses vidéos
            # mariée à une autre, jamais.
            from_mire = complete and self._is_mire_pair(left, right)
            mire_names = [] if from_mire else [
                Path(path).name for path in (left, right)
                if path and self._normalize(path).lower() in mire
            ]
            if from_mire:
                warnings.append(MIRE_TAKE_ROW_TEXT)
                notes.append(MIRE_TAKE_ROW_TEXT)
            for name in mire_names:
                warnings.append(MIRE_HALF_TEXT.format(name=name))
            for path in (left, right):
                owner = self._owner_by_path(path)
                if owner and owner.get("session_id") != self.selectedId:
                    text = f"« {Path(path).name} » est déjà dans la session « {owner.get('name', '')} »"
                    warnings.append(text)
                    notes.append(text)
            known = [d for d in (dl, dr) if d >= 0]
            # OneDrive pas encore sur ce PC (X9) : dit en premier, jamais lu.
            cloud_names = [
                path for path, info in ((left, info_l), (right, info_r))
                if path and info.get("cloud")
            ]
            warnings[:0] = [cloud_only_text(path) for path in cloud_names]
            pending = [
                Path(path).name for path, info in ((left, info_l), (right, info_r))
                if path and info.get("pending")
            ]
            if pending and not cloud_names:
                warnings[:0] = [f"{PROBE_PENDING_TEXT} : {', '.join(pending)}"]
            # Illisible, vidéo de la mire, pas encore sur ce PC ou en cours de
            # lecture : la ligne est montrée, pas ajoutée (la fenêtre refait la
            # proposition dès la fin des sondes, `probesReady`).
            blocked = bool(unreadable or mire_names or cloud_names or pending)
            out.append({
                "position": position if (complete and not blocked) else -1,
                "blocked": blocked,
                "blockReason": warnings[0] if blocked else "",
                "unreadable": bool(unreadable or mire_names or cloud_names),
                "pending": bool(pending),
                "leftMeta": info_l["meta"], "rightMeta": info_r["meta"],
                "leftPreview": info_l["preview"], "rightPreview": info_r["preview"],
                "complete": complete,
                "missingSide": "" if complete else ("left" if not left else "right"),
                "left": left,
                "right": right,
                "leftName": Path(left).name if left else "",
                "rightName": Path(right).name if right else "",
                "leftDurationText": format_duration(dl),
                "rightDurationText": format_duration(dr),
                # Durée utile de la prise : la plus courte des deux vidéos.
                "durationText": format_duration(min(known)) if known else "",
                "warning": " · ".join(warnings),
                "cautions": cautions,
                "notes": notes,
                # Format de la paire, pour la comparer à la mire choisie dans
                # la même fenêtre (rôle « Mire » ou « Mire et prise »).
                "formatKey": "x".join(str(v) for v in row_format) if row_format else "",
                "formatText": format_label(row_format) if row_format else "",
                "toCheck": to_check,
                "pairing": pairing.method,
                "pairingNote": note,
                # Paire de la mire de la session : prise possible, synchro reprise.
                "fromMire": from_mire,
            })
            if complete and not blocked:
                position += 1
        return out

    def _owner_by_path(self, path: str) -> dict | None:
        if not path or not self._db_ok:
            return None
        try:
            import fish_annotate as fa

            return fa.media_owner_by_path(path)
        except Exception:  # noqa: BLE001
            return None

    @Slot("QVariantList", result=int)
    def addTakes(self, pairs) -> int:
        """Rattache les paires complètes, dans l'ordre, à la suite.

        Une ligne sans vidéo d'un côté (une caméra arrêtée plus tôt) reste de
        côté au lieu de faire refuser tout le lot ; le message final la nomme.
        Renvoie le nombre de prises soumises (0 = rien à faire ou refus, dit
        par `takesAdded(0, message)` et à l'écran).
        """
        session_id = self.selectedId
        if not session_id:
            return self._refuse_takes("Choisissez d'abord la session qui reçoit les prises")
        if not self._db_ok:
            return self._refuse_takes("Base d'annotations indisponible")
        if self._busy:
            return self._refuse_takes("Un rattachement est déjà en cours…")
        clean: list[tuple[str, str]] = []
        alone: list[str] = []
        for item in pairs or []:
            if isinstance(item, dict):
                left, right = item.get("left", ""), item.get("right", "")
            else:
                seq = list(item or [])
                left, right = (seq + ["", ""])[:2]
            left, right = _local_path(left), _local_path(right)
            if not left and not right:
                continue
            if not left or not right:
                alone.append(Path(left or right).name)
                continue
            clean.append((left, right))
        if not clean:
            return self._refuse_takes(
                "Aucune paire complète à ajouter : chaque prise demande une vidéo gauche "
                "et une vidéo droite"
            )
        mire = self._mire_videos()
        from_mire: list[int] = []
        for index, (left, right) in enumerate(clean):
            if self._is_mire_pair(left, right):
                # La paire complète de la mire, choisie ici : un geste
                # explicite (30/11/2026). Elle reprendra la synchro de la mire.
                from_mire.append(index)
            for path in (left, right):
                if index not in from_mire and self._normalize(path).lower() in mire:
                    # Une seule vidéo de la mire mariée à une autre : refusée.
                    return self._refuse_takes(
                        MIRE_HALF_TEXT.format(name=Path(path).name) + ". Retirez-la de la liste."
                    )
                # Validation : la sonde est d'ordinaire déjà faite par la
                # proposition (fil à part) ; sinon elle est faite ici.
                info = self._video_info(path, wait=True)
                if info.get("cloud"):
                    return self._refuse_takes(cloud_only_text(path))
                if not info["readable"]:
                    # Fichier de 0 octet, index manquant, codec non lu : refus
                    # ici plutôt qu'un échec plus tard, dans Synchronisation.
                    return self._refuse_takes(
                        f"{UNREADABLE_LABEL} : « {Path(path).name} » est vide ou abîmée. "
                        "Retirez-la de la liste, ou recopiez le fichier."
                    )
        self._set_busy(True, BUSY_TAKES_TEXT)
        self._set_status(f"Rattachement de {_plural(len(clean), 'prise')}…")
        self._on_import_progress("", 0.0, 0.0)
        report = self._import_progress_reporter(clean)

        def worker():
            try:
                import fish_annotate as fa

                self._ensure_fv()
                result = fa.add_takes(session_id, clean, progress=report)
                new_ids = list(result.get("pair_ids") or [])
                seeded = waiting = 0
                if len(new_ids) == len(clean):
                    for index in from_mire:
                        left, right = clean[index]
                        if self._seed_mire_take(new_ids[index], left, right):
                            seeded += 1
                        else:
                            waiting += 1
                self._takesDone.emit({"ok": True, "count": len(new_ids), "pair_ids": new_ids,
                                      "session_id": session_id, "alone": alone,
                                      "mire_seeded": seeded, "mire_waiting": waiting})
            except Exception as exc:  # noqa: BLE001 - message rendu à l'interface
                self._takesDone.emit({"ok": False, "message": import_error_text(exc),
                                      "detail": f"{type(exc).__name__}: {exc}"})

        threading.Thread(target=worker, daemon=True).start()
        return len(clean)

    # ── Importer : la mire réutilisée comme prise, les rôles à l'import ───

    @Slot(result=int)
    def measureMireToo(self) -> int:  # noqa: N802 - API QML
        """« Mesurer aussi sur ces vidéos » : la paire de la mire devient
        aussi une prise de la session (décision de Thomas du 30/11/2026).

        Un seul geste, explicite. Même fichier, même décalage de synchro
        (repris de la mire, pas de seconde synchronisation) ; la calibration
        garde sa fenêtre In/Out (les poignées), la prise se mesure sur toute
        la vidéo. Passe par `addTakes` : mêmes règles, même message.
        """
        left, right = self._mire_pair_paths()
        if not (left and right):
            return self._refuse_takes(MIRE_TAKE_NO_VIDEOS_TEXT)
        existing = self._mire_take()
        if existing is not None:
            return self._refuse_takes(MIRE_TAKE_EXISTS_TEXT.format(
                label=self._take_phrase(str(existing.get("pair_id", "")))))
        return self.addTakes([{"left": left, "right": right}])

    @Property("QVariantMap", constant=True)
    def importTexts(self):  # noqa: N802 - API QML
        """Libellés partagés de la fenêtre Importer et des boutons qui l'ouvrent."""
        return {
            "importMire": IMPORT_MIRE_LABEL,
            "importTakes": IMPORT_TAKES_LABEL,
            "mireTakeAction": MIRE_TAKE_ACTION,
        }

    @Property("QVariantMap", notify=overviewChanged)
    def mireTakeOffer(self):  # noqa: N802 - API QML
        """Ce que dit l'option « Réutiliser la vidéo de la mire comme prise ».

        ``available`` : le geste est possible ; ``reason`` : pourquoi pas ;
        ``leftName, rightName, folder`` : la paire de la mire ; ``synced`` et
        ``offsetText`` : sa synchro, que la prise reprendra ; ``takeLabel`` :
        la prise qui porte déjà ces vidéos, s'il y en a une.
        """
        left, right = self._mire_pair_paths()
        frames = self._mire_sync_frames()
        existing = self._mire_take() if (left and right) else None
        take_label = self._take_label(str(existing.get("pair_id", ""))) if existing else ""
        take_phrase = self._take_phrase(str(existing.get("pair_id", ""))) if existing else ""
        if not self.selectedId:
            reason = NO_SESSION_TEXT
        elif not (left and right):
            reason = MIRE_TAKE_NO_VIDEOS_TEXT
        elif existing is not None:
            reason = MIRE_TAKE_EXISTS_TEXT.format(label=take_phrase)
        else:
            reason = ""
        offset = ""
        if frames is not None:
            delta = int(frames[1] - frames[0])
            offset = format_offset(delta)
        return {
            "available": not reason,
            "reason": reason,
            "action": MIRE_TAKE_ACTION,
            "actionShort": MIRE_TAKE_ACTION_SHORT,
            "leftName": Path(left).name if left else "",
            "rightName": Path(right).name if right else "",
            # Chemins complets : « Remplacer une vidéo de la mire » (options
            # avancées) part de la paire actuelle.
            "leftPath": left or "",
            "rightPath": right or "",
            "folder": str(Path(left).parent) if left else "",
            "synced": frames is not None,
            "offsetText": offset,
            "takeLabel": take_label,
        }

    @Slot("QVariantList", result=int)
    def importPairs(self, rows) -> int:  # noqa: N802 - API QML
        """Fenêtre Importer, « Depuis le PC » : chaque paire avec son rôle.

        ``role`` : « take » (nouvelle prise), « mire » (mire de la session),
        « both » (mire, et aussi une prise qui reprendra sa synchro). Une
        seule mire par session. La mire est posée d'abord (contexte
        calibration, tout de suite), puis les prises sont ajoutées en lot
        (`addTakes`, en tâche de fond, fin dite par `takesAdded`). Rend le
        nombre de paires traitées ; un refus est dit par `takesAdded(0,
        message)`. La mire seule ne passe pas par `takesAdded` : la fenêtre
        lit le nombre rendu, comme pour `setMireVideos`.
        """
        items = [dict(r.toVariant() if hasattr(r, "toVariant") else r) for r in (rows or [])]
        mires = [r for r in items if str(r.get("role", ROLE_TAKE)) in (ROLE_MIRE, ROLE_BOTH)]
        if len(mires) > 1:
            return self._refuse_takes("Une seule paire peut être la mire de la session")
        takes = [r for r in items if str(r.get("role", ROLE_TAKE)) in (ROLE_TAKE, ROLE_BOTH)]
        done = 0
        if mires:
            mire = mires[0]
            if not self.setMireVideos(str(mire.get("left", "")), str(mire.get("right", ""))):
                return self._refuse_takes(self._status or "Les vidéos de la mire n'ont pas été chargées")
            done += 1
        if takes:
            done += self.addTakes([{"left": r.get("left", ""), "right": r.get("right", "")}
                                   for r in takes])
        return done

    @Slot(str, result=bool)
    def openSessionById(self, sessionId: str) -> bool:  # noqa: N802,N803 - API QML
        """Fenêtre Importer, « Une paire déjà dans une session » : une autre
        session s'ouvre (page Sessions), rien n'est recréé."""
        if not sessionId or not self._select_by_id(sessionId):
            self._set_status("Session introuvable", NOTICE_WARNING)
            return False
        self._go_to_page(_pages().PAGE_SESSIONS)
        return True

    @Property("QVariantMap", notify=overviewChanged)
    def pairOrigin(self):  # noqa: N802 - API QML
        """D'où vient la paire de l'établi, en clair (volets Synchro,
        Calibration, Mesure) : ``kind`` (« mire », « take » ou vide),
        ``label`` (« Mire de la session », « Prise 2 »), ``leftName,
        rightName, folder``, ``synced`` et ``offsetText``."""
        empty = {"kind": "", "label": "", "leftName": "", "rightName": "",
                 "folder": "", "synced": False, "offsetText": "", "alsoTake": ""}
        ctx = sc.read_active()
        if not self.selectedId or ctx is None or ctx.get("session_id") != self.selectedId:
            return empty
        src = sc.source_dir(ctx)
        left, right = sc.read_videos(src)
        frames = sc.read_sync_frames(src)
        kind = "take" if ctx.get("kind") == sc.KIND_TAKE else "mire"
        label = (self._take_label(str(ctx.get("pair_id", ""))) if kind == "take"
                 else "Mire de la session")
        if kind == "mire" and len(self._slots()) > 1:
            label = f"Mire de la {CALIBRATION_LABEL.format(number=sc.calibration_number(ctx)).lower()}"
        also = ""
        if kind == "mire":
            existing = self._mire_take()
            also = self._take_label(str(existing.get("pair_id", ""))) if existing else ""
        elif self._is_mire_pair(left, right):
            also = "Mire de la session"
        offset = ""
        if frames is not None:
            delta = int(frames[1] - frames[0])
            offset = format_offset(delta)
        return {
            "kind": kind if (left or right) else "",
            "label": label,
            "leftName": Path(left).name if left else "",
            "rightName": Path(right).name if right else "",
            "folder": str(Path(left or right).parent) if (left or right) else "",
            "synced": frames is not None,
            "offsetText": offset,
            "alsoTake": also,
        }

    @Property("QVariantMap", notify=importProgressChanged)
    def importProgress(self):  # noqa: N802 - API QML
        """Ce que montre la ligne d'attente de l'import : ``text`` (« Empreinte
        de Runcam6_0016 »), ``count`` (« 1,2 / 3,8 Go ») et ``value`` (0 à 1,
        négatif tant que rien n'est lu)."""
        return dict(self._import_progress)

    def _on_import_progress(self, name: str, done: float, total: float) -> None:
        self._import_progress = {
            "text": FINGERPRINT_TEXT.format(name=name) if name else "",
            "count": bytes_progress_text(done, total) if total > 0 else "",
            "value": done / total if total > 0 else -1.0,
        }
        self.importProgressChanged.emit()

    def _import_progress_reporter(self, pairs: list[tuple[str, str]]):
        """Rappel `(chemin, octets lus, total du fichier)` pour `fa.add_takes` :
        il situe la lecture dans tout le lot et émet au plus dix fois par seconde."""
        sizes: dict[str, int] = {}
        for pair in pairs:
            for path in pair:
                try:
                    sizes[os.path.normcase(str(Path(path).resolve()))] = Path(path).stat().st_size
                except OSError:
                    pass
        before, total = {}, 0
        for key, size in sizes.items():
            before[key] = total
            total += size
        last = [0.0]
        # Deux caméras nomment souvent leurs fichiers pareil (LEFT/Runcam6_0016
        # et RIGHT/Runcam6_0016) : le dossier départage alors les deux.
        stems = Counter(Path(path).stem.lower() for pair in pairs for path in pair)

        def label(path) -> str:
            path = Path(path)
            return path.stem if stems[path.stem.lower()] <= 1 else f"{path.parent.name}/{path.stem}"

        def report(path, done: int, file_total: int) -> None:
            now = time.monotonic()
            if done < file_total and now - last[0] < IMPORT_PROGRESS_INTERVAL_S:
                return
            last[0] = now
            key = os.path.normcase(str(Path(path).resolve()))
            self._importProgress.emit(
                label(path), float(before.get(key, 0) + done), float(total or file_total))

        return report

    def _refuse_takes(self, message: str) -> int:
        """Ajout refusé avant tout travail : la fenêtre d'ajout le montre."""
        self._set_status(message)
        self._logs.append(f"[!] Ajout de prises : {message}")
        self.takesAdded.emit(0, message)
        return 0

    def _finish_takes(self, result: dict) -> None:
        self._set_busy(False)
        if not result.get("ok"):
            # La fenêtre d'ajout reste ouverte et montre le message, la saisie
            # conservée : pas de second message en bas de l'écran.
            message = str(result.get("message", "Rattachement refusé"))
            self._set_status(message)
            # Le détail technique reste au journal (R-ERREUR).
            self._logs.append(f"[!] Ajout de prises : {result.get('detail') or message}")
            self.takesAdded.emit(0, message)
            return
        count = int(result.get("count", 0))
        if not (count and self._start_session_if_due(str(result.get("session_id", "")))):
            self.refresh()
        # Lot G : une prise ajoutée prend la dernière calibration de la session.
        if count:
            self._apply_default_calibration([str(p) for p in result.get("pair_ids") or []], force=True)
        message = (
            f"{_plural(count, 'prise')} ajoutée{'s' if count > 1 else ''} à la session"
            if count else "Ces prises étaient déjà dans la session"
        )
        if int(result.get("mire_seeded", 0) or 0):
            message += " ; la prise faite des vidéos de la mire reprend sa synchronisation"
        if int(result.get("mire_waiting", 0) or 0):
            message += f" ; {MIRE_TAKE_WAITS_SYNC_TEXT[0].lower()}{MIRE_TAKE_WAITS_SYNC_TEXT[1:]}"
        alone = [str(name) for name in result.get("alone") or []]
        if alone:
            message += (
                f" ; {len(alone)} vidéos restées de côté, sans partenaire : {', '.join(alone)}"
                if len(alone) > 1 else f" ; 1 vidéo restée de côté, sans partenaire : {alone[0]}"
            )
        if count:
            step = str(self.nextStep.get("label", "") or "")
            if step:
                message += f". Étape suivante : {step[:1].lower()}{step[1:]}"
        self._set_status(message, NOTICE_WARNING if alone else NOTICE_SUCCESS)
        self._logs.append(message)
        self._overview_dirty()
        # Les nouvelles prises montrent leur image sans attendre un passage
        # par une autre page.
        self.requestThumbnails()
        self.takesAdded.emit(count, message)

    @Slot(str, result=bool)
    def detachTake(self, pairId: str) -> bool:  # noqa: N803
        idx = self._pair_index(pairId)
        if idx < 0:
            self._set_status("Prise introuvable dans cette session", NOTICE_WARNING)
            return False
        removed = self._pair_phrase(self._pairs()[idx], capital=True)
        reason = self._workers_busy()
        if reason:
            self._set_status(reason, NOTICE_WARNING)
            return False
        try:
            import fish_annotate as fa

            self._ensure_fv()
            row = fa.detach_media_pair(pairId)
        except ValueError as exc:
            self._set_status(str(exc).replace("Cette prise", f"La {self._take_phrase(pairId)}", 1),
                             NOTICE_WARNING)
            return False
        except Exception as exc:  # noqa: BLE001
            self._set_status(str(exc), NOTICE_ERROR)
            self._logs.append(f"[!] Retrait de prise : {exc}")
            return False
        if row is None:
            self._set_status("Prise introuvable", NOTICE_WARNING)
            return False
        active = sc.read_active()
        if active and active.get("kind") == sc.KIND_TAKE and active.get("pair_id") == pairId:
            # L'établi de la prise est rangé (dossier conservé), puis la
            # session revient sur sa calibration.
            self._switch_context(sc.make_context(self.selectedId, sc.KIND_CALIBRATION))
            with self.quietLoads():
                self._measure.resetForNewSession()
        self.refresh()
        self._overview_dirty()
        self._set_status(f"{removed} retirée de la session", NOTICE_SUCCESS)
        self._logs.append(self._status)
        return True
