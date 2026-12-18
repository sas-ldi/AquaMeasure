<p align="center">
  <img src="src/interface/resources/logo_ird.png" alt="IRD" width="96">
</p>

<h1 align="center">AquaMeasure</h1>

<p align="center">
  Mesurer des poissons et noter leurs comportements sur des vidéos stéréo sous-marines.
</p>

<p align="center">
  <a href="docs/DEMARRAGE_RAPIDE.md"><b>Démarrage rapide</b></a> ·
  <a href="docs/MANUEL_UTILISATEUR.md">Manuel utilisateur</a> ·
  <a href="docs/GUIDE_TECHNIQUE_AQUAMEASURE.md">Guide technique</a> ·
  <a href="docs/GUIDE_DEVELOPPEUR.md">Guide développeur</a>
</p>

<p align="center">
  <img alt="Windows 10 et 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-2b6cb0">
  <img alt="Python 3.10 ou 3.11" src="https://img.shields.io/badge/Python-3.10%20%7C%203.11-2b6cb0">
  <img alt="Usage non commercial" src="https://img.shields.io/badge/licence-non%20commerciale-555555">
</p>

![La page Mesure : les deux vues, la fiche du poisson et le registre](docs/images/05-mesure.png)

AquaMeasure prend les vidéos de deux caméras filmant la même scène et en tire la longueur des poissons en millimètres. Il enregistre aussi leur espèce et ce qu'ils font : bouchées, broutages, tout comportement que vous définissez. Les résultats sortent en tableaux pour Excel ou R, et en jeux d'images pour entraîner des modèles.

Une fois les modèles installés, tout fonctionne sur le poste, sans connexion. Les vidéos ne sont ni copiées ni déplacées.

## Le parcours en six étapes

