from __future__ import annotations

import json

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from src.controllers import notices
from src.util import paths
from src.util import storage_config as _fish_vision_path  # noqa: F401  (rend src.annodb importable)
from src.annodb import seed_madagascar  # noqa: E402
from src.util.wording import decimal

# Préréglages calibration - seule source de vérité pour le comportement OpenCV / scan.
# Essai Madagascar (17/12/2026) : « Rapide » donne le même résultat que
# « Complet » (l'ancien Standard) en trois fois moins de temps ; « Précis »,
# plus long et moins bon, a disparu.
CALIB_PRESET_DEFAULT = "fast"
CALIB_PRESET_COMPLETE = "complete"
# Anciens noms encore présents dans les fichiers de réglages enregistrés.
CALIB_PRESET_ALIASES = {"standard": CALIB_PRESET_COMPLETE, "precise": CALIB_PRESET_COMPLETE}
CALIB_QUALITY_PRESETS: dict[str, dict] = {
    "fast": {
        "label": "Rapide",
        "max_views": 50,
        "max_pairs": 50,
        "scan_stride": 8,
        "dense_window": 12,
        "dense_stride": 3,
        "camera_scale": 1.0,
    },
    CALIB_PRESET_COMPLETE: {
        "label": "Complet",
        "max_views": 80,
        "max_pairs": 120,
        "scan_stride": 6,
        "dense_window": 18,
        "dense_stride": 1,
        "camera_scale": 1.0,
    },
}

# Durée annoncée d'une calibration, calée sur l'essai de Madagascar (processeur
# seul) : Rapide 2 min 50, Complet 8 min 15, Rapide sur 50 s de vidéo 1 min 15.
# La mire est à l'image presque tout du long, la recherche lit donc une image
# sur `dense_stride` ; le calcul qui suit pèse selon les vues retenues. Calage
# fait pour une fenêtre de 9 629 images (60 images par seconde), à revoir si la
# recette mesure autre chose.
CALIB_SECONDS_PER_PAIR_READ = 0.047
CALIB_SECONDS_PER_VIEW_SOLVED = 0.17

# Préréglages densité du scan v2 (saut sans mire + rafale après mire).
SCAN_DENSITY_PRESETS: dict[str, dict[str, int]] = {
    "sparse": {"scan_stride": 8, "dense_window": 12, "dense_stride": 3},
    "balanced": {"scan_stride": 5, "dense_window": 20, "dense_stride": 1},
    "detailed": {"scan_stride": 3, "dense_window": 35, "dense_stride": 1},
}

_CALIB_SETTINGS_FILE = "calib_scan_settings.json"
_UI_SETTINGS_FILE = "ui_settings.json"

# Largeurs de panneaux retenues d'un lancement à l'autre (R-TAILLE), par page,
# en pixels de référence (avant `Theme.uiScale`). Hors de ces bornes, ou
# illisible : la largeur par défaut de la page.
PANEL_WIDTH_MIN = 160
PANEL_WIDTH_MAX = 1600
# Fenêtre retenue d'un lancement à l'autre : hors de ces bornes (points
# d'écran), la valeur est jetée et la fenêtre s'ouvre agrandie.
WINDOW_SIZE_MIN = 400
WINDOW_SIZE_MAX = 20000

# Saut rapide de la barre de transport (page Mesure). Deux quantites sont
# retenues, une par unite : basculer de « images » a « secondes » ne doit pas
# faire perdre le reglage precedent.
TRANSPORT_JUMP_UNITS = ("frames", "seconds")
DEFAULT_JUMP_FRAMES = 30
DEFAULT_JUMP_SECONDS = 5.0
MAX_JUMP_FRAMES = 9999
MAX_JUMP_SECONDS = 600.0


