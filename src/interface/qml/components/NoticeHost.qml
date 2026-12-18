import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Messages de retour (lot B) : en bas au centre, au-dessus de tout, sur
// toutes les pages. Un message à la fois : pastille de couleur et icône
// (vert succès, ambre attention, rouge erreur, bleu info), texte, lien
// « Détails » facultatif, croix. Entrée glissée et fondue (200 ms).
// Succès et info partent seuls après 6 s (le survol suspend le délai) ;
// attention et erreur restent jusqu'à ce qu'on les ferme. Les suivants
// attendent leur tour, comptés à côté de la croix : rien ne s'empile.
//
// Canal unique côté Python : `App.notified(kind, text, details)`, branché
// par `Main.qml` sur `push()`.
//
// Recette finale du 29/11/2026 : le message de résolution de la prise 2
// restait sur la prise 1 puis suivait sur Sessions, Bilan et Données, où il
// couvrait le bas du bilan et les boutons d'export. Deux règles depuis :
// - un message propre à la prise ouverte (`scopeOf`) part quand on quitte
//   cette prise ou la page Mesure, dont le bandeau, lui, reste ; il passe
//   aussi seul après `autoHideMs`, comme une info ;
// - aucun message ne couvre un bouton : `reservedHeight` est la place qu'il
//   prend en bas, que `Main.qml` retire aux pages tant qu'il est là.
// Huitième retour (30/11/2026) : « Le poisson en cours n'est pas enregistré »
// (`Data.unsavedFishText`) part dès que la fiche est enregistrée ou
// abandonnée ; il restait après « Abandonner » et le déplacement de la prise.
// Jeu par profil (07/12/2026) : tout message envoyé par la page Mesure sur la
// prise ouverte (`Measure.isTakeNotice` : cadre non retrouvé, calibration,
// espèce refusée) appartient à cette prise ; « Longueur douteuse, rien n'est
// enregistré » (`Data.doubtSaveTexts`) part dès que le doute est levé.
// Lot T (R-ENREG) : « Enregistré » (`Settings.savedText`) est bref : une
// pastille étroite, partie en `briefHideMs`, qui ne déplace pas la page et ne
// prend jamais la place d'une attention ou d'une erreur.
// Lot Y3 (tour du 17/12/2026) : « La Prise 1 porte déjà 2 mesures : elle ne
// peut pas être retirée », née d'un geste sur Sessions, suivait encore sur
// Préférences. Une attention appartient à la page où elle est née et part
// quand on la quitte ; celles de la fenêtre (disque presque plein, dossier
// synchronisé : `App.isWindowNotice`) et les erreurs restent.
Popup {
    id: root
    objectName: "noticeHost"

    // Page Mesure (`app_controller.PAGE_MEASURE`, un test garde l'accord).
    readonly property int measurePage: 4

    // Hauteur à laisser libre sous les pages : le message et ses marges.
    readonly property real reservedHeight: root.current !== null && root.visible && !root.brief
        ? card.height + Theme.s6 + Theme.s3 : 0

    // Message affiché ({ kind, text, details, scope }) ou null.
    property var current: null
    // Messages en attente, dans l'ordre d'arrivée.
    property var queue: []
    readonly property int pendingCount: queue.length
    property int autoHideMs: 6000
    property int briefHideMs: 1600
    readonly property bool brief: current !== null && current.brief === true
    function isBrief(text) {
        return typeof Settings !== "undefined" && Settings !== null
            && text === String(Settings.savedText || "")
    }
    readonly property int maxQueue: 6
    property bool detailsOpen: false

    readonly property string kind: current ? String(current.kind) : "info"
    readonly property string message: current ? String(current.text) : ""
    readonly property string details: current && current.details ? String(current.details) : ""
    // Passent seuls : succès et informations. Un refus ou une erreur reste
    // jusqu'à ce qu'on le ferme, ou que son état soit réglé (revue du 07/12/2026).
    readonly property bool passing: current !== null && current.passes === true
    function passesAlone(item) {
        return item.kind === "success" || item.kind === "info"
    }

    function tone(k) {
        if (k === "success")
            return { fill: Theme.ok, glyph: "check", ink: Theme.bg }
        if (k === "warning")
            return { fill: Theme.warn, glyph: "warning", ink: Theme.bg }
        if (k === "error")
            return { fill: Theme.danger, glyph: "close", ink: Theme.bg }
        return { fill: Theme.accent, glyph: "info", ink: "#ffffff" }
    }
    readonly property var currentTone: tone(kind)

    function normalized(k) {
        const v = String(k || "").toLowerCase()
        return (v === "success" || v === "warning" || v === "error" || v === "info") ? v : "info"
    }

    function sameAs(a, b) {
        return a && b && a.kind === b.kind && a.text === b.text
    }

    // Prise à laquelle un message appartient, ou "" s'il vaut pour la fenêtre.
    function scopeOf(text) {
        if (typeof Data !== "undefined" && Data) {
            if (String(Data.unsavedFishText || "") === text)
                return root.fishScope
            const doubt = Data.doubtSaveTexts || []
            for (let i = 0; i < doubt.length; ++i)
                if (String(doubt[i]) === text)
                    return root.doubtScope
        }
        if (typeof Measure === "undefined" || !Measure)
            return ""
        if (typeof Measure.isTakeNotice === "function" && Measure.isTakeNotice(text))
            return root.currentTakeScope()
        return ""
    }
    readonly property string fishScope: "fish"
    readonly property string doubtScope: "doubt"
    function takeScoped(item) {
        return String(item && item.scope || "").indexOf("take:") === 0
    }
    function currentTakeScope() {
        return typeof Measure !== "undefined" && Measure ? "take:" + String(Measure.leftVideo || "") : ""
    }
    function onMeasurePage() {
        return typeof App === "undefined" || !App || Number(App.currentPage) === root.measurePage
    }

    // Attention née d'un geste sur une page : elle appartient à cette page.
    // Sans `App.isWindowNotice` (essais isolés), rien ne change.
    function pageBound(text) {
        return typeof App !== "undefined" && App && typeof App.isWindowNotice === "function"
            && !App.isWindowNotice(text)
    }
    function pageScoped(item) {
        return String(item && item.scope || "").indexOf("page:") === 0
    }
    function currentPageScope() {
        return "page:" + Number(App.currentPage)
    }
    // Un geste qui avertit ET change de page (« aucune vidéo », puis
    // Sessions) : l'attention toute fraîche suit sur la page d'arrivée.
    readonly property int gestureMs: 800
    function dropOtherPages() {
        if (typeof App === "undefined" || !App)
            return
        const here = root.currentPageScope()
        const now = Date.now()
        function stale(item) {
            if (!root.pageScoped(item) || String(item.scope) === here)
                return false
            if (now - Number(item.at || 0) < root.gestureMs) {
                item.scope = here
                return false
            }
            return true
        }
        const kept = root.queue.filter(function(item) { return !stale(item) })
        if (kept.length !== root.queue.length)
            root.queue = kept
        if (root.current !== null && stale(root.current))
            root.dismiss()
    }

    // Retire les messages propres à une prise qui n'est plus celle à
    // l'écran (autre prise, ou plus sur la page Mesure).
    function dropOtherTakes() {
        const keep = root.onMeasurePage() ? root.currentTakeScope() : ""
        function stale(item) {
            return root.takeScoped(item) && String(item.scope) !== keep
        }
        const kept = root.queue.filter(function(item) { return !stale(item) })
        if (kept.length !== root.queue.length)
            root.queue = kept
        if (root.current !== null && stale(root.current))
            root.dismiss()
    }

    // Nouveau message. Un succès ou une info à l'écran laisse la place tout
    // de suite ; une attention ou une erreur attend qu'on la ferme.
    function push(k, text, details) {
        const t = String(text || "").trim()
        if (t.length === 0)
            return
        const item = { kind: root.normalized(k), text: t, details: String(details || ""),
                       scope: root.scopeOf(t), at: Date.now() }
        if (item.scope.length === 0 && item.kind === "warning" && root.pageBound(t))
            item.scope = root.currentPageScope()
        item.passes = root.passesAlone(item)
        item.brief = root.isBrief(t)
        // « Enregistré » ne fait pas attendre ni ne remplace un message à lire.
        if (item.brief && root.current !== null && !root.passing)
            return
        // Message d'une prise arrivé hors de la page Mesure : son bandeau le
        // dira quand on y sera ; rien ne s'affiche sur une autre page.
        if (root.takeScoped(item) && !root.onMeasurePage())
            return
        // La prise ouverte a changé : les messages de l'ancienne partent.
        root.dropOtherTakes()
        if (root.sameAs(root.current, item)) {
            if (root.passing)
                hideTimer.restart()
            return
        }
        for (let i = 0; i < root.queue.length; ++i)
            if (root.sameAs(root.queue[i], item))
                return
        if (root.current === null) {
            root.show(item)
            return
        }
        const q = root.queue.slice()
        q.push(item)
        // File bornée : on lâche d'abord les plus anciens messages passagers.
        while (q.length > root.maxQueue) {
            let dropped = false
            for (let j = 0; j < q.length; ++j) {
                if (q[j].kind === "success" || q[j].kind === "info") {
                    q.splice(j, 1)
                    dropped = true
                    break
                }
            }
            if (!dropped)
                q.shift()
        }
        root.queue = q
        if (root.passing)
            root.dismiss()
    }

    function show(item) {
        root.detailsOpen = false
        root.current = item
        if (!root.opened)
            root.open()
        slideIn.restart()
        if (item.passes === true)
            hideTimer.restart()
        else
            hideTimer.stop()
    }

    // Ferme le message affiché ; le suivant prend sa place.
    function dismiss() {
        if (root.current === null || slideOut.running)
            return
        hideTimer.stop()
        slideOut.restart()
    }

    function next() {
        if (root.queue.length > 0) {
            const q = root.queue.slice()
            const item = q.shift()
            root.queue = q
            root.show(item)
        } else {
            root.current = null
            root.close()
        }
    }

    // Messages devenus sans objet. Au changement de page, seuls les
    // messages d'information (info, succès) s'effacent : une erreur
    // d'enregistrement ne doit pas disparaître parce qu'on a changé de page
    // (relecture du lot M) ; elle reste jusqu'à ce qu'on la ferme. Quand une
    // prise s'ouvre avec succès, les erreurs d'ouverture de l'ancienne
    // (« Impossible d'ouvrir la prise… », tour du 27/11/2026) partent aussi.
    // Une attention de la fenêtre reste toujours (lot B) ; celle d'une page
    // part avec sa page (`dropOtherPages`, lot Y3).
    function dropStale(kinds) {
        const gone = kinds || ["info", "success"]
        const kept = root.queue.filter(function(item) { return gone.indexOf(item.kind) < 0 })
        if (kept.length !== root.queue.length)
            root.queue = kept
        if (root.current !== null && gone.indexOf(root.kind) >= 0)
            root.dismiss()
    }
    Connections {
        target: typeof App !== "undefined" ? App : null
        ignoreUnknownSignals: true
        function onCurrentPageChanged() {
            root.dropStale(["info", "success"])
            root.dropOtherTakes()
            root.dropOtherPages()
        }
    }
    Connections {
        target: typeof Measure !== "undefined" ? Measure : null
        ignoreUnknownSignals: true
        function onLeftVideoChanged() {
            if (String(Measure.leftVideo || "").length > 0)
                root.dropStale(["info", "success", "error"])
            root.dropOtherTakes()
        }
    }

    // Plus aucun poisson en attente : son refus n'a plus d'objet.
    function dropFishIfDone() {
        if (typeof Data === "undefined" || !Data || Data.hasUnsavedFish())
            return
        function fish(item) { return String(item && item.scope || "") === root.fishScope }
        const kept = root.queue.filter(function(item) { return !fish(item) })
        if (kept.length !== root.queue.length)
            root.queue = kept
        if (root.current !== null && fish(root.current))
            root.dismiss()
    }
    // Doute levé (gardé, repris, fiche enregistrée ou fermée) : « Longueur
    // douteuse, rien n'est enregistré » n'est plus vrai.
    function dropDoubtIfDone() {
        if (typeof Data === "undefined" || !Data || Data.measureDoubt === true)
            return
        function doubt(item) { return String(item && item.scope || "") === root.doubtScope }
        const kept = root.queue.filter(function(item) { return !doubt(item) })
        if (kept.length !== root.queue.length)
            root.queue = kept
        if (root.current !== null && doubt(root.current))
            root.dismiss()
    }
    Connections {
        target: typeof Data !== "undefined" ? Data : null
        ignoreUnknownSignals: true
        function onDraftChanged() { root.dropFishIfDone(); root.dropDoubtIfDone() }
        function onLeaveAskChanged() { root.dropFishIfDone() }
        function onMeasureDoubtChanged() { root.dropDoubtIfDone() }
        function onSelectedAnnIdChanged() { root.dropDoubtIfDone() }
    }

    // Un message devenu faux part, même une attention : la calibration en
    // échec puis réussie (`Sessions.noticeWithdrawn`, 07/12/2026).
    function withdraw(text) {
        const t = String(text || "").trim()
        const kept = root.queue.filter(function(item) { return item.text !== t })
        if (kept.length !== root.queue.length)
            root.queue = kept
        if (root.current !== null && root.message === t)
            root.dismiss()
    }
    Connections {
        target: typeof Sessions !== "undefined" ? Sessions : null
        ignoreUnknownSignals: true
        function onNoticeWithdrawn(text) { root.withdraw(text) }
    }

    // Tout effacer (tests, changement de contexte majeur).
    function clearAll() {
        hideTimer.stop()
        root.queue = []
        root.current = null
        root.close()
    }

    Timer {
        id: hideTimer
        interval: root.brief ? root.briefHideMs : root.autoHideMs
        onTriggered: {
            if (toastHover.hovered)
                restart()
            else
                root.dismiss()
        }
    }

    parent: Overlay.overlay
    modal: false
    focus: false
    // Au-dessus des fenêtres modales (confirmation, ajout de prises).
    z: 10000
    padding: 0
    closePolicy: Popup.NoAutoClose
    width: root.brief ? Math.ceil(mainRow.implicitWidth) + Theme.s4 + Theme.s2
        : (parent ? Math.min(1160, parent.width - Theme.s6 * 2) : 960)
    height: card.height
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? parent.height - height - Theme.s6 : 0
    background: Item {}

    ParallelAnimation {
        id: slideIn
        NumberAnimation { target: card; property: "opacity"; from: 0; to: 1; duration: Theme.motionBase; easing.type: Easing.OutCubic }
        NumberAnimation { target: cardShift; property: "y"; from: 16; to: 0; duration: Theme.motionBase; easing.type: Easing.OutCubic }
    }
    SequentialAnimation {
        id: slideOut
        ParallelAnimation {
            NumberAnimation { target: card; property: "opacity"; to: 0; duration: Theme.motionFast + 30; easing.type: Easing.InCubic }
            NumberAnimation { target: cardShift; property: "y"; to: 12; duration: Theme.motionFast + 30; easing.type: Easing.InCubic }
        }
        ScriptAction { script: root.next() }
    }

    contentItem: Item {
        implicitHeight: card.height

        Rectangle {
            id: card
            objectName: "noticeCard"
            width: parent.width
            height: Math.max(48, mainRow.implicitHeight + Theme.s2 * 2)
                    + (root.detailsOpen ? detailsText.implicitHeight + Theme.s4 : 0)
            anchors.bottom: parent.bottom
            radius: Theme.radius
            color: Theme.elevated
            border.color: Theme.border2
            border.width: 1
            transform: Translate { id: cardShift; y: 0 }
            Behavior on height { NumberAnimation { duration: Theme.motionBase; easing.type: Easing.OutCubic } }

            Accessible.role: Accessible.AlertMessage
            Accessible.name: root.message
            HoverHandler { id: toastHover }

            Text {
                id: detailsText
                objectName: "noticeDetailsText"
                visible: root.detailsOpen
                x: Theme.s4 + 28 + Theme.s4
                y: Theme.s3
                width: card.width - x - Theme.s4
                text: root.details
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.sz(15)
                lineHeight: 1.4
                color: Theme.textMuted
            }

            RowLayout {
                id: mainRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.leftMargin: Theme.s4
                anchors.rightMargin: Theme.s2
                height: Math.max(48, implicitHeight + Theme.s2 * 2)
                spacing: Theme.s4

                Rectangle {
                    objectName: "noticeBadge"
                    Layout.preferredWidth: 28
                    Layout.preferredHeight: 28
                    Layout.alignment: Qt.AlignVCenter
                    radius: 14
                    color: root.currentTone.fill
                    SessionBar.Glyph {
                        anchors.centerIn: parent
                        width: 18
                        height: 18
                        name: root.currentTone.glyph
                        weight: 2.4
                        tint: root.currentTone.ink
                    }
                }

                Text {
                    objectName: "noticeText"
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignVCenter
                    Layout.topMargin: Theme.s2
                    Layout.bottomMargin: Theme.s2
                    text: root.message
                    wrapMode: Text.WordWrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzLg
                    color: Theme.text
                }

                Text {
                    objectName: "noticeDetailsLink"
                    visible: root.details.length > 0
                    Layout.alignment: Qt.AlignVCenter
                    text: root.detailsOpen ? qsTr("Masquer") : qsTr("Détails")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzLg
                    font.weight: Font.Medium
                    color: Theme.accentText
                    MouseArea {
                        anchors.fill: parent
                        anchors.margins: -Theme.s2
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.detailsOpen = !root.detailsOpen
                    }
                }

                Text {
                    objectName: "noticePending"
                    visible: root.pendingCount > 0
                    Layout.alignment: Qt.AlignVCenter
                    text: root.pendingCount > 1 ? qsTr("+%1 messages").arg(root.pendingCount)
                                                : qsTr("+1 message")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.sz(15)
                    font.features: { "tnum": 1 }
                    color: Theme.textMuted
                }

                Rectangle {
                    Layout.preferredWidth: 1
                    Layout.preferredHeight: 28
                    Layout.alignment: Qt.AlignVCenter
                    color: Theme.border2
                }

                Rectangle {
                    objectName: "noticeCloseButton"
                    Layout.preferredWidth: 40
                    Layout.preferredHeight: 40
                    Layout.alignment: Qt.AlignVCenter
                    radius: Theme.radiusSm
                    color: closeMa.containsMouse ? Theme.surfaceHover : "transparent"
                    Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                    Accessible.role: Accessible.Button
                    Accessible.name: qsTr("Fermer le message")
                    SessionBar.Glyph {
                        anchors.centerIn: parent
                        width: 18
                        height: 18
                        name: "close"
                        tint: Theme.textMuted
                    }
                    MouseArea {
                        id: closeMa
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.dismiss()
                    }
                }
            }
        }
    }
}
