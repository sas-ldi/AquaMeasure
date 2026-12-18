from __future__ import annotations

from PySide6.QtCore import Property, QMetaMethod, QObject, QTimer, Signal, Slot

from src.controllers import notices
from src.controllers.annotator_controller import AnnotatorController
from src.controllers.calibration_controller import CalibrationController
from src.controllers.data_controller import DataController
from src.controllers.db_explorer_controller import DbExplorerController
from src.controllers.detector_controller import DetectorController
from src.controllers.device_controller import DeviceController
from src.controllers.fish_controller import FishController
from src.controllers.measure_controller import MeasureController
from src.controllers.peck_controller import PeckController
from src.controllers.pro_tools_controller import EXPORT_KINDS_WITH_WINDOW, ProToolsController
from src.controllers import session_context
from src.controllers.session_controller import SessionController
from src.controllers.settings_controller import SettingsController
from src.controllers.storage_controller import StorageController
from src.controllers.sync_controller import SyncController
from src.controllers.tracks_controller import TracksController
from src.util import paths

# Index de page de la barre d'onglets (ordre historique conserve : les pages
# existantes gardent leur numero, la page Sessions prend le suivant).
PAGE_HOME = 0
PAGE_DEVICE = 1
PAGE_SYNC = 2
PAGE_CALIB = 3
PAGE_MEASURE = 4
PAGE_DATA = 5
PAGE_PRO = 6
PAGE_SESSIONS = 7
# Page Parametres / Stockage : ou sont ecrites les donnees, et comment en
# changer. Ajoutee en fin de numerotation, les pages existantes ne bougent pas.
PAGE_STORAGE = 8
PAGE_MAX = PAGE_STORAGE
# Pages où l'on revient à la relance. Machine et Préférences sont des
# passages : on rouvre sur Sessions.
RESTORABLE_PAGES = (PAGE_SYNC, PAGE_CALIB, PAGE_MEASURE, PAGE_DATA, PAGE_SESSIONS)
# Réponse au clic (règle du 17/12/2026) : l'écran change d'abord, le travail
# lourd part une fois l'image présentée. Fenêtre qui ne présente pas d'image
# (réduite, masquée) : le travail part quand même après ce délai.
PAINT_FALLBACK_MS = 250
# Ce que la question « poisson non enregistré » attend à la fermeture.
QUIT_GOAL = "quitter AquaMeasure"


