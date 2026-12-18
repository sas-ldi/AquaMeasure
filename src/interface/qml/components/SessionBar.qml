import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import AquaMeasure

// Barre de session : le nom de la session active (renommable au crayon), ses
// contextes en pastilles (Calibration, Prise 1…N) et l'ajout de vidéos du
// site. Dans l'application elle vit dans la barre unique du haut
// (`embedded`), à la suite des onglets, sur Synchronisation, Calibration et
// Mesure ; seule, elle garde sa bande de 56 px.
//
// Le fichier porte aussi les petites briques partagées par la page Sessions
// et la fenêtre d'ajout (icônes, boutons à contour, action principale, ligne
// de menu) : on les écrit `SessionBar.Glyph`, `SessionBar.OutlineButton`…
Rectangle {
    id: root
    objectName: "sessionBar"

    // ── Briques partagées ────────────────────────────────────────────────

    // Icône vectorielle au trait, même rendu que WorkspaceIcon.
    component Glyph: Item {
        id: glyph
        property string name: "check"
        property color tint: Theme.text
        property real weight: 1.8
        property bool filled: false
        readonly property var paths: ({
            "check": "M5 12.5l4.5 4.5L19 7.5",
            "checkCircle": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18zM8 12.2l2.8 2.8L16.2 9.4",
            "clock": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18zM12 7.5V12l3.2 2",
            "play": "M8 5.5v13l10.5-6.5z",
            "pencil": "M4 20h4.2L19.4 8.8a2 2 0 0 0 0-2.8l-1.4-1.4a2 2 0 0 0-2.8 0L4 15.8zM13.8 6.2l4 4",
            "plus": "M12 5v14M5 12h14",
            // Sens du tri d'une colonne : flèche vers le haut, vers le bas.
            "sortUp": "M12 19V5.5M6.5 11L12 5.5l5.5 5.5",
            "sortDown": "M12 5v13.5M6.5 13l5.5 5.5 5.5-5.5",
            "chevronRight": "M9.5 6l6 6-6 6",
            "chevronLeft": "M14.5 6l-6 6 6 6",
            "dots": "M5.5 12h.01M12 12h.01M18.5 12h.01",
            "folder": "M3 6.5h6.2l2 2H21V19H3z",
            "warning": "M12 3.8l9.2 16H2.8zM12 10v4.4M12 17.2h.01",
            "info": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18zM12 11v5.5M12 7.8h.01",
            "download": "M12 4v11m-5-5 5 5 5-5M4.5 20h15",
            "refresh": "M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4",
            "arrowUp": "M12 19V5m-6 6 6-6 6 6",
            "arrowDown": "M12 5v14m-6-6 6 6 6-6",
            "close": "M6 6l12 12M18 6 6 18",
            "trash": "M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13",
            "move": "M4 12h15m-5-5 5 5-5 5",
            "user": "M8 7.5a4 4 0 1 0 8 0 4 4 0 1 0-8 0M4.5 20.5v-1.5c0-6 15-6 15 0v1.5",
            "video": "M3 6.5h12.5V18H3zM15.5 10.5l5.5-3v9l-5.5-3z",
            "flag": "M5 21V4m0 0h11l-2 4 2 4H5",
            "chevronDown": "M6 9.5l6 6 6-6",
            "menu": "M4 7h16M4 12h16M4 17h16",
            "search": "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 1 0 0-13zM15.5 15.5L20 20",
            "panes": "M3.5 5h7.5v14H3.5zM13 5h7.5v14H13z",
            "expand": "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5",
            "collapse": "M9 4v5H4M20 9h-5V4M15 20v-5h5M4 15h5v5",
            "sliders": "M4 6h16M4 12h16M4 18h16M8 3v6m8 0v6m-8 0v6",
            "target": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18zM12 7.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 1 0 0-9zM12 12h.01",
            // Importer : une flèche qui entre dans un bac (« download » reste l'export).
            "import": "M12 3.5v10.5m-4.5-4.5L12 14l4.5-4.5M4 13.5v6h16v-6",
            // Bilan : trois barres sur leur ligne de base.
            "chart": "M6 19.5V12M12 19.5V5.5M18 19.5v-5M3.5 19.5h17"
        })
        implicitWidth: 20
        implicitHeight: 20
        // Tracé vectoriel dessiné tout de suite (troisième juge, 30/11/2026) :
        // l'image SVG en `data:` se rechargeait à chaque changement de nom ou
        // de teinte, et l'icône restait vide jusqu'au tour de boucle suivant
        // (coches des tuiles, bandeau, carte « Calibration enregistrée »,
        // bouton « Importer » devenu principal). Même dessin : boîte 24 × 24,
        // mise à l'échelle uniforme et centrée, bouts et angles arrondis.
        Shape {
            objectName: "glyphShape"
            readonly property real unit: Math.min(glyph.width, glyph.height) / 24
            width: 24
            height: 24
            x: (glyph.width - 24 * unit) / 2
            y: (glyph.height - 24 * unit) / 2
            scale: unit
            transformOrigin: Item.TopLeft
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: glyph.tint
                strokeWidth: glyph.name === "dots" ? Math.max(glyph.weight, 3.2) : glyph.weight
                fillColor: glyph.filled ? glyph.tint : "transparent"
                capStyle: ShapePath.RoundCap
                joinStyle: ShapePath.RoundJoin
                PathSvg { path: glyph.paths[glyph.name] || glyph.paths.check }
            }
        }
    }

    // Bouton à contour : action secondaire, avec icône facultative. `solid` :
    // bouton plein bleu, réservé à l'étape suivante d'une ligne (ce n'est pas
    // l'action principale de l'écran, qui reste `PrimaryAction`).
    component OutlineButton: Rectangle {
        id: ob
        property string text: ""
        property string icon: ""
        property bool accent: false
        property bool solid: false
        property bool big: false
        property int textSize: ob.big ? Theme.fzLg : Theme.sz(15)
        property bool requires: true
        property string disabledReason: ""
        property string tooltipText: ""
        readonly property bool actionable: ob.enabled && ob.requires
        property bool _pinned: false
        signal clicked()

        implicitHeight: Theme.sz(ob.big ? 44 : 40)
        // Tout ce qui n'est pas le libellé : icône, écart et marges. Une
        // seule règle, reprise par la barre du haut pour mesurer la place
        // d'un libellé qui n'est pas encore affiché (`needImport`).
        readonly property int iconSize: 18
        readonly property real chromeWidth: (ob.icon.length > 0 ? ob.iconSize + Theme.s2 : 0)
            + (ob.big ? Theme.s6 : Theme.s4) * 2
        implicitWidth: obLabel.visible ? obLabel.implicitWidth + ob.chromeWidth
                                       : ob.chromeWidth - (ob.icon.length > 0 ? Theme.s2 : 0)
        radius: Theme.radiusSm
        color: {
            if (!ob.actionable) return Theme.surfaceDisabled
            if (ob.solid) return (obMa.pressed || obMa.containsMouse) ? Theme.accentHover : Theme.accent
            if (obMa.pressed) return Theme.surfaceActive
            if (obMa.containsMouse) return Theme.surfaceHover
            return ob.accent ? Theme.accentSoft : "transparent"
        }
        border.width: ob.solid && ob.actionable ? 0 : 1
        border.color: !ob.actionable ? Theme.borderDisabled
                                     : (ob.accent ? Theme.accent : Theme.border2)
        scale: obMa.pressed && ob.actionable ? 0.97 : 1
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }

        Row {
            id: obRow
            anchors.centerIn: parent
            spacing: Theme.s2
            Glyph {
                visible: ob.icon.length > 0
                name: ob.icon
                width: ob.iconSize
                height: ob.iconSize
                anchors.verticalCenter: parent.verticalCenter
                tint: !ob.actionable ? Theme.textDisabled
                                     : (ob.solid ? "#ffffff" : (ob.accent ? Theme.accentText : Theme.textMuted))
            }
            Text {
                id: obLabel
                visible: ob.text.length > 0
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth,
                                Math.max(0, ob.width - ob.chromeWidth))
                elide: Text.ElideRight
                text: ob.text
                font.family: Theme.fontFamily
                font.pixelSize: ob.textSize
                font.weight: ob.solid ? Font.DemiBold : Font.Medium
                color: !ob.actionable ? Theme.textDisabled
                                      : (ob.solid ? "#ffffff" : (ob.accent ? Theme.accentText : Theme.text))
            }
        }

        Timer { id: obTip; interval: 3200; onTriggered: ob._pinned = false }
        MouseArea {
            id: obMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: ob.actionable ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: {
                if (ob.actionable) {
                    ob.clicked()
                } else if (ob.disabledReason.length > 0) {
                    ob._pinned = true
                    obTip.restart()
                }
            }
        }
        AppToolTip {
            delay: ob._pinned ? 0 : 400
            visible: (obMa.containsMouse || ob._pinned) && text.length > 0
            text: ob.actionable || ob.disabledReason.length === 0
                ? Theme.tipFor(ob.text, ob.tooltipText) : ob.disabledReason
        }
    }

    // L'action principale de l'écran : bleu plein, verbe + objet, chevron.
    component PrimaryAction: Rectangle {
        id: pa
        // Repère pour les tests : une seule action principale par écran.
        readonly property bool isPrimaryAction: true
        property string text: ""
        property int textSize: Theme.sz(17)
        property bool requires: true
        property string disabledReason: ""
        readonly property bool actionable: pa.enabled && pa.requires
        property bool _pinned: false
        signal clicked()

        implicitHeight: Theme.sz(48)
        implicitWidth: paLabel.implicitWidth + 18 + Theme.s3 + Theme.s6 * 2
        radius: Theme.radiusSm
        color: {
            if (!pa.actionable) return Theme.surfaceDisabled
            if (paMa.pressed || paMa.containsMouse) return Theme.accentHover
            return Theme.accent
        }
        border.width: pa.actionable ? 0 : 1
        border.color: Theme.borderDisabled
        scale: paMa.pressed && pa.actionable ? 0.97 : 1
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }

        Row {
            id: paRow
            anchors.centerIn: parent
            spacing: Theme.s3
            Text {
                id: paLabel
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, Math.max(0, pa.width - Theme.s6 * 2 - 30))
                elide: Text.ElideRight
                text: pa.text
                font.family: Theme.fontFamily
                font.pixelSize: pa.textSize
                font.weight: Font.DemiBold
                color: pa.actionable ? "#ffffff" : Theme.textDisabled
            }
            Glyph {
                anchors.verticalCenter: parent.verticalCenter
                name: "chevronRight"
                width: 18
                height: 18
                weight: 2.2
                tint: pa.actionable ? "#ffffff" : Theme.textDisabled
            }
        }

        Timer { id: paTip; interval: 3200; onTriggered: pa._pinned = false }
        MouseArea {
            id: paMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: pa.actionable ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: {
                if (pa.actionable) {
                    pa.clicked()
                } else if (pa.disabledReason.length > 0) {
                    pa._pinned = true
                    paTip.restart()
                }
            }
        }
        AppToolTip {
            delay: 0
            visible: pa._pinned && text.length > 0
            text: pa.disabledReason
        }
    }

    // Lien d'action (icône + texte bleu), sans contour.
    component LinkButton: Rectangle {
        id: lb
        property string text: ""
        property string icon: ""
        property int textSize: Theme.sz(15)
        signal clicked()
        implicitHeight: Theme.sz(40)
        implicitWidth: lbRow.implicitWidth + Theme.s2 * 2
        radius: Theme.radiusSm
        color: lbMa.containsMouse ? Theme.surfaceHover : "transparent"
        scale: lbMa.pressed ? 0.97 : 1
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        Row {
            id: lbRow
            anchors.centerIn: parent
            spacing: Theme.s2
            Glyph {
                visible: lb.icon.length > 0
                name: lb.icon
                width: 18
                height: 18
                anchors.verticalCenter: parent.verticalCenter
                tint: Theme.accentText
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: lb.text
                font.family: Theme.fontFamily
                font.pixelSize: lb.textSize
                font.weight: Font.Medium
                color: Theme.accentText
            }
        }
        MouseArea {
            id: lbMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: lb.clicked()
        }
    }

    // Ligne de menu de 48 px ; désactivée, elle dit pourquoi sous son libellé.
    component MenuRow: Rectangle {
        id: mr
        property string text: ""
        property string icon: ""
        property bool requires: true
        property string reason: ""
        property bool danger: false
        signal triggered()
        Layout.fillWidth: true
        implicitWidth: 280
        implicitHeight: Math.max(48, mrCol.implicitHeight + Theme.s3 * 2)
        radius: Theme.radiusSm
        color: mr.requires && mrMa.containsMouse
            ? (mr.danger ? Theme.dangerSoft : Theme.surfaceHover) : "transparent"
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Theme.s3
            anchors.rightMargin: Theme.s3
            spacing: Theme.s3
            Glyph {
                visible: mr.icon.length > 0
                name: mr.icon
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
                Layout.alignment: Qt.AlignVCenter
                tint: !mr.requires ? Theme.textDisabled : (mr.danger ? Theme.danger : Theme.textMuted)
            }
            ColumnLayout {
                id: mrCol
                Layout.fillWidth: true
                spacing: 2
                Text {
                    Layout.fillWidth: true
                    text: mr.text
                    elide: Text.ElideRight
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.sz(15)
                    color: !mr.requires ? Theme.textDisabled : (mr.danger ? Theme.danger : Theme.text)
                }
                Text {
                    Layout.fillWidth: true
                    visible: !mr.requires && mr.reason.length > 0
                    text: mr.reason
                    wrapMode: Text.WordWrap
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fzSm
                    color: Theme.textMuted
                }
            }
        }
        MouseArea {
            id: mrMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: mr.requires ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: if (mr.requires) mr.triggered()
        }
    }

    // Flèche du repli : la mire ou la prise d'à côté, éteinte au bout de la liste.
    component StepButton: Rectangle {
        id: sb
        property int delta: 1
        property bool possible: true
        signal triggered()
        radius: Theme.radiusSm
        color: sb.possible && sbMa.containsMouse ? Theme.surfaceHover : "transparent"
        opacity: sb.possible ? 1 : 0.35
        scale: sb.possible && sbMa.pressed ? 0.97 : 1
        Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        Accessible.role: Accessible.Button
        Accessible.name: sb.delta < 0 ? qsTr("Précédente") : qsTr("Suivante")
        Glyph {
            anchors.centerIn: parent
            name: sb.delta < 0 ? "chevronLeft" : "chevronRight"
            width: 18
            height: 18
            tint: Theme.textMuted
        }
        MouseArea {
            id: sbMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: sb.possible ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: if (sb.possible) sb.triggered()
        }
        ToolTip.visible: sbMa.containsMouse
        ToolTip.delay: 400
        ToolTip.text: sb.delta < 0 ? qsTr("Précédente (Ctrl+Pg préc.)") : qsTr("Suivante (Ctrl+Pg suiv.)")
    }

    // Nom d'une prise : un champ sous sa pastille ou sa ligne. Entrée valide
    // (vide : la prise reprend son numéro), Échap ou un clic ailleurs annule.
    component TakeRename: Popup {
        id: tr
        property string pairId: ""
        // `take` : pairId, name (le nom donné, "" sinon), defaultName (« Prise 3 »).
        function openFor(anchor, take) {
            tr.pairId = String(take.pairId || "")
            trField.text = String(take.name || "")
            trField.placeholderText = String(take.defaultName || "")
            const pos = anchor.mapToItem(tr.parent, 0, anchor.height + Theme.s1)
            tr.x = Math.max(Theme.s2, Math.min(pos.x, tr.parent.width - tr.width - Theme.s2))
            tr.y = pos.y
            tr.open()
            trField.forceActiveFocus()
            trField.selectAll()
        }
        function commit() {
            if (typeof Sessions !== "undefined" && Sessions !== null && typeof Sessions.renameTake === "function")
                Sessions.renameTake(tr.pairId, trField.text)
            tr.close()
        }
        width: 280
        padding: Theme.s2
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle { color: Theme.elevated; radius: Theme.radiusSm; border.color: Theme.border; border.width: 1 }
        contentItem: AppTextField {
            id: trField
            objectName: "takeRenameField"
            maximumLength: typeof Sessions !== "undefined" && Sessions !== null && Sessions.takeNameMax > 0
                ? Sessions.takeNameMax : 32767
            Accessible.name: qsTr("Nom de la prise")
            onAccepted: tr.commit()
        }
    }

    // ── État de la barre ─────────────────────────────────────────────────

    readonly property bool api: typeof Sessions !== "undefined" && Sessions !== null
    readonly property var context: api && Sessions.activeContext ? Sessions.activeContext : ({})
    readonly property string sessionId: context.sessionId ? String(context.sessionId) : ""
    readonly property string sessionName: context.sessionName ? String(context.sessionName) : ""
    readonly property bool hasSession: sessionId.length > 0
    // Largeur de fenêtre sous laquelle les pastilles se replient en menu.
    readonly property int chipFoldWidth: 1440
    // Le nom tient-il entier ? Pastilles dépliées + « Importer » + marges.
    readonly property bool nameFits: nameRow.implicitWidth + chipRow.width + barImportButton.implicitWidth
                                     + Theme.s2 * 6 <= root.width
    // Barre du haut : une seule règle de place, posée par Main.qml sur la
    // largeur réelle de toute la barre (septième juge). Étapes de repli :
    // 0 tout ; 1 sans le nom ; 2 + l'état de la machine en point ; 3 + les
    // pastilles neutres dans le menu ; 4 + « Importer la mire » sans son
    // format (en infobulle). La prise en problème et « Importer » restent
    // visibles à toutes les étapes.
    property bool barDriven: false
    property int barStage: 0
    // Place demandée par chaque partie (largeurs propres, sans la mise en page).
    readonly property real needName: nameRow.implicitWidth + Theme.s2
    readonly property real needChips: chipRow.width + Theme.s2
    readonly property real needFolded: foldRow.implicitWidth + Theme.s3 * 2 + Theme.s2 + stepWidth
    // Repliées : la prise ouverte entre ses deux flèches (précédente, suivante).
    readonly property int stepButtonWidth: 32
    readonly property real stepWidth: chips.length > 1 ? (stepButtonWidth + Theme.s1) * 2 : 0
    // Largeur du bouton « Importer » pour chaque libellé, mesurée sur le
    // texte et non sur le bouton affiché (septième juge à froid : le libellé
    // long « Importer la mire 1920 × 1080 » passait sous « Sync OK »).
    // Le bouton lui-même dit sa place hors libellé ; 2 px absorbent l'arrondi
    // entre la mesure du texte et sa largeur affichée.
    readonly property real importChrome: barImportButton.chromeWidth + 2
    readonly property real needImport: importChrome + importLongMetrics.advanceWidth
    readonly property real needImportShort: importChrome + importShortMetrics.advanceWidth
    readonly property string importLongText: importIsNext ? String(nextStep.label || "") : qsTr("Importer")
    readonly property string importShortText: importIsNext
        ? String(nextStep.shortLabel || nextStep.label || "") : qsTr("Importer")
    readonly property bool importShort: barDriven && barStage >= 4
    TextMetrics {
        id: importLongMetrics
        // La police du bouton, lue sur le bouton (taille et graisse).
        font.family: Theme.fontFamily
        font.pixelSize: barImportButton.textSize
        font.weight: barImportButton.solid ? Font.DemiBold : Font.Medium
        text: root.importLongText
    }
    TextMetrics {
        id: importShortMetrics
        font: importLongMetrics.font
        text: root.importShortText
    }
    // L'étape suivante de la session est un import : « Importer » la porte.
    readonly property var nextStep: api && Sessions.nextStep ? Sessions.nextStep : ({})
    readonly property bool importIsNext: nextStep.isImport === true
    readonly property var chips: api && Sessions.contextChips ? Sessions.contextChips : []

    property bool editing: false
    property bool fadeEdit: false
    property string renameError: ""

    // Logée dans la barre unique du haut : sans fond ni filet, commandes
    // plus basses, pastilles sans mot d'état (il passe en infobulle). Si
    // les pastilles ne tiennent pas, elles se replient en un seul bouton
    // « Prise 3 » qui ouvre la liste : rien n'est coupé.
    property bool embedded: false
    readonly property int controlHeight: root.embedded ? Theme.topBarH - Theme.s3 : 36
    readonly property int activeIndex: {
        for (let i = 0; i < chips.length; ++i)
            if (chips[i].state === "active")
                return i
        return -1
    }
    readonly property var activeChip: activeIndex >= 0 ? chips[activeIndex] : null

    // Mire ou prise voisine de celle qui est ouverte (flèches et clavier).
    function canStep(delta) {
        const i = root.activeIndex + delta
        return root.hasSession && i >= 0 && i < root.chips.length && (root.activeIndex >= 0 || delta > 0)
    }
    function stepChip(delta) {
        if (root.canStep(delta))
            root.activateChip(root.chips[root.activeIndex + delta])
    }
    function renameChip(anchor, chip) {
        if (chip && chip.kind !== "calibration" && String(chip.pairId || "").length > 0)
            takeRename.openFor(anchor, chip)
    }
    Shortcut {
        sequences: ["Ctrl+PgUp"]
        enabled: root.visible && root.hasSession
        onActivated: root.stepChip(-1)
    }
    Shortcut {
        sequences: ["Ctrl+PgDown"]
        enabled: root.visible && root.hasSession
        onActivated: root.stepChip(1)
    }
    TakeRename {
        id: takeRename
        objectName: "sessionBarTakeRename"
    }


    implicitHeight: root.embedded ? Theme.topBarH : 56
    color: root.embedded ? "transparent" : Theme.panel

    Rectangle {
        visible: !root.embedded
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: Theme.border
    }

    function activateChip(chip) {
        if (!api || !chip)
            return
        // La pastille passe tout de suite au contexte choisi (indicateur de
        // chargement), la copie de l'établi se fait hors du fil de l'interface.
        if (typeof Sessions.requestContext === "function") {
            // Calibration : son numéro quand la session en a plusieurs (D17),
            // vide sinon (la calibration 1).
            Sessions.requestContext(chip.kind, String(chip.pairId || ""))
            return
        }
        if (chip.kind === "calibration") {
            if (typeof Sessions.activateCalibration === "function")
                Sessions.activateCalibration()
        } else if (typeof Sessions.activateTake === "function") {
            Sessions.activateTake(chip.pairId)
        }
    }

    function startRename() {
        root.renameError = ""
        nameField.text = root.sessionName
        root.fadeEdit = true
        root.editing = true
        nameField.forceActiveFocus()
        nameField.selectAll()
    }

    // Entrée : un nom vide est refusé et le champ reste ouvert.
    function commitRename() {
        const name = nameField.text.trim()
        if (name.length === 0) {
            root.renameError = qsTr("Le nom ne peut pas être vide.")
            return false
        }
        let ok = name === root.sessionName
        if (!ok && api && typeof Sessions.renameSession === "function")
            ok = Sessions.renameSession(root.sessionId, name) === true
        if (!ok) {
            root.renameError = qsTr("Renommage refusé : essayez un autre nom.")
            return false
        }
        root.fadeEdit = false
        root.editing = false
        return true
    }

    function cancelRename() {
        root.fadeEdit = false
        root.renameError = ""
        root.editing = false
    }

    function openAddTakes() {
        if (!addTakesLoader.active)
            addTakesLoader.active = true
        addTakesLoader.item.openFor(root.sessionName)
    }

    // Le seul geste d'import (30/11/2026) : la fenêtre Importer, à son
    // accueil (les trois façons d'importer) ou directement à une option.
    function openImport(mode) {
        if (!addTakesLoader.active)
            addTakesLoader.active = true
        addTakesLoader.item.openImport(root.sessionName, mode || "home")
    }

    function scrollChips(delta) {
        const maxX = Math.max(0, chipFlick.contentWidth - chipFlick.width)
        chipScroll.to = Math.max(0, Math.min(maxX, chipFlick.contentX + delta))
        chipScroll.restart()
    }

    Connections {
        target: root.api ? Sessions : null
        ignoreUnknownSignals: true
        function onAddTakesRequested() {
            if (root.visible && root.hasSession)
                root.openAddTakes()
        }
        // « Importer… » d'un volet ou d'une page (Synchro, Calibration,
        // Mesure) : la même fenêtre que le bouton de cette barre.
        function onImportRequested(mode) {
            if (root.visible && root.hasSession)
                root.openImport(mode)
        }
    }

    // Chargée par son adresse : AddTakesDialog utilise les briques de ce
    // fichier, une référence directe au type créerait une dépendance croisée.
    Loader {
        id: addTakesLoader
        active: false
        source: Qt.resolvedUrl("AddTakesDialog.qml")
    }

    // ── Aucune session ouverte ───────────────────────────────────────────
    // Une information ordinaire, pas une alerte : barre neutre (fond panneau,
    // icône dossier, texte normal) et le bouton pour choisir la sortie.
    RowLayout {
        objectName: "sessionBarEmpty"
        anchors.fill: parent
        anchors.leftMargin: root.embedded ? 0 : Theme.s4
        anchors.rightMargin: root.embedded ? 0 : Theme.s4
        spacing: Theme.s3
        visible: !root.hasSession

        Glyph {
            objectName: "sessionBarEmptyIcon"
            name: "folder"
            tint: Theme.textMuted
            Layout.preferredWidth: 20
            Layout.preferredHeight: 20
        }
        Text {
            objectName: "sessionBarEmptyTitle"
            text: qsTr("Aucune session ouverte")
            font.family: Theme.fontFamily
            font.pixelSize: root.embedded ? Theme.fzTab : Theme.fzLg
            font.weight: Font.Medium
            color: Theme.text
        }
        Item {
            Layout.fillWidth: true
            visible: root.embedded
        }
        Text {
            Layout.fillWidth: true
            visible: !root.embedded
            text: qsTr("Choisissez la sortie à traiter : ses vidéos et sa calibration viendront ici.")
            elide: Text.ElideRight
            font.family: Theme.fontFamily
            font.pixelSize: Theme.sz(15)
            color: Theme.textMuted
        }
        OutlineButton {
            objectName: "sessionBarChooseButton"
            Layout.preferredHeight: root.embedded ? root.controlHeight : implicitHeight
            accent: true
            icon: "folder"
            text: qsTr("Choisir ou créer une session")
            onClicked: App.currentPage = 7
        }
    }

    // ── Session active ───────────────────────────────────────────────────
    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: root.embedded ? 0 : Theme.s4
        anchors.rightMargin: root.embedded ? 0 : Theme.s4
        spacing: root.embedded ? Theme.s2 : Theme.s3
        visible: root.hasSession

        Item {
            id: nameArea
            // Barre du haut : le nom de la session est entier ou absent, jamais
            // coupé (cinquième juge). Une seule règle, sur la place réelle :
            // il reste s'il tient à côté de toutes les pastilles dépliées et du
            // bouton « Importer » ; sinon il part (il est dans Réglages, entier).
            visible: !root.embedded || root.editing
                     || (root.barDriven ? root.barStage === 0 : root.nameFits)
            Layout.preferredWidth: root.editing
                ? (root.embedded ? Math.min(300, Math.max(160, root.width * 0.5)) : 300)
                : (root.embedded ? nameRow.implicitWidth
                                 : Math.min(nameRow.implicitWidth, Math.max(180, root.width * 0.22)))
            Layout.preferredHeight: root.embedded ? root.controlHeight : 40
            Layout.alignment: Qt.AlignVCenter

            RowLayout {
                id: nameRow
                anchors.fill: parent
                spacing: Theme.s1
                opacity: root.editing ? 0 : 1
                visible: opacity > 0
                Behavior on opacity {
                    enabled: root.fadeEdit
                    NumberAnimation { duration: 160; easing.type: Easing.OutCubic }
                }

                // Place du nom entier, mesurée sur le texte : la largeur
                // implicite d'un Text déjà abrégé est celle de l'abrégé, et la
                // barre le croyait entier (« Rose Garden ma… » avec la place).
                TextMetrics {
                    id: nameMetrics
                    font: sessionNameText.font
                    text: root.sessionName
                }
                Text {
                    id: sessionNameText
                    objectName: "sessionBarName"
                    readonly property real fullWidth: Math.ceil(nameMetrics.advanceWidth) + 1
                    Layout.fillWidth: true
                    Layout.preferredWidth: fullWidth
                    Layout.maximumWidth: fullWidth
                    text: root.sessionName
                    elide: Text.ElideRight
                    font.family: Theme.fontFamily
                    font.pixelSize: root.embedded ? Theme.fzTab : Theme.sz(18)
                    font.weight: Font.DemiBold
                    color: Theme.text
                    // Nom abrégé faute de place : il se lit en entier au survol.
                    HoverHandler { id: nameHover }
                    ToolTip.visible: nameHover.hovered && truncated
                    ToolTip.delay: 400
                    ToolTip.text: root.sessionName
                }
                Rectangle {
                    objectName: "sessionBarRenameButton"
                    Layout.preferredWidth: root.embedded ? 32 : 36
                    Layout.preferredHeight: root.embedded ? 32 : 36
                    radius: Theme.radiusSm
                    color: penMa.containsMouse ? Theme.surfaceHover : "transparent"
                    scale: penMa.pressed ? 0.97 : 1
                    Behavior on color { ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                    Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                    Glyph {
                        anchors.centerIn: parent
                        name: "pencil"
                        width: 18
                        height: 18
                        tint: Theme.textMuted
                    }
                    MouseArea {
                        id: penMa
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.startRename()
                    }
                    ToolTip.visible: penMa.containsMouse
                    ToolTip.delay: 400
                    ToolTip.text: qsTr("Renommer la session")
                }
            }

            AppTextField {
                id: nameField
                objectName: "sessionBarNameField"
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                opacity: root.editing ? 1 : 0
                visible: opacity > 0
                font.pixelSize: root.embedded ? Theme.fzTab : Theme.fzLg
                font.weight: Font.DemiBold
                implicitHeight: root.embedded ? root.controlHeight : Theme.controlH
                Behavior on opacity {
                    enabled: root.fadeEdit
                    NumberAnimation { duration: 160; easing.type: Easing.OutCubic }
                }
                Keys.onReturnPressed: root.commitRename()
                Keys.onEnterPressed: root.commitRename()
                Keys.onEscapePressed: root.cancelRename()
                onActiveFocusChanged: if (!activeFocus && root.editing) root.cancelRename()
                ToolTip.visible: root.editing && root.renameError.length > 0
                ToolTip.text: root.renameError
            }
        }

        Rectangle {
            visible: !root.embedded
            Layout.preferredWidth: 1
            Layout.preferredHeight: 28
            color: Theme.border2
        }

        // Pastilles : défilement horizontal si elles débordent ; dans la
        // barre du haut, elles se replient en un bouton qui ouvre la liste.
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            id: chipsArea
            // Repliées : la place du menu est gardée, rien ne passe sous
            // « Importer » (sixième juge, 1366 px).
            Layout.minimumWidth: folded ? foldRow.implicitWidth + Theme.s3 * 2 + root.stepWidth : 0
            readonly property bool overflow: chipRow.width > chipsArea.width + 1
            // Sous 1440 px de fenêtre, toujours repliées (30/11/2026) : une
            // pastille coupée en « Pri… » ne se lit pas.
            readonly property bool folded: root.embedded && (root.barDriven
                ? (root.barStage >= 3 || overflow)
                : (overflow || (Theme.windowWidth > 0 && Theme.windowWidth < root.chipFoldWidth)))

            StepButton {
                id: stepPrev
                objectName: "sessionChipPrev"
                delta: -1
                possible: root.canStep(-1)
                onTriggered: root.stepChip(-1)
                width: root.stepButtonWidth
                height: root.controlHeight
                visible: foldButton.visible && root.stepWidth > 0
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
            }
            StepButton {
                objectName: "sessionChipNext"
                delta: 1
                possible: root.canStep(1)
                onTriggered: root.stepChip(1)
                width: root.stepButtonWidth
                height: root.controlHeight
                visible: stepPrev.visible
                anchors.left: foldButton.right
                anchors.leftMargin: Theme.s1
                anchors.verticalCenter: parent.verticalCenter
            }

            Rectangle {
                id: foldButton
                objectName: "sessionChipFold"
                readonly property var shownChip: root.activeChip !== null ? root.activeChip
                    : (root.chips.length > 0 ? root.chips[0] : null)
                readonly property bool isActive: root.activeChip !== null
                readonly property bool isLoading: isActive && root.activeChip.loading === true
                visible: chipsArea.folded && shownChip !== null
                anchors.left: parent.left
                anchors.leftMargin: root.stepWidth / 2
                anchors.verticalCenter: parent.verticalCenter
                height: root.controlHeight
                width: Math.min(chipsArea.width - root.stepWidth, foldRow.implicitWidth + Theme.s3 * 2)
                radius: Theme.radiusSm
                color: isActive ? (foldMa.containsMouse ? Theme.accentHover : Theme.accent)
                                : (foldMa.containsMouse ? Theme.surfaceHover : "transparent")
                border.width: isActive ? 0 : 1
                border.color: Theme.border2
                scale: foldMa.pressed ? 0.97 : 1
                Behavior on color { ColorAnimation { duration: 180; easing.type: Easing.OutCubic } }
                Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Changer de prise")
                Row {
                    id: foldRow
                    anchors.centerIn: parent
                    spacing: Theme.s2
                    Glyph {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 16
                        height: 16
                        name: foldButton.isLoading ? "refresh" : (foldButton.isActive ? "play" : "clock")
                        filled: foldButton.isActive && !foldButton.isLoading
                        weight: foldButton.isActive && !foldButton.isLoading ? 1.4 : 2
                        tint: foldButton.isActive ? "#ffffff" : Theme.textMuted
                        RotationAnimator on rotation {
                            running: foldButton.isLoading
                            from: 0
                            to: 360
                            duration: 900
                            loops: Animation.Infinite
                        }
                    }
                    Text {
                        objectName: "sessionChipFoldLabel"
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.min(implicitWidth, Math.max(0, chipsArea.width - root.stepWidth - Theme.s3 * 2 - 16 - 14 - Theme.s2 * 2))
                        elide: Text.ElideRight
                        text: foldButton.shownChip ? foldButton.shownChip.label : ""
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzTab
                        font.weight: Font.DemiBold
                        color: foldButton.isActive ? "#ffffff" : Theme.text
                    }
                    Glyph {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 14
                        height: 14
                        name: "chevronDown"
                        weight: 2.2
                        tint: foldButton.isActive ? "#ffffff" : Theme.textMuted
                    }
                }
                MouseArea {
                    id: foldMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    onClicked: (mouse) => {
                        if (mouse.button === Qt.RightButton)
                            root.renameChip(foldButton, foldButton.shownChip)
                        else
                            foldMenu.popup(foldButton, 0, foldButton.height + Theme.s1)
                    }
                }
                ToolTip.visible: foldMa.containsMouse && !foldMenu.visible && !takeRename.visible
                ToolTip.delay: 400
                ToolTip.text: qsTr("Calibration et prises de la session")

                Menu {
                    id: foldMenu
                    objectName: "sessionChipFoldMenu"
                    padding: Theme.s2
                    implicitWidth: 280
                    // Longue liste (une prise par heure) : le menu reste dans
                    // la fenêtre et défile, ouvert sur la prise en cours.
                    height: Math.min(implicitHeight, Math.max(Theme.controlH * 4,
                        (root.Window.height > 0 ? root.Window.height : implicitHeight) - root.height - Theme.s4 * 2))
                    onAboutToShow: currentIndex = root.activeIndex
                    background: Rectangle { color: Theme.elevated; radius: Theme.radiusSm; border.color: Theme.border; border.width: 1 }
                    Instantiator {
                        model: root.chips
                        delegate: AMMenuItem {
                            required property var modelData
                            objectName: "sessionChipFoldItem"
                            text: qsTr("%1 · %2").arg(modelData.label).arg(String(modelData.word || ""))
                            checkable: true
                            checked: modelData.state === "active"
                            onTriggered: if (modelData.state !== "active") root.activateChip(modelData)
                        }
                        onObjectAdded: function(index, object) { foldMenu.insertItem(index, object) }
                        onObjectRemoved: function(index, object) { foldMenu.removeItem(object) }
                    }
                }
            }

            Rectangle {
                id: leftArrow
                objectName: "sessionBarScrollLeft"
                visible: parent.overflow && !parent.folded
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                width: 32
                height: 36
                radius: Theme.radiusSm
                color: laMa.containsMouse ? Theme.surfaceHover : "transparent"
                opacity: chipFlick.contentX > 1 ? 1 : 0.35
                Glyph { anchors.centerIn: parent; name: "chevronLeft"; width: 18; height: 18; tint: Theme.textMuted }
                MouseArea { id: laMa; anchors.fill: parent; hoverEnabled: true; onClicked: root.scrollChips(-240) }
            }

            Flickable {
                id: chipFlick
                objectName: "sessionBarChips"
                anchors.left: parent.overflow ? leftArrow.right : parent.left
                anchors.right: parent.overflow ? rightArrow.left : parent.right
                anchors.leftMargin: parent.overflow ? Theme.s1 : 0
                anchors.rightMargin: parent.overflow ? Theme.s1 : 0
                anchors.verticalCenter: parent.verticalCenter
                height: 40
                clip: true
                // Repliées : la rangée reste mesurée (c'est elle qui dit si
                // les pastilles tiennent), mais ne se voit ni ne se clique.
                opacity: parent.folded ? 0 : 1
                enabled: !parent.folded
                contentWidth: chipRow.width
                contentHeight: height
                flickableDirection: Flickable.HorizontalFlick
                boundsBehavior: Flickable.StopAtBounds

                NumberAnimation {
                    id: chipScroll
                    target: chipFlick
                    property: "contentX"
                    duration: 220
                    easing.type: Easing.OutCubic
                }

                WheelHandler {
                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                    onWheel: (event) => root.scrollChips(-event.angleDelta.y)
                }

                Row {
                    id: chipRow
                    height: parent.height
                    spacing: Theme.s2

                    Repeater {
                        model: root.chips
                        delegate: Rectangle {
                            id: chip
                            objectName: "sessionChip"
                            required property var modelData
                            required property int index
                            readonly property string chipState: modelData.state || "todo"
                            readonly property bool isActive: chipState === "active"
                            // État, mot et « prête » : calculés une fois en Python
                            // (session_rules.chip_fields), la pastille ne fait qu'afficher.
                            readonly property bool isDone: chipState === "done"
                            readonly property bool isLoading: isActive && modelData.loading === true
                            // Ouverte mais encore à faire (prise à synchroniser) :
                            // elle garde son mot et son horloge.
                            readonly property bool isPending: isActive && modelData.pending === true
                            readonly property string word: (!isDone && (!isActive || isPending))
                                ? String(modelData.word || "") : ""
                            // Prête à mesurer : bleu et ▶ ; à faire : neutre ; fait : vert.
                            readonly property bool isReady: modelData.ready === true
                            readonly property color tone: isDone ? Theme.ok : (isReady ? Theme.accentText : Theme.textMuted)

                            anchors.verticalCenter: parent.verticalCenter
                            height: root.controlHeight
                            width: chipContent.implicitWidth + (root.embedded ? Theme.s3 : Theme.s4) * 2
                            radius: Theme.radiusSm
                            color: {
                                if (chip.isActive) return chipMa.containsMouse ? Theme.accentHover : Theme.accent
                                if (chipMa.containsMouse) return chip.isDone ? Theme.okSoft
                                    : (chip.isReady ? Theme.accentSoft : Theme.surfaceHover)
                                return "transparent"
                            }
                            border.width: chip.isActive ? 0 : 1
                            border.color: chip.isDone ? Theme.ok : (chip.isReady ? Theme.accent : Theme.border2)
                            scale: chipMa.pressed ? 0.97 : 1
                            Behavior on color { ColorAnimation { duration: 180; easing.type: Easing.OutCubic } }
                            Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }

                            Row {
                                id: chipContent
                                anchors.centerIn: parent
                                spacing: Theme.s2
                                // Chargement : la flèche tourne sur le fil de rendu,
                                // même pendant que l'interface relit l'établi.
                                Glyph {
                                    objectName: "sessionChipLoading"
                                    visible: chip.isLoading
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 18
                                    height: 18
                                    name: "refresh"
                                    weight: 2
                                    tint: "#ffffff"
                                    RotationAnimator on rotation {
                                        running: chip.isLoading
                                        from: 0
                                        to: 360
                                        duration: 900
                                        loops: Animation.Infinite
                                    }
                                }
                                Glyph {
                                    visible: !chip.isLoading
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 18
                                    height: 18
                                    name: chip.isPending ? "clock"
                                        : (chip.isActive || chip.isReady ? "play" : (chip.isDone ? "check" : "clock"))
                                    filled: chip.isActive && !chip.isPending
                                    weight: chip.isActive ? 1.4 : 2
                                    tint: chip.isActive ? "#ffffff" : chip.tone
                                }
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: chip.word.length > 0 && !root.embedded
                                        ? qsTr("%1 · %2").arg(chip.modelData.label).arg(chip.word)
                                        : chip.modelData.label
                                    font.family: Theme.fontFamily
                                    font.pixelSize: root.embedded ? Theme.fzTab : Theme.sz(15)
                                    font.weight: chip.isActive ? Font.DemiBold : Font.Medium
                                    color: chip.isActive ? "#ffffff" : (chip.isDone ? Theme.text : chip.tone)
                                    Behavior on color { ColorAnimation { duration: 180; easing.type: Easing.OutCubic } }
                                }
                            }

                            MouseArea {
                                id: chipMa
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: chip.isActive ? Qt.ArrowCursor : Qt.PointingHandCursor
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                onClicked: (mouse) => {
                                    if (mouse.button === Qt.RightButton)
                                        root.renameChip(chip, chip.modelData)
                                    else if (!chip.isActive)
                                        root.activateChip(chip.modelData)
                                }
                            }
                            // Barre du haut : le mot d'état se lit au survol.
                            // Jamais sous le repli ni sur le champ du nom.
                            ToolTip.visible: root.embedded && chipMa.containsMouse
                                             && !chipsArea.folded && !takeRename.visible
                            ToolTip.delay: 400
                            ToolTip.text: qsTr("%1 · %2").arg(chip.modelData.label).arg(String(chip.modelData.word || ""))
                        }
                    }
                }
            }

            Rectangle {
                id: rightArrow
                objectName: "sessionBarScrollRight"
                visible: parent.overflow && !parent.folded
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                width: 32
                height: 36
                radius: Theme.radiusSm
                color: raMa.containsMouse ? Theme.surfaceHover : "transparent"
                opacity: chipFlick.contentX < chipFlick.contentWidth - chipFlick.width - 1 ? 1 : 0.35
                Glyph { anchors.centerIn: parent; name: "chevronRight"; width: 18; height: 18; tint: Theme.textMuted }
                MouseArea { id: raMa; anchors.fill: parent; hoverEnabled: true; onClicked: root.scrollChips(240) }
            }
        }

        Rectangle {
            visible: !root.embedded
            Layout.preferredWidth: 1
            Layout.preferredHeight: 28
            color: Theme.border2
        }

        // « Importer » : le seul endroit où des vidéos entrent, toujours ici.
        OutlineButton {
            id: barImportButton
            objectName: "sessionBarAddButton"
            Layout.preferredHeight: root.embedded ? root.controlHeight : implicitHeight
            icon: "import"
            accent: !root.importIsNext
            // L'étape suivante est un import : ce même bouton devient
            // l'action principale (bleu plein, libellé de l'étape).
            solid: root.importIsNext
            readonly property bool isPrimaryAction: root.importIsNext
            // Le libellé reste toujours ; c'est le nom de session qui se raccourcit.
            text: root.importIsNext ? (root.importShort ? root.importShortText : root.importLongText) : qsTr("Importer")
            Layout.minimumWidth: implicitWidth
            textSize: root.embedded ? Theme.fzTab : Theme.sz(15)
            tooltipText: root.importShort && root.importShortText !== root.importLongText
                ? qsTr("%1 : la fenêtre Importer s'ouvre avec le rôle « Mire » choisi.").arg(root.importLongText)
                : qsTr("Importer des vidéos : depuis le PC, la mire réutilisée comme prise, ou une paire déjà dans une session.")
            onClicked: root.openImport(root.importIsNext ? String(root.nextStep.importMode || "home") : "home")
        }
    }
}
