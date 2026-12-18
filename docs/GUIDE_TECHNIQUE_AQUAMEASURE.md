# AquaMeasure Guide technique

Ce guide décrit les calculs réellement appliqués, dans l'ordre du travail : synchronisation par flash, calibration sur mire ChArUco, redressement des images, mesure. Les gestes sont dans le [manuel utilisateur](MANUEL_UTILISATEUR.md), l'organisation du code dans le [guide développeur](GUIDE_DEVELOPPEUR.md).

Les calculs de vision sont dans `src/aquameasure.py` et s'appuient sur OpenCV. Les valeurs chiffrées citées ici sont les constantes du code.

## Vue d'ensemble

| Étape | Entrée | Sortie |
|---|---|---|
| Synchronisation | Deux vidéos | Un décalage en images entre la droite et la gauche |
| Calibration | Les deux vidéos de la mire, synchronisées | Matrices `K1`, `K2`, distorsions, rotation `R`, translation `T` |
| Redressement | `K1`, `K2`, `R`, `T` | Deux images où un même point est sur la même ligne |
| Mesure | Quatre points : A et B sur chaque vue | Deux positions 3D et leur distance en millimètres |

L'échelle vient d'une seule donnée : la taille d'une case de la mire. Une erreur de 2 % sur cette taille donne 2 % d'erreur sur toutes les longueurs.

## 1. Synchronisation par flash

### Ce qui est mesuré

Pour chaque vidéo, l'application calcule la luminosité moyenne de chaque image dans une fenêtre de temps, puis cherche un éclair dans cette courbe. Le décalage est :

```text
décalage = image du flash à droite − image du flash à gauche
```

« +3 images » signifie que le même instant arrive 3 images plus tard dans la vidéo droite. Cette convention est la même sur tous les écrans et dans les fichiers.

### Reconnaître un éclair

Un éclair est un front montant franc de la courbe de luminosité. Le bruit de la courbe est estimé par l'écart absolu médian des différences d'une image à la suivante. Un front est retenu si sa montée vaut au moins 6 fois ce bruit, et jugé net à partir de 8 fois. La montée peut s'étaler sur deux images, quand l'exposition est à cheval sur le flash. L'éclair doit retomber en moins de 3 secondes et la lumière d'avant doit être stable.

Les deux vidéos sont ensuite jugées ensemble. Le résultat a trois niveaux :

| Niveau | Condition | Ce que fait l'interface |
|---|---|---|
| Sûr | Un éclair net de chaque côté, qui dépasse le suivant d'au moins 50 %, de durées comparables | Le décalage est retenu |
| À vérifier | Plusieurs éclairs possibles | Jusqu'à 3 propositions, la plus probable d'abord |
| Introuvable | Aucun éclair d'un côté au moins | Synchronisation à la main |

### Les zones

Une lampe petite dans l'image pèse peu dans la moyenne de l'image entière. Quand l'image entière ne donne pas un flash sûr, chaque vidéo est rejugée sur une grille fixe de 8 × 6 zones, avec les mêmes critères, dans la zone au front le plus franc. L'utilisateur peut aussi tracer lui-même une zone sur chaque vue : seule cette zone est alors mesurée.

La recherche se fait au début des vidéos, puis à la fin.

### Début et fin utiles

Les deux poignées de la frise bornent la partie utile des vidéos. La calibration ne lit que cette fenêtre. Une image de la frise se convertit en image du fichier source par le décalage : c'est toujours l'index absolu dans le fichier qui est enregistré avec une observation.

## 2. Calibration sur mire ChArUco

### La mire

Une mire ChArUco est un damier dont les cases blanches portent des marqueurs ArUco. Chaque coin du damier a un identifiant, lu grâce aux marqueurs voisins. Deux conséquences pratiques : la mire peut être vue en partie seulement, et son orientation ne crée pas d'ambiguïté.

| Mire | Cases | Case | Marqueur | Dictionnaire |
|---|---|---|---|---|
| Petite mire A3 | 7 × 5 | 49,5 mm | 37 mm | DICT_5X5_100 |
| Grande mire 84 cm | 20 × 7 | 39 mm | 29 mm | DICT_5X5_100 |

Ces valeurs sont celles de `CHARUCO_PRESETS` (`settings_controller.py`). Mesurez toujours une case de la planche réellement imprimée. Une autre planche se décrit en mode personnalisé. La mire peut être tenue en long ou en large : le moteur essaie les deux sens.

### Le modèle

Un point de la mire `(X, Y, Z)`, en millimètres, se projette dans l'image en `(u, v)` :

```text
s · [u, v, 1]ᵀ = K · [R | t] · [X, Y, Z, 1]ᵀ

      | fx  0  cx |
K  =  |  0 fy  cy |
      |  0  0   1 |
```

