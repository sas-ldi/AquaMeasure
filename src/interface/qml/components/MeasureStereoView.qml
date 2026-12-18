import QtQuick
import QtQuick.Controls
import AquaMeasure

Rectangle {
    id: root

    required property string sideLabel
    required property bool isLeft
    required property string videoPath
    required property int videoFrameCount
    required property int frameWidth
    required property int frameHeight
    required property double fps
    required property int absFrame
    property point pointA: Qt.point(-1, -1)
    property point pointB: Qt.point(-1, -1)
    // Les memes poignees, dans l'espace de l'image REELLEMENT affichee.
    // A l'arret l'image est rectifiee et ces points valent pointA / pointB au
    // pixel pres ; pendant la lecture l'image est brute, et sans ce recalage
    // les deux ronds restaient a cote du poisson. Le pointage, lui, continue
    // de travailler sur pointA / pointB : c'est l'espace de la mesure.
    property point pointADisplay: pointA
    property point pointBDisplay: pointB
    required property bool placementEnabled
    required property bool interactionEnabled
    property bool rectifiedReady: false
    property int previewTick: 0
    property bool playing: false
    property bool showOverlays: true

    signal pointPlaced(double x, double y)
    signal pointMoved(int index, double x, double y)
    signal pointDeleteRequested(int index)
    signal pointDragFinished()
    signal fullscreenRequested(string caption, string imageSource)
    // Double-clic sur le poisson choisi : la page cadre son cadre sur les
    // deux vues (même geste que la touche Z).
    signal fishZoomRequested()
    // Le premier clic d'un double-clic a posé un point : la page le retire.
    signal lastPointUndoRequested()
    // Pavé tactile, vue non zoomée : glissement horizontal à deux doigts =
    // la page avance ou recule d'autant d'images.
    signal frameStepRequested(int delta)
    // Espace maintenu (tenu par la page) : glisser au bouton gauche déplace
    // la vue, comme le bouton du milieu. `panKeyUsed` prévient la page, qui
    // ne relance alors pas la lecture au relâchement d'Espace.
    property bool panKeyHeld: false
    signal panKeyUsed()

    // Vues bord à bord (grand écran) : pas d'angle arrondi.
    property bool edgeToEdge: false

    readonly property string fullscreenCaption: sideLabel + (showRectified ? qsTr(" (rectifiée)") : "")
    readonly property string fullscreenImageSource: showRectified
        ? ("image://frames/measure_" + (isLeft ? "left" : "right") + "?" + previewTick)
        : ""

    color: "#000000"
    radius: root.edgeToEdge ? 0 : Theme.radiusSm
    clip: true

    onAbsFrameChanged: {
        // Pendant la lecture, le nettoyage a deja ete fait au demarrage du
        // play : le refaire a chaque notification de position du lecteur natif
        // rejouait quatre appels Python par vue, pour rien.
        if (root.playing)
            return
        root._finishManualEdit(false)
        root._manualEditArmed = -1
        root._hoveredManualIndex = -1
        root._clearBoxSelection()
        root._selectedPointIndex = -1
    }
    onPlayingChanged: {
        if (playing) {
            root._finishManualEdit(false)
            root._hoveredManualIndex = -1
            root._clearBoxSelection()
            root._selectedPointIndex = -1
        }
    }

    readonly property bool _hasA: pointA.x >= 0 && pointA.y >= 0
    readonly property bool _hasB: pointB.x >= 0 && pointB.y >= 0
    readonly property real _hitDist: 18
    // Rayon du disque d'un point A / B : 16 px de diamètre (au moins les
    // 12 px demandés), sa lettre au centre (verdict PV n° 2). Plus grand, il
    // cachait les petits poissons ; il reste dans la zone de saisie (_hitDist).
    readonly property int pointRadius: Theme.s2
    readonly property string _frameImageSource: root.showRectified
        ? ("image://frames/measure_" + (isLeft ? "left" : "right") + "?" + previewTick)
        : ""

    // Lecture image par image (Measure.framePlayback) : sans redressement par
    // la carte graphique, la lecture montre les images d'arrêt elles-mêmes.
    property bool framePlay: typeof Measure !== "undefined" && Measure
        ? Measure.framePlayback === true : false
    readonly property bool showRectified: root.rectifiedReady && (!root.playing || root.framePlay)
    readonly property bool _scrubbing: typeof Measure !== "undefined" && Measure
        ? Measure.scrubbing === true : false

    // Loupe : chaque pixel de l'image d'arrêt y devient un carré net de
    // `loupeScale` pixels d'écran (multiple entier, sans lissage), au lieu
    // d'un agrandissement interpolé, flou (retour terrain du 16/11/2026).
    // Au moins `zoomFactor` par pixel de mesure, et toujours deux fois plus
    // que la vue, même zoomée.
    readonly property real zoomFactor: 4.0
    readonly property int loupeScaleMax: 16
    readonly property int loupeScale: Math.min(loupeScaleMax, Math.max(
        Math.ceil(zoomFactor / _dispAx - 1e-6), Math.ceil(2 * _viewScale / _dispAx - 1e-6)))
    readonly property real _loupeSx: loupeScale * _dispAx
    readonly property real _loupeSy: loupeScale * _dispAy
    readonly property real loupeWidth: Math.min(240, width * 0.45)
    readonly property real loupeHeight: Math.min(180, height * 0.45)

    // Zoom molette (gauche + droite) : purement visuel, partage par l'image,
    // les bbox, marqueurs A/B et lignes epipolaires.
    readonly property real minViewZoom: 1.0
    readonly property real maxViewZoom: 8.0
    // Pas du zoom clavier et des boutons, et part de la vue parcourue par un
    // appui de Maj + fleche.
    readonly property real zoomStep: 1.25
    readonly property real panStepRatio: 0.1
    property real viewZoom: 1.0
    property real panX: 0
    property real panY: 0

    // Vue soeur (l'autre camera) et liaison : zoom et deplacement identiques
    // sur les deux vues. Les vues rectifiees sont alignees ligne a ligne, lier
    // le deplacement vertical garde la meme rangee de pixels en face.
    property Item linkedPeer: null
    property bool linkViews: true
    signal linkViewsToggled()
    // Le clavier de la page s'adresse a la derniere vue touchee quand les vues
    // ne sont pas liees.
    signal interacted()
    // Un appui sur cette vue : la page lâche le point tenu de l'autre vue
    // (un seul point tenu à la fois, celui du dernier clic).
    signal viewPressed()
    property bool _applyingPeer: false

    // Pose de l'image d'affichage dans le repere de MESURE. L'image d'arret
    // est la rectification « tout le champ » (alpha = 1) ; la mesure, elle,
    // reste en pixels alpha = 0. pixel_affiche = a * pixel_mesure + b, donc
    // l'image d'affichage couvre [-b/a, (taille - b)/a] en pixels de mesure.
    // Points, boites, clics, loupe et epipolaires restent dans le repere de
    // mesure : seul ce cadre d'affichage change. Identite sans calibration.
    property var displayAffine: typeof Measure !== "undefined" && Measure
        ? (isLeft ? Measure.leftDisplayAffine : Measure.rightDisplayAffine)
        : [1, 1, 0, 0]
    readonly property bool _affineOk: displayAffine !== undefined && displayAffine !== null
        && displayAffine.length === 4 && displayAffine[0] > 0 && displayAffine[1] > 0
    readonly property real _dispAx: _affineOk ? displayAffine[0] : 1
    readonly property real _dispAy: _affineOk ? displayAffine[1] : 1
    readonly property real _dispBx: _affineOk ? displayAffine[2] : 0
    readonly property real _dispBy: _affineOk ? displayAffine[3] : 0
    // Image d'affichage complete, en pixels de mesure.
    readonly property real _imgX0: -_dispBx / _dispAx
    readonly property real _imgY0: -_dispBy / _dispAy
    readonly property real _imgW: Math.max(1, frameWidth) / _dispAx
    readonly property real _imgH: Math.max(1, frameHeight) / _dispAy
    readonly property bool _extentDiffers: Math.abs(_dispAx - 1) > 1e-6
        || Math.abs(_dispAy - 1) > 1e-6 || Math.abs(_dispBx) > 1e-6 || Math.abs(_dispBy) > 1e-6

    // Cadre de la vue [x, y, largeur, hauteur] en pixels de mesure : la zone
    // ou se trouve reellement le champ redresse (le reste de l'image est
    // noir), au format de la video, commun aux deux cameras en hauteur. Sans
    // lui, le cadre est l'image d'affichage entiere.
    property var displayFrame: typeof Measure !== "undefined" && Measure
        ? (isLeft ? Measure.leftDisplayFrame : Measure.rightDisplayFrame) : []
    readonly property bool _frameOk: displayFrame !== undefined && displayFrame !== null
        && displayFrame.length === 4 && displayFrame[2] > 0 && displayFrame[3] > 0
    readonly property real _extX0: _frameOk ? displayFrame[0] : _imgX0
    readonly property real _extY0: _frameOk ? displayFrame[1] : _imgY0
    readonly property real _extW: _frameOk ? displayFrame[2] : _imgW
    readonly property real _extH: _frameOk ? displayFrame[3] : _imgH

    // Redressement de la video pendant la lecture (Measure.leftPlaybackWarp) :
    // la carte graphique refait le calcul de l'image d'arret, la lecture a
    // donc exactement le cadrage de la pause. Vide (rendu logiciel, pas de
    // calibration) : la video brute est posee sur le cadre de la vue.
    property var playbackWarp: typeof Measure !== "undefined" && Measure
        ? (isLeft ? Measure.leftPlaybackWarp : Measure.rightPlaybackWarp) : []
    readonly property int warpLength: 32
    readonly property bool playbackRectified: playbackWarp !== undefined && playbackWarp !== null
        && playbackWarp.length === warpLength && frameWidth > 0 && frameHeight > 0

    // L'ajustement couvre tout le champ affiche, pas seulement la zone mesurable.
    readonly property real _fitScale: Math.min(width / _extW, height / _extH)
    readonly property real _viewScale: _fitScale * viewZoom
    // Origine du repere de mesure a l'ecran : le cadre d'affichage est centre
    // (plus le deplacement), la mesure est placee dedans par l'affinite.
    readonly property real _extentX: (width - _extW * _viewScale) / 2 + panX
    readonly property real _extentY: (height - _extH * _viewScale) / 2 + panY
    readonly property real _contentOx: _extentX - _extX0 * _viewScale
    readonly property real _contentOy: _extentY - _extY0 * _viewScale

    // Cadrage d'arrivee [x, y, largeur, hauteur] en pixels de mesure : la
    // plus grande zone au format de la video ou les deux cameras ont des
    // pixels filmes (Measure.leftDisplayHome). La vue s'ouvre dessus, sans
    // les coins noirs de la rectification ; le zoom arriere rend tout le
    // champ (zoom 1 = cadre entier, D6). Vide : la vue s'ouvre sur le cadre
    // entier, comme avant.
    property var homeRect: []
    readonly property bool _homeOk: homeRect !== undefined && homeRect !== null
        && homeRect.length === 4 && homeRect[2] > 0 && homeRect[3] > 0
    readonly property real homeZoom: _homeOk
        ? clampViewZoom(Math.min(_extW / homeRect[2], _extH / homeRect[3])) : 1.0
    // Deplacement qui centre le cadrage d'arrivee dans la vue.
    readonly property real homePanX: _homeOk
        ? (_extX0 + _extW / 2 - (homeRect[0] + homeRect[2] / 2)) * _fitScale * homeZoom : 0
    readonly property real homePanY: _homeOk
        ? (_extY0 + _extH / 2 - (homeRect[1] + homeRect[3] / 2)) * _fitScale * homeZoom : 0
    // Vue sur son cadrage d'arrivee : elle le suit quand la vue change de
    // taille (disposition, dock) au lieu de garder un deplacement perime.
    property bool _atHome: true
    property bool _homing: false
    // Sur le cadrage d'arrivée, même si la butée du déplacement l'a décalé
    // d'un pixel : pas de contrôle de zoom affiché pour rien.
    readonly property bool offHome: !_atHome && (Math.abs(viewZoom - homeZoom) > 1e-4
        || Math.abs(panX - homePanX) > 0.5 || Math.abs(panY - homePanY) > 0.5)
    onViewZoomChanged: {
        if (!_homing)
            _atHome = false
        Qt.callLater(root._refreshZoomLabel)
    }
    // Pourcentage affiché (100 % = cadrage d'arrivée), posé juste après le
    // changement : calculé dans le texte même, il lisait homeZoom pendant que
    // le cadrage d'arrivée réécrivait viewZoom (boucle de liaisons), et le
    // texte restait figé sur l'ancienne valeur (« 73 % » sur une vue ajustée).
    property string zoomPercentText: "100 %"
    function _refreshZoomLabel() {
        root.zoomPercentText = Math.round(root.viewZoom / Math.max(1e-6, root.homeZoom) * 100) + " %"
    }
    onPanXChanged: if (!_homing) _atHome = false
    onPanYChanged: if (!_homing) _atHome = false
    onHomeZoomChanged: {
        if (_atHome)
            _applyHome()
        Qt.callLater(root._refreshZoomLabel)
    }
    onHomePanXChanged: if (_atHome) _applyHome()
    onHomePanYChanged: if (_atHome) _applyHome()

    function _applyHome() {
        _homing = true
        viewZoom = clampViewZoom(homeZoom)
        panX = homePanX
        panY = homePanY
        _clampPanRaw()
        _homing = false
    }

    // Retour au cadrage d'arrivee (touche 0, bouton « Ajuster »).
    function goHome() {
        _atHome = true
        _applyHome()
        _syncPeer()
    }

    function applyPeerHome() {
        root._applyingPeer = true
        root._atHome = true
        root._applyHome()
        root._applyingPeer = false
    }

    function clampViewZoom(z) {
        return Math.max(minViewZoom, Math.min(maxViewZoom, z))
    }

    function clampPan() {
        if (_atHome && !_homing) {
            _applyHome()
            return
        }
        _clampPanRaw()
    }

    function _clampPanRaw() {
        if (viewZoom <= minViewZoom + 1e-4) {
            panX = 0
            panY = 0
            return
        }
        // Bornes du cadre de la vue (pas de l'image, plus grande et bordee
        // de noir) : on ne peut pas sortir le champ de la vue.
        const mx = Math.max(0, (_extW * _viewScale - width) / 2)
        const my = Math.max(0, (_extH * _viewScale - height) / 2)
        panX = Math.max(-mx, Math.min(mx, panX))
        panY = Math.max(-my, Math.min(my, panY))
    }

    on_ExtWChanged: clampPan()
    on_ExtHChanged: clampPan()
    onWidthChanged: clampPan()
    onHeightChanged: clampPan()

    function _syncPeer() {
        if (!root.linkViews || root._applyingPeer || !root.linkedPeer)
            return
        if (root._atHome)
            root.linkedPeer.applyPeerHome()
        else
            root.linkedPeer.applyPeerView(root.viewZoom, root.panX, root.panY)
    }

    // Recopie le cadrage de la vue soeur, sans le lui renvoyer.
    function applyPeerView(zoom, px, py) {
        root._applyingPeer = true
        root.viewZoom = clampViewZoom(zoom)
        root.panX = px
        root.panY = py
        root.clampPan()
        root._applyingPeer = false
    }

    function zoomAt(factor, vx, vy) {
        const nz = clampViewZoom(viewZoom * factor)
        const realFactor = viewZoom > 0 ? nz / viewZoom : 1
        if (Math.abs(realFactor - 1) < 1e-4)
            return
        const w = _extW * _viewScale
        const h = _extH * _viewScale
        const x0 = (width - w) / 2 + panX
        const y0 = (height - h) / 2 + panY
        const fx = w > 0 ? (vx - x0) / w : 0.5
        const fy = h > 0 ? (vy - y0) / h : 0.5
        const wn = w * realFactor
        const hn = h * realFactor
        const x0n = vx - fx * wn
        const y0n = vy - fy * hn
        viewZoom = nz
        panX = x0n - (width - wn) / 2
        panY = y0n - (height - hn) / 2
        clampPan()
        _syncPeer()
    }

    // Marge laissée autour d'un cadre qu'on cadre, en part de sa taille.
    readonly property real fishZoomMargin: 0.35

    // Cadre un rectangle donné en pixels d'écran de la vue : il vient au
    // centre, avec sa marge, et la vue liée suit.
    function frameScreenRect(sx, sy, sw, sh) {
        if (root.frameWidth <= 0 || sw <= 0 || sh <= 0 || root.width <= 0)
            return false
        const m = 1 + 2 * root.fishZoomMargin
        const nz = clampViewZoom(viewZoom * Math.min(width / (sw * m), height / (sh * m)))
        const k = viewZoom > 0 ? nz / viewZoom : 1
        const nx = -k * (sx + sw / 2 - width / 2 - panX)
        const ny = -k * (sy + sh / 2 - height / 2 - panY)
        viewZoom = nz
        panX = nx
        panY = ny
        _atHome = false
        clampPan()
        _syncPeer()
        return true
    }

    function zoomIn() { zoomAt(root.zoomStep, width / 2, height / 2) }
    function zoomOut() { zoomAt(1.0 / root.zoomStep, width / 2, height / 2) }

    // Deplace la vue zoomee de (dx, dy) pixels d'ecran ; faux si rien n'a
    // bouge (vue ajustee, ou deja en butee), pour laisser la touche filer.
    function panBy(dx, dy) {
        if (viewZoom <= minViewZoom + 1e-4)
            return false
        const ox = panX
        const oy = panY
        panX = panX + dx
        panY = panY + dy
        clampPan()
        _syncPeer()
        return Math.abs(panX - ox) > 1e-6 || Math.abs(panY - oy) > 1e-6
    }

    // Sans cadrage d'arrivee, revient a zoom 1 et deplacement nul.
    function resetViewZoom() {
        goHome()
    }

    // Raccourcis de cadrage, communs a la vue et a la page : + / - / 0
    // (pave numerique compris), Maj + fleches, et haut / bas sans point
    // selectionne. Les fleches gauche / droite sans Maj restent au transport.
    function handleViewKey(event) {
        if (root.frameWidth <= 0)
            return false
        const text = event.text
        if (event.key === Qt.Key_Plus || text === "+") {
            root.zoomIn()
            return true
        }
        if (event.key === Qt.Key_Minus || text === "-") {
            root.zoomOut()
            return true
        }
        if ((event.key === Qt.Key_0 || text === "0")
                && !(event.modifiers & Qt.ControlModifier)) {
            root.resetViewZoom()
            return true
        }
        const isArrow = event.key === Qt.Key_Left || event.key === Qt.Key_Right
            || event.key === Qt.Key_Up || event.key === Qt.Key_Down
        if (!isArrow || root._selectedPointIndex >= 0)
            return false
        const shift = (event.modifiers & Qt.ShiftModifier) !== 0
        const vertical = event.key === Qt.Key_Up || event.key === Qt.Key_Down
        if (!shift && !vertical)
            return false
        if (viewZoom <= minViewZoom + 1e-4)
            return false
        // Fleche vers la droite = on regarde plus a droite : l'image glisse a
        // gauche. Un appui parcourt un dixieme de la vue.
        const sx = root.width * root.panStepRatio
        const sy = root.height * root.panStepRatio
        const dx = event.key === Qt.Key_Left ? sx : (event.key === Qt.Key_Right ? -sx : 0)
        const dy = event.key === Qt.Key_Up ? sy : (event.key === Qt.Key_Down ? -sy : 0)
        root.panBy(dx, dy)
        // Meme en butee la touche est consommee : buter sur le bord ne doit
        // pas faire changer d'image par surprise.
        return true
    }

    function imageMapping(mx, my) {
        const iw = Math.max(1, frameWidth)
        const ih = Math.max(1, frameHeight)
        if (iw <= 0 || ih <= 0)
            return { valid: false, ix: 0, iy: 0, iw: iw, ih: ih }
        const scale = _viewScale
        const ox = _contentOx
        const oy = _contentOy
        // Coordonnees de MESURE ; « valide » couvre tout le champ affiche.
        const ix = (mx - ox) / scale
        const iy = (my - oy) / scale
        const ex = _extentX
        const ey = _extentY
        const inside = mx >= ex && mx <= ex + _extW * scale
            && my >= ey && my <= ey + _extH * scale
        return { valid: inside, ix: ix, iy: iy, iw: iw, ih: ih }
    }

    Image {
        id: frameImg
        objectName: "measureFrameImage"
        visible: root.showRectified
        fillMode: Image.Stretch
        source: root._frameImageSource
        cache: false
        // L'image est deja prete dans le fournisseur (decodee hors du fil de
        // l'interface) : la lecture synchrone ne coute qu'une copie.
        asynchronous: false
        // Posee par l'affinite exacte mesure -> affichage ; ses bords noirs
        // debordent du cadre de la vue, coupes par le clip de la vue.
        x: root._contentOx + root._imgX0 * root._viewScale
        y: root._contentOy + root._imgY0 * root._viewScale
        width: root._imgW * root._viewScale
        height: root._imgH * root._viewScale
    }

    // Zone mesurable (rectification de mesure) dans le champ complet : hors
    // d'elle, un clic est ramene sur son bord. Son contour d'un pixel se
    // lisait comme un trait parasite sur l'image ; elle se signale par un
    // leger voile hors zone, toujours visible (decision du 17/12/2026 au
    // soir) : on mesure a gauche et l'on voit tout de suite ce qui sort du
    // champ de l'autre camera.
    Item {
        id: measurableZone
        objectName: "measurableZoneOutline"
        z: 1
        visible: root.showRectified && root._extentDiffers && root.frameWidth > 0
        x: root._contentOx
        y: root._contentOy
        width: Math.max(1, frameWidth) * root._viewScale
        height: Math.max(1, frameHeight) * root._viewScale
        // Ni le pointeur ni Échap ne le retirent : il dit où l'on peut
        // mesurer, pas où l'on pointe.
        readonly property bool veiled: visible
        readonly property color veil: Qt.rgba(0, 0, 0, 0.38)

        Rectangle {  // au-dessus
            x: -measurableZone.x; y: -measurableZone.y
            width: root.width; height: Math.max(0, measurableZone.y)
            color: measurableZone.veil
        }
        Rectangle {  // au-dessous
            x: -measurableZone.x; y: measurableZone.height
            width: root.width
            height: Math.max(0, root.height - measurableZone.y - measurableZone.height)
            color: measurableZone.veil
        }
        Rectangle {  // a gauche
            x: -measurableZone.x; y: 0
            width: Math.max(0, measurableZone.x); height: measurableZone.height
            color: measurableZone.veil
        }
        Rectangle {  // a droite
            x: measurableZone.width; y: 0
            width: Math.max(0, root.width - measurableZone.x - measurableZone.width)
            height: measurableZone.height
            color: measurableZone.veil
        }
    }

    SyncVideoPlayer {
        id: player
        objectName: "stereoVideoPlayer"
        // Lecture redressee : le lecteur occupe la place de l'image d'arret
        // et chaque pixel y est redresse comme elle (rectify.frag) ; pause et
        // lecture ont le meme cadrage, au pixel. Sans redressement possible,
        // une prise calibree se lit image par image (framePlay) : le lecteur
        // brut ne sert plus qu'aux prises sans calibration.
        x: root.playbackRectified ? frameImg.x : root._extentX
        y: root.playbackRectified ? frameImg.y : root._extentY
        width: root.playbackRectified ? frameImg.width : root._extW * root._viewScale
        height: root.playbackRectified ? frameImg.height : root._extH * root._viewScale
        visible: !root.showRectified
        layer.enabled: root.playbackRectified
        layer.smooth: true
        // A la definition de la video, quel que soit le zoom de la vue.
        layer.textureSize: Qt.size(Math.max(1, root.frameWidth), Math.max(1, root.frameHeight))
        layer.effect: ShaderEffect {
            objectName: "playbackRectifier"
            readonly property var w: root.playbackRectified ? root.playbackWarp : null
            readonly property point frameSize: w ? Qt.point(w[0], w[1]) : Qt.point(1, 1)
            readonly property vector4d intrinsics: w ? Qt.vector4d(w[2], w[3], w[4], w[5]) : Qt.vector4d(1, 1, 0, 0)
            readonly property vector4d distA: w ? Qt.vector4d(w[6], w[7], w[8], w[9]) : Qt.vector4d(0, 0, 0, 0)
            readonly property vector4d distB: w ? Qt.vector4d(w[10], w[11], w[12], w[13]) : Qt.vector4d(0, 0, 0, 0)
            readonly property vector4d row0: w ? Qt.vector4d(w[14], w[15], w[16], 0) : Qt.vector4d(1, 0, 0, 0)
            readonly property vector4d row1: w ? Qt.vector4d(w[17], w[18], w[19], 0) : Qt.vector4d(0, 1, 0, 0)
            readonly property vector4d row2: w ? Qt.vector4d(w[20], w[21], w[22], 0) : Qt.vector4d(0, 0, 1, 0)
            // Couleurs de l'image d'arret (voir playback_color).
            readonly property vector4d colR: w ? Qt.vector4d(w[23], w[24], w[25], 0) : Qt.vector4d(1, 0, 0, 0)
            readonly property vector4d colG: w ? Qt.vector4d(w[26], w[27], w[28], 0) : Qt.vector4d(0, 1, 0, 0)
            readonly property vector4d colB: w ? Qt.vector4d(w[29], w[30], w[31], 0) : Qt.vector4d(0, 0, 1, 0)
            fragmentShader: Qt.resolvedUrl("shaders/rectify.frag.qsb")
        }
        videoPath: root.videoPath
        fps: root.fps
        frameCount: Math.max(1, root.videoFrameCount)
        inFrame: 0
        outFrame: Math.max(0, root.videoFrameCount - 1)
        playing: root.playing && !root.framePlay

        onFrameSyncRequested: function(f) {
            if (root.isLeft)
                Measure.seekFromLeftAbsFrame(f)
        }

        onPlayheadChanged: function(f) {
            if (root.playing && root.isLeft)
                Measure.seekFromLeftAbsFrame(f)
        }
    }

    // `player.frame` n'est pilote qu'a l'arret. Pendant la lecture, absFrame
    // suit le playhead du lecteur gauche : le reinjecter dans les lecteurs
    // declenchait un pause/seek/play par notification de position
    // (SyncVideoPlayer.applySeek), et faisait saccader la vue droite qui,
    // elle, decode a son propre rythme. La page Synchronisation ne pousse
    // rien pendant le play - c'est pour cela qu'elle reste fluide.
    Binding {
        target: player
        property: "frame"
        value: root.absFrame
        when: !root.playing
        restoreMode: Binding.RestoreNone
    }

    VideoOverlayCanvas {
        id: overlay
        objectName: "videoOverlayCanvas"
        z: 7
        anchors.fill: parent
        frameWidth: root.frameWidth
        frameHeight: root.frameHeight
        boxes: root.isLeft ? Fish.overlayBoxes : Fish.overlayBoxesRight
        trails: root.isLeft && Fish.showTrails ? Fish.overlayTrails : []
        behaviorMarkers: root.isLeft ? Fish.overlayBehaviorMarkers : []
        epipolarYs: Measure.epipolarLinesY
        showTrails: Fish.showTrails && root.isLeft
        // Une epipolaire est une horizontale DANS l'image rectifiee. Sur
        // l'image brute, la distorsion la courbe : la tracer droite mentirait
        // sur la geometrie. Tant que la vue montre le brut, on ne la trace
        // pas plutot que de la tracer faux.
        showEpipolar: Measure.epipolar && !Measure.overlayRemapActive
        isLeft: root.isLeft
        viewScale: root._viewScale
        contentOx: root._contentOx
        contentOy: root._contentOy
        selectedBoxIndex: root.chosenBoxIndex
        following: root.followBusy
        numbers: root.fishNumbers
        hoveredBoxIndex: root._hoveredManualIndex
        editingBoxIndex: root._editingManualIndex
        handlesBoxIndex: root._manualEditActive
            ? (root._editingManualIndex >= 0
                ? root._editingManualIndex : root._selectedManualIndex)
            : -1
        editingBox: root._manualEditBox
        // Le poisson ouvert, des deux côtés : son cadre à gauche, son
        // report sur la même ligne à droite, la même étiquette.
        focusBox: typeof Fish === "undefined" ? null
            : (root.isLeft ? Fish.focusBox
               : (Fish.focusBoxRight !== undefined ? Fish.focusBoxRight : null))
        // Cible de marquage ponctuel. `Pecks` n'existe pas dans les harnais de
        // test qui montent cette vue seule : le garde est obligatoire.
        peckBox: (root.isLeft && typeof Pecks !== "undefined" && Pecks.armed)
            ? Pecks.trackBox : null
        peckColor: typeof Pecks !== "undefined" ? Pecks.typeColor : "#f59e0b"
        peckSymbol: typeof Pecks !== "undefined" ? Pecks.typeSymbol : "●"
        peckIcon: typeof Pecks !== "undefined" && Pecks.typeIcon !== undefined ? Pecks.typeIcon : ""
        peckMarked: typeof Pecks !== "undefined" && Pecks.currentFrameMarked
        // Instants du poisson ouvert posés à l'image affichée (fiche, touche).
        instantMarks: {
            if (!root.isLeft || typeof Data === "undefined" || !Data.selectedFishEventMarkers)
                return []
            const here = root.absFrame
            return Data.selectedFishEventMarkers.filter(function(m) {
                return m.scope === "instant" && m.frameAbs === here
            })
        }
        peckLabel: (typeof Pecks !== "undefined" && Pecks.armed)
            ? Pecks.selectedTrackLabel + (Pecks.currentFrameMarked ? " · " + Pecks.typeLabel : "") : ""
        // Pendant un glissement de la barre, l'image defile sans que la frame
        // courante change : les boites de la frame de depart seraient fausses.
        visible: root.showOverlays && root.frameWidth > 0 && !root._scrubbing

        onBoxTrackPicked: function(trackId, boxIndex) {
            if (typeof Fish !== "undefined")
                Fish.selectTrackFromBox(trackId, boxIndex)
            if (typeof Data !== "undefined") {
                Data.setSelectedTrackFromId(trackId)
                Data.selectBoxIndex(boxIndex)
            }
        }
    }

    Column {
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.margins: 8
        spacing: 4
        z: 2

        // Étiquette de la caméra : police de l'interface, casse normale. La
        // rectification n'a pas à être annoncée (« rect. » ne disait rien à
        // l'utilisateur) ; l'info secondaire passe dessous, plus petite.
        Rectangle {
            objectName: "viewSideBadge"
            width: camBadge.implicitWidth + 16
            height: camBadge.implicitHeight + 8
            radius: Theme.radiusSm
            color: Qt.rgba(0.01, 0.03, 0.05, 0.72)
            Text {
                id: camBadge
                objectName: "viewSideLabel"
                anchors.centerIn: parent
                text: sideLabel
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                font.weight: Font.DemiBold
                color: Theme.text
            }
        }

    }

    Item {
        anchors.fill: parent
        z: 4
        visible: frameWidth > 0 && frameHeight > 0

        Canvas {
            id: markers
            anchors.fill: parent
            onPaint: {
                const ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                const s = root._viewScale
                const ox = root._contentOx
                const oy = root._contentOy
                function toDisp(xo, yo) {
                    return Qt.point(ox + xo * s, oy + yo * s)
                }
                // Mesure = vert, sur les deux vues ; point choisi = filet
                // bleu de la sélection. Disque plein avec sa lettre au centre
                // (le centre du disque est le point mesuré).
                const col = Theme.accent
                function drawHandle(pt, label, active) {
                    const d = toDisp(pt.x, pt.y)
                    const r = root.pointRadius + (active ? 2 : 0)
                    ctx.fillStyle = col
                    ctx.strokeStyle = Theme.text
                    ctx.lineWidth = active ? 3 : 2
                    ctx.beginPath()
                    ctx.arc(d.x, d.y, r, 0, 2 * Math.PI)
                    ctx.fill()
                    ctx.stroke()
                    ctx.fillStyle = Theme.text
                    ctx.font = "bold " + Theme.fzSm + "px " + Theme.canvasFontStack
                    ctx.textAlign = "center"
                    ctx.textBaseline = "middle"
                    ctx.fillText(label, d.x, d.y + 0.5)
                    ctx.textAlign = "start"
                    ctx.textBaseline = "alphabetic"
                }
                if (root._hasA && root._hasB) {
                    const da = toDisp(root.pointADisplay.x, root.pointADisplay.y)
                    const db = toDisp(root.pointBDisplay.x, root.pointBDisplay.y)
                    ctx.strokeStyle = col
                    ctx.lineWidth = 2
                    ctx.beginPath()
                    ctx.moveTo(da.x, da.y)
                    ctx.lineTo(db.x, db.y)
                    ctx.stroke()
                }
                if (root._hasA)
                    drawHandle(root.pointADisplay, "A", root._selectedPointIndex === 0)
                if (root._hasB)
                    drawHandle(root.pointBDisplay, "B", root._selectedPointIndex === 1)
            }
        }

        Connections {
            target: root
            function onPointAChanged() {
                root._normalizePointSelection()
                markers.requestPaint()
            }
            function onPointBChanged() {
                root._normalizePointSelection()
                markers.requestPaint()
            }
            function onPointADisplayChanged() { markers.requestPaint() }
            function onPointBDisplayChanged() { markers.requestPaint() }
            function onFrameWidthChanged() { markers.requestPaint() }
            function onWidthChanged() { markers.requestPaint() }
            function onHeightChanged() { markers.requestPaint() }
            function onViewZoomChanged() { markers.requestPaint() }
            function onPanXChanged() { markers.requestPaint() }
            function onPanYChanged() { markers.requestPaint() }
            function on_SelectedPointIndexChanged() { markers.requestPaint() }
        }
    }

    property int _dragIndex: -1
    property int _selectedPointIndex: -1
    property int _hoverPointIndex: -1
    // Échap ferme la loupe et le voile hors zone mesurable jusqu'au
    // prochain mouvement du pointeur : le pointeur resté sur A les gardait
    // (« Cliquer pour sélectionner A » et un rectangle pâle, recette finale
    // du 29/11, capture 02-1c2-doute).
    property bool _loupeDismissed: false
    property real _dismissX: 0
    property real _dismissY: 0
    // Déplacement du pointeur (px) qui rouvre la loupe après Échap.
    readonly property real loupeWakeDistance: 3
    function dismissLoupe() {
        root._loupeDismissed = true
        root._dismissX = pointer.mouseX
        root._dismissY = pointer.mouseY
        root._hoverPointIndex = -1
    }
    property int _rightSelectedBoxIndex: -1
    property real _pressX: 0
    property real _pressY: 0
    property bool _drawingManual: false
    property bool _pendingPointPlace: false
    // Clic gauche sans glisser : -1 rien, sinon le cadre à choisir ;
    // `_pendingRelease` : lâcher le poisson enregistré (clic dans le vide).
    property int _pendingChoose: -1
    property bool _pendingRelease: false
    property real _manualIx1: 0
    property real _manualIy1: 0
    property real _manualIx2: 0
    property real _manualIy2: 0
    property int _hoveredManualIndex: -1
    property int _editingManualIndex: -1
    // Selectionner une bbox manuelle la rendait immediatement
    // deplacable : le moindre clic gauche dessus declenchait une
    // modification, laquelle vide la selection (_invalidate_box_selection)
    // - et « Mesurer » n'avait alors plus de cible. L'edition doit
    // desormais etre armee explicitement par le crayon.
    property int _manualEditArmed: -1
    // Glisser sur la bbox selectionnee mais non armee : on ne deplace pas
    // (edition non armee) et on ne trace surtout pas une nouvelle bbox
    // par-dessus. Le glisser est simplement ignore.
    property bool _blockManualDraw: false
    property string _manualEditHandle: ""
    property real _manualEditStartX: 0
    property real _manualEditStartY: 0
    property bool _manualEditChanged: false
    property var _manualEditOrigin: ({ "valid": false })
    property var _manualEditBox: ({ "valid": false })
    readonly property int _selectedManualIndex: root._isEditableBoxIndex(
        root._rightSelectedBoxIndex) ? root._rightSelectedBoxIndex : -1

    readonly property bool _manualEditActive:
        root._selectedManualIndex >= 0
        && root._manualEditArmed === root._selectedManualIndex

    // La sélection d'un cadre vit dans la vue gauche (c'est sur sa vidéo que
    // le cadre existe) : la vue droite en montre le report et lui confie
    // ses clics droits.
    readonly property Item selectionView: root.isLeft || root.linkedPeer === null ? root : root.linkedPeer
    // Cadre du poisson choisi, sur les deux vues : celui du clic droit,
    // sinon celui de la fiche ouverte depuis le registre.
    readonly property int chosenBoxIndex: {
        const picked = root.selectionView._rightSelectedBoxIndex
        if (picked >= 0 || typeof Data === "undefined")
            return picked
        return Data.draftActive || Data.selectedAnnId.length > 0 ? Data.selectedBoxIndex : -1
    }
    // Suivi ouvert ou trajet en calcul (Fish.followState) : rien ne se
    // ferme, rien ne se choisit.
    readonly property bool followBusy: typeof Fish !== "undefined" && Fish !== null
        && Fish.followState.length > 0
    readonly property string followBusyText: qsTr("Arrêtez d'abord le suivi en cours.")
    // Numéros du registre par identifiant de poisson, posés par la page :
    // le même numéro sur l'image, dans la liste et sur la piste.
    property var fishNumbers: ({})
    // Poisson enregistré et non modifié : un clic dans le vide le lâche et ne
    // pose aucun point (E17). Nouveau ou modifié : le clic reste un point.
    readonly property bool pointsOpen: typeof Data !== "undefined"
        && (Data.draftActive || Data.registryRowDirty === true)
    readonly property bool savedChosen: typeof Data !== "undefined"
        && !Data.draftActive && Data.selectedAnnId.length > 0 && !root.pointsOpen

    function _boxAt(index) {
        if (!overlay.boxes || index < 0 || index >= overlay.boxes.length)
            return null
        return overlay.boxes[index]
    }

    function _normalizePointSelection() {
        if ((root._selectedPointIndex === 0 && !root._hasA)
                || (root._selectedPointIndex === 1 && !root._hasB))
            root._selectedPointIndex = -1
    }

    // Au zoom, un pixel image vaut plusieurs pixels ecran : la souris ne
    // permet plus de viser le pixel voulu. Les fleches deplacent le point
    // selectionne d'un pixel image, dix avec Maj.
    readonly property int _nudgeStep: 1
    readonly property int _nudgeStepFast: 10

    // Chaque appui vaut un glisser complet ; recalculer la mesure a chaque
    // fois (et journaliser le calcul) noierait la console des que la touche
    // est maintenue. On attend donc la fin de la rafale.
    Timer {
        id: nudgeCommit
        interval: 250
        onTriggered: root.pointDragFinished()
    }

    function _nudgeSelectedPoint(dx, dy) {
        const index = root._selectedPointIndex
        if (index < 0 || !root.interactionEnabled || root.playing)
            return false
        const pt = index === 0 ? root.pointA : root.pointB
        if (pt.x < 0 || pt.y < 0)
            return false
        const maxX = Math.max(1, root.frameWidth) - 1
        const maxY = Math.max(1, root.frameHeight) - 1
        const x = Math.max(0, Math.min(pt.x + dx, maxX))
        const y = Math.max(0, Math.min(pt.y + dy, maxY))
        // Le point colle deja au bord : la touche reste avalee, sinon buter
        // sur le cadre ferait defiler les images par surprise.
        if (x !== pt.x || y !== pt.y) {
            root.pointMoved(index, x, y)
            markers.requestPaint()
            nudgeCommit.restart()
        }
        return true
    }

    // Touches du point tenu : flèches (1 px image, 10 avec Maj), Suppr ou
    // Retour arrière pour le retirer. Faux sans point tenu : la touche file.
    function handlePointKey(event) {
        if (root._selectedPointIndex < 0)
            return false
        if (event.key === Qt.Key_Delete || event.key === Qt.Key_Backspace) {
            const index = root._selectedPointIndex
            root._selectedPointIndex = -1
            root._dragIndex = -1
            root.pointDeleteRequested(index)
            return true
        }
        if (event.key !== Qt.Key_Left && event.key !== Qt.Key_Right
                && event.key !== Qt.Key_Up && event.key !== Qt.Key_Down)
            return false
        // Tant qu'un point est tenu, les flèches lui appartiennent : elles
        // ne défilent plus les images (Échap rend la main au transport).
        const step = (event.modifiers & Qt.ShiftModifier) ? root._nudgeStepFast : root._nudgeStep
        const dx = event.key === Qt.Key_Left ? -step : (event.key === Qt.Key_Right ? step : 0)
        const dy = event.key === Qt.Key_Up ? -step : (event.key === Qt.Key_Down ? step : 0)
        return root._nudgeSelectedPoint(dx, dy)
    }

    // Échap, du plus local au plus large : modification de cadre en cours,
    // crayon armé, point tenu. Faux : rien à annuler dans cette vue.
    function handleEscape() {
        root.dismissLoupe()
        if (root.linkedPeer)
            root.linkedPeer.dismissLoupe()
        if (root._editingManualIndex >= 0) {
            root._finishManualEdit(false)
            return true
        }
        if (root._manualEditActive) {
            root._manualEditArmed = -1
            return true
        }
        if (root._selectedPointIndex >= 0) {
            root._selectedPointIndex = -1
            return true
        }
        return false
    }

    // Échap sans rien à annuler : ferme la fiche du poisson (plus rien de
    // choisi ni en modification sur la vidéo), ou retire la sélection.
    function closeFicheOrSelection() {
        if (typeof Data !== "undefined" && (Data.draftActive || Data.selectedAnnId.length > 0)) {
            if (root.followBusy)
                Data.setStatusText(root.followBusyText)
            else
                Data.clearSelection()
            return
        }
        root._clearBoxSelection()
    }

    // Le pointeur est-il sur le cadre du poisson choisi (cadre de la liste,
    // ou cadre de la fiche ouverte depuis le registre) ?
    function _insideChosen(mx, my) {
        const hit = overlay._hitBox(mx, my)
        if (hit && hit.boxIndex === root.chosenBoxIndex)
            return true
        return overlay._hitFocusBox(mx, my)
    }
    // Un clic gauche ici choisirait-il un poisson ? Oui sur le cadre d'un
    // autre poisson, hors pose de points (poisson nouveau ou modifié).
    function _clickWouldChoose(mx, my) {
        if (!root.interactionEnabled || root.pointsOpen || root._manualEditActive)
            return false
        if (pointer.findHandleHit(mx, my) >= 0)
            return false
        const hit = overlay._hitBox(mx, my)
        return !!hit && hit.boxIndex !== root.chosenBoxIndex && !overlay._hitFocusBox(mx, my)
    }

    function _isEditableBoxIndex(index) {
        const box = root._boxAt(index)
        return box !== null && box.stereoProjected !== true
    }

    function _manualHit(mx, my) {
        const hit = overlay._hitBox(mx, my)
        if (!hit || !root._isEditableBoxIndex(hit.boxIndex))
            return null
        return hit
    }

    function _selectBoxByRightClick(index) {
        const box = root._boxAt(index)
        if (!box)
            return
        root._finishManualEdit(false)
        // Le clic droit selectionne, comme sur n'importe quelle bbox :
        // il n'arme jamais l'edition.
        root._manualEditArmed = -1
        root._rightSelectedBoxIndex = index
        root._selectedPointIndex = -1
        if (typeof Fish !== "undefined")
            Fish.selectTrackFromBox(
                box.trackId !== undefined ? box.trackId : -1, index)
        if (typeof Data !== "undefined") {
            Data.setSelectedTrackFromId(
                box.trackId !== undefined ? box.trackId : -1)
            // selectBoxExplicit ouvre la fiche du poisson et pose lui-même un
            // statut qui décrit la taxonomie préremplie. Le remplacer par un
            // rappel d'édition de bbox cacherait justement ce qui vient
            // d'arriver dans le panneau de droite.
            Data.selectBoxExplicit(index)
            // Ce que l'on peut faire du cadre reste utile à dire, mais en
            // complément du statut de la fiche, jamais à sa place.
            Data.appendStatusText(qsTr("crayon : déplacer ou redimensionner · × : supprimer le cadre"))
        }
    }

    // « Désélectionner » ou un enregistrement referment la fiche : le cadre
    // ne doit plus s'afficher « Sélectionné » sur la vue (capture PV n° 3 :
    // bandeau « Sélection retirée » sous un cadre encore marqué). On ne
    // touche pas à un cadre en cours de modification.
    function _dropStaleSelection() {
        if (typeof Data === "undefined" || root._rightSelectedBoxIndex < 0 || root._manualEditActive)
            return
        if (Data.draftActive || Data.selectedAnnId.length > 0 || Data.selectedBoxIndex >= 0)
            return
        root._manualEditArmed = -1
        root._rightSelectedBoxIndex = -1
    }
    Connections {
        target: typeof Data !== "undefined" ? Data : null
        ignoreUnknownSignals: true
        function onDraftChanged() { root._dropStaleSelection() }
        function onSelectedBoxIndexChanged() { root._dropStaleSelection() }
        function onSelectedAnnIdChanged() { root._dropStaleSelection() }
        // Fiche refermée (lien, Échap, enregistrement) : plus rien de
        // choisi ni en modification sur la vidéo, crayon armé compris
        // (retour terrain : « là, c'est encore sélectionné »).
        function onSelectionCleared() {
            root._finishManualEdit(false)
            root._manualEditArmed = -1
            root._rightSelectedBoxIndex = -1
            root._selectedPointIndex = -1
            root._hoveredManualIndex = -1
        }
    }

    function _clearBoxSelection() {
        root._finishManualEdit(false)
        root._manualEditArmed = -1
        root._rightSelectedBoxIndex = -1
        if (typeof Fish !== "undefined")
            Fish.setSelectedFishIndex(-1)
        if (typeof Data !== "undefined") {
            Data.setSelectedTrackFromId(-1)
            Data.selectBoxIndex(-1)
        }
    }

    function _handlePoints(box) {
        if (!box)
            return []
        const p1 = overlay._toDisp(box.x1, box.y1)
        const p2 = overlay._toDisp(box.x2, box.y2)
        const cx = (p1.x + p2.x) / 2
        const cy = (p1.y + p2.y) / 2
        return [
            { name: "nw", x: p1.x, y: p1.y },
            { name: "n",  x: cx,   y: p1.y },
            { name: "ne", x: p2.x, y: p1.y },
            { name: "e",  x: p2.x, y: cy },
            { name: "se", x: p2.x, y: p2.y },
            { name: "s",  x: cx,   y: p2.y },
            { name: "sw", x: p1.x, y: p2.y },
            { name: "w",  x: p1.x, y: cy }
        ]
    }

    function _manualHandleHit(mx, my, index) {
        if (index !== root._selectedManualIndex || !root._manualEditActive)
            return ""
        const points = root._handlePoints(root._boxAt(index))
        const hitRadius = Math.max(11, overlay.handleSize)
        for (let i = 0; i < points.length; i++) {
            const dx = points[i].x - mx
            const dy = points[i].y - my
            if (Math.sqrt(dx * dx + dy * dy) <= hitRadius)
                return points[i].name
        }
        return ""
    }

    function _beginManualEdit(index, handle, mx, my) {
        const box = root._boxAt(index)
        if (!box)
            return
        const p = pointer.imageCoords(mx, my)
        root._editingManualIndex = index
        root._manualEditHandle = handle.length > 0 ? handle : "move"
        root._manualEditStartX = p.x
        root._manualEditStartY = p.y
        root._manualEditChanged = false
        root._manualEditOrigin = {
            valid: true, x1: box.x1, y1: box.y1, x2: box.x2, y2: box.y2
        }
        root._manualEditBox = {
            valid: true, x1: box.x1, y1: box.y1, x2: box.x2, y2: box.y2
        }
    }

    function _updateManualEdit(mx, my) {
        if (root._editingManualIndex < 0 || !root._manualEditOrigin.valid)
            return
        const p = pointer.imageCoords(mx, my)
        const o = root._manualEditOrigin
        let x1 = o.x1
        let y1 = o.y1
        let x2 = o.x2
        let y2 = o.y2
        const handle = root._manualEditHandle
        const minSize = 6
        if (handle === "move") {
            let dx = p.x - root._manualEditStartX
            let dy = p.y - root._manualEditStartY
            dx = Math.max(-o.x1, Math.min(root.frameWidth - o.x2, dx))
            dy = Math.max(-o.y1, Math.min(root.frameHeight - o.y2, dy))
            x1 += dx; x2 += dx
            y1 += dy; y2 += dy
        } else {
            if (handle.indexOf("w") >= 0)
                x1 = Math.min(p.x, o.x2 - minSize)
            if (handle.indexOf("e") >= 0)
                x2 = Math.max(p.x, o.x1 + minSize)
            if (handle.indexOf("n") >= 0)
                y1 = Math.min(p.y, o.y2 - minSize)
            if (handle.indexOf("s") >= 0)
                y2 = Math.max(p.y, o.y1 + minSize)
        }
        root._manualEditBox = {
            valid: true, x1: x1, y1: y1, x2: x2, y2: y2
        }
        root._manualEditChanged = Math.abs(x1 - o.x1) > 0.01
            || Math.abs(y1 - o.y1) > 0.01
            || Math.abs(x2 - o.x2) > 0.01
            || Math.abs(y2 - o.y2) > 0.01
    }

    function _finishManualEdit(commitChanges) {
        const index = root._editingManualIndex
        const box = root._manualEditBox
        const changed = root._manualEditChanged
        root._editingManualIndex = -1
        root._manualEditHandle = ""
        root._manualEditOrigin = ({ "valid": false })
        root._manualEditBox = ({ "valid": false })
        root._manualEditChanged = false
        if (!commitChanges || !changed || index < 0 || !box.valid
                || typeof Fish === "undefined")
            return
        if (Fish.updateBox(index, box.x1, box.y1, box.x2, box.y2)
                && typeof Data !== "undefined")
            Data.selectBoxIndex(index)
    }

    function _deleteSelectedManualBox() {
        const index = root._selectedManualIndex
        if (index < 0 || typeof Fish === "undefined")
            return
        root._finishManualEdit(false)
        root._manualEditArmed = -1
        if (Fish.removeBox(index)) {
            root._hoveredManualIndex = -1
            root._rightSelectedBoxIndex = -1
            if (typeof Data !== "undefined")
                Data.selectBoxIndex(-1)
        }
    }

    function _cursorForHandle(handle) {
        if (handle === "n" || handle === "s")
            return Qt.SizeVerCursor
        if (handle === "e" || handle === "w")
            return Qt.SizeHorCursor
        if (handle === "nw" || handle === "se")
            return Qt.SizeFDiagCursor
        if (handle === "ne" || handle === "sw")
            return Qt.SizeBDiagCursor
        return Qt.SizeAllCursor
    }

    function _interactionCursor(mx, my) {
        if (pointer.panning)
            return Qt.ClosedHandCursor
        if (root.panKeyHeld)
            return Qt.OpenHandCursor
        if (!pointer.enabled || !root.interactionEnabled)
            return Qt.ArrowCursor
        if (!root.playing && root._clickWouldChoose(mx, my))
            return Qt.PointingHandCursor
        if (root._dragIndex >= 0)
            return Qt.ClosedHandCursor
        if (pointer.findHandleHit(mx, my) >= 0)
            return Qt.OpenHandCursor
        if (root._editingManualIndex >= 0)
            return root._cursorForHandle(root._manualEditHandle)
        const handle = root._manualHandleHit(mx, my, root._selectedManualIndex)
        if (handle.length > 0)
            return root._cursorForHandle(handle)
        const hit = root._manualHit(mx, my)
        if (root._manualEditActive && hit
                && hit.boxIndex === root._selectedManualIndex)
            return Qt.SizeAllCursor
        return Qt.CrossCursor
    }

    function _manualActionRect() {
        let box = null
        if (root._editingManualIndex >= 0 && root._manualEditBox.valid)
            box = root._manualEditBox
        else
            box = root._boxAt(root._selectedManualIndex)
        if (!box)
            return { valid: false, x: 0, y: 0, width: 0, height: 0 }
        const r = root.displayRectFromImage(box.x1, box.y1, box.x2, box.y2)
        r.valid = true
        return r
    }

    function displayRectFromImage(ix1, iy1, ix2, iy2) {
        const s = _viewScale
        const ox = _contentOx
        const oy = _contentOy
        const x1 = Math.min(ix1, ix2)
        const y1 = Math.min(iy1, iy2)
        const x2 = Math.max(ix1, ix2)
        const y2 = Math.max(iy1, iy2)
        return {
            x: ox + x1 * s,
            y: oy + y1 * s,
            width: Math.max(1, (x2 - x1) * s),
            height: Math.max(1, (y2 - y1) * s)
        }
    }

    Rectangle {
        objectName: "drawingBoxOutline"
        z: 5
        visible: root._drawingManual
        color: "transparent"
        // Cadre en cours de tracé : couleur de la sélection, comme le cadre
        // choisi qu'il deviendra.
        border.color: Theme.accentText
        border.width: 2
        x: root.displayRectFromImage(
            root._manualIx1, root._manualIy1, root._manualIx2, root._manualIy2).x
        y: root.displayRectFromImage(
            root._manualIx1, root._manualIy1, root._manualIx2, root._manualIy2).y
        width: root.displayRectFromImage(
            root._manualIx1, root._manualIy1, root._manualIx2, root._manualIy2).width
        height: root.displayRectFromImage(
            root._manualIx1, root._manualIy1, root._manualIx2, root._manualIy2).height
    }

    // Le cadre choisi montre son crayon et sa croix : ils se passent de
    // phrase (la bulle « Sélectionnée · crayon pour modifier · × pour
    // supprimer » est partie le 18/12/2026). Seule l'édition, une fois armée,
    // dit ses gestes.
    readonly property bool _manualActionsShown: root.isLeft && root._selectedManualIndex >= 0
        && !root.playing && !root._drawingManual

    Rectangle {
        id: manualEditHint
        objectName: "manualEditHint"
        z: 11
        visible: root._manualActionsShown && root._manualEditActive
        height: 24
        width: Math.min(Math.max(0, root.width - 16), manualHintText.implicitWidth + 14)
        radius: Theme.radiusSm
        color: Qt.rgba(0.01, 0.03, 0.05, 0.88)
        border.color: Theme.accent
        border.width: 1
        x: {
            const r = root._manualActionRect()
            return Math.max(8, Math.min(root.width - width - 8, r.x))
        }
        y: {
            const r = root._manualActionRect()
            const below = r.y + r.height + 8
            return below + height <= root.height - 8
                ? below : Math.max(8, r.y - height - 8)
        }

        Text {
            id: manualHintText
            anchors.fill: parent
            anchors.leftMargin: 7
            anchors.rightMargin: 7
            text: qsTr("Édition : glisser pour déplacer · poignées pour redimensionner · Échap pour terminer")
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzSm
            font.weight: Font.DemiBold
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
    }

    // Crayon : arme l'edition de la bbox selectionnee, manuelle ou IA. Sans lui,
    // selectionner suffisait a la rendre deplacable, et le premier clic
    // gauche la modifiait - ce qui vidait la selection et privait
    // « Mesurer » de sa cible.
    Rectangle {
        id: editManualButton
        objectName: "editSelectedBoxButton"
        z: 12
        visible: root._manualActionsShown
        width: 26
        height: 26
        radius: 13
        color: root._manualEditActive
            ? Theme.accent
            : (editManualMouse.containsMouse ? Theme.accentHover : Theme.accentSoft)
        border.color: Theme.accentText
        border.width: 1
        x: {
            const r = root._manualActionRect()
            const outside = r.x - width - 7
            return outside >= 6
                ? outside : Math.min(root.width - width - 6, r.x + 5)
        }
        y: {
            const r = root._manualActionRect()
            return Math.max(6, Math.min(root.height - height - 6, r.y + 5))
        }

        // Segoe UI n'a aucun glyphe crayon (U+270E, U+270F, U+2710 absents) :
        // un Text afficherait un carre vide. On dessine donc l'icone.
        Canvas {
            anchors.centerIn: parent
            width: 16
            height: 16
            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                ctx.fillStyle = "#ffffff"
                ctx.strokeStyle = "#ffffff"
                ctx.lineWidth = 1
                ctx.beginPath()
                ctx.moveTo(2.0, 14.0)
                ctx.lineTo(4.6, 13.2)
                ctx.lineTo(13.2, 4.6)
                ctx.lineTo(11.4, 2.8)
                ctx.lineTo(2.8, 11.4)
                ctx.closePath()
                ctx.fill()
                ctx.beginPath()
                ctx.moveTo(2.8, 11.4)
                ctx.lineTo(4.6, 13.2)
                ctx.stroke()
            }
        }

        ToolTip.visible: editManualMouse.containsMouse
        ToolTip.text: root._manualEditActive
            ? qsTr("Terminer la modification")
            : qsTr("Modifier cette bbox (déplacer, redimensionner)")
        Accessible.name: qsTr("Modifier le cadre sélectionné")

        MouseArea {
            id: editManualMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: {
                if (root._manualEditActive) {
                    root._finishManualEdit(true)
                    root._manualEditArmed = -1
                } else {
                    root._manualEditArmed = root._selectedManualIndex
                }
            }
        }
    }

    Rectangle {
        id: deleteManualButton
        objectName: "deleteSelectedBoxButton"
        z: 12
        visible: root._manualActionsShown
        width: 26
        height: 26
        radius: 13
        color: deleteManualMouse.containsMouse ? Theme.surfaceHover : Theme.surface
        border.color: Theme.border2
        border.width: 1
        x: {
            const r = root._manualActionRect()
            const outside = r.x + r.width + 7
            return outside + width <= root.width - 6
                ? outside : Math.max(6, r.x + r.width - width - 5)
        }
        y: {
            const r = root._manualActionRect()
            return Math.max(6, Math.min(root.height - height - 6, r.y + 5))
        }

        Text {
            anchors.centerIn: parent
            text: "×"
            color: Theme.text
            font.pixelSize: Theme.fzXl
            font.weight: Font.Bold
        }

        ToolTip.visible: deleteManualMouse.containsMouse
        ToolTip.text: qsTr("Supprimer ce cadre")
        Accessible.name: qsTr("Supprimer le cadre sélectionné")

        MouseArea {
            id: deleteManualMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root._deleteSelectedManualBox()
        }
    }

    // « Quand il y a une bouchee, ca fait un petit pop du logo sur la frame ou
    // on a vu la bouchee. » Un seul element pour toute la vue : deux bouchees
    // rapprochees redemarrent la meme animation au lieu d'en empiler deux, et
    // rien n'est peint ni compose quand elle ne tourne pas.
    Item {
        id: peckPop
        objectName: "peckPopBadge"
        z: 9
        visible: root.isLeft && peckPopAnim.running
        width: 44
        height: 44

        // Position du poisson sur CETTE image, deja recalee sur l'image
        // affichee par le controleur : rien a convertir ici.
        property real imgX: 0
        property real imgY: 0
        // Pictogramme de la pastille (nom intégré, image, ou ancien caractère).
        property string symbol: "●"
        property color tint: "#f59e0b"
        property real grow: 1.0
        property real fade: 0.0

        x: root._contentOx + peckPop.imgX * root._viewScale - width / 2
        y: root._contentOy + peckPop.imgY * root._viewScale - height / 2

        Rectangle {
            anchors.centerIn: parent
            width: parent.width
            height: parent.height
            radius: width / 2
            color: "transparent"
            border.color: peckPop.tint
            border.width: 3
            opacity: peckPop.fade * 0.85
            scale: peckPop.grow
        }

        EventSymbol {
            anchors.centerIn: parent
            width: 28
            height: 28
            icon: peckPop.symbol
            symbol: peckPop.symbol
            tint: peckPop.tint
            opacity: peckPop.fade
            scale: 0.75 + 0.45 * peckPop.grow
        }

        SequentialAnimation {
            id: peckPopAnim
            ParallelAnimation {
                NumberAnimation {
                    target: peckPop; property: "fade"
                    from: 0; to: 1; duration: 70
                }
                NumberAnimation {
                    target: peckPop; property: "grow"
                    from: 0.35; to: 1.2; duration: 170
                    easing.type: Easing.OutBack
                }
            }
            PauseAnimation { duration: 150 }
            ParallelAnimation {
                NumberAnimation {
                    target: peckPop; property: "fade"
                    to: 0; duration: 240; easing.type: Easing.InQuad
                }
                NumberAnimation {
                    target: peckPop; property: "grow"
                    to: 1.65; duration: 240; easing.type: Easing.InQuad
                }
            }
        }
    }

    Connections {
        // `Pecks` n'existe pas dans les harnais qui montent la vue seule, et
        // la vue droite n'a pas de marqueur : dans les deux cas, pas de cible.
        target: (root.isLeft && typeof Pecks !== "undefined") ? Pecks : null
        function onPeckPopped(x, y, symbol, color, label) {
            peckPop.imgX = x
            peckPop.imgY = y
            peckPop.symbol = (symbol && symbol.length > 0) ? symbol : "●"
            peckPop.tint = (color && color.length > 0) ? color : "#f59e0b"
            peckPopAnim.restart()
        }
    }

    MouseArea {
        id: pointer
        anchors.fill: parent
        z: 10
        hoverEnabled: true
        enabled: frameWidth > 0
        // Bouton du milieu : glisser deplace la vue zoomee.
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        focus: true

        property bool panning: false
        property real _panStartX: 0
        property real _panStartY: 0
        property real _panOriginX: 0
        property real _panOriginY: 0
        objectName: "measurePointer"
        cursorShape: root._interactionCursor(mouseX, mouseY)

        function imageCoords(mx, my) {
            const iw = Math.max(1, frameWidth)
            const ih = Math.max(1, frameHeight)
            const s = root._viewScale
            const ox = root._contentOx
            const oy = root._contentOy
            const x = Math.max(0, Math.min((mx - ox) / s, iw - 1))
            const y = Math.max(0, Math.min((my - oy) / s, ih - 1))
            return { x: x, y: y }
        }

        function findHandleHit(mx, my) {
            function dist(pt) {
                if (pt.x < 0)
                    return 9999
                const s = root._viewScale
                const ox = root._contentOx
                const oy = root._contentOy
                const dx = ox + pt.x * s - mx
                const dy = oy + pt.y * s - my
                return Math.sqrt(dx * dx + dy * dy)
            }
            const distanceA = root._hasA ? dist(root.pointA) : 9999
            const distanceB = root._hasB ? dist(root.pointB) : 9999
            const nearest = distanceA <= distanceB ? 0 : 1
            const nearestDistance = nearest === 0 ? distanceA : distanceB
            return nearestDistance < root._hitDist ? nearest : -1
        }

        onPressed: function(mouse) {
            pointer.forceActiveFocus()
            root.interacted()
            root.viewPressed()
            pointer.zoomedByDoubleClick = false
            if (mouse.button === Qt.MiddleButton
                    || (mouse.button === Qt.LeftButton && root.panKeyHeld)) {
                // Le deplacement ne touche ni aux points ni aux boites : il
                // reste permis en lecture comme a l'arret. Bouton du milieu,
                // ou Espace maintenu + bouton gauche (aucun point posé).
                if (mouse.button === Qt.LeftButton)
                    root.panKeyUsed()
                pointer.panning = true
                pointer._panStartX = mouse.x
                pointer._panStartY = mouse.y
                pointer._panOriginX = root.panX
                pointer._panOriginY = root.panY
                mouse.accepted = true
                return
            }
            if (!root.interactionEnabled)
                return

            root._pendingPointPlace = false
            root._pendingChoose = -1
            root._pendingRelease = false
            if (mouse.button === Qt.RightButton) {
                // Sur la vue droite, le cadre cliqué est le report du cadre
                // de même index à gauche : c'est le même poisson.
                const hit = overlay._hitBox(mouse.x, mouse.y)
                if (hit)
                    root.selectionView._selectBoxByRightClick(hit.boxIndex)
                else
                    root._clearBoxSelection()
                mouse.accepted = true
                return
            }

            root._dragIndex = findHandleHit(mouse.x, mouse.y)
            if (root._dragIndex >= 0) {
                root._selectedPointIndex = root._dragIndex
                markers.requestPaint()
                mouse.accepted = true
                return
            }

            // Marquage ponctuel : une piste armée transforme le clic gauche
            // DANS sa bbox en pose de marqueur. Le clic hors de la boîte n'est
            // pas avalé, sinon la mesure deviendrait impossible tant qu'une
            // piste est sélectionnée. Les poignées A/B gardent la priorité :
            // ajuster une mesure reste possible sans désarmer.
            if (root.isLeft && !root.playing && typeof Pecks !== "undefined"
                    && Pecks.armed && overlay._hitPeckBox(mouse.x, mouse.y)) {
                const peckPoint = overlay.imagePointAt(mouse.x, mouse.y)
                // Le clic est consommé même quand la pose est refusée (un
                // marqueur existe déjà sur cette image) : sinon le refus se
                // transformerait en point de mesure posé par surprise.
                Pecks.markFromOverlay(peckPoint.x, peckPoint.y)
                root._pendingPointPlace = false
                root._drawingManual = false
                mouse.accepted = true
                return
            }

            if (root.isLeft && !root.playing) {
                const selectedHandle = root._manualHandleHit(
                    mouse.x, mouse.y, root._selectedManualIndex)
                if (selectedHandle.length > 0) {
                    root._beginManualEdit(
                        root._selectedManualIndex, selectedHandle, mouse.x, mouse.y)
                    root._pendingPointPlace = false
                    mouse.accepted = true
                    return
                }
                const boxHit = overlay._hitBox(mouse.x, mouse.y)
                if (root._manualEditActive && boxHit
                        && boxHit.boxIndex === root._selectedManualIndex) {
                    root._beginManualEdit(
                        root._selectedManualIndex, "", mouse.x, mouse.y)
                    root._pendingPointPlace = false
                    mouse.accepted = true
                    return
                }
            }
            root._selectedPointIndex = -1
            root._pressX = mouse.x
            root._pressY = mouse.y
            root._drawingManual = false
            root._blockManualDraw = false
            if (root.isLeft && !root.playing && !root._manualEditActive
                    && root._selectedManualIndex >= 0) {
                const onSelected = overlay._hitBox(mouse.x, mouse.y)
                root._blockManualDraw = !!onSelected
                    && onSelected.boxIndex === root._selectedManualIndex
            }
            // Hors pose de points : un clic sur un autre cadre choisit ce
            // poisson, un clic dans le vide lâche le poisson enregistré. Le
            // glisser reste le tracé d'un cadre.
            const chooseHit = root._clickWouldChoose(mouse.x, mouse.y)
            if (chooseHit) {
                root._pendingChoose = overlay._hitBox(mouse.x, mouse.y).boxIndex
            } else if (root.savedChosen && !root._insideChosen(mouse.x, mouse.y)) {
                root._pendingRelease = true
            } else {
                root._pendingPointPlace = root.placementEnabled
            }
        }

        onPositionChanged: function(mouse) {
            // Le pointeur bouge vraiment (pas un survol rejoué par la scène
            // au même endroit) : la loupe fermée par Échap peut revenir.
            if (root._loupeDismissed && Math.abs(mouse.x - root._dismissX)
                    + Math.abs(mouse.y - root._dismissY) > root.loupeWakeDistance)
                root._loupeDismissed = false
            if (pointer.panning) {
                if (root.viewZoom > root.minViewZoom + 1e-4) {
                    root.panX = pointer._panOriginX + (mouse.x - pointer._panStartX)
                    root.panY = pointer._panOriginY + (mouse.y - pointer._panStartY)
                    root.clampPan()
                    root._syncPeer()
                }
                return
            }
            root._hoverPointIndex = findHandleHit(mouse.x, mouse.y)
            if (root._editingManualIndex >= 0) {
                root._hoveredManualIndex = root._editingManualIndex
                if (pressed)
                    root._updateManualEdit(mouse.x, mouse.y)
                return
            }
            if (!root.playing) {
                const hoverHit = overlay._hitBox(mouse.x, mouse.y)
                root._hoveredManualIndex = hoverHit ? hoverHit.boxIndex : -1
            } else {
                root._hoveredManualIndex = -1
            }
            if (root._dragIndex >= 0 && (mouse.buttons & Qt.LeftButton)) {
                const p = imageCoords(mouse.x, mouse.y)
                root.pointMoved(root._dragIndex, p.x, p.y)
                markers.requestPaint()
                return
            }
            if ((mouse.buttons & Qt.LeftButton) && !root._drawingManual
                    && !root._blockManualDraw
                    && !root.playing
                    && root.interactionEnabled) {
                const dx = mouse.x - root._pressX
                const dy = mouse.y - root._pressY
                if (Math.sqrt(dx * dx + dy * dy) > 8) {
                    root._pendingPointPlace = false
                    root._pendingChoose = -1
                    root._pendingRelease = false
                    root._drawingManual = true
                    const p1 = imageCoords(root._pressX, root._pressY)
                    root._manualIx1 = p1.x
                    root._manualIy1 = p1.y
                }
            }
            if (root._drawingManual && (mouse.buttons & Qt.LeftButton)) {
                const p2 = imageCoords(mouse.x, mouse.y)
                root._manualIx2 = p2.x
                root._manualIy2 = p2.y
            }
        }

        onReleased: function(mouse) {
            if (mouse.button === Qt.MiddleButton || pointer.panning) {
                pointer.panning = false
                return
            }
            if (mouse.button === Qt.RightButton)
                return
            const blocked = root._blockManualDraw
            root._blockManualDraw = false
            if (root._editingManualIndex >= 0) {
                root._updateManualEdit(mouse.x, mouse.y)
                root._finishManualEdit(true)
                const hoverHit = overlay._hitBox(mouse.x, mouse.y)
                root._hoveredManualIndex = hoverHit ? hoverHit.boxIndex : -1
                return
            }
            if (blocked && !root._pendingPointPlace)
                return
            if (root._drawingManual) {
                const p1 = imageCoords(root._pressX, root._pressY)
                const p2 = imageCoords(mouse.x, mouse.y)
                const x1 = Math.min(p1.x, p2.x)
                const y1 = Math.min(p1.y, p2.y)
                const x2 = Math.max(p1.x, p2.x)
                const y2 = Math.max(p1.y, p2.y)
                root._drawingManual = false
                if (!root.playing && typeof Fish !== "undefined"
                        && (x2 - x1) > 6 && (y2 - y1) > 6) {
                    // Un cadre appartient à la vidéo gauche : tracé à
                    // droite, il y est reporté par la géométrie stéréo.
                    const before = Fish.lastBoxCount
                    if (root.isLeft)
                        Fish.addManualBox(x1, y1, x2, y2)
                    else
                        Fish.addManualBoxFromRight(x1, y1, x2, y2)
                    // Tracer un cadre, c'est choisir ce poisson : sa fiche
                    // s'ouvre, comme au clic droit (tour des pages du
                    // 27/11/2026). L'édition du cadre reste armée par le
                    // crayon seulement. Pendant un suivi, rien ne s'ouvre.
                    if (Fish.lastBoxCount > before && !root.followBusy)
                        root.selectionView._selectBoxByRightClick(Fish.lastBoxCount - 1)
                    else
                        root._clearBoxSelection()
                }
                return
            }
            if (root._dragIndex >= 0) {
                root._dragIndex = -1
                markers.requestPaint()
                root.pointDragFinished()
                return
            }
            if (root._pendingChoose >= 0) {
                const index = root._pendingChoose
                root._pendingChoose = -1
                if (root.followBusy)
                    Data.setStatusText(root.followBusyText)
                else
                    root.selectionView._selectBoxByRightClick(index)
                return
            }
            if (root._pendingRelease) {
                root._pendingRelease = false
                root.closeFicheOrSelection()
                return
            }
            if (root._pendingPointPlace) {
                root._pendingPointPlace = false
                const p = imageCoords(mouse.x, mouse.y)
                root.pointPlaced(p.x, p.y)
                pointer.justPlaced = true
                justPlacedTimer.restart()
            }
        }

        // Double-clic sur le poisson choisi : on le cadre. Le premier clic a
        // pu poser un point, le second ne doit pas en poser un autre.
        property bool justPlaced: false
        property bool zoomedByDoubleClick: false
        Timer {
            id: justPlacedTimer
            interval: Application.styleHints.mouseDoubleClickInterval
            onTriggered: pointer.justPlaced = false
        }
        onDoubleClicked: function(mouse) {
            if (mouse.button !== Qt.LeftButton || root.playing)
                return
            const hit = overlay._hitBox(mouse.x, mouse.y)
            if (!hit || root.chosenBoxIndex < 0 || hit.boxIndex !== root.chosenBoxIndex)
                return
            root._pendingPointPlace = false
            root._drawingManual = false
            pointer.zoomedByDoubleClick = true
            if (pointer.justPlaced) {
                pointer.justPlaced = false
                root.lastPointUndoRequested()
            }
            root.fishZoomRequested()
        }

        onCanceled: {
            pointer.panning = false
            root._pendingChoose = -1
            root._pendingRelease = false
            root._finishManualEdit(false)
            root._drawingManual = false
            root._blockManualDraw = false
            root._pendingPointPlace = false
            if (root._dragIndex < 0)
                return
            root._dragIndex = -1
            markers.requestPaint()
            root.pointDragFinished()
        }

        onExited: {
            root._hoverPointIndex = -1
            if (!pressed && root._editingManualIndex < 0)
                root._hoveredManualIndex = -1
        }

        Keys.onPressed: function(event) {
            // Point tenu d'abord (flèches, Suppr), puis cadrage (+ / − / 0,
            // Maj + flèches, haut / bas) ; gauche / droite seules, Retour
            // arrière et Ctrl+Z filent à la page.
            if (root.handlePointKey(event) || root.handleViewKey(event)) {
                event.accepted = true
            } else if (event.key === Qt.Key_Escape) {
                if (!root.handleEscape())
                    root.closeFicheOrSelection()
                event.accepted = true
            }
        }
    }

    Item {
        id: loupeHost
        objectName: "pointLoupe"
        z: 8
        // Seulement quand elle sert : un point à poser sur cette vue, ou un
        // point visé, tenu ou glissé. Le dernier point posé, la vue n'attend
        // plus rien : le pavé × 10 restait sur l'image (recette du 29/11).
        readonly property bool wanted: root.placementEnabled || root._dragIndex >= 0
            || root._hoverPointIndex >= 0 || root._selectedPointIndex >= 0
        visible: wanted
                && !root._loupeDismissed
                && pointer.containsMouse
                && root.rectifiedReady
                && frameImg.status === Image.Ready
                && frameImg.sourceSize.width > 0
        width: root.loupeWidth
        height: root.loupeHeight

        readonly property var map: root.imageMapping(pointer.mouseX, pointer.mouseY)

        // Ce que la loupe ne couvre jamais : le cadre sous le pointeur et les
        // étiquettes peintes (espèce du cadre survolé ou choisi). Visant un
        // poisson pour le mesurer, on lisait la loupe à la place de son nom
        // (retour du 17/12/2026).
        readonly property int avoidPad: Theme.s1
        readonly property var avoidRects: {
            const out = []
            const labels = overlay.paintedLabels || []
            for (let i = 0; i < labels.length; i++)
                out.push(labels[i])
            if (!map.valid)
                return out
            const boxes = overlay.boxes || []
            for (let i = 0; i < boxes.length; i++) {
                const b = boxes[i]
                if (b === undefined || b === null || b.x1 === undefined)
                    continue
                if (map.ix >= b.x1 && map.ix <= b.x2 && map.iy >= b.y1 && map.iy <= b.y2)
                    out.push({
                        "x": root._contentOx + b.x1 * root._viewScale,
                        "y": root._contentOy + b.y1 * root._viewScale,
                        "w": (b.x2 - b.x1) * root._viewScale,
                        "h": (b.y2 - b.y1) * root._viewScale
                    })
            }
            return out
        }
        function _free(px, py) {
            const pad = Theme.s2
            if (px < pad - 0.5 || py < pad - 0.5 || px + width > root.width - pad + 0.5
                    || py + height > root.height - pad + 0.5)
                return false
            const m = avoidPad
            for (let i = 0; i < avoidRects.length; i++) {
                const r = avoidRects[i]
                if (px < r.x + r.w + m && px + width > r.x - m
                        && py < r.y + r.h + m && py + height > r.y - m)
                    return false
            }
            return true
        }

        // Dans le coin de la vue le plus loin du pointeur, parmi ceux qui ne
        // couvrent ni le cadre visé ni une étiquette (décision du 17/12/2026 :
        // « le zoom est au-dessus du curseur », on ne voyait plus le cadre).
        readonly property int gap: 14
        readonly property point place: {
            const pad = Theme.s2
            const mx = pointer.mouseX
            const my = pointer.mouseY
            const inX = Math.max(pad, Math.min(root.width - pad - width, mx - width / 2))
            const inY = Math.max(pad, Math.min(root.height - pad - height, my - height / 2))
            const right = root.width - pad - width
            const bottom = root.height - pad - height
            const corners = [Qt.point(pad, pad), Qt.point(right, pad),
                             Qt.point(pad, bottom), Qt.point(right, bottom)]
            let best = null
            let bestScore = -1
            for (let i = 0; i < corners.length; i++) {
                const c = corners[i]
                // Jamais sur le point visé.
                if (mx >= c.x && mx <= c.x + width && my >= c.y && my <= c.y + height)
                    continue
                const d = Math.abs(c.x + width / 2 - mx) + Math.abs(c.y + height / 2 - my)
                const score = d + (_free(c.x, c.y) ? root.width + root.height : 0)
                if (score > bestScore) {
                    bestScore = score
                    best = c
                }
            }
            if (best !== null)
                return best
            // Vue plus petite que la loupe et sa marge : l'ancien repli.
            if (my - gap - height >= pad)
                return Qt.point(inX, my - gap - height)
            if (my + gap + height <= root.height - pad)
                return Qt.point(inX, my + gap)
            if (mx + gap + width <= root.width - pad)
                return Qt.point(mx + gap, inY)
            return Qt.point(Math.max(pad, mx - gap - width), inY)
        }
        x: place.x
        y: place.y
        opacity: map.valid ? 1 : 0

        Behavior on opacity { NumberAnimation { duration: Theme.motionFast } }

        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusSm
            color: "#050810"
            border.color: Theme.accent
            border.width: 2
            clip: true

            // L'image d'arret couvre tout le champ : on la pose dans le repere
            // de mesure par la meme affinite que la vue, pour que la croix de
            // la loupe tombe sur le pixel de mesure vise.
            Image {
                objectName: "pointLoupeImage"
                source: frameImg.source
                fillMode: Image.Stretch
                // Pixels de l'image d'arrêt, agrandis d'un facteur entier
                // sans lissage : nets, pas interpolés.
                smooth: false
                mipmap: false
                width: root._imgW * root._loupeSx
                height: root._imgH * root._loupeSy
                x: loupeHost.map.valid
                     ? ((root._imgX0 - loupeHost.map.ix) * root._loupeSx + loupeHost.width / 2)
                     : 0
                y: loupeHost.map.valid
                     ? ((root._imgY0 - loupeHost.map.iy) * root._loupeSy + loupeHost.height / 2)
                     : 0
            }

            Canvas {
                id: loupeMarkers
                anchors.fill: parent
                z: 1

                onPaint: {
                    const ctx = getContext("2d")
                    ctx.clearRect(0, 0, width, height)
                    if (!loupeHost.map.valid)
                        return

                    const cx = loupeHost.map.ix
                    const cy = loupeHost.map.iy
                    const col = Theme.accent

                    function toLoupe(px, py) {
                        return {
                            x: (px - cx) * root._loupeSx + width / 2,
                            y: (py - cy) * root._loupeSy + height / 2
                        }
                    }

                    function drawCross(pt, label, selected) {
                        if (pt.x < 0 || pt.y < 0)
                            return
                        const p = toLoupe(pt.x, pt.y)
                        if (p.x < -12 || p.x > width + 12
                                || p.y < -12 || p.y > height + 12)
                            return
                        const arm = 7
                        ctx.strokeStyle = selected ? Theme.accent : "rgba(255,255,255,0.9)"
                        ctx.lineWidth = selected ? 4 : 2
                        ctx.beginPath()
                        ctx.moveTo(p.x - arm, p.y)
                        ctx.lineTo(p.x + arm, p.y)
                        ctx.moveTo(p.x, p.y - arm)
                        ctx.lineTo(p.x, p.y + arm)
                        ctx.stroke()
                        ctx.strokeStyle = col
                        ctx.lineWidth = 1
                        ctx.beginPath()
                        ctx.moveTo(p.x - arm, p.y)
                        ctx.lineTo(p.x + arm, p.y)
                        ctx.moveTo(p.x, p.y - arm)
                        ctx.lineTo(p.x, p.y + arm)
                        ctx.stroke()
                        ctx.fillStyle = col
                        ctx.font = "bold " + Theme.fzSm + "px " + Theme.canvasFontStack
                        ctx.fillText(label, p.x + arm + 2, p.y - arm - 1)
                    }

                    if (root._hasA && root._hasB) {
                        const da = toLoupe(root.pointA.x, root.pointA.y)
                        const db = toLoupe(root.pointB.x, root.pointB.y)
                        ctx.strokeStyle = col
                        ctx.globalAlpha = 0.55
                        ctx.lineWidth = 1
                        ctx.beginPath()
                        ctx.moveTo(da.x, da.y)
                        ctx.lineTo(db.x, db.y)
                        ctx.stroke()
                        ctx.globalAlpha = 1
                    }
                    if (root._hasA)
                        drawCross(root.pointA, "A", root._selectedPointIndex === 0
                            || root._hoverPointIndex === 0)
                    if (root._hasB)
                        drawCross(root.pointB, "B", root._selectedPointIndex === 1
                            || root._hoverPointIndex === 1)
                }

                Connections {
                    target: root
                    function onPointAChanged() { loupeMarkers.requestPaint() }
                    function onPointBChanged() { loupeMarkers.requestPaint() }
                }
                Connections {
                    target: pointer
                    function onMouseXChanged() {
                        if (loupeHost.visible)
                            loupeMarkers.requestPaint()
                    }
                    function onMouseYChanged() {
                        if (loupeHost.visible)
                            loupeMarkers.requestPaint()
                    }
                }
            }

            Rectangle {
                anchors.centerIn: parent
                z: 2
                width: root._hoverPointIndex >= 0 ? 16 : 10
                height: width
                radius: width / 2
                color: "transparent"
                border.color: root._hoverPointIndex >= 0 ? Theme.accent : Theme.accentText
                border.width: root._hoverPointIndex >= 0 ? 3 : 1
                opacity: 0.85
            }

            Text {
                objectName: "pointLoupeHint"
                visible: root._hoverPointIndex >= 0
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 7
                text: root._hoverPointIndex === 0
                    ? qsTr("Cliquer pour sélectionner A")
                    : qsTr("Cliquer pour sélectionner B")
                color: Theme.accentText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                font.weight: Font.DemiBold
            }
        }

        Text {
            anchors.left: parent.left
            anchors.bottom: parent.top
            anchors.bottomMargin: 4
            text: qsTr("×%1").arg(root.loupeScale)
            font.family: Theme.monoFamily
            font.pixelSize: Theme.fzSm
            color: Theme.accentText
        }
    }

    // Molette et pavé tactile.
    //  - Molette crantée : zoom sous le curseur (le pixel visé ne bouge pas).
    //  - Pavé tactile, deux doigts : déplace la vue zoomée, au pixel près ;
    //    vue non zoomée, le glissement horizontal fait défiler les images.
    //  - Ctrl + molette : zoom (c'est aussi ce qu'envoie Windows pour un
    //    pincement) ; le pincement natif passe par PinchHandler, dessous.
    // Un pavé se reconnaît à ses pas fins : déplacement en pixels, composante
    // horizontale, ou angle qui n'est pas un multiple d'un cran (120).
    readonly property int padFrameStepPx: 40
    function handleWheel(angleX, angleY, pixelX, pixelY, x, y, ctrl) {
        const hasPixels = pixelX !== 0 || pixelY !== 0
        const pad = hasPixels || angleX !== 0 || (Math.abs(angleY) % 120) !== 0
        if (!pad || ctrl) {
            if (!root.rectifiedReady || angleY === 0)
                return
            const notches = pad ? angleY / 120 : (angleY > 0 ? 1 : -1)
            root.zoomAt(Math.pow(1.15, notches), x, y)
            return
        }
        // Un cran de molette (120) vaut 60 pixels quand le pavé ne donne
        // pas de pixels.
        const dx = hasPixels ? pixelX : angleX / 2
        const dy = hasPixels ? pixelY : angleY / 2
        if (root.offHome && root.viewZoom > root.minViewZoom + 1e-4) {
            wheel.stepAccum = 0
            root.panBy(dx, dy)
            return
        }
        if (Math.abs(dx) <= Math.abs(dy))
            return
        wheel.stepAccum += dx
        const n = wheel.stepAccum > 0 ? Math.floor(wheel.stepAccum / root.padFrameStepPx)
                                      : Math.ceil(wheel.stepAccum / root.padFrameStepPx)
        if (n !== 0) {
            wheel.stepAccum -= n * root.padFrameStepPx
            // Les doigts glissent vers la gauche : on avance dans la vidéo.
            root.frameStepRequested(-n)
        }
    }
    WheelHandler {
        id: wheel
        objectName: "viewWheelHandler"
        enabled: root.frameWidth > 0
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        property real stepAccum: 0
        onWheel: (event) => {
            root.interacted()
            root.handleWheel(event.angleDelta.x, event.angleDelta.y,
                             event.pixelDelta.x, event.pixelDelta.y, event.x, event.y,
                             (event.modifiers & Qt.ControlModifier) !== 0)
            event.accepted = true
        }
    }

    // Pincement à deux doigts (pavé ou écran tactile) : zoom centré sous
    // les doigts.
    PinchHandler {
        id: pinch
        objectName: "viewPinchHandler"
        target: null
        enabled: root.rectifiedReady && root.frameWidth > 0
        onScaleChanged: (delta) => {
            root.interacted()
            root.zoomAt(delta, pinch.centroid.position.x, pinch.centroid.position.y)
        }
    }

    HoverHandler {
        id: viewHover
    }

    component ZoomButton: Rectangle {
        id: zb
        property string label: ""
        property string tip: ""
        property bool active: false
        property bool enabledButton: true
        signal activated()
        width: Math.max(26, zbText.implicitWidth + 14)
        height: 24
        radius: Theme.radiusSm
        color: zb.active ? Theme.accent
            : (zbMouse.containsMouse && zb.enabledButton ? Qt.rgba(1, 1, 1, 0.14) : "transparent")
        Behavior on color { ColorAnimation { duration: Theme.motionFast } }
        Text {
            id: zbText
            anchors.centerIn: parent
            text: zb.label
            color: zb.enabledButton ? Theme.text : Theme.textDim
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzMd
            font.weight: Font.DemiBold
        }
        ToolTip.visible: zbMouse.containsMouse && zb.tip.length > 0
        ToolTip.text: zb.tip
        ToolTip.delay: 400
        Accessible.role: Accessible.Button
        Accessible.name: zb.tip.length > 0 ? zb.tip : zb.label
        MouseArea {
            id: zbMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: zb.enabledButton ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: if (zb.enabledButton) zb.activated()
        }
    }

    // Contrôle de cadrage : il n'apparaît qu'au survol de la vue ou quand
    // elle a quitté son cadrage d'arrivée, en fondu (verdict PV n° 4 :
    // « contrôles de zoom posés sur l'image »). En bas à gauche : le coin
    // bas droit porte l'horodatage incrusté par la caméra.
    Rectangle {
        id: zoomControl
        objectName: "viewZoomControl"
        z: 13
        readonly property bool wanted: root.frameWidth > 0
            && (viewHover.hovered || root.offHome)
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.margins: Theme.s2
        height: 28
        width: zoomRow.implicitWidth + Theme.s1
        radius: Theme.radiusSm
        color: Qt.rgba(0.01, 0.03, 0.05, 0.92)
        border.color: Qt.rgba(1, 1, 1, 0.16)
        border.width: 1
        opacity: wanted ? 1 : 0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: Theme.motionOverlay; easing.type: Theme.easeOut } }

        Row {
            id: zoomRow
            anchors.centerIn: parent
            spacing: 2

            ZoomButton {
                objectName: "viewZoomOutButton"
                label: "−"
                tip: qsTr("Zoom arrière (−)")
                enabledButton: root.viewZoom > root.minViewZoom + 1e-4
                onActivated: root.zoomOut()
            }
            Text {
                objectName: "viewZoomLabel"
                width: 48
                height: 24
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                // 100 % = cadrage d'arrivee ; en dessous, le champ entier.
                text: root.zoomPercentText
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                font.features: { "tnum": 1 }
            }
            ZoomButton {
                objectName: "viewZoomInButton"
                label: "+"
                tip: qsTr("Zoom avant (+)")
                enabledButton: root.viewZoom < root.maxViewZoom - 1e-4
                onActivated: root.zoomIn()
            }
            ZoomButton {
                objectName: "viewZoomFitButton"
                label: qsTr("Ajuster")
                tip: root._homeOk
                    ? qsTr("Revenir au cadrage sans bords noirs (0). Zoom arrière : tout le champ filmé.")
                    : qsTr("Voir toute l'image (0)")
                enabledButton: root.offHome
                onActivated: root.resetViewZoom()
            }
            ZoomButton {
                objectName: "viewLinkButton"
                visible: root.linkedPeer !== null
                label: qsTr("Lier")
                active: root.linkViews
                tip: root.linkViews
                    ? qsTr("Zoom et déplacement liés sur les deux vues : cliquer pour les séparer")
                    : qsTr("Lier le zoom et le déplacement des deux vues")
                onActivated: root.linkViewsToggled()
            }
        }
    }

    TapHandler {
        target: null
        acceptedButtons: Qt.LeftButton
        onDoubleTapped: {
            // Double-clic sur le poisson choisi : il vient d'être cadré.
            if (pointer.zoomedByDoubleClick) {
                pointer.zoomedByDoubleClick = false
                return
            }
            if (root.fullscreenImageSource.length > 0)
                root.fullscreenRequested(root.fullscreenCaption, root.fullscreenImageSource)
        }
    }
}
