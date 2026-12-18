import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Fenêtre de confirmation réutilisable : un titre qui pose la question, un
// texte qui dit ce qui sera supprimé, déplacé ou remplacé, puis ce qui reste.
// « Annuler » a le focus ; Échap et un clic hors de la fenêtre annulent.
// L'action est rouge plein quand elle détruit quelque chose, bleue sinon.
//
//   confirm.ask({ title: …, text: …, keep: …, facts: [ … ], action: …,
//                 destructive: true }, function() { … })
Popup {
    id: root
    objectName: "confirmDialog"

    property string title: ""
    property string text: ""
    // Ce qui reste (second paragraphe, facultatif).
    property string keepText: ""
    // Faits courts montrés dans un encart (aperçu d'une calibration…).
    property var facts: []
    property string actionText: qsTr("Confirmer")
    // Seconde action facultative (`secondary`, rappel `onSecondary`) : un
    // bouton à contour entre « Annuler » et l'action principale.
    property string secondaryText: ""
    property var onSecondary: null
    // Troisième action (choix à trois issues) : les choix s'empilent, un par
    // ligne, l'action principale en tête ; « Annuler » reste dessous.
    property string tertiaryText: ""
    property var onTertiary: null
    readonly property bool stacked: root.tertiaryText.length > 0
    property bool destructive: false
    // Rappel appelé seulement si l'action est confirmée.
    property var onAccept: null
    property bool _accepted: false

    signal accepted()
    signal rejected()

    // Rouge plein du bouton destructeur : `Theme.danger` est un rouge clair
    // (texte sur fond sombre) ; un texte blanc demande un rouge plus franc.
    readonly property color dangerFill: "#dc2626"
    readonly property color dangerFillHover: "#ef4444"

    function ask(spec, callback) {
        const s = spec || {}
        root.title = s.title || ""
        root.text = s.text || ""
        root.keepText = s.keep || ""
        root.facts = s.facts || []
        root.actionText = s.action || qsTr("Confirmer")
        root.secondaryText = s.secondary || ""
        root.onSecondary = typeof s.onSecondary === "function" ? s.onSecondary : null
        root.tertiaryText = s.tertiary || ""
        root.onTertiary = typeof s.onTertiary === "function" ? s.onTertiary : null
        root.destructive = s.destructive === true
        root.onAccept = callback || null
        root._accepted = false
        if (root.opened)
            root.focusInitial(cancelButton)
        else
            root.open()
    }

    function accept() {
        root._accepted = true
        const cb = root.onAccept
        root.onAccept = null
        root.close()
        root.accepted()
        if (typeof cb === "function")
            cb()
    }

    function reject() {
        root.close()
    }

    function chooseTertiary() {
        root._accepted = true
        const cb = root.onTertiary
        root.onTertiary = null
        root.onSecondary = null
        root.onAccept = null
        root.close()
        if (typeof cb === "function")
            cb()
    }

    function chooseSecondary() {
        root._accepted = true
        const cb = root.onSecondary
        root.onSecondary = null
        root.onAccept = null
        root.close()
        if (typeof cb === "function")
            cb()
    }

    parent: Overlay.overlay
    modal: true
    focus: true
    padding: 0
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    // Centrée au-dessus de la bande du message de retour (NoticeHost).
    readonly property int noticeLane: 48 + Theme.s6 + Theme.s2
    // Trois boutons (seconde action) : la fenêtre s'élargit pour les garder
    // sur une ligne, libellés entiers.
    readonly property int preferredWidth: root.stacked ? Theme.sz(680)
        : (root.secondaryText.length > 0 ? Theme.sz(800) : 640)
    width: parent ? Math.min(root.preferredWidth, parent.width - Theme.s6 * 4) : root.preferredWidth
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? Math.max(Theme.s6, Math.round((parent.height - noticeLane - height) / 2)) : 0
    transformOrigin: Item.Center

    // Anneau de focus discret (septième juge à froid, 01j2) : à l'ouverture,
    // « Annuler » a le focus avec un liseré fin ; l'anneau plein revient dès
    // que le clavier déplace le focus (Tab, flèches).
    property bool keyboardFocus: false
    property bool _initialFocus: false
    function focusInitial(item) {
        root.keyboardFocus = false
        root._initialFocus = true
        item.forceActiveFocus()
        root._initialFocus = false
    }
    onOpened: root.focusInitial(root.stacked ? stackCancel : cancelButton)
    onClosed: {
        if (!root._accepted) {
            root.onAccept = null
            root.rejected()
        }
    }

    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.motionBase; easing.type: Easing.OutCubic }
            NumberAnimation { property: "scale"; from: 0.97; to: 1; duration: Theme.motionBase; easing.type: Easing.OutCubic }
        }
    }
    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.motionFast; easing.type: Easing.OutCubic }
    }

    Overlay.modal: Rectangle {
        color: Qt.rgba(0, 0, 0, 0.6)
        Behavior on opacity { NumberAnimation { duration: Theme.motionBase } }
    }

    background: Rectangle {
        color: Theme.elevated
        radius: Theme.radiusLg
        border.color: Theme.border2
        border.width: 1
    }

    // Bouton de la fenêtre : atteignable au clavier (Tab, Entrée, Espace),
    // anneau de focus visible.
    component DialogButton: Rectangle {
        id: btn
        property string text: ""
        property bool solid: false
        property color fill: Theme.accent
        property color fillHover: Theme.accentHover
        signal clicked()
        activeFocusOnTab: true
        implicitHeight: 48
        implicitWidth: Math.max(120, btnLabel.implicitWidth + Theme.s6 * 2)
        radius: Theme.radiusSm
        color: btn.solid ? (btnMa.containsMouse ? btn.fillHover : btn.fill)
                         : (btnMa.pressed ? Theme.surfaceActive
                                          : (btnMa.containsMouse ? Theme.surfaceHover : "transparent"))
        readonly property bool ring: btn.activeFocus && root.keyboardFocus
        border.width: btn.ring ? 2 : (btn.solid && !btn.activeFocus ? 0 : 1)
        border.color: btn.ring ? Theme.accentText : (btn.activeFocus ? Theme.accent : Theme.border2)
        onActiveFocusChanged: if (btn.activeFocus && !root._initialFocus) root.keyboardFocus = true
        scale: btnMa.pressed ? 0.97 : 1
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        Accessible.role: Accessible.Button
        Accessible.name: btn.text
        Keys.onReturnPressed: btn.clicked()
        Keys.onEnterPressed: btn.clicked()
        Keys.onSpacePressed: btn.clicked()
        Text {
            id: btnLabel
            anchors.centerIn: parent
            text: btn.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzLg
            font.weight: btn.solid ? Font.DemiBold : Font.Medium
            color: btn.solid ? "#ffffff" : Theme.text
        }
        MouseArea {
            id: btnMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: btn.clicked()
        }
    }

    contentItem: ColumnLayout {
        spacing: 0

        Text {
            objectName: "confirmTitle"
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.spaceXl
            Layout.topMargin: Theme.spaceXl
            text: root.title
            wrapMode: Text.WordWrap
            font.family: Theme.fontFamily
            font.pixelSize: 24
            font.weight: Font.DemiBold
            color: Theme.text
        }

        Text {
            objectName: "confirmText"
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.spaceXl
            Layout.topMargin: Theme.s4
            visible: text.length > 0
            text: root.text
            wrapMode: Text.WordWrap
            lineHeight: 1.45
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzLg
            color: Theme.text
        }

        Rectangle {
            objectName: "confirmFacts"
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.spaceXl
            Layout.topMargin: Theme.s4
            visible: root.facts.length > 0
            implicitHeight: factsCol.implicitHeight + Theme.s3 * 2
            radius: Theme.radiusSm
            color: Theme.panel2
            border.color: Theme.border2
            Column {
                id: factsCol
                x: Theme.s4
                y: Theme.s3
                width: parent.width - Theme.s4 * 2
                spacing: Theme.s1
                Repeater {
                    model: root.facts
                    delegate: Text {
                        required property var modelData
                        width: factsCol.width
                        text: String(modelData)
                        wrapMode: Text.WordWrap
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.sz(15)
                        font.features: { "tnum": 1 }
                        color: Theme.text
                    }
                }
            }
        }

        Text {
            objectName: "confirmKeep"
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.spaceXl
            Layout.topMargin: Theme.s3
            visible: text.length > 0
            text: root.keepText
            wrapMode: Text.WordWrap
            lineHeight: 1.45
            font.family: Theme.fontFamily
            font.pixelSize: Theme.sz(15)
            color: Theme.textMuted
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: Theme.s6
            Layout.preferredHeight: 1
            color: Theme.border2
        }

        // Trois issues : une par ligne, libellés entiers à toutes les largeurs.
        ColumnLayout {
            objectName: "confirmChoices"
            visible: root.stacked
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.spaceXl
            Layout.topMargin: Theme.s5
            Layout.bottomMargin: Theme.s5
            spacing: Theme.s2
            DialogButton {
                objectName: "confirmStackAction"
                Layout.fillWidth: true
                solid: true
                text: root.actionText
                onClicked: root.accept()
            }
            DialogButton {
                objectName: "confirmStackSecondary"
                Layout.fillWidth: true
                text: root.secondaryText
                onClicked: root.chooseSecondary()
            }
            DialogButton {
                objectName: "confirmStackTertiary"
                Layout.fillWidth: true
                text: root.tertiaryText
                onClicked: root.chooseTertiary()
            }
            DialogButton {
                id: stackCancel
                objectName: "confirmStackCancel"
                Layout.alignment: Qt.AlignRight
                text: qsTr("Annuler")
                onClicked: root.reject()
            }
        }

        RowLayout {
            visible: !root.stacked
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.spaceXl
            Layout.topMargin: Theme.s5
            Layout.bottomMargin: Theme.s5
            spacing: Theme.s3

            Item { Layout.fillWidth: true }

            DialogButton {
                id: cancelButton
                objectName: "confirmCancelButton"
                text: qsTr("Annuler")
                onClicked: root.reject()
                KeyNavigation.tab: secondaryButton.visible ? secondaryButton : actionButton
                KeyNavigation.right: secondaryButton.visible ? secondaryButton : actionButton
            }
            DialogButton {
                id: secondaryButton
                objectName: "confirmSecondaryButton"
                visible: root.secondaryText.length > 0
                text: root.secondaryText
                onClicked: root.chooseSecondary()
                KeyNavigation.tab: actionButton
                KeyNavigation.left: cancelButton
                KeyNavigation.right: actionButton
            }
            DialogButton {
                id: actionButton
                objectName: "confirmActionButton"
                solid: true
                text: root.actionText
                fill: root.destructive ? root.dangerFill : Theme.accent
                fillHover: root.destructive ? root.dangerFillHover : Theme.accentHover
                onClicked: root.accept()
                KeyNavigation.tab: cancelButton
                KeyNavigation.left: secondaryButton.visible ? secondaryButton : cancelButton
            }
        }
    }
}