# Mires imprimees du projet (docs/mires_test). "sq" = (cases dans la largeur,
# cases dans la hauteur) du FICHIER imprime, tel que l'attend OpenCV : inversees
# (7x20, 7x5), OpenCV ne detecte aucun coin. Le libelle, lui, compte les cases
# comme le terrain tient la mire (en paysage) : la petite A3 y fait 7 x 5.
# Le moteur essaie de toute facon la grille inversee (aquameasure.py,
# _pick_charuco_orientation) et lit cette table pour sa sonde.
CHARUCO_PRESETS: dict[str, dict] = {
    "a3": {"label": "Petite mire A3 · 7 × 5 cases", "sq": (5, 7),
           "square_mm": 49.5, "marker_mm": 37.0, "dict": "DICT_5X5_100"},
    "long": {"label": "Grande mire 84 cm · 20 × 7 cases", "sq": (20, 7),
             "square_mm": 39.0, "marker_mm": 29.0, "dict": "DICT_5X5_100"},
}


class SettingsController(QObject):
    proModeChanged = Signal()
    charucoSettingsChanged = Signal()
    calibSettingsChanged = Signal()
    transportJumpChanged = Signal()
    proposalsLimitedChanged = Signal()
    # R-ENREG : le seul signal « c'est enregistré », émis après écriture, une
    # fois par rafale de changements. `Main.qml` le porte à `App.notify`.
    saved = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pro_mode = False
        self._sq_x = 5
        self._sq_y = 7
        self._square_mm = 49.5
        self._marker_mm = 37.0
        self._dict_name = "DICT_5X5_100"
        self._min_corners = 6
        self._baseline_mm = 800.0
        self._calib_quality_preset = CALIB_PRESET_DEFAULT
        self._apply_preset_values(CALIB_QUALITY_PRESETS[CALIB_PRESET_DEFAULT])
        self._transport_jump_unit = "frames"
        self._transport_jump_frames = DEFAULT_JUMP_FRAMES
        self._transport_jump_seconds = DEFAULT_JUMP_SECONDS
        self._panel_widths: dict[str, int] = {}
        # Fenêtre du lancement précédent (place, taille, agrandie ou non),
        # page où l'on était, dossier d'export choisi.
        self._window: dict = {}
        self._last_page = -1
        self._export_directory = ""
        # Propositions de l'IA limitées à la liste de Madagascar : non par
        # défaut, Fishial propose toutes ses espèces.
        self._proposals_limited = False
        seed_madagascar.set_proposals_limited(False)
        self._written: dict[str, str] = {}
        self._saved_timer = QTimer(self)
        self._saved_timer.setSingleShot(True)
        self._saved_timer.setInterval(notices.SAVED_GROUP_MS)
        self._saved_timer.timeout.connect(lambda: self.saved.emit(notices.SAVED_TEXT))
        self._load_calib_scan_settings()
        self._load_ui_settings()
        notices.set_saved_sink(self.reportSaved)
        # La mire etait oubliee a chaque redemarrage.
        self.charucoSettingsChanged.connect(self._save_calib_scan_settings)

    def _apply_preset_values(self, preset: dict) -> None:
        self._max_views = int(preset["max_views"])
        self._max_pairs = int(preset["max_pairs"])
        self._calib_stride = int(preset["scan_stride"])
        self._calib_dense = int(preset["dense_window"])
        self._calib_dense_stride = int(preset.get("dense_stride", 1))
        self._calib_camera_scale = float(preset["camera_scale"])

    @Slot()
    def reportSaved(self) -> None:
        """Un réglage vient d'être écrit : « Enregistré », une fois par rafale.

        Les autres réglages persistants (détecteur, export, Fishial) passent
        par ici, depuis le QML (`Settings.reportSaved()`) ou depuis Python
        (`notices.report_saved()`).
        """
        self._saved_timer.start()

    @Property(str, constant=True)
    def savedText(self):
        return notices.SAVED_TEXT

    def _write_settings(self, name: str, data: dict, *, announce: bool = True) -> bool:
        """Écrit un fichier de réglages ; vrai si le disque a changé."""
        text = json.dumps(data, indent=2) + "\n"
        if self._written.get(name) == text:
            return False
        try:
            paths.ensure_camera_params_dir()
            paths.cam_param(name).write_text(text, encoding="utf-8")
        except OSError:
            return False
        self._written[name] = text
        if announce:
            self.reportSaved()
        return True

    def _mark_custom_preset(self) -> None:
        if self._calib_quality_preset != "custom":
            self._calib_quality_preset = "custom"
            self.calibSettingsChanged.emit()

    def _save_calib_scan_settings(self, announce: bool = True) -> None:
        data = {
            "preset_id": self._calib_quality_preset,
            "max_views": self._max_views,
            "max_pairs": self._max_pairs,
            "scan_stride": self._calib_stride,
            "dense_window": self._calib_dense,
            "dense_stride": self._calib_dense_stride,
            "camera_scale": self._calib_camera_scale,
            "min_corners": self._min_corners,
            "baseline_mm": self._baseline_mm,
            "charuco": {"sq": [self._sq_x, self._sq_y], "square_mm": self._square_mm,
                        "marker_mm": self._marker_mm, "dict": self._dict_name},
        }
        self._write_settings(_CALIB_SETTINGS_FILE, data, announce=announce)

    def _load_calib_scan_settings(self) -> None:
        path = paths.cam_param(_CALIB_SETTINGS_FILE)
        if not path.is_file():
            self._save_calib_scan_settings(announce=False)
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        board = data.get("charuco")
        if isinstance(board, dict):
            try:
                self._sq_x, self._sq_y = (int(v) for v in board["sq"])
                self._square_mm = float(board["square_mm"])
                self._marker_mm = float(board["marker_mm"])
                self._dict_name = str(board["dict"])
            except (KeyError, TypeError, ValueError):
                pass
        preset_id = data.get("preset_id", CALIB_PRESET_DEFAULT)
        preset_id = CALIB_PRESET_ALIASES.get(preset_id, preset_id)
        if preset_id in CALIB_QUALITY_PRESETS:
            self._calib_quality_preset = preset_id
            self._apply_preset_values(CALIB_QUALITY_PRESETS[preset_id])
        else:
            self._calib_quality_preset = "custom"
            self._max_views = int(data.get("max_views", self._max_views))
            self._max_pairs = int(data.get("max_pairs", self._max_pairs))
            self._calib_stride = int(data.get("scan_stride", self._calib_stride))
            self._calib_dense = int(data.get("dense_window", self._calib_dense))
            self._calib_dense_stride = int(
                data.get("dense_stride", getattr(self, "_calib_dense_stride", 1))
            )
            self._calib_camera_scale = float(
                data.get("camera_scale", self._calib_camera_scale)
            )
        self._min_corners = int(data.get("min_corners", self._min_corners))
        self._baseline_mm = float(data.get("baseline_mm", self._baseline_mm))
        self.calibSettingsChanged.emit()

    # -- saut rapide de la barre de transport -----------------------------
    #
    # Reglage d'interface, pas de calibration : il vit dans son propre fichier
    # a cote des autres reglages hors git, et se recharge au demarrage suivant.

    def _save_ui_settings(self, announce: bool = True) -> None:
        data = {
            "transport_jump_unit": self._transport_jump_unit,
            "transport_jump_frames": self._transport_jump_frames,
            "transport_jump_seconds": self._transport_jump_seconds,
            "panel_widths": dict(sorted(self._panel_widths.items())),
        }
        if self._window:
            data["window"] = dict(self._window)
        if self._last_page >= 0:
            data["last_page"] = self._last_page
        if self._export_directory:
            data["export_directory"] = self._export_directory
        if self._proposals_limited:
            data["proposals_limited_to_reference"] = True
        self._write_settings(_UI_SETTINGS_FILE, data, announce=announce)

    def _load_ui_settings(self) -> None:
        path = paths.cam_param(_UI_SETTINGS_FILE)
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        unit = str(data.get("transport_jump_unit", self._transport_jump_unit))
        if unit in TRANSPORT_JUMP_UNITS:
            self._transport_jump_unit = unit
        try:
            self._transport_jump_frames = self._clamp_jump_frames(
                data.get("transport_jump_frames", self._transport_jump_frames)
            )
            self._transport_jump_seconds = self._clamp_jump_seconds(
                data.get("transport_jump_seconds", self._transport_jump_seconds)
            )
        except (TypeError, ValueError):
            pass
        widths = data.get("panel_widths")
        if isinstance(widths, dict):
            for key, value in widths.items():
                width = self._valid_panel_width(value)
                if width is not None:
                    self._panel_widths[str(key)] = width
        window = data.get("window")
        if isinstance(window, dict):
            self._window = self._valid_window(window)
        page = data.get("last_page")
        if isinstance(page, int) and not isinstance(page, bool) and page >= 0:
            self._last_page = page
        folder = data.get("export_directory")
        if isinstance(folder, str):
            self._export_directory = folder.strip()
        self._proposals_limited = data.get("proposals_limited_to_reference") is True
        seed_madagascar.set_proposals_limited(self._proposals_limited)
        self.transportJumpChanged.emit()
        self.proposalsLimitedChanged.emit()

    # -- fenêtre, page et dossier d'export retenus --------------------------

    @staticmethod
    def _valid_window(value: dict) -> dict:
        """Place et taille plausibles, ou {} : une valeur abîmée ne doit
        jamais ouvrir une fenêtre invisible."""
        try:
            x, y = int(value["x"]), int(value["y"])
            width, height = int(value["width"]), int(value["height"])
        except (KeyError, TypeError, ValueError):
            return {}
        if not (WINDOW_SIZE_MIN <= width <= WINDOW_SIZE_MAX and WINDOW_SIZE_MIN <= height <= WINDOW_SIZE_MAX):
            return {}
        if abs(x) > WINDOW_SIZE_MAX or abs(y) > WINDOW_SIZE_MAX:
            return {}
        return {"x": x, "y": y, "width": width, "height": height,
                "maximized": bool(value.get("maximized", True))}

    @Property("QVariantMap", constant=True)
    def windowState(self):  # noqa: N802 - API QML
        """Fenêtre du lancement précédent ({} : première fois, agrandie)."""
        return dict(self._window)

    @Slot(int, int, int, int, bool)
    def rememberWindow(self, x: int, y: int, width: int, height: int, maximized: bool) -> None:  # noqa: N802
        """Retient la fenêtre à sa fermeture (une taille : aucun message).

        `x, y, width, height` : la fenêtre non agrandie, pour la retrouver
        en quittant le plein écran au lancement suivant."""
        state = self._valid_window({"x": x, "y": y, "width": width, "height": height,
                                    "maximized": maximized})
        if not state or state == self._window:
            return
        self._window = state
        self._save_ui_settings(announce=False)

    @Slot(int, result=int)
    def rememberedPage(self, fallback: int) -> int:  # noqa: N802 - API QML
        return self._last_page if self._last_page >= 0 else int(fallback)

    @Slot(int)
    def rememberPage(self, page: int) -> None:  # noqa: N802 - API QML
        page = int(page)
        if page < 0 or page == self._last_page:
            return
        self._last_page = page
        self._save_ui_settings(announce=False)

    @property
    def export_directory(self) -> str:
        """Dossier d'export choisi ("" : le dossier par défaut)."""
        return self._export_directory

    def set_export_directory(self, folder: str) -> None:
        folder = str(folder or "").strip()
        if folder == self._export_directory:
            return
        self._export_directory = folder
        # Un réglage choisi par l'utilisateur : dit « Enregistré » (R-ENREG).
        self._save_ui_settings()

    # -- largeurs de panneaux (R-TAILLE) -----------------------------------

    @staticmethod
    def _valid_panel_width(value) -> int | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if value != value or not PANEL_WIDTH_MIN <= value <= PANEL_WIDTH_MAX:
            return None
        return int(round(value))

    @Property(int, constant=True)
    def panelSizeMin(self) -> int:  # noqa: N802 - API QML
        """Plus petite taille retenue (pixels de référence) : en dessous,
        `setPanelWidth` ne retient rien. Les poignées s'y arrêtent."""
        return PANEL_WIDTH_MIN

    @Slot(str, int, result=int)
    def panelWidth(self, key: str, fallback: int) -> int:
        """Largeur retenue pour ce panneau, ou `fallback` si rien de valable."""
        return self._panel_widths.get(str(key), int(fallback))

    @Slot(str, int)
    def setPanelWidth(self, key: str, width: int) -> None:
        """Retient la largeur tirée à la main (une taille, pas un réglage :
        aucun message)."""
        name = str(key)
        valid = self._valid_panel_width(width)
        if not name or valid is None or self._panel_widths.get(name) == valid:
            return
        self._panel_widths[name] = valid
        self._save_ui_settings(announce=False)

    @Slot(str)
    def clearPanelWidth(self, key: str) -> None:  # noqa: N802 - API QML
        """Oublie la taille retenue : le panneau reprend sa taille par défaut
        (double-clic sur sa poignée)."""
        if self._panel_widths.pop(str(key), None) is not None:
            self._save_ui_settings(announce=False)

    @staticmethod
    def _clamp_jump_frames(value) -> int:
        return max(1, min(MAX_JUMP_FRAMES, int(value)))

    @staticmethod
    def _clamp_jump_seconds(value) -> float:
        return round(max(0.1, min(MAX_JUMP_SECONDS, float(value))), 2)

    @Property(str, notify=transportJumpChanged)
    def transportJumpUnit(self):
        return self._transport_jump_unit

    @transportJumpUnit.setter
    def transportJumpUnit(self, value: str):
        unit = str(value)
        if unit not in TRANSPORT_JUMP_UNITS or unit == self._transport_jump_unit:
            return
        self._transport_jump_unit = unit
        self._save_ui_settings()
        self.transportJumpChanged.emit()

    @Property(int, notify=transportJumpChanged)
    def transportJumpFrames(self):
        return self._transport_jump_frames

    @transportJumpFrames.setter
    def transportJumpFrames(self, value: int):
        try:
            frames = self._clamp_jump_frames(value)
        except (TypeError, ValueError):
            return
        if frames == self._transport_jump_frames:
            return
        self._transport_jump_frames = frames
        self._save_ui_settings()
        self.transportJumpChanged.emit()

    @Property(float, notify=transportJumpChanged)
    def transportJumpSeconds(self):
        return self._transport_jump_seconds

    @transportJumpSeconds.setter
    def transportJumpSeconds(self, value: float):
        try:
            seconds = self._clamp_jump_seconds(value)
        except (TypeError, ValueError):
            return
        if abs(seconds - self._transport_jump_seconds) < 1e-9:
            return
        self._transport_jump_seconds = seconds
        self._save_ui_settings()
        self.transportJumpChanged.emit()

    @Slot(str, float)
    def setTransportJump(self, unit: str, amount: float):
        """Pose unite et quantite d'un coup - un seul enregistrement disque."""
        changed = False
        text = str(unit)
        if text in TRANSPORT_JUMP_UNITS and text != self._transport_jump_unit:
            self._transport_jump_unit = text
            changed = True
        try:
            if self._transport_jump_unit == "seconds":
                value = self._clamp_jump_seconds(amount)
                if abs(value - self._transport_jump_seconds) >= 1e-9:
                    self._transport_jump_seconds = value
                    changed = True
            else:
                value = self._clamp_jump_frames(amount)
                if value != self._transport_jump_frames:
                    self._transport_jump_frames = value
                    changed = True
        except (TypeError, ValueError):
            pass
        if changed:
            self._save_ui_settings()
            self.transportJumpChanged.emit()

    @Slot(float, result=int)
    def transportJumpStep(self, fps: float) -> int:
        """Taille du saut en images, pour la cadence donnee.

        En secondes, une cadence absente ou absurde retomberait sur 0 image :
        le bouton ne ferait alors rien. On se rabat sur 30 img/s, la valeur par
        defaut du lecteur, et on garantit au moins une image de deplacement.
        """
        if self._transport_jump_unit == "seconds":
            rate = float(fps) if fps and fps > 0 else 30.0
            return max(1, int(round(self._transport_jump_seconds * rate)))
        return max(1, self._transport_jump_frames)

    @Property(str, notify=transportJumpChanged)
    def transportJumpLabel(self):
        """Libelle court affiche sur le bouton et dans son infobulle."""
        if self._transport_jump_unit == "seconds":
            seconds = self._transport_jump_seconds
            text = f"{seconds:g}"
            return f"{text} s"
        return f"{self._transport_jump_frames} img"

    @Property(bool, notify=proposalsLimitedChanged)
    def proposalsLimited(self):
        """« Limiter les propositions de l'IA aux espèces de Madagascar »."""
        return self._proposals_limited

    @Slot(bool)
    def setProposalsLimited(self, on: bool) -> None:
        """Vaut pour les propositions suivantes ; enregistré, « Enregistré »."""
        on = bool(on)
        if on == self._proposals_limited:
            return
        self._proposals_limited = on
        seed_madagascar.set_proposals_limited(on)
        self.proposalsLimitedChanged.emit()
        self._save_ui_settings()

    @Property(bool, notify=proModeChanged)
    def proMode(self):
        return self._pro_mode

    @proMode.setter
    def proMode(self, v: bool):
        if self._pro_mode != v:
            self._pro_mode = v
            self.proModeChanged.emit()

    @Property(int, notify=charucoSettingsChanged)
    def charucoSquaresX(self):
        return self._sq_x

    @charucoSquaresX.setter
    def charucoSquaresX(self, v: int):
        self._sq_x = v
        self.charucoSettingsChanged.emit()

    @Property(int, notify=charucoSettingsChanged)
    def charucoSquaresY(self):
        return self._sq_y

    @charucoSquaresY.setter
    def charucoSquaresY(self, v: int):
        self._sq_y = v
        self.charucoSettingsChanged.emit()

    @Property(float, notify=charucoSettingsChanged)
    def charucoSquareLengthMm(self):
        return self._square_mm

    @charucoSquareLengthMm.setter
    def charucoSquareLengthMm(self, v: float):
        self._square_mm = v
        self.charucoSettingsChanged.emit()

    @Property(float, notify=charucoSettingsChanged)
    def charucoMarkerLengthMm(self):
        return self._marker_mm

    @charucoMarkerLengthMm.setter
    def charucoMarkerLengthMm(self, v: float):
        self._marker_mm = v
        self.charucoSettingsChanged.emit()

    @Property(str, notify=charucoSettingsChanged)
    def charucoDictName(self):
        return self._dict_name

    @charucoDictName.setter
    def charucoDictName(self, v: str):
        self._dict_name = v
        self.charucoSettingsChanged.emit()

    @Property(str, notify=calibSettingsChanged)
    def calibQualityPreset(self):
        return self._calib_quality_preset

    @Property(str, notify=calibSettingsChanged)
    def calibQualityPresetLabel(self):
        if self._calib_quality_preset == "custom":
            return "Personnalisé"
        preset = CALIB_QUALITY_PRESETS.get(self._calib_quality_preset)
        return preset["label"] if preset else self._calib_quality_preset

    @Property(int, notify=calibSettingsChanged)
    def maxCalibViews(self):
        return self._max_views

    @maxCalibViews.setter
    def maxCalibViews(self, v: int):
        v = max(10, min(300, int(v)))
        if self._max_views != v:
            self._max_views = v
            self._mark_custom_preset()
            self._save_calib_scan_settings()
            self.calibSettingsChanged.emit()

    @Property(int, notify=calibSettingsChanged)
    def maxStereoPairs(self):
        return self._max_pairs

    @maxStereoPairs.setter
    def maxStereoPairs(self, v: int):
        v = max(10, min(500, int(v)))
        if self._max_pairs != v:
            self._max_pairs = v
            self._mark_custom_preset()
            self._save_calib_scan_settings()
            self.calibSettingsChanged.emit()

    @Property(float, notify=calibSettingsChanged)
    def calibCameraScale(self):
        return self._calib_camera_scale

    @Property(int, notify=calibSettingsChanged)
    def charucoMinCorners(self):
        return self._min_corners

    @charucoMinCorners.setter
    def charucoMinCorners(self, v: int):
        v = max(4, min(30, int(v)))
        if self._min_corners != v:
            self._min_corners = v
            self._mark_custom_preset()
            self._save_calib_scan_settings()
            self.calibSettingsChanged.emit()

    @Property(float, notify=calibSettingsChanged)
    def stereoNominalBaselineMm(self):
        return self._baseline_mm

    @stereoNominalBaselineMm.setter
    def stereoNominalBaselineMm(self, v: float):
        v = max(300.0, min(1500.0, float(v)))
        if self._baseline_mm != v:
            # Valeur du montage, pas un réglage du calcul : le préréglage
            # choisi reste le même (E5).
            self._baseline_mm = v
            self._save_calib_scan_settings()
            self.calibSettingsChanged.emit()

    @Property(int, notify=calibSettingsChanged)
    def calibScanStride(self):
        return self._calib_stride

    @calibScanStride.setter
    def calibScanStride(self, v: int):
        v = max(3, min(15, int(v)))
        if self._calib_stride != v:
            self._calib_stride = v
            self._mark_custom_preset()
            self._save_calib_scan_settings()
            self.calibSettingsChanged.emit()

    @Property(int, notify=calibSettingsChanged)
    def calibDenseWindow(self):
        return self._calib_dense

    @calibDenseWindow.setter
    def calibDenseWindow(self, v: int):
        v = max(10, min(60, int(v)))
        if self._calib_dense != v:
            self._calib_dense = v
            self._mark_custom_preset()
            self._save_calib_scan_settings()
            self.calibSettingsChanged.emit()

    @Property(int, notify=calibSettingsChanged)
    def calibDenseStride(self):
        return self._calib_dense_stride

    @calibDenseStride.setter
    def calibDenseStride(self, v: int):
        v = max(1, min(10, int(v)))
        if self._calib_dense_stride != v:
            self._calib_dense_stride = v
            self._mark_custom_preset()
            self._save_calib_scan_settings()
            self.calibSettingsChanged.emit()

    @Property(list, constant=True)
    def arucoDictNames(self):
        return [
            "DICT_4X4_50",
            "DICT_4X4_100",
            "DICT_5X5_50",
            "DICT_5X5_100",
            "DICT_6X6_50",
            "DICT_6X6_100",
            "DICT_7X7_50",
            "DICT_7X7_100",
        ]

    @Property(str, notify=charucoSettingsChanged)
    def charucoSummary(self):
        # Mire du projet : son libelle terrain (7 × 5 pour l'A3), pas le sens
        # du fichier, sinon le resume contredit la liste du dialogue.
        preset = CHARUCO_PRESETS.get(self.charucoPresetId)
        if preset is not None:
            return f"{preset['label']} · {self._dict_name}"
        return (
            f"{self._sq_x}×{self._sq_y} · case {decimal(self._square_mm, 1)} mm · "
            f"marqueur {decimal(self._marker_mm, 1)} mm · {self._dict_name}"
        )

    @Property(str, notify=calibSettingsChanged)
    def calibSettingsSummary(self):
        res = (
            "pleine"
            if self._calib_camera_scale >= 0.999
            else f"×{self._calib_camera_scale:.2f}"
        )
        return (
            f"{self.calibQualityPresetLabel} · "
            f"{self._max_views} vues · {self._max_pairs} paires · "
            f"rés. OpenCV {res} · saut {self._calib_stride} · "
            f"rafale {self._calib_dense} · pas rafale 1/{self._calib_dense_stride}"
        )

    @Property(str, notify=charucoSettingsChanged)
    def charucoPresetId(self):
        """Mire du projet qui correspond aux reglages, ou "" (personnalisee)."""
        for pid, p in CHARUCO_PRESETS.items():
            if ((self._sq_x, self._sq_y) == p["sq"]
                    and abs(self._square_mm - p["square_mm"]) < 0.01
                    and abs(self._marker_mm - p["marker_mm"]) < 0.01
                    and self._dict_name == p["dict"]):
                return pid
        return ""

    @Property(list, constant=True)
    def charucoPresets(self):
        return [{"id": pid, "label": p["label"]} for pid, p in CHARUCO_PRESETS.items()]

    @Property(bool, notify=charucoSettingsChanged)
    def charucoUsingDefaults(self):
        return self.charucoPresetId == "a3"

    @Slot(str)
    def applyCharucoPreset(self, preset_id: str):
        p = CHARUCO_PRESETS.get(preset_id)
        if p is None:
            return
        self._sq_x, self._sq_y = p["sq"]
        self._square_mm, self._marker_mm = p["square_mm"], p["marker_mm"]
        self._dict_name = p["dict"]
        self.charucoSettingsChanged.emit()

    @Slot()
    def resetCharucoToDefaults(self):
        self.applyCharucoPreset("a3")

    @Slot()
    def resetCalibScanToDefaults(self):
        self.applyCalibQualityPreset(CALIB_PRESET_DEFAULT)

    @Slot(str)
    def applyCalibQualityPreset(self, preset_id: str):
        preset_id = CALIB_PRESET_ALIASES.get(preset_id, preset_id)
        preset = CALIB_QUALITY_PRESETS.get(preset_id)
        if preset is None:
            return
        self._calib_quality_preset = preset_id
        self._apply_preset_values(preset)
        self._save_calib_scan_settings()
        self.calibSettingsChanged.emit()

    @Slot(str)
    def applyScanDensityPreset(self, preset_id: str):
        """Préréglage rapide : sparse | balanced | detailed."""
        preset = SCAN_DENSITY_PRESETS.get(preset_id)
        if preset is None:
            return
        self.calibScanStride = preset["scan_stride"]
        self.calibDenseWindow = preset["dense_window"]
        self.calibDenseStride = preset.get("dense_stride", 1)

    @Slot(int)
    def adjustScanDensity(self, direction: int):
        """direction < 0 = moins de détections ; > 0 = plus de détections."""
        step = 1 if direction > 0 else -1 if direction < 0 else 0
        if step == 0:
            return
        if step < 0:
            self.calibScanStride = min(15, self._calib_stride + 1)
            self.calibDenseWindow = max(10, self._calib_dense - 3)
            self.calibDenseStride = min(10, self._calib_dense_stride + 1)
        else:
            self.calibScanStride = max(3, self._calib_stride - 1)
            self.calibDenseWindow = min(60, self._calib_dense + 3)
            self.calibDenseStride = max(1, self._calib_dense_stride - 1)

    @Property(str, notify=calibSettingsChanged)
    def scanDensitySummary(self):
        rafale = (
            "chaque image"
            if self._calib_dense_stride <= 1
            else f"1 image / {self._calib_dense_stride}"
        )
        return (
            f"Saut sans mire : {self._calib_stride} image(s) · "
            f"Rafale : {self._calib_dense} pas ({rafale})"
        )

    @Slot(int, result=str)
    def calibrationDurationHint(self, scan_span: int) -> str:
        """« Rapide · environ 3 min » pour la plage d'images à lire, ou rien."""
        span = max(0, int(scan_span))
        if span <= 0:
            return ""
        pairs_read = span / max(1, self._calib_dense_stride)
        views_solved = self._max_views * 2 + self._max_pairs
        seconds = (pairs_read * CALIB_SECONDS_PER_PAIR_READ
                   + views_solved * CALIB_SECONDS_PER_VIEW_SOLVED)
        if seconds < 45:
            duration = "moins d'une minute"
        else:
            duration = f"environ {max(1, int(round(seconds / 60)))} min"
        return f"{self.calibQualityPresetLabel} · {duration}"