| | Étape | Ce que vous faites | Détail |
|---|---|---|---|
| 1 | **Créer une session** | Une session par sortie : un lieu, une date. | [Manuel](docs/MANUEL_UTILISATEUR.md#1-créer-une-session) |
| 2 | **Ajouter les vidéos** | La mire et autant de prises que vous voulez, par un bouton ou en les glissant sur la fenêtre. | [Manuel](docs/MANUEL_UTILISATEUR.md#2-ajouter-les-vidéos) |
| 3 | **Calibrer** | Le flash cale les deux caméras, la mire donne l'échelle. Une fois par session. | [Manuel](docs/MANUEL_UTILISATEUR.md#4-calibrer) |
| 4 | **Mesurer un poisson** | Cliquer le poisson, nommer l'espèce, poser la tête et la queue, enregistrer. | [Manuel](docs/MANUEL_UTILISATEUR.md#5-mesurer-un-poisson) |
| 5 | **Marquer un comportement** | Une touche pour une bouchée, une touche pour suivre un broutage. | [Manuel](docs/MANUEL_UTILISATEUR.md#6-marquer-un-comportement) |
| 6 | **Exporter** | Tableaux CSV et classeur Excel, jeux COCO et YOLO, suivi et comportements, broutage. | [Manuel](docs/MANUEL_UTILISATEUR.md#9-exporter) |

Le [démarrage rapide](docs/DEMARRAGE_RAPIDE.md) montre ces six étapes sur une page, avec une capture par étape.

## Nouveautés de la version 2026.12.18

Retours de l'essai sur les vidéos de Madagascar.

| Où | Ce qui change |
|---|---|
| Mesure | Nouvelle page : deux vues, fiche du poisson en sections, registre en grille (tri, Suppr, Ctrl+C vers Excel, clic droit). Ctrl+Z et Ctrl+Y annulent et rétablissent. |
| Comportements | M marque un instant, B lance et arrête un suivi. Plusieurs broutages par poisson, icônes en couleur. |
| Espèces | Recherche sur l'espèce, le genre et la famille, noms français d'abord ; propositions de l'IA limitées à la liste de Madagascar. |
| Synchronisation et calibration | Flash trouvé au début ou à la fin sans encadrer la lampe, préréglages Rapide et Complet, compteurs de mire par caméra. |
| Sessions | Prises nommées par l'heure de leur vidéo, glisser-déposer des vidéos, export vers un dossier choisi avec classeur Excel. |

Le détail est dans les [notes de version](packaging/NOTES-DE-VERSION.txt).

## Les documents

| Document | Pour qui | Contenu | Word | PDF |
|---|---|---|---|---|
| [Démarrage rapide](docs/DEMARRAGE_RAPIDE.md) | Tout le monde | Le parcours typique, une page | [Télécharger](docs/word/01_Utilisation/AquaMeasure_Demarrage_Rapide.docx) | [Lire](docs/pdf/01_Utilisation/AquaMeasure_Demarrage_Rapide.pdf) |
| [Manuel utilisateur](docs/MANUEL_UTILISATEUR.md) | Qui mesure | Chaque écran, chaque geste, les raccourcis, les blocages courants | [Télécharger](docs/word/01_Utilisation/AquaMeasure_Manuel_Utilisateur.docx) | [Lire](docs/pdf/01_Utilisation/AquaMeasure_Manuel_Utilisateur.pdf) |
| [Guide des modèles IA](docs/DETECTEURS.md) | Qui règle la détection | Choisir, ajouter et mettre à jour un modèle ; bibliothèque Fishial locale | [Télécharger](docs/word/01_Utilisation/AquaMeasure_Guide_Extension_Modeles_Detection.docx) | [Lire](docs/pdf/01_Utilisation/AquaMeasure_Guide_Extension_Modeles_Detection.pdf) |
| [Guide technique](docs/GUIDE_TECHNIQUE_AQUAMEASURE.md) | Qui veut comprendre les calculs | Synchronisation par flash, calibration ChArUco, redressement, mesure, précision | [Télécharger](docs/word/02_Calibration_et_mesure/AquaMeasure_Guide_Technique.docx) | [Lire](docs/pdf/02_Calibration_et_mesure/AquaMeasure_Guide_Technique.pdf) |
| [Guide développeur](docs/GUIDE_DEVELOPPEUR.md) | Qui modifie le code | Organisation, interface QML et Python, ajout d'un modèle, tests, compilation | [Télécharger](docs/word/03_Code_et_donnees/AquaMeasure_Guide_Developpeur.docx) | [Lire](docs/pdf/03_Code_et_donnees/AquaMeasure_Guide_Developpeur.pdf) |

Le [sommaire de la documentation](docs/README.md) liste aussi les notes sur la base de données, les exports et les évolutions passées.

## Installer

### Avec l'installateur Windows (conseillé)

1. Demandez l'installateur `AquaMeasure-Setup-<date>.exe` à l'équipe (IRD, UMR MARBEC) ou à LDI : il n'est pas encore publié sur la page [Releases](https://github.com/sas-ldi/AquaMeasure/releases). En attendant, installez depuis les sources (ci-dessous).
2. Lancez-le et suivez l'assistant. Python, les moteurs et les modèles de détection fournis sont inclus : rien d'autre à installer.
3. L'installateur n'est pas signé. Si Windows affiche « Windows a protégé votre ordinateur », cliquez **Informations complémentaires**, puis **Exécuter quand même**.

AquaMeasure se lance ensuite depuis le menu Démarrer. Testé sous Windows 10 et 11.

### Depuis les sources

Il faut Git et Python 3.10 ou 3.11.

```powershell
git clone https://github.com/sas-ldi/AquaMeasure.git AquaMeasure
cd AquaMeasure
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe src/interface/main.py
```

Avec Python 3.10, remplacez `-3.11` par `-3.10`. Les fois suivantes, double-cliquez `Lancer-AquaMeasure.bat` : il vérifie les composants, puis ouvre l'application.

Les modèles de détection ne sont pas dans le dépôt. Au premier lancement, ouvrez **Outils → Gérer les modèles de détection…** et téléchargez-en un. L'application mesure aussi sans modèle : vous tracez les cadres à la main.

### Premier lancement

L'application s'ouvre sur **Sessions**, prête pour une première sortie. Au premier poisson enregistré, elle demande votre nom : il est noté avec chaque poisson et chaque événement. Le dossier de vos données se choisit dans **Édition → Préférences**, section **Emplacement des données**.

### Configuration

| | Minimum | Conseillé |
|---|---|---|
| Mémoire | 8 Go | 16 Go |
| Carte graphique | Aucune | NVIDIA, pour une détection plus rapide |
| Écran | 1280 × 720 | 1920 × 1080 |

## Ce qu'il faut sur le terrain

- Deux caméras fixées sur un support rigide, qui filment en même temps.
- Un flash ou une lampe déclenché devant les deux caméras, au début ou à la fin de chaque enregistrement.
- Une mire ChArUco filmée dans l'eau, avec le même montage : petite mire A3 ou grande mire de 84 cm. **Outils → Imprimer la mire…** produit le fichier à imprimer.

## Le dépôt

```text
src/interface/            L'application : interface QML et contrôleurs Python
src/aquameasure.py        Le moteur de vision : flash, calibration, redressement, triangulation
src/annotations/          La base de données, les sessions et les exports
src/fish_detectors/       Le catalogue et les moteurs de détection
src/plugins/detectors/    Les moteurs de détection ajoutés
docs/                     Les guides, leurs captures, leurs versions Word et PDF
tests/                    Les tests de l'interface et des données
scripts/, packaging/      Les contrôles, la compilation Windows et l'installateur
```

Pour lancer les tests : `.\.venv\Scripts\python.exe scripts/run_tests.py --suite data`, puis `--suite interface`. Le [guide développeur](docs/GUIDE_DEVELOPPEUR.md) détaille l'organisation du code.

## Citer AquaMeasure

> AquaMeasure : mesure des poissons et des comportements sur vidéos stéréo sous-marines. IRD, UMR MARBEC, LDI, 2026. https://github.com/sas-ldi/AquaMeasure

Les métadonnées de citation sont dans [CITATION.cff](CITATION.cff). Pour signaler un problème ou proposer une amélioration : [Issues](https://github.com/sas-ldi/AquaMeasure/issues) et [guide de contribution](CONTRIBUTING.md).

## Licence et crédits

Le code d'AquaMeasure est libre pour un **usage non commercial**, recherche et enseignement compris. Un usage commercial demande l'accord écrit des titulaires des droits. Voir la [licence](LICENSE). Les bibliothèques et les modèles tiers gardent leurs propres licences, notamment l'AGPL d'Ultralytics : voir les [licences des composants](THIRD_PARTY_NOTICES.md).

AquaMeasure est développé par [LDI](https://github.com/sas-ldi) pour l'IRD, UMR MARBEC, dans le cadre du projet ARMS Resilience (Belmont Forum CEH2, 2025 à 2029). Une publication qui s'appuie sur le logiciel le cite, ainsi que le projet.
