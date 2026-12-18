import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import AquaMeasure

// Préférences de l'application - ouvertes depuis Édition > Préférences.
//
// Demande explicite du client : voir tous les emplacements réels, pouvoir les
// ouvrir, et pouvoir déplacer la racine des données (disque externe, dossier
// synchronisé). Rien n'est deviné : chaque chemin affiché est celui que
// l'application utilise vraiment.
Item {
    id: root
    property var activeShortcutEditor: null
    readonly property int readWidth: Theme.sz(Theme.contentMaxWidth)
    // R-ENREG : la sauvegarde automatique, écrite sans erreur, le dit comme
    // tout autre réglage.
    function setAutoBackup(on) {
        Storage.setAutoBackupEnabled(on)
        if (Storage.autoBackupEnabled === on && Storage.backupMessageLevel !== "error")
            Settings.reportSaved()
    }

    // Écouter les clics sans les consommer : même le fond d'une carte ou
    // la barre de navigation doit permettre de quitter la saisie.
    MouseArea {
        objectName: "shortcutOutsideClickArea"
        parent: root.Window.window ? root.Window.window.contentItem : root
        anchors.fill: parent
        z: 10000
        enabled: root.visible && root.activeShortcutEditor !== null
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onPressed: function(mouse) {
            const editor = root.activeShortcutEditor
            if (editor && editor.activeFocus) {
                const pos = editor.mapFromItem(parent, mouse.x, mouse.y)
                if (!editor.contains(pos))
                    root.forceActiveFocus()
            }
            mouse.accepted = false
        }
    }

    // Pictogrammes du catalogue (Data.behaviorIcons) et leur nom à l'écran.
    readonly property var behaviorLogoNames: ({
        "bite": qsTr("Poisson qui mord"), "graze": qsTr("Feuille"),
        "star": qsTr("Étoile"), "bolt": qsTr("Éclair"), "heart": qsTr("Cœur"),
        "alert": qsTr("Alerte"), "eye": qsTr("Œil"), "arrow": qsTr("Flèche"),
        "flag": qsTr("Drapeau"), "circle": qsTr("Rond")
    })
    readonly property var behaviorLogos: Data.behaviorIcons.map(function(name) {
        return { "icon": name, "label": root.behaviorLogoNames[name] || name }
    })

    BehaviorLookPopup {
        id: behaviorLook
        parent: Overlay.overlay
    }

    signal closeRequested()

    Component.onCompleted: {
        Storage.refresh()
        Data.loadEventTypes()
    }

    Shortcut {
        sequence: "Esc"
        enabled: root.visible && !moveDialog.opened && !restoreDialog.opened
        onActivated: root.closeRequested()
    }

    // Étiquette « Avant restauration » : aucun violet dans Theme.qml, et la
    // maquette retenue (sauvegardes.png) en donne un à ce type seul.
    readonly property color restoreTagColor: "#c4b5fd"
    readonly property color restoreTagSoft: "#2a1f47"

    function backupTagColors(kind) {
        if (kind === "manuelle")
            return { "fill": Theme.accent, "border": Theme.accent, "text": "#ffffff" }
        if (kind === "avant-mise-a-jour")
            return { "fill": Theme.warnSoft, "border": Theme.warn, "text": Theme.warn }
        if (kind === "avant-restauration")
            return { "fill": root.restoreTagSoft, "border": root.restoreTagColor, "text": root.restoreTagColor }
        return { "fill": Theme.pendingBg, "border": Theme.border2, "text": Theme.textMuted }
    }

    function askRestore(entry) {
        restoreDialog.entry = entry
        restoreDialog.open()
    }

    // Bandeau d'information ou d'avertissement, aux couleurs du thème.
    component NoticeBar: Rectangle {
        id: notice
        property string text: ""
        property string level: "warn"   // warn | error | success | info
        default property alias actions: actionsRow.data
        readonly property color tone: level === "error" ? Theme.danger
                                    : level === "success" ? Theme.ok
                                    : level === "info" ? Theme.accentText : Theme.warn
        Layout.fillWidth: true
        visible: text.length > 0
        implicitHeight: noticeRow.implicitHeight + Theme.s3 * 2
        radius: Theme.radiusSm
        color: level === "error" ? Theme.dangerSoft
             : level === "success" ? Theme.okSoft
             : level === "info" ? Theme.accentSoft : Theme.warnSoft
        border.color: notice.tone
        border.width: 1
        opacity: visible ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.motionBase; easing.type: Theme.easeOut } }

        RowLayout {
            id: noticeRow
            anchors.fill: parent
            anchors.margins: Theme.s3
            spacing: Theme.s3
            // Pastille plutôt qu'un pictogramme de police : « ⚠ » n'existe
            // pas dans IBM Plex et s'affichait en carré vide.
            Rectangle {
                Layout.preferredWidth: 20
                Layout.preferredHeight: 20
                Layout.alignment: Qt.AlignVCenter
                radius: 10
                color: notice.tone
                // La coche est le glyphe vectoriel commun : « ✓ » n'existe
                // pas dans IBM Plex, Windows le dessinait comme un « V ».
                SessionBar.Glyph {
                    objectName: "noticeCheckGlyph"
                    visible: notice.level === "success"
                    anchors.centerIn: parent
                    width: 14
                    height: 14
                    name: "check"
                    weight: 2.6
                    tint: Theme.bg
                }
                AppLabel {
                    visible: notice.level !== "success"
                    anchors.centerIn: parent
                    text: notice.level === "info" ? "i" : "!"
                    color: Theme.bg
                    font.pixelSize: Theme.fzSm
                    font.weight: Font.Bold
                }
            }
            AppLabel {
                Layout.fillWidth: true
                text: notice.text
                color: notice.level === "info" ? Theme.text : notice.tone
                font.pixelSize: Theme.fzMd
                wrapMode: Text.WordWrap
                Layout.alignment: Qt.AlignVCenter
            }
            RowLayout {
                id: actionsRow
                spacing: Theme.s2
                Layout.alignment: Qt.AlignVCenter
            }
        }
    }

    ScrollView {
        id: settingsScroll
        objectName: "settingsScroll"
        anchors.fill: parent
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        contentWidth: availableWidth

        ColumnLayout {
            // Colonne de lecture à l'échelle du texte (comme le registre des
            // Données) : à 2560 px le texte grossit, la colonne aussi ; sinon
            // les chemins se coupaient et « Ouvrir le dossier » sortait des
            // cartes (30/11/2026).
            width: Math.min(settingsScroll.availableWidth, root.readWidth)
            x: Math.max(0, (settingsScroll.availableWidth - width) / 2)
            spacing: Theme.spaceMd

            // ── En-tête ────────────────────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.s1

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s2
                    AppLabel {
                        text: qsTr("Préférences")
                        font.pixelSize: Theme.fzXl
                        font.weight: Font.DemiBold
                    }
                    InfoDot {
                        diameter: 15
                        text: qsTr("Réglages propres à ce poste : emplacement des données, sauvegardes et identité utilisée pour signer les annotations.")
                    }
                    Item { Layout.fillWidth: true }
                    GhostButton {
                        small: true
                        implicitWidth: implicitHeight
                        tooltipText: qsTr("Fermer les Préférences (Échap)")
                        onClicked: root.closeRequested()
                        // « ✕ » n'existe pas dans IBM Plex (carré vide à
                        // l'écran) : glyphe vectoriel commun.
                        SessionBar.Glyph {
                            anchors.centerIn: parent
                            width: 12
                            height: 12
                            name: "close"
                            tint: Theme.textMuted
                        }
                    }
                }

                AppLabel {
                    Layout.fillWidth: true
                    text: qsTr("Stockage, sauvegardes et identité de l'annotateur")
                    font.pixelSize: Theme.fzSm
                    color: Theme.textMuted
                    wrapMode: Text.WordWrap
                }
            }

            // ══════════════════════════════════════════════════════
            //  1 · Racine des données
            // ══════════════════════════════════════════════════════
            AppCard {
                Layout.maximumWidth: root.readWidth
                Layout.fillWidth: true
                title: qsTr("Emplacement des données")
                iconName: "folder"
                info: qsTr("Le dossier qui contient tout ce que l'application écrit. Par défaut, c'est le dossier du programme. Vous pouvez le placer ailleurs - un disque externe, un dossier synchronisé - pour libérer de la place ou pour que vos données soient sauvegardées automatiquement par ailleurs.")
                subtitle: !Storage.isDefaultRoot
                    ? qsTr("Emplacement choisi par vous")
                    : (Storage.rootNotice.length > 0
                       ? qsTr("Emplacement par défaut (Documents)")
                       : qsTr("Emplacement par défaut (dossier du programme)"))

                AppLabel {
                    Layout.fillWidth: true
                    text: qsTr("La base, les calibrations, les exports et les vignettes sont regroupés ici. Les vidéos originales restent à leur emplacement : AquaMeasure ne les copie pas.")
                    color: Theme.textMuted
                    font.pixelSize: Theme.fzSm
                    wrapMode: Text.WordWrap
                }

                TextEdit {
                    Layout.fillWidth: true
                    text: Storage.dataRoot
                    readOnly: true
                    selectByMouse: true
                    wrapMode: Text.WrapAnywhere
                    color: Theme.text
                    font.family: Theme.monoFamily
                    font.pixelSize: Theme.fzSm
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s2

                    PrimaryButton {
                        text: qsTr("Modifier…")
                        requires: !Storage.busy
                        disabledReason: qsTr("Une copie est en cours - attendez qu'elle se termine.")
                        tooltipText: qsTr("Choisit un nouveau dossier racine. L'application vous proposera ensuite de copier vos données existantes ; l'ancien emplacement n'est jamais effacé.")
                        onClicked: Storage.pickDataRoot()
                    }
                    GhostButton {
                        text: qsTr("Ouvrir")
                        tooltipText: qsTr("Ouvre la racine des données dans l'explorateur de fichiers.")
                        onClicked: Storage.openPath(Storage.dataRoot)
                    }
                    GhostButton {
                        text: qsTr("Revenir au dossier par défaut")
                        requires: !Storage.isDefaultRoot && !Storage.busy
                        disabledReason: Storage.busy
                            ? qsTr("Une copie est en cours - attendez qu'elle se termine.")
                            : qsTr("Vous êtes déjà sur l'emplacement par défaut.")
                        tooltipText: qsTr("Repointe l'application vers le dossier du programme. Aucun fichier n'est déplacé ni supprimé.")
                        onClicked: Storage.resetDataRoot()
                    }
                    Item { Layout.fillWidth: true }
                }

                // Progression de la copie
                ProgressLine {
                    Layout.fillWidth: true
                    visible: Storage.busy
                    text: Storage.progressText
                }

                // Changer `storage.json` suffit aux chemins, mais pas aux
                // objets déjà vivants : la base est ouverte sur l'ancien
                // fichier et les pages ont chargé leur registre depuis lui.
                // On le dit plutôt que d'afficher une page cohérente sur des
                // données qui ne le sont pas, et on propose de redémarrer
                // tout de suite : même chemin que la restauration
                // (`Storage.restartNow`, verrou d'instance compris).
                Rectangle {
                    objectName: "moveRestartBanner"
                    Layout.fillWidth: true
                    visible: Storage.restartNeeded
                    implicitHeight: restartRow.implicitHeight + Theme.s3 * 2
                    radius: Theme.radiusSm
                    color: Theme.warnSoft
                    border.color: Theme.warn
                    border.width: 1

                    RowLayout {
                        id: restartRow
                        anchors.fill: parent
                        anchors.margins: Theme.s3
                        spacing: Theme.s3

                        AppLabel {
                            objectName: "moveRestartText"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.alignment: Qt.AlignVCenter
                            text: qsTr("Emplacement changé : la base d'annotations est encore ouverte sur l'ancien dossier. Redémarrez AquaMeasure pour que toutes les pages travaillent sur le nouveau.")
                            color: Theme.warn
                            wrapMode: Text.WordWrap
                        }
                        PrimaryButton {
                            objectName: "moveRestartButton"
                            Layout.alignment: Qt.AlignVCenter
                            Layout.minimumWidth: implicitWidth
                            text: qsTr("Redémarrer maintenant")
                            requires: !Storage.busy
                            disabledReason: qsTr("Une copie est en cours - attendez qu'elle se termine.")
                            tooltipText: qsTr("Ferme AquaMeasure et le rouvre aussitôt sur le nouveau dossier.")
                            onClicked: Storage.restartNow()
                        }
                    }
                }

                // Le dossier du programme est protégé (Program Files) : on
                // dit où sont parties les données au lieu de le laisser
                // deviner.
                NoticeBar {
                    objectName: "rootNotice"
                    level: "info"
                    text: Storage.rootNotice
                }
                NoticeBar {
                    objectName: "syncWarning"
                    level: "warn"
                    text: Storage.syncWarning
                }
                NoticeBar {
                    objectName: "diskWarning"
                    level: "warn"
                    text: Storage.diskWarning
                }
            }

            // ══════════════════════════════════════════════════════
            //  2 · Détail des emplacements
            // ══════════════════════════════════════════════════════
            AppCard {
                Layout.maximumWidth: root.readWidth
                Layout.fillWidth: true
                title: qsTr("Espace utilisé")
                iconName: "database"
                info: qsTr("Le détail de ce qui est écrit et où. Chaque ligne s'ouvre dans l'explorateur de fichiers, et le (i) dit ce qu'on perdrait si l'emplacement disparaissait.")

                StorageLocationRow {
                    label: qsTr("Base d'annotations")
                    path: Storage.dbPath
                    warn: !Storage.dbExists
                    details: Storage.dbExists
                        ? qsTr("%1 · modifiée le %2").arg(Storage.dbSize).arg(Storage.dbModified)
                        : qsTr("fichier absent")
                    info: qsTr("Le fichier qui contient TOUT votre travail : les poissons encadrés, les espèces déterminées, les mesures, les comportements, les sessions. C'est la seule source de vérité. Si ce fichier est perdu, tout le travail d'annotation est perdu avec lui - les vidéos ne suffisent pas à le reconstituer. C'est lui que sauvegarde le bouton « Sauvegarder maintenant » ci-dessous.")
                }

                StorageLocationRow {
                    label: qsTr("Calibrations")
                    path: Storage.calibrationsPath
                    details: qsTr("%1 · profil actif « %2 » · %3")
                        .arg(Storage.calibrationsSize)
                        .arg(Storage.calibrationProfile)
                        .arg(Storage.calibrationProfileCount >= 0
                             ? Theme.plural(Storage.calibrationProfileCount, qsTr("profil complet"), qsTr("profils complets"))
                             : qsTr("profils complets : ?"))
                    info: qsTr("Les mesures internes du banc stéréo : la géométrie des deux caméras, leur écartement, et le repère de synchronisation des deux vidéos. Sans elles, plus aucune longueur ne peut être calculée et les images ne peuvent plus être redressées. Les perdre oblige à refaire une calibration avec la mire - et invalide la comparaison avec les mesures passées.")
                }

                StorageLocationRow {
                    label: qsTr("Exports")
                    path: Storage.exportsPath
                    details: qsTr("%1 · %2%3")
                        .arg(Storage.exportsSize)
                        .arg(Storage.exportCount >= 0
                             ? Theme.plural(Storage.exportCount, qsTr("export"), qsTr("exports"))
                             : qsTr("exports : ?"))
                        .arg(Storage.lastExport.length > 0
                             ? qsTr(" · dernier : %1").arg(Storage.lastExport) : "")
                    info: qsTr("Les jeux de données produits : tableaux CSV pour l'analyse, jeux d'images pour réentraîner l'IA. Chaque export est autonome - il emporte ses images - et daté ; aucun n'écrase le précédent. Les perdre ne perd pas votre travail (on peut ré-exporter depuis la base), mais perd la trace exacte de ce qui a été livré à un collègue ou publié.")
                }

                StorageLocationRow {
                    label: qsTr("Médias et vignettes")
                    path: Storage.mediaPath
                    details: Storage.mediaSize
                    info: qsTr("Les images extraites des vidéos et gardées sous la main : vignettes du registre, images de référence des espèces. Ce sont des fichiers recalculables - les perdre ne coûte que du temps de recalcul, à condition d'avoir encore les vidéos. Les vidéos originales, elles, ne sont jamais copiées ici.")
                }
            }

            // ══════════════════════════════════════════════════════
            //  3 · Sauvegardes
            // ══════════════════════════════════════════════════════
            //
            // Maquette retenue : design/retours-terrain-2026-10/images/
            // sauvegardes.png. État en couleur, une action principale, la
            // liste des sauvegardes avec leurs actions au survol.
            AppCard {
                Layout.maximumWidth: root.readWidth
                id: backupsCard
                objectName: "backupsCard"
                Layout.fillWidth: true
                title: qsTr("Sauvegardes")
                iconName: "save"
                info: qsTr("Une sauvegarde est un dossier daté, rangé dans le dossier « sauvegardes » de vos données. Il contient la base des mesures, les calibrations et synchros de chaque session, vos réglages et un inventaire. Pour vous protéger d'une panne du disque ou d'un vol, faites aussi « Sauvegarder vers… » sur un disque externe.")

                readonly property color stateColor: Storage.backupState === "ok" ? Theme.ok
                                                  : Storage.backupState === "old" ? Theme.warn
                                                  : Theme.danger

                // Résultat du démarrage : restauration faite ou refusée.
                NoticeBar {
                    objectName: "startupNotice"
                    level: Storage.startupNoticeLevel
                    text: Storage.startupNotice
                    GhostButton {
                        small: true
                        text: qsTr("Fermer")
                        onClicked: Storage.dismissStartupNotice()
                    }
                }

                // Ligne d'état : vert, ambre au-delà de 7 jours, rouge si aucune.
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s2

                    Rectangle {
                        Layout.preferredWidth: 20
                        Layout.preferredHeight: 20
                        radius: 10
                        color: backupsCard.stateColor
                        Behavior on color { ColorAnimation { duration: Theme.motionBase } }
                        SessionBar.Glyph {
                            objectName: "backupStateCheckGlyph"
                            visible: Storage.backupState === "ok"
                            anchors.centerIn: parent
                            width: 14
                            height: 14
                            name: "check"
                            weight: 2.6
                            tint: Theme.bg
                        }
                        AppLabel {
                            visible: Storage.backupState !== "ok"
                            anchors.centerIn: parent
                            text: Storage.backupState === "old" ? "!" : "×"
                            color: Theme.bg
                            font.pixelSize: Theme.fzSm
                            font.weight: Font.Bold
                        }
                    }
                    AppLabel {
                        objectName: "backupStatusText"
                        Layout.fillWidth: true
                        text: Storage.backupStatusText
                        wrapMode: Text.NoWrap
                        color: backupsCard.stateColor
                        font.pixelSize: Theme.fzMd
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    AppLabel {
                        objectName: "freeSpaceText"
                        text: Storage.freeSpaceText
                        color: Storage.diskWarning.length > 0 ? Theme.warn : Theme.textMuted
                        font.pixelSize: Theme.fzSm
                    }
                }

                AppLabel {
                    Layout.fillWidth: true
                    text: qsTr("Chaque sauvegarde contient la base des mesures, les calibrations, les synchros et vos réglages. Les vidéos n'y sont pas : gardez-les sur leur disque.")
                    color: Theme.textMuted
                    font.pixelSize: Theme.fzSm
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s2

                    PrimaryButton {
                        objectName: "backupNowButton"
                        text: qsTr("Sauvegarder maintenant")
                        requires: Storage.dbExists && !Storage.busy
                        disabledReason: Storage.dbExists
                            ? qsTr("Un traitement est en cours : patientez.")
                            : qsTr("Aucune base à sauvegarder : le fichier d'annotations n'existe pas encore.")
                        tooltipText: qsTr("Crée tout de suite une sauvegarde complète dans le dossier « sauvegardes » de vos données.")
                        onClicked: Storage.backupNow()
                    }
                    GhostButton {
                        objectName: "backupToButton"
                        text: qsTr("Sauvegarder vers…")
                        requires: Storage.dbExists && !Storage.busy
                        disabledReason: Storage.dbExists
                            ? qsTr("Un traitement est en cours : patientez.")
                            : qsTr("Aucune base à sauvegarder : le fichier d'annotations n'existe pas encore.")
                        tooltipText: qsTr("Même sauvegarde, dans un dossier de votre choix : un disque externe ou une clé, à ranger ailleurs que l'ordinateur.")
                        onClicked: Storage.backupTo()
                    }
                    Item { Layout.fillWidth: true }
                    Switch {
                        id: autoBackupSwitch
                        objectName: "autoBackupSwitch"
                        checked: Storage.autoBackupEnabled
                        onToggled: root.setAutoBackup(checked)
                        // Style Basic : rail = dark (coché) ou midlight,
                        // poignée = window (light quand on appuie).
                        palette {
                            dark: Theme.ok
                            midlight: Theme.border2
                            window: Theme.text
                            light: Theme.textMuted
                            mid: Theme.border2
                        }
                    }
                    AppLabel {
                        text: qsTr("Sauvegarde automatique à la fermeture")
                        color: Theme.text
                        font.pixelSize: Theme.fzSm
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.setAutoBackup(!Storage.autoBackupEnabled)
                        }
                    }
                }

                ProgressLine {
                    id: backupProgress
                    Layout.fillWidth: true
                    visible: Storage.busy && Storage.backupMessageLevel === "info"
                    text: Storage.backupMessage
                }
                AppLabel {
                    objectName: "backupMessage"
                    Layout.fillWidth: true
                    visible: Storage.backupMessage.length > 0 && !backupProgress.visible
                    text: Storage.backupMessage
                    color: Storage.backupMessageLevel === "error" ? Theme.danger
                         : Storage.backupMessageLevel === "success" ? Theme.ok
                         : Storage.backupMessageLevel === "warn" ? Theme.warn : Theme.textMuted
                    font.pixelSize: Theme.fzSm
                    wrapMode: Text.WrapAnywhere
                }

                // Restauration programmée : elle s'appliquera au démarrage.
                NoticeBar {
                    objectName: "restorePendingBanner"
                    level: "info"
                    text: Storage.restorePending ? Storage.restorePendingText : ""
                    GhostButton {
                        small: true
                        text: qsTr("Annuler")
                        tooltipText: qsTr("Renonce à la restauration : rien n'a encore été modifié.")
                        onClicked: Storage.cancelRestore()
                    }
                    PrimaryButton {
                        objectName: "restartNowButton"
                        small: true
                        text: qsTr("Redémarrer maintenant")
                        tooltipText: qsTr("Ferme AquaMeasure et le rouvre aussitôt : la sauvegarde est remise en place avant l'ouverture de la base.")
                        onClicked: Storage.restartNow()
                    }
                }

                // Liste des sauvegardes : lignes de 48 px, actions au survol.
                ColumnLayout {
                    objectName: "backupList"
                    Layout.fillWidth: true
                    spacing: 0

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 1
                        color: Theme.border2
                        visible: Storage.backups.length > 0
                    }

                    Repeater {
                        model: Storage.backups
                        delegate: Rectangle {
                            id: backupLine
                            required property var modelData
                            required property int index
                            objectName: "backupRow"
                            Layout.fillWidth: true
                            implicitHeight: Theme.sz(Theme.space2xl)
                            radius: Theme.radiusSm
                            color: lineHover.hovered ? Theme.surfaceHover : "transparent"
                            Behavior on color { ColorAnimation { duration: Theme.motionFast } }

                            // Arrivée de la liste : fondu et léger glissement,
                            // décalés d'une ligne à l'autre.
                            opacity: 0
                            transform: Translate { id: lineShift; y: Theme.s2 }
                            SequentialAnimation {
                                running: true
                                PauseAnimation { duration: Math.min(backupLine.index, 8) * 30 }
                                ParallelAnimation {
                                    NumberAnimation { target: backupLine; property: "opacity"; to: 1; duration: Theme.motionBase; easing.type: Theme.easeOut }
                                    NumberAnimation { target: lineShift; property: "y"; to: 0; duration: Theme.motionBase; easing.type: Theme.easeOut }
                                }
                            }

                            HoverHandler { id: lineHover }

                            Rectangle {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: 1
                                color: Theme.border
                            }

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: Theme.s3
                                anchors.rightMargin: Theme.s2
                                spacing: Theme.s3

                                AppLabel {
                                    Layout.preferredWidth: Theme.sz(130)
                                    wrapMode: Text.NoWrap
                                    text: backupLine.modelData.when
                                    color: Theme.text
                                    font.pixelSize: Theme.fzMd
                                    elide: Text.ElideRight
                                }
                                Item {
                                    Layout.preferredWidth: Theme.sz(150)
                                    Layout.fillHeight: true
                                    Rectangle {
                                        readonly property var tone: root.backupTagColors(backupLine.modelData.kind)
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: tagLabel.implicitWidth + Theme.s3 * 2
                                        height: tagLabel.implicitHeight + Theme.s1 * 2
                                        radius: Theme.radiusSm
                                        color: tone.fill
                                        border.color: tone.border
                                        border.width: 1
                                        AppLabel {
                                            id: tagLabel
                                            anchors.centerIn: parent
                                            text: backupLine.modelData.kindLabel
                                            color: parent.tone.text
                                            font.pixelSize: Theme.fzSm
                                            font.weight: Font.DemiBold
                                        }
                                    }
                                }
                                AppLabel {
                                    Layout.fillWidth: true
                                    text: backupLine.modelData.summary
                                    wrapMode: Text.NoWrap
                                    color: Theme.textMuted
                                    font.pixelSize: Theme.fzMd
                                    elide: Text.ElideRight
                                }
                            }

                            // Actions au survol, posées par-dessus la fin de la
                            // ligne : cachées, elles ne prennent aucune place
                            // au résumé.
                            RowLayout {
                                anchors.right: parent.right
                                anchors.rightMargin: Theme.s2
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: Theme.s2
                                opacity: lineHover.hovered ? 1 : 0
                                enabled: lineHover.hovered
                                Behavior on opacity { NumberAnimation { duration: Theme.motionFast } }
                                GhostButton {
                                    objectName: "backupOpenButton"
                                    small: true
                                    text: qsTr("Ouvrir le dossier")
                                    tooltipText: qsTr("Ouvre ce dossier de sauvegarde dans l'explorateur.")
                                    onClicked: Storage.openPath(backupLine.modelData.path)
                                }
                                GhostButton {
                                    objectName: "backupRestoreButton"
                                    small: true
                                    text: qsTr("Restaurer…")
                                    tooltipText: qsTr("Remet la base, les calibrations et les réglages dans l'état de cette sauvegarde, après confirmation.")
                                    onClicked: root.askRestore(backupLine.modelData)
                                }
                            }
                        }
                    }

                    // Aucune sauvegarde : on dit ce qui va se passer.
                    AppLabel {
                        objectName: "backupEmpty"
                        Layout.fillWidth: true
                        Layout.topMargin: Theme.s2
                        visible: Storage.backups.length === 0
                        text: qsTr("Aucune sauvegarde dans ce dossier pour l'instant. « Sauvegarder maintenant » en crée une ici ; ensuite, AquaMeasure en fait une par jour à la fermeture si la sauvegarde automatique est active.")
                        color: Theme.textMuted
                        font.pixelSize: Theme.fzSm
                        wrapMode: Text.WordWrap
                    }
                }

                AppLabel {
                    objectName: "rotationText"
                    Layout.fillWidth: true
                    text: Storage.rotationText
                    color: Theme.textDim
                    font.pixelSize: Theme.fzXs
                    wrapMode: Text.WordWrap
                }
            }

            // ══════════════════════════════════════════════════════
            //  4 · Comportements
            // ══════════════════════════════════════════════════════
            AppCard {
                Layout.maximumWidth: root.readWidth
                Layout.fillWidth: true
                title: qsTr("Comportements")
                iconName: "point"
                info: qsTr("Créez un événement, par exemple Bouchée ou Passage d’une raie. Ponctuel marque une seule image. Durée suit le poisson d'un début à une fin. La touche d'un type ponctuel le pose sur le poisson ouvert, à l'image affichée ; Maj + la touche le retire. La touche d'un type de durée ouvre le suivi, la même touche l'arrête.")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s2

                    AppTextField {
                        id: behaviorName
                        objectName: "behaviorNameField"
                        Layout.fillWidth: true
                        placeholderText: qsTr("Nom du comportement")
                        onAccepted: addBehaviorButton.clicked()
                    }
                    AppComboBox {
                        id: behaviorLogo
                        objectName: "behaviorLogoSelector"
                        Layout.preferredWidth: 170
                        model: root.behaviorLogos
                        textRole: "label"
                        currentIndex: Math.max(0, Data.behaviorIcons.indexOf(Data.behaviorDefaultIcon))
                    }
                    AppComboBox {
                        id: behaviorScope
                        objectName: "behaviorScopeSelector"
                        Layout.preferredWidth: 150
                        model: [qsTr("Ponctuel"), qsTr("Durée")]
                        currentIndex: 0
                    }
                    PrimaryButton {
                        id: addBehaviorButton
                        objectName: "addBehaviorButton"
                        text: qsTr("Ajouter")
                        requires: behaviorName.text.trim().length > 0 && Data.dbAvailable
                        disabledReason: !Data.dbAvailable
                            ? qsTr("Base d'annotations indisponible.")
                            : qsTr("Saisissez un nom de comportement.")
                        onClicked: {
                            const scope = behaviorScope.currentIndex === 0 ? "instant" : "interval"
                            const logo = root.behaviorLogos[behaviorLogo.currentIndex].icon
                            if (Data.addBehaviorType(behaviorName.text, scope, logo))
                                behaviorName.text = ""
                        }
                    }
                }

                Repeater {
                    model: Data.behaviorTypes
                    delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: behaviorRow.implicitHeight + Theme.s2 * 2
                        radius: Theme.radiusSm
                        color: Theme.panel
                        border.color: Theme.border

                        RowLayout {
                            id: behaviorRow
                            anchors.fill: parent
                            anchors.margins: Theme.s2
                            spacing: Theme.s2

                            // La pastille du type : un clic ouvre couleur et
                            // pictogramme ; une image déposée dessus devient
                            // son pictogramme.
                            EventSymbol {
                                id: lookPastille
                                objectName: "behaviorLookPastille"
                                Layout.preferredWidth: Theme.controlH
                                Layout.preferredHeight: Theme.controlH
                                icon: modelData.icon || ""
                                symbol: modelData.symbol || ""
                                tint: modelData.color || Theme.accent
                                scale: lookDrop.containsDrag ? 1.15 : (lookMouse.containsMouse ? 1.06 : 1)
                                Behavior on scale { NumberAnimation { duration: Theme.motionFast } }
                                Accessible.role: Accessible.Button
                                Accessible.name: qsTr("Couleur et pictogramme de %1").arg(modelData.label)
                                MouseArea {
                                    id: lookMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: behaviorLook.openFor(modelData.id, lookPastille)
                                }
                                DropArea {
                                    id: lookDrop
                                    anchors.fill: parent
                                    onDropped: (drop) => {
                                        if (drop.urls && drop.urls.length > 0)
                                            Data.importBehaviorIcon(modelData.id, String(drop.urls[0]))
                                    }
                                }
                            }

                            AppLabel {
                                Layout.fillWidth: true
                                text: modelData.label
                                color: modelData.isActive ? Theme.text : Theme.textDim
                            }
                            AppLabel {
                                text: modelData.scope === "instant"
                                    ? qsTr("Ponctuel") : qsTr("Durée")
                                color: Theme.textMuted
                                font.pixelSize: Theme.fzXs
                            }

                            // Touche du type, ponctuel ou durée. Lot U : la
                            // touche d'un type de durée ouvre puis arrête
                            // son suivi ; les deux touches communes Début
                            // et Fin (I et O) ont disparu.
                            RowLayout {
                                spacing: Theme.s1
                                visible: typeof Pecks !== "undefined"
                                AppLabel {
                                    text: qsTr("Touche")
                                    color: Theme.textMuted
                                    font.pixelSize: Theme.fzXs
                                }
                                AppTextField {
                                    id: shortcutEditor
                                    objectName: modelData.scope === "instant"
                                        ? "behaviorShortcutField" : "followShortcutField"
                                    Layout.preferredWidth: 46
                                    horizontalAlignment: Text.AlignHCenter
                                    maximumLength: 1
                                    placeholderText: "·"
                                    text: modelData.shortcut || ""
                                    onAccepted: root.forceActiveFocus()
                                    onActiveFocusChanged: {
                                        if (activeFocus)
                                            root.activeShortcutEditor = shortcutEditor
                                        else if (root.activeShortcutEditor === shortcutEditor)
                                            root.activeShortcutEditor = null
                                    }
                                    onEditingFinished: {
                                        if (text.toUpperCase()
                                                === (modelData.shortcut || ""))
                                            return
                                        Pecks.setTypeShortcut(modelData.id, text)
                                    }
                                }
                            }
                            AppLabel {
                                visible: !modelData.isActive
                                text: qsTr("désactivé")
                                color: Theme.warn
                                font.pixelSize: Theme.fzXs
                            }
                            GhostButton {
                                objectName: "behaviorRemoveButton"
                                small: true
                                visible: !modelData.isBuiltin && modelData.isActive
                                text: modelData.usage > 0 ? qsTr("Désactiver") : qsTr("Retirer")
                                // Le garde-fou « ce type est figé par le suivi
                                // en cours » n'a plus d'objet : le suivi
                                // conservé ne fige aucun comportement, il ne
                                // produit qu'une piste.
                                tooltipText: modelData.usage > 0
                                    ? qsTr("Désactive le type sans supprimer ses annotations historiques.")
                                    : qsTr("Supprime ce type encore inutilisé.")
                                onClicked: Data.removeBehaviorType(modelData.id)
                            }
                            AppLabel {
                                visible: modelData.isBuiltin
                                text: qsTr("intégré")
                                color: Theme.textDim
                                font.pixelSize: Theme.fzXs
                            }
                        }
                    }
                }

                AppLabel {
                    Layout.fillWidth: true
                    visible: Data.statusText.length > 0
                    text: Data.statusText
                    color: Theme.textDim
                    font.pixelSize: Theme.fzXs
                    wrapMode: Text.WordWrap
                }
            }

            // ══════════════════════════════════════════════════════
            //  Propositions de l'IA (18/12/2026) : désactivé par défaut,
            //  Fishial propose toutes ses espèces.
            // ══════════════════════════════════════════════════════
            AppCard {
                Layout.maximumWidth: root.readWidth
                Layout.fillWidth: true
                title: qsTr("Propositions de l'IA")
                iconName: "fish"
                info: qsTr("Désactivé, Fishial propose toutes ses espèces. Activé, une espèce hors de la liste de Madagascar remonte à son genre ou à sa famille, ou n'est pas proposée. La recherche manuelle garde toutes les espèces. Le changement vaut pour les propositions suivantes.")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s2

                    Switch {
                        id: proposalsLimitedSwitch
                        objectName: "proposalsLimitedSwitch"
                        checked: Settings.proposalsLimited
                        onToggled: Settings.setProposalsLimited(checked)
                        palette {
                            dark: Theme.ok
                            midlight: Theme.border2
                            window: Theme.text
                            light: Theme.textMuted
                            mid: Theme.border2
                        }
                    }
                    AppLabel {
                        Layout.fillWidth: true
                        text: qsTr("Limiter les propositions de l'IA aux espèces de Madagascar")
                        color: Theme.text
                        font.pixelSize: Theme.fzSm
                        wrapMode: Text.WordWrap
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: Settings.setProposalsLimited(!Settings.proposalsLimited)
                        }
                    }
                }
            }

            // ══════════════════════════════════════════════════════
            //  5 · Identité
            // ══════════════════════════════════════════════════════
            AppCard {
                Layout.maximumWidth: root.readWidth
                Layout.fillWidth: true
                title: qsTr("Identité")
                iconName: "user"
                info: qsTr("Chaque poisson identifié et chaque comportement noté sont signés de ce nom. C'est ce qui permet de savoir plus tard qui a déterminé quoi, et de créditer les bonnes personnes si les données sont publiées.")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s3

                    AppLabel {
                        text: qsTr("Annotateur courant")
                        color: Theme.textMuted
                    }
                    AppLabel {
                        text: Annotator.currentName.length > 0
                            ? Annotator.currentName
                            : qsTr("non renseigné")
                        font.weight: Font.DemiBold
                        color: Annotator.currentName.length > 0 ? Theme.text : Theme.warn
                    }
                    AppLabel {
                        visible: Annotator.currentOrcid.length > 0
                        text: qsTr("ORCID %1").arg(Annotator.currentOrcid)
                        font.family: Theme.monoFamily
                        font.pixelSize: Theme.fzXs
                        color: Theme.textDim
                    }
                    GhostButton {
                        small: true
                        text: Annotator.count > 0 ? qsTr("Changer…") : qsTr("S'identifier…")
                        requires: Annotator.dbAvailable
                        disabledReason: qsTr("Base d'annotations indisponible - vérifiez l'installation de annotations.")
                        tooltipText: qsTr("Déclare une autre personne comme annotateur courant (nom, ORCID facultatif).")
                        onClicked: Annotator.requestDialog()
                    }
                    Item { Layout.fillWidth: true }
                }
            }

            AppLabel {
                Layout.fillWidth: true
                text: Storage.statusText
                visible: Storage.statusText.length > 0
                color: Theme.textDim
                font.pixelSize: Theme.fzXs
                wrapMode: Text.WordWrap
            }

            // « Enregistré » passe en bas de la fenêtre : la page finit
            // au-dessus, il ne se pose sur aucun bouton.
            Item { Layout.preferredHeight: Theme.briefNoticeRoom }
        }
    }

    // ══════════════════════════════════════════════════════════
    //  Dialogue : que faire des données existantes ?
    // ══════════════════════════════════════════════════════════
    //
    // `parent: Overlay.overlay` - leçon du correctif 3b44ff7 : un Dialog
    // instancié dans un élément sans taille se centrerait dans un point 0×0
    // en haut à gauche, avec une largeur négative.
    Dialog {
        id: moveDialog

        property string target: ""

        title: qsTr("Déplacer la racine des données")
        modal: true
        closePolicy: Popup.CloseOnEscape
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Theme.dialogWidth(600, parent ? parent.width : 0)

        background: Rectangle {
            color: Theme.elevated
            radius: Theme.radiusMd
            border.color: Theme.border
            border.width: 1
        }

        contentItem: ColumnLayout {
            spacing: Theme.s3

            AppLabel {
                Layout.fillWidth: true
                text: qsTr("Nouvel emplacement :")
                font.pixelSize: Theme.fzSm
                color: Theme.textMuted
            }
            AppLabel {
                Layout.fillWidth: true
                text: moveDialog.target
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fzSm
                wrapMode: Text.WrapAnywhere
            }

            AppLabel {
                Layout.fillWidth: true
                text: qsTr("Voulez-vous y copier les données actuelles (base d'annotations, calibrations, exports, images) ?")
                wrapMode: Text.WordWrap
            }

            AppLabel {
                Layout.fillWidth: true
                text: qsTr("Dans les deux cas, l'ancien emplacement est CONSERVÉ tel quel : rien n'y est effacé. Une fois la copie vérifiée, c'est à vous de décider de le supprimer ou non.")
                font.pixelSize: Theme.fzXs
                color: Theme.textDim
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: Theme.s1
                spacing: Theme.s2

                GhostButton {
                    text: qsTr("Annuler")
                    tooltipText: qsTr("Ferme sans rien changer : la racine des données reste celle d'aujourd'hui.")
                    onClicked: moveDialog.close()
                }
                Item { Layout.fillWidth: true }
                GhostButton {
                    text: qsTr("Ne rien copier")
                    tooltipText: qsTr("Pointe l'application vers le nouveau dossier sans y copier quoi que ce soit : elle y repartira d'une base vide. À réserver au démarrage d'un nouveau poste.")
                    onClicked: {
                        moveDialog.close()
                        Storage.applyDataRoot(false)
                    }
                }
                PrimaryButton {
                    text: qsTr("Copier puis basculer")
                    tooltipText: qsTr("Copie d'abord toutes les données vers le nouveau dossier, puis y bascule l'application. La copie peut durer plusieurs minutes selon la taille des exports.")
                    onClicked: {
                        moveDialog.close()
                        Storage.applyDataRoot(true)
                    }
                }
            }
        }
    }

    // ══════════════════════════════════════════════════════════
    //  Dialogue : restaurer une sauvegarde ?
    // ══════════════════════════════════════════════════════════
    //
    // Dit la date, le contenu, et qu'une copie de l'état actuel est faite
    // d'abord. Rien n'est remplacé ici : la restauration est programmée et
    // s'applique au prochain démarrage, base fermée.
    Dialog {
        id: restoreDialog
        objectName: "restoreDialog"

        property var entry: ({})

        // Titre dans le contenu : l'en-tête par défaut du style Basic sort
        // en bandeau blanc, hors du thème sombre.
        modal: true
        padding: Theme.s6
        closePolicy: Popup.CloseOnEscape
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Theme.dialogWidth(600, parent ? parent.width : 0)

        enter: Transition {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.motionBase; easing.type: Theme.easeOut }
            NumberAnimation { property: "scale"; from: 0.97; to: 1; duration: Theme.motionBase; easing.type: Theme.easeOut }
        }
        exit: Transition {
            NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.motionFast; easing.type: Theme.easeIn }
        }

        background: Rectangle {
            color: Theme.elevated
            radius: Theme.radiusMd
            border.color: Theme.border
            border.width: 1
        }

        contentItem: ColumnLayout {
            spacing: Theme.s3

            AppLabel {
                Layout.fillWidth: true
                text: qsTr("Restaurer cette sauvegarde ?")
                font.pixelSize: Theme.fzXl
                font.weight: Font.DemiBold
            }
            AppLabel {
                objectName: "restoreDialogDate"
                Layout.fillWidth: true
                text: qsTr("Sauvegarde du %1").arg(restoreDialog.entry.longWhen || "")
                font.pixelSize: Theme.fzLg
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
            }
            AppLabel {
                Layout.fillWidth: true
                text: qsTr("Type : %1").arg(restoreDialog.entry.kindLabel || "")
                color: Theme.textMuted
                font.pixelSize: Theme.fzSm
            }
            AppLabel {
                objectName: "restoreDialogContent"
                Layout.fillWidth: true
                text: qsTr("Elle contient %1").arg(restoreDialog.entry.contentText || "")
                wrapMode: Text.WordWrap
            }
            NoticeBar {
                objectName: "restoreDialogSafety"
                level: "info"
                text: qsTr("Avant de la remettre en place, AquaMeasure copie l'état actuel dans une sauvegarde « Avant restauration » : vous pourrez revenir en arrière.")
            }
            AppLabel {
                Layout.fillWidth: true
                text: qsTr("La restauration se fait au prochain démarrage d'AquaMeasure. Les vidéos ne sont pas touchées.")
                font.pixelSize: Theme.fzSm
                color: Theme.textDim
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: Theme.s1
                spacing: Theme.s2

                GhostButton {
                    objectName: "restoreCancelButton"
                    text: qsTr("Annuler")
                    tooltipText: qsTr("Ferme sans rien programmer.")
                    onClicked: restoreDialog.close()
                }
                Item { Layout.fillWidth: true }
                PrimaryButton {
                    objectName: "restoreConfirmButton"
                    text: qsTr("Programmer la restauration")
                    tooltipText: qsTr("La sauvegarde sera remise en place au prochain démarrage, après une copie de l'état actuel.")
                    onClicked: {
                        restoreDialog.close()
                        Storage.scheduleRestore(restoreDialog.entry.path)
                    }
                }
            }
        }
    }

    Connections {
        target: Storage
        function onRootProposalRequested(path) {
            moveDialog.target = path
            moveDialog.open()
        }
    }
}
