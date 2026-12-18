# AquaMeasure Guide développeur

Ce guide sert à reprendre le code : où se trouve chaque chose, comment l'interface parle au Python, comment ajouter un modèle de détection, comment tester et livrer. Les gestes de l'application sont dans le [manuel utilisateur](MANUEL_UTILISATEUR.md), les calculs dans le [guide technique](GUIDE_TECHNIQUE_AQUAMEASURE.md).

L'application est écrite en Python avec PySide6. L'interface est en QML, les calculs de vision reposent sur OpenCV, les données sont dans une base SQLite.

## Lancer le projet

Depuis la racine du dépôt, sous Windows :

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe src/interface/main.py
```

`Lancer-AquaMeasure.bat` fait le dernier pas. Les poids des modèles ne sont pas dans le dépôt : l'application les télécharge depuis **Outils → Gérer les modèles de détection…**, ou les lit dans le dossier donné par `AQUAMEASURE_MODELS_DIR`.

## Où se trouve chaque chose

| Dossier ou fichier | Rôle |
|---|---|
| `src/interface/main.py` | Point d'entrée. Monte les chemins, crée les contrôleurs, charge le QML. |
| `src/interface/qml/Main.qml` | Fenêtre, menu, onglets, barre de session. |
| `src/interface/qml/pages` | Une page par onglet : Sessions, Synchronisation, Calibration, Mesure, Données, Préférences. S'y ajoutent `DevicePage.qml` (boîtier de synchronisation, **Outils → Machine…**) et `ProHubPage.qml` (outils d'administration du mode Pro). |
| `src/interface/qml/components` | Composants partagés : fiche, registre, vues stéréo, fenêtre Importer, bilan. |
| `src/interface/qml/style/Theme.qml` | Couleurs, tailles de texte, espacements. Aucune valeur en dur ailleurs. |
| `src/interface/src/controllers` | Les objets Python que le QML appelle. |
| `src/interface/src/backend` | Services de calcul et de vidéo, dans leurs propres threads. |
| `src/interface/src/util` | Règles sans interface : `session_rules.py` (statuts), `wording.py` (accords et nombres), `take_pairing.py` (appariement des vidéos). |
| `src/aquameasure.py` | Moteur de vision : flash, calibration ChArUco, redressement, triangulation. Contient aussi une ancienne interface PyQt6, inutilisée. Ne pas la supprimer sans isoler d'abord les fonctions de vision. |
| `src/annotations/src/annodb` | Schéma de la base, sessions, événements, exports. |
| `src/fish_annotate.py` | Façade des observations, pistes et événements. |
| `src/fish_detectors` | Catalogue et moteurs de détection. |
| `src/plugins/detectors` | Moteurs de détection ajoutés sans toucher au cœur. |
| `src/fish_track.py` | Suivi d'un poisson. |
| `src/fishial_classify.py`, `src/fishial_gallery.py` | Proposition d'espèce et bibliothèque locale. |
| `scripts`, `packaging` | Tests, contrôle de publication, compilation Windows et installateur. |
| `tests/interface`, `tests/annotations` | Tests de l'interface et des données. |
| `docs` | Ces guides, leurs captures, leurs versions Word et PDF. |

Le dossier `src/interface/qml/AquaMeasure` est recopié à chaque démarrage depuis `pages`, `components` et `style`. Il n'est pas versionné. Modifiez toujours les sources.

## Comment l'interface parle au code

`main.py` expose chaque contrôleur au QML sous un nom court :

| Nom QML | Contrôleur | Domaine |
|---|---|---|
| `App` | `app_controller.py` | Navigation, messages, état général |
| `Sessions` | `session_controller.py` | Sessions, prises, import, étape suivante |
| `Sync` | `sync_controller.py` | Flash, décalage, début et fin utiles |
| `Calib` | `calibration_controller.py` | Calibration, progression, résultat |
| `Measure` | `measure_controller.py` | Lecture, images redressées, points A et B |
| `Fish` | `fish_controller.py` | Détection, mesure assistée, suivi |
| `Data` | `data_controller.py` | Fiche, registre, enregistrement, événements, Annuler |
| `Pecks` | `peck_controller.py` | Types d'événements et leurs touches |
| `ProTools` | `pro_tools_controller.py` | Exports |
| `Settings`, `Storage` | `settings_controller.py`, `storage_controller.py` | Réglages, dossier des données, sauvegardes |
| `Detectors` | `detector_controller.py` | Modèles de détection |
| `Device` | `device_controller.py` | Boîtier Arduino qui pilote les deux caméras |
| `DbExplorer` | `db_explorer_controller.py` | Explorateur de la base, mode Pro |
| `Annotator` | `annotator_controller.py` | Identité de l'annotateur (« Qui annote ? ») |
| `Tracks` | `tracks_controller.py` | Relecture et correction des pistes de suivi |

Trois briques suffisent à lire un contrôleur : une `Property` est une valeur que le QML affiche, un `Slot` est une action qu'il appelle, un `Signal` prévient que la valeur a changé.

## Les règles communes de l'interface

Ces règles sont portées chacune par un seul composant. Un nouvel écran les utilise, il ne les réécrit pas.

| Règle | Où elle vit |
|---|---|
| Tout clic répond à l'écran avant le travail lourd | La page s'affiche d'abord, le chargement part ensuite (`Main.qml`, `measurePageOpening`) |
| Une seule forme d'attente : ce qui se fait, « n sur N », une barre, Annuler | `components/ProgressLine.qml` |
| Un seul canal de messages, en français sans jargon | `controllers/notices.py`, `components/NoticeHost.qml` |
| Un seul comportement de tableau : tri, lignes choisies, copie, largeurs retenues | `components/TableBehavior.qml` |
| Une seule pile Annuler et Rétablir dans Mesure | `controllers/measure_undo.py` |
| Un seul vocabulaire pour les décalages, les pluriels et les décimales | `util/wording.py` |
| Un seul statut par session et par prise | `util/session_rules.py` |

Un calcul long ne tourne jamais dans le thread de l'interface. Son résultat n'est appliqué que s'il correspond encore à la prise, à l'image et au poisson ouverts quand il arrive.

## Du clic à l'enregistrement

`FishWorkflowPanel.qml` est la fiche : espèce, longueur, événements, bouton **Enregistrer**. `CompactRegistryPanel.qml` est le registre. `MeasureStereoView.qml` dessine une vue, ses cadres et ses points.

1. Un clic sur un cadre appelle `Data.selectBoxExplicit` et ouvre la fiche.
2. **Mesurer** appelle `Fish.measureSelectedBoxLength`, qui propose A et B ; `Measure` recalcule la longueur à chaque point déplacé.
3. **Enregistrer** appelle `Data.saveFish`. Il crée l'observation si elle est nouvelle, sinon met à jour celle qui est ouverte. C'est le seul chemin d'écriture d'un poisson : n'en créez pas un second.
4. Chaque geste est empilé dans `measure_undo.py`. La pile suit le poisson ouvert : changer de poisson ou de prise rend définitif ce qui précède.

Une espèce proposée par Fishial reste une proposition. La décision de la personne est enregistrée à part de la provenance et de la confiance du modèle.

## Événements et suivi

`FishEventsPanel.qml` porte les deux gestes de la fiche.

- **Marquer un instant** : `Data.markFishInstant(clé)` écrit un événement à l'image affichée.
- **Suivre** : `Fish.toggleFollow(clé)` ouvre le suivi, puis le ferme et lance le calcul du trajet. L'état est lu dans une seule propriété, `Fish.followState`.

Les types viennent de `src/annotations/src/annodb/event_types.py` : Bouchée (portée `instant`, touche M) et Broutage (portée `interval`, touche B). Un utilisateur en ajoute dans les préférences, sans code. La page Mesure passe chaque lettre tapée à `Data.handleEventKey`, qui la cherche dans le catalogue : une lettre de type ponctuel marque un instant, une lettre de type durée ouvre ou ferme le suivi.

Le suivi d'un poisson passe par `backend/tracking_worker.py` et `fish_track.SingleFishFollower`. Il part du cadre posé par la personne et s'arrête quand le détecteur ne confirme plus le poisson.

## Ajouter un modèle de détection

Deux cas, du plus simple au plus rare.

### Des poids pour un moteur déjà connu

Aucun code. Dans l'application : **Outils → Gérer les modèles de détection… → Étendre**, puis choisir le fichier de poids. Le [guide des modèles IA](DETECTEURS.md) décrit ce geste.

À la main, ajoutez une entrée dans `detectors.local.json`, dans le sous-dossier `camera_parameters` du dossier des données, avec la même structure que `src/fish_detectors/catalog.json` :

```json
{
  "detectors": [
    {
      "id": "mon-modele",
      "label": "Mon modèle de récif",
      "backend": "ultralytics",
      "family": "yolo",
      "bundled_paths": ["C:/modeles/recif.pt"],
      "default_conf": 0.25
    }
  ]
}
```

Le registre réunit le catalogue livré, le catalogue distant et les entrées locales. Les moteurs disponibles sont dans `src/fish_detectors/backends` : Ultralytics, ONNX, RF-DETR, YOLOv5, SAM 3.

### Une nouvelle architecture

Écrivez un moteur dans `src/plugins/detectors`. Tout fichier `.py` de ce dossier est chargé au démarrage ; un nom qui commence par `_` est ignoré. Partez de `_exemple_backend.py` :

```python
from fish_detectors.backends.base import DetectorBackend, register_backend

