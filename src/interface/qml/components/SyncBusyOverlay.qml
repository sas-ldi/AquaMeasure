import QtQuick
import AquaMeasure

// Détection du flash en cours : les lecteurs se voilent et portent la ligne
// d'attente commune (`ProgressLine`, règle R-ATTENTE), nourrie par `Sync`.
Item {
    id: root
    anchors.fill: parent
    visible: Sync.busy
    z: 20

    Rectangle {
        anchors.fill: parent
        radius: Theme.radius
        color: Theme.bg
        opacity: 0.72
    }
    // Rien ne se déplace sous le voile pendant la lecture des vidéos.
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: (wheel) => wheel.accepted = true }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(root.width - Theme.space2xl * 2, Theme.sz(600))
        height: line.implicitHeight + Theme.s5 * 2
        radius: Theme.radiusLg
        color: Theme.elevated
        border.color: Theme.border2

        ProgressLine {
            id: line
            objectName: "syncProgressLine"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.margins: Theme.s5
            text: Sync.progressText.length > 0 ? Sync.progressText : qsTr("Recherche du flash")
            value: Sync.progress / 100
            cancelable: true
            onCancelRequested: Sync.cancelDetect()
        }
    }
}
