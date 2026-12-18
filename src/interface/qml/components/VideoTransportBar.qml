import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Barre de transport commune (Mesure / preview Données).
RowLayout {
    id: root
    property int frameIndex: 0
    property int frameCount: 0
    property double fps: 30
    property bool playing: false
    property bool showInOut: false
    property bool showJumps: true

    // Numerotation affichee. Par defaut la position dans la barre, a partir
    // de 1 ; la page Mesure y passe le numero d'image du fichier gauche (a
    // partir de 0, celui de la base et des exports) et le temps du fichier.
    property int frameNumber: frameIndex + 1
    property int lastFrameNumber: frameCount
    property string timeText: ""
    // Analyse d'une saisie « aller a » : fonction(texte) -> index ou -1.
    // Sans elle, le compteur reste un simple affichage.
    property var parseJump: null
    readonly property bool jumpEditing: jumpEditor.visible
    // Repères posés sur la barre de défilement : [{ frame: index de la barre,
    // color: couleur }]. La page Mesure y met les images où un poisson est
    // mesuré ; vide ailleurs.
    property var markers: []

    // ── Piste du poisson choisi, posée sur le curseur (page Mesure) ──────
    // Ses événements à l'échelle exacte de la barre : un trait pour un
    // instant, une barre pour un suivi. [{ id, start, end }] en index de la
    // barre (end = start pour un instant). Vide ailleurs : la barre garde sa
    // hauteur d'origine.
    property bool laneShown: false
    property var laneEvents: []
    // « N° 1 » : le numéro du poisson, le même que sur l'image et au registre.
    property string laneLabel: ""
    // Suivi ouvert : son image de départ (index de la barre), -1 sinon. Une
    // bande bleue part de là et suit le curseur, sur la piste et sur le rail.
    property int followStart: -1
    readonly property bool following: followStart >= 0
    readonly property int laneH: Theme.measureLaneH
    signal laneEventActivated(string eventId, int frame)

    // ── Calcul en cours : la ligne d'attente commune remplace le curseur ─
    // (R-ATTENTE) : elle seule dit pourquoi lecture et déplacement sont
    // indisponibles. Vide : barre normale.
    property string busyText: ""
    property real busyValue: -1
    property string busyCancelText: qsTr("Annuler")
    readonly property bool busy: busyText.length > 0
    signal busyCancelRequested()

    signal togglePlay()
    signal stepBy(int delta)
    signal seek(int frame)
    // Glissement du curseur : debut, positions survolees, relachement. Le
    // proprietaire decide de ce qui coute (image exacte, comptages...).
    signal scrubStarted()
    signal scrubbed(int frame)
    signal scrubEnded(int frame)
    // Saisie validee ou annulee : la page reprend le focus clavier.
    signal jumpEditFinished()
    signal setIn()
    signal setOut()

    function beginJumpEdit() {
        if (root.frameCount <= 0 || typeof root.parseJump !== "function")
            return
        jumpEditor.text = String(root.frameNumber)
        jumpEditor.invalid = false
        jumpEditor.visible = true
        jumpEditor.forceActiveFocus()
        jumpEditor.selectAll()
    }

    // `restoreFocus` : Entree et Echap rendent le clavier a la page ; un clic
    // ailleurs laisse le focus la ou l'utilisateur l'a mis.
    function _endJumpEdit(restoreFocus) {
        if (!jumpEditor.visible)
            return
        jumpEditor.visible = false
        jumpEditor.invalid = false
        if (restoreFocus)
            root.jumpEditFinished()
    }

    function _commitJump() {
        const index = root.parseJump(jumpEditor.text)
        if (index < 0) {
            jumpEditor.invalid = true
            return
        }
        root.seek(index)
        root._endJumpEdit(true)
    }

    spacing: width < 760 ? Theme.s1 : Theme.s3
    Layout.fillWidth: true
    implicitHeight: root.laneShown
        ? Theme.measureTransportH
        : Theme.controlH + Theme.s2

    // Saut rapide encadrant le pas a pas : recul a gauche, avance a droite.
    // Le pas se regle en survolant le bouton (voir TransportJumpButton) et
    // vaut pour les deux sens.
    TransportJumpButton {
        visible: root.showJumps
        direction: -1
        fps: root.fps
        jumpEnabled: root.frameCount > 0 && root.frameIndex > 0 && !root.busy
        onJump: function(delta) { root.stepBy(delta) }
    }
    TransportIconButton {
        glyphKind: TransportGlyph.StepBack
        enabled: root.frameCount > 0 && root.frameIndex > 0 && !root.busy
        tooltipText: qsTr("Image précédente (←)")
        onClicked: root.stepBy(-1)
    }
    TransportIconButton {
        glyphKind: root.playing ? TransportGlyph.Pause : TransportGlyph.Play
        primary: true
        objectName: "transportPlayButton"
        enabled: root.frameCount > 0 && !root.busy
        tooltipText: root.playing ? qsTr("Pause (Espace)") : qsTr("Lecture (Espace)")
        onClicked: root.togglePlay()
    }
    TransportIconButton {
        glyphKind: TransportGlyph.StepForward
        enabled: root.frameCount > 0 && root.frameIndex < root.frameCount - 1 && !root.busy
        tooltipText: qsTr("Image suivante (→)")
        onClicked: root.stepBy(1)
    }
    TransportJumpButton {
        visible: root.showJumps
        direction: 1
        fps: root.fps
        jumpEnabled: root.frameCount > 0 && root.frameIndex < root.frameCount - 1 && !root.busy
        onJump: function(delta) { root.stepBy(delta) }
    }

    Rectangle { width: 1; height: 22; color: Theme.border }

    // Compteur « Image 10330 · 05:44.33 » : un clic (ou Ctrl+G depuis la
    // page) l'ouvre en saisie. Hors saisie il ne prend jamais le focus, pour
    // ne pas voler Espace ni les fleches.
    Item {
        id: counter
        objectName: "transportFrameCounter"
        Layout.preferredWidth: Math.max(counterText.implicitWidth + 16,
            root.width < 760 ? 120 : 196)
        Layout.preferredHeight: Theme.controlH - 4

        readonly property bool editable: root.frameCount > 0
            && typeof root.parseJump === "function" && !root.busy

        Rectangle {
            anchors.fill: parent
            visible: !jumpEditor.visible
            radius: Theme.radiusSm
            color: counterMouse.containsMouse && counter.editable
                ? Theme.bgElevated : "transparent"
            border.color: counterMouse.containsMouse && counter.editable
                ? Theme.accent : (counter.editable ? Theme.border : "transparent")
            border.width: 1
            Behavior on color { ColorAnimation { duration: Theme.motionFast } }
            Behavior on border.color { ColorAnimation { duration: Theme.motionFast } }

            AppLabel {
                id: counterText
                objectName: "transportFrameLabel"
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left
                anchors.leftMargin: 8
                text: root.frameCount > 0
                    ? (root.width < 760 ? "%1  %2" : qsTr("Image %1  %2"))
                        .arg(root.frameNumber).arg(root.timeText)
                    : "-"
                color: Theme.text
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fzSm
            }

            MouseArea {
                id: counterMouse
                anchors.fill: parent
                hoverEnabled: true
                enabled: counter.editable
                cursorShape: Qt.IBeamCursor
                onClicked: root.beginJumpEdit()
            }

            ToolTip.visible: counterMouse.containsMouse && counter.editable
            ToolTip.delay: 500
            ToolTip.text: qsTr("Aller à une image ou à un temps (Ctrl+G) : 10330, 5:44.33, 344.3s")
        }

        TextField {
            id: jumpEditor
            objectName: "transportJumpField"
            property bool invalid: false
            anchors.fill: parent
            visible: false
            activeFocusOnTab: false
            selectByMouse: true
            font.family: Theme.monoFamily
            font.pixelSize: Theme.fzSm
            color: Theme.text
            leftPadding: 8
            rightPadding: 8
            topPadding: 0
            bottomPadding: 0
            verticalAlignment: TextInput.AlignVCenter
            placeholderText: qsTr("image ou 5:44.33")
            placeholderTextColor: Theme.textDim
            background: Rectangle {
                radius: Theme.radiusSm
                color: Theme.bgElevated
                border.color: jumpEditor.invalid ? Theme.warn : Theme.accent
                border.width: jumpEditor.invalid ? 2 : 1
                Behavior on border.color { ColorAnimation { duration: Theme.motionFast } }
            }
            onTextEdited: invalid = false
            Keys.onReturnPressed: function(event) { root._commitJump(); event.accepted = true }
            Keys.onEnterPressed: function(event) { root._commitJump(); event.accepted = true }
            Keys.onEscapePressed: function(event) { root._endJumpEdit(true); event.accepted = true }
            // Clic ailleurs : la saisie est abandonnee, sans reprendre le focus.
            onActiveFocusChanged: if (!activeFocus && visible) root._endJumpEdit(false)

            ToolTip.visible: jumpEditor.visible && jumpEditor.invalid
            ToolTip.text: qsTr("Saisie non reconnue : un numéro d'image (10330) ou un temps (5:44.33, 344.3s)")
        }
    }

    ProgressLine {
        objectName: "transportBusyLine"
        visible: root.busy
        Layout.fillWidth: true
        Layout.minimumWidth: 120
        Layout.alignment: Qt.AlignVCenter
        text: root.busyText
        value: root.busyValue
        cancelable: true
        cancelText: root.busyCancelText
        onCancelRequested: root.busyCancelRequested()
    }

    AppLabel {
        objectName: "transportLaneLabel"
        visible: root.laneShown && root.laneLabel.length > 0 && !root.busy
        Layout.alignment: Qt.AlignTop
        Layout.topMargin: Math.max(0, (root.laneH - implicitHeight) / 2)
        text: (root.following ? "● " : "") + root.laneLabel
        color: root.following ? Theme.accentText : Theme.textMuted
        font.pixelSize: Theme.fzSm
        font.weight: root.following ? Font.DemiBold : Font.Normal
    }

    Slider {
        id: scrub
        objectName: "transportScrubSlider"
        from: 0
        to: Math.max(0, root.frameCount - 1)
        value: root.frameIndex
        enabled: root.frameCount > 0
        visible: !root.busy
        focusPolicy: Qt.NoFocus
        Layout.fillWidth: true
        Layout.minimumWidth: 120
        Layout.alignment: Qt.AlignVCenter
        // La piste loge au-dessus du rail, dans la barre elle-même.
        topPadding: root.laneShown ? root.laneH + Theme.s1 : 0

        // Position d'une image sur le rail : la même pour les repères, la
        // piste et la bande du suivi.
        function frameX(frame) {
            const f = Math.max(0, Math.min(1, Number(frame) / Math.max(1, root.frameCount - 1)))
            return scrub.leftPadding + markerLayer.handleW / 2 + f * markerLayer.span
        }

        Item {
            id: lane
            objectName: "transportLane"
            visible: root.laneShown && root.frameCount > 0
            x: 0
            y: 0
            width: parent.width
            height: root.laneH
            readonly property int count: laneRepeater.count

            // Suivi ouvert : bande bleue du départ au curseur, sur la piste…
            Rectangle {
                objectName: "transportFollowBand"
                visible: root.following
                readonly property real x0: scrub.frameX(Math.min(root.followStart, root.frameIndex))
                readonly property real x1: scrub.frameX(Math.max(root.followStart, root.frameIndex))
                x: x0
                width: Math.max(2, x1 - x0)
                y: 0
                height: lane.height
                radius: 2
                color: Theme.accent
            }
            Repeater {
                id: laneRepeater
                model: lane.visible ? root.laneEvents : []
                delegate: Item {
                    id: laneEvent
                    required property var modelData
                    objectName: "transportLaneEvent"
                    readonly property bool span: Number(modelData.end) > Number(modelData.start)
                    readonly property real x0: scrub.frameX(modelData.start)
                    x: x0 - (span ? 0 : width / 2)
                    width: span ? Math.max(Theme.s1, scrub.frameX(modelData.end) - x0) : Theme.s2
                    height: lane.height
                    z: span ? 1 : 2
                    Rectangle {
                        // Barre = suivi, trait = instant : deux formes, pas
                        // de couleur par type.
                        anchors.centerIn: parent
                        width: laneEvent.span ? parent.width : 2
                        height: laneEvent.span ? Theme.s1 + 2 : parent.height
                        radius: laneEvent.span ? height / 2 : 1
                        color: laneEvent.span
                            ? (laneMouse.containsMouse ? Theme.textMuted : Theme.textDim)
                            : Theme.text
                    }
                    MouseArea {
                        id: laneMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.laneEventActivated(String(laneEvent.modelData.id || ""),
                                                           Number(laneEvent.modelData.start))
                    }
                }
            }
        }
        // … et sur le rail.
        Rectangle {
            objectName: "transportFollowRail"
            visible: root.following && root.laneShown
            readonly property real x0: scrub.frameX(Math.min(root.followStart, root.frameIndex))
            x: x0
            width: Math.max(2, scrub.frameX(Math.max(root.followStart, root.frameIndex)) - x0)
            height: Theme.s1
            radius: height / 2
            y: scrub.topPadding + (scrub.availableHeight - height) / 2
            color: Theme.accent
        }
        onMoved: {
            if (pressed)
                root.scrubbed(Math.round(value))
            else
                root.seek(Math.round(value))
        }
        onPressedChanged: {
            if (pressed) {
                root.scrubStarted()
                root.scrubbed(Math.round(scrub.value))
            } else {
                root.scrubEnded(Math.round(scrub.value))
            }
        }

        // Repères : un trait coloré qui dépasse de la rainure, sous la
        // poignée, à la position exacte de l'image dans la barre.
        Item {
            id: markerLayer
            objectName: "transportMarkers"
            anchors.fill: parent
            readonly property real handleW: scrub.handle ? scrub.handle.width : 0
            readonly property real span: Math.max(0, scrub.availableWidth - handleW)
            readonly property int count: markerRepeater.count
            Repeater {
                id: markerRepeater
                model: root.frameCount > 0 ? root.markers : []
                delegate: Rectangle {
                    required property var modelData
                    objectName: "transportMarker"
                    readonly property real fraction: Math.max(0, Math.min(1,
                        Number(modelData.frame) / Math.max(1, root.frameCount - 1)))
                    width: 3
                    height: 16
                    radius: 1.5
                    x: scrub.frameX(modelData.frame) - width / 2
                    y: scrub.topPadding + (scrub.availableHeight - height) / 2
                    color: modelData.color || Theme.textDim
                }
            }
        }
    }

    AppLabel {
        objectName: "transportLastFrameLabel"
        visible: root.frameCount > 0 && !root.busy
        text: qsTr("/ %1").arg(root.lastFrameNumber)
        color: Theme.textMuted
        font.family: Theme.monoFamily
        font.pixelSize: Theme.fzSm
    }

    // showInOut n'est activé par aucun appelant : les signaux setIn/setOut
    // n'étaient donc branchés nulle part. Conservés pour la découpe (Sync),
    // mais avec une infobulle explicite si la barre est réutilisée.
    RowLayout {
        visible: root.showInOut
        spacing: Theme.s2
        RibbonButton {
            text: qsTr("Début")
            small: true
            infoText: qsTr("Marque le début de la découpe à l'image affichée")
            onClicked: root.setIn()
        }
        RibbonButton {
            text: qsTr("Fin")
            small: true
            infoText: qsTr("Marque la fin de la découpe à l'image affichée")
            onClicked: root.setOut()
        }
    }
}
