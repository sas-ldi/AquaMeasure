# AquaMeasure Manuel utilisateur

Ce manuel suit une sortie dans l'ordre où l'on travaille : créer la session, ajouter les vidéos, synchroniser, calibrer, mesurer, marquer les comportements, relire, exporter. Pour une première prise en main, le [démarrage rapide](DEMARRAGE_RAPIDE.md) tient en une page.

Sur chaque capture, les repères numérotés en ambre renvoient à la liste placée dessous.

## Les mots de l'application

| Mot | Ce qu'il désigne |
|---|---|
| Session | Une sortie sur un site : une mire et les vidéos filmées ce jour-là. |
| Prise | Une paire de vidéos, caméra gauche et caméra droite, filmées en même temps. |
| Mire | La planche à damier filmée au début de la sortie. Elle sert à calibrer. |
| Calibration | Le calcul qui donne la position des deux caméras. Sans elle, pas de millimètres. |
| Fiche | Le panneau d'un poisson : espèce, longueur, événements. |
| Registre | Le tableau des poissons enregistrés dans la prise ouverte. |
| Événement | Ce que fait un poisson : un instant (bouchée) ou une durée suivie (broutage). |

La barre du haut porte le menu, les cinq onglets (**Sessions**, **Synchronisation**, **Calibration**, **Mesure**, **Données**), la session ouverte avec ses prises, et les préférences. Le nom de la session ouverte s'affiche aussi dans le titre de la fenêtre.

## Premier lancement

Au lancement, le logo de l'IRD s'affiche pendant le chargement, puis l'application s'ouvre sur **Sessions**.

- **Les modèles de détection.** L'installateur Windows les fournit. Depuis les sources, ouvrez **Outils → Gérer les modèles de détection…** et téléchargez-en un. Sans modèle, tout fonctionne : vous tracez les cadres des poissons à la main.
- **Votre nom.** Au premier poisson enregistré, l'application demande qui annote. **Noter ce nom et enregistrer** l'écrit avec ce poisson et les suivants ; **Plus tard** enregistre sans nom. Le nom se change dans les préférences, section **Identité**.
- **Le dossier des données.** Il est écrit en bas de la liste des sessions ; **Changer** le déplace.

**Aide → À propos d'AquaMeasure** donne la version installée.

## 1. Créer une session

1. Ouvrez **Sessions** et cliquez **Nouvelle session**.
2. Donnez le **lieu** et la **date** de la sortie. Le nom et les notes sont facultatifs.
3. Cliquez **Créer la session**, ou appuyez sur **Entrée**.

![Nouvelle session](images/01-session.png)

1. Le lieu : site de plongée ou point de dépôt des caméras. Obligatoire.
2. La date de la sortie, au format AAAA-MM-JJ. Obligatoire.
3. **Créer la session**.

La session apparaît dans la liste de gauche et s'ouvre à droite. Il n'y a pas de bouton pour enregistrer : tout ce que vous faites est gardé.

![Une session avec sa mire et ses prises](images/01b-session-ouverte.png)

1. Le bouton bleu dit l'étape suivante de la session et y mène.
2. **Importer** ajoute des vidéos.
3. La calibration de la session.
4. Les prises, avec leur statut et le nombre de poissons.
5. **Préparation** et **Bilan** : les deux vues de la session.
6. **Exporter la session**.

Dans la liste des sessions :

- un clic choisit une session, un double-clic lance son étape suivante ;
- un clic droit ouvre **Renommer**, **Ouvrir le dossier des vidéos** et **Supprimer la session** ;
- le champ **Rechercher** (Ctrl+F) et les filtres **Lieu**, **Période**, **Vidéos introuvables**, **Non calibrées**, **Reste à mesurer** réduisent la liste ; **Tout effacer** les retire ;
- **Trier** range par date, nom, lieu, dernière modification, nombre de poissons ou avancement.

