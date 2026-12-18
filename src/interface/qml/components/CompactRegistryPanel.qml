import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Rectangle {
    id: root
    objectName: "compactRegistryPanel"
    // Registre logé sous les vidéos (grand écran) : tableau dense, une ligne
    // par poisson, au lieu des cartes du panneau latéral.
    property bool dense: false
    // Registre replié : sa barre seule. Un clic sur le titre demande
    // l'ouverture ou le repli.
    property bool collapsed: false
    signal collapseToggled()
    color: Theme.panel
    // Tiroir sous les vues bord à bord : un panneau plat, séparé d'un filet.
    border.color: Theme.border2
    border.width: root.dense ? 0 : 1
    radius: root.dense ? 0 : Theme.radiusMd
    clip: root.dense
    Rectangle {
        visible: root.dense
        width: parent.width
        height: 1
        color: Theme.border2
    }

    // Un suivi ouvert ou son calcul en cours : un clic sur une ligne ne
    // change pas de poisson. `Fish.followState` (lot U) vaut « », « ouvert »
    // ou « calcul ».
    readonly property bool followBusy: Fish.followState.length > 0
    // Trop bas pour une ligne (poignée tirée jusqu'à la barre) ou replié :
    // la barre seule, sans tableau.
    readonly property bool barOnly: root.collapsed
        || root.height < Theme.measureDrawerHeadH + Theme.controlH + Theme.measureRegistryRowH

    // ── Recherche d'une espèce (tiroir) ──────────────────────────────────
    // Insensible à la casse et aux accents, sur le nom commun et le nom
    // latin : « zebra », « ZÉBRA » et « Zebrasoma » trouvent le même poisson.
    property string searchText: ""
    readonly property string searchKey: Theme.searchKey(root.searchText)
    function rowMatches(species, genus, family) {
        if (root.searchKey.length === 0)
            return true
        const names = root.displayNames(species, genus, family)
        return Theme.searchKey(names.common + " " + names.latin).indexOf(root.searchKey) >= 0
    }
    // Lignes qui répondent à la recherche (les lignes hors de vue ne sont
    // pas créées par la liste : on compte sur le modèle).
    property int matchCount: 0
    function _countMatches() {
        let n = 0
        for (let i = 0; i < searchRows.count; ++i) {
            const row = searchRows.objectAt(i)
            if (row && root.rowMatches(row.species, row.genus, row.family))
                ++n
        }
        root.matchCount = n
    }
    onSearchKeyChanged: root._countMatches()
    onCommonNamesChanged: {
        Qt.callLater(root._countMatches)
        if (root.sortKey === "species")
            Qt.callLater(root._reorder)
    }
    Instantiator {
        id: searchRows
        model: root.dense ? Data.registry : null
        delegate: QtObject {
            required property string annId
            required property string species
            required property string genus
            required property string family
            required property var eventChips
            required property var eventBadges
            required property real measurementMm
            required property bool lengthDoubtful
            required property string lengthNote
            required property int frameIndex
            required property string mediaId
            required property string takeTime
            required property int fishNumber
            // Une valeur triée change sur place : la ligne reprend son rang.
            function resort() {
                if (root.sortKey.length > 0)
                    Qt.callLater(root._reorder)
            }
            onSpeciesChanged: resort()
            onGenusChanged: resort()
            onFamilyChanged: resort()
            onMeasurementMmChanged: resort()
            onEventBadgesChanged: resort()
        }
        onObjectAdded: {
            Qt.callLater(root._countMatches)
            Qt.callLater(root._reorder)
        }
        onObjectRemoved: {
            Qt.callLater(root._countMatches)
            Qt.callLater(root._reorder)
        }
    }

    // ── Tri, lignes choisies, copie, largeurs : le tableau commun ────────
    // Les règles sont dans TableBehavior, les mêmes qu'au Bilan.
    TableBehavior {
        id: grid
        sizeKey: "measure.registryColumn"
    }
    property alias sortKey: grid.sortKey
    property alias sortDescending: grid.sortDescending
    readonly property var pickedIds: grid.picked
    function toggleSort(key) { grid.toggleSort(key) }
    // Ctrl+F (Main.qml, par la page) : le curseur dans la recherche.
    function focusSearch() {
        searchField.forceActiveFocus()
        searchField.selectAll()
    }
    onSortKeyChanged: root._reorder()
    onSortDescendingChanged: root._reorder()
    // Valeur triée : ce que la case écrit (null : rien d'écrit).
    function sortValue(row, key) {
        if (key === "num")
            return row.fishNumber > 0 ? row.fishNumber : null
        if (key === "length")
            return row.measurementMm > 0 ? row.measurementMm : null
        if (key === "time")
            return row.frameIndex
        if (key === "events") {
            const badges = row.eventBadges || []
            let total = 0
            for (let i = 0; i < badges.length; ++i)
                total += Number(badges[i].count) || 0
            return total > 0 ? total : null
        }
        const names = root.displayNames(row.species, row.genus, row.family)
        const text = !names.identified ? "" : (key === "species" ? names.common : names.latin)
        return text.length > 0 ? Theme.searchKey(text) : null
    }
    // Lignes du modèle dans l'ordre affiché. `rowsEpoch` avance à chaque
    // relecture : une ligne affichée relit alors son poisson (le registre
    // rechargé garde souvent le même ordre, la liste ne se refait pas).
    property var order: []
    property int rowsEpoch: 0
    function _reorder() {
        const keys = []
        const rows = []
        for (let i = 0; i < searchRows.count; ++i) {
            const row = searchRows.objectAt(i)
            if (!row)
                continue
            keys[i] = root.sortKey.length > 0 ? root.sortValue(row, root.sortKey) : null
            rows.push(i)
        }
        root.order = grid.sortRows(rows, keys)
        root.rowsEpoch += 1
        Qt.callLater(root.showSelectedRow)
    }
    function showSelectedRow() {
        const at = root.order.indexOf(Data.selectedRegistryRow)
        if (at >= 0 && root.dense)
            denseList.positionViewAtIndex(at, ListView.Contain)
    }

    // ── Lignes affichées, de haut en bas ─────────────────────────────────
    function _source(sourceRow) {
        return searchRows.objectAt(sourceRow)
    }
    function shownIds() {
        const ids = []
        for (let i = 0; i < root.order.length; ++i) {
            const row = root._source(root.order[i])
            if (row && root.rowMatches(row.species, row.genus, row.family))
                ids.push(String(row.annId))
        }
        return ids
    }
    function sourceRowOf(annId) {
        for (let i = 0; i < searchRows.count; ++i) {
            const row = root._source(i)
            if (row && String(row.annId) === String(annId))
                return i
        }
        return -1
    }
    // Flèches haut et bas : la ligne voisine s'ouvre, la fiche suit.
    function moveRow(delta) {
        if (root.followBusy)
            return false
        const ids = root.shownIds()
        if (ids.length === 0)
            return false
        const at = ids.indexOf(Data.selectedAnnId)
        const next = at < 0 ? (delta > 0 ? 0 : ids.length - 1) : at + delta
        if (next < 0 || next >= ids.length)
            return false
        grid.clearPicked()
        grid.anchor = ids[next]
        Data.focusRegistryRow(root.sourceRowOf(ids[next]))
        return Data.selectedAnnId === ids[next]
    }
    // Supprimer un poisson : le geste de sa fiche, rien d'autre.
    function deleteFish(annId) {
        const id = String(annId || "")
        if (id.length === 0 || root.followBusy || Data.busy === true)
            return
        if (Data.selectedAnnId !== id)
            Data.focusRegistryRow(root.sourceRowOf(id))
        if (Data.selectedAnnId === id)
            Data.deleteSelectedObservation()
    }
    // Copier : les lignes choisies, sinon le poisson ouvert, sinon tout.
    readonly property string headLengthMm: qsTr("Longueur (mm)")
    function copyLine(row) {
        const names = root.displayNames(row.species, row.genus, row.family)
        const events = (row.eventChips || []).map(function(chip) {
            return chip.kind === "plus" ? String(chip.detail).split(" · ").join(", ") : chip.text
        })
        return [row.fishNumber > 0 ? row.fishNumber : "",
                names.common,
                [names.latin, names.note].filter(function(t) { return t.length > 0 }).join(" "),
                row.measurementMm > 0 ? grid.decimal(row.measurementMm, 1) : "",
                events.join(", "),
                root.timeText(row.frameIndex, row.mediaId, row.takeTime)]
    }
    function copyRows() {
        const ids = grid.chosen(root.shownIds(), Data.selectedAnnId)
        const lines = []
        for (let i = 0; i < ids.length; ++i) {
            const row = root._source(root.sourceRowOf(ids[i]))
            if (row)
                lines.push(root.copyLine(row))
        }
        grid.copy([root.headNum, root.headSpecies, root.headLatin, root.headLengthMm,
                   root.headEvents, root.headTime], lines)
    }

    // ── Écrire dans une case (double-clic sur Espèce ou Nom latin) ───────
    // La case devient le champ de recherche de la fiche : même liste, même
    // règle d'écriture. Le choix part par `taxonChosen` vers la fiche, qui
    // l'enregistre ; Échap ou un clic ailleurs referme sans rien écrire.
    property var taxonOptions: []
    signal taxonChosen(string text, int rank)
    signal editClosed()
    property string editAnnId: ""
    property string editColumn: ""
    function beginEdit(annId, column) {
        // Seul le poisson ouvert s'écrit : sa fiche porte l'enregistrement.
        if (root.followBusy || annId.length === 0 || Data.selectedAnnId !== annId)
            return
        root.editColumn = column
        root.editAnnId = annId
    }
    function endEdit(giveFocusBack) {
        if (root.editAnnId.length === 0)
            return
        root.editAnnId = ""
        if (giveFocusBack) {
            root.editClosed()
            // Le clavier reste au tableau : flèches, Entrée et Suppr suivent.
            table.takeKeys()
        }
    }
    // Tab : la case suivante qui s'écrit (Espèce, Nom latin, puis la ligne
    // d'après) ; Maj + Tab : la précédente.
    function tabEdit(delta) {
        const id = root.editAnnId.length > 0 ? root.editAnnId : Data.selectedAnnId
        if (id.length === 0)
            return
        if (root.editAnnId.length === 0)
            root.beginEdit(id, delta > 0 ? "species" : "latin")
        else
            root._tabFrom(id, root.editColumn, delta)
    }
    function _tabFrom(id, column, delta) {
        const inRow = delta > 0 ? column === "species" : column === "latin"
        root.endEdit(false)
        if (inRow)
            root.beginEdit(id, delta > 0 ? "latin" : "species")
        else if (root.moveRow(delta))
            root.beginEdit(Data.selectedAnnId, delta > 0 ? "species" : "latin")
        else
            table.takeKeys()
    }
    // Tab dans une case en écriture, comme dans un tableur : la case est
    // validée avant de passer à la suivante, par la règle d'Entrée
    // (`acceptSuggestion` : la ligne en surbrillance, ou la seule
    // proposition). Une saisie qui reste à trancher garde la case, sa liste
    // ouverte ; une case inchangée n'écrit rien.
    property bool _tabbing: false
    function tabCommit(search, delta) {
        const id = root.editAnnId
        const column = root.editColumn
        root._tabbing = true
        const written = search.acceptSuggestion()
        root._tabbing = false
        if (written || search.matchesOption)
            root._tabFrom(id, column, delta)
    }
    function commitEdit(text, rank) {
        // Écrit par Tab : le clavier va à la case suivante, pas à la vidéo.
        root.endEdit(!root._tabbing)
        root.taxonChosen(text, rank)
    }
    Connections {
        target: Data
        function onSelectedAnnIdChanged() {
            if (root.editAnnId !== Data.selectedAnnId)
                root.endEdit(false)
        }
    }
    // Le champ d'une case ne garde pas Tab pour lui (il passerait au champ
    // suivant de la fenêtre) : la touche remonte à la case, qui passe à la
    // case suivante.
    function _leaveTabToCell(item) {
        if (item.objectName === "taxonSearchInput") {
            item.activeFocusOnTab = false
            return true
        }
        const kids = item.children || []
        for (let i = 0; i < kids.length; ++i)
            if (root._leaveTabToCell(kids[i]))
                return true
        return false
    }
    onFollowBusyChanged: if (root.followBusy) root.endEdit(false)

    // Temps d'une ligne dans sa vidéo (« 05:02 »). Poisson d'une autre prise :
    // sa prise et son instant, comme au bilan (« Prise 1 · 00:30 ») ; sans
    // rien de connu, son numéro d'image (« image 16740 »), en entier.
    function timeText(frame, mediaId, takeTime) {
        const clock = root.timeKnown(mediaId) ? Theme.clockText(frame, Measure.leftFps) : ""
        if (clock.length > 0)
            return clock
        return String(takeTime || "").length > 0 ? String(takeTime) : qsTr("image %1").arg(frame)
    }
    function timeKnown(mediaId) {
        const media = String(Data.mediaId || "")
        const sameTake = media.length === 0 || String(mediaId || "") === media
        return sameTake && Number(Measure.leftFps) > 0
    }

    // ── Colonnes chiffrées : la largeur de leur plus longue valeur ───────
    // Mesurée dans la police réelle de la cellule (chiffres tabulaires
    // compris), en-tête compris : « 92 926,3 mm » ou « image 16740 » ne sont
    // jamais coupés (recette du 29/11). Deux tailles dans tout le tableau :
    // les en-têtes, et le reste.
    readonly property string headNum: qsTr("N°")
    readonly property string headLength: qsTr("Longueur")
    readonly property string headTime: qsTr("Temps")
    readonly property string headSpecies: qsTr("Espèce")
    readonly property string headLatin: qsTr("Nom latin")
    readonly property string headEvents: qsTr("Événements")
    readonly property string notMeasuredText: qsTr("non mesuré")
    readonly property string draftTimeText: qsTr("en cours")
    FontMetrics {
        id: headMetrics
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fzSm
    }
    FontMetrics {
        id: cellMetrics
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fzMd
        font.features: { "tnum": 1 }
    }
    // Lire `font` lie la largeur à la police : le texte grandit avec la
    // fenêtre (Theme.sz), la colonne doit suivre (advanceWidth seul n'est
    // pas une dépendance de liaison).
    function _w(metrics, text) {
        const font = metrics.font
        return font.pixelSize > 0 ? Math.ceil(metrics.advanceWidth(String(text))) : 0
    }
    // Un titre de colonne garde la place de sa flèche de tri : la colonne ne
    // bouge pas quand on trie.
    readonly property int sortMarkSize: Theme.s3
    readonly property int sortMarkW: root.sortMarkSize + Theme.s1
    function _headW(text) {
        return root._w(headMetrics, text) + root.sortMarkW
    }
    readonly property real numTextW: Math.max(root._headW(root.headNum),
        root._w(cellMetrics, String(Math.max(1, searchRows.count))), root._w(cellMetrics, "+"))
    readonly property real lengthTextW: {
        let w = Math.max(root._headW(root.headLength), root._w(cellMetrics, root.notMeasuredText))
        for (let i = 0; i < searchRows.count; ++i) {
            const row = searchRows.objectAt(i)
            if (row && row.measurementMm > 0)
                w = Math.max(w, root._w(cellMetrics, root.lengthText(row.measurementMm)))
        }
        if (Data.draftActive && root.draftMm > 0)
            w = Math.max(w, root._w(cellMetrics, root.lengthText(root.draftMm)))
        return w
    }
    readonly property real timeTextW: {
        let w = Math.max(root._headW(root.headTime),
                         root._w(cellMetrics, root.draftTimeText))
        for (let i = 0; i < searchRows.count; ++i) {
            const row = searchRows.objectAt(i)
            if (row)
                w = Math.max(w, root._w(cellMetrics, root.timeText(row.frameIndex, row.mediaId, row.takeTime)))
        }
        return w
    }
    // Repère d'un événement : un point pour un instant, une barre pour un
    // suivi (les deux formes de la fiche). Le plus large des événements
    // écrits fixe la largeur minimale de leur colonne.
    readonly property int chipGap: Theme.s2
    function chipGlyphW(kind) {
        return kind === "plus" ? 0 : Theme.s4
    }
    // `one` : le plus large événement seul ; `line` : la plus large suite
    // d'événements d'un poisson, écrite sur une ligne.
    readonly property int chipSpacing: Theme.s3
    readonly property var chipWidths: {
        let one = root._headW(root.headEvents)
        let line = one
        for (let i = 0; i < searchRows.count; ++i) {
            const row = searchRows.objectAt(i)
            const chips = row ? (row.eventChips || []) : []
            let sum = 0
            for (let j = 0; j < chips.length; ++j) {
                const glyph = root.chipGlyphW(chips[j].kind)
                const w = root._w(cellMetrics, chips[j].text) + (glyph > 0 ? glyph + root.chipGap : 0)
                one = Math.max(one, w)
                sum += w + (j > 0 ? root.chipSpacing : 0)
            }
            line = Math.max(line, sum)
        }
        return { one: one, line: line }
    }

    // Le plus long nom écrit dans « Espèce » (nom commun) et dans « Nom
    // latin » (toujours le nom latin) : ces colonnes ne cèdent aux événements
    // que la place qu'elles n'emploient pas.
    readonly property var nameWidths: {
        let species = root._headW(root.headSpecies)
        let latin = root._headW(root.headLatin)
        for (let i = 0; i < searchRows.count; ++i) {
            const row = searchRows.objectAt(i)
            if (!row)
                continue
            const names = root.displayNames(row.species, row.genus, row.family)
            species = Math.max(species, root._w(cellMetrics, names.common))
            latin = Math.max(latin, root._w(cellMetrics, names.latin)
                             + (names.note.length > 0 ? root._w(cellMetrics, names.note) + Theme.s2 : 0))
        }
        return { species: species, latin: latin }
    }

    // Brouillon en cours : ce que la fiche sait déjà.
    function _rank(value) {
        const v = String(value || "").trim()
        return v.length > 0 && v !== Data.naLabel && v !== "-" ? v : ""
    }
    readonly property real draftMm: Data.editMeasurementMm > 0 ? Data.editMeasurementMm
        : (Measure.distanceMm > 0 ? Measure.distanceMm : 0)

    // ── État d'identification d'une ligne ────────────────────────────────
    // Même règle que le bilan, les données et les exports
    // (annotations/src/annodb/identification.py, identification_state) :
    // un taxon retenu (espèce, genre ou famille) porte son nom latin, avec
    // « au genre seulement » ou « à la famille seulement » ; sans taxon, un
    // rang dit NA rend le poisson « Non identifiable », sinon il reste
    // « Non identifié » (à identifier). Le modèle écrit « - » pour un rang
    // vide et « NA » pour un rang non identifiable.
    function _taxon(value) {
        const v = String(value || "").trim()
        return v.length > 0 && v !== "-" && v !== Data.naLabel ? v : ""
    }
    function identification(species, genus, family) {
        const sp = root._taxon(species)
        const ge = root._taxon(genus)
        const fa = root._taxon(family)
        if (sp.length > 0)
            return { identified: true, taxon: sp, note: "" }
        if (ge.length > 0)
            return { identified: true, taxon: ge, note: Theme.rankGenusOnlyLabel }
        if (fa.length > 0)
            return { identified: true, taxon: fa, note: Theme.rankFamilyOnlyLabel }
        const na = [species, genus, family].some(function(v) {
            return String(v || "").trim() === Data.naLabel
        })
        return { identified: false, taxon: "", note: "",
                 label: na ? Theme.unidentifiableLabel : Theme.unidentifiedLabel }
    }
    function speciesText(species, genus, family) {
        const id = root.identification(species, genus, family)
        return id.identified ? id.taxon : id.label
    }

    // Noms communs connus, par nom scientifique en minuscules. Le registre
    // ne porte que le nom latin ; la liste d'espèces de la fiche porte
    // « nom commun (nom latin) ». On retient chaque paire vue (la liste se
    // restreint quand une famille est choisie : on n'oublie rien).
    property var commonNames: ({})
    function learnCommonNames(options) {
        const known = Object.assign({}, root.commonNames)
        let added = false
        for (let i = 0; i < (options || []).length; ++i) {
            const label = String(options[i])
            const p = label.lastIndexOf(" (")
            if (p <= 0 || !label.endsWith(")"))
                continue
            const latin = label.substring(p + 2, label.length - 1).trim().toLowerCase()
            if (latin.length > 0 && known[latin] === undefined) {
                known[latin] = label.substring(0, p).trim()
                added = true
            }
        }
        if (added)
            root.commonNames = known
    }
    Component.onCompleted: root.learnCommonNames(Data.speciesOptions)
    Connections {
        target: Data
        function onSpeciesOptionsChanged() { root.learnCommonNames(Data.speciesOptions) }
    }

    // Nom commun en premier s'il existe, nom latin dessous, en italique.
    // Retourne { common, latin, note, identified } : `note` dit le rang
    // retenu au-dessus de l'espèce ; sans identification, `common` porte
    // l'état (« Non identifié », « Non identifiable ») et `latin` est vide.
    function displayNames(species, genus, family) {
        const id = root.identification(species, genus, family)
        if (!id.identified)
            return { common: id.label, latin: "", note: "", identified: false }
        const name = id.taxon
        const p = name.lastIndexOf(" (")
        if (p > 0 && name.endsWith(")"))
            return { common: name.substring(0, p), latin: name.substring(p + 2, name.length - 1),
                     note: id.note, identified: true }
        const common = root.commonNames[name.trim().toLowerCase()]
        return { common: common ? common : "", latin: name, note: id.note, identified: true }
    }

    // Longueur affichée à la française (« 151,0 mm »), comme le dock.
    function lengthText(mm) {
        return qsTr("%1 mm").arg(Number(mm).toLocaleString(Qt.locale("fr_FR"), "f", 1))
    }

    // La barre tient-elle avec le libellé du comptage ? Titre, recherche au
    // plus étroit, nombre trouvé, comptage entier, marges et écarts.
    readonly property int searchMinW: Theme.s6 * 5
    readonly property real headerFullW: titleRow.implicitWidth + root.searchMinW
        + (searchCount.visible ? searchCount.implicitWidth + Theme.s3 : 0)
        + countBar.fullWidth + 5 * Theme.s3

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: root.dense ? 0 : Theme.s3
        spacing: root.dense ? 0 : Theme.s2
        RowLayout {
            id: headerRow
            objectName: "registryHeader"
            readonly property int barH: root.dense ? Math.min(Theme.measureDrawerHeadH, root.height) : Theme.controlH
            Layout.fillWidth: true
            Layout.preferredHeight: barH
            Layout.minimumHeight: barH
            Layout.maximumHeight: barH
            Layout.leftMargin: root.dense ? Theme.s3 : 0
            Layout.rightMargin: root.dense ? Theme.s3 : 0
            spacing: root.dense ? Theme.s3 : Theme.s2
            WorkspaceIcon { name: "list"; visible: !root.dense }
            // Titre : un clic dessus replie ou rouvre le registre.
            Item {
                id: titleArea
                objectName: "registryDrawerToggle"
                Layout.fillWidth: !root.dense
                Layout.preferredWidth: titleRow.implicitWidth
                Layout.minimumWidth: root.dense ? titleRow.implicitWidth : 0
                Layout.preferredHeight: Theme.controlH
                Accessible.role: Accessible.Button
                Accessible.name: root.collapsed ? qsTr("Ouvrir le registre") : qsTr("Replier le registre")
                Row {
                    id: titleRow
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.s1
                    AppLabel {
                        text: qsTr("Registre")
                        font.weight: Font.DemiBold
                        font.pixelSize: Theme.fzMd
                    }
                    AppLabel {
                        objectName: "denseRegistryCount"
                        visible: root.dense
                        text: "· " + Theme.plural(Data.registryCount, qsTr("poisson"), qsTr("poissons"))
                        font.weight: Font.Normal
                        font.pixelSize: Theme.fzMd
                        color: Theme.textMuted
                    }
                }
                TapHandler {
                    enabled: root.dense
                    onTapped: root.collapseToggled()
                }
                HoverHandler {
                    enabled: root.dense
                    cursorShape: Qt.PointingHandCursor
                }
            }
            AppLabel {
                visible: !root.dense
                text: Data.registryCount
                color: Theme.accentText
                font.family: Theme.monoFamily
            }
            // Recherche d'une espèce.
            Rectangle {
                id: searchBox
                objectName: "registrySearchBox"
                visible: root.dense && !root.barOnly
                // Elle cède sa largeur avant que la barre ne déborde.
                Layout.fillWidth: true
                Layout.preferredWidth: Math.min(Theme.s6 * 13, Math.max(Theme.s6 * 7, root.width * 0.24))
                Layout.maximumWidth: Layout.preferredWidth
                Layout.minimumWidth: root.searchMinW
                Layout.preferredHeight: Theme.controlH
                radius: Theme.radiusSm
                color: Theme.surface
                border.width: searchField.activeFocus ? 2 : 1
                border.color: searchField.activeFocus ? Theme.accent : Theme.border2
                Behavior on border.color { ColorAnimation { duration: Theme.motionFast } }
                SessionBar.Glyph {
                    id: searchGlyph
                    anchors.left: parent.left
                    anchors.leftMargin: Theme.s2
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.s4
                    height: Theme.s4
                    name: "search"
                    weight: 2
                    tint: searchField.activeFocus ? Theme.accentText : Theme.textDim
                }
                TextField {
                    id: searchField
                    objectName: "registrySearchField"
                    anchors.left: searchGlyph.right
                    anchors.right: clearSearch.visible ? clearSearch.left : parent.right
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    leftPadding: Theme.s2
                    rightPadding: Theme.s2
                    topPadding: 0
                    bottomPadding: 0
                    verticalAlignment: Text.AlignVCenter
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    color: Theme.text
                    selectionColor: Theme.accentSoft
                    selectedTextColor: Theme.accentText
                    placeholderText: qsTr("Rechercher une espèce")
                    placeholderTextColor: Theme.textDim
                    background: Item {}
                    Accessible.name: placeholderText
                    onTextChanged: root.searchText = text
                    Keys.onEscapePressed: {
                        text = ""
                        focus = false
                    }
                }
                ToolButton {
                    id: clearSearch
                    objectName: "registrySearchClear"
                    visible: searchField.text.length > 0
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.controlH - Theme.s1
                    height: Theme.controlH - Theme.s1
                    Accessible.name: qsTr("Effacer la recherche")
                    ToolTip.visible: hovered
                    ToolTip.delay: 500
                    ToolTip.text: Accessible.name
                    onClicked: searchField.text = ""
                    background: Rectangle {
                        radius: Theme.radiusSm
                        color: clearSearch.hovered ? Theme.surfaceHover : "transparent"
                    }
                    contentItem: Item {
                        SessionBar.Glyph {
                            anchors.centerIn: parent
                            width: Theme.s3
                            height: Theme.s3
                            name: "close"
                            weight: 2
                            tint: Theme.textMuted
                        }
                    }
                }
            }
            AppLabel {
                id: searchCount
                objectName: "registrySearchCount"
                visible: root.dense && !root.barOnly && root.searchKey.length > 0
                text: root.matchCount > 0
                    ? Theme.plural(root.matchCount, qsTr("trouvé"), qsTr("trouvés"))
                    : qsTr("aucun trouvé")
                color: Theme.textMuted
                font.pixelSize: Theme.fzSm
                font.weight: Font.Normal
                font.features: { "tnum": 1 }
                wrapMode: Text.NoWrap
            }
            Item {
                Layout.fillWidth: true
                visible: root.dense
            }
            // Comptage des poissons visibles sur l'image : il compte des
            // poissons, il vit avec leur liste.
            FrameAbundanceBar {
                id: countBar
                objectName: "registryFrameCount"
                visible: root.dense
                Layout.alignment: Qt.AlignVCenter
                labelShown: root.width >= root.headerFullW
            }
        }
        AppLabel {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            visible: !root.dense
            text: Sessions.hasActiveSession ? Sessions.activeSessionName : qsTr("Vidéos en cours")
            font.pixelSize: Theme.fzXs
            color: Theme.textMuted
            wrapMode: Text.NoWrap
            elide: Text.ElideRight
        }
        ListView {
            id: registryList
            objectName: "compactRegistryList"
            visible: !root.dense
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 6
            model: root.dense ? null : Data.registry
            ScrollBar.vertical: ScrollBar { }
            Connections {
                target: Data
                function onSelectedObservationChanged() {
                    if (Data.selectedRegistryRow >= 0 && !root.dense)
                        registryList.positionViewAtIndex(Data.selectedRegistryRow, ListView.Contain)
                }
            }
            delegate: Rectangle {
                id: card
                objectName: "compactRegistryCard"
                readonly property var names: root.displayNames(species, genus, family)
                width: registryList.width
                height: cardColumn.implicitHeight + 20
                radius: Theme.radiusSm
                color: Data.selectedAnnId === annId ? Theme.accentSoft : Theme.elevated
                border.color: Data.selectedAnnId === annId ? Theme.accent : Theme.border2
                ColumnLayout {
                    id: cardColumn
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 10
                    spacing: 4
                    RowLayout {
                        Layout.fillWidth: true
                        AppLabel {
                            objectName: "compactRegistryCommonName"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: card.names.common.length > 0 ? card.names.common : card.names.latin
                            font.pixelSize: Theme.fzMd
                            font.weight: Font.DemiBold
                            font.italic: card.names.common.length === 0 && card.names.identified
                            color: card.names.identified ? Theme.text : Theme.textMuted
                            // Noms communs longs : deux lignes plutôt qu'une coupe.
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                        }
                        AppLabel {
                            objectName: "compactRegistryLength"
                            text: measurementMm > 0 ? root.lengthText(measurementMm) : ""
                            font.pixelSize: Theme.fzXs
                            color: lengthDoubtful ? Theme.warn : Theme.accentText
                            wrapMode: Text.NoWrap
                        }
                    }
                    AppLabel {
                        objectName: "compactRegistryLatinName"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        visible: text.length > 0
                        text: [card.names.common.length > 0 ? card.names.latin : "", card.names.note]
                            .filter(function(t) { return t.length > 0 }).join(" · ")
                        font.pixelSize: Theme.fzSm
                        font.italic: true
                        color: Theme.textMuted
                        wrapMode: Text.NoWrap
                        elide: Text.ElideRight
                    }
                    AppLabel {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: qsTr("Image %1").arg(frameIndex) + (trackId.length > 0 ? qsTr(" · piste liée") : "")
                        color: Theme.textMuted
                        font.pixelSize: Theme.fzXs
                        wrapMode: Text.NoWrap
                        elide: Text.ElideRight
                    }
                    // Mêmes logos que le tableau du tiroir : un par type, son nombre.
                    Flow {
                        objectName: "compactRegistryEvents"
                        Layout.fillWidth: true
                        spacing: Theme.s2
                        visible: (eventBadges || []).length > 0
                        Repeater {
                            model: eventBadges || []
                            delegate: Row {
                                required property var modelData
                                spacing: 4
                                EventSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 14; height: 14
                                    icon: modelData.icon || ""
                                    symbol: modelData.symbol
                                    tint: modelData.color.length > 0 ? modelData.color : Theme.textMuted
                                }
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: modelData.label + (modelData.scope !== "track" ? " " + modelData.count : "")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fzXs
                                    color: Theme.textMuted
                                }
                            }
                        }
                    }
                    AppLabel {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        visible: (eventBadges || []).length === 0
                        text: qsTr("Aucun événement")
                        color: Theme.textDim
                        font.pixelSize: Theme.fzXs
                        wrapMode: Text.NoWrap
                        elide: Text.ElideRight
                    }
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    enabled: !root.followBusy
                    hoverEnabled: true
                    onClicked: Data.focusRegistryRow(index)
                    ToolTip.visible: containsMouse
                    ToolTip.delay: 700
                    ToolTip.text: species + (eventSummary.length > 0 ? "\n" + eventSummary : "")
                        + (lengthNote.length > 0 ? "\n" + lengthNote : "")
                }
            }
            AppLabel {
                anchors.centerIn: parent
                width: parent.width
                visible: Data.registryCount === 0
                text: qsTr("Les poissons enregistrés apparaîtront ici.")
                horizontalAlignment: Text.AlignHCenter
                color: Theme.textDim
                wrapMode: Text.WordWrap
            }
        }

        // ── Tableau du registre (sous les vidéos) ────────────────────────
        // Une ligne par poisson : N°, espèce, nom latin, longueur,
        // événements, temps. Les chiffres ont la largeur de leur plus longue
        // valeur ; les événements gardent au moins celle du plus long d'entre
        // eux et passent à la ligne plutôt que d'être coupés ; les noms
        // prennent le reste. Ligne choisie (poisson ouvert, ou brouillon
        // « en cours ») : fond bleu. Un clic mène au poisson.
        Rectangle {
            visible: table.visible
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Theme.border2
        }
        Item {
            id: table
            objectName: "denseRegistryTable"
            visible: root.dense && !root.barOnly
            Layout.fillWidth: true
            Layout.fillHeight: true
            readonly property real rowWidth: width
            readonly property int headH: Theme.controlH
            // Marge intérieure d'une cellule, de chaque côté.
            readonly property int cellPad: Theme.s3
            function fit(textW) { return textW + 2 * table.cellPad }
            // Une colonne tirée à la poignée de son titre garde sa largeur
            // (TableBehavior) ; un chiffre n'est jamais coupé pour autant.
            readonly property real wideMax: Math.round(rowWidth * 0.3)
            function chosenWidth(column, own, least) {
                const wanted = grid.wantedWidth(column)
                return wanted > 0 ? Math.max(least, Math.min(wanted, Math.max(least, table.wideMax))) : own
            }
            readonly property real colNum: chosenWidth("num", fit(root.numTextW), fit(root.numTextW))
            readonly property real colLength: chosenWidth("length", fit(root.lengthTextW), fit(root.lengthTextW))
            readonly property real colTime: fit(root.timeTextW)
            // Le clavier au tableau : flèches, Entrée, Tab, Suppr, Ctrl + C.
            // Après le clic : la page rend le clavier à la lecture à chaque
            // clic, le tableau le reprend ensuite. Ce qu'il ne traite pas
            // remonte à la page (Espace, lettres des événements).
            function takeKeys() {
                Qt.callLater(table._takeKeysNow)
            }
            // Jamais à une case en écriture (double-clic : son champ a le clavier).
            function _takeKeysNow() {
                if (root.editAnnId.length === 0 && table.visible)
                    table.forceActiveFocus()
            }
            Keys.onPressed: function(event) {
                if (root.editAnnId.length > 0)
                    return
                const ctrl = (event.modifiers & Qt.ControlModifier) !== 0
                const shift = (event.modifiers & Qt.ShiftModifier) !== 0
                if ((event.key === Qt.Key_Down || event.key === Qt.Key_Up) && !ctrl && !shift) {
                    root.moveRow(event.key === Qt.Key_Down ? 1 : -1)
                    event.accepted = true
                } else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !ctrl) {
                    root.beginEdit(Data.selectedAnnId, "species")
                    event.accepted = root.editAnnId.length > 0
                } else if (event.key === Qt.Key_Tab || event.key === Qt.Key_Backtab) {
                    root.tabEdit(event.key === Qt.Key_Tab ? 1 : -1)
                    event.accepted = true
                } else if (event.key === Qt.Key_Delete && !ctrl) {
                    root.deleteFish(Data.selectedAnnId)
                    event.accepted = true
                } else if (event.key === Qt.Key_C && ctrl) {
                    root.copyRows()
                    event.accepted = true
                } else if (event.key === Qt.Key_A && ctrl) {
                    grid.pickAll(root.shownIds())
                    event.accepted = true
                } else if (event.key === Qt.Key_Escape && grid.picked.length > 0) {
                    grid.clearPicked()
                    event.accepted = true
                }
            }
            // Clic droit sur une ligne.
            Menu {
                id: rowMenu
                objectName: "denseRegistryRowMenu"
                property string annId: ""
                padding: Theme.s1
                implicitWidth: Theme.s6 * 6
                background: Rectangle { color: Theme.surface; radius: Theme.radiusSm; border.color: Theme.border2; border.width: 1 }
                onClosed: table.takeKeys()
                AMMenuItem {
                    objectName: "registryMenuCopy"
                    text: qsTr("Copier")
                    onTriggered: root.copyRows()
                }
                AMMenuItem {
                    objectName: "registryMenuDelete"
                    enabled: !root.followBusy && Data.busy !== true
                    text: qsTr("Supprimer")
                    onTriggered: root.deleteFish(rowMenu.annId)
                }
                AMMenuItem {
                    objectName: "registryMenuGoto"
                    enabled: !root.followBusy
                    text: qsTr("Aller à l'image")
                    onTriggered: Data.focusRegistryRow(root.sourceRowOf(rowMenu.annId))
                }
            }
            readonly property real flexW: Math.max(0, rowWidth - colNum - colLength - colTime)
            // Espèce 20 %, nom latin 17 % de la largeur. Pour que les
            // événements tiennent sur une ligne, ces deux colonnes cèdent la
            // place que leurs noms n'emploient pas ; au-delà, elles ne cèdent
            // que pour que le plus large événement ne soit pas coupé.
            readonly property real speciesFull: Math.round(rowWidth * 0.20)
            readonly property real latinFull: Math.round(rowWidth * 0.17)
            readonly property real speciesNeed: Math.min(speciesFull, fit(root.nameWidths.species))
            readonly property real latinNeed: Math.min(latinFull, fit(root.nameWidths.latin))
            readonly property real namesW: Math.max(0, Math.min(
                speciesFull + latinFull,
                Math.max(speciesNeed + latinNeed, flexW - fit(root.chipWidths.line)),
                flexW - fit(root.chipWidths.one)))
            // La place rendue est prise aux deux colonnes selon ce qu'elles ont de trop.
            readonly property real ownSpecies: {
                const spare = speciesFull + latinFull - namesW
                const slack = (speciesFull - speciesNeed) + (latinFull - latinNeed)
                if (spare <= 0)
                    return speciesFull
                if (spare <= slack && slack > 0)
                    return speciesFull - Math.round(spare * (speciesFull - speciesNeed) / slack)
                return Math.round(namesW * speciesNeed / Math.max(1, speciesNeed + latinNeed))
            }
            readonly property real ownLatin: namesW - ownSpecies
            // Les événements gardent toujours la place du plus large d'entre eux.
            readonly property real namesRoom: Math.max(0, flexW - fit(root.chipWidths.one))
            readonly property real colSpecies: Math.min(namesRoom, chosenWidth("species", ownSpecies, 0))
            readonly property real colLatin: Math.min(namesRoom - colSpecies, chosenWidth("latin", ownLatin, 0))
            readonly property real colEvents: flexW - colSpecies - colLatin
            // Les lignes entrent en cascade à la première apparition seulement.
            property bool entered: false
            Timer {
                interval: Theme.motionSlow * 2
                running: table.visible && !table.entered
                onTriggered: table.entered = true
            }

            // Cellule : largeur de sa colonne, marge de chaque côté.
            component Cell: Item {
                property real w: 0
                default property alias content: cellBox.data
                width: w
                height: parent ? parent.height : 0
                visible: w > 0
                clip: true
                Item {
                    id: cellBox
                    anchors.fill: parent
                    anchors.leftMargin: table.cellPad
                    anchors.rightMargin: table.cellPad
                }
            }
            component CellText: Text {
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.text
                elide: Text.ElideRight
                verticalAlignment: Text.AlignVCenter
            }

            // Événements d'un poisson : la pastille du type (la même icône
            // partout), « Bouchée 3 », « Broutage 1 », puis « +2 ». Ils
            // passent à la ligne quand la colonne manque.
            component EventChips: Flow {
                id: chipFlow
                property var chips: []
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width
                spacing: root.chipSpacing
                Repeater {
                    model: chipFlow.chips
                    delegate: Row {
                        id: chip
                        objectName: "denseRegistryBadge"
                        required property var modelData
                        readonly property real glyphW: root.chipGlyphW(chip.modelData.kind)
                        spacing: root.chipGap
                        EventSymbol {
                            objectName: "denseRegistryBadgeMark"
                            visible: chip.glyphW > 0
                            anchors.verticalCenter: parent.verticalCenter
                            width: chip.glyphW
                            height: chip.glyphW
                            icon: chip.modelData.icon || ""
                            symbol: chip.modelData.symbol || ""
                            tint: (chip.modelData.tint || "").length > 0 ? chip.modelData.tint : Theme.textMuted
                        }
                        Text {
                            objectName: "denseRegistryBadgeText"
                            text: chip.modelData.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fzMd
                            font.features: { "tnum": 1 }
                            color: Theme.textMuted
                        }
                    }
                }
            }

            // Gabarit commun à la ligne d'un poisson et à celle du brouillon.
            component FishRow: Rectangle {
                id: fr
                property bool active: false
                // Choisie à Ctrl ou Maj + clic, sans être le poisson ouvert.
                property bool picked: false
                property bool hovered: false
                property string number: ""
                property string common: ""
                property string latin: ""
                property bool identified: true
                // Rang retenu au-dessus de l'espèce (« au genre seulement »).
                property string note: ""
                // Temps lu dans la vidéo ; sinon le numéro d'image, en gris.
                property bool trailingKnown: true
                property real mm: 0
                // Longueur douteuse jamais confirmée : couleur d'alerte.
                property bool doubtful: false
                // Abscisse de la colonne Longueur (infobulle de la raison).
                readonly property real lengthX: table.colNum + table.colSpecies + table.colLatin
                property var chips: []
                property string trailing: ""
                property bool trailingStrong: false
                // Un nom coupé par sa colonne : la bulle de la ligne le donne.
                readonly property bool namesCut: nameText.truncated || latinText.truncated
                width: table.rowWidth
                height: Math.max(Theme.measureRegistryRowH, eventChips.implicitHeight + Theme.s3)
                color: fr.active ? Theme.accentRow
                    : (fr.picked ? Theme.accentSoft : (fr.hovered ? Theme.surface : "transparent"))
                border.width: 1
                border.color: fr.active ? Theme.accent : (fr.picked ? Theme.accentRow : "transparent")
                Behavior on color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                Behavior on border.color { ColorAnimation { duration: Theme.motionFast; easing.type: Theme.easeOut } }
                // Filet au-dessus de la ligne.
                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    height: 1
                    color: Theme.border
                    z: -1
                }

                Row {
                    anchors.fill: parent
                    Cell {
                        w: table.colNum
                        CellText {
                            objectName: "denseRegistryNumber"
                            text: fr.number
                            font.features: { "tnum": 1 }
                            color: Theme.textMuted
                        }
                    }
                    Cell {
                        w: table.colSpecies
                        CellText {
                            id: nameText
                            objectName: "denseRegistryName"
                            // Le nom commun, ou rien ; sans identification, son état.
                            text: fr.common.length > 0 ? fr.common
                                : (fr.identified ? "" : Theme.unidentifiedLabel)
                            color: fr.identified ? Theme.text : Theme.textMuted
                        }
                    }
                    Cell {
                        w: table.colLatin
                        CellText {
                            id: latinText
                            objectName: "denseRegistryLatin"
                            width: Math.min(implicitWidth, parent.width
                                - (rankNote.visible ? rankNote.implicitWidth + Theme.s2 : 0))
                            // Toujours le nom latin, nom commun connu ou non.
                            text: fr.latin
                            font.italic: true
                            color: fr.common.length > 0 ? Theme.textMuted : Theme.text
                        }
                        CellText {
                            id: rankNote
                            objectName: "denseRegistryRankNote"
                            visible: fr.note.length > 0
                            x: latinText.text.length > 0 ? latinText.width + Theme.s2 : 0
                            width: Math.min(implicitWidth, parent.width - x)
                            text: fr.note
                            color: Theme.textMuted
                        }
                    }
                    Cell {
                        w: table.colLength
                        CellText {
                            objectName: "denseRegistryLength"
                            text: fr.mm > 0 ? root.lengthText(fr.mm) : root.notMeasuredText
                            horizontalAlignment: Text.AlignRight
                            font.features: { "tnum": 1 }
                            color: fr.mm > 0 ? (fr.doubtful ? Theme.warn : Theme.text) : Theme.textMuted
                        }
                    }
                    Cell {
                        objectName: "denseRegistryEvents"
                        w: table.colEvents
                        EventChips {
                            id: eventChips
                            chips: fr.chips
                        }
                    }
                    Cell {
                        w: table.colTime
                        CellText {
                            objectName: "denseRegistryFramePill"
                            text: fr.trailing
                            horizontalAlignment: Text.AlignRight
                            font.features: { "tnum": 1 }
                            color: fr.trailingStrong ? Theme.accentText
                                : (fr.trailingKnown ? Theme.text : Theme.textMuted)
                        }
                    }
                }
            }

            // En-tête des colonnes, fixe au défilement.
            Item {
                id: columnHead
                objectName: "denseRegistryColumns"
                width: table.rowWidth
                height: table.headH
                // Titre de colonne (TableHeadCell) : un clic trie, la poignée
                // de son bord droit règle la largeur.
                component HeadCell: TableHeadCell {
                    property real w: 0
                    objectName: "denseRegistryHead"
                    markName: "denseRegistrySortMark"
                    rules: grid
                    pad: table.cellPad
                    width: w
                    height: parent ? parent.height : 0
                    maxWidth: table.wideMax
                }
                Row {
                    anchors.fill: parent
                    HeadCell { w: table.colNum; label: root.headNum; key: "num"
                               resizable: true; minWidth: table.fit(root.numTextW) }
                    HeadCell { w: table.colSpecies; label: root.headSpecies; key: "species"
                               resizable: true; maxWidth: table.namesRoom - table.colLatin }
                    HeadCell { w: table.colLatin; label: root.headLatin; key: "latin"
                               resizable: true; maxWidth: table.namesRoom - table.colSpecies }
                    HeadCell { w: table.colLength; label: root.headLength; key: "length"; alignRight: true
                               resizable: true; minWidth: table.fit(root.lengthTextW) }
                    HeadCell { w: table.colEvents; label: root.headEvents; key: "events" }
                    HeadCell { w: table.colTime; label: root.headTime; key: "time"; alignRight: true }
                }
            }

            ListView {
                id: denseList
                objectName: "denseRegistryList"
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: columnHead.bottom
                anchors.bottom: parent.bottom
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                // Les lignes du modèle, dans l'ordre du tri (`root.order`).
                model: root.dense ? root.order : []
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                Connections {
                    target: Data
                    function onSelectedObservationChanged() { root.showSelectedRow() }
                }

                // Poisson en cours, pas encore enregistré : une ligne
                // « en cours », en tête, avec ce que la fiche sait déjà.
                header: Item {
                    width: denseList.width
                    height: draftRow.visible ? draftRow.height : 0
                    FishRow {
                        id: draftRow
                        objectName: "denseRegistryDraftRow"
                        visible: Data.draftActive
                        active: true
                        readonly property var names: root.displayNames(
                            root._rank(Data.editSpecies).length > 0 ? root._rank(Data.editSpecies) : "-",
                            root._rank(Data.editGenus).length > 0 ? root._rank(Data.editGenus) : "-",
                            root._rank(Data.editFamily).length > 0 ? root._rank(Data.editFamily) : "-")
                        number: "+"
                        common: names.common
                        latin: names.latin
                        identified: names.identified
                        note: names.note
                        mm: root.draftMm
                        // Même doute que la fiche : à trancher, ou gardé
                        // (« Garder » ne rend pas la longueur sûre).
                        doubtful: Data.measureDoubt || Data.measureDoubtText.length > 0
                        trailing: root.draftTimeText
                        trailingStrong: true
                    }
                }

                delegate: Item {
                    id: row
                    objectName: "denseRegistryRow"
                    // Place à l'écran, et ligne du modèle qu'elle montre.
                    required property int index
                    required property int modelData
                    readonly property int sourceRow: row.modelData
                    readonly property var src: {
                        root.rowsEpoch
                        return searchRows.objectAt(row.sourceRow)
                    }
                    readonly property string annId: row.src ? row.src.annId : ""
                    readonly property string species: row.src ? row.src.species : ""
                    readonly property string genus: row.src ? row.src.genus : ""
                    readonly property string family: row.src ? row.src.family : ""
                    readonly property string mediaId: row.src ? row.src.mediaId : ""
                    readonly property string takeTime: row.src ? row.src.takeTime : ""
                    readonly property int frameIndex: row.src ? row.src.frameIndex : 0
                    readonly property real measurementMm: row.src ? row.src.measurementMm : 0
                    readonly property bool lengthDoubtful: row.src ? row.src.lengthDoubtful : false
                    readonly property string lengthNote: row.src ? row.src.lengthNote : ""
                    readonly property var eventChips: row.src ? row.src.eventChips : []
                    // Numéro stable : rang d'enregistrement du poisson, pas
                    // la place de la ligne (le plus récent est en tête).
                    readonly property int fishNumber: row.src ? row.src.fishNumber : 0
                    readonly property bool editing: row.annId.length > 0 && root.editAnnId === row.annId
                    readonly property bool selected: Data.selectedAnnId === row.annId
                    readonly property bool picked: root.pickedIds.indexOf(row.annId) >= 0
                    readonly property bool matches: root.rowMatches(row.species, row.genus, row.family)
                    readonly property var names: root.displayNames(row.species, row.genus, row.family)
                    // Ce que « +2 » résume, pour la bulle de la ligne.
                    readonly property string hiddenEvents: {
                        const chips = row.eventChips || []
                        return chips.length > 0 ? String(chips[chips.length - 1].detail || "") : ""
                    }
                    // Couleurs lues par les tests : fond et contour de la ligne.
                    readonly property color color: rowBody.color
                    readonly property color edgeColor: rowBody.border.color
                    readonly property int edgeWidth: rowBody.border.width
                    width: denseList.width
                    height: row.matches ? rowBody.height : 0
                    visible: row.matches

                    property real shift: 0
                    transform: Translate { y: row.shift }
                    Component.onCompleted: if (!table.entered && row.index < 8) rowEntry.start()
                    SequentialAnimation {
                        id: rowEntry
                        PropertyAction { target: row; property: "opacity"; value: 0 }
                        PropertyAction { target: row; property: "shift"; value: Theme.s2 }
                        PauseAnimation { duration: Math.max(0, row.index) * 40 }
                        ParallelAnimation {
                            NumberAnimation { target: row; property: "opacity"; to: 1; duration: Theme.motionPanel; easing.type: Theme.easeOut }
                            NumberAnimation { target: row; property: "shift"; to: 0; duration: Theme.motionPanel; easing.type: Theme.easeOut }
                        }
                    }

                    FishRow {
                        id: rowBody
                        active: row.selected
                        picked: row.picked
                        hovered: rowMouse.containsMouse
                        number: String(row.fishNumber > 0 ? row.fishNumber : row.sourceRow + 1)
                        common: row.names.common
                        latin: row.names.latin
                        identified: row.names.identified
                        note: row.names.note
                        mm: row.measurementMm
                        doubtful: row.lengthDoubtful
                        chips: row.eventChips || []
                        trailing: root.timeText(row.frameIndex, row.mediaId, row.takeTime)
                        trailingKnown: root.timeKnown(row.mediaId)
                        MouseArea {
                            id: rowMouse
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            enabled: !root.followBusy
                            hoverEnabled: true
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            // Un clic ouvre le poisson ; un double-clic sur
                            // Espèce ou Nom latin y écrit. Longueur et Temps
                            // sont mesurés : ils ne s'écrivent pas.
                            // Un clic hors de la case en écriture la referme.
                            // Ctrl ou Maj + clic choisit des lignes ; le clic
                            // droit ouvre le menu de la ligne.
                            onClicked: function(mouse) {
                                if (mouse.button === Qt.RightButton) {
                                    if (root.editAnnId.length > 0)
                                        root.endEdit(false)
                                    // Hors des lignes choisies : le menu vise celle-ci.
                                    if (grid.picked.length > 0 ? !row.picked : !row.selected)
                                        grid.pickOnly(row.annId)
                                    rowMenu.annId = row.annId
                                    rowMenu.popup(rowMouse, mouse.x, mouse.y)
                                } else if (row.editing) {
                                    root.endEdit(true)
                                } else {
                                    table.takeKeys()
                                    if (!grid.click(row.annId, root.shownIds(), mouse.modifiers, Data.selectedAnnId))
                                        Data.focusRegistryRow(row.sourceRow)
                                }
                            }
                            onDoubleClicked: function(mouse) {
                                if (mouse.button !== Qt.LeftButton || mouse.modifiers !== Qt.NoModifier)
                                    return
                                const x = mouse.x - table.colNum
                                if (x >= 0 && x < table.colSpecies)
                                    root.beginEdit(row.annId, "species")
                                else if (x >= table.colSpecies && x < table.colSpecies + table.colLatin)
                                    root.beginEdit(row.annId, "latin")
                            }
                            // Sur la colonne Longueur : la raison du doute (ou
                            // la trace d'un doute confirmé), seule. Ailleurs :
                            // ce que la ligne n'écrit pas (image, « +2 »).
                            readonly property bool overLength: rowMouse.mouseX >= rowBody.lengthX
                                && rowMouse.mouseX < rowBody.lengthX + table.colLength
                            readonly property string tip: rowMouse.overLength && row.lengthNote.length > 0
                                ? row.lengthNote
                                : qsTr("Aller à ce poisson (image %1)").arg(row.frameIndex)
                                    + (rowBody.namesCut ? "\n" + [row.names.common, row.names.latin]
                                        .filter(function(t) { return t.length > 0 }).join(" · ") : "")
                                    + (row.hiddenEvents.length > 0 ? "\n" + row.hiddenEvents : "")
                                    + (row.lengthNote.length > 0 ? "\n" + row.lengthNote : "")
                            ToolTip.visible: containsMouse && !row.editing
                            ToolTip.delay: 700
                            ToolTip.text: rowMouse.tip
                        }
                        // La case en écriture : le champ de recherche de la fiche.
                        Loader {
                            id: cellEditor
                            objectName: "denseRegistryEditor"
                            readonly property bool latin: root.editColumn === "latin"
                            active: row.editing
                            visible: active
                            x: table.colNum + (cellEditor.latin ? table.colSpecies : 0)
                            width: cellEditor.latin ? table.colLatin : table.colSpecies
                            height: Math.min(Theme.controlH, rowBody.height)
                            anchors.verticalCenter: parent.verticalCenter
                            sourceComponent: FishWorkflowPanel.TaxonSearch {
                                id: cellSearch
                                // Le focus a-t-il été pris ? Le perdre referme.
                                property bool entered: false
                                fieldText: !row.names.identified ? ""
                                    : (cellEditor.latin ? row.names.latin : row.names.common)
                                options: root.taxonOptions
                                pinnedValue: Data.naLabel
                                pinnedLabel: Theme.unidentifiableLabel
                                onOptionChosen: function(text, rank) { root.commitEdit(text, rank) }
                                // Entrée sans rien changer : la case se referme.
                                onReturnHandled: function(chosen) {
                                    if (!chosen && cellSearch.matchesOption)
                                        root.endEdit(true)
                                }
                                onEditingChanged: {
                                    if (cellSearch.editing)
                                        cellSearch.entered = true
                                    else if (cellSearch.entered && cellEditor.item === cellSearch)
                                        root.endEdit(false)
                                }
                                Keys.onEscapePressed: root.endEdit(true)
                                // Échap pris par le champ (il rend le clavier,
                                // lot Y1) : la case se referme aussi.
                                onReleased: root.endEdit(true)
                                Keys.onTabPressed: root.tabCommit(cellSearch, 1)
                                Keys.onBacktabPressed: root.tabCommit(cellSearch, -1)
                                Component.onCompleted: {
                                    root._leaveTabToCell(cellSearch)
                                    cellSearch.focusInput()
                                }
                            }
                        }
                    }
                }
            }

            // Registre vide, ou recherche sans résultat : le geste suivant.
            Column {
                objectName: "denseRegistryEmpty"
                anchors.centerIn: denseList
                width: Math.min(parent.width - Theme.s6, Theme.buttonMaxWidth + Theme.s6 * 6)
                spacing: Theme.s2
                visible: !Data.draftActive && (Data.registryCount === 0
                    || (root.searchKey.length > 0 && root.matchCount === 0))
                AppLabel {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    text: Data.registryCount === 0 ? qsTr("Aucun poisson enregistré")
                        : qsTr("Aucune espèce ne correspond à « %1 »").arg(root.searchText.trim())
                    font.pixelSize: Theme.fzMd
                    font.weight: Font.DemiBold
                    wrapMode: Text.WordWrap
                }
                AppLabel {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    text: Data.registryCount === 0
                        ? qsTr("Chaque poisson enregistré s'ajoute ici, avec sa longueur, ses événements et son temps dans la vidéo.")
                        : qsTr("Essayez le nom commun ou le nom latin, ou effacez la recherche.")
                    color: Theme.textMuted
                    font.pixelSize: Theme.fzMd
                    font.weight: Font.Normal
                    wrapMode: Text.WordWrap
                }
            }
        }
    }
}
