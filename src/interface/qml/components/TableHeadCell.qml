import QtQuick
import AquaMeasure

// Titre d'une colonne (voir TableBehavior) : un clic trie, la flèche dit le
// sens ; la poignée de son bord droit règle la largeur de la colonne.
Item {
    id: head
    // Le TableBehavior du tableau.
    property var rules: null
    property string label: ""
    // Nom de la colonne : sa clé de tri et celle de sa largeur retenue.
    property string key: ""
    property bool alignRight: false
    // Marge intérieure, de chaque côté.
    property int pad: Theme.s3
    property bool sortable: true
    property bool resizable: false
    // Bornes de la largeur tirée à la poignée.
    property real minWidth: head.labelWidth + head.markSpace + 2 * head.pad
    property real maxWidth: 100000
    property color idleColor: Theme.textDim
    property int idleWeight: Font.Normal
    property string markName: "tableSortMark"
    readonly property bool sorted: head.sortable && head.rules !== null && head.rules.sortKey === head.key
    // Un titre garde la place de sa flèche : la colonne ne bouge pas au tri.
    readonly property int markSize: Theme.s3
    readonly property int markSpace: head.markSize + Theme.s1
    readonly property real labelWidth: headLabel.implicitWidth
    readonly property bool resizing: handle.pressed
    clip: true
    visible: width > 0
    Accessible.role: Accessible.ColumnHeader
    Accessible.name: head.label

    Item {
        id: box
        anchors.fill: parent
        anchors.leftMargin: head.pad
        anchors.rightMargin: head.pad
        Text {
            id: headLabel
            anchors.verticalCenter: parent.verticalCenter
            text: head.label
            width: Math.min(implicitWidth, Math.max(0, parent.width - head.markSpace))
            x: head.alignRight ? parent.width - width : 0
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzSm
            font.weight: head.sorted ? Font.DemiBold : head.idleWeight
            color: head.sorted ? Theme.text
                : (headMouse.containsMouse && head.sortable ? Theme.textMuted : head.idleColor)
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
        SessionBar.Glyph {
            objectName: head.markName
            visible: head.sorted
            anchors.verticalCenter: parent.verticalCenter
            x: head.alignRight ? headLabel.x - width - Theme.s1 : headLabel.x + headLabel.width + Theme.s1
            width: head.markSize
            height: head.markSize
            name: head.rules !== null && head.rules.sortDescending ? "sortDown" : "sortUp"
            weight: 2.6
            tint: Theme.accentText
        }
    }
    MouseArea {
        id: headMouse
        anchors.fill: parent
        enabled: head.sortable && head.rules !== null
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: head.rules.toggleSort(head.key)
    }

    // Poignée : le bord droit du titre, la poignée commune (AppSplitHandle),
    // sans grip : un filet de tableur, curseur et surbrillance de toutes les
    // séparations. Toute sa zone de prise reste dans le titre (découpé).
    AppSplitHandle {
        id: handle
        objectName: "tableColumnHandle"
        property real startWidth: 0
        property bool dragged: false
        visible: head.resizable && head.rules !== null
        free: true
        gripVisible: false
        anchors.right: parent.right
        anchors.rightMargin: Math.ceil((handle.grabExtent - handle.thickness) / 2)
        height: parent.height
        onPressedChanged: if (handle.pressed) {
            handle.startWidth = head.width
            handle.dragged = false
        }
        onMoved: function(delta) {
            handle.dragged = true
            head.rules.dragWidth(head.key, Math.max(head.minWidth,
                Math.min(head.maxWidth, handle.startWidth + delta)))
        }
        onReleased: if (handle.dragged) head.rules.keepWidth(head.key, head.width)
        onResetRequested: head.rules.resetWidth(head.key)
    }
}
