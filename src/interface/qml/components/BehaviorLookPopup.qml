import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import AquaMeasure

// Apparence d'un type d'événement : sa couleur et son pictogramme.
// Ouvert d'un clic sur la pastille du type (Préférences). Chaque choix
// s'applique aussitôt ; la pastille se relit partout depuis le catalogue.
Popup {
    id: look
    objectName: "behaviorLookPopup"
    property string typeId: ""
    // Le type, relu dans le catalogue à chaque changement.
    readonly property var kind: {
        const rows = Data.behaviorTypes
        for (let i = 0; i < rows.length; i++)
            if (rows[i].id === look.typeId)
                return rows[i]
        return null
    }
    readonly property color tint: look.kind ? look.kind.color : Theme.markPin
    readonly property string icon: look.kind ? look.kind.icon : ""
    readonly property bool customImage: look.icon.indexOf("file:") === 0
    readonly property bool customColor: {
        const palette = Data.behaviorPalette
        for (let i = 0; i < palette.length; i++)
            if (Qt.colorEqual(palette[i], look.tint))
                return false
        return true
    }
    readonly property int tile: Theme.sz(36)
    readonly property int columns: 6

    function openFor(typeId, anchorItem) {
        look.typeId = typeId
        const p = anchorItem.mapToItem(look.parent, 0, anchorItem.height + Theme.s1)
        look.x = Math.max(Theme.s2, Math.min(p.x, look.parent.width - look.width - Theme.s2))
        look.y = Math.max(Theme.s2, Math.min(p.y, look.parent.height - look.height - Theme.s2))
        look.open()
    }

    padding: Theme.s3
    modal: false
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    onKindChanged: if (look.kind === null) look.close()

    background: Rectangle {
        radius: Theme.radiusMd
        color: Theme.elevated
        border.color: Theme.border2
        border.width: 1
    }

    // Case ronde : anneau quand elle est choisie, fond au survol.
    component Tile: Rectangle {
        id: tileRoot
        property bool chosen: false
        property string tip: ""
        signal clicked()
        width: look.tile
        height: look.tile
        radius: width / 2
        color: tileMouse.containsMouse ? Theme.surfaceHover : "transparent"
        border.width: tileRoot.chosen ? 2 : 0
        border.color: Theme.text
        Accessible.role: Accessible.Button
        Accessible.name: tileRoot.tip
        MouseArea {
            id: tileMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: tileRoot.clicked()
        }
        ToolTip.visible: tileMouse.containsMouse && tileRoot.tip.length > 0
        ToolTip.delay: 500
        ToolTip.text: tileRoot.tip
    }

    contentItem: Column {
        spacing: Theme.s3

        Grid {
            objectName: "behaviorColorGrid"
            columns: look.columns
            spacing: Theme.s1
            Repeater {
                model: Data.behaviorPalette
                delegate: Tile {
                    required property string modelData
                    objectName: "behaviorColorTile"
                    chosen: Qt.colorEqual(modelData, look.tint)
                    onClicked: Data.setBehaviorColor(look.typeId, modelData)
                    Rectangle {
                        anchors.centerIn: parent
                        width: parent.width - Theme.s2 - 2
                        height: width
                        radius: width / 2
                        color: modelData
                    }
                }
            }
            // Couleur libre : la pastille arc-en-ciel ouvre le nuancier.
            Tile {
                objectName: "behaviorColorFree"
                chosen: look.customColor
                tip: qsTr("Autre couleur")
                onClicked: {
                    colorPicker.selectedColor = look.tint
                    colorPicker.open()
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: parent.width - Theme.s2 - 2
                    height: width
                    radius: width / 2
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: Data.behaviorPalette[4] }
                        GradientStop { position: 0.35; color: Data.behaviorPalette[5] }
                        GradientStop { position: 0.65; color: Data.behaviorPalette[1] }
                        GradientStop { position: 1.0; color: Data.behaviorPalette[2] }
                    }
                }
            }
        }

        Rectangle {
            width: parent.width
            height: 1
            color: Theme.border2
        }

        Grid {
            objectName: "behaviorIconGrid"
            columns: look.columns
            spacing: Theme.s1
            Repeater {
                model: Data.behaviorIcons
                delegate: Tile {
                    required property string modelData
                    objectName: "behaviorIconTile"
                    chosen: look.icon === modelData
                    onClicked: Data.setBehaviorIcon(look.typeId, modelData)
                    EventSymbol {
                        anchors.centerIn: parent
                        width: parent.width - Theme.s2 - 2
                        height: width
                        icon: modelData
                        tint: look.tint
                    }
                }
            }
            // Image de la personne : un clic ouvre le choix du fichier, ou
            // l'on dépose l'image ici (ou sur la pastille du type).
            Tile {
                id: imageTile
                objectName: "behaviorImageTile"
                chosen: look.customImage
                tip: qsTr("Image…")
                onClicked: imagePicker.open()
                EventSymbol {
                    anchors.centerIn: parent
                    visible: look.customImage
                    width: parent.width - Theme.s2 - 2
                    height: width
                    icon: look.customImage ? look.icon : ""
                    tint: look.tint
                }
                Rectangle {
                    anchors.centerIn: parent
                    visible: !look.customImage
                    width: parent.width - Theme.s2 - 2
                    height: width
                    radius: width / 2
                    color: imageDrop.containsDrag ? Theme.accentSoft : "transparent"
                    border.width: 1
                    border.color: Theme.textMuted
                    SessionBar.Glyph {
                        anchors.centerIn: parent
                        width: Theme.s4
                        height: Theme.s4
                        name: "plus"
                        weight: 2
                        tint: Theme.text
                    }
                }
                DropArea {
                    id: imageDrop
                    anchors.fill: parent
                    onDropped: (drop) => {
                        if (drop.urls && drop.urls.length > 0)
                            Data.importBehaviorIcon(look.typeId, String(drop.urls[0]))
                    }
                }
            }
        }
    }

    ColorDialog {
        id: colorPicker
        title: qsTr("Couleur du comportement")
        onAccepted: Data.setBehaviorColor(look.typeId, String(selectedColor).substring(0, 7))
    }

    FileDialog {
        id: imagePicker
        title: qsTr("Image du comportement")
        nameFilters: [qsTr("Images (*.png *.svg *.jpg *.jpeg *.webp)")]
        onAccepted: Data.importBehaviorIcon(look.typeId, String(selectedFile))
    }
}
