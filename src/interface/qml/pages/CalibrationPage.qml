import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Item {
    id: root

    // Enveloppe du panneau latéral (SidePanelSplitShell) : repli depuis le
    // titre de la page.
    property Item sideShell: null

    readonly property int previewGap: Theme.s3
    // Le résultat reste à côté des aperçus à toutes les largeurs. Rien ne se
    // recouvre : la zone des aperçus garde `contentMinWidth`, la colonne
    // Résultat prend au plus ce qui reste. Sa largeur tirée à la main (à
    // l'échelle de référence, 0 = automatique) est retenue au relancement.
    readonly property string resultsSizeKey: "calibrationResult"
    readonly property int handleWidth: Theme.splitHandleLine
    // Largeur que l'enveloppe garde à la page : le panneau latéral ne
    // s'élargit pas au point de pousser les aperçus sous la colonne Résultat.
    readonly property int shellMinimumWidth: contentMinWidth + handleWidth + resultsMinWidth
        + anchors.leftMargin + anchors.rightMargin
    readonly property int contentMinWidth: Theme.sz(600)
    readonly property int resultsMinWidth: 280
    readonly property int resultsMaxWidth: Math.max(resultsMinWidth,
        Math.min(Theme.sz(500), width - contentMinWidth - handleWidth))
    property int resultsKept: typeof Settings !== "undefined" && Settings ? Settings.panelWidth(resultsSizeKey, 0) : 0
    readonly property int resultsColumnWidth: Math.round(Math.max(resultsMinWidth, Math.min(resultsMaxWidth,
        resultsKept > 0 ? resultsKept * Theme.uiScale : Math.min(Theme.sz(340), width * 0.27))))

    // La mire en clair, dans l'ordre de ses réglages : type, cases (comme le
    // terrain la tient, grand côté d'abord), taille d'une case.
    function fr(value) {
        return Number(value).toLocaleString(Qt.locale("fr_FR"), "f", value % 1 === 0 ? 0 : 1)
    }
    readonly property string mirePlain: {
        const summary = String(Settings.charucoSummary || "")
        const size = qsTr("de %1 mm").arg(root.fr(Settings.charucoSquareLengthMm))
        if (String(Settings.charucoPresetId || "").length > 0) {
            // « Petite mire A3 · 7 × 5 cases · DICT_5X5_100 » : le libellé
            // de la mire, sans le dictionnaire.
            const parts = summary.split(" · ")
            const label = parts.slice(0, Math.max(1, parts.length - 1)).join(" · ")
            return label.charAt(0).toLowerCase() + label.slice(1) + " " + size
        }
        return qsTr("mire personnalisée · %1 × %2 cases %3")
            .arg(Math.max(Settings.charucoSquaresX, Settings.charucoSquaresY))
            .arg(Math.min(Settings.charucoSquaresX, Settings.charucoSquaresY)).arg(size)
    }

    // Étape en cours de la page (bandeau d'étape et état vide). Une seule
    // action bleue pleine à la fois : importer, puis lancer ; une fois la
    // calibration enregistrée, c'est « Passer à la mesure » (résultats) qui
    // devient l'action principale et « Relancer » passe à contour.
    // Dernier lancement sans résultat (F4 du 07/12/2026) : la cause et son
    // geste prennent le bandeau d'étape, en ambre ; le geste qui corrige est
    // l'action principale, « Relancer » passe à contour.
    readonly property bool runFailed: !Calib.busy && String(Calib.lastRunTitle).length > 0
    readonly property bool failureHasAction: root.runFailed && String(Calib.lastRunAction).length > 0
    function runFailureAction() {
        const action = String(Calib.lastRunAction)
        if (action === Calib.actionSync)
            root.syncMireFirst()
        else if (action === Calib.actionApplyBoard)
            Calib.applyCharucoSuggestion()
        else if (action === Calib.actionBoardSettings)
            App.openCharucoSettings()
    }
    // Sans synchro de la mire, « Lancer » est grisé ; la cause et son geste
    // viennent de la règle de la session (`Calib.launchBlockReason`).
    readonly property bool launchBlocked: String(Calib.launchBlockReason).length > 0
    readonly property bool blockedShown: root.launchBlocked && !root.runFailed && !Calib.hasSavedCalibration
    readonly property bool stepIsPrimary: Calib.bothVideosSelected && !Calib.busy && !root.launchBlocked
                                          && !Calib.hasSavedCalibration && !root.failureHasAction
    readonly property string stepTitle: {
        if (root.runFailed)
            return Calib.lastRunTitle
        if (root.blockedShown)
            return Calib.launchBlockReason
        // L'erreur de calibration se lit une seule fois, dans le panneau
        // Résultat (juge final du 07/12/2026 : quatre fois à l'écran).
        if (Calib.hasSavedCalibration)
            return qsTr("Calibration enregistrée")
        return qsTr("Vidéos de la mire prêtes : lancez la calibration")
    }
    readonly property string stepGlyph: root.runFailed || root.blockedShown ? "warning"
        : (Calib.hasSavedCalibration ? "checkCircle" : "play")
    readonly property color stepTint: root.runFailed || root.blockedShown ? Theme.warn
        : (Calib.hasSavedCalibration ? Theme.ok : Theme.accentText)

    // Import de la paire de la mire. Un seul chemin d'import (D1 remplacée
    // le 27/11, « Importer » le 30/11) : avec une session, la paire déjà
    // synchronisée de la session si elle existe, sinon la fenêtre Importer
    // en mode « mire ». Sans
    // session, rien n'est repris en silence de la Synchronisation (P8) :
    // « Nouvelle session » d'abord.
    readonly property bool sessionApi: typeof Sessions !== "undefined" && Sessions !== null
        && typeof Sessions.requestMireVideos === "function"
    readonly property bool sessionOpen: root.sessionApi && Sessions.hasActiveSession === true
    function importMireVideos() {
        if (root.sessionOpen && Calib.syncImportAvailable) {
            Calib.loadVideosFromSync()
            return
        }
        if (root.sessionApi) {
            // La fenêtre Importer, ouverte ici sur l'option « mire » ; son
            // lien « Toutes les façons d'importer » mène aux autres options.
            if (typeof Sessions.requestImport === "function" && root.sessionOpen)
                Sessions.requestImport("mire")
            else
                Sessions.requestMireVideos()
            return
        }
        Calib.pickLeftVideo()
        if (String(Calib.leftVideo).length > 0)
            Calib.pickRightVideo()
    }

    // Changer de page seulement si la session est bien passée sur sa
    // calibration : un refus est dit par un message (cas terrain 18).
    function syncMireFirst() {
        if (typeof Sessions !== "undefined" && Sessions !== null
                && typeof Sessions.activateCalibration === "function"
                && Sessions.activateCalibration() === false)
            return
        App.currentPage = 2
    }

    function fileName(path) {
        const s = String(path || "")
        const i = Math.max(s.lastIndexOf("/"), s.lastIndexOf("\\"))
        return i >= 0 ? s.slice(i + 1) : s
    }

    function samePath(a, b) {
        const norm = function(p) { return String(p || "").replace(/\\/g, "/").toLowerCase() }
        return norm(a).length > 0 && norm(a) === norm(b)
    }

    // Un aperçu : légende (caméra + fichier) puis la vidéo à son vrai format ;
    // pendant l'analyse, la dernière image lue de ce côté, à la même place.
    component CalibPreviewSlot: ColumnLayout {
        id: slot
        property string previewName: ""
        property string caption: ""
        property string path: ""
        property bool rightSide: false
        property string liveSlot: ""
        property real slotWidth: 0
        property real slotHeight: 0
        // La paire de la mire vient de la synchronisation (prepareCalibrationPage) :
        // son fps, son nombre d'images et sa fenêtre In/Out y sont connus.
        // L'aperçu s'ouvre au milieu de cette fenêtre, là où la mire passe
        // devant la caméra, au lieu de l'image 0 sans mire (captures pv4).
        readonly property bool syncKnown: root.samePath(
            slot.rightSide ? Sync.rightVideo : Sync.leftVideo, slot.path)
        readonly property real knownFps: slot.rightSide ? Sync.rightFps : Sync.leftFps
        readonly property int knownCount: slot.rightSide ? Sync.rightFrameCount : Sync.leftFrameCount
        readonly property int knownIn: slot.rightSide ? Sync.rightInFrame : Sync.leftInFrame
        readonly property int knownOut: slot.rightSide ? Sync.rightOutFrame : Sync.leftOutFrame
        readonly property int mireFrame: Math.round((slot.knownIn + slot.knownOut) / 2)
        readonly property int shownFrame: slot.syncKnown ? slot.mireFrame : 0
        spacing: Theme.s1
        RowLayout {
            Layout.preferredWidth: slot.slotWidth
            spacing: Theme.s2
            AppLabel {
                text: slot.caption
                font.pixelSize: Theme.fzRead
                font.weight: Font.DemiBold
            }
            AppLabel {
                objectName: slot.previewName + "Name"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                horizontalAlignment: Text.AlignRight
                // Le nom du fichier seulement.
                text: slot.path ? root.fileName(slot.path) : qsTr("Aucun fichier")
                color: Theme.textMuted
                font.pixelSize: Theme.fzMd
                wrapMode: Text.NoWrap
                elide: Text.ElideMiddle
            }
        }
        Item {
            objectName: slot.previewName
            Layout.preferredWidth: slot.slotWidth
            Layout.preferredHeight: slot.slotHeight
            Rectangle {
                anchors.fill: parent
                color: Theme.video
                radius: Theme.radiusSm
                border.color: Theme.border2
            }
            SyncVideoPlayer {
                id: slotPlayer
                objectName: slot.previewName + "Player"
                anchors.fill: parent
                visible: Calib.bothVideosSelected && !Calib.busy
                videoPath: slot.path
                frame: slot.shownFrame
                playing: false
                // Sans fenêtre connue : première image, fps par défaut du lecteur.
                Binding on fps { when: slot.syncKnown && slot.knownFps > 0; value: slot.knownFps }
                Binding on frameCount { when: slot.syncKnown; value: slot.knownCount }
                Binding on inFrame { when: slot.syncKnown; value: slot.knownIn }
                Binding on outFrame { when: slot.syncKnown; value: slot.knownOut }
            }
            Image {
                objectName: slot.previewName + "Live"
                anchors.fill: parent
                visible: Calib.busy
                fillMode: Image.PreserveAspectFit
                cache: false
                source: Calib.busy ? ("image://frames/" + slot.liveSlot + "?" + Calib.previewTick) : ""
            }
        }
    }

    // Sous 1600 px, une calibration déjà faite : panneau replié à l'arrivée,
    // comme en Synchronisation, pour que le résultat tienne à côté des
    // aperçus. Jamais pendant qu'on travaille sur la page.
    readonly property real _windowWidth: root.Window.window ? root.Window.window.width : root.width
    function _suggestSidePanel() {
        if (root.sideShell === null || App.currentPage !== 3)
            return
        root.sideShell.suggestCollapsed(root._windowWidth < Theme.panelsOpenMinWidth
            && Calib.hasSavedCalibration)
    }
    onSideShellChanged: root._suggestSidePanel()

    Connections {
        target: App
        function onCurrentPageChanged() {
            if (App.currentPage === 3) {
                App.prepareCalibrationPage()
                root._suggestSidePanel()
            }
        }
    }

    Component.onCompleted: {
        if (App.currentPage === 3)
            App.prepareCalibrationPage()
    }

    ColumnLayout {
        anchors.fill: parent

        SplitView {
            id: mainSplit
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: Qt.Horizontal
            // Poignée lâchée : la largeur choisie est retenue, puis la colonne
            // suit de nouveau la fenêtre.
            onResizingChanged: if (!resizing) {
                root.resultsKept = Math.round(resultsPane.width / Theme.uiScale)
                Settings.setPanelWidth(root.resultsSizeKey, root.resultsKept)
                resultsPane.SplitView.preferredWidth = Qt.binding(function() { return root.resultsColumnWidth })
            }
            handle: AppSplitHandle {
                objectName: "calibResultsHandle"
                thickness: root.handleWidth
                // Double-clic : la colonne reprend sa largeur automatique.
                onResetRequested: {
                    root.resultsKept = 0
                    Settings.clearPanelWidth(root.resultsSizeKey)
                    resultsPane.SplitView.preferredWidth = Qt.binding(function() { return root.resultsColumnWidth })
                }
            }

            ScrollView {
                id: scroll
                objectName: "calibrationScroll"
                SplitView.fillWidth: true
                SplitView.minimumWidth: root.contentMinWidth
                clip: true
                // Tout tient dans la hauteur : la page ne défile que si la
                // fenêtre est trop basse pour les aperçus au plus petit.
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                contentWidth: availableWidth

                ColumnLayout {
                    id: contentCol
                    // La barre de défilement se superpose au contenu : on lui
                    // laisse sa place à droite, sans autre marge (la page en
                    // a déjà une).
                    width: Math.max(0, scroll.availableWidth - Theme.s2)
                    spacing: Theme.s4

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spaceSm

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s3

                            ToolButton {
                                objectName: "calibSidePanelToggle"
                                // Lot R : une seule icône de réglages par fonction. Panneau replié,
                                // c'est celle du rail qui l'ouvre ; ouvert, celle-ci le replie.
                                visible: root.sideShell !== null && root.sideShell.sideCollapsible === true
                                    && !root.sideShell.sideCollapsed
                                Layout.preferredWidth: Theme.sz(36)
                                Layout.preferredHeight: Theme.sz(40)
                                Accessible.name: qsTr("Replier le panneau")
                                ToolTip.visible: hovered
                                ToolTip.text: qsTr("Replier le panneau de gauche pour agrandir les aperçus")
                                background: Rectangle {
                                    radius: Theme.radiusSm
                                    color: parent.hovered ? Theme.surfaceHover : Theme.elevated
                                    border.color: Theme.border2
                                }
                                contentItem: Item {
                                    WorkspaceIcon { anchors.centerIn: parent; name: "settings" }
                                }
                                onClicked: root.sideShell.toggleSide()
                            }

                            AppLabel {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Calibrer avec la mire")
                                font.pixelSize: Theme.fontHero
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }

                            // Lot S : plus de barre des cinq étapes ni de
                            // paragraphe ; l'explication se range au survol.
                            InfoDot {
                                objectName: "calibPageInfo"
                                text: qsTr("L'application repère la mire dans les deux vidéos, corrige la déformation de chaque objectif, puis mesure la position des caméras l'une par rapport à l'autre. Sans calibration, elle ne voit que des pixels : la mire, dont les cases ont une taille connue, donne l'échelle. Une calibration reste valable tant que les caméras ne bougent pas dans leur caisson. Les réglages sont dans le panneau de gauche.")
                            }
                        }

                        // Fenêtre étroite : l'écartement passe sous la mire,
                        // rien ne déborde sous la colonne Résultat.
                        Flow {
                            id: mireFlow
                            Layout.fillWidth: true
                            spacing: Theme.s4

                            AppLabel {
                                objectName: "calibMirePlain"
                                width: Math.min(implicitWidth, mireFlow.width)
                                height: baselineRow.height
                                verticalAlignment: Text.AlignVCenter
                                text: qsTr("Mire : %1").arg(root.mirePlain)
                                font.pixelSize: Theme.fzRead
                                font.weight: Font.Medium
                                elide: Text.ElideRight
                                wrapMode: Text.NoWrap
                            }

                            // Écartement du montage : celui de la calibration
                            // active quand elle existe (le corriger rejuge sa
                            // qualité), sinon celui des prochaines.
                            Row {
                                id: baselineRow
                                spacing: Theme.s4
                                AppLabel {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: qsTr("Écartement des caméras (mm)")
                                    font.pixelSize: Theme.fzRead
                                    color: Theme.textMuted
                                }
                                AppSpinBox {
                                    objectName: "calibBaselineBox"
                                    from: 300
                                    to: 1500
                                    value: Math.round(Calib.nominalBaselineMm)
                                    enabled: !Calib.busy
                                    onValueModified: Calib.setNominalBaselineMm(value)
                                }
                            }
                        }
                    }

                    // ── Étape en cours : une phrase et un seul bouton bleu ──
                    // Porte visuelle du 28/10/2026 : « tout est gris ou en
                    // attente, je ne sais pas sur quoi cliquer ». Sans vidéo,
                    // c'est l'état vide des aperçus qui porte l'action.
                    Rectangle {
                        id: stepBar
                        objectName: "calibStepBar"
                        Layout.fillWidth: true
                        visible: Calib.bothVideosSelected
                        implicitHeight: stepBarRow.implicitHeight + Theme.s4 * 2
                        radius: Theme.radius
                        color: root.runFailed ? Theme.warnSoft
                            : (root.stepIsPrimary ? Theme.accentSoft : Theme.panel)
                        border.color: root.runFailed ? Theme.warn
                            : (root.stepIsPrimary ? Theme.accent : Theme.border2)
                        border.width: 1
                        Behavior on color { ColorAnimation { duration: Theme.motionBase; easing.type: Theme.easeOut } }

                        RowLayout {
                            id: stepBarRow
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: Theme.s5
                            anchors.rightMargin: Theme.s4
                            spacing: Theme.s4

                            // Pendant le calcul : la ligne d'attente commune
                            // (R-ATTENTE), « Image n / N » et la seule annulation.
                            ProgressLine {
                                objectName: "calibProgressLine"
                                Layout.fillWidth: true
                                visible: Calib.busy
                                text: Calib.progressText
                                count: Calib.progressCount
                                value: Calib.progressActive ? Calib.progress / 100 : -1
                                cancelable: true
                                onCancelRequested: Calib.cancel()
                            }

                            SessionBar.Glyph {
                                visible: !Calib.busy
                                Layout.alignment: Qt.AlignVCenter
                                Layout.preferredWidth: Theme.sz(24)
                                Layout.preferredHeight: Theme.sz(24)
                                name: root.stepGlyph
                                tint: root.stepTint
                            }

                            ColumnLayout {
                                visible: !Calib.busy
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: Theme.s1
                                AppLabel {
                                    objectName: "calibStepTitle"
                                    Layout.fillWidth: true
                                    text: root.stepTitle
                                    font.pixelSize: Theme.fzLg
                                    font.weight: Font.DemiBold
                                    wrapMode: Text.WordWrap
                                }
                                AppLabel {
                                    Layout.fillWidth: true
                                    visible: text.length > 0
                                    text: root.runFailed ? Calib.lastRunDetail : ""
                                    muted: true
                                    wrapMode: Text.WordWrap
                                }
                            }

                            // Le geste qui corrige la cause : synchroniser
                            // la mire, revoir la synchro, appliquer le format
                            // de mire vu, régler la mire. Fenêtre étroite : les
                            // deux boutons s'empilent, le titre garde sa place.
                            GridLayout {
                            Layout.alignment: Qt.AlignVCenter
                            visible: !Calib.busy
                            columns: stepBar.width < Theme.sz(820) ? 1 : 2
                            columnSpacing: Theme.s4
                            rowSpacing: Theme.s2
                            PrimaryButton {
                                objectName: "calibFailureAction"
                                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                                visible: !Calib.busy && (root.failureHasAction || root.blockedShown)
                                large: true
                                text: root.failureHasAction ? Calib.lastRunActionLabel : Calib.launchRemedyLabel
                                tooltipText: Calib.lastRunError
                                onClicked: root.failureHasAction ? root.runFailureAction() : root.syncMireFirst()
                            }

                            PrimaryButton {
                                objectName: "calibStepButton"
                                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                                visible: !Calib.busy
                                large: true
                                quiet: !root.stepIsPrimary
                                text: Calib.hasSavedCalibration ? qsTr("Relancer la calibration")
                                                                : qsTr("Lancer la calibration")
                                requires: !root.launchBlocked && !Calib.busy
                                disabledReason: Calib.launchBlockReason
                                tooltipText: qsTr("Analyse la mire dans les deux vidéos et calcule la position des caméras.")
                                onClicked: Calib.runCalibration()
                            }
                            }
                        }
                    }

                    // ── Vidéos de la mire : grands aperçus côte à côte ─────
                    ColumnLayout {
                        id: videosBlock
                        objectName: "calibVideosBlock"
                        Layout.fillWidth: true
                        spacing: Theme.s3

                        RowLayout {
                            objectName: "calibOriginLine"
                            Layout.fillWidth: true
                            visible: Calib.bothVideosSelected && Calib.videosFromSync
                            spacing: Theme.s2
                            SessionBar.Glyph {
                                Layout.preferredWidth: Theme.sz(18)
                                Layout.preferredHeight: Theme.sz(18)
                                name: "check"
                                tint: Theme.ok
                            }
                            AppLabel {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                elide: Text.ElideRight
                                font.pixelSize: Theme.fzRead
                                font.weight: Font.DemiBold
                                text: Calib.originLabel
                            }
                        }

                        Item {
                            id: videoPreviewHost
                            objectName: "calibPreviewHost"
                            Layout.fillWidth: true
                            Layout.preferredHeight: videoPreviewRow.implicitHeight
                            clip: true

                            // Les aperçus prennent toute la place restante, à
                            // leur vrai format (R-TAILLE) : deux colonnes dans
                            // la largeur, sans dépasser la hauteur visible sous
                            // la ligne d'origine.
                            readonly property real aspect: Calib.videoAspect > 0 ? Calib.videoAspect : 4 / 3
                            readonly property real freeHeight: scroll.height - videosBlock.y - y
                                - Theme.fzRead * 2 - Theme.s4
                            readonly property real videoSlotWidth: Math.max(
                                120,
                                Math.min(
                                    Math.floor((width - root.previewGap) / 2),
                                    Math.floor(freeHeight * aspect)))
                            readonly property real videoSlotHeight: Math.round(videoSlotWidth / aspect)

                            // Sans vidéo de la mire : un état vide conçu à la
                            // place des deux cadres vides (même hauteur), qui
                            // porte l'action principale de l'étape.
                            Rectangle {
                                id: calibEmpty
                                objectName: "calibEmptyState"
                                anchors.fill: parent
                                radius: Theme.radius
                                color: emptyMa.containsMouse ? Theme.surfaceHover : Theme.panel
                                border.color: emptyMa.containsMouse ? Theme.accent : Theme.border2
                                border.width: 1
                                opacity: Calib.bothVideosSelected ? 0 : 1
                                visible: opacity > 0.01
                                Behavior on opacity { NumberAnimation { duration: Theme.motionSlow; easing.type: Theme.easeOut } }
                                Behavior on color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }

                                MouseArea {
                                    id: emptyMa
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.importMireVideos()
                                }

                                ColumnLayout {
                                    anchors.centerIn: parent
                                    width: Math.min(parent.width - Theme.s6 * 2, Theme.sz(520))
                                    spacing: Theme.s4

                                    Rectangle {
                                        Layout.alignment: Qt.AlignHCenter
                                        Layout.preferredWidth: Theme.sz(64)
                                        Layout.preferredHeight: Theme.sz(64)
                                        radius: width / 2
                                        color: Theme.accentSoft
                                        SessionBar.Glyph {
                                            anchors.centerIn: parent
                                            width: Theme.sz(32)
                                            height: width
                                            name: "video"
                                            tint: Theme.accentText
                                        }
                                    }
                                    AppLabel {
                                        objectName: "calibEmptyTitle"
                                        Layout.fillWidth: true
                                        horizontalAlignment: Text.AlignHCenter
                                        text: qsTr("Aucune vidéo de la mire")
                                        font.pixelSize: Theme.fzXl
                                        font.weight: Font.DemiBold
                                    }
                                    AppLabel {
                                        Layout.fillWidth: true
                                        horizontalAlignment: Text.AlignHCenter
                                        text: Calib.syncImportAvailable
                                            ? qsTr("La paire synchronisée de la mire est prête à être importée.")
                                            : (root.sessionOpen
                                               ? qsTr("Les deux vidéos où la mire passe devant les caméras gauche et droite : importez-les avec « Importer », en haut.")
                                               : qsTr("Les deux vidéos où la mire passe devant les caméras gauche et droite."))
                                        font.pixelSize: Theme.fzRead
                                        color: Theme.textMuted
                                        wrapMode: Text.WordWrap
                                    }
                                    PrimaryButton {
                                        objectName: "calibImportButton"
                                        Layout.alignment: Qt.AlignHCenter
                                        Layout.topMargin: Theme.s2
                                        large: true
                                        icon: "chevronRight"
                                        // Avec une session, un seul bouton « Importer »
                                        // (barre de session, 30/11/2026) : ici, seulement
                                        // la reprise de la paire déjà synchronisée.
                                        visible: !root.sessionOpen || Calib.syncImportAvailable
                                        text: root.sessionOpen ? qsTr("Reprendre la paire synchronisée")
                                                               : qsTr("Importer les vidéos de la mire")
                                        requires: !Calib.busy
                                        disabledReason: qsTr("Calibration en cours : patientez.")
                                        tooltipText: Calib.syncImportAvailable
                                            ? qsTr("Reprend les deux vidéos calées à l'étape Synchronisation.")
                                            : qsTr("Choisissez la vidéo gauche, puis la vidéo droite.")
                                        onClicked: root.importMireVideos()
                                    }
                                    Text {
                                        objectName: "calibSyncFirstLink"
                                        Layout.alignment: Qt.AlignHCenter
                                        visible: !Calib.syncImportAvailable
                                        text: qsTr("Synchroniser la mire d'abord")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fzMd
                                        font.weight: Font.Medium
                                        color: syncLinkMa.containsMouse ? Theme.text : Theme.accentText
                                        Behavior on color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                                        MouseArea {
                                            id: syncLinkMa
                                            anchors.fill: parent
                                            anchors.margins: -Theme.s2
                                            hoverEnabled: true
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: root.syncMireFirst()
                                        }
                                    }
                                }
                            }

                            RowLayout {
                                id: videoPreviewRow
                                anchors.horizontalCenter: parent.horizontalCenter
                                spacing: root.previewGap
                                opacity: Calib.bothVideosSelected ? 1 : 0
                                Behavior on opacity { NumberAnimation { duration: Theme.motionSlow; easing.type: Theme.easeOut } }

                                CalibPreviewSlot {
                                    previewName: "calibPreviewLeft"
                                    slotWidth: videoPreviewHost.videoSlotWidth
                                    slotHeight: videoPreviewHost.videoSlotHeight
                                    caption: qsTr("Caméra gauche")
                                    path: Calib.leftVideo
                                    liveSlot: Calib.previewSlotLeft
                                }
                                CalibPreviewSlot {
                                    previewName: "calibPreviewRight"
                                    slotWidth: videoPreviewHost.videoSlotWidth
                                    slotHeight: videoPreviewHost.videoSlotHeight
                                    caption: qsTr("Caméra droite")
                                    path: Calib.rightVideo
                                    rightSide: true
                                    liveSlot: Calib.previewSlotRight
                                }
                            }
                        }
                    }
                }
            }

            Item {
                id: resultsPane
                objectName: "calibResultsColumn"
                SplitView.preferredWidth: root.resultsColumnWidth
                SplitView.minimumWidth: root.resultsMinWidth
                SplitView.maximumWidth: root.resultsMaxWidth
                clip: true

                CalibResultsPanel { }
            }
        }
    }
}
