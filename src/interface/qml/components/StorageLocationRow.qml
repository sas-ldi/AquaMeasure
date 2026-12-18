import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Une ligne de la section « Espace utilisé » des Préférences : un
// emplacement, ce qu'on en sait (taille, date, nombre), un (i) qui explique
// ce qu'il contient et ce qu'on perd s'il disparaît, et un bouton pour
// l'ouvrir dans l'explorateur de fichiers (c'est lui qui dit où il est).
//
// Deux lignes : le nom et le bouton, puis les faits, qui se replient.
Rectangle {
    id: root

    property string label: ""
    property string path: ""
    property string info: ""
    // Ligne de faits : « 12,4 Mo · modifié le 18/08/2026 à 14:02 ».
    property string details: ""
    property bool warn: false

    Layout.fillWidth: true
    implicitHeight: layout.implicitHeight + Theme.s3 * 2
    radius: Theme.radiusSm
    color: Theme.panel
    border.color: root.warn ? Theme.warn : Theme.border
    border.width: 1

    ColumnLayout {
        id: layout
        anchors.fill: parent
        anchors.margins: Theme.s3
        spacing: Theme.s1

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s2

            AppLabel {
                objectName: "storageRowLabel"
                Layout.minimumWidth: 0
                text: root.label
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
            InfoDot {
                diameter: 14
                text: root.info
            }
            Item { Layout.fillWidth: true }
            GhostButton {
                objectName: "storageRowOpen"
                Layout.minimumWidth: implicitWidth
                small: true
                text: qsTr("Ouvrir le dossier")
                requires: root.path.length > 0
                disabledReason: qsTr("Aucun emplacement à ouvrir.")
                tooltipText: qsTr("Ouvre cet emplacement dans l'explorateur de fichiers de Windows.")
                onClicked: Storage.openPath(root.path)
            }
        }

        AppLabel {
            objectName: "storageRowDetails"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            visible: root.details.length > 0
            text: root.details
            color: root.warn ? Theme.warn : Theme.textMuted
            font.pixelSize: Theme.fzXs
            wrapMode: Text.WordWrap
        }
    }
}
