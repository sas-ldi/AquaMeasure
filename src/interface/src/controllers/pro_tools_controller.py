from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, QProcess, Signal, Slot
from PySide6.QtWidgets import QFileDialog, QInputDialog

from src.util import paths
from src.util.log_model import LogModel


# Formats d'export de session : tableaux, jeu de détection (COCO + YOLO), jeu
# de suivi et comportements (COCO-VID + MOT), jeu broutage (exemples positifs
# et négatifs par piste, D19). Les identifiants restent ceux du script
# (`export_session.py --format`).
GRAZING_FORMAT = "grazing"
SESSION_FORMATS = ("csv", "coco", "tracking", GRAZING_FORMAT)
# Tableaux par défaut : c'est ce que le scientifique ouvre dans Excel ou R.
# Les jeux d'images pour réentraîner l'IA se choisissent exprès (P13, 29/11).
DEFAULT_SESSION_FORMAT = "csv"
# Découpage entraînement / validation / test (pourcentages), graine fixe.
DEFAULT_SPLIT_RATIOS = {"train": 70, "val": 15, "test": 15}
SPLIT_SEED = 42
# Jeu broutage : images par seconde de chaque exemple (le script en garde
# toujours au moins huit par exemple, `export_grazing.MIN_IMAGES_PER_EXAMPLE`).
GRAZING_IMAGES_PER_SECOND_DEFAULT = 1
GRAZING_IMAGES_PER_SECOND_MIN = 1
GRAZING_IMAGES_PER_SECOND_MAX = 30
# Lignes que le script d'export écrit pour l'interface.
PROGRESS_PREFIX = "PROGRESSION "
TEMP_DIR_PREFIX = "DOSSIER_TEMPORAIRE "
TEMP_DIR_SUFFIX = ".en-cours"
EXPORT_CANCELLED_TEXT = "Export annulé : rien n'a été gardé."
# Début de la phrase d'un export dont une partie manque (images non écrites,
# sous-ensemble vide) ; le script d'export dit la même
# (`export_session.INCOMPLETE_PREFIX`).
INCOMPLETE_TEXT = "Export incomplet"
# Dossier d'export choisi devenu inaccessible (clé retirée, disque réseau).
EXPORT_FOLDER_GONE_TEXT = (
    "Dossier d'export inaccessible : {folder}. Choisissez-en un autre "
    "(« Exporter vers… ») ou revenez au dossier par défaut."
)
EXPORT_FOLDER_DIALOG_TITLE = "Exporter vers…"
SESSIONS_EXPORT_KIND = "sessions"
# Exports qui ont leur propre fenêtre de fin (page Données, export de
# plusieurs sessions) : leur résultat s'y lit, sans bandeau en plus.
EXPORT_KINDS_WITH_WINDOW = ("session", SESSIONS_EXPORT_KIND)