Une session qui contient des vidéos ne se supprime pas : le menu **…** propose **Marquer terminée**. Elle reste consultable et se rouvre par **Rouvrir la session**.

## 2. Ajouter les vidéos

Toutes les vidéos entrent par le bouton **Importer**, présent dans la session et dans la barre du haut. Vous pouvez aussi glisser les fichiers depuis l'Explorateur sur la fenêtre.

1. Cliquez **Importer**, puis **Depuis le PC**.
2. Choisissez les vidéos de la caméra gauche, puis celles de la caméra droite. Vous pouvez en choisir plusieurs à la fois.
3. L'application forme les paires. Si une paire est fausse, les flèches **Décaler** montent ou descendent une caméra d'un cran.
4. Dans la colonne **Devient**, choisissez le rôle de chaque paire : **Prise**, **Mire**, ou **Mire et prise** quand la mire et les poissons sont dans le même fichier.
5. Le bouton du bas dit ce qui sera créé, par exemple « Importer la mire et 3 prises ». Cliquez-le.

![Importer les vidéos](images/02-importer.png)

1. Le choix des fichiers de chaque caméra.
2. Les paires formées, avec une image, la durée et l'état de chaque vidéo.
3. La colonne **Devient** : le rôle de la paire.
4. **Décaler**, si les fichiers d'une caméra sont décalés d'un rang.
5. Le bouton d'import.

Ce qu'il faut savoir :

- Les vidéos ne sont ni copiées ni déplacées. Gardez le disque branché pendant le travail.
- Une vidéo illisible ou incomplète est refusée, avec sa raison.
- Si la session n'a pas encore de mire, l'application propose la paire qui y ressemble. Changez-la dans **Devient** si elle se trompe.
- **Une session accepte autant de prises que vous voulez.** Pour en ajouter plus tard, cliquez de nouveau **Importer** : les prises déjà là ne bougent pas.

La fenêtre **Importer** propose deux autres chemins :

- **Réutiliser la vidéo de la mire comme prise** : la paire de la mire devient aussi une prise, avec la même synchronisation.
- **Rouvrir une paire existante** : rouvre la mire ou une prise déjà importée, de cette session ou d'une autre.

### Passer d'une prise à l'autre

Sur **Synchronisation**, **Calibration** et **Mesure**, la barre du haut montre la session ouverte et ses prises, nommées par leur rang et leur heure de début, par exemple « Prise 3 · 08:52 ».

![La barre de session](images/02b-barre-session.png)

1. Le nom de la session. Le crayon le renomme.
2. La mire et les prises : un clic en ouvre une sur la page affichée.
3. **Importer**.

Quand les prises ne tiennent plus dans la barre, des flèches passent à la prise précédente ou suivante (Ctrl+Page précédente, Ctrl+Page suivante) et un menu les liste toutes.

Un clic droit sur une prise la renomme. Une prise pas encore synchronisée porte la pastille **À synchroniser** ; la fiche du poisson le rappelle aussi, sans rien bloquer.

Dans **Sessions**, chaque ligne de prise a deux boutons :

- la croix **Retirer la prise** l'enlève de la session, sans toucher aux vidéos. Une prise qui porte déjà des poissons ne se retire pas ;
- le menu **…** la renomme ou la déplace vers une autre session. Il n'apparaît que s'il existe une autre session.

Si un fichier a changé de place, la prise l'indique et propose **Indiquer le dossier des vidéos**. La vidéo est reconnue par son contenu : ses mesures restent.

## 3. Synchroniser

Les deux caméras ne démarrent jamais à la même image. La synchronisation mesure ce décalage grâce au flash déclenché devant les deux caméras. Elle se fait pour la mire, puis pour chaque prise.