@register_backend
class MonMoteur(DetectorBackend):
    id = "mon-moteur"          # la valeur du champ "backend" du catalogue
    label = "Mon moteur"
    requires = ("ma_lib",)     # modules pip nécessaires
    weight_suffixes = (".pt",)

    def load(self) -> None:
        self._model = charger(self.weights)

    def infer(self, bgr, conf):
        # une liste de dictionnaires : x1, y1, x2, y2, conf, cls_id, cls_name
        return [...]

    def unload(self) -> None:
        self._model = None
```

La classe de base borne les cadres à l'image, filtre les classes et choisit le processeur ou la carte graphique. Dans l'application installée, ajouter des poids ne demande pas de recompiler. Ajouter une bibliothèque Python absente demande de reconstruire l'installateur.

## Coordonnées et numéros d'image

Une image absolue est un index dans le fichier vidéo. Une image de la frise tient compte du décalage et des bornes utiles. Les coordonnées `raw` sont celles de la vidéo d'origine, les coordonnées `stereo_rectified_left` celles de l'image gauche redressée. Ne les mélangez pas : `src/interface/src/imaging/rect_mapping.py` convertit de l'une à l'autre avec les cartes de la calibration.

## Données et exports

La base SQLite `fish_annotations.db` est dans le dossier des données choisi dans les préférences. La variable `FISH_VISION_DB` la remplace, pour les tests. Les vidéos restent des fichiers externes, reconnus par leur empreinte.

| Table | Contenu |
|---|---|
| `sessions`, `session_media_pairs` | Les sessions et leurs prises : deux vidéos, un décalage, une calibration |
| `spatial_annotations` | Les poissons : cadre, espèce, longueur, contrôle de mesure |
| `tracks`, `track_samples` | Les pistes et leurs positions |
| `temporal_events` | Les événements sur piste. Ceux d'un poisson sans piste sont gérés par `annodb/fish_events.py` |
| `event_types` | Les types d'événements, leur couleur, leur icône, leur touche |

Le modèle est dans `src/annotations/src/annodb/models.py`. Une migration doit garder les anciennes bases lisibles et pouvoir être rejouée.

| Paquet | Module | Sortie |
|---|---|---|
| Tableaux | `export_session_tables.py`, `xlsx_tables.py` | CSV, `dictionnaire.csv`, `tableaux.xlsx` |
| Détection | `export_core.py` | COCO et YOLO avec `data.yaml` |
| Suivi et comportements | `export_tracking.py`, `export_behavior.py` | COCO-VID, MOTChallenge, `track_events.jsonl` |
| Jeu broutage | `export_grazing.py` | `segments.csv`, `pistes.csv`, `hors_jeu.csv`, images, LISEZ-MOI |

Les CSV sont en UTF-8 avec BOM, séparateur virgule, point décimal. Le classeur Excel est écrit avec la bibliothèque standard, sans dépendance. Un export couvre toutes les prises de la session. Les jeux d'entraînement sont découpés avec une graine fixe : une prise ou une piste reste d'un seul côté.

## Tester

Les tests sont en `unittest`. Ceux de l'interface sont dans `tests/interface`, ceux des données dans `tests/annotations`. `scripts/run_tests.py` les lance avec les bons chemins et une base isolée ; chaque module d'interface tourne dans son propre processus, `--jobs 3` en lance trois à la fois.

```powershell
# les données, puis l'interface
.\.venv\Scripts\python.exe scripts/run_tests.py --suite data
.\.venv\Scripts\python.exe scripts/run_tests.py --suite interface

