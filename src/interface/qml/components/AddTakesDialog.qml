import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import AquaMeasure

// Importer depuis le PC : on choisit les fichiers horaires de chaque
// caméra, l'application les apparie dans l'ordre des noms, on corrige d'un
// cran si une caméra a un fichier de plus, puis on ajoute les prises.
// Des durées différentes sont signalées en ambre sans bloquer l'ajout.
//
// Une caméra arrêtée plus tôt (cas terrain 7) : ses fichiers manquants
// laissent des vidéos seules, montrées avant de valider (ligne ambre « Vidéo
// seule », « Restera de côté ») ; seules les paires complètes sont ajoutées.
// La fenêtre reste ouverte pendant l'ajout et ne se ferme qu'au succès : un
// refus s'affiche ici, la saisie est conservée.
//
// C'est le seul endroit où une vidéo entre dans une session : la fenêtre
// Importer (30/11/2026, « fais un bouton importer avec des options »). Son
// accueil propose trois façons d'importer, chacune dite par son titre :
// depuis le PC (ce tableau, avec le rôle de chaque paire : prise, mire, ou
// les deux), la vidéo de la mire réutilisée comme prise (même fichier, même
// synchro), une paire déjà dans une session (rouverte, rien n'est recréé).
// En mode « mire », la même fenêtre choisit les deux vidéos de la mire.
// Chaque vidéo est montrée avant de valider : une image, sa durée, sa
// résolution, sa fréquence d'images. Une vidéo illisible (fichier vide,
// index manquant, codec non lu) est dite et ne peut pas être ajoutée.
Popup {
    id: root
    objectName: "addTakesDialog"

    property string sessionName: ""
    // « home » : l'accueil (trois tuiles) ; « takes » : depuis le PC
    // (plusieurs paires) ; « mire » : une paire, la mire ; « mireTake » : la
    // mire réutilisée comme prise ; « open » : une paire déjà dans une session.
    property string mode: "takes"
    readonly property bool mire: mode === "mire"
    readonly property bool tableMode: mode === "takes" || mode === "mire"
    readonly property var modes: ["home", "takes", "mire", "mireTake", "open"]
    // Pages de l'application (`app_controller.PAGE_SYNC`, `PAGE_CALIB`,
    // `PAGE_MEASURE` ; un test garde l'accord).
    readonly property int syncPage: 2
    readonly property int calibPage: 3
    readonly property int measurePage: 4
    // Rôle de chaque paire choisie depuis le PC : chemin gauche|droite vers
    // « take », « mire » ou « both ». Par défaut : une prise.
    property var roles: ({})
    // Options avancées de l'accueil dépliées.
    property bool advancedOpen: false
    // Ce que le contrôleur dit de la mire réutilisée comme prise, de la
    // session (mire, prises) et des autres sessions.
    readonly property var offer: api && Sessions.mireTakeOffer ? Sessions.mireTakeOffer : ({})
    readonly property var calib: api && Sessions.selectedCalibration ? Sessions.selectedCalibration : ({})
    readonly property var sessionTakes: api && Sessions.selectedTakes ? Sessions.selectedTakes : []
    readonly property var otherSessions: api && Sessions.moveTargets ? Sessions.moveTargets : []
    // Aperçus décodés hors du fil de l'interface : chemin vers adresse de
    // l'image. Ils arrivent un par un (`Sessions.previewReady`).
    property var previews: ({})
    // Aperçu agrandi (survol d'une vignette, ou clic pour le garder).
    property string zoomUrl: ""
    property string zoomName: ""
    property bool zoomPinned: false
    readonly property int blockedCount: {
        let n = 0
        for (let i = 0; i < rows.length; ++i)
            if (rows[i].blocked === true)
                n += 1
        return n
    }
    property var leftPaths: []
    property var rightPaths: []
    // > 0 : la caméra gauche descend d'un cran par unité (sa première vidéo
    // rejoint la deuxième de droite) ; < 0 : elle monte.
    property int shift: 0
    // Paires complètes proposées par `Sessions.proposeTakePairs`.
    property var pairs: []
    // Lignes affichées : vidéos seules en tête (décalage), paires, vidéos
    // seules en fin (caméra plus courte). Une vidéo seule : { solo: true,
    // side: "left" | "right", path, name }.
    property var rows: []
    // Ajout en cours (les empreintes se calculent en tâche de fond).
    property bool busy: false
    property string errorText: ""

    readonly property bool api: typeof Sessions !== "undefined" && Sessions !== null
    // Lignes à vérifier : seulement ce qui fausserait la mesure.
    readonly property int warningCount: cautionCount
    readonly property int aloneLeft: {
        let n = 0
        for (let i = 0; i < rows.length; ++i)
            if (rows[i].solo && rows[i].side === "left")
                n += 1
        return n
    }
    readonly property int aloneRight: {
        let n = 0
        for (let i = 0; i < rows.length; ++i)
            if (rows[i].solo && rows[i].side === "right")
                n += 1
        return n
    }
    // Compatibilité : vidéos sans partenaire, par caméra.
    readonly property int unpairedLeft: aloneLeft
    readonly property int unpairedRight: aloneRight

    parent: Overlay.overlay
    modal: true
    focus: true
    padding: 0
    // Pendant l'ajout, ni Échap ni la croix : la fenêtre attend le résultat.
    closePolicy: root.busy ? Popup.NoAutoClose : Popup.CloseOnEscape
    // Bande du bas laissée au message de retour (NoticeHost, 48 px + marges) :
    // un message qui reste ne cache jamais Annuler ni Ajouter.
    readonly property int noticeLane: 48 + Theme.s6 + Theme.s2
    // Assez large pour lire en entier, sous chaque aperçu, la durée, la
    // résolution et les images par seconde (1366 px compris).
    // Avec la colonne « Devient » (rôle de chaque paire), un peu plus large :
    // la durée, la résolution et les images par seconde restent lisibles.
    readonly property int maxWidth: Theme.sz(rolesShown ? 1320 : 1180)
    width: parent ? Math.min(root.maxWidth, parent.width - Theme.s6 * 4) : root.maxWidth
    height: parent ? Math.min(implicitHeight, parent.height - Theme.s6 * 2 - noticeLane) : implicitHeight
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? Math.max(Theme.s6, Math.round((parent.height - noticeLane - height) / 2)) : 0
    transformOrigin: Item.Center

    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 220; easing.type: Easing.OutCubic }
            NumberAnimation { property: "scale"; from: 0.98; to: 1; duration: 220; easing.type: Easing.OutCubic }
        }
    }
    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 140; easing.type: Easing.OutCubic }
    }

    Overlay.modal: Rectangle {
        color: Qt.rgba(0, 0, 0, 0.55)
    }

    background: Rectangle {
        color: Theme.elevated
        radius: Theme.radiusLg
        border.color: Theme.border2
        border.width: 1
    }

    // `mode`, `left` et `right` sont facultatifs : une autre page peut ouvrir
    // la fenêtre avec une vidéo déjà choisie de chaque côté.
    function openFor(name, mode, left, right) {
        root.sessionName = name || ""
        root.mode = root.modes.indexOf(String(mode)) >= 0 ? String(mode) : "takes"
        root.leftPaths = left ? [String(left)] : []
        root.rightPaths = right ? [String(right)] : []
        root.shift = 0
        root.pairs = []
        root.rows = []
        root.roles = ({})
        root.rolesTouched = false
        root.mireProposalText = ""
        root.preferMire = false
        root.newCalibration = false
        root.advancedOpen = false
        root.replacingMire = false
        root.busy = false
        root.errorText = ""
        root.zoomUrl = ""
        root.zoomPinned = false
        root.open()
        root.recompute()
    }

    // Vidéos déposées sur la fenêtre de l'application : le tableau « Depuis
    // le PC » prérempli des deux caméras, à vérifier avant de valider.
    function openFiles(name, lefts, rights) {
        root.openFor(name, "takes", "", "")
        root.leftPaths = (lefts || []).map(p => String(p))
        root.rightPaths = (rights || []).map(p => String(p))
        root.recompute()
    }

    // Le bouton « Importer » : l'accueil, ou directement une option.
    // ``pcMire`` : « Depuis le PC », la mire attendue. Une seule façon
    // d'importer (session vide) : le tableau « Depuis le PC » directement.
    // ``newCalib`` (D17) : « Ajouter une calibration », la paire choisie comme
    // mire ouvre la calibration suivante de la session.
    function openImport(name, mode) {
        let m = String(mode || "home")
        const addsCalibration = m.indexOf("newCalib") === 0
        const mireFirst = m.indexOf("pcMire") === 0 || addsCalibration
        if (mireFirst)
            m = "takes"
        if (m === "home" && root.compactHome)
            m = "takes"
        root.openFor(name, m, "", "")
        root.preferMire = mireFirst
        root.newCalibration = addsCalibration
    }

    // Passer d'une option à l'autre sans fermer la fenêtre (tuiles, retour).
    function go(mode, left, right) {
        if (root.busy)
            return
        root.openFor(root.sessionName, mode, left, right)
    }

    // ── Rôle des paires choisies depuis le PC ───────────────────────────
    function rowKey(row) {
        return String(row.left || row.leftPath || "") + "|" + String(row.right || row.rightPath || "")
    }
    function roleOf(row) {
        const r = root.roles[root.rowKey(row)]
        return r ? String(r) : "take"
    }
    // Une seule mire par session : choisir « Mire » (ou « Les deux ») sur
    // une paire rend les autres à « Prise ».
    function setRole(row, role) {
        if (root.busy)
            return
        const next = {}
        const key = root.rowKey(row)
        for (const k in root.roles)
            if (k !== key && !(role !== "take" && root.roles[k] !== "take"))
                next[k] = root.roles[k]
        next[key] = role
        root.roles = next
        root.rolesTouched = true
        root.mireProposalText = ""
        root.errorText = ""
    }
    readonly property int mireRoleCount: {
        let n = 0
        for (let i = 0; i < pairs.length; ++i)
            if (root.roleOf(pairs[i]) !== "take")
                n += 1
        return n
    }
    readonly property int takeRoleCount: {
        let n = 0
        for (let i = 0; i < pairs.length; ++i)
            if (root.roleOf(pairs[i]) !== "mire")
                n += 1
        return n
    }
    // Le rôle se choisit dès que l'API d'import le permet (mode « takes »).
    readonly property bool rolesShown: mode === "takes" && api && typeof Sessions.importPairs === "function"

    // ── Ce que dit chaque ligne (décision du 30/11/2026) ────────────────
    // Ambre : la paire est peut-être fausse. Gris : une information (durées,
    // résolutions, vidéos de la mire, autre session). Rouge : non importée.
    readonly property var texts: api && Sessions.importTexts ? Sessions.importTexts : ({})
    // La paire choisie comme mire dans cette fenêtre (rôle « Mire » ou
    // « Mire et prise ») : c'est à elle que les prises se comparent.
    readonly property var batchMire: {
        if (!rolesShown)
            return null
        for (let i = 0; i < pairs.length; ++i)
            if (root.roleOf(pairs[i]) !== "take")
                return pairs[i]
        return null
    }
    function rowCautions(row) {
        if (!row || row.solo === true || row.blocked === true)
            return []
        return row.cautions !== undefined && row.cautions !== null ? row.cautions
            : (row.toCheck === true && row.warning ? [String(row.warning)] : [])
    }
    function rowNotes(row) {
        if (!row || row.solo === true || row.blocked === true)
            return []
        if (row.notes !== undefined && row.notes !== null) {
            const out = []
            for (let i = 0; i < row.notes.length; ++i)
                out.push(String(row.notes[i]))
            return out
        }
        return row.toCheck !== true && row.warning ? [String(row.warning)] : []
    }
    // Lignes sous les fichiers : { text, kind: "danger" | "warn" | "note" }.
    function rowLines(row) {
        if (!row || row.solo === true)
            return []
        if (row.blocked === true)
            return row.warning ? [{ text: String(row.warning), kind: "danger" }] : []
        const out = []
        const cautions = root.rowCautions(row), notes = root.rowNotes(row)
        for (let i = 0; i < cautions.length; ++i)
            out.push({ text: cautions[i], kind: "warn" })
        for (let j = 0; j < notes.length; ++j)
            out.push({ text: notes[j], kind: "note" })
        return out
    }
    // Numéro de prise affiché : une paire qui devient la mire n'en prend pas.
    function takeNumber(row) {
        let n = pairs.length > 0 ? Number(pairs[0].position) : Number(row.position)
        for (let i = 0; i < pairs.length; ++i) {
            if (root.rowKey(pairs[i]) === root.rowKey(row))
                return n + 1
            if (root.roleOf(pairs[i]) !== "mire")
                n += 1
        }
        return Number(row.position) + 1
    }
    function rowLabel(row) {
        if (!row || row.solo === true)
            return qsTr("Vidéo seule")
        if (root.mire || (root.rolesShown && root.roleOf(row) === "mire"))
            return qsTr("Mire")
        if (row.blocked === true)
            return qsTr("Non importée")
        return qsTr("Prise %1").arg(root.takeNumber(row))
    }
    readonly property int cautionCount: {
        let n = 0
        for (let i = 0; i < pairs.length; ++i)
            if (root.rowCautions(pairs[i]).length > 0)
                n += 1
        return n
    }

    // Chemins : le dernier dossier en clair, le chemin complet au survol.
    // Dossier d'un fichier (chemin complet, sans le nom du fichier).
    function folderOf(path) {
        const s = String(path || "")
        const cut = Math.max(s.lastIndexOf("/"), s.lastIndexOf("\\"))
        return cut > 0 ? s.substring(0, cut) : ""
    }
    function lastFolder(path) {
        let s = String(path || "")
        while (s.length > 1 && (s.endsWith("/") || s.endsWith("\\")))
            s = s.substring(0, s.length - 1)
        const cut = Math.max(s.lastIndexOf("/"), s.lastIndexOf("\\"))
        return cut >= 0 ? s.substring(cut + 1) : s
    }
    // Ouverte pour remplacer une seule vidéo de la mire (lien de l'accueil).
    property bool replacingMire: false
    // Tuile « Rouvrir une paire existante » : il y a quelque chose à rouvrir.
    readonly property bool openAvailable: calib.hasVideos === true || sessionTakes.length > 0
                                          || otherSessions.length > 0
    // Session vide : seule « Depuis le PC » sert, elle prend la place.
    readonly property bool compactHome: offer.available !== true && !openAvailable

    // ── Mire proposée (session sans mire, 30/11/2026) ──────────────────
    // La paire au format différent des autres est proposée comme mire, et
    // c'est dit ; sinon la fenêtre le demande, sans importer « 2 prises »
    // en silence. Un choix fait à la main n'est jamais repris.
    property bool rolesTouched: false
    property string mireProposalText: ""
    // Ouverte par « Importer la vidéo de la mire » : la mire est attendue.
    property bool preferMire: false
    // D17 : ouverte par « Ajouter une calibration » ; la mire importée ouvre
    // la calibration suivante au lieu de remplacer celle en cours.
    property bool newCalibration: false
    readonly property bool addsCalibration: newCalibration && mireFirst
    // Mode mire (quatrième juge) : ouverte par « Importer la vidéo de la
    // mire », la fenêtre tient la promesse du bouton : titre, « Mire » choisie,
    // « Importer la mire ».
    readonly property bool mireFirst: preferMire && mode === "takes"
    readonly property bool sessionHasMire: calib.hasVideos === true
    readonly property bool mireQuestion: rolesShown && !sessionHasMire
                                         && pairs.length > 0
                                         && mireRoleCount === 0 && mireProposalText.length === 0
    // Session sans mire et aucune paire choisie comme mire : le bouton le dit.
    readonly property string withoutMireSuffix: rolesShown && !sessionHasMire && mireRoleCount === 0
                                                ? qsTr(", sans mire") : ""
    function proposeAsMire(pick, text) {
        const next = {}
        next[root.rowKey(pick)] = "mire"
        root.roles = next
        root.mireProposalText = text
    }
    function autoProposeMire() {
        root.mireProposalText = ""
        if (!root.rolesShown || root.rolesTouched || root.pairs.length === 0)
            return
        // Venue par « Importer la vidéo de la mire » avec une seule paire :
        // c'est la mire.
        if (root.preferMire && !root.sessionHasMire && root.pairs.length === 1) {
            root.proposeAsMire(root.pairs[0], qsTr("Proposée comme mire : %1 · %2. Changez-la dans « Devient » si ce sont des prises.")
                .arg(String(root.pairs[0].leftName || "")).arg(String(root.pairs[0].rightName || "")))
            return
        }
        if (root.sessionHasMire || root.pairs.length < 2)
            return
        // 2. Deux formats, l'un seul de son espèce, l'autre partagé.
        const byFormat = {}
        let formatsKnown = true
        for (let i = 0; i < root.pairs.length; ++i) {
            const key = String(root.pairs[i].formatKey || "")
            if (key.length === 0)
                formatsKnown = false
            byFormat[key] = (byFormat[key] || []).concat([root.pairs[i]])
        }
        const keys = Object.keys(byFormat)
        const single = keys.filter(function(k) { return byFormat[k].length === 1 })
        if (formatsKnown && keys.length === 2 && single.length === 1) {
            const pick = byFormat[single[0]][0]
            root.proposeAsMire(pick, qsTr("Proposée comme mire : %1 · %2, seule paire en %3. Changez-la dans « Devient » si besoin.")
                .arg(String(pick.leftName || "")).arg(String(pick.rightName || "")).arg(String(pick.formatText || "")))
            return
        }
        // 3. Le format ne tranche pas (deux paires, deux formats : chacune
        //    diffère de l'autre) : la paire où la mire se voit sur les deux
        //    caméras, si elle est seule (`board_hint`, lu en tâche de fond).
        if (!api || typeof Sessions.requestBoardHints !== "function")
            return
        const hints = Sessions.boardHints || ({})
        const missing = []
        for (let j = 0; j < root.pairs.length; ++j)
            for (const side of ["left", "right"]) {
                const path = String(root.pairs[j][side] || "")
                if (path.length > 0 && hints[path] === undefined)
                    missing.push(path)
            }
        if (missing.length > 0) {
            Sessions.requestBoardHints(missing)
            return
        }
        const seen = root.pairs.filter(function(p) {
            return Number(hints[String(p.left || "")] || 0) > 0 && Number(hints[String(p.right || "")] || 0) > 0
        })
        if (seen.length === 1)
            root.proposeAsMire(seen[0], qsTr("Proposée comme mire : %1 · %2, la mire se voit sur ses deux caméras. Changez-la dans « Devient » si besoin.")
                .arg(String(seen[0].leftName || "")).arg(String(seen[0].rightName || "")))
    }
    Connections {
        target: root.api ? Sessions : null
        ignoreUnknownSignals: true
        function onBoardHintsChanged() {
            if (root.opened && !root.rolesTouched && root.mireProposalText.length === 0 && root.mireRoleCount === 0)
                root.autoProposeMire()
        }
    }
    // Mesures du tableau, à l'échelle de l'écran (2560 px compris).
    readonly property int headH: Theme.sz(48)
    readonly property int rowH: Theme.sz(64)
    readonly property int lineH: Theme.sz(28)

    // « Mesurer aussi sur ces vidéos » : la mire devient aussi une prise.
    function confirmMireTake() {
        if (root.busy || !api || typeof Sessions.measureMireToo !== "function")
            return
        root.errorText = ""
        root.busy = true
        const submitted = Sessions.measureMireToo()
        if (Number(submitted) <= 0 && root.busy) {
            root.busy = false
            if (root.errorText.length === 0)
                root.errorText = String(Sessions.statusText || qsTr("Aucune prise n'a été ajoutée."))
        }
    }

    // « Une paire déjà dans une session » : on la rouvre, rien n'est recréé.
    function openMirePair() {
        if (!api)
            return
        if (typeof Sessions.activateCalibration === "function" && Sessions.activateCalibration() === false)
            return
        App.currentPage = root.calib.synced === true ? root.calibPage : root.syncPage
        root.close()
    }
    function openSessionTake(take) {
        if (!api || typeof Sessions.openTakeOnPage !== "function")
            return
        Sessions.openTakeOnPage(String(take.pairId), take.synced === true ? root.measurePage : root.syncPage)
        root.close()
    }
    function openOtherSession(row) {
        if (!api || typeof Sessions.openSessionById !== "function")
            return
        if (Sessions.openSessionById(String(row.session_id)) === true)
            root.close()
    }

    function previewOf(path, known) {
        const url = root.previews[String(path || "")]
        return url ? String(url) : String(known || "")
    }

    function showZoom(url, name) {
        if (root.zoomPinned || String(url).length === 0)
            return
        root.zoomUrl = url
        root.zoomName = name
    }

    function hideZoom() {
        if (!root.zoomPinned)
            root.zoomUrl = ""
    }

    // La mire : une seule paire, décrite par le contrôleur.
    function recomputeMire() {
        const left = leftPaths.length > 0 ? String(leftPaths[0]) : ""
        const right = rightPaths.length > 0 ? String(rightPaths[0]) : ""
        if ((left.length === 0 && right.length === 0) || typeof Sessions.proposeMirePair !== "function") {
            root.pairs = []
            root.rows = []
            return
        }
        const row = Sessions.proposeMirePair(left, right)
        if (row.complete === false) {
            root.pairs = []
            root.rows = [root.solo(left.length > 0 ? "left" : "right", left.length > 0 ? left : right,
                                   left.length > 0 ? row.leftPreview : row.rightPreview,
                                   left.length > 0 ? row.leftMeta : row.rightMeta)]
            return
        }
        root.pairs = row.blocked === true ? [] : [row]
        root.rows = [row]
    }

    function fileName(path) {
        const s = String(path)
        const cut = Math.max(s.lastIndexOf("/"), s.lastIndexOf("\\"))
        return cut >= 0 ? s.substring(cut + 1) : s
    }

    // Tri « naturel » : Runcam6_0009 avant Runcam6_0010.
    function naturalKey(path) {
        return fileName(path).toLowerCase().replace(/\d+/g, function(digits) {
            let padded = digits
            while (padded.length < 12)
                padded = "0" + padded
            return padded
        })
    }

    function toLocalPaths(urls) {
        const out = []
        for (let i = 0; i < urls.length; ++i) {
            let s = String(urls[i])
            if (s.indexOf("file:///") === 0) {
                s = s.substring(7)
                if (/^\/[A-Za-z]:/.test(s))
                    s = s.substring(1)
            } else if (s.indexOf("file://") === 0) {
                s = "//" + s.substring(7)
            }
            out.push(decodeURIComponent(s))
        }
        out.sort(function(a, b) {
            const ka = root.naturalKey(a), kb = root.naturalKey(b)
            return ka < kb ? -1 : (ka > kb ? 1 : 0)
        })
        return out
    }

    function solo(side, path, preview, meta) {
        return { solo: true, side: side, path: path, name: root.fileName(path),
                 preview: preview || "", meta: meta || "" }
    }

    // Comment les paires ont été formées (heure de début ou ordre des noms) :
    // dit par le contrôleur, affiché sous le tableau.
    readonly property string pairingNote: pairs.length > 0 && pairs[0].pairingNote
                                          ? String(pairs[0].pairingNote) : ""
    // « format », « time » ou « rank » ; un décalage à la main suit l'ordre des noms.
    readonly property string pairingMethod: shift !== 0 ? "rank"
        : (pairs.length > 0 && pairs[0].pairing ? String(pairs[0].pairing) : "rank")

    // Sans décalage manuel, le contrôleur reçoit toutes les vidéos et forme
    // les paires lui-même (heure de début quand elle est lisible) : il rend
    // aussi les vidéos sans partenaire, à leur place dans la série.
    function recomputeProposed() {
        const proposed = Sessions.proposeTakePairs(leftPaths, rightPaths) || []
        const complete = []
        const out = []
        const seen = {}
        for (let i = 0; i < proposed.length; ++i) {
            const p = proposed[i]
            const l = String(p.left || p.leftPath || ""), r = String(p.right || p.rightPath || "")
            if (l.length > 0)
                seen[l] = true
            if (r.length > 0)
                seen[r] = true
            if (p.complete !== false) {
                // Une ligne illisible est montrée, jamais ajoutée.
                if (p.blocked !== true)
                    complete.push(p)
                out.push(p)
            } else if (l.length > 0 || r.length > 0) {
                out.push(l.length > 0 ? root.solo("left", l, p.leftPreview, p.leftMeta)
                                      : root.solo("right", r, p.rightPreview, p.rightMeta))
            }
        }
        // Vidéos que la proposition ne cite pas : montrées seules, en fin.
        for (let a = 0; a < leftPaths.length; ++a)
            if (!seen[String(leftPaths[a])])
                out.push(root.solo("left", leftPaths[a]))
        for (let b = 0; b < rightPaths.length; ++b)
            if (!seen[String(rightPaths[b])])
                out.push(root.solo("right", rightPaths[b]))
        root.pairs = complete
        root.rows = out
        root.autoProposeMire()
    }

    // Les paires complètes viennent du contrôleur ; les vidéos qui n'ont pas
    // de partenaire (décalage en tête, caméra plus courte en fin) sont
    // ajoutées ici pour être vues avant de valider.
    function recompute() {
        root.errorText = ""
        if (!root.tableMode) {
            root.pairs = []
            root.rows = []
            return
        }
        if (api && root.mire) {
            root.recomputeMire()
            return
        }
        if (!api || typeof Sessions.proposeTakePairs !== "function"
                || leftPaths.length === 0 || rightPaths.length === 0) {
            root.pairs = []
            root.rows = []
            return
        }
        if (shift === 0) {
            root.recomputeProposed()
            return
        }
        // Décalage choisi à la main : l'ordre des noms, décalé d'autant.
        const left = shift < 0 ? leftPaths.slice(-shift) : leftPaths
        const right = shift > 0 ? rightPaths.slice(shift) : rightPaths
        const n = Math.min(left.length, right.length)
        const byRank = typeof Sessions.proposeTakePairsByRank === "function"
        const proposed = (byRank ? Sessions.proposeTakePairsByRank(left.slice(0, n), right.slice(0, n))
                                 : Sessions.proposeTakePairs(left.slice(0, n), right.slice(0, n))) || []
        const complete = []
        for (let i = 0; i < proposed.length; ++i)
            if (proposed[i].complete !== false && proposed[i].blocked !== true)
                complete.push(proposed[i])
        const out = []
        for (let a = 0; a < -shift && a < leftPaths.length; ++a)
            out.push(root.solo("left", leftPaths[a]))
        for (let b = 0; b < shift && b < rightPaths.length; ++b)
            out.push(root.solo("right", rightPaths[b]))
        for (let c = 0; c < proposed.length; ++c)
            if (proposed[c].complete !== false)
                out.push(proposed[c])
        for (let d = n; d < left.length; ++d)
            out.push(root.solo("left", left[d]))
        for (let e = n; e < right.length; ++e)
            out.push(root.solo("right", right[e]))
        root.pairs = complete
        root.rows = out
        root.autoProposeMire()
    }

    // Décale une caméra d'un cran, sans jamais vider une colonne.
    function nudge(delta) {
        if (root.busy)
            return
        const next = shift + delta
        if (next > 0 && next >= rightPaths.length)
            return
        if (next < 0 && -next >= leftPaths.length)
            return
        root.shift = next
        recompute()
    }

    // « Décaler la colonne droite » descend la caméra la plus courte d'un
    // cran : la vidéo seule passe en tête au lieu de rester en fin.
    readonly property string shortSide: aloneLeft > 0 && aloneRight === 0 ? "right"
                                       : (aloneRight > 0 && aloneLeft === 0 ? "left" : "")
    function shiftShortColumn() {
        if (root.shortSide === "right")
            root.nudge(-1)
        else if (root.shortSide === "left")
            root.nudge(1)
    }

    function addAll() {
        if (root.busy || !api || pairs.length === 0)
            return
        // D17 : la mire de cet import ouvre la calibration suivante.
        if (root.addsCalibration && typeof Sessions.prepareNewCalibration === "function")
            Sessions.prepareNewCalibration()
        if (root.mire) {
            // La mire : chargée tout de suite, la fenêtre se ferme au succès.
            root.errorText = ""
            if (Sessions.setMireVideos(String(pairs[0].left), String(pairs[0].right)) === true)
                root.close()
            else
                root.errorText = String(Sessions.statusText || qsTr("Les vidéos de la mire n'ont pas été chargées."))
            return
        }
        // Une paire choisie comme mire (seule, ou mire et prise) : la mire est
        // posée tout de suite, les prises suivent en tâche de fond.
        if (root.rolesShown && root.mireRoleCount > 0) {
            const rolesOut = []
            for (let i = 0; i < pairs.length; ++i)
                rolesOut.push({ left: String(pairs[i].left), right: String(pairs[i].right),
                                role: root.roleOf(pairs[i]) })
            root.errorText = ""
            if (root.takeRoleCount === 0) {
                if (Number(Sessions.importPairs(rolesOut)) > 0)
                    root.close()
                else
                    root.errorText = String(Sessions.statusText || qsTr("Les vidéos de la mire n'ont pas été chargées."))
                return
            }
            root.busy = true
            const done = Sessions.importPairs(rolesOut)
            if (Number(done) <= 0 && root.busy) {
                root.busy = false
                if (root.errorText.length === 0)
                    root.errorText = String(Sessions.statusText || qsTr("Aucune prise n'a été ajoutée."))
            }
            return
        }
        if (typeof Sessions.addTakes !== "function")
            return
        root.errorText = ""
        // Avant l'appel : un refus immédiat arrive par `takesAdded` pendant
        // l'appel lui-même.
        root.busy = true
        const submitted = Sessions.addTakes(pairs)
        if (Number(submitted) <= 0 && root.busy) {
            root.busy = false
            if (root.errorText.length === 0)
                root.errorText = qsTr("Aucune prise n'a été ajoutée.")
        }
    }

    Connections {
        target: root.api ? Sessions : null
        ignoreUnknownSignals: true
        function onTakesAdded(count, message) {
            if (!root.busy)
                return
            root.busy = false
            if (Number(count) > 0) {
                root.close()
            } else {
                root.errorText = String(message || qsTr("Aucune prise n'a été ajoutée."))
            }
        }
        // Les vidéos ont été lues hors du fil de l'interface (durée, heure
        // de début) : la proposition est refaite avec ces valeurs.
        function onProbesReady() {
            if (root.visible && !root.busy)
                root.recompute()
        }
        // Un aperçu vient d'être décodé (ou la vidéo s'est révélée illisible).
        function onPreviewReady(path, url, ok) {
            // `visible`, pas `opened` : une image peut arriver pendant
            // l'ouverture de la fenêtre, elle ne doit pas être perdue.
            if (!root.visible)
                return
            if (ok) {
                const next = Object.assign({}, root.previews)
                next[String(path)] = String(url)
                root.previews = next
            } else {
                // La ligne passe à « Vidéo illisible » : le contrôleur le sait.
                root.recompute()
            }
        }
    }
    onClosed: {
        root.zoomUrl = ""
        root.zoomPinned = false
        // Fenêtre fermée sans mire importée : aucune calibration n'est créée.
        if (api && typeof Sessions.cancelNewCalibration === "function")
            Sessions.cancelNewCalibration()
    }

    // Aperçu agrandi d'une vidéo, posé en haut de la fenêtre : il ne couvre
    // pas les lignes, la souris reste sur la vignette survolée.
    Popup {
        id: zoomPop
        objectName: "addTakesZoom"
        parent: Overlay.overlay
        modal: false
        focus: false
        closePolicy: Popup.NoAutoClose
        padding: Theme.s2
        visible: root.opened && root.zoomUrl.length > 0
        // En proportion de la fenêtre d'import, jamais plus large qu'elle.
        readonly property int imageWidth: Math.max(Theme.sz(240), Math.min(Theme.sz(480), root.width - Theme.s6 * 2))
        width: imageWidth + Theme.s2 * 2
        x: Math.round(root.x + (root.width - width) / 2)
        y: Math.round(root.y + Theme.s4)
        enter: Transition {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 140; easing.type: Easing.OutCubic }
        }
        background: Rectangle {
            color: Theme.elevated
            radius: Theme.radius
            border.color: root.zoomPinned ? Theme.accent : Theme.border2
            border.width: 1
        }
        contentItem: Column {
            spacing: Theme.s2
            Image {
                objectName: "addTakesZoomImage"
                width: zoomPop.imageWidth
                height: Math.round(zoomPop.imageWidth * 9 / 16)
                source: root.zoomUrl
                fillMode: Image.PreserveAspectFit
                asynchronous: true
            }
            Text {
                width: zoomPop.imageWidth
                text: root.zoomName
                elide: Text.ElideMiddle
                horizontalAlignment: Text.AlignHCenter
                font.family: Theme.fontFamily
                font.pixelSize: Theme.sz(14)
                color: Theme.textMuted
            }
        }
    }

    FileDialog {
        id: leftPicker
        title: root.mire ? qsTr("Vidéo gauche de la mire") : qsTr("Vidéos de la caméra gauche")
        fileMode: root.mire ? FileDialog.OpenFile : FileDialog.OpenFiles
        nameFilters: [qsTr("Vidéos (*.mp4 *.MP4 *.mov *.MOV *.avi *.AVI)"), qsTr("Tous les fichiers (*)")]
        onAccepted: {
            root.rememberFolder(selectedFiles)
            root.leftPaths = root.toLocalPaths(selectedFiles)
            root.shift = 0
            root.recompute()
        }
    }

    FileDialog {
        id: rightPicker
        title: root.mire ? qsTr("Vidéo droite de la mire") : qsTr("Vidéos de la caméra droite")
        fileMode: root.mire ? FileDialog.OpenFile : FileDialog.OpenFiles
        nameFilters: [qsTr("Vidéos (*.mp4 *.MP4 *.mov *.MOV *.avi *.AVI)"), qsTr("Tous les fichiers (*)")]
        onAccepted: {
            root.rememberFolder(selectedFiles)
            root.rightPaths = root.toLocalPaths(selectedFiles)
            root.shift = 0
            root.recompute()
        }
    }

    // Tout choix de vidéos s'ouvre sur le dossier des vidéos de la session,
    // sinon le dernier dossier choisi, relu à chaque ouverture (E1).
    function pickVideos(picker) {
        const start = root.api && typeof Sessions.videoStartFolder === "function"
            ? String(Sessions.videoStartFolder()) : ""
        if (start.length > 0)
            picker.currentFolder = "file:///" + encodeURI(start.replace(/\\/g, "/"))
        picker.open()
    }
    function rememberFolder(files) {
        if (files.length > 0 && root.api && typeof Sessions.rememberVideoFolder === "function")
            Sessions.rememberVideoFolder(String(files[0]))
    }

    function plural(n, one, many) {
        return qsTr("%1 %2").arg(n).arg(n > 1 ? many : one)
    }

    // Texte de l'encart ambre : quelle caméra a des fichiers de moins, ce qui
    // sera ajouté, ce qui restera de côté.
    readonly property string unpairedText: {
        const added = root.plural(root.pairs.length, qsTr("prise complète sera ajoutée"),
                                  qsTr("prises complètes seront ajoutées"))
        if (root.aloneLeft > 0 && root.aloneRight === 0)
            return qsTr("La caméra droite a %1 : %2, %3.")
                .arg(root.aloneLeft > 1 ? qsTr("%1 fichiers de moins").arg(root.aloneLeft) : qsTr("un fichier de moins"))
                .arg(added)
                .arg(root.plural(root.aloneLeft, qsTr("vidéo gauche restera de côté"), qsTr("vidéos gauches resteront de côté")))
        if (root.aloneRight > 0 && root.aloneLeft === 0)
            return qsTr("La caméra gauche a %1 : %2, %3.")
                .arg(root.aloneRight > 1 ? qsTr("%1 fichiers de moins").arg(root.aloneRight) : qsTr("un fichier de moins"))
                .arg(added)
                .arg(root.plural(root.aloneRight, qsTr("vidéo droite restera de côté"), qsTr("vidéos droites resteront de côté")))
        return qsTr("%1 ; %2.").arg(added.charAt(0).toUpperCase() + added.slice(1))
            .arg(root.plural(root.aloneLeft + root.aloneRight, qsTr("vidéo sans partenaire restera de côté"),
                             qsTr("vidéos sans partenaire resteront de côté")))
    }

    // « Décaler » : ce n'est pas un tri. Les flèches décalent toute une
    // caméra d'un cran, quand une paire a été mal formée.
    component ShiftArrows: Row {
        id: arrows
        property int upDelta: -1
        spacing: 0
        signal nudged(int delta)
        Text {
            objectName: "addTakesShiftLabel"
            anchors.verticalCenter: parent.verticalCenter
            rightPadding: Theme.s1
            text: qsTr("Décaler")
            font.family: Theme.fontFamily; font.pixelSize: Theme.sz(13)
            color: Theme.textMuted
        }
        Repeater {
            model: [{ icon: "arrowUp", delta: arrows.upDelta, tip: qsTr("Décaler : monter toute cette caméra d'un cran, si une paire est fausse") },
                    { icon: "arrowDown", delta: -arrows.upDelta, tip: qsTr("Décaler : descendre toute cette caméra d'un cran, si une paire est fausse") }]
            delegate: Rectangle {
                required property var modelData
                width: Theme.sz(32)
                height: Theme.sz(32)
                radius: Theme.radiusSm
                color: arMa.containsMouse ? Theme.surfaceHover : "transparent"
                scale: arMa.pressed ? 0.97 : 1
                Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                SessionBar.Glyph {
                    anchors.centerIn: parent
                    width: 18
                    height: 18
                    name: modelData.icon
                    tint: Theme.text
                }
                MouseArea {
                    id: arMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: arrows.nudged(modelData.delta)
                }
                ToolTip.visible: arMa.containsMouse
                ToolTip.delay: 400
                ToolTip.text: modelData.tip
            }
        }
    }

    // Cellule « fichier » : une image de la vidéo, son nom, puis sa durée, sa
    // résolution et sa fréquence d'images. Survol de l'image : aperçu agrandi ;
    // clic : il reste affiché.
    component FileCell: Row {
        id: cell
        property string name: ""
        property string duration: ""
        property string preview: ""
        property bool unreadable: false
        // Dossier de la vidéo (cinquième juge) : son nom, le chemin au survol.
        property string path: ""
        spacing: Theme.s2
        Rectangle {
            id: cellThumb
            objectName: "addTakesThumb"
            readonly property string url: cell.preview
            width: Theme.sz(64)
            height: Theme.sz(36)
            anchors.verticalCenter: parent.verticalCenter
            radius: Theme.radiusSm
            color: Theme.video
            border.width: 1
            border.color: cell.unreadable ? Theme.danger : (thumbMa.containsMouse ? Theme.accent : Theme.border2)
            clip: true
            SessionBar.Glyph {
                anchors.centerIn: parent
                width: 18
                height: 18
                visible: cellImage.status !== Image.Ready
                name: cell.unreadable ? "warning" : "video"
                tint: cell.unreadable ? Theme.danger : Theme.textDim
            }
            Image {
                id: cellImage
                objectName: "addTakesThumbImage"
                anchors.fill: parent
                anchors.margins: 1
                visible: status === Image.Ready
                source: cell.preview
                sourceSize.width: 128
                sourceSize.height: 72
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                opacity: status === Image.Ready ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
            }
            MouseArea {
                id: thumbMa
                anchors.fill: parent
                hoverEnabled: true
                enabled: cell.preview.length > 0
                cursorShape: Qt.PointingHandCursor
                onEntered: root.showZoom(cell.preview, cell.name)
                onExited: root.hideZoom()
                onClicked: {
                    if (root.zoomPinned && root.zoomUrl === cell.preview) {
                        root.zoomPinned = false
                        root.zoomUrl = ""
                    } else {
                        root.zoomPinned = false
                        root.showZoom(cell.preview, cell.name)
                        root.zoomPinned = true
                    }
                }
            }
        }
        Column {
            width: cell.width - cellThumb.width - cell.spacing
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Text {
                width: parent.width
                text: cell.name
                elide: Text.ElideMiddle
                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15)
                color: Theme.text
            }
            Text {
                objectName: "addTakesMeta"
                visible: cell.duration.length > 0
                width: parent.width
                text: cell.duration
                elide: Text.ElideRight
                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(13)
                font.features: { "tnum": 1 }
                color: Theme.textMuted
            }
            FolderLabel {
                objectName: "addTakesFolder"
                visible: cell.path.length > 0
                width: parent.width
                path: root.folderOf(cell.path)
            }
        }
    }

    // Tuile de l'accueil : une façon d'importer, dite par son titre et son
    // action. Indisponible, elle dit pourquoi à la place de son action.
    component ImportTile: Rectangle {
        id: tile
        property string icon: "folder"
        property string title: ""
        property string detail: ""
        property bool available: true
        property string reason: ""
        property string actionText: ""
        signal chosen()
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.fillHeight: true
        implicitHeight: tileCol.implicitHeight + Theme.s5 * 2
        radius: Theme.radius
        color: !tile.available ? Theme.panel
             : (tileMa.pressed ? Theme.surfaceActive : (tileMa.containsMouse ? Theme.surfaceHover : Theme.panel2))
        border.width: 1
        border.color: tile.available && tileMa.containsMouse ? Theme.accent : Theme.border2
        // Indisponible : visiblement en retrait, sa raison reste lisible.
        opacity: tile.available ? 1 : 0.55
        scale: tileMa.pressed && tile.available ? 0.98 : 1
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on border.color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        ColumnLayout {
            id: tileCol
            x: Theme.s5
            y: Theme.s5
            width: tile.width - Theme.s5 * 2
            height: tile.height - Theme.s5 * 2
            spacing: Theme.s3
            Rectangle {
                Layout.preferredWidth: 44
                Layout.preferredHeight: 44
                radius: 22
                color: tile.available ? Theme.accentSoft : Theme.surfaceDisabled
                SessionBar.Glyph {
                    anchors.centerIn: parent
                    width: 24
                    height: 24
                    weight: 2
                    name: tile.icon
                    tint: tile.available ? Theme.accentText : Theme.textDisabled
                }
            }
            Text {
                objectName: "importTileTitle"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: tile.title
                font.family: Theme.fontFamily
                font.pixelSize: Theme.sz(19)
                font.weight: Font.DemiBold
                color: tile.available ? Theme.text : Theme.textMuted
            }
            Text {
                visible: tile.detail.length > 0
                Layout.fillWidth: true
                // Coupé entre les deux noms, jamais au milieu d'un nom.
                wrapMode: Text.Wrap
                text: tile.detail
                font.family: Theme.fontFamily
                font.pixelSize: Theme.sz(14)
                color: Theme.textMuted
            }
            Item { Layout.fillHeight: true; Layout.minimumHeight: 0 }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.s2
                SessionBar.Glyph {
                    visible: !tile.available
                    Layout.preferredWidth: 18
                    Layout.preferredHeight: 18
                    Layout.alignment: Qt.AlignTop
                    name: "info"
                    tint: Theme.textMuted
                }
                Text {
                    objectName: "importTileAction"
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: tile.available ? tile.actionText : tile.reason
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.sz(15)
                    font.weight: tile.available ? Font.DemiBold : Font.Normal
                    color: tile.available ? Theme.accentText : Theme.textMuted
                }
                SessionBar.Glyph {
                    visible: tile.available
                    Layout.preferredWidth: 18
                    Layout.preferredHeight: 18
                    name: "chevronRight"
                    weight: 2.2
                    tint: Theme.accentText
                }
            }
        }
        MouseArea {
            id: tileMa
            anchors.fill: parent
            hoverEnabled: true
            enabled: tile.available
            cursorShape: Qt.PointingHandCursor
            onClicked: tile.chosen()
        }
    }

    // Dossier d'une paire : son dernier dossier en clair, le chemin complet
    // au survol ; jamais coupé par la gauche, jamais le chemin entier.
    component FolderLabel: RowLayout {
        id: fl
        property string path: ""
        objectName: "importFolderLabel"
        spacing: Theme.s1
        SessionBar.Glyph {
            Layout.preferredWidth: Theme.sz(14)
            Layout.preferredHeight: Theme.sz(14)
            name: "folder"
            tint: Theme.textDim
        }
        Text {
            objectName: "importFolderName"
            Layout.fillWidth: true
            elide: Text.ElideRight
            text: root.lastFolder(fl.path)
            font.family: Theme.fontFamily; font.pixelSize: Theme.sz(13)
            color: Theme.textMuted
            ToolTip.visible: flHover.hovered
            ToolTip.delay: 300
            ToolTip.text: fl.path
            HoverHandler { id: flHover }
        }
    }

    // Ligne « paire déjà dans une session » : quoi, ses fichiers, son état,
    // et le bouton qui la rouvre.
    component PairLine: Rectangle {
        id: pl
        property string icon: "video"
        property string title: ""
        property string files: ""
        property string folder: ""
        property string rightFolder: ""
        property string stateText: ""
        property bool good: false
        // Prête à mesurer : bleu et ▶, comme la pastille et la page Sessions.
        property bool ready: false
        // Noms gauche et droite : chacun au-dessus de son dossier (alignés).
        property string leftName: ""
        property string rightName: ""
        property string actionText: ""
        signal opened()
        Layout.fillWidth: true
        implicitHeight: Math.max(64, plRow.implicitHeight + Theme.s3 * 2)
        radius: Theme.radiusSm
        color: plMa.containsMouse ? Theme.surfaceHover : "transparent"
        border.width: 1
        border.color: Theme.border
        MouseArea { id: plMa; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
        RowLayout {
            id: plRow
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: Theme.s4
            anchors.rightMargin: Theme.s3
            spacing: Theme.s3
            SessionBar.Glyph {
                Layout.preferredWidth: 22
                Layout.preferredHeight: 22
                name: pl.icon
                tint: Theme.textMuted
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                    text: pl.title
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fzLg; font.weight: Font.DemiBold
                    color: Theme.text
                }
                readonly property bool twoColumns: pl.leftName.length > 0 && pl.rightName.length > 0
                Text {
                    visible: pl.files.length > 0 && !parent.twoColumns
                    Layout.fillWidth: true
                    elide: Text.ElideMiddle
                    text: pl.files
                    font.family: Theme.fontFamily; font.pixelSize: Theme.sz(14)
                    color: Theme.textMuted
                }
                FolderLabel {
                    visible: pl.folder.length > 0 && !parent.twoColumns
                    Layout.fillWidth: true
                    path: pl.folder
                }
                // Gauche puis droite : chaque nom au-dessus de son dossier,
                // le chemin complet au survol (sixième juge).
                GridLayout {
                    objectName: "importOpenFilesGrid"
                    visible: parent.twoColumns
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: Theme.s4
                    rowSpacing: 0
                    Text {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        elide: Text.ElideMiddle
                        text: pl.leftName
                        font.family: Theme.fontFamily; font.pixelSize: Theme.sz(14)
                        color: Theme.textMuted
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        elide: Text.ElideMiddle
                        text: pl.rightName
                        font.family: Theme.fontFamily; font.pixelSize: Theme.sz(14)
                        color: Theme.textMuted
                    }
                    FolderLabel {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        path: pl.folder
                    }
                    FolderLabel {
                        objectName: "importOpenRightFolder"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        path: pl.rightFolder.length > 0 ? pl.rightFolder : pl.folder
                    }
                }
            }
            SessionBar.Glyph {
                visible: pl.ready && pl.stateText.length > 0
                Layout.preferredWidth: 16
                Layout.preferredHeight: 16
                name: "play"
                weight: 2
                tint: Theme.accentText
            }
            Text {
                visible: pl.stateText.length > 0
                text: pl.stateText
                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.Medium
                color: pl.ready ? Theme.accentText : (pl.good ? Theme.ok : Theme.warn)
            }
            SessionBar.OutlineButton {
                objectName: "importOpenPairButton"
                text: pl.actionText
                onClicked: pl.opened()
            }
        }
    }

    contentItem: ColumnLayout {
        spacing: 0

        // ── En-tête ──────────────────────────────────────────────────────
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.s4
            Layout.topMargin: Theme.s6
            spacing: Theme.s3

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.s1
                // Retour à l'accueil : les autres façons d'importer restent à
                // un clic, quelle que soit la porte par laquelle on est entré.
                SessionBar.LinkButton {
                    objectName: "importBackLink"
                    // Seulement s'il y a d'autres façons d'importer.
                    visible: root.mode !== "home" && !root.busy && !root.compactHome
                    Layout.leftMargin: -Theme.s2
                    icon: "chevronLeft"
                    textSize: Theme.sz(15)
                    text: qsTr("Toutes les façons d'importer")
                    onClicked: root.go("home")
                }
                Text {
                    Layout.fillWidth: true
                    objectName: "addTakesTitle"
                    // Le titre de chaque étape reprend celui de sa tuile.
                    text: root.addsCalibration ? qsTr("Ajouter une calibration")
                        : root.mireFirst ? qsTr("Importer la vidéo de la mire")
                        : root.mode === "home" ? qsTr("Importer des vidéos")
                        : (root.mode === "mireTake" ? qsTr("Réutiliser la vidéo de la mire comme prise")
                           : (root.mode === "open" ? qsTr("Rouvrir une paire existante")
                              : (root.replacingMire ? qsTr("Remplacer une vidéo de la mire")
                                                    : qsTr("Importer depuis le PC"))))
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.sz(28)
                    font.weight: Font.DemiBold
                    color: Theme.text
                }
                Text {
                    objectName: "importSubtitle"
                    Layout.fillWidth: true
                    visible: root.sessionName.length > 0
                    wrapMode: Text.WordWrap
                    text: root.addsCalibration
                        ? qsTr("La paire choisie devient la mire d'une calibration de plus de « %1 ».").arg(root.sessionName)
                        : root.mireFirst
                        ? qsTr("La paire choisie devient la mire de la session « %1 ».").arg(root.sessionName)
                        : root.mode === "home"
                        ? qsTr("Session « %1 »").arg(root.sessionName)
                        : (root.mode === "takes"
                           ? qsTr("Session « %1 » · depuis ce PC ou un disque, vers des prises (ou la mire).").arg(root.sessionName)
                           : (root.mire
                              ? (root.replacingMire
                                 ? qsTr("Session « %1 » · choisissez la nouvelle vidéo gauche ou droite, l'autre caméra est gardée ; la mire sera à resynchroniser.").arg(root.sessionName)
                                 : qsTr("Session « %1 » · rôle : mire. La paire choisie devient la mire de la session.").arg(root.sessionName))
                              : root.sessionName))
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzLg
                    color: Theme.textMuted
                }
            }
            Rectangle {
                Layout.alignment: Qt.AlignTop
                Layout.preferredWidth: 40
                Layout.preferredHeight: 40
                radius: Theme.radiusSm
                opacity: root.busy ? 0.4 : 1
                color: closeMa.containsMouse && !root.busy ? Theme.surfaceHover : "transparent"
                Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                SessionBar.Glyph { anchors.centerIn: parent; name: "close"; width: 20; height: 20; tint: Theme.textMuted }
                MouseArea {
                    id: closeMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: root.busy ? Qt.ArrowCursor : Qt.PointingHandCursor
                    onClicked: if (!root.busy) root.close()
                }
            }
        }

        // Milieu de la fenêtre : il défile sur un écran bas (portable de
        // terrain, 690 px utiles) ; l'en-tête et le pied restent visibles.
        Flickable {
            id: middle
            objectName: "addTakesBody"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredHeight: middleCol.implicitHeight
            Layout.minimumHeight: 160
            contentWidth: width
            contentHeight: middleCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            ColumnLayout {
                id: middleCol
                width: middle.width
                spacing: 0

                // ── Accueil : trois façons d'importer ────────────────────────────
                GridLayout {
                    objectName: "importHome"
                    visible: root.mode === "home"
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s6
                    // Trois colonnes ; une seule sous 760 px de fenêtre, ou
                    // quand seule « Depuis le PC » sert (session vide).
                    columns: root.compactHome ? 1 : (middle.width >= 760 ? 3 : 1)
                    columnSpacing: Theme.s4
                    rowSpacing: Theme.s4

                    ImportTile {
                        objectName: "importTilePc"
                        icon: "folder"
                        title: qsTr("Depuis le PC")
                        actionText: qsTr("Choisir les vidéos")
                        onChosen: root.go("takes")
                    }
                    ImportTile {
                        objectName: "importTileMireTake"
                        icon: "target"
                        title: qsTr("Réutiliser la vidéo de la mire comme prise")
                        detail: String(root.offer.leftName || "").length > 0
                            ? qsTr("%1 · %2").arg(String(root.offer.leftName)).arg(String(root.offer.rightName || "")) : ""
                        available: root.offer.available === true
                        reason: String(root.offer.reason || qsTr("Indisponible pour cette session."))
                        actionText: qsTr("Voir et confirmer")
                        visible: !root.compactHome
                        onChosen: root.go("mireTake")
                    }
                    ImportTile {
                        objectName: "importTileOpen"
                        icon: "video"
                        title: qsTr("Rouvrir une paire existante")
                        available: root.openAvailable
                        reason: qsTr("Aucune paire importée pour l'instant.")
                        actionText: qsTr("Voir les paires")
                        visible: !root.compactHome
                        onChosen: root.go("open")
                    }
                }

                // Session vide : les deux autres façons tiennent en une ligne.
                Text {
                    objectName: "importLaterLine"
                    // Une seule façon d'importer : la fenêtre s'ouvre sur le
                    // tableau « Depuis le PC », les autres façons dites ici.
                    visible: root.compactHome && (root.mode === "home" || (root.tableMode && !root.busy))
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s3
                    wrapMode: Text.WordWrap
                    text: qsTr("Plus tard, une fois des vidéos importées : réutiliser la vidéo de la mire comme prise, rouvrir une paire existante.")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.sz(14)
                    color: Theme.textMuted
                }

                // Options avancées : remplacer une seule vidéo de la mire.
                ColumnLayout {
                    objectName: "importAdvanced"
                    visible: root.mode === "home" && root.calib.hasVideos === true
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s4
                    spacing: Theme.s2
                    // Un lien discret (fil de fer A) : l'option existe, sans
                    // passer avant les trois façons d'importer.
                    SessionBar.LinkButton {
                        objectName: "importReplaceMireButton"
                        Layout.leftMargin: -Theme.s2
                        icon: "refresh"
                        textSize: Theme.sz(15)
                        text: qsTr("Remplacer une vidéo de la mire")
                        ToolTip.visible: replaceHover.hovered
                        ToolTip.delay: 400
                        ToolTip.text: qsTr("Une seule caméra : choisissez la nouvelle vidéo gauche ou droite, l'autre est gardée. La mire sera à resynchroniser.")
                        HoverHandler { id: replaceHover }
                        onClicked: {
                            root.go("mire", String(root.offer.leftPath || ""), String(root.offer.rightPath || ""))
                            root.replacingMire = true
                        }
                    }
                }

                // ── La mire réutilisée comme prise ───────────────────────────────
                Rectangle {
                    objectName: "importMireTake"
                    visible: root.mode === "mireTake"
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s6
                    implicitHeight: mtCol.implicitHeight + Theme.s5 * 2
                    radius: Theme.radius
                    color: Theme.panel2
                    border.color: Theme.border2
                    border.width: 1
                    ColumnLayout {
                        id: mtCol
                        x: Theme.s5
                        y: Theme.s5
                        width: parent.width - Theme.s5 * 2
                        spacing: Theme.s3
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s3
                            SessionBar.Glyph {
                                Layout.preferredWidth: 24
                                Layout.preferredHeight: 24
                                name: "target"
                                weight: 2
                                tint: Theme.accentText
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTr("Mire de la session")
                                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(19); font.weight: Font.DemiBold
                                color: Theme.text
                            }
                            Text {
                                objectName: "importMireTakeSync"
                                text: root.offer.synced === true
                                    ? qsTr("Décalage : %1").arg(String(root.offer.offsetText || ""))
                                    : qsTr("Pas encore synchronisée")
                                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.Medium
                                color: root.offer.synced === true ? Theme.ok : Theme.warn
                            }
                        }
                        Text {
                            objectName: "importMireTakeFiles"
                            Layout.fillWidth: true
                            elide: Text.ElideMiddle
                            text: qsTr("%1 · %2").arg(String(root.offer.leftName || "")).arg(String(root.offer.rightName || ""))
                            font.family: Theme.fontFamily; font.pixelSize: Theme.fzLg
                            color: Theme.text
                        }
                        FolderLabel {
                            Layout.fillWidth: true
                            path: String(root.offer.folder || "")
                        }
                        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.border2 }
                        Repeater {
                            model: [
                                qsTr("Même fichier : rien n'est copié ni déplacé."),
                                root.offer.synced === true
                                    ? qsTr("Même synchro : la prise reprend le décalage de la mire, pas de seconde synchronisation.")
                                    : qsTr("Même synchro : la prise reprendra le décalage de la mire dès qu'elle sera synchronisée."),
                                qsTr("La calibration garde sa fenêtre (les poignées de la synchro) ; la prise se mesure sur toute la vidéo.")
                            ]
                            delegate: RowLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: Theme.s3
                                SessionBar.Glyph {
                                    Layout.preferredWidth: 18
                                    Layout.preferredHeight: 18
                                    Layout.alignment: Qt.AlignTop
                                    name: "check"
                                    weight: 2.2
                                    tint: Theme.ok
                                }
                                Text {
                                    objectName: "importMireTakeFact"
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                    text: modelData
                                    font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15)
                                    lineHeight: 1.3
                                    color: Theme.text
                                }
                            }
                        }
                        Text {
                            objectName: "importMireTakeReason"
                            visible: root.offer.available !== true
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: String(root.offer.reason || "")
                            font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.Medium
                            color: Theme.warn
                        }
                    }
                }

                // ── Une paire déjà dans une session ──────────────────────────────
                ColumnLayout {
                    objectName: "importOpen"
                    visible: root.mode === "open"
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s6
                    spacing: Theme.s2
                    Text {
                        text: qsTr("Cette session")
                        font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.DemiBold
                        color: Theme.textMuted
                    }
                    PairLine {
                        objectName: "importOpenMire"
                        visible: root.calib.hasVideos === true
                        icon: "target"
                        title: String(root.calib.alsoTake || "").length > 0
                            ? qsTr("Mire (aussi %1)").arg(String(root.calib.alsoTake).toLowerCase()) : qsTr("Mire")
                        files: qsTr("%1 · %2").arg(String(root.calib.leftName || "")).arg(String(root.calib.rightName || ""))
                        folder: String(root.calib.folder || "")
                        stateText: String(root.calib.statusLabel || "")
                        good: root.calib.synced === true
                        actionText: root.calib.synced === true ? qsTr("Ouvrir dans Calibration") : qsTr("Ouvrir dans Synchro")
                        onOpened: root.openMirePair()
                    }
                    Repeater {
                        model: root.sessionTakes
                        delegate: PairLine {
                            required property var modelData
                            objectName: "importOpenTake"
                            icon: modelData.fromMire === true ? "target" : "video"
                            title: modelData.fromMire === true
                                ? qsTr("%1 · vidéos de la mire").arg(String(modelData.label || "")) : String(modelData.label || "")
                            files: qsTr("%1 · %2").arg(String(modelData.leftName || "")).arg(String(modelData.rightName || ""))
                            folder: String(modelData.leftFolder || modelData.folder || "")
                            rightFolder: String(modelData.rightFolder || "")
                            leftName: String(modelData.leftName || "")
                            rightName: String(modelData.rightName || "")
                            // L'état et le mot de la règle R3 (session_rules).
                            ready: modelData.state === "ready"
                            stateText: String(modelData.statusLabel || "")
                            good: modelData.synced === true
                            actionText: modelData.synced === true ? qsTr("Ouvrir dans Mesure") : qsTr("Ouvrir dans Synchro")
                            onOpened: root.openSessionTake(modelData)
                        }
                    }
                    Text {
                        visible: root.calib.hasVideos !== true && root.sessionTakes.length === 0
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: qsTr("Aucune paire dans cette session pour l'instant : importez-la depuis le PC.")
                        font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15)
                        color: Theme.textMuted
                    }
                    Text {
                        visible: root.otherSessions.length > 0
                        Layout.topMargin: Theme.s4
                        text: qsTr("Autres sessions")
                        font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.DemiBold
                        color: Theme.textMuted
                    }
                    Repeater {
                        model: root.otherSessions
                        delegate: PairLine {
                            required property var modelData
                            objectName: "importOpenSession"
                            icon: "folder"
                            title: String(modelData.name || "")
                            stateText: modelData.calibrated === true ? qsTr("Calibrée") : ""
                            good: true
                            actionText: qsTr("Ouvrir la session")
                            onOpened: root.openOtherSession(modelData)
                        }
                    }
                }

                // ── Choix des fichiers ───────────────────────────────────────────
                RowLayout {
                    visible: root.tableMode
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s6
                    spacing: Theme.s4

                    Repeater {
                        model: root.mire ? [
                            { side: "left", label: qsTr("Choisir la vidéo gauche de la mire…") },
                            { side: "right", label: qsTr("Choisir la vidéo droite de la mire…") }
                        ] : [
                            { side: "left", label: qsTr("Choisir les vidéos de la caméra gauche…") },
                            { side: "right", label: qsTr("Choisir les vidéos de la caméra droite…") }
                        ]
                        delegate: Rectangle {
                            id: pick
                            required property var modelData
                            readonly property int count: modelData.side === "left" ? root.leftPaths.length : root.rightPaths.length
                            objectName: modelData.side === "left" ? "addTakesPickLeft" : "addTakesPickRight"
                            Layout.fillWidth: true
                            Layout.preferredHeight: Theme.sz(64)
                            radius: Theme.radiusSm
                            color: pickMa.pressed ? Theme.surfaceActive : (pickMa.containsMouse ? Theme.surfaceHover : Theme.panel2)
                            border.width: 1
                            border.color: pick.count > 0 ? Theme.ok : Theme.border2
                            scale: pickMa.pressed ? 0.97 : 1
                            opacity: root.busy ? 0.5 : 1
                            Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                            Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: Theme.s5
                                anchors.rightMargin: Theme.s5
                                spacing: Theme.s3
                                SessionBar.Glyph {
                                    Layout.preferredWidth: 24
                                    Layout.preferredHeight: 24
                                    name: pick.count > 0 ? "checkCircle" : "folder"
                                    tint: pick.count > 0 ? Theme.ok : Theme.accentText
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text {
                                        Layout.fillWidth: true
                                        text: pick.modelData.label
                                        elide: Text.ElideRight
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fzLg
                                        font.weight: Font.Medium
                                        color: Theme.text
                                    }
                                    Text {
                                        visible: pick.count > 0
                                        text: root.plural(pick.count, qsTr("vidéo choisie"), qsTr("vidéos choisies"))
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fzMd
                                        color: Theme.ok
                                    }
                                }
                            }
                            MouseArea {
                                id: pickMa
                                anchors.fill: parent
                                hoverEnabled: true
                                enabled: !root.busy
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.pickVideos(pick.modelData.side === "left" ? leftPicker : rightPicker)
                            }
                        }
                    }
                }

                // ── Caméra plus courte : ce qui restera de côté ──────────────────
                Rectangle {
                    id: unpairedBox
                    objectName: "addTakesUnpaired"
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s5
                    visible: root.tableMode && root.pairs.length > 0 && (root.aloneLeft + root.aloneRight) > 0
                    implicitHeight: unpairedRow.implicitHeight + Theme.s3 * 2
                    radius: Theme.radiusSm
                    color: Theme.warnSoft
                    border.color: Theme.warn
                    border.width: 1
                    RowLayout {
                        id: unpairedRow
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.leftMargin: Theme.s4
                        anchors.rightMargin: Theme.s4
                        spacing: Theme.s3
                        SessionBar.Glyph {
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                            Layout.alignment: Qt.AlignVCenter
                            name: "warning"
                            weight: 2
                            tint: Theme.warn
                        }
                        Text {
                            objectName: "addTakesUnpairedText"
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: root.unpairedText
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.sz(15)
                            font.weight: Font.Medium
                            color: Theme.warn
                        }
                        SessionBar.LinkButton {
                            objectName: "addTakesShiftShortColumn"
                            visible: root.shortSide.length > 0
                            Layout.alignment: Qt.AlignVCenter
                            textSize: Theme.sz(15)
                            text: root.shortSide === "right" ? qsTr("Décaler la colonne droite")
                                                             : qsTr("Décaler la colonne gauche")
                            onClicked: root.shiftShortColumn()
                        }
                    }
                }

                // ── La mire de cette session : proposée, ou demandée ─────────────
                Rectangle {
                    objectName: "importMireBanner"
                    visible: root.tableMode && (root.mireProposalText.length > 0 || root.mireQuestion)
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s4
                    implicitHeight: mireBannerRow.implicitHeight + Theme.s3 * 2
                    radius: Theme.radiusSm
                    color: Theme.accentSoft
                    border.color: Theme.accent
                    border.width: 1
                    RowLayout {
                        id: mireBannerRow
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.leftMargin: Theme.s4
                        anchors.rightMargin: Theme.s4
                        spacing: Theme.s3
                        SessionBar.Glyph {
                            Layout.preferredWidth: Theme.sz(20)
                            Layout.preferredHeight: Theme.sz(20)
                            name: "target"
                            tint: Theme.accentText
                        }
                        Text {
                            objectName: "importMireBannerText"
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: root.mireProposalText.length > 0 ? root.mireProposalText
                                : (root.addsCalibration
                                   ? qsTr("Dans « Devient », choisissez « Mire » pour la paire de la mire de ce réglage des caméras.")
                                   : qsTr("Cette session n'a pas encore de mire : dans « Devient », choisissez « Mire » pour la paire de la mire, ou importez seulement des prises."))
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.sz(15)
                            font.weight: Font.Medium
                            color: Theme.text
                        }
                    }
                }

                // ── Tableau d'appariement ────────────────────────────────────────
                // Lot R : il n'apparaît qu'avec une paire à montrer ; les flèches
                // « Décaler » et leur ligne d'aide, qu'avec plusieurs paires.
                Rectangle {
                    id: table
                    visible: root.tableMode && root.rows.length > 0
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s4
                    Layout.preferredHeight: root.headH + Math.max(pairList.contentHeight, Theme.sz(120)) + 2
                    Layout.maximumHeight: root.headH + 5 * root.rowH + 2 * root.lineH
                    radius: Theme.radiusSm
                    color: "transparent"
                    border.color: Theme.border2
                    border.width: 1
                    clip: true

                    // Colonnes communes à l'en-tête et aux lignes : Prise, gauche,
                    // droite, état, et « Devient » (le rôle de la paire) quand
                    // on importe depuis le PC, posées au pixel près.
                    readonly property real inner: width - Theme.s5 - Theme.s4
                    readonly property var colX: root.rolesShown
                        // État plus large (cinquième juge) : la place vient de
                        // « Devient », qui garde ses trois boutons.
                        ? [0, Math.round(inner * 0.09), Math.round(inner * 0.355), Math.round(inner * 0.62), Math.round(inner * 0.76)]
                        : [0, Math.round(inner * 0.14), Math.round(inner * 0.46), Math.round(inner * 0.78)]
                    function colW(i) {
                        return (i < colX.length - 1 ? colX[i + 1] : inner) - colX[i] - Theme.s3
                    }

                    Rectangle {
                        id: tableHead
                        width: parent.width
                        height: root.headH
                        color: Theme.panel2
                        radius: Theme.radiusSm
                        Item {
                            x: Theme.s5
                            width: table.inner
                            height: parent.height
                            Text {
                                x: table.colX[0]
                                width: table.colW(0)
                                anchors.verticalCenter: parent.verticalCenter
                                text: qsTr("Prise")
                                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.DemiBold
                                color: Theme.text
                            }
                            Text {
                                x: table.colX[1]
                                width: table.colW(1) - leftArrows.width
                                anchors.verticalCenter: parent.verticalCenter
                                elide: Text.ElideRight
                                text: qsTr("Caméra gauche")
                                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.DemiBold
                                color: Theme.text
                            }
                            ShiftArrows {
                                id: leftArrows
                                objectName: "addTakesShiftLeft"
                                visible: root.rows.length > 1
                                x: table.colX[1] + table.colW(1) - width
                                anchors.verticalCenter: parent.verticalCenter
                                upDelta: -1
                                onNudged: (delta) => root.nudge(delta)
                            }
                            Text {
                                x: table.colX[2]
                                width: table.colW(2) - rightArrows.width
                                anchors.verticalCenter: parent.verticalCenter
                                elide: Text.ElideRight
                                text: qsTr("Caméra droite")
                                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.DemiBold
                                color: Theme.text
                            }
                            ShiftArrows {
                                id: rightArrows
                                objectName: "addTakesShiftRight"
                                visible: root.rows.length > 1
                                x: table.colX[2] + table.colW(2) - width
                                anchors.verticalCenter: parent.verticalCenter
                                upDelta: 1
                                onNudged: (delta) => root.nudge(delta)
                            }
                            Text {
                                x: table.colX[3]
                                width: table.colW(3)
                                anchors.verticalCenter: parent.verticalCenter
                                text: qsTr("État")
                                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.DemiBold
                                color: Theme.text
                            }
                            Text {
                                objectName: "addTakesRoleHead"
                                visible: root.rolesShown
                                x: root.rolesShown ? table.colX[4] : 0
                                width: root.rolesShown ? table.colW(4) : 0
                                anchors.verticalCenter: parent.verticalCenter
                                text: qsTr("Devient")
                                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.DemiBold
                                color: Theme.text
                            }
                        }
                    }

                    ListView {
                        id: pairList
                        objectName: "addTakesPairList"
                        anchors.top: tableHead.bottom
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.leftMargin: 1
                        anchors.rightMargin: 1
                        anchors.bottomMargin: 1
                        clip: true
                        model: root.rows
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                        delegate: Rectangle {
                            id: pairRow
                            required property var modelData
                            required property int index
                            readonly property bool isSolo: modelData.solo === true
                            objectName: isSolo ? "addTakesSoloRow" : "addTakesPairRow"
                            // Vidéo vide, sans index ou au codec non lu : la
                            // ligne est dite illisible et n'est pas importée.
                            readonly property bool blocked: !isSolo && modelData.blocked === true
                            readonly property string role: isSolo ? "" : root.roleOf(modelData)
                            // Lignes sous les fichiers ; l'ambre seulement pour ce
                            // qui fausserait la mesure (décision du 30/11/2026).
                            readonly property var lines: { root.roles; root.pairs; return root.rowLines(modelData) }
                            readonly property bool caution: {
                                for (let i = 0; i < lines.length; ++i)
                                    if (lines[i].kind === "warn")
                                        return true
                                return false
                            }
                            readonly property color stateColor: blocked ? Theme.danger
                                : ((isSolo || caution) ? Theme.warn : Theme.ok)
                            width: ListView.view.width
                            height: root.rowH + root.lineH * lines.length
                            color: blocked ? Theme.dangerSoft
                                           : ((isSolo || caution) ? Theme.warnSoft
                                              : (rowMa.containsMouse ? Theme.surfaceHover : "transparent"))
                            Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }

                            Rectangle {
                                anchors.bottom: parent.bottom
                                width: parent.width
                                height: 1
                                color: Theme.border
                            }
                            MouseArea { id: rowMa; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }

                            Item {
                                x: Theme.s5 - 1
                                width: table.inner
                                height: root.rowH

                                // Prise : numéro, ou « Vidéo seule »
                                Row {
                                    x: table.colX[0]
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.s3
                                    SessionBar.Glyph {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: 22
                                        height: 22
                                        name: pairRow.isSolo || pairRow.caution ? "warning" : "checkCircle"
                                        tint: pairRow.stateColor
                                    }
                                    Text {
                                        objectName: "addTakesRowLabel"
                                        anchors.verticalCenter: parent.verticalCenter
                                        // Colonne étroite quand le rôle se choisit : coupé, jamais par-dessus.
                                        width: root.rolesShown ? Math.min(implicitWidth, Math.max(0, table.colW(0) - 22 - Theme.s3)) : implicitWidth
                                        elide: Text.ElideRight
                                        text: { root.roles; return root.rowLabel(pairRow.modelData) }
                                        font.family: Theme.fontFamily; font.pixelSize: Theme.fzLg; font.weight: Font.Medium
                                        color: pairRow.isSolo ? Theme.warn : (pairRow.blocked ? Theme.danger : Theme.text)
                                    }
                                }

                                // Caméra gauche
                                FileCell {
                                    visible: !pairRow.isSolo || pairRow.modelData.side === "left"
                                    x: table.colX[1]
                                    width: table.colW(1)
                                    anchors.verticalCenter: parent.verticalCenter
                                    name: pairRow.isSolo ? pairRow.modelData.name
                                        : (pairRow.modelData.leftName || root.fileName(pairRow.modelData.leftPath || pairRow.modelData.left))
                                    duration: pairRow.isSolo ? String(pairRow.modelData.meta || "")
                                        : (pairRow.modelData.leftMeta !== undefined ? String(pairRow.modelData.leftMeta)
                                           : String(pairRow.modelData.leftDurationText || pairRow.modelData.durationText || ""))
                                    preview: pairRow.isSolo ? root.previewOf(pairRow.modelData.path, pairRow.modelData.preview)
                                        : root.previewOf(pairRow.modelData.left, pairRow.modelData.leftPreview)
                                    unreadable: pairRow.blocked && String(pairRow.modelData.leftMeta || "").length === 0
                                    path: pairRow.isSolo ? String(pairRow.modelData.path || "")
                                        : String(pairRow.modelData.left || pairRow.modelData.leftPath || "")
                                }
                                // Caméra droite
                                FileCell {
                                    visible: !pairRow.isSolo || pairRow.modelData.side === "right"
                                    x: table.colX[2]
                                    width: table.colW(2)
                                    anchors.verticalCenter: parent.verticalCenter
                                    name: pairRow.isSolo ? pairRow.modelData.name
                                        : (pairRow.modelData.rightName || root.fileName(pairRow.modelData.rightPath || pairRow.modelData.right))
                                    duration: pairRow.isSolo ? String(pairRow.modelData.meta || "")
                                        : (pairRow.modelData.rightMeta !== undefined ? String(pairRow.modelData.rightMeta)
                                           : String(pairRow.modelData.rightDurationText || pairRow.modelData.durationText || ""))
                                    preview: pairRow.isSolo ? root.previewOf(pairRow.modelData.path, pairRow.modelData.preview)
                                        : root.previewOf(pairRow.modelData.right, pairRow.modelData.rightPreview)
                                    unreadable: pairRow.blocked && String(pairRow.modelData.rightMeta || "").length === 0
                                    path: pairRow.isSolo ? String(pairRow.modelData.path || "")
                                        : String(pairRow.modelData.right || pairRow.modelData.rightPath || "")
                                }
                                // Case vide de la caméra qui n'a pas de fichier ici
                                Rectangle {
                                    objectName: "addTakesMissingCell"
                                    visible: pairRow.isSolo
                                    x: pairRow.modelData.side === "left" ? table.colX[2] : table.colX[1]
                                    width: pairRow.modelData.side === "left" ? table.colW(2) : table.colW(1)
                                    height: 44
                                    anchors.verticalCenter: parent.verticalCenter
                                    radius: Theme.radiusSm
                                    color: "transparent"
                                    border.color: Theme.border2
                                    border.width: 1
                                    Text {
                                        anchors.centerIn: parent
                                        width: parent.width - Theme.s3 * 2
                                        horizontalAlignment: Text.AlignHCenter
                                        elide: Text.ElideRight
                                        text: pairRow.modelData.side === "left" ? qsTr("Aucune vidéo droite")
                                                                                : qsTr("Aucune vidéo gauche")
                                        font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15)
                                        color: Theme.textMuted
                                    }
                                }

                                // État
                                Row {
                                    x: table.colX[3]
                                    width: table.colW(3)
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.s2
                                    SessionBar.Glyph {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: 18
                                        height: 18
                                        name: pairRow.isSolo || pairRow.caution ? "warning" : "checkCircle"
                                        tint: pairRow.stateColor
                                    }
                                    Text {
                                        objectName: "addTakesRowState"
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: parent.width - 18 - Theme.s2
                                        // Le statut de la page Sessions, entier, sur deux lignes.
                                        wrapMode: Text.WordWrap
                                        maximumLineCount: 2
                                        elide: Text.ElideNone
                                        text: pairRow.isSolo ? qsTr("Restera de côté")
                                            : (pairRow.blocked
                                               ? (pairRow.modelData.unreadable === true ? qsTr("Vidéo illisible") : qsTr("Refusée"))
                                               : (pairRow.caution ? qsTr("À vérifier") : qsTr("Complète")))
                                        font.family: Theme.fontFamily; font.pixelSize: Theme.sz(15); font.weight: Font.Medium
                                        color: pairRow.stateColor
                                    }
                                }

                                // Devient : prise, mire, ou les deux (une seule
                                // mire par session). Une ligne refusée n'a pas de rôle.
                                Row {
                                    objectName: "addTakesRoleChooser"
                                    visible: root.rolesShown && !pairRow.isSolo && !pairRow.blocked
                                    x: root.rolesShown ? table.colX[4] : 0
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: 0
                                    Repeater {
                                        model: [{ role: "take", text: qsTr("Prise"), tip: qsTr("Une prise de la session, à synchroniser puis mesurer.") },
                                                { role: "mire", text: qsTr("Mire"), tip: qsTr("La mire de la session : elle sert à la calibration, pas à la mesure.") },
                                                { role: "both", text: qsTr("Mire et prise"), tip: qsTr("La mire, et aussi une prise : mêmes fichiers, une seule synchro. La calibration garde sa fenêtre, la prise se mesure sur toute la vidéo.") }]
                                        delegate: Rectangle {
                                            id: seg
                                            required property var modelData
                                            required property int index
                                            readonly property bool chosen: pairRow.role === modelData.role
                                            objectName: "addTakesRole_" + modelData.role
                                            // Chaque libellé en entier, à sa largeur.
                                            width: segText.implicitWidth + Theme.s3 * 2
                                            height: Theme.sz(36)
                                            radius: Theme.radiusSm
                                            color: seg.chosen ? Theme.accentSoft : (segMa.containsMouse ? Theme.surfaceHover : "transparent")
                                            border.width: 1
                                            border.color: seg.chosen ? Theme.accent : Theme.border2
                                            Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                                            Text {
                                                id: segText
                                                anchors.verticalCenter: parent.verticalCenter
                                                x: Theme.s3
                                                horizontalAlignment: Text.AlignHCenter
                                                text: seg.modelData.text
                                                font.family: Theme.fontFamily; font.pixelSize: Theme.sz(14)
                                                font.weight: seg.chosen ? Font.DemiBold : Font.Normal
                                                color: seg.chosen ? Theme.accentText : Theme.text
                                            }
                                            MouseArea {
                                                id: segMa
                                                anchors.fill: parent
                                                hoverEnabled: true
                                                enabled: !root.busy
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: root.setRole(pairRow.modelData, seg.modelData.role)
                                            }
                                            AppToolTip {
                                                objectName: "addTakesRoleTip"
                                                parent: seg
                                                // À gauche des trois boutons « Devient », centrée
                                                // sur sa ligne et assez large pour tenir en deux
                                                // lignes : elle ne couvre plus la ligne suivante
                                                // (troisième juge, 2560 px).
                                                // Au-dessus du bouton survolé (quatrième juge),
                                                // calée à droite sur le groupe « Devient ».
                                                x: Math.min(Math.round((seg.width - width) / 2),
                                                            seg.parent.width - seg.x - width)
                                                y: -height - Theme.s1
                                                visible: segMa.containsMouse
                                                delay: 400
                                                padding: Theme.s2
                                                leftPadding: Theme.s3
                                                rightPadding: Theme.s3
                                                width: Math.min(Theme.sz(560), roleTipText.implicitWidth + leftPadding + rightPadding)
                                                contentItem: Text {
                                                    id: roleTipText
                                                    text: seg.modelData.tip
                                                    wrapMode: Text.WordWrap
                                                    font.family: Theme.fontFamily
                                                    font.pixelSize: Theme.sz(14)
                                                    lineHeight: 1.3
                                                    color: Theme.text
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            // Une ligne par constat : ambre (fausserait la mesure),
                            // gris (information), rouge (non importée).
                            Column {
                                x: Theme.s5 - 1 + table.colX[1]
                                y: root.rowH - Theme.s2
                                width: pairRow.width - x - Theme.s4
                                Repeater {
                                    model: pairRow.lines
                                    delegate: Row {
                                        required property var modelData
                                        objectName: "addTakesWarning"
                                        height: root.lineH
                                        spacing: Theme.s2
                                        readonly property color tone: modelData.kind === "danger" ? Theme.danger
                                            : (modelData.kind === "warn" ? Theme.warn : Theme.textMuted)
                                        SessionBar.Glyph {
                                            anchors.verticalCenter: parent.verticalCenter
                                            width: Theme.sz(16)
                                            height: Theme.sz(16)
                                            name: modelData.kind === "note" ? "info" : "warning"
                                            tint: parent.tone
                                        }
                                        Text {
                                            objectName: modelData.kind === "note" ? "addTakesNoteText" : "addTakesWarningText"
                                            anchors.verticalCenter: parent.verticalCenter
                                            width: Math.min(implicitWidth, pairRow.width - Theme.s5 - table.colX[1] - Theme.sz(16) - Theme.s2 - Theme.s4)
                                            elide: Text.ElideRight
                                            text: modelData.text
                                            font.family: Theme.fontFamily; font.pixelSize: Theme.sz(modelData.kind === "note" ? 14 : 15)
                                            font.weight: modelData.kind === "note" ? Font.Normal : Font.Medium
                                            color: parent.tone
                                            ToolTip.visible: truncated && lineHover.hovered
                                            ToolTip.text: text
                                            HoverHandler { id: lineHover }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // ── Aide ─────────────────────────────────────────────────────────
                RowLayout {
                    visible: root.tableMode && root.rows.length > 1
                    Layout.fillWidth: true
                    Layout.leftMargin: Theme.spaceXl
                    Layout.rightMargin: Theme.spaceXl
                    Layout.topMargin: Theme.s4
                    spacing: Theme.s3
                    SessionBar.Glyph {
                        Layout.preferredWidth: Theme.sz(18)
                        Layout.preferredHeight: Theme.sz(18)
                        Layout.alignment: Qt.AlignVCenter
                        name: "info"
                        tint: Theme.textMuted
                    }
                    // Une ligne simple ; le détail (formats, heures) au survol.
                    Text {
                        objectName: "addTakesPairingNote"
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: qsTr("%1 ; les flèches « Décaler » décalent une caméra si une paire est fausse.")
                            .arg(root.pairingMethod === "format" ? qsTr("Appariées par format")
                                 : (root.pairingMethod === "time" ? qsTr("Appariées par heure de début")
                                                                  : qsTr("Appariées dans l'ordre des noms")))
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.sz(14)
                        color: Theme.textMuted
                        ToolTip.visible: noteHover.hovered && root.pairingNote.length > 0
                        ToolTip.delay: 300
                        ToolTip.text: root.pairingNote
                        HoverHandler { id: noteHover }
                    }
                }

            }
        }

        // Refus de l'ajout : dit ici, hors de la zone qui défile, la saisie reste.
        Rectangle {
            objectName: "addTakesError"
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.spaceXl
            Layout.topMargin: Theme.s4
            visible: root.errorText.length > 0
            implicitHeight: errorRow.implicitHeight + Theme.s3 * 2
            radius: Theme.radiusSm
            color: Theme.dangerSoft
            border.color: Theme.danger
            border.width: 1
            RowLayout {
                id: errorRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: Theme.s4
                anchors.rightMargin: Theme.s4
                spacing: Theme.s3
                SessionBar.Glyph {
                    Layout.preferredWidth: 20
                    Layout.preferredHeight: 20
                    name: "warning"
                    weight: 2
                    tint: Theme.danger
                }
                Text {
                    objectName: "addTakesErrorText"
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: root.errorText
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.sz(15)
                    font.weight: Font.Medium
                    color: Theme.danger
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: Theme.s6
            Layout.preferredHeight: 1
            color: Theme.border2
        }

        // ── Pied ─────────────────────────────────────────────────────────
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.spaceXl
            Layout.rightMargin: Theme.spaceXl
            Layout.topMargin: Theme.s5
            Layout.bottomMargin: Theme.s5
            spacing: Theme.s3

            Text {
                Layout.fillWidth: true
                id: addTakesFooterNote
                objectName: "addTakesFooterNote"
                visible: root.tableMode && !root.busy && root.blockedCount > 0
                text: qsTr("%1 ne sera pas importée.").arg(root.plural(root.blockedCount, qsTr("ligne"), qsTr("lignes")))
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
                font.family: Theme.fontFamily
                font.pixelSize: Theme.sz(15)
                color: Theme.danger
            }
            // L'import lit chaque vidéo nouvelle en entier (son empreinte) :
            // la ligne d'attente commune dit laquelle et où en est le lot.
            ProgressLine {
                id: importProgress
                objectName: "importProgressLine"
                readonly property var state: root.api && Sessions.importProgress ? Sessions.importProgress : ({})
                Layout.fillWidth: true
                visible: root.busy
                text: String(state.text || "") || qsTr("Enregistrement des vidéos")
                count: String(state.count || "")
                value: state.value === undefined ? -1 : Number(state.value)
            }
            Item {
                Layout.fillWidth: !addTakesFooterNote.visible && !importProgress.visible
            }

            SessionBar.OutlineButton {
                objectName: "addTakesCancelButton"
                big: true
                // L'accueil et la liste des paires ne créent rien : « Fermer ».
                text: root.mode === "home" || root.mode === "open" ? qsTr("Fermer") : qsTr("Annuler")
                requires: !root.busy
                disabledReason: qsTr("Attendez la fin de l'import.")
                onClicked: root.close()
            }
            SessionBar.PrimaryAction {
                objectName: "addTakesConfirmButton"
                visible: root.tableMode
                // « Importer » suivi de ce qui sera créé.
                text: root.busy ? qsTr("Import en cours…")
                    : (root.addsCalibration && (root.pairs.length === 0
                                                || (root.mireRoleCount > 0 && root.takeRoleCount === 0))
                       ? qsTr("Ajouter la calibration")
                    : (root.mire || (root.rolesShown && root.mireRoleCount > 0 && root.takeRoleCount === 0))
                       ? (root.mireFirst && root.sessionHasMire ? qsTr("Remplacer la mire") : qsTr("Importer la mire"))
                       : (root.rolesShown && root.mireRoleCount > 0
                          ? (root.takeRoleCount > 1 ? qsTr("Importer la mire et %1 prises").arg(root.takeRoleCount)
                                                    : qsTr("Importer la mire et 1 prise"))
                          : (root.pairs.length > 1
                             ? qsTr("Importer %1 prises").arg(root.pairs.length) + root.withoutMireSuffix
                             : (root.pairs.length === 1 ? qsTr("Importer 1 prise") + root.withoutMireSuffix
                                                        : (root.mireFirst
                                                           ? (root.sessionHasMire ? qsTr("Remplacer la mire") : qsTr("Importer la mire"))
                                                           : qsTr("Importer les prises"))))))
                requires: root.pairs.length > 0 && !root.busy
                disabledReason: root.busy ? qsTr("Import en cours : la fenêtre se fermera d'elle-même.")
                    : (root.blockedCount > 0 ? qsTr("Une vidéo illisible ne peut pas être importée : choisissez un autre fichier.")
                       : (root.mire ? qsTr("Choisissez la vidéo gauche et la vidéo droite de la mire.")
                          : qsTr("Choisissez les vidéos des deux caméras pour former au moins une paire.")))
                onClicked: root.addAll()
            }
            SessionBar.PrimaryAction {
                objectName: "importMireTakeConfirm"
                visible: root.mode === "mireTake"
                text: root.busy ? qsTr("Import en cours…") : qsTr("Importer 1 prise")
                requires: root.offer.available === true && !root.busy
                disabledReason: root.busy ? qsTr("Import en cours : la fenêtre se fermera d'elle-même.")
                                          : String(root.offer.reason || "")
                onClicked: root.confirmMireTake()
            }
        }
    }
}