1. Ouvrez la mire ou une prise : l'onglet **Synchronisation** affiche ses deux vidéos.
2. Cliquez **Détecter le flash**. L'application cherche l'éclair au début des vidéos, puis à la fin.
3. Lisez le résultat :
   - **Synchronisée** : le décalage est retenu, vous pouvez continuer.
   - **Flash à vérifier** : les deux images proposées sont affichées côte à côte. Si elles montrent le même éclair, cliquez **Valider ce décalage**. Sinon **Autre proposition** montre l'éclair suivant.
   - **Flash non trouvé** : voir ci-dessous.
4. Tirez les deux poignées de la frise pour garder la partie utile de la vidéo, celle filmée sous l'eau. Pour la mire, serrez-les autour du passage de la mire : la calibration ne lit que cette partie.
5. Cliquez **Passer à la calibration** pour la mire, ou **Mesurer la prise** pour une prise.

![Synchronisation](images/03-synchronisation.png)

1. Le résultat de la détection.
2. Le décalage retenu, en nombre d'images, avec son sens : « +3 images » veut dire que la droite est en retard de 3 images.
3. Les poignées de début et de fin utiles.
4. Le bouton de l'étape suivante.

### Quand le flash n'est pas trouvé

![Flash à vérifier](images/03b-synchro-a-verifier.png)

1. **Autre proposition** passe à l'éclair suivant.
2. **Valider ce décalage** retient les deux images affichées.
3. **Flash manuel** désigne vous-même l'image du flash sur une caméra.

- **Le flash est petit dans l'image, ou quelqu'un passe devant** : tracez un rectangle autour du flash sur chaque vue. Seule cette zone compte et la détection repart dès que les deux zones sont posées.
- **Aucun éclair exploitable** : placez les deux vues sur le même instant (le flash, ou un geste visible des deux côtés), puis cliquez **Caler sur les images affichées**.
- **Les prises sont des fichiers horaires d'un même enregistrement, sans coupure** : **Reprendre le décalage de la prise précédente** applique le décalage sans chercher de flash. Vérifiez les vidéos avant de valider.

Dans le lecteur : **Espace** lance ou arrête la lecture, **←** et **→** avancent d'une image, **Ctrl+G** va à une image ou à un temps (1204, 0:40.13).

## 4. Calibrer

La calibration repère la mire dans les deux vidéos, corrige la déformation des objectifs et calcule la position des caméras l'une par rapport à l'autre. Elle se fait une fois par session, tant que le montage ne bouge pas.

1. Synchronisez la mire, puis ouvrez **Calibration**.
2. Vérifiez la **mire** : petite mire A3 de 7 × 5 cases ou grande mire de 84 cm de 20 × 7 cases. Le sens n'a pas d'importance. Pour une autre planche, choisissez **Personnalisée** et entrez ses dimensions.
3. Vérifiez l'**écartement des caméras** en millimètres, mesuré sur le support.
4. Cliquez **Lancer la calibration**. La ligne d'attente dit où en est l'analyse, par exemple « Image 1 234 / 9 629 », et le temps restant.
5. Lisez le résultat, puis cliquez le bouton bleu de droite : il mène à l'étape suivante, par exemple **Synchroniser la prise 1** ou **Mesurer la prise 1**.

![Calibration](images/04-calibration.png)

1. La mire choisie.
2. L'écartement des caméras.
3. **Lancer la calibration**. Une fois faite, le bouton devient **Relancer la calibration**.
4. Le résultat : erreur, écartement mesuré, rotation.
5. L'étape suivante, ici **Mesurer la prise 1**.

### Lire le résultat

| Ligne | Ce qu'il faut regarder |
|---|---|
| Erreur de calibration, en pixels | Plus elle est petite, mieux c'est. Sous 0,5 px : excellente. Sous 1 px : bonne. Sous 2 px : moyenne. Au-delà : faible, refaites-la. |
| Écartement mesuré | Il doit être proche de celui du support. S'il s'en écarte, un avertissement l'écrit : « Écartement mesuré 603 mm, réglé 800 mm. » |
| Rotation relative | L'angle entre les deux caméras, détaillé en horizontal, vertical et roulis. |

