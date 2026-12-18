import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Comportements du poisson enregistré (lot U) : deux gestes, puis la liste
// datée de ce qui est posé sur lui.
//   1. Marquer un instant : une puce par type, avec sa touche.
//   2. Suivre : une puce par type de suivi. Pendant un suivi, la puce du type
//      devient, à la même place, le bouton d'arrêt ; la croix l'abandonne.
// Une durée est un suivi : il n'y a plus de troisième geste. Le calcul du
// trajet se montre sur la page (ligne d'attente commune), pas ici.
ColumnLayout {
    id: root
    objectName: "fishEventsPanel"
    spacing: 0

    readonly property string reason: Data.fishEventsBlockedReason
    readonly property bool ready: root.reason.length === 0
    // Fiche modifiée : un suivi ne se lance pas avant « Enregistrer » ou
    // « Annuler ». Juste après « Enregistrer », les puces ignorent le clic
    // (un double-clic ne lance pas un suivi).
    property bool ficheDirty: false
    property bool saveGuard: false
    // Hauteur offerte à la liste : au-delà, elle défile seule, les gestes
    // restent en place.
    property real listRoom: -1
    readonly property real chromeHeight: gestures.implicitHeight + undoLine.height
        + (listRule.visible ? listRule.height + Theme.s3 + Theme.s1 : 0)
    readonly property real listContentHeight: eventList.contentHeight
    // « + » ouvert pour la portée indiquée ("instant", "interval" ou "").
    property string newTypeScope: ""

    // ── Suivi : un seul état, lu chez FishController (contrat du lot U) ──
    readonly property string followState: Fish.followState
    readonly property string followKey: Fish.followKey
    readonly property int followStartFrame: Fish.followStartFrame
    readonly property bool followOpen: root.followState === "ouvert"
    function toggleFollow(key) {
        if (root.saveGuard || root.ficheDirty)
            return false
        return Fish.toggleFollow(key)
    }
    function markInstant(key) {
        if (root.saveGuard)
            return false
        return Data.markFishInstant(key)
    }
    // Durée écoulée du suivi ouvert, « 0:07 ».
    readonly property string elapsedText: {
        const fps = Number(Measure.leftFps) > 0 ? Number(Measure.leftFps) : 0
        if (!root.followOpen || fps <= 0 || root.followStartFrame < 0)
            return ""
        const total = Math.max(0, Math.floor((Measure.leftAbsFrame - root.followStartFrame) / fps))
        const s = total % 60
        return Math.floor(total / 60) + ":" + (s < 10 ? "0" : "") + s
    }

    // ── Alerte sous « Suivre » : la cause, rien d'autre ──────────────────
    // Suivi impossible sur ce poste, ou fiche illisible au départ : la
    // phrase vient du contrôleur. (Sans cadre du poisson sur l'image, le
    // suivi s'ouvre quand même : la durée s'écrit sans trajet.)
    property string followFailedFor: ""
    Connections {
        target: Fish
        function onGrazingWorkflowChanged() {
            root.followFailedFor = Fish.grazingWorkflowState === "error" ? Data.selectedAnnId : ""
        }
    }
    readonly property bool followFailed: !Fish.trackingAvailable
        || (Fish.grazingWorkflowState === "error" && root.followFailedFor.length > 0
            && root.followFailedFor === Data.selectedAnnId)
    readonly property string followFailure: !Fish.trackingAvailable
        ? Fish.trackingUnavailableText : String(Fish.grazingWorkflowMessage || "")

    Component.onCompleted: {
        if ((Data.pointEventTypes || []).length === 0 && (Data.durationEventTypes || []).length === 0)
            Data.loadEventTypes()
    }
    Connections {
        target: Data
        function onSelectedAnnIdChanged() {
            root.newTypeScope = ""
            root.removedShown = false
        }
    }

    // ── Retrait d'une ligne : un clic, puis « Retiré · Annuler » ─────────
    property bool removedShown: false
    function removeEvent(eventId, kind) {
        if (!Data.removeFishEvent(eventId, kind))
            return
        root.removedShown = true
        undoTimer.restart()
    }
    function restoreEvent() {
        root.removedShown = false
        Data.restoreLastRemovedEvent()
    }
    Timer { id: undoTimer; interval: 5000; onTriggered: root.removedShown = false }

    // Temps d'une ligne : « 01:05 » pour un instant, « 01:02 · 18 s » pour un
    // suivi, puis son état (« sans trajet », « trajet jusqu'à 02:04 »).
    function durationText(frames, fps) {
        const s = Math.max(1, Math.round(frames / fps))
        return s < 60 ? qsTr("%1 s").arg(s) : qsTr("%1 min %2 s").arg(Math.floor(s / 60)).arg(s % 60)
    }
    function timeText(ev) {
        const fps = Number(Measure.leftFps) > 0 ? Number(Measure.leftFps) : 0
        let text = String(ev.time || "")
        if (fps > 0 && ev.frameStart >= 0) {
            text = Theme.clockText(ev.frameStart, fps)
            if (ev.frameEnd > ev.frameStart)
                text += " · " + root.durationText(ev.frameEnd - ev.frameStart, fps)
        }
        const state = String(ev.state || "")
        if (state === "sans trajet")
            text += " · " + qsTr("sans trajet")
        else if (state === "partiel") {
            const end = ev.trackEndFrame
            text += " · " + (fps > 0 && end >= 0 ? qsTr("trajet jusqu'à %1").arg(Theme.clockText(end, fps))
                                                 : qsTr("trajet partiel"))
        }
        return text
    }
    // La plus récente en tête : le retour d'un instant posé reste visible.
    readonly property var sortedEvents: {
        const rows = (Data.selectedFishEvents || []).slice()
        rows.sort(function(a, b) { return b.frameStart - a.frameStart })
        return rows
    }

    // ── Touche dessinée dans une puce ────────────────────────────────────
    component Keycap: Rectangle {
        id: keycap
        property string letter: ""
        property bool onAccent: false
        visible: keycap.letter.length > 0
        implicitWidth: Math.max(Theme.s5 - 2, keyText.implicitWidth + Theme.s2 + 2)
        implicitHeight: Theme.s5 - 2
        radius: Theme.measureKeycapRadius
        color: "transparent"
        border.width: 1
        border.color: keycap.onAccent ? Qt.rgba(1, 1, 1, 0.45) : Theme.border2
        Text {
            id: keyText
            anchors.centerIn: parent
            text: keycap.letter
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzSm
            color: keycap.onAccent ? Theme.textOnAccent : Theme.textMuted
        }
    }

    // ── Une puce : repère, libellé, touche ───────────────────────────────
    // Le libellé passe à la ligne plutôt que d'être coupé (fiche à 240 px).
    component EventChip: Rectangle {
        id: chip
        property string label: ""
        property string keyLetter: ""
        property int markKind: 0          // 0 point, 1 barre, 2 aucun
        // Pastille du type (pictogramme et couleur du catalogue).
        property string icon: ""
        property color tint: Theme.textMuted
        property bool live: false         // suivi en cours : bouton d'arrêt
        property bool actionable: true
        property string tip: ""
        property real maxWidth: 0
        signal clicked()
        readonly property real _pad: Theme.s2 + 2
        readonly property real _fixed: chip._pad * 2
            + (mark.visible ? mark.width + Theme.s2 : 0)
            + (cap.visible ? cap.implicitWidth + Theme.s2 : 0)
        readonly property real _natural: chip._fixed + chipText.implicitWidth
        implicitWidth: chip.maxWidth > 0 ? Math.min(chip._natural, chip.maxWidth) : chip._natural
        implicitHeight: Math.max(Theme.controlH, chipText.height + Theme.s2)
        radius: Theme.radiusSm
        color: chip.live ? (chipMouse.containsMouse ? Theme.accentHover : Theme.accent)
            : (chipMouse.pressed && chip.actionable ? Theme.accentSoft
            : (chipMouse.containsMouse && chip.actionable ? Theme.surfaceHover : "transparent"))
        border.width: 1
        border.color: chip.live ? Theme.accent : Theme.border2
        opacity: chip.actionable ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: Theme.motionFast } }
        Accessible.role: Accessible.Button
        Accessible.name: chip.label
        Item {
            id: mark
            visible: chip.markKind !== 2
            x: chip._pad
            width: Theme.s4
            height: parent.height
            EventSymbol {
                anchors.centerIn: parent
                visible: !chip.live
                width: parent.width
                height: parent.width
                icon: chip.icon
                tint: chip.tint
            }
            // Suivi en cours : le carré d'arrêt, qui bat.
            Rectangle {
                id: stopSquare
                anchors.centerIn: parent
                visible: chip.live
                width: parent.width
                height: Theme.s2 + 2
                radius: 2
                color: Theme.textOnAccent
                SequentialAnimation on opacity {
                    running: stopSquare.visible
                    loops: Animation.Infinite
                    NumberAnimation { from: 1; to: 0.25; duration: Theme.motionSlow * 2; easing.type: Easing.InOutSine }
                    NumberAnimation { from: 0.25; to: 1; duration: Theme.motionSlow * 2; easing.type: Easing.InOutSine }
                }
            }
        }
        Text {
            id: chipText
            objectName: "eventChipLabel"
            x: chip._pad + (mark.visible ? mark.width + Theme.s2 : 0)
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, chip.width - chip._fixed)
            text: chip.label
            wrapMode: Text.Wrap
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzMd
            font.weight: chip.live ? Font.DemiBold : Font.Normal
            color: chip.live ? Theme.textOnAccent : Theme.text
        }
        Keycap {
            id: cap
            anchors.right: parent.right
            anchors.rightMargin: chip._pad
            anchors.verticalCenter: parent.verticalCenter
            letter: chip.keyLetter
            onAccent: chip.live
        }
        MouseArea {
            id: chipMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: chip.actionable ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: if (chip.actionable) chip.clicked()
        }
        ToolTip.visible: chipMouse.containsMouse && chip.tip.length > 0
        ToolTip.delay: 500
        ToolTip.text: chip.tip
    }

    // Bouton carré d'une ligne de puces : « + » (nouveau type) ou la croix
    // « Abandonner le suivi ».
    component SquareChip: Rectangle {
        id: square
        property string glyph: "plus"
        property string tip: ""
        signal clicked()
        implicitWidth: Theme.controlH
        implicitHeight: Theme.controlH
        radius: Theme.radiusSm
        color: squareMouse.containsMouse ? Theme.surfaceHover : "transparent"
        border.width: 1
        border.color: Theme.border2
        Behavior on color { ColorAnimation { duration: Theme.motionFast } }
        Accessible.role: Accessible.Button
        Accessible.name: square.tip
        SessionBar.Glyph {
            anchors.centerIn: parent
            width: Theme.s4
            height: Theme.s4
            name: square.glyph
            weight: 2
            tint: Theme.text
        }
        MouseArea {
            id: squareMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: square.clicked()
        }
        ToolTip.visible: squareMouse.containsMouse && square.tip.length > 0
        ToolTip.delay: 500
        ToolTip.text: square.tip
    }

    // « + » : le champ s'ouvre par-dessus la ligne de puces, sans rien
    // déplacer ; un nom, Entrée, et le type existe avec une lettre libre.
    component NewTypeField: AppTextField {
        id: newName
        property string scope: "instant"
        objectName: "newEventTypeField"
        visible: root.newTypeScope === newName.scope
        z: 2
        implicitHeight: Theme.controlH
        font.pixelSize: Theme.fzMd
        placeholderText: qsTr("Nom du type")
        onVisibleChanged: if (visible) { text = ""; forceActiveFocus() }
        onActiveFocusChanged: if (!activeFocus && visible) root.newTypeScope = ""
        Keys.onReturnPressed: newName.create()
        Keys.onEnterPressed: newName.create()
        Keys.onEscapePressed: root.newTypeScope = ""
        function create() {
            if (text.trim().length === 0)
                return
            if (Data.createEventTypeQuick(text, newName.scope).length > 0)
                root.newTypeScope = ""
        }
    }

    component GestureLabel: Text {
        Layout.fillWidth: true
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fzSm
        font.weight: Font.DemiBold
        color: Theme.textMuted
        wrapMode: Text.WordWrap
    }

    ColumnLayout {
        id: gestures
        Layout.fillWidth: true
        spacing: Theme.s1

        // 1. Marquer un instant
        ColumnLayout {
            objectName: "gestureInstant"
            Layout.fillWidth: true
            spacing: Theme.s1
            GestureLabel { text: qsTr("Marquer un instant") }
            Item {
                Layout.fillWidth: true
                implicitHeight: instantFlow.implicitHeight
                Flow {
                    id: instantFlow
                    width: parent.width
                    spacing: Theme.s2
                    Repeater {
                        model: Data.pointEventTypes
                        delegate: EventChip {
                            required property var modelData
                            objectName: "instantChip_" + modelData.key
                            label: modelData.label
                            keyLetter: modelData.shortcut
                            markKind: 0
                            icon: modelData.icon
                            tint: modelData.color
                            maxWidth: instantFlow.width
                            actionable: root.ready && root.followState !== "calcul"
                            tip: root.ready ? "" : root.reason
                            onClicked: root.markInstant(modelData.key)
                        }
                    }
                    SquareChip {
                        objectName: "addInstantTypeChip"
                        tip: qsTr("Nouveau type d'événement")
                        onClicked: root.newTypeScope = "instant"
                    }
                }
                NewTypeField {
                    scope: "instant"
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                }
            }
        }

        // 2. Suivre : la durée et le trajet d'un même geste
        ColumnLayout {
            objectName: "gestureFollow"
            Layout.fillWidth: true
            Layout.topMargin: Theme.s2
            spacing: Theme.s1
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.s2
                GestureLabel { text: qsTr("Suivre") }
                Text {
                    objectName: "followElapsed"
                    visible: root.followOpen && text.length > 0
                    text: root.elapsedText
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzSm
                    font.weight: Font.DemiBold
                    font.features: { "tnum": 1 }
                    color: Theme.accentText
                }
            }
            Item {
                Layout.fillWidth: true
                implicitHeight: followFlow.implicitHeight
                Flow {
                    id: followFlow
                    width: parent.width
                    spacing: Theme.s2
                    Repeater {
                        model: Data.durationEventTypes
                        // La puce et, pendant son suivi, la place de la croix
                        // « Abandonner » juste après elle.
                        delegate: Item {
                            id: followSlot
                            required property var modelData
                            readonly property bool isLive: root.followOpen && root.followKey === modelData.key
                            readonly property real crossX: x + followChip.width + Theme.s2
                            implicitWidth: followChip.width + (isLive ? Theme.s2 + Theme.controlH : 0)
                            implicitHeight: followChip.height
                            Binding {
                                target: followAbandon
                                property: "slot"
                                value: followSlot
                                when: followSlot.isLive
                            }
                            EventChip {
                                id: followChip
                                objectName: "followChip_" + followSlot.modelData.key
                                label: followSlot.modelData.label
                                keyLetter: followSlot.modelData.shortcut
                                markKind: 1
                                icon: followSlot.modelData.icon
                                tint: followSlot.modelData.color
                                live: followSlot.isLive
                                maxWidth: followFlow.width - (root.followOpen ? Theme.controlH + Theme.s2 : 0)
                                actionable: followSlot.isLive || (root.ready && root.followState.length === 0
                                                                  && !root.ficheDirty)
                                tip: followSlot.isLive ? qsTr("Arrêter le suivi à l'image affichée")
                                    : (!root.ready ? root.reason
                                    : (root.ficheDirty ? qsTr("Enregistrez ou annulez d'abord la modification.") : ""))
                                onClicked: root.toggleFollow(followSlot.modelData.key)
                            }
                        }
                    }
                    SquareChip {
                        objectName: "addFollowTypeChip"
                        visible: root.followState.length === 0
                        opacity: root.ficheDirty ? 0.45 : 1
                        tip: qsTr("Nouveau type d'événement")
                        onClicked: root.newTypeScope = "interval"
                    }
                }
                SquareChip {
                    id: followAbandon
                    objectName: "followAbandonButton"
                    // La puce du suivi ouvert (posée par elle) : la croix la suit.
                    property Item slot: null
                    visible: root.followOpen && slot !== null
                    x: slot !== null ? slot.crossX : 0
                    y: slot !== null ? slot.y : 0
                    glyph: "close"
                    tip: qsTr("Abandonner le suivi")
                    onClicked: Fish.cancelGrazingAnalysis()
                }
                NewTypeField {
                    scope: "interval"
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                }
            }
            Text {
                objectName: "followAlert"
                Layout.fillWidth: true
                Layout.topMargin: Theme.s1
                visible: root.followFailed && text.length > 0
                text: root.followFailure
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                color: Theme.warn
                wrapMode: Text.WordWrap
            }
        }
    }

    // ── La liste datée ───────────────────────────────────────────────────
    Rectangle {
        id: listRule
        Layout.fillWidth: true
        Layout.topMargin: Theme.s3
        Layout.bottomMargin: Theme.s1
        Layout.preferredHeight: 1
        visible: eventList.count > 0 || root.removedShown
        color: Theme.border2
    }
    Item {
        id: undoLine
        objectName: "fishEventUndoLine"
        Layout.fillWidth: true
        visible: root.removedShown
        implicitHeight: visible ? Theme.measureEventRowH : 0
        Row {
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.s2
            Text {
                text: qsTr("Retiré")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
            }
            Text {
                objectName: "fishEventUndo"
                text: qsTr("Annuler")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.accentText
                Accessible.role: Accessible.Button
                Accessible.name: text
                MouseArea {
                    anchors.fill: parent
                    anchors.margins: -Theme.s1
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.restoreEvent()
                }
            }
        }
    }
    ListView {
        id: eventList
        objectName: "fishEventList"
        Layout.fillWidth: true
        Layout.preferredHeight: root.listRoom >= 0 ? Math.min(contentHeight, root.listRoom) : contentHeight
        visible: count > 0
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height + 0.5
        model: root.sortedEvents
        ScrollBar.vertical: ScrollBar { objectName: "fishEventScrollBar"; policy: ScrollBar.AsNeeded }
        delegate: Rectangle {
            id: line
            required property var modelData
            objectName: "fishEventRow"
            readonly property bool interval: modelData.scope === "interval"
            // Le temps passe sous le nom quand les deux ne tiennent pas côte
            // à côte : rien n'est coupé.
            readonly property real _side: Theme.s2 + Theme.s4 + Theme.s2 + Theme.s6 + Theme.s2
            readonly property bool stacked: line._side + nameText.implicitWidth + Theme.s2
                + timeText.implicitWidth > line.width
            width: ListView.view.width
            implicitHeight: Math.max(Theme.measureEventRowH, rowGrid.implicitHeight + Theme.s2)
            height: implicitHeight
            radius: Theme.radiusSm
            color: rowHover.hovered ? Theme.surfaceHover : "transparent"
            Behavior on color { ColorAnimation { duration: Theme.motionFast } }
            HoverHandler { id: rowHover }
            MouseArea {
                anchors.fill: parent
                cursorShape: line.modelData.frameStart >= 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: Data.seekFishEvent(line.modelData.frameStart)
            }
            Item {
                id: rowMark
                x: Theme.s1
                width: Theme.s4
                height: Theme.measureEventRowH
                // Le trajet nu n'est pas un type : il garde son trait neutre.
                readonly property bool typed: String(line.modelData.icon || "").length > 0
                Rectangle {
                    anchors.centerIn: parent
                    visible: !rowMark.typed
                    width: Theme.s3 + 2
                    height: Theme.s1
                    radius: height / 2
                    color: Theme.textMuted
                }
                EventSymbol {
                    objectName: "fishEventSymbol"
                    anchors.centerIn: parent
                    visible: rowMark.typed
                    width: parent.width
                    height: parent.width
                    icon: line.modelData.icon || ""
                    tint: line.modelData.color || Theme.textMuted
                }
            }
            GridLayout {
                id: rowGrid
                x: rowMark.x + rowMark.width + Theme.s2
                width: line.width - x - Theme.s6 - Theme.s2
                anchors.verticalCenter: parent.verticalCenter
                columns: line.stacked ? 1 : 2
                columnSpacing: Theme.s2
                rowSpacing: 0
                Text {
                    id: nameText
                    objectName: "fishEventName"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: line.modelData.label
                    wrapMode: Text.Wrap
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    color: Theme.text
                }
                Text {
                    id: timeText
                    objectName: "fishEventTime"
                    Layout.fillWidth: line.stacked
                    Layout.minimumWidth: 0
                    text: root.timeText(line.modelData)
                    wrapMode: line.stacked ? Text.WordWrap : Text.NoWrap
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzSm
                    font.features: { "tnum": 1 }
                    color: String(line.modelData.state || "") === "sans trajet"
                        || String(line.modelData.state || "") === "partiel" ? Theme.warn : Theme.textMuted
                }
            }
            // La croix n'apparaît qu'au survol : la liste reste calme.
            Rectangle {
                objectName: "fishEventRemove"
                visible: rowHover.hovered
                anchors.right: parent.right
                anchors.rightMargin: Theme.s1
                y: (Theme.measureEventRowH - height) / 2
                width: Theme.s6
                height: Theme.s6
                radius: Theme.radiusSm
                color: crossMouse.containsMouse ? Theme.surfaceActive : "transparent"
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Retirer")
                SessionBar.Glyph {
                    anchors.centerIn: parent
                    width: Theme.s4
                    height: Theme.s4
                    name: "close"
                    weight: 2
                    tint: Theme.textMuted
                }
                MouseArea {
                    id: crossMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.removeEvent(line.modelData.eventId, line.modelData.kind)
                }
                ToolTip.visible: crossMouse.containsMouse
                ToolTip.delay: 500
                ToolTip.text: qsTr("Retirer")
            }
        }
    }
}