`K` est la matrice intrinsèque : focales et point principal, en pixels. `R` et `t` sont la pose de la mire pour cette image. La distorsion de l'objectif s'ajoute par un modèle radial à deux coefficients : `k3` et `k4` sont fixés, la distorsion tangentielle est nulle et `fx = fy` (drapeaux `CALIB_FIX_K3`, `CALIB_FIX_K4`, `CALIB_ZERO_TANGENT_DIST`, `CALIB_FIX_ASPECT_RATIO`). Ce modèle court est plus stable avec des vues sous-marines peu variées.

### Le calcul

1. **Recherche de la mire.** Les deux vidéos sont parcourues entre le début et la fin utiles. Tant que la mire est absente, une image sur `scan_stride` est lue. Dès qu'elle apparaît, une rafale de `dense_window` images est lue au pas `dense_stride`. Les coins sont affinés au sous-pixel.
2. **Tri des vues.** Une vue a besoin d'au moins 6 coins. Pour chaque vue, la pose est estimée par `solvePnP` avec des intrinsèques par défaut : une vue dont l'erreur dépasse 2 px est écartée avant le calcul.
3. **Chaque caméra seule.** `calibrateCamera` estime `K` et la distorsion en minimisant l'erreur de reprojection sur les vues gardées.
4. **Les deux caméras.** Seuls les coins de même identifiant vus par les deux caméras au même instant servent, avec au moins 12 coins communs par paire. `stereoCalibrate` estime `R` et `T`, la rotation et la translation de la caméra droite par rapport à la gauche. Les intrinsèques de l'étape 3 sont fixés (`CALIB_FIX_INTRINSIC`).
5. **Élagage.** L'erreur de chaque paire est connue après ce premier calcul. Les paires au-delà de la moyenne plus 1,5 écart-type sont retirées et le calcul est refait une fois.

Les deux préréglages règlent seulement la quantité d'images lues :

| Préréglage | Vues par caméra | Paires stéréo | Pas hors mire | Rafale | Pas en rafale |
|---|---|---|---|---|---|
| Rapide | 50 | 50 | 8 | 12 | 3 |
| Complet | 80 | 120 | 6 | 18 | 1 |

### Les contrôles

L'erreur de reprojection est l'écart quadratique moyen, en pixels, entre les coins vus et les coins reprojetés par le modèle (RMSE). L'interface la classe ainsi :

| Erreur | Qualité affichée |
|---|---|
| moins de 0,5 px | Excellente |
| moins de 1 px | Bonne |
| moins de 2 px | Moyenne |
| 2 px et plus | Faible |

Trois autres contrôles sont faits :

- **Écartement.** La norme de `T` est la distance entre les deux caméras, en millimètres. Elle est comparée à l'écartement réglé par l'utilisateur. Un écart donne un avertissement, sans changer la qualité affichée.
- **Rotation relative.** `R` est décomposée en horizontal, vertical et roulis. Sur un support rigide, vertical et roulis restent proches de zéro.
- **Alignement vertical.** Après redressement, les coins de la mire sont reprojetés dans les deux vues et leur écart vertical est mesuré. Au-delà de 5 px la mesure est peu fiable. Au-delà de 15 px la calibration est rejetée. Une calibration dont l'erreur stéréo dépasse 12 px, ou l'erreur d'une caméra 5 px, est aussi rejetée.

Une erreur de reprojection faible dit que le modèle explique bien les points utilisés. Elle ne prouve pas la justesse des longueurs : seule la mesure d'un objet connu, à la distance de travail et à plusieurs endroits du champ, la vérifie. La calibration doit être faite dans l'eau, avec le montage de la campagne : la réfraction des caissons change la géométrie.

### Ce qui est enregistré

Le dossier de calibration contient `mtx1.npy`, `dist1.npy`, `mtx2.npy`, `dist2.npy`, `R.npy`, `T.npy` et les métadonnées du calcul. Chaque session garde la sienne. **Fichier → Exporter la calibration…** en fait une archive ZIP complète, à réimporter telle quelle : mélanger des matrices de deux calibrations donne un jeu incohérent.

## 3. Redressement

Le redressement (rectification) tourne virtuellement les deux caméras pour que leurs axes soient parallèles. `stereoRectify` calcule deux rotations `R1`, `R2` et deux matrices de projection `P1`, `P2`. `initUndistortRectifyMap` en tire, pour chaque pixel de l'image redressée, sa position dans l'image d'origine. `remap` construit l'image.

Dans les images redressées, un même point de la scène est sur la même ligne à gauche et à droite. On pointe donc la tête à gauche, puis on la cherche à droite sur la même ligne.

Deux cadrages coexistent :

| Cadrage | Paramètre | Usage |
|---|---|---|
| Mesure | `alpha = 0` | Seulement les pixels valides. C'est l'espace des points enregistrés. |
| Affichage | `alpha = 1` | Tout le champ des caméras, bords noirs compris. |

Les deux partagent `R1` et `R2`. Passer de l'un à l'autre est un simple changement d'échelle et de décalage par caméra, exact.