class AppController(QObject):
    currentPageChanged = Signal()
    projectStateChanged = Signal()
    openCharucoSettingsRequested = Signal()
    openCalibScanSettingsRequested = Signal()
    # Messages de retour (voir `notices.py`) : genre, texte, détails.
    notified = Signal(str, str, str)
    # Confirmation demandée par un contrôleur (recalibrer, importer une
    # calibration) : `token, title, text, keep, facts, action, destructive`.
    # La fenêtre de `Main.qml` répond par `answerConfirmation(token, accepted)`.
    confirmationRequested = Signal("QVariantMap")
    continueHintChanged = Signal()
    # Un travail attend que l'écran ait répondu : la fenêtre présente une
    # image puis appelle `framePresented()` (`Main.qml`).
    paintRequested = Signal()
    # La fermeture demandée peut se faire (poisson enregistré ou abandonné).
    quitConfirmed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._after_paint: list = []
        self._paint_fallback = QTimer(self)
        self._paint_fallback.setSingleShot(True)
        self._paint_fallback.setInterval(PAINT_FALLBACK_MS)
        self._paint_fallback.timeout.connect(self._run_after_paint)
        self._quit_cleared = False
        # Lot S : plus de page d'accueil, on arrive sur Sessions.
        self._current_page = PAGE_SESSIONS
        self._notice_log: list[tuple[str, str, str]] = []
        # Messages qui valent pour toute la fenêtre (`notifyWindow`).
        self._window_notices: set[str] = set()
        self._pending_confirmations: dict[int, object] = {}
        self._confirmation_token = 0
        # Avant tout le reste : l'etabli (camera_parameters/) doit decrire son
        # contexte. Une bascule interrompue est terminee ; sinon rien n'est
        # copie (active_context.json dit deja a qui il appartient).
        self._calib_migration_note = ""
        try:
            owner = session_context.recover()
        except OSError:
            owner = session_context.read_active()
        # Remonter une calibration restee dans l'ancien profiles/ : seulement
        # sur un etabli sans proprietaire, sinon elle deviendrait celle d'une
        # session qui n'en a pas (retour R1).
        if owner is None:
            self._calib_migration_note = paths.migrate_legacy_calib_profile()
        self._settings = SettingsController(self)
        self._sync = SyncController(self)
        self._calib = CalibrationController(self._settings, self)
        self._measure = MeasureController(self)
        self._device = DeviceController(self)
        self._fish = FishController(self._measure, self)
        self._detectors = DetectorController(self)
        self._detectors.set_fish_controller(self._fish)
        self._detectors.activeModelSwitched.connect(self._fish.onDetectorChanged)
        self._data = DataController(self._measure, self._fish, self)
        self._fish.set_data_controller(self._data)
        self._db_explorer = DbExplorerController(self._measure, self._data, self)
        # L'identite d'annotateur est lue avant tout : `author` ne doit plus
        # jamais valoir 'operator' en dur sur une ecriture.
        self._annotator = AnnotatorController(self)
        self._sessions = SessionController(self._measure, self._data, self, self)
        self._pro = ProToolsController(self)
        self._pro.set_settings(self._settings)
        self._pro.fishialLibraryImported.connect(self._data.reloadImportedFishial)
        self._storage = StorageController(self)
        # Validation de pistes : le prerequis qualite des exports de suivi.
        self._tracks = TracksController(self._measure, self._data, self._fish, self)
        # Marqueurs ponctuels sur piste (bouchees) : un controleur a part, la
        # ou l'intervalle de broutage passe par Fish/Data. Les deux ecrivent
        # dans temporal_events mais ne partagent aucun etat.
        self._pecks = PeckController(self._measure, self._data, self._fish, self)
        # Hors du fil de l'interface : la relecture des pistes et marqueurs
        # coûtait ~280 ms à chaque changement de prise (29/11/2026).
        self._data.mediaIdChanged.connect(self._pecks.refreshLater)
        # Une bouchee posee doit remonter dans les pastilles de la fiche, pas
        # seulement dans le bandeau : sans ce fil, l'utilisateur lisait
        # « 3 bouchees » en haut et « Aucun comportement marque » plus bas.
        self._pecks.markersChanged.connect(self._data.refreshBehaviorPoints)
        self._fish.trackSelected.connect(self._data.setSelectedTrackFromId)
        self._data.grazingOverlayChanged.connect(self._fish.refreshOverlay)
        self._measure.distanceMmChanged.connect(self._data.onStereoMeasureChanged)
        self._measure.frameIndexChanged.connect(self._data.refreshFrameAbundance)
        # Le media et la session de la vidéo gauche sont relus par Data à
        # chaque changement de vidéo (`DataController._on_video_changed`) :
        # un second fil ici les relisait une deuxième fois par bascule.
        self._fish.fishCountChanged.connect(self._data.refreshFrameAbundance)

        if self._calib_migration_note:
            self._calib.logs.append(self._calib_migration_note)
            self._measure.logs.append(self._calib_migration_note)

        self._sync.syncOffsetChanged.connect(self.refreshProjectState)
        # Synchro enregistree sur l'etabli d'une prise : CETTE prise la fige.
        self._sync.syncApplied.connect(self._sessions.onSyncApplied)
        self._calib.calibrationComplete.connect(self.refreshProjectState)
        self._calib.calibrationCancelled.connect(self.refreshProjectState)
        self._sessions.contextChanged.connect(self._on_context_changed)
        # Texte d'aide de l'accueil : il suit l'étape suivante de la session.
        self.projectStateChanged.connect(self.continueHintChanged)
        # Les coches des onglets lisent les règles de la session (lot G).
        self._sessions.overviewChanged.connect(self.projectStateChanged)
        self._sessions.activeSessionChanged.connect(self.continueHintChanged)
        # Choisir une session dans la liste change aussi l'étape suivante :
        # sans ce lien, l'Accueil disait « Commencez par la session… » avec
        # une session ouverte.
        self._sessions.selectedChanged.connect(self.continueHintChanged)
        # Export de session : une prise exportée sans sa calibration se voit.
        self._pro.lastExportChanged.connect(self._on_export_result)
        self.refreshProjectState()
        # La session active survit au redémarrage.
        self._sessions.restoreLastSession()
        # La page aussi : on rouvre là où l'on était (la prise est celle de
        # l'établi, `active_context.json`). Sans session rouverte : Sessions.
        page = self._settings.rememberedPage(PAGE_SESSIONS)
        if page in RESTORABLE_PAGES and page != PAGE_SESSIONS and self._sessions.selectedId:
            self.currentPage = page

    @Property(int, notify=currentPageChanged)
    def currentPage(self):
        return self._current_page

    @currentPage.setter
    def currentPage(self, page: int):
        page = max(0, min(page, PAGE_MAX))
        if page == PAGE_HOME:
            # L'ancien Accueil n'existe plus : sa place mène à Sessions.
            page = PAGE_SESSIONS
        if self._current_page == page:
            return
        self._current_page = page
        if page not in (PAGE_MEASURE, PAGE_DATA):
            # Autre onglet : une ouverture de prise en vol n'a plus lieu d'être
            # (Données, lui, travaille sur la paire de Mesure).
            self._measure.cancelOpening()
        # Une pastille est en cours de chargement : son établi est en train
        # d'être copié, la fin de la bascule rechargera Mesure.
        switching = bool(self._sessions.contextLoading)
        # L'onglet s'affiche tout de suite : les vidéos s'ouvrent hors du fil
        # de l'interface (E11). La demande part avant l'affichage de la page,
        # qui trouve ainsi la prise en cours d'ouverture et ne retombe jamais
        # sur les vidéos de Sync (la mire en contexte calibration, recette du
        # 27/10) ; la suite attend la fin de l'ouverture.
        entry = {"video": self._measure.leftVideo, "shown": False, "waiting": False}
        if page == PAGE_MEASURE and not switching:
            self._enter_measure(entry)
        self.currentPageChanged.emit()
        entry["shown"] = True
        self._settings.rememberPage(page if page in RESTORABLE_PAGES else PAGE_SESSIONS)
        # La page s'affiche d'abord, ses relectures partent ensuite : faites
        # ici, elles retenaient le clic 0,3 à 1,6 s (tour du 17/12/2026).
        self.after_paint(lambda: self._reload_page(page, entry))

    def _reload_page(self, page: int, entry: dict) -> None:
        """Relectures d'entrée d'une page, une fois celle-ci à l'écran."""
        if page != self._current_page:
            # Déjà reparti ailleurs : l'autre page a ses propres relectures.
            return
        if page == PAGE_MEASURE:
            if entry.get("calibration"):
                with self._sessions.quietLoads():
                    self._measure.loadCalibration()
            # Une prise est en train d'arriver : la fin de la bascule relit
            # tout (`_on_context_changed`), relire l'ancienne serait du temps perdu.
            if not entry["waiting"] and not self._sessions.contextLoading:
                self._after_measure_entry(entry["video"])
        elif page == PAGE_DATA:
            # Aucune page ne lit l'explorateur de base ni la liste des pistes :
            # ils ne sont plus relus ici (0,5 s de gel à chaque entrée dans
            # Données, tour du 18/12/2026). Le reste une relecture par tour de
            # boucle, l'écran vivant entre deux.
            self._in_turns(page, self._data.refresh_steps(stats_wait=False) + self._sessions.refresh_steps())
        elif page == PAGE_SESSIONS:
            self._sessions.refresh()
        elif page == PAGE_STORAGE:
            # Les tailles sont calculees en fil separe : la page s'ouvre
            # immediatement et se remplit ensuite.
            self._storage.refresh()

    def _in_turns(self, page: int, steps: list) -> None:
        """Une relecture par tour de boucle, tant que `page` reste affichée.
        Sans fenêtre (essais, outils) : toutes, tout de suite."""
        if not self.isSignalConnected(QMetaMethod.fromSignal(self.paintRequested)):
            for step in steps:
                step()
            return
        if not steps or page != self._current_page:
            return
        steps[0]()
        if len(steps) > 1:
            QTimer.singleShot(0, self, lambda: self._in_turns(page, steps[1:]))

    # ── L'écran répond d'abord ─────────────────────────────────────────

    def after_paint(self, work) -> None:
        """Fait `work()` une fois l'écran mis à jour (règle du 17/12/2026).

        Tout clic répond à l'écran avant le travail lourd. Sans fenêtre qui
        écoute (scripts, tests sans QML), le travail se fait tout de suite.
        """
        if not self.isSignalConnected(QMetaMethod.fromSignal(self.paintRequested)):
            work()
            return
        self._after_paint.append(work)
        self._paint_fallback.start()
        self.paintRequested.emit()

    @Slot()
    def framePresented(self) -> None:  # noqa: N802 - API QML
        """L'image demandée est à l'écran : le travail en attente part au
        tour suivant de la boucle (jamais dans le rendu lui-même)."""
        if self._after_paint:
            QTimer.singleShot(0, self._run_after_paint)

    def _run_after_paint(self) -> None:
        self._paint_fallback.stop()
        pending, self._after_paint = self._after_paint, []
        for work in pending:
            work()

    def flushAfterPaint(self) -> None:  # noqa: N802
        """Fait tout de suite le travail en attente (tests et captures)."""
        while self._after_paint:
            self._run_after_paint()

    # ── Fermeture ──────────────────────────────────────────────────────

    @Slot(result=bool)
    def mayQuit(self) -> bool:  # noqa: N802 - API QML
        """La fenêtre peut-elle se fermer ? (croix, Alt+F4, Ctrl+Q, Quitter)

        Non tant qu'un poisson attend « Enregistrer » ou « Abandonner » : sa
        fiche pose la question déjà posée par Échap ou un clic ailleurs, sur
        la page Mesure, et la fermeture reprend après la réponse
        (`quitConfirmed`). « Annuler » garde la fenêtre ouverte.
        """
        if self._quit_cleared:
            return True
        if self._data.ask_before_quit(self._confirm_quit, QUIT_GOAL):
            return True
        self.currentPage = PAGE_MEASURE
        return False

    def _confirm_quit(self) -> None:
        self._quit_cleared = True
        self.quitConfirmed.emit()

    def _enter_measure(self, entry: dict) -> None:
        """Entrée dans Mesure : la prise, jamais la mire, ouverte en tâche de fond.

        En contexte calibration, Mesure ouvre la première prise à mesurer de
        la session s'il y en a une (F9) ; l'établi porte ensuite la paire de
        la prise active. Sans session : comportement historique (la paire de
        Calibration). `entry["waiting"]` reste vrai tant que la suite de
        l'entrée (`_after_measure_entry`) attend la fin de l'ouverture.
        """
        if self._sessions.contextLoading:
            # La fin de la bascule charge Mesure (`_on_context_changed`).
            return
        kind = self._sessions.activeContextKind()
        if kind == session_context.KIND_CALIBRATION:
            # L'onglet et sa ligne d'attente d'abord, la copie de l'établi
            # ensuite : faite ici, elle figeait l'écran avant tout affichage
            # (2,9 s mesurées sur la prise de 12 min, 17/12/2026).
            if self._sessions.requestNextTakeToMeasure():
                return
            kind = self._sessions.activeContextKind()
        if self._measure.frameCount > 0:
            # Une paire deja chargee ne rechargeait pas la calibration :
            # apres une deuxieme calibration (ou un import ZIP), l'onglet
            # Mesure continuait d'utiliser l'ancienne, sans le dire.
            # loadCalibration() ne fait que vider les caches et relire les
            # .npy - c'est bien moins cher que de rouvrir les videos. Fait
            # une fois la page affichée (`_reload_page`) : 50 ms de moins
            # sur le clic (17/12/2026).
            entry["calibration"] = True
            return
        if kind and kind != session_context.KIND_TAKE:
            return

        def done(_opened: bool) -> None:
            entry["waiting"] = False
            if entry["shown"] and self._current_page == PAGE_MEASURE:
                self._after_measure_entry(entry["video"])

        entry["waiting"] = True
        if kind == session_context.KIND_TAKE:
            # L'etabli porte la paire de la prise active.
            self._open_measure_pair(on_done=done)
        else:
            self._open_measure_pair(self._calib.leftVideo, self._calib.rightVideo, on_done=done)

    def _open_measure_pair(self, left: str = "", right: str = "", *, on_done=None) -> None:
        """Ouvre la paire décidée par l'application, hors du fil de l'interface.

        Ce n'est pas un geste de l'utilisateur : rien n'est rattaché, la
        session ne bascule pas (F5), à la demande comme à l'arrivée des vidéos.
        """
        with self._sessions.quietLoads():
            self._measure.refresh_async(
                left, right, label=self._sessions.openingTakeText(),
                on_done=on_done, scope=self._sessions.quietLoads)

    def _after_measure_entry(self, video_before: str) -> None:
        """Ce que Mesure relit une fois la paire à l'écran."""
        self._data.refreshRegistry()
        self._data.refreshGrazing()
        self._data.refreshFrameAbundance()
        if self._measure.leftVideo == video_before:
            # Une vidéo ouverte ici a déjà fait relire son media et sa
            # session par Data (`_on_video_changed`).
            self._data.loadSessionMetadata()
        self._data.loadEventTypes()
        self._data.ensureTaxonomy()
        self._pecks.refreshLater()
        self._fish.refreshOverlay()

    @Slot()
    def loadMeasureFallback(self):
        """Repli des pages Mesure et Donnees quand aucune paire n'est chargee.

        Sans session : la paire synchronisee (comportement historique). Avec
        une session, l'etabli decide : la prise active, et rien en contexte
        calibration. Les pages appelaient `Measure.refresh(Sync...)` : apres
        la calibration, un clic sur l'onglet Mesure ou Donnees affichait la
        mire et la rattachait comme prise 1 (recette du 27/10/2026).
        """
        if (self._measure.frameCount > 0 or self._sessions.contextLoading
                or self._measure.opening):
            return
        kind = self._sessions.activeContextKind()
        if not kind:
            self._measure.refresh_async(self._sync.leftVideo, self._sync.rightVideo)
        elif kind == session_context.KIND_TAKE:
            self._open_measure_pair()

    def dbExplorer(self) -> DbExplorerController:
        return self._db_explorer

    def sessions(self) -> SessionController:
        return self._sessions

    def annotator(self) -> AnnotatorController:
        return self._annotator

    @Property(bool, notify=projectStateChanged)
    def syncOk(self):
        """Coche de l'onglet Synchronisation : R1 de la paire ouverte de la
        session (`SessionController.tab_checks`), sinon l'établi."""
        known = self._sessions.tab_checks()["sync"]
        return paths.sync_exists() if known is None else known

    @Property(bool, notify=projectStateChanged)
    def calibOk(self):
        """Coche de l'onglet Calibration : R2 de la session, sinon l'établi."""
        known = self._sessions.tab_checks()["calibration"]
        return paths.calibration_exists() if known is None else known

    @Property(float, notify=projectStateChanged)
    def stereoRmse(self):
        return paths.stereo_rmse_if_exists()

    @Property(str, notify=continueHintChanged)
    def continueHint(self):
        """Ce qu'il reste à faire, dans l'ordre d'une sortie (lot B).

        Le parcours part d'une session : la mire et sa calibration, puis les
        vidéos du site, leur synchro, la mesure et l'export. La machine de
        prise de vues n'est plus une étape : elle reste dans son onglet.
        """
        sessions = self._sessions
        if not sessions.selectedId:
            return (
                "Commencez par la session de la sortie : créez-la ou choisissez-la "
                "dans Sessions."
            )
        label = str(sessions.nextStep.get("label", "") or "")
        name = sessions.selectedName
        if not label:
            return f"Session « {name} » ouverte."
        return f"Session « {name} » : étape suivante, {label[:1].lower()}{label[1:]}."

    # ── Messages de retour ─────────────────────────────────────────────

    @Slot(str, str)
    @Slot(str, str, str)
    def notify(self, kind: str, text: str, details: str = "") -> None:
        """Canal unique des messages montrés en bas de l'écran (`NoticeHost`)."""
        message = str(text or "").strip()
        if not message:
            return
        entry = (notices.normalize_kind(kind), message, str(details or ""))
        self._notice_log.append(entry)
        del self._notice_log[:-50]
        self.notified.emit(*entry)

    @Slot(str, str)
    @Slot(str, str, str)
    def notifyWindow(self, kind: str, text: str, details: str = "") -> None:  # noqa: N802
        """Message qui vaut pour toute la fenêtre (disque presque plein,
        dossier synchronisé, restauration) : il ne part pas avec la page.

        Toute autre attention appartient à la page où elle est née et
        s'efface quand on la quitte (`NoticeHost.dropOtherPages`)."""
        message = str(text or "").strip()
        if message:
            self._window_notices.add(message)
        self.notify(kind, text, details)

    @Slot(str, result=bool)
    def isWindowNotice(self, text: str) -> bool:  # noqa: N802 - API QML
        return str(text or "").strip() in self._window_notices

    def recentNotices(self) -> list[tuple[str, str, str]]:  # noqa: N802
        """Derniers messages émis (tests et captures)."""
        return list(self._notice_log)

    # ── Confirmations demandées par un contrôleur ──────────────────────

    def canConfirm(self) -> bool:  # noqa: N802
        """Une fenêtre de confirmation écoute-t-elle (`Main.qml`) ?

        Sans interface (scripts, tests sans QML), il n'y a personne à qui
        demander : le geste se fait directement, comme avant.
        """
        return self.isSignalConnected(QMetaMethod.fromSignal(self.confirmationRequested))

    def ask(self, spec: dict, on_accept) -> bool:
        """Demande une confirmation ; `on_accept()` n'est appelé que si elle est donnée.

        Renvoie False si aucune fenêtre n'écoute (l'appelant agit alors seul).
        """
        if not self.canConfirm():
            return False
        self._confirmation_token += 1
        token = self._confirmation_token
        self._pending_confirmations[token] = on_accept
        payload = dict(spec or {})
        payload["token"] = token
        self.confirmationRequested.emit(payload)
        return True

    @Slot(int, bool)
    def answerConfirmation(self, token: int, accepted: bool) -> None:  # noqa: N802
        callback = self._pending_confirmations.pop(int(token), None)
        if accepted and callable(callback):
            callback()

    def _on_export_result(self) -> None:
        """Export terminé : prises sans leur calibration dites à l'écran.

        Un export qui a sa fenêtre de fin (session, plusieurs sessions) le dit
        là, une fois : pas de bandeau qui le répète dessous."""
        result = self._pro.lastExport or {}
        warning = str(result.get("warning", "") or "")
        if result.get("kind") in EXPORT_KINDS_WITH_WINDOW:
            return
        if result.get("status") == "success" and warning:
            self.notify(notices.NOTICE_WARNING, warning, str(result.get("warningDetails", "") or ""))

    def sync(self) -> SyncController:
        return self._sync

    def calibration(self) -> CalibrationController:
        return self._calib

    def measure(self) -> MeasureController:
        return self._measure

    def device(self) -> DeviceController:
        return self._device

    def settings(self) -> SettingsController:
        return self._settings

    def fish(self) -> FishController:
        return self._fish

    def detectors(self) -> DetectorController:
        return self._detectors

    def data(self) -> DataController:
        return self._data

    def proTools(self) -> ProToolsController:
        return self._pro

    def storage(self) -> StorageController:
        return self._storage

    def tracks(self) -> TracksController:
        return self._tracks

    def pecks(self) -> PeckController:
        return self._pecks

    @Slot()
    def goToContinue(self):
        """« Continuer » de l'accueil : l'étape suivante de la session, sinon Sessions."""
        if not self._sessions.selectedId:
            self.currentPage = PAGE_SESSIONS
            return
        self._sessions.runNextStep()

    @Slot()
    def refreshProjectState(self):
        self.projectStateChanged.emit()

    @Slot()
    def goToCalibrationFromSync(self):
        self._sync.saveCurrentVideos()
        self.prepareCalibrationPage()
        self.currentPage = PAGE_CALIB

    @Slot()
    def goToNextFromSync(self):
        """Étape suivante d'une synchro : la mire se calibre, une prise se mesure.

        Depuis la synchro d'une prise, « Passer à la calibration » basculait
        l'établi sur la mire : on quittait la prise qu'on venait de caler.
        """
        if self._sessions.activeContextKind() == session_context.KIND_TAKE:
            self._sync.saveCurrentVideos()
            self.currentPage = PAGE_MEASURE
            return
        self.goToCalibrationFromSync()

    @Slot()
    def goToMeasureNextTake(self):
        """« Passer a la mesure » : premiere prise a mesurer, sinon Sessions.

        La mire ne devient pas une prise en silence (F9 ; un geste explicite,
        « Mesurer aussi sur ces videos », le fait). Sans
        session active, l'ancien comportement (page Mesure) est garde.
        """
        if not self._sessions.selectedId:
            self.currentPage = PAGE_MEASURE
            return
        if (self._sessions.activeContextKind() == session_context.KIND_CALIBRATION
                and self._sessions.requestNextTakeToMeasure()):
            # Mesure et sa ligne d'attente tout de suite ; la prise s'ouvre à
            # la fin de la bascule (`_on_context_changed`).
            self.currentPage = PAGE_MEASURE
            return
        self._sessions.openNextTakeToMeasure()

    def _on_context_changed(self):
        """L'etabli a change de contexte : Mesure ne garde rien de l'ancien.

        Point d'accroche : si MeasureController expose `onContextChanged()`,
        c'est lui qui decide (contrat laisse a l'agent mesure).
        """
        hook = getattr(self._measure, "onContextChanged", None)
        if callable(hook):
            hook()
            return
        kind = self._sessions.activeContextKind()
        video_before = self._measure.leftVideo

        def reread(_opened: bool = True) -> None:
            if self._current_page != PAGE_MEASURE:
                return
            # Les relectures d'une entrée dans Mesure, toutes : une prise
            # ouverte par un bouton (« Mesurer la prise 1 ») n'avait sinon ni
            # référentiel des espèces (fiche sans noms communs, espèce tapée
            # non reconnue), ni types d'événements, ni broutages (18/12/2026).
            self._after_measure_entry(video_before)

        if kind == session_context.KIND_TAKE and self._current_page == PAGE_MEASURE:
            # Autre prise dans Mesure : ouverte en tâche de fond, la relecture
            # suit la fin de l'ouverture (une demande plus ancienne est périmée).
            self._open_measure_pair(on_done=reread)
            return
        # Hors de Mesure, ou contexte calibration : une ouverture en vol est
        # périmée, l'ecran est vide, la prochaine entree recharge la paire de
        # l'etabli.
        self._measure.cancelOpening()
        if self._measure.leftVideo or self._measure.frameCount > 0:
            with self._sessions.quietLoads():
                self._measure.resetForNewSession()
        reread()

    @Slot()
    def prepareCalibrationPage(self):
        if self._sessions.activeContextKind() == session_context.KIND_TAKE:
            # La page Calibration travaille sur la mire de la session : les
            # videos de la prise ne doivent pas y etre importees.
            self._sessions.activateCalibration()
            return
        left = self._sync.leftVideo
        right = self._sync.rightVideo
        if left and right:
            self._sync.saveCurrentVideos()
            self._calib.importFromSync(left, right)
        else:
            self._calib.reloadSavedVideos()
        self._calib.reloadSavedCalibration()

    @Slot()
    def openCharucoSettings(self):
        self.openCharucoSettingsRequested.emit()

    @Slot()
    def openCalibScanSettings(self):
        self.openCalibScanSettingsRequested.emit()
