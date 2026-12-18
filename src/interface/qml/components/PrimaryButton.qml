import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Bouton plein bleu (action principale d'une section).
//
// Ce fichier avait disparu de qml/components/ : il ne survivait plus que dans
// le module généré qml/AquaMeasure/ (que main.py recopie sans jamais nettoyer),
// alors que ContextSidePanel, CalibResultsPanel et FrameAbundanceBar l'utilisent.
//
// `requires` : voir GhostButton - grise le bouton tout en le laissant expliquer
// pourquoi l'action est indisponible.
Rectangle {
    id: root
    property string text:    ""
    property bool   small:   false

    property bool   requires: true
    property string disabledReason: ""
    property string tooltipText: ""

    // `attention` : une modification attend d'etre enregistree. Le bouton
    // prend un liseré ambre qui respire doucement, pour qu'on sache d'un
    // coup d'oeil que ce qui est a l'ecran n'est pas encore memorise.
    property bool   attention: false

    // `large` : action principale d'une étape (plus haute, texte courant).
    // `quiet` : la même action quand elle n'est pas l'étape en cours - rendu
    // à contour, pour qu'un seul bouton bleu plein dise où cliquer.
    // `icon` : glyphe à droite du libellé (`SessionBar.Glyph`, ex. chevron).
    property bool   large:   false
    property bool   quiet:   false
    property string icon:    ""

    readonly property bool actionable: root.enabled && root.requires
    readonly property bool _alerting: root.attention && root.actionable
    readonly property bool _solid: root.actionable && !root.quiet
    readonly property int _iconSize: root.icon.length > 0 ? Math.round(lbl.font.pixelSize * 1.1) : 0
    readonly property int _iconGap: root.icon.length > 0 ? Theme.s2 : 0

    signal clicked()

    Layout.maximumWidth: root.large ? -1 : Theme.buttonMaxWidth

    // Plancher de largeur : le bouton ne doit jamais disparaitre, mais il n'a
    // plus a contenir tout son libelle - celui-ci s'elide (voir GhostButton).
    Layout.minimumWidth: Math.min(lbl.implicitWidth + Theme.s3, Theme.buttonMinWidth)

    implicitHeight: root.small ? Theme.controlSmallH : (root.large ? Theme.controlLargeH : Theme.controlH)
    implicitWidth:  lbl.implicitWidth + root._iconSize + root._iconGap
                    + (root.small ? Theme.s5 * 2 : Theme.s6 * 2)
    radius: Theme.radiusSm

    color: {
        if (!root.actionable) return Theme.surfaceDisabled
        if (root.quiet)       return ma.pressed ? Theme.surfaceActive
                                                : (ma.containsMouse ? Theme.surfaceHover : "transparent")
        if (ma.pressed)       return Theme.accentHover
        if (ma.containsMouse) return Theme.accentHover
        return Theme.accent
    }
    border.width: root._alerting ? 2 : (root._solid ? 0 : 1)
    border.color: root._alerting ? Theme.warn
                                 : (root.actionable ? Theme.border2 : Theme.borderDisabled)
    scale: ma.pressed && root.actionable ? 0.97 : 1
    Behavior on color { ColorAnimation { duration: Theme.motionFast } }
    Behavior on scale { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }

    SequentialAnimation on opacity {
        running: root._alerting
        loops: Animation.Infinite
        alwaysRunToEnd: true
        NumberAnimation { to: 0.72; duration: 700; easing.type: Theme.easeOut }
        NumberAnimation { to: 1.0;  duration: 700; easing.type: Theme.easeOut }
        onRunningChanged: if (!running) root.opacity = 1
    }

    // Libellé et glyphe centrés ensemble ; le libellé reste un enfant direct
    // du bouton (les tests lisent `truncated` sur lui).
    Text {
        id: lbl
        objectName: "primaryButtonLabel"
        anchors.verticalCenter: parent.verticalCenter
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.horizontalCenterOffset: -(root._iconSize + root._iconGap) / 2
        // Voir GhostButton : le libelle reste dans son fond, quitte a s'elider.
        width: Math.min(implicitWidth,
                        Math.max(0, root.width - Theme.s2 - root._iconSize - root._iconGap))
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        text: root.text
        font.family: Theme.fontFamily
        font.pixelSize: root.small ? Theme.fzSm : (root.large ? Theme.fzRead : Theme.fzBase)
        font.weight: Font.DemiBold
        color: !root.actionable ? Theme.textDisabled : (root.quiet ? Theme.text : "#ffffff")
    }
    SessionBar.Glyph {
        visible: root.icon.length > 0
        anchors.left: lbl.right
        anchors.leftMargin: root._iconGap
        anchors.verticalCenter: parent.verticalCenter
        width: root._iconSize
        height: root._iconSize
        name: root.icon.length > 0 ? root.icon : "chevronRight"
        weight: 2.2
        tint: !root.actionable ? Theme.textDisabled : (root.quiet ? Theme.textMuted : "#ffffff")
    }

    property bool _tipPinned: false
    Timer {
        id: tipTimer
        interval: 3200
        onTriggered: root._tipPinned = false
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: root.actionable ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: {
            if (root.actionable) {
                root.clicked()
            } else if (root.disabledReason.length > 0) {
                root._tipPinned = true
                tipTimer.restart()
            }
        }
    }

    AppToolTip {
        delay: root._tipPinned ? 0 : 400
        visible: (ma.containsMouse || root._tipPinned) && text.length > 0
        text: root.actionable || root.disabledReason.length === 0
            ? Theme.tipFor(root.text, root.tooltipText) : root.disabledReason
    }
}
