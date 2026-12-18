import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// La ligne d'attente commune (règle R-ATTENTE, lot T) : ce qui se fait,
// « n sur N » ou un pourcentage, une barre, et « Annuler » quand l'arrêt est
// possible. Toute opération de plus d'une seconde la montre, de la même façon
// partout ; l'écran ne fait que la nourrir.
ColumnLayout {
    id: line
    objectName: "progressLine"
    spacing: Theme.s1

    // Ce qui se fait, en mots (« Ouverture de la prise 1 »).
    property string text: ""
    // Avancement de 0 à 1 ; négatif = durée inconnue (barre qui va et vient).
    property real value: -1
    // « 1 234 / 9 629 » quand on compte des choses ; sinon le pourcentage.
    property string count: ""
    property bool cancelable: false
    property string cancelText: qsTr("Annuler")
    signal cancelRequested()

    readonly property bool determinate: value >= 0
    onDeterminateChanged: if (determinate) bar.x = 0

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.s2
        Text {
            objectName: "progressLineText"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            elide: Text.ElideRight
            text: line.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzMd
            color: Theme.text
        }
        Text {
            objectName: "progressLineCount"
            visible: text.length > 0
            text: line.count.length > 0 ? line.count
                : (line.determinate ? Math.round(Math.min(1, line.value) * 100) + " %" : "")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzMd
            font.features: { "tnum": 1 }
            color: Theme.textMuted
        }
        GhostButton {
            objectName: "progressLineCancel"
            visible: line.cancelable
            text: line.cancelText
            small: true
            onClicked: line.cancelRequested()
        }
    }
    Rectangle {
        id: track
        Layout.fillWidth: true
        implicitHeight: 6
        radius: 3
        color: Theme.border2
        clip: true
        Rectangle {
            id: bar
            height: parent.height
            radius: 3
            color: Theme.accent
            width: line.determinate ? parent.width * Math.max(0.02, Math.min(1, line.value))
                                    : parent.width * 0.3
            x: 0
            Behavior on width {
                enabled: line.determinate
                NumberAnimation { duration: 200; easing.type: Easing.OutCubic }
            }
            // Sur le fil du rendu (Animator) : la barre continue d'aller et
            // venir quand le fil de l'interface travaille (ouverture d'une
            // prise, 18/12/2026), au lieu de se figer avec lui.
            XAnimator on x {
                objectName: "progressLineSweep"
                running: !line.determinate && line.visible
                loops: Animation.Infinite
                from: -bar.width
                to: track.width
                duration: 1200
                easing.type: Easing.InOutQuad
            }
        }
    }
}
