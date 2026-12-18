import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Paramètres de calibration : le choix entre les préréglages, et le temps
// qu'ils demandent. Chaque choix s'enregistre dès qu'il est fait.
Popup {
    id: dlg
    objectName: "calibrationSettingsDialog"
    parent: Overlay.overlay
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    padding: Theme.s4
    // En proportion de la fenêtre principale, entre un minimum et un maximum.
    readonly property real hostWidth: Overlay.overlay ? Overlay.overlay.width : Theme.sz(520)
    width: Math.min(hostWidth - Theme.s6 * 2,
                    Math.max(Theme.sz(440), Math.min(Theme.sz(600), Math.round(hostWidth * 0.3))))
    x: Overlay.overlay ? Math.max(0, (Overlay.overlay.width - width) / 2) : 0
    y: Overlay.overlay ? Math.max(0, (Overlay.overlay.height - height) / 2) : 0

    property bool blocked: Calib.busy

    readonly property int scanSpanPerCam: {
        const spanL = Sync.leftFrameCount > 0
            ? Math.max(0, (Sync.leftOutFrame > 0 ? Sync.leftOutFrame : Sync.leftFrameCount - 1) - Sync.leftInFrame + 1) : 0
        const spanR = Sync.rightFrameCount > 0
            ? Math.max(0, (Sync.rightOutFrame > 0 ? Sync.rightOutFrame : Sync.rightFrameCount - 1) - Sync.rightInFrame + 1) : 0
        if (spanL <= 0) return spanR
        if (spanR <= 0) return spanL
        return Math.min(spanL, spanR)
    }
    // La longueur de la séquence se juge en secondes : le même nombre
    // d'images ne dure pas autant à 30 et à 60 images par seconde.
    readonly property real scanSeconds: Sync.leftFps > 0 ? scanSpanPerCam / Sync.leftFps : 0
    readonly property bool trimSpanLong: scanSeconds > Calib.longSequenceSeconds
    // Le résumé apporte la dépendance aux réglages : l'appel au slot seul
    // ne réévaluait l'estimation qu'après un changement de plage vidéo.
    readonly property string durationDetails: Settings.calibSettingsSummary.length > 0
        ? Settings.calibrationDurationHint(scanSpanPerCam) : ""

    background: Rectangle {
        radius: Theme.radiusMd
        color: Theme.panel
        border.color: Theme.border2
    }

    contentItem: ColumnLayout {
        spacing: Theme.s4

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s2
            AppLabel {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: qsTr("Paramètres de calibration")
                font.pixelSize: Theme.fontTitle
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
            Button {
                id: closeIcon
                objectName: "calibrationSettingsCloseIcon"
                implicitWidth: 32
                implicitHeight: 32
                padding: 8
                Accessible.name: qsTr("Fermer les paramètres de calibration")
                contentItem: WorkspaceIcon { name: "close"; tint: Theme.textMuted }
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: closeIcon.hovered ? Theme.surfaceHover : Theme.panel2
                    border.color: closeIcon.activeFocus ? Theme.accent : Theme.border2
                }
                onClicked: dlg.close()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s2
            Repeater {
                model: Calib.scanPresets
                delegate: AppButton {
                    objectName: "calibrationPreset_" + modelData.key
                    Layout.fillWidth: true
                    Layout.preferredWidth: 0
                    text: modelData.label
                    primary: Settings.calibQualityPreset === modelData.key
                    enabled: !dlg.blocked
                    onClicked: Settings.applyCalibQualityPreset(modelData.key)
                }
            }
        }

        AppLabel {
            objectName: "calibrationDuration"
            Layout.fillWidth: true
            visible: text.length > 0
            text: dlg.durationDetails
            color: Theme.textMuted
            font.pixelSize: Theme.fzMd
            wrapMode: Text.WordWrap
        }
        AppLabel {
            objectName: "calibrationLongSequence"
            Layout.fillWidth: true
            visible: dlg.trimSpanLong
            text: qsTr("Séquence longue (%1 min) : resserrez le début et la fin dans Synchronisation.")
                .arg(Math.round(dlg.scanSeconds / 60))
            color: Theme.warn
            font.pixelSize: Theme.fzMd
            wrapMode: Text.WordWrap
        }
    }
}
