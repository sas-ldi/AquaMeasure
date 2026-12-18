import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Panneau latéral gauche + contenu principal - largeur ajustable (SplitView).
// R-TAILLE (lot T) : la largeur tirée à la main est retenue d'un lancement à
// l'autre sous `sizeKey` (`Settings.panelWidth`), à l'échelle de référence.
//
// Retour terrain « fenêtres vidéo trop petites » : le panneau se replie en un
// rail de 44 px (un clic sur le rail le rouvre) pour rendre la place aux
// vidéos. La page hébergée qui déclare `property Item sideShell` reçoit
// l'enveloppe : elle peut replier le panneau depuis son en-tête, lui fournir
// un encart de tête (`property Component sideHeader`) et signaler qu'il
// contient quelque chose à voir (`property bool sideAttention`).
Item {
    id: root

    default property alias content: mainHost.children

    // Nom de la page dans les largeurs retenues ; vide = rien n'est retenu.
    property string sizeKey: ""
    readonly property int sideReferenceWidth: Theme.sidebarWidth
    property int sidePreferredWidth: Theme.sz(root._keptWidth())
    property int sideMinimumWidth: 220
    property int sideMaximumWidth: 420
    property int contentMargin: Theme.s4
    property bool collapsibleSettings: false

    // Page hébergée qui accepte l'enveloppe (voir plus haut).
    property Item contentPage: null
    readonly property bool sideCollapsible: !root.collapsibleSettings && root.contentPage !== null
    // Mémorisé tant que l'application tourne : Synchronisation et Calibration
    // ne sont jamais détruites, leur enveloppe garde donc son état.
    property bool sideCollapsed: false
    readonly property bool sideAnimating: sideAnim.running
    // Mesure : la page dessine le bouton des réglages dans son propre rail ;
    // l'enveloppe n'en garde alors aucun (pas de double rail à gauche).
    property bool railInContent: false
    property real drawerX: Theme.railWidth
    readonly property bool settingsOpen: settingsDrawer.opened
    // Largeur du tiroir des réglages, à l'échelle de l'écran ; la page Mesure
    // lui fait place (la vidéo se décale, jamais recouverte, 30/11/2026).
    // Son bord droit se tire (lot W) : largeur retenue à l'échelle de
    // référence (0 = largeur par défaut), bornée par la largeur utile des
    // réglages et par celle que la barre de lecture garde à côté.
    readonly property string drawerSizeKey: "measureSettings"
    readonly property int drawerReferenceWidth: 292
    readonly property int drawerMinimumWidth: Theme.sz(root.sideReferenceWidth)
    readonly property int drawerMaximumWidth: Math.max(root.drawerMinimumWidth,
        Math.min(Theme.sz(root.sideMaximumWidth), Math.round(root.width - root.drawerX) - Theme.measureTransportMinW))
    property int drawerKept: root.collapsibleSettings && typeof Settings !== "undefined" && Settings
        ? Settings.panelWidth(root.drawerSizeKey, 0) : 0
    readonly property int drawerWidth: Math.round(Math.max(root.drawerMinimumWidth, Math.min(root.drawerMaximumWidth,
        root.drawerKept > 0 ? root.drawerKept * Theme.uiScale : Theme.sz(root.drawerReferenceWidth))))
    // Le panneau se tire tant qu'il est ouvert ; replié en rail, sa largeur
    // est imposée et la poignée redevient un simple filet.
    readonly property bool sideResizable: !root.collapsibleSettings && !root.sideCollapsed && !sideAnim.running
    // Largeur utile que la page hébergée demande à garder (`shellMinimumWidth`).
    readonly property int contentMinimumWidth: root.contentPage && root.contentPage.shellMinimumWidth !== undefined
        ? Number(root.contentPage.shellMinimumWidth) : 0
    readonly property int sideMaximumAllowed: {
        const wide = Math.max(root.sideMaximumWidth, root._openWidth)
        if (root.contentMinimumWidth <= 0)
            return wide
        return Math.max(root.sideMinimumWidth,
            Math.min(wide, Math.round(root.width) - root.contentMinimumWidth - Theme.splitHandleLine))
    }

    readonly property var sideHeader: root.contentPage && root.contentPage.sideHeader !== undefined
        ? root.contentPage.sideHeader : null
    readonly property bool sideAttention: root.contentPage !== null
        && root.contentPage.sideAttention === true

    property real _openWidth: root.sidePreferredWidth
    property bool _ready: false
    // -1 : l'utilisateur n'a rien choisi, la page peut proposer un état à
    // son arrivée ; sinon son choix tient tant que l'application tourne.
    property int sideChoice: -1

    function toggleSide() {
        if (!root.sideCollapsible)
            return
        root.sideChoice = root.sideCollapsed ? 0 : 1
        root.sideCollapsed = !root.sideCollapsed
    }
    function openSide() {
        root.sideChoice = 0
        root.sideCollapsed = false
    }
    // État proposé par la page à son arrivée (jamais pendant qu'on y
    // travaille), ignoré dès que l'utilisateur a choisi.
    function suggestCollapsed(collapsed) {
        if (root.sideCollapsible && root.sideChoice < 0)
            root.sideCollapsed = collapsed
    }
    function toggleSettings() {
        if (settingsDrawer.opened)
            settingsDrawer.close()
        else
            settingsDrawer.open()
    }

    function _keptWidth() {
        if (root.sizeKey.length === 0 || typeof Settings === "undefined" || !Settings)
            return root.sideReferenceWidth
        return Math.max(root.sideMinimumWidth, Math.min(root.sideMaximumWidth,
            Settings.panelWidth(root.sizeKey, root.sideReferenceWidth)))
    }
    function _keepWidth() {
        if (root.sizeKey.length > 0 && typeof Settings !== "undefined" && Settings
                && !root.collapsibleSettings && !root.sideCollapsed) {
            // La largeur par défaut ne se retient pas : elle suit l'écran.
            const kept = Math.round(root._openWidth / Theme.uiScale)
            if (kept === root.sideReferenceWidth)
                Settings.clearPanelWidth(root.sizeKey)
            else
                Settings.setPanelWidth(root.sizeKey, kept)
        }
    }

    // Double-clic sur la poignée : largeur par défaut, et plus rien de retenu.
    function resetSideWidth() {
        if (!root.sideResizable)
            return
        if (root.sizeKey.length > 0 && typeof Settings !== "undefined" && Settings)
            Settings.clearPanelWidth(root.sizeKey)
        root._openWidth = Theme.sz(root.sideReferenceWidth)
        root._applySideWidth(false)
    }
    function _keepDrawerWidth() {
        if (typeof Settings === "undefined" || !Settings)
            return
        if (root.drawerKept > 0)
            Settings.setPanelWidth(root.drawerSizeKey, root.drawerKept)
        else
            Settings.clearPanelWidth(root.drawerSizeKey)
    }

    function _fixedSideWidth() {
        return root.railInContent ? 0 : Theme.railWidth
    }

    function _targetSideWidth() {
        if (root.collapsibleSettings)
            return root._fixedSideWidth()
        return root.sideCollapsed ? Theme.railWidth : root._openWidth
    }

    function _applySideWidth(animated) {
        const target = root._targetSideWidth()
        sideAnim.stop()
        if (!animated || !root.visible || !root._ready) {
            sideHost.animWidth = target
            return
        }
        sideAnim.from = sideHost.width
        sideAnim.to = target
        sideAnim.restart()
    }

    onSideCollapsedChanged: root._applySideWidth(true)
    // La largeur du panneau suit l'échelle de l'interface (Theme.uiScale) :
    // quand la fenêtre change d'échelle, le panneau reprend sa largeur
    // préférée, sans quoi son contenu, plus large, débordait à gauche.
    onSidePreferredWidthChanged: {
        root._openWidth = root.sidePreferredWidth
        if (root._ready)
            root._applySideWidth(false)
    }
    onRailInContentChanged: root._applySideWidth(false)

    onVisibleChanged: if (!visible) settingsDrawer.close()
    Component.onDestruction: settingsDrawer.close()
    Component.onCompleted: {
        for (let i = 0; i < mainHost.children.length; ++i) {
            const child = mainHost.children[i]
            if (typeof child.sideShell !== "undefined") {
                root.contentPage = child
                child.sideShell = root
                break
            }
        }
        root._applySideWidth(false)
        root._ready = true
    }
    Connections {
        target: App
        function onCurrentPageChanged() {
            if (root.collapsibleSettings && App.currentPage !== 4)
                settingsDrawer.close()
        }
    }

    NumberAnimation {
        id: sideAnim
        target: sideHost
        property: "animWidth"
        duration: Theme.motionPanel
        easing.type: Theme.easeOut
    }

    SplitView {
        anchors.fill: parent
        orientation: Qt.Horizontal
        // Poignée lâchée : la largeur choisie est retenue.
        onResizingChanged: if (!resizing) root._keepWidth()
        handle: AppSplitHandle {
            objectName: "sidePanelHandle"
            // Enveloppe des réglages (Mesure) : jamais de filet ici, dès la
            // création. Il dépendait de `railInContent`, posé par la page
            // après coup : le SplitView gardait l'ancienne épaisseur jusqu'à
            // sa mise en page suivante, et toute la page glissait alors (au
            // premier « Enregistrer »). Sans page qui dessine son rail, le
            // filet est celui du bouton des réglages, dessous.
            thickness: root.collapsibleSettings ? 0 : Theme.splitHandleLine
            active: root.sideResizable
            onResetRequested: root.resetSideWidth()
        }

        Item {
            id: sideHost
            objectName: "sidePanelHost"
            // Largeur pilotée : seule l'animation et la poignée l'écrivent.
            property real animWidth: -1
            onAnimWidthChanged: if (animWidth >= 0) SplitView.preferredWidth = animWidth
            // 0 = replié, 1 = ouvert : sert au glissé + fondu du contenu.
            readonly property real progress: root.collapsibleSettings ? 1
                : Math.max(0, Math.min(1, (width - Theme.railWidth)
                    / Math.max(1, root._openWidth - Theme.railWidth)))

            SplitView.minimumWidth: root.collapsibleSettings ? root._fixedSideWidth()
                : (root.sideCollapsed || sideAnim.running ? Theme.railWidth : root.sideMinimumWidth)
            SplitView.maximumWidth: root.collapsibleSettings ? root._fixedSideWidth()
                : (root.sideCollapsed && !sideAnim.running ? Theme.railWidth
                    : root.sideMaximumAllowed)
            clip: true

            // La poignée reste utilisable : la largeur choisie à la main est
            // celle que l'on retrouve au dépli.
            onWidthChanged: {
                // Seul un glissé de la poignée écarte la largeur de celle
                // qu'on a demandée : c'est elle qu'on retient.
                if (root._ready && !root.collapsibleSettings && !root.sideCollapsed
                        && !sideAnim.running && width >= root.sideMinimumWidth
                        && Math.abs(width - animWidth) > 0.5)
                    root._openWidth = width
            }

            Rectangle {
                id: sidePanelBody
                objectName: "sidePanelBody"
                visible: !root.collapsibleSettings && opacity > 0.01
                // Largeur d'ouverture conservée pendant le repli : le contenu
                // glisse sous le bord au lieu de se recomposer à chaque image.
                width: Math.max(sideHost.width, root._openWidth)
                height: parent.height
                x: Math.min(0, sideHost.width - width)
                opacity: sideHost.progress
                color: Theme.panel

                ColumnLayout {
                    anchors.fill: parent
                    spacing: 0

                    Loader {
                        id: sideHeaderLoader
                        objectName: "sidePanelHeaderLoader"
                        Layout.fillWidth: true
                        // Pas de `visible` lié à l'encart : un Loader masqué
                        // masquerait l'encart, qui ne pourrait plus réapparaître.
                        Layout.preferredHeight: item ? item.implicitHeight : 0
                        active: root.sideHeader !== null
                        sourceComponent: root.sideHeader
                    }

                    Loader {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        active: !root.collapsibleSettings
                        sourceComponent: ContextSidePanel { }
                    }
                }
            }

            // Rail du panneau replié : tout le rail rouvre le panneau.
            Rectangle {
                id: sideRail
                objectName: "sidePanelRail"
                width: Theme.railWidth
                height: parent.height
                color: Theme.panel
                opacity: 1 - sideHost.progress
                visible: root.sideCollapsible && opacity > 0.01
                Rectangle {
                    anchors.right: parent.right
                    width: 1
                    height: parent.height
                    color: Theme.border
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.openSide()
                }
                ToolButton {
                    objectName: "sidePanelOpenButton"
                    x: (Theme.railWidth - width) / 2
                    y: Theme.s2
                    width: 36
                    height: 40
                    Accessible.name: qsTr("Ouvrir le panneau")
                    ToolTip.visible: hovered
                    ToolTip.text: root.sideAttention
                        ? qsTr("Ouvrir le panneau : une action vous y attend")
                        : qsTr("Ouvrir le panneau")
                    background: Rectangle {
                        color: parent.hovered ? Theme.surfaceHover : Theme.elevated
                        radius: Theme.radiusSm
                        border.color: Theme.border2
                    }
                    contentItem: WorkspaceIcon { name: "settings" }
                    onClicked: root.openSide()
                    Rectangle {
                        objectName: "sidePanelAttentionDot"
                        visible: root.sideAttention
                        width: 10; height: 10; radius: 5
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: -2
                        color: Theme.accent
                        border.color: Theme.panel
                        border.width: 2
                    }
                }
            }

            Rectangle {
                objectName: "measurementSettingsRailLine"
                visible: root.collapsibleSettings && !root.railInContent
                anchors.right: parent.right
                width: Theme.splitHandleLine
                height: parent.height
                color: Theme.border
            }
            ToolButton {
                objectName: "measurementSettingsToggle"
                visible: root.collapsibleSettings && !root.railInContent
                x: 4; y: 8; width: 36; height: 40
                Accessible.name: qsTr("Réglages de la mesure")
                ToolTip.visible: hovered
                ToolTip.text: settingsDrawer.opened ? qsTr("Fermer les réglages") : qsTr("Réglages")
                background: Rectangle {
                    color: settingsDrawer.opened ? Theme.accentSoft : Theme.elevated
                    radius: Theme.radiusSm
                    border.color: settingsDrawer.opened ? Theme.accent : Theme.border2
                }
                contentItem: WorkspaceIcon { name: "settings" }
                onClicked: root.toggleSettings()
            }
        }

        Item {
            id: mainHost
            SplitView.fillWidth: true
            clip: true
        }
    }
    Popup {
        id: settingsDrawer
        objectName: root.collapsibleSettings ? "measurementSettingsDrawer" : ""
        x: root.drawerX; y: 0
        // La zone de prise de la poignée dépasse le bord droit : elle reste
        // dans la fenêtre du tiroir, un appui dessus ne le ferme pas.
        readonly property int handleOverhang: Math.floor(Theme.splitHandleGrab / 2)
        width: root.drawerWidth + handleOverhang
        height: root.height
        padding: 0
        rightPadding: handleOverhang
        rightInset: handleOverhang
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        parent: root
        background: Rectangle { objectName: "measurementSettingsBackground"; color: Theme.bg; border.color: Theme.border2 }
        contentItem: Item {
            RowLayout {
                id: drawerHeader
                anchors.top: parent.top
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.margins: 12
                AppLabel { Layout.fillWidth: true; text: qsTr("Réglages"); font.weight: Font.DemiBold }
                GhostButton { text: qsTr("Fermer"); small: true; onClicked: settingsDrawer.close() }
            }
            Loader {
                anchors.top: drawerHeader.bottom
                anchors.bottom: parent.bottom
                width: parent.width
                active: root.collapsibleSettings
                sourceComponent: ContextSidePanel { objectName: "measurementSettingsBody" }
            }
            AppSplitHandle {
                objectName: "measurementSettingsHandle"
                free: true
                anchors.right: parent.right
                height: parent.height
                property int startWidth: 0
                onPressedChanged: if (pressed) startWidth = root.drawerWidth
                onMoved: function(delta) {
                    root.drawerKept = Math.round(Math.max(root.drawerMinimumWidth,
                        Math.min(root.drawerMaximumWidth, startWidth + delta)) / Theme.uiScale)
                }
                onReleased: root._keepDrawerWidth()
                onResetRequested: {
                    root.drawerKept = 0
                    root._keepDrawerWidth()
                }
            }
        }
    }
}
