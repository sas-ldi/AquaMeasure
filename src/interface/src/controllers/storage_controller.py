"""Page Paramètres / Stockage - « où c'est enregistré ».

Demande explicite du client : « un espace où je vois où c'est enregistré, une
vraie application claire », et l'option retenue est **voir ET choisir** -
afficher tous les chemins réels, ouvrir les dossiers, et pouvoir déplacer la
racine des données (disque externe, dossier synchronisé…).

Trois principes tenus ici :

1. **Rien n'est calculé sur le thread d'interface.** Mesurer la taille d'un
   dossier d'exports de plusieurs gigaoctets gèlerait la fenêtre : les tailles
   sont calculées dans un fil séparé, affichées « calcul… » puis remplacées,
   et mémorisées pour la session.
2. **Aucun déplacement silencieux.** Changer de racine propose une **copie**,
   explicitement confirmée, avec progression. L'ancien emplacement n'est
   **jamais** supprimé automatiquement : c'est à l'utilisateur de faire le
   ménage une fois qu'il a vérifié.
3. **Chaque emplacement se dit.** Un InfoDot explique ce que contient le
   dossier et ce qu'on perd s'il disparaît.

Section « Sauvegardes » (lot A) : les sauvegardes complètes vivent dans
`annotations/src/annodb/backup.py` ; ce contrôleur les liste, les lance en
fil séparé, programme une restauration et relance l'application.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import Property, QCoreApplication, QObject, QProcess, Signal, Slot
from PySide6.QtWidgets import QFileDialog

from src.util import paths, storage_config
from src.util.log_model import LogModel

# Après la façade, qui rend `src.annodb` importable ; le repli dans
# Documents n'est exposé que par le module d'origine.
from src.annodb import backup as backups  # noqa: E402
from src.annodb import storage_config as core_storage  # noqa: E402

# Au-delà, la page passe l'état de sauvegarde en avertissement visuel.
BACKUP_WARN_DAYS = 7
# Attente maximale de la sauvegarde automatique à la fermeture : au-delà, la
# fenêtre se ferme quand même (le dossier `.partiel` sera nettoyé plus tard).
CLOSE_BACKUP_TIMEOUT_S = 30.0
# Répertoire de lancement, noté par `main.py` avant son `os.chdir` : la
# relance reprend les mêmes arguments, relatifs à ce dossier.
LAUNCH_CWD_ENV = "AQUAMEASURE_LAUNCH_CWD"

_WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def relaunch_command() -> tuple[str, list[str]]:
    """Même exécutable, mêmes arguments que le lancement en cours."""
    if getattr(sys, "frozen", False):
        return sys.executable, list(sys.argv[1:])
    return sys.executable, list(sys.argv)


# Format d'un export tracé (`ExportRun.format`), dit comme dans la fenêtre
# d'export : la page Paramètres affichait « dernier : … · mot ».
EXPORT_FORMAT_LABELS = {
    "csv": "tableaux CSV",
    "csv_abundance": "comptages CSV",
    "csv_timeline": "chronologie CSV",
    "coco": "images des poissons (COCO)",
    "yolo": "images des poissons (YOLO)",
    "coco_vid": "images du suivi (COCO-VID)",
    "mot": "images du suivi (MOT)",
    # Paquets de session (`session.json`, `export_type`).
    "tracking": "images du suivi",
    "grazing": "jeu broutage",
}
# Bilan écrit dans chaque paquet de session exporté.
EXPORT_SUMMARY_FILE = "session.json"


def export_format_label(fmt: str) -> str:
    key = str(fmt or "").strip().lower()
    if key in EXPORT_FORMAT_LABELS:
        return EXPORT_FORMAT_LABELS[key]
    if key.startswith("csv"):
        return "tableaux CSV"
    return f"format {str(fmt or '').upper()}" if key else "format inconnu"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if abs(n) <= 1 else many}"


def _parse(iso: str):
    try:
        return datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None


def relative_when(iso: str, now: datetime | None = None) -> str:
    """« Aujourd'hui 18:42 », « Hier 19:05 », « 25/10 18:12 »."""
    when = _parse(iso)
    if when is None:
        return str(iso or "")
    now = now or datetime.now()
    days = (now.date() - when.date()).days
    if days == 0:
        return f"Aujourd'hui {when:%H:%M}"
    if days == 1:
        return f"Hier {when:%H:%M}"
    if when.year == now.year:
        return f"{when:%d/%m %H:%M}"
    return f"{when:%d/%m/%Y %H:%M}"


