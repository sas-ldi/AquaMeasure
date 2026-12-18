import QtQuick
import QtQuick.Controls
import AquaMeasure

// Histogramme des longueurs d'une session, dessiné en Canvas (aucune
// bibliothèque). `bins` : [{start, end, count}] en mm, contigus, venus de
// `annodb.session_summary.length_histogram`. Axe des effectifs à graduations
// rondes, une étiquette de borne sur deux si la place manque, barre survolée
// détaillée dans une bulle ; un clic choisit la classe (`binClicked`).
Item {
    id: hist
    objectName: "lengthHistogram"
    property var bins: []
    property int selectedStart: -1
    property int hovered: -1
    signal binClicked(int start, int end)

    implicitHeight: 200

    readonly property int maxCount: {
        let m = 0
        for (let i = 0; i < bins.length; ++i)
            m = Math.max(m, Number(bins[i].count) || 0)
        return m
    }
    // Pas « rond » de l'axe des effectifs (1, 2, 5, 10, 20…), 3 à 6 graduations.
    readonly property int yStep: {
        const steps = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000]
        for (let i = 0; i < steps.length; ++i)
            if (hist.maxCount / steps[i] <= 5)
                return steps[i]
        return 1000
    }
    readonly property int yTop: Math.max(hist.yStep, Math.ceil(hist.maxCount / hist.yStep) * hist.yStep)
    // Marge gauche : la place de la plus grande graduation (« 1000 » ne se
    // coupe pas au bord), jamais moins de 34 px.
    readonly property real padLeft: {
        void axisMetrics.font.pixelSize
        return Math.max(34, Math.ceil(axisMetrics.advanceWidth(String(hist.yTop))) + 10)
    }
    readonly property real padBottom: 40
    readonly property real padTop: 8
    readonly property real padRight: 16
    readonly property real plotW: Math.max(1, width - padLeft - padRight)
    readonly property real plotH: Math.max(1, height - padTop - padBottom)
    readonly property real barW: bins.length > 0 ? plotW / bins.length : 0
    // Bornes des classes : une étiquette toutes les `labelEvery` barres, assez
    // espacées pour que les plus larges (« 12800 », « 92800 ») ne se
    // chevauchent jamais.
    readonly property real labelGap: 10
    readonly property real labelWidest: {
        // Lire la police : la mesure se refait quand le texte grandit avec
        // la fenêtre (advanceWidth seul ne crée pas cette dépendance).
        void axisMetrics.font.pixelSize
        let widest = 0
        for (let i = 0; i < bins.length; ++i)
            widest = Math.max(widest, axisMetrics.advanceWidth(String(bins[i].start)),
                              axisMetrics.advanceWidth(String(bins[i].end)))
        return widest
    }
    // Barres de moins d'un pixel (une longueur aberrante étire l'axe sur
    // des centaines de classes) : le pas suit quand même leur vraie largeur.
    readonly property int labelEvery: barW > 0 ? Math.max(1, Math.ceil((labelWidest + labelGap) / barW)) : 1
    FontMetrics {
        id: axisMetrics
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fzXs
    }

    function barAt(x) {
        if (bins.length === 0 || x < padLeft || x > padLeft + plotW)
            return -1
        return Math.min(bins.length - 1, Math.floor((x - padLeft) / barW))
    }

    onBinsChanged: canvas.requestPaint()
    onHoveredChanged: canvas.requestPaint()
    onSelectedStartChanged: canvas.requestPaint()
    onWidthChanged: canvas.requestPaint()
    onHeightChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        renderStrategy: Canvas.Cooperative
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            const n = hist.bins.length
            if (n === 0)
                return
            const left = hist.padLeft, top = hist.padTop
            const w = hist.plotW, h = hist.plotH
            ctx.font = Theme.fzXs + "px " + Theme.canvasFontStack
            // Graduations horizontales discrètes et effectifs.
            ctx.textAlign = "right"
            ctx.textBaseline = "middle"
            for (let v = 0; v <= hist.yTop; v += hist.yStep) {
                const y = Math.round(top + h - v / hist.yTop * h) + 0.5
                ctx.strokeStyle = v === 0 ? Theme.border2 : Theme.border
                ctx.lineWidth = 1
                ctx.beginPath()
                ctx.moveTo(left, y)
                ctx.lineTo(left + w, y)
                ctx.stroke()
                ctx.fillStyle = Theme.textMuted
                ctx.fillText(String(v), left - 6, y)
            }
            // Barres : un pixel d'écart, l'accent ; survol plus clair ; classe
            // choisie en clair franc.
            for (let i = 0; i < n; ++i) {
                const c = Number(hist.bins[i].count) || 0
                if (c <= 0)
                    continue
                const bh = c / hist.yTop * h
                const x = left + i * hist.barW + 1
                const bw = Math.max(1, hist.barW - 2)
                const chosen = hist.selectedStart === Number(hist.bins[i].start)
                ctx.fillStyle = chosen ? Theme.accentText
                                       : (i === hist.hovered ? Theme.accentHover : Theme.accent)
                ctx.fillRect(x, top + h - bh, bw, bh)
                // Longueurs douteuses comprises (bilan, « Inclure ») : le
                // haut de la barre, à la couleur d'alerte.
                const d = Math.min(c, Number(hist.bins[i].doubtful) || 0)
                if (d > 0) {
                    const dh = d / hist.yTop * h
                    ctx.fillStyle = Theme.warn
                    ctx.fillRect(x, top + h - bh, bw, dh)
                }
            }
            // Bornes des classes : une sur deux, ou moins, si la place manque.
            ctx.textAlign = "center"
            ctx.textBaseline = "top"
            ctx.fillStyle = Theme.textMuted
            const every = hist.labelEvery
            for (let j = 0; j <= n; j += every) {
                const edge = String(j < n ? hist.bins[j].start : hist.bins[n - 1].end)
                // La dernière étiquette ne déborde pas du cadre à droite.
                const half = ctx.measureText(edge).width / 2
                const x = Math.min(left + j * hist.barW, hist.width - half - 1)
                ctx.fillText(edge, x, top + h + 6)
            }
            ctx.fillText(qsTr("Longueur (mm)"), left + w / 2, top + h + 22)
        }
    }

    MouseArea {
        id: histMa
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: hist.hovered >= 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
        onPositionChanged: function(mouse) { hist.hovered = hist.barAt(mouse.x) }
        onExited: hist.hovered = -1
        onClicked: function(mouse) {
            const i = hist.barAt(mouse.x)
            if (i >= 0)
                hist.binClicked(Number(hist.bins[i].start), Number(hist.bins[i].end))
        }
    }

    AppToolTip {
        id: tip
        parent: hist
        visible: hist.hovered >= 0 && hist.hovered < hist.bins.length
        delay: 0
        x: Math.max(0, Math.min(hist.width - width,
                                hist.padLeft + (hist.hovered + 0.5) * hist.barW - width / 2))
        y: -height - Theme.s1
        text: visible
            ? qsTr("%1 à %2 mm : %3")
                .arg(hist.bins[hist.hovered].start).arg(hist.bins[hist.hovered].end)
                .arg(Theme.plural(Number(hist.bins[hist.hovered].count) || 0, qsTr("poisson"), qsTr("poissons")))
              + ((Number(hist.bins[hist.hovered].doubtful) || 0) > 0
                 ? qsTr(", dont %1").arg(Theme.plural(Number(hist.bins[hist.hovered].doubtful),
                                                      qsTr("longueur douteuse"), qsTr("longueurs douteuses")))
                 : "")
            : ""
    }
}
