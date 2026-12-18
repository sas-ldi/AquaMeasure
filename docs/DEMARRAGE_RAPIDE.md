# AquaMeasure : démarrage rapide

Le parcours d'une sortie en six étapes. Chaque étape a son chapitre dans le [manuel utilisateur](MANUEL_UTILISATEUR.md).

Il vous faut les vidéos des deux caméras et la vidéo de la mire filmée le même jour, avec le même montage.

## 1. Créer une session

Une session réunit la mire et toutes les vidéos d'une sortie. Dans **Sessions**, cliquez **Nouvelle session**, donnez le lieu et la date, puis **Créer la session** (ou Entrée).

![Créer une session](images/01-session.png)

## 2. Ajouter les vidéos

Cliquez **Importer**, ou glissez les fichiers sur la fenêtre. Choisissez les vidéos de la caméra gauche, puis celles de la droite. L'application forme les paires et désigne comme mire celle où la mire est visible ; vérifiez dans la colonne **Devient**. Les autres paires sont des **prises**. Cliquez le bouton du bas, par exemple **Importer la mire et 2 prises**. Vous pourrez ajouter d'autres prises plus tard.

![Importer les vidéos et choisir la mire](images/02-importer.png)

## 3. Calibrer

En haut de la session, le bouton bleu dit toujours l'étape suivante. Cliquez **Synchroniser la mire** : la mire s'ouvre dans **Synchronisation**. Sous les vidéos, faites glisser les deux poignées de la barre pour encadrer le moment où la mire est filmée. Cliquez **Détecter le flash** : l'application cale les deux caméras sur l'éclair. Puis cliquez **Passer à la calibration**.

![Synchroniser la mire](images/03a-synchro-avant.png)

Flash non trouvé : voir le [manuel, chapitre 3](MANUEL_UTILISATEUR.md#3-synchroniser).

Vérifiez le modèle de mire (A3 ou 84 cm) et l'écartement des caméras mesuré sur le support, en mm. Puis **Lancer la calibration** (quelques minutes). Elle se fait une fois et sert à toutes les prises de la session.

![Résultat de la calibration](images/04-calibration.png)

## 4. Mesurer un poisson

Après la calibration, cliquez **Mesurer la prise 1** (le bouton bleu de la capture ci-dessus). Si la prise n'est pas encore synchronisée, ce bouton dit d'abord **Synchroniser la prise 1** : même geste que pour la mire. Mettez en pause avec **Espace** et cliquez le cadre du poisson, ou tracez-en un à la souris. Dans la fiche, tapez l'espèce, cliquez **Mesurer**, ajustez la tête (A) et la queue (B) sur les deux vues, puis **Enregistrer** (Ctrl+Entrée).

![Mesurer un poisson](images/05-mesure.png)

## 5. Marquer un comportement

Après l'enregistrement, le poisson reste sélectionné. **M** marque une bouchée à l'image affichée. **B** lance le suivi d'un broutage ; la même touche l'arrête et l'application calcule le trajet du poisson. Chaque marque s'ajoute à la liste de la fiche. **Ctrl+Z** annule le dernier geste.

![Marquer une bouchée ou suivre un broutage](images/06-comportement.png)

## 6. Exporter

Dans **Données**, onglet **Export**, laissez **Tableaux (CSV)** sélectionné et cliquez **Exporter les tableaux** : vous obtenez les tableaux et un classeur Excel. Les trois autres paquets servent à entraîner des modèles : détection, suivi et comportements, broutage. À la fin, **Ouvrir le dossier** montre le résultat.

![Exporter la session](images/07-export.png)

## Et ensuite

- Le bilan de la sortie (espèces, longueurs, événements) est dans **Sessions**, onglet **Bilan**.
- Vos données s'enregistrent toutes seules. Leur dossier se choisit dans **Édition → Préférences**, section **Emplacement des données**.
- Tous les gestes sont détaillés dans le [manuel utilisateur](MANUEL_UTILISATEUR.md).