# un seul module
.\.venv\Scripts\python.exe scripts/run_tests.py --suite interface --pattern "test_measure_qml_runtime.py"

# les tests de données de l'intégration continue
.\.venv\Scripts\python.exe scripts/run_tests.py --core
```

Les tests tournent hors écran avec des données isolées. Ils ne remplacent pas l'essai à la main d'un geste visible : ouvrez l'application, faites le geste, regardez l'écran.

## Produire la version Windows

1. Préparez un environnement avec `packaging/requirements-windows-full.txt`.
2. Lancez `scripts/prepare_release_models.py` : il rassemble les poids publics et vérifie leurs empreintes.
3. Régénérez les documents Word (voir ci-dessous).
4. Lancez `scripts/build_windows.ps1 -SkipArchive`, puis `scripts/build_installer.ps1`.
5. Vérifiez : `AquaMeasure.exe --self-test-models rapport.json`, puis `scripts/smoke_test_windows_installer.ps1`.

La version s'écrit à plusieurs endroits, tous à changer ensemble : `APP_VERSION` dans `src/interface/main.py` (affichée par **Aide → À propos**), `packaging/windows-version.txt`, `packaging/AquaMeasure-installer.iss`, `scripts/build_windows.ps1`, `scripts/build_installer.ps1` et les LISEZ-MOI de `packaging/`. N'embarquez jamais de vidéos de travail, de base réelle, de calibration personnelle ni de jeton d'accès.

## Mettre à jour la documentation

Les sources sont les fichiers Markdown du dossier `docs`. Trois scripts les accompagnent :

| Script | Rôle |
|---|---|
| `capture_screenshots.py` | Ouvre la vraie fenêtre sur un dossier de données de démonstration, prépare chaque état par les gestes de l'interface, capture la fenêtre dans `images/brut/` et relève la position de chaque élément dans `images/brut/geometry.json` |
| `annotate_screenshots.py` | Encadre et numérote en ambre les éléments listés et écrit les images citées dans `images/`. `--liste` affiche la liste des captures attendues, avec l'état à préparer |
| `build_word.py` | Produit les fichiers Word de `word/<catégorie>/` depuis les Markdown listés dans `documents.json`. Le pied de page porte `APP_VERSION` de `main.py` ; `--version` la remplace. Les liens entre documents pointent vers le dépôt en ligne |

Les captures se prennent sur une vraie session, jamais sur le dossier de travail :

1. Dans un dossier de données à part, préparez la session avec l'application : une mire synchronisée et calibrée, deux prises synchronisées, au moins cinq poissons identifiés et mesurés sur une prise, des bouchées et un broutage suivi sur l'un d'eux. Les vidéos doivent rester accessibles.
2. Sur un dossier de données vide, prenez la nouvelle session et la fenêtre Importer, avec les vidéos de cette sortie (mire d'abord, puis les prises, gauche puis droite) :
   `capture_screenshots.py --data-root DOSSIER_VIDE --only 01-session 02-importer --videos MIRE_G MIRE_D PRISE1_G PRISE1_D ...`
3. Sur le dossier de la session, prenez les autres : `capture_screenshots.py --data-root DOSSIER --only ...` (sans `--only`, toutes). Le poisson mesuré en direct dans `05-mesure` est décrit par `DRAFT_FISH` en tête du script ; sa fiche est abandonnée après la capture.
4. Lancez `annotate_screenshots.py`. Il sort à 1 si un repère manque.
5. Ouvrez chaque image de `images/` et regardez-la. Un cadre vide, une image floue ou un texte coupé se corrige à la capture, pas dans le Markdown.

La fenêtre fait 1600 × 900 (1600 × 1600 pour le bilan). Elle s'affiche à l'écran sans prendre le clavier ni la souris : le lecteur vidéo ne décode qu'à l'écran. Le chemin du dossier de données apparaît sur certaines pages : choisissez un dossier au nom neutre. `images/brut/` et les planches de détail de `images/annotated/` ne sont pas versionnées.

Un repère désigne un élément par son nom d'objet QML ou par son libellé exact. Un élément renommé donne un avertissement, jamais un cadre posé dans le vide. Après une modification d'écran : refaire la capture, relancer l'annotation, ouvrir l'image et la regarder.

Les PDF de `pdf/<catégorie>/` se refont depuis les Word avec `scripts/render_documentation.ps1` (Word installé). `scripts/check_publication.py` vérifie ensuite les liens.

Règles d'écriture : phrases directes, dans l'ordre où l'on travaille, mots de l'interface en gras, aucun tiret cadratin.

## Publier

Ce dépôt reprend le dépôt de travail dans une autre arborescence : `aquameasure-pyside/` y devient `src/interface/`, `fish-vision/` devient `src/annotations/`, les modules de la racine vont dans `src/`. `scripts/check_publication.py` refuse les binaires, les données de travail, les liens cassés et les tirets cadratins. Il doit sortir à 0 avant toute publication ; l'intégration continue le relance à chaque envoi.
