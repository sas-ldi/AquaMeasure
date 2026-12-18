import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Item {
    id: root

    readonly property bool _transportKeysEnabled:
        App.currentPage === 4 && Measure.frameCount > 0

    // Le champ `shortcut` du catalogue d'événements n'était branché nulle
    // part : marquer des dizaines de bouchées à la souris, image par image,
    // n'est pas tenable. C'est ici que la lettre devient un geste.
    readonly property bool _peckKeysEnabled:
        root._transportKeysEnabled && typeof Pecks !== "undefined"

    // Rendu matériel : la lecture peut être redressée comme l'image d'arrêt
    // (même cadrage en lecture et en pause). En rendu logiciel, non.
    Binding {
        target: Measure
        property: "gpuPlayback"
        value: root.GraphicsInfo.api !== GraphicsInfo.Software
    }

    // Session choisie mais sans aucune prise : rien à mesurer. L'écran le dit
    // et propose d'ajouter les vidéos du site (état vide conçu, pas un
    // message technique sur un cadre noir).
    readonly property bool _sessionsApi: typeof Sessions !== "undefined" && Sessions !== null
    readonly property bool sessionWithoutTakes: root._sessionsApi
        && Measure.frameCount <= 0
        && String(Sessions.selectedId || "").length > 0
        && (Sessions.selectedTakes || []).length === 0

    // Session qui a des prises, mais aucune n'est ouverte (contexte
    // « Calibration » actif) : on propose la prise à mesurer plutôt que deux
    // cadres noirs.
    // La prise est choisie en Python (Sessions.takeToMeasure, règle R3).
    readonly property var takeToOpen: {
        if (!root._sessionsApi || Measure.frameCount > 0)
            return null
        const take = Sessions.takeToMeasure
        return take && take.pairId ? take : null
    }

    // Vidéo de la prise introuvable, changée ou pas encore sur ce PC : la
    // page le dit et donne le geste qui la relie (service de la page
    // Sessions, `relinkFromFolder` / `relinkTake`), au lieu de deux cadres noirs.
    readonly property string takeProblem: root.takeToOpen !== null
        && ["missing", "changed", "cloud"].indexOf(String(root.takeToOpen.status)) >= 0
        ? String(root.takeToOpen.status) : ""
    readonly property string takeProblemName: {
        const t = root.takeToOpen
        if (t === null || root.takeProblem.length === 0)
            return ""
        const sides = root.takeProblem === "missing" ? t.missingSides
            : (root.takeProblem === "changed" ? t.changedSides : t.cloudSides)
        const side = sides && sides.length > 0 ? String(sides[0]) : "left"
        return String(side === "right" ? t.rightName : t.leftName)
    }

    function textEditorFocused() {
        const win = root.Window.window
        const item = win ? win.activeFocusItem : null
        return item && (item instanceof TextInput || item instanceof TextEdit)
    }

    // Zoom et déplacement des deux vues liés par défaut : les vues
    // rectifiées sont alignées ligne à ligne.
    property bool linkStereoViews: true
    // Vue visée par le clavier quand les vues ne sont pas liées : la
    // dernière touchée.
    property Item _keyView: null

    function _viewForKeys() {
        return root._keyView !== null ? root._keyView : leftStereoView
    }

    // Relier les vues aligne l'autre sur celle dont on a cliqué le bouton.
    function _toggleViewLink(fromView) {
        root.linkStereoViews = !root.linkStereoViews
        if (root.linkStereoViews && fromView.linkedPeer)
            fromView.linkedPeer.applyPeerView(fromView.viewZoom, fromView.panX, fromView.panY)
    }

    // ── Historique des gestes sur les points (Ctrl+Z, Retour arrière) ────
    // Retour de relecture du lot M : l'ancien retrait suivait un ordre fixe
    // (B droit, A droit, B gauche, A gauche), pas le dernier geste. On garde
    // ici l'historique réel : chaque pose, déplacement ou retrait de point
    // est relevé en comparant les quatre points à chaque changement, d'où
    // qu'il vienne (souris, flèches, bouton, contrôleur). Ctrl+Z défait le
    // dernier. Un glisser ou une rafale de flèches compte pour un seul geste.
    property var _pointSnap: []
    property var _undoStack: []
    // Gestes défaits par la pile de Mesure (Ctrl+Z), à refaire (Ctrl+Y).
    property var _redoStack: []
    property bool _undoing: false
    property bool _dragOpen: false
    property int _dragSeq: 0
    readonly property int _undoDepth: 100
    function _readPoints() {
        return [Measure.leftPointA, Measure.leftPointB, Measure.rightPointA, Measure.rightPointB]
            .map(function(p) { return { x: p.x, y: p.y } })
    }
    function _pointValid(p) { return p.x >= 0 && p.y >= 0 }
    function _samePoint(a, b) {
        return a.x === b.x && a.y === b.y
            || (!root._pointValid(a) && !root._pointValid(b))
    }
    function _recordPointChange() {
        const now = root._readPoints()
        const before = root._pointSnap
        root._pointSnap = now
        if (root._undoing || before.length !== 4)
            return
        const changes = []
        for (let i = 0; i < 4; ++i)
            if (!root._samePoint(before[i], now[i]))
                changes.push({ slot: i, before: before[i], after: now[i] })
        if (changes.length === 0)
            return
        // Plus aucun point (autre image, « Effacer les points ») : on repart
        // d'un historique vide plutôt que de ressusciter quatre points.
        if (now.every(function(p) { return !root._pointValid(p) })) {
            root._undoStack = []
            root._redoStack = []
            return
        }
        const placed = changes.some(function(c) { return !root._pointValid(c.before) && root._pointValid(c.after) })
        const removed = changes.some(function(c) { return root._pointValid(c.before) && !root._pointValid(c.after) })
        const kind = placed ? "place" : (removed ? "remove" : "move")
        const stack = root._undoStack.slice()
        const top = stack.length > 0 ? stack[stack.length - 1] : null
        if (kind === "move" && root._dragOpen && top !== null && top.kind === "move"
                && top.drag === root._dragSeq) {
            // Même glisser : on garde le point de départ, on suit l'arrivée.
            for (let k = 0; k < changes.length; ++k) {
                const known = top.changes.find(function(c) { return c.slot === changes[k].slot })
                if (known)
                    known.after = changes[k].after
                else
                    top.changes.push(changes[k])
            }
        } else {
            stack.push({ kind: kind, changes: changes, at: Date.now(),
                         drag: kind === "move" ? root._dragSeq : -1 })
            // Un geste de plus dans la pile unique de Mesure (lot Y1) :
            // Ctrl+Z le défera à son tour, parmi les autres gestes.
            root._redoStack = []
            if (root._pileLive())
                Data.notePointUndoable()
        }
        root._undoStack = stack.slice(-root._undoDepth)
    }
    // Un point déplacé à la souris ou aux flèches : un seul geste jusqu'à la
    // fin du glisser (ou de la rafale).
    function _pointMoveStarted() {
        if (!root._dragOpen) {
            root._dragOpen = true
            root._dragSeq += 1
        }
    }
    function _pointMoveFinished() { root._dragOpen = false }
    Connections {
        target: Measure
        function onPointsChanged() { root._recordPointChange() }
    }
    function _revertChange(c) {
        const left = c.slot < 2
        const index = c.slot % 2
        if (!root._pointValid(c.before))
            Measure.removePoint(left, index)
        else if (!root._pointValid(c.after))
            Measure.placePoint(left, c.before.x, c.before.y)
        else
            Measure.movePoint(left, index, c.before.x, c.before.y)
    }
    function _revertEntry(entry, forward) {
        root._undoing = true
        // La vue gauche d'abord : la déplacer recale la hauteur à droite.
        const ordered = entry.changes.slice().sort(function(a, b) { return a.slot - b.slot })
        for (let i = 0; i < ordered.length; ++i) {
            const c = ordered[i]
            root._revertChange(forward === true ? { slot: c.slot, before: c.after, after: c.before } : c)
        }
        if (entry.kind === "move")
            Measure.finishPointDrag()
        root._undoing = false
        root._pointSnap = root._readPoints()
    }
    // Défait le dernier geste sur les points. `fromPile` : demandé par la
    // pile de Mesure (Ctrl+Z), qui pourra le refaire ; sinon (Retour
    // arrière, double-clic) la pile oublie ce geste.
    function _undoPointGesture(fromPile) {
        if (Measure.playing || root._undoStack.length === 0)
            return false
        const stack = root._undoStack.slice()
        const entry = stack.pop()
        root._undoStack = stack
        root._dragOpen = false
        root._revertEntry(entry, false)
        if (fromPile)
            root._redoStack = root._redoStack.concat([entry])
        else if (root._pileLive())
            Data.forgetPointUndo()
        return true
    }
    function _redoPointGesture() {
        if (Measure.playing || root._redoStack.length === 0)
            return false
        const stack = root._redoStack.slice()
        const entry = stack.pop()
        root._redoStack = stack
        root._dragOpen = false
        root._revertEntry(entry, true)
        root._undoStack = root._undoStack.concat([entry])
        return true
    }
    // Retour arrière : défait le dernier geste sur les points.
    function removeLastPoint() { return root._undoPointGesture(false) }
    // La pile unique de Mesure (Ctrl+Z, Ctrl+Y, menu Édition) : quand son
    // dernier geste est un point, c'est la page qui le défait ou le refait.
    // Seule la page de la fenêtre affichée répond.
    function _pileLive() {
        const win = root.Window.window
        return win !== null && win.visible
    }
    Connections {
        target: Data
        function onPointUndoRequested() {
            if (root._pileLive())
                Data.reportPointUndo(root._undoPointGesture(true))
        }
        function onPointRedoRequested() {
            if (root._pileLive())
                Data.reportPointUndo(root._redoPointGesture())
        }
    }
    // Double-clic de cadrage : son premier clic a pu poser un point. On ne
    // retire que celui-là, s'il vient d'être posé ; jamais un autre point.
    function undoDoubleClickPlacement() {
        const top = root._undoStack.length > 0 ? root._undoStack[root._undoStack.length - 1] : null
        if (top === null || top.kind !== "place"
                || Date.now() - top.at > Application.styleHints.mouseDoubleClickInterval + 400)
            return false
        return root.removeLastPoint()
    }

    // Cadre le poisson choisi sur les deux vues (touche Z, double-clic) :
    // vues liées, on cadre ensemble son cadre de gauche et son report à
    // droite, pour qu'il soit entier des deux côtés ; 0 revient.
    function zoomToChosenFish() {
        const index = leftStereoView.chosenBoxIndex
        const lefts = Fish.overlayBoxes
        const box = index >= 0 && index < lefts.length ? lefts[index]
            : (Fish.focusBox.valid === true ? Fish.focusBox : null)
        if (!box || Measure.playing)
            return false
        const rights = Fish.overlayBoxesRight
        const twin = index >= 0 && index < rights.length && rights[index].stereoProjected === true
            ? rights[index] : null
        const l = leftStereoView.displayRectFromImage(box.x1, box.y1, box.x2, box.y2)
        const r = twin ? rightStereoView.displayRectFromImage(twin.x1, twin.y1, twin.x2, twin.y2) : null
        if (root.linkStereoViews) {
            const x1 = r ? Math.min(l.x, r.x) : l.x
            const y1 = r ? Math.min(l.y, r.y) : l.y
            const x2 = r ? Math.max(l.x + l.width, r.x + r.width) : l.x + l.width
            const y2 = r ? Math.max(l.y + l.height, r.y + r.height) : l.y + l.height
            return leftStereoView.frameScreenRect(x1, y1, x2 - x1, y2 - y1)
        }
        if (r)
            rightStereoView.frameScreenRect(r.x, r.y, r.width, r.height)
        return leftStereoView.frameScreenRect(l.x, l.y, l.width, l.height)
    }

    // Lecture ou pause, d'où qu'elle soit demandée (Espace, bouton). Pendant
    // le calcul d'un trajet, la lecture ne part pas : la ligne d'attente de la
    // barre de lecture dit pourquoi (DP9).
    function requestTogglePlay() {
        if (!Measure.playing && root.computing)
            return false
        Measure.togglePlay()
        return true
    }

    // Une seule table des raccourcis de la page, que le focus soit sur la
    // page ou sur une vue (les touches non prises par la vue remontent ici).
    // Elle est écrite en clair dans `shortcutsText` (pastille « i »).
    function handleTransportKey(event) {
        if (!root._transportKeysEnabled || root.textEditorFocused())
            return
        const ctrl = (event.modifiers & Qt.ControlModifier) !== 0
        if (event.key === Qt.Key_G && ctrl) {
            transportBar.beginJumpEdit()
            event.accepted = true
        } else if (event.key === Qt.Key_Space) {
            // Espace seul : lecture ou pause, au relâchement. Espace
            // maintenu + glisser : déplacer la vue (voir handleKeyRelease).
            if (!event.isAutoRepeat)
                root._spacePressed()
            event.accepted = true
        } else if (event.key === Qt.Key_Escape) {
            // Du plus local au plus large : modification de cadre, point
            // tenu, puis la fiche du poisson.
            if (!leftStereoView.handleEscape() && !rightStereoView.handleEscape())
                leftStereoView.closeFicheOrSelection()
            event.accepted = true
        } else if (leftStereoView.handlePointKey(event) || rightStereoView.handlePointKey(event)) {
            // Point A ou B tenu : flèches et Suppr lui appartiennent, même
            // si le clavier est resté à la barre de lecture.
            event.accepted = true
        } else if (ctrl && (event.key === Qt.Key_Y
                            || (event.key === Qt.Key_Z && (event.modifiers & Qt.ShiftModifier) !== 0))) {
            // Une seule pile pour toute la page : points, espèce,
            // enregistrement, événement, suppression d'un poisson.
            Data.redoMeasure()
            event.accepted = true
        } else if (event.key === Qt.Key_Z && ctrl) {
            Data.undoMeasure()
            event.accepted = true
        } else if (event.key === Qt.Key_Backspace) {
            root.removeLastPoint()
            event.accepted = true
        } else if (!ctrl && root._transportKeysEnabled && Data.handleEventKey(
                event.text,
                (event.modifiers & Qt.ShiftModifier) !== 0)) {
            // Lettre d'un type d'événement : elle vise le poisson ouvert, et
            // rien d'autre. Sans poisson ouvert, elle ne pose rien et le dit
            // (« Choisissez d'abord un poisson »). Espace et flèches n'ont
            // pas de lettre : le transport reste à l'abri.
            event.accepted = true
        } else if (event.key === Qt.Key_Z && !ctrl) {
            root.zoomToChosenFish()
            event.accepted = true
        } else if (root._viewForKeys().handleViewKey(event)) {
            // Cadrage : + / − / 0, Maj + flèches, haut / bas. La vue liée
            // suit d'elle-même.
            event.accepted = true
        } else if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
            const step = ctrl ? Settings.transportJumpStep(Measure.leftFps) : 1
            Measure.stepFrame(event.key === Qt.Key_Left ? -step : step)
            event.accepted = true
        }
    }

    // Table finale des raccourcis de Mesure (pastille « i » de la ligne de
    // lecture).
    readonly property string shortcutsText: qsTr("Lecture\nEspace : lecture ou pause\n← / → : image précédente ou suivante\nCtrl+← / → : %1\nCtrl+G : aller à une image ou à un temps\n\nPoisson\nClic sur un cadre, vue gauche ou droite : choisir le poisson\nClic dans le vide ou Échap : le lâcher\nGlisser sur une vue : tracer un cadre\nZ ou double-clic sur le poisson choisi : le cadrer sur les deux vues\n+ / −, molette ou pincement : zoom sous le curseur, 0 : cadrage d'origine\nMaj+flèches, ↑ / ↓, clic molette glissé, Espace maintenu + glisser, ou deux doigts sur le pavé : déplacer la vue zoomée\nDeux doigts vers la gauche ou la droite, vue non zoomée : image suivante ou précédente\n\nPoints A et B\nClic sur un point, puis flèches : le déplacer d'1 pixel (Maj : 10)\nSuppr : retirer le point tenu\nRetour arrière : annuler le dernier geste sur les points (pose ou déplacement)\n\nAnnuler\nCtrl+Z : annuler le dernier geste (point, espèce, enregistrement, événement, poisson supprimé)\nCtrl+Y ou Ctrl+Maj+Z : le rétablir\n\nFiche\nCtrl+E : aller au champ Espèce\nCtrl+Entrée : enregistrer le poisson\n\nAffichage\nCtrl+Maj+F : vidéos en grand\nF11 : plein écran").arg(Settings.transportJumpLabel)
        + root.eventKeysText

    // Touches des événements du poisson choisi, dans la même table : une
    // lettre par type, instant (M) ou suivi (B, la même pour arrêter).
    readonly property string eventKeysText: {
        const lines = []
        const points = Data.pointEventTypes || []
        for (let i = 0; i < points.length; ++i)
            if (points[i].shortcut.length > 0)
                lines.push(qsTr("%1 : %2 à l'image affichée (Maj+%1 : la retirer)").arg(points[i].shortcut).arg(points[i].label))
        const spans = Data.durationEventTypes || []
        for (let j = 0; j < spans.length; ++j)
            if (spans[j].shortcut.length > 0)
                lines.push(qsTr("%1 : suivre, %2 (la même touche arrête)").arg(spans[j].shortcut).arg(spans[j].label))
        return lines.length > 0 ? qsTr("\n\nComportements (poisson choisi)\n") + lines.join("\n") : ""
    }

    // Espace : relâché sans avoir déplacé la vue, il lance ou arrête la
    // lecture ; maintenu, il transforme le glisser gauche en déplacement.
    property bool panKeyHeld: false
    property bool _panKeyUsed: false
    function _spacePressed() {
        root.panKeyHeld = true
        root._panKeyUsed = false
    }
    function handleKeyRelease(event) {
        if (event.key !== Qt.Key_Space || event.isAutoRepeat || !root.panKeyHeld)
            return
        root.panKeyHeld = false
        if (!root._panKeyUsed && root._transportKeysEnabled && !root.textEditorFocused())
            root.requestTogglePlay()
        event.accepted = true
    }
    // Espace répond où que soit le clavier (E21) : resté sur la liste
    // « Calibration », un bouton, le registre ou la barre du haut, il ne
    // basculait pas la lecture. Le raccourci de fenêtre le prend avant
    // l'élément tenu, rend le clavier à la vidéo, et le relâchement bascule.
    // Jamais dans un champ de texte, ni fenêtre ou menu ouvert.
    property bool _spaceFree: true
    function _updateSpaceFree() {
        const win = root.Window.window
        let item = win ? win.activeFocusItem : null
        if (item && (item instanceof TextInput || item instanceof TextEdit)) {
            root._spaceFree = false
            return
        }
        const overlay = Overlay.overlay
        for (; item; item = item.parent) {
            if (item === overlay) {
                root._spaceFree = false
                return
            }
        }
        root._spaceFree = true
    }
    Shortcut {
        objectName: "playPauseShortcut"
        sequence: "Space"
        context: Qt.WindowShortcut
        autoRepeat: false
        enabled: root._transportKeysEnabled && root._spaceFree
        onActivated: {
            transportFocus.forceActiveFocus()
            root._spacePressed()
        }
    }
    // Fenêtre quittée touche enfoncée : on ne reste pas en mode déplacement.
    readonly property bool _windowActive: root.Window.window ? root.Window.window.active : true
    on_WindowActiveChanged: if (!root._windowActive) root.panKeyHeld = false

    Keys.onPressed: function(event) { root.handleTransportKey(event) }
    Keys.onReleased: function(event) { root.handleKeyRelease(event) }

    FocusScope {
        id: transportFocus
        anchors.fill: parent
        focus: root._transportKeysEnabled
        Keys.onPressed: function(event) { root.handleTransportKey(event) }
        Keys.onReleased: function(event) { root.handleKeyRelease(event) }
    }

    Connections {
        target: App
        function onCurrentPageChanged() {
            if (App.currentPage !== 4) {
                // Page gardée derrière les autres onglets : la lecture ne
                // continue pas sans être vue (elle s'arrêtait avec la page).
                if (Measure.playing)
                    Measure.togglePlay()
                return
            }
            if (Measure.frameCount <= 0)
                App.loadMeasureFallback()
            if (Measure.frameCount > 0)
                transportFocus.forceActiveFocus()
        }
    }
    // Clavier resté au-dessus de la page : les touches n'atteignent plus
    // la page, Ctrl+G, Espace, les flèches et les lettres des événements ne
    // font rien tant qu'on n'a pas cliqué sur la vidéo. Vu à la recette
    // finale du 30/11/2026 : espèce tapée puis « Enregistrer sans espèce »,
    // pastille d'une autre prise, « Mesurer quand même » ; le champ Espèce
    // de la fiche refermée (invisible) reprend le clavier de sa portée, qui
    // échoit alors au chargeur de la page. Il revient au transport dès que
    // la prise a des images, seulement s'il est resté au-dessus de la page :
    // jamais repris à un champ, à une fenêtre ouverte ni à la fiche, et
    // rien quand la fenêtre n'a pas le clavier.
    function _focusAbovePage() {
        const win = root.Window.window
        const item = win ? win.activeFocusItem : null
        if (!item)
            return false
        for (let p = root.parent; p; p = p.parent)
            if (p === item)
                return true
        return false
    }
    function _reclaimKeys() {
        if (App.currentPage === 4 && Measure.frameCount > 0 && root.visible && root._focusAbovePage())
            transportFocus.forceActiveFocus()
    }
    Connections {
        target: Measure
        function onFrameCountChanged() { Qt.callLater(root._reclaimKeys) }
        // La page reste chargée derrière les autres onglets : une autre prise
        // (ou session) repart du cadrage d'arrivée, jamais du zoom de l'ancienne.
        function onLeftVideoChanged() {
            leftStereoView.goHome()
            rightStereoView.goHome()
        }
    }
    Connections {
        target: root.Window.window
        function onActiveFocusItemChanged() {
            root._updateSpaceFree()
            Qt.callLater(root._reclaimKeys)
        }
    }

    Component.onCompleted: {
        root._pointSnap = root._readPoints()
        // Les lettres des types (table des raccourcis, gestes de la fiche).
        if ((Data.pointEventTypes || []).length === 0 && (Data.durationEventTypes || []).length === 0)
            Data.loadEventTypes()
        root.ficheWanted = root._kept(root.ficheSizeKey)
        root.registryWanted = root._kept(root.registrySizeKey)
        root.dockReveal = root.dockShown ? 1 : 0
        root._updateDrawerFactor()
        root._rebuildMarkers()
        root._updateSpaceFree()
        if (App.currentPage !== 4)
            return
        if (Measure.frameCount <= 0)
            App.loadMeasureFallback()
        if (Measure.frameCount > 0)
            transportFocus.forceActiveFocus()
    }

    TapHandler {
        acceptedButtons: Qt.LeftButton
        onTapped: {
            if (!root.textEditorFocused())
                transportFocus.forceActiveFocus()
        }
    }

    CalibPreviewFullscreenPopup {
        id: viewFullscreen
        parent: Overlay.overlay
    }

    // ── Une seule mise en page, de 1280 à 2560 (lot U) ───────────────────
    //
    //   vues (gauche | droite)                 | fiche du poisson
    //   lecture, piste du poisson, curseur     | (poignée sur son bord
    //   ═══ poignée ═══                        |  gauche)
    //   registre                               |
    //
    // Les rails de 44 px, les panneaux repliables et le second mode sous
    // 1340 px ont disparu. Deux poignées : la largeur de la fiche et la
    // hauteur du registre, retenues d'un lancement à l'autre (R-TAILLE).
    // « Vidéos en grand » (Ctrl+Maj+F) masque la fiche et le registre.

    // Enveloppe qui héberge la page (SidePanelSplitShell) : la page dessine
    // le bouton des réglages dans sa barre de lecture, sans rail à gauche.
    property Item sideShell: null
    readonly property bool _hostsSettings: root.sideShell !== null
        && root.sideShell.collapsibleSettings === true
    Binding {
        target: root.sideShell
        property: "railInContent"
        value: true
        when: root._hostsSettings
    }
    Binding {
        target: root.sideShell
        property: "drawerX"
        value: root.x
        when: root._hostsSettings
    }

    // Nom gardé pour les panneaux qui le lisent : la page n'a plus que cette
    // disposition (fiche à droite, registre dessous).
    readonly property bool dockMode: true
    readonly property real _windowHeight: root.Window.window ? root.Window.window.height : root.height
    // Hauteur de la page sans le message du bas : affiché, il raccourcit la
    // page, et les vues changeaient de taille à chaque message (mesuré le
    // 17/12/2026 : 544 px, puis 452 après « Enregistrer », puis 544 à la
    // pause ; c'est le « ça zoome et dézoome » qui restait, E21). Les vues
    // et la barre de lecture se règlent sur cette hauteur stable ; le
    // registre, lui, cède la place au message.
    readonly property real _fullHeight: Math.max(root.height, root._windowHeight - Theme.topBarH)
    readonly property real _messageHeight: Math.max(0, root._fullHeight - root.height)
    readonly property real stableHeight: !Theme.measureDockHidden && root.drawerOpen
        && root._messageHeight <= root.minPanel - Theme.measureDrawerHeadH
        ? root._fullHeight : root.height

    // « Vidéos en grand » masque la fiche et le registre, mais un poisson
    // choisi montre sa fiche (jeu par profil du 07/12 : fiche cachée, Ctrl+E
    // et Ctrl+Entrée muets). Le registre reste masqué, et tout redevient
    // grand quand la fiche se ferme.
    readonly property bool ficheOpen: Data.draftActive || Data.selectedAnnId.length > 0
    readonly property bool dockShown: !Theme.measureDockHidden || root.ficheOpen
    readonly property bool videosLarge: Theme.measureDockHidden
    function toggleBigVideos() { Theme.measureDockHidden = !Theme.measureDockHidden }
    // Le modèle se choisit à un seul endroit, la liste du tiroir des réglages.
    function openModelList() {
        if (root._hostsSettings && !root.sideShell.settingsOpen)
            root.sideShell.toggleSettings()
    }

    // Entrée de la fiche et du registre : une seule grandeur de 0 à 1 porte
    // ensemble la place que les vidéos cèdent et le fondu des panneaux.
    property real dockReveal: 0
    readonly property bool dockLive: root.dockShown || root.dockReveal > 0.001
    NumberAnimation {
        id: dockRevealAnim
        target: root
        property: "dockReveal"
        duration: Theme.motionPanel
        easing.type: Theme.easeOut
    }
    onDockShownChanged: {
        const to = root.dockShown ? 1 : 0
        dockRevealAnim.stop()
        if (!viewsFrame.ready) {
            root.dockReveal = to
            return
        }
        dockRevealAnim.from = root.dockReveal
        dockRevealAnim.to = to
        dockRevealAnim.start()
    }
    // Part du registre dans cette entrée (0 : fiche seule, vidéos en grand).
    property real dockDrawerFactor: 1
    NumberAnimation {
        id: drawerFactorAnim
        target: root
        property: "dockDrawerFactor"
        duration: Theme.motionPanel
        easing.type: Theme.easeOut
    }
    function _updateDrawerFactor() {
        const want = Theme.measureDockHidden ? 0 : 1
        if (root.dockReveal <= 0.001 || !viewsFrame.ready) {
            drawerFactorAnim.stop()
            root.dockDrawerFactor = want
            return
        }
        if (Theme.measureDockHidden && !root.ficheOpen)
            return
        if (Math.abs(root.dockDrawerFactor - want) < 0.001)
            return
        drawerFactorAnim.stop()
        drawerFactorAnim.from = root.dockDrawerFactor
        drawerFactorAnim.to = want
        drawerFactorAnim.start()
    }
    onDockRevealChanged: if (root.dockReveal <= 0.001) root._updateDrawerFactor()
    onFicheOpenChanged: root._updateDrawerFactor()
    Connections {
        target: Theme
        function onMeasureDockHiddenChanged() { root._updateDrawerFactor() }
    }
    readonly property real drawerReveal: root.dockReveal * root.dockDrawerFactor
    readonly property bool drawerLive: root.dockLive && root.dockDrawerFactor > 0.001

    // ── Tailles tirées à la main, retenues (R-TAILLE) ────────────────────
    // À l'échelle de référence dans les réglages ; 0 = taille par défaut. La
    // valeur retenue n'est jamais réécrite par un changement de fenêtre :
    // elle est seulement bornée à l'affichage.
    readonly property string ficheSizeKey: "measure.ficheWidth"
    readonly property string registrySizeKey: "measure.registryHeight"
    readonly property bool _settingsApi: typeof Settings !== "undefined" && Settings !== null
    function _kept(key) {
        return root._settingsApi ? Theme.sz(Settings.panelWidth(key, 0)) : 0
    }
    function _keep(key, pixels) {
        if (root._settingsApi)
            Settings.setPanelWidth(key, Math.round(pixels / Theme.uiScale))
    }
    // Plus petite taille qu'une poignée laisse, et que les réglages retiennent.
    readonly property real minPanel: Theme.sz(root._settingsApi && Settings.panelSizeMin !== undefined
        ? Settings.panelSizeMin : Theme.measureDrawerMinH)
    function _forget(key) {
        if (root._settingsApi && typeof Settings.clearPanelWidth === "function")
            Settings.clearPanelWidth(key)
    }

    // Largeur de la fiche : 360 px dès 1560 px de large, resserrée en dessous ;
    // la poignée va de 240 à 520 px, et chaque vue garde au moins 320 px.
    property real ficheWanted: 0
    readonly property bool wideRail: root.width >= Theme.measureFicheWideMinWidth
    readonly property real ficheDefaultWidth: Theme.sz(root.wideRail ? Theme.measureFicheRailWidth
                                                                     : Theme.measureFicheRailNarrowWidth)
    readonly property real ficheMinWidth: Theme.sz(Theme.measureFicheRailMinWidth)
    readonly property real viewMinWidth: Theme.sz(Theme.measureViewMinWidth)
    readonly property real ficheMaxWidth: Math.max(root.ficheMinWidth, Math.min(
        Theme.sz(Theme.measureFicheRailMaxWidth),
        videoPane.width - 2 * root.viewMinWidth - Theme.measureViewGap))
    readonly property real ficheRailWidth: Math.max(root.ficheMinWidth, Math.min(root.ficheMaxWidth,
        root.ficheWanted > 0 ? root.ficheWanted : root.ficheDefaultWidth))
    readonly property bool ficheNarrow: root.ficheRailWidth < Theme.sz(Theme.measureFicheRailWidth)
    readonly property real ficheRailPad: root.ficheNarrow ? Theme.s3 : Theme.s4

    // Hauteur du registre : par défaut la place que les vues laissent quand
    // elles prennent toute la largeur ; tirée vers le haut, les vues
    // rétrécissent en gardant leur format, centrées. Replié : sa barre seule.
    property real registryWanted: 0
    readonly property bool drawerOpen: Theme.measureRegistryDrawerOpen
    function toggleRegistryDrawer() { Theme.measureRegistryDrawerOpen = !Theme.measureRegistryDrawerOpen }
    // Ctrl+F (un seul raccourci, Main.qml) : la recherche du registre,
    // déplié s'il était replié ; rien en « Vidéos en grand » (il est caché).
    function focusPageSearch() {
        if (root.videosLarge)
            return
        if (!root.drawerOpen)
            root.toggleRegistryDrawer()
        registryPanel.focusSearch()
    }
    readonly property real viewRatio: Measure.frameWidth > 0 && Measure.frameHeight > 0
        ? Measure.frameWidth / Measure.frameHeight : 16 / 9
    readonly property real mainWidth: Math.max(0, videoPane.width - root.dockReveal * root.ficheRailWidth)
    readonly property real chromeHeight: calibrationBand.height + transportLine.height
        + (root.drawerLive ? registryHandle.thickness : 0)
    readonly property real freeHeight: Math.max(0, root.stableHeight - root.chromeHeight)
    readonly property real naturalViewHeight: Math.max(0, (root.mainWidth - Theme.measureViewGap) / 2) / root.viewRatio
    readonly property real registryDefaultHeight: Math.max(root.minPanel, root.freeHeight - root.naturalViewHeight)
    readonly property real registryMaxHeight: Math.max(root.minPanel, root.freeHeight - root.minPanel)
    readonly property real registryOpenHeight: Math.max(root.minPanel, Math.min(root.registryMaxHeight,
        root.registryWanted > 0 ? root.registryWanted : root.registryDefaultHeight))
    readonly property real drawerTargetHeight: root.drawerOpen ? root.registryOpenHeight
                                                               : Theme.measureDrawerHeadH
    property real drawerHeight: root.drawerTargetHeight
    Behavior on drawerHeight {
        enabled: viewsFrame.ready && !registryHandle.pressed
        NumberAnimation { duration: Theme.motionPanel; easing.type: Theme.easeOut }
    }
    readonly property real viewsHeight: Math.max(0, root.freeHeight - root.drawerReveal * root.drawerHeight)

    // ── Suivi : un seul état lu par l'écran (Fish.followState) ───────────
    // « » rien, « ouvert » début posé, « calcul » trajet en cours.
    readonly property string followState: Fish.followState
    readonly property bool computing: root.followState === "calcul"
    readonly property string followAnnId: Fish.followAnnId.length > 0 ? Fish.followAnnId : Data.selectedAnnId
    // Image de départ du suivi ouvert, en index de la barre (-1 : aucun).
    readonly property int followStartIndex: {
        if (root.followState !== "ouvert")
            return -1
        const start = Fish.followStartFrame
        if (!(start >= Measure.firstLeftAbsFrame && start <= Measure.lastLeftAbsFrame))
            return -1
        return Measure.alignedIndexFromLeftAbs(start)
    }
    // Analyse longue autre que le trajet : la même ligne d'attente, passé
    // une seconde (R-ATTENTE), jamais pour la détection d'une image.
    property bool longBusy: false
    Timer {
        interval: 1000
        running: Fish.busy && !root.computing
        onRunningChanged: if (!running) root.longBusy = false
        onTriggered: root.longBusy = true
    }

    // Repères de la barre de lecture : les images des poissons du registre
    // filmés sur ces vidéos (le poisson choisi en bleu), et le numéro de
    // chaque poisson, le même sur l'image, au registre et sur la piste.
    property var registryMarkers: []
    property var fishNumbers: ({})
    readonly property int selectedNumber: Number(root.fishNumbers[Data.selectedAnnId] || 0)
    function _rebuildMarkers() {
        const out = []
        const numbers = {}
        const media = String(Data.mediaId || "")
        for (let i = 0; i < registryRows.count; ++i) {
            const r = registryRows.objectAt(i)
            if (!r)
                continue
            if (r.fishNumber > 0)
                numbers[r.annId] = r.fishNumber
            if (Measure.frameCount <= 0 || (media.length > 0 && String(r.mediaId || "") !== media))
                continue
            // Hors de la plage lue (autre fenêtre de la vidéo) : pas de
            // repère plutôt qu'un repère collé au bord.
            if (r.frameIndex < Measure.firstLeftAbsFrame || r.frameIndex > Measure.lastLeftAbsFrame)
                continue
            out.push({
                frame: Measure.alignedIndexFromLeftAbs(r.frameIndex),
                color: r.annId === Data.selectedAnnId ? Theme.accent : Theme.textDim
            })
        }
        root.registryMarkers = out
        root.fishNumbers = numbers
    }
    Instantiator {
        id: registryRows
        model: Data.registry
        delegate: QtObject {
            required property string annId
            required property string mediaId
            required property int frameIndex
            required property int fishNumber
        }
        onObjectAdded: Qt.callLater(root._rebuildMarkers)
        onObjectRemoved: Qt.callLater(root._rebuildMarkers)
    }
    Connections {
        target: Data
        function onRegistryChanged() { Qt.callLater(root._rebuildMarkers) }
        function onSelectedAnnIdChanged() { Qt.callLater(root._rebuildMarkers) }
        function onMediaIdChanged() { Qt.callLater(root._rebuildMarkers) }
    }
    Connections {
        target: Measure
        function onFrameCountChanged() { Qt.callLater(root._rebuildMarkers) }
        function onNumberingChanged() { Qt.callLater(root._rebuildMarkers) }
    }

    // Piste du poisson choisi : ses événements datés, lus à la même source
    // que la fiche, à l'échelle de la barre de lecture.
    readonly property var laneEvents: {
        const out = []
        if (Measure.frameCount <= 0 || Data.selectedAnnId.length === 0)
            return out
        const first = Measure.firstLeftAbsFrame
        const last = Measure.lastLeftAbsFrame
        const rows = Data.selectedFishEvents || []
        for (let i = 0; i < rows.length; ++i) {
            const r = rows[i]
            if (r.frameStart < first || r.frameStart > last)
                continue
            const start = Measure.alignedIndexFromLeftAbs(r.frameStart)
            out.push({
                id: r.eventId, start: start,
                end: r.frameEnd > r.frameStart ? Measure.alignedIndexFromLeftAbs(Math.min(r.frameEnd, last)) : start
            })
        }
        return out
    }

    // F seul peut être la lettre d'un type de marqueur (réglable par
    // l'utilisateur) et F11 est déjà « Plein écran » : Ctrl+Maj+F.
    Shortcut {
        objectName: "bigVideosShortcut"
        sequences: ["Ctrl+Shift+F"]
        context: Qt.WindowShortcut
        // Sur la page Mesure seulement (la page peut rester chargée derrière
        // une autre, voir le rapport du 07/12/2026).
        enabled: typeof App === "undefined" || App.currentPage === 4
        onActivated: root.toggleBigVideos()
    }

    // Bouton-icône de la ligne de lecture (disposition, vidéos en grand,
    // réglages) : son nom se lit au survol.
    component LineButton: ToolButton {
        id: lineButton
        property string glyph: "panes"
        property bool lit: false
        property string tip: ""
        implicitWidth: Theme.controlH
        implicitHeight: Theme.controlH
        Layout.alignment: Qt.AlignVCenter
        Accessible.name: lineButton.tip
        ToolTip.visible: hovered && lineButton.tip.length > 0
        ToolTip.delay: 400
        ToolTip.text: lineButton.tip
        background: Rectangle {
            radius: Theme.radiusSm
            color: lineButton.lit ? Theme.accentSoft
                : (lineButton.down ? Theme.surfaceActive
                : (lineButton.hovered ? Theme.surfaceHover : "transparent"))
            border.width: 1
            border.color: lineButton.lit ? Theme.accent : Theme.border2
            Behavior on color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
        }
        contentItem: Item {
            SessionBar.Glyph {
                anchors.centerIn: parent
                width: 18
                height: 18
                name: lineButton.glyph
                weight: 1.8
                tint: lineButton.lit ? Theme.accentText : Theme.textMuted
            }
        }
    }


    Item {
        id: pageBody
        anchors.fill: parent

        // Place du tiroir des réglages : ouvert, il pousse la vidéo au lieu
        // de recouvrir la caméra gauche (décision du 30/11/2026).
        Item {
            id: settingsRoom
            objectName: "measureSettingsRoom"
            readonly property bool open: root._hostsSettings && root.sideShell !== null
                                         && root.sideShell.settingsOpen === true
            height: parent.height
            width: open ? Number(root.sideShell.drawerWidth) : 0
            Behavior on width {
                NumberAnimation { duration: Theme.motionPanel; easing.type: Theme.easeOut }
            }
        }

        Item {
            id: videoPane
            objectName: "measurementVideoPane"
            anchors.left: settingsRoom.right
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            clip: true
            // Un clic dans la zone des vidéos rend le clavier au transport.
            TapHandler {
                acceptedButtons: Qt.LeftButton
                onTapped: {
                    if (!root.textEditorFocused())
                        transportFocus.forceActiveFocus()
                }
            }

            // ── La fiche du poisson, à droite sur toute la hauteur ────────
            Rectangle {
                id: ficheRail
                objectName: "measureFicheRail"
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: root.ficheRailWidth * root.dockReveal
                visible: root.dockLive
                clip: true
                color: Theme.bgElevated
                Item {
                    id: ficheRailSlot
                    objectName: "measureFicheRailSlot"
                    x: root.ficheRailPad + (1 - root.dockReveal) * Theme.s6
                    y: root.ficheRailPad
                    width: root.ficheRailWidth - 2 * root.ficheRailPad
                    height: ficheRail.height - 2 * root.ficheRailPad
                    opacity: root.dockReveal
                    FishWorkflowPanel {
                        id: fishPanel
                        anchors.fill: parent
                        docked: true
                        narrow: root.ficheNarrow
                        // Enregistré ou refermé : le clavier revient à la vidéo
                        // (Espace relance la lecture, les flèches l'image).
                        onClosed: transportFocus.forceActiveFocus()
                        onKeyboardReleased: transportFocus.forceActiveFocus()
                        onModelListRequested: root.openModelList()
                    }
                }
            }
            // Poignée de la fiche, sur son bord gauche : sa largeur, tirée
            // et retenue. Hors du rail, qui rogne ce qui dépasse.
            AppSplitHandle {
                id: ficheHandle
                objectName: "measureFicheHandle"
                free: true
                x: ficheRail.x
                height: parent.height
                visible: root.dockLive
                opacity: root.dockReveal
                readonly property string tip: qsTr("Largeur de la fiche")
                Accessible.role: Accessible.Separator
                Accessible.name: tip
                property real startWidth: 0
                onPressedChanged: if (pressed) startWidth = root.ficheRailWidth
                onMoved: function(delta) {
                    root.ficheWanted = Math.max(root.ficheMinWidth,
                        Math.min(root.ficheMaxWidth, startWidth - delta))
                }
                onReleased: if (root.ficheWanted > 0) root._keep(root.ficheSizeKey, root.ficheRailWidth)
                onResetRequested: {
                    root.ficheWanted = 0
                    root._forget(root.ficheSizeKey)
                }
            }

            Item {
                id: videoColumn
                objectName: "measureVideoColumn"
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: root.mainWidth

                // La calibration de la prise ouverte, en haut de Mesure : un
                // menu déroulant dès que la session a deux calibrations ; le
                // « i » ne dit que le détail de résolution, s'il y en a un.
                Item {
                    id: calibrationBand
                    width: parent.width
                    height: calibrationRow.visible ? calibrationRow.implicitHeight + 2 * Theme.s2 : 0
                    RowLayout {
                        id: calibrationRow
                        objectName: "measureCalibrationRow"
                        readonly property var choice: root._sessionsApi ? Sessions.measureCalibration : ({})
                        x: Theme.s2
                        y: Theme.s2
                        width: parent.width - 2 * Theme.s2
                        visible: (choice.visible === true || Measure.resolutionDetail.length > 0)
                            && !root.sessionWithoutTakes && Measure.frameCount > 0
                        spacing: Theme.s2
                        Item {
                            // Le survol se lit ici : un menu inactif ne le reçoit pas.
                            visible: calibrationRow.choice.visible === true
                            implicitWidth: calibrationCombo.implicitWidth
                            implicitHeight: calibrationCombo.implicitHeight
                            HoverHandler { id: calibrationHover }
                            ToolTip.visible: calibrationHover.hovered && calibrationRow.choice.locked === true
                            ToolTip.delay: 400
                            ToolTip.text: String(calibrationRow.choice.lockText || "")
                            AppComboBox {
                                id: calibrationCombo
                                objectName: "measureCalibrationCombo"
                                anchors.fill: parent
                                implicitHeight: Theme.controlSmallH
                                Accessible.name: qsTr("Calibration")
                                model: calibrationRow.choice.labels || []
                                currentIndex: Number(calibrationRow.choice.index)
                                enabled: calibrationRow.choice.locked !== true
                                opacity: enabled ? 1 : 0.5
                                onActivated: function(index) {
                                    Sessions.setTakeCalibration(String(calibrationRow.choice.pairId),
                                                                Number(calibrationRow.choice.numbers[index]))
                                    currentIndex = Qt.binding(function() { return Number(calibrationRow.choice.index) })
                                }
                            }
                        }
                        InfoDot {
                            objectName: "measureResolutionInfo"
                            text: Measure.resolutionDetail
                        }
                        Item { Layout.fillWidth: true }
                    }
                }

                // ── Les deux vues, côte à côte, au format de la vidéo ─────
                Item {
                    id: viewsFrame
                    objectName: "measureViewsFrame"
                    y: calibrationBand.height
                    width: parent.width
                    height: root.viewsHeight
                    clip: true

                    // Sans vidéo, pas de séparation : la phrase « Aucune vidéo
                    // chargée… », centrée, n'est plus traversée par un trait.
                    readonly property real gap: Measure.frameCount > 0 ? Theme.measureViewGap : 0
                    readonly property real ratio: root.viewRatio
                    readonly property real viewW: Math.max(0, Math.min((width - gap) / 2, height * ratio))
                    readonly property real viewH: viewW / ratio
                    readonly property real leftX: (width - 2 * viewW - gap) / 2
                    readonly property real leftY: (height - viewH) / 2
                    readonly property real rightX: leftX + viewW + gap
                    // Ouverture de la page : tout est posé sans mouvement.
                    property bool ready: false
                    Timer {
                        interval: Theme.motionSlow
                        running: true
                        onTriggered: viewsFrame.ready = true
                    }

                    Item {
                        id: viewsHost
                        objectName: "measureViewsHost"
                        anchors.fill: parent

                        MeasureStereoView {
                            id: leftStereoView
                            objectName: "leftStereoView"
                            width: viewsFrame.viewW
                            height: viewsFrame.viewH
                            x: viewsFrame.leftX
                            y: viewsFrame.leftY
                            homeRect: Measure.leftDisplayHome
                            sideLabel: qsTr("Gauche")
                            isLeft: true
                            edgeToEdge: true
                            fishNumbers: root.fishNumbers
                            panKeyHeld: root.panKeyHeld
                            onPanKeyUsed: root._panKeyUsed = true
                            onFrameStepRequested: function(delta) {
                                if (!Measure.playing)
                                    Measure.stepFrame(delta)
                            }
                            onFishZoomRequested: root.zoomToChosenFish()
                            onLastPointUndoRequested: root.undoDoubleClickPlacement()
                            // Un seul point tenu, celui du dernier clic : un appui
                            // sur cette vue lâche celui de l'autre.
                            onViewPressed: rightStereoView._selectedPointIndex = -1
                            linkedPeer: rightStereoView
                            linkViews: root.linkStereoViews
                            onLinkViewsToggled: root._toggleViewLink(leftStereoView)
                            onInteracted: root._keyView = leftStereoView
                            videoPath: Measure.leftVideo
                            videoFrameCount: Measure.leftVideoFrameCount
                            frameWidth: Measure.frameWidth
                            frameHeight: Measure.frameHeight
                            fps: Measure.leftFps
                            absFrame: Measure.leftAbsFrame
                            pointA: Measure.leftPointA
                            pointB: Measure.leftPointB
                            pointADisplay: Measure.leftPointADisplay
                            pointBDisplay: Measure.leftPointBDisplay
                            playing: Measure.playing
                            rectifiedReady: Measure.rectifiedReady
                            previewTick: Measure.previewTick
                            placementEnabled: !Measure.playing && Measure.frameCount > 0
                                && (Measure.measureStep === 0 || Measure.measureStep === 1)
                            interactionEnabled: !Measure.playing && Measure.frameCount > 0
                            onPointPlaced: function(x, y) { Measure.placePoint(true, x, y) }
                            onPointMoved: function(idx, x, y) {
                                root._pointMoveStarted()
                                Measure.movePoint(true, idx, x, y)
                            }
                            onPointDeleteRequested: function(idx) { Measure.removePoint(true, idx) }
                            onPointDragFinished: {
                                Measure.finishPointDrag()
                                root._pointMoveFinished()
                            }
                            onFullscreenRequested: function(caption, src) {
                                viewFullscreen.caption = caption
                                viewFullscreen.imageSource = src
                                viewFullscreen.open()
                            }
                        }

                        MeasureStereoView {
                            id: rightStereoView
                            objectName: "rightStereoView"
                            width: viewsFrame.viewW
                            height: viewsFrame.viewH
                            x: viewsFrame.rightX
                            y: viewsFrame.leftY
                            homeRect: Measure.rightDisplayHome
                            sideLabel: qsTr("Droite")
                            isLeft: false
                            edgeToEdge: true
                            fishNumbers: root.fishNumbers
                            panKeyHeld: root.panKeyHeld
                            onPanKeyUsed: root._panKeyUsed = true
                            onFrameStepRequested: function(delta) {
                                if (!Measure.playing)
                                    Measure.stepFrame(delta)
                            }
                            onFishZoomRequested: root.zoomToChosenFish()
                            onLastPointUndoRequested: root.undoDoubleClickPlacement()
                            // Un seul point tenu, celui du dernier clic : un appui
                            // sur cette vue lâche celui de l'autre.
                            onViewPressed: leftStereoView._selectedPointIndex = -1
                            linkedPeer: leftStereoView
                            linkViews: root.linkStereoViews
                            onLinkViewsToggled: root._toggleViewLink(rightStereoView)
                            onInteracted: root._keyView = rightStereoView
                            videoPath: Measure.rightVideo
                            videoFrameCount: Measure.rightVideoFrameCount
                            frameWidth: Measure.frameWidth
                            frameHeight: Measure.frameHeight
                            fps: Measure.rightFps
                            absFrame: Measure.rightAbsFrame
                            pointA: Measure.rightPointA
                            pointB: Measure.rightPointB
                            pointADisplay: Measure.rightPointADisplay
                            pointBDisplay: Measure.rightPointBDisplay
                            playing: Measure.playing
                            rectifiedReady: Measure.rectifiedReady
                            previewTick: Measure.previewTick
                            placementEnabled: !Measure.playing && Measure.frameCount > 0
                                && (Measure.measureStep === 2 || Measure.measureStep === 3)
                            interactionEnabled: !Measure.playing && Measure.frameCount > 0
                            onPointPlaced: function(x, y) { Measure.placePoint(false, x, y) }
                            onPointMoved: function(idx, x, y) {
                                root._pointMoveStarted()
                                Measure.movePoint(false, idx, x, y)
                            }
                            onPointDeleteRequested: function(idx) { Measure.removePoint(false, idx) }
                            onPointDragFinished: {
                                Measure.finishPointDrag()
                                root._pointMoveFinished()
                            }
                            onFullscreenRequested: function(caption, src) {
                                viewFullscreen.caption = caption
                                viewFullscreen.imageSource = src
                                viewFullscreen.open()
                            }
                        }
                    }

                    // ── Dernier message, en surimpression discrète ────────
                    // Coin haut droit de la vue de droite : le seul que
                    // n'occupent ni les étiquettes des caméras (haut gauche)
                    // ni le contrôle de zoom (bas gauche).
                    Column {
                        id: viewNotices
                        objectName: "measureNotices"
                        z: 20
                        readonly property Item host: rightStereoView
                        // Vue étroite : le message prend la largeur de la
                        // vue, sous son étiquette, au lieu de disparaître.
                        readonly property bool narrowHost: host.width - Theme.measureNoticeClearance < Theme.s6 * 10
                        width: narrowHost ? Math.max(0, host.width - 2 * Theme.s2)
                            : Math.max(0, Math.min(Theme.s6 * 22, host.width - Theme.measureNoticeClearance))
                        x: host.x + host.width - width - Theme.s2
                        y: host.y + (narrowHost ? Theme.sz(64) : Theme.s2)
                        spacing: Theme.s1
                        visible: Measure.frameCount > 0 && width > Theme.s6 * 6

                        // Dernier message (observations, sélection).
                        Rectangle {
                            id: statusChip
                            objectName: "measureStatusChip"
                            anchors.right: parent.right
                            width: Math.min(parent.width, statusLabel.implicitWidth + Theme.s3 * 2 + Theme.s2 + Theme.s4)
                            // Deux lignes au plus.
                            height: Math.max(Theme.s6 + Theme.s2, statusLabel.implicitHeight + Theme.s2 * 2)
                            radius: Theme.radiusSm
                            color: Qt.rgba(0.01, 0.03, 0.05, 0.82)
                            border.color: Qt.rgba(1, 1, 1, 0.14)
                            border.width: 1
                            visible: message.length > 0 && !guidesFiche && !repeatsFiche
                            // Lot S2 : « Espèce · image N · 209,5 mm » d'un
                            // poisson dont la fiche est à l'écran : la fiche
                            // le dit déjà. Tout autre message reste.
                            readonly property bool repeatsFiche: root.dockShown
                                && Data.selectedAnnId.length > 0
                                && /^[^·]+ · image \d+( · [\d\s,.]+ mm(, longueur douteuse)?)?$/.test(message)
                            readonly property string message: Data.statusText
                            // « Longueur … préremplie - vérifiez … puis
                            // « Enregistrer le poisson » » : la fiche à l'écran
                            // le dit déjà, à côté du chiffre et du bouton.
                            readonly property bool guidesFiche: root.dockShown
                                && message.indexOf(qsTr("« Enregistrer le poisson »")) >= 0
                            RowLayout {
                                id: statusRow
                                anchors.fill: parent
                                anchors.leftMargin: Theme.s3
                                anchors.rightMargin: Theme.s2
                                spacing: Theme.s2
                                AppLabel {
                                    id: statusLabel
                                    objectName: "measureStatusText"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    // Espaces insécables dans « … » : un guillemet
                                    // ne reste jamais seul en fin de ligne.
                                    text: statusChip.message.replace(/« /g, "« ").replace(/ »/g, " »")
                                    wrapMode: Text.WordWrap
                                    maximumLineCount: 2
                                    elide: Text.ElideRight
                                    font.pixelSize: Theme.fzSm
                                    color: Theme.text
                                }
                                InfoDot { text: statusChip.message }
                            }
                        }
                    }

                    AppLabel {
                        objectName: "measureNoVideoLabel"
                        anchors.centerIn: parent
                        visible: Measure.frameCount <= 0 && !root.sessionWithoutTakes
                        muted: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        width: Math.min(parent.width - Theme.s6, 420)
                        text: Measure.openError.length > 0
                            ? Measure.openError + ". " + Measure.openErrorRemedy
                            : Measure.leftVideo.length > 0
                            ? qsTr("Ces vidéos ne donnent aucune image : vérifiez leur synchronisation, ou ajoutez-les de nouveau à la session (« + Vidéos », dans la barre du haut).")
                            : qsTr("Aucune vidéo chargée : choisissez une prise dans la barre du haut.")
                    }
                }

                // ── Lecture : transport, piste du poisson choisi posée sur
                // le curseur, puis les réglages, « vidéos en grand » et les
                // raccourcis.
                RowLayout {
                    id: transportLine
                    objectName: "measureTransportLine"
                    y: viewsFrame.y + viewsFrame.height
                    x: Theme.s3
                    width: parent.width - 2 * Theme.s3
                    height: transportBar.implicitHeight
                    spacing: Theme.s2

                    VideoTransportBar {
                        id: transportBar
                        objectName: "measureTransportBar"
                        Layout.fillWidth: true
                        frameIndex: Measure.frameIndex
                        frameCount: Measure.frameCount
                        fps: Measure.leftFps
                        playing: Measure.playing
                        // Numérotation de la page : image du fichier gauche
                        // (à partir de 0, comme la base et les exports) et
                        // temps du fichier gauche. Pendant un glissement, la
                        // position sous le curseur.
                        frameNumber: Measure.scrubLeftAbsFrame
                        lastFrameNumber: Measure.lastLeftAbsFrame
                        timeText: Sync.formatTimecode(Measure.scrubLeftAbsFrame, Measure.leftFps)
                        parseJump: function(text) { return Measure.jumpTargetIndex(text) }
                        onTogglePlay: root.requestTogglePlay()
                        onStepBy: function(d) { Measure.stepFrame(d) }
                        onSeek: function(f) {
                            if (Measure.playing)
                                Measure.togglePlay()
                            Measure.frameIndex = f
                        }
                        onScrubStarted: Measure.beginScrub()
                        onScrubbed: function(f) { Measure.scrubTo(f) }
                        onScrubEnded: function(f) { Measure.endScrub(f) }
                        onJumpEditFinished: transportFocus.forceActiveFocus()
                        markers: root.registryMarkers
                        // La piste du poisson choisi, à la même échelle.
                        laneShown: true
                        laneEvents: root.laneEvents
                        laneLabel: root.selectedNumber > 0 ? qsTr("N° %1").arg(root.selectedNumber) : ""
                        followStart: root.followStartIndex
                        onLaneEventActivated: function(eventId, frame) { Measure.frameIndex = frame }
                        // Calcul du trajet : la ligne d'attente commune prend
                        // la place du curseur, « Arrêter » garde la durée et
                        // la partie sûre (DP1, DP8).
                        busyText: root.computing
                            ? (Number(root.fishNumbers[root.followAnnId] || 0) > 0
                                ? qsTr("Calcul du trajet du poisson %1").arg(root.fishNumbers[root.followAnnId])
                                : qsTr("Calcul du trajet"))
                            : (root.longBusy ? qsTr("Analyse en cours") : "")
                        busyValue: root.computing ? Math.max(0, Math.min(1, Number(Fish.assistProgress) / 100)) : -1
                        busyCancelText: qsTr("Arrêter")
                        onBusyCancelRequested: root.computing ? Fish.stopAssistedTracking() : Fish.cancelTracking()
                    }

                    LineButton {
                        objectName: "measureSettingsHeaderButton"
                        visible: root._hostsSettings
                        glyph: "sliders"
                        lit: root._hostsSettings && root.sideShell.settingsOpen
                        tip: lit ? qsTr("Fermer les réglages") : qsTr("Réglages")
                        onClicked: root.sideShell.toggleSettings()
                    }
                    LineButton {
                        objectName: "bigVideosButton"
                        glyph: root.videosLarge ? "collapse" : "expand"
                        lit: root.videosLarge
                        readonly property bool active: root.videosLarge
                        tip: root.videosLarge ? qsTr("Afficher la fiche et le registre (Ctrl+Maj+F)")
                                              : qsTr("Vidéos en grand (Ctrl+Maj+F)")
                        onClicked: root.toggleBigVideos()
                    }
                    InfoDot {
                        objectName: "transportKeysHelp"
                        diameter: Theme.s5
                        maxTipWidth: 460
                        text: Measure.frameCount > 0 ? root.shortcutsText : ""
                    }
                }

                // ── Poignée du registre : sa hauteur, tirée et retenue ────
                AppSplitHandle {
                    id: registryHandle
                    objectName: "measureRegistryHandle"
                    free: true
                    orientation: Qt.Vertical
                    y: transportLine.y + transportLine.height
                    width: parent.width
                    visible: root.drawerLive
                    opacity: root.drawerReveal
                    readonly property string tip: qsTr("Hauteur du registre")
                    Accessible.role: Accessible.Separator
                    Accessible.name: tip
                    property real startHeight: 0
                    // Tiré sous sa plus petite hauteur, le registre se replie
                    // (sa barre seule) ; tiré vers le haut, il se rouvre.
                    onPressedChanged: if (pressed) startHeight = root.drawerHeight
                    onMoved: function(delta) {
                        const pull = startHeight - delta
                        const open = pull >= (root.minPanel + Theme.measureDrawerHeadH) / 2
                        if (open !== root.drawerOpen)
                            Theme.measureRegistryDrawerOpen = open
                        if (open)
                            root.registryWanted = Math.max(root.minPanel, Math.min(root.registryMaxHeight, pull))
                    }
                    onReleased: if (root.drawerOpen && root.registryWanted > 0)
                        root._keep(root.registrySizeKey, root.registryOpenHeight)
                    onResetRequested: {
                        Theme.measureRegistryDrawerOpen = true
                        root.registryWanted = 0
                        root._forget(root.registrySizeKey)
                    }
                }

                // ── Registre : il prend ce qui reste, jusqu'au bas ────────
                Item {
                    id: dockArea
                    objectName: "measureDock"
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: registryHandle.bottom
                    anchors.bottom: parent.bottom
                    visible: root.drawerLive
                    opacity: root.drawerReveal
                    clip: true
                    Rectangle {
                        anchors.fill: parent
                        color: Theme.bgElevated
                    }
                    Item {
                        id: dockRegistrySlot
                        objectName: "measureDockRegistry"
                        anchors.fill: parent
                        // Un seul registre : tableau dense, replié à sa barre.
                        CompactRegistryPanel {
                            id: registryPanel
                            anchors.fill: parent
                            dense: true
                            collapsed: !root.drawerOpen
                            onCollapseToggled: root.toggleRegistryDrawer()
                            // Écrire dans une case : la liste, la règle et
                            // l'enregistrement de la fiche, sans rien d'autre.
                            taxonOptions: fishPanel.taxonOptions
                            onTaxonChosen: function(text, rank) {
                                fishPanel.chooseTaxon(text, rank)
                                fishPanel.saveFish()
                            }
                            onEditClosed: transportFocus.forceActiveFocus()
                        }
                    }
                }
            }

            // ── Ouverture d'une prise : la ligne d'attente commune ───
            // L'onglet s'affiche tout de suite, les vidéos s'ouvrent hors
            // du fil de l'interface (R-ATTENTE).
            Rectangle {
                id: openingState
                objectName: "measureOpeningState"
                anchors.fill: parent
                // La bascule vers la prise (copie de l'établi) précède
                // l'ouverture des vidéos : la même ligne couvre les deux.
                readonly property string switchText: root._sessionsApi
                    && Sessions.contextLoading === true ? String(Sessions.contextLoadingText || "") : ""
                visible: Measure.opening || switchText.length > 0
                color: Theme.bg
                radius: Theme.radiusMd
                ProgressLine {
                    anchors.centerIn: parent
                    width: Math.min(Theme.sz(420), parent.width - Theme.s6 * 2)
                    text: Measure.opening ? Measure.openingText : parent.switchText
                }
            }

            // ── Session sans prise : état vide conçu ─────────────────
            // Rien à mesurer tant que les vidéos du site ne sont pas
            // ajoutées : on le dit, avec le geste qui débloque.
            Rectangle {
                id: noTakesState
                objectName: "measureNoTakesState"
                anchors.fill: parent
                visible: (root.sessionWithoutTakes || root.takeToOpen !== null) && !openingState.visible
                color: Theme.bg
                radius: Theme.radiusMd

                onVisibleChanged: if (visible) noTakesEntry.restart()
                Component.onCompleted: if (visible) noTakesEntry.restart()

                ParallelAnimation {
                    id: noTakesEntry
                    NumberAnimation { target: noTakesContent; property: "opacity"; from: 0; to: 1; duration: 240; easing.type: Theme.easeOut }
                    NumberAnimation { target: noTakesShift; property: "y"; from: 12; to: 0; duration: 240; easing.type: Theme.easeOut }
                }

                ColumnLayout {
                    id: noTakesContent
                    anchors.centerIn: parent
                    width: Math.min(680, parent.width - Theme.s6 * 2)
                    spacing: Theme.s4
                    transform: Translate { id: noTakesShift; y: 0 }

                    // Deux cadres vides, gauche et droite : la paire de
                    // vidéos attendue.
                    Row {
                        Layout.alignment: Qt.AlignHCenter
                        spacing: Theme.s3
                        Repeater {
                            model: [qsTr("Gauche"), qsTr("Droite")]
                            delegate: Rectangle {
                                required property var modelData
                                width: 128
                                height: 80
                                radius: Theme.radiusMd
                                color: Theme.video
                                border.color: Theme.border2
                                border.width: 1
                                SessionBar.Glyph {
                                    anchors.centerIn: parent
                                    width: 28
                                    height: 28
                                    name: "video"
                                    weight: 1.6
                                    tint: Theme.textDim
                                }
                                Text {
                                    anchors.left: parent.left
                                    anchors.bottom: parent.bottom
                                    anchors.margins: Theme.s2
                                    text: modelData
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fzSm
                                    color: Theme.textMuted
                                }
                            }
                        }
                    }

                    Text {
                        objectName: "measureNoTakesTitle"
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: root.takeProblem.length > 0
                            ? String(root.takeToOpen.statusLabel)
                            : Measure.openError.length > 0 ? Measure.openError
                            : (root.takeToOpen !== null
                            ? qsTr("Choisissez la prise à mesurer")
                            : qsTr("Cette session n'a pas encore de vidéos du site"))
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzXl
                        font.weight: Font.DemiBold
                        color: Theme.text
                    }
                    // Un seul bouton « Importer », dans la barre de session
                    // (30/11/2026) : il porte ici l'étape suivante, en bleu.
                    Text {
                        objectName: "measureNoTakesHint"
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: root.takeProblem === "missing"
                            ? qsTr("%1 : « %2 » n'est plus à sa place (dossier renommé, déplacé, ou disque débranché). Indiquez le dossier où elle se trouve : la vidéo est reconnue par son contenu, ses mesures restent.")
                                .arg(root.takeToOpen.label).arg(root.takeProblemName)
                            : root.takeProblem === "changed"
                            ? qsTr("%1 : « %2 » n'est plus la vidéo filmée (fichier remplacé ou réencodé). Rien n'a été écrit. Indiquez la vidéo d'origine.")
                                .arg(root.takeToOpen.label).arg(root.takeProblemName)
                            : root.takeProblem === "cloud"
                            ? qsTr("%1 : « %2 » est dans le nuage, pas encore sur ce PC. Téléchargez-la (« Toujours conserver sur cet appareil »), puis rouvrez la prise.")
                                .arg(root.takeToOpen.label).arg(root.takeProblemName)
                            : Measure.openError.length > 0 ? Measure.openErrorRemedy
                            : root.takeToOpen !== null
                            ? qsTr("La calibration est ouverte. Ouvrez une prise : ses vidéos, sa synchro et ses mesures s'affichent ici. Les autres prises sont dans la barre du haut.")
                            : qsTr("Importez les vidéos des deux caméras filmées sur le site avec le bouton « Importer », en haut : chaque paire devient une prise, à synchroniser puis à mesurer ici.")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzMd
                        lineHeight: 1.45
                        color: Theme.textMuted
                    }
                    PrimaryButton {
                        objectName: "measureOpenTakeButton"
                        visible: root.takeToOpen !== null
                        Layout.alignment: Qt.AlignHCenter
                        Layout.topMargin: Theme.s2
                        enabled: !(root.takeProblem.length > 0 && Sessions.relinkBusy === true)
                        text: root.takeProblem === "missing"
                            ? (Sessions.relinkBusy === true ? String(Sessions.relinkProgressText || qsTr("Recherche des vidéos…"))
                                                            : qsTr("Indiquer le dossier des vidéos"))
                            : root.takeProblem === "changed" ? qsTr("Relier la vidéo d'origine…")
                            : root.takeProblem === "cloud" ? qsTr("Rouvrir la %1").arg(String(root.takeToOpen.label).toLowerCase())
                            : root.takeToOpen !== null
                            ? (root.takeToOpen.status === "todo_sync"
                                ? qsTr("Ouvrir la %1 (à synchroniser)").arg(String(root.takeToOpen.label).toLowerCase())
                                : qsTr("Mesurer la %1").arg(String(root.takeToOpen.label).toLowerCase()))
                            : ""
                        onClicked: {
                            if (root.takeProblem === "missing")
                                Sessions.relinkFromFolder()
                            else if (root.takeProblem === "changed")
                                Sessions.relinkTake(root.takeToOpen.pairId, "")
                            else if (Sessions.activeContext.pairId === root.takeToOpen.pairId
                                     || typeof Sessions.requestContext !== "function")
                                Sessions.activateTake(root.takeToOpen.pairId)
                            else
                                // La ligne d'attente d'abord, la copie de
                                // l'établi ensuite (comme la pastille).
                                Sessions.requestContext(Sessions.takeContextKind, root.takeToOpen.pairId)
                        }
                    }
                }
            }
        }
    }
}
