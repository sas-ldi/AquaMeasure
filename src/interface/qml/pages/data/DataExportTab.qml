import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Export de la session (lot S : le bilan vit dans Sessions, le registre dans
// Mesure). Quatre paquets (tableaux, jeu de détection, jeu de suivi et
// comportements, jeu broutage), progression, annulation, puis le dossier à
// ouvrir.
Item {
    id: root
    property bool advancedOpen: false
    property string lastNotifiedDirectory: ""

    function exportButtonText() {
        if (ProTools.busy)
            return qsTr("Export en cours…")
        // Le bouton dit ce qu'on obtient ; le nom des formats (COCO, YOLO,
        // MOT) reste dans la bulle du choix, pour l'expert.
        if (ProTools.sessionExportFormat === "tracking")
            return qsTr("Exporter les images du suivi")
        if (ProTools.sessionExportFormat === "grazing")
            return qsTr("Exporter le jeu broutage")
        if (ProTools.sessionExportFormat === "csv")
            return qsTr("Exporter les tableaux")
        return qsTr("Exporter les images des poissons")
    }

    readonly property bool hasSession: Sessions.selectedId.length > 0

    readonly property bool trackingEmpty: ProTools.sessionExportFormat === "tracking"
        && Sessions.selectedTrackCount <= 0 && Sessions.selectedEventCount <= 0
    // Jeu broutage : il faut un poisson suivi et un événement pointé ; un
    // événement sans piste seul donnerait zéro exemple (échec dit à la fin).
    readonly property bool grazingEmpty: ProTools.sessionExportFormat === "grazing"
        && (Sessions.selectedTrackCount <= 0 || Sessions.selectedEventCount <= 0)
    readonly property string exportDisabledReason: !root.hasSession
        ? qsTr("Créez ou sélectionnez une session.")
        : Sessions.selectedPairCount <= 0
        ? qsTr("Ajoutez au moins une paire de vidéos à cette session.")
        : root.trackingEmpty
        ? qsTr("Cette session n'a encore ni piste ni événement.")
        : root.grazingEmpty
        ? qsTr("Suivez un poisson et pointez un broutage ou une bouchée sur sa piste.")
        : ProTools.busy
        ? qsTr("Un export est déjà en cours.") : ""

    AppCard {
        id: exportCard
        objectName: "dataExportCard"
        // Lot S3 : la carte s'arrête sous son contenu ; elle ne s'étire plus
        // sur toute la hauteur de la page.
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        height: Math.min(parent.height, Math.ceil(exportCard.contentHeight))
        wide: true
        title: qsTr("Exporter la session")
        iconName: "export"
        subtitle: root.hasSession
            ? qsTr("%1 · annotateur : %2")
                .arg(Sessions.selectedName)
                .arg(Annotator.currentName.length > 0 ? Annotator.currentName : qsTr("non renseigné"))
            : qsTr("Aucune session active")

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 0
            spacing: Theme.s3

            // Lot S : l'écran d'export. Quatre cartes, un bouton.
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: Theme.s4
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: Theme.s2

                    TrainingExportChoices {
                        id: exportFormatSelector
                        objectName: "sessionExportFormatSelector"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        cards: true
                        Layout.fillHeight: false
                        enabledChoices: !ProTools.busy
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: Theme.s2

                    ExportProgressRow {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                    }

                    PrimaryButton {
                        objectName: "sessionExportButton"
                        Layout.fillWidth: true
                        Layout.maximumWidth: Theme.sz(420)
                        large: true
                        text: root.exportButtonText()
                        requires: root.hasSession
                            && Sessions.selectedPairCount > 0
                            && !root.trackingEmpty
                            && !root.grazingEmpty
                            && !ProTools.busy
                        disabledReason: root.exportDisabledReason
                        tooltipText: exportFormatSelector.description(ProTools.sessionExportFormat)
                        onClicked: ProTools.exportSession(Sessions.selectedId)
                    }

                    // Où l'export sera écrit : le dossier par défaut, ou celui
                    // choisi une fois (« Exporter vers… »), retenu ensuite.
                    RowLayout {
                        objectName: "exportDestinationRow"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        visible: typeof ProTools.exportDirectory === "string"
                        spacing: Theme.s2
                        SessionBar.Glyph {
                            Layout.preferredWidth: Theme.s4
                            Layout.preferredHeight: Theme.s4
                            Layout.alignment: Qt.AlignVCenter
                            name: "folder"
                            tint: Theme.textMuted
                        }
                        AppLabel {
                            id: exportDestinationLabel
                            objectName: "exportDestinationLabel"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.maximumWidth: implicitWidth
                            text: String(ProTools.exportDirectory || "")
                            color: Theme.textMuted
                            font.family: Theme.monoFamily
                            font.pixelSize: Theme.fzXs
                            wrapMode: Text.NoWrap
                            elide: Text.ElideMiddle
                            HoverHandler { id: destinationHover }
                            ToolTip.visible: destinationHover.hovered && exportDestinationLabel.truncated
                            ToolTip.delay: 400
                            ToolTip.text: exportDestinationLabel.text
                        }
                        GhostButton {
                            objectName: "exportDestinationButton"
                            link: true
                            small: true
                            enabled: !ProTools.busy
                            text: qsTr("Exporter vers…")
                            tooltipText: qsTr("Choisir le dossier où écrire les exports. Il est retenu pour les suivants.")
                            onClicked: ProTools.chooseExportDirectory()
                        }
                        GhostButton {
                            objectName: "exportDestinationResetButton"
                            visible: ProTools.exportDirectoryIsDefault === false
                            link: true
                            small: true
                            enabled: !ProTools.busy
                            text: qsTr("Dossier par défaut")
                            onClicked: ProTools.resetExportDirectory()
                        }
                        Item { Layout.fillWidth: true }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: Theme.s2

                        GhostButton {
                            objectName: "advancedExportSettingsButton"
                            text: root.advancedOpen ? qsTr("Masquer les réglages") : qsTr("Réglages avancés")
                            small: true
                            Layout.alignment: Qt.AlignLeft
                            onClicked: {
                                root.advancedOpen = !root.advancedOpen
                                if (root.advancedOpen) summaryScroll.contentItem.contentY = 0
                            }
                        }
                    }
                }
            }

            // Sous le bouton : le résultat du dernier export, une vidéo
            // manquante, les réglages avancés. Cette zone défile seule.
            Item {
                id: summaryArea
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 0
                Layout.preferredHeight: summaryColumn.implicitHeight
                readonly property var flick: summaryScroll.contentItem
                readonly property bool more: flick
                    && flick.contentHeight - flick.contentY - flick.height > 1
                readonly property bool overflows: flick && flick.contentHeight - flick.height > 1

            ScrollView {
                id: summaryScroll
                objectName: "dataExportScrollView"
                anchors.fill: parent
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ScrollBar.vertical.policy: summaryArea.overflows ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded

                // La barre visible ne recouvre pas les nombres de droite.
                ColumnLayout {
                    id: summaryColumn
                    width: summaryScroll.availableWidth
                        - (summaryArea.overflows ? summaryScroll.ScrollBar.vertical.width + Theme.s1 : 0)
                    spacing: Theme.s3
                    // Le résultat du dernier export, sous le format qui l'a
                    // produit seulement (un autre format choisi repart à neuf).
                    ColumnLayout {
                        objectName: "sessionExportResult"
                        Layout.fillWidth: true
                        visible: ProTools.lastExport.kind === "session"
                            && ProTools.lastExport.status !== "idle"
                            && ProTools.lastExport.status !== "running"
                            && String(ProTools.lastExport.format || "") === ProTools.sessionExportFormat
                        spacing: Theme.s1
                        AppLabel {
                            objectName: "sessionExportStatus"
                            Layout.fillWidth: true
                            // Une partie promise manque : jamais « terminé » sans le dire.
                            text: ProTools.lastExport.status === "success"
                                ? (ProTools.lastExport.incomplete
                                    ? qsTr("L'export s'est terminé avec des manques :")
                                    : qsTr("Export terminé. Ouvrez le dossier pour vérifier son contenu."))
                                : ProTools.lastExport.error
                            color: ProTools.lastExport.status === "success"
                                ? (ProTools.lastExport.incomplete ? Theme.warn : Theme.ok)
                                : (ProTools.lastExport.status === "error" ? Theme.danger : Theme.textMuted)
                            wrapMode: Text.WordWrap
                        }
                        // Ce que contient le paquet (jeu broutage : exemples
                        // par étiquette et par sous-ensemble), en clair.
                        AppLabel {
                            objectName: "sessionExportNote"
                            Layout.fillWidth: true
                            visible: ProTools.lastExport.status === "success"
                                && String(ProTools.lastExport.note || "").length > 0
                                && !exportSuccessDialog.visible
                            text: String(ProTools.lastExport.note || "")
                            wrapMode: Text.WordWrap
                        }
                        // Ce qui manque : un seul endroit à la fois. La fenêtre de
                        // fin le dit tant qu'elle est ouverte, puis la page.
                        AppLabel {
                            objectName: "sessionExportWarning"
                            Layout.fillWidth: true
                            visible: String(ProTools.lastExport.warning || "").length > 0
                                && !exportSuccessDialog.visible
                            text: String(ProTools.lastExport.warning || "")
                            color: Theme.warn
                            font.weight: Font.DemiBold
                            wrapMode: Text.WordWrap
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: ProTools.lastExport.directory.length > 0
                            AppLabel {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: ProTools.lastExport.directory
                                color: Theme.textDim
                                font.family: Theme.monoFamily
                                font.pixelSize: Theme.fzXs
                                // Une ligne, élidée au milieu : repliée, elle
                                // passait sous le bouton « Ouvrir le dossier ».
                                wrapMode: Text.NoWrap
                                elide: Text.ElideMiddle
                            }
                            PrimaryButton {
                                text: qsTr("Ouvrir le dossier")
                                small: true
                                onClicked: ProTools.openLastExportFolder()
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: missingCol.implicitHeight + Theme.s3 * 2
                        visible: ProTools.sessionExportState === "missing"
                        color: Theme.warnSoft
                        radius: Theme.radiusSm
                        border.color: Theme.warn
                        ColumnLayout {
                            id: missingCol
                            anchors.fill: parent
                            anchors.margins: Theme.s3
                            spacing: Theme.s2
                            AppLabel {
                                Layout.fillWidth: true
                                text: ProTools.missingMediaMessage
                                color: Theme.warn
                                wrapMode: Text.WordWrap
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                GhostButton {
                                    text: qsTr("Continuer avec les vidéos disponibles")
                                    Layout.fillWidth: true
                                    onClicked: ProTools.continueSessionExport()
                                }
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: advanced.implicitHeight + Theme.s3 * 2
                        visible: root.advancedOpen
                        color: Theme.panel
                        radius: Theme.radiusSm
                        border.color: Theme.border
                        ColumnLayout {
                            id: advanced
                            anchors.fill: parent
                            anchors.margins: Theme.s3
                            spacing: Theme.s3
                            AppLabel {
                                text: qsTr("Découpage entraînement / validation / test (%)")
                                color: Theme.textMuted
                            }
                            RowLayout {
                                objectName: "splitRatiosRow"
                                Layout.fillWidth: true
                                spacing: Theme.s2
                                Repeater {
                                    model: [
                                        { key: "trainPercent", label: qsTr("Entraînement") },
                                        { key: "valPercent", label: qsTr("Validation") },
                                        { key: "testPercent", label: qsTr("Test") }
                                    ]
                                    delegate: ColumnLayout {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 2
                                        AppLabel {
                                            text: modelData.label
                                            color: Theme.textDim
                                            font.pixelSize: Theme.fzXs
                                        }
                                        AppSpinBox {
                                            Layout.fillWidth: true
                                            from: 1
                                            to: 98
                                            value: ProTools[modelData.key]
                                            onValueModified: ProTools[modelData.key] = value
                                        }
                                    }
                                }
                            }
                            AppLabel {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Graine fixe (42) : le même export redonne le même découpage. Une prise, une piste ou un bloc d'images voisines reste toujours d'un seul côté.")
                                color: Theme.textDim
                                font.pixelSize: Theme.fzXs
                                wrapMode: Text.WordWrap
                            }
                            // Jeu broutage : densité des images de chaque exemple.
                            RowLayout {
                                objectName: "grazingDensityRow"
                                Layout.fillWidth: true
                                visible: ProTools.sessionExportFormat === "grazing"
                                spacing: Theme.s2
                                AppLabel {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: qsTr("Jeu broutage : images par seconde")
                                    color: Theme.textMuted
                                    wrapMode: Text.WordWrap
                                }
                                AppSpinBox {
                                    objectName: "grazingDensitySpin"
                                    from: 1
                                    to: 30
                                    value: ProTools.grazingImagesPerSecond
                                    onValueModified: ProTools.grazingImagesPerSecond = value
                                }
                                InfoDot {
                                    text: qsTr("Images réparties sur toute la durée de chaque exemple, au moins huit par exemple : un broutage suivi de bout en bout pendant 2 min 47 s donne 167 images à 1 par seconde.")
                                }
                            }
                            AppLabel { text: qsTr("Version du jeu d'images"); color: Theme.textMuted }
                            AppTextField {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: ProTools.datasetVersion
                                placeholderText: "1.0.0"
                                onEditingFinished: ProTools.datasetVersion = text
                            }
                            AppLabel {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Le jeu d'images contient automatiquement une vue « tous les poissons » et une vue par espèce. Les seuils sont adaptés à la session.")
                                color: Theme.textDim
                                font.pixelSize: Theme.fzXs
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }
            }

                // Fondu du bord bas : la suite du bilan est dessous.
                Rectangle {
                    objectName: "dataExportMoreFade"
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: Theme.s6
                    visible: summaryArea.more
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: Qt.rgba(Theme.elevated.r, Theme.elevated.g, Theme.elevated.b, 0) }
                        GradientStop { position: 1.0; color: Theme.elevated }
                    }
                }
            }

        }
    }

    // Confirmation d'export, centrée dans la fenêtre et contenue dedans : le
    // chemin du dossier, très long, se replie au lieu d'élargir la fenêtre
    // (elle débordait à droite de la page, bord coupé, recette du 27/10).
    Dialog {
        id: exportSuccessDialog
        objectName: "sessionExportSuccessDialog"
        parent: Overlay.overlay
        x: Math.round((parent ? parent.width - width : 0) / 2)
        y: Math.round((parent ? parent.height - height : 0) / 2)
        width: Theme.dialogWidth(560, parent ? parent.width : 0)
        modal: true
        padding: Theme.s5
        title: ProTools.lastExport.incomplete ? qsTr("Export incomplet") : qsTr("Export terminé")

        background: Rectangle {
            color: Theme.elevated
            radius: Theme.radiusMd
            border.color: Theme.border
            border.width: 1
        }

        header: AppLabel {
            text: exportSuccessDialog.title
            leftPadding: Theme.s5
            rightPadding: Theme.s5
            topPadding: Theme.s5
            font.pixelSize: Theme.fzXl
            font.weight: Font.DemiBold
        }

        contentItem: ColumnLayout {
            spacing: Theme.s3

            AppLabel {
                Layout.fillWidth: true
                Layout.preferredWidth: 0
                objectName: "sessionExportDialogLead"
                text: ProTools.lastExport.incomplete
                    ? qsTr("La session a été exportée en partie dans ce dossier :")
                    : qsTr("La session a bien été exportée dans ce dossier :")
                wrapMode: Text.WordWrap
            }
            AppLabel {
                objectName: "sessionExportDirectoryLabel"
                Layout.fillWidth: true
                Layout.preferredWidth: 0
                text: ProTools.lastExport.directory
                color: Theme.textDim
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fzXs
                wrapMode: Text.WrapAnywhere
            }
            // Ce que contient le paquet (jeu broutage), puis ce qui manque.
            AppLabel {
                objectName: "sessionExportDialogNote"
                Layout.fillWidth: true
                Layout.preferredWidth: 0
                visible: String(ProTools.lastExport.note || "").length > 0
                text: String(ProTools.lastExport.note || "")
                wrapMode: Text.WordWrap
            }
            // Ce qui manque (sous-ensemble vide, images écartées ou non
            // écrites, vidéo sans calibration) : sous le dossier concerné.
            AppLabel {
                objectName: "sessionExportDialogWarning"
                Layout.fillWidth: true
                Layout.preferredWidth: 0
                visible: String(ProTools.lastExport.warning || "").length > 0
                text: String(ProTools.lastExport.warning || "")
                color: Theme.warn
                wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: Theme.s2
                spacing: Theme.s2
                PrimaryButton {
                    objectName: "sessionExportOpenFolderButton"
                    text: qsTr("Ouvrir le dossier")
                    onClicked: ProTools.openLastExportFolder()
                }
                Item { Layout.fillWidth: true }
                GhostButton {
                    objectName: "sessionExportCloseButton"
                    text: qsTr("Fermer")
                    onClicked: exportSuccessDialog.close()
                }
            }
        }
    }

    Connections {
        target: ProTools
        function onSessionExportChanged() {
            if (ProTools.sessionExportState === "missing") summaryScroll.contentItem.contentY = 0
        }
        function onLastExportChanged() {
            const state = ProTools.lastExport
            if (state.kind === "session") summaryScroll.contentItem.contentY = 0
            if (state.kind === "session"
                    && state.status === "success"
                    && state.directory.length > 0
                    && state.directory !== root.lastNotifiedDirectory) {
                root.lastNotifiedDirectory = state.directory
                exportSuccessDialog.open()
            }
        }
    }

    // Le bilan (groupes d'identification) se calcule hors du fil de
    // l'interface, une fois l'onglet affiché ; il suit ensuite la session
    // choisie et chaque poisson corrigé.
    function wantReport() {
        if (root.visible && typeof Sessions.refreshReport === "function")
            Sessions.refreshReport()
    }
    onVisibleChanged: root.wantReport()
    // La liste des sessions est relue par l'entrée dans la page, une fois
    // celle-ci affichée (`AppController._reload_page`) : la relire ici en
    // plus retenait le clic sur l'onglet (150 à 290 ms, 17/12/2026).
    Component.onCompleted: root.wantReport()
}
