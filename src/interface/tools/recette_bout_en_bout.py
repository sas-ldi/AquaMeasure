#!/usr/bin/env python3
"""Essai de bout en bout d'AquaMeasure dans la vraie fenêtre (finition globale, 29/11/2026).

Le chemin de ``design/retours-terrain-2026-10/19-finition-globale.md`` : nouvelle
session, mire, synchronisation, calibration, vidéos du site (16:9 puis 4:3),
synchronisation des prises ; trois poissons mesurés (dont un choisi sur la vue
droite), espèce cherchée puis corrigée, espèce inconnue refusée, Ctrl+Z,
flèches, Ctrl+Entrée, « Enregistrer sans espèce » ; une bouchée, un broutage,
un suivi ; le bilan et son lien vers la vidéo ; les trois exports, ouverts et
lus ; changement de prise, fermeture, relance.

Ajouts de la recette finale du 29/11/2026 : une longueur douteuse fait
retenir Ctrl+Entrée, on clique « Garder cette longueur quand même » ; Échap
ferme la loupe ; les numéros du registre restent ; le bilan marque, compte à
part et sort des statistiques la longueur douteuse ; le message de
résolution est celui de la prise ouverte et ne couvre jamais la page ; en
fin de relance, encadrer un poisson pendant qu'un autre n'est pas
enregistré ne perd rien (étape 7). Puis (étape 10, lot S du 11/12) la croix
de retrait d'une prise : une prise mesurée ne se retire pas, le refus le dit
à l'écran, sans confirmation ni perte. Captures à 1366 et 1920 ; à 2560 pour
la fenêtre Importer, Sessions, Mesure et le bilan.

Depuis le 30/11/2026, tout entre par le bouton « Importer » : « Depuis le
PC » (la paire 16:9 en prise, la paire 4:3 en mire), calibration sur la
fenêtre In/Out de la mire, puis « Mesurer aussi sur ces vidéos » : la paire
4:3 devient la prise 2, même synchro ; « Rouvrir une paire existante ».

Fenêtre couverte par d'autres (jamais mise au premier plan) : la boucle de
rendu par défaut ne fait plus avancer les animations (une fenêtre
surgissante reste transparente) et les mises en page ne sont plus posées
(un clic tombe sur le contrôle voisin). Lancer alors avec
``QSG_RENDER_LOOP=basic`` : chaque geste est précédé d'une image de la
fenêtre, qui pose la scène.

Démarrage comme ``main.py`` (même ``Main.qml``, mêmes contrôleurs), fenêtre à
l'écran, jamais mise au premier plan : le poste garde sa souris et son
clavier. Les gestes sont de vrais événements Qt (clic, glisser, touches)
envoyés à la fenêtre, sur les contrôles trouvés par ``objectName`` ; chaque
appel direct d'un slot est écrit dans le journal (« slot : … »).

Outils repris de ``recette_retours_terrain.py`` : ``Probe``,
``_refuse_real_data``, les vidéos d'essai et le moteur ``run_steps``.

Données toujours isolées (``--data-root`` neuf, dont le nom porte un accent :
les exports y sont écrits). Le téléchargement réseau des étiquettes Fishial
est coupé : l'essai joue un poste hors ligne.

    python src/interface/tools/recette_bout_en_bout.py \\
        --data-root "%TEMP%/am-bout-en-bout/Hélène-1" --out "%TEMP%/am-bout-en-bout/captures"
    python src/interface/tools/recette_bout_en_bout.py --phase relance \\
        --data-root "%TEMP%/am-bout-en-bout/Hélène-1" --out "%TEMP%/am-bout-en-bout/captures"

Recette finale du 30/11/2026, deux gestes jamais joués en vraie fenêtre,
après la relance et dans cet ordre :

    --phase redemarrer          sauvegarde, « Restaurer… », « Redémarrer
                                maintenant » : l'application relance ce
                                script (mêmes arguments) ; la nouvelle
                                instance prend le verrou des données
                                (`main._acquire_instance`), remet la
                                sauvegarde en place et rouvre la session ;
                                l'ancienne attend son verdict (phase
                                « redemarrer-relancee », journal
                                ``redemarrer-relancee.log``).
    --phase deplacer            « Modifier… » la racine des données vers
                                ``<data-root>-déplacé``, « Copier puis
                                basculer », puis « Redémarrer maintenant »
                                du bandeau : l'application relance ce script,
                                la nouvelle instance (phase
                                « apres-deplacement », journal
                                ``apres-deplacement.log``) lit sessions,
                                mesures et registre dans le nouveau dossier.
                                Toute la page Paramètres est capturée, écran
                                par écran, aux trois largeurs (09p-…).
    --phase apres-deplacement   relance à la main (même --data-root), si
                                besoin : les mêmes contrôles.

Ces deux dernières phases isolent les données par la seule configuration
du dossier temporaire (sans ``FISH_VISION_DB`` ni ``FISH_VISION_SETTINGS``,
qui fixeraient la base à l'ancien dossier) et refusent de démarrer si la
base ou les réglages sortent du dossier temporaire.

Chaque phase démarre comme ``main.py`` : verrou d'instance, restauration
programmée, contrôle bloquant, message de démarrage, sauvegarde et repère
de fermeture.

Sorties : ``<out>/resultats.json`` (contrôles, gels de plus de 200 ms,
messages montrés, captures) et les captures PNG.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

def _tools_dir() -> Path:
    """Dossier `src/interface/tools` de l'application à éprouver.

    Le script lancé depuis le dépôt (ou un worktree) prend le sien ; une
    copie posée ailleurs (variante dans un dossier de travail) prend
    `AQUAMEASURE_TOOLS`, sinon celui du dossier courant. Il le dit."""
    own = Path(__file__).resolve().parent
    candidates = [own]
    if os.environ.get("AQUAMEASURE_TOOLS"):
        candidates.insert(0, Path(os.environ["AQUAMEASURE_TOOLS"]))
    candidates.append(Path.cwd() / "src" / "interface" / "tools")
    for candidate in candidates:
        if (candidate / "recette_retours_terrain.py").is_file() and (candidate.parent / "main.py").is_file():
            return candidate.resolve()
    raise SystemExit("Dossier src/interface/tools introuvable : lancez depuis la racine du dépôt "
                     "ou posez AQUAMEASURE_TOOLS.")


HERE = _tools_dir()
APP_DIR = HERE.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tools import recette_retours_terrain as rt  # noqa: E402
from tools.recette_retours_terrain import (  # noqa: E402
    SITE_GD,
    SITE_RUNCAM,
    SIZES,
    Probe,
    _refuse_real_data,
)

am = rt.am  # main.py de src/interface

SESSION = ("Sortie d'Hélène - récif", "Récif Nord", "2026-11-29")
# Formats tels que l'application les écrit (espaces insécables, septième
# juge à froid) : prise 16:9 et mire 4:3 des vidéos d'essai.
FORMAT_16_9 = (1920, 1080)
FORMAT_4_3 = (1920, 1440)


def _size(size) -> str:
    """« 1920 × 1080 » écrit par l'application (`calib_resolution.format_size`)."""
    from src.util.calib_resolution import format_size

    return format_size(size)


# Calibration juste (lot du 30/11/2026). Les archives AquaMeasure_calib*.zip
# des dossiers du 9 juillet portent toutes la même calibration (erreur
# 0,564 px, centres optiques d'une image d'environ 1920 × 1080 à gauche et
# 2280 × 784 à droite) : aucune ne vaut pour la prise 4:3 mesurée, d'où les
# 92 926 mm du 29/11. La mire est donc calculée dans l'application, sur la
# petite mire A3 filmée au début de la prise elle-même (60 cm, 4°,
# 1920 × 1440, 60 img/s). Depuis le bouton « Importer » (30/11), la même
# paire est la mire de la session ET une prise (« Mesurer aussi sur ces
# vidéos ») : une seule session, une seule synchro.
MIRE_CALC = SITE_RUNCAM
MIRE_CALC_SIZE = (1920, 1440)
# Fenêtre de la mire (images de la vidéo gauche) : la petite mire passe
# devant les deux caméras de 7200 à 13300 (contrôlé par détection ChArUco).
MIRE_CALC_WINDOW = (7200, 13300)
# Synchro : la raie (Rhina) est au même endroit à l'image 16000 des deux
# vidéos ; repli manuel si le flash n'est pas trouvé.
MIRE_CALC_OFFSET = 0
MIRE_CALC_SYNC = (16000, 16000)
SYNC_TOLERANCE_FRAMES = 6
CALIB_TIMEOUT_S = 40 * 60
# Une calibration utilisable pour mesurer : erreur sous 2 px (échelle de la
# page Calibration, « moyenne » au-delà de 1 px).
CALIB_MAX_RMSE_PX = 2.0
# Préchauffage de Fishial sur processeur (chargement du modèle).
FISHIAL_WARMUP_S = 180
# Suivi du poisson 2 (24-suivi-rapide.md) : une vraie piste, au moins
# SUIVI_MIN_IMAGES images avec un cadre, en moins de SUIVI_MAX_S secondes.
# Passage long jusqu'à 5:00 (600 images : le chirurgien croise des voisins,
# décrochage dit ou piste au bout), passage court jusqu'à 4:52 après une
# perte. Planche de contrôle : une vignette toutes les SUIVI_PLANCHE_PAS
# images, SUIVI_PLANCHE_COTE pixels autour du cadre, à regarder.
SUIVI_MAX_S = 60
SUIVI_MIN_IMAGES = 30
SUIVI_FIN_LONG = "5:00"
SUIVI_FIN_COURT = "4:52"
SUIVI_PLANCHE_PAS = 30
SUIVI_PLANCHE_COTE = 120
ANNOTATOR = "Hélène Rakoto"
# Prises dans l'ordre d'ajout : 16:9 (gauche/droite) puis 4:3 (Runcam).
TAKES = (SITE_GD, SITE_RUNCAM)
# Partie utile des prises (secondes) : ce que l'opérateur garde entre In et Out.
TAKE_TRIM_S = (60, 600)
GEL_MS = 200
# Les gestes se jouent à 1920 × 1080 (à 1366 les vues s'empilent et la vue
# droite d'une prise 4:3 sort en partie de l'écran) ; chaque état visible est
# capturé à 1366 et 1920 ; la fenêtre Importer, Sessions, Mesure et le bilan
# aussi à 2560 (WIDE_TAGS).
WORK_SIZE = SIZES[1]
WIDE_WIDTH = SIZES[2][0]
WIDE_TAGS = ("01g", "01i", "01j", "03b", "04a", "06b", "06c", "09", "10")

# Poissons à mesurer, repérés sur les images affichées par Mesure (coordonnées
# de l'image affichée, ``Measure.frameWidth`` × ``frameHeight``) lors d'une
# passe ``--arret-apres reperage``. « choix » : la vue où l'on trace le cadre.
FISH_PLAN = (
    {
        # Prise 4:3, calibrée à sa résolution : longueur plausible, NON
        # douteuse. Points lus à l'image 17400 sur les deux vues (repérage
        # du 30/11) : museau et bout de la queue, même ligne à 1 px près.
        "nom": "poisson 1", "prise": 1, "temps": "4:50", "choix": "gauche",
        "cadre": (690, 740, 825, 805),
        "gauche": ((811, 770), (704, 784)),
        "droite": ((317, 770), (208, 785)),
        "espece": "chromis",
        "douteux": False,
    },
    {
        # Le chirurgien jaune (Zebrasoma) : « zeb » n'est pas choisi dans la
        # liste, l'espèce reste à identifier. Longueur plausible, non douteuse.
        # Choisi sur la vue DROITE (recette finale, 30/11) : prise calibrée à
        # son format, le poisson doit être retrouvé sur la vue gauche. Cadre
        # en coordonnées de la vue droite, autour des points A et B droits.
        # Points gauches corrigés le 30/11 : ceux du repérage (1106 et 1017)
        # tombaient ~45 px à gauche du poisson affiché (cadre gauche retrouvé
        # par l'application en 1050-1161, poisson entier dedans, capture
        # finale1/02-2a-fiche-ouverte) ; B cliquait le crayon du cadre et
        # l'ancienne longueur de 204,9 mm venait de ces points décalés.
        # Écart entre les vues : 342 px, celui du cadre retrouvé.
        "nom": "poisson 2", "prise": 1, "temps": "4:50", "choix": "droite",
        "cadre": (705, 955, 815, 1035),
        "gauche": ((1149, 1000), (1057, 992)),
        "droite": ((807, 1000), (714, 992)),
        "espece": "zeb",
        "douteux": False,
    },
    {
        # Cas douteux VOLONTAIRE : prise 16:9 (1920 × 1080) mesurée avec la
        # calibration 4:3 (1920 × 1440). La garde doit retenir Ctrl+Entrée ;
        # la longueur est gardée quand même, puis sortie des statistiques.
        # Choisi d'abord sur la vue droite, où il se voit le mieux : sur cette
        # prise, la calibration n'est pas à son format (les vues ne se
        # correspondent pas) et aucun poisson n'y est encore mesuré. Le cadre
        # gauche ne peut être ni retrouvé ni estimé ; l'application le dit et
        # ne pose aucun cadre au hasard (`addManualBoxFromRight`, règle K8).
        # Ce refus est le comportement attendu, puis le cadre est tracé à
        # gauche comme le message le demande.
        "nom": "poisson 3", "prise": 0, "temps": "7:35", "choix": "droite",
        "cadre": (700, 575, 830, 640),
        "gauche": ((300, 690), (425, 688)),
        "droite": ((715, 610), (815, 612)),
        "espece": "acanthurus",
        "douteux": True,
        "refus_droite": "tracez son cadre sur la vue de gauche",
    },
)


# Repérage (``--arret-apres reperage``) : prise et temps des images à lire.
REPERAGE = ((0, "7:35"), (1, "4:27"), (1, "4:50"))
# Poids de détecteurs (YOLO, RF-DETR, ONNX) : ce qui fait un dossier de modèles.
WEIGHT_SUFFIXES = (".pt", ".pth", ".onnx")
# Repères entre les deux instances de « Redémarrer », et entre « deplacer »
# et sa relance (dans le dossier des données de la recette).
RESTART_MARKER = "recette-redemarrage.json"
MOVE_MARKER = "recette-deplacement.json"
# Attente, par l'instance qui se ferme, de la fin de celle qui se rouvre.
RESTART_WAIT_S = 300


def _models_dir() -> Path | None:
    """Dossier des poids : celui du dépôt, sinon celui de la copie
    principale au-dessus d'un worktree (les poids sont hors du dépôt)."""
    for parent in (APP_DIR.parent, *APP_DIR.parent.parents):
        candidate = parent / "src" / "annotations" / "models"
        if candidate.is_dir() and any(
                p.suffix.lower() in WEIGHT_SUFFIXES or p.name.startswith("fishial_classification")
                for p in candidate.iterdir()):
            return candidate
    return None


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-root", type=Path, required=True,
                        help="dossier isolé, neuf pour le parcours, nom avec accent")
    parser.add_argument("--out", type=Path, required=True, help="captures et resultats.json")
    parser.add_argument("--phase", choices=("parcours", "relance", "redemarrer", "deplacer", "apres-deplacement"),
                        default="parcours")
    parser.add_argument("--arret-apres", choices=("reperage", "mesure", "chiffres"), default=None,
                        help="reperage : s'arrête après les images des vues en Mesure")
    parser.add_argument("--keep-open", action="store_true")
    return parser.parse_args()


# ── Journal ─────────────────────────────────────────────────────────────────


class Journal:
    """``resultats.json`` : contrôles, gels, messages, captures, par phase."""

    def __init__(self, out: Path, phase: str):
        self.out = out
        self.phase = phase
        self.path = out / "resultats.json"
        self.data = {}
        if self.path.is_file():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                self.data = {}
        self.data.setdefault("phases", {})
        self.cur = {"debut": time.strftime("%Y-%m-%d %H:%M:%S"), "controles": [],
                    "gels": [], "gestes": [], "messages": [], "captures": [], "appels_de_slot": []}
        self.data["phases"][phase] = self.cur
        self.step = 0

    def check(self, step: int, label: str, ok, value=None) -> bool:
        verdict = "OK" if ok is True else ("KO" if ok is False else "INFO")
        self.cur["controles"].append({"etape": step, "verdict": verdict, "controle": label,
                                      "valeur": value})
        print(f"  [{verdict}] {step}. {label} : {value}", flush=True)
        self.save()
        return bool(ok)

    def save(self) -> None:
        """Écrit SA phase seulement : « Redémarrer » fait écrire deux processus
        (l'instance qui se ferme, celle qui se rouvre) dans le même fichier ;
        relire avant d'écrire garde la phase de l'autre."""
        self.cur["fin"] = time.strftime("%Y-%m-%d %H:%M:%S")
        disk = _read_json(self.path)
        for name, phase in (disk.get("phases") or {}).items():
            if name != self.phase:
                self.data["phases"][name] = phase
        _write_json(self.path, self.data)


def _read_json(path: Path) -> dict:
    """Lecture tolérante : l'autre instance peut être en train de remplacer
    le fichier (Windows refuse alors l'accès un instant)."""
    for _ in range(50):
        try:
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError):
            time.sleep(0.05)
    return {}


def _write_json(path: Path, data: dict) -> None:
    """Écriture atomique, fichier temporaire propre à ce processus, réessayée
    tant que l'autre instance tient le fichier (deux processus écrivent
    ``resultats.json`` et le repère de « Redémarrer »)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    for attempt in range(50):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.05)


class GelWatch:
    """Le fil de l'interface bat toutes les 20 ms ; un trou de plus de 200 ms est un gel."""

    def __init__(self, log: Journal):
        from PySide6.QtCore import QTimer

        self.log = log
        self.label = "démarrage"
        self.paused = False
        self.last = time.perf_counter()
        self.timer = QTimer()
        self.timer.setInterval(20)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self) -> None:
        now = time.perf_counter()
        gap = (now - self.last) * 1000
        if gap > GEL_MS and not self.paused:
            self.log.cur["gels"].append({"etape": self.log.step, "geste": self.label,
                                         "ms": round(gap)})
            print(f"    GEL {round(gap)} ms pendant « {self.label} »", flush=True)
        self.last = now

    def reset(self) -> None:
        self.last = time.perf_counter()


def run_steps(app, steps, log: Journal, keep_open: bool, settle=None) -> None:
    """Le moteur de ``recette_retours_terrain.run_steps``, avec des attentes
    nommées : ``yield (condition, délai_ms, "ce qu'on attend")``. Une attente
    dépassée dit son étape et ce qu'elle attendait (« attente dépassée dans
    chiffres » ne disait ni l'un ni l'autre).

    ``settle`` : appelé avant de rendre la main à une étape après une
    attente. Fenêtre couverte (jamais au premier plan), Qt ne pose pas les
    mises en page entre deux gestes : une ligne qui vient d'apparaître a
    encore une largeur nulle et la recette ne la « voit » pas, alors que
    l'utilisateur, fenêtre devant lui, la voit (juge3d, « Rouvrir une paire
    existante » depuis Mesure : ``lignes: []``, capture pleine). Une image de
    la fenêtre pose la scène, comme l'écran de l'utilisateur."""
    from PySide6.QtCore import QTimer

    queue = list(steps)
    state = {"gen": None, "name": ""}

    def resume():
        if settle is not None:
            settle()
        advance()

    def finish():
        log.save()
        print(f"Recette terminée : {log.path}", flush=True)
        if not keep_open:
            QTimer.singleShot(500, app.quit)

    def advance():
        while True:
            if state["gen"] is None:
                if not queue:
                    finish()
                    return
                fn = queue.pop(0)
                state["name"] = fn.__name__
                print(f"== {fn.__name__}", flush=True)
                state["gen"] = fn()
            try:
                cmd = next(state["gen"])
            except StopIteration:
                state["gen"] = None
                continue
            except Exception as exc:  # une étape cassée n'arrête pas la recette
                import traceback

                traceback.print_exc()
                log.check(log.step, f"exception dans {state['name']}", False, repr(exc))
                state["gen"] = None
                continue
            if isinstance(cmd, int):
                QTimer.singleShot(cmd, resume)
                return
            if isinstance(cmd, tuple):
                cond, timeout = cmd[0], cmd[1]
                what = cmd[2] if len(cmd) > 2 else "condition sans nom"
                deadline = time.perf_counter() + timeout / 1000

                def poll(cond=cond, deadline=deadline, timeout=timeout, what=what):
                    try:
                        done = bool(cond())
                    except Exception:
                        done = False
                    if done or time.perf_counter() > deadline:
                        if not done:
                            log.check(log.step, f"attente dépassée dans {state['name']} : {what}", False,
                                      f"{timeout} ms")
                        resume()
                    else:
                        QTimer.singleShot(100, poll)

                QTimer.singleShot(100, poll)
                return
            QTimer.singleShot(0, advance)
            return

    QTimer.singleShot(2500, advance)


# ── Démarrage, comme main.py ───────────────────────────────────────────────


def _offline() -> None:
    """Poste hors ligne : aucun téléchargement pendant l'essai."""
    import urllib.request

    def refuse(*_a, **_k):
        raise OSError("réseau coupé par la recette (poste hors ligne)")

    urllib.request.urlretrieve = refuse
    urllib.request.urlopen = refuse


