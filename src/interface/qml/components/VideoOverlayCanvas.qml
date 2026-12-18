import QtQuick
import AquaMeasure

Item {
    id: root

    property int frameWidth: 0
    property int frameHeight: 0
    property var boxes: []
    property var trails: []
    property var behaviorMarkers: []
    property var epipolarYs: []
    property bool showTrails: true
    property bool showEpipolar: false
    property bool isLeft: true
    property int selectedBoxIndex: -1
    property int hoveredBoxIndex: -1
    property int editingBoxIndex: -1
    // Poignees de redimensionnement : affichees seulement quand
    // l'edition est armee, pas des la selection.
    property int handlesBoxIndex: -1
    // Deux couleurs sur l'image : blanc pour les cadres (le choisi plus
    // épais), bleu d'action pour l'étiquette du poisson choisi et pour un
    // suivi en cours. Plus de couleur par espèce (17/12/2026).
    readonly property color boxIdle: Theme.measureBoxIdle !== undefined
        ? Theme.measureBoxIdle : Qt.rgba(1, 1, 1, 0.72)
    readonly property color boxSelected: Theme.measureBoxSelected !== undefined
        ? Theme.measureBoxSelected : Theme.text
    readonly property color tagBg: Theme.measureTagBg !== undefined
        ? Theme.measureTagBg : Qt.rgba(Theme.bg.r, Theme.bg.g, Theme.bg.b, 0.82)
    // Suivi ouvert sur le poisson choisi : son cadre passe au bleu.
    property bool following: false
    // Numéro du registre par identifiant de poisson : toujours affiché sur
    // le cadre d'un poisson enregistré, le même que dans la liste.
    property var numbers: ({})
    // Côté d'une poignée de redimensionnement, en pixels d'écran : la
    // même taille quel que soit le zoom de la vue.
    property int handleSize: Theme.s3
    readonly property int selectedLineWidth: 2
    readonly property int idleLineWidth: 1
    property var editingBox: ({ "valid": false })
    // Cadre du poisson ouvert (Fish.focusBox à gauche, son report
    // Fish.focusBoxRight à droite) : il porte la seule étiquette nommée de
    // la vue, « N° · espèce de la fiche ».
    property var focusBox: null
    readonly property bool focusShown: focusBox !== null && focusBox !== undefined
                                       && focusBox.valid === true

    // Cible de marquage ponctuel : la bbox de la piste choisie pour poser des
    // bouchées, à l'image affichée. Elle ne vient PAS de `boxes` — à l'arrêt,
    // l'overlay publie les boîtes du détecteur, pas les échantillons de la
    // piste, et la piste travaillée n'aurait donc rien à cliquer.
    property var peckBox: null
    property color peckColor: "#f59e0b"
    property string peckSymbol: "●"
    // Pictogramme de la pastille du type (EventSymbol).
    property string peckIcon: ""
    property string peckLabel: ""
    // Un marqueur existe sur cette image : sa pastille apparaît sur le poisson.
    property bool peckMarked: false
    // Instants du poisson ouvert posés à cette image ({icon, symbol, color}),
    // qu'il ait une piste ou non : mêmes pastilles, au même endroit.
    property var instantMarks: []

    // Pastilles à poser sur l'image, calculées au dernier rendu (les
    // positions suivent zoom et déplacement) : celles des comportements
    // portés par les cadres, et celles des instants marqués à cette image
    // (`marksHere`, posées au coin du poisson : `peckMark`).
    property var badgeMarks: []
    property var peckMark: ({ "shown": false, "x": 0, "y": 0 })
    readonly property var marksHere: {
        const out = []
        const seen = {}
        const add = function(icon, symbol, color) {
            const key = icon + "|" + symbol + "|" + color
            if (seen[key])
                return
            seen[key] = true
            out.push({ "icon": icon, "symbol": symbol, "color": color })
        }
        const marks = root.instantMarks || []
        for (let i = 0; i < marks.length; i++)
            add(String(marks[i].icon || ""), String(marks[i].symbol || ""), String(marks[i].color || Theme.markPin))
        if (root.peckMarked && out.length === 0)
            add(root.peckIcon, root.peckSymbol, String(root.peckColor))
        return out
    }
    property var _pendingBadges: []
    readonly property int badgeSize: 20
    readonly property int peckMarkSize: 28

    // Étiquettes peintes au dernier rendu ({x, y, w, h, text}) : une seule
    // par cadre, jamais l'une sur l'autre (juge final du 07/12/2026). Lue par
    // les tests ; `_labelRects` est la liste en cours de peinture.
    property var paintedLabels: []
    property var _labelRects: []

    // Transformation zoom/pan partagee avec MeasureStereoView.
    property real viewScale: 0
    property real contentOx: 0
    property real contentOy: 0

    signal boxTrackPicked(int trackId, int boxIndex)

    function _transform() {
        const iw = Math.max(1, frameWidth)
        const ih = Math.max(1, frameHeight)
        if (viewScale > 0) {
            return { s: viewScale, ox: contentOx, oy: contentOy, iw: iw, ih: ih }
        }
        const s = Math.min(width / iw, height / ih)
        const ox = (width - iw * s) / 2
        const oy = (height - ih * s) / 2
        return { s: s, ox: ox, oy: oy, iw: iw, ih: ih }
    }

    function _toDisp(xo, yo) {
        const t = _transform()
        return Qt.point(t.ox + xo * t.s, t.oy + yo * t.s)
    }

    function _toOrig(xd, yd) {
        const t = _transform()
        return Qt.point(
            Math.max(0, Math.min((xd - t.ox) / t.s, t.iw - 1)),
            Math.max(0, Math.min((yd - t.oy) / t.s, t.ih - 1)))
    }

    function _hitBox(mx, my) {
        if (!root.boxes || root.boxes.length === 0)
            return null
        const o = root._toOrig(mx, my)
        for (let bi = root.boxes.length - 1; bi >= 0; bi--) {
            const b = root.boxes[bi]
            // Vue droite : un cadre non retrouvé n'est ni peint ni cliquable.
            if (!root.isLeft && b.stereoProjected === false)
                continue
            if (o.x >= b.x1 && o.x <= b.x2 && o.y >= b.y1 && o.y <= b.y2) {
                const tid = b.trackId !== undefined && b.trackId >= 0 ? b.trackId : -1
                return { trackId: tid, boxIndex: bi }
            }
        }
        return null
    }

    // Coordonnées image d'un point de la vue : le marquage ponctuel doit
    // interroger le contrôleur dans le repère de la frame, pas en pixels
    // d'écran (zoom et pan changent le second, jamais le premier).
    function imagePointAt(mx, my) {
        return root._toOrig(mx, my)
    }

    function _hitPeckBox(mx, my) {
        const pb = root.peckBox
        if (!root.isLeft || !pb || pb.valid !== true)
            return false
        const o = root._toOrig(mx, my)
        return o.x >= pb.x1 && o.x <= pb.x2 && o.y >= pb.y1 && o.y <= pb.y2
    }

    function numberOf(annId) {
        const n = annId ? Number((root.numbers || {})[annId]) : 0
        return n > 0 ? n : 0
    }

    // Le point de la vue est-il dans le cadre de la fiche ouverte ?
    function _hitFocusBox(mx, my) {
        const fb = root.focusBox
        if (!root.isLeft || !fb || fb.valid !== true)
            return false
        const o = root._toOrig(mx, my)
        return o.x >= fb.x1 && o.x <= fb.x2 && o.y >= fb.y1 && o.y <= fb.y2
    }

    // Ce cadre est-il celui de l'observation ouverte (Fish.focusBox) ?
    function _isFocusBox(b) {
        const fb = root.focusBox
        if (!fb || fb.valid !== true || !b)
            return false
        if (fb.annId && b.savedAnnId && fb.annId === b.savedAnnId)
            return true
        const ix = Math.max(0, Math.min(b.x2, fb.x2) - Math.max(b.x1, fb.x1))
        const iy = Math.max(0, Math.min(b.y2, fb.y2) - Math.max(b.y1, fb.y1))
        const inter = ix * iy
        const union = (b.x2 - b.x1) * (b.y2 - b.y1) + (fb.x2 - fb.x1) * (fb.y2 - fb.y1) - inter
        return union > 0 && inter / union >= 0.9
    }

    function _paintBox(boxIndex, originalBox) {
        if (boxIndex === root.editingBoxIndex && root.editingBox
                && root.editingBox.valid === true)
            return root.editingBox
        return originalBox
    }

    // Cadre du poisson choisi : trait blanc plein de 2 px (bleu pendant son
    // suivi), sans halo ni fond.
    function _paintSelectedFrame(ctx, x, y, w, h) {
        ctx.save()
        ctx.setLineDash([])
        ctx.strokeStyle = root.following ? Theme.accent : root.boxSelected
        ctx.lineWidth = root.selectedLineWidth
        ctx.strokeRect(x, y, w, h)
        ctx.restore()
    }

    function _trailColor(trackId) {
        const hues = [120, 200, 40, 280, 15, 170]
        const h = hues[Math.abs(trackId) % hues.length]
        return Qt.hsla(h / 360, 0.75, 0.55, 0.9)
    }

    // Étiquette d'un cadre : le numéro du poisson sur une pastille sombre,
    // au-dessus du coin gauche (dessous si le cadre touche le haut de la
    // vue, ramenée dans la vue à droite). Poisson choisi : pastille bleue,
    // numéro et nom.
    function _paintLabel(ctx, text, x, y, strong, boxBottom) {
        const t = String(text || "").trim()
        if (t.length === 0)
            return
        ctx.save()
        const size = Theme.fzSm
        ctx.font = (strong ? "bold " : "") + size + "px " + Theme.canvasFontStack
        const pad = Theme.s1
        const h = size + 2 * pad
        const w = ctx.measureText(t).width + 2 * pad + 2
        const bx = Math.max(0, Math.min(root.width - w, x))
        const gap = 2
        let by = y - h - gap >= 0 ? y - h - gap
            : (boxBottom !== undefined && boxBottom + gap + h <= root.height ? boxBottom + gap : y + gap)
        // Une étiquette déjà posée à cet endroit : celle-ci passe au-dessus
        // tant qu'il reste de la place (dessous, elle couvrirait le poisson
        // de son propre cadre), sinon dessous.
        let upward = true
        for (let moved = true; moved; ) {
            moved = false
            for (let li = 0; li < root._labelRects.length; li++) {
                const r = root._labelRects[li]
                if (bx < r.x + r.w && bx + w > r.x && by < r.y + r.h && by + h > r.y) {
                    if (upward && r.y - h - gap < 0)
                        upward = false
                    by = upward ? r.y - h - gap : r.y + r.h + gap
                    moved = true
                }
            }
        }
        root._labelRects.push({ "x": bx, "y": by, "w": w, "h": h, "text": t, "strong": strong === true })
        ctx.fillStyle = strong ? Theme.accent : root.tagBg
        ctx.fillRect(bx, by, w, h)
        ctx.fillStyle = Theme.text
        ctx.textBaseline = "middle"
        ctx.fillText(t, bx + pad + 1, by + h / 2 + 0.5)
        ctx.restore()
    }

    // Instant marqué à cette image : sa pastille se pose à cheval sur le coin
    // haut droit du poisson. Si une étiquette passe là (le nom du poisson
    // ouvert), la pastille se range au bout de l'étiquette, sans la couvrir.
    function _markCorner(corner) {
        if (!root.isLeft || corner === null || root.marksHere.length === 0)
            return { "shown": false, "x": 0, "y": 0 }
        const half = root.peckMarkSize / 2
        let x = corner.x
        let y = corner.y
        const labels = root._labelRects || []
        for (let i = 0; i < labels.length; i++) {
            const r = labels[i]
            if (x + half > r.x && x - half < r.x + r.w && y + half > r.y && y - half < r.y + r.h) {
                x = r.x + r.w + half + 3
                y = r.y + r.h / 2
            }
        }
        return {
            "shown": true,
            "x": Math.round(Math.max(half, Math.min(root.width - half, x))),
            "y": Math.round(Math.max(half, Math.min(root.height - half, y)))
        }
    }

    function _paintBehaviorBadges(ctx, badges, p1, p2) {
        if (!badges || badges.length === 0)
            return
        // Rien n'est peint ici : chaque comportement est une pastille
        // EventSymbol posée par-dessus, à droite du cadre.
        const size = root.badgeSize
        const gap = 3
        let x = p2.x + 5
        if (x + size > root.width)
            x = Math.max(0, p2.x - size - 5)
        for (let i = 0; i < badges.length; i++) {
            const badge = badges[i]
            const y = Math.max(0, Math.min(root.height - size,
                p1.y + i * (size + gap)))
            root._pendingBadges.push({
                "x": Math.round(x), "y": Math.round(y),
                "icon": badge.icon || "", "symbol": badge.symbol || "",
                "color": badge.color || String(Theme.markPin)
            })
        }
    }

    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            const ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            const t = root._transform()
            root._labelRects = []
            root._pendingBadges = []
            let markAt = null

            if (root.showTrails && root.trails) {
                for (let ti = 0; ti < root.trails.length; ti++) {
                    const trail = root.trails[ti]
                    const pts = trail.points || []
                    if (pts.length < 2)
                        continue
                    const tid = trail.trackId !== undefined ? trail.trackId : ti
                    ctx.strokeStyle = root._trailColor(tid)
                    ctx.lineWidth = 2
                    ctx.beginPath()
                    for (let pi = 0; pi < pts.length; pi++) {
                        const d = root._toDisp(pts[pi].x, pts[pi].y)
                        if (pi === 0)
                            ctx.moveTo(d.x, d.y)
                        else
                            ctx.lineTo(d.x, d.y)
                    }
                    ctx.stroke()
                }
            }

            if (root.showEpipolar && root.epipolarYs) {
                for (let ei = 0; ei < root.epipolarYs.length; ei++) {
                    const y = root.epipolarYs[ei]
                    const d = root._toDisp(0, y)
                    ctx.strokeStyle = Theme.accentText
                    ctx.lineWidth = 2
                    // L'image d'arret montre tout le champ, plus large que la
                    // zone mesurable : la ligne traverse toute la vue. Elle
                    // reste horizontale, l'affichage etant une simple
                    // affinite de la rectification de mesure.
                    ctx.beginPath()
                    ctx.moveTo(0, d.y)
                    ctx.lineTo(root.width, d.y)
                    ctx.stroke()
                }
            }

            if (root.boxes) {
                for (let bi = 0; bi < root.boxes.length; bi++) {
                    const b = root.boxes[bi]
                    if (!root.isLeft && b.stereoProjected === false)
                        continue
                    const painted = root._paintBox(bi, b)
                    const p1 = root._toDisp(painted.x1, painted.y1)
                    const p2 = root._toDisp(painted.x2, painted.y2)
                    const selected = bi === root.selectedBoxIndex
                    const hovered = bi === root.hoveredBoxIndex
                    // Poisson choisi : blanc plein de 2 px. Les autres : filet
                    // blanc d'un pixel, épaissi au survol. Piste rejouée et
                    // report sur la vue de droite : en pointillé (position
                    // déduite).
                    const selectedHere = selected
                    if (selectedHere) {
                        root._paintSelectedFrame(ctx, p1.x, p1.y, p2.x - p1.x, p2.y - p1.y)
                    } else {
                        ctx.strokeStyle = hovered ? root.boxSelected : root.boxIdle
                        ctx.lineWidth = hovered ? root.selectedLineWidth : root.idleLineWidth
                        const inferred = b.replayTrack === true || (!root.isLeft && b.stereoProjected === true)
                        if (inferred)
                            ctx.setLineDash([6, 4])
                        ctx.strokeRect(p1.x, p1.y, p2.x - p1.x, p2.y - p1.y)
                        ctx.setLineDash([])
                    }
                    const species = (b.speciesName || "").trim()
                    // Les détecteurs nomment leur classe en anglais (« fish ») :
                    // l'écran dit « poisson ».
                    const rawCls = (b.clsName || "").trim()
                    const cls = rawCls.length === 0 || rawCls.toLowerCase() === "fish" ? qsTr("poisson") : rawCls
                    const taxon = species.length > 0 ? species : cls
                    // Poisson enregistré : son numéro, toujours (E15 : « tu
                    // m'affiches le nom que quand on passe le curseur »). Le
                    // nom s'y ajoute quand il est choisi ou survolé. Cadre
                    // proposé par l'IA, pas encore un poisson : rien, sauf
                    // choisi ou survolé.
                    // Fiche ouverte : son étiquette est la seule nommée en
                    // bleu ; un autre cadre choisi (proposition de l'IA,
                    // autre poisson au même endroit) ne parle pas à sa place.
                    const number = root.numberOf(b.savedAnnId)
                    const strong = selectedHere && !root.focusShown
                    const named = strong || hovered
                    const label = number > 0
                        ? (named ? number + " · " + taxon : String(number))
                        : (named ? taxon : "")
                    // Le poisson ouvert depuis le registre porte déjà
                    // l'étiquette de sa fiche (peinte plus bas) : une seule
                    // étiquette par cadre.
                    if (!root._isFocusBox(b))
                        root._paintLabel(ctx, (strong && root.following ? "● " : "") + label,
                                         p1.x, p1.y, strong, p2.y)
                    root._paintBehaviorBadges(ctx, b.behaviorBadges || [], p1, p2)
                }

                const handleIndex = root.handlesBoxIndex
                if (root.isLeft && handleIndex >= 0 && handleIndex < root.boxes.length) {
                    const original = root.boxes[handleIndex]
                    if (original.stereoProjected !== true) {
                        const hb = root._paintBox(handleIndex, original)
                        const hp1 = root._toDisp(hb.x1, hb.y1)
                        const hp2 = root._toDisp(hb.x2, hb.y2)
                        const hcx = (hp1.x + hp2.x) / 2
                        const hcy = (hp1.y + hp2.y) / 2
                        const handles = [
                            [hp1.x, hp1.y], [hcx, hp1.y], [hp2.x, hp1.y],
                            [hp2.x, hcy], [hp2.x, hp2.y], [hcx, hp2.y],
                            [hp1.x, hp2.y], [hp1.x, hcy]
                        ]
                        ctx.fillStyle = Theme.text
                        ctx.strokeStyle = Theme.accent
                        ctx.lineWidth = 2
                        const hs = root.handleSize
                        for (let hi = 0; hi < handles.length; hi++) {
                            const hx = handles[hi][0]
                            const hy = handles[hi][1]
                            ctx.fillRect(hx - hs / 2, hy - hs / 2, hs, hs)
                            ctx.strokeRect(hx - hs / 2, hy - hs / 2, hs, hs)
                        }
                    }
                }
            }

            if (root.isLeft && root.behaviorMarkers) {
                for (let mi = 0; mi < root.behaviorMarkers.length; mi++) {
                    const marker = root.behaviorMarkers[mi]
                    const mp1 = root._toDisp(marker.x1, marker.y1)
                    const mp2 = root._toDisp(marker.x2, marker.y2)
                    const badges = marker.behaviorBadges || []
                    const color = badges.length > 0
                        ? (badges[0].color || "#f59e0b") : "#f59e0b"
                    ctx.strokeStyle = color
                    ctx.lineWidth = 2
                    ctx.setLineDash([5, 4])
                    ctx.strokeRect(mp1.x, mp1.y, mp2.x - mp1.x, mp2.y - mp1.y)
                    ctx.setLineDash([])
                    root._paintBehaviorBadges(ctx, badges, mp1, mp2)
                }
            }

            const pb = root.peckBox
            if (root.isLeft && pb && pb.valid === true) {
                const q1 = root._toDisp(pb.x1, pb.y1)
                const q2 = root._toDisp(pb.x2, pb.y2)
                const qw = q2.x - q1.x
                const qh = q2.y - q1.y

                // Le cadre du poisson ouvert entoure déjà cette cible : pas
                // de second cadre en pointillé autour du même poisson. Il ne
                // reste que là où la piste est seule à dire où cliquer.
                const fbp = root.focusBox
                const framed = root.focusShown
                    && Math.abs((fbp.x1 + fbp.x2) - (pb.x1 + pb.x2)) < (pb.x2 - pb.x1)
                    && Math.abs((fbp.y1 + fbp.y2) - (pb.y1 + pb.y2)) < (pb.y2 - pb.y1)
                if (!framed) {
                    ctx.strokeStyle = root.peckColor
                    ctx.lineWidth = 2
                    // Pointillé serré quand la position est interpolée entre
                    // deux échantillons : la cible reste cliquable, mais on ne
                    // fait pas passer une position déduite pour une position
                    // suivie.
                    ctx.setLineDash(pb.interpolated === true ? [3, 3] : [8, 4])
                    ctx.strokeRect(q1.x, q1.y, qw, qh)
                    ctx.setLineDash([])
                }

                markAt = { "x": q2.x, "y": q1.y }

                // Fiche ouverte : son étiquette nomme déjà ce poisson, pas de
                // seconde étiquette « Piste #n » sous le cadre.
                const peckText = root.focusShown ? "" : (root.peckLabel || "").trim()
                if (peckText.length > 0) {
                    ctx.font = "bold " + Theme.fzSm + "px " + Theme.canvasFontStack
                    const pw = ctx.measureText(peckText).width
                    const px = q1.x
                    const py = Math.min(root.height - 18, q2.y + 3)
                    ctx.fillStyle = "rgba(2, 20, 34, 0.88)"
                    ctx.fillRect(px, py, pw + 12, 18)
                    ctx.strokeStyle = root.peckColor
                    ctx.lineWidth = 1
                    ctx.strokeRect(px, py, pw + 12, 18)
                    ctx.fillStyle = root.peckColor
                    ctx.fillText(peckText, px + 6, py + 13)
                }
            }

            const fb = root.focusBox
            if (fb && fb.valid === true) {
                const f1 = root._toDisp(fb.x1, fb.y1)
                const f2 = root._toDisp(fb.x2, fb.y2)
                const fw = f2.x - f1.x
                const fh = f2.y - f1.y

                // Observation ouverte depuis le registre : c'est le poisson
                // choisi, même cadre que sur une sélection à la souris.
                root._paintSelectedFrame(ctx, f1.x, f1.y, fw, fh)

                const focusNumber = root.numberOf(fb.annId)
                const focusName = String(fb.label || "").trim()
                const focusLabel = focusNumber > 0
                    ? focusNumber + (focusName.length > 0 ? " · " + focusName : "")
                    : (focusName.length > 0 ? focusName : qsTr("Poisson sélectionné"))
                root._paintLabel(ctx, (root.following ? "● " : "") + focusLabel, f1.x, f1.y, true, f2.y)
                // Poisson sans piste à cette image : son cadre dit où il est.
                if (markAt === null)
                    markAt = { "x": f2.x, "y": f1.y }
            }
            root.paintedLabels = root._labelRects
            if (JSON.stringify(root._pendingBadges) !== JSON.stringify(root.badgeMarks))
                root.badgeMarks = root._pendingBadges
            const peckMark = root._markCorner(markAt)
            if (peckMark.shown !== root.peckMark.shown || peckMark.x !== root.peckMark.x
                    || peckMark.y !== root.peckMark.y)
                root.peckMark = peckMark
        }
    }

    Repeater {
        model: root.badgeMarks
        delegate: EventSymbol {
            required property var modelData
            objectName: "behaviorBadgeMark"
            x: modelData.x
            y: modelData.y
            width: root.badgeSize
            height: root.badgeSize
            icon: modelData.icon
            symbol: modelData.symbol
            tint: modelData.color
        }
    }

    Repeater {
        model: root.peckMark.shown === true ? root.marksHere : []
        delegate: EventSymbol {
            id: peckPastille
            required property var modelData
            required property int index
            objectName: "peckMarkPastille"
            width: root.peckMarkSize
            height: root.peckMarkSize
            x: root.peckMark.x - width / 2 - index * (width + 2)
            y: root.peckMark.y - height / 2
            icon: modelData.icon
            symbol: modelData.symbol
            tint: modelData.color
            // Apparition : un léger rebond, une seule fois.
            NumberAnimation on scale {
                from: 0.4; to: 1
                duration: Theme.motionBase
                easing.type: Easing.OutBack
                easing.overshoot: 2.2
            }
        }
    }

    Connections {
        target: root
        function onBoxesChanged() { canvas.requestPaint() }
        function onTrailsChanged() { canvas.requestPaint() }
        function onBehaviorMarkersChanged() { canvas.requestPaint() }
        function onEpipolarYsChanged() { canvas.requestPaint() }
        function onShowTrailsChanged() { canvas.requestPaint() }
        function onShowEpipolarChanged() { canvas.requestPaint() }
        function onFrameWidthChanged() { canvas.requestPaint() }
        function onWidthChanged() { canvas.requestPaint() }
        function onHeightChanged() { canvas.requestPaint() }
        function onSelectedBoxIndexChanged() { canvas.requestPaint() }
        function onHoveredBoxIndexChanged() { canvas.requestPaint() }
        function onEditingBoxIndexChanged() { canvas.requestPaint() }
        function onHandlesBoxIndexChanged() { canvas.requestPaint() }
        function onFollowingChanged() { canvas.requestPaint() }
        function onNumbersChanged() { canvas.requestPaint() }
        function onEditingBoxChanged() { canvas.requestPaint() }
        function onFocusBoxChanged() { canvas.requestPaint() }
        function onPeckBoxChanged() { canvas.requestPaint() }
        function onPeckMarkedChanged() { canvas.requestPaint() }
        function onMarksHereChanged() { canvas.requestPaint() }
        function onPeckColorChanged() { canvas.requestPaint() }
        function onPeckLabelChanged() { canvas.requestPaint() }
        function onViewScaleChanged() { canvas.requestPaint() }
        function onContentOxChanged() { canvas.requestPaint() }
        function onContentOyChanged() { canvas.requestPaint() }
    }

    Connections {
        target: typeof Fish !== "undefined" ? Fish : null
        function onOverlayChanged() { canvas.requestPaint() }
    }
}
