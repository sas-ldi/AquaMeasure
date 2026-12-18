import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Fiche du poisson (lot U, prototype validé le 17/12/2026). Un en-tête, des
// sections séparées par un filet, un pied.
//   En-tête : « Poisson 1 » ou « Nouveau poisson », le menu « … » des gestes
//   rares, la croix ; dessous, UNE ligne d'état, seul endroit où vit
//   « enregistré / modifié / non enregistré ».
//   Espèce : une recherche sur les trois rangs ; famille et genre s'écrivent
//   d'eux-mêmes sous le champ.
//   Longueur : la valeur, ou les pastilles A et B tant qu'on mesure.
//   Comportements (poisson enregistré) : FishEventsPanel.
//   Pied : « Enregistrer », seulement s'il y a quelque chose à enregistrer.
// Trois tailles de texte (fzSm, fzMd, fzXl) et deux couleurs (accent, warn).
// La fiche reste ouverte après « Enregistrer » : on marque tout de suite.
Item {
    id: root
    objectName: "fishWorkflowPanel"
    // Fiche logée dans le rail de droite (la page le dit) ; `narrow` reste
    // lu par la page, la fiche se règle sur sa largeur réelle.
    property bool docked: false
    property bool narrow: false
    readonly property bool hasFish: Data.draftActive || Data.selectedAnnId.length > 0
    readonly property bool isSaved: Data.selectedAnnId.length > 0
    readonly property bool selectedBoxAvailable: Data.selectedBoxIndex >= 0
        && Data.selectedBoxIndex < Fish.lastBoxCount
    // Lu par la page ; le registre dit déjà le nombre de poissons.
    property int measuredOnTake: 0
    // Hauteur de l'état vide.
    readonly property real emptyHeight: emptyState.implicitHeight

    // Le clavier revient à la vidéo : fiche refermée, ou poisson enregistré
    // (la fiche reste alors ouverte sur lui).
    signal closed()

    readonly property string saveShortcutText: qsTr("Ctrl+Entrée")

    // ── Suivi : un seul état, lu chez FishController (contrat du lot U) ──
    readonly property string followState: Fish.followState
    readonly property bool following: root.followState.length > 0
    readonly property string followBusyText: qsTr("Arrêtez d'abord le suivi en cours.")

    function syncTaxonFields() {
        speciesField.syncFromModel()
    }
    // Le geste unique d'enregistrement : bouton et raccourci passent ici.
    // Une espèce tapée qui ne correspond à rien n'est jamais enregistrée
    // (relecture du lot M) : la fiche reste ouverte et le dit ; enregistrer
    // sans espèce est un second geste, explicite (saveWithoutSpecies).
    function saveFish() {
        return root._save(false)
    }
    function saveWithoutSpecies() {
        return root._save(true)
    }
    function _save(withoutSpecies) {
        if (!saveButton.requires)
            return false
        if (root.speciesUnknown && !withoutSpecies)
            return false
        // Longueur douteuse : rien ne part tant que la personne ne l'a pas
        // gardée ou reprise. Le bloc du doute se montre et le dit.
        if (root.doubtWaiting) {
            root.doubtAsked = true
            workflowFlick.contentY = Math.max(0, Math.min(doubtBlock.mapToItem(cards, 0, 0).y,
                workflowFlick.contentHeight - workflowFlick.height))
            // Ctrl+Entrée retenu se dit (recette du 29/11 : rien enregistré,
            // aucun message) : la décision attend dans le bloc orange.
            if (typeof App !== "undefined")
                App.notify("warning", root.doubtSaveMessage, "")
            return false
        }
        root._saveWithoutSpecies = withoutSpecies
        speciesField.closeList()
        // Premier enregistrement sans annotateur : on demande le nom, une
        // fois, sur une ligne de la fiche (« Plus tard » enregistre quand même).
        if (root.annotatorMissing && !root._annotatorAsked) {
            root._saveAfterAnnotator = true
            root.askAnnotator()
            return false
        }
        // « Enregistrer sans espèce » : l'espèce part vide, le poisson reste
        // « non identifié », à identifier plus tard. Jamais NA : NA dit « non
        // identifiable », un choix explicite dans la liste, pas un oubli.
        // Jamais non plus le texte tapé, ni le genre ou la famille proposés
        // par Fishial (recette du 30/11 : « Diplodus, au genre seulement »
        // après « Enregistrer sans espèce »).
        if (withoutSpecies && root.speciesUnknown) {
            Data.saveFish("", "", "")
            root.syncTaxonFields()
            return true
        }
        Data.saveFish(Data.editFamily, Data.editGenus, Data.editSpecies)
        root.syncTaxonFields()
        return true
    }

    // ── Annotateur ───────────────────────────────────────────────────────
    // Plus de dialogue au lancement : tant qu'aucun nom n'est donné, un lien
    // discret le rappelle dans la fiche, et le premier enregistrement le
    // demande. L'ORCID se renseigne dans Préférences, Identité.
    readonly property bool _annotatorApi: typeof Annotator !== "undefined" && Annotator !== null
    readonly property bool annotatorMissing: root._annotatorApi && Annotator.needsIdentity === true
    property bool askingAnnotator: false
    property bool _annotatorAsked: false
    property bool _saveAfterAnnotator: false
    property bool _saveWithoutSpecies: false
    property string annotatorError: ""
    function askAnnotator() {
        const names = root._annotatorApi && Annotator.suggestedNames ? Annotator.suggestedNames : []
        annotatorField.text = names.length > 0 ? String(names[0]) : ""
        root.annotatorError = ""
        root.askingAnnotator = true
        root._annotatorAsked = true
        workflowFlick.contentY = Math.max(0, workflowFlick.contentHeight - workflowFlick.height)
        annotatorField.forceActiveFocus()
        annotatorField.selectAll()
    }
    function _afterAnnotator() {
        root.askingAnnotator = false
        const save = root._saveAfterAnnotator
        root._saveAfterAnnotator = false
        if (save)
            root._save(root._saveWithoutSpecies)
    }
    function confirmAnnotator() {
        const name = annotatorField.text.trim()
        if (name.length > 0 && root._annotatorApi && !Annotator.createAnnotator(name, "")) {
            root.annotatorError = Annotator.statusText && Annotator.statusText.length > 0
                ? Annotator.statusText : qsTr("Nom refusé : essayez-en un autre.")
            return
        }
        root._afterAnnotator()
    }
    function skipAnnotator() {
        root._afterAnnotator()
    }
    // Referme la fiche : plus rien de choisi ni en modification sur la vidéo.
    function closeFiche() {
        if (root.following) {
            root._say(root.followBusyText)
            return false
        }
        // Une fiche enregistrée modifiée demande d'abord quoi faire.
        if (root.isSaved)
            Data.clearSelection()
        else
            Data.abandonFiche()
        if (Data.leaveAsked)
            return false
        root.syncTaxonFields()
        root.closed()
        return true
    }
    Connections {
        target: Data
        // Pendant la frappe, l'état « Modifié » change à chaque lettre : le
        // champ n'est pas réécrit sous les doigts (un champ vidé reprenait le
        // genre). Ctrl+Z dans le champ resynchronise lui-même (undoRequested).
        function onMeasureUndoChanged() {
            if (!speciesField.editing)
                Qt.callLater(root.syncTaxonFields)
        }
        function onSelectedAnnIdChanged() {
            root._taxonBefore = null
            Qt.callLater(root.syncTaxonFields)
        }
        function onSelectedBoxIndexChanged() {
            root._taxonBefore = null
            Qt.callLater(root.syncTaxonFields)
        }
    }

    // Enregistrement abouti : la ligne d'état le dit (« Enregistré »), la
    // fiche reste ouverte sur ce poisson et le clavier revient à la vidéo.
    // M et B marchent tout de suite, sans rechoisir le poisson.
    property bool saveGuard: false
    Timer { id: saveGuardTimer; interval: Theme.measureSaveGuardMs; onTriggered: root.saveGuard = false }
    Connections {
        target: Data
        ignoreUnknownSignals: true
        function onFishSaved(annId, message) {
            // Seule la fiche de la fenêtre affichée, sur la page Mesure, réagit.
            const win = root.Window.window
            if (!win || !win.visible || (typeof App !== "undefined" && App.currentPage !== 4))
                return
            // Poisson enregistré en arrière-plan pendant que la personne en
            // ouvrait un autre : la fiche de cet autre poisson reste telle
            // quelle, un message dit ce qui vient d'être écrit.
            if (Data.draftActive || Data.selectedAnnId !== annId) {
                if (typeof App !== "undefined")
                    App.notify("success", message, "")
                return
            }
            // Les puces ignorent le clic un instant : un double-clic sur
            // « Enregistrer » ne lance pas un suivi.
            root.saveGuard = true
            saveGuardTimer.restart()
            // La fiche repart de l'état écrit : plus rien n'est « modifié ».
            root._ficheKey = ""
            root._watchFiche()
            root.closed()
        }
    }

    // Ctrl+Entrée : libre partout (Entrée valide les champs, Ctrl+S est la
    // copie de la calibration, les lettres sont aux marqueurs). Il marche
    // aussi pendant la saisie de l'espèce : on tape le nom, puis Ctrl+Entrée.
    // Jamais muet (jeu par profil du 07/12 : en « vidéos en grand », Ctrl+E et
    // Ctrl+Entrée ne faisaient rien, sans un mot) : un raccourci qui ne peut
    // rien faire dit pourquoi, et la fiche cachée se montre d'abord.
    signal revealRequested()
    // Entrée ou Échap dans le champ Espèce : le clavier revient à la vidéo
    // (sinon la lettre d'un événement s'écrivait dans le champ).
    signal keyboardReleased()
    // Lot S : clic sur la pastille du détecteur, la page ouvre le tiroir.
    signal modelListRequested()
    function _say(text) {
        if (typeof App !== "undefined" && App && text.length > 0)
            App.notify("info", text, "")
    }
    readonly property string noFishText: qsTr("Choisissez d'abord un poisson : cliquez son cadre, ou tracez-en un.")
    function saveFromShortcut() {
        if (!root.hasFish) {
            root._say(root.noFishText)
            return false
        }
        if (!root.visible)
            root.revealRequested()
        if (!saveButton.actionable) {
            root._say(saveButton.disabledReason)
            return false
        }
        return root.saveFish()
    }
    Shortcut {
        objectName: "saveFishShortcut"
        sequences: ["Ctrl+Return", "Ctrl+Enter"]
        context: Qt.WindowShortcut
        enabled: typeof App === "undefined" || App.currentPage === 4
        onActivated: root.saveFromShortcut()
    }

    // Ctrl+E : le clavier va au champ Espèce, texte sélectionné, sans
    // reprendre la souris après le pointage.
    function focusSpeciesField() {
        if (!root.hasFish) {
            root._say(root.noFishText)
            return false
        }
        if (root.following) {
            root._say(root.followBusyText)
            return false
        }
        if (!root.visible) {
            // Fiche repliée : elle se montre, puis prend le clavier.
            root.revealRequested()
            Qt.callLater(root._focusInput)
            return true
        }
        return root._focusInput()
    }
    function _focusInput() {
        if (!root.visible)
            return false
        workflowFlick.contentY = 0
        speciesField.focusInput()
        return true
    }
    Shortcut {
        objectName: "focusSpeciesShortcut"
        sequences: ["Ctrl+E"]
        context: Qt.WindowShortcut
        enabled: typeof App === "undefined" || App.currentPage === 4
        onActivated: root.focusSpeciesField()
    }

    // ── Titre : le numéro du registre, le même que sur l'image ───────────
    // Le nom du poisson n'est écrit qu'une fois, dans le champ Espèce.
    // Lu dans le registre (rôle `fishNumber`), où que soit la vidéo.
    Instantiator {
        id: registryNumbers
        model: Data.registry
        delegate: QtObject {
            required property string annId
            required property int fishNumber
        }
        onObjectAdded: root._numbersStamp += 1
        onObjectRemoved: root._numbersStamp += 1
    }
    property int _numbersStamp: 0
    readonly property string fishNumber: {
        if (!root.isSaved || root._numbersStamp < 0)
            return ""
        for (let i = 0; i < registryNumbers.count; ++i) {
            const row = registryNumbers.objectAt(i)
            if (row && row.annId === Data.selectedAnnId)
                return row.fishNumber > 0 ? String(row.fishNumber) : ""
        }
        return ""
    }
    readonly property string ficheTitle: !root.isSaved ? qsTr("Nouveau poisson")
        : (root.fishNumber.length > 0 ? qsTr("Poisson %1").arg(root.fishNumber) : qsTr("Poisson"))

    // ── Taxonomie : trois rangs, une recherche ───────────────────────────
    function _rank(value) {
        const v = String(value || "").trim()
        return v.length > 0 && v !== Data.naLabel && v !== "-" ? v : ""
    }
    // « Papillon cocher (Chaetodon auriga) » : nom commun, nom scientifique.
    function _common(label) {
        const t = String(label || "")
        const p = t.lastIndexOf(" (")
        return p > 0 && t.endsWith(")") ? t.substring(0, p) : t
    }
    function _latin(label) {
        const t = String(label || "")
        const p = t.lastIndexOf(" (")
        return p > 0 && t.endsWith(")") ? t.substring(p + 2, t.length - 1) : t
    }
    // Une liste sur les trois rangs (`Data.taxonSearchOptions` : `label`,
    // `rank` 0 famille, 1 genre, 2 espèce), jamais réduite par un rang choisi.
    readonly property var taxonOptions: {
        const out = []
        const all = Data.taxonSearchOptions
        for (let i = 0; i < all.length; ++i) {
            const text = all[i].label
            if (text.length === 0 || text === Data.naLabel)
                continue
            const common = root._common(text)
            const latin = root._latin(text)
            out.push({ text: text, common: common === latin ? "" : common, latin: latin, rank: all[i].rank })
        }
        return out
    }
    readonly property var _speciesKeys: {
        const keys = ({})
        const list = root.taxonOptions
        for (let i = 0; i < list.length; ++i) {
            if (list[i].rank !== 2)
                continue
            keys[list[i].text.toLowerCase()] = true
            keys[list[i].latin.toLowerCase()] = true
            if (list[i].common.length > 0)
                keys[list[i].common.toLowerCase()] = true
        }
        return keys
    }
    // Les trois rangs d'avant la saisie : relevés à l'entrée dans le champ
    // (la frappe les change lettre à lettre), puis après chaque choix fait
    // sans quitter le champ. Ctrl+Z
    // remet ainsi l'espèce d'avant, jamais le texte tapé pour la chercher.
    property var _taxonBefore: null
    function _ranksNow() {
        return [Data.editFamily, Data.editGenus, Data.editSpecies]
    }
    function _noteTaxonChoice(before) {
        Data.noteSpeciesChoice(before[0], before[1], before[2])
        root._taxonBefore = root._ranksNow()
    }
    function chooseTaxon(text, rank) {
        const before = root._taxonBefore || root._ranksNow()
        Data.chooseTaxonRank(rank, text)
        // Genre ou famille choisis seuls : les rangs plus fins se vident.
        if (rank < 2 && String(Data.editSpecies || "").length > 0)
            Data.setSpeciesFilter("")
        if (rank < 1 && String(Data.editGenus || "").length > 0)
            Data.setGenusFilter("")
        root._noteTaxonChoice(before)
        root.syncTaxonFields()
    }
    // Ce que montre le champ : le rang le plus fin connu, par son nom commun.
    readonly property string fieldDisplay: {
        const species = String(Data.editSpecies || "").trim()
        if (species.length > 0)
            return species === Data.naLabel ? Theme.unidentifiableLabel : root._common(species)
        const genus = root._rank(Data.editGenus)
        if (genus.length > 0)
            return root._common(genus)
        const family = root._rank(Data.editFamily)
        if (family.length > 0)
            return root._common(family)
        // Aucun taxon : un rang NA, choix de l'observateur, rend le poisson
        // « Non identifiable » (mêmes mots que le registre et les exports) ;
        // sinon le champ reste vide, à remplir.
        return Data.editFamily === Data.naLabel || Data.editGenus === Data.naLabel
            ? Theme.unidentifiableLabel : ""
    }
    // « Acanthuridae › Acanthurus lineatus » : la famille et le genre remplis
    // d'eux-mêmes se lisent sous le champ, sans rien ouvrir.
    readonly property string taxonLineText: {
        const family = root._latin(root._rank(Data.editFamily))
        const species = root.speciesUnknown ? "" : root._rank(Data.editSpecies)
        const fine = root._latin(species.length > 0 ? species : root._rank(Data.editGenus))
        const esc = function(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;") }
        if (fine.length === 0)
            return esc(family)
        return (family.length > 0 ? esc(family) + " › " : "") + "<i>" + esc(fine) + "</i>"
    }
    // Propositions de la machine pour un poisson nouveau : celle qui n'est
    // pas entrée dans le champ, puis les autres, chacune prise d'un clic.
    readonly property var proposals: {
        const out = []
        if (!Data.draftActive)
            return out
        const first = String(Data.draftFishialSuggestion || "")
        if (first.length > 0)
            out.push({ name: root._common(first), full: first, alt: -1,
                       percent: Math.round(100 * Data.draftFishialConfidence) })
        const alts = Data.draftFishialAlternatives || []
        for (let i = 0; i < alts.length; ++i)
            out.push({ name: root._common(alts[i].species), full: String(alts[i].species), alt: i,
                       percent: Math.round(100 * alts[i].confidence) })
        return out
    }
    function takeProposal(alt) {
        const before = root._taxonBefore || root._ranksNow()
        if (alt < 0)
            Data.acceptFishialSuggestion()
        else
            Data.applyFishialAlternative(alt)
        root._noteTaxonChoice(before)
        root.syncTaxonFields()
    }
    readonly property string proposalSource: {
        if (!Data.draftActive || Data.draftFishialSourceText.length === 0)
            return ""
        // Proposition prise : sa source. Rien de retenu par la liste de
        // référence : « hésite », sans nom.
        if (!Data.draftFishialUnsure
                || (Data.draftFishialSuggestion.length === 0 && Data.draftFishialSpecies.length > 0))
            return Data.draftFishialSourceText
        return Data.draftFishialSource === "library" ? qsTr("Votre bibliothèque hésite")
            : (Data.draftFishialSource === "detector" ? qsTr("Le détecteur hésite")
                                                      : qsTr("Fishial hésite"))
    }

    // ── Longueur et points ───────────────────────────────────────────────
    readonly property real lengthMm: Data.editMeasurementMm > 0 ? Data.editMeasurementMm
        : (Measure.distanceMm > 0 ? Measure.distanceMm : 0)
    // Le chiffre glisse vers sa nouvelle valeur (400 ms) au lieu de sauter.
    property real shownMm: root.lengthMm
    Behavior on shownMm {
        enabled: root.lengthMm > 0 && root.shownMm > 0
        NumberAnimation { duration: Theme.motionSlow + Theme.s6 * 4; easing.type: Theme.easeOut }
    }
    function formatMm(mm) {
        return Number(mm).toLocaleString(Qt.locale("fr_FR"), "f", 1)
    }
    // Points posés : tête A puis queue B à gauche, puis A puis B à droite.
    readonly property int _step: Measure.measureStep
    // 2 = posé sur les deux vues, 1 = à gauche seulement, 0 = à placer.
    // Points posés sans faire une longueur : 1 à 3 sur 4.
    readonly property bool pointsMissing: root.hasFish && root._step > 0 && root._step < 4
        && !root.savedMeasured
    readonly property string measureNote: root.pointsMissing
        ? qsTr("%1 points sur 4, sans longueur").arg(root._step).replace("1 points", "1 point")
        : (root.isSaved && !root.savedMeasured && root.lengthMm <= 0 ? qsTr("sans longueur") : "")
    // Prise ouverte pas encore synchronisée : la ligne d'état le dit (sans
    // rien bloquer), avec le mot de sa pastille (règle de synchro R1).
    readonly property string syncNote: {
        const ctx = typeof Sessions !== "undefined" && Sessions ? Sessions.activeContext : null
        const word = ctx && ctx.syncWarning ? String(ctx.syncWarning) : ""
        return word.length > 0 ? qsTr("prise %1").arg(word.toLowerCase()) : ""
    }
    readonly property string stateNote: [root.measureNote, root.syncNote]
        .filter(function(t) { return t.length > 0 }).join(" · ")
    readonly property int headState: root._step >= 3 ? 2 : (root._step >= 1 ? 1 : 0)
    readonly property int tailState: root._step >= 4 ? 2 : (root._step >= 2 ? 1 : 0)
    // Poisson déjà mesuré, aucun point repris : ses points ne sont plus à
    // l'image (seule la longueur est gardée), ils ne sont pas « à placer »
    // (recette du 29/11/2026, capture 03b).
    readonly property bool savedMeasured: root.isSaved && Data.editMeasurementMm > 0
        && root._step === 0 && Measure.distanceMm <= 0
    // Longueur douteuse (écart entre les vues, longueur, calibration) qui
    // attend que la personne la garde ou la reprenne.
    readonly property bool doubtShown: root.hasFish && Measure.distanceMm > 0
        && Data.measureDoubtText.length > 0
    readonly property bool doubtWaiting: root.hasFish && Data.measureDoubt
    // Longueur ENREGISTRÉE douteuse que personne n'a confirmée (mesurée
    // avant les contrôles, recette du 29/11 : 92 926,3 mm) : même bloc,
    // mêmes gestes, tant qu'aucune mesure neuve ne parle à sa place.
    readonly property bool storedDoubtShown: root.isSaved && !root.doubtShown
        && Data.editMeasurementMm > 0 && Data.selectedMeasureDoubt
    // Lot S : longueur gardée malgré un doute (confirmé). Même état orange
    // que le doute à trancher, en une phrase ; ni coche verte ni « Enregistrée ».
    readonly property bool keptDoubtShown: root.isSaved && !root.doubtShown
        && !root.storedDoubtShown && Data.editMeasurementMm > 0
        && Data.selectedMeasureDoubtText.length > 0
    readonly property bool anyDoubt: root.doubtShown || root.storedDoubtShown || root.keptDoubtShown
    // La phrase (« Longueur enregistrée malgré un doute, confirmé par … »)
    // et, à part, les raisons, rangées dans l'infobulle.
    readonly property string keptDoubtLead: {
        const first = String(Data.selectedMeasureDoubtText || "").split("\n")[0]
        return first.replace(/\s*:\s*$/, "")
    }
    readonly property string keptDoubtReasons: String(Data.selectedMeasureDoubtText || "")
        .split("\n").slice(1).join("\n")
    // « Mesurer à nouveau » : un seul geste, une seule condition.
    readonly property bool measureBoxReady: ((Fish.focusBox.valid === true
            && Fish.focusBox.frame === Measure.frameIndex)
        || root.selectedBoxAvailable || Fish.lastBoxCount === 1)
        && !Measure.playing && !root.following
    readonly property string measureBoxReason: qsTr("Mettez en pause et sélectionnez le poisson sur l'image à mesurer.")
    property bool doubtAsked: false
    onDoubtWaitingChanged: if (!root.doubtWaiting) root.doubtAsked = false
    // Ce que dit l'écran quand l'enregistrement attend la décision du doute.
    // Les deux phrases viennent du contrôleur : la file des messages les
    // reconnaît et les retire dès que le doute est levé.
    readonly property string doubtSaveMessage: Data.doubtSaveTexts[root.isSaved ? 1 : 0]
    // Cadre tracé sur la vue droite, poisson non retrouvé à gauche.
    // Lu seulement sur une fiche nouvelle : la liste des cadres n'est pas
    // reconvertie à chaque choix d'un poisson déjà enregistré.
    readonly property bool leftEstimated: root.leftEstimateSource.length > 0
    // D'où vient le cadre gauche estimé : "image", "prise" ou "aucun".
    readonly property string leftEstimateSource: {
        if (!Data.draftActive)
            return ""
        const i = Data.selectedBoxIndex
        if (i < 0)
            return ""
        const boxes = Fish.overlayBoxes
        if (i >= boxes.length || boxes[i].leftEstimated !== true)
            return ""
        return String(boxes[i].leftEstimateSource || "") || "aucun"
    }
    readonly property string leftEstimateText: {
        const check = qsTr("Vérifiez-le à gauche (crayon), puis mesurez sur les deux vues.")
        if (root.leftEstimateSource === "image")
            return qsTr("Poisson non retrouvé sur la vue de gauche : son cadre gauche est estimé d'après les poissons de cette image. %1").arg(check)
        if (root.leftEstimateSource === "prise")
            return qsTr("Poisson non retrouvé sur la vue de gauche : son cadre gauche est estimé d'après les poissons déjà mesurés de la prise. %1").arg(check)
        // Cadre d'avant cette règle (source inconnue) : sans repère, il
        // n'est plus créé (FishController.addManualBoxFromRight).
        return qsTr("Poisson non retrouvé sur la vue de gauche : son cadre gauche est estimé. %1").arg(check)
    }

    // ── Ce qui a changé depuis l'ouverture de la fiche ───────────────────
    // Retour terrain du 16/11/2026 : « je ne sais pas comment valider cette
    // modification ». Dès que l'espèce, le cadre ou un point change, la ligne
    // d'état passe à « Modifié » et « Enregistrer » apparaît.
    property string lastChange: ""          // "", "species", "box" ou "points"
    property string _ficheKey: ""
    property string _baseTaxon: ""
    property string _baseBox: ""
    property string _baseSpecies: ""
    property bool _watching: false
    // Espèce saisie à la main qui n'est aucune espèce de la liste.
    readonly property bool speciesUnknown: {
        const t = String(Data.editSpecies || "").trim().toLowerCase()
        if (!root._watching || t.length === 0 || t === String(Data.naLabel).toLowerCase() || t === "-"
                || t === root._baseSpecies)
            return false
        return root._speciesKeys[t] !== true
    }
    property int _lastStep: 0
    readonly property string _taxonKey: (Data.editFamily + "|" + Data.editGenus
        + "|" + Data.editSpecies).toLowerCase()
    function _boxKey() {
        const boxes = Fish.overlayBoxes
        const i = Data.selectedBoxIndex
        if (i < 0 || i >= boxes.length)
            return ""
        const b = boxes[i]
        return [b.x1, b.y1, b.x2, b.y2].map(function(v) { return Math.round(v * 10) }).join(",")
    }
    // Fiche d'un autre poisson (ou refermée) : on repart de son état.
    function _watchFiche() {
        const key = Data.selectedAnnId + "|" + (Data.draftActive ? "nouveau:" + Data.selectedBoxIndex : "")
        if (key === root._ficheKey)
            return
        root._ficheKey = key
        root.doubtAsked = false
        root.syncTaxonFields()
        root._baseTaxon = root._taxonKey
        root._baseSpecies = String(Data.editSpecies || "").trim().toLowerCase()
        root._baseBox = root._boxKey()
        root.askingAnnotator = false
        root._saveAfterAnnotator = false
        root._lastStep = Measure.measureStep
        root.lastChange = ""
        root._watching = root.hasFish
        // Une autre fiche s'ouvre en haut : le défilement laissé par la
        // précédente (bloc du doute, « Qui annote ? ») rognait le champ
        // Espèce sous l'en-tête (recette du 29/11, captures 03b).
        workflowFlick.contentY = 0
    }
    Component.onCompleted: root._watchFiche()
    Connections {
        target: Data
        function onSelectedAnnIdChanged() { root._watching = false; Qt.callLater(root._watchFiche) }
        function onDraftChanged() { Qt.callLater(root._watchFiche) }
        function onSelectedBoxIndexChanged() { Qt.callLater(root._watchFiche) }
    }
    // « Modifié » ne parle que de ce que la personne a changé : une
    // proposition de Fishial arrivée après l'ouverture devient le nouveau
    // point de départ (jeu par profil du 07/12 : la fiche disait « modifiée »
    // dès que Fishial remplissait le champ). Vérifié après la frappe en cours,
    // quand le contrôleur sait qui a écrit.
    on_TaxonKeyChanged: Qt.callLater(root._checkTaxonChange)
    function _checkTaxonChange() {
        if (!root._watching)
            return
        if (!Data.taxonEditedByPerson) {
            root._baseTaxon = root._taxonKey
            root._baseSpecies = String(Data.editSpecies || "").trim().toLowerCase()
            if (root.lastChange === "species")
                root.lastChange = ""
            return
        }
        if (root._taxonKey !== root._baseTaxon)
            root.lastChange = "species"
        else if (root.lastChange === "species")
            root.lastChange = ""
    }
    Connections {
        target: Fish
        function onOverlayChanged() {
            if (!root._watching)
                return
            const key = root._boxKey()
            if (key.length > 0 && root._baseBox.length > 0 && key !== root._baseBox) {
                root._baseBox = key
                root.lastChange = "box"
            }
        }
    }
    Connections {
        target: Measure
        ignoreUnknownSignals: true
        function onPointsChanged() {
            const step = Measure.measureStep
            // Aucun point avant ni après : rien n'a été pointé.
            if (root._watching && (step > 0 || root._lastStep > 0))
                root.lastChange = "points"
            root._lastStep = step
        }
    }
    // Poisson enregistré dont la fiche porte un travail non enregistré.
    readonly property bool modified: root.isSaved && (Data.registryRowDirty
        || root.lastChange.length > 0 || root.speciesUnknown || root.doubtWaiting)
    // « Annuler » de la ligne d'état : retour à l'état enregistré. Un cadre
    // déplacé ne se défait pas ici : il se remesure.
    readonly property bool canDiscard: root.modified && (Data.registryRowDirty
        || root.lastChange === "species" || root.lastChange === "points")
    function discardEdits() {
        if (root.lastChange === "points" && Measure.measureStep > 0)
            Measure.clearPoints()
        Data.discardRowEdits()
        root._ficheKey = ""
        root._watchFiche()
    }

    // ── Gestes rares : le menu « … » de l'en-tête ────────────────────────
    function measureFromBox() {
        if (!root.measureBoxReady) {
            root._say(root.measureBoxReason)
            return false
        }
        Fish.measureSelectedBoxLength()
        return true
    }
    function resetIdentification() {
        // La fiche repart de l'état écrit : rien n'est « modifié » après ce geste.
        if (Data.resetSelectedIdentification()) {
            root._ficheKey = ""
            root._watchFiche()
        }
    }
    readonly property bool offImage: root.isSaved && Measure.leftAbsFrame !== Data.selectedFrameIndex
    readonly property bool canRemeasure: root.lengthMm > 0 && !root.storedDoubtShown
    readonly property bool canClearPoints: Measure.measureStep > 0
    readonly property bool canClearMeasure: Data.draftActive && Data.editMeasurementMm > 0
    readonly property bool canResetIdentification: root.isSaved && !root.speciesUnknown
        && Data.selectedIdentificationDecided
    readonly property bool canDetach: root.isSaved && String(Data.selectedTrackDbId || "").length > 0
    readonly property bool moreShown: !root.following && (root.isSaved || root.canRemeasure
        || root.canClearPoints || root.canClearMeasure)

    // Bouton d'icône de l'en-tête.
    component IconButton: Rectangle {
        id: iconButton
        property string glyph: "close"
        property string tip: ""
        signal clicked()
        implicitWidth: Theme.measureIconButton
        implicitHeight: Theme.measureIconButton
        radius: Theme.radiusSm
        color: iconMouse.containsMouse ? Theme.surfaceHover : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.motionFast } }
        Accessible.role: Accessible.Button
        Accessible.name: iconButton.tip
        SessionBar.Glyph {
            anchors.centerIn: parent
            width: Theme.s4 + 2
            height: Theme.s4 + 2
            name: iconButton.glyph
            weight: 2
            tint: iconMouse.containsMouse ? Theme.text : Theme.textMuted
        }
        MouseArea {
            id: iconMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: iconButton.clicked()
        }
        ToolTip.visible: iconMouse.containsMouse && iconButton.tip.length > 0
        ToolTip.delay: 500
        ToolTip.text: iconButton.tip
    }

    // Bouton à contour de la fiche, au texte courant.
    component OutlineButton: Rectangle {
        id: outline
        property string text: ""
        property bool requires: true
        property string disabledReason: ""
        property string tooltipText: ""
        readonly property bool actionable: outline.enabled && outline.requires
        property bool _tipPinned: false
        signal clicked()
        implicitWidth: outlineText.implicitWidth + Theme.s3 * 2
        implicitHeight: Theme.controlH
        radius: Theme.radiusSm
        color: outlineMouse.containsMouse && outline.actionable ? Theme.surfaceHover : "transparent"
        border.width: 1
        border.color: Theme.border2
        opacity: outline.actionable ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: Theme.motionFast } }
        Accessible.role: Accessible.Button
        Accessible.name: outline.text
        Text {
            id: outlineText
            anchors.centerIn: parent
            text: outline.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzMd
            color: Theme.text
        }
        Timer { id: outlineTip; interval: 3200; onTriggered: outline._tipPinned = false }
        MouseArea {
            id: outlineMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: outline.actionable ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: {
                if (outline.actionable) {
                    outline.clicked()
                } else {
                    outline._tipPinned = true
                    outlineTip.restart()
                }
            }
        }
        AppToolTip {
            delay: outline._tipPinned ? 0 : 500
            visible: (outlineMouse.containsMouse || outline._tipPinned) && text.length > 0
            text: outline.actionable ? outline.tooltipText : outline.disabledReason
        }
    }

    // Pastille d'un point de mesure : pleine = posé sur les deux vues,
    // moitié = à gauche seulement, vide = à placer. Même bleu que les points
    // sur l'image.
    component PointDot: Rectangle {
        id: dot
        property string letter: ""
        property string tip: ""
        property int pointState: 0
        implicitWidth: Theme.s5
        implicitHeight: Theme.s5
        radius: width / 2
        color: dot.pointState === 2 ? Theme.accent : "transparent"
        border.width: 2
        border.color: dot.pointState === 0 ? Theme.accentText : Theme.textOnAccent
        Item {
            visible: dot.pointState === 1
            x: dot.border.width
            y: dot.border.width
            width: (dot.width - 2 * dot.border.width) / 2
            height: dot.height - 2 * dot.border.width
            clip: true
            Rectangle {
                width: dot.width - 2 * dot.border.width
                height: width
                radius: width / 2
                color: Theme.accent
            }
        }
        Text {
            anchors.centerIn: parent
            text: dot.letter
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzSm
            font.weight: Font.DemiBold
            color: dot.pointState === 0 ? Theme.accentText : Theme.textOnAccent
        }
        HoverHandler { id: dotHover }
        ToolTip.visible: dotHover.hovered && dot.tip.length > 0
        ToolTip.delay: 500
        ToolTip.text: dot.tip
    }

    // Titre d'une section : petit, gris, demi-gras.
    component SectionTitle: Text {
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fzSm
        font.weight: Font.DemiBold
        color: Theme.textMuted
    }
    // Une section : son filet au-dessus, plus d'air entre deux sections
    // qu'à l'intérieur.
    component FicheSection: ColumnLayout {
        default property alias content: sectionBody.data
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        spacing: 0
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Theme.border2
        }
        ColumnLayout {
            id: sectionBody
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.topMargin: Theme.s3
            Layout.bottomMargin: Theme.s4
            spacing: Theme.s2
        }
    }

    // ── Recherche sur les trois rangs ────────────────────────────────────
    // Un champ : on tape un nom commun ou latin, début ou milieu du mot ; la
    // liste propose les espèces, puis les genres et les familles, étiquetés.
    // Elle s'ouvre par-dessus la fiche, sans rien pousser ; chaque résultat
    // tient sur deux lignes (nom commun, nom latin), jamais coupé.
    component TaxonSearch: Item {
        id: search
        property string fieldText: ""
        property var options: []
        // Toujours proposée, en dernier, et prise au clic seulement : ni les
        // flèches ni Entrée ne la choisissent (jeu par profil du 07/12 :
        // « chromis », ↓, Entrée donnait NA).
        property string pinnedValue: ""
        property string pinnedLabel: ""
        // Proposition de la machine laissée hors du champ : Entrée dans le
        // champ vide la prend.
        property string suggestedOption: ""
        property string placeholder: ""
        readonly property string inputText: field.text
        readonly property bool editing: field.activeFocus
        // Hors saisie, un nom trop long pour le champ passe à la ligne au
        // lieu d'être coupé : le champ s'agrandit et montre le nom entier.
        readonly property bool idleWrapped: !field.activeFocus && field.text.length > 0
            && field.contentWidth > field.width + 0.5
        signal textEdited(string text)
        signal optionChosen(string text, int rank)
        signal suggestionAccepted()
        // Entrée traitée : `chosen` dit si elle a pris une proposition.
        signal returnHandled(bool chosen)
        // Entrée sur un choix fait, ou Échap : la saisie est finie.
        signal released()
        // Ctrl+Z juste après un choix (sans rien retaper) : il défait ce
        // choix dans la pile de Mesure, au lieu de rendre le texte tapé.
        property bool undoToChoice: false
        property bool chosenLast: false
        signal undoRequested()
        function closeList() { suggestPopup.close() }

        // Liste ouverte sous le champ : elle pousse la suite de la fiche au
        // lieu de la recouvrir (longueur, « Enregistrer sans espèce »).
        // La place de la liste est tenue ici, par le champ, et non par la
        // liste elle-même : essai du 17/12 dans l'application, une liste qui
        // portait ses propres repères les perdait et s'ouvrait dans le coin
        // de la fenêtre.
        property real listTop: 0
        property real listBottom: 0
        property real listRoomBelow: 0
        // Au-dessus du champ quand la fenêtre n'a plus la place dessous
        // (bas de l'écran) : jamais coupée.
        readonly property bool listAbove: suggestPopup.height > search.listRoomBelow
            && search.listTop > search.listRoomBelow
        readonly property real listRoom: suggestPopup.opened && !search.listAbove
            ? suggestPopup.height + Theme.s1 : 0
        function placeList() {
            const anchor = search.Overlay.overlay
            if (!anchor)
                return
            const p = fieldBox.mapToItem(anchor, 0, 0)
            suggestPopup.x = p.x
            search.listTop = p.y
            search.listBottom = p.y + fieldBox.height
            search.listRoomBelow = anchor.height - search.listBottom - Theme.s2
        }
        implicitHeight: fieldBox.height + search.listRoom
        Layout.fillWidth: true
        // Champ masqué (fiche refermée) : la liste ne reste pas ouverte
        // au-dessus de la page, où elle suspendrait les raccourcis.
        onVisibleChanged: if (!visible) suggestPopup.close()
        onEnabledChanged: if (!enabled) suggestPopup.close()

        readonly property var filteredOptions: {
            // Calculée pendant la saisie seulement : hors du champ personne
            // ne la lit, et chaque rang posé par une fiche qui s'ouvre la
            // refaisait sur 2 400 noms (3 fois 25 ms au clic d'une ligne).
            if (!field.activeFocus)
                return []
            const ft = Theme.searchKey(field.text)
            const src = search.options || []
            const groups = [[], [], [], [], [], []]
            for (let i = 0; i < src.length; ++i) {
                const o = src[i]
                let score = 0
                if (ft.length > 0) {
                    const common = Theme.searchKey(o.common)
                    const latin = Theme.searchKey(o.latin)
                    if (common.indexOf(ft) === 0 || latin.indexOf(ft) === 0)
                        score = 0
                    else if (common.indexOf(ft) > 0 || latin.indexOf(ft) > 0)
                        score = 1
                    else
                        continue
                }
                // Espèces d'abord, puis genres, puis familles.
                groups[(2 - o.rank) * 2 + score].push(o)
            }
            const species = groups[0].concat(groups[1])
            const genera = groups[2].concat(groups[3])
            const families = groups[4].concat(groups[5])
            if (ft.length === 0)
                return species.concat(genera, families)
            // Les trois rangs se lisent dès le premier écran de la liste :
            // quelques espèces, les genres et les familles, puis le reste.
            return species.slice(0, search.speciesFirst).concat(
                genera.slice(0, search.rankFirst), families.slice(0, search.rankFirst),
                species.slice(search.speciesFirst), genera.slice(search.rankFirst),
                families.slice(search.rankFirst))
        }
        readonly property int speciesFirst: 5
        readonly property int rankFirst: 3
        readonly property int suggestionCount: search.filteredOptions.length
        readonly property string firstSuggestion: search.suggestionCount > 0
            ? search.filteredOptions[0].text : ""
        // Les noms de toutes les propositions (libellé entier, nom commun,
        // nom latin), lus une fois par liste reçue.
        readonly property var optionKeys: {
            const keys = ({})
            const src = search.options || []
            for (let i = 0; i < src.length; ++i) {
                keys[Theme.searchKey(src[i].text)] = true
                keys[Theme.searchKey(src[i].common)] = true
                keys[Theme.searchKey(src[i].latin)] = true
            }
            return keys
        }
        // La saisie est-elle une des propositions (libellé entier, nom
        // commun ou nom latin) ? Champ vide : oui.
        readonly property bool matchesOption: {
            const t = Theme.searchKey(field.text)
            if (t.length === 0 || t === Theme.searchKey(search.pinnedLabel)
                    || t === Theme.searchKey(search.pinnedValue))
                return true
            return search.optionKeys[t] === true
        }
        // Ligne en surbrillance, choisie aux flèches (-1 : aucune).
        property int highlightedIndex: -1
        function moveHighlight(delta) {
            const count = search.suggestionCount
            suggestPopup.open()
            if (count === 0)
                return
            const next = search.highlightedIndex < 0 ? (delta > 0 ? 0 : count - 1)
                : search.highlightedIndex + delta
            search.highlightedIndex = Math.max(0, Math.min(count - 1, next))
        }
        function chooseOption(option) {
            search.chosenLast = true
            field.text = option.common.length > 0 ? option.common : option.latin
            // Le nom choisi reste sélectionné : la frappe suivante le remplace.
            field.selectAll()
            search.highlightedIndex = -1
            suggestPopup.close()
            search.optionChosen(option.text, option.rank)
        }
        function choosePinned() {
            search.chosenLast = true
            field.text = search.pinnedLabel
            search.highlightedIndex = -1
            suggestPopup.close()
            search.optionChosen(search.pinnedValue, 2)
        }
        // Entrée (relecture du lot M) : elle ne choisit qu'une ligne mise en
        // surbrillance aux flèches, ou la seule proposition de la liste.
        // Sinon elle ouvre la liste : jamais une espèce écrite à la place de
        // la personne. Vrai si un choix a été fait.
        function acceptSuggestion() {
            const list = search.filteredOptions
            if (search.highlightedIndex >= 0 && search.highlightedIndex < list.length) {
                search.chooseOption(list[search.highlightedIndex])
                return true
            }
            const t = field.text.trim()
            if (t.length === 0 && search.suggestedOption.length > 0) {
                search.highlightedIndex = -1
                suggestPopup.close()
                search.suggestionAccepted()
                return true
            }
            if (t.length > 0 && search.suggestionCount === 1 && !search.matchesOption) {
                search.chooseOption(list[0])
                return true
            }
            if (search.suggestionCount > 0 && !search.matchesOption)
                suggestPopup.open()
            else
                suggestPopup.close()
            return false
        }
        onFieldTextChanged: {
            if (!field.activeFocus && field.text !== search.fieldText) {
                field.text = search.fieldText
                field.cursorPosition = 0
            }
        }
        // Resynchronisation forcée, focus compris : « Annuler » et
        // « Enregistrer » ne laissent pas à l'écran un texte abandonné.
        function syncFromModel() {
            if (field.text !== search.fieldText) {
                field.text = search.fieldText
                if (!field.activeFocus)
                    field.cursorPosition = 0
                else
                    field.selectAll()
            }
        }
        function focusInput() {
            field.forceActiveFocus()
            field.selectAll()
        }

        Rectangle {
            id: fieldBox
            width: parent.width
            height: search.idleWrapped ? Math.max(Theme.controlH, idleText.implicitHeight + Theme.s2)
                                       : Theme.controlH
            radius: Theme.radiusSm
            color: Theme.surface
            border.width: 1
            border.color: field.activeFocus ? Theme.accent : Theme.border2
            opacity: search.enabled ? 1 : 0.5
            Behavior on border.color { ColorAnimation { duration: Theme.motionFast } }
            SessionBar.Glyph {
                id: loupe
                x: Theme.s2 + 2
                anchors.verticalCenter: parent.verticalCenter
                width: Theme.s4
                height: Theme.s4
                name: "search"
                weight: 2
                tint: Theme.textDim
            }
            TextField {
                id: field
                objectName: "taxonSearchInput"
                anchors.left: loupe.right
                anchors.leftMargin: Theme.s2
                anchors.right: parent.right
                anchors.rightMargin: Theme.s1
                anchors.verticalCenter: parent.verticalCenter
                height: parent.height
                leftPadding: 0
                rightPadding: 0
                topPadding: 0
                bottomPadding: 0
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                // Nom long hors saisie : c'est idleText, dessous, qui l'écrit.
                color: search.idleWrapped ? "transparent" : Theme.text
                selectionColor: Theme.accentSoft
                selectedTextColor: Theme.accentText
                verticalAlignment: Text.AlignVCenter
                placeholderText: search.placeholder
                placeholderTextColor: Theme.textDim
                background: Item {}
                Component.onCompleted: field.text = search.fieldText
                onTextEdited: {
                    search.chosenLast = false
                    search.highlightedIndex = -1
                    search.textEdited(field.text)
                    suggestPopup.open()
                }
                onActiveFocusChanged: {
                    if (activeFocus) {
                        // Le nom en place se remplace d'une frappe.
                        Qt.callLater(field.selectAll)
                        suggestPopup.open()
                    } else {
                        // Saisie quittée : la liste ne reste pas sur la fiche.
                        suggestPopup.close()
                        if (field.text !== search.fieldText)
                            Qt.callLater(search.syncFromModel)
                    }
                }
                Keys.onPressed: function(event) {
                    if (search.undoToChoice && search.chosenLast && event.matches(StandardKey.Undo)) {
                        search.undoRequested()
                        event.accepted = true
                    } else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter)
                            && !(event.modifiers & Qt.ControlModifier)) {
                        // Un choix fait, ou Entrée sur un nom déjà validé
                        // (liste fermée) : la saisie est finie.
                        const wasOpen = suggestPopup.visible
                        const chosen = search.acceptSuggestion()
                        search.returnHandled(chosen)
                        if (chosen || (!wasOpen && !suggestPopup.visible && search.matchesOption))
                            search.released()
                        event.accepted = true
                    } else if (event.key === Qt.Key_Escape) {
                        suggestPopup.close()
                        search.released()
                        event.accepted = true
                    } else if (event.key === Qt.Key_Down || event.key === Qt.Key_Up) {
                        search.moveHighlight(event.key === Qt.Key_Down ? 1 : -1)
                        event.accepted = true
                    }
                }
            }
            Text {
                id: idleText
                objectName: "taxonIdleText"
                visible: search.idleWrapped
                x: field.x
                width: field.width
                anchors.verticalCenter: parent.verticalCenter
                text: field.text
                wrapMode: Text.Wrap
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.text
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.IBeamCursor
                    onClicked: field.forceActiveFocus()
                }
            }
        }

        Popup {
            id: suggestPopup
            objectName: "taxonSearchPopup"
            parent: Overlay.overlay
            modal: false
            focus: false
            closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
            padding: Theme.s1
            width: fieldBox.width
            y: search.listAbove ? search.listTop - suggestPopup.height - Theme.s1
                                : search.listBottom + Theme.s1
            onAboutToShow: search.placeList()
            background: Rectangle {
                radius: Theme.radiusSm
                color: Theme.surface
                border.color: Theme.border2
            }
            contentItem: ListView {
                id: suggestList
                objectName: "taxonSearchList"
                clip: true
                implicitHeight: Math.min(contentHeight, Theme.rowH * 7)
                boundsBehavior: Flickable.StopAtBounds
                model: search.filteredOptions
                currentIndex: search.highlightedIndex
                onCurrentIndexChanged: if (currentIndex >= 0) positionViewAtIndex(currentIndex, ListView.Contain)
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                delegate: Rectangle {
                    id: optionRow
                    required property var modelData
                    required property int index
                    objectName: "taxonOption"
                    readonly property bool twoLines: modelData.common.length > 0
                    width: ListView.view.width
                    height: Math.max(optionRow.twoLines ? Theme.rowH : Theme.measureEventRowH,
                                     optionNames.implicitHeight + Theme.s2)
                    radius: Theme.radiusSm
                    color: optionMouse.containsMouse || optionRow.index === search.highlightedIndex
                        ? Theme.surfaceHover : "transparent"
                    Column {
                        id: optionNames
                        x: Theme.s2
                        width: parent.width - Theme.s2 * 2 - (rankTag.visible ? rankTag.implicitWidth + Theme.s2 : 0)
                        anchors.verticalCenter: parent.verticalCenter
                        Text {
                            visible: optionRow.twoLines
                            width: parent.width
                            text: optionRow.modelData.common
                            wrapMode: Text.Wrap
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fzMd
                            color: Theme.text
                        }
                        Text {
                            width: parent.width
                            text: optionRow.modelData.latin
                            wrapMode: Text.Wrap
                            font.family: Theme.fontFamily
                            font.pixelSize: optionRow.twoLines ? Theme.fzSm : Theme.fzMd
                            font.italic: optionRow.modelData.rank > 0
                            color: optionRow.twoLines ? Theme.textMuted : Theme.text
                        }
                    }
                    Text {
                        id: rankTag
                        objectName: "taxonOptionRank"
                        visible: optionRow.modelData.rank < 2
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.s2
                        anchors.verticalCenter: parent.verticalCenter
                        text: optionRow.modelData.rank === 1 ? qsTr("Genre") : qsTr("Famille")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzSm
                        color: Theme.textMuted
                    }
                    MouseArea {
                        id: optionMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: search.chooseOption(optionRow.modelData)
                    }
                }
                footer: Rectangle {
                    objectName: "taxonPinnedOption"
                    visible: search.pinnedLabel.length > 0
                    width: ListView.view ? ListView.view.width : 0
                    height: visible ? Theme.measureEventRowH : 0
                    radius: Theme.radiusSm
                    color: pinnedMouse.containsMouse ? Theme.surfaceHover : "transparent"
                    Text {
                        x: Theme.s2
                        anchors.verticalCenter: parent.verticalCenter
                        text: search.pinnedLabel
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzMd
                        color: Theme.text
                    }
                    MouseArea {
                        id: pinnedMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: search.choosePinned()
                    }
                }
            }
        }
    }

    // Une étape du geste, numérotée : le chiffre dit l'ordre.
    component GuideStep: RowLayout {
        id: step
        property int number: 1
        property string title: ""
        Layout.fillWidth: true
        spacing: Theme.s2 + 2
        Rectangle {
            Layout.preferredWidth: Theme.s5 + 2
            Layout.preferredHeight: Theme.s5 + 2
            Layout.alignment: Qt.AlignTop
            radius: width / 2
            color: "transparent"
            border.color: Theme.border2
            border.width: 1
            Text {
                anchors.centerIn: parent
                text: step.number
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                font.weight: Font.DemiBold
                font.features: { "tnum": 1 }
                color: Theme.textMuted
            }
        }
        AppLabel {
            objectName: "fishGuideStepTitle"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: step.title
            font.pixelSize: Theme.fzMd
            font.weight: Font.Normal
            wrapMode: Text.WordWrap
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ── Rien de choisi : le geste en trois étapes, puis l'IA du poste ─
        ColumnLayout {
            id: emptyState
            objectName: "fishWorkflowEmptyState"
            Layout.fillWidth: true
            visible: !root.hasFish
            spacing: Theme.s3

            // Poisson supprimé : il revient d'un clic (ou Ctrl+Z), avec ses
            // événements et son trajet, tant qu'un autre n'est pas ouvert.
            // Même ligne que le retrait d'un événement (« Retiré · Annuler »).
            Row {
                objectName: "fishDeletedLine"
                Layout.fillWidth: true
                visible: Data.deletedFishText.length > 0
                spacing: Theme.s2
                Text {
                    objectName: "fishDeletedText"
                    text: Data.deletedFishText
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    color: Theme.textMuted
                }
                Text {
                    objectName: "fishDeletedUndo"
                    text: qsTr("Annuler")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    font.underline: deletedUndoMouse.containsMouse
                    color: Theme.accentText
                    Accessible.role: Accessible.Button
                    Accessible.name: qsTr("Annuler la suppression")
                    signal clicked()
                    onClicked: Data.undoFishDeletion()
                    MouseArea {
                        id: deletedUndoMouse
                        anchors.fill: parent
                        anchors.margins: -Theme.s1
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: parent.clicked()
                    }
                }
            }
            AppLabel {
                objectName: "fishWorkflowEmptyTitle"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.bottomMargin: Theme.s1
                text: qsTr("Mesurer un poisson")
                font.pixelSize: Theme.fzMd
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
            }
            ColumnLayout {
                id: guideSteps
                objectName: "fishGuideSteps"
                Layout.fillWidth: true
                visible: Measure.frameCount > 0
                spacing: Theme.s3
                GuideStep {
                    number: 1
                    title: qsTr("Choisissez le poisson")
                }
                GuideStep {
                    number: 2
                    title: qsTr("Posez la tête (A) et la queue (B)")
                }
                GuideStep {
                    number: 3
                    title: qsTr("Nommez l'espèce et enregistrez")
                }
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.topMargin: Theme.s1
                Layout.preferredHeight: 1
                visible: Measure.frameCount > 0
                color: Theme.border2
            }
            // Ce que la bibliothèque a appris dans cette session (lot H3),
            // réversible.
            RowLayout {
                objectName: "sessionLearningRow"
                Layout.fillWidth: true
                visible: Measure.frameCount > 0 && Data.sessionLearningText.length > 0
                spacing: Theme.s2
                AppLabel {
                    objectName: "sessionLearningText"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: Data.sessionLearningText
                    font.pixelSize: Theme.fzMd
                    wrapMode: Text.WordWrap
                }
                GhostButton {
                    objectName: "sessionLearningUndo"
                    link: true
                    text: qsTr("Annuler")
                    tooltipText: qsTr("Retire de la bibliothèque les images apprises dans cette session. Les poissons enregistrés ne changent pas.")
                    onClicked: Data.undoSessionLearning()
                }
            }
            AiStatusLine {
                Layout.fillWidth: true
                visible: Measure.frameCount > 0
                detectorClickable: true
                onDetectorClicked: root.modelListRequested()
            }
        }

        // ── En-tête : le poisson, ses gestes rares, la croix ─────────────
        RowLayout {
            id: header
            objectName: "fishHeader"
            Layout.fillWidth: true
            visible: root.hasFish
            spacing: Theme.s1
            Text {
                id: nameTitle
                objectName: "fishNameTitle"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.minimumHeight: Theme.measureIconButton
                verticalAlignment: Text.AlignVCenter
                text: root.ficheTitle
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                font.weight: Font.DemiBold
                color: Theme.text
                wrapMode: Text.WordWrap
            }
            IconButton {
                id: moreButton
                objectName: "fishMoreButton"
                Layout.alignment: Qt.AlignTop
                visible: root.moreShown
                glyph: "dots"
                tip: qsTr("Autres gestes")
                onClicked: moreMenu.popup(moreButton, 0, moreButton.height + Theme.s1)
            }
            IconButton {
                objectName: "clearSelectionButton"
                Layout.alignment: Qt.AlignTop
                visible: !root.following
                glyph: "close"
                tip: root.isSaved ? qsTr("Fermer (Échap)") : qsTr("Fermer sans enregistrer (Échap)")
                onClicked: root.closeFiche()
            }
        }
        Menu {
            id: moreMenu
            objectName: "fishMoreMenu"
            padding: Theme.s1
            implicitWidth: Math.max(Theme.measureFicheRailMinWidth - Theme.s6, root.width)
            background: Rectangle { color: Theme.surface; radius: Theme.radiusSm; border.color: Theme.border2; border.width: 1 }
            AMMenuItem {
                objectName: "remeasureFishLink"
                visible: root.canRemeasure
                text: qsTr("Mesurer à nouveau")
                onTriggered: root.measureFromBox()
            }
            AMMenuItem {
                objectName: "clearStereoPointsButton"
                visible: root.canClearPoints
                text: qsTr("Effacer les points")
                onTriggered: Measure.clearPoints()
            }
            AMMenuItem {
                objectName: "clearMeasurementButton"
                visible: root.canClearMeasure
                text: qsTr("Retirer la mesure")
                onTriggered: Data.clearDraftMeasurement()
            }
            AMMenuItem {
                objectName: "reviewObservationButton"
                visible: root.offImage
                text: qsTr("Revoir l'image %1").arg(Data.selectedFrameIndex)
                onTriggered: Data.focusSelectedObservation()
            }
            AMMenuItem {
                objectName: "resetIdentificationButton"
                visible: root.canResetIdentification
                enabled: Data.dbAvailable && !Data.busy
                text: Data.resetIdentificationLabel
                onTriggered: root.resetIdentification()
            }
            AMMenuItem {
                objectName: "trackDetachButton"
                visible: root.canDetach
                text: qsTr("Détacher le trajet")
                onTriggered: Data.detachSelectedObservationFromTrack()
            }
            AMMenuItem {
                objectName: "deleteObservationButton"
                visible: root.isSaved
                enabled: !root.following && !Data.busy
                text: qsTr("Supprimer ce poisson")
                onTriggered: Data.deleteSelectedObservation()
            }
        }
        // La ligne d'état, unique : « Enregistré », « Modifié · Annuler »
        // ou « Non enregistré ». Une couleur seulement quand la fiche
        // demande quelque chose.
        RowLayout {
            id: stateLine
            objectName: "fishStateLine"
            Layout.fillWidth: true
            Layout.bottomMargin: Theme.s3
            visible: root.hasFish
            spacing: Theme.s1 + 2
            readonly property bool pending: !root.isSaved || root.modified
            Rectangle {
                visible: stateLine.pending
                Layout.preferredWidth: Theme.s2 - 1
                Layout.preferredHeight: Theme.s2 - 1
                Layout.alignment: Qt.AlignVCenter
                radius: width / 2
                color: Theme.warn
            }
            SessionBar.Glyph {
                visible: !stateLine.pending
                Layout.preferredWidth: Theme.s3
                Layout.preferredHeight: Theme.s3
                Layout.alignment: Qt.AlignVCenter
                name: "check"
                weight: 2.4
                tint: Theme.textMuted
            }
            Text {
                objectName: "fishStateText"
                text: !root.isSaved ? qsTr("Non enregistré")
                    : (root.modified ? qsTr("Modifié") : qsTr("Enregistré"))
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                color: stateLine.pending ? Theme.warn : Theme.textMuted
            }
            Text {
                id: discardLink
                objectName: "discardTaxonButton"
                visible: root.canDiscard
                Layout.leftMargin: Theme.s1
                text: qsTr("Annuler")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                font.underline: discardMouse.containsMouse
                color: Theme.accentText
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Annuler les modifications")
                signal clicked()
                onClicked: root.discardEdits()
                MouseArea {
                    id: discardMouse
                    anchors.fill: parent
                    anchors.margins: -Theme.s1
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: discardLink.clicked()
                }
            }
            // Mesure incomplète (tour du 17/12 : un poisson parti « non
            // mesuré » avec 3 points sur 4, sans un mot) : la ligne le dit
            // avant l'enregistrement, et le rappelle après.
            Text {
                objectName: "fishStateNote"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                visible: text.length > 0
                text: root.stateNote.length > 0 ? "· " + root.stateNote : ""
                wrapMode: Text.WordWrap
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                color: root.pointsMissing || root.syncNote.length > 0 ? Theme.warn : Theme.textMuted
            }
            Item { Layout.fillWidth: true; visible: root.stateNote.length === 0 }
        }

        // Un geste voulait quitter ce poisson (autre cadre, ligne du
        // registre, Échap, autre image, autre prise) alors que sa fiche
        // porte un travail non enregistré : rien n'est jeté en silence, la
        // fiche demande. Le geste attendu reprend après « Enregistrer » ou
        // « Abandonner ». Ctrl+Entrée enregistre, Échap annule.
        Rectangle {
            id: leaveAskBlock
            objectName: "leaveAskBlock"
            Layout.fillWidth: true
            visible: root.hasFish && Data.leaveAsked
            implicitHeight: leaveColumn.implicitHeight + 2 * Theme.s3
            radius: Theme.radiusSm
            color: Theme.warnSoft
            border.color: Theme.warn
            border.width: 2
            ColumnLayout {
                id: leaveColumn
                anchors.fill: parent
                anchors.margins: Theme.s3
                spacing: Theme.s2
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.s2
                    SessionBar.Glyph {
                        Layout.preferredWidth: Theme.s4
                        Layout.preferredHeight: Theme.s4
                        Layout.alignment: Qt.AlignTop
                        Layout.topMargin: 2
                        name: "warning"
                        weight: 2
                        tint: Theme.warn
                    }
                    AppLabel {
                        objectName: "leaveAskTitle"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: qsTr("Le poisson en cours n'est pas enregistré")
                        color: Theme.warn
                        font.pixelSize: Theme.fzMd
                        font.weight: Font.DemiBold
                        wrapMode: Text.WordWrap
                    }
                }
                AppLabel {
                    objectName: "leaveAskText"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: Data.leaveAskText
                    color: Theme.text
                    font.pixelSize: Theme.fzSm
                    lineHeight: 1.3
                    wrapMode: Text.WordWrap
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: Theme.s3
                    PrimaryButton {
                        objectName: "leaveSaveButton"
                        small: true
                        text: qsTr("Enregistrer")
                        requires: saveButton.requires
                        disabledReason: saveButton.disabledReason
                        tooltipText: qsTr("Enregistre ce poisson (%1), puis fait le geste demandé.").arg(root.saveShortcutText)
                        onClicked: root.saveFish()
                    }
                    GhostButton {
                        objectName: "leaveDiscardButton"
                        link: true
                        text: qsTr("Abandonner")
                        tooltipText: root.isSaved
                            ? qsTr("Oublie les modifications : le poisson reste tel qu'il est enregistré.")
                            : qsTr("Oublie ce poisson : ni son espèce ni ses points ne sont gardés.")
                        onClicked: Data.leaveDiscard()
                    }
                    GhostButton {
                        objectName: "leaveCancelButton"
                        link: true
                        text: qsTr("Annuler")
                        tooltipText: qsTr("Reste sur ce poisson (Échap).")
                        onClicked: Data.leaveCancel()
                    }
                }
            }
        }

        Item {
            id: bodyArea
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.hasFish

            Flickable {
                id: workflowFlick
                objectName: "fishWorkflowFlick"
                width: parent.width
                height: Math.min(cards.implicitHeight, Math.max(0, bodyArea.height - footer.height))
                contentWidth: width
                contentHeight: cards.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { id: workflowScrollBar; objectName: "fishWorkflowScrollBar"; policy: ScrollBar.AsNeeded }
                readonly property bool overflows: contentHeight - height > 1
                // Contenu raccourci (bloc du doute refermé) : pas de défilement
                // au-delà de la fin, qui laisserait le haut de la fiche caché.
                function clampScroll() {
                    const top = Math.max(0, workflowFlick.contentHeight - workflowFlick.height)
                    if (workflowFlick.contentY > top)
                        workflowFlick.contentY = top
                }
                onContentHeightChanged: Qt.callLater(workflowFlick.clampScroll)
                onHeightChanged: Qt.callLater(workflowFlick.clampScroll)

                ColumnLayout {
                    id: cards
                    objectName: "fishWorkflowCards"
                    // La fiche longue s'arrête avant sa barre de défilement.
                    width: parent.width - (workflowFlick.overflows ? workflowScrollBar.width + Theme.s1 : 0)
                    spacing: 0

                    ColumnLayout {
                        id: upper
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 0

                        // ── Espèce ───────────────────────────────────────
                        FicheSection {
                            objectName: "fishIdentifyColumn"
                            enabled: root.hasFish && !root.following

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.s2
                                SectionTitle { text: qsTr("Espèce") }
                                // D'où viennent les propositions.
                                Text {
                                    objectName: "fishialSourceText"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    horizontalAlignment: Text.AlignRight
                                    text: root.proposalSource
                                    wrapMode: Text.WordWrap
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fzSm
                                    color: Theme.textMuted
                                }
                            }
                            TaxonSearch {
                                id: speciesField
                                objectName: "speciesTaxonField"
                                placeholder: qsTr("Espèce, genre ou famille")
                                fieldText: root.fieldDisplay
                                options: root.taxonOptions
                                pinnedValue: Data.naLabel
                                pinnedLabel: Theme.unidentifiableLabel
                                // Proposition sous le seuil : hors du champ,
                                // Entrée dans le champ vide la prend.
                                suggestedOption: root._common(Data.draftFishialSuggestion)
                                undoToChoice: true
                                // Relevé à l'entrée, oublié à la sortie : un Ctrl+Z
                                // fait ailleurs entre-temps change déjà les rangs.
                                onEditingChanged: root._taxonBefore = editing ? root._ranksNow() : null
                                onTextEdited: function(text) { Data.setSpeciesFilter(text) }
                                onOptionChosen: function(text, rank) { root.chooseTaxon(text, rank) }
                                onSuggestionAccepted: root.takeProposal(-1)
                                onReleased: root.keyboardReleased()
                                onUndoRequested: {
                                    Data.undoMeasure()
                                    root.syncTaxonFields()
                                }
                            }
                            Text {
                                objectName: "taxonLine"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: root.taxonLineText.length > 0
                                text: root.taxonLineText
                                textFormat: Text.StyledText
                                wrapMode: Text.WordWrap
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fzSm
                                color: Theme.textMuted
                            }
                            // Fishial à la sélection (lot H2) : la recherche
                            // tourne en arrière-plan, à la place des
                            // propositions tant qu'elles n'y sont pas.
                            RowLayout {
                                objectName: "fishialSearchLine"
                                Layout.fillWidth: true
                                visible: Data.draftActive && Data.draftFishialState === "running"
                                spacing: Theme.s2
                                Rectangle {
                                    id: searchPulse
                                    Layout.preferredWidth: Theme.s2
                                    Layout.preferredHeight: Theme.s2
                                    radius: width / 2
                                    color: Theme.accentText
                                    SequentialAnimation on opacity {
                                        running: searchPulse.visible
                                        loops: Animation.Infinite
                                        NumberAnimation { from: 1; to: 0.25; duration: Theme.motionSlow; easing.type: Theme.easeOut }
                                        NumberAnimation { from: 0.25; to: 1; duration: Theme.motionSlow; easing.type: Theme.easeOut }
                                    }
                                }
                                AppLabel {
                                    objectName: "fishialSearchText"
                                    Layout.fillWidth: true
                                    text: qsTr("Recherche de l'espèce…")
                                    color: Theme.textMuted
                                    font.pixelSize: Theme.fzMd
                                }
                            }
                            ColumnLayout {
                                objectName: "fishialProposal"
                                Layout.fillWidth: true
                                visible: root.proposals.length > 0
                                spacing: 0
                                Repeater {
                                    model: root.proposals
                                    delegate: Rectangle {
                                        id: proposal
                                        required property var modelData
                                        objectName: modelData.alt < 0 ? "fishialSuggestionButton" : "fishialAlternative"
                                        signal clicked()
                                        onClicked: root.takeProposal(proposal.modelData.alt)
                                        Layout.fillWidth: true
                                        implicitHeight: Math.max(Theme.measureEventRowH, proposalName.implicitHeight + Theme.s2)
                                        radius: Theme.radiusSm
                                        color: proposalMouse.containsMouse ? Theme.surfaceHover : "transparent"
                                        Accessible.role: Accessible.Button
                                        Accessible.name: proposal.modelData.full
                                        Text {
                                            id: proposalName
                                            anchors.left: parent.left
                                            anchors.right: proposalPercent.left
                                            anchors.rightMargin: Theme.s2
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: proposal.modelData.name
                                            wrapMode: Text.Wrap
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fzMd
                                            color: Theme.accentText
                                        }
                                        Text {
                                            id: proposalPercent
                                            anchors.right: parent.right
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: qsTr("%1 %").arg(proposal.modelData.percent)
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fzSm
                                            font.features: { "tnum": 1 }
                                            color: Theme.textMuted
                                        }
                                        MouseArea {
                                            id: proposalMouse
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: proposal.clicked()
                                        }
                                        ToolTip.visible: proposalMouse.containsMouse
                                        ToolTip.delay: 500
                                        ToolTip.text: proposal.modelData.full
                                    }
                                }
                            }
                            // Espèce tapée inconnue : le second geste, explicite.
                            GhostButton {
                                objectName: "saveWithoutSpeciesButton"
                                link: true
                                visible: root.speciesUnknown
                                text: qsTr("Enregistrer sans espèce")
                                requires: saveButton.requires
                                disabledReason: saveButton.disabledReason
                                tooltipText: qsTr("Enregistre ce poisson sans espèce : il reste « non identifié », à identifier plus tard. Le texte tapé n'est pas gardé.")
                                onClicked: root.saveWithoutSpecies()
                            }
                        }

                        // ── Longueur ─────────────────────────────────────
                        FicheSection {
                            objectName: "fishMeasureColumn"

                            SectionTitle { text: qsTr("Longueur") }
                            GridLayout {
                                id: lengthRow
                                Layout.fillWidth: true
                                // « Mesurer » passe sous la valeur quand la
                                // ligne ne tient pas (fiche à 240 px).
                                readonly property bool stacked: measureButton.visible
                                    && lengthValue.implicitWidth + pointsLine.implicitWidth
                                        + measureButton.implicitWidth + 3 * Theme.s2 > lengthRow.width
                                columns: stacked ? 2 : 3
                                columnSpacing: Theme.s2
                                rowSpacing: Theme.s2
                                RowLayout {
                                    id: lengthValue
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: Theme.controlH
                                    spacing: Theme.s1
                                    Text {
                                        objectName: "draftMeasurementValue"
                                        text: root.shownMm > 0 ? root.formatMm(root.shownMm) : qsTr("Non mesurée")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: root.shownMm > 0 ? Theme.fzXl : Theme.fzMd
                                        font.weight: root.shownMm > 0 ? Font.DemiBold : Font.Normal
                                        font.features: { "tnum": 1 }
                                        color: root.shownMm > 0 ? (root.anyDoubt ? Theme.warn : Theme.text) : Theme.textMuted
                                    }
                                    Text {
                                        visible: root.shownMm > 0
                                        Layout.alignment: Qt.AlignBaseline
                                        text: qsTr("mm")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fzMd
                                        color: Theme.textMuted
                                    }
                                    Item { Layout.fillWidth: true }
                                }
                                // Points posés, tant que la mesure est en cours.
                                RowLayout {
                                    id: pointsLine
                                    objectName: "measurePointsLine"
                                    visible: root.hasFish && !root.savedMeasured
                                        && (root.lengthMm <= 0 || (root._step > 0 && root._step < 4))
                                    spacing: Theme.s2
                                    PointDot { objectName: "headPointDot"; letter: qsTr("A"); tip: qsTr("Tête"); pointState: root.headState }
                                    PointDot { objectName: "tailPointDot"; letter: qsTr("B"); tip: qsTr("Queue"); pointState: root.tailState }
                                }
                                OutlineButton {
                                    id: measureButton
                                    objectName: "measureSelectedBoxButton"
                                    Layout.column: lengthRow.stacked ? 0 : 2
                                    Layout.row: lengthRow.stacked ? 1 : 0
                                    // Longueur enregistrée douteuse : le bloc
                                    // d'alerte porte ce geste ; longueur
                                    // connue : il est au menu « … ».
                                    visible: root.lengthMm <= 0 && !root.storedDoubtShown
                                    text: qsTr("Mesurer")
                                    requires: root.measureBoxReady
                                    disabledReason: root.measureBoxReason
                                    tooltipText: qsTr("Place les points A et B d'après le cadre ; ajustez-les ensuite dans les deux vues.")
                                    onClicked: root.measureFromBox()
                                }
                            }
                            // Longueur gardée malgré un doute : une phrase orange,
                            // les raisons au survol (lot S : plus de mur de texte).
                            RowLayout {
                                objectName: "savedMeasureDoubtRow"
                                Layout.fillWidth: true
                                visible: root.keptDoubtShown
                                spacing: Theme.s2
                                SessionBar.Glyph {
                                    Layout.preferredWidth: Theme.s4
                                    Layout.preferredHeight: Theme.s4
                                    Layout.alignment: Qt.AlignTop
                                    Layout.topMargin: 2
                                    name: "warning"
                                    weight: 2
                                    tint: Theme.warn
                                }
                                AppLabel {
                                    objectName: "savedMeasureDoubtNote"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: root.keptDoubtLead
                                    color: Theme.warn
                                    font.pixelSize: Theme.fzSm
                                    font.weight: Font.DemiBold
                                    wrapMode: Text.WordWrap
                                }
                                InfoDot {
                                    objectName: "savedMeasureDoubtReasons"
                                    Layout.alignment: Qt.AlignTop
                                    visible: root.keptDoubtReasons.length > 0
                                    text: root.keptDoubtReasons
                                }
                            }
                            // Cadre tracé à droite, poisson non retrouvé à gauche.
                            AppLabel {
                                objectName: "leftEstimatedNote"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: root.leftEstimated
                                text: root.leftEstimateText
                                color: Theme.warn
                                font.pixelSize: Theme.fzSm
                                wrapMode: Text.WordWrap
                            }

                            // Longueur douteuse : le doute en clair, le geste pour
                            // reprendre, et « garder quand même ». Rien ne bloque,
                            // rien ne part en silence.
                            Rectangle {
                                id: doubtBlock
                                objectName: "measureDoubtBlock"
                                Layout.fillWidth: true
                                visible: root.doubtShown || root.storedDoubtShown
                                implicitHeight: doubtColumn.implicitHeight + 2 * Theme.s3
                                radius: Theme.radiusSm
                                color: Theme.warnSoft
                                border.color: Theme.warn
                                border.width: root.doubtAsked ? 2 : 1
                                ColumnLayout {
                                    id: doubtColumn
                                    anchors.fill: parent
                                    anchors.margins: Theme.s3
                                    spacing: Theme.s2
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme.s2
                                        SessionBar.Glyph {
                                            Layout.preferredWidth: Theme.s4
                                            Layout.preferredHeight: Theme.s4
                                            Layout.alignment: Qt.AlignTop
                                            Layout.topMargin: 2
                                            name: "warning"
                                            weight: 2
                                            tint: Theme.warn
                                        }
                                        AppLabel {
                                            objectName: "measureDoubtTitle"
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            text: root.doubtAsked ? qsTr("Longueur douteuse : reprenez-la ou gardez-la pour enregistrer")
                                                : (root.doubtWaiting || root.storedDoubtShown ? qsTr("Longueur douteuse")
                                                                     : qsTr("Longueur douteuse, gardée : elle sera enregistrée avec son doute"))
                                            color: Theme.warn
                                            font.pixelSize: Theme.fzMd
                                            font.weight: Font.DemiBold
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                    AppLabel {
                                        objectName: "measureDoubtText"
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        text: root.doubtShown ? Measure.measureDoubtText : Data.selectedMeasureDoubtReasons
                                        color: Theme.text
                                        font.pixelSize: Theme.fzSm
                                        lineHeight: 1.3
                                        wrapMode: Text.WordWrap
                                        // Lot S : trois lignes au plus ; le texte
                                        // entier reste au survol.
                                        maximumLineCount: 3
                                        elide: Text.ElideRight
                                        HoverHandler { id: doubtTextHover }
                                        ToolTip.visible: doubtTextHover.hovered && truncated
                                        ToolTip.delay: 300
                                        ToolTip.text: text
                                    }
                                    Flow {
                                        Layout.fillWidth: true
                                        spacing: Theme.s3
                                        GhostButton {
                                            objectName: "retakeRightPointButton"
                                            link: true
                                            visible: Measure.measureDoubtRightPoint >= 0
                                            text: Measure.measureDoubtRightPoint === 1
                                                ? qsTr("Reprendre le point B à droite") : qsTr("Reprendre le point A à droite")
                                            tooltipText: qsTr("Retire ce point de la vue droite : cliquez ensuite au même endroit du poisson, sur la même ligne qu'à gauche.")
                                            onClicked: Measure.retakeRightPoint(Measure.measureDoubtRightPoint)
                                        }
                                        // Longueur enregistrée : ses points ne sont plus
                                        // à l'image, on reprend la mesure entière.
                                        GhostButton {
                                            objectName: "retakeStoredMeasureButton"
                                            link: true
                                            visible: root.storedDoubtShown
                                            // Lot S : même geste, même mot que le lien
                                            // « Mesurer à nouveau » (jamais les deux à la fois).
                                            text: qsTr("Mesurer à nouveau")
                                            requires: root.measureBoxReady
                                            disabledReason: root.measureBoxReason
                                            tooltipText: qsTr("Place les points A et B d'après le cadre ; ajustez-les ensuite dans les deux vues. La longueur enregistrée reste en place jusqu'au nouvel enregistrement.")
                                            onClicked: Fish.measureSelectedBoxLength()
                                        }
                                        GhostButton {
                                            objectName: "keepStoredMeasureButton"
                                            link: true
                                            visible: root.storedDoubtShown
                                            text: qsTr("Garder cette longueur")
                                            requires: !Data.busy && !Measure.playing
                                            disabledReason: qsTr("Attendez la fin de l'enregistrement en cours.")
                                            tooltipText: qsTr("La longueur reste telle quelle ; le doute est noté avec elle, avec votre nom, pour qui relira la mesure.")
                                            onClicked: Data.keepSelectedMeasurement()
                                        }
                                        GhostButton {
                                            objectName: "keepDoubtfulMeasureButton"
                                            link: true
                                            visible: root.doubtWaiting
                                            // Rail resserré (lot S2) : le libellé, plus
                                            // large que la fiche, passe sur deux lignes
                                            // (mêmes mots que le message de Ctrl+Entrée).
                                            wrap: true
                                            width: Math.min(implicitWidth, parent.width)
                                            text: root.isSaved ? qsTr("Enregistrer cette longueur quand même")
                                                               : qsTr("Garder cette longueur quand même")
                                            requires: !Data.busy && !Measure.playing
                                            disabledReason: qsTr("Attendez la fin de l'enregistrement en cours.")
                                            tooltipText: qsTr("La longueur est gardée telle quelle ; le doute est noté avec elle, pour qui relira la mesure.")
                                            onClicked: {
                                                const asked = root.doubtAsked
                                                if (Data.confirmMeasureDoubt() && asked && !root.isSaved)
                                                    root.saveFish()
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        // Premier enregistrement : « Qui annote ? », une fois.
                        FicheSection {
                            visible: root.askingAnnotator
                            ColumnLayout {
                                objectName: "annotatorAsk"
                                Layout.fillWidth: true
                                visible: root.askingAnnotator
                                spacing: Theme.s1
                                AppLabel {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: qsTr("Qui annote ? Votre nom est noté avec ce poisson.")
                                    color: Theme.textMuted
                                    font.pixelSize: Theme.fzSm
                                    wrapMode: Text.WordWrap
                                }
                                AppTextField {
                                    id: annotatorField
                                    objectName: "annotatorNameField"
                                    Layout.fillWidth: true
                                    implicitHeight: Theme.controlH + Theme.s1
                                    placeholderText: qsTr("Prénom Nom")
                                    Keys.onReturnPressed: root.confirmAnnotator()
                                    Keys.onEnterPressed: root.confirmAnnotator()
                                    Keys.onEscapePressed: root.skipAnnotator()
                                }
                                AppLabel {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    visible: root.annotatorError.length > 0
                                    text: root.annotatorError
                                    color: Theme.warn
                                    font.pixelSize: Theme.fzSm
                                    wrapMode: Text.WordWrap
                                }
                                Flow {
                                    Layout.fillWidth: true
                                    spacing: Theme.s2
                                    GhostButton {
                                        objectName: "annotatorConfirm"
                                        link: true
                                        text: root._saveAfterAnnotator ? qsTr("Noter ce nom et enregistrer") : qsTr("Noter ce nom")
                                        onClicked: root.confirmAnnotator()
                                    }
                                    GhostButton {
                                        objectName: "annotatorLater"
                                        link: true
                                        text: qsTr("Plus tard")
                                        tooltipText: root._saveAfterAnnotator
                                            ? qsTr("Enregistre le poisson quand même, sans nom d'annotateur.")
                                            : qsTr("Referme cette ligne ; le nom pourra être donné plus tard.")
                                        onClicked: root.skipAnnotator()
                                    }
                                }
                            }
                        }
                    }

                    // ── Comportements : poisson enregistré seulement ─────
                    FicheSection {
                        id: eventsSection
                        objectName: "fishEventsSection"
                        visible: root.isSaved
                        readonly property real chrome: 1 + Theme.s3 + Theme.s4
                        FishEventsPanel {
                            id: eventsPanel
                            Layout.fillWidth: true
                            ficheDirty: root.modified
                            saveGuard: root.saveGuard
                            // La liste prend la place qui reste et défile
                            // seule ; deux lignes au moins restent visibles.
                            listRoom: Math.max(Math.min(eventsPanel.listContentHeight, Theme.measureEventRowH * 2),
                                bodyArea.height - footer.height - upper.implicitHeight
                                    - eventsSection.chrome - eventsPanel.chromeHeight)
                        }
                    }
                }
            }

            // ── Pied : la seule action pleine, son raccourci dedans ──────
            ColumnLayout {
                id: footer
                y: workflowFlick.height
                width: parent.width
                height: saveButton.visible ? implicitHeight : 0
                spacing: 0
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    visible: saveButton.visible
                    color: Theme.border2
                }
                Rectangle {
                    id: saveButton
                    objectName: "saveFishButton"
                    // Un poisson déjà enregistré et non modifié n'a rien à
                    // enregistrer (lot S2) : pas de bouton.
                    visible: root.hasFish && (!root.isSaved || root.modified || root.askingAnnotator)
                    property string text: qsTr("Enregistrer")
                    property bool requires: Data.dbAvailable && !Data.busy && !Measure.playing && root.hasFish
                    property string disabledReason: root.speciesUnknown
                        ? qsTr("Espèce inconnue : choisissez dans la liste, ou enregistrez sans espèce.")
                        : (!root.hasFish ? root.noFishText
                        : (Measure.playing ? qsTr("Mettez la vidéo en pause pour enregistrer le poisson.")
                        : (Data.busy ? qsTr("Enregistrement en cours : un instant.")
                        : (!Data.dbAvailable ? qsTr("Base d'annotations indisponible : rien ne peut être enregistré.")
                        : qsTr("Sélectionnez un poisson et mettez la vidéo en pause.")))))
                    readonly property bool actionable: saveButton.enabled && saveButton.requires
                        && !root.speciesUnknown
                    property bool _tipPinned: false
                    signal clicked()
                    onClicked: root.saveFish()

                    Layout.fillWidth: true
                    Layout.topMargin: Theme.s3
                    Layout.preferredHeight: Theme.measureSaveH
                    radius: Theme.radiusSm
                    color: !saveButton.actionable ? Theme.surfaceDisabled
                        : (saveMouse.pressed || saveMouse.containsMouse ? Theme.accentHover : Theme.accent)
                    border.width: saveButton.actionable ? 0 : 1
                    border.color: Theme.borderDisabled
                    Behavior on color { ColorAnimation { duration: Theme.motionFast } }
                    Accessible.role: Accessible.Button
                    Accessible.name: saveButton.text

                    Text {
                        objectName: "saveFishLabel"
                        x: Theme.s3 + 2
                        anchors.verticalCenter: parent.verticalCenter
                        text: saveButton.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzMd
                        font.weight: Font.DemiBold
                        color: saveButton.actionable ? Theme.textOnAccent : Theme.textDisabled
                    }
                    Rectangle {
                        objectName: "saveFishShortcutHint"
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.s3 + 2
                        anchors.verticalCenter: parent.verticalCenter
                        width: keycap.implicitWidth + Theme.s2 + 2
                        height: Theme.s5
                        radius: Theme.measureKeycapRadius
                        color: "transparent"
                        border.width: 1
                        border.color: saveButton.actionable ? Qt.rgba(1, 1, 1, 0.45) : Theme.borderDisabled
                        Text {
                            id: keycap
                            anchors.centerIn: parent
                            text: root.saveShortcutText
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fzSm
                            color: saveButton.actionable ? Theme.textOnAccent : Theme.textDisabled
                        }
                    }
                    Timer { id: saveTip; interval: 3200; onTriggered: saveButton._tipPinned = false }
                    MouseArea {
                        id: saveMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: saveButton.actionable ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: {
                            if (saveButton.actionable) {
                                saveButton.clicked()
                            } else {
                                saveButton._tipPinned = true
                                saveTip.restart()
                            }
                        }
                    }
                    AppToolTip {
                        delay: saveButton._tipPinned ? 0 : 600
                        visible: (saveMouse.containsMouse || saveButton._tipPinned) && text.length > 0
                        text: saveButton.actionable ? "" : saveButton.disabledReason
                    }
                }
            }
        }

        // Sans poisson : le reste de la hauteur reste au fond, sous le geste.
        Item { Layout.fillHeight: true; visible: !root.hasFish }
    }
}
