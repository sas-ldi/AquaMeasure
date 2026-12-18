# AquaMeasure Ajouter et mettre à jour les modèles

Ce guide sert à charger des poids, changer de détecteur et enrichir la bibliothèque Fishial. Les captures montrent la version du 8 septembre 2026. Pour mesurer et suivre un poisson, voir le Manuel utilisateur.

## Ouvrir le gestionnaire

Ouvrez **Outils → Gérer les modèles de détection…**, ou **Gérer les modèles…** dans les réglages de **Mesure**. Le gestionnaire propose le catalogue, une comparaison sur l'image courante et l'onglet **Étendre**.

Un modèle prêt possède des poids accessibles et un moteur installé. Le diagnostic charge le modèle et teste une inférence. Choisir ensuite Utiliser pour l'activer. Un modèle ajouté au catalogue n'est pas nécessairement compatible tant que le diagnostic n'a pas réussi.

![Gestionnaire des modèles](images/11-modeles-detection-detail.png)

## Ajouter des poids YOLO

1. Copier le fichier de poids dans un dossier stable.
2. Ouvrir Étendre puis le sélecteur de fichier de poids.
3. Choisir le fichier. Son nom sert de libellé dans le catalogue local.
4. Attendre le diagnostic et lire l'architecture, les classes et le résultat du test.
5. Activer le modèle puis vérifier quelques images représentatives.

![Dans Étendre, choisir le fichier de poids à ajouter](images/11b-ajout-modeles-detail.png)

L'import référence le chemin du fichier. Il ne faut donc pas supprimer le fichier après l'ajout. Pour conserver deux versions comparables, leur donner des noms différents, par exemple recif_v1.pt et recif_v2.pt. Un même nom de fichier conduit au même identifiant local.

Pour remplacer une version existante, fermer les calculs en cours, remplacer le fichier et redémarrer l'application pour vider les modèles déjà chargés en mémoire. Conserver une copie de l'ancien poids et noter la date du changement.

## Ce qui détermine la compatibilité

| Fichier | Traitement dans AquaMeasure |
|---|---|
| .pt Ultralytics compatible | Import direct, diagnostic puis activation. |
| .onnx | Moteur ONNX ; le format des sorties doit correspondre au backend. |
| .pth RF-DETR | Moteur RF-DETR, avec variante reconnue ou précisée dans le catalogue. |
| .pt YOLOv5 historique | Entrée de catalogue avec backend yolov5 ; pas l'import .pt générique. |
| Nouvelle architecture | Mise à jour du moteur ou ajout d'un backend et de ses dépendances. |
| .engine TensorRT | Nécessite un environnement compatible ; la distribution CPU n'embarque pas TensorRT. |

Il n'existe pas de règle fiable « tout après v5 s'importe, tout avant v5 demande du code ». Les poids YOLOv5 historiques utilisent un autre chargement que les poids Ultralytics modernes. Un fichier plus récent peut aussi nécessiter une version plus récente d'Ultralytics ou une couche spécifique.

