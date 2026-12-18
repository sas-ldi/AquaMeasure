import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import AquaMeasure

// Bilan d'une session (onglet « Bilan » de la page Sessions, lot I).
//
// Tout vient de `Sessions.report` (une seule source, `annodb.session_summary`,
// calculée hors du fil de l'interface) : tuiles de chiffres clés, tableau des
// espèces, histogramme des longueurs, événements par type, par prise, puis la
// liste des poissons avec recherche et filtres. Chaque tuile, ligne d'espèce,
// type d'événement, prise ou barre d'histogramme filtre la liste des poissons
// et l'amène à l'écran (`reveal`). Un clic sur un poisson l'ouvre dans la
// vidéo (`Sessions.openFish`).
ColumnLayout {
    id: rep
    objectName: "sessionReport"
    spacing: Theme.s5

    property var report: ({})
    property bool loading: false
    // Le parent fait défiler jusqu'à cet élément (la page est un Flickable).
    signal reveal(var item)
    signal openFish(string annId)
    // D18 : bilan de plusieurs sessions, une ligne de « Par session » ouvre
    // sa session.
    signal openSession(string sessionId)
    readonly property bool multi: report && report.scope === "sessions"
    // D20 : ce que la bibliothèque Fishial a appris de la session.
    readonly property var learning: report && report.learning ? report.learning : ({})
    // Ctrl+F (Main.qml, par la page Sessions) : la recherche des poissons.
    function focusSearch() {
        fishSearchField.forceActiveFocus()
        fishSearchField.selectAll()
    }
    readonly property bool learningApi: typeof Sessions !== "undefined" && Sessions !== null
                                        && typeof Sessions.learnFromSession === "function"
    readonly property bool learningBusy: learningApi && Sessions.learningBusy === true

    // ── Filtres de la liste des poissons ─────────────────────────────────
    property string search: ""
    property int takeFilter: -1          // rang de la prise, -1 = toutes
    property string speciesFilter: "*"   // clé du groupe (taxon ou état), "*" = toutes
    property string eventFilter: "*"     // "*", "with", "without" ou une clé de type
    property string measureFilter: "*"   // "*", "measured", "unmeasured", "doubtful"
    property int lengthMin: -1
    property int lengthMax: -1
    // Tri, lignes choisies, copie et largeurs de la liste : le tableau
    // commun, celui du registre de Mesure.
    TableBehavior {
        id: fishGrid
        sizeKey: "report.fishColumn"
    }
    property alias fishSortKey: fishGrid.sortKey
    property alias fishSortDescending: fishGrid.sortDescending
    readonly property var pickedFish: fishGrid.picked
    property int shownCount: 40

    // Longueurs douteuses (règle de la fiche, relue par le bilan) : comptées
    // à part et exclues des statistiques ; « Inclure » les y remet, sans
    // nouveau calcul (`report.with_doubtful`).
    property bool includeDoubtful: false
    readonly property int doubtfulCount: Number(report && report.doubtful_length_count) || 0
    readonly property var withDoubtful: report && report.with_doubtful ? report.with_doubtful : ({})
    readonly property bool doubtIncluded: includeDoubtful && doubtfulCount > 0

    readonly property var fish: report && report.fish ? report.fish : []
    readonly property var species: report && report.species ? report.species : []
    readonly property var eventTypes: report && report.event_types ? report.event_types : []
    readonly property var takes: report && report.takes ? report.takes : []
    readonly property var histogram: {
        const h = rep.doubtIncluded ? rep.withDoubtful.histogram : (report ? report.histogram : null)
        return h ? h : ({ bins: [] })
    }
    readonly property var medianLength: rep.doubtIncluded ? rep.withDoubtful.median_length_mm
                                                         : (report ? report.median_length_mm : null)
    // Moyenne et min - max d'une ligne d'espèce, selon le choix ci-dessus.
    function speciesStats(s) {
        if (rep.doubtIncluded && rep.withDoubtful.species) {
            const alt = rep.withDoubtful.species[rep.groupKey(s)]
            if (alt)
                return alt
        }
        return s
    }
    function doubtText(n) {
        return Theme.plural(n, qsTr("longueur douteuse"), qsTr("longueurs douteuses"))
    }
    readonly property bool wide: width >= 900
    readonly property bool hasData: fish.length > 0 || takes.length > 0

    function fold(text) {
        return String(text || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")
    }
    // Une longueur s'écrit partout à 0,1 mm, à la française (lot R).
    function mm(v) {
        return v === null || v === undefined ? "" : Number(v).toLocaleString(Qt.locale("fr_FR"), "f", 1)
    }
    function duration(seconds) {
        const s = Math.round(Number(seconds) || 0)
        if (s <= 0)
            return ""
        const m = Math.floor(s / 60), r = s % 60
        if (m === 0)
            return qsTr("%1 s").arg(r)
        return r === 0 ? qsTr("%1 min").arg(m) : qsTr("%1 min %2 s").arg(m).arg(r < 10 ? "0" + r : r)
    }
    // Nom et couleur d'un groupe du tableau des espèces : les mêmes mots et
    // la même couleur que le registre de Mesure. L'état vient de la règle
    // des exports (`identification_state`, calculé par le bilan) : un taxon
    // retenu (espèce, genre ou famille) porte son nom ; sinon le poisson est
    // « Non identifié » (à identifier) ou « Non identifiable » (NA choisi).
    // Clé de couleur : le nom latin retenu, genre compris, par
    // Theme.speciesTint, comme la pastille du registre et le cadre dans la
    // vidéo ; une clé vide pour les deux groupes sans identification.
    function stateLabel(row) {
        return row && row.unidentifiable === true ? Theme.unidentifiableLabel : Theme.unidentifiedLabel
    }
    // Ligne retenue : `identified` du bilan (espèce, genre ou famille) ; un
    // bilan sans ce champ (calcul antérieur) ne connaît que `validated`.
    function isIdentified(s) {
        if (!s)
            return false
        return s.identified !== undefined ? s.identified === true : s.validated === true
    }
    // Clé de filtre d'un groupe ou d'un poisson : le taxon retenu ou l'état.
    function groupKey(s) {
        return String(s && (s.key !== undefined ? s.key : s.taxon_id) || "")
    }
    function fishKey(f) {
        return String(f && (f.species_key !== undefined ? f.species_key : f.taxon_id) || "")
    }
    function speciesLabel(s) {
        return rep.isIdentified(s) ? String(s.label || s.scientific_name || "") : rep.stateLabel(s)
    }
    function speciesTint(s) {
        return Theme.speciesTint(rep.isIdentified(s) ? s.scientific_name : "")
    }
    // Ligne sous le nom : le nom latin s'il diffère, puis ce que dit l'export
    // (« au genre seulement », « à identifier »).
    function latinUnder(row, shown) {
        const latin = String(row && row.scientific_name || "")
        return latin.length > 0 && latin !== shown ? latin : ""
    }
    function noteUnder(row) {
        if (!row)
            return ""
        if (String(row.taxon_id || "").length > 0)
            return String(row.rank_note || "")
        return row.unidentifiable ? "" : String(row.identification_state || "")
    }
    function fishLabel(f) {
        return f && String(f.taxon_id || "").length > 0
            ? String(f.species_label || f.scientific_name || "") : rep.stateLabel(f)
    }
    function fishTint(f) {
        return Theme.speciesTint(f && String(f.taxon_id || "").length > 0 ? f.scientific_name : "")
    }
    // Largeur d'une colonne de chiffres : la plus large de ses valeurs (et de
    // son en-tête), jamais un chiffre coupé.
    function widest(metrics, texts) {
        // Lire la police : la mesure se refait quand le texte grandit avec
        // la fenêtre (advanceWidth seul ne crée pas cette dépendance).
        void metrics.font.pixelSize
        let w = 0
        for (let i = 0; i < texts.length; ++i)
            w = Math.max(w, metrics.advanceWidth(String(texts[i])))
        return Math.ceil(w)
    }
    function rangeText(s) {
        const t = rep.speciesStats(s)
        return t.min_length_mm !== null && t.min_length_mm !== undefined
            ? qsTr("%1 - %2").arg(rep.mm(t.min_length_mm)).arg(rep.mm(t.max_length_mm)) : "-"
    }
    function meanText(s) {
        return rep.mm(rep.speciesStats(s).mean_length_mm) || "-"
    }
    // Lot S2 : le doute de longueur se dit une seule fois dans le bilan, sur
    // la carte Longueurs, avec son geste (« Inclure »). Ni les tuiles ni le
    // tableau des espèces ne le répètent ; le poisson garde sa couleur.
    // Liste déroulante : assez large pour son plus long choix (la liste
    // partagée ne coupe pas son texte avec « … »).
    function comboWidth(labels) {
        return rep.widest(comboMetrics, labels) + Theme.spaceMd * 2 + Theme.spaceSm * 2 + 32 + Theme.s1
    }
    function eventDetail(e) {
        return [e.duration_s ? rep.duration(e.duration_s) : "", e.custom ? qsTr("personnalisé") : ""]
            .filter(function(s) { return s.length > 0 }).join("  ·  ")
    }
    readonly property real eventCountWidth: rep.widest(cellMetrics,
        rep.eventTypes.map(function(e) { return String(e.count) }).concat(["00"]))
    readonly property real eventDetailWidth: rep.widest(smallMetrics,
        rep.eventTypes.map(function(e) { return rep.eventDetail(e) })) + Theme.s1
    FontMetrics { id: smallMetrics; font.family: Theme.fontFamily; font.pixelSize: Theme.fzSm }
    FontMetrics { id: cellMetrics; font.family: Theme.fontFamily; font.pixelSize: Theme.fzMd; font.weight: Font.DemiBold }
    FontMetrics { id: headMetrics; font.family: Theme.fontFamily; font.pixelSize: Theme.fzSm; font.weight: Font.DemiBold }
    FontMetrics { id: comboMetrics; font.family: Theme.fontFamily; font.pixelSize: Theme.fontBody }

    function clearFilters() {
        search = ""
        takeFilter = -1
        speciesFilter = "*"
        eventFilter = "*"
        measureFilter = "*"
        lengthMin = -1
        lengthMax = -1
        fishGrid.clearSort()
        fishGrid.clearPicked()
        shownCount = 40
    }
    readonly property bool filtered: search.length > 0 || takeFilter >= 0 || speciesFilter !== "*"
        || eventFilter !== "*" || measureFilter !== "*" || lengthMin >= 0

    readonly property var filteredFish: {
        const needle = rep.fold(rep.search).trim()
        const out = []
        for (let i = 0; i < rep.fish.length; ++i) {
            const f = rep.fish[i]
            if (rep.takeFilter >= 0 && f.take_index !== rep.takeFilter)
                continue
            if (rep.speciesFilter !== "*" && rep.fishKey(f) !== rep.speciesFilter)
                continue
            if (rep.eventFilter === "with" && !f.has_events)
                continue
            if (rep.eventFilter === "without" && f.has_events)
                continue
            if (rep.eventFilter !== "*" && rep.eventFilter !== "with" && rep.eventFilter !== "without"
                    && (f.event_keys || []).indexOf(rep.eventFilter) < 0)
                continue
            if (rep.measureFilter === "measured" && !f.measured)
                continue
            if (rep.measureFilter === "unmeasured" && f.measured)
                continue
            if (rep.measureFilter === "doubtful" && !f.length_doubtful)
                continue
            // Sans « Inclure », une classe de l'histogramme ne compte pas
            // les longueurs douteuses : sa liste non plus.
            if (rep.lengthMin >= 0 && f.length_doubtful && !rep.doubtIncluded)
                continue
            if (rep.lengthMin >= 0 && !(f.measured && f.length_mm >= rep.lengthMin && f.length_mm < rep.lengthMax))
                continue
            if (needle.length > 0) {
                const hay = rep.fold([rep.fishLabel(f), f.scientific_name, f.take_label, f.time_text,
                                      f.rank_note, f.identification_state, f.events_text,
                                      rep.mm(f.length_mm)].join(" "))
                if (hay.indexOf(needle) < 0)
                    continue
            }
            out.push(f)
        }
        const rows = []
        const keys = []
        for (let i = 0; i < out.length; ++i) {
            rows.push(i)
            keys.push(fishGrid.sortKey.length > 0 ? rep.fishSortValue(out[i], fishGrid.sortKey) : null)
        }
        return fishGrid.sortRows(rows, keys).map(function(i) { return out[i] })
    }
    // Valeur triée d'un poisson : ce que sa colonne écrit (null : rien).
    function fishSortValue(f, key) {
        if (key === "num")
            return Number(f.number) > 0 ? Number(f.number) : null
        if (key === "length")
            return f.measured ? Number(f.length_mm) : null
        if (key === "take")
            return [rep.multi ? rep.fold(f.session_name) : "", 100000 + Number(f.take_index),
                    100000000 + (Number(f.frame_abs) || 0)].join(" ")
        if (key === "events")
            return Number(f.event_count) > 0 ? Number(f.event_count) : null
        return String(f.taxon_id || "").length > 0 ? rep.fold(rep.fishLabel(f)) : null
    }
    readonly property var shownFish: rep.filteredFish.slice(0, rep.shownCount)
    function takeText(f) {
        return [rep.multi ? f.pair_label : f.take_label, f.time_text]
            .filter(function(s) { return String(s || "").length > 0 }).join("  ·  ")
    }
    function shownFishIds() {
        return rep.shownFish.map(function(f) { return String(f.ann_id) })
    }
    readonly property string headNum: qsTr("N°")
    readonly property string headSpecies: qsTr("Espèce")
    readonly property string headLatin: qsTr("Nom latin")
    readonly property string headLength: qsTr("Longueur")
    readonly property string headLengthMm: qsTr("Longueur (mm)")
    readonly property string headSession: qsTr("Session")
    readonly property string headTake: qsTr("Prise")
    readonly property string headTime: qsTr("Temps")
    readonly property string headEvents: qsTr("Événements")
    // Copier : les lignes choisies, sinon toutes celles affichées.
    function copyFish() {
        const ids = fishGrid.chosen(rep.shownFishIds(), "")
        const lines = []
        for (let i = 0; i < rep.shownFish.length; ++i) {
            const f = rep.shownFish[i]
            if (ids.indexOf(String(f.ann_id)) < 0)
                continue
            const line = [Number(f.number) > 0 ? Number(f.number) : "", rep.fishLabel(f),
                          String(f.taxon_id || "").length > 0 ? String(f.scientific_name || "") : "",
                          f.measured ? fishGrid.decimal(f.length_mm, 1) : ""]
            if (rep.multi)
                line.push(String(f.session_name || ""))
            lines.push(line.concat([String((rep.multi ? f.pair_label : f.take_label) || ""),
                                    String(f.time_text || ""), String(f.events_text || "")]))
        }
        const heads = [rep.headNum, rep.headSpecies, rep.headLatin, rep.headLengthMm]
        fishGrid.copy(heads.concat(rep.multi ? [rep.headSession] : [],
                                   [rep.headTake, rep.headTime, rep.headEvents]), lines)
    }

    function showFish(apply) {
        rep.clearFilters()
        apply()
        rep.reveal(fishBlock)
    }

    // ── Briques ──────────────────────────────────────────────────────────

    component Panel: Rectangle {
        id: panel
        default property alias content: panelCol.data
        property string title: ""
        // Ce qui suit le titre, sur sa ligne (compteur, lien).
        property alias header: headExtra.data
        radius: Theme.radiusLg
        color: Theme.panel
        border.color: Theme.border2
        implicitHeight: panelCol.implicitHeight + Theme.s5 * 2
        ColumnLayout {
            id: panelCol
            x: Theme.s5
            y: Theme.s5
            width: parent.width - Theme.s5 * 2
            spacing: Theme.s3
            RowLayout {
                id: headRow
                Layout.fillWidth: true
                spacing: Theme.s3
                Text {
                    text: panel.title
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.sz(19)
                    font.weight: Font.DemiBold
                    color: Theme.text
                }
                RowLayout {
                    id: headExtra
                    Layout.fillWidth: true
                    spacing: Theme.s3
                }
            }
        }
    }

    component Tile: Rectangle {
        id: tile
        property string value: ""
        property string label: ""
        property string tip: ""
        signal activated()
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        // Toutes les tuiles d'une rangée à la hauteur de la plus haute.
        Layout.fillHeight: true
        implicitHeight: Math.max(Theme.sz(76), tileCol.implicitHeight + Theme.s3 * 2)
        radius: Theme.radius
        color: tileMa.containsMouse ? Theme.surfaceHover : Theme.panel
        border.color: tileMa.containsMouse ? Theme.accent : Theme.border2
        scale: tileMa.pressed ? 0.98 : 1
        Behavior on color { ColorAnimation { duration: 120; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 100; easing.type: Easing.OutCubic } }
        Accessible.role: Accessible.Button
        Accessible.name: tile.value + " " + tile.label
        ColumnLayout {
            id: tileCol
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: Theme.s4
            anchors.rightMargin: Theme.s3
            spacing: 0
            // Un chiffre ne se coupe jamais : trop long pour la tuile
            // (« 12873 mm » à 1366 px), il rapetisse au lieu de « 1287… ».
            Text {
                objectName: "tileValue"
                Layout.fillWidth: true
                Layout.rightMargin: 20
                text: tile.value
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Theme.fzMd
                font.family: Theme.fontFamily
                font.pixelSize: Theme.sz(26)
                font.weight: Font.DemiBold
                font.features: { "tnum": 1 }
                color: Theme.text
            }
            Text {
                Layout.fillWidth: true
                text: tile.label
                elide: Text.ElideRight
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzSm
                color: Theme.textMuted
            }
        }
        SessionBar.Glyph {
            id: chevron
            anchors.right: parent.right
            anchors.rightMargin: Theme.s3
            anchors.top: parent.top
            anchors.topMargin: Theme.s4
            width: 16
            height: 16
            name: "chevronRight"
            tint: tileMa.containsMouse ? Theme.accentText : Theme.textDim
        }
        MouseArea {
            id: tileMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: tile.activated()
        }
        AppToolTip {
            delay: 500
            visible: tileMa.containsMouse && tile.tip.length > 0
            text: tile.tip
        }
    }

    component Dot: Rectangle {
        property color tint: Theme.accent
        implicitWidth: 10
        implicitHeight: 10
        radius: 5
        color: tint
    }

    component Cell: Text {
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fzMd
        font.features: { "tnum": 1 }
        color: Theme.text
        elide: Text.ElideRight
    }

    // ── État vide et attente ─────────────────────────────────────────────

    ProgressLine {
        objectName: "reportLoading"
        visible: rep.loading && !rep.hasData
        Layout.fillWidth: true
        Layout.topMargin: Theme.s6
        text: qsTr("Calcul du bilan…")
    }

    ColumnLayout {
        objectName: "reportEmpty"
        visible: !rep.loading && rep.fish.length === 0
        Layout.fillWidth: true
        Layout.topMargin: Theme.s6
        spacing: Theme.s2
        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            text: rep.multi ? qsTr("Aucun poisson enregistré dans ces sessions")
                            : qsTr("Aucun poisson enregistré dans cette session")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.sz(20)
            font.weight: Font.DemiBold
            color: Theme.text
        }
        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: qsTr("Le bilan se remplit dès le premier poisson mesuré dans une prise.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzLg
            color: Theme.textMuted
        }
    }

    // ── Chiffres clés ────────────────────────────────────────────────────

    GridLayout {
        objectName: "reportTiles"
        visible: rep.fish.length > 0
        Layout.fillWidth: true
        columns: rep.width >= 760 ? 4 : 2
        columnSpacing: Theme.s2
        rowSpacing: Theme.s3

        Tile {
            objectName: "tileFish"
            value: String(rep.report.fish_count || 0)
            label: Theme.pluralWord(rep.report.fish_count, qsTr("poisson"), qsTr("poissons"))
            tip: rep.multi ? qsTr("Tous les poissons de ces sessions") : qsTr("Tous les poissons de la session")
            onActivated: rep.showFish(function() {})
        }
        Tile {
            objectName: "tileSpecies"
            value: String(rep.report.species_count || 0)
            label: Theme.pluralWord(rep.report.species_count, qsTr("espèce"), qsTr("espèces"))
            tip: qsTr("Espèces validées : le tableau des espèces")
            onActivated: rep.reveal(speciesPanel)
        }
        Tile {
            objectName: "tileMedian"
            value: rep.medianLength !== null && rep.medianLength !== undefined
                ? qsTr("%1 mm").arg(rep.mm(rep.medianLength)) : "-"
            label: qsTr("longueur médiane")
            tip: qsTr("Poissons mesurés, du plus grand au plus petit")
            onActivated: rep.showFish(function() {
                rep.measureFilter = "measured"
                fishGrid.sortKey = "length"
                fishGrid.sortDescending = true
            })
        }
        Tile {
            objectName: "tileEvents"
            value: String(rep.report.event_count || 0)
            label: Theme.pluralWord(rep.report.event_count, qsTr("événement"), qsTr("événements"))
            tip: qsTr("Poissons qui portent au moins un événement")
            onActivated: rep.showFish(function() { rep.eventFilter = "with" })
        }
    }

    // ── Apprendre d'une session ancienne (D20) ───────────────────────────
    // « Apprendre de cette session », en tâche de fond, la progression dite
    // ici. « Annuler » reste ici : le rail de Mesure n'existe pas quand les
    // vidéos de la session ne s'ouvrent pas.
    RowLayout {
        id: learnRow
        objectName: "reportLearningRow"
        readonly property int images: Number(rep.learning.images) || 0
        readonly property int learnable: Number(rep.learning.learnable) || 0
        visible: !rep.multi && rep.learningApi && !(rep.loading && !rep.hasData)
                 && (images > 0 || learnable > 0 || rep.learningBusy)
        Layout.fillWidth: true
        spacing: Theme.s3
        Text {
            Layout.alignment: Qt.AlignVCenter
            text: qsTr("Fishial")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzSm
            font.weight: Font.DemiBold
            color: Theme.textMuted
        }
        Text {
            objectName: "reportLearningText"
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            wrapMode: Text.WordWrap
            // Hors apprentissage : la phrase de Mesure (« Appris dans cette
            // session : 4 images pour 4 espèces »), que « Annuler » défait.
            text: rep.learningBusy
                ? qsTr("Apprentissage : %1 sur %2 poissons").arg(Sessions.learningDone).arg(Sessions.learningTotal)
                : String(rep.learning.text || "")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzMd
            color: Theme.text
        }
        // Progression de l'apprentissage en tâche de fond.
        Rectangle {
            objectName: "reportLearningProgress"
            visible: rep.learningBusy
            Layout.preferredWidth: Theme.sz(160)
            Layout.preferredHeight: 6
            Layout.alignment: Qt.AlignVCenter
            radius: 3
            color: Theme.border2
            Rectangle {
                width: parent.width * (Sessions.learningTotal > 0 ? Sessions.learningDone / Sessions.learningTotal : 0)
                height: parent.height
                radius: 3
                color: Theme.accent
                Behavior on width { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
            }
        }
        SessionBar.LinkButton {
            objectName: "reportLearnButton"
            visible: !rep.learningBusy && learnRow.learnable > 0
            Layout.alignment: Qt.AlignVCenter
            icon: "plus"
            text: qsTr("Apprendre de cette session (%1)")
                .arg(Theme.plural(learnRow.learnable, qsTr("poisson"), qsTr("poissons")))
            onClicked: Sessions.learnFromSession()
        }
        // N'existe que si la session a appris des images.
        Loader {
            active: !rep.learningBusy && learnRow.images > 0
            visible: active
            Layout.alignment: Qt.AlignVCenter
            sourceComponent: SessionBar.LinkButton {
                objectName: "reportLearningUndo"
                text: qsTr("Annuler")
                onClicked: Sessions.undoSessionLearning()
            }
        }
    }

    // ── Espèces | Longueurs, événements, prises ──────────────────────────

    GridLayout {
        visible: rep.fish.length > 0
        Layout.fillWidth: true
        columns: rep.wide ? 2 : 1
        columnSpacing: Theme.s4
        rowSpacing: Theme.s4

        Panel {
            id: speciesPanel
            objectName: "speciesPanel"
            title: qsTr("Espèces")
            Layout.fillWidth: true
            Layout.preferredWidth: rep.wide ? (rep.width - Theme.s4) * 0.58 : rep.width
            Layout.alignment: Qt.AlignTop
            Layout.fillHeight: rep.wide

            readonly property real tw: width - Theme.s5 * 2
            // Colonnes de chiffres posées depuis la droite, chacune à la
            // largeur de sa plus longue valeur : « 166 - 12873 » ne se coupe
            // plus. L'effectif garde sa part ; le nom prend le reste.
            readonly property var heads: [qsTr("Espèce"), qsTr("Effectif"), qsTr("Moy. mm"), qsTr("min - max"), qsTr("Év.")]
            function colWidth(head, values) {
                return Math.max(rep.widest(headMetrics, [head]), rep.widest(cellMetrics, values)) + Theme.s3
            }
            readonly property real wEv: colWidth(heads[4], rep.species.map(function(s) { return String(s.event_count || 0) }))
            readonly property real wRange: colWidth(heads[3], rep.species.map(function(s) { return rep.rangeText(s) }))
            readonly property real wMean: colWidth(heads[2], rep.species.map(function(s) { return rep.meanText(s) }))
            readonly property real wCount: rep.widest(cellMetrics, rep.species.map(function(s) { return String(s.count) }).concat(["00"]))
            readonly property real wEff: Math.max(rep.widest(headMetrics, [heads[1]]) + Theme.s3,
                                                  Math.min(tw * 0.21, wCount + Theme.s2 + Theme.sz(80)))
            readonly property var edges: {
                const x4 = tw - wEv, x3 = x4 - wRange, x2 = x3 - wMean, x1 = x2 - wEff
                return [0, x1, x2, x3, x4, tw]
            }
            function cx(i) { return Math.round(edges[i]) }
            function cw(i) { return cx(i + 1) - cx(i) - Theme.s2 }

            // Les poissons par état, avec les mots de l'export
            // (`identification_state`) : « 2 identifiés, dont 1 au genre
            // seulement · 1 à identifier · 1 non identifiable ».
            Text {
                objectName: "speciesIdentification"
                Layout.fillWidth: true
                visible: text.length > 0
                text: String(rep.report.identification_text || "")
                wrapMode: Text.WordWrap
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
            }

            Item {
                Layout.fillWidth: true
                implicitHeight: 34
                Repeater {
                    model: speciesPanel.heads
                    delegate: Text {
                        required property var modelData
                        required property int index
                        x: speciesPanel.cx(index)
                        width: speciesPanel.cw(index)
                        anchors.verticalCenter: parent.verticalCenter
                        horizontalAlignment: index >= 2 ? Text.AlignRight : Text.AlignLeft
                        text: modelData
                        elide: Text.ElideRight
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzSm
                        font.weight: Font.DemiBold
                        color: Theme.textMuted
                    }
                }
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border2 }
            }

            Repeater {
                model: rep.species
                delegate: Rectangle {
                    id: spRow
                    objectName: "speciesRow"
                    required property var modelData
                    Layout.fillWidth: true
                    // Un nom long passe sur deux lignes : la ligne grandit.
                    implicitHeight: Math.max(Theme.sz(46), spName.implicitHeight + Theme.s3)
                    radius: Theme.radiusSm
                    color: spMa.containsMouse ? Theme.surfaceHover : "transparent"
                    RowLayout {
                        id: spName
                        x: speciesPanel.cx(0)
                        width: speciesPanel.cw(0)
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.s2
                        Dot {
                            objectName: "speciesDot"
                            tint: rep.speciesTint(spRow.modelData)
                            Layout.alignment: Qt.AlignVCenter
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Cell {
                                objectName: "speciesName"
                                Layout.fillWidth: true
                                text: rep.speciesLabel(spRow.modelData)
                                // Nom latin en italique, comme au registre.
                                font.italic: rep.isIdentified(spRow.modelData)
                                    && text === String(spRow.modelData.scientific_name || "")
                                font.weight: Font.Medium
                                wrapMode: Text.WordWrap
                                maximumLineCount: 2
                            }
                            // Nom latin (italique) s'il diffère, puis le
                            // rang retenu ou l'état écrit dans l'export.
                            Flow {
                                Layout.fillWidth: true
                                spacing: Theme.s2
                                visible: spLatin.text.length > 0 || spNote.text.length > 0
                                Cell {
                                    id: spLatin
                                    visible: text.length > 0
                                    width: Math.min(implicitWidth, parent.width)
                                    text: rep.latinUnder(spRow.modelData, rep.speciesLabel(spRow.modelData))
                                    font.italic: true
                                    font.pixelSize: Theme.fzSm
                                    color: Theme.textMuted
                                }
                                Cell {
                                    id: spNote
                                    objectName: "speciesNote"
                                    visible: text.length > 0
                                    width: Math.min(implicitWidth, parent.width)
                                    text: rep.noteUnder(spRow.modelData)
                                    font.pixelSize: Theme.fzSm
                                    color: Theme.textMuted
                                }
                            }
                        }
                    }
                    Cell {
                        x: speciesPanel.cx(1)
                        width: speciesPanel.wCount
                        anchors.verticalCenter: parent.verticalCenter
                        text: String(spRow.modelData.count)
                        font.weight: Font.DemiBold
                        horizontalAlignment: Text.AlignRight
                        elide: Text.ElideNone
                    }
                    Rectangle {
                        x: speciesPanel.cx(1) + speciesPanel.wCount + Theme.s2
                        width: Math.max(0, speciesPanel.cw(1) - speciesPanel.wCount - Theme.s2)
                        height: 6
                        radius: 3
                        anchors.verticalCenter: parent.verticalCenter
                        color: Theme.border2
                        Rectangle {
                            width: parent.width * (Number(spRow.modelData.share) || 0)
                            height: parent.height
                            radius: 3
                            color: rep.isIdentified(spRow.modelData) ? Theme.accent : Theme.textDim
                        }
                    }
                    Cell {
                        x: speciesPanel.cx(2)
                        width: speciesPanel.cw(2)
                        anchors.verticalCenter: parent.verticalCenter
                        horizontalAlignment: Text.AlignRight
                        objectName: "speciesMean"
                        text: rep.meanText(spRow.modelData)
                    }
                    Cell {
                        x: speciesPanel.cx(3)
                        width: speciesPanel.cw(3)
                        anchors.verticalCenter: parent.verticalCenter
                        horizontalAlignment: Text.AlignRight
                        objectName: "speciesRange"
                        text: rep.rangeText(spRow.modelData)
                        color: Theme.textMuted
                    }
                    Cell {
                        x: speciesPanel.cx(4)
                        width: speciesPanel.cw(4)
                        anchors.verticalCenter: parent.verticalCenter
                        horizontalAlignment: Text.AlignRight
                        text: String(spRow.modelData.event_count || 0)
                    }
                    MouseArea {
                        id: spMa
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: rep.showFish(function() { rep.speciesFilter = rep.groupKey(spRow.modelData) })
                    }
                    AppToolTip {
                        delay: 500
                        visible: spMa.containsMouse
                        text: Number(spRow.modelData.count) === 1 ? qsTr("Voir ce poisson")
                            : qsTr("Voir les %1 poissons").arg(spRow.modelData.count)
                    }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: rep.wide ? (rep.width - Theme.s4) * 0.42 : rep.width
            Layout.alignment: Qt.AlignTop
            spacing: Theme.s4

            Panel {
                objectName: "lengthPanel"
                title: qsTr("Longueurs")
                Layout.fillWidth: true
                header: Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    text: rep.histogram.bins && rep.histogram.bins.length > 0
                        ? qsTr("classes de %1 mm").arg(rep.histogram.bin_mm) : ""
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzSm
                    color: Theme.textMuted
                }
                // Longueurs douteuses : dites à part, hors des statistiques
                // tant qu'on ne les inclut pas (geste réversible).
                RowLayout {
                    objectName: "lengthDoubtRow"
                    visible: rep.doubtfulCount > 0
                    Layout.fillWidth: true
                    spacing: Theme.s2
                    SessionBar.Glyph {
                        Layout.alignment: Qt.AlignVCenter
                        width: 16
                        height: 16
                        name: "warning"
                        tint: Theme.warn
                    }
                    Text {
                        objectName: "lengthDoubtText"
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: rep.doubtIncluded
                            ? (rep.doubtfulCount === 1
                               ? qsTr("%1 comprise dans la médiane, les moyennes et l'histogramme")
                               : qsTr("%1 comprises dans la médiane, les moyennes et l'histogramme"))
                                .arg(rep.doubtText(rep.doubtfulCount))
                            : qsTr("%1 hors de la médiane, des moyennes et de l'histogramme")
                                .arg(rep.doubtText(rep.doubtfulCount))
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzMd
                        color: Theme.warn
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: rep.showFish(function() { rep.measureFilter = "doubtful" })
                        }
                    }
                    SessionBar.LinkButton {
                        objectName: "lengthDoubtToggle"
                        Layout.alignment: Qt.AlignVCenter
                        text: rep.doubtIncluded ? qsTr("Exclure") : qsTr("Inclure")
                        onClicked: {
                            rep.includeDoubtful = !rep.includeDoubtful
                            // Une classe choisie ne vaut que pour l'histogramme
                            // qui l'a montrée.
                            rep.lengthMin = -1
                            rep.lengthMax = -1
                        }
                    }
                }
                LengthHistogram {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.sz(190)
                    visible: bins.length > 0
                    bins: rep.histogram.bins || []
                    selectedStart: rep.lengthMin
                    onBinClicked: function(start, end) {
                        rep.showFish(function() { rep.lengthMin = start; rep.lengthMax = end })
                    }
                }
                Text {
                    objectName: "lengthEmpty"
                    visible: !(rep.histogram.bins && rep.histogram.bins.length > 0)
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: rep.doubtfulCount > 0
                        ? qsTr("Toutes les longueurs mesurées sont douteuses : « Inclure » les montre ici.")
                        : qsTr("Aucune longueur mesurée")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    color: Theme.textMuted
                }
            }

            Panel {
                objectName: "eventsPanel"
                title: qsTr("Événements")
                Layout.fillWidth: true
                Text {
                    visible: rep.eventTypes.length === 0
                    text: qsTr("Aucun événement posé")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    color: Theme.textMuted
                }
                Repeater {
                    model: rep.eventTypes
                    delegate: Rectangle {
                        id: evRow
                        objectName: "eventTypeRow"
                        required property var modelData
                        Layout.fillWidth: true
                        // Un nom d'événement long passe sur deux lignes.
                        implicitHeight: Math.max(Theme.sz(32), evName.implicitHeight + Theme.s2)
                        radius: Theme.radiusSm
                        color: evMa.containsMouse ? Theme.surfaceHover : "transparent"
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: Theme.s1
                            anchors.rightMargin: Theme.s1
                            spacing: Theme.s2
                            EventSymbol {
                                objectName: "eventTypeSymbol"
                                Layout.preferredWidth: Theme.s4
                                Layout.preferredHeight: Theme.s4
                                icon: evRow.modelData.icon || ""
                                symbol: evRow.modelData.symbol || ""
                                tint: evRow.modelData.color
                            }
                            Cell {
                                id: evName
                                objectName: "eventTypeName"
                                Layout.fillWidth: true
                                text: evRow.modelData.label
                                font.weight: Font.Medium
                                wrapMode: Text.WordWrap
                                maximumLineCount: 2
                            }
                            Cell {
                                Layout.preferredWidth: rep.eventCountWidth
                                horizontalAlignment: Text.AlignRight
                                text: String(evRow.modelData.count)
                                font.weight: Font.DemiBold
                                elide: Text.ElideNone
                            }
                            Cell {
                                Layout.preferredWidth: rep.eventDetailWidth
                                text: rep.eventDetail(evRow.modelData)
                                color: Theme.textMuted
                                font.pixelSize: Theme.fzSm
                                elide: Text.ElideNone
                            }
                        }
                        MouseArea {
                            id: evMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: rep.showFish(function() { rep.eventFilter = String(evRow.modelData.key) })
                        }
                        // Nom coupé après deux lignes : en entier au survol.
                        readonly property string tipText: evName.truncated ? String(evRow.modelData.label) : ""
                        AppToolTip {
                            delay: 500
                            visible: evMa.containsMouse && evRow.tipText.length > 0
                            text: evRow.tipText
                        }
                    }
                }
            }

            Panel {
                id: takesPanel
                objectName: "takesPanel"
                // D18 : bilan de plusieurs sessions, une ligne par session.
                title: rep.multi ? qsTr("Par session") : qsTr("Par prise")
                Layout.fillWidth: true
                Repeater {
                    model: rep.takes
                    delegate: Rectangle {
                        id: tkRow
                        objectName: "reportTakeRow"
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        implicitHeight: rep.multi
                            ? sessionCol.implicitHeight + Theme.s2 * 2
                            : Math.max(Theme.sz(32), tkCount.implicitHeight + Theme.s2,
                                       tkName.implicitHeight + Theme.s2)
                        radius: Theme.radiusSm
                        color: tkMa.containsMouse ? Theme.surfaceHover : "transparent"
                        // Sous les liens : un clic sur la ligne filtre les poissons.
                        MouseArea {
                            id: tkMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: rep.showFish(function() { rep.takeFilter = tkRow.index })
                        }
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: Theme.s1
                            anchors.rightMargin: Theme.s1
                            spacing: Theme.s3
                            Cell {
                                id: tkName
                                objectName: rep.multi ? "" : "reportTakeName"
                                visible: !rep.multi
                                // D17 : la calibration de chaque prise quand la
                                // session en a plusieurs.
                                text: String(tkRow.modelData.calibration_label || "").length > 0
                                    ? qsTr("%1 · %2").arg(tkRow.modelData.label).arg(tkRow.modelData.calibration_label)
                                    : tkRow.modelData.label
                                font.weight: Font.DemiBold
                                elide: Text.ElideNone
                            }
                            Cell {
                                id: tkCount
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                visible: !rep.multi && tkRow.modelData.measured
                                text: qsTr("%1  ·  %2")
                                    .arg(Theme.plural(tkRow.modelData.fish_count, qsTr("poisson"), qsTr("poissons")))
                                    .arg(Theme.plural(tkRow.modelData.event_count, qsTr("événement"), qsTr("événements")))
                                color: Theme.textMuted
                            }
                            Cell {
                                Layout.fillWidth: true
                                visible: !rep.multi && !tkRow.modelData.measured
                                text: qsTr("à mesurer")
                                color: Theme.warn
                            }
                            // D18 : la session (son nom) et ses chiffres dessous.
                            ColumnLayout {
                                id: sessionCol
                                visible: rep.multi
                                Layout.fillWidth: true
                                spacing: 2
                                Cell {
                                    objectName: rep.multi ? "reportTakeName" : ""
                                    Layout.fillWidth: true
                                    text: tkRow.modelData.label
                                    font.weight: Font.DemiBold
                                    wrapMode: Text.WordWrap
                                    maximumLineCount: 2
                                }
                                Cell {
                                    objectName: "reportTakeCounts"
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                    text: tkRow.modelData.measured
                                        ? qsTr("%1  ·  %2  ·  %3")
                                            .arg(Theme.plural(tkRow.modelData.fish_count, qsTr("poisson"), qsTr("poissons")))
                                            .arg(Theme.plural(tkRow.modelData.species_count, qsTr("espèce"), qsTr("espèces")))
                                            .arg(Theme.plural(tkRow.modelData.event_count, qsTr("événement"), qsTr("événements")))
                                        : qsTr("aucun poisson")
                                    font.pixelSize: Theme.fzSm
                                    color: tkRow.modelData.measured ? Theme.textMuted : Theme.warn
                                }
                            }
                            SessionBar.LinkButton {
                                objectName: "reportOpenSession"
                                visible: rep.multi && String(tkRow.modelData.session_id || "").length > 0
                                implicitHeight: Theme.sz(32)
                                text: qsTr("Ouvrir")
                                icon: "chevronRight"
                                onClicked: rep.openSession(String(tkRow.modelData.session_id))
                            }
                        }
                    }
                }
            }
        }
    }

    // ── Poissons ─────────────────────────────────────────────────────────

    Panel {
        id: fishBlock
        objectName: "fishPanel"
        visible: rep.fish.length > 0
        title: qsTr("Poissons")
        Layout.fillWidth: true
        // Colonnes : N° et vignette fixes ; Espèce, Longueur et Prise à la
        // largeur tirée à leur titre ; les événements prennent le reste.
        readonly property real rw: width - Theme.s5 * 2
        readonly property real gap: rw * 0.01
        readonly property real numEnd: Theme.s1 + Theme.sz(28) + Theme.s2
        readonly property real thumbW: Theme.sz(80)
        readonly property real nameLeast: thumbW + Theme.s3 + Theme.sz(120)
        function colWidth(column, own, least, most) {
            const wanted = fishGrid.wantedWidth(column)
            return wanted > 0 ? Math.max(least, Math.min(wanted, Math.max(least, most))) : own
        }
        readonly property real nameMost: rw * 0.45 - numEnd
        readonly property real lengthMost: rw * 0.15
        readonly property real takeMost: rw * 0.22
        readonly property real colLeast: Theme.sz(90)
        readonly property real wName: colWidth("species", rw * 0.36 - numEnd, nameLeast, nameMost)
        readonly property real wLength: colWidth("length", rw * 0.11, colLeast, lengthMost)
        // Prise et instant : jamais coupés tant que la place existe.
        readonly property real takeOwn: Math.max(rw * 0.16, Math.min(takeMost,
            rep.widest(cellMetrics, rep.shownFish.map(function(f) { return rep.takeText(f) })) + gap + Theme.s2))
        readonly property real wTake: colWidth("take", takeOwn, colLeast, takeMost)
        readonly property real xLength: numEnd + wName
        readonly property real xTake: xLength + wLength
        readonly property real xEvents: xTake + wTake
        // Clavier du tableau, une fois une ligne choisie.
        Keys.onPressed: function(event) {
            const ctrl = (event.modifiers & Qt.ControlModifier) !== 0
            if (event.key === Qt.Key_C && ctrl) {
                rep.copyFish()
                event.accepted = true
            } else if (event.key === Qt.Key_A && ctrl) {
                fishGrid.pickAll(rep.shownFishIds())
                event.accepted = true
            } else if (event.key === Qt.Key_Escape && fishGrid.picked.length > 0) {
                fishGrid.clearPicked()
                event.accepted = true
            }
        }
        Menu {
            id: fishMenu
            objectName: "fishRowMenu"
            property string annId: ""
            padding: Theme.s1
            implicitWidth: Theme.s6 * 6
            background: Rectangle { color: Theme.surface; radius: Theme.radiusSm; border.color: Theme.border2; border.width: 1 }
            AMMenuItem {
                objectName: "fishMenuCopy"
                text: qsTr("Copier")
                onTriggered: rep.copyFish()
            }
            AMMenuItem {
                objectName: "fishMenuGoto"
                text: qsTr("Aller à l'image")
                onTriggered: rep.openFish(fishMenu.annId)
            }
        }
        header: [
            Item { Layout.fillWidth: true },
            Text {
                objectName: "fishCounter"
                text: rep.filtered
                    ? qsTr("%1 sur %2").arg(rep.filteredFish.length).arg(rep.fish.length)
                    : Theme.plural(rep.fish.length, qsTr("poisson"), qsTr("poissons"))
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
            },
            SessionBar.LinkButton {
                objectName: "fishClearFilters"
                visible: rep.filtered
                text: qsTr("Tout effacer")
                onClicked: rep.clearFilters()
            }
        ]

        // Recherche et filtres : chaque liste à la largeur de son plus long
        // choix ; ce qui ne tient pas passe à la ligne au lieu de rogner
        // « Toutes les prises » en « Toutes les pris ».
        Flow {
            id: fishFilters
            objectName: "fishFilters"
            Layout.fillWidth: true
            spacing: Theme.s2
            AppTextField {
                id: fishSearchField
                objectName: "fishSearchField"
                width: Math.min(fishFilters.width, Theme.sz(280))
                implicitHeight: 40
                placeholderText: qsTr("Rechercher un poisson")
                text: rep.search
                onTextEdited: rep.search = text
                Accessible.name: qsTr("Rechercher un poisson")
            }
            AppComboBox {
                objectName: "fishTakeFilter"
                width: Math.min(fishFilters.width, rep.comboWidth(model.map(function(m) { return m.label })))
                textRole: "label"
                model: [{ label: rep.multi ? qsTr("Toutes les sessions") : qsTr("Toutes les prises"), value: -1 }].concat(
                    rep.takes.map(function(t, i) { return { label: t.label, value: i } }))
                currentIndex: rep.takeFilter + 1
                onActivated: function(i) { rep.takeFilter = i - 1 }
            }
            AppComboBox {
                objectName: "fishSpeciesFilter"
                width: Math.min(fishFilters.width, rep.comboWidth(model.map(function(m) { return m.label })))
                textRole: "label"
                model: [{ label: qsTr("Toutes les espèces"), value: "*" }].concat(
                    rep.species.map(function(s) { return { label: rep.speciesLabel(s), value: rep.groupKey(s) } }))
                currentIndex: {
                    const m = model
                    for (let i = 0; i < m.length; ++i)
                        if (m[i].value === rep.speciesFilter)
                            return i
                    return 0
                }
                onActivated: function(i) { rep.speciesFilter = model[i].value }
            }
            AppComboBox {
                objectName: "fishEventFilter"
                width: Math.min(fishFilters.width, rep.comboWidth(model.map(function(m) { return m.label })))
                textRole: "label"
                model: [{ label: qsTr("Tous les événements"), value: "*" },
                        { label: qsTr("Avec événements"), value: "with" },
                        { label: qsTr("Sans événement"), value: "without" }].concat(
                    rep.eventTypes.map(function(e) { return { label: e.label, value: String(e.key) } }))
                currentIndex: {
                    const m = model
                    for (let i = 0; i < m.length; ++i)
                        if (m[i].value === rep.eventFilter)
                            return i
                    return 0
                }
                onActivated: function(i) { rep.eventFilter = model[i].value }
            }
            AppComboBox {
                objectName: "fishMeasureFilter"
                width: Math.min(fishFilters.width, rep.comboWidth(model.map(function(m) { return m.label })))
                textRole: "label"
                model: [{ label: qsTr("Toutes les mesures"), value: "*" },
                        { label: qsTr("Mesurés"), value: "measured" },
                        { label: qsTr("Sans mesure"), value: "unmeasured" }].concat(
                    rep.doubtfulCount > 0 ? [{ label: qsTr("Longueurs douteuses"), value: "doubtful" }] : [])
                currentIndex: {
                    const m = model
                    for (let i = 0; i < m.length; ++i)
                        if (m[i].value === rep.measureFilter)
                            return i
                    return 0
                }
                onActivated: function(i) { rep.measureFilter = model[i].value }
            }
        }

        // Filtres posés hors des listes : longueur choisie dans l'histogramme.
        RowLayout {
            visible: rep.lengthMin >= 0
            spacing: Theme.s2
            Rectangle {
                objectName: "lengthFilterChip"
                implicitHeight: 30
                implicitWidth: chipText.implicitWidth + 30 + Theme.s3 * 2
                radius: 15
                color: Theme.accentSoft
                border.color: Theme.accent
                Text {
                    id: chipText
                    x: Theme.s3
                    anchors.verticalCenter: parent.verticalCenter
                    text: qsTr("%1 à %2 mm").arg(rep.lengthMin).arg(rep.lengthMax)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzMd
                    color: Theme.accentText
                }
                SessionBar.Glyph {
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.s2
                    anchors.verticalCenter: parent.verticalCenter
                    width: 14
                    height: 14
                    name: "close"
                    tint: Theme.accentText
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: { rep.lengthMin = -1; rep.lengthMax = -1 }
                }
            }
        }

        Text {
            objectName: "fishNoMatch"
            visible: rep.filteredFish.length === 0
            Layout.fillWidth: true
            Layout.topMargin: Theme.s3
            horizontalAlignment: Text.AlignHCenter
            text: qsTr("Aucun poisson ne correspond à ces filtres")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fzLg
            color: Theme.textMuted
        }

        // Titres des colonnes : un clic trie, la poignée règle la largeur.
        Item {
            id: fishHeads
            objectName: "fishColumns"
            visible: rep.filteredFish.length > 0
            Layout.fillWidth: true
            implicitHeight: Theme.controlH
            component FishHead: TableHeadCell {
                objectName: "fishHead"
                markName: "fishSortMark"
                rules: fishGrid
                pad: 0
                height: parent ? parent.height : 0
                idleColor: Theme.textMuted
                idleWeight: Font.DemiBold
            }
            FishHead { label: rep.headNum; key: "num"; alignRight: true
                       width: Theme.s1 + Theme.sz(28) }
            FishHead { label: rep.headSpecies; key: "species"; x: fishBlock.numEnd
                       width: fishBlock.wName
                       resizable: true; minWidth: fishBlock.nameLeast; maxWidth: fishBlock.nameMost }
            FishHead { label: rep.headLength; key: "length"; x: fishBlock.xLength
                       width: fishBlock.wLength
                       resizable: true; minWidth: fishBlock.colLeast; maxWidth: fishBlock.lengthMost }
            FishHead { label: rep.multi ? rep.headSession : rep.headTake; key: "take"; x: fishBlock.xTake
                       width: fishBlock.wTake
                       resizable: true; minWidth: fishBlock.colLeast; maxWidth: fishBlock.takeMost }
            FishHead { label: rep.headEvents; key: "events"; x: fishBlock.xEvents
                       width: Math.max(0, fishBlock.rw - fishBlock.xEvents) }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border2 }
        }

        Repeater {
            model: rep.shownFish
            delegate: Rectangle {
                id: fRow
                objectName: "fishRow"
                required property var modelData
                readonly property string annId: String(fRow.modelData.ann_id)
                readonly property bool picked: rep.pickedFish.indexOf(fRow.annId) >= 0
                Layout.fillWidth: true
                implicitHeight: Math.max(Theme.sz(58), fishName.implicitHeight + Theme.s2)
                radius: Theme.radiusSm
                color: fRow.picked ? Theme.accentSoft : (fMa.containsMouse ? Theme.surfaceHover : "transparent")
                readonly property real rw: width
                MouseArea {
                    id: fMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    // Un clic ouvre le poisson ; Ctrl ou Maj + clic choisit
                    // des lignes ; le clic droit ouvre le menu de la ligne.
                    onClicked: function(mouse) {
                        if (mouse.button === Qt.RightButton) {
                            if (!fRow.picked)
                                fishGrid.pickOnly(fRow.annId)
                            fishBlock.forceActiveFocus()
                            fishMenu.annId = fRow.annId
                            fishMenu.popup(fMa, mouse.x, mouse.y)
                        } else if (fishGrid.click(fRow.annId, rep.shownFishIds(), mouse.modifiers, "")) {
                            fishBlock.forceActiveFocus()
                        } else {
                            rep.openFish(fRow.annId)
                        }
                    }
                }
                // Ce que la ligne n'a pas pu montrer en entier : le nom de
                // l'espèce, les événements.
                AppToolTip {
                    delay: 600
                    visible: fMa.containsMouse && (evText.truncated || nameCell.truncated)
                    text: [nameCell.truncated ? nameCell.text : "",
                           evText.truncated ? String(fRow.modelData.events_text || "") : ""]
                        .filter(function(s) { return s.length > 0 }).join("
")
                }
                // Le numéro du registre de Mesure, le même que sur l'image.
                Cell {
                    id: fishNumber
                    objectName: "fishNumber"
                    x: Theme.s1
                    width: Theme.sz(28)
                    anchors.verticalCenter: parent.verticalCenter
                    horizontalAlignment: Text.AlignRight
                    text: Number(fRow.modelData.number) > 0 ? String(fRow.modelData.number) : ""
                    color: Theme.textMuted
                }
                Rectangle {
                    id: thumb
                    x: fishNumber.x + fishNumber.width + Theme.s2
                    anchors.verticalCenter: parent.verticalCenter
                    width: fishBlock.thumbW
                    height: Theme.sz(46)
                    radius: Theme.radiusSm
                    color: Theme.panel2
                    border.color: Theme.border2
                    clip: true
                    Image {
                        anchors.fill: parent
                        visible: String(fRow.modelData.thumbUrl || "").length > 0
                        source: fRow.modelData.thumbUrl || ""
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                        sourceSize.width: 160
                        sourceSize.height: 92
                    }
                    // Sans image du poisson (vignette non enregistrée) : sa
                    // silhouette, à la couleur de son espèce.
                    Shape {
                        visible: String(fRow.modelData.thumbUrl || "").length === 0
                        anchors.centerIn: parent
                        width: 44
                        height: 22
                        preferredRendererType: Shape.CurveRenderer
                        ShapePath {
                            strokeWidth: 0
                            strokeColor: "transparent"
                            fillColor: rep.fishTint(fRow.modelData)
                            startX: 2; startY: 11
                            PathQuad { x: 30; y: 11; controlX: 14; controlY: -5 }
                            PathLine { x: 42; y: 2 }
                            PathLine { x: 39; y: 11 }
                            PathLine { x: 42; y: 20 }
                            PathLine { x: 30; y: 11 }
                            PathQuad { x: 2; y: 11; controlX: 14; controlY: 27 }
                        }
                    }
                }
                ColumnLayout {
                    id: fishName
                    x: thumb.x + thumb.width + Theme.s3
                    width: fishBlock.wName - 2 * fishBlock.gap + Theme.s1 - thumb.width - Theme.s3
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 0
                    Cell {
                        id: nameCell
                        objectName: "fishName"
                        Layout.fillWidth: true
                        text: rep.fishLabel(fRow.modelData)
                        font.italic: String(fRow.modelData.taxon_id || "").length > 0
                            && text === String(fRow.modelData.scientific_name || "")
                        font.weight: Font.DemiBold
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                    }
                    Cell {
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: rep.latinUnder(fRow.modelData, nameCell.text)
                        font.italic: true
                        font.pixelSize: Theme.fzSm
                        color: Theme.textMuted
                    }
                    Cell {
                        objectName: "fishNote"
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: rep.noteUnder(fRow.modelData)
                        font.pixelSize: Theme.fzSm
                        color: Theme.textMuted
                    }
                }
                Cell {
                    x: fishBlock.xLength
                    width: fishBlock.wLength - fishBlock.gap
                    anchors.verticalCenter: parent.verticalCenter
                    objectName: "fishLength"
                    elide: Text.ElideNone
                    // Longueur douteuse (confirmée ou non) : couleur d'alerte,
                    // la raison au survol, comme au registre de Mesure.
                    readonly property bool doubtful: fRow.modelData.length_doubtful === true
                    readonly property string doubtNote: String(fRow.modelData.length_doubt_text || "")
                    text: fRow.modelData.measured ? qsTr("%1 mm").arg(rep.mm(fRow.modelData.length_mm)) : qsTr("sans mesure")
                    font.weight: fRow.modelData.measured ? Font.DemiBold : Font.Normal
                    color: !fRow.modelData.measured ? Theme.textDim : (doubtful ? Theme.warn : Theme.text)
                    HoverHandler { id: lengthHover; enabled: parent.doubtful }
                    AppToolTip {
                        objectName: "fishLengthTip"
                        delay: 300
                        visible: lengthHover.hovered && parent.doubtNote.length > 0
                        text: parent.doubtNote
                    }
                }
                // Prise et instant ; bilan de plusieurs sessions : la session
                // au-dessus, la prise et l'instant dessous.
                Column {
                    x: fishBlock.xTake
                    width: fishBlock.wTake - fishBlock.gap
                    anchors.verticalCenter: parent.verticalCenter
                    Cell {
                        objectName: "fishSessionName"
                        visible: rep.multi
                        width: parent.width
                        text: String(fRow.modelData.session_name || "")
                        font.pixelSize: Theme.fzSm
                        color: Theme.textMuted
                    }
                    Cell {
                        width: parent.width
                        text: rep.takeText(fRow.modelData)
                        color: Theme.textMuted
                    }
                }
                RowLayout {
                    x: fishBlock.xEvents
                    width: Math.max(0, fRow.rw - fishBlock.xEvents - Theme.s2)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.s2
                    EventSymbol {
                        visible: fRow.modelData.has_events
                        Layout.preferredWidth: Theme.s4
                        Layout.preferredHeight: Theme.s4
                        icon: fRow.modelData.event_icon || ""
                        tint: fRow.modelData.event_color || Theme.warn
                    }
                    Cell {
                        id: evText
                        Layout.fillWidth: true
                        text: fRow.modelData.has_events ? fRow.modelData.events_text : ""
                    }
                }
            }
        }

        SessionBar.LinkButton {
            objectName: "fishShowMore"
            visible: rep.filteredFish.length > rep.shownCount
            Layout.alignment: Qt.AlignHCenter
            text: qsTr("Afficher %1 de plus").arg(Math.min(40, rep.filteredFish.length - rep.shownCount))
            onClicked: rep.shownCount += 40
        }
    }
}