def long_when(iso: str) -> str:
    """« lundi 27/10/2026 à 18:42 » (sans dépendre de la langue du système)."""
    when = _parse(iso)
    if when is None:
        return str(iso or "")
    return f"{_WEEKDAYS[when.weekday()]} {when:%d/%m/%Y à %H:%M}"


def status_when(iso: str, now: datetime | None = None) -> str:
    when = _parse(iso)
    if when is None:
        return str(iso or "")
    now = now or datetime.now()
    days = (now.date() - when.date()).days
    if days == 0:
        return f"aujourd'hui à {when:%H:%M}"
    if days == 1:
        return f"hier à {when:%H:%M}"
    if days > BACKUP_WARN_DAYS:
        return f"il y a {days} jours, le {when:%d/%m à %H:%M}"
    return f"le {when:%d/%m à %H:%M}"


def backup_row(entry: dict, now: datetime | None = None) -> dict:
    """Une ligne de la liste, textes prêts à afficher."""
    counts = entry.get("compte") or {}
    sessions = int(counts.get("sessions") or 0)
    takes = int(counts.get("prises") or 0)
    # « poissons » = lignes du registre de la page Mesure (voir
    # `backup._count_registry_fish`), pas les pistes de suivi.
    fish = int(counts.get("poissons") or 0)
    size = backups.short_size(entry.get("taille"))
    kind = str(entry.get("type") or "")
    content = entry.get("contenu") or {}
    extras = []
    if content.get("camera_parameters"):
        extras.append("les calibrations et synchros")
    if content.get("app_settings"):
        extras.append("vos réglages")
    content_text = (
        f"{_plural(sessions, 'session', 'sessions')}, "
        f"{_plural(takes, 'prise', 'prises')}, "
        f"{_plural(fish, 'poisson', 'poissons')}"
    )
    if extras:
        content_text += ", " + " et ".join(extras)
    return {
        "path": str(entry.get("chemin") or ""),
        "name": str(entry.get("nom") or ""),
        "kind": kind,
        "kindLabel": backups.TYPE_LABELS.get(kind, kind),
        "when": relative_when(entry.get("date", ""), now),
        "longWhen": long_when(entry.get("date", "")),
        "summary": (
            f"{_plural(sessions, 'session', 'sessions')} · "
            f"{_plural(fish, 'poisson', 'poissons')} · {size}"
        ),
        "contentText": content_text + ".",
    }


def _fmt_mtime(path: Path) -> str:
    try:
        stamp = datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return "-"
    return stamp.strftime("%d/%m/%Y à %H:%M")


def _fmt_stamp(iso: str) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y à %H:%M")
    except ValueError:
        return iso


