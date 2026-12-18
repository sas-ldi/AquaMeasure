import QtQuick
import QtQuick.Layouts
import AquaMeasure

// Ligne métrique : libellé | pastille qualité | valeur (colonnes fixes, pas de chevauchement).
// Sans résultat, la pastille est neutre (horloge, gris) : le rouge est
// réservé à une erreur réellement mesurée et trop forte (porte visuelle du
// 28/10/2026 : « tout est en attente en rouge »).
GridLayout {
    id: root
    property string title: ""
    property real rmse: -1
    property bool computing: false
    // Le résultat de la paire existe, mais pas celui de cette caméra seule :
    // la ligne n'a rien à dire, elle ne s'affiche pas.
    property bool notSeparate: false

    readonly property bool missingSeparately: rmse < 0 && !computing && notSeparate
    readonly property bool pending: rmse < 0 && !computing && !notSeparate
    readonly property int tier: rmse >= 0 ? Calib.rmseQualityTier(rmse) : 0
    readonly property string tierLabel: Calib.rmseQualityLabel(rmse)
    readonly property color valueColor: rmse >= 0 ? Calib.rmseQualityColor(rmse) : Theme.textMuted

    columns: 3
    columnSpacing: Theme.s3
    rowSpacing: 0
    Layout.fillWidth: true
    visible: !root.missingSeparately

    AppLabel {
        text: title
        color: Theme.textMuted
        font.pixelSize: Theme.fzMd
        elide: Text.ElideRight
        Layout.fillWidth: true
        Layout.preferredWidth: Theme.sz(Theme.formLabelWidth)
        Layout.maximumWidth: Theme.sz(Theme.formLabelWidth)
        Layout.column: 0
        Layout.row: 0
    }

    Rectangle {
        objectName: "rmseQualityPill"
        readonly property bool pending: root.pending
        Layout.column: 1
        Layout.row: 0
        Layout.alignment: Qt.AlignLeft | Qt.AlignVCenter
        Layout.preferredHeight: Theme.sz(26)
        implicitWidth: pillRow.implicitWidth + Theme.s3 * 2
        width: implicitWidth
        radius: Theme.radiusFull
        color: computing ? Theme.accentSoft : (root.pending ? Theme.panel2 : Calib.rmseQualityBg(rmse))
        border.color: computing ? Theme.accent : (root.pending ? Theme.border2 : valueColor)
        border.width: 1

        Row {
            id: pillRow
            anchors.centerIn: parent
            spacing: Theme.s1
            SessionBar.Glyph {
                visible: root.pending
                anchors.verticalCenter: parent.verticalCenter
                width: Math.round(pillText.font.pixelSize * 1.1)
                height: width
                name: "clock"
                tint: Theme.textMuted
            }
            Text {
                id: pillText
                anchors.verticalCenter: parent.verticalCenter
                text: computing ? qsTr("Calcul…") : (rmse >= 0 ? tierLabel : qsTr("En attente"))
                color: computing ? Theme.accentText : valueColor
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                font.weight: root.pending ? Font.Medium : Font.DemiBold
            }
        }

        SequentialAnimation on opacity {
            running: root.computing
            loops: Animation.Infinite
            NumberAnimation { to: 0.55; duration: Theme.motionBase; easing.type: Easing.InOutSine }
            NumberAnimation { to: 1.0; duration: Theme.motionBase; easing.type: Easing.InOutSine }
        }
    }

    Text {
        Layout.column: 2
        Layout.row: 0
        Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
        Layout.preferredWidth: Theme.sz(Theme.metricValueWidth)
        Layout.minimumWidth: Theme.sz(Theme.metricValueWidth)
        horizontalAlignment: Text.AlignRight
        // Virgule décimale, comme le dock de mesure (« 0,564 px »).
        text: rmse >= 0 ? qsTr("%1 px").arg(Calib.rmseText(rmse))
                        : (computing ? "…" : "-")
        color: computing ? Theme.accentText : valueColor
        font.family: Theme.fontFamily
        font.features: { "tnum": 1 }
        font.pixelSize: Theme.fzMd
        font.weight: Font.DemiBold
    }
}
