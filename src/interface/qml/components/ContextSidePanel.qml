import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Rectangle {
    id: root

    function fileName(path) {
        if (!path || path.length === 0)
            return ""
        const i = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"))
        return i >= 0 ? path.substring(i + 1) : path
    }

    // Les vidéos entrent par un seul geste, « Importer » (30/11/2026) : la
    // fenêtre Importer de la barre de session. Ce volet ne charge plus rien
    // lui-même : il dit d'où vient la paire affichée (carte d'origine) et
    // renvoie à Importer.
    readonly property bool sessionOpen: typeof Sessions !== "undefined" && Sessions !== null
                                        && Sessions.hasActiveSession === true
    readonly property bool sessionsApi: typeof Sessions !== "undefined" && Sessions !== null
    // Sans session ouverte, aucun import : on mène à « Nouvelle session ».
    function needSession() {
        if (!root.sessionsApi || root.sessionOpen || typeof Sessions.requestNewSession !== "function")
            return false
        Sessions.requestNewSession()
        return true
    }
    readonly property var origin: root.sessionsApi && Sessions.pairOrigin ? Sessions.pairOrigin : ({})
    // Dernier dossier d'un chemin, lisible en entier.
    function lastFolder(path) {
        let s = String(path || "")
        while (s.length > 1 && (s.endsWith("/") || s.endsWith("\\")))
            s = s.substring(0, s.length - 1)
        const cut = Math.max(s.lastIndexOf("/"), s.lastIndexOf("\\"))
        return cut >= 0 ? s.substring(cut + 1) : s
    }
    // Un nom de fichier peut passer à la ligne après « _ », « - » ou « . ».
    function breakable(name) {
        return String(name || "").replace(/([_.\-])/g, "$1\u200B")
    }

    // D'où vient la paire affichée, en clair : prise ou mire, synchronisée
    // ou non, les deux fichiers et leur dossier ; en Mesure, « Rouvrir la
    // prise ». Les vidéos entrent par « Importer », dans la barre de session. `fallbackLeft/Right` : les vidéos de la
    // page quand aucune session ne dit leur origine.
    component OriginCard: ColumnLayout {
        id: oc
        property string fallbackLeft: ""
        property string fallbackRight: ""
        property bool showReopen: false
        signal reopen()
        readonly property bool known: String(root.origin.kind || "").length > 0
        readonly property string leftName: oc.known ? String(root.origin.leftName || "") : root.fileName(oc.fallbackLeft)
        readonly property string rightName: oc.known ? String(root.origin.rightName || "") : root.fileName(oc.fallbackRight)
        readonly property bool empty: oc.leftName.length === 0 && oc.rightName.length === 0
        readonly property bool synced: oc.known && root.origin.synced === true
        Layout.fillWidth: true
        spacing: Theme.s2

        Rectangle {
            objectName: "pairOriginCard"
            Layout.fillWidth: true
            implicitHeight: ocCol.implicitHeight + Theme.s3 * 2
            radius: Theme.radiusSm
            color: Theme.panel2
            border.color: Theme.border2
            border.width: 1
            ColumnLayout {
                id: ocCol
                x: Theme.s3
                y: Theme.s3
                width: parent.width - Theme.s3 * 2
                spacing: Theme.s1
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s2
                    Rectangle {
                        Layout.preferredWidth: 8
                        Layout.preferredHeight: 8
                        radius: 4
                        visible: !oc.empty
                        color: oc.synced ? Theme.ok : Theme.warn
                    }
                    AppLabel {
                        objectName: "pairOriginLabel"
                        Layout.fillWidth: true
                        text: oc.empty ? qsTr("Aucune vidéo chargée")
                            : (oc.known
                               ? qsTr("%1 · %2").arg(String(root.origin.label || ""))
                                   .arg(oc.synced ? qsTr("décalage : %1").arg(String(root.origin.offsetText || ""))
                                                  : qsTr("à synchroniser"))
                               : qsTr("Vidéos chargées"))
                        font.pixelSize: Theme.fzSm
                        font.weight: Font.DemiBold
                        color: oc.empty ? Theme.textMuted : Theme.text
                        wrapMode: Text.WordWrap
                    }
                }
                // Une ligne par caméra, coupée au milieu : le numéro du
                // fichier reste lisible dans un volet étroit.
                Repeater {
                    model: oc.empty ? [] : [
                        { side: qsTr("G"), name: oc.leftName || qsTr("vidéo gauche manquante") },
                        { side: qsTr("D"), name: oc.rightName || qsTr("vidéo droite manquante") }
                    ]
                    delegate: AppLabel {
                        required property var modelData
                        objectName: "pairOriginFiles"
                        Layout.fillWidth: true
                        // Le nom entier : il passe à la ligne après un « _ »
                        // ou un « . » quand le volet est étroit, jamais coupé
                        // au milieu tant que deux lignes suffisent.
                        text: qsTr("%1  %2").arg(modelData.side).arg(root.breakable(modelData.name))
                        font.pixelSize: Theme.fzSm
                        color: Theme.text
                        wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                        maximumLineCount: 2
                        elide: Text.ElideMiddle
                    }
                }
                // Le dernier dossier en clair, le chemin complet au survol.
                AppLabel {
                    objectName: "pairOriginFolder"
                    visible: oc.known && String(root.origin.folder || "").length > 0
                    Layout.fillWidth: true
                    text: qsTr("Dossier %1").arg(root.breakable(root.lastFolder(root.origin.folder)))
                    font.pixelSize: Theme.fzXs
                    color: Theme.textMuted
                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    ToolTip.visible: folderHover.hovered
                    ToolTip.delay: 300
                    ToolTip.text: String(root.origin.folder || "")
                    HoverHandler { id: folderHover }
                }
                AppLabel {
                    objectName: "pairOriginAlso"
                    visible: oc.known && String(root.origin.alsoTake || "").length > 0
                    Layout.fillWidth: true
                    text: root.origin.kind === "mire"
                        ? qsTr("Aussi mesurée : %1, même synchro").arg(String(root.origin.alsoTake || "").toLowerCase())
                        : qsTr("Vidéos de la mire de la session, même synchro")
                    font.pixelSize: Theme.fzXs
                    color: Theme.accentText
                    wrapMode: Text.WordWrap
                }
            }
        }
        // Les deux gestes passent à la ligne plutôt que de pousser le volet.
        Flow {
            Layout.fillWidth: true
            // Ne réclame aucune largeur : le volet garde la sienne.
            Layout.preferredWidth: 1
            spacing: Theme.s2
            // Plus de bouton d'import ici : « Importer » est dans la barre de
            // session, seul (30/11/2026). La carte dit d'où vient la paire.
            GhostButton {
                objectName: "sideReopenButton"
                visible: oc.showReopen
                small: true
                text: qsTr("Rouvrir la prise")
                requires: !oc.empty
                disabledReason: qsTr("Aucune prise ouverte : choisissez-en une dans la barre de session.")
                tooltipText: qsTr("Relit la prise active, sans rien changer à la session.")
                onClicked: oc.reopen()
            }
        }
    }

    // « Rouvrir la prise » dans Mesure : la prise active, sans rien
    // rattacher à la session (un contrôleur plus ancien relit l'établi).
    function reloadMeasurePair() {
        if (typeof Measure.reloadActivePair === "function")
            Measure.reloadActivePair()
        else
            Measure.refresh("", "")
    }

    // Resynchroniser une prise déjà mesurée : on le dit avant (cas terrain 16).
    function guardResync(action) {
        const preview = typeof Sessions !== "undefined" && Sessions !== null
            && typeof Sessions.resyncPreview === "function" ? Sessions.resyncPreview() : null
        if (preview && preview.needed === true)
            resyncConfirm.ask(preview, action)
        else
            action()
    }

    ConfirmDialog { id: resyncConfirm; objectName: "resyncConfirmDialog" }

    implicitWidth: Theme.sidePanelWidth
    color: Theme.panel

    Rectangle {
        anchors.right: parent.right
        width: 1
        height: parent.height
        color: Theme.border
    }

    ScrollView {
        anchors.fill: parent
        anchors.margins: Theme.s3
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        ColumnLayout {
            width: root.width - Theme.s3 * 2
            spacing: Theme.s4

            // ── Sync ──────────────────────────────────────────────
            ColumnLayout {
                visible: App.currentPage === 2
                Layout.fillWidth: true
                spacing: Theme.s4

                SidePanelSection {
                    objectName: "syncVideosSection"
                    title: qsTr("Vidéos")
                    iconName: "video"
                    info: qsTr("Les deux vidéos filmées en même temps par la caméra gauche et la caméra droite. Elles ne démarrent presque jamais à la même seconde : c'est ce décalage que la synchronisation va mesurer.")
                    Layout.fillWidth: true
                    // La page dit « Sélectionnez les deux vidéos via le panneau
                    // de gauche » : la section qui le permet est alors ouverte.
                    expanded: !Sync.bothVideosSelected

                    OriginCard {
                        fallbackLeft: Sync.leftVideo
                        fallbackRight: Sync.rightVideo
                    }
                }

                SidePanelSection {
                    objectName: "syncRedetectSection"
                    title: qsTr("Refaire la détection")
                    iconName: "detect"
                    // Lot S : avant la détection, le geste est le bouton bleu
                    // de la page. Cette section ne sert qu'à recommencer.
                    visible: Sync.step >= 2
                    info: qsTr("Le coup de flash déclenché devant les deux caméras sert de repère commun. L'application suit la luminosité image par image sur chaque vidéo, repère le pic lumineux, et en déduit de combien d'images une caméra est en retard sur l'autre.")
                    Layout.fillWidth: true

                    PrimaryButton {
                        objectName: "syncDetectButton"
                        Layout.fillWidth: true
                        text: Sync.busy ? qsTr("Détection en cours…") : qsTr("Détecter à nouveau")
                        quiet: true
                        requires: Sync.bothVideosSelected && !Sync.busy
                        disabledReason: Sync.busy
                            ? qsTr("Détection déjà en cours - patientez.")
                            : qsTr("Sélectionnez les deux vidéos (caméra gauche et droite) ci-dessus.")
                        tooltipText: qsTr("Cherche le flash sur les deux vidéos et en déduit le décalage.")
                        onClicked: root.guardResync(function() { Sync.runDetectFromUi() })
                    }


                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.s2

                        CheckBox {
                            id: roiModeCheck
                            text: qsTr("Cadre de détection")
                            checked: Sync.roiModeEnabled
                            onToggled: Sync.setRoiMode(checked)
                            ToolTip.visible: roiModeHover.hovered
                            ToolTip.text: qsTr("Limite l'analyse à un rectangle dessiné sur chaque aperçu - utile si le flash est toujours au même endroit.")
                            HoverHandler { id: roiModeHover }
                        }

                        GhostButton {
                            text: qsTr("Effacer les cadres")
                            small: true
                            requires: Sync.roiModeEnabled
                            disabledReason: qsTr("Aucun cadre de détection à effacer : cochez « Cadre de détection » d'abord.")
                            tooltipText: qsTr("Efface les rectangles tracés sur les deux aperçus.")
                            onClicked: Sync.clearFlashRois()
                        }
                    }

                    AppLabel {
                        Layout.fillWidth: true
                        visible: Sync.roiModeEnabled
                        text: qsTr("Tracez un rectangle autour du flash sur l'aperçu gauche, puis sur l'aperçu droite, avant « Détecter à nouveau ».")
                        font.pixelSize: Theme.fzRead
                        color: Theme.accentText
                        wrapMode: Text.WordWrap
                    }
                }

                SidePanelSection {
                    objectName: "syncManualSection"
                    title: qsTr("Synchronisation manuelle")
                    iconName: "sync"
                    info: qsTr("À utiliser quand le flash n'est pas trouvé automatiquement (eau trouble, flash hors champ). Vous placez vous-même les deux vues sur le même instant, puis vous validez : le décalage est déduit des deux images affichées.")
                    Layout.fillWidth: true
                    // Les deux vues ne sont plus sur le décalage enregistré :
                    // la section se déplie et se signale d'elle-même.
                    attention: Sync.syncDirty || Sync.flashMissing

                    PrimaryButton {
                        Layout.fillWidth: true
                        objectName: "applyManualSyncButton"
                        text: qsTr("Caler sur les images affichées")
                        quiet: !Sync.syncDirty
                        requires: Sync.bothVideosSelected
                        attention: Sync.syncDirty || Sync.flashMissing
                        disabledReason: qsTr("Sélectionnez les deux vidéos (caméra gauche et droite) ci-dessus.")
                        tooltipText: qsTr("Fixe le décalage à partir des deux images actuellement affichées.")
                        onClicked: root.guardResync(function() { Sync.applyManualFromCurrent() })
                    }

                    AppLabel {
                        Layout.fillWidth: true
                        visible: Sync.syncDirty
                        text: qsTr("Vues déplacées : décalage de %1 à l'écran, %2 enregistré. Validez pour retenir le nouveau décalage.")
                            .arg(Sync.pendingSyncOffsetText)
                            .arg(Sync.syncOffsetText)
                        font.pixelSize: Theme.fzRead
                        font.weight: Font.DemiBold
                        color: Theme.warn
                        wrapMode: Text.WordWrap
                    }

                    AppLabel {
                        Layout.fillWidth: true
                        text: qsTr("Placez les deux vues sur un même instant (le flash, ou un geste visible des deux côtés), puis calez-les.")
                        font.pixelSize: Theme.fzRead
                        color: Theme.textDim
                        wrapMode: Text.WordWrap
                    }
                }

                SidePanelSection {
                    title: qsTr("Début et fin utiles")
                    iconName: "cut"
                    info: qsTr("Limite le travail à la partie utile des vidéos, celle réellement filmée sous l'eau. Ce qui est en dehors des bornes début/fin est ignoré par la calibration et par la mesure : moins d'attente, et pas d'images parasites.")
                    Layout.fillWidth: true
                    // Poignées In/Out bougées sans enregistrement.
                    attention: Sync.trimDirty

                    PrimaryButton {
                        Layout.fillWidth: true
                        text: qsTr("Enregistrer le début et la fin")
                        quiet: !Sync.trimDirty
                        requires: Sync.bothVideosSelected
                        attention: Sync.trimDirty
                        disabledReason: qsTr("Sélectionnez les deux vidéos (caméra gauche et droite) ci-dessus.")
                        tooltipText: qsTr("Mémorise les bornes de découpe pour la calibration et la mesure.")
                        onClicked: Sync.saveTrim()
                    }

                    AppLabel {
                        Layout.fillWidth: true
                        visible: Sync.trimDirty
                        text: qsTr("Bornes modifiées, pas encore enregistrées : G %1–%2 · D %3–%4.")
                            .arg(Sync.leftInFrame).arg(Sync.leftOutFrame)
                            .arg(Sync.rightInFrame).arg(Sync.rightOutFrame)
                        font.pixelSize: Theme.fzRead
                        font.weight: Font.DemiBold
                        color: Theme.warn
                        wrapMode: Text.WordWrap
                    }

                    AppLabel {
                        Layout.fillWidth: true
                        text: qsTr("Mémorise les limites de début et fin des deux vidéos pour la calibration et la mesure.")
                        font.pixelSize: Theme.fzRead
                        color: Theme.textDim
                        wrapMode: Text.WordWrap
                    }
                }
            }

            // ── Calibration ───────────────────────────────────────
            ColumnLayout {
                visible: App.currentPage === 3
                Layout.fillWidth: true
                spacing: Theme.s4

                SidePanelSection {
                    objectName: "calibSettingsSection"
                    title: qsTr("Réglages")
                    iconName: "calibrate"
                    info: qsTr("La calibration mesure où sont les deux caméras l'une par rapport à l'autre et corrige la déformation de leurs objectifs. C'est elle qui permet ensuite de traduire des pixels en millimètres : sans calibration, aucune mesure de taille n'est possible.")
                    Layout.fillWidth: true

                    SidePanelField {
                        label: qsTr("Mire")
                        info: qsTr("La mire est la planche à damier imprimée que l'on filme (terme technique : mire ChArUco). L'application y reconnaît des cases dont elle connaît la taille réelle : c'est la référence qui donne l'échelle. Ces réglages doivent décrire exactement la planche imprimée, sinon toutes les mesures seront fausses.

Au lancement, l'analyse essaie d'abord la grille saisie ici. Si elle n'y voit pas assez de coins, elle balaie les grilles de 3 à 13 colonnes sur 3 à 9 lignes - sans changer la taille de case ni la famille de marqueurs - et propose celle qui colle aux marqueurs vus. Elle ne l'applique jamais toute seule : la proposition s'affiche ici, à vous de la valider.")
                        value: Settings.charucoSummary
                        onActivated: App.openCharucoSettings()
                    }

                    // Grille proposee par la sonde de detection. Elle n'etait
                    // qu'une ligne de console : la calibration continuait avec
                    // la mauvaise grille sans que personne ne le voie.
                    ColumnLayout {
                        visible: Calib.charucoSuggestionAvailable
                        Layout.fillWidth: true
                        spacing: Theme.s1

                        AppLabel {
                            Layout.fillWidth: true
                            text: qsTr("Mire détectée %1 dans la vidéo, vos réglages disent %2×%3.")
                                .arg(Calib.charucoSuggestionLabel)
                                .arg(Settings.charucoSquaresX)
                                .arg(Settings.charucoSquaresY)
                            font.pixelSize: Theme.fzSm
                            font.weight: Font.DemiBold
                            color: Theme.warn
                            wrapMode: Text.WordWrap
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s2

                            PrimaryButton {
                                Layout.fillWidth: true
                                small: true
                                text: qsTr("Appliquer %1").arg(Calib.charucoSuggestionLabel)
                                requires: !Calib.busy
                                disabledReason: qsTr("Attendez la fin de la calibration en cours.")
                                tooltipText: qsTr("Règle colonnes et lignes sur la grille détectée. Relancez ensuite la calibration.")
                                onClicked: Calib.applyCharucoSuggestion()
                            }

                            GhostButton {
                                small: true
                                text: qsTr("Ignorer")
                                tooltipText: qsTr("Garde vos réglages et masque la proposition.")
                                onClicked: Calib.dismissCharucoSuggestion()
                            }
                        }
                    }

                    SidePanelField {
                        label: qsTr("Paramètres calibration")
                        info: qsTr("Règle la finesse de l'analyse : combien d'images des vidéos de mire sont examinées et avec quelle exigence. Plus il y en a, plus le résultat est précis - et plus le calcul est long.")
                        value: Settings.calibSettingsSummary
                        onActivated: App.openCalibScanSettings()
                    }
                }
            }

            // ── Mesure ────────────────────────────────────────────
            ColumnLayout {
                visible: App.currentPage === 4
                Layout.fillWidth: true
                spacing: Theme.s4

                SidePanelSection {
                    objectName: "measureDetectionSection"
                    title: qsTr("Détection IA")
                    iconName: "detect"
                    // Lot S : seule section du tiroir, toujours ouverte.
                    expanded: true
                    info: qsTr("L'IA propose des cadres autour des poissons qu'elle croit reconnaître. Elle ne décide rien : vous gardez ce qui est juste, vous ignorez le reste, et vous encadrez vous-même à la souris ce qu'elle a raté.")
                    Layout.fillWidth: true

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.s1

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s1

                            AppLabel {
                                Layout.fillWidth: true
                                text: qsTr("Modèle")
                                font.pixelSize: Theme.fzSm
                                color: Theme.textMuted
                            }

                            InfoDot {
                                diameter: 14
                                text: qsTr("Le modèle est le « cerveau » de la détection. Certains savent seulement dire « poisson », d'autres proposent la famille. Changez-en si les cadres proposés sont mauvais sur vos images ; le seuil conseillé s'ajuste automatiquement.")
                            }
                        }

                        AppComboBox {
                            id: detectorCombo
                            Layout.fillWidth: true
                            textRole: "label"
                            model: Detectors.models.filter(function(m) { return m.usable })
                            currentIndex: model.findIndex(function(m) { return m.id === Detectors.activeId })
                            onActivated: function(i) {
                                const id = model[i].id
                                Detectors.setActive(id)
                                if (Detectors.activeId === id)
                                    Settings.reportSaved()
                            }
                        }

                        AppLabel {
                            Layout.fillWidth: true
                            text: Detectors.ready
                                ? qsTr("%1 · seuil conseillé %2 %")
                                    .arg(Detectors.activeBackend)
                                    .arg(Math.round(Detectors.activeDefaultConf * 100))
                                : Detectors.activeReason
                            font.pixelSize: Theme.fzXs
                            color: Detectors.ready ? Theme.textDim : Theme.warn
                            wrapMode: Text.WordWrap
                        }

                        // Le détecteur choisi n'a pas ses poids ici, un autre
                        // est prêt : le geste qui règle le problème, à côté
                        // de la phrase qui le nomme (detector_controller).
                        PrimaryButton {
                            objectName: "useSuggestedDetectorButton"
                            Layout.fillWidth: true
                            small: true
                            visible: !Detectors.ready && Detectors.suggestedLabel.length > 0
                            text: qsTr("Utiliser %1").arg(Detectors.suggestedLabel)
                            tooltipText: qsTr("Choisit ce détecteur, prêt sur ce PC, à la place de celui qui n'a pas ses poids.")
                            onClicked: Detectors.useSuggested()
                        }

                        // Un re-entrainement ecrase le fichier de poids sans
                        // changer le nom du modele : sans cette ligne, rien ne
                        // distinguait le modele livre de celui qu'on vient de
                        // produire.
                        AppLabel {
                            Layout.fillWidth: true
                            visible: Detectors.activeTrainingLabel.length > 0
                            text: qsTr("Entraîné ici · %1").arg(Detectors.activeTrainingLabel)
                            font.pixelSize: Theme.fzXs
                            font.family: Theme.monoFamily
                            color: Theme.ok
                            wrapMode: Text.WordWrap
                        }

                        GhostButton {
                            Layout.fillWidth: true
                            fill: true
                            small: true
                            text: qsTr("Gérer les modèles…")
                            tooltipText: qsTr("Télécharger, ajouter ou comparer les modèles de détection installés.")
                            onClicked: Detectors.openManager()
                        }
                    }

                    SidePanelToggle {
                        text: qsTr("Détection poisson (IA)")
                        info: qsTr("Décochée, l'IA ne propose plus aucun cadre : vous encadrez tous les poissons à la main. Utile quand elle se trompe trop sur ces images, ou pour annoter une espèce qu'elle ne connaît pas.")
                        checked: Fish.fishIaEnabled
                        onToggled: Fish.fishIaEnabled = !Fish.fishIaEnabled
                    }

                    SidePanelToggle {
                        text: qsTr("Détecter à chaque pause")
                        info: qsTr("Lance la détection toute seule dès que vous mettez la vidéo en pause : vous parcourez la vidéo et les poissons se retrouvent encadrés sans rien cliquer. À décocher si l'ordinateur peine.")
                        checked: Fish.autoOnPause
                        onToggled: Fish.autoOnPause = !Fish.autoOnPause
                    }

                    // Libelle au-dessus et champ sur toute la largeur, comme
                    // les autres reglages du volet : sur une seule ligne, le
                    // champ tombait a 72 px et la valeur n'etait plus visible
                    // entre les boutons − et +.
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.s1

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s1
                            AppLabel {
                                Layout.fillWidth: true
                                text: qsTr("Confiance min (%)")
                                font.pixelSize: Theme.fzXs
                                color: Theme.textDim
                            }
                            InfoDot {
                                diameter: 14
                                text: qsTr("Certitude minimale pour qu'un cadre soit affiché. Bas (30 %) : l'IA propose beaucoup de poissons, mais aussi des cailloux et des ombres. Haut (80 %) : presque pas de fausses alertes, mais elle rate les poissons lointains ou flous. Partez du seuil conseillé indiqué sous le modèle.")
                            }
                        }

                        AppSpinBox {
                            Layout.fillWidth: true
                            from: 5
                            to: 95
                            value: Math.round(Fish.confidence * 100)
                            onValueModified: Fish.confidence = value / 100.0
                        }
                    }

                    PrimaryButton {
                        Layout.fillWidth: true
                        text: Fish.busy ? qsTr("Détection en cours…") : qsTr("Détecter sur cette image")
                        requires: !Fish.busy && Measure.frameCount > 0 && Fish.fishIaEnabled && !Measure.playing
                        disabledReason: {
                            if (Fish.busy)
                                return qsTr("Un calcul est déjà en cours - patientez ou cliquez « Interrompre l'analyse ».")
                            if (Measure.frameCount <= 0)
                                return qsTr("Chargez d'abord une vidéo dans la section « Vidéos ».")
                            if (!Fish.fishIaEnabled)
                                return qsTr("La détection IA est décochée juste au-dessus : recochez « Détection poisson (IA) ».")
                            return qsTr("Mettez la lecture en pause : l'IA travaille sur une image fixe.")
                        }
                        tooltipText: qsTr("Lance l'IA sur l'image affichée et encadre les poissons trouvés.")
                        onClicked: Fish.detectCurrentFrame()
                    }

                    AppLabel {
                        Layout.fillWidth: true
                        text: qsTr("Poisson raté par l'IA : glissez la souris sur l'image de gauche pour l'encadrer, puis clic droit sur le cadre tracé pour ouvrir sa fiche. Identifiez, mesurez si besoin, puis « Enregistrer le poisson ».")
                        font.pixelSize: Theme.fzXs
                        color: Theme.textDim
                        wrapMode: Text.WordWrap
                    }
                }
            }

            // ── Hub Pro ───────────────────────────────────────────
            ColumnLayout {
                visible: App.currentPage === 6
                Layout.fillWidth: true
                spacing: Theme.s4

                SidePanelSection {
                    title: qsTr("Entraînement avancé")
                    iconName: "detect"
                    info: qsTr("Réservé à l'administration du modèle. L'export ordinaire d'une session se fait dans Données, onglet « Export ».")
                    Layout.fillWidth: true

                    PrimaryButton {
                        Layout.fillWidth: true
                        text: ProTools.busy ? qsTr("Traitement en cours…") : qsTr("Ré-entraîner")
                        requires: !ProTools.busy
                        disabledReason: qsTr("Un traitement est déjà en cours - patientez ou cliquez « Annuler ».")
                        tooltipText: qsTr("Exporte la base puis relance l'entraînement du détecteur.")
                        onClicked: ProTools.retrainFromDb()
                    }

                    GhostButton {
                        Layout.fillWidth: true
                        text: qsTr("Annuler")
                        requires: ProTools.busy
                        disabledReason: qsTr("Aucun traitement en cours.")
                        tooltipText: qsTr("Interrompt l'export ou l'entraînement en cours.")
                        onClicked: ProTools.cancelJob()
                    }
                }
            }

            Item { Layout.fillHeight: true; Layout.minimumHeight: Theme.s4 }
        }
    }
}
