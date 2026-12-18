import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Les quatre paquets d'export d'une session (lot X, D19), en choix lisibles :
// une icône sobre, un libellé court, et ce que contient le paquet dans une
// bulle. Lié à `ProTools.sessionExportFormat` (« csv », « coco », « tracking »,
// « grazing »). Le même composant sert Données > Session et « Exporter ces
// sessions » (page Sessions) : un choix ajouté ici apparaît aux deux endroits.
GridLayout {
    id: choices
    objectName: "trainingExportChoices"
    // Lot S : `cards` (écran Données) : quatre cartes, deux par rangée, le
    // nom du paquet et ce qu'il contient en une phrase. Sinon une liste d'une
    // colonne (fenêtre « Exporter ces sessions »).
    property bool cards: false
    columns: choices.cards && choices.width >= Theme.sz(640) ? 2 : 1
    // Fenêtre étroite : la liste compacte d'une colonne, pour que le bouton
    // d'export reste à l'écran.
    readonly property bool cardLook: choices.cards && choices.columns === 2
    rowSpacing: choices.cardLook ? Theme.s3 : Theme.s1
    columnSpacing: Theme.s3
    property bool enabledChoices: true

    readonly property var formats: [
        {
            id: "csv",
            label: qsTr("Tableaux (CSV)"),
            sub: qsTr("Une ligne par poisson, les événements et les comptages, pour Excel ou R."),
            icon: "M4 5h16v14H4zM4 10h16M4 14.5h16M10 5v14",
            tip: ""
        },
        {
            id: "coco",
            label: qsTr("Détection (YOLO / COCO)"),
            sub: qsTr("Les images des poissons et leurs cadres, pour réentraîner la détection."),
            icon: "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8.5 12c2-3 5-3 7 0-2 3-5 3-7 0z",
            tip: qsTr("Les images des poissons et leurs cadres, les espèces validées comme classes, découpées en entraînement, validation et test. Pour l'expert : formats COCO et YOLO, avec data.yaml pour réentraîner le détecteur YOLO.")
        },
        {
            id: "tracking",
            label: qsTr("Suivi et comportements"),
            sub: qsTr("Les pistes image par image et les événements datés, pour réentraîner le suivi."),
            icon: "M4 18c3-1 4-9 8-9s5 6 8-4M4 18h.01M12 9h.01M20 5h.01",
            tip: qsTr("Les pistes image par image et les événements datés, y compris ceux posés sur la fiche d'un poisson. Une piste n'est jamais coupée entre deux sous-ensembles. Pour l'expert : formats COCO-VID et MOTChallenge.")
        },
        {
            id: "grazing",
            label: qsTr("Jeu broutage"),
            sub: qsTr("Chaque broutage ou bouchée sur la piste de son poisson, pour entraîner sa détection."),
            icon: "M6 20c1-5-1-9 1-14M12 20c-1-6 2-10 0-16M18 20c1-4-1-7 1-11",
            tip: qsTr("Chaque broutage, bouchée ou type personnalisé sur la piste de son poisson, autant d'extraits sans événement, les images et un LISEZ-MOI. Ce qui n'a pas de piste est listé à part. Pour l'expert : segments.jsonl, COCO-VID et MOTChallenge.")
        }
    ]

    function description(formatId) {
        for (let i = 0; i < formats.length; ++i)
            if (formats[i].id === formatId)
                return formats[i].tip
        return ""
    }

    Repeater {
        model: choices.formats
        delegate: Rectangle {
            id: choice
            objectName: "exportChoice_" + modelData.id
            required property var modelData
            readonly property bool current: typeof ProTools !== "undefined"
                && ProTools.sessionExportFormat === choice.modelData.id
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            // Deux cartes d'une rangée : même largeur, même hauteur.
            Layout.preferredWidth: 1
            Layout.fillHeight: choices.cardLook
            implicitHeight: Math.max(Theme.sz(44), choiceRow.implicitHeight
                + (choices.cardLook ? Theme.s3 : Theme.s1) * 2)
            radius: Theme.radiusSm
            color: choice.current ? Theme.accentSoft : (choiceMa.containsMouse ? Theme.surfaceHover : "transparent")
            border.width: 1
            border.color: choice.current ? Theme.accent : Theme.border2
            opacity: choices.enabledChoices ? 1 : 0.6
            Accessible.role: Accessible.RadioButton
            Accessible.name: choice.modelData.label
            Accessible.checked: choice.current
            Behavior on color { ColorAnimation { duration: 120; easing.type: Easing.OutCubic } }

            RowLayout {
                id: choiceRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: Theme.s3
                anchors.rightMargin: Theme.s2
                spacing: Theme.s3
                // Pastille de choix (un seul paquet à la fois).
                Rectangle {
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                    radius: 8
                    color: "transparent"
                    border.width: 2
                    border.color: choice.current ? Theme.accentText : Theme.textDim
                    Rectangle {
                        anchors.centerIn: parent
                        width: 8
                        height: 8
                        radius: 4
                        visible: choice.current
                        color: Theme.accentText
                    }
                }
                Image {
                    Layout.preferredWidth: 20
                    Layout.preferredHeight: 20
                    sourceSize.width: 40
                    sourceSize.height: 40
                    source: "data:image/svg+xml," + encodeURIComponent(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="'
                        + choice.modelData.icon + '" fill="none" stroke="'
                        + (choice.current ? Theme.accentText : Theme.textMuted)
                        + '" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>')
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: Theme.s1
                    Text {
                        objectName: "exportChoiceLabel"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: choice.modelData.label
                        wrapMode: Text.WordWrap
                        font.family: Theme.fontFamily
                        font.pixelSize: choices.cardLook ? Theme.fzLg : Theme.fzMd
                        font.weight: choice.current || choices.cardLook ? Font.DemiBold : Font.Normal
                        color: Theme.text
                    }
                    Text {
                        objectName: "exportChoiceSub"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        visible: choices.cardLook
                        text: choice.modelData.sub
                        wrapMode: Text.WordWrap
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzSm
                        color: Theme.textMuted
                    }
                }
                InfoDot {
                    Layout.alignment: Qt.AlignVCenter
                    text: choice.modelData.tip
                }
            }
            MouseArea {
                id: choiceMa
                anchors.fill: parent
                anchors.rightMargin: Theme.s6
                hoverEnabled: true
                enabled: choices.enabledChoices
                cursorShape: Qt.PointingHandCursor
                onClicked: if (typeof ProTools !== "undefined") ProTools.sessionExportFormat = choice.modelData.id
            }
        }
    }
}