Pour un ancien .pt, ajouter une entrée JSON avec backend yolov5, comme MegaFishDetector. Renommer son extension ne convertit pas le modèle. Voir la [compatibilité YOLOv5](https://docs.ultralytics.com/models/yolov5/).

## Community Fish Detector

La distribution complète fournit CFD YOLOv12x et les variantes RF-DETR nano, small et medium du catalogue. Choisir l'entrée souhaitée puis comparer sur les mêmes images.

Les versions YOLOv12x utilisent Ultralytics. Les versions RF-DETR utilisent le moteur RF-DETR : elles ne sont pas interchangeables avec un poids YOLO. Pour une nouvelle publication, conserver son URL, son architecture, sa variante, sa résolution et son empreinte.

Si l'équipe publie un catalogue mis à jour, renseigner son URL dans Étendre, Catalogue distant, puis Mettre à jour. Télécharger les nouveaux poids lorsqu'ils sont proposés. Cette opération met à jour le catalogue et les ressources ; elle ne met pas à jour les bibliothèques Python de l'exécutable.

Source : [dépôt Community Fish Detector](https://github.com/filippovarini/community-fish-detector).

## SAM 3

AquaMeasure utilise SAM 3 pour détecter avec une consigne texte, par exemple fish ou underwater fish. Cette intégration produit des boîtes ; elle ne remplace pas le suivi ByteTrack par le tracker vidéo natif de SAM 3.

Le moteur Transformers est inclus dans la distribution complète. Les poids facebook/sam3 sont soumis à accès sur Hugging Face :

1. Ouvrir la page du modèle avec votre compte et obtenir l'accès demandé.
2. Créer un jeton de lecture autorisé pour ce dépôt.
3. Dans le gestionnaire, Étendre, utiliser le formulaire Hugging Face et enregistrer le jeton sur votre poste.
4. Choisir SAM 3 et lancer le premier test. Les poids sont téléchargés dans le cache Hugging Face.
5. Modifier ensuite le prompt si nécessaire ; les mêmes poids sont réutilisés.

Le téléchargement nécessite une connexion. Une fois les fichiers en cache, les usages suivants les réutilisent. Le temps de calcul peut être élevé sur CPU. Le paquet Windows livré est CPU ; pour une station GPU, préparer un environnement compatible et le tester séparément.

Ne pas diffuser un jeton personnel dans le catalogue ou l'installeur. Une mise à jour de la bibliothèque Transformers demande une nouvelle distribution ; un changement de dépôt peut se déclarer dans options.hf_model_id si le modèle conserve une architecture prise en charge.

Sources : [SAM 3 dans Transformers](https://huggingface.co/docs/transformers/model_doc/sam3) et [poids officiels facebook/sam3](https://huggingface.co/facebook/sam3).

## Ajouter une entrée de catalogue

Cette partie concerne les réglages techniques. Pour un fichier compatible, l'import depuis **Étendre** suffit.

Le fichier detectors.local.json se trouve dans camera_parameters de la racine de données utilisée. Exemple de structure :

```json
{
  "detectors": [
    {
      "id": "recif-yolo-v2",
      "label": "Récif version 2",
      "backend": "ultralytics",
      "bundled_paths": ["D:/Modeles/recif_v2.pt"],
      "imgsz": 1024,
      "default_conf": 0.4
    }
  ]
}
```

Pour YOLOv5 historique, remplacer backend par yolov5. Pour RF-DETR, utiliser rfdetr et préciser au besoin options.variant avec nano, small ou medium. Les chemins absolus sont pratiques pour un poste ; un catalogue partagé utilise plutôt des URL et noms de fichiers.

Une entrée téléchargeable ajoute download_url, filename et sha256. Le champ fish_classes limite les classes conservées d'un modèle multiclasse. Déclarer explicitement ces classes selon le modèle, sans reprendre une liste d'une autre version.

Ordre de priorité : catalogue livré, catalogue distant, catalogue local. Une entrée locale du même identifiant masque donc celle du catalogue distant.

## Ajouter une architecture

Dans la version source, créer une sous-classe de DetectorBackend dans src/plugins/detectors. Elle doit charger son modèle et renvoyer des boîtes au contrat commun. Un exemple inactif est fourni dans ce dossier.

Le plugin ne fournit pas automatiquement les bibliothèques dont il dépend. Pour un exécutable Windows, le développeur doit inclure ces bibliothèques dans le packaging et reconstruire l'application. Les utilisateurs continuent ensuite à importer les poids compatibles sans modifier le code.

## PC sans carte graphique

Sans carte graphique, la détection et Fishial tournent sur le processeur. AquaMeasure le reconnaît au démarrage et choisit alors **AquaMeasure rapide**, le détecteur générique au format ONNX. Ce choix ne s'applique que si aucun modèle n'a été choisi auparavant ; un choix fait dans **Détection IA** est conservé.

Temps mesurés le 29 novembre 2026 sur un Ryzen 7 5700X, sans carte graphique, avec l'image 9060 de la vidéo gauche (1920 × 1080, une trentaine de poissons visibles). Le PC était occupé à 70 à 100 % par d'autres calculs : au repos, les temps sont plus courts, l'ordre reste le même.

| Détecteur | Premier appel, chargement compris | Images suivantes | Poissons trouvés |
|---|---|---|---|
| AquaMeasure rapide (ONNX), conseillé | 0,6 à 1 s | 0,06 à 0,13 s | 17 |
| Secours AquaMeasure (même modèle, PyTorch) | 8 à 26 s | 0,2 à 7 s selon la charge | 19 |
| Community Fish Detector 1.00 (YOLOv12x, 1024 px) | 26 à 75 s | 14 à 42 s | 1 |
| Megalodon 2024 (YOLO11x) | 19 à 41 s | 10 à 16 s | 1 |
| MBARI 315k (YOLOv8) | 5 à 11 s | 9 à 10 s | 0 |

Non mesurés sur ce PC : les variantes RF-DETR (paquet rfdetr non installé) et MegaFishDetector (pandas et seaborn non installés, connexion requise au premier chargement).

Le détecteur Fishial (YOLO26 nano, 131 Mo, entrée native 640 px, inférence à 1280 px) a été mesuré le 7 décembre 2026 sur le même PC, au calme :

| Image | AquaMeasure rapide (ONNX) | Fishial à 1280 px |
|---|---|---|
| `left/gauche.MP4`, image 9060 | 18 poissons, cadres lâches ou vides | 27 poissons, cadres serrés |
| `left/gauche.MP4`, image 13650 | 12 cadres, dont des doublons | 23 poissons, cadres serrés |
| `left/Runcam6_0000 (1).MP4`, image 11902 | 4 poissons | 15 poissons |
| `LEFT_Runcam6_0010.MP4` (9 juillet), image 17400 | 29 cadres, dont un sur le tube de la caméra ; trouve le gros poisson jaune coupé par le bord | 28 poissons, sans le gros poisson jaune |
| `left/Runcam6_0001.MP4`, image 14775 | 14 poissons | 10 poissons |
| `LEFT_Runcam6_0010.MP4`, image 12000 (mire tenue dans l'eau, poissons autour) | 5 poissons | aucun poisson, deux cadres sur la personne |
| Temps par image | 0,03 à 0,05 s | 0,46 à 0,67 s |
| Premier appel, chargement compris | 0,15 à 0,2 s | 2,9 à 3,1 s |

Fishial trouve plus de petits poissons sur les vidéos de mai, mais pas sur celles du 9 juillet, et il encadre la personne qui tient la mire. Sur processeur, AquaMeasure rapide reste donc le choix d'office ; Fishial se choisit dans **Détection IA**. Sa détection tourne en arrière-plan : l'interface ne se fige pas pendant son chargement.

Le suivi d'un poisson garde toujours le petit détecteur (AquaMeasure rapide, en ONNX d'abord) pour contrôler le poisson suivi, quel que soit le détecteur choisi pour l'image arrêtée : Fishial en contrôleur est quatre à cinq fois plus lent et passe sur un autre poisson.

Fishial, sur la même image et le même PC : la première proposition demande environ 20 s, le temps de charger le modèle ; AquaMeasure la prépare en arrière-plan dès l'ouverture. Ensuite, comptez 1 à 4 s par poisson. Une détection complète de l'image avec une espèce proposée pour chacun des 17 poissons a pris 18 s. Exemple obtenu : le chirurgien jaune (en haut à droite du groupe) est proposé **Zebrasoma flavescens**, le chirurgien bleu **Paracanthurus hepatus**. La proposition reste à valider dans la fiche du poisson.

Sur processeur, AquaMeasure limite PyTorch à quatre fils de calcul (le quart des processeurs logiques, entre 1 et 4) : avec tous les cœurs, la vidéo et l'interface se disputent le processeur, et une image passe de 0,5 s à plus de 6 s. La variable d'environnement `AQUAMEASURE_CPU_THREADS` impose une autre valeur.

### Quand un moteur manque

Au lancement depuis les sources, `Lancer-AquaMeasure.bat` vérifie en moins d'une seconde que les composants sont installés. S'il en manque, il les installe et écrit le détail dans `logs\installation-moteurs.log`, à la racine de l'application. Si l'installation échoue, une fenêtre dit ce qui manque, ce qui reste indisponible et où lire le journal ; l'application démarre quand même et les cadres se tracent à la main.

Si le détecteur choisi n'a pas ses poids, la ligne **Détection IA** le dit et nomme le détecteur prêt sur ce PC à choisir à la place.

Si seule l'archive `fishial_classification_v0.10.2.zip` est présente dans `annotations\models` (`src\annotations\models` depuis les sources), Fishial l'extrait seul à sa première utilisation (quelques secondes, environ 370 Mo sur le disque). L'archive est conservée.

## Retrouver les fichiers

Les poids sont cherchés dans AQUAMEASURE_MODELS_DIR si défini, dans le dossier models de la racine de données configurée, puis dans les emplacements historiques de l'application. Les poids fournis par l'installeur se trouvent dans annotations/models à côté des ressources du programme.

Les préférences de modèle et les catalogues locaux sont dans camera_parameters. Les poids et le jeton SAM 3 suivent les emplacements du cache Hugging Face. Un déplacement de vidéos n'entraîne pas un déplacement de modèles.

La liste exacte de la distribution est dans models-manifest.json. Les modèles maison issus d'un entraînement utilisateur et les poids SAM 3 soumis à accès personnel ne sont pas remplacés par le paquet.

## Ajouter une espèce à Fishial

Le détecteur trouve les cadres. Fishial propose un nom pour chaque poisson. Vous pouvez compléter sa bibliothèque locale avec vos images, sans réentraîner le modèle.

1. Dans **Mesure**, ouvrez la fiche d'un poisson et renseignez famille, genre et espèce. Pour une nouvelle espèce, saisissez son nom scientifique sous la forme **Genre espèce**, puis **Enregistrer**.
2. Enregistrez plusieurs exemples nets de cette espèce, avec des cadres corrects et des vues variées. La bibliothèque utilise les images recadrées des observations validées.
3. Ouvrez **Données → Fishial**. Par défaut, il faut au moins cinq images ; ce seuil se règle dans **Réglages avancés**.
4. Quand la ligne est orange, cliquez **Ajouter à Fishial**. Si cette espèce possède déjà des références locales, le bouton s'appelle **Ajouter les nouvelles images**. Il affiche **À jour** quand il ne reste rien à ajouter.
5. Relancez une détection sur d'autres images pour vérifier les propositions. Corrigez les noms comme d'habitude dans la fiche du poisson.

![La bibliothèque locale indique les espèces disponibles et leurs références](images/06c2-exports-galerie-detail.png)

Chaque image fournit une référence numérique, appelée vecteur. Toutes les sessions de la même base locale contribuent à cette bibliothèque, y compris pour une espèce déjà connue de Fishial. Les poids du modèle restent inchangés ; rien n'est publié sur le service Fishial en ligne.

**Ajouter toutes les nouvelles images**, en haut de la liste, traite les espèces ayant atteint le seuil réglé. Les anciennes références sont conservées : avec 20 références puis 40 nouvelles images validées, seules les 40 nouvelles sont calculées. Les espèces sous le seuil restent en attente.

Dans la démonstration, **Demofish exemplaris** possède 21 références. Ce nom et ses attributions sont fictifs : ils montrent le parcours, mais ne doivent pas servir à une identification scientifique.

## Exporter les images Fishial

Dans **Données → Fishial**, cliquez **Exporter les images Fishial**, puis **Ouvrir le dossier**. L'export contient les images recadrées et leur manifeste avec les espèces associées, toutes sessions locales confondues.

Ce dossier sert à examiner ou partager les exemples. Pour réutiliser les références calculées sur un autre PC, utilisez le transfert ci-dessous.

## Transférer son Fishial local sur un autre PC

1. Sur le poste d’origine, cliquez **Ajouter toutes les nouvelles images** et attendez le bilan.
2. Dans **Passer sur un autre PC**, cliquez **Exporter mon Fishial local**, puis **Ouvrir le dossier**. Copiez **Fishial_local.zip** sur l’autre poste.
3. Sur le poste destinataire, cliquez **Importer un Fishial local** et choisissez le ZIP.

![Les commandes de transfert vers un autre poste](images/06d-fishial-transfert.png)

Le ZIP rassemble les références numériques déjà ajoutées à Fishial, leurs espèces et les clichés disponibles. Toutes les sessions locales et les références importées précédemment sont incluses. Le modèle Fishial de base doit être identique sur les deux postes ; l’application vérifie cette compatibilité avant l’import.

Les références existantes sont conservées. Un deuxième import du même ZIP n’ajoute aucun doublon. Si un même identifiant porte une correction différente, celle du poste destinataire est conservée et le bilan le signale. Les nouvelles observations peuvent ensuite enrichir les espèces importées comme les autres.

La bibliothèque fonctionne sans les vidéos d’origine et sans créer de poissons dans le registre. Les poids officiels restent ceux installés avec l’application. Le seuil minimum de références reste celui du poste destinataire, dans **Réglages avancés**.
