import QtQuick
import QtQuick.Layouts
import AquaMeasure

// Onglet de navigation principale (barre horizontale).
// Propriétés : text, active. Largeur fixe (réserve le gras) ; le trait bleu
// de l'onglet actif est géré par le parent.
Item {
    id: root
    property string text: ""
    property bool   active: false

    signal clicked()

    // Sous 1600 px la barre unique porte aussi la session : retrait serré.
    readonly property int hPad: Theme.windowWidth >= Theme.scaleBaseWidth ? Theme.sz(Theme.s4) : Theme.s3

    TextMetrics {
        id: tmBold
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fzTab
        font.weight: Font.DemiBold
        text: root.text
    }

    implicitWidth: tmBold.width + hPad * 2
    implicitHeight: Theme.tabBarH
    width: implicitWidth

    // géométrie du trait bleu - aligné sur le libellé (1er item du row centré)
    readonly property real indicatorX: row.x
    readonly property real indicatorWidth: tmBold.width

    RowLayout {
        id: row
        anchors.left: parent.left
        anchors.leftMargin: root.hPad
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.s2

        Text {
            id: label
            objectName: "mainTabLabel"
            Layout.preferredWidth: tmBold.width
            text: root.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzTab
            font.weight: root.active ? Font.DemiBold : Font.Medium
            color: root.active ? Theme.text : (tabMa.containsMouse ? Theme.text : Theme.textMuted)

            Behavior on color {
                ColorAnimation { duration: Theme.motionFast; easing: Theme.easeOut }
            }
        }
    }

    MouseArea {
        id: tabMa
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
}
