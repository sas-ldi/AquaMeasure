import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Column {
    id: root

    property int totalFrames: 1
    property int currentFrame: 0
    property int inFrame: 0
    property int outFrame: 0
    property int pinFrame: 0
    property real detectWindowS: 5.0
    property double fps: 30.0

    // Marqueurs ponctuels (bouchées) posés sur la piste travaillée, en index
    // timeline : [{ eventId, frame, symbol, color, label }]. Vide par défaut,
    // la barre reste alors exactement celle d'avant.
    property var eventMarkers: []
    property int eventRangeStart: -1
    property int eventRangeEnd: -1

    signal eventMarkerActivated(string eventId, int frame)
    signal seekRequested(int frame)
    signal inMarkerMoved(int frame)
    signal outMarkerMoved(int frame)
    signal flashPinMoved(int frame)
    signal detectWindowChanged(real seconds)
    // Encadrent tout glissement qui déplace l'image (défilement, poignée In,
    // Out ou flash) : le panneau met la lecture en pause au début et la
    // relance à la fin, au lieu d'un pause / lecture à chaque requête.
    signal scrubStarted()
    signal scrubFinished(int frame)

    readonly property int handleHalf: 10
    // Piste visible fine, zone de prise haute : la barre de 4 px se ratait.
    readonly property int trackThickness: 10
    readonly property int scrubHitHeight: 36
    // Largeur saisissable d'une poignée : au-delà, le clic va au défilement.
    readonly property int grabWidth: 10
    readonly property int playheadDiameter: 14
    // Au plus une requête d'image par intervalle pendant un glissement : la
    // dernière position gagne, l'image exacte part au relâchement.
    property int seekIntervalMs: 60
    readonly property bool scrubbing: _drag === 4
    readonly property int shownFrame: scrubbing ? _scrubFrame : currentFrame
    // Survol de toute la zone, poignées comprises : un HoverHandler sur le
    // parent voit le pointeur même quand une poignée le survole.
    readonly property bool hovering: railHover.hovered
    readonly property int hoverFrame: hovering
        ? xToFrame(railHover.point.position.x - bar.x) : -1
    readonly property int _outBound: outFrame > 0 ? outFrame : Math.max(0, totalFrames - 1)
    readonly property int _maxF: Math.max(0, totalFrames - 1)
    readonly property int _halfFrames: Math.max(1, Math.round(detectWindowS * (fps > 0 ? fps : 30.0)))
    readonly property int _flashStart: Math.max(0, pinFrame - _halfFrames)
    readonly property int _flashEnd: Math.min(_maxF, pinFrame + _halfFrames)

    spacing: Theme.s2
    width: parent ? parent.width : implicitWidth
    enabled: totalFrames > 1

    function frameToX(f) {
        if (totalFrames <= 1) return 0
        return (f / (totalFrames - 1)) * bar.width
    }

    function xToFrame(x) {
        if (totalFrames <= 1) return 0
        const t = Math.max(0, Math.min(1, x / Math.max(1, bar.width)))
        return Math.round(t * (totalFrames - 1))
    }

    function clampIn(f)  { return Math.max(0, Math.min(f, _outBound)) }
    function clampOut(f) { return Math.max(inFrame, Math.min(f, totalFrames - 1)) }

    function windowSFromFrame(f) {
        const sec = Math.abs(f - pinFrame) / Math.max(fps, 1e-6)
        return Math.max(0.5, Math.min(120, sec))
    }

    function bumpWindow(delta) {
        detectWindowChanged(Math.max(0.5, Math.min(120, detectWindowS + delta)))
    }

    property int _drag: 0
    // Une poignee In/Out montre l'image de coupe pendant le glissement, puis
    // la vue revient : sinon une seule camera a bouge, l'appli signalait un
    // decalage « a valider » et le valider plantait le flash sur la poignee.
    property int _frameBeforeTrim: -1
    property int _scrubFrame: 0
    property int _pendingSeek: -1
    property int _lastSentSeek: -1

    // Même écriture que le compteur du lecteur (Sync.formatTimecode).
    function formatTime(f) {
        const rate = fps > 0 ? fps : 30.0
        const t = Math.max(0, f) / rate
        const m = Math.floor(t / 60)
        const s = t - m * 60
        return String(m).padStart(2, "0") + ":" + s.toFixed(2).padStart(5, "0")
    }

    function _sendSeek(f) {
        _lastSentSeek = f
        seekRequested(f)
    }

    function _throttledSeek(f) {
        _pendingSeek = f
        if (seekThrottle.running)
            return
        _flushSeek()
        seekThrottle.start()
    }

    function _flushSeek() {
        if (_pendingSeek < 0)
            return false
        const f = _pendingSeek
        _pendingSeek = -1
        if (f === _lastSentSeek)
            return false
        _sendSeek(f)
        return true
    }

    function _dropPendingSeek() {
        seekThrottle.stop()
        _pendingSeek = -1
    }

    Timer {
        id: seekThrottle
        interval: root.seekIntervalMs
        repeat: false
        onTriggered: {
            if (root._flushSeek())
                start()
        }
    }

    function _beginScrub(f) {
        if (_drag !== 0)
            return
        scrubStarted()
        _drag = 4
        _scrubFrame = f
        _lastSentSeek = -1
        _dropPendingSeek()
        _throttledSeek(f)
    }

    function _scrubMove(f) {
        if (_drag !== 4)
            return
        _scrubFrame = f
        _throttledSeek(f)
    }

    function _endScrub(f) {
        if (_drag !== 4)
            return
        _scrubFrame = f
        _dropPendingSeek()
        if (f !== _lastSentSeek)
            _sendSeek(f)
        _drag = 0
        scrubFinished(f)
    }

    function _startTrim(kind, frame) {
        scrubStarted()
        _drag = kind
        _frameBeforeTrim = currentFrame
        _dropPendingSeek()
        _sendSeek(frame)
    }

    function _endTrim() {
        _dropPendingSeek()
        const back = _frameBeforeTrim
        if (back >= 0)
            _sendSeek(back)
        _frameBeforeTrim = -1
        _drag = 0
        scrubFinished(back >= 0 ? back : currentFrame)
    }

    function _startPin() {
        scrubStarted()
        _drag = 3
        _dropPendingSeek()
        _sendSeek(pinFrame)
    }

    function _endPin() {
        _dropPendingSeek()
        if (pinFrame !== _lastSentSeek)
            _sendSeek(pinFrame)
        _drag = 0
        scrubFinished(pinFrame)
    }

    component TrimHandle: Item {
        id: h
        property bool isIn: true
        property color accent: Theme.markIn
        property bool active: false

        width: root.grabWidth
        height: root.scrubHitHeight

        Canvas {
            id: bracket
            anchors.centerIn: parent
            width: 10
            height: 28
            opacity: h.active ? 1 : 0.72
            Behavior on opacity { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
            onPaint: {
                const ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                ctx.strokeStyle = h.accent
                ctx.lineWidth = h.active ? 2 : 1.5
                ctx.lineCap = "square"
                const pad = 1
                const top = pad
                const bot = height - pad
                const outer = h.isIn ? width - pad : pad
                const inner = h.isIn ? pad + 2 : width - pad - 2
                ctx.beginPath()
                if (h.isIn) {
                    ctx.moveTo(outer, top)
                    ctx.lineTo(inner, top)
                    ctx.lineTo(inner, bot)
                    ctx.lineTo(outer, bot)
                } else {
                    ctx.moveTo(outer, top)
                    ctx.lineTo(inner, top)
                    ctx.lineTo(inner, bot)
                    ctx.lineTo(outer, bot)
                }
                ctx.stroke()
            }
        }

        Connections {
            target: h
            function onActiveChanged() { bracket.requestPaint() }
            function onAccentChanged() { bracket.requestPaint() }
        }
    }

    component FlashPinHandle: Item {
        id: pin
        property bool active: false

        width: root.grabWidth
        height: root.scrubHitHeight

        Rectangle {
            anchors.centerIn: parent
            width: pin.active ? 3 : 2
            height: parent.height
            radius: 1
            color: Theme.markPin
            opacity: pin.active ? 1 : 0.8
            Behavior on opacity { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
        }
    }

    component FlashEdgeHandle: Item {
        id: edge
        property bool active: false

        width: root.grabWidth
        height: root.scrubHitHeight - 4

        Rectangle {
            anchors.centerIn: parent
            width: edge.active ? 2 : 1
            height: parent.height - 6
            color: Theme.markPin
            opacity: edge.active ? 0.95 : 0.55
            Behavior on opacity { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
        }
    }

    component WindowStepBtn: Rectangle {
        id: step
        property string glyph: ""

        signal clicked()

        width: Theme.sz(24)
        height: Theme.sz(24)
        radius: Theme.radiusSm
        color: stepMa.pressed
            ? Theme.surfaceActive
            : (stepMa.containsMouse ? Theme.surfaceHover : Theme.panel2)
        border.color: Theme.border
        border.width: 1

        Text {
            anchors.centerIn: parent
            text: step.glyph
            font.family: Theme.fontFamily; font.features: { "tnum": 1 }
            font.pixelSize: Theme.fzMd
            color: Theme.textMuted
        }

        MouseArea {
            id: stepMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: step.clicked()
        }
    }

    Item {
        id: trackHost
        width: parent.width
        height: 52

        Item {
            id: rail
            anchors.fill: parent
            anchors.leftMargin:   handleHalf + 2
            anchors.rightMargin:  handleHalf + 2
            anchors.topMargin:    (trackHost.height - root.scrubHitHeight) / 2
            anchors.bottomMargin: (trackHost.height - root.scrubHitHeight) / 2

            HoverHandler {
                id: railHover
                margin: handleHalf
            }

            // Zone de défilement : toute la hauteur de la prise, et une marge
            // de chaque côté pour atteindre la première et la dernière image.
            // Elle est sous les poignées, qui ne gardent que leur largeur.
            MouseArea {
                id: scrubArea
                objectName: "timelineScrubArea"
                x: bar.x - handleHalf
                y: 0
                width: bar.width + 2 * handleHalf
                height: parent.height
                z: 3
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                preventStealing: true
                function _frameAt(mx) { return xToFrame(mx - handleHalf) }
                onPressed:         (mouse) => root._beginScrub(_frameAt(mouse.x))
                onPositionChanged: (mouse) => { if (root._drag === 4) root._scrubMove(_frameAt(mouse.x)) }
                onReleased:        (mouse) => root._endScrub(_frameAt(mouse.x))
                onCanceled:        root._endScrub(root._scrubFrame)
            }

            Rectangle {
                id: bar
                objectName: "timelineTrack"
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                height: root.trackThickness
                radius: height / 2
                color: Theme.bg
                border.color: root.hovering || root.scrubbing ? Theme.textDim : Theme.border2
                border.width: 1
                Behavior on border.color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }

                Rectangle {
                    x: frameToX(_flashStart)
                    width: Math.max(2, frameToX(_flashEnd) - x)
                    anchors.verticalCenter: parent.verticalCenter
                    height: parent.height + 10
                    radius: 3
                    color: Qt.rgba(Theme.markPin.r, Theme.markPin.g, Theme.markPin.b, 0.14)
                    border.color: Qt.rgba(Theme.markPin.r, Theme.markPin.g, Theme.markPin.b, 0.35)
                    border.width: 1
                    z: 0
                }

                Rectangle {
                    x: frameToX(Math.min(inFrame, _outBound))
                    width: Math.max(4, frameToX(Math.max(inFrame, _outBound)) - x)
                    anchors.verticalCenter: parent.verticalCenter
                    height: parent.height - 2
                    radius: height / 2
                    color: Qt.rgba(Theme.markIn.r, Theme.markIn.g, Theme.markIn.b, 0.22)
                    border.width: 0
                    z: 1
                }
            }

            // Repère de survol : l'image que donnerait un clic à cet endroit.
            Rectangle {
                objectName: "timelineHoverLine"
                x: bar.x + frameToX(Math.max(0, root.hoverFrame)) - width / 2
                width: 1
                height: root.trackThickness + 12
                anchors.verticalCenter: bar.verticalCenter
                color: Theme.textMuted
                opacity: root.hoverFrame >= 0 && !root.scrubbing ? 0.7 : 0
                z: 4
                Behavior on opacity { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
            }

            // Curseur de lecture : trait et tête ronde, purement visuels (le
            // clic appartient à la zone de défilement ou aux poignées).
            Item {
                id: playhead
                objectName: "timelinePlayhead"
                x: bar.x + frameToX(root.shownFrame) - width / 2
                width: root.playheadDiameter
                height: parent.height
                z: 7

                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.verticalCenter: parent.verticalCenter
                    width: 2
                    height: root.trackThickness + 18
                    radius: 1
                    color: Theme.playhead
                    opacity: 0.9
                }

                Rectangle {
                    objectName: "timelinePlayheadKnob"
                    anchors.centerIn: parent
                    width: root.playheadDiameter
                    height: width
                    radius: width / 2
                    color: Theme.playhead
                    border.color: Theme.bg
                    border.width: 2
                    scale: root.scrubbing ? 1.15 : (root.hovering ? 1.07 : 1)
                    Behavior on scale { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                }
            }

            // Info-bulle : image et temps sous la souris, ou pendant le glissement.
            Rectangle {
                id: hoverTip
                objectName: "timelineHoverTip"
                readonly property int tipFrame: root.scrubbing ? root._scrubFrame : root.hoverFrame
                readonly property bool shown: tipFrame >= 0 && (root.scrubbing || root.hovering)
                x: Math.max(-handleHalf, Math.min(rail.width + handleHalf - width,
                    bar.x + frameToX(Math.max(0, tipFrame)) - width / 2))
                y: bar.y - height - 10
                width: tipText.implicitWidth + 2 * Theme.s2
                height: tipText.implicitHeight + Theme.s1 * 2
                radius: Theme.radiusSm
                color: Theme.elevated
                border.color: Theme.border2
                border.width: 1
                opacity: shown ? 1 : 0
                visible: opacity > 0
                z: 20
                Behavior on opacity { NumberAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }

                Text {
                    id: tipText
                    anchors.centerIn: parent
                    text: qsTr("Image %1 · %2").arg(Math.max(0, hoverTip.tipFrame))
                        .arg(root.formatTime(Math.max(0, hoverTip.tipFrame)))
                    font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                    font.pixelSize: Theme.fzXs
                    color: Theme.text
                }
            }

            // Graduation des événements ponctuels, calée sur le même rail que
            // les poignées : elle ne dessine ni rail ni curseur, la timeline
            // a déjà les siens.
            EventMarkerStrip {
                objectName: "timelineEventMarkers"
                anchors.left: bar.left
                anchors.right: bar.right
                anchors.verticalCenter: bar.verticalCenter
                height: 30
                z: 8
                visible: root.eventMarkers && root.eventMarkers.length > 0
                showBaseline: false
                barMargin: 0
                interactive: true
                frameCount: root.totalFrames
                currentFrame: root.currentFrame
                rangeStart: root.eventRangeStart
                rangeEnd: root.eventRangeEnd
                markers: root.eventMarkers
                onMarkerActivated: function(eventId, frame) {
                    root.eventMarkerActivated(eventId, frame)
                }
            }

            FlashEdgeHandle {
                x: bar.x + frameToX(_flashStart) - width / 2
                anchors.verticalCenter: bar.verticalCenter
                active: flashLoMa.containsMouse || flashLoMa.pressed || _drag === 5
                z: 9
                MouseArea {
                    id: flashLoMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.SizeHorCursor
                    preventStealing: true
                    onPressed: _drag = 5
                    onPositionChanged: (mouse) => {
                        if (_drag !== 5) return
                        const bx = mapToItem(bar, mouse.x, 0).x
                        detectWindowChanged(windowSFromFrame(xToFrame(bx)))
                    }
                    onReleased: _drag = 0
                }
            }

            FlashEdgeHandle {
                x: bar.x + frameToX(_flashEnd) - width / 2
                anchors.verticalCenter: bar.verticalCenter
                active: flashHiMa.containsMouse || flashHiMa.pressed || _drag === 6
                z: 9
                MouseArea {
                    id: flashHiMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.SizeHorCursor
                    preventStealing: true
                    onPressed: _drag = 6
                    onPositionChanged: (mouse) => {
                        if (_drag !== 6) return
                        const bx = mapToItem(bar, mouse.x, 0).x
                        detectWindowChanged(windowSFromFrame(xToFrame(bx)))
                    }
                    onReleased: _drag = 0
                }
            }

            TrimHandle {
                objectName: "timelineInHandle"
                x: bar.x + frameToX(inFrame) - width / 2
                anchors.verticalCenter: bar.verticalCenter
                isIn: true
                accent: Theme.markIn
                active: handleInMa.containsMouse || handleInMa.pressed || _drag === 1
                z: 11
                MouseArea {
                    id: handleInMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.SizeHorCursor
                    preventStealing: true
                    onPressed: _startTrim(1, inFrame)
                    onPositionChanged: (mouse) => {
                        if (_drag !== 1) return
                        const bx = mapToItem(bar, mouse.x, 0).x
                        const f  = clampIn(xToFrame(bx))
                        inMarkerMoved(f)
                        _throttledSeek(f)
                    }
                    onReleased: _endTrim()
                    onCanceled: _endTrim()
                }
            }

            TrimHandle {
                objectName: "timelineOutHandle"
                x: bar.x + frameToX(_outBound) - width / 2
                anchors.verticalCenter: bar.verticalCenter
                isIn: false
                accent: Theme.markOut
                active: handleOutMa.containsMouse || handleOutMa.pressed || _drag === 2
                z: 11
                MouseArea {
                    id: handleOutMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.SizeHorCursor
                    preventStealing: true
                    onPressed: _startTrim(2, _outBound)
                    onPositionChanged: (mouse) => {
                        if (_drag !== 2) return
                        const barX = mapToItem(bar, mouse.x, 0).x
                        const f    = clampOut(xToFrame(barX))
                        outMarkerMoved(f)
                        _throttledSeek(f)
                    }
                    onReleased: _endTrim()
                    onCanceled: _endTrim()
                }
            }

            FlashPinHandle {
                objectName: "timelinePinHandle"
                x: bar.x + frameToX(pinFrame) - width / 2
                anchors.verticalCenter: bar.verticalCenter
                active: pinMa.containsMouse || pinMa.pressed || _drag === 3
                // Sous les poignees In/Out : superposes (0 au chargement), on
                // attrapait le flash en croyant saisir le In.
                z: 10
                MouseArea {
                    id: pinMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.SizeHorCursor
                    preventStealing: true
                    onPressed: _startPin()
                    onPositionChanged: (mouse) => {
                        if (_drag !== 3) return
                        const barX = mapToItem(bar, mouse.x, 0).x
                        const f    = xToFrame(barX)
                        flashPinMoved(f)
                        _throttledSeek(f)
                    }
                    onReleased: _endPin()
                    onCanceled: _endPin()
                }
            }
        }
    }

    RowLayout {
        id: windowRow
        width: parent.width
        height: Theme.sz(26)
        spacing: Theme.s3
        visible: totalFrames > 1 && detectWindowS > 0

        Item { Layout.fillWidth: true }

        Text {
            text: qsTr("Fenêtre de recherche du flash")
            font.family: Theme.fontFamily
            // Lot S : texte courant de la page, à la taille de lecture (la
            // barre des étapes et la console retirées, il pèse dans la page).
            font.pixelSize: Theme.fzRead
            color: Theme.textMuted
            Layout.alignment: Qt.AlignVCenter
        }

        WindowStepBtn {
            glyph: "−"
            Layout.alignment: Qt.AlignVCenter
            onClicked: bumpWindow(-1)
        }

        Text {
            objectName: "timelineWindowValue"
            text: qsTr("± %1 s").arg(detectWindowS.toFixed(detectWindowS % 1 === 0 ? 0 : 1))
            font.family: Theme.fontFamily; font.features: { "tnum": 1 }
            font.pixelSize: Theme.fzMd
            font.weight: Font.DemiBold
            color: Theme.markPin
            Layout.alignment: Qt.AlignVCenter
            Layout.minimumWidth: Theme.sz(52)
            horizontalAlignment: Text.AlignHCenter
        }

        WindowStepBtn {
            glyph: "+"
            Layout.alignment: Qt.AlignVCenter
            onClicked: bumpWindow(1)
        }

        Item { Layout.fillWidth: true }
    }
}