Une bonne erreur ne suffit pas. Avant une campagne, mesurez un objet de longueur connue à la distance habituelle des poissons.

### Les réglages

![Réglages de la mire](images/04b-mire.png)

1. Le choix de la mire.
2. Le nombre de cases en largeur et en hauteur.
3. La taille d'une case et d'un marqueur, en millimètres. Mesurez une case à la règle : c'est elle qui donne l'échelle.

![Paramètres de calibration](images/04c-parametres-calibration.png)

1. **Rapide** ou **Complet**. Rapide suffit pour commencer ; Complet lit plus d'images et prend plus de temps.
2. La durée estimée du calcul.

Ces deux fenêtres s'ouvrent depuis le panneau de gauche ou par **Édition → Réglages de la mire…** et **Réglages de la calibration…**. **Outils → Imprimer la mire…** produit le fichier à imprimer, à l'échelle réelle.

Pour réutiliser une calibration : **Fichier → Exporter la calibration…** en fait un ZIP, **Fichier → Importer une calibration…** le recharge. Dans **Sessions**, **Reprendre la calibration d'une autre session** évite de la refaire quand le montage est le même.

## 5. Mesurer un poisson

Ouvrez une prise synchronisée dans **Mesure**. Les deux vues sont côte à côte, la lecture est dessous, la fiche du poisson à droite, le registre en bas.

1. Avancez dans la vidéo et mettez en pause avec **Espace** sur une image nette.
2. Cliquez le cadre du poisson, sur la vue gauche ou la vue droite. S'il n'a pas de cadre, tracez-en un en glissant la souris.
3. Dans la fiche, tapez l'espèce, le genre ou la famille et choisissez dans la liste. Si une proposition est affichée, un clic la prend.
4. Cliquez **Mesurer** : l'application pose la tête (A) et la queue (B) d'après le cadre.
5. Ajustez A et B sur les deux vues. Visez le même point du poisson à gauche et à droite.
6. Cliquez **Enregistrer** (Ctrl+Entrée). Le poisson s'ajoute au registre et la fiche reste ouverte.

![Mesurer un poisson](images/05-mesure.png)

1. La fiche du poisson choisi.
2. Le champ **Espèce**.
3. **Mesurer**.
4. **Enregistrer**.
5. La lecture et la frise des événements.
6. Le registre de la prise.

### La fiche

