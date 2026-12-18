import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import AquaMeasure

ApplicationWindow {
    id: win
    property int pageBeforePreferences: 0
    // Portable de terrain 1366 × 768 : la barre des tâches et la barre de
    // titre de Windows laissent environ 690 px à la fenêtre. À 800, elle
    // sortait de l'écran (retour terrain d'octobre 2026).
    minimumWidth:  1280
    minimumHeight: 680
    // Fenêtre du lancement précédent : place, taille, agrandie ou non
    // (`Settings.windowState`, écrit à la fermeture). Première fois, ou
    // écran d'alors débranché : agrandie, comme avant.
    readonly property var savedWindow: typeof Settings !== "undefined" && Settings && Settings.windowState
        ? Settings.windowState : ({})
    readonly property bool savedWindowValid: Number(savedWindow.width) > 0 && Number(savedWindow.height) > 0
    // Dernière place de la fenêtre non agrandie : c'est elle qu'on retient,
    // même quand on ferme agrandi.
    property rect normalGeometry: savedWindowValid
        ? Qt.rect(savedWindow.x, savedWindow.y, savedWindow.width, savedWindow.height)
        : Qt.rect(0, 0, 0, 0)
    visibility: Window.Maximized
    visible: true

    // La barre de titre retenue est-elle encore sur un écran branché ?
    function onAScreen(x, y, w) {
        const screens = Qt.application.screens
        const cx = x + w / 2, cy = y + 16
        for (let i = 0; i < screens.length; ++i) {
            const s = screens[i]
            if (cx >= s.virtualX && cx < s.virtualX + s.width && cy >= s.virtualY && cy < s.virtualY + s.height)
                return true
        }
        return false
    }
    function restoreWindowPlace() {
        if (!win.savedWindowValid)
            return
        if (!win.onAScreen(savedWindow.x, savedWindow.y, savedWindow.width)) {
            // Écran d'alors débranché : agrandie sur l'écran présent.
            win.normalGeometry = Qt.rect(0, 0, 0, 0)
            return
        }
        if (savedWindow.maximized === false) {
            win.visibility = Window.Windowed
            win.x = savedWindow.x
            win.y = savedWindow.y
            win.width = savedWindow.width
            win.height = savedWindow.height
        }
    }
    // Agrandir déplace la fenêtre avant de changer son état : la place n'est
    // notée qu'une fois le geste fini, et seulement fenêtre non agrandie.
    Timer {
        id: geometryNote
        interval: 300
        Component.onCompleted: win.restoreWindowPlace()
        onTriggered: if (win.visibility === Window.Windowed)
            win.normalGeometry = Qt.rect(win.x, win.y, win.width, win.height)
    }
    onXChanged: geometryNote.restart()
    onYChanged: geometryNote.restart()
    onWidthChanged: geometryNote.restart()
    onHeightChanged: geometryNote.restart()
    function rememberWindow() {
        if (typeof Settings === "undefined" || !Settings || typeof Settings.rememberWindow !== "function")
            return
        if (win.visibility === Window.Windowed)
            win.normalGeometry = Qt.rect(win.x, win.y, win.width, win.height)
        const g = win.normalGeometry
        const kept = g.width > 0 ? g : Qt.rect(win.x, win.y, win.minimumWidth, win.minimumHeight)
        Settings.rememberWindow(kept.x, kept.y, kept.width, kept.height, win.visibility !== Window.Windowed)
    }

    // Fermer (croix, Alt+F4, Ctrl+Q, Quitter) : un poisson non enregistré
    // pose d'abord sa question, dans sa fiche (`App.mayQuit`) ; la fermeture
    // reprend après « Enregistrer » ou « Abandonner » (`App.quitConfirmed`).
    onClosing: (close) => {
        if (typeof App !== "undefined" && App && typeof App.mayQuit === "function" && !App.mayQuit()) {
            close.accepted = false
            return
        }
        win.rememberWindow()
    }
    Connections {
        target: App
        ignoreUnknownSignals: true
        function onQuitConfirmed() { win.close() }
    }

    // L'écran répond d'abord (règle du 17/12/2026) : un travail lourd attend
    // qu'une image ait été présentée après le clic (`App.after_paint`). Deux
    // images : la première peut dater d'avant le geste.
    Item {
        id: paintWait
        property bool armed: false
        property int frames: 0
        Connections {
            target: App
            ignoreUnknownSignals: true
            function onPaintRequested() {
                paintWait.frames = 0
                paintWait.armed = true
                win.requestUpdate()
            }
        }
        Connections {
            target: win
            enabled: paintWait.armed
            function onFrameSwapped() {
                paintWait.frames += 1
                if (paintWait.frames < 2) {
                    win.requestUpdate()
                    return
                }
                paintWait.armed = false
                App.framePresented()
            }
        }
    }
    // « Rose Garden matin - AquaMeasure » : la session ouverte se lit aussi
    // dans la barre des tâches et au passage d'une fenêtre à l'autre.
    // Nom de l'application : celui posé par main.py (setApplicationName).
    readonly property string appName: Qt.application.name
    title: typeof Sessions !== "undefined" && Sessions && String(Sessions.selectedName || "").length > 0
        ? qsTr("%1 - %2").arg(Sessions.selectedName).arg(win.appName) : win.appName
    color: Theme.bg

    // Ctrl+F, un seul raccourci : la recherche de la page affichée (Sessions
    // et son bilan, Mesure et son registre), par sa fonction `focusPageSearch`.
    function focusPageSearch() {
        const host = App.currentPage === 7 ? sessionsLoader.item
            : (App.currentPage === 4 ? measureLoader.item : null)
        const page = host ? win._searchPage(host) : null
        if (page)
            page.focusPageSearch()
    }
    function _searchPage(item) {
        if (typeof item.focusPageSearch === "function")
            return item
        const kids = item.children || []
        for (let i = 0; i < kids.length; ++i) {
            const found = win._searchPage(kids[i])
            if (found)
                return found
        }
        return null
    }
    Shortcut {
        objectName: "findShortcut"
        sequences: [StandardKey.Find]
        onActivated: win.focusPageSearch()
    }

    // Une seule bulle d'aide : celles des `ToolTip.text:` (la bulle partagée
    // de Qt) prennent une fois pour toutes le dessin d'AppToolTip.
    AppToolTip { id: tipStyle; visible: false }
    Item {
        id: tipHolder
        visible: false
        Component.onCompleted: tipStyle.dress(ToolTip.toolTip, tipHolder)
    }

    // Dialogues chargés à la demande (évite conflits Overlay / layer au démarrage).
    Loader {
        id: aboutDlgLoader
        active: false
        sourceComponent: AboutDialog {}
    }

    function openAboutDialog() {
        if (!aboutDlgLoader.active)
            aboutDlgLoader.active = true
        aboutDlgLoader.item.open()
    }

    Loader {
        id: charucoDlgLoader
        active: false
        sourceComponent: CalibCharucoSettingsDialog {}
    }
    Loader {
        id: printDlgLoader
        active: false
        sourceComponent: PrintCharucoDialog {}
    }

    Loader {
        id: calibScanDlgLoader
        active: false
        sourceComponent: CalibScanSettingsDialog {}
    }

    Loader {
        id: detectorDlgLoader
        active: false
        sourceComponent: DetectorManagerDialog {}
    }

    function openPrintCharucoDialog() {
        if (!printDlgLoader.active)
            printDlgLoader.active = true
        printDlgLoader.item.open()
    }

    function openDetectorManager() {
        if (!detectorDlgLoader.active)
            detectorDlgLoader.active = true
        detectorDlgLoader.item.open()
    }

    function openPreferences() {
        if (App.currentPage !== 8)
            pageBeforePreferences = App.currentPage
        App.currentPage = 8
    }

    function closePreferences() {
        App.currentPage = pageBeforePreferences === 8 ? 7 : pageBeforePreferences
    }

    // « Qui annote ? » : posé une seule fois, au premier lancement - sans quoi
    // les annotations repartiraient anonymes (author = 'operator' en dur).
    Loader {
        id: annotatorDlgLoader
        active: false
        sourceComponent: AnnotatorDialog {}
    }

    function openAnnotatorDialog(allowCancel) {
        if (!annotatorDlgLoader.active)
            annotatorDlgLoader.active = true
        annotatorDlgLoader.item.allowCancel = allowCancel === true
        annotatorDlgLoader.item.open()
    }

    // Plus de dialogue « Qui annote ? » au lancement (décision du pilote,
    // 27/11/2026) : le nom se demande en une ligne dans la fiche, au premier
    // enregistrement d'un poisson ; l'ORCID est dans Préférences, Identité.

    function openCharucoSettingsDialog() {
        if (!charucoDlgLoader.active)
            charucoDlgLoader.active = true
        charucoDlgLoader.item.open()
    }

    function openCalibScanSettingsDialog() {
        if (!calibScanDlgLoader.active)
            calibScanDlgLoader.active = true
        calibScanDlgLoader.item.open()
    }

    Connections {
        target: App
        function onOpenCharucoSettingsRequested() { win.openCharucoSettingsDialog() }
        function onOpenCalibScanSettingsRequested() { win.openCalibScanSettingsDialog() }
    }

    // Messages de retour (lot B) : bas centre, au-dessus de tout, toutes les
    // pages. Canal unique : `App.notified(genre, texte, détails)`.
    NoticeHost { id: noticeHost }
    // R-ENREG : tout réglage enregistré le dit par ce même canal.
    Connections {
        target: Settings
        function onSaved(text) { App.notify("success", text) }
    }

    // Confirmation demandée par un contrôleur (recalibrer, importer une
    // calibration) : la réponse revient à `App.answerConfirmation`.
    ConfirmDialog {
        id: appConfirm
        objectName: "appConfirmDialog"
        property int token: 0
        onAccepted: App.answerConfirmation(token, true)
        onRejected: App.answerConfirmation(token, false)
    }

    Connections {
        target: App
        ignoreUnknownSignals: true
        function onNotified(kind, text, details) { noticeHost.push(kind, text, details) }
        function onConfirmationRequested(spec) {
            // Une seule question à la fois : la précédente vaut « Annuler ».
            if (appConfirm.opened)
                App.answerConfirmation(appConfirm.token, false)
            appConfirm.token = spec.token
            appConfirm.ask(spec, null)
        }
    }

    Connections {
        target: Detectors
        function onOpenManagerRequested() { win.openDetectorManager() }
    }

    Connections {
        target: Annotator
        function onOpenDialogRequested(allowCancel) {
            // Toujours refermable : rien ne dépend d'un annotateur.
            win.openAnnotatorDialog(true)
        }
    }

    // ── Palette système ────────────────────────────────────
    palette {
        window:          Theme.bg
        windowText:      Theme.text
        base:            Theme.panel2
        alternateBase:   Theme.surfaceHover
        text:            Theme.text
        button:          Theme.panel
        buttonText:      Theme.text
        highlight:       Theme.accent
        highlightedText: "#ffffff"
        link:            Theme.accentText
        placeholderText: Theme.textDim
        // Toutes les bulles d'aide, aux couleurs de l'application.
        toolTipBase:     Theme.elevated
        toolTipText:     Theme.text
    }

    font.family:    Theme.fontFamily
    font.pixelSize: Theme.fzBase

    // Échelle typographique : les jetons de taille du thème suivent la
    // largeur de cette fenêtre (1,0 jusqu'à 1600 px, voir Theme.uiScale).
    Binding {
        target: Theme
        property: "windowWidth"
        value: win.width
    }

    ListModel { id: appTabs }

    function rebuildTabs() {
        appTabs.clear()
        // Lot S : cinq onglets. On arrive sur Sessions (page 7, numéro gardé
        // pour ne pas décaler les autres) ; Machine s'ouvre par le menu Outils.
        const items = [
            [qsTr("Sessions"), 7],
            [qsTr("Synchronisation"), 2],
            [qsTr("Calibration"), 3],
            [qsTr("Mesure"), 4],
            [qsTr("Données"), 5]
        ]
        for (let i = 0; i < items.length; i++)
            appTabs.append({ name: items[i][0], page: items[i][1] })
        if (Settings.proMode)
            appTabs.append({ name: qsTr("Hub Pro"), page: 6 })
    }

    Component.onCompleted: rebuildTabs()

    Connections {
        target: Settings
        function onProModeChanged() {
            win.rebuildTabs()
            if (!Settings.proMode && App.currentPage === 6)
                App.currentPage = 5
        }
    }

    function toggleFullScreen() {
        win.visibility = win.visibility === Window.FullScreen ? Window.Maximized : Window.FullScreen
    }

    // Raccourcis des menus : portés par la fenêtre, pas par une entrée de
    // menu. Le menu principal n'existe qu'ouvert ; ses entrées affichent le
    // même texte (`shortcutHint`).
    Shortcut {
        objectName: "shortcutQuit"
        sequences: ["Ctrl+Q"]
        context: Qt.WindowShortcut
        onActivated: win.close()
    }
    Shortcut {
        objectName: "shortcutFullScreen"
        sequences: ["F11"]
        context: Qt.WindowShortcut
        onActivated: win.toggleFullScreen()
    }

    // ══════════════════════════════════════════════════════
    //  MENU PRINCIPAL (bouton « menu » de la barre du haut)
    // ══════════════════════════════════════════════════════
    Menu {
        id: mainMenu
        objectName: "mainMenu"
        padding: Theme.s2
        implicitWidth: 260
        cascade: true
        overlap: Theme.s1
        background: Rectangle { color: Theme.elevated; radius: Theme.radiusSm; border.color: Theme.border; border.width: 1 }

        // Une entrée par sous-menu.
        delegate: AMMenuItem {
            objectName: "mainMenuEntry"
            rightPadding: Theme.s3 + 14
        }

        // ── Fichier ──
        Menu {
            title: qsTr("Fichier")
            padding: Theme.s2
            implicitWidth: 360
            background: Rectangle { color: Theme.elevated; radius: Theme.radiusSm; border.color: Theme.border; border.width: 1 }
            delegate: AMMenuItem { }

            AMMenuItem {
                text: qsTr("Importer une calibration…")
                visible: App.currentPage === 3
                onTriggered: Calib.importCalibrationPackage()
            }
            AMMenuItem {
                text: qsTr("Exporter la calibration…")
                visible: App.currentPage === 3
                onTriggered: Calib.exportCalibrationPackage()
            }
            AMMenuSeparator {
                visible: App.currentPage === 3
            }
            AMMenuItem {
                text: qsTr("Quitter")
                shortcutHint: "Ctrl+Q"
                onTriggered: win.close()
            }
        }

        // ── Édition ──
        Menu {
            title: qsTr("Édition")
            padding: Theme.s2
            implicitWidth: 360
            background: Rectangle { color: Theme.elevated; radius: Theme.radiusSm; border.color: Theme.border; border.width: 1 }
            delegate: AMMenuItem { }
            // Annuler / Rétablir de la page Mesure (`Data.undoMeasure`,
            // `Data.redoMeasure`, lot Y1) : les entrées n'existent que si le
            // contrôleur les fournit.
            AMMenuItem {
                objectName: "undoMenuItem"
                readonly property bool known: typeof Data !== "undefined" && Data && typeof Data.undoMeasure === "function"
                text: known && String(Data.undoMeasureText || "").length > 0 ? String(Data.undoMeasureText) : qsTr("Annuler")
                shortcutHint: "Ctrl+Z"
                visible: known && App.currentPage === 4
                enabled: known && Data.canUndoMeasure === true
                onTriggered: Data.undoMeasure()
            }
            AMMenuItem {
                objectName: "redoMenuItem"
                readonly property bool known: typeof Data !== "undefined" && Data && typeof Data.redoMeasure === "function"
                text: known && String(Data.redoMeasureText || "").length > 0 ? String(Data.redoMeasureText) : qsTr("Rétablir")
                shortcutHint: "Ctrl+Y"
                visible: known && App.currentPage === 4
                enabled: known && Data.canRedoMeasure === true
                onTriggered: Data.redoMeasure()
            }
            AMMenuSeparator {
                visible: App.currentPage === 4 && typeof Data !== "undefined" && Data
                    && typeof Data.undoMeasure === "function"
            }
            AMMenuItem {
                text: qsTr("Réglages de la mire…")
                visible: App.currentPage === 3
                onTriggered: App.openCharucoSettings()
            }
            AMMenuItem {
                text: qsTr("Réglages de la calibration…")
                visible: App.currentPage === 3
                onTriggered: App.openCalibScanSettings()
            }
            AMMenuSeparator {
                visible: App.currentPage === 3
            }
            AMMenuItem {
                text: qsTr("Effacer les repères de découpe (début / fin)")
                visible: App.currentPage === 2
                onTriggered: {
                    Sync.setLeftIn(0); Sync.setLeftOut(0)
                    Sync.setRightIn(0); Sync.setRightOut(0)
                }
            }
            AMMenuSeparator {
                visible: App.currentPage === 2 || App.currentPage === 3
            }
            Action {
                text: qsTr("Préférences…")
                onTriggered: win.openPreferences()
            }
        }

        // ── Affichage ──
        Menu {
            title: qsTr("Affichage")
            padding: Theme.s2
            implicitWidth: 320
            background: Rectangle { color: Theme.elevated; radius: Theme.radiusSm; border.color: Theme.border; border.width: 1 }
            delegate: AMMenuItem { }
            AMMenuItem {
                text: qsTr("Plein écran")
                shortcutHint: "F11"
                onTriggered: win.toggleFullScreen()
            }
            AMMenuSeparator {
                visible: App.currentPage === 4
            }
            // Un contrôle checkable réécrit `checked` au clic, ce qui détruit
            // le binding : la coche se fige ensuite sur son dernier état. On
            // resynchronise donc explicitement depuis le contrôleur.
            AMMenuItem {
                id: epipolarItem
                text: qsTr("Lignes de contrôle (épipolaires)")
                visible: App.currentPage === 4
                checkable: true
                checked: Measure.epipolar
                onToggled: Measure.epipolar = checked
                Connections {
                    target: Measure
                    function onEpipolarChanged() { epipolarItem.checked = Measure.epipolar }
                }
            }
            AMMenuItem {
                id: trailsItem
                text: qsTr("Traces de déplacement des poissons")
                visible: App.currentPage === 4
                checkable: true
                checked: Fish.showTrails
                onToggled: Fish.showTrails = checked
                Connections {
                    target: Fish
                    function onShowTrailsChanged() { trailsItem.checked = Fish.showTrails }
                }
            }
        }

        // ── Outils ──
        Menu {
            title: qsTr("Outils")
            padding: Theme.s2
            implicitWidth: 400
            background: Rectangle { color: Theme.elevated; radius: Theme.radiusSm; border.color: Theme.border; border.width: 1 }
            delegate: AMMenuItem { }
            AMMenuItem {
                text: qsTr("Imprimer la mire…")
                visible: App.currentPage === 3
                onTriggered: win.openPrintCharucoDialog()
            }
            AMMenuItem {
                text: qsTr("Gérer les modèles de détection…")
                // Mesure : le modèle se choisit dans le tiroir (lot S), qui
                // porte aussi ce bouton. Ici, seulement pour le Hub Pro.
                visible: App.currentPage === 6
                onTriggered: Detectors.openManager()
            }
            // Lot S : la page Machine n'a plus d'onglet, elle s'ouvre ici.
            AMMenuItem {
                objectName: "machineMenuItem"
                text: qsTr("Machine (boîtier de synchronisation)…")
                onTriggered: App.currentPage = 1
            }
            AMMenuSeparator { }
            AMMenuItem {
                id: proModeItem
                text: qsTr("Mode Pro (outils d'administration)")
                checkable: true
                checked: Settings.proMode
                onToggled: {
                    Settings.proMode = checked
                    if (checked)
                        App.currentPage = 6
                }
                Connections {
                    target: Settings
                    function onProModeChanged() { proModeItem.checked = Settings.proMode }
                }
            }
        }

        // ── Aide ──
        Menu {
            title: qsTr("Aide")
            padding: Theme.s2
            implicitWidth: 300
            background: Rectangle { color: Theme.elevated; radius: Theme.radiusSm; border.color: Theme.border; border.width: 1 }
            delegate: AMMenuItem { }
            Action {
                text: qsTr("À propos d'AquaMeasure")
                onTriggered: win.openAboutDialog()
            }
        }
    }

    // ══════════════════════════════════════════════════════
    //  BARRE UNIQUE : logo, menu, onglets, session, état
    // ══════════════════════════════════════════════════════
    // Une seule barre de 48 px à la place de la barre de menus, de la barre
    // d'onglets et de la barre de session empilées (juge visuel n° 4 :
    // « trois barres, environ 150 px, avant les vidéos »).
    header: Rectangle {
        id: topBar
        objectName: "topBar"
        implicitHeight: Theme.topBarH
        color: Theme.panel

        // Synchronisation, Calibration et Mesure travaillent sur la session
        // active : son nom et ses pastilles suivent les onglets.
        readonly property bool sessionPage: App.currentPage >= 2 && App.currentPage <= 4
        // Une seule règle de place pour toute la barre, sur sa largeur réelle
        // (septième juge : à 1366 px, « Importer » touchait l'état). On replie
        // dans l'ordre : le nom de session, puis le mot d'état de la machine
        // (le point reste, le détail au survol), puis les pastilles neutres
        // dans le menu. La pastille en problème et « Importer » restent.
        readonly property real barSpacing: Theme.s2
        readonly property real leftUsed: Theme.s3 + Theme.s4
            + (topLogo.visible ? topLogo.width + barSpacing : 0)
            + menuButton.width + barSpacing + tabBarStrip.width + barSpacing
            + (sessionPage ? 1 + Theme.s1 * 2 + barSpacing : 0)
            + prefsButton.width + barSpacing
        // Lot S3 : le voyant de la machine ne prend de la place que s'il dit
        // quelque chose (connectée, ou en erreur). « Sync OK » est retiré :
        // il répétait la coche de l'onglet Synchronisation.
        readonly property real dotUsed: machineStatus.visible ? machineDot.width + Theme.s2 + barSpacing : 0
        readonly property real wordUsed: machineStatus.visible ? machineWordMetrics.advanceWidth + Theme.s2 : 0
        // Place laissée à la barre de session, avec ou sans le mot d'état.
        readonly property real roomWithWord: width - leftUsed - dotUsed - wordUsed
        readonly property real roomWithDot: width - leftUsed - dotUsed
        readonly property int barStage: {
            if (!sessionPage)
                return 0
            const s = sessionStrip
            if (s.needName + s.needChips + s.needImport <= roomWithWord)
                return 0
            if (s.needChips + s.needImport <= roomWithWord)
                return 1
            if (s.needChips + s.needImport <= roomWithDot)
                return 2
            // Septième juge à froid : le libellé long du bouton compte aussi.
            if (s.needFolded + s.needImport <= roomWithDot)
                return 3
            return 4
        }
        // L'état de la machine se dit en entier tant que la barre en a la place.
        readonly property bool fullStatus: barStage < 2

        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: Theme.border
        }

        // Onglets regroupés à gauche, espacement régulier (porte visuelle du
        // 28/10/2026 : « minuscules et dispersés »). L'onglet actif porte
        // deux signes : libellé en couleur pleine et trait épais de 3 px.
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Theme.s3
            anchors.rightMargin: Theme.s4
            spacing: Theme.s2

            Image {
                id: topLogo
                objectName: "topBarLogo"
                visible: status === Image.Ready
                source: typeof AppLogoUrl !== "undefined" ? AppLogoUrl : ""
                Layout.preferredHeight: 28
                Layout.preferredWidth: 28 * (sourceSize.width / Math.max(1, sourceSize.height))
                fillMode: Image.PreserveAspectFit
                smooth: true
                mipmap: true
            }

            Rectangle {
                id: menuButton
                objectName: "mainMenuButton"
                Layout.preferredWidth: Theme.topBarH - Theme.s3
                Layout.preferredHeight: Theme.topBarH - Theme.s3
                radius: Theme.radiusSm
                color: mainMenu.visible ? Theme.accentSoft
                    : (menuMa.containsMouse ? Theme.surfaceHover : "transparent")
                scale: menuMa.pressed ? 0.97 : 1
                Behavior on color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                Behavior on scale { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Menu")
                SessionBar.Glyph {
                    anchors.centerIn: parent
                    name: "menu"
                    weight: 2
                    tint: mainMenu.visible ? Theme.accentText : Theme.textMuted
                }
                MouseArea {
                    id: menuMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: mainMenu.popup(menuButton, 0, menuButton.height + Theme.s1)
                }
                ToolTip.visible: menuMa.containsMouse && !mainMenu.visible
                ToolTip.delay: 400
                ToolTip.text: qsTr("Menu : fichier, édition, affichage, outils, aide")
            }

            Item {
                id: tabBarStrip
                objectName: "mainTabStrip"
                implicitHeight: Theme.topBarH
                implicitWidth: tabRow.width

                Row {
                    id: tabRow
                    height: parent.height
                    spacing: 0

                    Repeater {
                        id: tabRepeater
                        model: appTabs
                        SectionTab {
                            objectName: "mainTab"
                            height: tabBarStrip.height
                            text: name
                            active: App.currentPage === page
                            onClicked: App.currentPage = page
                        }
                    }
                }

                Rectangle {
                    id: tabSlideIndicator
                    objectName: "mainTabIndicator"
                    height: Theme.tabUnderlineH
                    radius: 1
                    color: Theme.accent
                    y: tabBarStrip.height - height
                    visible: width > 0

                    function tabForPage(pageId) {
                        for (let i = 0; i < tabRepeater.count; ++i) {
                            const item = tabRepeater.itemAt(i)
                            if (item && appTabs.get(i).page === pageId)
                                return item
                        }
                        return null
                    }

                    property Item activeTab: tabForPage(App.currentPage)
                    width: activeTab ? activeTab.indicatorWidth : 0
                    x: activeTab ? activeTab.x + activeTab.indicatorX : 0

                    Behavior on x {
                        NumberAnimation {
                            duration: Theme.motionBase
                            easing: Theme.easeOut
                        }
                    }
                    Behavior on width {
                        NumberAnimation {
                            duration: Theme.motionBase
                            easing: Theme.easeOut
                        }
                    }
                }
            }

            // Session active : nom, crayon, pastilles Calibration / Prise n,
            // « Importer ». Une seule barre pour les trois pages.
            Rectangle {
                visible: topBar.sessionPage
                Layout.leftMargin: Theme.s1
                Layout.rightMargin: Theme.s1
                Layout.preferredWidth: 1
                Layout.preferredHeight: Theme.s6
                color: Theme.border2
            }
            SessionBar {
                id: sessionStrip
                embedded: true
                barDriven: true
                barStage: topBar.barStage
                visible: topBar.sessionPage
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredHeight: Theme.topBarH
            }
            Item {
                Layout.fillWidth: true
                visible: !topBar.sessionPage
            }

            // État de la machine de prise de vues, à droite. Lot S3 :
            // seulement quand elle est connectée ou en erreur (« Machine ·
            // déconnectée » ne disait rien à qui n'en a pas). Lot S4 :
            // l'erreur ne se dit que si une machine a été connectée depuis
            // le lancement (« Sélectionnez un port COM » n'en est pas une
            // pour qui n'a pas de machine ; la page Machine la dit).
            Row {
                id: machineStatus
                objectName: "topBarMachineStatus"
                Layout.leftMargin: Theme.s2
                spacing: Theme.s2
                property bool everConnected: false
                Component.onCompleted: everConnected = Device.connected
                Connections {
                    target: Device
                    function onConnectedChanged() {
                        if (Device.connected)
                            machineStatus.everConnected = true
                    }
                }
                readonly property bool failed: everConnected && !Device.connected
                    && String(Device.lastError || "").length > 0
                visible: Device.connected || failed
                readonly property string fullText: Device.connected
                    ? qsTr("Machine · %1").arg(Device.portName)
                    : qsTr("Machine · erreur")
                Rectangle {
                    id: machineDot
                    objectName: "topBarMachineDot"
                    width: 7; height: 7; radius: 3.5
                    anchors.verticalCenter: parent.verticalCenter
                    color: Device.connected ? Theme.ok : Theme.danger
                    // Point seul (barre juste) : l'état au survol.
                    HoverHandler { id: dotHover }
                    ToolTip.visible: dotHover.hovered && !topBar.fullStatus
                    ToolTip.delay: 300
                    ToolTip.text: parent.fullText
                }
                Text {
                    objectName: "topBarMachineWord"
                    anchors.verticalCenter: parent.verticalCenter
                    visible: topBar.fullStatus
                    text: parent.fullText
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzSm
                }
                TextMetrics {
                    id: machineWordMetrics
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzSm
                    // Un objet non visuel n'a pas de « parent » : l'id.
                    text: machineStatus.fullText
                }
            }

            // Lot S : Préférences (annotateur, liste des événements,
            // sauvegardes) n'était atteignable que par le menu Édition.
            Rectangle {
                id: prefsButton
                objectName: "preferencesButton"
                Layout.preferredWidth: Theme.topBarH - Theme.s3
                Layout.preferredHeight: Theme.topBarH - Theme.s3
                radius: Theme.radiusSm
                color: App.currentPage === 8 ? Theme.accentSoft
                    : (prefsMa.containsMouse ? Theme.surfaceHover : "transparent")
                scale: prefsMa.pressed ? 0.97 : 1
                Behavior on color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                Behavior on scale { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Préférences")
                SessionBar.Glyph {
                    anchors.centerIn: parent
                    name: "sliders"
                    weight: 2
                    tint: App.currentPage === 8 ? Theme.accentText : Theme.textMuted
                }
                MouseArea {
                    id: prefsMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: App.currentPage === 8 ? win.closePreferences() : win.openPreferences()
                }
                ToolTip.visible: prefsMa.containsMouse
                ToolTip.delay: 400
                ToolTip.text: qsTr("Préférences : annotateur, événements, sauvegardes")
            }
        }
    }

    // Des vidéos (ou leur dossier) déposées n'importe où sur la fenêtre
    // ouvrent la fenêtre Importer préremplie (`Sessions.requestImportFiles`).
    // Sous les pages : une zone de dépôt propre à une page garde la main.
    DropArea {
        id: windowDrop
        objectName: "windowDropArea"
        anchors.fill: parent
        readonly property bool ready: typeof Sessions !== "undefined" && Sessions
            && typeof Sessions.requestImportFiles === "function"
        onEntered: (drag) => { drag.accepted = windowDrop.ready && drag.hasUrls }
        onDropped: (drop) => {
            if (!windowDrop.ready || !drop.hasUrls)
                return
            Sessions.requestImportFiles(drop.urls)
            drop.accept()
        }
    }

    StackLayout {
        objectName: "pageStack"
        anchors.fill: parent
        // Aucun message ne couvre un bouton : tant qu'un message est en bas,
        // les pages s'arrêtent au-dessus (recette finale du 29/11/2026).
        anchors.bottomMargin: noticeHost.reservedHeight
        Behavior on anchors.bottomMargin { NumberAnimation { duration: Theme.motionBase; easing.type: Easing.OutCubic } }
        currentIndex: App.currentPage

        // 0 · Ancien Accueil, retiré au lot S : on arrive sur Sessions. La
        // place reste vide pour ne pas décaler les numéros de page.
        Item { }

        // 1 · Machine - padded + scroll, contenu centré
        Item {
            ScrollView {
                id: deviceScroll
                anchors.fill: parent
                anchors.margins: Theme.spaceLg
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                contentWidth: availableWidth
                DevicePage {
                    width: Theme.fitWidth(deviceScroll.availableWidth, Theme.contentMaxWidth)
                    x: Theme.centerX(deviceScroll.availableWidth, width)
                }
            }
        }

        // 2 · Synchronisation (la session est dans la barre du haut)
        Item {
            SidePanelSplitShell {
                anchors.fill: parent
                sizeKey: "sync"
                SyncPage {
                    anchors.fill: parent
                    anchors.margins: Theme.s4
                }
            }
        }

        // 3 · Calibration (la session est dans la barre du haut)
        Item {
            SidePanelSplitShell {
                anchors.fill: parent
                sizeKey: "calibration"
                CalibrationPage {
                    anchors.fill: parent
                    anchors.margins: Theme.spaceLg
                }
            }
        }

        // 4 · Mesure (chargé à la demande - évite crash TaxonSearchField au démarrage)
        // La page pose elle-même sa marge : aucune sur grand écran, où les
        // vues collent aux bords. Chargée à la première visite, puis gardée :
        // la recréer à chaque onglet coûtait 230 ms (profil du 07/12/2026).
        // Première visite : la ligne d'attente s'affiche d'abord, la page est
        // construite ensuite (0,4 à 1 s de construction, écran figé sans rien
        // dire, retour du 17/12/2026).
        Item {
            id: measureHost
            // Une image de la ligne d'attente a été présentée.
            property bool painted: false
            property int frames: 0
            readonly property bool waiting: App.currentPage === 4 && !measureLoader.used
            onWaitingChanged: {
                if (!waiting || painted)
                    return
                frames = 0
                paintTimeout.restart()
                win.requestUpdate()
            }
            Connections {
                target: win
                enabled: measureHost.waiting && !measureHost.painted
                // La première image peut dater d'avant le changement d'onglet.
                function onFrameSwapped() {
                    measureHost.frames += 1
                    if (measureHost.frames >= 2)
                        measureHost.painted = true
                }
            }
            // Fenêtre qui ne présente pas d'image (réduite) : on n'attend pas.
            Timer {
                id: paintTimeout
                interval: 400
                onTriggered: measureHost.painted = true
            }
            Loader {
                id: measureLoader
                objectName: "measurePageLoader"
                property bool used: false
                anchors.fill: parent
                active: (App.currentPage === 4 && measureHost.painted) || used
                onLoaded: used = true
                sourceComponent: measurePageRoot
            }
            Component {
                id: measurePageRoot
                SidePanelSplitShell {
                    collapsibleSettings: true
                    MeasurePage {
                        anchors.fill: parent
                    }
                }
            }
            // Un seul chargement, le même par tous les chemins : première
            // construction de la page, bascule vers une prise (copie de
            // l'établi), ouverture des vidéos. Il couvre toute la page.
            OpeningScreen {
                objectName: "measurePageOpening"
                anchors.fill: parent
                readonly property string switchText: typeof Sessions !== "undefined" && Sessions
                    && Sessions.contextLoading === true ? String(Sessions.contextLoadingText || "") : ""
                visible: measureHost.waiting
                    || (App.currentPage === 4 && (switchText.length > 0 || Measure.opening === true))
                text: switchText.length > 0 ? switchText
                    : (Measure.opening ? Measure.openingText : qsTr("Ouverture de Mesure"))
            }
        }

        // 5 · Données & IA (chargé à la demande)
        Item {
            Loader {
                anchors.fill: parent
                active: App.currentPage === 5
                sourceComponent: dataPageRoot
            }
            Component {
                id: dataPageRoot
                DataPage {
                    anchors.fill: parent
                    anchors.margins: Theme.s4
                }
            }
        }

        // 6 · Hub Pro (chargé à la demande)
        Item {
            Loader {
                anchors.fill: parent
                active: App.currentPage === 6
                sourceComponent: proHubRoot
            }
            Component {
                id: proHubRoot
                SidePanelSplitShell {
                    sizeKey: "prohub"
                    ProHubPage {
                        anchors.fill: parent
                        anchors.margins: Theme.s4
                    }
                }
            }
        }

        // 7 · Sessions (chargé à la demande)
        // Chargée à la première visite, puis gardée, comme Mesure : la
        // recréer à chaque onglet coûtait 380 ms (profil du 07/12/2026).
        Item {
            // Relance sur une autre page (Mesure, Données) : Sessions est
            // construite juste après l'ouverture, pendant le chargement, et
            // non au premier clic sur son onglet (1,2 s mesurée, 17/12/2026).
            Timer {
                interval: 600
                running: true
                onTriggered: sessionsLoader.preload = true
            }
            Loader {
                id: sessionsLoader
                objectName: "sessionsPageLoader"
                property bool used: false
                property bool preload: false
                anchors.fill: parent
                active: App.currentPage === 7 || used || preload
                // Gardée ensuite : `used` passe à vrai après le chargement, pas
                // pendant (le chargement a lieu dans le calcul de `active` :
                // boucle de liaison signalée à chaque lancement).
                function keep() { used = true }
                onLoaded: Qt.callLater(sessionsLoader.keep)
                sourceComponent: sessionsPageRoot
            }
            Component {
                id: sessionsPageRoot
                SessionsPage {
                    anchors.fill: parent
                    anchors.margins: Theme.s4
                }
            }
        }

        // 8 · Paramètres / Stockage (chargé à la demande)
        Item {
            Loader {
                anchors.fill: parent
                active: App.currentPage === 8
                sourceComponent: settingsPageRoot
            }
            Component {
                id: settingsPageRoot
                SettingsPage {
                    anchors.fill: parent
                    anchors.margins: Theme.spaceXl
                    onCloseRequested: win.closePreferences()
                }
            }
        }
    }

    // Pendant le survol : on voit où l'on dépose, et ce qui va se passer.
    Rectangle {
        objectName: "windowDropHint"
        anchors.fill: parent
        anchors.margins: Theme.s3
        visible: windowDrop.containsDrag
        radius: Theme.radius
        color: Qt.rgba(Theme.bg.r, Theme.bg.g, Theme.bg.b, 0.72)
        border.color: Theme.accent
        border.width: 2
        // Sur un fond plein : le message se lit quelle que soit la page dessous.
        Rectangle {
            anchors.centerIn: parent
            width: dropHintRow.implicitWidth + Theme.s6 * 2
            height: dropHintRow.implicitHeight + Theme.s5 * 2
            radius: Theme.radius
            color: Theme.elevated
            border.color: Theme.border2
            border.width: 1
            Row {
                id: dropHintRow
                anchors.centerIn: parent
                spacing: Theme.s3
                SessionBar.Glyph {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.s6
                    height: Theme.s6
                    name: "video"
                    tint: Theme.accentText
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: qsTr("Déposez les vidéos pour les importer")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzXl
                    font.weight: Font.DemiBold
                    color: Theme.text
                }
            }
        }
    }
}