class ProToolsController(QObject):
    busyChanged = Signal()
    exportRankChanged = Signal()
    datasetNameChanged = Signal()
    epochsChanged = Signal()
    splitByChanged = Signal()
    datasetVersionChanged = Signal()
    avaHzChanged = Signal()
    lastExportChanged = Signal()
    sessionExportChanged = Signal()
    fishialLibraryImported = Signal()
    # Progression de l'export en cours (0 à 1) et sa phase, en mots.
    exportProgressChanged = Signal()
    exportDirectoryChanged = Signal()
    splitRatiosChanged = Signal()

    # Grain du split, dans l'ordre où on le choisit : le média est le minimum
    # sûr, la session et le site généralisent mieux quand ils existent.
    SPLIT_BY_VALUES = ("media", "session", "site")

    # Rang par défaut des exports de suivi. Sur la base réelle, **aucune** piste
    # ne porte de taxon (0 sur 1685) : à tout autre rang, chaque boîte sortirait
    # en `ignore` et le dataset serait vide.
    TRACKING_RANK = "fish"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._logs = LogModel(self)
        self._fishial_transfer_summary = ""
        self._busy = False
        self._export_rank = "family"
        self._dataset_name = "fishinv"
        self._epochs = 50
        self._split_by = self._default_split_by()
        self._dataset_version = "1.0.0"
        self._ava_hz = 1.0
        self._process: QProcess | None = None
        self._process_generation = 0
        self._last_export_status = "idle"
        self._last_export_code = -1
        self._last_export_directory = ""
        self._last_export_error = ""
        self._last_export_kind = ""
        # Export réussi mais incomplet (vidéos sans leur calibration) : dit à
        # l'utilisateur dans le résultat (`lastExport.warning`).
        self._last_export_warning = ""
        self._last_export_warning_details = ""
        # Une partie promise manque (images non écrites, sous-ensemble vide) :
        # la fenêtre de fin dit « Export incomplet », pas « exportée ».
        self._last_export_incomplete = False
        # Ce que contient le paquet, en une phrase (jeu broutage : exemples
        # par étiquette et par sous-ensemble) : dit dans la fenêtre de fin.
        self._last_export_note = ""
        # Format du dernier export d'une session : son résultat ne se montre
        # que sous ce format (un autre format choisi n'en hérite pas).
        self._last_export_format = ""
        self._active_export_kind = ""
        self._session_export_format = DEFAULT_SESSION_FORMAT
        self._pending_session_id = ""
        self._session_export_state = "idle"
        self._session_preview: dict = {}
        self._missing_media: list[dict] = []
        # Jeux d'entraînement (lot X) : sessions exportées ensemble,
        # proportions du découpage, progression, dossier temporaire.
        self._pending_session_ids: list[str] = []
        self._split_ratios = dict(DEFAULT_SPLIT_RATIOS)
        self._grazing_images_per_second = GRAZING_IMAGES_PER_SECOND_DEFAULT
        self._export_progress = 0.0
        self._export_progress_text = ""
        self._export_temp_dir = ""
        self._cancelled = False
        # Réglages de l'interface : le dossier d'export choisi y est retenu
        # d'une fois sur l'autre (`set_settings`).
        self._settings = None

    def _default_split_by(self) -> str:
        """Grain proposé au premier affichage : `session` dès qu'il en existe.

        `media` - l'ancien défaut - sépare les **deux caméras d'une même
        session stéréo** : le même poisson, au même instant, vu de gauche et de
        droite, partait de part et d'autre du découpage. C'est une fuite de
        données, et elle était silencieuse. La décision est prise par le noyau
        d'export (`export_core.suggest_split_by`) pour que l'interface et la
        ligne de commande ne divergent pas. Sans base lisible, on garde `media`,
        le grain le plus fin qui reste sûr.
        """
        try:
            self._ensure_fv()
            from src.annodb.connection import get_db_path, session_scope
            from src.annodb.export_core import suggest_split_by

            db_path = get_db_path()
            if not db_path.exists():
                return "media"
            with session_scope(db_path) as session:
                return suggest_split_by(session)
        except Exception:
            # Base absente, schéma antérieur, annotations non installé : le
            # défaut ne doit jamais empêcher la page de s'ouvrir.
            return "media"

    def _ensure_fv(self) -> None:
        fv = self._fv_root()
        if fv.is_dir() and str(fv) not in sys.path:
            sys.path.insert(0, str(fv))

    @Property(QObject, constant=True)
    def logs(self):
        return self._logs

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property("QVariantMap", notify=lastExportChanged)
    def lastExport(self):
        """Dernier export lancé ici, conservé après la fin du processus."""
        return {
            "status": self._last_export_status,
            "exitCode": self._last_export_code,
            "directory": self._last_export_directory,
            "error": self._last_export_error,
            "kind": self._last_export_kind,
            "warning": self._last_export_warning,
            "warningDetails": self._last_export_warning_details,
            "incomplete": self._last_export_incomplete,
            "note": self._last_export_note,
            "format": self._last_export_format,
        }

    @Property(bool, notify=sessionExportChanged)
    def includeTracking(self):
        """Compatibilité : vrai quand le format choisi est COCO-VID."""
        return self._session_export_format == "tracking"

    @includeTracking.setter
    def includeTracking(self, value: bool):
        self.sessionExportFormat = "tracking" if value else "coco"

    @Property(str, notify=sessionExportChanged)
    def sessionExportFormat(self):
        return self._session_export_format

    @sessionExportFormat.setter
    def sessionExportFormat(self, value: str):
        value = str(value or "").strip().lower()
        if value not in SESSION_FORMATS:
            value = DEFAULT_SESSION_FORMAT
        if self._session_export_format != value:
            self._session_export_format = value
            self.sessionExportChanged.emit()

    @Property(str, notify=sessionExportChanged)
    def multiExportNote(self):  # noqa: N802 - API QML
        """Ce que contient l'export de plusieurs sessions au format choisi
        (`export_core.multi_session_note`, la règle du noyau d'export)."""
        try:
            self._ensure_fv()
            from src.annodb.export_core import multi_session_note

            return multi_session_note(self._session_export_format)
        except Exception:  # noqa: BLE001 - annotations absent : rien plutôt que faux
            return ""

    @Property(float, notify=exportProgressChanged)
    def exportProgress(self):  # noqa: N802 - API QML
        """Avancement de l'export en cours, de 0 à 1."""
        return self._export_progress

    @Property(str, notify=exportProgressChanged)
    def exportProgressText(self):  # noqa: N802 - API QML
        return self._export_progress_text

    def _set_progress(self, value: float, text: str) -> None:
        self._export_progress = max(0.0, min(1.0, float(value)))
        self._export_progress_text = str(text or "")
        self.exportProgressChanged.emit()

    def _ratio(self, key: str) -> int:
        return int(self._split_ratios[key])

    def _set_ratio(self, key: str, value: int) -> None:
        value = max(1, min(98, int(value)))
        if self._split_ratios[key] != value:
            self._split_ratios[key] = value
            self.splitRatiosChanged.emit()

    @Property(int, notify=splitRatiosChanged)
    def trainPercent(self):  # noqa: N802 - API QML
        return self._ratio("train")

    @trainPercent.setter
    def trainPercent(self, value: int):  # noqa: N802
        self._set_ratio("train", value)

    @Property(int, notify=splitRatiosChanged)
    def valPercent(self):  # noqa: N802 - API QML
        return self._ratio("val")

    @valPercent.setter
    def valPercent(self, value: int):  # noqa: N802
        self._set_ratio("val", value)

    @Property(int, notify=splitRatiosChanged)
    def testPercent(self):  # noqa: N802 - API QML
        return self._ratio("test")

    @testPercent.setter
    def testPercent(self, value: int):  # noqa: N802
        self._set_ratio("test", value)

    @Property(int, notify=splitRatiosChanged)
    def grazingImagesPerSecond(self):  # noqa: N802 - API QML
        """Jeu broutage : images par seconde de chaque exemple, sur toute sa durée."""
        return self._grazing_images_per_second

    @grazingImagesPerSecond.setter
    def grazingImagesPerSecond(self, value: int):  # noqa: N802
        value = max(GRAZING_IMAGES_PER_SECOND_MIN, min(GRAZING_IMAGES_PER_SECOND_MAX, int(value)))
        if value != self._grazing_images_per_second:
            self._grazing_images_per_second = value
            self.splitRatiosChanged.emit()

    @Property(str, notify=sessionExportChanged)
    def sessionExportState(self):
        return self._session_export_state

    @Property(int, notify=sessionExportChanged)
    def missingMediaCount(self):
        return len(self._missing_media)

    @Property(list, notify=sessionExportChanged)
    def missingMedia(self):
        return list(self._missing_media)

    @Property(str, notify=sessionExportChanged)
    def missingMediaMessage(self):
        if not self._missing_media:
            return ""
        # Les choix (retrouver, continuer) sont les boutons juste dessous :
        # la phrase ne les répète pas, la carte d'export garde sa place.
        names = ", ".join(str(row.get("name") or "vidéo") for row in self._missing_media)
        count = len(self._missing_media)
        return f"Vidéo manquante : {names}." if count == 1 else f"Vidéos manquantes ({count}) : {names}."

    @Property(str, notify=exportRankChanged)
    def exportRank(self):
        return self._export_rank

    @exportRank.setter
    def exportRank(self, v: str):
        if self._export_rank != v:
            self._export_rank = v
            self.exportRankChanged.emit()

    @Property(list, constant=True)
    def datasetOptions(self):
        """Catalogue des jeux publics téléchargeables, lu dans le script.

        Le champ était une saisie libre alors que seuls sept noms exacts sont
        acceptés (argparse `choices`) : une faute de frappe faisait échouer le
        téléchargement, et rien dans l'application ne disait où trouver la
        liste. On la lit directement dans download_public_dataset.py - pas
        d'import (le script tire des dépendances lourdes), juste une lecture
        littérale des trois dictionnaires.
        """
        script = self._fv_root() / "scripts" / "download_public_dataset.py"
        options: list[dict] = []
        try:
            import ast

            tree = ast.parse(script.read_text(encoding="utf-8"))
            for node in tree.body:
                if not isinstance(node, ast.Assign):
                    continue
                target = node.targets[0]
                if not isinstance(target, ast.Name):
                    continue
                if target.id not in ("DATASETS", "ZENODO", "DIRECT_ZIPS"):
                    continue
                for key, value in ast.literal_eval(node.value).items():
                    label = str(value.get("label", "")) or key
                    options.append({"id": key, "label": f"{key} - {label}"})
        except (OSError, SyntaxError, ValueError) as exc:
            self._logs.append(f"[!] Catalogue datasets illisible : {exc}")
            return [{"id": self._dataset_name, "label": self._dataset_name}]
        options.append(
            {"id": "synthetic", "label": "synthetic - images générées, pour tester la chaîne"}
        )
        return options

    @Property(int, notify=datasetNameChanged)
    def datasetIndex(self):
        """Position du jeu choisi dans datasetOptions (0 si introuvable)."""
        for i, opt in enumerate(self.datasetOptions):
            if opt["id"] == self._dataset_name:
                return i
        return 0

    @Slot(int)
    def selectDatasetAt(self, index: int):
        options = self.datasetOptions
        if 0 <= index < len(options):
            self.datasetName = options[index]["id"]

    @Property(str, notify=datasetNameChanged)
    def datasetName(self):
        return self._dataset_name

    @datasetName.setter
    def datasetName(self, v: str):
        if self._dataset_name != v:
            self._dataset_name = v
            self.datasetNameChanged.emit()

    @Property(str, notify=splitByChanged)
    def splitBy(self):
        """Grain du split train/val/test : 'media', 'session' ou 'site'."""
        return self._split_by

    @splitBy.setter
    def splitBy(self, v: str):
        v = str(v or "").strip().lower()
        if v not in self.SPLIT_BY_VALUES:
            return
        if self._split_by != v:
            self._split_by = v
            self.splitByChanged.emit()

    @Property(str, notify=datasetVersionChanged)
    def datasetVersion(self):
        """Version semver du dataset produit - un export ne se corrige pas."""
        return self._dataset_version

    @datasetVersion.setter
    def datasetVersion(self, v: str):
        v = str(v or "").strip() or "1.0.0"
        # La version entre dans le nom du dossier d'export : un séparateur de
        # chemin y écrirait ailleurs. Même charte que le noyau d'export.
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$", v):
            self._logs.append(
                f"[!] Version « {v} » refusée (lettres, chiffres, . _ - + "
                f"uniquement) - version conservée : {self._dataset_version}"
            )
            return
        if self._dataset_version != v:
            self._dataset_version = v
            self.datasetVersionChanged.emit()

    @Property(float, notify=avaHzChanged)
    def avaHz(self):
        """Densification du CSV de comportement, en lignes par seconde.

        La valeur est inscrite au manifeste : un dataset AVA densifié à 1 Hz et
        un autre à 5 Hz ne sont pas comparables, et rien d'autre que ce champ
        ne permet de le savoir après coup.
        """
        return self._ava_hz

    @avaHz.setter
    def avaHz(self, v: float):
        # Au-delà de la cadence vidéo, densifier ne crée que des doublons ;
        # en dessous de 0,1 Hz, un intervalle court ne produit plus rien.
        v = max(0.1, min(60.0, float(v)))
        if abs(self._ava_hz - v) > 1e-9:
            self._ava_hz = v
            self.avaHzChanged.emit()

    @Property(int, notify=epochsChanged)
    def epochs(self):
        return self._epochs

    @epochs.setter
    def epochs(self, v: int):
        v = max(1, min(500, int(v)))
        if self._epochs != v:
            self._epochs = v
            self.epochsChanged.emit()

    def _fv_root(self) -> Path:
        return paths.app_root() / "annotations"

    def _python_exe(self) -> str:
        if not getattr(sys, "frozen", False):
            venv = paths.app_root().parent / ".venv"
            venv_py = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            if venv_py.is_file():
                return str(venv_py)
        return sys.executable

    def _set_busy(self, v: bool):
        if self._busy != v:
            self._busy = v
            self.busyChanged.emit()

    def _set_last_export(
        self, status: str, code: int = -1, directory: str = "", error: str = "",
        *, kind: str | None = None, warning: tuple[str, str] = ("", ""),
        incomplete: bool = False, note: str = "",
    ) -> None:
        resolved_kind = str(
            self._active_export_kind if kind is None else kind
        )
        if not resolved_kind:
            resolved_kind = self._last_export_kind
        state = (
            str(status), int(code), str(directory or ""), str(error or ""),
            resolved_kind, str(warning[0] or ""), str(warning[1] or ""),
            bool(incomplete), str(note or ""),
        )
        current = (
            self._last_export_status,
            self._last_export_code,
            self._last_export_directory,
            self._last_export_error,
            self._last_export_kind,
            self._last_export_warning,
            self._last_export_warning_details,
            self._last_export_incomplete,
            self._last_export_note,
        )
        if state == current:
            return
        (
            self._last_export_status,
            self._last_export_code,
            self._last_export_directory,
            self._last_export_error,
            self._last_export_kind,
            self._last_export_warning,
            self._last_export_warning_details,
            self._last_export_incomplete,
            self._last_export_note,
        ) = state
        self.lastExportChanged.emit()
        if (
            resolved_kind in ("session", SESSIONS_EXPORT_KIND)
            and self._pending_session_id
            and status in ("running", "success", "error", "cancelled")
        ):
            self._session_export_state = status
            self.sessionExportChanged.emit()

    @Property(str, notify=lastExportChanged)
    def fishialTransferSummary(self):
        return self._fishial_transfer_summary

    @staticmethod
    def _export_result_from_output(output: str) -> dict:
        decoder = json.JSONDecoder()
        for index, char in enumerate(output):
            if char != "{":
                continue
            try:
                value, _end = decoder.raw_decode(output[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict) and value.get("output_path"):
                return value
        return {}

    @staticmethod
    def _export_directory_from_output(output: str) -> str:
        return str(ProToolsController._export_result_from_output(output).get("output_path", ""))

    # Pourquoi une image prévue n'a pas été écrite (`export_media.FRAME_REASONS`),
    # dit avec les mots de l'utilisateur.
    FRAME_REASON_LABELS = {
        "fichier_media_introuvable": "vidéo introuvable",
        "media_introuvable_en_base": "vidéo absente de la base",
        "frame_non_extractible": "image illisible dans la vidéo",
        "image_non_ecrite": "image non écrite sur le disque",
    }
    # Erreurs connues d'un export, en français (le détail reste au journal).
    EXPORT_ERROR_LABELS = {
        "ExportIntegrityError": "Export refusé par le contrôle de l'export",
        "UnicodeEncodeError": "Export interrompu par un caractère que la console ne sait pas écrire",
        "PermissionError": "Export impossible : dossier protégé ou fichier ouvert ailleurs",
        "FileNotFoundError": "Export impossible : fichier ou dossier introuvable",
        "OSError": "Export impossible : erreur d'écriture sur le disque",
        "MemoryError": "Export interrompu : mémoire insuffisante",
        # Jeu broutage sans aucun exemple : un échec, jamais un jeu vide.
        "GrazingExportError": "Jeu broutage non créé",
    }
    EXPORT_ERROR_DEFAULT = "L'export a échoué"

    @classmethod
    def _export_error_text(cls, output: str) -> str:
        """Une phrase en français au lieu d'une pile Python (X5).

        La dernière ligne « NomErreur: message » de la sortie donne le genre
        d'erreur et son message ; la pile complète reste dans le journal.
        """
        lines = [line.strip() for line in str(output or "").splitlines() if line.strip()]
        for line in reversed(lines):
            match = re.match(r"^(?:[\w.]+\.)?(\w+(?:Error|Exception)):\s*(.*)$", line)
            if match:
                label = cls.EXPORT_ERROR_LABELS.get(match.group(1), cls.EXPORT_ERROR_DEFAULT)
                detail = match.group(2).strip()
                return f"{label} : {detail}" if detail else label
        if lines and not lines[-1].startswith(("Traceback", "File ")):
            return f"{cls.EXPORT_ERROR_DEFAULT} : {lines[-1]}"
        return cls.EXPORT_ERROR_DEFAULT

    @classmethod
    def _image_counts(cls, directory: str) -> tuple[int, int, dict[str, int]]:
        """(images écrites, images prévues, raisons des manquantes) d'un export.

        Lu dans **tous** les `export_report.json` du dossier de cet export (le
        paquet de session en porte un par jeu de données) : en lire une partie
        annonçait réussi un export dont un jeu était incomplet. (0, 0, {}) si
        l'export n'a pas d'images.
        """
        written = expected = 0
        reasons: dict[str, int] = {}
        root = Path(directory)
        try:
            reports = sorted(root.rglob("export_report.json"))
        except OSError:
            return 0, 0, {}
        for report_path in reports:
            try:
                report = json.loads(report_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            images = report.get("coco_image_count", report.get("image_count", 0))
            exclusions = report.get("exclusions") or {}
            missing = int(exclusions.get("frames_not_written", 0) or 0)
            written += int(images or 0)
            expected += int(images or 0) + missing
            for reason, count in (exclusions.get("frames_by_reason") or {}).items():
                reasons[reason] = reasons.get(reason, 0) + int(count or 0)
        return written, expected, reasons

    @classmethod
    def _reasons_text(cls, reasons: dict[str, int]) -> str:
        parts = [
            f"{cls.FRAME_REASON_LABELS.get(reason, reason)} : {count}"
            for reason, count in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))
            if count
        ]
        return ", ".join(parts)

    def _record_export_result(self, code: int, output: str) -> None:
        if self._active_export_kind in ("fishial_local_export", "fishial_local_import"):
            self._fishial_transfer_summary = str(self._export_result_from_output(output).get("message", ""))
        directory = self._export_directory_from_output(output)
        if int(code) != 0:
            self._set_last_export("error", int(code), directory, self._export_error_text(output))
            return
        if not directory:
            self._set_last_export(
                "error", 0, "", "Le processus n'a fourni aucun dossier d'export.",
            )
            return
        if not Path(directory).is_dir():
            self._set_last_export(
                "error", 0, directory, f"Dossier d'export introuvable : {directory}",
            )
            return
        written, expected, reasons = self._image_counts(directory)
        why = self._reasons_text(reasons)
        if expected > 0 and written == 0:
            # Aucune image : un jeu de données vide n'est pas un succès (X6).
            text = (
                f"Export en échec : aucune image écrite sur {expected} prévue"
                f"{'s' if expected > 1 else ''}"
            )
            self._set_last_export("error", 0, directory, f"{text} ({why})." if why else f"{text}.")
            return
        result = self._export_result_from_output(output)
        warning, incomplete = self._export_end_message(result, written, expected, why)
        self._set_last_export(
            "success", 0, directory, warning=warning, incomplete=incomplete,
            note=str(result.get("grazing_note") or ""),
        )

    @classmethod
    def _export_end_message(
        cls, result: dict, written: int, expected: int, why: str,
    ) -> tuple[tuple[str, str], bool]:
        """((message, détails), incomplet) de la fenêtre de fin d'export.

        Le script d'export dit ce qui manque (`incomplete_reasons` : un
        sous-ensemble vide, des événements hors du jeu broutage), ce qu'il a
        écarté (`yolo_excluded_text`), un jeu de suivi sans piste
        (`tracking_note`) et un découpage trop maigre (`split_warning`) ; le
        contenu du jeu broutage (`grazing_note`) va dans `lastExport.note`,
        information neutre et non avertissement ; ici s'ajoutent les images
        non écrites et les vidéos sorties sans leur calibration. Rien n'est
        perdu en silence.
        """
        uncalibrated = cls._uncalibrated_warning(result)
        reasons = [str(item) for item in result.get("incomplete_reasons") or [] if str(item or "")]
        details = []
        if written < expected:
            reasons.insert(0, f"{written} images sur {expected}")
            details.append(
                f"Images manquantes : {why}. Rebranchez ou reliez les vidéos (page Sessions), "
                "puis exportez à nouveau."
                if why else
                "Rebranchez ou reliez les vidéos (page Sessions), puis exportez à nouveau."
            )
        parts = [f"{INCOMPLETE_TEXT} : {' ; '.join(reasons)}."] if reasons else []
        parts += [
            str(result.get(key) or "")
            for key in ("tracking_note", "yolo_excluded_text", "split_warning")
            if str(result.get(key) or "")
        ]
        if uncalibrated[0]:
            parts.append(uncalibrated[0])
            details.append(uncalibrated[1])
        return (" ".join(parts), " ".join(item for item in details if item)), bool(reasons)

    @staticmethod
    def _uncalibrated_warning(result: dict) -> tuple[str, str]:
        """Vidéos exportées sans leur calibration : (message, détails) ou vides.

        Leurs images sont restées non corrigées (brutes) : les boîtes, tracées
        sur l'image corrigée, ne tombent plus au bon endroit.
        """
        items = [item for item in result.get("uncalibrated_media") or [] if item]
        if not items:
            return "", ""
        names = [str(item.get("name") or item.get("media_id") or "") for item in items]
        many = len(names) > 1
        text = (
            f"Export terminé, mais {len(names)} vidéos sont sorties sans leur calibration : "
            "leurs images ne sont pas corrigées."
            if many else
            "Export terminé, mais une vidéo est sortie sans sa calibration : "
            "ses images ne sont pas corrigées."
        )
        details = (
            "Vidéos concernées : " + ", ".join(names) + ". Rouvrez leur session et vérifiez "
            "sa calibration (page Sessions), puis exportez à nouveau."
        )
        return text, details

    def _models_dir(self) -> Path:
        return self._fv_root() / "models"

    def _weights_snapshot(self) -> dict[str, float]:
        """Date de derniere ecriture des poids maison, avant un job."""
        out: dict[str, float] = {}
        d = self._models_dir()
        if not d.is_dir():
            return out
        for f in d.glob("fish_detect_*.pt"):
            try:
                out[f.name] = f.stat().st_mtime
            except OSError:
                pass
        return out

    def _sign_trained_weights(self, before: dict[str, float], rank: str) -> None:
        """Ecrit un descripteur a cote de chaque fichier de poids reecrit.

        Les scripts d'entrainement recopient best.pt vers
        models/fish_detect_<tag>.pt, en ecrasant le precedent : meme nom,
        poids differents, et rien nulle part ne disait a quel rang ni
        quand il avait ete entraine. Ce descripteur repond aux deux.
        """
        import json
        from datetime import datetime

        d = self._models_dir()
        if not d.is_dir():
            return
        for f in sorted(d.glob("fish_detect_*.pt")):
            try:
                mtime = f.stat().st_mtime
            except OSError:
                continue
            if before.get(f.name) == mtime:
                continue  # inchange par ce job
            meta = {
                "rank": rank,
                "epochs": int(self._epochs),
                "trained_at": datetime.fromtimestamp(mtime).isoformat(
                    timespec="seconds"
                ),
            }
            try:
                f.with_suffix(".meta.json").write_text(
                    json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            except OSError as exc:
                self._logs.append(f"[!] Descripteur {f.name} : {exc}")
                continue
            self._logs.append(
                f"Modele {f.name} - rang {rank}, {meta['epochs']} epochs, "
                f"{meta['trained_at']}"
            )

    def _run_script(
        self, script: str, args: list[str], *, is_export: bool = False,
        trained_rank: str = "", export_kind: str = "technical",
    ) -> None:
        if self._busy:
            self._logs.append("[!] Un job Pro est deja en cours")
            return
        if is_export:
            self._active_export_kind = str(export_kind or "technical")
        fv = self._fv_root()
        if not fv.is_dir():
            self._logs.append("[!] Dossier annotations introuvable")
            if is_export:
                self._set_last_export("error", -1)
            return
        script_path = fv / "scripts" / script
        if not script_path.is_file():
            self._logs.append(f"[!] Script introuvable : {script}")
            if is_export:
                self._set_last_export("error", -1)
            return
        self._process_generation += 1
        generation = self._process_generation
        process = QProcess(self)
        self._process = process
        process.setWorkingDirectory(str(fv))
        process.setProcessChannelMode(QProcess.MergedChannels)
        output_chunks: list[str] = []

        def on_ready():
            data = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
            output_chunks.append(data)
            for line in data.splitlines():
                if line.startswith(PROGRESS_PREFIX):
                    parts = line[len(PROGRESS_PREFIX):].split(" ", 1)
                    try:
                        self._set_progress(int(parts[0]) / 100.0, parts[1] if len(parts) > 1 else "")
                    except ValueError:
                        pass
                    continue
                if line.startswith(TEMP_DIR_PREFIX):
                    self._export_temp_dir = line[len(TEMP_DIR_PREFIX):].strip()
                    continue
                if line.strip():
                    self._logs.append(line)

        def finalize():
            if self._process is not process or generation != self._process_generation:
                return False
            self._set_busy(False)
            self._process = None
            self._active_export_kind = ""
            process.deleteLater()
            return True

        def on_finished(code, _status):
            if self._process is not process or generation != self._process_generation:
                return
            on_ready()
            self._logs.append(f"── Termine (code {code}) ──")
            if self._cancelled:
                self._cancelled = False
                self._remove_temp_export()
                if is_export:
                    self._set_last_export("cancelled", int(code), "", EXPORT_CANCELLED_TEXT)
                finalize()
                return
            self._export_temp_dir = ""
            if trained_rank and int(code) == 0:
                self._sign_trained_weights(weights_before, trained_rank)
            if is_export:
                self._record_export_result(int(code), "".join(output_chunks))
                if export_kind == "fishial_local_import" and self._last_export_status == "success":
                    self.fishialLibraryImported.emit()
            finalize()

        def on_error(_error):
            if self._process is not process or generation != self._process_generation:
                return
            on_ready()
            if self._cancelled:
                # Arrêt demandé (le processus tué signale une « panne ») :
                # même fin qu'une annulation terminée normalement.
                self._cancelled = False
                self._remove_temp_export()
                if is_export:
                    self._set_last_export("cancelled", -1, "", EXPORT_CANCELLED_TEXT)
                finalize()
                return
            detail = process.errorString() or "Erreur inconnue du processus"
            self._logs.append(f"[!] Processus : {detail}")
            if is_export:
                self._set_last_export("error", -1, "", detail)
            finalize()

        weights_before = self._weights_snapshot() if trained_rank else {}
        process.readyReadStandardOutput.connect(on_ready)
        process.finished.connect(on_finished)
        process.errorOccurred.connect(on_error)
        cmd = [self._python_exe(), str(script_path), *args]
        self._logs.append(f"▶ {' '.join(cmd)}")
        self._cancelled = False
        self._export_temp_dir = ""
        if is_export:
            self._set_progress(0.0, "Préparation")
            self._set_last_export("running", -1)
        self._set_busy(True)
        process.start(cmd[0], cmd[1:])

    @Slot()
    def downloadPublicDataset(self):
        self._run_script("download_public_dataset.py", ["--dataset", self._dataset_name])

    @Slot()
    def pickIngestCvat(self):
        path, _ = QFileDialog.getOpenFileName(
            None, "Export CVAT", "", "Archives (*.zip);;Tous (*.*)"
        )
        if not path:
            return
        project, ok = QInputDialog.getText(None, "Projet", "Nom du projet DB :")
        if not ok or not project.strip():
            return
        self._run_script(
            "db_ingest_cvat.py",
            ["--export", path, "--project", project.strip()],
        )

    def set_settings(self, settings) -> None:
        """Branche les réglages de l'interface (dossier d'export retenu)."""
        self._settings = settings
        self.exportDirectoryChanged.emit()

    def _chosen_export_directory(self) -> str:
        return str(getattr(self._settings, "export_directory", "") or "")

    def _export_folder(self) -> Path:
        """Où vont les exports : le dossier choisi, sinon celui par défaut."""
        chosen = self._chosen_export_directory()
        return Path(chosen) if chosen else paths.exports_dir()

    def _export_root(self) -> Path:
        """Racine des exports : le dossier choisi (« Exporter vers… »), sinon
        `<racine des données>/data/exports`.

        Le dossier versionné (`<nom>_v<version>_<date>_<hash8>`) y est créé par
        le noyau d'export - un export n'écrase jamais le précédent.
        """
        out = self._export_folder()
        out.mkdir(parents=True, exist_ok=True)
        return out

    @Property(str, notify=exportDirectoryChanged)
    def exportDirectory(self):  # noqa: N802 - API QML
        """Dossier où le prochain export sera écrit."""
        return str(self._export_folder())

    @Property(bool, notify=exportDirectoryChanged)
    def exportDirectoryIsDefault(self):  # noqa: N802 - API QML
        return not self._chosen_export_directory()

    @Slot()
    def chooseExportDirectory(self):  # noqa: N802 - API QML
        """« Exporter vers… » : choisit le dossier des exports, retenu ensuite."""
        if self._busy or self._settings is None:
            return
        current = self._export_folder()
        start = current if current.is_dir() else paths.exports_dir()
        folder = QFileDialog.getExistingDirectory(None, EXPORT_FOLDER_DIALOG_TITLE, str(start))
        if folder:
            self._set_export_directory(folder)

    @Slot()
    def resetExportDirectory(self):  # noqa: N802 - API QML
        """Revient au dossier d'export par défaut."""
        if not self._busy:
            self._set_export_directory("")

    def _set_export_directory(self, folder: str) -> None:
        if self._settings is None:
            return
        chosen = str(folder or "").strip()
        try:
            # Le dossier par défaut choisi à la main reste « par défaut » :
            # il suit la racine des données si elle change.
            if chosen and Path(chosen).resolve() == paths.exports_dir().resolve():
                chosen = ""
        except OSError:
            pass
        self._settings.set_export_directory(chosen)
        self.exportDirectoryChanged.emit()

    def _export_args(self, fmt: str) -> list[str]:
        return [
            "--format", fmt,
            "--rank", self._export_rank,
            "--split-by", self._split_by,
            "--version", self._dataset_version,
            "--out", str(self._export_root()),
        ]

    @Slot()
    def exportDbYolo(self):
        """Export YOLO - dérivé du COCO produit par le même noyau."""
        self._run_script(
            "db_export.py", self._export_args("yolo"), is_export=True,
        )

    @Slot()
    def exportDbCoco(self):
        """Export COCO - le format pivot (ignore, ids re-traçables)."""
        self._run_script(
            "db_export.py", self._export_args("coco"), is_export=True,
        )

    def _load_session_preview(self, session_id: str) -> dict:
        self._ensure_fv()
        import fish_annotate as fa

        return fa.session_export_preview(session_id)

    def _start_session_export(self, *, allow_missing: bool) -> None:
        ids = self._pending_session_ids or [self._pending_session_id]
        try:
            export_root = self._export_root()
        except OSError:
            kind = SESSIONS_EXPORT_KIND if len(ids) > 1 else "session"
            self._set_last_export(
                "error", -1, "", EXPORT_FOLDER_GONE_TEXT.format(folder=self._export_folder()), kind=kind,
            )
            return
        args = []
        for session_id in ids:
            args += ["--session", session_id]
        args += [
            "--format", self._session_export_format,
            "--version", self._dataset_version,
            "--out", str(export_root),
            "--train", str(self._ratio("train")),
            "--val", str(self._ratio("val")),
            "--test", str(self._ratio("test")),
            "--seed", str(SPLIT_SEED),
        ]
        if self._session_export_format == GRAZING_FORMAT:
            args += ["--images-par-seconde", str(self._grazing_images_per_second)]
        if allow_missing:
            args.append("--allow-missing")
        kind = SESSIONS_EXPORT_KIND if len(ids) > 1 else "session"
        self._run_script(
            "export_session.py", args, is_export=True, export_kind=kind,
        )

    @Slot("QVariantList")
    def exportSessions(self, sessionIds):  # noqa: N802,N803 - API QML
        """« Exporter ces sessions » : un seul jeu fusionné, découpé par session.

        Même précontrôle que `exportSession` (vidéos manquantes, avec le choix
        de continuer), au format choisi (`sessionExportFormat`).
        """
        if self._busy:
            return
        ids = [str(s).strip() for s in (sessionIds or []) if str(s).strip()]
        ids = list(dict.fromkeys(ids))
        if not ids:
            self._set_last_export(
                "error", -1, "", "Cochez au moins une session.", kind=SESSIONS_EXPORT_KIND,
            )
            return
        if len(ids) == 1:
            self.exportSession(ids[0])
            return
        self._set_last_export("idle", -1, "", "", kind=SESSIONS_EXPORT_KIND)
        self._pending_session_id = ids[0]
        self._pending_session_ids = ids
        missing: list[dict] = []
        try:
            for session_id in ids:
                preview = self._load_session_preview(session_id)
                for item in preview.get("missing_media") or []:
                    missing.append(dict(item, session_name=preview.get("name") or ""))
        except Exception as exc:
            self._missing_media = []
            self._session_export_state = "error"
            self.sessionExportChanged.emit()
            self._set_last_export("error", -1, "", str(exc), kind=SESSIONS_EXPORT_KIND)
            return
        self._missing_media = missing
        if missing and self._session_export_format != "csv":
            self._session_export_state = "missing"
            self.sessionExportChanged.emit()
            return
        self._start_session_export(allow_missing=False)

    def _remove_temp_export(self) -> None:
        """Retire le dossier temporaire d'un export arrêté (jamais autre chose)."""
        temp = str(self._export_temp_dir or "")
        self._export_temp_dir = ""
        if not temp:
            return
        path = Path(temp)
        try:
            root = self._export_root().resolve()
            inside = path.resolve().parent == root
        except OSError:
            inside = False
        if inside and path.name.startswith(".") and path.name.endswith(TEMP_DIR_SUFFIX):
            import shutil

            shutil.rmtree(path, ignore_errors=True)
            self._logs.append(f"Dossier temporaire retiré : {path}")
        else:
            self._logs.append(f"[!] Dossier temporaire laissé en place (hors des exports) : {path}")

    @Slot()
    def cancelExport(self):  # noqa: N802 - API QML
        """Arrête l'export en cours ; son dossier temporaire est retiré."""
        if self._process is None or self._process.state() == QProcess.NotRunning:
            return
        self._cancelled = True
        self._set_progress(self._export_progress, "Annulation…")
        self._process.kill()

    @Slot(str)
    def exportSession(self, session_id: str):
        """Action principale : précontrôle puis paquet COCO de la session."""
        if self._busy:
            return
        session_id = str(session_id or "").strip()
        if not session_id:
            self._set_last_export(
                "error", -1, "", "Créez ou sélectionnez d'abord une session.",
                kind="session",
            )
            return
        if self._last_export_format != self._session_export_format:
            self._last_export_format = self._session_export_format
            self.lastExportChanged.emit()
        self._set_last_export("idle", -1, "", "", kind="session")
        self._pending_session_id = session_id
        self._pending_session_ids = [session_id]
        try:
            self._session_preview = self._load_session_preview(session_id)
            self._missing_media = list(self._session_preview.get("missing_media") or [])
        except Exception as exc:
            self._missing_media = []
            self._session_export_state = "error"
            self.sessionExportChanged.emit()
            self._set_last_export("error", -1, "", str(exc), kind="session")
            return
        if self._missing_media and self._session_export_format != "csv":
            self._session_export_state = "missing"
            self.sessionExportChanged.emit()
            return
        self._start_session_export(allow_missing=False)

    @Slot()
    def continueSessionExport(self):
        """Choix explicite : produire le paquet sans les vidéos absentes."""
        if self._pending_session_id and not self._busy:
            self._start_session_export(allow_missing=True)

    @Slot()
    def repointNextMissingMedia(self):
        """Demande le nouvel emplacement du premier fichier manquant."""
        if not self._pending_session_id or not self._missing_media:
            return
        expected = self._missing_media[0]
        path, _ = QFileDialog.getOpenFileName(
            None,
            f"Retrouver {expected.get('name') or 'la vidéo'}",
            "",
            "Vidéos (*.mp4 *.avi *.mov *.mkv);;Tous (*.*)",
        )
        if not path:
            return
        try:
            self._ensure_fv()
            import fish_annotate as fa

            # Même service que « Relier… » de la page Sessions (`annodb.relink`).
            done = fa.repoint_media(str(expected.get("media_id") or ""), path)
            self._sessions_follow_relink(self._pending_session_id, done or {})
            self._session_preview = self._load_session_preview(self._pending_session_id)
            self._missing_media = list(self._session_preview.get("missing_media") or [])
            self._session_export_state = "missing" if self._missing_media else "ready"
            self.sessionExportChanged.emit()
            if not self._missing_media:
                self._start_session_export(allow_missing=False)
        except Exception as exc:
            self._session_export_state = "missing"
            self.sessionExportChanged.emit()
            self._set_last_export("error", -1, "", str(exc), kind="session")
            # L'erreur explique pourquoi ce fichier n'est pas le bon, mais le
            # parcours doit rester sur l'étape « vidéo manquante » pour que
            # l'utilisateur puisse immédiatement en choisir une autre.
            self._session_export_state = "missing"
            self.sessionExportChanged.emit()

    def _sessions_follow_relink(self, session_id: str, done: dict) -> None:
        """Vidéo reliée depuis l'export : la session et son établi suivent.

        Sans cela, le `videos.txt` rangé de la prise garderait l'ancien
        chemin et la page Sessions afficherait encore la vidéo introuvable.
        """
        old, new = str(done.get("old_path") or ""), str(done.get("path") or "")
        if not session_id or not old or not new:
            return
        sessions = getattr(self.parent(), "sessions", None)
        follow = getattr(sessions() if callable(sessions) else None, "applyRelinkedPaths", None)
        try:
            if callable(follow):
                follow(session_id, {old: new})
            else:
                from src.controllers import session_context

                session_context.repoint_videos(session_id, {old: new})
        except Exception as exc:  # noqa: BLE001 - la vidéo est reliée, l'export continue
            self._logs.append(f"[!] Vidéo reliée, session non rafraîchie : {exc}")

    @Slot()
    def openLastExportFolder(self):
        folder = Path(self._last_export_directory)
        if folder.is_dir():
            os.startfile(str(folder))
        else:
            self._logs.append(f"[!] Dossier d'export introuvable : {folder}")

    @Slot()
    def exportTracking(self):
        """Export de suivi : COCO-VID (pivot) **et** son dérivé MOTChallenge.

        Le rang est forcé à `fish` : les pistes de la base ne portent aucun
        taxon, et un rang plus fin ne produirait que des boîtes `ignore`.
        """
        args = self._export_args("mot")
        # `--rank` est déjà dans `_export_args` : on remplace sa valeur plutôt
        # que d'en ajouter une seconde, qu'argparse trancherait en silence.
        args[args.index("--rank") + 1] = self.TRACKING_RANK
        self._logs.append(
            f"▶ Export suivi (COCO-VID + MOT), rang {self.TRACKING_RANK}"
        )
        self._run_script("db_export.py", args, is_export=True)

    @Slot()
    def exportBehavior(self):
        """Export de comportement : CSV type AVA + table de labels + intervalles."""
        args = self._export_args("ava") + ["--ava-hz", f"{self._ava_hz:g}"]
        args[args.index("--rank") + 1] = self.TRACKING_RANK
        self._logs.append(
            f"▶ Export comportement (AVA + intervalles) à {self._ava_hz:g} Hz"
        )
        self._run_script("db_export.py", args, is_export=True)

    @Slot()
    def trainDetect(self):
        self._run_script("train_detect.py", [], trained_rank="family")

    @Slot()
    def retrainFromDb(self):
        # Même grain de split et même racine d'export que le bouton « Export
        # YOLO » : le réentraînement doit porter sur le dataset qu'on vient de
        # produire, pas sur un dossier voisin.
        self._run_script(
            "retrain_from_db.py",
            [
                "--rank", self._export_rank,
                "--split-by", self._split_by,
                "--out", str(self._export_root()),
                "--epochs", str(self._epochs),
            ],
            trained_rank=self._export_rank,
        )

    @Slot()
    def exportCropsEmbeddings(self):
        out = paths.exports_dir() / "crops_embeddings"
        out.mkdir(parents=True, exist_ok=True)
        self._run_script(
            "export_crops.py",
            ["--out", str(out), "--embeddings"],
        )

    @Slot(str)
    def exportSessionCrops(self, media_id: str = ""):
        """Export bounding-box crops + rich metadata for one session (or all)."""
        sub = "crops_session" if media_id else "crops_all"
        out = paths.exports_dir() / sub
        out.mkdir(parents=True, exist_ok=True)
        args = ["--out", str(out), "--embeddings"]
        if media_id:
            args += ["--media-id", media_id]
        self._run_script("export_crops.py", args)

    @Slot()
    def exportFishialLocal(self):
        if self._busy:
            return
        self._fishial_transfer_summary = ""
        self._run_script(
            "transfer_fishial_library.py", ["export", "--out", str(self._export_root())],
            is_export=True, export_kind="fishial_local_export",
        )

    @Slot()
    def importFishialLocal(self):
        if self._busy:
            return
        archive, _ = QFileDialog.getOpenFileName(
            None, "Importer un Fishial local", "", "Bibliothèque Fishial (*.zip)",
        )
        if not archive:
            return
        self._fishial_transfer_summary = ""
        self._run_script(
            "transfer_fishial_library.py", ["import", "--archive", archive],
            is_export=True, export_kind="fishial_local_import",
        )

    @Slot()
    def exportFishialLibrary(self):
        """Copie portable des crops locaux, rangés par espèce."""
        self._run_script(
            "export_fishial_library.py",
            ["--out", str(self._export_root())],
            is_export=True,
            export_kind="fishial",
        )

    # `exportGrazingForMedia` (CSV d'intervalles d'une seule vidéo, sans
    # bouton) est retiré : le jeu broutage d'une ou plusieurs sessions
    # (`sessionExportFormat = "grazing"`) le remplace. Le script
    # `export_grazing_dataset.py` reste pour la ligne de commande.

    @Slot()
    def auditDataset(self):
        """Audite le **dernier export** enregistré dans `export_runs`.

        Sans argument, le script auditait le dataset public téléchargé : on
        vérifiait donc autre chose que ce qu'on venait d'exporter.
        """
        self._logs.append("▶ Audit du dernier export enregistré (export_runs)")
        self._run_script("audit_dataset.py", [])

    @Slot()
    def cancelJob(self):
        if self._process and self._process.state() != QProcess.NotRunning:
            self._process.kill()
            self._logs.append("[!] Job annule")