À l'arrêt, les vues montrent l'image redressée. En lecture, la vidéo est redressée à la volée avec les mêmes cartes quand la carte graphique le permet, pour que le cadrage ne change pas entre lecture et pause. Le voile sombre marque la zone qu'une seule caméra voit : un point y est sans correspondance, donc sans mesure.

## 4. Mesure

### De quatre points à une longueur

L'utilisateur pointe la tête (A) et la queue (B) sur chaque vue redressée. Chaque paire de points, gauche et droite, est triangulée avec `triangulatePoints` et les matrices `P1`, `P2`. Le résultat est une position 3D en millimètres dans le repère de la caméra gauche redressée. La longueur est la distance entre les deux positions :

```text
L = √[(XB − XA)² + (YB − YA)² + (ZB − ZA)²]
```

Le zoom ne change rien au calcul : les clics sont ramenés aux coordonnées de l'image redressée avant la triangulation.

### Profondeur et précision

Pour une paire redressée idéale, la profondeur d'un point se lit dans sa disparité, l'écart horizontal entre ses deux images :

```text
d = u_gauche − u_droite
Z = f · B / d
```

`f` est la focale en pixels, `B` l'écartement des caméras. Une erreur de pointage `σd` sur la disparité donne une erreur de profondeur :

```text
σZ ≈ Z² · σd / (f · B)
```

L'erreur croît avec le carré de la distance. Un poisson deux fois plus loin est quatre fois plus sensible à un pixel d'écart. Un grand écartement et un poisson proche améliorent la précision.

### Le bouton Mesurer

**Mesurer** pose A et B aux deux bouts du grand axe du cadre du poisson, puis cherche leur correspondance à droite le long de la même ligne, par corrélation d'un petit voisinage (`fish_sparse_measure.py`). C'est une proposition : le cadre ne connaît pas l'anatomie du poisson. L'utilisateur ajuste les quatre points.

### Longueur douteuse

Deux contrôles sont appliqués à chaque mesure. Ils n'interdisent rien : ils signalent, et le doute est enregistré avec la longueur.

| Contrôle | Règle |
|---|---|
| Même ligne | L'écart vertical entre le point gauche et le point droit ne dépasse pas 8 px, ou 5 fois l'erreur de calibration si elle est plus forte |
| Vraisemblance | La longueur est comprise entre 15 mm et 2 000 mm |

Une longueur douteuse gardée est comptée à part dans le Bilan et peut être exclue de la médiane, des moyennes et de l'histogramme. La règle est dans `src/annotations/src/annodb/measurement_doubt.py`, lue par la fiche, le registre et le bilan.

### Sources d'erreur

| Cause | Effet |
|---|---|
| Taille de case fausse | Erreur d'échelle sur toutes les longueurs |
| Support déplacé après la calibration | Géométrie fausse, souvent visible à l'écart vertical |
| Décalage de synchronisation faux | Deux positions différentes d'un poisson en mouvement |
| Point mal placé | Erreur sur une extrémité |
| Poisson lointain | Faible disparité, forte sensibilité au pixel |
| Poisson de biais, tête ou queue masquée | Points anatomiques incertains |
| Calibration hors de l'eau | Erreur systématique due à la réfraction |

La convention de longueur, totale ou à la fourche, se fixe pour la campagne. La calibration ne peut pas la corriger.

## 5. Suivi et événements

Un suivi produit une piste : la position du poisson image par image entre un début et une fin. Il part du cadre du poisson sur l'image de départ et suit ce seul poisson (`fish_track.SingleFishFollower`). Une position n'est gardée que si le détecteur la confirme. Quand le poisson est perdu, le suivi s'arrête sur la dernière image sûre et le dit. La piste porte la durée de l'événement suivi, par exemple un broutage. Un événement ponctuel, par exemple une bouchée, est daté par l'index de son image.

Une piste peut perdre le poisson lors d'un croisement ou d'un passage derrière un obstacle. Elle se relit avant d'être utilisée. La longueur d'un poisson appartient à l'image où il a été mesuré : elle n'est pas recalculée le long de la piste.

## 6. Coordonnées et numéros d'image

| Notion | Définition |
|---|---|
| Image absolue | Index dans le fichier vidéo, à partir de zéro |
| Image de la frise | Index après synchronisation et bornes utiles |
| Coordonnées brutes (`raw`) | Pixels de la vidéo d'origine |
| Coordonnées redressées (`stereo_rectified_left`) | Pixels de l'image gauche redressée, cadrage de mesure |

Les observations enregistrent leur repère d'image et leur espace de coordonnées. Les exports les conservent, avec la référence de la calibration utilisée.

## Références

- OpenCV, [calibration de caméra et reconstruction 3D](https://docs.opencv.org/4.x/d9/d0c/group__calib3d.html)
- OpenCV, [calibration avec une mire ChArUco](https://docs.opencv.org/4.x/da/d13/tutorial_aruco_calibration.html)
- Z. Zhang, « A flexible new technique for camera calibration », IEEE PAMI, 2000
- R. Hartley et A. Zisserman, *Multiple View Geometry in Computer Vision*, Cambridge University Press, 2003
