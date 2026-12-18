import QtQuick
import QtQuick.Controls
import AquaMeasure

// Poignée de toute séparation de l'application (lot W) : une règle, un
// composant. Filet fin visible au repos, grip au milieu, curseur de
// redimensionnement, surbrillance au survol et pendant le glisser,
// double-clic = taille par défaut (`resetRequested`).
//
// Deux emplois, même aspect :
//   - dans un SplitView :  handle: AppSplitHandle { onResetRequested: ... }
//     (le SplitView déplace la séparation ; donner `orientation: Qt.Vertical`
//     dans un SplitView vertical) ;
//   - hors SplitView :     AppSplitHandle { free: true; onMoved: (delta) => ... }
//     (`delta` = écart au point d'appui, en pixels de la scène, le long de
//     l'axe ; `pressed` passe à vrai à l'appui, `released()` à la fin).
//
// `thickness` est la place prise dans la mise en page (le filet) ; la zone de
// prise déborde de part et d'autre jusqu'à `grabSize` (8 px au moins).
// `active: false` : simple filet, sans grip ni curseur (largeur imposée).
Item {
    id: root

    // Qt.Horizontal : barre verticale tirée de gauche à droite (comme
    // SplitView.orientation) ; Qt.Vertical : barre horizontale tirée de haut en bas.
    property int orientation: Qt.Horizontal
    property int thickness: Theme.splitHandleLine
    property int grabSize: Theme.splitHandleGrab
    property bool active: true
    property bool free: false
    // Sans grip (titre d'une colonne de tableau) : le filet seul.
    property bool gripVisible: true

    readonly property bool horizontal: orientation === Qt.Horizontal
    readonly property bool hovered: active && (free ? freeArea.containsMouse : (zoneHover.hovered || SplitHandle.hovered))
    readonly property bool pressed: active && (free ? freeArea.pressed : SplitHandle.pressed)
    readonly property bool lit: hovered || pressed
    readonly property int cursorShape: horizontal ? Qt.SplitHCursor : Qt.SplitVCursor
    readonly property int grabExtent: active ? Math.max(thickness, grabSize, Theme.splitHandleGrab) : thickness

    signal moved(real delta)
    signal released()
    signal resetRequested()

    implicitWidth: horizontal ? thickness : (parent ? parent.width : 0)
    implicitHeight: horizontal ? (parent ? parent.height : 0) : thickness
    z: 1    // le grip et la zone de prise passent devant les deux voisins

    // Zone de prise, plus large que le filet (aussi pour le SplitView, qui
    // interroge `contains`).
    containmentMask: grabZone
    Item {
        id: grabZone
        objectName: "splitHandleGrabZone"
        x: root.horizontal ? (root.width - width) / 2 : 0
        y: root.horizontal ? 0 : (root.height - height) / 2
        width: root.horizontal ? root.grabExtent : root.width
        height: root.horizontal ? root.height : root.grabExtent

        // Dans un SplitView : survol et curseur, le geste est le sien. Le
        // SplitView pose son curseur sur toute poignée : inactive, elle
        // garde la flèche.
        HoverHandler {
            id: zoneHover
            enabled: !root.free
            cursorShape: root.active ? root.cursorShape : Qt.ArrowCursor
        }
        MouseArea {
            id: freeArea
            anchors.fill: parent
            enabled: root.active && root.free
            visible: enabled
            hoverEnabled: true
            preventStealing: true
            cursorShape: root.cursorShape
            property real origin: 0
            function along(mouse) {
                const p = mapToItem(null, mouse.x, mouse.y)
                return root.horizontal ? p.x : p.y
            }
            onPressed: function(mouse) { origin = along(mouse) }
            onPositionChanged: function(mouse) {
                if (pressed)
                    root.moved(along(mouse) - origin)
            }
            onReleased: root.released()
            onCanceled: root.released()
            onDoubleClicked: root.resetRequested()
        }
    }

    // Double appui dans un SplitView (qui garde l'appui pour lui) : deux
    // appuis rapprochés, sans que la séparation ait bougé entre les deux.
    // La demande part au relâcher, une fois le SplitView sorti de son geste.
    property real _lastPressMs: -1
    property real _lastPressAt: 0
    property bool _resetOnRelease: false
    onPressedChanged: {
        if (free)
            return
        if (!pressed) {
            if (_resetOnRelease) {
                _resetOnRelease = false
                Qt.callLater(root.resetRequested)
            }
            return
        }
        const now = Date.now()
        const at = horizontal ? x : y
        if (_lastPressMs >= 0 && now - _lastPressMs <= Application.styleHints.mouseDoubleClickInterval
                && Math.abs(at - _lastPressAt) < 1) {
            _lastPressMs = -1
            _resetOnRelease = true
            return
        }
        _lastPressMs = now
        _lastPressAt = at
    }

    Rectangle {
        id: line
        objectName: "splitHandleLine"
        readonly property int size: root.lit ? Math.max(root.thickness, Theme.splitHandleLineLit) : root.thickness
        anchors.centerIn: parent
        width: root.horizontal ? size : parent.width
        height: root.horizontal ? parent.height : size
        color: root.lit ? Theme.accent : (root.active ? Theme.splitHandleColor : Theme.border)
        Behavior on color { ColorAnimation { duration: Theme.motionFast } }
    }
    Rectangle {
        id: grip
        objectName: "splitHandleGrip"
        visible: root.active && root.gripVisible && root.thickness > 0
        anchors.centerIn: parent
        width: root.horizontal ? Theme.splitGripThickness : Theme.splitGripLength
        height: root.horizontal ? Theme.splitGripLength : Theme.splitGripThickness
        radius: Theme.splitGripThickness / 2
        color: root.lit ? Theme.accent : Theme.splitGripColor
        Behavior on color { ColorAnimation { duration: Theme.motionFast } }
    }
}
