# Documentation AquaMeasure

Huit documents, du plus court au plus détaillé, en ligne, en Word et en PDF. Commencer par le démarrage rapide.

## Utilisation

| Document | Pour qui | Contenu | Word | PDF |
|---|---|---|---|---|
| [Démarrage rapide](DEMARRAGE_RAPIDE.md) | Tout le monde | Le parcours typique en six étapes, une page | [Télécharger](word/01_Utilisation/AquaMeasure_Demarrage_Rapide.docx) | [Lire](pdf/01_Utilisation/AquaMeasure_Demarrage_Rapide.pdf) |
| [Manuel utilisateur](MANUEL_UTILISATEUR.md) | Qui mesure | Chaque écran, chaque geste, les raccourcis, les blocages courants | [Télécharger](word/01_Utilisation/AquaMeasure_Manuel_Utilisateur.docx) | [Lire](pdf/01_Utilisation/AquaMeasure_Manuel_Utilisateur.pdf) |
| [Guide des modèles IA](DETECTEURS.md) | Qui règle la détection | Choisir, ajouter et mettre à jour un modèle ; bibliothèque Fishial locale | [Télécharger](word/01_Utilisation/AquaMeasure_Guide_Extension_Modeles_Detection.docx) | [Lire](pdf/01_Utilisation/AquaMeasure_Guide_Extension_Modeles_Detection.pdf) |

## Calibration et mesure

| Document | Pour qui | Contenu | Word | PDF |
|---|---|---|---|---|
| [Guide technique](GUIDE_TECHNIQUE_AQUAMEASURE.md) | Qui veut comprendre les calculs | Synchronisation par flash, calibration ChArUco, redressement, mesure, précision | [Télécharger](word/02_Calibration_et_mesure/AquaMeasure_Guide_Technique.docx) | [Lire](pdf/02_Calibration_et_mesure/AquaMeasure_Guide_Technique.pdf) |

## Code et données

| Document | Pour qui | Contenu | Word | PDF |
|---|---|---|---|---|
| [Guide développeur](GUIDE_DEVELOPPEUR.md) | Qui modifie le code | Organisation, interface QML et Python, ajout d'un modèle, tests, compilation | [Télécharger](word/03_Code_et_donnees/AquaMeasure_Guide_Developpeur.docx) | [Lire](pdf/03_Code_et_donnees/AquaMeasure_Guide_Developpeur.pdf) |
| [Base de données](technique/BASE_DE_DONNEES.md) | Qui lit la base | Schéma, coordonnées, observations, pistes et références Fishial | [Télécharger](word/03_Code_et_donnees/AquaMeasure_Note_Base_De_Donnees.docx) | [Lire](pdf/03_Code_et_donnees/AquaMeasure_Note_Base_De_Donnees.pdf) |
| [Exports et jeux de données](technique/EXPORTS_DATASETS.md) | Qui exploite les exports | Tables CSV, COCO, événements COCO-VID et formats techniques | [Télécharger](word/03_Code_et_donnees/AquaMeasure_Note_Exports_Datasets.docx) | [Lire](pdf/03_Code_et_donnees/AquaMeasure_Note_Exports_Datasets.pdf) |

## Évolutions

| Document | Pour qui | Contenu | Word | PDF |
|---|---|---|---|---|
| [Évolutions de septembre 2026](evolutions/EVOLUTIONS_2026_09.md) | Qui suit les versions | Changements de l'interface, du suivi, des exports et du dépôt | [Télécharger](word/04_Evolutions/AquaMeasure_Evolutions_2026_09.docx) | [Lire](pdf/04_Evolutions/AquaMeasure_Evolutions_2026_09.pdf) |

Les changements de la version 2026.12.18 sont résumés dans les [notes de version](../packaging/NOTES-DE-VERSION.txt).

Les captures sont prises dans la vraie interface, sur une vraie session de Madagascar, par `capture_screenshots.py`, puis encadrées et numérotées par `annotate_screenshots.py`. La liste des captures attendues s'affiche avec `python docs/annotate_screenshots.py --liste` ; la marche à suivre est dans le [guide développeur](GUIDE_DEVELOPPEUR.md#mettre-à-jour-la-documentation).

Les fichiers Markdown sont les sources. `documents.json` liste les documents et leur catégorie ; `build_word.py` en tire les Word, `scripts/render_documentation.ps1` les PDF.

Le guide technique remplace les anciennes notes de calibration et de mesure stéréo.
