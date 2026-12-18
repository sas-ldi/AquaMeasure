import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// « À propos » : logo de l'IRD, nom, version, licence et contact, dans la
// même fenêtre que les confirmations (fond des menus, coins du thème), au
// centre de la fenêtre quelle que soit la page. Échap, un clic dehors ou
// « Fermer » la referment.
Popup {
    id: dlg
    objectName: "aboutDialog"

    // Version : celle que pose main.py (`APP_VERSION`, la même que
    // l'installateur) ; contact : le dépôt public, où l'on écrit à LDI.
    readonly property string version: String(Qt.application.version || "")
    readonly property string contactUrl: "https://github.com/sas-ldi/AquaMeasure"

    parent: Overlay.overlay
    modal: true
    focus: true
    padding: Theme.s6
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    width: parent ? Math.min(Theme.sz(440), parent.width - Theme.s6 * 2) : Theme.sz(440)
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? Math.round((parent.height - height) / 2) : 0
    transformOrigin: Item.Center
    onOpened: closeButton.forceActiveFocus()

    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.motionBase; easing.type: Easing.OutCubic }
            NumberAnimation { property: "scale"; from: 0.97; to: 1; duration: Theme.motionBase; easing.type: Easing.OutCubic }
        }
    }
    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.motionFast; easing.type: Easing.OutCubic }
    }
    Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }

    background: Rectangle {
        color: Theme.elevated
        radius: Theme.radiusLg
        border.color: Theme.border2
        border.width: 1
    }

    contentItem: ColumnLayout {
        spacing: Theme.s2

        Image {
            objectName: "aboutLogo"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredHeight: Theme.sz(64)
            Layout.preferredWidth: Theme.sz(64) * (sourceSize.width / Math.max(1, sourceSize.height))
            Layout.bottomMargin: Theme.s3
            visible: status === Image.Ready
            source: typeof AppLogoUrl !== "undefined" ? AppLogoUrl : ""
            fillMode: Image.PreserveAspectFit
            smooth: true
            mipmap: true
        }
        Text {
            objectName: "aboutName"
            Layout.alignment: Qt.AlignHCenter
            text: Qt.application.name
            font.family: Theme.fontFamily
            font.pixelSize: Theme.sz(24)
            font.weight: Font.DemiBold
            color: Theme.text
        }
        Text {
            objectName: "aboutVersion"
            Layout.alignment: Qt.AlignHCenter
            visible: dlg.version.length > 0
            text: qsTr("Version %1").arg(dlg.version)
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzMd
            font.features: { "tnum": 1 }
            color: Theme.textMuted
        }
        Text {
            Layout.fillWidth: true
            Layout.topMargin: Theme.s3
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: qsTr("Mesure des poissons sur les vidéos de deux caméras")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzMd
            color: Theme.text
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: Theme.s4
            Layout.bottomMargin: Theme.s3
            implicitHeight: 1
            color: Theme.border2
        }

        Text {
            objectName: "aboutLicence"
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: qsTr("© 2026 IRD, UMR MARBEC · licence MIT, usage non commercial")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzSm
            color: Theme.textMuted
        }
        Text {
            objectName: "aboutContact"
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: qsTr("Développé par LDI · %1").arg(dlg.contactUrl.replace("https://", ""))
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzSm
            font.underline: contactMouse.containsMouse
            color: Theme.accentText
            MouseArea {
                id: contactMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: Qt.openUrlExternally(dlg.contactUrl)
            }
        }

        GhostButton {
            id: closeButton
            objectName: "aboutCloseButton"
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Theme.s5
            text: qsTr("Fermer")
            onClicked: dlg.close()
        }
    }
}
