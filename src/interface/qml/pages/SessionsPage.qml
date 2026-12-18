import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import AquaMeasure

// Page Sessions : une session = une sortie sur un site. À gauche, la liste
// des sorties (En cours, À venir, Terminées) ; à droite, la session choisie
// en trois blocs : 1 sa calibration, 2 ses prises (paires horaires), 3 son
// export. Une seule action principale, en haut à droite, dit l'étape suivante.
Item {
    id: root
    objectName: "sessionsPage"

    // ── Données ──────────────────────────────────────────────────────────
    readonly property bool api: typeof Sessions !== "undefined" && Sessions !== null
    readonly property string selectedId: api && Sessions.selectedId ? String(Sessions.selectedId) : ""
    readonly property bool hasSelection: selectedId.length > 0
    readonly property var takes: api && Sessions.selectedTakes ? Sessions.selectedTakes : []
    readonly property var calib: api && Sessions.selectedCalibration
                                 && typeof Sessions.selectedCalibration === "object"
                                 ? Sessions.selectedCalibration : ({})
    // D17 : toutes les calibrations de la session (la 1, puis 2, 3...).
    readonly property var calibrations: api && Sessions.selectedCalibrations ? Sessions.selectedCalibrations : []
    readonly property bool severalCalibrations: calibrations.length > 1
    // Lot R : une ligne par calibration, la même forme pour toutes. La 1
    // sans vidéos de mire garde son état vide ou « reprise ».
    readonly property var calibrationRows: calibrations.filter(function(c) {
        return c.isDefault !== true || c.hasVideos === true
    })
    // D18 : le bilan de plusieurs sessions occupe la place de la session.
    readonly property bool multiBilan: api && Sessions.multiReportActive === true
    // Repères des prises mises dans une nouvelle session : d'où vient la
    // session, puis où sont parties ses prises (`Sessions.selectedMoves`).
    readonly property var moveLinks: {
        const moves = api && Sessions.selectedMoves && typeof Sessions.selectedMoves === "object"
            ? Sessions.selectedMoves : ({})
        const out = []
        if (moves.in && String(moves.in.text || "").length > 0)
            out.push(moves.in)
        for (const entry of (moves.out || []))
            out.push(entry)
        return out
    }
    readonly property var nextStep: api && Sessions.nextStep && typeof Sessions.nextStep === "object"
                                    ? Sessions.nextStep : ({})
    readonly property string nextLabel: nextStep.label ? String(nextStep.label) : ""
    readonly property bool exportIsNext: String(nextStep.kind || "") === "export"
    readonly property bool importIsNext: nextStep.isImport === true
    // L'en-tête montre le bouton de l'étape suivante (même condition que lui).
    readonly property bool nextInHeader: nextLabel.length > 0 && !exportIsNext && !relinkIsNext && !importIsNext
    // Vidéos introuvables (disque qui a changé de lettre, dossier déplacé) :
    // un bandeau ambre en tête du bloc concerné, et « Relier… » sur la prise.
    readonly property int missingCount: api && Sessions.missingCount ? Number(Sessions.missingCount) : 0
    readonly property string missingText: api && Sessions.missingText ? String(Sessions.missingText) : ""
    readonly property int mireMissingCount: Number(calib.missingCount) || 0
    readonly property bool relinkBusy: api && Sessions.relinkBusy === true
    readonly property bool relinkIsNext: String(nextStep.kind || "") === "relink"
    readonly property var moveTargets: api && Sessions.moveTargets ? Sessions.moveTargets : []
    // Liste des sessions : recherchée, filtrée et triée côté Python
    // (`Sessions.sessionList`) ; seules les cartes visibles existent, la
    // liste tient donc des centaines de sorties.
    readonly property var listApi: api && Sessions.sessionList ? Sessions.sessionList : null
    readonly property bool hasListApi: listApi !== null
    readonly property var listModel: hasListApi ? listApi : (api ? Sessions.sessions : null)
    readonly property int totalSessions: api && Sessions.sessionCount ? Number(Sessions.sessionCount) : 0
    readonly property int shownSessions: hasListApi ? Number(listApi.count) || 0 : totalSessions
    // Titres « En cours », « À venir », « Terminées » : tri par date, sans
    // filtre de statut. Sinon la liste est plate.
    readonly property bool listGrouped: hasListApi ? listApi.grouped === true : true
    readonly property string listSearch: hasListApi && listApi.search ? String(listApi.search) : ""
    readonly property bool listFilterActive: hasListApi && listApi.filterActive === true
    readonly property var exportIds: hasListApi && listApi.exportIds ? listApi.exportIds : []
    readonly property string exportScope: hasListApi && listApi.exportScope ? String(listApi.exportScope) : ""
    readonly property var listStatuses: hasListApi && listApi.statuses ? listApi.statuses : []
    // La session ouverte n'est plus dans la liste filtrée : on le dit.
    readonly property bool selectedHidden: api && Sessions.selectedHidden === true
    readonly property string selectedSite: api && Sessions.selectedSite ? String(Sessions.selectedSite) : ""
    readonly property string selectedDate: api && Sessions.selectedDate ? String(Sessions.selectedDate) : ""
    readonly property int totalMeasurements: {
        let n = 0
        for (let i = 0; i < takes.length; ++i)
            n += Number(takes[i].measurementCount) || 0
        return takes.length > 0 ? n : (api && Sessions.selectedMeasurementCount ? Sessions.selectedMeasurementCount : 0)
    }
    readonly property int totalObservations: {
        let n = 0
        for (let i = 0; i < takes.length; ++i)
            n += Number(takes[i].observationCount) || 0
        return takes.length > 0 ? n : (api && Sessions.selectedObservationCount ? Sessions.selectedObservationCount : 0)
    }
    readonly property int totalFish: Math.max(totalObservations, totalMeasurements)
    readonly property string annotatorName: typeof Annotator !== "undefined" && Annotator
                                            && Annotator.currentName ? String(Annotator.currentName) : ""

    // Renommage du titre
    property bool editingName: false
    // Onglet interne de la session : « Préparation » (calibration, prises,
    // export) ou « Bilan » (lot I). Gardé d'une session à l'autre.
    property bool showReport: false
    onShowReportChanged: if (showReport && api && typeof Sessions.refreshReport === "function") Sessions.refreshReport()

    // Fait défiler la session jusqu'à `item` (tuile ou ligne du bilan).
    function revealItem(item) {
        if (!item)
            return
        const p = item.mapToItem(detail, 0, 0)
        const target = Math.max(0, Math.min(p.y - Theme.s4, detailFlick.contentHeight - detailFlick.height))
        revealAnim.stop()
        revealAnim.to = target
        revealAnim.start()
    }
    property bool fadeEdit: false
    property string renameError: ""

    // Entrée échelonnée des prises : une fois par session affichée.
    property string staggeredFor: ""
    // Marque « déjà échelonnée » posée après la création de toutes les
    // lignes. Un minuteur de la page, et non un `Qt.callLater` lancé par une
    // ligne : une ligne détruite avant le tour suivant (liste rechargée)
    // laissait une fonction sans `root` (TypeError à l'exécution différée).
    Timer {
        id: staggerMark
        objectName: "takesStaggerMark"
        interval: 0
        onTriggered: root.staggeredFor = root.selectedId
    }

    // Grand écran (fenêtre de 2200 px et plus) : la page monte d'un cran
    // (texte, titres, lignes). En dessous, les tailles d'origine.
    readonly property int roomyMinWidth: 2200
    readonly property real windowWidth: root.Window.window ? root.Window.window.width : root.width
    readonly property bool roomy: windowWidth >= roomyMinWidth
    // Taille de la page : la plus grande de son cran « roomy » et de
    // l'échelle de l'interface (Theme.uiScale, réglée par la fenêtre).
    function fz(base, roomyValue) {
        return Math.max(roomy ? roomyValue : base, Theme.sz(base))
    }
    readonly property int fzBody: fz(15, 17)                // cellules, liens, boutons
    readonly property int fzLead: Math.max(roomy ? 18 : 0, Theme.fzLg)   // phrases des blocs
    readonly property int fzMeta: roomy ? Theme.fzLg : Theme.fzMd
    readonly property int fzTitle: fz(32, 36)               // nom de la session
    readonly property int fzBlock: fz(22, 26)               // titres des blocs
    readonly property int fzCount: Math.max(roomy ? 26 : 0, Theme.fzXl)  // chiffre des mesures
    readonly property int controlH: fz(40, 48)
    // Ligne de prise : vignette 16/9 de 96 × 54 (112 × 63 en grand) et sa marge.
    readonly property int thumbW: fz(96, 112)
    readonly property int thumbH: Math.round(thumbW * 9 / 16)
    readonly property int takeRowH: fz(64, 76)
    readonly property int hoverFade: 150

    // R-TAILLE : la liste se tire par son filet ; la largeur choisie (à
    // l'échelle de référence, 0 = automatique) est retenue au relancement.
    readonly property string listSizeKey: "sessions"
    readonly property int listMinWidth: 320
    // La liste s'élargit tant que la session voisine garde sa largeur utile
    // (celle qu'elle a dans la plus petite fenêtre, 1280 px).
    readonly property int detailMinWidth: Theme.sz(960)
    readonly property int listMaxWidth: Math.max(listMinWidth, Math.round(width - detailMinWidth))
    property int listKept: typeof Settings !== "undefined" && Settings ? Settings.panelWidth(listSizeKey, 0) : 0
    readonly property int listWidth: Math.round(Math.max(listMinWidth, listKept > 0
        ? Math.min(listMaxWidth, listKept * Theme.uiScale)
        : Math.min(roomy ? 460 : 400, width * 0.22)))

    // ── Fonctions ────────────────────────────────────────────────────────
    function groupTitle(key) {
        if (key === "active")
            return qsTr("En cours")
        if (key === "planned")
            return qsTr("À venir")
        return qsTr("Terminées")
    }

    // ── Liste : recherche, filtres, tri ──────────────────────────────────
    // Date saisie à la main : vide, ou un vrai jour AAAA-MM-JJ.
    function dayValid(value) {
        const s = String(value || "").trim()
        if (s.length === 0)
            return true
        const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s)
        if (!m)
            return false
        const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
        return d.getFullYear() === Number(m[1]) && d.getMonth() === Number(m[2]) - 1
            && d.getDate() === Number(m[3])
    }

    function statusFiltered(status) {
        for (let i = 0; i < root.listStatuses.length; ++i)
            if (String(root.listStatuses[i]) === status)
                return true
        return false
    }

    function focusSearch() {
        if (!root.hasListApi || root.totalSessions === 0)
            return
        searchField.forceActiveFocus()
        searchField.selectAll()
    }
    // Ctrl+F (un seul raccourci, Main.qml) : la recherche de ce qui est à
    // l'écran, celle du bilan affiché, sinon celle de la liste.
    function focusPageSearch() {
        if (root.multiBilan)
            multiReport.focusSearch()
        else if (root.showReport && sessionReport.visible)
            sessionReport.focusSearch()
        else
            root.focusSearch()
    }

    function clearAllFilters() {
        if (root.hasListApi)
            root.listApi.clearAll()
    }

    readonly property var sortChoices: [
        { key: "date", text: qsTr("Date de sortie") },
        { key: "name", text: qsTr("Nom") },
        { key: "site", text: qsTr("Lieu") },
        { key: "modified", text: qsTr("Dernière modification") },
        { key: "fish", text: qsTr("Nombre de poissons") },
        { key: "progress", text: qsTr("Avancement") }
    ]
    readonly property var periodChoices: [
        { key: "", text: qsTr("Toutes les dates") },
        { key: "week", text: qsTr("Cette semaine") },
        { key: "month", text: qsTr("Ce mois") }
    ]

    function sortTip() {
        if (!root.hasListApi)
            return qsTr("Trier")
        let label = ""
        for (let i = 0; i < root.sortChoices.length; ++i)
            if (root.sortChoices[i].key === root.listApi.sortKey)
                label = root.sortChoices[i].text
        return qsTr("Tri : %1, %2").arg(label.charAt(0).toLowerCase() + label.slice(1))
            .arg(root.listApi.descending ? qsTr("décroissant") : qsTr("croissant"))
    }

    function periodTip() {
        if (!root.hasListApi || root.listApi.period === "")
            return qsTr("Période")
        if (root.listApi.period === "week")
            return qsTr("Période : cette semaine")
        if (root.listApi.period === "month")
            return qsTr("Période : ce mois")
        const from = String(root.listApi.dateFrom || ""), to = String(root.listApi.dateTo || "")
        if (from.length > 0 && to.length > 0)
            return qsTr("Période : du %1 au %2").arg(root.frenchDate(from)).arg(root.frenchDate(to))
        return from.length > 0 ? qsTr("Période : depuis le %1").arg(root.frenchDate(from))
                               : qsTr("Période : jusqu'au %1").arg(root.frenchDate(to))
    }

    // Statut d'une prise : le mot et l'état de la règle R3 (session_rules),
    // en couleur franche : vert mesurée, bleu prête, ambre à faire.
    function takeStatusInfo(take) {
        if (root.checkingPairId.length > 0 && String(take.pairId) === root.checkingPairId)
            return { word: qsTr("Vérification de la vidéo…"), icon: "clock", fg: Theme.accentText, bg: Theme.accentSoft, filled: false, kind: "checking" }
        const word = String(take.statusLabel || "")
        const st = String(take.state || "")
        if (st === "missing")
            return take.status === "changed"
                ? { word: word, icon: "warning", fg: Theme.danger, bg: Theme.dangerSoft, filled: false, kind: "changed" }
                : { word: word, icon: take.status === "cloud" ? "clock" : "warning", fg: Theme.warn, bg: Theme.warnSoft, filled: false, kind: String(take.status) }
        if (st === "measured")
            return { word: word, icon: "check", fg: Theme.ok, bg: Theme.okSoft, filled: false, kind: "done" }
        if (st === "ready")
            return { word: word, icon: "play", fg: Theme.accentText, bg: Theme.accentSoft, filled: true, kind: "ready" }
        return { word: word, icon: "clock", fg: Theme.warn, bg: Theme.warnSoft, filled: false, kind: "todo" }
    }

    function sidesOf(take, key) {
        return !!take && take[key] !== undefined && take[key] !== null ? take[key] : []
    }
    // Une vidéo de la prise est-elle introuvable sur ce PC ?
    function takeMissing(take) {
        return root.sidesOf(take, "missingSides").length > 0
    }
    // Une vidéo de la prise a-t-elle été remplacée par un autre contenu ?
    function takeChanged(take) {
        return root.sidesOf(take, "changedSides").length > 0
    }
    // Une vidéo est-elle dans OneDrive sans être encore sur ce PC ?
    function takeCloud(take) {
        return root.sidesOf(take, "cloudSides").length > 0
    }
    // « Relier… » à la place de « Mesurer » : vidéo introuvable ou changée.
    function takeNeedsRelink(take) {
        return root.takeMissing(take) || root.takeChanged(take)
    }

    // Fichier nommé sur la ligne : la vidéo gauche, ou la première vidéo
    // introuvable ou changée (celle que « Relier… » va demander).
    function takeFileText(take) {
        const sides = root.takeChanged(take) ? take.changedSides
            : (root.takeMissing(take) ? take.missingSides : root.sidesOf(take, "cloudSides"))
        if (sides.length > 0 && sides[0] === "right")
            return take.rightName || ""
        return take.leftName || ""
    }
    function takeFileTip(take) {
        if (root.takeChanged(take))
            return qsTr("Ce fichier n'est plus la vidéo de la prise (remplacé, tronqué ou réencodé) : la prise ne s'ouvre pas. Reliez la vidéo d'origine.")
        if (root.takeCloud(take))
            return qsTr("Fichier OneDrive pas encore sur ce PC : clic droit dans l'Explorateur, « Toujours conserver sur cet appareil ».")
        return qsTr("Fichier introuvable : rebranchez le disque où il est rangé, ou reliez la vidéo.")
    }

    function relinkFolder() {
        if (api && typeof Sessions.relinkFromFolder === "function")
            Sessions.relinkFromFolder()
    }

    function relinkTake(take) {
        if (api && typeof Sessions.relinkTake === "function")
            Sessions.relinkTake(String(take.pairId), "")
    }

    function statusInfo(status, label) {
        if (status === "active")
            return { word: label || qsTr("En cours"), icon: "play", fg: Theme.accentText, bg: Theme.accentSoft, filled: true }
        if (status === "planned")
            return { word: label || qsTr("À venir"), icon: "clock", fg: Theme.warn, bg: Theme.warnSoft, filled: false }
        return { word: label || qsTr("Terminée"), icon: "check", fg: Theme.ok, bg: Theme.okSoft, filled: false }
    }

    // Une date s'écrit partout jj/mm/aaaa (lot R).
    function frenchDate(iso) {
        const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ""))
        return m ? qsTr("%1/%2/%3").arg(m[3]).arg(m[2]).arg(m[1]) : String(iso || "")
    }

    function plural(n, one, many) {
        return qsTr("%1 %2").arg(n).arg(n > 1 ? many : one)
    }

    // Pied de la carte d'une session : ses événements quand il y en a (même
    // compte que la tuile du bilan). L'état, lui, tient dans le badge (lot R).
    function cardCounter(row) {
        const events = Number(row.eventCount) || 0
        return events > 0 ? root.plural(events, qsTr("événement"), qsTr("événements")) : ""
    }

    function startRename() {
        root.renameError = ""
        titleField.text = api ? Sessions.selectedName : ""
        // Lot S2 : lieu, date et notes se modifient avec le nom, au même
        // crayon (le tiroir de Mesure ne les porte plus).
        siteField.text = root.selectedSite
        dateField.text = root.selectedDate
        notesField.text = api && Sessions.selectedNotes ? String(Sessions.selectedNotes) : ""
        root.fadeEdit = true
        root.editingName = true
        titleField.forceActiveFocus()
        titleField.selectAll()
    }

    function commitRename() {
        const name = titleField.text.trim()
        if (name.length === 0) {
            root.renameError = qsTr("Le nom ne peut pas être vide.")
            return false
        }
        // Lot S3 : lieu et date vérifiés avant d'écrire le nom ; un refus
        // suivi d'Échap ne laisse rien de changé.
        if (api && typeof Sessions.checkSelectedFields === "function") {
            const invalid = String(Sessions.checkSelectedFields(siteField.text, dateField.text) || "")
            if (invalid.length > 0) {
                root.renameError = invalid
                return false
            }
        }
        let ok = api && name === Sessions.selectedName
        if (!ok && api && typeof Sessions.renameSelected === "function")
            ok = Sessions.renameSelected(name) === true
        if (!ok) {
            root.renameError = qsTr("Renommage refusé : essayez un autre nom.")
            return false
        }
        if (api && typeof Sessions.saveSelectedFields === "function") {
            const refusal = String(Sessions.saveSelectedFields(siteField.text, dateField.text, notesField.text) || "")
            if (refusal.length > 0) {
                root.renameError = refusal
                return false
            }
        }
        root.fadeEdit = false
        root.editingName = false
        root.renameError = ""
        return true
    }

    function cancelRename() {
        root.fadeEdit = false
        root.renameError = ""
        root.editingName = false
    }

    function runNext() {
        if (api && typeof Sessions.runNextStep === "function")
            Sessions.runNextStep()
    }

    // Changer de page seulement si la session a bien changé de contexte :
    // un refus (calcul en cours, vidéo absente) est dit par un message et
    // l'écran reste où il est (cas terrain 18).
    // `number` : la calibration ouverte (D17), la 1 par défaut.
    function openCalibration(page, number) {
        const n = Number(number) > 0 ? Number(number) : 1
        if (api && typeof Sessions.activateCalibrationNumber === "function") {
            if (Sessions.activateCalibrationNumber(n) === false)
                return
        } else if (api && typeof Sessions.activateCalibration === "function"
                   && Sessions.activateCalibration() === false) {
            return
        }
        App.currentPage = page
    }

    function askRemoveCalibration(item) {
        confirm.ask({
            title: qsTr("Retirer la %1 ?").arg(String(item.label || "").toLowerCase()),
            text: qsTr("Aucune prise ne la suit. Elle quitte la session ; ses fichiers restent sur le disque."),
            keep: qsTr("Les autres calibrations et les prises ne changent pas."),
            action: qsTr("Retirer la calibration"),
            destructive: true
        }, function() { Sessions.removeCalibration(Number(item.number)) })
    }

    // La vérification des vidéos (D15) peut prendre un instant, hors du fil
    // de l'interface : la ligne dit « Vérification de la vidéo… » et la page
    // change toute seule à la fin, ou un message dit pourquoi elle ne s'ouvre pas.
    function openTake(take, page) {
        if (api && typeof Sessions.openTakeOnPage === "function") {
            Sessions.openTakeOnPage(take.pairId, page)
            return
        }
        if (api && typeof Sessions.activateTake === "function"
                && Sessions.activateTake(take.pairId) === false)
            return
        App.currentPage = page
    }
    readonly property string checkingPairId: api && Sessions.checkingPairId ? String(Sessions.checkingPairId) : ""

    // ── Confirmations (lot B) ────────────────────────────────────────────
    readonly property string sessionName: api && Sessions.selectedName ? String(Sessions.selectedName) : ""
    // Terminée ou exportée : « Rouvrir la session » remplace « Marquer terminée ».
    readonly property bool sessionClosed: api && (Sessions.selectedIsClosed === true
        || Sessions.selectedStatus === "done" || Sessions.selectedStatus === "exported")

    // « la Prise 2 », ou « la prise » quand elle n'a pas de nom : le titre
    // ne dit jamais « la la prise ».
    function takeWord(take) {
        return take && take.label ? qsTr("la %1").arg(String(take.label)) : qsTr("la prise")
    }

    // Un seul mot pour ce qu'une prise porte : des poissons (lot Y3 ; l'écran
    // disait « 2 mesures · 3 observations » pour trois poissons dont deux
    // mesurés). Un poisson mesuré est un poisson : on ne compte pas deux fois.
    function fishCount(take) {
        return take ? Math.max(Number(take.observationCount) || 0, Number(take.measurementCount) || 0) : 0
    }
    function fishText(n) {
        return root.plural(n, qsTr("poisson"), qsTr("poissons"))
    }
    function measuresText(take) {
        const n = root.fishCount(take)
        return n > 0 ? root.fishText(n) : ""
    }

    // Règles des gestes d'une session, lues par le menu « … » de l'en-tête et
    // par le menu du clic droit sur sa carte.
    readonly property bool canOpenVideoFolder: api && !!Sessions.selectedLeftPath && Sessions.selectedLeftPath.length > 0
    readonly property string noVideoFolderReason: qsTr("Aucune vidéo attachée à cette session.")
    readonly property bool canDeleteSession: root.takes.length === 0 && root.calib.hasVideos !== true
    readonly property string keepSessionReason: qsTr("Elle contient des vidéos : marquez-la terminée plutôt que de la supprimer.")

    // Choisir la session d'une carte ; faux si le choix est refusé (un
    // poisson attend d'être enregistré, par exemple).
    function chooseCard(sourceIndex) {
        if (!root.api)
            return false
        // Une carte ouvre sa session, même depuis le bilan de plusieurs sessions.
        if (root.multiBilan)
            Sessions.closeMultiReport()
        Sessions.selectSession(sourceIndex)
        return Sessions.selectedRow === sourceIndex
    }

    // Page Mesure (`app_controller.PAGE_MEASURE`, comme `NoticeHost.measurePage`).
    readonly property int measurePage: 4

    function askDeleteSession() {
        confirm.ask({
            title: qsTr("Supprimer la session « %1 » ?").arg(root.sessionName),
            text: qsTr("La session est retirée de la liste. Elle n'a ni vidéo ni mesure : rien d'autre n'est effacé."),
            keep: qsTr("Les fichiers sur le disque ne sont pas touchés."),
            action: qsTr("Supprimer la session"),
            destructive: true
        }, function() { Sessions.deleteSelectedSession() })
    }

    function askMarkDone() {
        confirm.ask({
            title: qsTr("Marquer « %1 » terminée ?").arg(root.sessionName),
            text: qsTr("La session passe dans « Terminées ». Ses prises, ses mesures et sa calibration restent telles quelles."),
            keep: qsTr("Vous pourrez la rouvrir depuis ce même menu, « Rouvrir la session »."),
            action: qsTr("Marquer terminée"),
            destructive: false
        }, function() { Sessions.setSelectedStatus("done") })
    }

    // Lot S : la croix de la ligne. Une prise qui porte des mesures ou des
    // observations ne se retire pas : le refus dit pourquoi et quoi faire.
    // Dernier refus dit à l'écran (lu aussi par les essais).
    property string removeRefusal: ""
    function removeTake(take) {
        if (!take)
            return
        root.removeRefusal = ""
        const n = root.fishCount(take)
        if (n > 0) {
            const label = root.takeWord(take)
            // Le menu « … » ne propose de déplacer que s'il existe une autre
            // session : sans cible, la phrase s'arrête au refus.
            root.removeRefusal = (root.moveTargets.length > 0
                ? qsTr("%1 porte déjà %2 : elle ne peut pas être retirée. Déplacez-la vers une autre session (menu « … » de la ligne).")
                : qsTr("%1 porte déjà %2 : elle ne peut pas être retirée."))
                .arg(label.charAt(0).toUpperCase() + label.slice(1)).arg(root.measuresText(take))
            if (typeof App !== "undefined" && App !== null && typeof App.notify === "function")
                App.notify("warning", root.removeRefusal, "")
            return
        }
        root.askDetach(take)
    }

    function askDetach(take) {
        const label = root.takeWord(take)
        confirm.ask({
            title: qsTr("Retirer %1 de la session ?").arg(label),
            text: qsTr("La prise et sa synchronisation sont retirées de la session. Ses vidéos restent sur le disque. Elle n'a aucune mesure."),
            keep: qsTr("Les autres prises et la calibration de « %1 » ne changent pas.").arg(root.sessionName),
            action: qsTr("Retirer la prise"),
            destructive: true
        }, function() {
            if (root.api && typeof Sessions.detachTake === "function")
                Sessions.detachTake(take.pairId)
        })
    }

    function askMove(take, index, target) {
        const label = root.takeWord(take)
        const measures = root.measuresText(take)
        confirm.ask({
            title: qsTr("Déplacer %1 vers « %2 » ?").arg(label).arg(target.name),
            text: measures.length > 0
                ? qsTr("La prise, sa synchronisation et ses %1 passent dans « %2 ». En Mesure, elle utilisera la calibration de « %2 ».").arg(measures).arg(target.name)
                : qsTr("La prise et sa synchronisation passent dans « %1 ». En Mesure, elle utilisera la calibration de « %1 ».").arg(target.name),
            keep: qsTr("Ses vidéos restent où elles sont sur le disque. « %1 » garde sa calibration et ses autres prises.").arg(root.sessionName),
            action: qsTr("Déplacer la prise"),
            destructive: false
        }, function() { Sessions.movePairTo(index, target.session_id) })
    }

    function askCopyCalibration(source) {
        const preview = root.api && typeof Sessions.calibrationChangePreview === "function"
            ? Sessions.calibrationChangePreview(source.session_id) : null
        confirm.ask({
            title: preview && preview.title ? preview.title
                : qsTr("Reprendre la calibration de « %1 » ?").arg(source.name),
            text: preview && preview.text ? preview.text
                : qsTr("« %1 » prendra la calibration de « %2 ».").arg(root.sessionName).arg(source.name),
            keep: preview && preview.keep ? preview.keep
                : qsTr("Les vidéos et les synchronisations ne changent pas."),
            action: qsTr("Reprendre la calibration"),
            destructive: false
        }, function() {
            if (root.api && typeof Sessions.copyCalibrationFrom === "function")
                Sessions.copyCalibrationFrom(source.session_id)
        })
    }

    // Lot S2 : une seule entrée pour avoir une calibration de plus. La
    // fenêtre propose les deux sources : les vidéos d'une mire (fenêtre
    // Importer, `importMode` : « newCalib ») et la calibration d'une autre session.
    function openAddCalibration(anchor, importMode, alignRight) {
        // Lot S4 : sans autre session calibrée à reprendre, le menu n'avait
        // qu'une ligne (« Importer une mire ») : le lien l'ouvre directement.
        if (String(importMode || "").length > 0 && copyCalibMenu.targets.length === 0) {
            addTakesDialog.openImport(root.sessionName, String(importMode))
            return
        }
        copyCalibMenu.importMode = String(importMode || "")
        // Sans ancre (menu « … » d'une calibration) : à la place de ce menu.
        if (anchor)
            root.placePopup(copyCalibMenu, anchor, alignRight === true)
        copyCalibMenu.open()
    }

    function openAddTakes() {
        addTakesDialog.openFor(api ? Sessions.selectedName : "")
    }

    // Les vidéos de la mire se choisissent ici, dans la même fenêtre que les
    // vidéos du site, en mode « mire » (une paire).
    function openMire() {
        if (api && typeof Sessions.proposeMirePair === "function")
            addTakesDialog.openFor(Sessions.selectedName, "mire", "", "")
        else
            root.openCalibration(2)
    }

    function goToExport() {
        if (typeof Data !== "undefined" && Data)
            Data.subTab = 0
        App.currentPage = 5
    }

    function placePopup(popup, anchor, alignRight) {
        const pos = anchor.mapToItem(root, 0, anchor.height + Theme.s1)
        const x = alignRight ? pos.x + anchor.width - popup.width : pos.x
        popup.x = Math.max(Theme.s2, Math.min(x, root.width - popup.width - Theme.s2))
        popup.y = Math.min(pos.y, root.height - popup.implicitHeight - Theme.s2)
    }

    onSelectedIdChanged: cancelRename()

    // Vignettes des prises affichées : décodées hors du fil de l'interface,
    // elles arrivent ensuite par `selectedTakes` (champ `thumbnailUrl`).
    function requestThumbnails() {
        if (api && takes.length > 0 && typeof Sessions.requestThumbnails === "function")
            Sessions.requestThumbnails()
    }
    onTakesChanged: requestThumbnails()

    Connections {
        target: root.api ? Sessions : null
        ignoreUnknownSignals: true
        function onAddTakesRequested() {
            if (root.visible && root.hasSelection)
                root.openAddTakes()
        }
        // Un import demandé ailleurs sans session ouverte : on en crée une.
        function onNewSessionRequested() {
            if (root.visible)
                newSessionDialog.open()
        }
        // Une autre page demande la fenêtre : la mire, ou des vidéos du site
        // déjà choisies (une paire chargée dans Mesure, par exemple).
        function onVideoPickerRequested(mode, left, right) {
            if (!root.visible || !root.hasSelection)
                return
            if (mode === "mire" || String(left).length > 0 || String(right).length > 0)
                addTakesDialog.openFor(Sessions.selectedName, mode, left, right)
        }
        // Vidéos déposées sur la fenêtre : la fenêtre Importer préremplie.
        function onImportFilesRequested(lefts, rights) {
            if (root.visible && root.hasSelection)
                addTakesDialog.openFiles(Sessions.selectedName, lefts, rights)
        }
        // « Importer… » demandé ailleurs pendant que cette page est affichée.
        function onImportRequested(mode) {
            if (root.visible && root.hasSelection)
                addTakesDialog.openImport(Sessions.selectedName, mode)
        }
    }


    // Le champ suit une recherche effacée ailleurs (« Tout effacer »).
    Connections {
        target: root.listApi
        ignoreUnknownSignals: true
        function onChanged() {
            if (searchField.text !== root.listSearch)
                searchField.text = root.listSearch
        }
    }

    // ── Briques locales ──────────────────────────────────────────────────

    // Pastille d'état : mot + icône + couleur.
    component StatusPill: Rectangle {
        id: pill
        property string word: ""
        property string icon: "check"
        property color fg: Theme.ok
        property color bg: Theme.okSoft
        property bool filled: false
        property bool outlined: false
        property int textSize: root.fzMeta
        // Largeur maximale (colonne étroite) : le mot est alors coupé ; -1 = libre.
        property real maxWidth: -1
        implicitHeight: 32
        height: Math.max(implicitHeight, pillText.height + Theme.s2 * 2)
        implicitWidth: pillRow.implicitWidth + Theme.s3 * 2
        radius: 16
        color: pill.bg
        border.width: pill.outlined ? 1 : 0
        border.color: pill.fg
        Row {
            id: pillRow
            anchors.verticalCenter: parent.verticalCenter
            x: Theme.s3
            spacing: Theme.s2
            SessionBar.Glyph {
                id: pillGlyph
                anchors.verticalCenter: parent.verticalCenter
                width: 16
                height: 16
                name: pill.icon
                filled: pill.filled
                weight: pill.filled ? 1.4 : 2
                tint: pill.fg
            }
            Text {
                id: pillText
                anchors.verticalCenter: parent.verticalCenter
                width: pill.maxWidth < 0 ? implicitWidth
                    : Math.min(implicitWidth, Math.max(0, pill.maxWidth
                        - (pillGlyph.visible ? 16 + Theme.s2 : 0) - Theme.s3 * 2))
                elide: Text.ElideRight
                text: pill.word
                font.family: Theme.fontFamily
                font.pixelSize: pill.textSize
                font.weight: Font.Medium
                color: pill.fg
            }
        }
    }

    // Numéro et titre d'un bloc.
    component BlockTitle: RowLayout {
        id: bt
        property int number: 1
        property string title: ""
        spacing: Theme.s4
        Rectangle {
            Layout.preferredWidth: root.fz(40, 44)
            Layout.preferredHeight: Layout.preferredWidth
            radius: Layout.preferredWidth / 2
            color: "transparent"
            border.width: 2
            border.color: Theme.accent
            Text {
                anchors.centerIn: parent
                text: bt.number
                font.family: Theme.fontFamily
                font.pixelSize: root.fz(18, 20)
                font.weight: Font.DemiBold
                color: Theme.accentText
            }
        }
        Text {
            text: bt.title
            font.family: Theme.fontFamily
            font.pixelSize: root.fzBlock
            font.weight: Font.DemiBold
            color: Theme.text
        }
    }

    // Icônes de la liste absentes de `SessionBar.Glyph`, dans le même trait
    // (24 px, extrémités rondes) ; les autres noms lui sont passés.
    component ListGlyph: Item {
        id: lg
        property string name: "search"
        property color tint: Theme.textMuted
        property real weight: 1.8
        readonly property var extra: ({
            "search": "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 1 0 0-13zM15.4 15.4 20 20",
            "sort": "M7.5 5v14m-3.5-3.5 3.5 3.5 3.5-3.5M16.5 19V5M13 8.5 16.5 5 20 8.5",
            "calendar": "M4 6.5h16V20H4zM4 10.5h16M8.5 4v4M15.5 4v4",
            "pin": "M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11zM12 7.8a2.2 2.2 0 1 0 0 4.4 2.2 2.2 0 1 0 0-4.4z",
            "grid": "M4 4h16v16H4zM4 12h16M12 4v16",
            "ruler": "M3 15.5 15.5 3 21 8.5 8.5 21zM7 11.5l2 2M10 8.5l2 2M13 5.5l2 2"
        })
        readonly property bool own: lg.extra[lg.name] !== undefined
        implicitWidth: 20
        implicitHeight: 20
        SessionBar.Glyph {
            anchors.fill: parent
            visible: !lg.own
            name: lg.own ? "check" : lg.name
            tint: lg.tint
            weight: lg.weight
        }
        Image {
            anchors.fill: parent
            visible: lg.own
            smooth: true
            sourceSize.width: Math.max(1, Math.round(lg.width * 2))
            sourceSize.height: Math.max(1, Math.round(lg.height * 2))
            source: lg.own ? "data:image/svg+xml," + encodeURIComponent(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="'
                + lg.extra[lg.name] + '" fill="none" stroke="' + lg.tint + '" stroke-width="'
                + lg.weight + '" stroke-linecap="round" stroke-linejoin="round"/></svg>') : ""
        }
    }

    // Puce de filtre : une icône, une infobulle, un état actif franc.
    component FilterChip: Rectangle {
        id: chip
        property string icon: ""
        property string tip: ""
        property bool active: false
        signal toggled()
        width: root.fz(34, 40)
        height: width
        radius: Theme.radiusSm
        color: chip.active ? Theme.accentSoft
                           : (chipMa.containsMouse ? Theme.surfaceHover : "transparent")
        border.width: 1
        border.color: chip.active ? Theme.accent : Theme.border2
        scale: chipMa.pressed ? 0.95 : 1
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        Accessible.role: Accessible.Button
        Accessible.name: chip.tip
        Accessible.checkable: true
        Accessible.checked: chip.active
        ListGlyph {
            anchors.centerIn: parent
            width: 18
            height: 18
            name: chip.icon
            weight: chip.active ? 2 : 1.8
            tint: chip.active ? Theme.accentText : Theme.textMuted
        }
        MouseArea {
            id: chipMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: chip.toggled()
        }
        AppToolTip {
            delay: 400
            visible: chipMa.containsMouse && chip.tip.length > 0
            text: chip.tip
        }
    }

    // Ligne d'un menu à choix unique : une coche devant le choix courant.
    component ChoiceRow: Rectangle {
        id: cr
        property string text: ""
        property bool checked: false
        signal triggered()
        Layout.fillWidth: true
        implicitWidth: 260
        implicitHeight: 40
        radius: Theme.radiusSm
        color: crMa.containsMouse ? Theme.surfaceHover : "transparent"
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        SessionBar.Glyph {
            x: Theme.s3
            anchors.verticalCenter: parent.verticalCenter
            width: 18
            height: 18
            visible: cr.checked
            name: "check"
            weight: 2
            tint: Theme.accentText
        }
        Text {
            x: Theme.s3 + 18 + Theme.s3
            width: parent.width - x - Theme.s3
            anchors.verticalCenter: parent.verticalCenter
            text: cr.text
            elide: Text.ElideRight
            font.family: Theme.fontFamily
            font.pixelSize: Theme.sz(15)
            font.weight: cr.checked ? Font.DemiBold : Font.Normal
            color: Theme.text
        }
        MouseArea {
            id: crMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: cr.triggered()
        }
    }

    // Bandeau ambre « vidéos introuvables » : ce qui manque, et le geste qui
    // répare tout d'un coup. Pendant la recherche, il montre l'avancement.
    component MissingBanner: Rectangle {
        id: mb
        property string message: ""
        // Le bouton est plein quand relier est l'étape suivante de la session.
        property bool primary: false
        signal relink()
        Layout.fillWidth: true
        implicitHeight: Math.max(root.controlH, mbCol.implicitHeight) + Theme.s3 * 2
        radius: Theme.radiusSm
        color: Theme.warnSoft
        border.color: Theme.warn
        border.width: 1
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Theme.s4
            anchors.rightMargin: Theme.s3
            spacing: Theme.s3
            SessionBar.Glyph {
                Layout.preferredWidth: 22
                Layout.preferredHeight: 22
                Layout.alignment: Qt.AlignVCenter
                name: "warning"
                weight: 2
                tint: Theme.warn
            }
            ColumnLayout {
                id: mbCol
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                spacing: Theme.s2
                Text {
                    objectName: "missingBannerText"
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: root.relinkBusy && root.api && Sessions.relinkProgressText
                        ? String(Sessions.relinkProgressText) : mb.message
                    font.family: Theme.fontFamily
                    font.pixelSize: root.fzBody
                    font.weight: Font.Medium
                    color: Theme.warn
                }
                Rectangle {
                    objectName: "relinkProgressTrack"
                    visible: root.relinkBusy
                    Layout.fillWidth: true
                    Layout.maximumWidth: 420
                    implicitHeight: 4
                    radius: 2
                    color: Theme.border2
                    Rectangle {
                        height: parent.height
                        radius: 2
                        color: Theme.warn
                        width: Math.round(parent.width * (root.api ? Number(Sessions.relinkProgress) || 0 : 0))
                        Behavior on width { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                    }
                }
            }
            SessionBar.OutlineButton {
                objectName: "relinkFolderButton"
                Layout.alignment: Qt.AlignVCenter
                implicitHeight: root.controlH
                textSize: root.fzBody
                icon: "folder"
                solid: mb.primary
                text: qsTr("Indiquer le dossier des vidéos")
                requires: !root.relinkBusy
                disabledReason: qsTr("Recherche des vidéos en cours")
                onClicked: mb.relink()
            }
        }
    }

    // Habillage commun des menus de la page.
    component PopMenu: Popup {
        parent: root
        padding: Theme.s2
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        enter: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 180; easing.type: Easing.OutCubic }
                NumberAnimation { property: "scale"; from: 0.98; to: 1; duration: 180; easing.type: Easing.OutCubic }
            }
        }
        background: Rectangle { color: Theme.elevated; radius: Theme.radius; border.color: Theme.border2 }
    }

    // Mire dessinée au trait : 7 × 5 cases, marqueurs dans les cases claires.
    component MireArt: Canvas {
        id: art
        property color line: Theme.textMuted
        property color shade: Theme.border2
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onLineChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            const cols = 7, rows = 5
            const cell = Math.floor(Math.min((width - 16) / (cols + 0.7), (height - 16) / (rows + 0.7)))
            if (cell <= 0)
                return
            const w = cell * cols, h = cell * rows
            const x0 = Math.round((width - w) / 2) + 0.5, y0 = Math.round((height - h) / 2) + 0.5
            ctx.lineWidth = 1.5
            ctx.strokeStyle = "" + art.line
            ctx.fillStyle = "" + art.shade
            for (let r = 0; r < rows; ++r)
                for (let c = 0; c < cols; ++c)
                    if ((r + c) % 2 === 0)
                        ctx.fillRect(x0 + c * cell, y0 + r * cell, cell, cell)
            ctx.strokeRect(x0, y0, w, h)
            ctx.beginPath()
            for (let c2 = 1; c2 < cols; ++c2) {
                ctx.moveTo(x0 + c2 * cell, y0)
                ctx.lineTo(x0 + c2 * cell, y0 + h)
            }
            for (let r2 = 1; r2 < rows; ++r2) {
                ctx.moveTo(x0, y0 + r2 * cell)
                ctx.lineTo(x0 + w, y0 + r2 * cell)
            }
            ctx.stroke()
            ctx.lineWidth = 1
            for (let r3 = 0; r3 < rows; ++r3)
                for (let c3 = 0; c3 < cols; ++c3)
                    if ((r3 + c3) % 2 === 1)
                        ctx.strokeRect(x0 + c3 * cell + cell * 0.3, y0 + r3 * cell + cell * 0.3, cell * 0.4, cell * 0.4)
            ctx.lineWidth = 1.5
            const pad = Math.round(cell * 0.35)
            ctx.strokeRect(x0 - pad, y0 - pad, w + 2 * pad, h + 2 * pad)
        }
    }

    // ── Composition ──────────────────────────────────────────────────────
    Item {
        id: page
        anchors.fill: parent
        opacity: 0
        transform: Translate { id: pageShift; y: 8 }

        ParallelAnimation {
            id: arrival
            NumberAnimation { target: page; property: "opacity"; from: 0; to: 1; duration: 240; easing.type: Easing.OutCubic }
            NumberAnimation { target: pageShift; property: "y"; from: 8; to: 0; duration: 240; easing.type: Easing.OutCubic }
        }

        RowLayout {
            anchors.fill: parent
            spacing: 0

            // ── Liste des sessions ───────────────────────────────────────
            ColumnLayout {
                Layout.preferredWidth: root.listWidth
                Layout.maximumWidth: root.listWidth
                Layout.fillHeight: true
                Layout.leftMargin: Theme.s2
                Layout.rightMargin: Theme.s6
                Layout.topMargin: Theme.s2
                spacing: Theme.s4

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s3
                    SessionBar.Glyph {
                        Layout.preferredWidth: 24
                        Layout.preferredHeight: 24
                        name: "folder"
                        tint: Theme.accentText
                    }
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Sessions de terrain")
                        elide: Text.ElideRight
                        font.family: Theme.fontFamily
                        font.pixelSize: root.fzBlock
                        font.weight: Font.DemiBold
                        color: Theme.text
                    }
                }

                SessionBar.OutlineButton {
                    objectName: "newSessionButton"
                    Layout.fillWidth: true
                    big: true
                    implicitHeight: root.fz(44, 52)
                    textSize: root.fzLead
                    icon: "plus"
                    text: qsTr("Nouvelle session")
                    requires: root.api && Sessions.dbAvailable !== false
                    disabledReason: qsTr("Base d'annotations indisponible : vérifiez l'installation de annotations.")
                    tooltipText: qsTr("Prépare une sortie : lieu, date, notes. Les vidéos s'ajoutent ensuite.")
                    onClicked: newSessionDialog.open()
                }

                // Recherche et tri
                RowLayout {
                    objectName: "sessionListTools"
                    visible: root.hasListApi && root.totalSessions > 0
                    Layout.fillWidth: true
                    spacing: Theme.s2

                    AppTextField {
                        id: searchField
                        objectName: "sessionSearchField"
                        Layout.fillWidth: true
                        implicitHeight: root.controlH
                        leftPadding: Theme.s3 + 18 + Theme.s2
                        rightPadding: searchClear.visible ? root.controlH : Theme.s3
                        font.pixelSize: root.fzBody
                        placeholderText: qsTr("Rechercher")
                        text: root.listSearch
                        Accessible.name: qsTr("Rechercher une session")
                        onTextEdited: if (root.hasListApi) root.listApi.search = text
                        // Échap vide la recherche ; déjà vide, il rend le clavier.
                        Keys.onEscapePressed: {
                            if (text.length > 0 && root.hasListApi)
                                root.listApi.clearSearch()
                            else
                                searchField.focus = false
                        }
                        ListGlyph {
                            x: Theme.s3
                            anchors.verticalCenter: parent.verticalCenter
                            width: 18
                            height: 18
                            name: "search"
                            tint: searchField.activeFocus ? Theme.accentText : Theme.textMuted
                        }
                        Rectangle {
                            id: searchClear
                            objectName: "sessionSearchClear"
                            visible: searchField.text.length > 0
                            anchors.right: parent.right
                            anchors.rightMargin: Theme.s1
                            anchors.verticalCenter: parent.verticalCenter
                            width: root.controlH - Theme.s2
                            height: width
                            radius: Theme.radiusSm
                            color: searchClearMa.containsMouse ? Theme.surfaceHover : "transparent"
                            SessionBar.Glyph {
                                anchors.centerIn: parent
                                width: 16
                                height: 16
                                name: "close"
                                tint: Theme.textMuted
                            }
                            MouseArea {
                                id: searchClearMa
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    root.listApi.clearSearch()
                                    searchField.forceActiveFocus()
                                }
                            }
                            AppToolTip {
                                delay: 400
                                visible: searchClearMa.containsMouse
                                text: qsTr("Effacer la recherche (Échap)")
                            }
                        }
                    }

                    FilterChip {
                        id: sortButton
                        objectName: "sessionSortButton"
                        width: root.controlH
                        icon: "sort"
                        tip: root.sortTip()
                        active: sortMenu.opened
                        onToggled: {
                            root.placePopup(sortMenu, sortButton, true)
                            sortMenu.open()
                        }
                    }
                }

                // Filtres : une icône chacun, combinables.
                Flow {
                    objectName: "sessionFilters"
                    visible: root.hasListApi && root.totalSessions > 1
                    Layout.fillWidth: true
                    Layout.topMargin: -Theme.s2
                    spacing: Theme.s1

                    FilterChip {
                        objectName: "filterStatusActive"
                        icon: "play"
                        tip: qsTr("En cours")
                        active: root.statusFiltered("active")
                        onToggled: root.listApi.toggleStatus("active")
                    }
                    FilterChip {
                        objectName: "filterStatusPlanned"
                        icon: "clock"
                        tip: qsTr("À venir")
                        active: root.statusFiltered("planned")
                        onToggled: root.listApi.toggleStatus("planned")
                    }
                    FilterChip {
                        objectName: "filterStatusDone"
                        icon: "check"
                        tip: qsTr("Terminées")
                        active: root.statusFiltered("done")
                        onToggled: root.listApi.toggleStatus("done")
                    }
                    FilterChip {
                        objectName: "filterMissing"
                        icon: "warning"
                        tip: qsTr("Vidéos introuvables")
                        active: root.hasListApi && root.listApi.missingOnly === true
                        onToggled: root.listApi.missingOnly = !root.listApi.missingOnly
                    }
                    FilterChip {
                        objectName: "filterUncalibrated"
                        icon: "grid"
                        tip: qsTr("Non calibrées")
                        active: root.hasListApi && root.listApi.uncalibratedOnly === true
                        onToggled: root.listApi.uncalibratedOnly = !root.listApi.uncalibratedOnly
                    }
                    FilterChip {
                        objectName: "filterToMeasure"
                        icon: "ruler"
                        tip: qsTr("Reste à mesurer")
                        active: root.hasListApi && root.listApi.toMeasureOnly === true
                        onToggled: root.listApi.toMeasureOnly = !root.listApi.toMeasureOnly
                    }
                    FilterChip {
                        id: siteChip
                        objectName: "filterSite"
                        icon: "pin"
                        tip: root.hasListApi && String(root.listApi.site || "").length > 0
                            ? qsTr("Lieu : %1").arg(root.listApi.site) : qsTr("Lieu")
                        active: root.hasListApi && String(root.listApi.site || "").length > 0
                        onToggled: {
                            root.placePopup(siteMenu, siteChip, false)
                            siteMenu.open()
                        }
                    }
                    FilterChip {
                        id: periodChip
                        objectName: "filterPeriod"
                        icon: "calendar"
                        tip: root.periodTip()
                        active: root.hasListApi && String(root.listApi.period || "").length > 0
                        onToggled: {
                            root.placePopup(periodMenu, periodChip, false)
                            periodMenu.open()
                        }
                    }
                }

                // Compteur, et « Tout effacer » dès qu'un filtre est posé.
                RowLayout {
                    visible: root.hasListApi && root.totalSessions > 0
                    Layout.fillWidth: true
                    Layout.topMargin: -Theme.s2
                    Layout.preferredHeight: root.fz(28, 32)
                    spacing: Theme.s2
                    Text {
                        objectName: "sessionCounter"
                        Layout.fillWidth: true
                        text: root.hasListApi ? String(root.listApi.counterText || "") : ""
                        elide: Text.ElideRight
                        font.family: Theme.fontFamily
                        font.pixelSize: root.fzMeta
                        font.features: { "tnum": 1 }
                        color: Theme.textMuted
                    }
                    SessionBar.LinkButton {
                        objectName: "clearFiltersButton"
                        visible: root.listFilterActive
                        implicitHeight: root.fz(28, 32)
                        textSize: root.fzMeta
                        text: qsTr("Tout effacer")
                        onClicked: root.clearAllFilters()
                    }
                }

                // Plusieurs sessions : les cochées, sinon celles du filtre. Leur
                // bilan additionné (D18) et leur export groupé, sur deux lignes
                // (à 1366 px, une seule coupait le texte).
                Rectangle {
                    objectName: "multiExportBar"
                    visible: root.exportIds.length >= 2
                    Layout.fillWidth: true
                    Layout.topMargin: -Theme.s2
                    implicitHeight: multiCol.implicitHeight + Theme.s2 * 2
                    radius: Theme.radiusSm
                    color: Theme.accentSoft
                    border.color: Theme.accent
                    ColumnLayout {
                        id: multiCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.leftMargin: Theme.s3
                        anchors.rightMargin: Theme.s1
                        spacing: 0
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s2
                            Text {
                                objectName: "multiExportText"
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                text: root.exportScope === "checked"
                                    ? qsTr("%1 sessions cochées").arg(root.exportIds.length)
                                    : qsTr("%1 sessions du filtre").arg(root.exportIds.length)
                                font.family: Theme.fontFamily
                                font.pixelSize: root.fzMeta
                                font.weight: Font.Medium
                                color: Theme.text
                            }
                            SessionBar.LinkButton {
                                objectName: "multiExportClear"
                                visible: root.exportScope === "checked"
                                icon: "close"
                                textSize: root.fzMeta
                                onClicked: root.listApi.clearChecked()
                            }
                        }
                        Flow {
                            Layout.fillWidth: true
                            Layout.leftMargin: -Theme.s2
                            spacing: 0
                            SessionBar.LinkButton {
                                objectName: "multiReportButton"
                                icon: "chart"
                                textSize: root.fzMeta
                                text: qsTr("Bilan de ces sessions")
                                onClicked: if (root.api) Sessions.openMultiReport(root.exportIds)
                            }
                            SessionBar.LinkButton {
                                objectName: "multiExportButton"
                                icon: "download"
                                textSize: root.fzMeta
                                text: qsTr("Exporter ces sessions")
                                onClicked: {
                                    multiExportLoader.active = true
                                    multiExportLoader.item.openFor(root.exportIds)
                                }
                            }
                        }
                    }
                }

                Text {
                    Layout.fillWidth: true
                    visible: root.totalSessions === 0
                    wrapMode: Text.WordWrap
                    text: qsTr("Aucune session pour l'instant. Créez la première avec « Nouvelle session ».")
                    font.family: Theme.fontFamily
                    font.pixelSize: root.fz(15, 15)
                    color: Theme.textMuted
                }

                // Rien ne correspond : un état dit, et le geste pour en sortir.
                ColumnLayout {
                    objectName: "sessionListEmpty"
                    visible: root.totalSessions > 0 && root.shownSessions === 0
                    Layout.fillWidth: true
                    Layout.topMargin: Theme.s4
                    spacing: Theme.s1
                    Text {
                        objectName: "sessionListEmptyText"
                        Layout.alignment: Qt.AlignHCenter
                        text: qsTr("0 session")
                        font.family: Theme.fontFamily
                        font.pixelSize: root.fzLead
                        font.weight: Font.DemiBold
                        color: Theme.text
                    }
                    SessionBar.LinkButton {
                        objectName: "sessionListEmptyClearSearch"
                        Layout.alignment: Qt.AlignHCenter
                        visible: root.listSearch.length > 0
                        textSize: root.fzBody
                        text: qsTr("Effacer la recherche")
                        onClicked: {
                            root.listApi.clearSearch()
                            searchField.forceActiveFocus()
                        }
                    }
                    SessionBar.LinkButton {
                        objectName: "sessionListEmptyClearAll"
                        Layout.alignment: Qt.AlignHCenter
                        visible: root.listSearch.length === 0 && root.listFilterActive
                        textSize: root.fzBody
                        text: qsTr("Tout effacer")
                        onClicked: root.clearAllFilters()
                    }
                }

                ListView {
                    id: listFlick
                    objectName: "sessionList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: Theme.s2
                    model: root.listModel
                    cacheBuffer: 480
                    boundsBehavior: Flickable.StopAtBounds
                    // Une liste plus haute que sa place montre sa barre : un
                    // message en bas (`NoticeHost`, place retirée aux pages)
                    // ou un écran de 1366 px ne cachent jamais une carte sans
                    // le dire (revue du 07/12/2026 : 3e carte masquée).
                    ScrollBar.vertical: ScrollBar {
                        objectName: "sessionListScrollBar"
                        policy: listFlick.contentHeight > listFlick.height + 1
                                ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
                    }
                    // La session ouverte reste en vue quand la liste rétrécit
                    // (message en bas, fenêtre plus basse) ou qu'on en choisit une.
                    function keepSelectedInView() {
                        if (!root.api || count <= 0)
                            return
                        const row = root.hasListApi && typeof root.listApi.viewRowOf === "function"
                            ? root.listApi.viewRowOf(Sessions.selectedRow) : Sessions.selectedRow
                        if (row >= 0 && row < count)
                            positionViewAtIndex(row, ListView.Contain)
                    }
                    onHeightChanged: keepSelectedInView()
                    Connections {
                        target: root.api ? Sessions : null
                        ignoreUnknownSignals: true
                        function onSelectedChanged() { Qt.callLater(listFlick.keepSelectedInView) }
                    }

                    section.property: root.listGrouped ? (root.hasListApi ? "group" : "status") : ""
                    section.criteria: ViewSection.FullString
                    section.delegate: Item {
                        id: groupHead
                        required property string section
                        width: ListView.view ? ListView.view.width : 0
                        height: groupTitle.implicitHeight + Theme.s3
                        Text {
                            id: groupTitle
                            objectName: "sessionGroupTitle"
                            anchors.bottom: parent.bottom
                            text: root.groupTitle(groupHead.section)
                            font.family: Theme.fontFamily
                            font.pixelSize: root.fzBody
                            font.weight: Font.DemiBold
                            color: Theme.textMuted
                        }
                    }

                    delegate: Rectangle {
                        id: card
                        objectName: "sessionCard"
                        required property var model
                        required property int index
                        // Rang de la session pour `Sessions.selectSession`.
                        readonly property int sourceIndex: card.model.sourceIndex !== undefined
                                                           ? card.model.sourceIndex : card.index
                        readonly property bool selected: root.api && Sessions.selectedRow === card.sourceIndex
                        readonly property var info: root.statusInfo(card.model.status, card.model.statusLabel)
                        width: ListView.view ? ListView.view.width : 0
                        implicitHeight: cardCol.implicitHeight + Theme.s4 * 2
                        height: implicitHeight
                        radius: Theme.radius
                        color: card.selected ? Theme.accentSoft
                                             : (cardMa.containsMouse ? Theme.surfaceHover : Theme.panel)
                        border.width: 1
                        border.color: card.selected ? Theme.accent : Theme.border2
                        scale: cardMa.pressed ? 0.97 : 1
                        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                        Behavior on border.color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }

                        ColumnLayout {
                            id: cardCol
                            // Au-dessus de la zone cliquable de la carte : la case
                            // se coche sans ouvrir la session (jeu du 07/12) ; les
                            // textes laissent passer le clic jusqu'à la carte.
                            z: 1
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: Theme.s4
                            spacing: Theme.s1

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.s2
                                // Case à cocher : sessions exportées ensemble.
                                Rectangle {
                                    id: checkBox
                                    objectName: "sessionCheck"
                                    readonly property bool checked: card.model.checked === true
                                    Layout.preferredWidth: 18
                                    Layout.preferredHeight: 18
                                    radius: 4
                                    color: checkBox.checked ? Theme.accent : "transparent"
                                    border.width: checkBox.checked ? 0 : 1.5
                                    border.color: checkMa.containsMouse ? Theme.accentText : Theme.textDim
                                    Accessible.role: Accessible.CheckBox
                                    Accessible.name: qsTr("Choisir pour un bilan ou un export de plusieurs sessions")
                                    Accessible.checked: checkBox.checked
                                    SessionBar.Glyph {
                                        anchors.centerIn: parent
                                        width: 14
                                        height: 14
                                        visible: checkBox.checked
                                        name: "check"
                                        weight: 2.4
                                        tint: "#ffffff"
                                    }
                                    MouseArea {
                                        id: checkMa
                                        anchors.fill: parent
                                        anchors.margins: -6
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: if (root.hasListApi) root.listApi.toggleChecked(String(card.model.sessionId))
                                    }
                                    AppToolTip {
                                        delay: 500
                                        visible: checkMa.containsMouse
                                        text: qsTr("Cocher pour le bilan ou l'export de plusieurs sessions")
                                    }
                                }
                                // Le nom identifie la session : il passe sur deux
                                // lignes ; au-delà, « … » et le nom entier au survol.
                                Text {
                                    id: cardName
                                    objectName: "sessionCardName"
                                    Layout.fillWidth: true
                                    text: card.model.name
                                    wrapMode: Text.WordWrap
                                    maximumLineCount: 2
                                    elide: Text.ElideRight
                                    font.family: Theme.fontFamily
                                    font.pixelSize: root.fzLead
                                    font.weight: Font.DemiBold
                                    color: Theme.text
                                }
                                StatusPill {
                                    word: card.info.word
                                    icon: card.info.icon
                                    fg: card.info.fg
                                    bg: card.info.bg
                                    filled: card.info.filled
                                    outlined: card.selected
                                    implicitHeight: root.fz(28, 32)
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTr("%1 · %2").arg(card.model.site).arg(root.frenchDate(card.model.sessionDate))
                                elide: Text.ElideRight
                                font.family: Theme.fontFamily
                                font.pixelSize: root.fzMeta
                                color: Theme.textMuted
                            }
                            Text {
                                objectName: "sessionCardCounter"
                                Layout.fillWidth: true
                                visible: text.length > 0
                                text: root.cardCounter(card.model)
                                wrapMode: Text.WordWrap
                                font.family: Theme.fontFamily
                                font.pixelSize: root.fzMeta
                                color: Theme.textMuted
                            }
                        }

                        // Clic : choisir la session. Double-clic : l'ouvrir
                        // (son étape suivante, comme le bouton principal).
                        // Clic droit : le menu court de la carte.
                        MouseArea {
                            id: cardMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            onClicked: (mouse) => {
                                if (!root.chooseCard(card.sourceIndex) || mouse.button !== Qt.RightButton)
                                    return
                                const at = cardMa.mapToItem(root, mouse.x, mouse.y)
                                sessionCardMenu.x = Math.max(Theme.s2, Math.min(at.x, root.width - sessionCardMenu.width - Theme.s2))
                                sessionCardMenu.y = Math.max(Theme.s2, Math.min(at.y, root.height - sessionCardMenu.implicitHeight - Theme.s2))
                                sessionCardMenu.open()
                            }
                            onDoubleClicked: (mouse) => {
                                if (mouse.button === Qt.LeftButton && root.chooseCard(card.sourceIndex))
                                    root.runNext()
                            }
                        }
                        AppToolTip {
                            delay: 500
                            visible: cardMa.containsMouse && cardName.truncated
                            text: card.model.name
                        }
                    }

                    footer: Item { width: 1; height: Theme.s4 }
                }

                // Où tout s'enregistre (T19) : une ligne discrète au pied de
                // la liste, le chemin réel, un clic l'ouvre dans l'explorateur,
                // « Changer » mène au réglage des Préférences. Aucun geste de
                // plus n'est demandé.
                RowLayout {
                    id: storageLine
                    objectName: "sessionsStorageLine"
                    readonly property bool known: typeof Storage !== "undefined" && Storage !== null
                    readonly property string path: known ? String(Storage.dataRoot || "") : ""
                    visible: path.length > 0
                    Layout.fillWidth: true
                    Layout.bottomMargin: Theme.s2
                    spacing: Theme.s2
                    SessionBar.Glyph {
                        Layout.preferredWidth: 16
                        Layout.preferredHeight: 16
                        Layout.alignment: Qt.AlignVCenter
                        name: "folder"
                        tint: Theme.textDim
                    }
                    Text {
                        id: storagePathText
                        objectName: "sessionsStoragePath"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        text: storageLine.known && Storage.restartNeeded
                            ? qsTr("Enregistré dans %1, au prochain lancement").arg(storageLine.path)
                            : qsTr("Enregistré dans %1").arg(storageLine.path)
                        elide: Text.ElideMiddle
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzSm
                        color: storagePathMa.containsMouse ? Theme.text : Theme.textMuted
                        MouseArea {
                            id: storagePathMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: Storage.openPath(storageLine.path)
                        }
                        ToolTip.visible: storagePathMa.containsMouse
                        ToolTip.delay: 500
                        ToolTip.text: qsTr("%1\nLa base, les calibrations, les exports et les vignettes sont rangés ici ; les vidéos restent à leur place. Cliquez pour ouvrir le dossier.")
                            .arg(storageLine.path)
                    }
                    SessionBar.LinkButton {
                        objectName: "sessionsStorageChange"
                        Layout.alignment: Qt.AlignVCenter
                        implicitHeight: Theme.sz(32)
                        textSize: Theme.fzSm
                        text: qsTr("Changer")
                        onClicked: {
                            if (typeof win !== "undefined" && win && typeof win.openPreferences === "function")
                                win.openPreferences()
                            else
                                App.currentPage = 8
                        }
                    }
                }
            }

            AppSplitHandle {
                id: listHandle
                objectName: "sessionsListHandle"
                Layout.preferredWidth: thickness
                Layout.fillHeight: true
                free: true
                property int startWidth: 0
                onPressedChanged: if (pressed) startWidth = root.listWidth
                onMoved: function(delta) {
                    root.listKept = Math.round(Math.max(root.listMinWidth, Math.min(root.listMaxWidth,
                        startWidth + delta)) / Theme.uiScale)
                }
                onReleased: if (root.listKept > 0 && typeof Settings !== "undefined" && Settings)
                    Settings.setPanelWidth(root.listSizeKey, root.listKept)
                // Double-clic : la liste reprend sa largeur automatique.
                onResetRequested: {
                    root.listKept = 0
                    if (typeof Settings !== "undefined" && Settings)
                        Settings.clearPanelWidth(root.listSizeKey)
                }
            }

            // ── Session choisie ──────────────────────────────────────────
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                // Aucune session choisie : un écran conçu, pas une carte vide.
                // D18 : le bilan de plusieurs sessions, le même composant que
                // l'onglet Bilan d'une session, additionné ; chaque ligne de
                // « Par session » mène à sa session.
                Flickable {
                    id: multiFlick
                    objectName: "multiReportView"
                    visible: root.multiBilan
                    anchors.fill: parent
                    clip: true
                    contentWidth: width
                    contentHeight: multiCol2.height + Theme.s6
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    NumberAnimation {
                        id: multiRevealAnim
                        target: multiFlick
                        property: "contentY"
                        duration: 260
                        easing.type: Easing.OutCubic
                    }
                    readonly property var report: root.api && Sessions.multiReport ? Sessions.multiReport : ({})
                    ColumnLayout {
                        id: multiCol2
                        x: Theme.s6
                        width: multiFlick.width - Theme.s6 - Theme.s2
                        spacing: Theme.s5
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: Theme.s4
                            spacing: Theme.s4
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: Theme.s1
                                Text {
                                    objectName: "multiReportTitle"
                                    Layout.fillWidth: true
                                    text: qsTr("Bilan de %1 sessions").arg(root.api && Sessions.multiReportIds
                                                                          ? Sessions.multiReportIds.length : 0)
                                    wrapMode: Text.WordWrap
                                    font.family: Theme.fontFamily
                                    font.pixelSize: root.fzTitle
                                    font.weight: Font.DemiBold
                                    color: Theme.text
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: qsTr("Additionné : chaque ligne de « Par session » ouvre sa session.")
                                    wrapMode: Text.WordWrap
                                    font.family: Theme.fontFamily
                                    font.pixelSize: root.fz(17, 20)
                                    color: Theme.textMuted
                                }
                            }
                            SessionBar.OutlineButton {
                                objectName: "multiReportClose"
                                Layout.alignment: Qt.AlignTop
                                implicitHeight: root.fz(48, 56)
                                textSize: root.fz(17, 19)
                                icon: "close"
                                text: qsTr("Fermer le bilan")
                                onClicked: Sessions.closeMultiReport()
                            }
                        }
                        SessionReport {
                            id: multiReport
                            Layout.fillWidth: true
                            report: multiFlick.report
                            loading: root.api && Sessions.multiReportLoading === true
                            onReveal: function(item) {
                                if (!item)
                                    return
                                const p = item.mapToItem(multiCol2, 0, 0)
                                multiRevealAnim.stop()
                                multiRevealAnim.to = Math.max(0, Math.min(p.y - Theme.s4,
                                    multiFlick.contentHeight - multiFlick.height))
                                multiRevealAnim.start()
                            }
                            onOpenFish: function(annId) { if (root.api) Sessions.openFish(annId) }
                            onOpenSession: function(sessionId) {
                                if (root.api && Sessions.openSessionReport(sessionId))
                                    root.showReport = true
                            }
                        }
                    }
                }

                ColumnLayout {
                    objectName: "sessionsNoSelection"
                    visible: !root.hasSelection && !root.multiBilan
                    anchors.centerIn: parent
                    width: Math.min(560, parent.width - Theme.spaceXl * 2)
                    spacing: Theme.s4

                    MireArt {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: 200
                        Layout.preferredHeight: 136
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: root.totalSessions === 0
                            ? qsTr("Préparez votre première sortie")
                            : qsTr("Choisissez une session")
                        font.family: Theme.fontFamily
                        font.pixelSize: root.fz(28, 28)
                        font.weight: Font.DemiBold
                        color: Theme.text
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: qsTr("Une session réunit la mire et les vidéos horaires d'un site, pour une même sortie : on la calibre une fois, on mesure prise par prise, on exporte d'un geste.")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzLg
                        lineHeight: 1.45
                        color: Theme.textMuted
                    }
                    SessionBar.PrimaryAction {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.topMargin: Theme.s2
                        visible: root.totalSessions === 0
                        text: qsTr("Créer une session")
                        onClicked: newSessionDialog.open()
                    }
                }

                Flickable {
                    id: detailFlick
                    objectName: "sessionDetail"
                    visible: root.hasSelection && !root.multiBilan
                    anchors.fill: parent
                    clip: true
                    contentWidth: width
                    contentHeight: detail.height + Theme.s6
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    NumberAnimation {
                        id: revealAnim
                        target: detailFlick
                        property: "contentY"
                        duration: 260
                        easing.type: Easing.OutCubic
                    }

                    ColumnLayout {
                        id: detail
                        // Lot S : largeur plafonnée. À 2560 px, les colonnes des
                        // prises s'étalaient sur 2000 px, séparées de grands vides.
                        // Plafonnée, la session se centre dans sa zone.
                        readonly property real maxWidth: Theme.sz(1560)
                        x: Math.max(Theme.s6, Math.round((detailFlick.width - width) / 2))
                        width: Math.min(detailFlick.width - Theme.s6 - Theme.s2, maxWidth)
                        // Au moins la hauteur visible : le bloc des prises
                        // s'étire et l'export descend en pied de page.
                        height: Math.max(implicitHeight, detailFlick.height - Theme.s6)
                        spacing: Theme.s5

                        // La session ouverte ne figure plus dans la liste :
                        // elle reste ouverte, et on dit pourquoi on ne l'y voit pas.
                        Rectangle {
                            objectName: "selectedHiddenNotice"
                            visible: root.selectedHidden
                            Layout.fillWidth: true
                            Layout.topMargin: Theme.s2
                            implicitHeight: root.controlH
                            radius: Theme.radiusSm
                            color: Theme.accentSoft
                            border.color: Theme.accent
                            border.width: 1
                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: Theme.s4
                                anchors.rightMargin: Theme.s2
                                spacing: Theme.s3
                                SessionBar.Glyph {
                                    Layout.preferredWidth: 20
                                    Layout.preferredHeight: 20
                                    name: "info"
                                    tint: Theme.accentText
                                }
                                Text {
                                    objectName: "selectedHiddenText"
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    text: qsTr("Cette session est masquée par le filtre")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: root.fzBody
                                    font.weight: Font.Medium
                                    color: Theme.text
                                }
                                SessionBar.LinkButton {
                                    objectName: "selectedHiddenClear"
                                    implicitHeight: root.controlH - Theme.s2
                                    textSize: root.fzBody
                                    text: qsTr("Tout effacer")
                                    onClicked: root.clearAllFilters()
                                }
                            }
                        }

                        // ── En-tête ──────────────────────────────────────
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: Theme.s2
                            spacing: Theme.s4

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: Theme.s2

                                Item {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Math.max(root.fz(48, 56), titleRow.implicitHeight)

                                    RowLayout {
                                        id: titleRow
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.verticalCenter: parent.verticalCenter
                                        spacing: Theme.s3
                                        opacity: root.editingName ? 0 : 1
                                        visible: opacity > 0
                                        Behavior on opacity {
                                            enabled: root.fadeEdit
                                            NumberAnimation { duration: 180; easing.type: Easing.OutCubic }
                                        }

                                        // Nom long : deux lignes, puis « … » et le
                                        // nom entier au survol.
                                        Text {
                                            id: sessionTitleText
                                            objectName: "sessionTitle"
                                            Layout.fillWidth: true
                                            // Largeur du nom mesurée à part : celle du texte,
                                            // une fois coupé, restait celle de la coupe et le
                                            // nom ne se redéployait plus (fenêtre agrandie).
                                            Layout.maximumWidth: Math.ceil(titleMetrics.advanceWidth) + Theme.s1
                                            TextMetrics {
                                                id: titleMetrics
                                                text: sessionTitleText.text
                                                font.family: Theme.fontFamily
                                                font.pixelSize: root.fzTitle
                                                font.weight: Font.DemiBold
                                            }
                                            text: root.api ? Sessions.selectedName : ""
                                            wrapMode: Text.WordWrap
                                            maximumLineCount: 2
                                            elide: Text.ElideRight
                                            HoverHandler { id: titleHover }
                                            ToolTip.visible: titleHover.hovered && sessionTitleText.truncated
                                            ToolTip.delay: 500
                                            ToolTip.text: sessionTitleText.text
                                            font.family: Theme.fontFamily
                                            font.pixelSize: root.fzTitle
                                            font.weight: Font.DemiBold
                                            color: Theme.text
                                        }
                                        SessionBar.LinkButton {
                                            objectName: "renameSessionButton"
                                            icon: "pencil"
                                            textSize: root.fzBody
                                            text: qsTr("Modifier")
                                            onClicked: root.startRename()
                                        }
                                        Item { Layout.fillWidth: true }
                                    }

                                    AppTextField {
                                        id: titleField
                                        objectName: "sessionTitleField"
                                        anchors.left: parent.left
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: Math.min(parent.width, 560)
                                        height: 48
                                        opacity: root.editingName ? 1 : 0
                                        visible: opacity > 0
                                        font.pixelSize: root.fz(24, 24)
                                        font.weight: Font.DemiBold
                                        Behavior on opacity {
                                            enabled: root.fadeEdit
                                            NumberAnimation { duration: 180; easing.type: Easing.OutCubic }
                                        }
                                        Keys.onReturnPressed: root.commitRename()
                                        Keys.onEnterPressed: root.commitRename()
                                        Keys.onEscapePressed: root.cancelRename()
                                    }
                                }

                                // Lot S2 : lieu, date et notes, dans la même
                                // édition que le nom (Entrée valide le tout).
                                RowLayout {
                                    objectName: "sessionFieldsRow"
                                    Layout.fillWidth: true
                                    Layout.maximumWidth: 880
                                    visible: root.editingName
                                    spacing: Theme.s3
                                    AppTextField {
                                        id: siteField
                                        objectName: "sessionSiteField"
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 240
                                        placeholderText: qsTr("Lieu (obligatoire)")
                                        Accessible.name: qsTr("Lieu")
                                        ToolTip.visible: hovered
                                        ToolTip.delay: 500
                                        ToolTip.text: qsTr("Lieu : site de plongée ou point de dépôt des caméras")
                                        Keys.onReturnPressed: root.commitRename()
                                        Keys.onEnterPressed: root.commitRename()
                                        Keys.onEscapePressed: root.cancelRename()
                                    }
                                    AppTextField {
                                        id: dateField
                                        objectName: "sessionDateField"
                                        Layout.preferredWidth: 150
                                        font.family: Theme.monoFamily
                                        placeholderText: qsTr("AAAA-MM-JJ")
                                        Accessible.name: qsTr("Date")
                                        ToolTip.visible: hovered
                                        ToolTip.delay: 500
                                        ToolTip.text: qsTr("Date de la sortie, AAAA-MM-JJ")
                                        Keys.onReturnPressed: root.commitRename()
                                        Keys.onEnterPressed: root.commitRename()
                                        Keys.onEscapePressed: root.cancelRename()
                                    }
                                    AppTextField {
                                        id: notesField
                                        objectName: "sessionNotesField"
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 320
                                        placeholderText: qsTr("Notes")
                                        Accessible.name: qsTr("Notes")
                                        Keys.onReturnPressed: root.commitRename()
                                        Keys.onEnterPressed: root.commitRename()
                                        Keys.onEscapePressed: root.cancelRename()
                                    }
                                }

                                Text {
                                    objectName: "renameHint"
                                    visible: root.editingName
                                    text: root.renameError.length > 0
                                        ? root.renameError
                                        : qsTr("Entrée pour valider, Échap pour annuler")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fzMd
                                    color: root.renameError.length > 0 ? Theme.danger : Theme.textMuted
                                }

                                Text {
                                    Layout.fillWidth: true
                                    visible: !root.editingName
                                    elide: Text.ElideRight
                                    textFormat: Text.StyledText
                                    text: {
                                        const parts = []
                                        if (root.selectedSite.length > 0)
                                            parts.push(root.selectedSite)
                                        if (root.selectedDate.length > 0)
                                            parts.push(root.frenchDate(root.selectedDate))
                                        parts.push(root.annotatorName.length > 0
                                                   ? root.annotatorName
                                                   : "<font color='" + Theme.warn + "'>" + qsTr("annotateur non renseigné") + "</font>")
                                        return parts.join("  ·  ")
                                    }
                                    font.family: Theme.fontFamily
                                    font.pixelSize: root.fz(17, 20)
                                    color: Theme.textMuted
                                }

                                // Repères après « Mettre dans une nouvelle session »
                                // (septième juge à froid) : « Venue de « … » »,
                                // « 1 prise déplacée vers « … » » ; le lien ouvre
                                // l'autre session.
                                Flow {
                                    objectName: "sessionMovesRow"
                                    Layout.fillWidth: true
                                    visible: !root.editingName && root.moveLinks.length > 0
                                    spacing: Theme.s3
                                    Repeater {
                                        model: root.moveLinks
                                        SessionBar.LinkButton {
                                            objectName: "sessionMoveLink"
                                            required property var modelData
                                            icon: "move"
                                            textSize: root.fzBody
                                            text: String(modelData.text || "")
                                            enabled: modelData.linked === true
                                            onClicked: Sessions.openSessionById(String(modelData.sessionId))
                                        }
                                    }
                                }
                            }

                            SessionBar.PrimaryAction {
                                id: nextAction
                                objectName: "sessionNextStepButton"
                                Layout.alignment: Qt.AlignTop
                                Layout.topMargin: Theme.s1
                                Layout.maximumWidth: Math.max(220, detail.width * 0.45)
                                implicitHeight: root.fz(48, 56)
                                textSize: root.fz(17, 19)
                                // Étape « exporter » : le bouton du bloc 3 la porte
                                // seul, « Exporter la session » n'apparaît qu'une fois.
                                // De même, « Indiquer le dossier des vidéos » est
                                // porté par le bandeau ambre du bloc concerné.
                                // Étape « importer » : c'est le bouton « Importer » qui
                                // la porte (un seul bouton, 30/11/2026).
                                visible: root.nextLabel.length > 0 && !root.exportIsNext && !root.relinkIsNext
                                         && !root.importIsNext
                                text: root.nextLabel
                                onClicked: root.runNext()
                            }

                            // « Importer » : le même bouton, au même endroit
                            // (en tête de la session), que dans la barre des
                            // pages Synchro, Calibration et Mesure.
                            SessionBar.OutlineButton {
                                objectName: "sessionImportButton"
                                Layout.alignment: Qt.AlignTop
                                Layout.topMargin: Theme.s1
                                implicitHeight: root.fz(48, 56)
                                textSize: root.fz(17, 19)
                                accent: !root.importIsNext
                                // L'étape suivante est un import : ce même bouton
                                // devient l'action principale, au libellé de l'étape.
                                solid: root.importIsNext
                                // Repère des tests : l'action principale de l'écran.
                                readonly property bool isPrimaryAction: root.importIsNext
                                icon: "import"
                                text: root.importIsNext ? root.nextLabel : qsTr("Importer")
                                onClicked: addTakesDialog.openImport(Sessions.selectedName,
                                    root.importIsNext ? String(root.nextStep.importMode || "home") : "home")
                            }

                            SessionBar.OutlineButton {
                                id: moreButton
                                objectName: "sessionMoreButton"
                                Layout.alignment: Qt.AlignTop
                                Layout.topMargin: Theme.s1
                                Layout.preferredWidth: root.fz(48, 56)
                                implicitHeight: root.fz(48, 56)
                                icon: "dots"
                                tooltipText: qsTr("Annotateur, statut, dossier vidéo, suppression")
                                onClicked: {
                                    root.placePopup(sessionMenu, moreButton, true)
                                    sessionMenu.open()
                                }
                            }
                        }

                        // ── Onglets : Préparation | Bilan ────────────────
                        Row {
                            objectName: "sessionTabs"
                            Layout.fillWidth: true
                            Layout.topMargin: -Theme.s2
                            spacing: Theme.s5
                            Repeater {
                                model: [
                                    { label: qsTr("Préparation"), report: false, name: "tabPreparation" },
                                    { label: qsTr("Bilan"), report: true, name: "tabReport" }
                                ]
                                delegate: Item {
                                    id: tabItem
                                    required property var modelData
                                    objectName: modelData.name
                                    readonly property bool current: root.showReport === tabItem.modelData.report
                                    width: tabText.implicitWidth + Theme.s2 * 2
                                    height: root.fz(40, 46)
                                    Accessible.role: Accessible.PageTab
                                    Accessible.name: tabItem.modelData.label
                                    Text {
                                        id: tabText
                                        anchors.centerIn: parent
                                        text: tabItem.modelData.label
                                        font.family: Theme.fontFamily
                                        font.pixelSize: root.fz(17, 19)
                                        font.weight: tabItem.current ? Font.DemiBold : Font.Medium
                                        color: tabItem.current ? Theme.text : (tabMa.containsMouse ? Theme.text : Theme.textMuted)
                                    }
                                    Rectangle {
                                        anchors.bottom: parent.bottom
                                        width: parent.width
                                        height: Theme.tabUnderlineH
                                        radius: 1
                                        color: Theme.accent
                                        opacity: tabItem.current ? 1 : 0
                                        Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                                    }
                                    MouseArea {
                                        id: tabMa
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: root.showReport = tabItem.modelData.report
                                    }
                                }
                            }
                        }

                        SessionReport {
                            id: sessionReport
                            visible: root.showReport
                            Layout.fillWidth: true
                            report: root.api && Sessions.report ? Sessions.report : ({})
                            loading: root.api && Sessions.reportLoading === true
                            onReveal: function(item) { root.revealItem(item) }
                            onOpenFish: function(annId) { if (root.api) Sessions.openFish(annId) }
                        }

                        // ── 1 Calibration ────────────────────────────────
                        Rectangle {
                            id: calibBlock
                            objectName: "calibrationBlock"
                            visible: !root.showReport
                            Layout.fillWidth: true
                            implicitHeight: calibCol.implicitHeight + Theme.s6 * 2
                            radius: Theme.radiusLg
                            color: Theme.panel
                            border.color: Theme.border2

                            readonly property bool filled: root.calib.hasVideos === true
                            // Calibrée sans vidéos de mire : calibration importée
                            // (.zip) ou reprise d'une autre session (cas 25).
                            readonly property bool borrowed: !filled && root.calib.calibrated === true

                            ColumnLayout {
                                id: calibCol
                                x: Theme.s6
                                y: Theme.s6
                                width: parent.width - Theme.s6 * 2
                                spacing: Theme.s5

                                BlockTitle {
                                    number: 1
                                    title: root.severalCalibrations ? qsTr("Calibrations de la session")
                                                                    : qsTr("Calibration de la session")
                                }

                                MissingBanner {
                                    objectName: "mireMissingBanner"
                                    visible: root.mireMissingCount > 0
                                    message: String(root.calib.missingText || "")
                                    primary: root.relinkIsNext && root.missingCount === 0
                                    onRelink: root.relinkFolder()
                                }

                                // État vide conçu
                                RowLayout {
                                    objectName: "calibrationEmpty"
                                    visible: !calibBlock.filled && !calibBlock.borrowed
                                    Layout.fillWidth: true
                                    spacing: Theme.spaceXl

                                    Rectangle {
                                        Layout.preferredWidth: 200
                                        Layout.preferredHeight: 140
                                        radius: Theme.radius
                                        color: Theme.video
                                        border.color: Theme.border2
                                        MireArt { anchors.fill: parent; anchors.margins: Theme.s3 }
                                    }

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme.s4
                                        Text {
                                            Layout.fillWidth: true
                                            Layout.maximumWidth: 620
                                            wrapMode: Text.WordWrap
                                            // Un seul bouton « Importer », en tête de la
                                            // session (30/11/2026) : il porte cette étape.
                                            text: qsTr("Commencez par la mire : filmée au début de la sortie, elle sert à mesurer toutes les prises. Importez-la avec le bouton « Importer », en haut.")
                                            font.family: Theme.fontFamily
                                            font.pixelSize: root.fzLead
                                            lineHeight: 1.45
                                            color: Theme.text
                                        }
                                        RowLayout {
                                            spacing: Theme.s4
                                            SessionBar.LinkButton {
                                                id: copyCalibLinkEmpty
                                                textSize: root.fzBody
                                                icon: "folder"
                                                text: qsTr("Reprendre la calibration d'une autre session")
                                                onClicked: {
                                                    root.placePopup(copyCalibMenu, copyCalibLinkEmpty, false)
                                                    copyCalibMenu.open()
                                                }
                                            }
                                        }
                                    }
                                }

                                // Calibrée sans vidéos de mire : on dit d'où vient la
                                // calibration et sa qualité ; les vidéos de la mire
                                // restent proposées, en second.
                                RowLayout {
                                    objectName: "calibrationBorrowed"
                                    visible: calibBlock.borrowed
                                    Layout.fillWidth: true
                                    spacing: Theme.s6

                                    Rectangle {
                                        Layout.preferredWidth: root.fz(168, 200)
                                        Layout.preferredHeight: root.fz(112, 132)
                                        radius: Theme.radius
                                        color: Theme.video
                                        border.color: Theme.border2
                                        MireArt { anchors.fill: parent; anchors.margins: Theme.s2; line: Theme.text }
                                    }

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme.s3

                                        Text {
                                            objectName: "calibOriginText"
                                            Layout.fillWidth: true
                                            wrapMode: Text.WordWrap
                                            text: root.calib.originText
                                                ? String(root.calib.originText)
                                                : qsTr("Calibration importée ou reprise d'une autre session")
                                            font.family: Theme.fontFamily
                                            font.pixelSize: root.fzLead
                                            font.weight: Font.Medium
                                            color: Theme.text
                                        }
                                        Flow {
                                            Layout.fillWidth: true
                                            spacing: Theme.s3
                                            StatusPill {
                                                objectName: "calibBorrowedPill"
                                                outlined: true
                                                word: String(root.calib.statusLabel || "")
                                                icon: "checkCircle"
                                                fg: Theme.ok
                                                bg: Theme.okSoft
                                                implicitHeight: root.fz(36, 40)
                                                radius: Theme.radiusSm
                                            }
                                        }
                                        Text {
                                            Layout.fillWidth: true
                                            Layout.maximumWidth: 720
                                            wrapMode: Text.WordWrap
                                            text: qsTr("Les prises peuvent être mesurées avec elle. Les vidéos de la mire ne servent qu'à la refaire ici : « Importer », en haut, les fait entrer.")
                                            font.family: Theme.fontFamily
                                            font.pixelSize: root.fzBody
                                            lineHeight: 1.4
                                            color: Theme.textMuted
                                        }
                                        Flow {
                                            Layout.fillWidth: true
                                            spacing: Theme.s2
                                            // Lot S2 : un seul geste, la fenêtre
                                            // propose les deux sources.
                                            SessionBar.LinkButton {
                                                id: addCalibLinkBorrowed
                                                objectName: "addCalibrationLinkBorrowed"
                                                textSize: root.fzBody
                                                icon: "plus"
                                                text: qsTr("Ajouter une calibration")
                                                onClicked: root.openAddCalibration(addCalibLinkBorrowed, "newCalib", false)
                                            }
                                        }
                                    }
                                }

                                // Lot R : une ligne par calibration, la même pour
                                // toutes : nom et format, prises qui la suivent,
                                // état, le geste qui la fait avancer (remède de R2),
                                // puis son menu « … » (refaire, en ajouter une).
                                ColumnLayout {
                                    objectName: "calibrationRows"
                                    visible: root.calibrationRows.length > 0
                                    Layout.fillWidth: true
                                    spacing: Theme.s2
                                    Repeater {
                                        model: root.calibrationRows
                                        delegate: Rectangle {
                                            id: calItem
                                            objectName: "calibrationRow"
                                            required property var modelData
                                            readonly property bool done: modelData.state === "present"
                                            readonly property var remedy: modelData.remedy || ({})
                                            readonly property int number: Number(modelData.number) || 0
                                            Layout.fillWidth: true
                                            implicitHeight: calRow.implicitHeight + Theme.s3 * 2
                                            radius: Theme.radius
                                            color: modelData.isActive === true ? Theme.accentSoft : Theme.panel2
                                            border.color: modelData.isActive === true ? Theme.accent : Theme.border2
                                            RowLayout {
                                                id: calRow
                                                anchors.left: parent.left
                                                anchors.right: parent.right
                                                anchors.verticalCenter: parent.verticalCenter
                                                anchors.leftMargin: Theme.s4
                                                anchors.rightMargin: Theme.s2
                                                spacing: Theme.s4
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 2
                                                    Text {
                                                        objectName: "calibrationRowName"
                                                        Layout.fillWidth: true
                                                        text: String(calItem.modelData.formatSize || "").length > 0
                                                            ? qsTr("%1 · %2").arg(calItem.modelData.label).arg(calItem.modelData.formatSize)
                                                            : String(calItem.modelData.label || "")
                                                        elide: Text.ElideRight
                                                        font.family: Theme.fontFamily
                                                        font.pixelSize: root.fzLead
                                                        font.weight: Font.DemiBold
                                                        color: Theme.text
                                                    }
                                                    Text {
                                                        objectName: "calibrationRowTakes"
                                                        Layout.fillWidth: true
                                                        visible: Number(calItem.modelData.takeCount) > 0
                                                        text: qsTr("%1 · %2").arg(root.plural(Number(calItem.modelData.takeCount), qsTr("prise"), qsTr("prises")))
                                                            .arg((calItem.modelData.takeLabels || []).join(", "))
                                                        elide: Text.ElideRight
                                                        font.family: Theme.fontFamily
                                                        font.pixelSize: root.fzMeta
                                                        color: Theme.textMuted
                                                    }
                                                }
                                                StatusPill {
                                                    objectName: "calibrationRowStatus"
                                                    outlined: true
                                                    word: String(calItem.modelData.statusLabel || "")
                                                    icon: calItem.done ? "checkCircle" : "clock"
                                                    fg: calItem.done ? Theme.ok : Theme.warn
                                                    bg: calItem.done ? Theme.okSoft : Theme.warnSoft
                                                    implicitHeight: root.fz(32, 36)
                                                    radius: Theme.radiusSm
                                                }
                                                SessionBar.LinkButton {
                                                    objectName: "calibrationRowAction"
                                                    visible: text.length > 0
                                                    textSize: root.fzBody
                                                    icon: "play"
                                                    text: String(calItem.remedy.label || "")
                                                    onClicked: {
                                                        if (calItem.remedy.kind === "import_mire") {
                                                            if (Sessions.activateCalibrationNumber(calItem.number))
                                                                addTakesDialog.openImport(root.sessionName, "pcMire")
                                                            return
                                                        }
                                                        root.openCalibration(calItem.remedy.kind === "sync" ? 2 : 3, calItem.number)
                                                    }
                                                }
                                                SessionBar.LinkButton {
                                                    objectName: "removeCalibrationLink"
                                                    visible: calItem.modelData.removable === true
                                                    textSize: root.fzBody
                                                    icon: "trash"
                                                    text: qsTr("Retirer")
                                                    onClicked: root.askRemoveCalibration(calItem.modelData)
                                                }
                                                SessionBar.OutlineButton {
                                                    id: calMore
                                                    objectName: "calibrationMoreButton"
                                                    Layout.preferredWidth: root.controlH
                                                    Layout.preferredHeight: root.controlH
                                                    icon: "dots"
                                                    Accessible.name: qsTr("Autres gestes")
                                                    onClicked: {
                                                        calMenu.cal = calItem.modelData
                                                        root.placePopup(calMenu, calMore, true)
                                                        calMenu.open()
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        // ── 2 Prises ─────────────────────────────────────
                        // Le bloc s'étire jusqu'au bas de la page : l'export
                        // descend en pied, pas de grand vide noir sous la session.
                        Rectangle {
                            id: takesBlock
                            objectName: "takesBlock"
                            visible: !root.showReport
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.minimumHeight: implicitHeight
                            implicitHeight: takesCol.implicitHeight + Theme.s6 * 2
                            radius: Theme.radiusLg
                            color: Theme.panel
                            border.color: Theme.border2

                            // Colonnes communes à l'en-tête, aux lignes et aux lignes
                            // fantômes : Prise (vignette, nom, fichier), Durée,
                            // Statut, Mesures, Action. Positions absolues, une marge
                            // de 16 px de chaque côté. Le statut garde la place de
                            // « Vidéo introuvable » entier à 1366 px (D15).
                            readonly property real tw: takesCol.width - Theme.s4 * 2
                            // Tableau large (1920 px et plus) : la colonne Prise
                            // s'élargit pour que les deux noms de fichiers tiennent
                            // sur une ligne, sans toucher le filet de la ligne.
                            readonly property var fractions: tw >= wideTableW
                                ? [0, 0.42, 0.50, 0.68, 0.78, 1] : [0, 0.34, 0.44, 0.66, 0.77, 1]
                            readonly property real wideTableW: 1300
                            // La durée ne se coupe jamais (« 13 min 3… » à 1366 px,
                            // police IBM Plex) : sa colonne prend la largeur de la
                            // plus longue durée, au détriment de la colonne Prise.
                            readonly property real durationW: {
                                // Lire la police : la mesure suit la taille du texte.
                                void durationMetrics.font.pixelSize
                                let w = durationMetrics.advanceWidth(qsTr("Durée"))
                                for (let i = 0; i < root.takes.length; ++i)
                                    w = Math.max(w, durationMetrics.advanceWidth(String(root.takes[i].durationText || "")))
                                return Math.ceil(w) + Theme.s3 + Theme.s1
                            }
                            FontMetrics {
                                id: durationMetrics
                                font.family: Theme.fontFamily
                                font.pixelSize: root.fzBody
                            }
                            function colX(i) {
                                if (i === 1)
                                    return Math.round(Math.min(tw * fractions[1], tw * fractions[2] - durationW))
                                return Math.round(tw * fractions[i])
                            }
                            function colW(i) { return colX(i + 1) - colX(i) - Theme.s3 }

                            ColumnLayout {
                                id: takesCol
                                x: Theme.s6
                                y: Theme.s6
                                width: parent.width - Theme.s6 * 2
                                spacing: Theme.s4

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.s4
                                    BlockTitle { number: 2; title: qsTr("Vidéos du site (prises)") }
                                    // Plus de bouton ici : « Importer », en tête de la
                                    // session, fait entrer les prises (30/11/2026).
                                    Item { Layout.fillWidth: true }
                                }

                                MissingBanner {
                                    objectName: "takesMissingBanner"
                                    visible: root.missingCount > 0
                                    message: root.missingText
                                    primary: root.relinkIsNext
                                    onRelink: root.relinkFolder()
                                }

                                // En-tête du tableau, collé à ses lignes
                                ColumnLayout {
                                Layout.fillWidth: true
                                spacing: Theme.s1
                                Rectangle {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: root.fz(40, 48)
                                    radius: Theme.radiusSm
                                    color: Theme.panel2
                                    Repeater {
                                        model: [qsTr("Prise"), qsTr("Durée"), qsTr("Statut"), qsTr("Poissons"), ""]
                                        delegate: Text {
                                            required property var modelData
                                            required property int index
                                            x: Theme.s4 + takesBlock.colX(index)
                                            width: takesBlock.colW(index)
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: modelData
                                            elide: Text.ElideRight
                                            font.family: Theme.fontFamily
                                            font.pixelSize: root.fzMeta
                                            font.weight: Font.DemiBold
                                            color: Theme.textMuted
                                        }
                                    }
                                }

                                // Lignes
                                ColumnLayout {
                                    objectName: "takesTable"
                                    Layout.fillWidth: true
                                    spacing: 0
                                    visible: root.takes.length > 0

                                    Repeater {
                                        id: takesRepeater
                                        model: root.takes
                                        delegate: Rectangle {
                                            id: takeRow
                                            objectName: "takeRow"
                                            required property var modelData
                                            required property int index
                                            readonly property bool isNext: root.nextStep.pairId !== undefined
                                                                           && root.nextStep.pairId !== null
                                                                           && String(root.nextStep.pairId) === String(modelData.pairId)
                                            readonly property int measures: root.fishCount(modelData)
                                            readonly property var info: root.takeStatusInfo(modelData)
                                            // Vidéo introuvable, changée ou pas encore sur ce
                                            // PC : la ligne le dit et ne propose pas « Mesurer ».
                                            readonly property bool missing: root.takeMissing(modelData)
                                                || root.takeChanged(modelData) || root.takeCloud(modelData)
                                            // « Relier… » : introuvable ou changée (D15).
                                            readonly property bool relinkable: root.takeNeedsRelink(modelData)
                                            // Survol de la ligne, ou son menu « … » ouvert.
                                            readonly property bool hovered: rowHover.hovered
                                                || (takeMenu.opened && takeMenu.takeIndex === takeRow.index)
                                            // Hors survol, une seule action : celle de l'étape
                                            // suivante, et seulement si l'en-tête ne la porte pas
                                            // déjà (« Mesurer la prise 1 » puis « Mesurer »).
                                            readonly property bool showAction: (takeRow.isNext && !root.nextInHeader) || takeRow.hovered
                                            Layout.fillWidth: true
                                            // Hauteur du corps : celle d'une ligne, plus les lignes
                                            // du nom quand il passe à la ligne (« Prise 1 · vidéos
                                            // de la mire » à 1366 px) ; jamais de nom coupé.
                                            readonly property real bodyH: root.takeRowH + (takeLabel.lineCount > 1
                                                ? takeLabel.height * (takeLabel.lineCount - 1) / takeLabel.lineCount : 0)
                                            Layout.preferredHeight: takeRow.bodyH
                                            radius: Theme.radiusSm
                                            // Étape suivante : deux signes, fond et bordure accent.
                                            color: takeRow.isNext ? Theme.accentSoft
                                                                  : (takeRow.hovered ? Theme.surfaceHover : "transparent")
                                            border.width: takeRow.isNext ? 1 : 0
                                            border.color: Theme.accent
                                            Behavior on color { ColorAnimation { duration: root.hoverFade; easing.type: Easing.OutCubic } }

                                            opacity: 1
                                            transform: Translate { id: rowShift; y: 0 }
                                            SequentialAnimation {
                                                id: rowEntry
                                                PauseAnimation { duration: Math.min(takeRow.index, 7) * 40 }
                                                ParallelAnimation {
                                                    NumberAnimation { target: takeRow; property: "opacity"; from: 0; to: 1; duration: 240; easing.type: Easing.OutCubic }
                                                    NumberAnimation { target: rowShift; property: "y"; from: 8; to: 0; duration: 240; easing.type: Easing.OutCubic }
                                                }
                                            }
                                            Component.onCompleted: {
                                                if (root.staggeredFor !== root.selectedId) {
                                                    takeRow.opacity = 0
                                                    rowShift.y = 8
                                                    rowEntry.start()
                                                    staggerMark.restart()
                                                }
                                            }

                                            Rectangle {
                                                anchors.bottom: parent.bottom
                                                anchors.left: parent.left
                                                anchors.right: parent.right
                                                anchors.leftMargin: Theme.s4
                                                anchors.rightMargin: Theme.s4
                                                height: 1
                                                color: Theme.border
                                                visible: takeRow.index < root.takes.length - 1 && !takeRow.isNext
                                            }
                                            HoverHandler { id: rowHover }

                                            Item {
                                                anchors.left: parent.left
                                                anchors.right: parent.right
                                                anchors.top: parent.top
                                                height: takeRow.bodyH
                                                anchors.leftMargin: Theme.s4
                                                anchors.rightMargin: Theme.s4

                                                // Prise : vignette, nom, fichier gauche
                                                Row {
                                                    x: takesBlock.colX(0)
                                                    width: takesBlock.colW(0)
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    spacing: Theme.s3

                                                    Item {
                                                        id: thumb
                                                        objectName: "takeThumbnail"
                                                        readonly property string url: String(takeRow.modelData.thumbnailUrl || "")
                                                        property bool shown: false
                                                        width: root.thumbW
                                                        height: root.thumbH
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        onUrlChanged: thumbCanvas.refresh()

                                                        // Cadre neutre tant que la vignette n'est pas prête.
                                                        Rectangle {
                                                            anchors.fill: parent
                                                            radius: Theme.radiusSm
                                                            color: Theme.video
                                                            SessionBar.Glyph {
                                                                anchors.centerIn: parent
                                                                width: 22
                                                                height: 22
                                                                name: "video"
                                                                tint: Theme.textDim
                                                                opacity: thumb.shown ? 0 : 1
                                                            }
                                                        }
                                                        // Image dessinée dans un rectangle arrondi
                                                        // (coins de 6 px), arrivée en fondu.
                                                        Canvas {
                                                            id: thumbCanvas
                                                            objectName: "takeThumbnailImage"
                                                            anchors.fill: parent
                                                            opacity: thumb.shown ? 1 : 0
                                                            Behavior on opacity { NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
                                                            function refresh() {
                                                                if (thumb.url.length === 0) {
                                                                    thumb.shown = false
                                                                    requestPaint()
                                                                } else if (isImageLoaded(thumb.url)) {
                                                                    thumb.shown = true
                                                                    requestPaint()
                                                                } else {
                                                                    loadImage(thumb.url)
                                                                }
                                                            }
                                                            onImageLoaded: refresh()
                                                            onWidthChanged: requestPaint()
                                                            onHeightChanged: requestPaint()
                                                            onPaint: {
                                                                const ctx = getContext("2d")
                                                                ctx.reset()
                                                                if (!thumb.shown || thumb.url.length === 0 || !isImageLoaded(thumb.url))
                                                                    return
                                                                const r = Theme.radiusSm, w = width, h = height
                                                                ctx.beginPath()
                                                                ctx.moveTo(r, 0)
                                                                ctx.arcTo(w, 0, w, h, r)
                                                                ctx.arcTo(w, h, 0, h, r)
                                                                ctx.arcTo(0, h, 0, 0, r)
                                                                ctx.arcTo(0, 0, w, 0, r)
                                                                ctx.closePath()
                                                                ctx.clip()
                                                                ctx.drawImage(thumb.url, 0, 0, w, h)
                                                            }
                                                            Component.onCompleted: refresh()
                                                        }
                                                        Rectangle {
                                                            anchors.fill: parent
                                                            radius: Theme.radiusSm
                                                            color: "transparent"
                                                            border.color: Theme.border2
                                                        }
                                                    }

                                                    Column {
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        width: parent.width - root.thumbW - Theme.s3
                                                        spacing: 2
                                                        Text {
                                                            id: takeLabel
                                                            width: parent.width
                                                            objectName: "takeRowLabel"
                                                            text: takeRow.modelData.label || qsTr("Prise %1").arg(Number(takeRow.modelData.position) + 1)
                                                            HoverHandler { id: takeLabelHover }
                                                            // Clic droit : nommer la prise, comme sur sa pastille.
                                                            TapHandler {
                                                                acceptedButtons: Qt.RightButton
                                                                onTapped: takeRename.openFor(takeLabel, takeRow.modelData)
                                                            }
                                                            // Au survol : sa calibration, et le détail de
                                                            // résolution s'il y en a un (lot G).
                                                            readonly property string tip: String(takeRow.modelData.resolutionDetail
                                                                || (takeRow.modelData.showCalibration === true ? takeRow.modelData.calibrationTip : "") || "")
                                                            ToolTip.visible: takeLabelHover.hovered && tip.length > 0
                                                            ToolTip.delay: 400
                                                            ToolTip.text: tip
                                                            wrapMode: Text.WordWrap
                                                            maximumLineCount: 2
                                                            elide: Text.ElideRight
                                                            font.family: Theme.fontFamily
                                                            font.pixelSize: root.fzLead
                                                            font.weight: Font.DemiBold
                                                            color: Theme.text
                                                        }
                                                        Row {
                                                            width: parent.width
                                                            spacing: Theme.s1
                                                            SessionBar.Glyph {
                                                                visible: takeRow.missing
                                                                anchors.verticalCenter: parent.verticalCenter
                                                                width: 16
                                                                height: 16
                                                                name: "warning"
                                                                tint: Theme.warn
                                                            }
                                                            Text {
                                                                objectName: "takeFileName"
                                                                width: parent.width - (takeRow.missing ? 20 : 0)
                                                                // Les deux fichiers, gauche et droite ; le
                                                                // fichier qui pose problème quand il y en a un.
                                                                text: takeRow.missing ? root.takeFileText(takeRow.modelData)
                                                                    : qsTr("%1  ·  %2").arg(String(takeRow.modelData.leftName || ""))
                                                                        .arg(String(takeRow.modelData.rightName || ""))
                                                                // Les deux noms en entier : la droite passe à la
                                                                // ligne plutôt que d'être coupée au milieu ; un nom
                                                                // plus large que la colonne se coupe (1280 px), il
                                                                // ne passe jamais sous la durée.
                                                                wrapMode: takeRow.missing ? Text.NoWrap : Text.Wrap
                                                                maximumLineCount: 2
                                                                elide: takeRow.missing ? Text.ElideMiddle : Text.ElideRight
                                                                font.family: Theme.fontFamily
                                                                font.pixelSize: root.fzMeta
                                                                color: takeRow.missing ? Theme.warn : Theme.textMuted
                                                                // Survol : le fichier et son dossier (d'où vient la paire).
                                                                ToolTip.visible: leftMa.containsMouse
                                                                                 && (takeRow.missing || truncated || String(takeRow.modelData.folder || "").length > 0)
                                                                ToolTip.text: takeRow.missing ? root.takeFileTip(takeRow.modelData)
                                                                    : (String(takeRow.modelData.folder || "").length > 0
                                                                       ? qsTr("%1  ·  %2\n%3").arg(String(takeRow.modelData.leftName || ""))
                                                                           .arg(String(takeRow.modelData.rightName || "")).arg(String(takeRow.modelData.folder))
                                                                       : text)
                                                                MouseArea { id: leftMa; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
                                                            }
                                                        }
                                                    }
                                                }
                                                Text {
                                                    x: takesBlock.colX(1)
                                                    width: takesBlock.colW(1)
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    text: takeRow.modelData.durationText || ""
                                                    elide: Text.ElideRight
                                                    font.family: Theme.fontFamily
                                                    font.pixelSize: root.fzBody
                                                    font.features: { "tnum": 1 }
                                                    color: Theme.text
                                                }
                                                StatusPill {
                                                    objectName: "takeSyncStatus"
                                                    x: takesBlock.colX(2)
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    maxWidth: takesBlock.colW(2)
                                                    word: takeRow.info.word
                                                    icon: takeRow.info.icon
                                                    fg: takeRow.info.fg
                                                    bg: takeRow.info.bg
                                                    filled: takeRow.info.filled
                                                }
                                                Text {
                                                    id: takeCount
                                                    objectName: "takeMeasureCount"
                                                    x: takesBlock.colX(3)
                                                    width: takesBlock.colW(3)
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    text: String(takeRow.measures)
                                                    font.family: Theme.fontFamily
                                                    font.pixelSize: root.fzCount
                                                    font.weight: Font.DemiBold
                                                    font.features: { "tnum": 1 }
                                                    color: takeRow.measures > 0 ? Theme.text : Theme.textDim
                                                }
                                                Row {
                                                    id: takeActions
                                                    anchors.right: parent.right
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    spacing: Theme.s2
                                                    // Tout ce qui, dans la rangée, n'est pas le bouton de la ligne.
                                                    readonly property real extraW: (takeMore.visible ? takeMore.width + spacing : 0)
                                                        + takeRemove.width + spacing
                                                        + (takeRelink.visible ? takeRelink.width + spacing : 0)
                                                    SessionBar.LinkButton {
                                                        id: takeRelink
                                                        objectName: "takeRelinkLink"
                                                        visible: takeRow.relinkable
                                                        implicitHeight: root.controlH
                                                        textSize: root.fzBody
                                                        icon: "folder"
                                                        text: qsTr("Relier…")
                                                        enabled: !root.relinkBusy
                                                        opacity: root.relinkBusy ? 0.5 : 1
                                                        onClicked: root.relinkTake(takeRow.modelData)
                                                    }
                                                    SessionBar.OutlineButton {
                                                        objectName: "takeActionButton"
                                                        id: takeActionBtn
                                                        visible: !takeRow.missing
                                                        // Le remède de la règle R3 (session_rules.take_rule) :
                                                        // « Synchroniser », « Mesurer », « Calibrer » ou
                                                        // « Importer la mire ».
                                                        readonly property var remedy: takeRow.modelData.remedy || ({})
                                                        width: Math.max(0, Math.min(root.fz(160, 184), takeActions.parent.width
                                                            - takeActions.extraW - takesBlock.colX(3) - takeCount.contentWidth - Theme.s3))
                                                        implicitHeight: root.controlH
                                                        textSize: root.fzBody
                                                        // L'en-tête porte déjà ce geste (« Mesurer la prise 2 ») :
                                                        // un seul bouton bleu plein, celui de la ligne passe en
                                                        // secondaire (sixième juge).
                                                        solid: takeRow.isNext && !root.nextInHeader
                                                        text: String(remedy.label || "")
                                                        opacity: takeRow.showAction ? 1 : 0
                                                        Behavior on opacity { NumberAnimation { duration: root.hoverFade; easing.type: Easing.OutCubic } }
                                                        onClicked: remedy.kind === "sync" ? root.openTake(takeRow.modelData, 2)
                                                            : (remedy.kind === "measure" ? root.openTake(takeRow.modelData, 4)
                                                               : Sessions.runNextStep())
                                                    }
                                                    SessionBar.OutlineButton {
                                                        id: takeMore
                                                        objectName: "takeMoreButton"
                                                        width: root.controlH
                                                        implicitHeight: root.controlH
                                                        icon: "dots"
                                                        tooltipText: qsTr("Renommer ou déplacer la prise")
                                                        // Lot S : visible seulement s'il a quelque chose à
                                                        // proposer (une autre session où ranger la prise).
                                                        visible: root.moveTargets.length > 0
                                                        onClicked: {
                                                            takeMenu.take = takeRow.modelData
                                                            takeMenu.takeIndex = takeRow.index
                                                            root.takeMenuAnchor = takeLabel
                                                            root.placePopup(takeMenu, takeMore, true)
                                                            takeMenu.open()
                                                        }
                                                    }
                                                    // Lot S : une mauvaise prise s'enlève d'une croix.
                                                    SessionBar.OutlineButton {
                                                        id: takeRemove
                                                        objectName: "takeRemoveButton"
                                                        width: root.controlH
                                                        implicitHeight: root.controlH
                                                        icon: "close"
                                                        tooltipText: qsTr("Retirer la prise de la session")
                                                        Accessible.name: qsTr("Retirer la prise")
                                                        onClicked: root.removeTake(takeRow.modelData)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                }

                                // État vide : trois lignes fantômes, une phrase.
                                ColumnLayout {
                                    objectName: "takesEmpty"
                                    Layout.fillWidth: true
                                    visible: root.takes.length === 0
                                    spacing: Theme.s2

                                    Repeater {
                                        model: 3
                                        delegate: Item {
                                            required property int index
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: root.takeRowH
                                            opacity: 1 - index * 0.2
                                            Shape {
                                                anchors.fill: parent
                                                preferredRendererType: Shape.CurveRenderer
                                                ShapePath {
                                                    strokeColor: Theme.border2
                                                    strokeWidth: 1.5
                                                    strokeStyle: ShapePath.DashLine
                                                    dashPattern: [4, 4]
                                                    fillColor: "transparent"
                                                    PathRectangle {
                                                        x: 1; y: 1
                                                        width: takesCol.width - 2
                                                        height: root.takeRowH - 2
                                                        radius: Theme.radiusSm
                                                    }
                                                }
                                            }
                                            Rectangle {
                                                x: Theme.s4
                                                anchors.verticalCenter: parent.verticalCenter
                                                width: root.thumbW
                                                height: root.thumbH
                                                radius: Theme.radiusSm
                                                color: "transparent"
                                                border.color: Theme.border2
                                            }
                                            Repeater {
                                                model: [0.5, 0.6, 0.55, 0.4]
                                                delegate: Rectangle {
                                                    required property var modelData
                                                    required property int index
                                                    x: Theme.s4 + takesBlock.colX(index) + (index === 0 ? root.thumbW + Theme.s3 : 0)
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    width: (takesBlock.colW(index) - (index === 0 ? root.thumbW + Theme.s3 : 0)) * modelData
                                                    height: 10
                                                    radius: 5
                                                    color: Theme.border2
                                                }
                                            }
                                        }
                                    }

                                    Text {
                                        Layout.fillWidth: true
                                        Layout.topMargin: Theme.s2
                                        wrapMode: Text.WordWrap
                                        text: qsTr("Ajoutez ici les vidéos horaires des deux caméras : elles seront appariées gauche et droite automatiquement.")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: root.fzLead
                                        color: Theme.textMuted
                                    }
                                }
                            }
                        }

                        // ── 3 Export ─────────────────────────────────────
                        Rectangle {
                            id: exportBlock
                            objectName: "exportBlock"
                            visible: !root.showReport
                            Layout.fillWidth: true
                            implicitHeight: root.fz(88, 104)
                            radius: Theme.radiusLg
                            color: Theme.panel
                            border.color: Theme.border2

                            readonly property bool ready: root.totalMeasurements + root.totalObservations > 0

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: Theme.s6
                                anchors.rightMargin: Theme.s6
                                spacing: Theme.s5

                                BlockTitle { number: 3; title: qsTr("Export") }
                                Rectangle { Layout.preferredWidth: 1; Layout.preferredHeight: 28; color: Theme.border2 }
                                Text {
                                    objectName: "exportSummary"
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    text: exportBlock.ready
                                        ? (root.totalMeasurements > 0
                                            ? qsTr("%1  ·  %2").arg(root.fishText(root.totalFish))
                                                .arg(root.plural(root.totalMeasurements, qsTr("mesuré"), qsTr("mesurés")))
                                            : root.fishText(root.totalFish))
                                        : qsTr("Rien à exporter pour l'instant : mesurez au moins une prise.")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: root.fzLead
                                    color: exportBlock.ready ? Theme.text : Theme.textMuted
                                }
                                // Un seul « Exporter la session » à l'écran : en
                                // contour d'ordinaire, en action principale quand
                                // l'export est l'étape suivante (l'en-tête s'efface).
                                SessionBar.OutlineButton {
                                    objectName: "exportSessionButton"
                                    visible: exportBlock.ready && !root.exportIsNext
                                    implicitHeight: root.controlH
                                    textSize: root.fzBody
                                    icon: "download"
                                    text: qsTr("Exporter la session")
                                    tooltipText: qsTr("Ouvre l'export de la session dans Données.")
                                    onClicked: root.goToExport()
                                }
                                SessionBar.PrimaryAction {
                                    objectName: "exportSessionButton"
                                    visible: exportBlock.ready && root.exportIsNext
                                    implicitHeight: root.fz(48, 56)
                                    textSize: root.fz(17, 19)
                                    text: qsTr("Exporter la session")
                                    onClicked: root.goToExport()
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ── Menus ────────────────────────────────────────────────────────────

    // Menu de l'en-tête : ce qui existait déjà et sert encore.
    PopMenu {
        id: sessionMenu
        objectName: "sessionMenu"
        width: 340
        contentItem: ColumnLayout {
            spacing: 0
            SessionBar.MenuRow {
                icon: "user"
                text: root.annotatorName.length > 0
                    ? qsTr("Annotateur : %1").arg(root.annotatorName)
                    : qsTr("S'identifier comme annotateur…")
                onTriggered: {
                    sessionMenu.close()
                    if (typeof Annotator !== "undefined" && Annotator)
                        Annotator.requestDialog()
                }
            }
            SessionBar.MenuRow {
                objectName: "markDoneRow"
                visible: !root.sessionClosed
                icon: "flag"
                text: qsTr("Marquer terminée")
                onTriggered: { sessionMenu.close(); root.askMarkDone() }
            }
            // Une session terminée se corrige encore : on la rouvre.
            SessionBar.MenuRow {
                objectName: "reopenSessionRow"
                visible: root.sessionClosed
                icon: "refresh"
                text: qsTr("Rouvrir la session")
                onTriggered: {
                    sessionMenu.close()
                    if (typeof Sessions.reopenSelectedSession === "function")
                        Sessions.reopenSelectedSession()
                    else
                        Sessions.setSelectedStatus("active")
                }
            }
            SessionBar.MenuRow {
                icon: "folder"
                text: qsTr("Ouvrir le dossier des vidéos")
                requires: root.canOpenVideoFolder
                reason: root.noVideoFolderReason
                onTriggered: { sessionMenu.close(); Sessions.openSelectedFolder() }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: Theme.s1; Layout.bottomMargin: Theme.s1; color: Theme.border2 }
            SessionBar.MenuRow {
                objectName: "deleteSessionRow"
                icon: "trash"
                danger: true
                text: qsTr("Supprimer la session")
                requires: root.canDeleteSession
                reason: root.keepSessionReason
                onTriggered: { sessionMenu.close(); root.askDeleteSession() }
            }
        }
    }

    // Clic droit sur une carte de session : les trois gestes usuels, avec les
    // mêmes règles que le menu de l'en-tête.
    PopMenu {
        id: sessionCardMenu
        objectName: "sessionCardMenu"
        width: 300
        contentItem: ColumnLayout {
            spacing: 0
            SessionBar.MenuRow {
                objectName: "cardRenameRow"
                icon: "pencil"
                text: qsTr("Renommer")
                onTriggered: { sessionCardMenu.close(); root.startRename() }
            }
            SessionBar.MenuRow {
                objectName: "cardOpenFolderRow"
                icon: "folder"
                text: qsTr("Ouvrir le dossier des vidéos")
                requires: root.canOpenVideoFolder
                reason: root.noVideoFolderReason
                onTriggered: { sessionCardMenu.close(); Sessions.openSelectedFolder() }
            }
            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: Theme.s1; Layout.bottomMargin: Theme.s1; color: Theme.border2 }
            SessionBar.MenuRow {
                objectName: "cardDeleteRow"
                icon: "trash"
                danger: true
                text: qsTr("Supprimer la session")
                requires: root.canDeleteSession
                reason: root.keepSessionReason
                onTriggered: { sessionCardMenu.close(); root.askDeleteSession() }
            }
        }
    }

    // Nom d'une prise : le même champ que sous sa pastille.
    SessionBar.TakeRename {
        id: takeRename
        objectName: "takeRename"
        parent: root
    }
    property Item takeMenuAnchor: null

    // Menu « … » d'une prise : la nommer, ou la ranger dans une autre session
    // en un clic (le bouton n'existe que s'il y a une autre session).
    PopMenu {
        id: takeMenu
        objectName: "takeMenu"
        property var take: ({})
        property int takeIndex: -1
        // Sa hauteur suit son contenu (section Calibration, liste des
        // sessions) : le menu reste entier dans la page, remonté s'il le faut.
        function keepInside() {
            takeMenu.y = Math.max(Theme.s2, Math.min(takeMenu.y, root.height - takeMenu.implicitHeight - Theme.s2))
        }
        onOpened: keepInside()
        onImplicitHeightChanged: if (opened) keepInside()
        readonly property int measures: (Number(take.measurementCount) || 0) + (Number(take.observationCount) || 0)
        width: 340
        contentItem: ColumnLayout {
            spacing: 0
            SessionBar.MenuRow {
                objectName: "takeRenameRow"
                icon: "pencil"
                text: qsTr("Renommer")
                onTriggered: {
                    const take = takeMenu.take
                    takeMenu.close()
                    takeRename.openFor(root.takeMenuAnchor, take)
                }
            }
            Text {
                Layout.leftMargin: Theme.s3
                Layout.topMargin: Theme.s2
                Layout.bottomMargin: Theme.s1
                text: qsTr("Déplacer %1 vers :").arg(takeMenu.take.label || qsTr("la prise"))
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
            }
            Repeater {
                model: root.moveTargets
                delegate: SessionBar.MenuRow {
                    required property var modelData
                    icon: "folder"
                    text: modelData.name
                    objectName: "moveTargetRow"
                    onTriggered: {
                        const take = takeMenu.take
                        const index = takeMenu.takeIndex
                        takeMenu.close()
                        root.askMove(take, index, modelData)
                    }
                }
            }
        }
    }

    // Menu « … » d'une calibration (lot R) : refaire sa synchro ou son calcul,
    // mesurer aussi ses vidéos, en ajouter une.
    PopMenu {
        id: calMenu
        objectName: "calibrationMenu"
        property var cal: ({})
        width: 340
        contentItem: ColumnLayout {
            spacing: 0
            SessionBar.MenuRow {
                objectName: "calibrationMenuSync"
                visible: calMenu.cal.hasVideos === true
                icon: "refresh"
                text: calMenu.cal.synced === true ? qsTr("Refaire la synchro") : qsTr("Synchroniser la mire")
                onTriggered: {
                    calMenu.close()
                    root.openCalibration(2, calMenu.cal.number)
                }
            }
            SessionBar.MenuRow {
                objectName: "calibrationMenuCalibrate"
                visible: calMenu.cal.synced === true
                icon: "refresh"
                text: calMenu.cal.calibrated === true ? qsTr("Refaire la calibration") : qsTr("Calibrer")
                onTriggered: {
                    calMenu.close()
                    root.openCalibration(3, calMenu.cal.number)
                }
            }
            // Mire et poissons dans le même fichier : la paire se mesure aussi.
            SessionBar.MenuRow {
                objectName: "measureMireTooLink"
                visible: calMenu.cal.isDefault === true && root.api && Sessions.mireTakeOffer !== undefined
                         && Sessions.mireTakeOffer.available === true
                icon: "target"
                text: visible ? String(Sessions.mireTakeOffer.action || "") : ""
                onTriggered: {
                    calMenu.close()
                    addTakesDialog.openImport(Sessions.selectedName, "mireTake")
                }
            }
            // D17 : un autre réglage des caméras dans la même sortie. Sans
            // calibration calculée, seule la reprise d'une autre session est
            // proposée : l'entrée le dit (lot S3).
            SessionBar.MenuRow {
                objectName: "addCalibrationLink"
                icon: root.calib.calibrated === true ? "plus" : "folder"
                text: root.calib.calibrated === true ? qsTr("Ajouter une calibration")
                    : qsTr("Reprendre la calibration d'une autre session")
                onTriggered: {
                    calMenu.close()
                    copyCalibMenu.x = Math.max(Theme.s2, calMenu.x + calMenu.width - copyCalibMenu.width)
                    copyCalibMenu.y = calMenu.y
                    root.openAddCalibration(null, root.calib.calibrated === true ? "newCalib" : "", false)
                }
            }
        }
    }

    // Reprendre la calibration d'une autre session déjà calibrée.
    PopMenu {
        id: copyCalibMenu
        objectName: "copyCalibrationMenu"
        // + la calibration d'avant la mise à jour, si l'ancien établi en portait une.
        readonly property var targets: root.moveTargets.filter(function(t) {
            return t.calibrated === undefined || t.calibrated === true
        }).concat(root.api && Sessions.calibrationBackups ? Sessions.calibrationBackups : [])
        // Lot S2 : mode de la fenêtre Importer pour la mire d'un autre
        // réglage ; vide, seule la reprise d'une autre session est proposée.
        property string importMode: ""
        onClosed: importMode = ""
        width: 380
        contentItem: ColumnLayout {
            spacing: 0
            SessionBar.MenuRow {
                objectName: "addCalibrationImportRow"
                visible: copyCalibMenu.importMode.length > 0
                icon: "plus"
                text: qsTr("Importer une mire (autre réglage)")
                onTriggered: {
                    const mode = copyCalibMenu.importMode
                    copyCalibMenu.close()
                    addTakesDialog.openImport(root.sessionName, mode)
                }
            }
            Text {
                Layout.leftMargin: Theme.s3
                Layout.topMargin: Theme.s2
                Layout.bottomMargin: Theme.s1
                text: copyCalibMenu.targets.length > 0
                    ? qsTr("Reprendre la calibration de :")
                    : qsTr("Aucune autre session calibrée pour l'instant.")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
            }
            Repeater {
                model: copyCalibMenu.targets
                delegate: SessionBar.MenuRow {
                    required property var modelData
                    icon: "checkCircle"
                    text: modelData.name
                    objectName: "copyCalibrationRow"
                    onTriggered: {
                        const source = modelData
                        copyCalibMenu.close()
                        root.askCopyCalibration(source)
                    }
                }
            }
        }
    }

    // Tri de la liste : une clé, un sens.
    PopMenu {
        id: sortMenu
        objectName: "sessionSortMenu"
        width: 280
        contentItem: ColumnLayout {
            spacing: 0
            Repeater {
                model: root.sortChoices
                delegate: ChoiceRow {
                    required property var modelData
                    objectName: "sortChoice"
                    text: modelData.text
                    checked: root.hasListApi && root.listApi.sortKey === modelData.key
                    onTriggered: root.listApi.setSort(modelData.key)
                }
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.topMargin: Theme.s1
                Layout.bottomMargin: Theme.s1
                implicitHeight: 1
                color: Theme.border
            }
            ChoiceRow {
                objectName: "sortAscending"
                text: qsTr("Croissant")
                checked: root.hasListApi && root.listApi.descending === false
                onTriggered: if (root.listApi.descending) root.listApi.toggleDirection()
            }
            ChoiceRow {
                objectName: "sortDescending"
                text: qsTr("Décroissant")
                checked: root.hasListApi && root.listApi.descending === true
                onTriggered: if (!root.listApi.descending) root.listApi.toggleDirection()
            }
        }
    }

    // Filtre par lieu : les lieux des sessions existantes.
    PopMenu {
        id: siteMenu
        objectName: "sessionSiteMenu"
        readonly property var sites: root.hasListApi && root.listApi.sites ? root.listApi.sites : []
        width: 280
        contentItem: ColumnLayout {
            spacing: 0
            ChoiceRow {
                objectName: "siteChoiceAll"
                text: qsTr("Tous les lieux")
                checked: root.hasListApi && String(root.listApi.site || "").length === 0
                onTriggered: {
                    root.listApi.site = ""
                    siteMenu.close()
                }
            }
            ListView {
                Layout.fillWidth: true
                implicitHeight: Math.min(contentHeight, 40 * 8)
                clip: true
                model: siteMenu.sites
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                delegate: ChoiceRow {
                    required property var modelData
                    objectName: "siteChoice"
                    width: ListView.view ? ListView.view.width : 0
                    text: String(modelData)
                    checked: root.hasListApi && root.listApi.site === String(modelData)
                    onTriggered: {
                        root.listApi.site = String(modelData)
                        siteMenu.close()
                    }
                }
            }
        }
    }

    // Filtre par période : cette semaine, ce mois, ou deux dates.
    PopMenu {
        id: periodMenu
        objectName: "sessionPeriodMenu"
        width: 300
        readonly property bool datesValid: root.dayValid(periodFrom.text) && root.dayValid(periodTo.text)
                                           && (periodFrom.text.length > 0 || periodTo.text.length > 0)
        function applyDates() {
            if (!periodMenu.datesValid)
                return
            root.listApi.setCustomPeriod(periodFrom.text, periodTo.text)
            periodMenu.close()
        }
        onAboutToShow: {
            periodFrom.text = root.hasListApi ? String(root.listApi.dateFrom || "") : ""
            periodTo.text = root.hasListApi ? String(root.listApi.dateTo || "") : ""
        }
        contentItem: ColumnLayout {
            spacing: 0
            Repeater {
                model: root.periodChoices
                delegate: ChoiceRow {
                    required property var modelData
                    objectName: "periodChoice"
                    text: modelData.text
                    checked: root.hasListApi && root.listApi.period === modelData.key
                    onTriggered: {
                        root.listApi.period = modelData.key
                        periodMenu.close()
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.topMargin: Theme.s1
                Layout.bottomMargin: Theme.s2
                implicitHeight: 1
                color: Theme.border
            }
            ChoiceRow {
                objectName: "periodChoiceCustom"
                text: qsTr("Choisir")
                checked: root.hasListApi && root.listApi.period === "custom"
                onTriggered: periodFrom.forceActiveFocus()
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: Theme.s3
                Layout.rightMargin: Theme.s3
                Layout.bottomMargin: Theme.s2
                spacing: Theme.s2
                AppTextField {
                    id: periodFrom
                    objectName: "periodFromField"
                    Layout.fillWidth: true
                    implicitHeight: root.fz(36, 40)
                    font.pixelSize: root.fzMeta
                    placeholderText: qsTr("du AAAA-MM-JJ")
                    Accessible.name: qsTr("Début de la période")
                    Keys.onReturnPressed: periodMenu.applyDates()
                    Keys.onEnterPressed: periodMenu.applyDates()
                }
                AppTextField {
                    id: periodTo
                    objectName: "periodToField"
                    Layout.fillWidth: true
                    implicitHeight: root.fz(36, 40)
                    font.pixelSize: root.fzMeta
                    placeholderText: qsTr("au AAAA-MM-JJ")
                    Accessible.name: qsTr("Fin de la période")
                    Keys.onReturnPressed: periodMenu.applyDates()
                    Keys.onEnterPressed: periodMenu.applyDates()
                }
                FilterChip {
                    objectName: "periodApply"
                    width: root.fz(36, 40)
                    icon: "check"
                    tip: qsTr("Appliquer ces dates")
                    active: periodMenu.datesValid
                    enabled: periodMenu.datesValid
                    onToggled: periodMenu.applyDates()
                }
            }
        }
    }

    AddTakesDialog { id: addTakesDialog }

    // « Exporter ces sessions » : un seul jeu fusionné, découpé par session.
    // Chargé au premier usage (la page vit aussi sans ProTools, dans les tests).
    Loader {
        id: multiExportLoader
        objectName: "multiExportLoader"
        active: false
        sourceComponent: Component {
            Dialog {
                id: multiExportDialog
                objectName: "multiExportDialog"
                property var ids: []
                readonly property bool mine: typeof ProTools !== "undefined" && ProTools.lastExport.kind === "sessions"
                readonly property string status: mine ? String(ProTools.lastExport.status) : ""
                // Une partie promise manque : jamais « terminé » sans le dire
                // (même lecture que la fenêtre de fin de DataExportTab).
                readonly property bool incomplete: mine && ProTools.lastExport.incomplete === true
                function openFor(list) {
                    ids = list
                    open()
                }
                parent: Overlay.overlay
                modal: true
                width: Theme.dialogWidth(620, parent ? parent.width : 0)
                x: Math.round(((parent ? parent.width : width) - width) / 2)
                y: Math.round(((parent ? parent.height : height) - height) / 2)
                padding: Theme.s5
                closePolicy: ProTools.busy ? Popup.NoAutoClose : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
                background: Rectangle {
                    color: Theme.elevated
                    radius: Theme.radiusMd
                    border.color: Theme.border
                }
                header: Text {
                    objectName: "multiExportTitle"
                    text: multiExportDialog.status === "success" && multiExportDialog.incomplete
                        ? qsTr("Export incomplet")
                        : qsTr("Exporter %1 sessions").arg(multiExportDialog.ids.length)
                    leftPadding: Theme.s5
                    topPadding: Theme.s5
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzXl
                    font.weight: Font.DemiBold
                    color: Theme.text
                }
                contentItem: ColumnLayout {
                    spacing: Theme.s3
                    // Ce que contient vraiment l'export, au format choisi :
                    // la phrase vient du noyau d'export (un dossier par
                    // session en CSV ; sinon un jeu découpé par session
                    // entière seulement à partir de trois sessions).
                    Text {
                        objectName: "multiExportNote"
                        Layout.fillWidth: true
                        visible: text.length > 0
                        wrapMode: Text.WordWrap
                        text: typeof ProTools !== "undefined" ? String(ProTools.multiExportNote || "") : ""
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzMd
                        color: Theme.textMuted
                    }
                    TrainingExportChoices {
                        id: multiChoices
                        Layout.fillWidth: true
                        enabledChoices: !ProTools.busy
                    }
                    // Vidéos absentes : on le dit, et on peut continuer sans elles.
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: multiExportDialog.mine && ProTools.sessionExportState === "missing"
                        spacing: Theme.s2
                        Text {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: ProTools.missingMediaMessage
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fzMd
                            color: Theme.warn
                        }
                        GhostButton {
                            text: qsTr("Continuer avec les vidéos disponibles")
                            onClicked: ProTools.continueSessionExport()
                        }
                    }
                    ExportProgressRow { Layout.fillWidth: true }
                    Text {
                        objectName: "multiExportStatus"
                        Layout.fillWidth: true
                        visible: multiExportDialog.mine && (multiExportDialog.status === "error"
                            || multiExportDialog.status === "cancelled" || multiExportDialog.status === "success")
                        wrapMode: Text.WordWrap
                        text: multiExportDialog.status === "success"
                            ? (multiExportDialog.incomplete
                                ? qsTr("Les sessions ont été exportées en partie dans ce dossier :")
                                : qsTr("Export terminé dans ce dossier :"))
                            : String(ProTools.lastExport.error || "")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzMd
                        font.weight: multiExportDialog.incomplete ? Font.DemiBold : Font.Normal
                        color: multiExportDialog.status === "success"
                            ? (multiExportDialog.incomplete ? Theme.warn : Theme.ok)
                            : (multiExportDialog.status === "error" ? Theme.danger : Theme.textMuted)
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: multiExportDialog.status === "success"
                        wrapMode: Text.WrapAnywhere
                        text: String(ProTools.lastExport.directory || "")
                        font.family: Theme.monoFamily
                        font.pixelSize: Theme.fzXs
                        color: Theme.textDim
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: multiExportDialog.status === "success" && String(ProTools.lastExport.warning || "").length > 0
                        wrapMode: Text.WordWrap
                        text: String(ProTools.lastExport.warning || "")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzMd
                        color: Theme.warn
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: Theme.s2
                        spacing: Theme.s2
                        PrimaryButton {
                            objectName: "multiExportStart"
                            visible: multiExportDialog.status !== "success"
                            text: ProTools.busy ? qsTr("Export en cours…") : qsTr("Exporter")
                            requires: !ProTools.busy && multiExportDialog.ids.length >= 2
                            disabledReason: qsTr("Un export est déjà en cours.")
                            onClicked: ProTools.exportSessions(multiExportDialog.ids)
                        }
                        PrimaryButton {
                            objectName: "multiExportOpenFolder"
                            visible: multiExportDialog.status === "success"
                            text: qsTr("Ouvrir le dossier")
                            onClicked: ProTools.openLastExportFolder()
                        }
                        Item { Layout.fillWidth: true }
                        GhostButton {
                            text: qsTr("Fermer")
                            enabled: !ProTools.busy
                            onClicked: multiExportDialog.close()
                        }
                    }
                }
            }
        }
    }

    ConfirmDialog { id: confirm; objectName: "sessionsConfirmDialog" }

    // ── Formulaire « Nouvelle session » ──────────────────────────────────
    Dialog {
        id: newSessionDialog
        objectName: "newSessionDialog"   // repère pour les tests de chargement
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Theme.dialogWidth(480, root.windowWidth)
        padding: Theme.s6
        enter: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 220; easing.type: Easing.OutCubic }
                NumberAnimation { property: "scale"; from: 0.98; to: 1; duration: 220; easing.type: Easing.OutCubic }
            }
        }
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        // Le clavier va au premier champ : on tape le nom tout de suite.
        onOpened: newSessionName.forceActiveFocus()
        // Entrée dans un champ = « Créer la session », si le formulaire est
        // complet ; sinon rien (le bouton dit ce qui manque).
        function submit() {
            if (!root.api || !Sessions.formValid)
                return
            Sessions.createSession()
            newSessionDialog.close()
        }

        background: Rectangle {
            color: Theme.elevated
            radius: Theme.radiusLg
            border.color: Theme.border2
            border.width: 1
        }

        contentItem: ColumnLayout {
            spacing: Theme.s3

            Text {
                text: qsTr("Nouvelle session")
                font.family: Theme.fontFamily
                font.pixelSize: root.fz(24, 24)
                font.weight: Font.DemiBold
                color: Theme.text
            }

            AppLabel {
                Layout.fillWidth: true
                text: qsTr("Le lieu et la date sont obligatoires : sans eux, les observations ne sont ni retrouvables ni publiables. Les vidéos viennent ensuite.")
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
                wrapMode: Text.WordWrap
            }

            AppLabel {
                text: qsTr("Nom de la session (facultatif)")
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
            }
            AppTextField {
                id: newSessionName
                objectName: "newSessionNameField"
                Layout.fillWidth: true
                placeholderText: qsTr("ex. Passe de Toliara - matin")
                text: root.api ? Sessions.formName : ""
                onTextEdited: Sessions.formName = text
                onAccepted: newSessionDialog.submit()
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.s2
                AppLabel {
                    Layout.fillWidth: true
                    text: qsTr("Lieu (obligatoire)")
                    font.pixelSize: Theme.fzMd
                    color: Theme.warn
                }
                InfoDot {
                    diameter: 16
                    text: qsTr("Le site de plongée ou le point de dépôt du banc de caméras. C'est ce qui permet ensuite de comparer des sessions entre elles et de regrouper les observations par lieu.")
                }
            }
            AppTextField {
                Layout.fillWidth: true
                placeholderText: qsTr("ex. Récif Nord")
                text: root.api ? Sessions.formSite : ""
                onTextEdited: Sessions.formSite = text
                onAccepted: newSessionDialog.submit()
            }

            AppLabel {
                text: qsTr("Date de la sortie (obligatoire), AAAA-MM-JJ")
                font.pixelSize: Theme.fzMd
                color: Theme.warn
            }
            AppTextField {
                Layout.fillWidth: true
                placeholderText: "2026-08-20"
                font.family: Theme.monoFamily
                text: root.api ? Sessions.formDate : ""
                onTextEdited: Sessions.formDate = text
                onAccepted: newSessionDialog.submit()
            }

            AppLabel {
                text: qsTr("Notes (facultatif)")
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
            }
            AppTextField {
                Layout.fillWidth: true
                placeholderText: qsTr("météo, profondeur, matériel…")
                text: root.api ? Sessions.formNotes : ""
                onTextEdited: Sessions.formNotes = text
                onAccepted: newSessionDialog.submit()
            }

            AppLabel {
                Layout.fillWidth: true
                visible: root.api && Sessions.formHint.length > 0
                text: root.api ? Sessions.formHint : ""
                font.pixelSize: Theme.fzMd
                color: Theme.warn
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: Theme.s2
                spacing: Theme.s3

                Item { Layout.fillWidth: true }

                SessionBar.OutlineButton {
                    text: qsTr("Annuler")
                    onClicked: newSessionDialog.close()
                }

                SessionBar.PrimaryAction {
                    implicitHeight: 40
                    text: qsTr("Créer la session")
                    requires: root.api && Sessions.formValid
                    disabledReason: root.api ? Sessions.formHint : ""
                    onClicked: newSessionDialog.submit()
                }
            }
        }
    }

    Component.onCompleted: {
        arrival.start()
        if (api && typeof Sessions.refresh === "function")
            Sessions.refresh()
        requestThumbnails()
    }
    // Page gardée après la première visite (`Main.qml`) : chaque retour
    // redemande les vignettes ; la liste, elle, est relue par
    // `App.currentPage` (app_controller, PAGE_SESSIONS).
    onVisibleChanged: if (visible) requestThumbnails()
}
