import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Item {
    id: root

    property string activePlayer: "left"

    readonly property bool _transportKeysEnabled:
        Sync.bothVideosSelected && App.currentPage === 2 && !Sync.busy

    function _pauseIfPlaying(side) {
        if (side === "left" && Sync.leftPlaying)
            Sync.toggleLeftPlay()
        else if (side === "right" && Sync.rightPlaying)
            Sync.toggleRightPlay()
    }

    function _handleTransportKey(key, modifiers) {
        if (!root._transportKeysEnabled)
            return false
        const side = root.activePlayer
        if (key === Qt.Key_Space) {
            if (side === "left")
                Sync.toggleLeftPlay()
            else
                Sync.toggleRightPlay()
            return true
        }
        if (key === Qt.Key_Left || key === Qt.Key_Right) {
            const fps = side === "left" ? Sync.leftFps : Sync.rightFps
            const step = (modifiers & Qt.ControlModifier)
                ? Settings.transportJumpStep(fps) : 1
            const delta = key === Qt.Key_Left ? -step : step
            root._pauseIfPlaying(side)
            if (side === "left")
                Sync.stepLeft(delta)
            else
                Sync.stepRight(delta)
            return true
        }
        const panel = side === "left" ? leftPanel : rightPanel
        // Origine / Fin : première et dernière image de la vidéo active.
        if (key === Qt.Key_Home || key === Qt.Key_End) {
            const count = side === "left" ? Sync.leftFrameCount : Sync.rightFrameCount
            if (count <= 0)
                return true
            root._pauseIfPlaying(side)
            panel.jumpTo(key === Qt.Key_Home ? 0 : count - 1)
            return true
        }
        // Ctrl+G : saisir une image ou un temps sur le lecteur actif.
        if (key === Qt.Key_G && (modifiers & Qt.ControlModifier)) {
            panel.beginGoto()
            return true
        }
        return false
    }

    // Rend le clavier à la page, sauf pendant une saisie « aller à ».
    function _focusTransport(panel) {
        if (!panel.gotoEditing)
            transportFocus.forceActiveFocus()
    }

    FocusScope {
        id: transportFocus
        anchors.fill: parent
        focus: root._transportKeysEnabled
        Keys.onPressed: function(event) {
            if (root._handleTransportKey(event.key, event.modifiers))
                event.accepted = true
        }
        Keys.onSpacePressed: function(event) {
            if (root._handleTransportKey(Qt.Key_Space, event.modifiers))
                event.accepted = true
        }
    }

    Connections {
        target: App
        function onCurrentPageChanged() {
            if (App.currentPage === 2 && Sync.bothVideosSelected)
                transportFocus.forceActiveFocus()
        }
    }

    Component.onCompleted: {
        if (App.currentPage === 2 && Sync.bothVideosSelected)
            transportFocus.forceActiveFocus()
    }

    // ── Enveloppe du panneau latéral (SidePanelSplitShell) ───────────
    // La page reçoit l'enveloppe, peut replier le panneau depuis son titre et
    // lui fournit l'encart « Reprendre le décalage » en tête.
    property Item sideShell: null
    readonly property bool sideAttention: root.canDeriveOffset

    // API construite en parallèle : absente, l'encart ne s'affiche pas.
    readonly property bool canDeriveOffset: typeof Sync.canDeriveOffset !== "undefined"
        && Sync.canDeriveOffset === true
    readonly property string derivedOffsetText: typeof Sync.derivedOffsetText !== "undefined"
        && Sync.derivedOffsetText ? String(Sync.derivedOffsetText) : ""
    // Décalage déduit appliqué, en attente de validation.
    readonly property bool derivePending: typeof Sync.derivedSyncPending !== "undefined"
        && Sync.derivedSyncPending === true

    // Resynchroniser une prise déjà mesurée : on le dit avant (cas terrain 16).
    function guardResync(action) {
        const preview = typeof Sessions !== "undefined" && Sessions !== null
            && typeof Sessions.resyncPreview === "function" ? Sessions.resyncPreview() : null
        if (preview && preview.needed === true)
            resyncConfirm.ask(preview, action)
        else
            action()
    }

    ConfirmDialog { id: resyncConfirm; objectName: "syncResyncConfirmDialog" }

    // Contexte actif de la session : la mire ou la prise N.
    readonly property var activeContext: typeof Sessions !== "undefined" && Sessions !== null
        && typeof Sessions.activeContext !== "undefined" && Sessions.activeContext
        ? Sessions.activeContext : ({})
    readonly property string pageTitle: {
        const ctx = root.activeContext
        if (ctx.kind === "calibration")
            return qsTr("Synchroniser la mire")
        if (ctx.kind === "prise") {
            const label = ctx.label ? String(ctx.label) : ""
            const n = label.match(/(\d+)/)
            return n ? qsTr("Synchroniser la prise %1").arg(n[1])
                     : (label.length > 0 ? qsTr("Synchroniser %1").arg(label)
                                         : qsTr("Synchroniser la prise"))
        }
        return qsTr("Synchroniser les vidéos")
    }

    // À l'arrivée sur la page, sous 1600 px de large : panneau replié si les
    // deux vidéos sont déjà choisies (il ne reste qu'à vérifier sur les
    // vidéos), ouvert s'il porte l'étape suivante (choisir les vidéos,
    // reprendre le décalage). Jamais pendant qu'on travaille sur la page.
    readonly property real _windowWidth: root.Window.window ? root.Window.window.width : root.width
    function _suggestSidePanel() {
        if (root.sideShell === null || App.currentPage !== 2)
            return
        root.sideShell.suggestCollapsed(root._windowWidth < Theme.panelsOpenMinWidth
            && Sync.bothVideosSelected && !root.canDeriveOffset)
    }
    onSideShellChanged: root._suggestSidePanel()
    Connections {
        target: App
        function onCurrentPageChanged() { root._suggestSidePanel() }
    }

    property Component sideHeader: Component {
        Rectangle {
            id: deriveHost
            objectName: "deriveOffsetCard"
            visible: root.canDeriveOffset
            implicitHeight: visible ? deriveCol.implicitHeight + Theme.s4 * 2 + Theme.s3 : 0
            color: Theme.panel

            Rectangle {
                anchors.fill: parent
                anchors.margins: Theme.s3
                anchors.bottomMargin: 0
                radius: Theme.radius
                color: Theme.accentSoft
                border.color: Theme.accent

                ColumnLayout {
                    id: deriveCol
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: Theme.s4
                    spacing: Theme.s2

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.s2
                        WorkspaceIcon { name: "sync"; Layout.alignment: Qt.AlignTop }
                        AppLabel {
                            Layout.fillWidth: true
                            text: qsTr("Reprendre le décalage de la prise précédente")
                            font.pixelSize: Theme.fzRead
                            font.weight: Font.DemiBold
                            wrapMode: Text.WordWrap
                        }
                    }
                    AppLabel {
                        objectName: "derivedOffsetLabel"
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: root.derivedOffsetText
                        font.pixelSize: Theme.fzXl
                        font.weight: Font.DemiBold
                        color: Theme.accentText
                        wrapMode: Text.WordWrap
                    }
                    // « Appliquer », puis « Valider le décalage » une fois
                    // appliqué : le second appui valide (cas terrain 17).
                    PrimaryButton {
                        objectName: "applyDerivedOffsetButton"
                        Layout.fillWidth: true
                        text: Sync.deriveActionLabel
                        tooltipText: root.derivePending
                            ? qsTr("Vous avez vérifié les vidéos : ce décalage devient celui de la prise.")
                            : qsTr("Applique ce décalage à la prise affichée, sans chercher le flash.")
                        onClicked: {
                            if (root.derivePending)
                                Sync.deriveOffsetFromPreviousTake()
                            else
                                root.guardResync(function() { Sync.deriveOffsetFromPreviousTake() })
                        }
                    }
                    AppLabel {
                        Layout.fillWidth: true
                        // L'application ne sait pas si les fichiers se suivent :
                        // l'encart le dit au lieu de l'affirmer (recette du
                        // 27/10/2026, prises de deux plongées : -1786 images).
                        text: qsTr("Seulement si les deux prises se suivent sans coupure (fichiers horaires d'un même enregistrement) : le décalage se déduit alors des durées.")
                        font.pixelSize: Theme.fzMd
                        color: Theme.textMuted
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }

    // ══════════════════════════════════════════════════════════════
    ColumnLayout {
        id: pageColumn
        anchors.fill: parent
        spacing: Theme.s2

        // Hauteur laissée aux lecteurs par le titre, les courbes et la
        // console. Les lecteurs prennent la hauteur de leur format ; les
        // courbes restent collées dessous, la place en trop va en bas.
        readonly property real playersAvailableHeight: Math.max(240,
            height - titleRow.height - spacing
            - (flashBand.visible ? flashBand.height + spacing : 0)
            - (curvesPanel.visible ? curvesPanel._shownHeight + spacing : 0)
            - spacing)

        // ── Titre + étapes + décalage ────────────────────────────
        RowLayout {
            id: titleRow
            objectName: "syncTitleRow"
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.sz(48)
            spacing: Theme.s3

            ToolButton {
                objectName: "syncSidePanelToggle"
                // Lot R : une seule icône de réglages par fonction. Panneau replié,
                // c'est celle du rail qui l'ouvre ; ouvert, celle-ci le replie.
                visible: root.sideShell !== null && root.sideShell.sideCollapsible === true
                    && !root.sideShell.sideCollapsed
                Layout.preferredWidth: Theme.sz(36)
                Layout.preferredHeight: Theme.sz(40)
                Accessible.name: qsTr("Replier le panneau")
                ToolTip.visible: hovered
                ToolTip.text: qsTr("Replier le panneau de gauche pour agrandir les vidéos")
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

            // Une ligne : en retour à la ligne, le numéro de la prise
            // partait seul dessous (1920 px) ou sous la vidéo (1366 px). Le
            // titre garde sa largeur ; c'est le résumé du décalage, repris
            // dans le panneau « Résultat synchronisation », qui cède.
            AppLabel {
                objectName: "syncPageTitle"
                Layout.minimumWidth: Math.min(implicitWidth, titleRow.width * 0.4)
                Layout.preferredWidth: implicitWidth
                // Sans résumé du décalage (avant la détection), le titre
                // prend la place libre et pousse l'action à droite.
                Layout.fillWidth: Sync.step < 2
                text: root.pageTitle
                font.pixelSize: Theme.fontHero
                font.weight: Font.DemiBold
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
            }


            // Décalage retenu, dans la police de l'interface et en casse
            // normale (porte visuelle du 28/10/2026 : plus d'étiquette en
            // majuscules à chasse fixe).
            RowLayout {
                visible: Sync.step >= 2
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: Theme.s2
                // Lot S2 : la synchro faite se dit en un mot, avant le
                // décalage (à 1366 px, rien ne le disait sur la page).
                Text {
                    objectName: "syncDoneLabel"
                    // Lot S3 : jamais « Synchronisée » tant qu'un doute reste
                    // (éclair ou synchro déduite à vérifier, vues qui ont
                    // quitté le décalage enregistré).
                    visible: !Sync.flashNeedsCheck && !root.derivePending && !Sync.syncDirty
                    text: qsTr("Synchronisée")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    font.weight: Font.DemiBold
                    color: Theme.ok
                }
                Text {
                    objectName: "syncOffsetSummary"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    // Arrondie au pixel supérieur : au pixel inférieur, le
                    // dernier chiffre partait seul à la ligne (2560 px).
                    Layout.maximumWidth: Math.ceil(implicitWidth)
                    // Deux lignes au plus : à 1366 px, le sens (« la droite
                    // est en retard de 3 images ») reste entier, seules les
                    // images, déjà sous les lecteurs, peuvent être coupées.
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    // Convention unique (wording.offset_label) : signe et sens.
                    text: qsTr("Décalage : %1 · gauche image %2, droite image %3")
                        .arg(Sync.syncOffsetLabel)
                        .arg(Sync.savedLeftFrame)
                        .arg(Sync.savedRightFrame)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    font.weight: Font.Medium
                    font.features: { "tnum": 1 }
                    color: Theme.accentText
                }
                InfoDot {
                    diameter: Theme.sz(16)
                    text: qsTr("Décalage retenu entre les deux caméras, en nombre d'images. « Gauche image 120 » et « droite image 127 » sont les deux images du même instant (le flash, ou l'instant calé à la main) : le décalage est la différence entre les deux. Vérifiez sur les aperçus qu'elles montrent bien le même instant.")
                }
            }

            // Le bouton d'étape reste à droite, quelle que soit la longueur
            // du résumé (lot S : plus de barre des cinq étapes pour pousser).
            Item { Layout.fillWidth: true; visible: Sync.step >= 2 }

            // Action principale de l'étape, toujours visible même panneau
            // replié : détecter le flash, puis passer à la suite. Un seul
            // bouton d'étape suivante à l'écran.
            PrimaryButton {
                objectName: "syncStepButton"
                // Le bandeau du flash porte l'action tant qu'un doute reste.
                visible: Sync.bothVideosSelected && !Sync.busy && !flashBand.shown
                Layout.alignment: Qt.AlignVCenter
                large: true
                icon: Sync.step >= 2 ? "chevronRight" : ""
                quiet: Sync.trimDirty || Sync.syncDirty
                text: Sync.step < 2 ? qsTr("Détecter le flash")
                    : (root.activeContext.kind === "prise"
                        ? qsTr("Mesurer la %1").arg(String(root.activeContext.label || qsTr("prise")).toLowerCase())
                        : qsTr("Passer à la calibration"))
                tooltipText: Sync.step < 2
                    ? qsTr("Cherche le flash sur les deux vidéos et en déduit le décalage.")
                    : (root.activeContext.kind === "prise"
                        ? qsTr("Ouvre cette prise dans Mesure, avec la synchro que vous venez de caler.")
                        : qsTr("Passe à l'étalonnage stéréo avec les vidéos limitées à leur partie utile."))
                onClicked: Sync.step >= 2 ? App.goToNextFromSync()
                                          : root.guardResync(function() { Sync.runDetectFromUi() })
            }
        }

        // ── Flash douteux ou introuvable (F3 du 07/12/2026) ─────────
        // Rien n'est enregistré : le bandeau ambre dit pourquoi et porte la
        // seule action bleue de l'écran. À vérifier, les deux lecteurs
        // montrent les deux images du flash côte à côte ; introuvable, la
        // personne place les vidéos sur un même instant et les cale.
        Rectangle {
            id: flashBand
            objectName: "syncFlashBand"
            readonly property bool shown: !Sync.busy && (Sync.flashNeedsCheck || Sync.flashMissing)
            Layout.fillWidth: true
            Layout.preferredHeight: shown ? flashBandRow.implicitHeight + Theme.s3 * 2 : 0
            visible: shown
            radius: Theme.radius
            color: Theme.warnSoft
            border.color: Theme.warn
            border.width: 1

            RowLayout {
                id: flashBandRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: Theme.s4
                anchors.rightMargin: Theme.s3
                spacing: Theme.s3

                SessionBar.Glyph {
                    Layout.alignment: Qt.AlignVCenter
                    Layout.preferredWidth: Theme.sz(22)
                    Layout.preferredHeight: Theme.sz(22)
                    name: "warning"
                    tint: Theme.warn
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: Theme.s1
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.s2
                        AppLabel {
                            objectName: "syncFlashTitle"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: Sync.flashTitle
                            font.pixelSize: Theme.fzLg
                            font.weight: Font.DemiBold
                            color: Theme.warn
                            wrapMode: Text.WordWrap
                        }
                        InfoDot {
                            visible: Sync.flashReasons.length > 0
                            diameter: Theme.sz(16)
                            text: Sync.flashReasons
                        }
                    }
                    AppLabel {
                        objectName: "syncFlashDetail"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: Sync.flashDetail
                        font.pixelSize: Theme.fzMd
                        color: Theme.text
                        wrapMode: Text.WordWrap
                    }
                    // Zones du flash : à tracer, ayant servi ou posées.
                    AppLabel {
                        objectName: "syncFlashRoiNote"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        visible: text.length > 0
                        text: Sync.flashRoiNote
                        font.pixelSize: Theme.fzSm
                        font.weight: Sync.flashRoiPending ? Font.DemiBold : Font.Normal
                        color: Sync.flashRoiPending ? Theme.accentText : Theme.textMuted
                        wrapMode: Text.WordWrap
                    }
                }
                // Le geste le plus sûr : une zone par vue, la luminosité
                // n'est mesurée que là ; la détection repart seule. À contour :
                // un seul bouton bleu plein à l'écran.
                PrimaryButton {
                    objectName: "syncFlashFrame"
                    Layout.alignment: Qt.AlignVCenter
                    large: true
                    quiet: true
                    visible: !Sync.flashRoiPending
                    text: Sync.flashRoiActionLabel
                    tooltipText: qsTr("Tracez un rectangle autour du flash sur chaque vue : seule cette zone compte, une personne qui passe ailleurs ne gêne plus. La détection repart dès les deux zones posées.")
                    onClicked: Sync.frameFlash()
                }
                // Plusieurs éclairs possibles : la suivante, la plus
                // probable venant d'abord.
                GhostButton {
                    objectName: "syncFlashNextProposal"
                    Layout.alignment: Qt.AlignVCenter
                    visible: Sync.flashProposalCount > 1
                    text: qsTr("Autre proposition (%1/%2)")
                        .arg(Sync.flashProposalIndex + 1).arg(Sync.flashProposalCount)
                    tooltipText: qsTr("Montre le prochain éclair possible sur les deux vidéos.")
                    onClicked: Sync.nextFlashProposal()
                }
                // Ce qui est enregistré est toujours ce que montrent les
                // lecteurs. Flash introuvable : tant que les vidéos n'ont pas
                // bougé, le bouton reste à contour (pas de calage en un clic
                // sur les deux premières images).
                PrimaryButton {
                    objectName: "syncFlashAction"
                    Layout.alignment: Qt.AlignVCenter
                    large: true
                    quiet: Sync.flashMissing && !Sync.flashViewsMoved
                    text: Sync.flashNeedsCheck && !Sync.flashViewsMoved ? qsTr("Valider ce décalage")
                        : (Sync.flashNeedsCheck ? qsTr("Valider les images affichées")
                                                : qsTr("Caler sur les images affichées"))
                    tooltipText: Sync.flashNeedsCheck && !Sync.flashViewsMoved
                        ? qsTr("Les deux images montrent le même éclair : ce décalage devient celui de la paire.")
                        : qsTr("Le décalage est pris entre les deux images affichées (%1 et %2).")
                            .arg(Sync.leftCurrentFrame).arg(Sync.rightCurrentFrame)
                    onClicked: {
                        if (Sync.flashNeedsCheck)
                            root.guardResync(function() { Sync.validateFlash() })
                        else
                            root.guardResync(function() { Sync.applyManualFromCurrent() })
                    }
                }
            }
        }

        // ── Zone vidéo principale ────────────────────────────────
        Item {
            id: playersArea
            objectName: "syncPlayersArea"
            Layout.fillWidth: true
            Layout.preferredHeight: Sync.bothVideosSelected
                ? Math.min(pageColumn.playersAvailableHeight, playersRow.idealHeight)
                : pageColumn.playersAvailableHeight

            // État vide conçu (porte visuelle du 28/10/2026) : une zone de
            // dépôt qui porte l'action principale de l'étape, au lieu d'un
            // carré gris et d'un renvoi vers le panneau de gauche.
            Rectangle {
                id: syncEmpty
                objectName: "syncEmptyState"
                anchors.fill: parent
                radius: Theme.radius
                readonly property bool hasLeft: String(Sync.leftVideo).length > 0
                readonly property bool hasRight: String(Sync.rightVideo).length > 0
                readonly property bool hovering: syncDrop.containsDrag || syncEmptyMa.containsMouse
                color: hovering ? Theme.surfaceHover : Theme.panel
                border.color: hovering ? Theme.accent : Theme.border2
                border.width: 1
                opacity: Sync.bothVideosSelected ? 0 : 1
                visible: opacity > 0.01
                Behavior on opacity { NumberAnimation { duration: Theme.motionSlow; easing.type: Theme.easeOut } }
                Behavior on color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }

                // Un seul chemin d'import (D1 remplacée le 27/11, « Importer »
                // le 30/11) : avec une session, la fenêtre Importer, ouverte
                // sur cette page ; sans session, « Nouvelle session ». Cette
                // page ne charge ni ne remplace plus rien.
                readonly property bool sessionApi: typeof Sessions !== "undefined" && Sessions !== null
                    && typeof Sessions.requestVideoPicker === "function"
                function chooseMissing() {
                    if (syncEmpty.sessionApi) {
                        if (typeof Sessions.requestImport === "function")
                            Sessions.requestImport("home")
                        else
                            Sessions.requestVideoPicker()
                        return
                    }
                    if (!syncEmpty.hasLeft)
                        Sync.pickLeftVideo()
                    if (String(Sync.leftVideo).length > 0 && String(Sync.rightVideo).length === 0)
                        Sync.pickRightVideo()
                }
                // Fichiers déposés : la même fenêtre, préremplie (gauche, droite).
                function dropFiles(left, right) {
                    if (!syncEmpty.sessionApi)
                        return false
                    if (typeof Sessions.requestVideoPickerWith === "function")
                        Sessions.requestVideoPickerWith(left, right)
                    else
                        Sessions.requestVideoPicker()
                    return true
                }

                MouseArea {
                    id: syncEmptyMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: syncEmpty.chooseMissing()
                }

                // Deux fichiers déposés : celui dont le nom dit LEFT / gauche
                // va à gauche ; sinon l'ordre du dépôt. Un seul fichier
                // complète le côté manquant.
                DropArea {
                    id: syncDrop
                    anchors.fill: parent
                    onDropped: (drop) => {
                        const files = (drop.urls || []).map(u => decodeURIComponent(String(u).replace(/^file:\/{2,3}/, "")))
                        if (files.length === 0)
                            return
                        if (files.length >= 2) {
                            const isLeft = (p) => /left|gauche|_g\b/i.test(p)
                            const swap = !isLeft(files[0]) && isLeft(files[1])
                            const left = swap ? files[1] : files[0]
                            const right = swap ? files[0] : files[1]
                            if (!syncEmpty.dropFiles(left, right)) {
                                Sync.setUserVideo(true, left)
                                Sync.setUserVideo(false, right)
                            }
                        } else if (!syncEmpty.dropFiles(syncEmpty.hasLeft ? "" : files[0],
                                                        syncEmpty.hasLeft ? files[0] : "")) {
                            Sync.setUserVideo(!syncEmpty.hasLeft, files[0])
                        }
                        drop.accept()
                    }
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
                        objectName: "syncEmptyTitle"
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: syncEmpty.hasLeft ? qsTr("Il manque la vidéo de la caméra droite")
                            : (syncEmpty.hasRight ? qsTr("Il manque la vidéo de la caméra gauche")
                                                  : qsTr("Aucune vidéo à synchroniser"))
                        font.pixelSize: Theme.fzXl
                        font.weight: Font.DemiBold
                        wrapMode: Text.WordWrap
                    }
                    AppLabel {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        // Avec une session : un seul bouton « Importer », dans la
                        // barre de session (30/11/2026) ; la zone reste un dépôt.
                        text: syncEmpty.sessionApi
                            ? qsTr("Déposez ici les deux vidéos filmées en même temps, ou importez-les avec « Importer », en haut.")
                            : qsTr("Déposez ici les deux vidéos filmées en même temps, ou choisissez-les sur le PC.")
                        font.pixelSize: Theme.fzRead
                        color: Theme.textMuted
                        wrapMode: Text.WordWrap
                    }
                    PrimaryButton {
                        objectName: "syncChooseVideosButton"
                        visible: !syncEmpty.sessionApi
                        Layout.alignment: Qt.AlignHCenter
                        Layout.topMargin: Theme.s2
                        large: true
                        icon: "chevronRight"
                        text: syncEmpty.hasLeft ? qsTr("Choisir la vidéo droite")
                            : (syncEmpty.hasRight ? qsTr("Choisir la vidéo gauche")
                                                  : (syncEmpty.sessionApi ? qsTr("Importer les vidéos")
                                                                          : qsTr("Choisir les deux vidéos")))
                        tooltipText: syncEmpty.sessionApi
                            ? qsTr("Ouvre la fenêtre Importer : depuis le PC, la mire réutilisée comme prise, ou une paire déjà dans une session.")
                            : qsTr("La vidéo de la caméra gauche, puis celle de la caméra droite.")
                        onClicked: syncEmpty.chooseMissing()
                    }
                }
            }

            // Deux visionneuses côte à côte - largeur égale forcée (50 / 50).
            // Le cadre vidéo garde le format de la vidéo : plus de grande
            // boîte noire en portrait, la hauteur libérée revient aux courbes.
            Row {
                id: playersRow
                width: parent.width
                height: Math.min(parent.height, playersRow.idealHeight)
                spacing: Theme.s3
                visible: Sync.bothVideosSelected

                readonly property real panelW: Math.max(0, (width - spacing * 2 - 1) / 2)
                readonly property real videoRatio: Sync.leftVideoWidth > 0 && Sync.leftVideoHeight > 0
                    ? Sync.leftVideoWidth / Sync.leftVideoHeight : 16 / 9
                // Hauteur des commandes sous la vidéo (transport, timeline,
                // fenêtre), lue sur le lecteur lui-même.
                readonly property real controlsH: Math.max(0, leftPanel.implicitHeight - leftPanel.videoMinHeight)
                readonly property real idealHeight: playersRow.panelW / playersRow.videoRatio + playersRow.controlsH

                VideoSyncPanel {
                    id: leftPanel
                    objectName: "syncLeftPanel"
                    readonly property real videoMinHeight: 180
                    width:  playersRow.panelW
                    height: playersRow.height
                    active: root.activePlayer === "left"
                    sideLabel:       qsTr("Caméra gauche")
                    videoPath:       Sync.leftVideo
                    frameCount:      Sync.leftFrameCount
                    fps:             Sync.leftFps
                    currentFrame:    Sync.leftCurrentFrame
                    inFrame:         Sync.leftInFrame
                    outFrame:        Sync.leftOutFrame
                    pinFrame:        Sync.leftPinFrame
                    playing:         Sync.leftPlaying
                    detectWindowS:   Sync.detectWindowS
                    roiDrawEnabled:  Sync.roiModeEnabled
                    flashRoi:        Sync.leftRoi
                    videoWidth:      Sync.leftVideoWidth
                    videoHeight:     Sync.leftVideoHeight
                    onActivated: {
                        root.activePlayer = "left"
                        root._focusTransport(leftPanel)
                    }
                    onGotoClosed: transportFocus.forceActiveFocus()
                    onSeek:        (f) => Sync.seekLeft(f)
                    onStepBy:      (d) => Sync.stepLeft(d)
                    onTogglePlay:  Sync.toggleLeftPlay()
                    onInChanged:   (f) => Sync.setLeftIn(f)
                    onOutChanged:  (f) => Sync.setLeftOut(f)
                    onPinChanged:  (f) => Sync.setLeftPin(f)
                    onDetectWindowChanged: (s) => Sync.setDetectWindowS(s)
                    onFlashRoiEdited: (r) => Sync.setLeftRoiFromList(r)
                }

                Rectangle {
                    width: 1
                    height: parent.height
                    color: Theme.border
                    opacity: 0.5
                }

                VideoSyncPanel {
                    id: rightPanel
                    objectName: "syncRightPanel"
                    width:  playersRow.panelW
                    height: playersRow.height
                    active: root.activePlayer === "right"
                    sideLabel:       qsTr("Caméra droite")
                    videoPath:       Sync.rightVideo
                    frameCount:      Sync.rightFrameCount
                    fps:             Sync.rightFps
                    currentFrame:    Sync.rightCurrentFrame
                    inFrame:         Sync.rightInFrame
                    outFrame:        Sync.rightOutFrame
                    pinFrame:        Sync.rightPinFrame
                    playing:         Sync.rightPlaying
                    detectWindowS:   Sync.detectWindowS
                    roiDrawEnabled:  Sync.roiModeEnabled
                    flashRoi:        Sync.rightRoi
                    videoWidth:      Sync.rightVideoWidth
                    videoHeight:     Sync.rightVideoHeight
                    onActivated: {
                        root.activePlayer = "right"
                        root._focusTransport(rightPanel)
                    }
                    onGotoClosed: transportFocus.forceActiveFocus()
                    onSeek:        (f) => Sync.seekRight(f)
                    onStepBy:      (d) => Sync.stepRight(d)
                    onTogglePlay:  Sync.toggleRightPlay()
                    onInChanged:   (f) => Sync.setRightIn(f)
                    onOutChanged:  (f) => Sync.setRightOut(f)
                    onPinChanged:  (f) => Sync.setRightPin(f)
                    onDetectWindowChanged: (s) => Sync.setDetectWindowS(s)
                    onFlashRoiEdited: (r) => Sync.setRightRoiFromList(r)
                }
            }

            // Détection en cours : la ligne d'attente commune, une seule fois.
            SyncBusyOverlay {}
        }

        // ── Courbes luminosité (repliées par défaut) ─────────────
        BrightnessCurvesPanel {
            id: curvesPanel
            Layout.fillWidth: true
        }

        Item { Layout.fillHeight: true }
    }
}
