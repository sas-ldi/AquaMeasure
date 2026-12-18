import QtQuick
import QtQuick.Window
import AquaMeasure

// Fenêtre « Fermeture : arrêt de … en cours… » (src/backend/model_threads.py).
// La fenêtre principale est déjà fermée : sans celle-ci, la personne croirait
// l'application partie alors que le processus finit un calcul. Elle dit ce
// qui s'arrête et combien de temps au plus, puis disparaît d'elle-même.
// Sert aussi à la relance qui attend la fin d'une fermeture (main.py).
Window {
    id: root
    objectName: "closingNotice"
    title: "AquaMeasure"
    flags: Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    color: "transparent"
    width: 540
    height: card.implicitHeight
    x: Screen.virtualX + (Screen.width - width) / 2
    y: Screen.virtualY + (Screen.height - height) / 2

    property string heading: ""
    property string detail: ""
    // Délai maximal et temps écoulé (ms), tenus à jour par Python : le
    // processus attend ses fils, c'est lui qui sait où il en est.
    property int budgetMs: 15000
    property real elapsedMs: 0
    readonly property real remainingRatio: Math.max(0, 1 - elapsedMs / Math.max(1, budgetMs))
    readonly property int secondsLeft: Math.max(0, Math.ceil((budgetMs - elapsedMs) / 1000))

    Rectangle {
        id: card
        objectName: "closingNoticeCard"
        anchors.fill: parent
        implicitHeight: column.implicitHeight + Theme.s5 * 2
        radius: Theme.radiusLg
        color: Theme.elevated
        border.color: Theme.border2
        border.width: 1

        Column {
            id: column
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: Theme.s5
            spacing: Theme.s2

            Row {
                width: parent.width
                spacing: Theme.s3

                // Anneau qui tourne : le processus travaille encore.
                Canvas {
                    id: spinner
                    width: 20
                    height: 20
                    // Aligné sur la première ligne du titre, même replié.
                    y: Math.max(0, (titleText.font.pixelSize * 1.35 - height) / 2)
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.reset()
                        ctx.lineWidth = 2.5
                        ctx.lineCap = "round"
                        ctx.strokeStyle = Theme.border2
                        ctx.beginPath()
                        ctx.arc(10, 10, 8, 0, 2 * Math.PI)
                        ctx.stroke()
                        ctx.strokeStyle = Theme.accentText
                        ctx.beginPath()
                        ctx.arc(10, 10, 8, -Math.PI / 2, 0)
                        ctx.stroke()
                    }
                    RotationAnimation on rotation {
                        running: root.visible
                        loops: Animation.Infinite
                        from: 0
                        to: 360
                        duration: 900
                    }
                }

                Text {
                    id: titleText
                    objectName: "closingNoticeTitle"
                    width: parent.width - spinner.width - parent.spacing
                    text: root.heading
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    font.weight: Font.DemiBold
                    color: Theme.text
                    wrapMode: Text.WordWrap
                }
            }

            Text {
                objectName: "closingNoticeDetail"
                width: parent.width
                leftPadding: spinner.width + Theme.s3
                text: root.detail
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                lineHeight: 1.25
                color: Theme.textMuted
                wrapMode: Text.WordWrap
            }

            Item {
                width: parent.width
                height: 22

                Rectangle {
                    id: track
                    x: spinner.width + Theme.s3
                    width: parent.width - x - secondsText.width - Theme.s3
                    anchors.verticalCenter: parent.verticalCenter
                    height: 4
                    radius: 2
                    color: Theme.panel2

                    // Temps restant avant la sortie : la barre se vide.
                    Rectangle {
                        objectName: "closingNoticeBar"
                        height: parent.height
                        radius: 2
                        width: parent.width * root.remainingRatio
                        color: Theme.accent
                    }
                }

                Text {
                    id: secondsText
                    objectName: "closingNoticeSeconds"
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.secondsLeft + " s au plus"
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzXs
                    color: Theme.textDim
                }
            }
        }
    }
}
