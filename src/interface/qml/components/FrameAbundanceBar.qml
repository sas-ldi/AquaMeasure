import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Comptage des poissons visibles sur l'image, logé dans la barre du registre :
// « Visibles sur l'image − n + Valider ». Le plus grand comptage validé est le
// maximum de la session (MaxN) : la bulle du bouton le donne.
Item {
    id: root
    // Lu par l'ancienne bande sous les vidéos (MeasurePage), sans effet ici.
    property bool forceCompact: false
    // Le libellé cède sa place quand la barre du registre est étroite : le
    // nombre et le bouton restent, la bulle du nombre dit ce qu'il compte.
    property bool labelShown: true
    readonly property real labelWidth: countLabel.implicitWidth + row.spacing

    // Cette image porte-t-elle le MaxN de la session ?
    readonly property bool isSessionMax: Data.frameCountValidated
        && Data.sessionMaxVisibleFish >= 0
        && Data.frameManualCount === Data.sessionMaxVisibleFish
    readonly property string sessionMaxText: Data.sessionMaxVisibleFish >= 0
        ? qsTr("Maximum de la session : %1.").arg(Data.sessionMaxVisibleFish)
        : qsTr("Aucun comptage validé dans cette session.")

    implicitHeight: Theme.controlH
    // Largeurs dites sans dépendre de `labelShown` : la barre du registre
    // s'en sert pour décider si le libellé tient.
    readonly property real controlsWidth: countSpin.minReadableWidth + row.spacing + Theme.buttonMinWidth
    readonly property real fullWidth: root.labelWidth + root.controlsWidth
    implicitWidth: (root.labelShown ? root.labelWidth : 0) + root.controlsWidth

    RowLayout {
        id: row
        anchors.fill: parent
        spacing: Theme.s2

        AppLabel {
            id: countLabel
            objectName: "frameCountLabel"
            visible: root.labelShown
            text: qsTr("Visibles sur l'image")
            font.pixelSize: Theme.fzSm
            font.weight: Font.Normal
            color: Theme.textMuted
            wrapMode: Text.NoWrap
        }

        AppSpinBox {
            id: countSpin
            objectName: "measurementCountSpin"
            from: 0
            to: 999
            value: Data.frameManualCount
            Layout.preferredWidth: minReadableWidth
            Layout.preferredHeight: Theme.controlH
            onValueModified: Data.frameManualCount = value
            ToolTip.visible: hovered && !activeFocus
            ToolTip.delay: 500
            ToolTip.text: qsTr("Poissons visibles ensemble sur l'image %1. La détection en trouve %2.")
                .arg(Data.currentFrameIndex).arg(Data.frameAiCount)
        }

        // Largeur fixe : « Valider » puis « ✓ Validé » sans rien déplacer.
        GhostButton {
            objectName: "validateFrameCountButton"
            text: Data.frameCountValidated ? qsTr("✓ Validé") : qsTr("Valider")
            Layout.preferredWidth: Theme.buttonMinWidth
            requires: Data.dbAvailable && Data.mediaId.length > 0
                && Data.frameCountCurrent
            disabledReason: !Data.dbAvailable
                ? qsTr("Base d'annotations indisponible - vérifiez l'installation de annotations.")
                : Data.mediaId.length === 0
                    ? qsTr("Enregistrez d'abord la session : panneau de gauche → « Enregistrer session ».")
                    : qsTr("Saisissez le nombre de poissons visibles dans le champ ci-contre (ou lancez la détection IA), puis validez.")
            tooltipText: (root.isSessionMax
                    ? qsTr("Cette image porte le plus grand comptage validé de la session (MaxN).")
                    : qsTr("Enregistre le nombre de poissons visibles sur cette image. Le plus grand comptage validé est le maximum de la session (MaxN)."))
                + " " + root.sessionMaxText
            onClicked: Data.validateFrameCount(countSpin.value)
        }
    }

    Connections {
        target: Data
        function onFrameManualCountChanged() {
            if (countSpin.value !== Data.frameManualCount)
                countSpin.value = Data.frameManualCount
        }
    }
}