class StorageController(QObject):
    pathsChanged = Signal()
    sizesChanged = Signal()
    backupChanged = Signal()
    busyChanged = Signal()
    statusTextChanged = Signal()
    progressChanged = Signal()
    # La page demande la confirmation ; le dialogue vit dans le QML (idiome
    # `openDialogRequested` déjà utilisé par AnnotatorController / Detectors).
    rootProposalRequested = Signal(str)
    rootApplied = Signal(str)
    restartNeededChanged = Signal()
    backupsChanged = Signal()
    backupMessageChanged = Signal()
    restorePendingChanged = Signal()
    autoBackupChanged = Signal()
    warningsChanged = Signal()
    startupNoticeChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._logs = LogModel(self)
        self._status = ""
        self._busy = False
        self._progress = ""
        self._pending_root = ""
        # Vrai dès qu'on a changé de racine : le moteur SQLAlchemy, les
        # identifiants de média et les registres déjà chargés pointent encore
        # sur l'ancien emplacement. Le dire plutôt que d'afficher une page
        # cohérente sur des données qui ne le sont pas.
        self._restart_needed = False
        # Cache des tailles pour la session : {clé emplacement: texte}
        self._sizes: dict[str, str] = {}
        self._computing = False
        self._exports_count = -1
        self._last_export = ""
        self._calib_profiles = -1
        # Section « Sauvegardes »
        self._backups: list[dict] = []
        self._latest_backup: dict = {}
        self._backup_message = ""
        self._backup_message_level = "info"
        self._free_space_text = ""
        self._disk_warning = ""
        self._sync_warning = ""
        self._restarting = False
        notices = backups.startup_messages()
        self._startup_notice = " ".join(m["message"] for m in notices if m.get("message"))
        self._startup_level = (
            "error" if any(m.get("level") == "error" for m in notices) else "success"
        )
        self._refresh_backups()
        self._refresh_warnings()

    # ── utilitaires ───────────────────────────────────────────────────

    def _set_status(self, msg: str) -> None:
        self._status = msg
        self.statusTextChanged.emit()

    def _set_busy(self, value: bool) -> None:
        if self._busy != value:
            self._busy = value
            self.busyChanged.emit()

    def _set_progress(self, text: str) -> None:
        self._progress = text
        self.progressChanged.emit()

    def _ensure_fv(self) -> None:
        fv = paths.app_root() / "annotations"
        if fv.is_dir() and str(fv) not in sys.path:
            sys.path.insert(0, str(fv))

    # ── propriétés : racine et configuration ──────────────────────────

    @Property(QObject, constant=True)
    def logs(self):
        return self._logs

    @Property(str, notify=statusTextChanged)
    def statusText(self):
        return self._status

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(str, notify=progressChanged)
    def progressText(self):
        return self._progress

    @Property(str, notify=pathsChanged)
    def dataRoot(self):
        return str(storage_config.data_root())

    @Property(bool, notify=pathsChanged)
    def isDefaultRoot(self):
        return storage_config.is_default_root()

    @Property(str, notify=pathsChanged)
    def configPath(self):
        return str(storage_config.config_path())

    @Property(bool, notify=pathsChanged)
    def configExists(self):
        return storage_config.config_path().is_file()

    @Property(str, notify=pathsChanged)
    def pendingRoot(self):
        return self._pending_root

    @Property(bool, notify=restartNeededChanged)
    def restartNeeded(self):
        """La racine a changé pendant cette exécution : il faut redémarrer.

        Changer `storage.json` suffit aux chemins, mais pas aux objets déjà
        vivants : le moteur de base est ouvert sur l'ancien fichier et les
        pages ont chargé leur registre depuis lui.
        """
        return self._restart_needed

    def _set_restart_needed(self, value: bool) -> None:
        if self._restart_needed != value:
            self._restart_needed = value
            self.restartNeededChanged.emit()

    # ── propriétés : les quatre emplacements ──────────────────────────

    @Property(str, notify=pathsChanged)
    def dbPath(self):
        return str(paths.annotations_db_path())

    @Property(bool, notify=pathsChanged)
    def dbExists(self):
        return paths.annotations_db_path().is_file()

    @Property(str, notify=pathsChanged)
    def dbModified(self):
        db = paths.annotations_db_path()
        return _fmt_mtime(db) if db.is_file() else "-"

    @Property(str, notify=sizesChanged)
    def dbSize(self):
        return self._sizes.get("database", "")

    @Property(str, notify=pathsChanged)
    def calibrationsPath(self):
        return str(paths.camera_params_dir())

    @Property(str, notify=sizesChanged)
    def calibrationsSize(self):
        return self._sizes.get("calibrations", "")

    @Property(str, notify=pathsChanged)
    def calibrationProfile(self):
        """Resume de l'unique calibration utilisee (date, origine, RMSE)."""
        return paths.calibration_summary() or "aucune"

    @Property(int, notify=sizesChanged)
    def calibrationProfileCount(self):
        return self._calib_profiles

    @Property(str, notify=pathsChanged)
    def exportsPath(self):
        return str(paths.exports_dir())

    @Property(str, notify=sizesChanged)
    def exportsSize(self):
        return self._sizes.get("exports", "")

    @Property(int, notify=sizesChanged)
    def exportCount(self):
        return self._exports_count

    @Property(str, notify=sizesChanged)
    def lastExport(self):
        return self._last_export

    @Property(str, notify=pathsChanged)
    def mediaPath(self):
        return str(paths.media_dir())

    @Property(str, notify=sizesChanged)
    def mediaSize(self):
        return self._sizes.get("media", "")

    # ── propriétés : sauvegarde ───────────────────────────────────────

    @Property(str, notify=backupChanged)
    def lastBackupAt(self):
        return _fmt_stamp(storage_config.last_backup()["at"])

    @Property(str, notify=backupChanged)
    def lastBackupPath(self):
        return storage_config.last_backup()["path"]

    @Property(bool, notify=backupChanged)
    def backupOverdue(self):
        """Vrai si aucune sauvegarde n'a jamais eu lieu, ou depuis > 7 jours."""
        age = storage_config.backup_age_days()
        return age is None or age > BACKUP_WARN_DAYS

    # ── propriétés : section « Sauvegardes » ──────────────────────────

    @Property("QVariantList", notify=backupsChanged)
    def backups(self):
        return self._backups

    @Property(str, notify=backupsChanged)
    def backupState(self):
        """« ok » (vert), « old » (ambre, plus de 7 jours), « none » (rouge)."""
        if not self._latest_backup:
            return "none"
        when = _parse(self._latest_backup.get("date", ""))
        if when is None or (datetime.now() - when).days > BACKUP_WARN_DAYS:
            return "old"
        return "ok"

    @Property(str, notify=backupsChanged)
    def backupStatusText(self):
        if not self._latest_backup:
            return "Aucune sauvegarde pour l'instant"
        label = backups.TYPE_LABELS.get(self._latest_backup.get("type", ""), "").lower()
        where = self._latest_backup.get("where", "")
        text = f"Dernière sauvegarde {status_when(self._latest_backup.get('date', ''))}"
        if label:
            text += f" · {label}"
        if where:
            text += f" · {where}"
        return text

    @Property(str, notify=backupsChanged)
    def rotationText(self):
        keep = backups.KEEP_BY_TYPE
        # Un quota par type : « 5 avant mise à jour ET 5 avant restauration »,
        # pas 5 en tout.
        return (
            f"Les {keep[backups.TYPE_AUTO]} sauvegardes automatiques les plus "
            f"récentes sont gardées, ainsi que les {keep[backups.TYPE_UPDATE]} "
            "dernières copies avant mise à jour et les "
            f"{keep[backups.TYPE_RESTORE]} dernières copies avant restauration. "
            "Les manuelles ne sont jamais effacées."
        )

    @Property(str, notify=backupMessageChanged)
    def backupMessage(self):
        return self._backup_message

    @Property(str, notify=backupMessageChanged)
    def backupMessageLevel(self):
        return self._backup_message_level

    @Property(str, notify=warningsChanged)
    def freeSpaceText(self):
        return self._free_space_text

    @Property(str, notify=warningsChanged)
    def diskWarning(self):
        """Place libre sous 2 Go sur le disque des données, sinon vide."""
        return self._disk_warning

    @Property(str, notify=warningsChanged)
    def syncWarning(self):
        """Dossier de données synchronisé (OneDrive…), sinon vide."""
        return self._sync_warning

    @Property(str, notify=pathsChanged)
    def rootNotice(self):
        """Repli dans Documents quand le dossier du programme est protégé."""
        if not core_storage.is_fallback_root():
            return ""
        return (
            "Le dossier du programme n'est pas modifiable : vos données sont "
            f"rangées dans {core_storage.fallback_data_root()}."
        )

    @Property(bool, notify=autoBackupChanged)
    def autoBackupEnabled(self):
        try:
            return backups.auto_backup_enabled()
        except Exception:  # noqa: BLE001 - réglage illisible = défaut
            return True

    @Property(bool, notify=restorePendingChanged)
    def restorePending(self):
        return bool(self._pending_restore())

    @Property(str, notify=restorePendingChanged)
    def restorePendingText(self):
        folder = self._pending_restore()
        if not folder:
            return ""
        manifest = backups.read_manifest(Path(folder)) or {}
        when = long_when(manifest["date"]) if manifest.get("date") else Path(folder).name
        return (
            "Restauration prête : redémarrez AquaMeasure pour remettre en "
            f"place la sauvegarde du {when}."
        )

    @Property(str, notify=startupNoticeChanged)
    def startupNotice(self):
        """Résultat de la restauration ou de la copie faite au démarrage."""
        return self._startup_notice

    @Property(str, notify=startupNoticeChanged)
    def startupNoticeLevel(self):
        return self._startup_level

    @Property(str, notify=backupChanged)
    def backupSummary(self):
        info = storage_config.last_backup()
        if not info["at"]:
            return "Aucune sauvegarde enregistrée - la base n'a jamais été copiée ailleurs."
        age = storage_config.backup_age_days()
        when = _fmt_stamp(info["at"])
        if age is not None and age > BACKUP_WARN_DAYS:
            return f"Dernière sauvegarde le {when} - il y a plus de {int(age)} jours."
        return f"Dernière sauvegarde le {when}."

    # ── actions ───────────────────────────────────────────────────────

    @Slot()
    def refresh(self):
        """Relit les chemins, puis relance le calcul des tailles en fil séparé."""
        storage_config.invalidate_cache()
        self.pathsChanged.emit()
        self.backupChanged.emit()
        self._refresh_backups()
        self._refresh_warnings()
        self.restorePendingChanged.emit()
        self.autoBackupChanged.emit()
        self._start_size_scan()

    @Slot()
    def recompute(self):
        """Force un nouveau calcul des tailles (le cache de session est vidé)."""
        self._sizes.clear()
        self.sizesChanged.emit()
        self._start_size_scan()

    def _start_size_scan(self) -> None:
        if self._computing:
            return
        self._computing = True
        for key in ("database", "calibrations", "exports", "media"):
            self._sizes.setdefault(key, "calcul…")
        self.sizesChanged.emit()
        threading.Thread(target=self._scan_sizes, daemon=True).start()

    def _scan_sizes(self) -> None:
        """Fil séparé : `os.walk` sur des dizaines de Go gèlerait la fenêtre."""
        try:
            sizes = {
                "database": storage_config.human_size(
                    storage_config.directory_size(paths.annotations_db_path())
                ),
                "calibrations": storage_config.human_size(
                    storage_config.directory_size(paths.camera_params_dir())
                ),
                "exports": storage_config.human_size(
                    storage_config.directory_size(paths.exports_dir())
                ),
                "media": storage_config.human_size(
                    storage_config.directory_size(paths.media_dir())
                ),
            }
            profiles = self._count_calib_profiles()
            exports_count, last_export = self._read_export_runs()
        except Exception as exc:  # noqa: BLE001 - un affichage ne casse rien
            self._logs.append(f"[!] Calcul des tailles : {exc}")
            # Sans cette remise à zéro, la page resterait bloquée sur
            # « calcul… » et laisserait croire qu'un travail est en cours.
            sizes = dict.fromkeys(
                ("database", "calibrations", "exports", "media"), "-"
            )
            profiles, exports_count, last_export = -1, -1, ""
        finally:
            self._computing = False
        self._sizes.update(sizes)
        self._calib_profiles = profiles
        self._exports_count = exports_count
        self._last_export = last_export
        self.sizesChanged.emit()

    def _count_calib_profiles(self) -> int:
        """Jeux de calibration presents : l'actif, plus les anciens profils.

        Les dossiers `profiles/` ne servent plus (une seule calibration, a la
        racine) mais on continue de les compter tant qu'ils occupent de la
        place sur le disque : cette page sert justement a le voir.
        """
        base = paths.camera_params_dir()
        if not base.is_dir():
            return 0
        count = 1 if paths.calib_profile_complete() else 0
        return count + len(paths.legacy_profile_dirs())

    @staticmethod
    def _export_packages() -> list[Path]:
        """Exports présents dans le dossier des exports, un dossier chacun
        (un export en cours ou arrêté porte un nom caché : il ne compte pas)."""
        root = paths.exports_dir()
        if not root.is_dir():
            return []
        return [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]

    def _read_export_runs(self) -> tuple[int, str]:
        """Nombre d'exports et description du dernier (date + format).

        Le compte est celui des dossiers présents, à côté de leur taille :
        la trace en base (`export_runs`) ne connaît que les jeux d'images,
        et annonçait 3 exports pour 5 faits (tour du 17/12/2026). Le dernier
        est le plus récent des deux sources.
        """
        traced, last = self._read_traced_exports()
        try:
            packages = self._export_packages()
        except OSError as exc:
            self._logs.append(f"[!] Lecture du dossier des exports : {exc}")
            return traced, last
        newest = None
        for package in packages:
            summary = package / EXPORT_SUMMARY_FILE
            try:
                stamp = datetime.fromtimestamp(summary.stat().st_mtime)
                kind = str(json.loads(summary.read_text(encoding="utf-8")).get("export_type") or "")
            except (OSError, ValueError, AttributeError):
                continue
            if kind and (newest is None or stamp > newest[0]):
                newest = (stamp, kind)
        if newest is not None and (self._last_traced_at is None or newest[0] > self._last_traced_at):
            last = f"{newest[0].strftime('%d/%m/%Y à %H:%M')} · {export_format_label(newest[1])}"
        return max(traced, len(packages)), last

    def _read_traced_exports(self) -> tuple[int, str]:
        """Exports tracés en base (`export_runs`) et description du dernier."""
        self._last_traced_at = None
        try:
            self._ensure_fv()
            from sqlalchemy import func, select

            from src.annodb.connection import session_scope
            from src.annodb.models import ExportRun

            with session_scope() as session:
                total = session.scalar(select(func.count(ExportRun.id))) or 0
                last = session.scalars(
                    select(ExportRun).order_by(ExportRun.created_at.desc()).limit(1)
                ).first()
                if last is None:
                    return int(total), ""
                when = last.created_at
                if isinstance(when, datetime):
                    # La base note l'heure universelle : on affiche et on
                    # compare l'heure du poste (elle retardait d'une heure).
                    if when.tzinfo is None:
                        when = when.replace(tzinfo=timezone.utc)
                    when = when.astimezone().replace(tzinfo=None)
                    self._last_traced_at = when
                when_text = (
                    when.strftime("%d/%m/%Y à %H:%M")
                    if hasattr(when, "strftime") else str(when)
                )
                return int(total), f"{when_text} · {export_format_label(last.format)}"
        except Exception as exc:  # noqa: BLE001 - base absente = page lisible
            self._logs.append(f"[!] Lecture des exports : {exc}")
            return -1, ""

    @Slot(str)
    def openPath(self, path: str):
        """Ouvre un dossier dans l'explorateur (le parent si c'est un fichier)."""
        if not path:
            return
        target = Path(path)
        if target.is_file():
            target = target.parent
        if not target.is_dir():
            self._set_status(f"Dossier inexistant : {target}")
            return
        try:
            os.startfile(str(target))  # noqa: S606 - explorateur du système
        except OSError as exc:
            self._set_status(str(exc))

    @Slot()
    def pickDataRoot(self):
        """Choix du dossier, validation, puis **proposition** de copie.

        Rien n'est appliqué ici : la racine ne change qu'après confirmation
        explicite dans le dialogue (`applyDataRoot`).
        """
        folder = QFileDialog.getExistingDirectory(
            None, "Choisir la racine des données AquaMeasure", str(storage_config.data_root())
        )
        if not folder:
            return
        try:
            validated = storage_config.validate_root(Path(folder))
        except storage_config.StorageRootError as exc:
            self._set_status(str(exc))
            self._logs.append(f"[!] {exc}")
            return
        self._pending_root = str(validated)
        self.pathsChanged.emit()
        self.rootProposalRequested.emit(str(validated))

    @Slot(bool)
    def applyDataRoot(self, copy_existing: bool):
        """Applique la racine proposée, en copiant d'abord si demandé.

        La copie tourne dans un fil : recopier une base et des exports peut
        durer plusieurs minutes. **L'ancien emplacement reste intact.**
        """
        root = self._pending_root
        if not root:
            self._set_status("Aucun dossier sélectionné.")
            return
        if self._busy:
            self._set_status("Un traitement est déjà en cours.")
            return
        self._set_busy(True)
        self._set_progress("Préparation…")
        threading.Thread(
            target=self._apply_root_worker, args=(Path(root), bool(copy_existing)),
            daemon=True,
        ).start()

    def _apply_root_worker(self, root: Path, copy_existing: bool) -> None:
        errors: list[str] = []
        try:
            if copy_existing:
                # Jamais une base copiée en pleine écriture d'un fil de fond
                # (synchronisation du référentiel, mesure en cours).
                from src.controllers.data_controller import stop_workers

                stop_workers()

                def on_progress(name: str, index: int, total: int) -> None:
                    self._set_progress(f"Copie {index}/{total} - {name}")

                report = storage_config.copy_data_tree(root, progress=on_progress)
                errors = list(report["errors"])
                self._logs.append(
                    f"Copie vers {root} : {report['copied']}/{report['file_count']} "
                    f"fichier(s), {storage_config.human_size(report['copied_bytes'])}"
                )
                for line in errors[:10]:
                    self._logs.append(f"[!] {line}")
            storage_config.set_data_root(root)
            self._set_progress("")
            if not copy_existing:
                self._set_status(
                    f"Racine des données : {root}. Rien n'a été copié - "
                    "l'application repart d'une base vide à cet emplacement."
                )
            elif errors:
                self._set_status(
                    f"Racine des données : {root}. Copie terminée avec "
                    f"{len(errors)} erreur(s) - l'ancien emplacement n'a pas "
                    "été touché, vérifiez avant de le supprimer."
                )
            else:
                self._set_status(
                    f"Racine des données : {root}. L'ancien emplacement est "
                    "conservé tel quel, à vous de le ranger."
                )
            self._logs.append(f"Racine des données : {root}")
            self._set_restart_needed(True)
            self.rootApplied.emit(str(root))
        except Exception as exc:  # noqa: BLE001 - remonté à l'écran
            self._set_status(str(exc))
            self._logs.append(f"[!] Changement de racine : {exc}")
        finally:
            self._pending_root = ""
            self._set_busy(False)
            self._set_progress("")
            self._sizes.clear()
            self.pathsChanged.emit()
            self.refresh()

    @Slot()
    def resetDataRoot(self):
        """Revient à l'emplacement par défaut (racine du dépôt). Ne copie rien."""
        if self._busy:
            return
        try:
            storage_config.set_data_root(None)
            self._set_status(
                "Racine des données remise à l'emplacement par défaut. "
                "Les fichiers de l'ancienne racine sont conservés."
            )
            self._set_restart_needed(True)
            self.rootApplied.emit(str(storage_config.data_root()))
            self.refresh()
        except OSError as exc:
            self._set_status(str(exc))

    # ── section « Sauvegardes » ───────────────────────────────────────

    def _pending_restore(self) -> str:
        try:
            return backups.pending_restore() or ""
        except Exception:  # noqa: BLE001 - configuration illisible
            return ""

    def _set_backup_message(self, text: str, level: str = "info") -> None:
        self._backup_message = text
        self._backup_message_level = level
        self.backupMessageChanged.emit()

    def _refresh_backups(self) -> None:
        """Relit les manifestes du dossier `sauvegardes/`."""
        try:
            entries = backups.list_backups()
        except Exception as exc:  # noqa: BLE001 - une liste illisible n'arrête rien
            self._logs.append(f"[!] Lecture des sauvegardes : {exc}")
            entries = []
        now = datetime.now()
        self._backups = [backup_row(entry, now) for entry in entries]
        latest = dict(entries[0]) if entries else {}
        # Une sauvegarde vers un disque externe n'est pas dans la liste, mais
        # compte pour « dernière sauvegarde ».
        recorded = storage_config.last_backup()
        if recorded["at"] and (not latest or recorded["at"] > str(latest.get("date", ""))):
            folder = Path(recorded["path"]) if recorded["path"] else None
            if folder is None or folder.parent != backups.backups_dir():
                manifest = backups.read_manifest(folder) if folder else None
                latest = {
                    "date": recorded["at"],
                    "type": (manifest or {}).get("type", ""),
                    "where": f"vers {folder.parent}" if folder else "",
                }
        self._latest_backup = latest
        self.backupsChanged.emit()

    def _refresh_warnings(self) -> None:
        root = storage_config.data_root()
        try:
            self._free_space_text = backups.free_space_text(root)
            self._disk_warning = backups.low_space_warning(root)
            self._sync_warning = backups.sync_warning(root)
        except Exception as exc:  # noqa: BLE001 - un avertissement ne casse rien
            self._logs.append(f"[!] Place libre : {exc}")
        self.warningsChanged.emit()

    def _run_backup(self, destination: Path | None) -> None:
        if self._busy:
            self._set_backup_message("Un traitement est déjà en cours : patientez.", "warn")
            return
        db = paths.annotations_db_path()
        if not db.is_file():
            self._set_backup_message(
                "Aucune base à sauvegarder : le fichier d'annotations n'existe pas encore.",
                "error",
            )
            return
        # La copie passe par l'API de sauvegarde SQLite, qui lit le WAL ;
        # rabattre le journal d'abord (ici, sur le fil de l'interface comme
        # avant) garde aussi le `.db` à jour pour qui le copierait à la main.
        self._checkpoint_wal(db)
        self._set_busy(True)
        self._set_progress("Sauvegarde en cours…")
        self._set_backup_message("Sauvegarde en cours…", "info")
        threading.Thread(
            target=self._backup_worker, args=(destination,), daemon=True
        ).start()

    def _backup_worker(self, destination: Path | None) -> None:
        try:
            if destination is None:
                result = backups.create_backup(backups.TYPE_MANUAL)
            else:
                result = backups.backup_to(destination)
            folder = (result or {}).get("chemin", "")
            self._logs.append(f"Sauvegarde : {folder}")
            self._set_backup_message(f"Sauvegarde enregistrée dans {folder}", "success")
        except backups.BackupError as exc:
            self._logs.append(f"[!] Sauvegarde : {exc}")
            self._set_backup_message(str(exc), "error")
        except Exception as exc:  # noqa: BLE001 - remonté à l'écran
            self._logs.append(f"[!] Sauvegarde : {exc}")
            self._set_backup_message(f"La sauvegarde a échoué : {exc}", "error")
        finally:
            # La liste d'abord : « occupé » ne retombe qu'une fois la
            # nouvelle ligne en place.
            self._refresh_backups()
            self._refresh_warnings()
            self.backupChanged.emit()
            self._set_progress("")
            self._set_busy(False)

    def _checkpoint_wal(self, db: Path) -> None:
        """Rabat le journal WAL dans le `.db` - jamais bloquant pour la copie."""
        try:
            self._ensure_fv()
            from src.annodb.export_core import wal_checkpoint

            if not wal_checkpoint(db):
                self._logs.append(
                    "[!] Journal WAL non rabattu avant la sauvegarde : la copie "
                    "le lit quand même, rien n'est perdu."
                )
        except Exception as exc:  # noqa: BLE001 - la sauvegarde prime
            self._logs.append(f"[!] Checkpoint WAL impossible : {exc}")

    @Slot()
    def backupNow(self):
        """Sauvegarde manuelle complète dans `<racine>/sauvegardes/`.

        **Unique implémentation de la sauvegarde** : base (copie cohérente par
        l'API de sauvegarde SQLite, journal WAL compris, même base ouverte),
        calibrations et synchros, réglages et manifeste - voir
        `annodb/backup.py`. Tourne en fil séparé : la copie de
        `camera_parameters/` peut prendre quelques secondes.
        """
        self._run_backup(None)

    @Slot()
    def backupTo(self):
        """Même sauvegarde, vers un dossier choisi (disque externe)."""
        folder = QFileDialog.getExistingDirectory(
            None, "Sauvegarder vers…", str(storage_config.data_root())
        )
        if not folder:
            return
        self._run_backup(Path(folder))

    @Slot()
    def refreshBackups(self):
        self._refresh_backups()
        self._refresh_warnings()

    @Slot(bool)
    def setAutoBackupEnabled(self, enabled: bool):
        try:
            backups.set_auto_backup_enabled(bool(enabled))
        except OSError as exc:
            self._set_backup_message(f"Réglage non enregistré : {exc}", "error")
        self.autoBackupChanged.emit()

    @Slot(str)
    def scheduleRestore(self, path: str):
        """Programme la restauration ; elle s'applique au prochain démarrage."""
        try:
            backups.schedule_restore(Path(path))
        except Exception as exc:  # noqa: BLE001 - remonté à l'écran
            self._set_backup_message(str(exc), "error")
            self._logs.append(f"[!] Restauration : {exc}")
            return
        self._logs.append(f"Restauration programmée : {path}")
        self._set_backup_message("", "info")
        self.restorePendingChanged.emit()

    @Slot()
    def cancelRestore(self):
        try:
            backups.cancel_restore()
        except OSError as exc:
            self._set_backup_message(str(exc), "error")
        self.restorePendingChanged.emit()

    @Slot()
    def restartNow(self):
        """Relance l'application (même exécutable, mêmes arguments), puis la ferme :
        restauration programmée, ou nouvel emplacement des données.

        La sauvegarde automatique de fermeture est sautée : la restauration
        commence de toute façon par copier l'état actuel. Le moteur de base est
        libéré avant la relance, pour que la nouvelle instance puisse remplacer
        le fichier (elle patiente aussi quelques secondes s'il est encore pris).
        """
        program, args = relaunch_command()
        cwd = os.environ.get(LAUNCH_CWD_ENV) or os.getcwd()
        self._restarting = True
        try:
            self._ensure_fv()
            from src.annodb import connection
            from src.controllers.data_controller import stop_workers

            # Un fil de fond qui écrit encore garderait le fichier ouvert :
            # la nouvelle instance ne pourrait pas le remplacer.
            stop_workers()
            if connection._engine is not None:
                connection._engine.dispose()
        except Exception as exc:  # noqa: BLE001 - la relance passe quand même
            self._logs.append(f"[!] Fermeture de la base : {exc}")
        started = QProcess.startDetached(program, args, cwd)
        if isinstance(started, tuple):
            started = started[0]
        if not started:
            self._restarting = False
            self._set_backup_message(
                "Redémarrage impossible : fermez puis rouvrez AquaMeasure vous-même.",
                "error",
            )
            return
        QCoreApplication.quit()

    @Slot()
    def backupOnClose(self):
        """Branchée sur `aboutToQuit` : ne bloque ni ne plante la fermeture.

        Au-delà de `CLOSE_BACKUP_TIMEOUT_S`, la fenêtre se ferme quand même ;
        l'échec est noté et dit au démarrage suivant (`backup.py`,
        `_report_close_backup_failure`).
        """
        if self._restarting:
            return
        try:
            worker = threading.Thread(target=backups.backup_on_close, daemon=True)
            worker.start()
            worker.join(CLOSE_BACKUP_TIMEOUT_S)
            if worker.is_alive():
                reason = (
                    f"plus de {int(CLOSE_BACKUP_TIMEOUT_S)} secondes, "
                    "fermeture faite sans attendre la fin"
                )
                backups.journal(f"[!] Sauvegarde à la fermeture interrompue : {reason}")
                backups.note_close_backup_failure(reason)
        except Exception as exc:  # noqa: BLE001 - la fermeture passe avant tout
            backups.journal(f"[!] Sauvegarde à la fermeture : {exc}")
            backups.note_close_backup_failure(str(exc))

    @Slot()
    def dismissStartupNotice(self):
        self._startup_notice = ""
        backups.clear_startup_messages()
        self.startupNoticeChanged.emit()
