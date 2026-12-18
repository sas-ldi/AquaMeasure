import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Quelle IA travaille sur ce poste (lot H1, refait au lot U) : trois lignes
// libellé / valeur, lues sans survol, le détail dans l'infobulle.
// « Détection », « Espèces », « Références apprises ». Affichées une seule
// fois, dans la fiche quand aucun poisson n'est choisi. Une valeur ne prend
// la couleur d'alerte que si le moteur est indisponible.
Item {
    id: root
    objectName: "aiStatusLine"
    implicitWidth: rows.implicitWidth
    implicitHeight: rows.implicitHeight

    readonly property bool hasDetectors: typeof Detectors !== "undefined" && Detectors !== null
    readonly property bool detectorReady: root.hasDetectors && Detectors.ready
    // Nom court lu à l'écran, nom complet du catalogue en infobulle.
    readonly property string detectorName: !root.hasDetectors ? ""
        : (Detectors.activeShortLabel !== undefined && Detectors.activeShortLabel.length > 0
           ? Detectors.activeShortLabel : Detectors.activeLabel)
    readonly property string detectorReasonDetail: root.hasDetectors
        && Detectors.activeReasonDetail !== undefined ? Detectors.activeReasonDetail : ""
    readonly property string detectorLabel: !root.hasDetectors
        ? qsTr("à la main")
        : root.detectorReady
        ? root.detectorName
        : qsTr("%1, indisponible").arg(root.detectorName)
    readonly property string detectorTip: {
        if (!root.hasDetectors)
            return qsTr("Détecteur de poissons : indisponible. Tracez les cadres à la main.")
        if (root.detectorReady)
            return qsTr("Détecteur de poissons : %1, prêt. Il trace les cadres des poissons.")
                .arg(Detectors.activeLabel)
        let tip = qsTr("Détecteur de poissons : %1, indisponible (%2). Tracez les cadres à la main.")
            .arg(Detectors.activeLabel).arg(Detectors.activeReason)
        if (root.detectorReasonDetail.length > 0 && root.detectorReasonDetail !== Detectors.activeReason)
            tip += "\n" + qsTr("Pour l'expert : %1").arg(root.detectorReasonDetail)
        return tip
    }

    readonly property string fishialState: typeof Fish !== "undefined" ? Fish.fishialState : "idle"
    readonly property string speciesLabel: {
        if (root.fishialState === "ready")
            return Fish.fishialVersion.length > 0 ? qsTr("Fishial %1").arg(Fish.fishialVersion)
                                                  : qsTr("Fishial")
        if (root.fishialState === "absent")
            return qsTr("non installé")
        // Un composant du moteur manque : à installer, pas en panne.
        if (root.fishialState === "missing")
            return qsTr("composants à installer")
        if (root.fishialState === "error")
            return qsTr("en panne")
        return qsTr("en préparation…")
    }
    readonly property string speciesTip: {
        if (root.fishialState === "ready")
            return qsTr("Modèle d'espèces Fishial %1, prêt%2. Il propose l'espèce de chaque poisson choisi.")
                .arg(Fish.fishialVersion)
                .arg(Fish.fishialDevice.length > 0 ? qsTr(", sur le %1").arg(Fish.fishialDevice) : "")
        if (root.fishialState === "absent")
            return qsTr("Modèle d'espèces Fishial non installé : aucune espèce n'est proposée, tout le reste marche.")
        if (root.fishialState === "missing")
            return qsTr("Modèle d'espèces Fishial présent, mais il manque des composants sur ce PC (%1) : à installer pour que l'espèce soit proposée. Tout le reste marche.").arg(Fish.fishialReason)
        if (root.fishialState === "error")
            return qsTr("Modèle d'espèces Fishial en panne (%1) : aucune espèce n'est proposée.").arg(Fish.fishialReason)
        return qsTr("Modèle d'espèces Fishial en préparation : il charge en arrière-plan.")
    }

    // Bibliothèque apprise : zéro quand la page n'a pas `Data` (bilan ouvert
    // sur un banc sans contrôleur de données).
    readonly property bool hasLibrary: typeof Data !== "undefined" && Data !== null
        && Data.fishialLibraryReferences !== undefined
    readonly property int libraryReferences: root.hasLibrary ? Data.fishialLibraryReferences : 0
    readonly property int librarySpecies: root.hasLibrary ? Data.fishialLibrarySpecies : 0
    readonly property string libraryLabel: String(root.libraryReferences)
    readonly property string libraryTip: qsTr("Images de poissons validées et apprises sur ce poste : %1. Elles aident à proposer l'espèce ; %2 en ont assez pour être proposées (%3 images validées minimum par espèce).")
        .arg(root.libraryReferences)
        .arg(Theme.plural(root.librarySpecies, qsTr("espèce"), qsTr("espèces")))
        .arg(root.hasLibrary ? Data.fishialMinRefs : 0)

    readonly property bool speciesDown: root.fishialState === "absent"
        || root.fishialState === "missing" || root.fishialState === "error"

    // Un clic sur la ligne du détecteur ouvre la liste des modèles (tiroir
    // de Mesure), là où l'hôte branche ce signal.
    property bool detectorClickable: false
    signal detectorClicked()

    component StatusRow: Item {
        id: line
        property string name: ""
        property string value: ""
        property bool alert: false
        property string tip: ""
        property bool clickable: false
        // Libellé et valeur d'un seul tenant, pour les lecteurs d'écran.
        readonly property string label: qsTr("%1 : %2").arg(line.name).arg(line.value)
        signal clicked()
        // La valeur passe sous le libellé quand les deux ne tiennent pas
        // côte à côte : rien n'est coupé.
        readonly property bool stacked: nameText.implicitWidth + valueText.implicitWidth + Theme.s2 > line.width
        Layout.fillWidth: true
        implicitWidth: nameText.implicitWidth + valueText.implicitWidth + Theme.s2
        implicitHeight: Math.max(Theme.controlSmallH, grid.implicitHeight + Theme.s1)
        Accessible.role: line.clickable ? Accessible.Button : Accessible.StaticText
        Accessible.name: line.label
        Accessible.description: line.tip
        HoverHandler { id: lineHover }
        TapHandler {
            enabled: line.clickable
            cursorShape: Qt.PointingHandCursor
            onTapped: line.clicked()
        }
        GridLayout {
            id: grid
            width: parent.width
            anchors.verticalCenter: parent.verticalCenter
            columns: line.stacked ? 1 : 2
            columnSpacing: Theme.s2
            rowSpacing: 0
            Text {
                id: nameText
                Layout.fillWidth: true
                text: line.name
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                color: Theme.textMuted
            }
            Text {
                id: valueText
                objectName: "aiPillText"
                Layout.fillWidth: line.stacked
                Layout.minimumWidth: 0
                text: line.value
                wrapMode: line.stacked ? Text.WordWrap : Text.NoWrap
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fzMd
                font.features: { "tnum": 1 }
                color: line.alert ? Theme.warn : Theme.text
            }
        }
        ToolTip.visible: lineHover.hovered && line.tip.length > 0
        ToolTip.delay: 300
        ToolTip.text: line.tip
    }

    ColumnLayout {
        id: rows
        width: root.width
        spacing: 0
        StatusRow {
            objectName: "aiDetectorPill"
            name: qsTr("Détection")
            value: root.detectorLabel
            alert: root.hasDetectors && !root.detectorReady
            tip: root.detectorClickable
                ? root.detectorTip + "\n" + qsTr("Cliquez pour changer de modèle.")
                : root.detectorTip
            clickable: root.detectorClickable
            onClicked: root.detectorClicked()
        }
        StatusRow {
            objectName: "aiSpeciesPill"
            name: qsTr("Espèces")
            value: root.speciesLabel
            alert: root.speciesDown
            tip: root.speciesTip
        }
        StatusRow {
            objectName: "aiLibraryPill"
            name: qsTr("Références apprises")
            value: root.libraryLabel
            tip: root.libraryTip
        }
    }
}
