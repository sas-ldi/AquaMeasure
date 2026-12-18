import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

ColumnLayout {
    id: root

    required property string sideLabel
    required property string videoPath
    required property int    frameCount
    required property double fps
    required property int    currentFrame
    required property int    inFrame
    required property int    outFrame
    required property int    pinFrame
    required property bool   playing
    required property real   detectWindowS

    property bool  roiDrawEnabled: false
    property var   flashRoi: []
    property int   videoWidth: 0
    property int   videoHeight: 0

    property bool active: false

    signal seek(int frame)
    signal stepBy(int delta)
    signal togglePlay()
    signal inChanged(int frame)
    signal outChanged(int frame)
    signal pinChanged(int frame)
    signal detectWindowChanged(real seconds)
    signal flashRoiEdited(var roi)
    signal activated()
    // Saisie « aller à » validée (Entrée) ou annulée (Échap) : la page reprend
    // le focus pour que Espace et les flèches pilotent de nouveau le lecteur.
    signal gotoClosed()

    readonly property bool gotoEditing: gotoField.editing
    property bool _resumeAfterScrub: false

    spacing: Theme.s3
    width:  parent ? parent.width : implicitWidth
    height: parent ? parent.height : implicitHeight

    readonly property int timelineFrame: playing ? player.playheadFrame : currentFrame
    readonly property int _outBound: outFrame > 0 ? outFrame : Math.max(0, frameCount - 1)

    function jumpTo(f) {
        player.jumpToFrame(f)
        root.seek(f)
    }

    function stepOneFrame(delta) {
        if (root.playing)
            root.togglePlay()
        const f = Math.max(0, Math.min(root.frameCount - 1, root.timelineFrame + delta))
        player.jumpToFrame(f)
        root.stepBy(delta)
    }

    // Lit une image (« 1204 », numérotée comme le compteur, à partir de 0) ou
    // un temps (« 0:40.13 », « 00:40 », « 1:02:03.5 », « 40.1s », « 40,1 s »).
    // Rend l'image bornée à la vidéo, ou -1 si le texte n'est pas reconnu.
    function parseGoto(text, fps, frameCount) {
        if (!(frameCount > 0))
            return -1
        const rate = fps > 0 ? fps : 30.0
        const s = String(text === undefined || text === null ? "" : text)
            .trim().toLowerCase().replace(/,/g, ".").replace(/\s+/g, "")
        if (s.length === 0)
            return -1
        let m = null
        let frame = -1
        if ((m = s.match(/^(?:#|f|img|image)?(\d+)$/)))
            frame = parseInt(m[1], 10)
        else if ((m = s.match(/^(\d+(?:\.\d+)?|\.\d+)s$/)))
            frame = Math.round(parseFloat(m[1]) * rate)
        else if ((m = s.match(/^(\d+):([0-5]?\d(?:\.\d+)?)$/)))
            frame = Math.round((parseInt(m[1], 10) * 60 + parseFloat(m[2])) * rate)
        else if ((m = s.match(/^(\d+):([0-5]?\d):([0-5]?\d(?:\.\d+)?)$/)))
            frame = Math.round((parseInt(m[1], 10) * 3600 + parseInt(m[2], 10) * 60
                                + parseFloat(m[3])) * rate)
        else if ((m = s.match(/^(\d+\.\d+)$/)))
            frame = Math.round(parseFloat(m[1]) * rate)
        if (!isFinite(frame) || frame < 0)
            return -1
        return Math.max(0, Math.min(frameCount - 1, frame))
    }

    function beginGoto() {
        if (root.frameCount <= 0)
            return
        gotoField.invalid = false
        gotoField.editing = true
        gotoInput.text = String(root.timelineFrame >= 0 ? root.timelineFrame : 0)
        gotoInput.selectAll()
        gotoInput.forceActiveFocus()
    }

    function commitGoto(text) {
        const f = root.parseGoto(text, root.fps, root.frameCount)
        if (f < 0) {
            gotoField.invalid = true
            return false
        }
        gotoField.invalid = false
        gotoField.editing = false
        gotoInput.focus = false
        if (root.playing)
            root.togglePlay()
        root.jumpTo(f)
        root.gotoClosed()
        return true
    }

    function cancelGoto(restoreFocus) {
        if (!gotoField.editing)
            return
        gotoField.invalid = false
        gotoField.editing = false
        if (restoreFocus !== false) {
            gotoInput.focus = false
            root.gotoClosed()
        }
    }

    TapHandler {
        acceptedButtons: Qt.LeftButton
        onTapped: root.activated()
    }

    // Place laissée à la vidéo ; le cadre y prend le format de la vidéo,
    // centré : plus de bandes grises à l'intérieur du cadre. La place
    // elle-même est transparente.
    Rectangle {
        id: videoSlot
        objectName: "syncVideoSlot"
        color: "transparent"
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 180

        readonly property real videoRatio: root.videoWidth > 0 && root.videoHeight > 0
            ? root.videoWidth / root.videoHeight : 16 / 9

        Rectangle {
            id: videoFrame
            objectName: "syncVideoFrame"
            anchors.centerIn: parent
            width: Math.min(parent.width, parent.height * videoSlot.videoRatio)
            height: Math.min(parent.height, parent.width / videoSlot.videoRatio)
            color: Theme.video
            radius: Theme.radiusSm
            clip: true
            border.color: root.active
                ? Theme.accentText
                : (playing ? Theme.accentText : Theme.border)
            border.width: root.active ? 2 : (playing ? 2 : 1)
            Behavior on border.color { ColorAnimation { duration: Theme.motionBase } }

            SyncVideoPlayer {
                id: player
                anchors.fill: parent
                anchors.margins: 1
                videoPath: root.videoPath
                fps: root.fps
                frameCount: root.frameCount
                frame: root.currentFrame
                inFrame: root.inFrame
                outFrame: root._outBound
                playing: root.playing
                onFrameSyncRequested: (f) => root.seek(f)
            }

            FlashRoiOverlay {
                id: flashRoi
                anchors.fill: parent
                anchors.margins: 1
                z: 5
                drawEnabled: root.roiDrawEnabled
                frameWidth: root.videoWidth
                frameHeight: root.videoHeight
                roi: root.flashRoi
                onRoiEdited: (r) => root.flashRoiEdited(r)
            }

            Text {
                anchors.centerIn: parent
                visible: frameCount > 0 && player.loading
                text: qsTr("Chargement vidéo…")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                color: Theme.textDim
            }

            Text {
                anchors.centerIn: parent
                visible: frameCount <= 0 || player.hasError
                text: frameCount <= 0
                    ? qsTr("Vidéo illisible\n(chemin / fichier verrouillé)")
                    : qsTr("Lecture impossible\n(vérifiez le fichier MP4)")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                color: Theme.textDim
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                width: parent.width - Theme.spaceLg
            }

            Rectangle {
                x: Theme.s2
                y: Theme.s2
                width: badgeLabel.implicitWidth + Theme.s4
                height: badgeLabel.implicitHeight + Theme.s1 * 2
                radius: Theme.radiusSm
                color: Qt.rgba(0.01, 0.03, 0.05, 0.6)
                Text {
                    id: badgeLabel
                    objectName: "syncSideBadge"
                    anchors.centerIn: parent
                    text: root.sideLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzSm
                    font.weight: Font.DemiBold
                    color: Theme.text
                }
            }
        }
    }

    SectionSurface {
        padding: 8
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s2

            TransportIconButton {
                glyphKind: TransportGlyph.Rewind
                enabled: root.frameCount > 0
                tooltipText: qsTr("Retour au début (Origine)")
                onClicked: jumpTo(0)
            }

            TransportIconButton {
                glyphKind: TransportGlyph.StepBack
                enabled: root.frameCount > 0 && root.timelineFrame > 0
                tooltipText: qsTr("Image précédente (←)")
                onClicked: root.stepOneFrame(-1)
            }

            TransportIconButton {
                glyphKind: root.playing ? TransportGlyph.Pause : TransportGlyph.Play
                primary: true
                enabled: root.frameCount > 0
                tooltipText: root.playing ? qsTr("Pause (Espace)") : qsTr("Lecture (Espace)")
                onClicked: root.togglePlay()
            }

            TransportIconButton {
                glyphKind: TransportGlyph.StepForward
                enabled: root.frameCount > 0 && root.timelineFrame < root.frameCount - 1
                tooltipText: qsTr("Image suivante (→)")
                onClicked: root.stepOneFrame(1)
            }

            Rectangle {
                width: 1
                height: Theme.sz(22)
                color: Theme.border
                Layout.alignment: Qt.AlignVCenter
            }

            // Compteur d'image cliquable : un clic ou Ctrl+G ouvre la saisie.
            Item {
                id: gotoField
                objectName: "frameGotoField"
                property bool editing: false
                property bool invalid: false
                readonly property int editWidth: Theme.sz(156)
                Layout.alignment: Qt.AlignVCenter
                implicitHeight: Theme.sz(28)
                implicitWidth: editing ? editWidth : gotoLabel.implicitWidth + 2 * Theme.s2
                Behavior on implicitWidth { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }

                Rectangle {
                    anchors.fill: parent
                    radius: Theme.radiusSm
                    color: gotoField.editing
                        ? Theme.bg
                        : (gotoMa.containsMouse ? Theme.surfaceHover : Theme.panel2)
                    border.width: 1
                    border.color: gotoField.invalid
                        ? Theme.danger
                        : (gotoField.editing
                            ? Theme.accentText
                            : (gotoMa.containsMouse ? Theme.border2 : Theme.border))
                    Behavior on color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                    Behavior on border.color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                }

                Row {
                    id: gotoLabel
                    objectName: "frameGotoLabel"
                    anchors.centerIn: parent
                    spacing: Theme.s1
                    visible: !gotoField.editing
                    Text {
                        text: qsTr("Image")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzSm
                        color: Theme.textDim
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        objectName: "frameGotoValue"
                        text: String(root.timelineFrame >= 0 ? root.timelineFrame : 0)
                        font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                        font.pixelSize: Theme.fzSm
                        color: Theme.text
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    // Lot S3 : « Image N / M » quitte l'image (il recouvrait
                    // l'horodatage incrusté par la caméra) ; le total rejoint
                    // le numéro, dans la barre de lecture.
                    Text {
                        objectName: "syncFrameCounter"
                        text: qsTr("/ %1").arg(Math.max(1, root.frameCount))
                        font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                        font.pixelSize: Theme.fzSm
                        color: Theme.textDim
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }

                TextInput {
                    id: gotoInput
                    objectName: "frameGotoInput"
                    anchors.fill: parent
                    leftPadding: Theme.s2
                    rightPadding: Theme.s2
                    verticalAlignment: TextInput.AlignVCenter
                    visible: gotoField.editing
                    clip: true
                    selectByMouse: true
                    color: Theme.text
                    selectionColor: Theme.accent
                    selectedTextColor: Theme.text
                    font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                    font.pixelSize: Theme.fzSm
                    onTextEdited: gotoField.invalid = false
                    Keys.onReturnPressed: (event) => { root.commitGoto(text); event.accepted = true }
                    Keys.onEnterPressed:  (event) => { root.commitGoto(text); event.accepted = true }
                    Keys.onEscapePressed: (event) => { root.cancelGoto(); event.accepted = true }
                    // Un clic ailleurs ferme la saisie sans reprendre le focus.
                    onActiveFocusChanged: {
                        if (!activeFocus && gotoField.editing)
                            root.cancelGoto(false)
                    }

                    Text {
                        anchors.fill: parent
                        leftPadding: Theme.s2
                        verticalAlignment: Text.AlignVCenter
                        visible: gotoInput.text.length === 0
                        text: qsTr("1204 ou 0:40.13")
                        font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                        font.pixelSize: Theme.fzSm
                        color: Theme.textDim
                    }
                }

                MouseArea {
                    id: gotoMa
                    anchors.fill: parent
                    enabled: !gotoField.editing && root.frameCount > 0
                    hoverEnabled: true
                    cursorShape: Qt.IBeamCursor
                    onClicked: root.beginGoto()
                }

                // Bulle d'aide au survol, ou d'erreur sur une saisie refusée.
                Rectangle {
                    id: gotoTip
                    objectName: "frameGotoTip"
                    readonly property bool shown: gotoField.invalid
                        || (gotoMa.containsMouse && !gotoField.editing)
                    x: 0
                    y: -height - Theme.s1
                    z: 30
                    width: gotoTipText.implicitWidth + 2 * Theme.s2
                    height: gotoTipText.implicitHeight + 2 * Theme.s1
                    radius: Theme.radiusSm
                    color: Theme.elevated
                    border.width: 1
                    border.color: gotoField.invalid ? Theme.danger : Theme.border2
                    opacity: shown ? 1 : 0
                    visible: opacity > 0
                    Behavior on opacity { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }

                    Text {
                        id: gotoTipText
                        anchors.centerIn: parent
                        text: gotoField.invalid
                            ? qsTr("Format non reconnu (ex. 1204, 0:40.13, 40.1s)")
                            : qsTr("Aller à une image ou à un temps (Ctrl+G)")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzXs
                        color: gotoField.invalid ? Theme.danger : Theme.text
                    }
                }
            }

            Text {
                text: Sync.formatTimecode(root.timelineFrame >= 0 ? root.timelineFrame : 0, root.fps)
                font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                font.pixelSize: Theme.fzSm
                color: Theme.textDim
                Layout.alignment: Qt.AlignVCenter
            }

            Item { Layout.fillWidth: true }

            GhostButton {
                text: qsTr("Flash manuel")
                small: true
                requires: root.frameCount > 0 && root.timelineFrame >= 0
                disabledReason: qsTr("Aucune vidéo chargée sur cette caméra : choisissez-la dans le panneau de gauche.")
                tooltipText: qsTr("Désigne vous-même l'image où le flash apparaît sur cette caméra, quand la détection automatique se trompe.")
                onClicked: {
                    const f = root.timelineFrame >= 0 ? root.timelineFrame : 0
                    jumpTo(f)
                    root.pinChanged(f)
                }
            }
        }

        VideoTimeline {
            id: timeline
            objectName: "syncTimeline"
            Layout.fillWidth: true
            totalFrames:  Math.max(1, root.frameCount)
            currentFrame: root.timelineFrame
            inFrame:      root.inFrame
            outFrame:     root._outBound
            pinFrame:     root.pinFrame
            detectWindowS: root.detectWindowS
            fps:          root.fps
            onSeekRequested: (f) => jumpTo(f)
            // Une seule pause au début du glissement, une seule reprise au
            // relâchement : plus de pause / lecture à chaque requête d'image.
            onScrubStarted: {
                if (root.playing) {
                    root._resumeAfterScrub = true
                    root.togglePlay()
                }
            }
            onScrubFinished: (f) => {
                if (root._resumeAfterScrub) {
                    root._resumeAfterScrub = false
                    if (!root.playing)
                        root.togglePlay()
                }
            }
            onInMarkerMoved: (f) => root.inChanged(f)
            onOutMarkerMoved:(f) => root.outChanged(f)
            onFlashPinMoved: (f) => root.pinChanged(f)
            onDetectWindowChanged: (s) => root.detectWindowChanged(s)
        }
    }
}
