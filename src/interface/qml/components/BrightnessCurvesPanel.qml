import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Courbes de luminosité autour du flash. Repliées par défaut : une fois la
// synchro faite, la place revient aux vidéos ; un clic sur la ligne entière
// les déplie (et le choix tient tant que la page vit).
ColumnLayout {
    id: root
    objectName: "brightnessCurvesPanel"
    property int bodyHeight: 140
    property bool expanded: false

    readonly property int headerHeight: Theme.stripH
    readonly property int expandedLayoutHeight: headerHeight + Theme.s2 + bodyHeight
    property real _shownHeight: expanded ? expandedLayoutHeight : headerHeight
    Behavior on _shownHeight {
        NumberAnimation { duration: Theme.motionBase; easing.type: Theme.easeOut }
    }

    spacing: Theme.s2
    Layout.fillWidth: true
    Layout.preferredHeight: _shownHeight
    Layout.maximumHeight: _shownHeight
    clip: true
    // Lot S3 : sans courbes, rien à montrer. Une synchro reprise, calée à
    // la main ou relue n'annonce plus « disponibles après la détection du
    // flash » sous le mot « Synchronisée ».
    visible: Sync.curvesAvailable

    Rectangle {
        id: headerRow
        objectName: "brightnessCurvesHeader"
        Layout.fillWidth: true
        Layout.preferredHeight: root.headerHeight
        radius: Theme.radiusSm
        color: headerMouse.containsMouse ? Theme.surfaceHover : Theme.panel
        border.color: root.expanded ? Theme.accent : Theme.border
        Behavior on color { ColorAnimation { duration: Theme.motionFast } }
        Accessible.role: Accessible.Button
        Accessible.name: root.expanded ? qsTr("Masquer les courbes de luminosité")
                                       : qsTr("Afficher les courbes de luminosité")

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Theme.s3
            anchors.rightMargin: Theme.s3
            spacing: Theme.s2
            WorkspaceIcon { name: "chart" }
            AppLabel {
                text: qsTr("Courbes de luminosité")
                font.pixelSize: Theme.fzRead
                font.weight: Font.DemiBold
            }
            AppLabel {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                // Un doute se dit aussi ici : pas de « pic du flash » sans flash.
                text: Sync.flashMissing ? qsTr("aucun éclair net sur ces courbes")
                    : (Sync.flashNeedsCheck
                       ? qsTr("éclair à vérifier : gauche image %1 · droite image %2")
                           .arg(Sync.flashLeftFrame).arg(Sync.flashRightFrame)
                       : qsTr("pic du flash : gauche image %1 · droite image %2")
                           .arg(Sync.savedLeftFrame).arg(Sync.savedRightFrame))
                color: Sync.flashMissing || Sync.flashNeedsCheck ? Theme.warn : Theme.textMuted
                // Lot S : texte courant de la page, à la taille de lecture.
                font.pixelSize: Theme.fzRead
                elide: Text.ElideRight
            }
            AppLabel {
                text: root.expanded ? qsTr("Masquer") : qsTr("Afficher")
                color: Theme.accentText
                font.pixelSize: Theme.fzRead
            }
            Text {
                text: "▾"
                color: Theme.textMuted
                font.pixelSize: Theme.fzLg
                rotation: root.expanded ? 180 : 0
                Behavior on rotation { NumberAnimation { duration: Theme.motionBase; easing.type: Theme.easeOut } }
            }
        }
        MouseArea {
            id: headerMouse
            objectName: "brightnessCurvesToggle"
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.expanded = !root.expanded
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: bodyHeight
        visible: root.expanded || root._shownHeight > root.headerHeight + 1
        color: Theme.panel2
        radius: Theme.radiusSm
        border.color: Theme.border
        clip: true

        Image {
            anchors.fill: parent
            anchors.margins: Theme.s2
            fillMode: Image.PreserveAspectFit
            source: Sync.curvesAvailable
                ? "image://frames/sync_curves?" + Sync.curvesTick
                : ""
            smooth: true
        }

        AppLabel {
            anchors.centerIn: parent
            visible: !Sync.curvesAvailable
            muted: true
            text: qsTr("Lancez la détection flash pour générer les courbes")
        }
    }
}