![La fiche d'un poisson](images/05b-fiche.png)

1. L'espèce. Le genre et la famille se remplissent seuls, sur la ligne du dessous.
2. La longueur en millimètres, calculée dès que A et B sont posés sur les deux vues.
3. L'état : **Non enregistré**, **Modifié** ou **Enregistré**.
4. Le menu **Autres gestes** : mesurer à nouveau, effacer les points, retirer la mesure, supprimer ce poisson.

Avant la mesure, les pastilles **A** et **B** à côté de **Mesurer** disent quels points sont posés. Sous le champ **Espèce**, les propositions de Fishial s'affichent avec leur score ; « Fishial hésite » signale qu'aucune ne se détache.

- **Sans espèce sûre** : **Enregistrer sans espèce** garde le poisson « non identifié », à nommer plus tard.
- **Sans longueur** : la longueur est facultative. La fiche dit « sans longueur », ou « 3 points sur 4, sans longueur » s'il manque un point.
- **Longueur douteuse** : si les points gauche et droit ne désignent pas le même endroit, ou si la longueur est invraisemblable, la fiche le dit et propose de reprendre le point à droite. Vous pouvez la garder : le doute est enregistré avec elle et le Bilan la compte à part.
- **Hors champ** : le voile sombre sur les vues marque ce qu'une seule caméra voit. Un poisson sous le voile ne peut pas être mesuré.

### Voir et pointer

| Geste | Effet |
|---|---|
| Espace | Lecture ou pause |
| ← / → | Image précédente ou suivante |
| Ctrl+← / Ctrl+→ | Saut en arrière ou en avant. Un clic droit sur le bouton règle sa longueur. |
| Ctrl+G | Aller à une image ou à un temps |
| Molette, + / − | Zoom sous le curseur |
| 0 | Revenir au cadrage d'origine |
| Z, ou double-clic sur le poisson | Cadrer le poisson sur les deux vues |
| Clic sur un point, puis flèches | Déplacer le point d'1 pixel (10 avec Maj) |
| Suppr | Retirer le point tenu |
| Clic dans le vide, ou Échap | Lâcher le poisson |
| Ctrl+E | Aller au champ Espèce |
| Ctrl+F | Chercher dans le registre |
| Ctrl+Maj+F | Vidéos en grand, sans fiche ni registre |
| F11 | Plein écran |

La pastille **i** sous les vidéos rappelle ces raccourcis. Les séparations entre la fiche, les vues et le registre se tirent à la souris ; leur taille est retenue.

### La détection automatique

Le bouton à curseurs **Réglages**, à droite de la ligne de lecture, ouvre le tiroir de la détection. L'IA propose des cadres autour des poissons ; vous gardez ce qui est juste. **Détecter à chaque pause** encadre les poissons dès que la vidéo s'arrête. Le choix et l'ajout de modèles sont décrits dans le [guide des modèles IA](DETECTEURS.md).

L'espèce proposée dans la fiche vient de Fishial et de vos propres poissons validés. Elle reste une proposition : rien n'est enregistré sans votre clic.

## 6. Marquer un comportement

Deux gestes, sur le poisson choisi :

| Geste | Touche par défaut | Ce qu'il enregistre |
|---|---|---|
| **Marquer un instant** | **M** pour Bouchée | Un événement à l'image affichée. Fonctionne aussi pendant la lecture. |
| **Suivre** | **B** pour Broutage | Une durée et le trajet du poisson, du début à la fin. |

Pour une bouchée : appuyez sur **M**, ou cliquez **Bouchée** sous **Marquer un instant**. **Maj+M** la retire.

Pour un broutage :

1. Placez-vous au début du broutage, sur une image où le poisson a son cadre. Sans cadre, la durée est enregistrée sans trajet.
2. Appuyez sur **B**, ou cliquez **Broutage** sous **Suivre**. Le compteur démarre.
3. Avancez jusqu'à la fin du broutage.
4. Appuyez de nouveau sur **B**. L'application calcule le trajet du poisson entre les deux images. **Arrêter** interrompt le calcul.

![Marquer un comportement](images/06-comportement.png)

1. **Marquer un instant** : un bouton par type ponctuel.
2. **Suivre** : un bouton par type de durée.
3. La liste datée des événements du poisson. Un clic revient à l'image ; la croix retire l'événement.
4. La frise : chaque marque à sa place dans la vidéo.

Un poisson peut porter plusieurs bouchées et plusieurs broutages. Le **+** à côté des boutons crée un nouveau type sur place. Les couleurs, les icônes et les touches se règlent dans les [préférences](#10-régler-les-préférences).

## 7. Corriger

### Annuler

**Ctrl+Z** annule le dernier geste dans Mesure : un point, une espèce, un enregistrement, un événement, un poisson supprimé. **Ctrl+Y** ou **Ctrl+Maj+Z** le rétablit. Les deux commandes sont aussi dans le menu **Édition**, qui nomme le geste concerné.

### Supprimer un poisson

Choisissez le poisson et appuyez sur **Suppr** dans le registre, ou passez par **Autres gestes → Supprimer ce poisson**. Aucune question n'est posée : une ligne **Annuler la suppression** reste affichée et Ctrl+Z le remet.

### Le registre

Le registre se manie comme un tableur.

![Le registre](images/06b-registre.png)

1. Un clic sur un titre trie la colonne, un second inverse le sens, un troisième revient à l'ordre d'origine. Le bord d'un titre se tire pour régler la largeur.
2. La recherche (Ctrl+F) filtre pendant la frappe, sur le nom commun ou le nom latin.
3. Le clic droit sur une ligne : **Copier**, **Supprimer**, **Aller à l'image**.

| Geste | Effet |
|---|---|
| Clic sur une ligne | Ouvre le poisson et va à son image |
| ↑ / ↓ | Ligne précédente ou suivante |
| Double-clic sur **Espèce** ou **Nom latin**, ou Entrée | Modifier la case. Entrée valide, Échap annule. |
| Tab / Maj+Tab | Case modifiable suivante ou précédente |
| Ctrl+clic, Maj+clic, Ctrl+A | Choisir plusieurs lignes |
| Ctrl+C | Copier les lignes choisies, à coller dans Excel |
| Suppr | Supprimer le poisson |

La colonne **Temps** donne l'instant du poisson dans sa vidéo. Pour un poisson d'une autre prise, elle dit sa prise et son instant, par exemple « Prise 1 · 00:30 ».

Si vous quittez un poisson modifié sans l'enregistrer, la fiche demande : **Enregistrer**, **Abandonner** ou rester. Il en va de même à la fermeture de l'application.

## 8. Lire le bilan

Dans **Sessions**, choisissez la session et ouvrez l'onglet **Bilan**.

![Le bilan d'une session](images/08-bilan.png)

1. Les quatre chiffres : poissons, espèces, longueur médiane, événements.
2. Le tableau des espèces : effectif, longueur moyenne, minimum et maximum.
3. L'histogramme des longueurs.
4. Le détail par prise. **Ouvrir** mène à la prise.
5. Les filtres du tableau des poissons : recherche (Ctrl+F), prise, espèce, événements, mesures.
6. Le tableau des poissons. Il se trie et se copie comme le registre.

- Un clic sur un chiffre, une espèce, une prise ou une barre de l'histogramme filtre le tableau des poissons. Le compteur dit « 12 sur 48 » et **Tout effacer** retire les filtres.
- Un clic droit sur un poisson : **Copier**, **Aller à l'image**.
- Les longueurs douteuses sont comptées à part. **Exclure** ou **Inclure** décide si elles entrent dans la médiane, les moyennes et l'histogramme.
- Pour plusieurs sessions : cochez-les dans la liste, puis **Bilan de ces sessions** ou **Exporter ces sessions**.

Les chiffres du bilan sont ceux de l'export.

## 9. Exporter

Ouvrez **Données**, onglet **Export**, ou cliquez **Exporter la session** dans **Sessions**. L'export couvre toutes les prises de la session.

![Exporter](images/07-export.png)

1. Les quatre paquets.
2. Le bouton d'export du paquet choisi.
3. **Exporter vers…** choisit le dossier de sortie. Il est retenu pour les exports suivants.
4. **Réglages avancés** : découpage entraînement, validation, test ; images par seconde du jeu broutage.

| Paquet | Contenu | Pour qui |
|---|---|---|
| **Tableaux (CSV)** | Une ligne par poisson, les événements, les comptages, les pistes, et le classeur `tableaux.xlsx` qui réunit le tout | Analyse dans Excel ou R |
| **Détection (YOLO / COCO)** | Les images des poissons et leurs cadres, les espèces validées comme classes | Réentraîner la détection |
| **Suivi et comportements** | Les pistes image par image et les événements datés (COCO-VID, MOTChallenge) | Réentraîner le suivi |
| **Jeu broutage** | Chaque broutage ou bouchée sur la piste de son poisson, autant d'extraits sans événement, et un LISEZ-MOI | Entraîner la détection du broutage |

À la fin, **Ouvrir le dossier** montre le résultat. Chaque export est daté et n'écrase pas le précédent.

- **Excel** : ouvrez `tableaux.xlsx`, une feuille par tableau. Les CSV restent la référence pour R : séparateur virgule, point décimal, UTF-8. Le fichier `dictionnaire.csv` explique chaque colonne et son unité.
- **Vidéo manquante** : l'export le dit et propose **Continuer avec les vidéos disponibles**. Il est alors marqué incomplet.
- **Paquet grisé** : son message dit ce qui manque, par exemple un poisson suivi pour le jeu broutage.

L'onglet **Fishial** réunit vos poissons validés pour améliorer la proposition d'espèce et les transférer vers un autre PC. Voir le [guide des modèles IA](DETECTEURS.md).

## 10. Régler les préférences

**Édition → Préférences…**, ou le bouton **Préférences** en haut à droite.

### Les comportements

![Les types de comportements](images/09-comportements.png)

1. Le nom du nouveau type.
2. **Ponctuel** (un instant) ou **Durée** (un suivi).
3. **Ajouter**.
4. La pastille : un clic choisit la couleur du type et son icône, un pictogramme de la liste ou une image de votre PC (**Image…**). Elle s'affiche sur les boutons, dans la liste des événements et sur la frise.
5. **Touche** : la lettre qui pose ce type au clavier.

**Bouchée** et **Broutage** existent d'origine. Un type déjà utilisé ne se supprime pas : **Désactiver** le retire des boutons et garde ses annotations.

### Les données et les sauvegardes

![Emplacement des données et sauvegardes](images/09b-sauvegardes.png)

1. **Sauvegarder maintenant** crée une sauvegarde datée dans le dossier des données.
2. **Sauvegarder vers…** fait la même sauvegarde sur un disque externe ou une clé.
3. **Sauvegarde automatique à la fermeture** : une par jour.
4. Les sauvegardes existantes. **Restaurer…** remet l'application dans cet état au prochain démarrage, après une copie de l'état actuel.

- **Emplacement des données** : le dossier où l'application range la base, les calibrations, les exports et les vignettes. **Modifier…** le déplace et propose de copier les données. L'ancien dossier n'est jamais effacé.
- **Les vidéos ne sont pas dans la sauvegarde.** Gardez-les sur leur disque, avec une copie ailleurs.
- **Identité** : le nom de l'annotateur est enregistré avec chaque poisson et chaque événement.
- **Propositions de l'IA** : par défaut, Fishial propose toutes ses espèces. Cochez **Limiter les propositions de l'IA aux espèces de Madagascar** pour qu'une espèce hors de la liste remonte à son genre ou à sa famille, ou ne soit pas proposée. La recherche manuelle garde toutes les espèces.

## Si quelque chose bloque

| Ce que vous voyez | Quoi faire |
|---|---|
| Une prise est marquée introuvable | Rebranchez le disque, ou cliquez **Indiquer le dossier des vidéos**. |
| « Fichier OneDrive pas encore sur ce PC » | Dans l'Explorateur, clic droit sur le fichier, « Toujours conserver sur cet appareil ». |
| Flash non trouvé | Encadrez le flash sur les deux vues, ou calez à la main. Voir [Synchroniser](#3-synchroniser). |
| Calibration faible | Vérifiez le choix de la mire et la taille des cases, serrez le début et la fin autour de la mire, relancez en **Complet**. |
| Écartement mesuré loin de l'écartement réglé | Vérifiez la taille des cases et l'ordre gauche et droite des vidéos. |
| Longueur douteuse | Reprenez le point à droite, sur la même ligne qu'à gauche. Vérifiez aussi la synchronisation de la prise. |
| Aucun cadre proposé | Tracez le cadre à la souris, ou choisissez un autre modèle dans **Réglages**. |
| Le clavier ne répond pas dans Mesure | Cliquez sur une vue ou appuyez sur Échap : le clavier revient à la vidéo. |
| Un export est grisé | Lisez le message sous le bouton : il dit ce qui manque. |