def _configure_isolated(data_root: Path) -> None:
    """Base, réglages et configuration dans ``data_root``.

    Comme ``recette_retours_terrain._configure_isolated_data``, sauf que la
    configuration d'un dossier déjà joué est GARDÉE : celle-ci la réécrivait
    à chaque lancement (``{"data_root": …}`` seul), effaçant la restauration
    programmée (« Redémarrer » rouvrait sans remettre la sauvegarde en place)
    et la version notée (chaque relance faisait une copie « avant mise à
    jour »). Un poste garde sa configuration d'un lancement à l'autre."""
    root = data_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    config = root / "storage.json"
    if not config.is_file():
        config.write_text(json.dumps({"data_root": str(root)}, indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8")
    elif json.loads(config.read_text(encoding="utf-8")).get("data_root") != str(root):
        raise SystemExit(f"La configuration de {root} désigne un autre dossier de données")
    os.environ["AQUAMEASURE_STORAGE_CONFIG"] = str(config)
    os.environ["FISH_VISION_DB"] = str(root / "fish_annotations.db")
    os.environ["FISH_VISION_SETTINGS"] = str(root / "app_settings.json")


def _configure_by_config_only(data_root: Path) -> None:
    """Données isolées par le seul fichier de configuration (« Déplacer les
    données ») : ``FISH_VISION_DB`` et ``FISH_VISION_SETTINGS`` fixeraient la
    base et les réglages à l'ancien dossier, et le déplacement ne serait pas
    éprouvé. La configuration est celle du dossier temporaire du parcours ;
    la base et les réglages en découlent, comme sur un poste. Refus si l'un
    d'eux sort du dossier temporaire."""
    config = data_root / "storage.json"
    if not config.is_file():
        raise SystemExit(f"Configuration isolée introuvable : {config}")
    os.environ["AQUAMEASURE_STORAGE_CONFIG"] = str(config)
    os.environ.pop("FISH_VISION_DB", None)
    os.environ.pop("FISH_VISION_SETTINGS", None)
    am._setup_paths()
    from src.annodb import app_settings, storage_config

    storage_config.invalidate_cache()
    temp = Path(tempfile.gettempdir()).resolve()
    for label, path in (("racine", storage_config.data_root()),
                        ("base", storage_config.annotations_db_path()),
                        ("réglages", app_settings.current_settings_path())):
        if temp not in Path(path).resolve().parents:
            raise SystemExit(f"Données hors du dossier temporaire ({label}) : {path}")


def start_app(data_root: Path):
    """Ancienne interface, gardée pour ``captures_importer.py`` :
    ``(app, ctrl, win, engine, warnings, qml_work)``. Démarre comme
    ``launch_app`` (verrou d'instance compris)."""
    run = launch_app(data_root)
    if "app" not in run:
        raise SystemExit(f"Démarrage refusé : {run.get('boîtes') or run.get('blocage')}")
    return run["app"], run["ctrl"], run["win"], run["engine"], run["warnings"], run["qml_work"]


def launch_app(data_root: Path, isolation: str = "env"):
    """Démarrage de ``main.py`` : verrou d'instance, restauration programmée,
    contrôle bloquant, contrôleurs, QML, message de démarrage, puis, à la
    fermeture, repère « fermeture en cours » et sauvegarde de fermeture."""
    if isolation == "config":
        _configure_by_config_only(data_root)
    else:
        _configure_isolated(data_root)
    os.environ.pop("QT_QPA_PLATFORM", None)
    qml_work = Path(tempfile.mkdtemp(prefix="am-bout-en-bout-qml-"))
    app_dir = am._setup_paths()
    qml_root = rt._prepare_isolated_qml(qml_work)

    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication, QMessageBox

    QApplication.setOrganizationName("IRD")
    QApplication.setOrganizationDomain("ird.fr")
    QApplication.setApplicationName("AquaMeasure")
    app = QApplication(sys.argv[:1])
    QQuickStyle.setStyle("Basic")

    # Une boîte modale bloquerait la recette : ce qu'elle dirait est noté.
    boxes: list[str] = []

    def box(_parent, title, text, *_a, **_k):
        boxes.append(f"{title} : {text}")
        return QMessageBox.StandardButton.Ok

    QMessageBox.information = staticmethod(box)
    QMessageBox.critical = staticmethod(box)
    QMessageBox.warning = staticmethod(box)
    # Verrou d'instance de main.py (`_acquire_instance`), chronométré : après
    # « Redémarrer », l'ancienne instance peut tenir encore le verrou.
    t0 = time.time()
    instance = am._acquire_instance(qml_root)
    start = {"verrou": instance is not None, "attente du verrou (s)": round(time.time() - t0, 2),
             "verrou pris à": time.time(), "boîtes": boxes}
    if instance is None:
        return start
    am._prepare_data()
    blocking = am._startup_blocking_message()
    if blocking:
        start["blocage"] = blocking
        instance.unlock()
        return start

    from src.controllers.app_controller import AppController
    from src.imaging.frame_image_provider import FrameImageProvider

    ctrl = AppController()
    app.aboutToQuit.connect(ctrl.storage().backupOnClose)
    images = FrameImageProvider()
    ctrl.sync().set_image_provider(images)
    ctrl.calibration().set_image_provider(images)
    ctrl.measure().set_image_provider(images)
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(qml_root))
    engine.addImageProvider("frames", images)
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    ctx = engine.rootContext()
    for name, obj in (("App", ctrl), ("Device", ctrl.device()), ("Sync", ctrl.sync()),
                      ("Calib", ctrl.calibration()), ("Measure", ctrl.measure()),
                      ("Settings", ctrl.settings()), ("Fish", ctrl.fish()),
                      ("Detectors", ctrl.detectors()), ("Data", ctrl.data()),
                      ("DbExplorer", ctrl.dbExplorer()), ("Sessions", ctrl.sessions()),
                      ("Annotator", ctrl.annotator()), ("ProTools", ctrl.proTools()),
                      ("Tracks", ctrl.tracks()), ("Pecks", ctrl.pecks()),
                      ("Storage", ctrl.storage())):
        ctx.setContextProperty(name, obj)
    logo = app_dir / "resources" / "logo_ird.png"
    ctx.setContextProperty("AppLogoUrl", QUrl.fromLocalFile(str(logo.resolve())))
    am._load_bundled_fonts(app_dir / "resources" / "fonts")
    ctx.setContextProperty("AppSansFont", am._pick_font_family(
        ["IBM Plex Sans", "Segoe UI", "Arial"], "Segoe UI"))
    ctx.setContextProperty("AppMonoFont", am._pick_font_family(
        ["IBM Plex Mono", "Consolas", "Courier New"], "Consolas"))
    engine.load(QUrl.fromLocalFile(str((qml_root / "Main.qml").resolve())))
    if not engine.rootObjects():
        raise SystemExit("Échec du chargement QML")
    win = engine.rootObjects()[0]
    win.setProperty("visibility", 2)
    win.setWidth(WORK_SIZE[0])
    win.setHeight(WORK_SIZE[1])
    win.setX(20)
    win.setY(20)
    am._show_startup_notice(ctrl)
    app.aboutToQuit.connect(instance.mark_closing)
    start.update(app=app, ctrl=ctrl, win=win, engine=engine, warnings=warnings,
                 qml_work=qml_work, instance=instance)
    return start


# ── Le chemin ───────────────────────────────────────────────────────────────


def build_steps(app, ctrl, win, probe: Probe, log: Journal, watch: GelWatch, args,
                data_root: Path, run_info: dict | None = None):
    run_info = run_info or {}
    from PySide6.QtCore import QMetaObject, QPoint, QPointF, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog

    S, sync, calib, measure = ctrl.sessions(), ctrl.sync(), ctrl.calibration(), ctrl.measure()
    data, pro, fish = ctrl.data(), ctrl.proTools(), ctrl.fish()
    memo: dict = {"fish": []}
    out = probe.out
    state_file = data_root / "recette-bout-en-bout-etat.json"

    # Messages montrés en bas de l'écran, avec l'heure.
    def on_notice(kind, text, details):
        log.cur["messages"].append({"t": round(time.perf_counter(), 2), "etape": log.step,
                                    "genre": kind, "texte": text})
    ctrl.notified.connect(on_notice)
    saved_ids: list[str] = []
    data.fishSaved.connect(lambda ann, _msg: saved_ids.append(str(ann)))

    picks: list[str] = []
    original_open = QFileDialog.getOpenFileName

    def fake_open(*_a, **_k):
        return (picks.pop(0), "") if picks else original_open(*_a, **_k)

    QFileDialog.getOpenFileName = staticmethod(fake_open)

    # ── petits outils ───────────────────────────────────────────────────
    def slot(label: str, fn, *a):
        """Appel direct d'un slot (pas de vrai contrôle trouvé) : noté au journal."""
        log.cur["appels_de_slot"].append({"etape": log.step, "slot": label})
        return act(f"slot : {label}", fn, *a)

    def act(label: str, fn, *a):
        watch.label = label
        t0 = time.perf_counter()
        result = fn(*a)
        ms = round((time.perf_counter() - t0) * 1000)
        log.cur["gestes"].append({"etape": log.step, "geste": label, "ms_fil_bloque": ms})
        if ms > GEL_MS:
            print(f"    geste « {label} » : {ms} ms sur le fil de l'interface", flush=True)
        watch.reset()
        return result

    def settle():
        """Fenêtre couverte par d'autres : Qt ne la redessine pas, ses mises en
        page restent celles d'avant et un clic tombe à côté. Une image de la
        fenêtre pose la scène (mise en page, animations) avant le geste."""
        if os.environ.get("QSG_RENDER_LOOP") == "basic":
            win.grabWindow()

    def click(it, label: str, button=None):
        if it is None:
            log.check(log.step, f"contrôle introuvable : {label}", False, "absent ou caché")
            return False
        settle()
        return act(f"clic : {label}", probe.click, it, button)

    def click_at(pt: QPoint, label: str, button=None):
        return act(f"clic : {label}", probe.click, pt, button)

    def key(k, label: str, mods=None, text: str = ""):
        return act(f"touche : {label}", probe.key, k, mods, text)

    def type_text(text: str, label: str):
        return act(f"frappe : {label}", probe.type_text, text)

    def grab(name: str):
        watch.paused = True
        img, path = probe.grab(name)
        watch.paused = False
        watch.reset()
        log.cur["captures"].append({"etape": log.step, "nom": path.name,
                                    "taille": f"{img.width()}x{img.height()}"})
        return img, path

    def resize(w: int, h: int):
        watch.label = f"redimensionnement {w}x{h}"
        win.setWidth(w)
        win.setHeight(h)

    def shots(tag: str, settle: int = 1800, back=WORK_SIZE):
        """Le même état capturé à 1366 et 1920 de large ; à 2560 aussi pour
        Mesure et le bilan seulement (disque compté)."""
        for w, h in SIZES:
            if w == WIDE_WIDTH and not tag.startswith(WIDE_TAGS):
                continue
            resize(w, h)
            yield settle
            img, path = grab(f"{tag}-{w}")
            log.check(log.step, f"capture {tag} à {w}x{h}", None,
                      f"fenêtre obtenue {win.width()}x{win.height()} -> {path.name}")
        resize(*back)
        yield settle

    def page() -> int:
        return int(ctrl.currentPage)

    tabs = {0: "Accueil", 7: "Sessions", 1: "Machine", 2: "Synchronisation",
            3: "Calibration", 4: "Mesure", 5: "Données"}

    def goto(p: int) -> None:
        click(probe.by_text(tabs[p], "SectionTab"), f"onglet {tabs[p]}")
        if page() != p:
            log.check(log.step, f"onglet {tabs[p]} : le clic n'a pas suffi", False, f"page {page()}")
            ctrl.currentPage = p

    def chips() -> list[dict]:
        return [dict(c) for c in (S.contextChips or [])]

    def click_chip(label: str):
        """Barre de session : pastille visible, ou menu des pastilles repliées
        (fenêtre étroite). Générateur."""
        fold = probe.item("sessionChipFold")
        if fold is not None:
            click(fold, "pastilles repliées de la barre de session")
            yield 700
            item = next((it for it in probe.items("sessionChipFoldItem")
                         if str(it.property("text") or "").startswith(label + " · ")), None)
            if item is None:
                log.check(log.step, f"menu des pastilles : « {label} » introuvable", False,
                          [it.property("text") for it in probe.items("sessionChipFoldItem")])
                key(Qt.Key.Key_Escape, "Échap")
                return False
            click(item, f"menu des pastilles « {item.property('text')} »")
            yield 300
            return True
        return click_chip_now(label)

    def click_chip_now(label: str) -> bool:
        for chip in probe.items("sessionChip"):
            for it in chip.childItems():
                for sub in [it, *it.childItems()]:
                    if sub.metaObject().indexOfProperty("text") < 0:
                        continue
                    text = str(sub.property("text") or "")
                    if text == label or text.startswith(label + " · "):
                        return click(chip, f"barre de session « {label} »")
        log.check(log.step, f"pastille « {label} » introuvable", False,
                  [c.get("label") for c in chips()])
        return False

    def texts_under(it, limit: int = 60) -> list[str]:
        found, stack = [], [it]
        while stack and len(found) < limit:
            cur = stack.pop(0)
            if cur.isVisible() and cur.metaObject().indexOfProperty("text") >= 0:
                t = str(cur.property("text") or "").strip()
                if t and t not in found:
                    found.append(t)
            stack.extend(cur.childItems())
        return found

    def wait_videos():
        return (lambda: sync.videosReady and sync.leftFrameCount > 0
                and sync.rightFrameCount > 0, 30000, "vidéos chargées en Synchronisation")

    def sync_state() -> dict:
        return {"left": Path(sync.leftVideo).name if sync.leftVideo else "",
                "right": Path(sync.rightVideo).name if sync.rightVideo else "",
                "offset": int(sync.syncOffset),
                "trim": [sync.leftInFrame, sync.leftOutFrame, sync.rightInFrame, sync.rightOutFrame]}

    def set_trim(trim):
        slot("Sync.setLeftIn/Out, setRightIn/Out, saveTrim (fenêtre In/Out)",
             lambda: (sync.setLeftIn(trim[0]), sync.setLeftOut(trim[1]),
                      sync.setRightIn(trim[2]), sync.setRightOut(trim[3]), sync.saveTrim()))

    def detect_flash(label: str, fallback):
        btn = probe.item("syncStepButton")
        t0 = time.perf_counter()
        if btn is not None and "flash" in str(btn.property("text")):
            click(btn, f"« {btn.property('text')} » ({label})")
        else:
            slot("Sync.runDetectFromUi", sync.runDetectFromUi)
        yield 500
        yield (lambda: not sync.busy, 240000, "fin du calcul de synchronisation")
        found = int(sync.step) >= 2
        log.check(log.step, f"{label} : détection du flash", None,
                  f"{'trouvé' if found else 'non trouvé'} en {round(time.perf_counter() - t0, 1)} s, "
                  f"décalage {int(sync.syncOffset):+d}")
        if not found:
            lf, rf = fallback
            slot("Sync.seekLeft/seekRight + applyManualFromCurrent (synchro manuelle)",
                 lambda: (sync.seekLeft(lf), sync.seekRight(rf)))
            yield 800
            slot("Sync.applyManualFromCurrent", sync.applyManualFromCurrent)
            yield 500

    def fill_dialog(dialog, lefts: list[str], rights: list[str], capture: str):
        """Ce que rendraient les sélecteurs de fichiers natifs (``onAccepted``) :
        un vrai sélecteur ne se pilote pas sans prendre la souris du poste."""
        log.cur["appels_de_slot"].append({"etape": log.step,
                                          "slot": "addTakesDialog.leftPaths/rightPaths + recompute"})
        dialog.setProperty("leftPaths", lefts)
        dialog.setProperty("rightPaths", rights)
        act("slot : addTakesDialog.recompute", QMetaObject.invokeMethod, dialog, "recompute")
        yield 2500
        grab(capture)
        pairs = dialog.property("pairs")
        pairs = pairs.toVariant() if hasattr(pairs, "toVariant") else pairs
        log.check(log.step, f"fenêtre « {dialog.property('mode')} » : appariement proposé", None,
                  [(dict(p).get("leftName"), dict(p).get("rightName"), dict(p).get("warning"),
                    dict(p).get("pairingNote")) for p in (pairs or [])])

    def notices_since(t0: float) -> list[str]:
        return [m["texte"] for m in log.cur["messages"] if m["t"] >= t0]

    def notice_clear(step: int, where: str) -> None:
        """Aucun message du bas ne couvre la page : les pages s'arrêtent
        au-dessus du message affiché (règle du 29/11)."""
        card = probe.item("noticeCard")
        stack = probe.obj("pageStack")
        if card is None or stack is None:
            log.check(step, f"{where} : aucun message sur la page", None,
                      {"message": card is not None})
            return
        card_top = card.mapToScene(QPointF(0, 0)).y()
        stack_bottom = stack.mapToScene(QPointF(0, stack.height())).y()
        text = probe.item("noticeText")
        log.check(step, f"{where} : le message ne couvre pas la page", stack_bottom <= card_top + 0.5,
                  {"bas des pages": round(stack_bottom), "haut du message": round(card_top),
                   "message": text.property("text") if text else None})

    # Vues de mesure : coordonnées de l'image affichée -> point de la fenêtre.
    def view(side: str):
        return probe.item("leftStereoView" if side == "gauche" else "rightStereoView")

    def img_pt(side: str, x: float, y: float) -> QPoint:
        settle()
        v = view(side)
        s = float(v.property("_viewScale"))
        ox = float(v.property("_contentOx"))
        oy = float(v.property("_contentOy"))
        p = v.mapToScene(QPointF(ox + x * s, oy + y * s))
        return QPoint(round(p.x()), round(p.y()))

    def drag(p1: QPoint, p2: QPoint, label: str):
        def do():
            probe.focus_window()
            QTest.mousePress(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
            for i in range(1, 13):
                QTest.mouseMove(win, QPoint(round(p1.x() + (p2.x() - p1.x()) * i / 12),
                                            round(p1.y() + (p2.y() - p1.y()) * i / 12)))
            QTest.mouseRelease(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p2)
        act(f"glisser : {label}", do)

    def points() -> dict:
        def p(q):
            return [round(q.x(), 1), round(q.y(), 1)] if q.x() >= 0 else None
        return {"GA": p(measure.leftPointA), "GB": p(measure.leftPointB),
                "DA": p(measure.rightPointA), "DB": p(measure.rightPointB)}

    def shortcut(name: str, keycode, label: str) -> str:
        """Raccourci de fenêtre (Shortcut QML) : vraie touche si la fenêtre a le
        focus du système, sinon son signal ``activated`` (la fenêtre de la
        recette n'est jamais mise au premier plan)."""
        sc = probe.obj(name)
        enabled = bool(sc.property("enabled")) if sc is not None else False
        if QGuiApplication.focusWindow() == win:
            act(f"touche : {label}", lambda: QTest.keyClick(win, keycode, Qt.KeyboardModifier.ControlModifier))
            return f"touche réelle ({'actif' if enabled else 'inactif'})"
        if sc is None:
            return "raccourci introuvable"
        if not enabled:
            return "raccourci inactif (rien ne se passe)"
        log.cur["appels_de_slot"].append({"etape": log.step, "slot": f"{name}.activated ({label})"})
        act(f"raccourci : {label}", lambda: QMetaObject.invokeMethod(sc, "activated"))
        return "signal activated (fenêtre sans focus système)"

    def jump_to(time_text: str):
        """Ctrl+G, le temps, Entrée ; si Ctrl+G ne fait rien, clic sur le compteur d'images."""
        key(Qt.Key.Key_G, "Ctrl+G", Qt.KeyboardModifier.ControlModifier)
        yield 400
        field = probe.item("transportJumpField")
        if field is None:
            focus = win.activeFocusItem()
            log.check(log.step, f"Ctrl+G sans effet (aller à {time_text})", False,
                      {"clavier chez": f"{focus.metaObject().className()} « {focus.objectName()} »" if focus else None,
                       "page": page()})
            click(probe.item("transportFrameLabel"), "compteur d'images (aller à)")
            yield 400
            field = probe.item("transportJumpField")
        act(f"frappe : {time_text}", probe.select_all_and_type, time_text)
        key(Qt.Key.Key_Return, "Entrée")
        yield (lambda: int(measure.displayedFrameIndex) == int(measure.frameIndex), 8000, "image affichée = image demandée")
        yield 1500
        m, s = time_text.split(":")
        expected = round((int(m) * 60 + int(s)) * (float(measure.leftFps) or 30.0))
        ok = abs(int(measure.leftAbsFrame) - expected) <= 1
        log.check(log.step, f"aller à {time_text}", ok,
                  {"image gauche": int(measure.leftAbsFrame), "attendue": expected,
                   "champ ouvert": field is not None})

    def registry_rows() -> list[dict]:
        """Lignes du registre sous les vidéos, telles qu'affichées."""
        rows = []
        for row in probe.items("denseRegistryRow"):
            badges = row.property("eventBadges")
            badges = badges.toVariant() if hasattr(badges, "toVariant") else badges
            ev = next(iter([it for it in _descendants(row) if it.objectName() == "denseRegistryEvents"]), None)
            rows.append({
                "annId": str(row.property("annId") or ""),
                "textes": texts_under(row, 20),
                "espece": row.property("species"), "mm": round(float(row.property("measurementMm") or 0), 1),
                "image": int(row.property("frameIndex") or 0),
                "resume_evenements": row.property("eventSummary"),
                "logos": [dict(b) if isinstance(b, dict) else b for b in (badges or [])],
                "logos_visibles": len([it for it in _descendants(ev) if it.isVisible()
                                       and it.objectName().startswith("denseRegistryBadge")]) if ev else None,
            })
        for card in probe.items("compactRegistryCard"):
            rows.append({"carte": True, "textes": texts_under(card, 20)})
        return rows

    def ensure_registry():
        """Registre sous les vidéos visible (il peut être replié dans le rail)."""
        if probe.items("denseRegistryRow") or probe.items("compactRegistryCard") or probe.item("denseRegistryEmpty"):
            return
        rail = probe.item("measureRegistryRailButton")
        if rail is not None:
            click(rail, "rail : registre")
            yield 1200
        toggle = probe.item("registryDrawerToggle")
        if not probe.items("denseRegistryRow") and toggle is not None and data.registryCount > 0:
            click(toggle, "déplier le registre")
            yield 1000

    def row_for(ann: str):
        return next((r for r in probe.items("denseRegistryRow") if str(r.property("annId")) == ann), None)

    def _descendants(it):
        stack = [it]
        while stack:
            cur = stack.pop()
            yield cur
            stack.extend(cur.childItems())

    def crop_views(tag: str):
        """Images affichées par les deux vues, quadrillées en coordonnées image."""
        import cv2
        import numpy as np
        from PySide6.QtGui import QImage

        img, _ = grab(f"{tag}-fenetre")
        rgb = img.convertToFormat(QImage.Format.Format_RGB888)
        arr = np.frombuffer(rgb.constBits(), np.uint8).reshape(
            rgb.height(), rgb.bytesPerLine())[:, : rgb.width() * 3].reshape(
            rgb.height(), rgb.width(), 3)
        fw, fh = int(measure.frameWidth), int(measure.frameHeight)
        info = {"image": [fw, fh], "vues": []}
        for name in ("leftStereoView", "rightStereoView", "measurePointer"):
            for v in probe.items(name):
                x, y, w, h = probe.rect(v)
                info["vues"].append({"nom": name, "rect": [round(x), round(y), round(w), round(h)],
                                     **{k: v.property(k) for k in ("_viewScale", "_fitScale", "viewZoom",
                                                                   "_contentOx", "_contentOy", "_extentX",
                                                                   "_extentY", "_extX0", "_extY0", "_extW",
                                                                   "_extH", "frameWidth", "frameHeight")}})
        for side in ("gauche", "droite"):
            p0, p1 = img_pt(side, 0, 0), img_pt(side, fw, fh)
            crop = arr[max(0, p0.y()):p1.y(), max(0, p0.x()):p1.x()]
            if crop.size == 0:
                continue
            big = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_RGB2BGR), (fw, fh))
            # Sans quadrillage, pour apparier un point d'une vue à l'autre.
            cv2.imwrite(str(out / f"{tag}-{side}-net.png"), big)
            for x in range(0, fw, 100):
                cv2.line(big, (x, 0), (x, fh), (0, 0, 255), 1)
                cv2.putText(big, str(x), (x + 2, 18), 0, 0.5, (0, 0, 255), 1)
            for y in range(0, fh, 100):
                cv2.line(big, (0, y), (fw, y), (0, 0, 255), 1)
                cv2.putText(big, str(y), (2, y - 2), 0, 0.5, (0, 0, 255), 1)
            path = out / f"{tag}-{side}.png"
            cv2.imwrite(str(path), big)
            info[side] = {"ecran": [p0.x(), p0.y(), p1.x(), p1.y()], "fichier": path.name}
        log.check(log.step, f"repérage des vues ({tag})", None, info)

    # ── IA réellement disponible (lot du 30/11) ─────────────────────────
    # Du 27/10 au 29/11 toutes les recettes ont tourné sans IA sans que
    # personne ne le voie. Des poids présents doivent donner une détection
    # et une proposition d'espèce qui marchent ; sinon la recette échoue.
    def ai_available():
        import fishial_classify as fc

        detectors = ctrl.detectors()
        registry = detectors._registry
        with_weights = [s.id for s in registry.specs() if registry.status(s.id).weights is not None]
        fishial_there = (fc.default_model_dir() / "model.pt").is_file() or fc.archive_path() is not None
        log.check(1, "IA : détection disponible (poids présents sur ce poste)",
                  bool(detectors.ready) if with_weights else None,
                  {"poids": with_weights, "détecteur": str(detectors.activeLabel),
                   "raison": str(detectors.activeReason),
                   "dossiers": [str(p) for p in __import__("fish_detectors.store", fromlist=["x"]).model_search_dirs()]})
        # Préchauffage : ce que fait l'ouverture d'une prise, appelé tout de
        # suite pour savoir avant de mesurer.
        t0 = time.perf_counter()
        slot("Fish.warm_fishial (préchauffage de l'ouverture d'une prise)", fish.warm_fishial)
        yield (lambda: str(fish.fishialState) not in ("idle", "warming"), FISHIAL_WARMUP_S * 1000, "Fishial préchauffé")
        log.check(1, "IA : Fishial disponible (modèle présent sur ce poste)",
                  str(fish.fishialState) == "ready" if fishial_there else None,
                  {"état": str(fish.fishialState), "raison": str(fish.fishialReason),
                   "secondes de chargement": round(time.perf_counter() - t0, 1),
                   "modèle": str(fc.default_model_dir()), "appareil": fc.engine_device() or "?"})
        memo["ai"] = {"detection": bool(detectors.ready), "fishial": str(fish.fishialState) == "ready"}

    def timed_detection(where: str):
        """Une détection sur l'image affichée, chronométrée (processeur)."""
        if not memo.get("ai", {}).get("detection"):
            return
        yield (lambda: not fish.busy, 30000, "détection terminée")
        t0 = time.perf_counter()
        slot("Fish.detectCurrentFrame (bouton « Détecter »)", fish.detectCurrentFrame)
        yield 200
        yield (lambda: not fish.busy, 60000, "détection terminée")
        seconds = round(time.perf_counter() - t0, 2)
        status = str(fish.statusText)
        log.check(2, f"IA : détection sur processeur ({where})",
                  int(fish.lastBoxCount) > 0 and "detecte" in status,
                  {"secondes": seconds, "cadres": int(fish.lastBoxCount), "statut": status})
        memo.setdefault("ai_times", {})["detection_s"] = seconds

    def new_session(spec, capture: str):
        """Nouvelle session par l'écran (nom, lieu, date), choisie ensuite."""
        goto(7)
        yield 900
        click(probe.item("newSessionButton"), "Nouvelle session")
        yield 700
        name, site, date = spec
        for placeholder, text in (("ex. Passe de Toliara - matin", name),
                                  ("ex. Récif Nord", site), ("2026-08-20", date)):
            field = next(iter(probe.by_property("placeholderText", placeholder)), None)
            click(field, f"champ « {placeholder} »")
            yield 150
            act(f"frappe : {text}", probe.select_all_and_type, text)
            yield 150
        grab(capture)
        click(probe.by_text("Créer la session"), "Créer la session")
        yield 1500
        log.check(1, f"session « {name} » créée et choisie", S.selectedName == name and page() == 7,
                  f"« {S.selectedName} », page {page()}")

    # ── Étape 1 : session, mire, calibration, prises ─────────────────────
    def step1():
        log.step = 1
        yield 1500
        log.check(1, "fenêtre au premier plan du système (focusWindow)", None,
                  QGuiApplication.focusWindow() == win)
        yield from ai_available()
        grab("01a-demarrage")
        if probe.by_text("C'est moi") is not None:
            log.check(1, "« Qui annote ? » au premier lancement", None, "affiché")
        # Une seule session, tout entre par « Importer » (30/11/2026) : la
        # paire 4:3 du 9 juillet est à la fois la mire (filmée au début du
        # fichier : 60 cm, 4°, 1920 × 1440, 60 img/s) et une prise (les
        # poissons ensuite) ; la paire 16:9 est une prise. Calibration
        # calculée ici, sur la fenêtre In/Out de la mire (les poignées).
        from PySide6.QtCore import QObject

        from src.controllers import session_context as sc
        from src.controllers import session_controller as session_module

        def import_dialog():
            """La fenêtre Importer ouverte (page Sessions ou barre de session)."""
            for obj in win.findChildren(QObject, "addTakesDialog"):
                if obj.property("opened"):
                    return obj
            return None

        def by_y(name: str) -> list:
            return sorted(probe.items(name), key=lambda it: probe.rect(it)[1])

        def deux_calibrations():
            """D17 (07/12/2026) : une calibration de plus dans la même session.

            La mire de la calibration 2 est la paire de la petite mire du 9
            juillet (jamais une prise ici) : le bloc Calibrations la montre
            sur sa ligne, les pastilles en ont une par calibration, l'étape
            suivante est de la synchroniser. Son calcul (plusieurs minutes,
            et aucune mire 16:9 dans les vidéos d'essai) n'est pas joué :
            elle est retirée, sans prise, et la session revient à une seule
            calibration pour la suite.
            """
            goto(7)
            yield 1500
            # Lot R : plus aucun lien sous la calibration ; « Refaire la synchro »,
            # « Refaire la calibration » et « Ajouter une calibration » sont dans
            # son menu « … ».
            loose = [t for t in ("Refaire la synchro", "Refaire la calibration", "Ajouter une calibration")
                     if probe.by_text(t) is not None]
            click(probe.item("calibrationMoreButton"), "menu « … » de la calibration")
            yield 600
            calib_link = probe.item("addCalibrationLink")
            menu = [t for t in ("Refaire la synchro", "Refaire la calibration", "Ajouter une calibration")
                    if probe.by_text(t) is not None]
            log.check(1, "bloc Calibration : les gestes rangés dans le menu « … », une seule entrée « Ajouter une calibration »",
                      not loose and len(menu) == 3
                      and calib_link is not None and calib_link.property("text") == "Ajouter une calibration"
                      and probe.by_text("Reprendre la calibration d'une autre session") is None,
                      {"hors du menu": loose, "dans le menu": menu})
            key(Qt.Key.Key_Escape, "Échap (fermer le menu)")
            yield 400
            slot("Sessions.prepareNewCalibration", S.prepareNewCalibration)
            ok = slot("Sessions.setMireVideos (mire de la calibration 2)", S.setMireVideos,
                      str(rt.MIRE[0]), str(rt.MIRE[1]))
            yield 1500
            calibs = [dict(c) for c in (S.selectedCalibrations or [])]
            chips = [dict(c).get("label") for c in (S.contextChips or [])]
            rows = by_y("calibrationRow")
            step = dict(S.nextStep or {})
            log.check(1, "deux calibrations : la même ligne pour chacune, une pastille chacune, « Synchroniser la mire 2 »",
                      bool(ok) and [c.get("number") for c in calibs] == [1, 2]
                      and chips[:2] == ["Calibration 1", "Calibration 2"] and len(rows) == 2
                      and step.get("label") == "Synchroniser la mire 2",
                      {"calibrations": [(c.get("label"), c.get("statusLabel")) for c in calibs],
                       "pastilles": chips, "lignes": len(rows), "étape suivante": step.get("label")})
            yield from shots("01k-deux-calibrations")
            # Lot G : le choix de la calibration dans Mesure. Une seconde
            # calibration calculée est simulée (celle de la 1, translation
            # décalée d'un micron : une autre empreinte), sur l'établi de la
            # calibration 2 ouverte.
            import numpy as np

            from src.util import paths as app_paths

            source, bench = sc.calibration_dir(S.selectedId, 1), app_paths.camera_params_dir()
            for name in sc.CALIB_SET:
                if (source / name).is_file():
                    shutil.copy2(source / name, bench / name)
                elif (source / name).is_dir():
                    shutil.copytree(source / name, bench / name, dirs_exist_ok=True)
            np.save(bench / "T.npy", np.load(source / "T.npy") + 1e-6)
            slot("Sessions._on_calibration_saved (calibration 2 simulée)", S._on_calibration_saved)
            yield 1500
            sha = {n: sc.calibration_sha(sc.calibration_dir(S.selectedId, n)) for n in (1, 2)}
            take2 = [dict(t) for t in (S.selectedTakes or [])][-1]
            goto(4)
            yield 1500
            yield from click_chip(take2.get("label"))
            yield (lambda: Path(measure.leftVideo or "").name == take2.get("leftName"), 30000, "prise 2 ouverte en Mesure")
            yield 1500
            combo = probe.item("measureCalibrationCombo")
            choice = dict(S.measureCalibration or {})
            log.check(1, "Mesure : sélecteur « Calibration » visible avec deux calibrations, sur celle de la prise",
                      combo is not None and choice.get("visible") is True
                      and choice.get("labels") == ["Calibration 1", "Calibration 2"]
                      and str(combo.property("currentText")) == "Calibration 1" and bool(combo.property("enabled")),
                      {"choix": choice, "affiché": combo.property("currentText") if combo is not None else None})
            yield from shots("01k2-mesure-selecteur-calibration")
            if combo is not None:
                click(combo, "sélecteur « Calibration »")
                yield 900
                yield from shots("01k3-mesure-selecteur-ouvert")
                # L'entrée de la liste ouverte, sous le menu (la pastille du même
                # nom est dans la barre du haut).
                below = probe.rect(combo)[1] + combo.height()
                entries = [it for it in probe.tree()
                           if it.isVisible() and it.metaObject().indexOfProperty("text") >= 0
                           and it.property("text") == "Calibration 2" and probe.rect(it)[1] >= below]
                click(entries[0] if entries else None, "« Calibration 2 » dans la liste")
                yield 2000
            pair = next((p for p in (S._selected.get("pairs") or [])
                         if str(p.get("pair_id")) == str(take2.get("pairId"))), {})
            log.check(1, "choisir « Calibration 2 » : la prise la suit, l'établi et Mesure la reprennent, retenue par la session",
                      pair.get("calibration_number") == 2 and sc.calibration_sha(bench) == sha[2] != sha[1]
                      and measure.calibration_sha256() == sha[2] and sc.last_calibration(S.selectedId) == 2,
                      {"calibration de la prise": pair.get("calibration_number"),
                       "retenue": sc.last_calibration(S.selectedId)})
            slot("Sessions.setTakeCalibration (retour à la calibration 1)", S.setTakeCalibration,
                 str(take2.get("pairId")), 1)
            yield 1500
            log.check(1, "retour à la calibration 1 : l'établi la reprend",
                      sc.calibration_sha(bench) == sha[1] and sc.last_calibration(S.selectedId) == 1,
                      {"retenue": sc.last_calibration(S.selectedId)})
            goto(7)
            yield 1500
            remove = probe.item("removeCalibrationLink")
            click(remove, "« Retirer » (calibration 2)")
            yield 900
            click(probe.item("confirmActionButton"), "« Retirer la calibration » (confirmation)")
            yield 1500
            log.check(1, "calibration 2 retirée : une seule calibration, l'établi revient sur la 1",
                      len(S.selectedCalibrations or []) == 1
                      and dict(sc.read_active() or {}).get("number", 1) == 1,
                      [dict(c).get("label") for c in (S.selectedCalibrations or [])])

        yield from new_session(SESSION, "01b-nouvelle-session")
        memo["session"] = S.selectedId
        # La page de la session vient de se poser : son en-tête trouve sa place.
        yield 1500
        imp = probe.item("sessionImportButton")
        # Un seul bouton « Importer » (second juge, 30/11) : session vide, il
        # porte l'étape suivante, en bleu, et il n'y en a pas d'autre à côté.
        log.check(1, "un seul bouton « Importer », action principale de la session vide",
                  imp is not None and str(imp.property("text")) == S.importTexts["importMire"]
                  and bool(imp.property("isPrimaryAction")) and probe.item("sessionNextStepButton") is None,
                  {"texte": imp.property("text") if imp is not None else "absent",
                   "étape suivante à côté": probe.item("sessionNextStepButton") is not None})
        click(imp, f"« {imp.property('text') if imp is not None else 'Importer'} »")
        yield 900
        dialog = import_dialog()
        # Une seule façon d'importer (session vide) : le tableau « Depuis le
        # PC » tout de suite, sans lien vers les autres façons (troisième juge).
        tiles = {name: probe.item(name) for name in ("importTilePc", "importTileMireTake", "importTileOpen")}
        later = probe.item("importLaterLine")
        log.check(1, "session vide : le tableau « Depuis le PC » directement, les autres façons en une ligne",
                  dialog is not None and dialog.property("mode") == "takes" and bool(dialog.property("preferMire"))
                  and probe.item("importBackLink") is None and all(t is None for t in tiles.values())
                  and later is not None,
                  {"mode": dialog.property("mode") if dialog else None,
                   "lien de retour": probe.item("importBackLink") is not None,
                   "ligne": later.property("text") if later is not None else None})
        yield from shots("01i1-importer-accueil")
        dialog.setProperty("leftPaths", [str(t[0]) for t in TAKES])
        dialog.setProperty("rightPaths", [str(t[1]) for t in TAKES])
        act("slot : addTakesDialog.recompute", QMetaObject.invokeMethod, dialog, "recompute")
        # Deux paires, deux formats : le format ne tranche pas ; la mire se
        # voit sur les deux caméras d'une seule paire (lecture en fond).
        yield (lambda: str(probe.item("importMireBannerText").property("text") or "").startswith("Proposée")
               if probe.item("importMireBannerText") is not None else False, 30000, "mire proposée dans Importer")
        yield 800
        grab("01i2a-importer-pc-propose")
        pairs = dialog.property("pairs")
        pairs = [dict(p) for p in (pairs.toVariant() if hasattr(pairs, "toVariant") else pairs) or []]
        names = [p.get("leftName") for p in pairs]
        log.check(1, "lot 16:9 + 4:3 : les deux paires proposées ensemble", len(pairs) == 2, names)
        banner = probe.item("importMireBannerText")
        banner_text = str(banner.property("text")) if banner is not None else ""
        log.check(1, "pas encore de mire : la paire où la mire se voit sur les deux caméras est proposée",
                  banner_text.startswith(f"Proposée comme mire : {MIRE_CALC[0].name}"),
                  {"bandeau": banner_text, "indices": dict(S.boardHints or {})})
        mire_row = names.index(MIRE_CALC[0].name) if MIRE_CALC[0].name in names else -1
        roles = by_y("addTakesRole_mire")
        if not banner_text.startswith("Proposée"):
            if 0 <= mire_row < len(roles):
                click(roles[mire_row], "Devient : « Mire » (paire 4:3)")
            else:
                log.check(1, "rôle « Mire » cliquable sur la paire 4:3", False, {"lignes": names, "boutons": len(roles)})
        yield 700
        # Lot G : la prise 16:9 n'a pas la résolution de la mire 4:3 ; ce
        # n'est ni une alerte ni un état, la ligne est « Complète ».
        warn = [str(it.property("text")) for it in by_y("addTakesWarningText")]
        notes = [str(it.property("text")) for it in by_y("addTakesNoteText")]
        footer = probe.item("addTakesFooterNote")
        states = [str(it.property("text")) for it in by_y("addTakesRowState")]
        log.check(1, "table d'import : aucune alerte de format, lignes « Complète », pied vide",
                  not any("mire" in w.lower() or "format" in w.lower() for w in warn)
                  and states == ["Complète"] * len(states) and footer is None,
                  {"ambre": warn, "gris": notes, "états": states,
                   "pied": footer.property("text") if footer is not None else None})
        confirm = probe.item("addTakesConfirmButton")
        text = str(confirm.property("text")) if confirm is not None else ""
        log.check(1, "le bouton dit ce qui sera créé", text == "Importer la mire et 1 prise", text)
        yield from shots("01i2-importer-pc-roles")
        # Infobulle de « Mire et prise » à 2560 px : elle ne couvre pas la
        # ligne suivante (troisième juge).
        resize(2560, 1440)
        yield 1500
        both = by_y("addTakesRole_both")
        if both:
            centre = both[0].mapToScene(QPointF(both[0].width() / 2, both[0].height() / 2)).toPoint()
            QTest.mouseMove(win, centre)
            yield 1200
            from PySide6.QtCore import QObject

            # L'infobulle est un enfant (QObject) du bouton, pas de la fenêtre.
            tips = [o for o in both[0].findChildren(QObject, "addTakesRoleTip") if o.property("visible")]
            tip = tips[0] if tips else None
            grab("01i2b-infobulle-mire-et-prise-2560")
            rows_y = sorted(float(it.mapToScene(QPointF(0, 0)).y()) for it in both)
            tip_item = tip.property("contentItem") if tip is not None else None
            tip_box = None
            if tip_item is not None:
                top = tip_item.mapToScene(QPointF(0, 0)).y()
                tip_box = [round(top), round(top + tip_item.height())]
            log.check(1, "infobulle « Mire et prise » : dans sa ligne, pas sur la suivante",
                      tip_box is not None and (len(rows_y) < 2 or tip_box[1] < rows_y[1]),
                      {"infobulle (haut, bas)": tip_box, "boutons des lignes (y)": [round(y) for y in rows_y]})
            QTest.mouseMove(win, QPoint(5, 5))
            yield 400
        resize(*WORK_SIZE)
        yield 1200
        click(confirm, f"« {text} »")
        yield (lambda: len(S.selectedTakes or []) >= 1
               and bool(dict(S.selectedCalibration or {}).get("hasVideos")), 120000, "prise et mire ajoutées")
        yield 1500
        calib_card = dict(S.selectedCalibration or {})
        takes = [dict(t) for t in (S.selectedTakes or [])]
        log.check(1, "importé : la mire (4:3) et la prise 1 (16:9)",
                  calib_card.get("leftName") == MIRE_CALC[0].name and len(takes) == 1
                  and takes[0].get("leftName") == SITE_GD[0].name,
                  {"mire": (calib_card.get("leftName"), calib_card.get("rightName"), calib_card.get("folder")),
                   "prises": [(t.get("label"), t.get("leftName"), t.get("folder")) for t in takes]})
        if page() != 2:
            nxt = probe.item("sessionNextStepButton")
            click(nxt, f"étape suivante « {nxt.property('text') if nxt else '?'} »")
            yield 1500
        if page() != 2:
            goto(2)
            yield 1500
        yield wait_videos()
        yield 2500
        log.check(1, "Synchronisation de la mire", page() == 2 and sync_state()["left"] == MIRE_CALC[0].name
                  and dict(S.activeContext or {}).get("kind") == "calibration",
                  {"page": page(), **sync_state(), "contexte": dict(S.activeContext or {}).get("kind")})
        yield from detect_flash("mire", MIRE_CALC_SYNC)
        log.check(1, "mire : décalage gauche/droite attendu (la raie à l'image 16000 des deux vues)",
                  abs(int(sync.syncOffset) - MIRE_CALC_OFFSET) <= SYNC_TOLERANCE_FRAMES,
                  {"lu": int(sync.syncOffset), "attendu": MIRE_CALC_OFFSET})
        off = int(sync.syncOffset)
        memo["mire_offset"] = off
        lin, lout = MIRE_CALC_WINDOW
        # Les poignées de la synchro : la calibration ne lit que la mire.
        set_trim((lin, lout, lin + off, lout + off))
        yield 1000
        grab("01c-sync-mire")
        btn = probe.item("syncStepButton")
        click(btn, "Passer à la calibration")
        yield 2500
        log.check(1, "page Calibration avec la mire", page() == 3 and Path(calib.leftVideo).name == MIRE_CALC[0].name,
                  f"page {page()}, {Path(calib.leftVideo).name if calib.leftVideo else '-'}")
        # Calcul réel, dans l'application (pas d'archive) : la calibration
        # vaut pour ces caméras, ce réglage et cette résolution.
        start = time.perf_counter()
        run = probe.item("calibStepButton")
        if run is not None and bool(run.property("requires")):
            click(run, "Lancer la calibration")
        else:
            slot("Calib.runCalibration", calib.runCalibration)
        yield 4000
        grab("01d0-calibration-en-cours")
        yield (lambda: not calib.busy, CALIB_TIMEOUT_S * 1000, "fin de la calibration")
        elapsed = round(time.perf_counter() - start)
        from src.util import calib_resolution, paths as app_paths

        sizes = calib_resolution.calibration_sizes(app_paths.camera_params_dir())
        log.check(1, "calibration calculée sur la mire, à la résolution des vidéos mesurées",
                  bool(calib.hasSavedCalibration) and not calib.busy
                  and sizes == ((MIRE_CALC_SIZE), (MIRE_CALC_SIZE))
                  and 0 < float(calib.rmseStereo) < CALIB_MAX_RMSE_PX,
                  {"secondes": elapsed, "RMSE stéréo (px)": round(float(calib.rmseStereo), 3),
                   "détections": [int(calib.detectionsLeft), int(calib.detectionsRight)],
                   "paires": int(calib.pairsSynced), "taille des images": sizes,
                   "qualité": str(calib.overallQualityLabel), "erreur": str(calib.lastRunError)})
        # La calibration n'a lu que la fenêtre des poignées : son journal le dit.
        log_path = Path(str(calib.lastCalibLogPath or ""))
        lines = []
        if log_path.is_file():
            lines = [ln.strip() for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                     if "rognage" in ln or "Plage" in ln]
        log.check(1, "la calibration ne lit que la fenêtre In/Out de la mire (poignées)",
                  any("rognage" in ln for ln in lines), {"journal": log_path.name, "lignes": lines[:6]})
        # La fin de calibration change l'étape suivante : le bouton « Importer »
        # passe au bleu plein en 140 ms ; capture une fois posé.
        yield 800
        grab("01d-calibration")
        imp_bar = probe.item("sessionBarAddButton")
        # Lot G : la prise 16:9 n'attend plus de mire à son format ; l'étape
        # suivante n'est pas un import, le bouton du haut reste « Importer ».
        log.check(1, "fin de calibration : l'étape suivante n'est pas un import, le bouton du haut dit « Importer »",
                  imp_bar is not None and not bool(imp_bar.property("solid"))
                  and str(imp_bar.property("text")) == "Importer"
                  and not dict(S.nextStep or {}).get("isImport"),
                  {"texte": imp_bar.property("text") if imp_bar is not None else None,
                   "plein": imp_bar.property("solid") if imp_bar is not None else None,
                   "couleur": imp_bar.property("color").name() if imp_bar is not None else None})
        # Un seul bouton d'import : si l'étape suivante en est un, le volet des
        # résultats n'en montre pas un second, ni de ligne de renvoi.
        next_step = dict(S.nextStep or {})
        go = probe.item("calibrationGoToMeasureButton")
        hint = probe.item("calibrationNextImportHint")
        log.check(1, "fin de calibration : un seul bouton d'import (la barre), sans renvoi dans le volet",
                  not next_step.get("isImport")
                  or ((go is None or not bool(go.property("visible"))) and hint is None),
                  {"étape suivante": next_step.get("label"),
                   "bouton du volet visible": bool(go.property("visible")) if go is not None else None,
                   "ligne": hint.property("text") if hint is not None else None})
        # Mire et poissons dans le même fichier : un geste, la paire se mesure aussi.
        said = [m["texte"] for m in log.cur["messages"]]
        log.check(1, "fin de calibration : aucun mot sur la résolution de la prise 1",
                  not any("manquante" in m or "format" in m.lower() for m in said[-3:]), said[-3:])
        btn = probe.item("calibrationMeasureMireTooButton")
        log.check(1, "fin de calibration : « Réutiliser la vidéo de la mire comme prise » proposé",
                  btn is not None and btn.property("text") == "Réutiliser la vidéo de la mire comme prise"
                  and dict(S.mireTakeOffer or {}).get("action") == "Réutiliser la vidéo de la mire comme prise",
                  {"bouton": btn.property("text") if btn is not None else "absent",
                   "offre": dict(S.mireTakeOffer or {}).get("action")})
        if btn is not None:
            click(btn, f"« {btn.property('text')} »")
        else:
            slot("Sessions.requestImport('mireTake')", S.requestImport, "mireTake")
        yield 1200
        dialog = import_dialog()
        log.check(1, "la fenêtre Importer s'ouvre sur « Réutiliser la vidéo de la mire comme prise »",
                  dialog is not None and dialog.property("mode") == "mireTake",
                  {"mode": dialog.property("mode") if dialog else None,
                   "synchro": (probe.item("importMireTakeSync").property("text")
                               if probe.item("importMireTakeSync") is not None else None)})
        yield from shots("01i3-importer-mire-prise")
        confirm = probe.item("importMireTakeConfirm")
        click(confirm, f"« {confirm.property('text') if confirm is not None else '?'} »")
        yield (lambda: len(S.selectedTakes or []) >= 2, 120000, "deux prises dans la session")
        yield 1500
        takes = [dict(t) for t in (S.selectedTakes or [])]
        memo["takes"] = takes
        mire_take = next((t for t in takes if t.get("fromMire")), {})
        expected = session_module.format_offset(off)
        take_dir = sc.take_dir(S.selectedId, str(mire_take.get("pairId", "")))
        calib_dir = sc.calibration_source_dir(S.selectedId)
        log.check(1, "la paire de la mire est aussi une prise : même fichier, même synchro, toute la vidéo",
                  bool(mire_take) and mire_take.get("synced") is True and mire_take.get("offsetText") == expected
                  and mire_take.get("leftName") == MIRE_CALC[0].name
                  and not (take_dir / "trim_frames.npy").exists() and (calib_dir / "trim_frames.npy").exists(),
                  {"prise": (mire_take.get("label"), mire_take.get("leftName"), mire_take.get("offsetText")),
                   "attendu": expected,
                   "fenêtre In/Out de la prise": (take_dir / "trim_frames.npy").exists(),
                   "fenêtre In/Out de la calibration": (calib_dir / "trim_frames.npy").exists()})
        log.check(1, "deux prises, 16:9 puis 4:3 (celle de la mire)",
                  len(takes) == 2 and takes[0].get("leftName") == SITE_GD[0].name
                  and takes[1].get("leftName") == MIRE_CALC[0].name,
                  [(t.get("label"), t.get("leftName"), t.get("statusLabel"), t.get("offsetText")) for t in takes])
        # Seule la prise 16:9 se synchronise : celle de la mire a déjà sa synchro.
        for idx, take in enumerate(takes):
            if take.get("synced"):
                continue
            goto(7)
            yield 900
            rows = probe.items("takeActionButton")
            if idx < len(rows):
                click(rows[idx], f"« {rows[idx].property('text')} » de la {take.get('label')}")
            else:
                slot("Sessions.activateTake", S.activateTake, take.get("pairId"))
                goto(2)
            yield wait_videos()
            yield 2500
            log.check(1, f"{take.get('label')} ouverte en Synchronisation",
                      page() == 2 and sync_state()["left"] == take.get("leftName"),
                      {"page": page(), **sync_state()})
            yield from detect_flash(take.get("label"), (300, 300))
            fps = float(sync.leftFps) or 30.0
            lin = int(TAKE_TRIM_S[0] * fps)
            lout = min(int(sync.leftFrameCount) - 1, int(TAKE_TRIM_S[1] * fps))
            off = int(sync.syncOffset)
            set_trim((lin, lout, max(0, lin + off), min(int(sync.rightFrameCount) - 1, lout + off)))
            yield 1200
            grab(f"01f-sync-{take.get('label').lower().replace(' ', '')}")
            log.check(1, f"{take.get('label')} synchronisée", int(sync.step) >= 2, sync_state())
        goto(7)
        yield 1200
        takes = [dict(t) for t in (S.selectedTakes or [])]
        memo["takes"] = takes
        log.check(1, "prises prêtes à mesurer", all(t.get("status") != "todo_sync" for t in takes),
                  [(t.get("label"), t.get("statusLabel"), t.get("offsetText")) for t in takes])
        # Lot G : la prise 16:9 est « Prête à mesurer » comme l'autre, sa
        # résolution n'est qu'un détail (info-bulle de sa ligne) ; sa ligne
        # propose « Mesurer », aucune fenêtre ne s'interpose.
        take1 = takes[0] if takes else {}
        step = dict(S.nextStep or {})
        log.check(1, "prise 16:9 : « Prête à mesurer », étape suivante, résolution en simple détail",
                  take1.get("state") == "ready" and take1.get("statusLabel") == "Prête à mesurer"
                  and _size(FORMAT_16_9) in str(take1.get("resolutionDetail"))
                  and _size(FORMAT_4_3) in str(take1.get("resolutionDetail"))
                  and "calibrationMismatch" not in take1 and step.get("pairId") == take1.get("pairId")
                  and probe.item("takeResolutionWarning") is None,
                  {"statut": take1.get("statusLabel"), "détail": take1.get("resolutionDetail"),
                   "étape suivante": step.get("label")})
        yield from shots("01j1-sessions-prise-autre-resolution")
        rows = by_y("takeActionButton")
        # Un seul bouton bleu plein par geste : l'en-tête porte « Mesurer la
        # prise 1 », le bouton de sa ligne n'est pas plein (sixième juge).
        header = probe.item("sessionNextStepButton")
        log.check(1, "lignes des prises : « Mesurer », en secondaire quand l'en-tête propose la prise",
                  len(rows) >= 2 and [r.property("text") for r in rows[:2]] == ["Mesurer", "Mesurer"]
                  and not bool(rows[0].property("solid")),
                  {"en-tête": header.property("text") if header is not None else None,
                   "lignes": [(r.property("text"), bool(r.property("solid"))) for r in rows]})
        # Lot S : une prise se retire d'une croix sur sa ligne. Sans mesure,
        # la croix demande confirmation ; « Annuler » ne touche à rien.
        log.check(1, "plus de « Mettre dans une nouvelle session » (ni ligne de menu, ni texte)",
                  probe.item("newSessionRow") is None
                  and probe.by_text("Mettre dans une nouvelle session") is None, None)
        crosses = by_y("takeRemoveButton")
        log.check(1, "une croix de retrait par prise, visible sans survol",
                  len(crosses) == len(S.selectedTakes or [])
                  and all(float(c.property("opacity")) == 1.0 for c in crosses),
                  {"croix": len(crosses), "prises": len(S.selectedTakes or [])})
        if crosses:
            click(crosses[0], "croix de la prise 1 (sans mesure)")
        yield 900
        ask = probe.obj("sessionsConfirmDialog")
        ask_title = probe.item("confirmTitle")
        ask_title = str(ask_title.property("text")) if ask_title is not None else ""
        log.check(1, "croix d'une prise sans mesure : « Retirer la prise 1 de la session ? »",
                  ask is not None and bool(ask.property("opened"))
                  and ask_title.lower().startswith("retirer") and "prise 1" in ask_title.lower(),
                  {"titre": ask_title, "texte": texts_under(ask.property("contentItem"), 8)
                   if ask is not None and ask.property("contentItem") else None})
        yield from shots("01j4-croix-retirer-question")
        click(probe.item("confirmCancelButton"), "« Annuler » (la prise 1 reste)")
        yield 900
        log.check(1, "« Annuler » : rien n'a bougé", len(S.selectedTakes or []) == 2,
                  [dict(t).get("label") for t in (S.selectedTakes or [])])
        yield from deux_calibrations()
        # Troisième façon d'importer : une paire déjà dans une session, rouverte.
        click(probe.item("sessionImportButton"), "« Importer »")
        yield 900
        click(probe.item("importTileOpen"), "tuile « Rouvrir une paire existante »")
        yield 900
        dialog = import_dialog()
        log.check(1, "« Rouvrir une paire existante » : la mire et les deux prises, leur dossier",
                  dialog is not None and dialog.property("mode") == "open"
                  and len(probe.items("importOpenTake")) == 2 and probe.item("importOpenMire") is not None,
                  [(it.property("title"), it.property("stateText"), it.property("folder"))
                   for it in by_y("importOpenMire") + by_y("importOpenTake")])
        yield from shots("01i4-importer-paires")
        click(probe.item("addTakesCancelButton"), "« Fermer »")
        yield 800
        yield from shots("01g-sessions-preparee")
        # Mesure : les pastilles de la barre changent de prise.
        goto(4)
        yield 1500
        # Lot G : la prise 1 (16:9, mire en 4:3) s'ouvre comme une autre, sans
        # question ; Mesure ne garde que le détail de résolution derrière le « i ».
        if len(takes) > 1:
            yield from click_chip(takes[1].get("label"))
            yield (lambda: Path(measure.leftVideo or "").name == takes[1].get("leftName"), 30000, "prise 2 ouverte en Mesure")
            yield 1500
        if takes:
            yield from click_chip(takes[0].get("label"))
        yield (lambda: int(measure.frameCount) > 0
               and Path(measure.leftVideo or "").name == (takes[0].get("leftName") if takes else ""), 30000, "prise 1 ouverte en Mesure")
        yield 1500
        frames_probe("Mesure, avant la pastille (01i5)")
        yield from click_chip(takes[1].get("label") if len(takes) > 1 else "Prise 2")
        yield (lambda: int(measure.frameCount) > 0
               and Path(measure.leftVideo or "").name == takes[1].get("leftName"), 30000, "prise 2 ouverte en Mesure")
        yield 1500
        frames_probe("pastille de la prise 2 (01i5)")
        # Le volet de Mesure est dans le tiroir « Réglages » (barre de lecture).
        settings = probe.item("measureSettingsHeaderButton") or probe.item("measureSettingsRailButton")
        click(settings, "Réglages (tiroir de Mesure)")
        yield 1200
        # Lot S : le tiroir de Mesure ne garde que la détection ; d'où vient
        # la paire se lit sur Sessions (ligne de la prise).
        log.check(1, "Mesure, Réglages : le tiroir ne garde que la détection",
                  probe.item("pairOriginLabel") is None and probe.by_text("Charger depuis Sync") is None,
                  {"origine de la paire": probe.item("pairOriginLabel") is not None})
        yield from shots("01i5-mesure-origine")
        # Tiroir refermé par son bouton « Fermer » : un nouveau clic sur
        # « Réglages » le refermerait au toucher puis le rouvrirait, et le
        # tiroir couvrirait la vue gauche des gestes suivants.
        click(probe.by_text("Fermer"), "« Fermer » (tiroir des réglages)")
        yield 800
        log.check(1, "tiroir des réglages refermé avant de mesurer",
                  probe.item("measurementSettingsBackground") is None,
                  {"tiroir visible": probe.item("measurementSettingsBackground") is not None})

    # ── Justesse des images affichées (troisième juge, 30/11/2026) ──────────
    # Après chaque changement de prise, l'écart entre l'image gauche et
    # l'image droite affichées doit égaler le décalage de la prise active.
    # On relève : les étiquettes des vues, l'image que montre chaque lecteur,
    # l'image d'arrêt du service (celle qui sert à mesurer) et le décalage
    # écrit pour la prise dans la session.
    def scene_x(it) -> float:
        return float(it.mapToScene(QPointF(0, 0)).x())

    def text_under(root_item, wanted: str):
        stack = [root_item]
        while stack:
            cur = stack.pop(0)
            if cur.isVisible() and cur.metaObject().indexOfProperty("text") >= 0 \
                    and str(cur.property("text") or "").startswith(wanted):
                return cur
            stack.extend(cur.childItems())
        return None

    def frames_probe(tag: str) -> dict:
        import re

        idx = int(measure.frameIndex)
        left_true = int(measure.leftAbsFrameAt(idx))
        offset = int(measure.syncOffset)
        labels = []
        for it in sorted(probe.items("viewMetaLabel"), key=scene_x):
            m = re.search(r"image (\d+)", str(it.property("text") or ""))
            labels.append(int(m.group(1)) if m else None)
        players = [int(p.property("playheadFrame")) for p in
                   sorted(probe.items("stereoVideoPlayer", visible=False), key=scene_x)]
        views = sorted(probe.items("leftStereoView", visible=False) + probe.items("rightStereoView", visible=False),
                       key=scene_x)
        rectified = [bool(v.property("showRectified")) for v in views]
        active = dict(S.activeContext or {})
        take = next((dict(t) for t in (S.selectedTakes or []) if str(t.get("pairId")) == str(active.get("pairId"))), {})
        m = re.search(r"([+-]?\d+) image", str(take.get("offsetText") or ""))
        take_offset = int(m.group(1)) if m else None
        shown = [left_true, left_true + offset] if all(rectified) and rectified else players
        row = {"geste": tag, "prise": active.get("label"), "vidéo G": Path(measure.leftVideo or "").name,
               "index": idx, "étiquettes G/D": labels, "lecteurs G/D": players, "image d'arrêt": rectified,
               "service G/D": [left_true, left_true + offset], "affichées G/D": shown,
               "décalage service": offset, "décalage de la prise": take_offset}
        memo.setdefault("chiffres", []).append(row)
        ok = (take_offset is not None and offset == take_offset
              and len(labels) == 2 and labels == [left_true, left_true + offset]
              and len(shown) == 2 and shown[1] - shown[0] == take_offset)
        log.check(log.step, f"images G/D affichées : écart = décalage de la prise active ({tag})", ok, row)
        return row

    def chiffres():
        log.step = 2
        takes = [dict(t) for t in (S.selectedTakes or [])]
        labels = [t.get("label") for t in takes]
        if page() != 4:
            goto(4)
            yield 2000
        frames_probe("arrivée en Mesure")

        def wait_take(label):
            name = next((t.get("leftName") for t in takes if t.get("label") == label), "")
            return (lambda: int(measure.frameCount) > 0 and Path(measure.leftVideo or "").name == name, 30000, "prise demandée ouverte en Mesure")

        for label in (labels[0], labels[1], labels[0]):
            yield from click_chip(label)
            yield 600
            yield wait_take(label)
            yield 2500
            frames_probe(f"pastille « {label} »")
        # Sixième juge (d4ebaa0) : la prise 2, prête, est en bleu avec ▶ ;
        # l'ambre est réservé aux problèmes. À 1366, le menu replié dit
        # « Prête à mesurer ».
        # Au parcours seulement : à la relance, les deux prises sont mesurées
        # (« fait ») et n'ont plus de mot « prête » ni de problème.
        status = {dict(t).get("label"): dict(t).get("status") for t in (S.selectedTakes or [])}
        before_measures = status.get(labels[1]) == "ready"
        chip2 = next((c for c in probe.items("sessionChip")
                      if any(t.startswith(labels[1]) for t in texts_under(c, 4))), None)
        log.check(2, "pastille de la prise 2, prête : bleu et ▶",
                  (chip2 is not None and bool(chip2.property("isReady"))) if before_measures else None,
                  {"prête": chip2.property("isReady") if chip2 is not None else None})
        resize(1366, 768)
        yield 1500
        # Lot S : cinq onglets, les pastilles des prises tiennent dans la
        # barre à 1366 ; le menu replié ne sert plus qu'aux sessions à
        # nombreuses prises.
        fold = probe.item("sessionChipFold")
        shown = [texts_under(c, 4) for c in probe.items("sessionChip")]
        log.check(2, "1366 : les pastilles des prises tiennent dans la barre, sans menu replié",
                  fold is None and all(any(any(str(t).startswith(label) for t in ts) for ts in shown)
                                       for label in labels),
                  {"menu replié": fold is not None, "pastilles": shown})
        grab("02p-pastilles-1366")
        resize(*WORK_SIZE)
        yield 1500
        # Une image non nulle avant de changer de prise : l'index est gardé.
        yield from jump_to("0:20")
        frames_probe("prise 1 à 0:20")
        yield from click_chip(labels[1])
        yield wait_take(labels[1])
        yield 2500
        frames_probe(f"pastille « {labels[1]} » depuis 0:20")
        # À 1366 : la prise 1 garde sa pastille, sans alerte (lot G).
        resize(1366, 768)
        yield 1500
        chip1 = next((c for c in probe.items("sessionChip")
                      if any(str(t).startswith(labels[0]) for t in texts_under(c, 4))), None)
        log.check(2, "1366 : la prise 1 garde sa pastille, sans ambre",
                  chip1 is not None and probe.item("sessionProblemChip") is None,
                  {"pastille": texts_under(chip1, 4) if chip1 is not None else None})
        grab("02p-pastille-prise-1-1366")
        resize(*WORK_SIZE)
        yield 1500
        # « Rouvrir la prise » a quitté Mesure (quatrième juge, f0a4cfd : on
        # change de prise par les pastilles) : le volet n'en montre plus.
        settings = probe.item("measureSettingsHeaderButton") or probe.item("measureSettingsRailButton")
        click(settings, "Réglages (tiroir de Mesure)")
        yield 1200
        log.check(log.step, "Mesure, Réglages : plus de « Rouvrir la prise » (les pastilles changent de prise)",
                  probe.item("sideReopenButton") is None and probe.by_text("Rouvrir la prise") is None,
                  {"bouton": probe.item("sideReopenButton") is not None})
        close = probe.by_text("Fermer")
        if close is not None:
            click(close, "« Fermer » (tiroir des réglages)")
            yield 800
        importer = probe.item("sessionBarAddButton")
        click(importer, f"« {importer.property('text') if importer is not None else 'Importer'} »")
        yield 900
        # Étape suivante = un import : la fenêtre s'ouvre sur cette option ;
        # le lien de retour mène aux autres façons d'importer.
        from PySide6.QtCore import QObject

        def import_state(where: str) -> dict:
            dlg = next((o for o in win.findChildren(QObject, "addTakesDialog") if o.property("opened")), None)
            return {"où": where, "ouverte": dlg is not None,
                    "mode": dlg.property("mode") if dlg is not None else None,
                    "lien retour": probe.item("importBackLink") is not None,
                    "tuile Rouvrir": probe.item("importTileOpen") is not None,
                    "lignes": len(probe.items("importOpenTake"))}

        diag = [import_state("après le clic sur Importer")]
        grab("02i1-importer-depuis-mesure")
        if probe.item("importTileOpen") is None and probe.item("importBackLink") is not None:
            click(probe.item("importBackLink"), "« Toutes les façons d'importer »")
            yield 900
            diag.append(import_state("après « Toutes les façons d'importer »"))
        tile = probe.item("importTileOpen")
        if tile is not None:
            click(tile, "tuile « Rouvrir une paire existante »")
            yield 900
            diag.append(import_state("après la tuile"))
        grab("02i2-importer-paires-depuis-mesure")
        log.check(log.step, "Importer depuis Mesure : ce que montre la fenêtre", None, diag)
        cards = sorted(probe.items("importOpenTake"), key=lambda it: float(it.mapToScene(QPointF(0, 0)).y()))
        target = text_under(cards[0], "Ouvrir dans Mesure") if cards else None
        log.check(log.step, "Importer, « Rouvrir une paire existante » : la prise 1 et son action",
                  target is not None,
                  {"bouton": importer.property("text") if importer is not None else None,
                   "lignes": [(c.property("title"), c.property("stateText"), c.property("actionText")) for c in cards]})
        if target is not None:
            click(target, "Importer, « Ouvrir dans Mesure » de la prise 1")
        elif cards:
            # L'action est au bout droit de la ligne.
            card = cards[0]
            click_at(card.mapToScene(QPointF(card.width() - 60, card.height() / 2)).toPoint(),
                     "Importer, bout droit de la ligne de la prise 1")
        yield 600
        yield wait_take(labels[0])
        yield 2500
        # Quoi qu'il arrive, la fenêtre Importer ne reste pas ouverte : elle
        # garderait le clavier pour toute la suite de la recette.
        from PySide6.QtCore import QObject

        still = [o for o in win.findChildren(QObject, "addTakesDialog") if o.property("opened")]
        if still:
            click(probe.item("addTakesCancelButton"), "« Annuler » (fenêtre Importer restée ouverte)")
            yield 800
        frames_probe("Importer, Rouvrir une paire : prise 1")
        state = out / f"chiffres-{args.phase}.json"
        state.write_text(json.dumps(memo["chiffres"], ensure_ascii=False, indent=1), encoding="utf-8")

    # ── Étape 2 : mesure ─────────────────────────────────────────────────
    def open_take(idx: int):
        if "takes" not in memo:
            memo["takes"] = [dict(t) for t in (S.selectedTakes or [])]
        if idx >= len(memo["takes"]):
            raise RuntimeError(f"prise {idx + 1} absente de la session : chemin bloqué")
        label = memo["takes"][idx]["label"]
        if page() != 4:
            goto(4)
            yield 1500
        if Path(measure.leftVideo or "").name == memo["takes"][idx]["leftName"]:
            return
        yield from click_chip(label)
        yield 600
        yield (lambda: int(measure.frameCount) > 0
               and Path(measure.leftVideo or "").name == memo["takes"][idx]["leftName"], 30000, "prise demandée ouverte en Mesure")
        yield 2500

    def reperage():
        log.step = 2
        for idx, t in REPERAGE:
            yield from open_take(idx)
            yield from jump_to(t)
            resize(*SIZES[2])
            yield 2500
            crop_views(f"02r-reperage-prise{idx + 1}-{t.replace(':', 'm')}")
            resize(*WORK_SIZE)
            yield 1500
            yield from timed_detection(f"prise {idx + 1} à {t}")

    def species_query(word: str) -> tuple[str, list[str]]:
        options = [str(o) for o in (data.speciesOptions or [])]
        hits = [o for o in options if word.lower() in o.lower()]
        return (hits[0] if hits else ""), options

    def measure_fish(n: int):
        plan = FISH_PLAN[n]
        log.step = 2
        t_start = time.perf_counter()
        before_rows = int(data.registryCount)
        yield from open_take(plan["prise"])
        if memo.get("_last_time") != (plan["prise"], plan["temps"]):
            yield from jump_to(plan["temps"])
            memo["_last_time"] = (plan["prise"], plan["temps"])
        name = plan["nom"]
        x1, y1, x2, y2 = plan["cadre"]
        boxes_before = int(fish.lastBoxCount)
        t0 = time.perf_counter()
        drag(img_pt(plan["choix"], x1, y1), img_pt(plan["choix"], x2, y2),
             f"cadre du {name} sur la vue {plan['choix']}")
        refusal = plan.get("refus_droite")
        if refusal:
            # Refus attendu : rien ne s'ouvre, le message le dit à l'écran.
            yield 2500
            shown = probe.item("noticeText")
            shown = str(shown.property("text")) if shown is not None else ""
            # Le refus est dit en bas de l'écran ; un message plus récent (place
            # libre sur le disque, par exemple) peut passer devant lui dans la
            # pile des messages : on lit les messages montrés depuis le geste.
            said = notices_since(t0)
            grab(f"02-{n + 1}a0-refus-vue-droite")
            log.check(2, f"{name} : vue droite sur une prise sans calibration à son format ni poisson mesuré : "
                         "refus dit, aucun cadre posé au hasard",
                      not data.draftActive and int(fish.lastBoxCount) == boxes_before
                      and any(refusal in m for m in said),
                      {"message à l'écran": shown, "messages depuis le geste": said,
                       "fiche": bool(data.draftActive), "cadres sur la prise": int(fish.lastBoxCount)})
            xs = [p[0] for p in plan["gauche"]]
            ys = [p[1] for p in plan["gauche"]]
            t0 = time.perf_counter()
            drag(img_pt("gauche", min(xs) - 25, min(ys) - 40), img_pt("gauche", max(xs) + 25, max(ys) + 40),
                 f"cadre du {name} tracé sur la vue gauche, comme demandé")
            plan = dict(plan, choix="gauche")
        yield (lambda: bool(data.draftActive), 5000, "fiche du poisson ouverte")
        fiche = probe.item("fishWorkflowPanel")
        opened_ms = round((time.perf_counter() - t0) * 1000)
        boxes = [dict(b) for b in (fish.overlayBoxes or [])]
        rights = [dict(b) for b in (fish.overlayBoxesRight or [])]
        idx = int(fish.lastBoxCount) - 1
        log.check(2, f"{name} : cadre tracé sur la vue {plan['choix']} -> fiche ouverte",
                  bool(data.draftActive) and int(fish.lastBoxCount) == boxes_before + 1 and fiche is not None,
                  {"fiche visible": fiche is not None, "brouillon": bool(data.draftActive),
                   "ms jusqu'à la fiche": opened_ms,
                   "cadre gauche": {k: round(float(boxes[idx].get(k, 0))) for k in ("x1", "y1", "x2", "y2")} if 0 <= idx < len(boxes) else None,
                   "cadre droit": {k: round(float(rights[idx].get(k, 0))) for k in ("x1", "y1", "x2", "y2")} if 0 <= idx < len(rights) else None,
                   "cadres sur la prise": int(fish.lastBoxCount),
                   "statut": data.statusText})
        if not data.draftActive:
            grab(f"02-{n + 1}a-cadre-sans-fiche")
            log.check(2, f"{name} : cadre tracé sur la vue {plan['choix']} : ni cadre ni fiche", False,
                      {"statut Fish (non affiché ?)": getattr(fish, "statusText", None),
                       "statut Data": data.statusText, "messages": notices_since(t0)})
            if plan["choix"] == "gauche":
                return
            # Ce que dit le contrôleur : tracer le cadre sur la vue de gauche.
            xs = [p[0] for p in plan["gauche"]]
            ys = [p[1] for p in plan["gauche"]]
            drag(img_pt("gauche", min(xs) - 25, min(ys) - 40), img_pt("gauche", max(xs) + 25, max(ys) + 40),
                 f"cadre du {name} retracé sur la vue gauche")
            yield (lambda: bool(data.draftActive), 5000, "fiche du poisson ouverte")
            log.check(2, f"{name} : repli, cadre tracé sur la vue gauche", bool(data.draftActive),
                      {"cadres sur la prise": int(fish.lastBoxCount), "statut": data.statusText})
            if not data.draftActive:
                return
        yield (lambda: data.draftFishialState != "running", 60000, "proposition d'espèce de Fishial")
        proposed_s = round(time.perf_counter() - t0, 1)
        # IA disponible : le premier poisson reçoit une proposition d'espèce
        # (Fishial sur processeur), chronométrée du cadre à la proposition.
        expect = memo.get("ai", {}).get("fishial") and n == 0
        log.check(2, f"{name} : espèce proposée à l'ouverture (Fishial)",
                  (data.draftFishialState == "done" and bool(data.draftFishialSpecies)) if expect else None,
                  {"état Fishial": data.draftFishialState, "proposition": data.draftFishialSpecies,
                   "secondes depuis le cadre": proposed_s,
                   "source": data.draftFishialSourceText, "champ espèce": data.editSpecies,
                   "statut": data.statusText})
        if expect:
            memo.setdefault("ai_times", {})["fishial_s"] = proposed_s
        grab(f"02-{n + 1}a-fiche-ouverte")
        # Points : tête A puis queue B, à gauche puis à droite.
        lost_at = ""
        for side in ("gauche", "droite"):
            for label, (px, py) in zip(("A", "B"), plan[side]):
                click_at(img_pt(side, px, py), f"point {label} vue {side} ({name})")
                yield 700
                if not lost_at and not data.draftActive:
                    lost_at = f"point {label} vue {side}"
        yield 1500
        grab(f"02-{n + 1}a2-points")
        log.check(2, f"{name} : la fiche reste ouverte pendant le pointage", not lost_at and bool(data.draftActive),
                  {"fermée au clic": lost_at or None, "statut": data.statusText})
        pts = points()
        log.check(2, f"{name} : quatre points posés", all(pts.values()),
                  {"points": pts, "étape": int(measure.measureStep),
                   "écart vertical gauche/droite (px)": [round(pts["DA"][1] - pts["GA"][1], 1),
                                                         round(pts["DB"][1] - pts["GB"][1], 1)]
                   if all(pts.values()) else None,
                   "longueur": round(float(measure.distanceMm), 1),
                   "fiche": round(float(data.editMeasurementMm), 1)})
        if n == 0:
            # Ctrl+Z : le dernier geste (pose de B à droite) est défait, rien d'autre.
            before = points()
            key(Qt.Key.Key_Z, "Ctrl+Z", Qt.KeyboardModifier.ControlModifier)
            yield 800
            after = points()
            log.check(2, "Ctrl+Z après la pose de B à droite : B droit retiré, le reste intact",
                      after["DB"] is None and all(after[k] == before[k] for k in ("GA", "GB", "DA")),
                      {"avant": before, "après": after})
            px, py = plan["droite"][1]
            click_at(img_pt("droite", px, py), f"point B vue droite reposé ({name})")
            yield 1500
            # Flèches : on tient A à gauche, 3 × → et 2 × ↓.
            before = points()
            click_at(img_pt("gauche", *before["GA"]), "tenir le point A gauche")
            yield 700
            for k, lab in ((Qt.Key.Key_Right, "→"), (Qt.Key.Key_Right, "→"), (Qt.Key.Key_Right, "→"),
                           (Qt.Key.Key_Down, "↓"), (Qt.Key.Key_Down, "↓")):
                key(k, lab)
                yield 60
            yield 900
            after = points()
            moved = after["GA"] and [round(after["GA"][0] - before["GA"][0], 1),
                                     round(after["GA"][1] - before["GA"][1], 1)]
            log.check(2, "flèches : seul A gauche bouge (+3, +2)",
                      moved == [3.0, 2.0] and all(after[k] == before[k] for k in ("GB", "DA", "DB")),
                      {"déplacement A gauche": moved, "avant": before, "après": after})
            key(Qt.Key.Key_Z, "Ctrl+Z", Qt.KeyboardModifier.ControlModifier)
            yield 900
            undone = points()
            log.check(2, "Ctrl+Z après les flèches : A gauche revient, le reste intact",
                      undone == before, {"attendu": before, "lu": undone})
            # Échap lâche un point TENU. Ctrl+Z vient de défaire les flèches :
            # si plus aucun point n'est tenu, Échap fermerait la fiche (et le
            # brouillon avec) : on retient A avant d'appuyer, et on le dit.
            held = int(view("gauche").property("_selectedPointIndex"))
            if held < 0:
                log.check(2, "après Ctrl+Z, plus aucun point tenu : Échap fermerait la fiche", None,
                          {"point tenu": held})
                click_at(img_pt("gauche", *undone["GA"]), "tenir de nouveau le point A gauche")
                yield 600
            key(Qt.Key.Key_Escape, "Échap (lâcher le point)")
            yield 400
            # Le pointeur est resté sur A : la loupe doit pourtant se fermer.
            loupes = probe.items("pointLoupe")
            log.check(2, "Échap : la loupe se ferme, le pointeur resté sur A", not loupes,
                      {"loupes visibles": len(loupes),
                       "indications": [texts_under(lp, 3) for lp in loupes]})
        mm_before_save = round(float(data.editMeasurementMm or measure.distanceMm), 1)
        log.check(2, f"{name} : longueur affichée avant l'enregistrement", mm_before_save > 0,
                  {"mm": mm_before_save, "note": texts_under(probe.item("lengthNote"), 3) if probe.item("lengthNote") else None})
        # Espèce : Ctrl+E puis la recherche, au clavier.
        how = shortcut("focusSpeciesShortcut", Qt.Key.Key_E, "Ctrl+E")
        yield 500
        focus = win.activeFocusItem()
        log.check(2, f"{name} : Ctrl+E met le clavier dans le champ Espèce",
                  focus is not None and focus.objectName() == "taxonSearchInput",
                  {"comment": how, "focus": focus.objectName() if focus else None})
        word = plan["espece"]
        strokes = [word]
        act(f"frappe : {word}", probe.select_all_and_type, word)
        yield 800
        field = probe.item("speciesTaxonField")
        suggestions = int(field.property("suggestionCount") or 0) if field else 0
        unknown_word = word == "zeb"
        if not unknown_word:
            if suggestions != 1:
                key(Qt.Key.Key_Down, "↓ (première proposition)")
                strokes.append("↓")
                yield 200
            key(Qt.Key.Key_Return, "Entrée (choisir)")
            strokes.append("Entrée")
            yield 800
        fishpanel = probe.item("fishWorkflowPanel")
        unknown = bool(fishpanel.property("speciesUnknown")) if fishpanel else None
        # L'espèce choisie est celle que la personne a tapée, même quand Fishial
        # a proposé autre chose (son genre ne doit pas restreindre la liste).
        log.check(2, f"{name} : espèce saisie au clavier", None if unknown_word
                  else word.lower() in str(data.editSpecies).lower(),
                  {"frappes": strokes, "propositions": suggestions,
                   "champ": field.property("inputText") if field else None,
                   "Data.editSpecies": data.editSpecies, "espèce inconnue": unknown})
        grab(f"02-{n + 1}b-espece")
        t_save = time.perf_counter()
        how = shortcut("saveFishShortcut", Qt.Key.Key_Return, "Ctrl+Entrée")
        yield 1500
        # Longueur douteuse (garde du 29/11) : Ctrl+Entrée est retenu, la
        # fiche demande ; on garde la longueur quand même, comme l'opérateur.
        keep = probe.item("keepDoubtfulMeasureButton")
        # Recette juste (30/11) : la garde ne parle que du cas douteux voulu.
        mm_now = round(float(data.editMeasurementMm or measure.distanceMm or 0), 1)
        # Une longueur nulle (points non posés) n'est pas « plausible ».
        log.check(2, f"{name} : longueur {'douteuse' if plan['douteux'] else 'plausible, non douteuse'}",
                  (keep is not None) == plan["douteux"] and (plan["douteux"] or mm_now > 0),
                  {"longueur (mm)": mm_now,
                   "garde": keep is not None, "raisons": str(measure.measureDoubtText or "")[:400]})
        if keep is not None and int(data.registryCount) == before_rows:
            loupes = [lp for lp in probe.items("pointLoupe")]
            log.check(2, f"{name} : longueur douteuse, Ctrl+Entrée retenu, la fiche demande", None,
                      {"comment": how, "messages": notices_since(t_save), "statut": data.statusText,
                       "bouton": keep.property("text")})
            # Après Échap (poisson 1), aucune loupe ; ailleurs le pointeur
            # repose sur le dernier point posé : la loupe de survol est dite.
            log.check(2, f"{name} : loupes ouvertes sur les vues", (not loupes) if n == 0 else None,
                      {"loupes visibles": len(loupes),
                       "indications": [texts_under(lp, 3) for lp in loupes]})
            grab(f"02-{n + 1}c2-doute")
            click(keep, f"« {keep.property('text')} »")
            yield 1500
        if unknown_word:
            change = probe.item("fishChangeNote")
            no_save = probe.item("saveWithoutSpeciesButton")
            said = notices_since(t_save)
            log.check(2, "« zeb » : Ctrl+Entrée refusé, la fiche le dit, jamais « Enregistré »",
                      int(data.registryCount) == before_rows and bool(data.draftActive)
                      and not any("Enregistré" in s or "enregistré" in s for s in said) and no_save is not None,
                      {"comment": how, "lignes du registre": int(data.registryCount),
                       "fiche encore ouverte": bool(data.draftActive),
                       "phrase de la fiche": change.property("text") if change else None,
                       "messages": said, "bouton « Enregistrer sans espèce »": no_save is not None,
                       "statut": data.statusText})
            grab(f"02-{n + 1}c-zeb-refuse")
            t_save = time.perf_counter()
            click(no_save, "Enregistrer sans espèce")
            yield 1500
        ask = probe.item("annotatorAsk")
        if ask is not None:
            log.check(2, "premier enregistrement : « Qui annote ? » dans la fiche", None,
                      texts_under(ask, 8))
            grab(f"02-{n + 1}d-qui-annote")
            act(f"frappe : {ANNOTATOR}", probe.select_all_and_type, ANNOTATOR)
            key(Qt.Key.Key_Return, "Entrée (noter ce nom et enregistrer)")
            yield 1500
        yield (lambda: not data.busy and int(data.registryCount) > before_rows, 15000, "poisson enregistré au registre")
        yield 1200
        save_ms = round((time.perf_counter() - t_save) * 1000)
        said = notices_since(t_save)
        saved = int(data.registryCount) > before_rows
        yield from ensure_registry()
        rows = registry_rows()
        log.check(2, f"{name} : enregistré ({'sans espèce' if unknown_word else 'Ctrl+Entrée'})", saved,
                  {"comment": how, "ms": save_ms, "messages": said, "lignes du registre": int(data.registryCount),
                   "fiche refermée": not data.draftActive and not data.selectedAnnId,
                   "registre": rows, "statut": data.statusText})
        if saved and saved_ids:
            memo[f"ann{n}"] = saved_ids[-1]
        # Numéro stable : le n-ième poisson enregistré garde le n° n+1,
        # quel que soit l'ordre des lignes.
        numbers = {r.get("annId"): (r.get("textes") or [""])[0] for r in rows}
        expected = {memo.get(f"ann{k}"): str(k + 1) for k in range(n + 1) if memo.get(f"ann{k}")}
        log.check(2, f"{name} : numéros du registre stables", all(
            numbers.get(ann) == num for ann, num in expected.items()),
            {"attendu": list(expected.values()), "lu": [numbers.get(ann) for ann in expected]})
        memo["fish"].append({"nom": name, "annId": memo.get(f"ann{n}"), "prise": plan["prise"], "mm_affiche": mm_before_save,
                             "espece_choisie": data.editSpecies, "lignes": int(data.registryCount)})
        if unknown_word:
            mine = next((r for r in rows if r.get("annId") == memo.get(f"ann{n}")), None)
            log.check(2, "« Enregistrer sans espèce » : le poisson reste sans espèce, à identifier",
                      bool(mine) and mine.get("espece") in ("", "-", None)
                      and any("identifi" in t.lower() for t in mine["textes"]),
                      {"ligne": mine, "mot affiché": [t for t in (mine or {}).get("textes", []) if "identifi" in t.lower()]})
        grab(f"02-{n + 1}e-enregistre")
        log.check(2, f"{name} : durée du geste complet", None,
                  f"{round(time.perf_counter() - t_start, 1)} s (attentes de la recette comprises)")

    def step2():
        log.step = 2
        # Une détection chronométrée sur l'image des deux premiers poissons.
        first = FISH_PLAN[0]
        yield from open_take(first["prise"])
        yield from jump_to(first["temps"])
        memo["_last_time"] = (first["prise"], first["temps"])
        yield from timed_detection(f"prise {first['prise'] + 1} à {first['temps']}")
        # « Détecter à chaque pause de la vidéo » retiré pour mesurer : une
        # détection qui arrive fiche ouverte la ferme et perd le poisson
        # (fish_controller._replace_last_boxes -> Data.selectBoxIndex(-1),
        # vu le 30/11). Le défaut est rejoué et dit à l'étape 7.
        if bool(fish.autoOnPause):
            slot("Fish.autoOnPause = False (menu « Détecter à chaque pause de la vidéo »)",
                 setattr, fish, "autoOnPause", False)
            yield 300
        # Cadres de l'IA retirés pour pointer (menu « IA ») : pointer sur un
        # poisson que l'IA a aussi encadré fermait la fiche et perdait le
        # poisson (recette du 30/11). Fishial propose toujours l'espèce.
        # Le défaut est rejoué tel quel à l'étape 7.
        if bool(fish.fishIaEnabled):
            slot("Fish.fishIaEnabled = False (menu « IA » : cadres de l'IA masqués)",
                 setattr, fish, "fishIaEnabled", False)
            yield 500
        for n in range(len(FISH_PLAN)):
            yield from measure_fish(n)

    # ── Étape 3 : annotations ────────────────────────────────────────────
    def open_saved_fish(n: int):
        """Rouvre un poisson par sa ligne du registre sous les vidéos."""
        plan = FISH_PLAN[n]
        yield from open_take(plan["prise"])
        yield from ensure_registry()
        target = row_for(memo.get(f"ann{n}", ""))
        if target is None:
            log.check(3, f"ligne du registre du {plan['nom']} introuvable", False,
                      {"annId": memo.get(f"ann{n}"), "registre": registry_rows()})
        click(target, f"ligne du registre du {plan['nom']}")
        yield (lambda: bool(data.selectedAnnId), 5000, "poisson choisi dans le registre")
        yield 1500
        memo[f"ann{n}"] = str(data.selectedAnnId)
        log.check(3, f"{plan['nom']} rouvert depuis le registre", bool(data.selectedAnnId),
                  {"annId": data.selectedAnnId, "image": int(measure.leftAbsFrame),
                   "espèce": data.editSpecies, "longueur": round(float(data.editMeasurementMm), 1)})

    def event_surfaces(tag: str) -> dict:
        total = probe.item("fishEventsTotal")
        strip = probe.items("peckMarker")
        bands = probe.items("peckRangeBand")
        summary = probe.item("measureStripSummary")
        return {"fiche (total)": total.property("text") if total else None,
                "frise : marqueurs": len(strip), "frise : bandes": len(bands),
                "frise : résumé": summary.property("text") if summary else None,
                "registre": [r.get("logos") for r in registry_rows()],
                "registre (résumés)": [r.get("resume_evenements") for r in registry_rows()],
                "registre (logos visibles)": [r.get("logos_visibles") for r in registry_rows()],
                "Sessions.selectedEventCount": int(S.selectedEventCount)}

    def step3():
        log.step = 3
        yield from open_saved_fish(0)
        kinds = {"ponctuels": [dict(t) for t in (data.pointEventTypes or [])],
                 "durées": [dict(t) for t in (data.durationEventTypes or [])]}
        log.check(3, "types d'événements proposés", None,
                  {k: [(t.get("key"), t.get("label"), t.get("shortcut")) for t in v] for k, v in kinds.items()})
        peck = next((t for t in kinds["ponctuels"] if "ouch" in str(t.get("label", "")).lower()), None)
        graze = next((t for t in kinds["durées"] if "brout" in str(t.get("label", "")).lower()), None)
        chip = probe.item(f"instantChip_{peck['key']}") if peck else None
        t0 = time.perf_counter()
        click(chip, f"« {peck.get('label') if peck else 'Bouchée'} » (instant)")
        yield 1500
        log.check(3, "bouchée posée sur le poisson 1, sans suivi",
                  int(data.selectedFishEventTotal) == 1,
                  {"ms": round((time.perf_counter() - t0) * 1000), **event_surfaces("bouchee"),
                   "image": int(measure.leftAbsFrame), "statut": data.statusText})
        if graze is not None:
            click(probe.item(f"durationTypeChip_{graze['key']}"), f"type de durée « {graze.get('label')} »")
            yield 500
        click(probe.item("durationStartChip"), "Début (broutage)")
        yield 1000
        start = int(measure.leftAbsFrame)
        yield from jump_to("7:37")
        click(probe.item("durationEndChip"), "Fin (broutage)")
        yield 1500
        log.check(3, "broutage du début à la fin sur le poisson 1",
                  int(data.selectedFishEventTotal) == 2,
                  {"début": start, "fin": int(measure.leftAbsFrame), **event_surfaces("broutage"),
                   "statut": data.statusText})
        memo["events_fish1"] = int(data.selectedFishEventTotal)
        grab("03a-evenements-poisson1")
        yield from shots("03b-mesure-fiche-evenements")
        # Suivi sur le poisson 2 (design/retours-terrain-2026-10/24-suivi-rapide.md).
        # Exigence : une vraie piste, SUIVI_MIN_IMAGES images au moins avec un
        # cadre chacune, calculée en moins de SUIVI_MAX_S secondes. Deux
        # passages : un long, où le chirurgien passe derrière un voisin (le
        # suivi doit décrocher net et le dire, puis s'annuler), et un court,
        # qui doit aller au bout et rattacher la piste au poisson.
        def track_images() -> int:
            tracker = getattr(fish, "_tracker", None)
            ext = int(getattr(fish, "_assist_track_external_id", -1))
            if tracker is None or ext < 0:
                return 0
            return sum(1 for boxes in list(tracker._frame_tracks.values())
                       if any(int(b.get("track_id", -2)) == ext for b in boxes))

        def follow_sheet(tag: str, start: int):
            """Planche de contrôle à regarder : l'image rectifiée que suit le
            moteur, cadre gardé dessiné, toutes les SUIVI_PLANCHE_PAS images."""
            import cv2
            import numpy as np
            tracker = getattr(fish, "_tracker", None)
            ext = int(getattr(fish, "_assist_track_external_id", -1))
            if tracker is None or ext < 0:
                return None
            kept = {int(f): b for f, boxes in list(tracker._frame_tracks.items())
                    for b in boxes if int(b.get("track_id", -2)) == ext}
            if not kept:
                return None
            cap = cv2.VideoCapture(str(tracker._video_path))
            tiles = []
            try:
                for f in range(start, max(kept) + 1, SUIVI_PLANCHE_PAS):
                    cap.set(cv2.CAP_PROP_POS_FRAMES, f)
                    ok, img = cap.read()
                    if not ok:
                        break
                    img = tracker._transform(img) if tracker._transform else img
                    box = kept.get(f)
                    ref = box or kept[max(k for k in kept if k <= f)]
                    cx = int((float(ref["x1"]) + float(ref["x2"])) / 2)
                    cy = int((float(ref["y1"]) + float(ref["y2"])) / 2)
                    if box is not None:
                        cv2.rectangle(img, (int(box["x1"]), int(box["y1"])),
                                      (int(box["x2"]), int(box["y2"])), (0, 0, 255), 2)
                    h, w = img.shape[:2]
                    x0 = min(max(0, cx - SUIVI_PLANCHE_COTE), w - 2 * SUIVI_PLANCHE_COTE)
                    y0 = min(max(0, cy - SUIVI_PLANCHE_COTE), h - 2 * SUIVI_PLANCHE_COTE)
                    tile = img[y0:y0 + 2 * SUIVI_PLANCHE_COTE, x0:x0 + 2 * SUIVI_PLANCHE_COTE].copy()
                    cv2.putText(tile, str(f) + ("" if box is not None else " sans cadre"), (6, 22),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
                    tiles.append(tile)
            finally:
                cap.release()
            rows = [np.hstack(tiles[i:i + 6] + [np.zeros_like(tiles[0])] * (6 - len(tiles[i:i + 6])))
                    for i in range(0, len(tiles), 6)]
            path = out / f"{tag}9-suivi-controle.jpg"
            cv2.imwrite(str(path), np.vstack(rows))
            log.check(3, f"planche de contrôle du suivi (à regarder) : {path.name}", None,
                      {"images gardées": len(kept), "de": start, "à": max(kept)})
            return path

        def follow_pass(tag: str, fin: str, width: int):
            yield from jump_to(FISH_PLAN[1]["temps"])
            yield from open_saved_fish(1)
            if not fish.trackFollowActive:
                click(probe.item("followToggleLink"), "Suivre le poisson : Lancer")
                yield 800
            click(probe.item("trackFollowInButton"), "Début du suivi")
            yield 1200
            start = int(measure.leftAbsFrame)
            yield from jump_to(fin)
            if win.width() != width:
                resize(width, SIZES[0][1] if width == SIZES[0][0] else WORK_SIZE[1])
                yield 1500
            t0 = time.perf_counter()
            click(probe.item("trackFollowOutButton"), "Fin du suivi")
            # Pendant le suivi : capturé aussitôt, le calcul va vite.
            grab(f"{tag}0-suivi-pendant-{width}")
            yield (lambda: not fish.busy, SUIVI_MAX_S * 1000, "fin du calcul de suivi")
            seconds = round(time.perf_counter() - t0, 1)
            yield 1500
            images = track_images()
            grab(f"{tag}9-suivi-fin-{width}")
            follow_sheet(tag, start)
            log.check(3, f"suivi du poisson 2 jusqu'à {fin} : {SUIVI_MIN_IMAGES} images au moins "
                      f"avec un cadre, en moins de {SUIVI_MAX_S} s",
                      images >= SUIVI_MIN_IMAGES and seconds < SUIVI_MAX_S,
                      {"de": start, "images avec un cadre": images, "durée (s)": seconds,
                       "perdu": bool(fish.assistWaiting), "message": fish.assistMessage,
                       "piste": data.selectedTrackDbId, "statut": data.statusText,
                       **event_surfaces("suivi"),
                       "Sessions.selectedTrackCount": int(S.selectedTrackCount)})
            if win.width() != WORK_SIZE[0]:
                resize(*WORK_SIZE)
                yield 1500
            return start, images

        yield from follow_pass("03c", SUIVI_FIN_LONG, WORK_SIZE[0])
        if fish.assistWaiting:
            message = str(fish.assistMessage)
            log.check(3, "décrochage dit : « Poisson perdu à … : replacez le cadre pour continuer. »",
                      message.startswith("Poisson perdu à ")
                      and message.endswith(": replacez le cadre pour continuer.")
                      and int(fish.followLostFrame) > 0,
                      {"message": message, "image": int(fish.followLostFrame),
                       "image affichée": int(measure.leftAbsFrame)})
            # Le bandeau du suivi dit la perte en entier, boutons dedans,
            # à chaque largeur (à 1366 la phrase était réduite à rien).
            from PySide6.QtCore import QRectF
            from PySide6.QtQuick import QQuickItem
            for w, h in SIZES:
                if w == WIDE_WIDTH:
                    continue
                resize(w, h)
                yield 1500
                banner = probe.item("measureFollowBanner")
                label = banner.childItems()[0].childItems()[0] if banner is not None else None
                outside = [b.property("text") for b in (banner.findChildren(QQuickItem) if banner else [])
                           if b.isVisible() and b.property("text") and b is not label
                           and b.mapRectToItem(banner, QRectF(0, 0, b.width(), b.height())).bottom()
                           > banner.height() + 1]
                log.check(3, f"bandeau de perte lisible à {w} : phrase entière, boutons dedans",
                          label is not None and label.property("text") == message
                          and label.width() > 0 and not label.property("truncated") and not outside,
                          {"bandeau": [round(banner.width()), round(banner.height())] if banner else None,
                           "phrase (largeur)": round(label.width()) if label else None,
                           "hors du bandeau": outside})
            yield from shots("03c1-suivi-perdu")
        else:
            log.check(3, "suivi long allé au bout sans décrocher", None,
                      {"piste": data.selectedTrackDbId, "statut": data.statusText})
        if fish.trackFollowActive:
            # Après une perte : annuler rend la main, puis un passage court
            # doit aller au bout. Sans perte, la piste est déjà rattachée.
            click(probe.item("trackFollowCancelButton"), "Annuler le suivi")
            yield (lambda: not fish.trackFollowActive and not fish.busy, 5000, "suivi annulé")
            log.check(3, "suivi annulé : la fiche rend la main", not fish.trackFollowActive and not fish.busy,
                      {"statut": data.statusText, "message": fish.grazingWorkflowMessage})
            yield from follow_pass("03c2", SUIVI_FIN_COURT, SIZES[0][0])
        # Une piste doit exister vraiment (jeu par profil du 07/12/2026 : le
        # suivi échouait faute du module « lap » et l'étape restait verte).
        # Pistes de la session lues en base : `Sessions.selectedTrackCount`
        # n'est relu qu'à l'ouverture de la page Sessions.
        import fish_annotate as fa
        session_row = next((r for r in fa.list_sessions_v2()
                            if str(r.get("session_id", "")) == str(S.selectedId)), {})
        tracks_in_db = int(session_row.get("track_count", 0) or 0)
        track_ok = bool(str(data.selectedTrackDbId or "")) and not fish.trackFollowActive             and str(fish.grazingWorkflowState) == "success" and tracks_in_db > 0
        log.check(3, "suivi du poisson 2 allé au bout : piste rattachée et enregistrée", track_ok,
                  {"piste": data.selectedTrackDbId, "suivi": str(fish.grazingWorkflowState),
                   "message": fish.grazingWorkflowMessage, "pistes de la session en base": tracks_in_db,
                   "Sessions.selectedTrackCount": int(S.selectedTrackCount)})
        grab("03c-suivi-poisson2")
        key(Qt.Key.Key_Escape, "Échap (fermer la fiche)")
        yield 1000
        rows = registry_rows()
        logos = sum(len(r.get("logos") or []) for r in rows)
        log.check(3, "registre sous les vidéos : logos dans la colonne Événements", logos > 0,
                  rows)
        grab("03d-registre")

    # ── Étape 4 : bilan ──────────────────────────────────────────────────
    def step4():
        log.step = 4
        goto(7)
        yield 1200
        click(probe.item("tabReport"), "onglet Bilan")
        yield 800
        yield (lambda: not S.reportLoading, 30000, "bilan calculé")
        yield 1500
        rep = S.report
        rep = rep.toVariant() if hasattr(rep, "toVariant") else rep
        rep = dict(rep or {})
        fishes = [dict(f) for f in (rep.get("fish") or [])]
        memo["report_fish"] = fishes
        ai = probe.item("reportAiLine")
        tiles = {name: texts_under(probe.item(name), 4) if probe.item(name) else None
                 for name in ("tileFish", "tileSpecies", "tileMedian", "tileEvents")}
        log.check(4, "bilan : tuiles", None, tiles)
        # Longueur douteuse (gardée quand même) : marquée, comptée à part,
        # hors des statistiques par défaut.
        from src.annodb.measurement_doubt import PLAUSIBLE_LENGTH_MM

        doubtful = [f for f in fishes if f.get("length_doubtful")]
        hist = dict(rep.get("histogram") or {})
        bins = list(hist.get("bins") or [])
        top = PLAUSIBLE_LENGTH_MM[1] + int(hist.get("bin_mm") or 0)
        # Lot S2 : le doute se dit une seule fois dans le bilan, sur la carte
        # Longueurs (avec « Inclure ») ; ni les tuiles ni le tableau des
        # espèces ne le répètent.
        note = " ".join(str(t) for t in (tiles.get("tileMedian") or []))
        said = [str(it.property("text")) for it in probe.tree()
                if it.isVisible() and it.metaObject().indexOfProperty("text") >= 0
                and "douteuse" in str(it.property("text") or "")
                and it.objectName() not in ("fishLength",)]
        line = probe.item("lengthDoubtText")
        log.check(4, "bilan : longueur douteuse marquée, dite une seule fois (carte Longueurs), hors statistiques",
                  int(rep.get("doubtful_length_count") or 0) == len(doubtful)
                  and (not doubtful or (line is not None and "douteuse" in str(line.property("text"))
                                        and "douteuse" not in note and len(said) == 1
                                        and probe.item("lengthDoubtToggle") is not None
                                        and all(b["end"] <= top for b in bins))),
                  {"douteuses": [(f.get("length_mm"), f.get("length_doubt_confirmed")) for f in doubtful],
                   "dit à l'écran": said,
                   "médiane (hors douteuses)": rep.get("median_length_mm"),
                   "médiane (avec)": (rep.get("with_doubtful") or {}).get("median_length_mm"),
                   "histogramme": [bins[0]["start"], bins[-1]["end"]] if bins else None})
        # Recette juste : au moins deux longueurs plausibles, non douteuses,
        # et une vraie médiane au bilan.
        plausible = [f for f in fishes if f.get("measured") and not f.get("length_doubtful")
                     and PLAUSIBLE_LENGTH_MM[0] <= float(f.get("length_mm") or 0) <= PLAUSIBLE_LENGTH_MM[1]]
        log.check(4, "bilan : deux longueurs plausibles non douteuses et une vraie médiane",
                  len(plausible) >= 2 and rep.get("median_length_mm") is not None,
                  {"longueurs non douteuses (mm)": [f.get("length_mm") for f in plausible],
                   "médiane (mm)": rep.get("median_length_mm"),
                   "tuile médiane": tiles.get("tileMedian")})
        notice_clear(4, "bilan")
        # Lot R : les pastilles « IA de ce poste » ne sont plus au bilan (rail
        # de Mesure seulement), ni les tuiles qui répétaient un compte.
        log.check(4, "bilan : ni pastilles IA, ni tuiles en double",
                  ai is None and probe.item("tileMeasured") is None and probe.item("tileTakes") is None,
                  {"pastilles IA": ai is not None})
        log.check(4, "bilan : poissons", len(fishes) == len(FISH_PLAN),
                  [{k: f.get(k) for k in ("ann_id", "take_label", "frame_abs", "time_text", "species",
                                         "length_mm", "events", "event_count") if k in f} for f in fishes])
        cards = [texts_under(c, 6) for c in probe.items("sessionCard")]
        log.check(4, "liste des sessions : ce que dit la carte", None, cards)
        yield from shots("04a-bilan")
        # « Inclure » remet les longueurs douteuses dans les statistiques,
        # « Exclure » les en retire ; la liste les marque, raison au survol.
        toggle = probe.item("lengthDoubtToggle")
        if toggle is not None:
            median_before = texts_under(probe.item("tileMedian"), 4)
            click(toggle, f"« {toggle.property('text')} » (longueurs douteuses)")
            yield 1000
            median_with = texts_under(probe.item("tileMedian"), 4)
            hist = probe.item("lengthHistogram")
            grab("04d-bilan-douteuses-incluses")
            log.check(4, "bilan : « Inclure » remet les longueurs douteuses dans les statistiques",
                      median_with != median_before and hist is not None,
                      {"médiane avant": median_before, "médiane avec": median_with,
                       "bouton": toggle.property("text")})
            click(toggle, f"« {toggle.property('text')} » (longueurs douteuses)")
            yield 1000
        doubtful_cells = [c for c in probe.items("fishLength") if c.property("doubtful")]
        if doubtful_cells:
            cell = doubtful_cells[0]
            probe.scroll_into_view(cell)
            yield 600
            act("survol : longueur douteuse de la liste", QTest.mouseMove, win, probe.center(cell))
            yield 1200
            log.check(4, "bilan : la longueur douteuse, en alerte, dit sa raison au survol",
                      bool(cell.property("doubtNote")),
                      {"longueur": cell.property("text"), "infobulle": cell.property("doubtNote")})
            grab("04c-bilan-poissons-survol")
            yield from shots("04c-bilan-poissons")
        target = memo.get("ann0", "")
        row = next((f for f in fishes if str(f.get("ann_id")) == target), fishes[0] if fishes else None)
        # Lot R : le clic sur la ligne ouvre le poisson dans la vidéo.
        buttons = probe.items("fishRow")
        btn = None
        for b in buttons:
            md = b.property("modelData")
            md = md.toVariant() if hasattr(md, "toVariant") else md
            if md and row and str(dict(md).get("ann_id")) == str(row.get("ann_id")):
                btn = b
        if btn is None and buttons:
            btn = buttons[0]
        t0 = time.perf_counter()
        click(btn, "ligne du poisson 1 (ouvrir dans la vidéo)")
        yield (lambda: page() == 4 and str(data.selectedAnnId) == str(row.get("ann_id") if row else ""), 20000, "bilan -> Mesure sur le poisson choisi")
        yield 2500
        log.check(4, "bilan -> Mesure : la bonne prise, la bonne image, le poisson choisi",
                  bool(row) and page() == 4 and int(measure.leftAbsFrame) == int(row.get("frame_abs") or -1)
                  and str(data.selectedAnnId) == str(row.get("ann_id")),
                  {"page": page(), "image": int(measure.leftAbsFrame),
                   "attendu": row.get("frame_abs") if row else None, "poisson": data.selectedAnnId,
                   "ms": round((time.perf_counter() - t0) * 1000),
                   "vidéo": Path(measure.leftVideo or "").name})
        grab("04b-bilan-vers-video")
        key(Qt.Key.Key_Escape, "Échap (fermer la fiche)")
        yield 600

    # ── Étape 5 : exports ────────────────────────────────────────────────
    def inspect_export(directory: Path) -> dict:
        info: dict = {"dossier": str(directory), "accent": "é" in str(directory),
                      "fichiers": {}, "csv": {}, "coco": {}, "yolo": {}, "lisez_moi": {}}
        if not directory.is_dir():
            info["absent"] = True
            return info
        for f in sorted(directory.rglob("*")):
            if f.is_file():
                rel = f.relative_to(directory).as_posix()
                info["fichiers"][rel] = f.stat().st_size
        for f in sorted(directory.rglob("*.csv")):
            with f.open(encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
            info["csv"][f.relative_to(directory).as_posix()] = {
                "lignes": len(rows), "colonnes": list(rows[0].keys())[:40] if rows else [],
                "exemple": rows[0] if rows else None}
        for f in sorted(directory.rglob("*.json")):
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                info["coco"][f.relative_to(directory).as_posix()] = f"illisible : {exc}"
                continue
            if isinstance(doc, dict) and ("images" in doc or "annotations" in doc or "videos" in doc):
                missing = 0
                for im in doc.get("images") or []:
                    name = im.get("file_name") or ""
                    if name and not any((p / name).is_file() for p in (f.parent, f.parent / "images", directory)):
                        missing += 1
                info["coco"][f.relative_to(directory).as_posix()] = {
                    "images": len(doc.get("images") or []),
                    "annotations": len(doc.get("annotations") or []),
                    "categories": [c.get("name") for c in doc.get("categories") or []],
                    "videos": len(doc.get("videos") or []),
                    "tracks": len(doc.get("tracks") or []),
                    "images introuvables à côté": missing}
            elif f.name == "export_report.json":
                info.setdefault("rapports", {})[f.relative_to(directory).as_posix()] = doc
        for f in sorted(directory.rglob("data.yaml")):
            root = f.parent
            splits = {}
            for split in ("train", "val", "test"):
                imgs = list((root / "images" / split).glob("*")) if (root / "images" / split).is_dir() else []
                labs = list((root / "labels" / split).glob("*.txt")) if (root / "labels" / split).is_dir() else []
                boxes = sum(len([ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]) for p in labs)
                splits[split] = {"images": len(imgs), "étiquettes": len(labs), "cadres": boxes}
            info["yolo"][f.relative_to(directory).as_posix()] = {
                "data.yaml": f.read_text(encoding="utf-8")[:800], "splits": splits}
        for f in sorted(directory.rglob("*")):
            if f.is_file() and ("lisez" in f.name.lower() or "readme" in f.name.lower()):
                info["lisez_moi"][f.relative_to(directory).as_posix()] = f.read_text(
                    encoding="utf-8", errors="replace")[:4000]
        return info

    def run_export(fmt: str, label: str):
        choice = probe.item(f"exportChoice_{fmt}")
        click(choice, f"format « {label} »")
        yield 600
        if pro.sessionExportFormat != fmt:
            log.check(5, f"le clic sur « {label} » ne choisit pas le format", False, pro.sessionExportFormat)
            pro.sessionExportFormat = fmt
        btn = probe.item("sessionExportButton")
        usable = btn is not None and bool(btn.property("requires"))
        log.check(5, f"bouton d'export ({label})", usable,
                  {"texte": btn.property("text") if btn else None,
                   "raison": btn.property("disabledReason") if btn else None})
        if not usable:
            grab(f"05-export-{fmt}-grise")
            return {"désactivé": btn.property("disabledReason") if btn else "absent",
                    "csv": {}, "coco": {}, "yolo": {}, "lisez_moi": {}}
        t0 = time.perf_counter()
        click(btn, f"Exporter ({label})")
        yield 800
        yield (lambda: not pro.busy, 600000, "fin de l'export")
        yield 2000
        last = pro.lastExport
        last = dict(last.toVariant() if hasattr(last, "toVariant") else (last or {}))
        raw_dir = str(last.get("directory") or "")
        directory = Path(raw_dir) if raw_dir else data_root / "aucun-dossier-rendu"
        info = inspect_export(directory)
        info["etat"] = last
        info["secondes"] = round(time.perf_counter() - t0, 1)
        dialog = probe.obj("sessionExportSuccessDialog")
        info["fenêtre de fin"] = bool(dialog is not None and dialog.property("opened"))
        if info["fenêtre de fin"]:
            info["fenêtre de fin : textes"] = texts_under(dialog.property("contentItem"), 20) \
                if dialog.property("contentItem") else None
        grab(f"05-export-{fmt}")
        notice_clear(5, f"export {label}")
        log.check(5, f"export {label}", str(last.get("state")) not in ("error", "") and directory.is_dir()
                  and data_root.resolve() in directory.resolve().parents, info)
        close = probe.item("sessionExportCloseButton")
        if close is not None:
            click(close, "Fermer (fin d'export)")
            yield 600
        return info

    def step5():
        log.step = 5
        goto(5)
        yield 2000
        tabs_bar = [texts_under(it, 8) for it in probe.items("dataSubTabBar")]
        log.check(5, "page Données", page() == 5, {"sous-onglets": tabs_bar})
        metrics = {"Prises": int(S.selectedPairCount), "Poissons": int(S.selectedObservationCount),
                   "Mesures": int(S.selectedMeasurementCount), "Pistes": int(S.selectedTrackCount),
                   "Événements": int(S.selectedEventCount)}
        log.check(5, "Données : bilan de la session", None, metrics)
        memo["data_metrics"] = metrics
        yield from shots("05a-donnees")
        res = {}
        for fmt, label in (("csv", "Tableaux (CSV)"), ("coco", "Images des poissons (COCO + YOLO)"),
                           ("tracking", "Images du suivi (COCO-VID)")):
            res[fmt] = yield from run_export(fmt, label)
        memo["exports"] = res
        # Ce que disent les fichiers.
        csvs = res["csv"]["csv"]
        fish_csv = {k: v["lignes"] for k, v in csvs.items()}
        log.check(5, "CSV : lignes par fichier", None, fish_csv)
        for fmt in ("coco", "tracking"):
            yolo = res[fmt]["yolo"]
            coco = res[fmt]["coco"]
            log.check(5, f"{fmt} : COCO", bool(coco), coco)
            if fmt == "coco":
                # Validation non vide quand le jeu le permet ; sinon (ici : une
                # seule image utilisable par YOLO, l'autre porte un poisson non
                # identifié) le manque est dit à la fin de l'export et dans le
                # LISEZ-MOI, avec sa raison et le geste qui le comble.
                val = sum(s["splits"]["val"]["images"] for s in yolo.values()) if yolo else 0
                usable = sum(sp["images"] for s in yolo.values() for sp in s["splits"].values()) if yolo else 0
                end = " ".join(res[fmt].get("fenêtre de fin : textes") or [])
                readme = " ".join(res[fmt]["lisez_moi"].values())
                said = all("validation" in t and "vide" in t and "annotez davantage" in t for t in (end, readme))
                log.check(5, "YOLO : validation non vide, ou son manque dit (fin d'export et LISEZ-MOI)",
                          val > 0 or (usable < 3 and said),
                          {"découpage": {k: v["splits"] for k, v in yolo.items()} if yolo else "aucun data.yaml",
                           "images YOLO": usable, "fin d'export": end[:600],
                           "dit dans le LISEZ-MOI": "validation" in readme and "vide" in readme})
            log.check(5, f"{fmt} : LISEZ-MOI", bool(res[fmt]["lisez_moi"]),
                      list(res[fmt]["lisez_moi"].keys()))

    # ── Étape 6 : changer de prise, revenir, fermer ──────────────────────
    def snapshot() -> dict:
        rep = S.report
        rep = dict(rep.toVariant() if hasattr(rep, "toVariant") else (rep or {}))
        return {
            "session": S.selectedId, "nom": S.selectedName, "sessions": int(S.sessionCount),
            "prises": [(dict(t).get("label"), dict(t).get("statusLabel")) for t in (S.selectedTakes or [])],
            "calibration": bool(dict(S.selectedCalibration or {}).get("calibrated")),
            "poissons": int(S.selectedObservationCount), "mesures": int(S.selectedMeasurementCount),
            "evenements": int(S.selectedEventCount), "pistes": int(S.selectedTrackCount),
            "registre_total": int(data.registryTotalCount),
        }

    def step6():
        log.step = 6
        goto(4)
        yield 1500
        before = snapshot()
        # Le registre de la prise 1, lu sur la prise 1 : la colonne Temps dit
        # « autre prise » pour les poissons de l'autre (comparer à vue égale).
        yield from open_take(0)
        yield from ensure_registry()
        rows1 = registry_rows()
        for idx in (1, 0):
            yield from open_take(idx)
            rows = registry_rows()
            log.check(6, f"{memo['takes'][idx]['label']} : registre de la prise", None,
                      [r["textes"] for r in rows])
            # Lot G : la résolution n'est plus un message, seulement le détail
            # derrière le « i » de Mesure (prise 1, filmée en 16:9).
            shown = probe.item("noticeText")
            shown = str(shown.property("text")) if shown is not None else ""
            detail = str(measure.resolutionDetail or "")
            log.check(6, f"{memo['takes'][idx]['label']} : aucun message de résolution, le détail derrière le « i »",
                      "résolution" not in shown.lower() and probe.item("measureResolutionBanner") is None
                      and bool(detail) == (idx == 0),
                      {"message affiché": shown, "détail": detail})
        rows_back = registry_rows()
        log.check(6, "retour sur la prise 1 : même registre", [r["textes"] for r in rows_back] ==
                  [r["textes"] for r in rows1], {"avant": [r["textes"] for r in rows1],
                                                  "après": [r["textes"] for r in rows_back]})
        after = snapshot()
        log.check(6, "changer de prise puis revenir : rien ne bouge", before == after,
                  {"avant": before, "après": after})
        state_file.write_text(json.dumps(after, ensure_ascii=False, indent=1), encoding="utf-8")
        yield 300

    # ── Relance ──────────────────────────────────────────────────────────
    def relance():
        log.step = 6
        yield 3000
        grab("06a-relance-arrivee")
        before = json.loads(state_file.read_text(encoding="utf-8")) if state_file.is_file() else {}
        goto(7)
        yield 2000
        now = snapshot()
        for k in before:
            log.check(6, f"après relance : {k}", json.loads(json.dumps(now.get(k))) == before.get(k),
                      {"lu": now.get(k), "avant": before.get(k)})
        click(probe.item("tabReport"), "onglet Bilan")
        yield (lambda: not S.reportLoading, 30000, "bilan calculé")
        yield 1500
        yield from shots("06b-relance-bilan")
        goto(4)
        yield 2500
        yield (lambda: int(measure.frameCount) > 0, 30000, "une vidéo ouverte en Mesure")
        yield 2000
        frames_probe("relance, arrivée en Mesure")
        yield from ensure_registry()
        log.check(6, "après relance : Mesure", None,
                  {"vidéo": Path(measure.leftVideo or "").name, "registre": [r["textes"] for r in registry_rows()]})
        # La frise du poisson ouvert : pourquoi elle ne se voit pas.
        with_events = next((r for r in probe.items("denseRegistryRow") if r.property("eventSummary")), None)
        if with_events is not None:
            click(with_events, "ligne du registre du poisson à événements")
            yield (lambda: bool(data.selectedAnnId), 5000, "poisson choisi dans le registre")
            yield 1500
            diag = {"Data.selectedFishEventTotal": int(data.selectedFishEventTotal),
                    "marqueurs (Data)": len(data.selectedFishEventMarkers or [])}
            for name in ("measureSecondaryStrip", "peckStripRow", "measurePeckStrip"):
                for it in probe.items(name, visible=False):
                    hidden, parent = None, it.parentItem()
                    while parent is not None:
                        if not parent.property("visible"):
                            hidden = f"{parent.metaObject().className()} « {parent.objectName()} »"
                        parent = parent.parentItem()
                    diag[name] = {"visible (propriété)": it.property("visible"), "affiché": it.isVisible(),
                                  "taille": [round(it.width()), round(it.height())],
                                  "ancêtre caché le plus haut": hidden}
            log.check(6, "frise du poisson ouvert à l'écran", bool(probe.items("peckMarker")), diag)
            grab("06c0-relance-frise")
            key(Qt.Key.Key_Escape, "Échap")
            yield 600
        yield from shots("06c-relance-mesure")
        goto(5)
        yield 2000
        yield from shots("06d-relance-donnees")
        notice_clear(6, "Données après relance")
        if "ai" not in memo:
            yield from ai_available()
        yield from poisson_en_cours()

    # ── Poisson en cours : encadrer un autre ne perd rien ────────────────
    # Point 1 de l'équipe « poisson en cours » (29/11) : tracer le cadre
    # d'un poisson pendant qu'un autre, mesuré, n'est pas enregistré ne
    # doit rien perdre. Joué en dernier (fin de la relance) : un poisson
    # gardé en route ne fausse aucun compte des étapes précédentes.
    EN_COURS = {
        "temps": "7:35",
        "x": {"cadre": (1450, 430, 1650, 530),
              "gauche": ((1470, 480), (1630, 485)), "droite": ((1170, 480), (1330, 485))},
        "y": {"cadre": (1000, 420, 1160, 520)},
    }

    def poisson_en_cours():
        log.step = 7
        goto(4)
        yield 1500
        yield from open_take(0)
        yield from jump_to(EN_COURS["temps"])
        if data.draftActive or data.selectedAnnId:
            key(Qt.Key.Key_Escape, "Échap (rien d'ouvert avant l'essai)")
            yield 800
        before_rows = int(data.registryCount)
        x1, y1, x2, y2 = EN_COURS["x"]["cadre"]
        drag(img_pt("gauche", x1, y1), img_pt("gauche", x2, y2), "cadre du poisson X (gauche)")
        yield (lambda: bool(data.draftActive), 5000, "fiche du poisson ouverte")
        if not data.draftActive:
            log.check(7, "poisson X : la fiche ne s'ouvre pas, essai impossible", None,
                      {"statut": data.statusText})
            return
        for side in ("gauche", "droite"):
            for label, (px, py) in zip(("A", "B"), EN_COURS["x"][side]):
                click_at(img_pt(side, px, py), f"point {label} vue {side} (poisson X)")
                yield 700
        yield 1500

        def fiche_mm() -> float:
            return round(float(data.editMeasurementMm or measure.distanceMm or 0), 1)

        def box_of(index: int):
            boxes = [dict(b) for b in (fish.overlayBoxes or [])]
            if not 0 <= index < len(boxes):
                return None
            return [round(float(boxes[index].get(k, 0))) for k in ("x1", "y1", "x2", "y2")]

        x_index = int(data.selectedBoxIndex)
        draft = {"mm": fiche_mm(), "points": points(), "lignes": int(data.registryCount),
                 "cadre": box_of(x_index), "index du cadre": x_index}
        grab("07a-poisson-x-en-cours")
        t0 = time.perf_counter()
        x1, y1, x2, y2 = EN_COURS["y"]["cadre"]
        drag(img_pt("gauche", x1, y1), img_pt("gauche", x2, y2),
             "cadre du poisson Y pendant que X n'est pas enregistré")
        yield 2500
        yield from ensure_registry()
        rows = registry_rows()
        fiche = probe.item("fishWorkflowPanel")
        confirm = probe.obj("appConfirmDialog")
        asked = bool(confirm is not None and confirm.property("opened"))
        # Gardé dans la fiche : la fiche ouverte est toujours celle de X (son
        # cadre), avec sa longueur et ses points.
        kept_in_fiche = (bool(data.draftActive)
                         and int(data.selectedBoxIndex) == x_index
                         and box_of(x_index) == draft["cadre"]
                         and abs(fiche_mm() - draft["mm"]) < 0.2
                         and points() == draft["points"])
        mm_text = f"{draft['mm']:.1f}".replace(".", ",")
        saved = int(data.registryCount) > before_rows and any(
            mm_text in " ".join(r.get("textes") or []).replace(" ", "").replace(" ", "")
            for r in rows)
        grab("07b-poisson-y-encadre")
        log.check(7, "encadrer un poisson pendant qu'un autre n'est pas enregistré ne perd rien",
                  kept_in_fiche or saved or asked,
                  {"poisson X avant": draft, "fiche ouverte": bool(data.draftActive),
                   "longueur de la fiche": fiche_mm(),
                   "cadre choisi": int(data.selectedBoxIndex), "cadre de X": box_of(x_index),
                   "cadres sur la prise": len(fish.overlayBoxes or []),
                   "points": points(), "X gardé dans la fiche": kept_in_fiche,
                   "X enregistré": saved, "question posée": asked,
                   "lignes du registre": int(data.registryCount),
                   "messages": notices_since(t0), "statut": data.statusText,
                   "fiche": texts_under(fiche, 16) if fiche is not None else None})
        if asked:
            key(Qt.Key.Key_Escape, "Échap (question)")
            yield 600
        yield from detection_fiche_ouverte()

    def detection_fiche_ouverte():
        """Le poisson 1, pointé comme à l'étape 2 mais cadres de l'IA
        affichés : la fiche doit rester ouverte, puis survivre à une
        nouvelle détection."""
        if not memo.get("ai", {}).get("detection"):
            return
        plan = FISH_PLAN[0]
        # Le poisson X de l'essai précédent est mesuré, pas enregistré : la
        # fiche a posé sa question (« Enregistrer, Abandonner ou Annuler ») au
        # cadre du poisson Y, et l'autre prise refuse de s'ouvrir tant qu'il
        # est là (message à l'appui). Échap répondrait « Annuler » et le
        # garderait. Il a servi : on l'abandonne par le bouton de la fiche,
        # sinon par « Fermer la fiche sans enregistrer ».
        ask = probe.item("leaveAskBlock")
        how = None
        if ask is not None:
            grab("07b2-poisson-x-question")
            click(probe.item("leaveDiscardButton"), "« Abandonner » (poisson X, essai fini)")
            how = "Abandonner"
            yield 1000
        if data.draftActive:
            click(probe.item("clearSelectionButton"), "« Fermer la fiche sans enregistrer » (poisson X)")
            how = how or "Fermer la fiche sans enregistrer"
            yield 1000
        if data.selectedAnnId:
            key(Qt.Key.Key_Escape, "Échap (rien de choisi avant l'essai)")
            yield 800
        log.check(7, "avant l'essai suivant : la fiche du poisson X est fermée (question de la fiche répondue)",
                  not data.draftActive,
                  {"question posée": ask is not None, "geste": how, "fiche": bool(data.draftActive),
                   "statut": str(data.statusText)})
        if not bool(fish.fishIaEnabled):
            slot("Fish.fishIaEnabled = True (menu « IA »)", setattr, fish, "fishIaEnabled", True)
            yield 500
        yield from open_take(plan["prise"])
        yield from jump_to(plan["temps"])
        yield from timed_detection("avant de pointer, cadres de l'IA affichés")
        x1, y1, x2, y2 = plan["cadre"]
        drag(img_pt(plan["choix"], x1, y1), img_pt(plan["choix"], x2, y2), "cadre du poisson 1 (IA affichée)")
        yield (lambda: bool(data.draftActive), 5000, "fiche du poisson ouverte")
        lost_at = "" if data.draftActive else "cadre"
        for side in ("gauche", "droite"):
            for label, (px, py) in zip(("A", "B"), plan[side]):
                click_at(img_pt(side, px, py), f"point {label} vue {side} (IA affichée)")
                yield 700
                if not lost_at and not data.draftActive:
                    lost_at = f"point {label} vue {side}"
        yield 1200
        grab("07c-pointage-ia-affichee")
        log.check(7, "cadres de l'IA affichés : pointer un poisson ne ferme pas sa fiche",
                  not lost_at, {"fermée au geste": lost_at or None, "statut": str(data.statusText),
                                "longueur": round(float(measure.distanceMm or 0), 1)})
        if data.draftActive:
            before = int(data.selectedBoxIndex)
            yield from timed_detection("fiche ouverte")
            yield 800
            grab("07d-detection-fiche-ouverte")
            log.check(7, "une détection qui arrive fiche ouverte ne ferme pas la fiche",
                      bool(data.draftActive) and int(data.selectedBoxIndex) >= 0,
                      {"cadre avant": before, "cadre après": int(data.selectedBoxIndex),
                       "fiche": bool(data.draftActive), "statut": str(fish.statusText)})

    # ── Étape 10 : la croix de retrait d'une prise mesurée (lot S) ─────────
    # « Mettre dans une nouvelle session » est parti. Une prise se retire
    # d'une croix sur sa ligne ; si elle porte des mesures, le refus le dit à
    # l'écran, sans confirmation, et rien ne bouge. Sans autre session où la
    # déplacer, la phrase s'arrête au refus (lot S2).
    def croix_de_retrait():
        def by_y(name: str) -> list:
            return sorted(probe.items(name), key=lambda it: probe.rect(it)[1])

        log.step = 10
        goto(7)
        yield 2000
        prep = probe.item("tabPreparation")
        if prep is not None:
            click(prep, "onglet « Préparation »")
            yield 1200
        before = [dict(t) for t in (S.selectedTakes or [])]
        measured = next((i for i, t in enumerate(before)
                         if int(t.get("measurementCount") or 0) + int(t.get("observationCount") or 0) > 0), None)
        crosses = by_y("takeRemoveButton")
        log.check(10, "Sessions : une croix par prise, une prise mesurée à essayer",
                  measured is not None and len(crosses) == len(before),
                  {"prises": [(t.get("label"), t.get("measurementCount")) for t in before], "croix": len(crosses)})
        if measured is None or len(crosses) != len(before):
            return
        label = str(before[measured].get("label"))
        probe.scroll_into_view(crosses[measured])
        yield 600
        t0 = time.perf_counter()
        click(crosses[measured], f"croix de la {label.lower()} (mesurée)")
        yield 1200
        said = notices_since(t0)
        refusal = next((m for m in said if "ne peut pas être retirée" in m), "")
        ask = probe.item("confirmTitle")
        other_sessions = len(S.moveTargets or [])
        log.check(10, "croix d'une prise mesurée : refus dit à l'écran, sans confirmation",
                  bool(refusal) and label.lower() in refusal.lower() and ask is None,
                  {"messages": said, "confirmation": ask.property("text") if ask is not None else None})
        log.check(10, "le refus ne renvoie au menu « … » que s'il existe une autre session",
                  bool(refusal) and (("menu" in refusal) == (other_sessions > 0))
                  and (other_sessions > 0 or refusal.rstrip().endswith("elle ne peut pas être retirée.")),
                  {"refus": refusal, "autres sessions": other_sessions,
                   "menu « … » visible": bool(by_y("takeMoreButton"))})
        after = [dict(t) for t in (S.selectedTakes or [])]
        log.check(10, "rien n'a bougé : mêmes prises, mêmes mesures",
                  [(t.get("pairId"), t.get("measurementCount")) for t in after]
                  == [(t.get("pairId"), t.get("measurementCount")) for t in before],
                  [(t.get("label"), t.get("measurementCount")) for t in after])
        yield from shots("10a-croix-refus")
        close = probe.item("noticeCloseButton")
        if close is not None:
            click(close, "fermer le message du refus")
            yield 600

    # ── Étape 8 : « Redémarrer » (Paramètres, Sauvegardes) ────────────────
    # Le seul bouton « Redémarrer maintenant » de l'application est celui
    # d'une restauration programmée. On sauvegarde, on programme la remise en
    # place de cette sauvegarde (les mêmes données), on redémarre : la
    # nouvelle instance (ce même script, relancé par l'application avec les
    # mêmes arguments) doit prendre le verrou des données malgré l'ancienne
    # qui se ferme, remettre la sauvegarde en place et rouvrir la session.
    storage = ctrl.storage()
    restart_marker = data_root / RESTART_MARKER
    move_marker = data_root / MOVE_MARKER

    def write_marker(path: Path, **fields) -> dict:
        state = _read_json(path)
        state.update(fields)
        _write_json(path, state)
        return state

    def open_settings(step: int):
        goto(7)
        yield 1500
        click(probe.item("sessionsStorageChange"), "« Changer » (dossier des données, page Sessions)")
        yield 1500
        log.check(step, "« Changer » (page Sessions) ouvre les Paramètres", page() == 8, {"page": page()})
        if page() != 8:
            slot("App.currentPage = 8", setattr, ctrl, "currentPage", 8)
            yield 1500

    def redemarrer():
        log.step = 8
        goto(7)
        yield 2000
        before = snapshot()
        yield from open_settings(8)
        n0 = len(storage.backups or [])
        paths0 = {str(dict(b).get("path")) for b in (storage.backups or [])}
        click(probe.item("backupNowButton"), "« Sauvegarder maintenant »")
        yield 800
        yield (lambda: not storage.busy and len(storage.backups or []) > n0, 120000, "sauvegarde terminée")
        yield 1500
        rows = [dict(b) for b in (storage.backups or [])]
        new = next((i for i, b in enumerate(rows) if str(b.get("path")) not in paths0), None)
        log.check(8, "« Sauvegarder maintenant » : une sauvegarde de plus, dite", new is not None,
                  {"message": storage.backupMessage, "sauvegardes": len(rows),
                   "nouvelle": rows[new].get("summary") if new is not None else None})
        if new is None:
            return
        lines = sorted(probe.items("backupRow"), key=lambda it: probe.rect(it)[1])
        line = lines[new] if new < len(lines) else None
        restore_btn = None
        if line is not None:
            # « Restaurer… » n'apparaît qu'au survol de la ligne.
            probe.scroll_into_view(line)
            yield 300
            act("survol : ligne de la sauvegarde", QTest.mouseMove, win, probe.center(line))
            yield 600
            restore_btn = next((it for it in _descendants(line) if it.objectName() == "backupRestoreButton"
                                and it.isVisible() and float(it.property("opacity") or 0) > 0.5), None)
        click(restore_btn, "« Restaurer… » de la sauvegarde faite")
        yield 900
        dialog = probe.obj("restoreDialog")
        opened = dialog is not None and bool(dialog.property("opened"))
        log.check(8, "« Restaurer… » : la confirmation dit la date, le contenu et la copie de sécurité", opened,
                  {"date": probe.item("restoreDialogDate").property("text") if probe.item("restoreDialogDate") else None,
                   "contenu": probe.item("restoreDialogContent").property("text")
                   if probe.item("restoreDialogContent") else None})
        yield from shots("08a-restaurer-confirmation")
        click(probe.item("restoreConfirmButton"), "« Programmer la restauration »")
        yield 1200
        button = probe.item("restartNowButton")
        log.check(8, "restauration programmée : « Redémarrer maintenant » proposé", bool(storage.restorePending)
                  and button is not None, {"bandeau": storage.restorePendingText,
                                           "bouton": button.property("text") if button else None})
        yield from shots("08b-redemarrer-propose")
        if button is None:
            return
        write_marker(restart_marker, etat="demandé", pid=os.getpid(), avant=before,
                     sauvegarde=rows[new].get("path"), clic_a=time.time())
        log.save()
        click(button, "« Redémarrer maintenant »")
        # L'application se ferme ici (QCoreApplication.quit) : la suite de
        # cette étape ne doit jamais s'exécuter.
        yield 60000
        log.check(8, "« Redémarrer maintenant » : l'application ne s'est pas fermée", False,
                  {"message": storage.backupMessage})

    def apres_redemarrage():
        log.step = 8
        state = _read_json(restart_marker)
        from src.util.instance_lock import InstanceLock

        # Un vrai verrou (pas `NoLock`, rendu quand le dossier est injoignable).
        held = isinstance(run_info.get("instance"), InstanceLock)
        log.check(8, "Redémarrer : la nouvelle instance s'ouvre seule et prend le verrou des données",
                  bool(run_info.get("verrou")) and held,
                  {"verrou réel": held, "attente du verrou (s)": run_info.get("attente du verrou (s)"),
                   "boîtes": run_info.get("boîtes"),
                   "secondes depuis le clic": round(float(run_info.get("verrou pris à", 0))
                                                    - float(state.get("clic_a") or 0), 1)})
        yield 3000
        notice = str(storage.startupNotice or "")
        log.check(8, "Redémarrer : la sauvegarde est remise en place avant l'ouverture, et c'est dit",
                  "restaur" in notice.lower() and storage.startupNoticeLevel != "error" and not storage.restorePending,
                  {"message": notice, "niveau": storage.startupNoticeLevel,
                   "restauration encore programmée": bool(storage.restorePending)})
        grab("08c-redemarre-arrivee")
        goto(7)
        yield 2500
        now = snapshot()
        before = state.get("avant") or {}
        for k in before:
            log.check(8, f"après Redémarrer : {k}", json.loads(json.dumps(now.get(k))) == before.get(k),
                      {"lu": now.get(k), "avant": before.get(k)})
        yield from shots("08d-redemarre-sessions")
        goto(4)
        yield 2500
        yield (lambda: int(measure.frameCount) > 0, 30000, "une vidéo ouverte en Mesure")
        yield 1500
        yield from ensure_registry()
        rows = registry_rows()
        log.check(8, "après Redémarrer : le registre de Mesure", len(rows) > 0,
                  [r["textes"] for r in rows])
        grab("08e-redemarre-mesure")
        # « fini » est écrit par main(), après le dernier enregistrement du journal.

    # ── Étape 9 : « Déplacer les données » puis relance ────────────────────
    def deplacer():
        from src.annodb import storage_config

        log.step = 9
        target = data_root.parent / f"{data_root.name}-déplacé"
        if target.exists() and any(target.iterdir()):
            log.check(9, "dossier de destination neuf", False, str(target))
            return
        goto(7)
        yield 2000
        before = snapshot()
        old_db = Path(storage_config.annotations_db_path())
        log.check(9, "avant : la base est dans le dossier des données", old_db.parent == data_root,
                  {"base": str(old_db)})
        QFileDialog.getExistingDirectory = staticmethod(lambda *_a, **_k: str(target))
        yield from open_settings(9)
        yield from page_shots("09p-parametres-avant-copie")
        click(probe.by_text("Modifier…"), "« Modifier… » (racine des données)")
        yield 1200
        go = probe.by_text("Copier puis basculer")
        log.check(9, "« Modifier… » : la copie est proposée, l'ancien dossier conservé", go is not None,
                  {"cible": str(target)})
        yield from shots("09a-deplacer-proposition")
        click(go, "« Copier puis basculer »")
        yield 800
        yield (lambda: not storage.busy, 300000, "fin de la copie des données")
        yield 1500
        log.check(9, "copie faite, racine changée, relance demandée",
                  bool(storage.restartNeeded) and Path(str(storage.dataRoot)) == target,
                  {"racine": storage.dataRoot, "statut": storage.statusText,
                   "relance demandée": bool(storage.restartNeeded)})
        copied = {name: (target / name).exists() for name in ("fish_annotations.db", "camera_parameters")}
        log.check(9, "nouveau dossier : base et calibrations copiées ; ancien dossier intact",
                  all(copied.values()) and old_db.is_file(), {"copiés": copied, "ancienne base": old_db.is_file()})
        # Relance proposée sur place (30/11) : le bouton reprend le chemin
        # « Redémarrer maintenant » de la restauration, verrou compris.
        button = probe.item("moveRestartButton")
        log.check(9, "copie faite : « Redémarrer maintenant » proposé dans le bandeau",
                  button is not None and button.property("text") == "Redémarrer maintenant",
                  {"bouton": button.property("text") if button is not None else None,
                   "bandeau": texts_under(probe.item("moveRestartBanner"), 6)
                   if probe.item("moveRestartBanner") is not None else None})
        yield from shots("09b-deplacer-fait")
        yield from page_shots("09p-parametres-apres-copie")
        goto(7)
        yield 1500
        line = probe.item("sessionsStoragePath")
        text = str(line.property("text")) if line is not None else ""
        log.check(9, "page Sessions : « au prochain lancement »", "au prochain lancement" in text, text)
        yield from shots("09c-deplacer-sessions")
        write_marker(move_marker, avant=before, cible=str(target), ancienne=str(data_root))
        if button is None:
            return
        yield from open_settings(9)
        button = probe.item("moveRestartButton")
        write_marker(restart_marker, etat="demandé", pid=os.getpid(), suite="apres-deplacement",
                     clic_a=time.time())
        log.save()
        click(button, "« Redémarrer maintenant » (après la copie)")
        # L'application se ferme ici : la suite ne doit jamais s'exécuter.
        yield 60000
        log.check(9, "« Redémarrer maintenant » : l'application ne s'est pas fermée", False,
                  {"message": storage.backupMessage})

    def page_shots(tag: str):
        """Toute la page Paramètres, écran par écran, aux trois largeurs : rien
        de coupé ni de chevauché (« Ouvrir le dossier » coupé à 1920, 30/11)."""
        scroll = probe.item("settingsScroll")
        flick = scroll.property("contentItem") if scroll is not None else None
        if flick is None:
            log.check(9, "page Paramètres introuvable pour les captures", False, None)
            return
        for w, h in SIZES:
            resize(w, h)
            yield 1500
            flick.setProperty("contentY", 0)
            n, y = 1, 0.0
            while True:
                yield 500
                grab(f"{tag}-{w}-{n}")
                reach = max(0.0, float(flick.property("contentHeight")) - float(flick.height()))
                if y >= reach:
                    break
                y = min(reach, y + float(flick.height()) * 0.85)
                flick.setProperty("contentY", y)
                n += 1
            log.check(9, f"page Paramètres à {w} : {n} écran(s) capturé(s)", None, tag)
            flick.setProperty("contentY", 0)
        resize(*WORK_SIZE)
        yield 1500

    def apres_deplacement():
        from src.annodb import storage_config
        from src.util.instance_lock import InstanceLock

        log.step = 9
        state = _read_json(move_marker)
        target = Path(state["cible"])
        db = Path(storage_config.annotations_db_path())
        if run_info.get("relancee"):
            restart = _read_json(restart_marker)
            held = isinstance(run_info.get("instance"), InstanceLock)
            log.check(9, "« Redémarrer maintenant » après la copie : l'application se relance seule et prend "
                         "le verrou du nouveau dossier",
                      bool(run_info.get("verrou")) and held and Path(run_info["instance"].path).parent == target,
                      {"verrou": str(run_info["instance"].path) if held else None,
                       "attente du verrou (s)": run_info.get("attente du verrou (s)"),
                       "secondes depuis le clic": round(float(run_info.get("verrou pris à", 0))
                                                        - float(restart.get("clic_a") or 0), 1)})
        log.check(9, "relance : l'application travaille dans le nouveau dossier",
                  Path(storage_config.data_root()) == target and db.parent == target,
                  {"racine": str(storage_config.data_root()), "base": str(db)})
        yield 3000
        goto(7)
        yield 2500
        now = snapshot()
        before = state.get("avant") or {}
        for k in before:
            log.check(9, f"après déplacement et relance : {k}", json.loads(json.dumps(now.get(k))) == before.get(k),
                      {"lu": now.get(k), "avant": before.get(k)})
        line = probe.item("sessionsStoragePath")
        log.check(9, "page Sessions : le nouveau dossier", line is not None
                  and "au prochain lancement" not in str(line.property("text")) and str(target) in str(line.property("text")),
                  str(line.property("text")) if line is not None else None)
        yield from shots("09d-apres-deplacement-sessions")
        goto(4)
        yield 2500
        yield (lambda: int(measure.frameCount) > 0, 30000, "une vidéo ouverte en Mesure")
        yield 1500
        yield from ensure_registry()
        rows = registry_rows()
        log.check(9, "après déplacement : le registre de Mesure", len(rows) > 0, [r["textes"] for r in rows])
        grab("09e-apres-deplacement-mesure")
        yield from open_settings(9)
        log.check(9, "après la relance : plus de bandeau « Emplacement changé »",
                  probe.item("moveRestartBanner") is None and not bool(storage.restartNeeded),
                  {"relance demandée": bool(storage.restartNeeded)})
        yield from page_shots("09p-parametres-apres-relance")

    if args.phase == "redemarrer":
        return [apres_redemarrage] if run_info.get("relancee") else [redemarrer]
    if args.phase == "deplacer":
        return [apres_deplacement] if run_info.get("relancee") else [deplacer]
    if args.phase == "apres-deplacement":
        return [apres_deplacement]
    if args.phase == "relance":
        if args.arret_apres == "chiffres":
            return [chiffres]
        return [reperage] if args.arret_apres == "reperage" else [chiffres, relance, croix_de_retrait]
    if args.arret_apres == "chiffres":
        return [step1, chiffres]
    if args.arret_apres == "reperage":
        return [step1, reperage]
    if args.arret_apres == "mesure":
        return [step1, step2]
    return [step1, chiffres, step2, step3, step4, step5, step6, croix_de_retrait]


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _arguments()
    data_root = args.data_root.resolve()
    _refuse_real_data(data_root)
    if not any(ch in str(data_root) for ch in "éèêàçù"):
        raise SystemExit("--data-root doit porter un accent (les exports y sont écrits)")
    if args.phase == "parcours" and data_root.exists() and any(data_root.iterdir()):
        raise SystemExit(f"--data-root doit être un dossier neuf pour le parcours : {data_root}")
    if args.phase != "parcours" and not (data_root / "storage.json").is_file():
        raise SystemExit(f"--phase {args.phase} exige le dossier d'un parcours déjà joué")
    if args.phase == "apres-deplacement" and not (data_root / MOVE_MARKER).is_file():
        raise SystemExit("--phase apres-deplacement exige d'avoir joué --phase deplacer")
    for path in (*SITE_RUNCAM, *SITE_GD):
        if not path.is_file():
            raise SystemExit(f"Fichier d'essai introuvable : {path}")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    # « Redémarrer maintenant » relance ce script avec les mêmes arguments :
    # le repère dit à la nouvelle instance qu'elle est la relance attendue.
    marker = data_root / RESTART_MARKER
    relaunched = False
    phase_name = args.phase
    relaunchable = args.phase in ("redemarrer", "deplacer")
    if relaunchable and marker.is_file():
        state = _read_json(marker)
        # Relance attendue : demandée il y a moins de deux minutes par une
        # autre instance (un repère resté d'un essai interrompu ne compte pas).
        if (state.get("etat") == "demandé" and int(state.get("pid") or 0) != os.getpid()
                and time.time() - float(state.get("clic_a") or 0) < 120):
            relaunched = True
            phase_name = str(state.get("suite") or "redemarrer-relancee")
            state.update(etat="pris", pid_relance=os.getpid(), lance_a=time.time())
            _write_json(marker, state)
            # Processus détaché : sa sortie va dans un journal à côté des captures.
            stream = open(out / f"{phase_name}.log", "w", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = stream
    if relaunchable and not relaunched:
        marker.unlink(missing_ok=True)
    _offline()
    # Les poids sont hors du dépôt : un worktree lit ceux de la copie
    # principale, comme le ferait AQUAMEASURE_MODELS_DIR sur un poste.
    if str(APP_DIR.parent) not in sys.path:
        sys.path.insert(0, str(APP_DIR.parent))
    from fish_detectors.store import ENV_MODELS_DIR

    if not os.environ.get(ENV_MODELS_DIR) and _models_dir() is not None:
        os.environ[ENV_MODELS_DIR] = str(_models_dir())
    run = launch_app(data_root, "config" if args.phase in ("deplacer", "apres-deplacement") else "env")
    run["relancee"] = relaunched
    log = Journal(out, phase_name)
    if "app" not in run:
        # Verrou refusé ou base interdite : ce que l'application a dit est noté.
        log.check(0, "démarrage : verrou des données ou contrôle bloquant", False,
                  {k: v for k, v in run.items() if k in ("verrou", "attente du verrou (s)", "boîtes", "blocage")})
        if relaunched:
            state = _read_json(marker)
            state.update(etat="fini", fin_a=time.time(), refus=run.get("boîtes"))
            _write_json(marker, state)
        return 2
    app, ctrl, win, engine = run["app"], run["ctrl"], run["win"], run["engine"]
    warnings, qml_work, instance = run["warnings"], run["qml_work"], run["instance"]
    screen = win.screen()
    print(f"Écran {screen.geometry().width()}x{screen.geometry().height()}, données {data_root}", flush=True)
    log.data["source"] = {"script": Path(__file__).name, "donnees": str(data_root),
                          "ecran": f"{screen.geometry().width()}x{screen.geometry().height()}"}
    watch = GelWatch(log)
    probe = Probe(win, out)
    steps = build_steps(app, ctrl, win, probe, log, watch, args, data_root, run)

    def settle() -> None:
        if os.environ.get("QSG_RENDER_LOOP") == "basic":
            watch.paused = True
            win.grabWindow()
            watch.paused = False
            watch.reset()

    run_steps(app, steps, log, args.keep_open, settle)
    code = app.exec()
    (out / f"avertissements-qml-{phase_name}.txt").write_text("\n".join(warnings) + "\n", encoding="utf-8")
    log.save()
    try:
        ctrl.measure().shutdown()
    except Exception:
        pass
    # Fermeture de main.py : fils de calcul arrêtés (attente bornée), puis
    # verrou rendu.
    from src.backend import model_threads

    closed = model_threads.finish_close(engine)
    instance.unlock()
    unlocked_at = time.time()
    shutil.rmtree(qml_work, ignore_errors=True)
    if relaunched:
        # Le journal de cette instance est écrit pour de bon : l'ancienne
        # peut maintenant écrire ses verdicts sans course.
        state = _read_json(marker)
        state.update(etat="fini", fin_a=time.time())
        _write_json(marker, state)
    if relaunchable and not relaunched and marker.is_file():
        _wait_relaunch(marker, log, unlocked_at, closed)
    if not closed:
        model_threads.abandon(code)
    return code


def _wait_relaunch(marker: Path, log: Journal, unlocked_at: float, closed: bool) -> None:
    """Instance fermée par « Redémarrer maintenant » : attend la nouvelle
    instance (ce script relancé par l'application) et reprend son verdict."""
    state = _read_json(marker)
    if state.get("etat") not in ("demandé", "pris", "fini"):
        return
    deadline = time.time() + RESTART_WAIT_S
    while time.time() < deadline:
        state = _read_json(marker)
        if state.get("etat") == "fini":
            break
        time.sleep(1)
    suite = str(state.get("suite") or "redemarrer-relancee")
    other = _read_json(log.path).get("phases", {}).get(suite, {})
    checks = other.get("controles", [])
    ko = [c["controle"] for c in checks if c["verdict"] == "KO"]
    moved = suite == "apres-deplacement"
    step = 9 if moved else 8
    lock_check = ("« Redémarrer maintenant » après la copie : l'application se relance seule" if moved
                  else "Redémarrer : la nouvelle instance s'ouvre seule")
    title = "Redémarrer (après la copie)" if moved else "Redémarrer"
    log.step = step
    took = any(c["controle"].startswith(lock_check) and c["verdict"] == "OK" for c in checks)
    log.check(step, f"{title} : l'ancienne instance arrête ses calculs et rend le verrou (pris ensuite par la nouvelle)",
              closed and took,
              {"calculs arrêtés": closed, "verrou pris par la nouvelle instance": took,
               "secondes du clic au verrou rendu": round(unlocked_at - float(state.get("clic_a") or unlocked_at), 1)})
    log.check(step, f"{title} : l'application se relance seule et rouvre les mêmes données"
                    + (", dans le nouveau dossier" if moved else ""),
              state.get("etat") == "fini" and bool(checks) and not ko,
              {"état": state.get("etat"),
               "relancée après le clic (s)": round(float(state.get("lance_a") or 0) - float(state.get("clic_a") or 0), 1)
               if state.get("lance_a") else None,
               "nouvelle instance lancée avant le verrou rendu": bool(state.get("lance_a"))
               and float(state["lance_a"]) < unlocked_at,
               "contrôles de la relance": len(checks), "KO de la relance": ko})


if __name__ == "__main__":
    raise SystemExit(main())
