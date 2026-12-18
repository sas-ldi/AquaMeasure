import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Popup {
    id: dlg
    parent: Overlay.overlay
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    padding: Theme.spaceLg
    // En proportion de la fenêtre principale, entre un minimum et un maximum.
    readonly property real hostWidth: Overlay.overlay ? Overlay.overlay.width : Theme.sz(520)
    width: Math.min(hostWidth - Theme.spaceXl * 2,
                    Math.max(Theme.sz(440), Math.min(Theme.sz(600), Math.round(hostWidth * 0.3))))

    onAboutToShow: {
        const o = Overlay.overlay
        if (!o)
            return
        x = Math.round(Math.max(0, (o.width - width) / 2))
        y = Math.round(Math.max(0, (o.height - implicitHeight) / 2))
    }

    property bool blocked: Calib.busy
    // Les cases se lisent comme le libellé de la mire (« 7 × 5 ») : tenue en
    // paysage, le grand côté en largeur. Le sens saisi n'a pas d'importance.
    readonly property bool xIsWide: Settings.charucoSquaresX >= Settings.charucoSquaresY
    readonly property int wideSquares: Math.max(Settings.charucoSquaresX, Settings.charucoSquaresY)
    readonly property int narrowSquares: Math.min(Settings.charucoSquaresX, Settings.charucoSquaresY)

    background: Rectangle {
        radius: Theme.radiusMd
        color: Theme.surface
        border.color: Theme.border
        border.width: 1
    }

    contentItem: ColumnLayout {
        width: parent.width
        spacing: Theme.spaceMd

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceSm
            AppLabel {
                text: qsTr("Réglages de la mire")
                font.pixelSize: Theme.fontTitle
                font.weight: Font.DemiBold
            }
            InfoDot {
                text: qsTr("La mire est la planche à damier imprimée que l'on filme pour calibrer. Terme technique : mire ChArUco (damier et marqueurs ArUco).")
            }
            Item { Layout.fillWidth: true }
            // Croix dessinée : le caractère « ✕ » sortait en carré vide
            // (absent de la police), même geste que les réglages de calibration.
            Button {
                id: charucoCloseIcon
                objectName: "charucoSettingsCloseIcon"
                implicitWidth: 32
                implicitHeight: 32
                padding: 8
                enabled: !blocked
                Accessible.name: qsTr("Fermer les réglages de la mire")
                contentItem: WorkspaceIcon { name: "close"; tint: Theme.textMuted }
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: charucoCloseIcon.hovered ? Theme.surfaceHover : Theme.panel2
                    border.color: charucoCloseIcon.activeFocus ? Theme.accent : Theme.border2
                }
                onClicked: dlg.close()
            }
        }

        AppLabel {
            Layout.fillWidth: true
            muted: true
            wrapMode: Text.WordWrap
            font.pixelSize: Theme.fontCaption
            text: qsTr("Choisissez la mire filmée. Le sens n'a pas d'importance : l'application reconnaît la mire tenue en long ou en large.")
        }

        // Choix principal sur toute la largeur : les libellés des mires
        // (« Grande mire 84 cm · 20 × 7 cases ») ne tiennent pas dans une colonne.
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceXs

            AppLabel {
                text: qsTr("Mire")
                Layout.fillWidth: true
            }
            AppComboBox {
                id: presetBox
                objectName: "charucoPresetBox"
                // Dernier choix = réglages saisis à la main.
                readonly property var ids: Settings.charucoPresets.map(p => p.id).concat([""])
                Layout.fillWidth: true
                model: Settings.charucoPresets.map(p => p.label).concat([qsTr("Personnalisée")])
                currentIndex: ids.indexOf(Settings.charucoPresetId)
                enabled: !blocked
                onActivated: Settings.applyCharucoPreset(ids[currentIndex])
            }
        }

        GridLayout {
            Layout.fillWidth: true
            columns: 2
            columnSpacing: Theme.spaceLg
            rowSpacing: Theme.spaceMd

            AppLabel {
                text: qsTr("Cases en largeur")
                Layout.fillWidth: true
                verticalAlignment: Text.AlignVCenter
            }
            AppSpinBox {
                objectName: "charucoSquaresXBox"
                Layout.preferredWidth: 148
                Layout.alignment: Qt.AlignRight
                from: dlg.narrowSquares
                to: 40
                value: dlg.wideSquares
                enabled: !blocked
                onValueModified: dlg.xIsWide ? Settings.charucoSquaresX = value : Settings.charucoSquaresY = value
            }

            AppLabel {
                text: qsTr("Cases en hauteur")
                Layout.fillWidth: true
                verticalAlignment: Text.AlignVCenter
            }
            AppSpinBox {
                objectName: "charucoSquaresYBox"
                Layout.preferredWidth: 148
                Layout.alignment: Qt.AlignRight
                from: 3
                to: dlg.wideSquares
                value: dlg.narrowSquares
                enabled: !blocked
                onValueModified: dlg.xIsWide ? Settings.charucoSquaresY = value : Settings.charucoSquaresX = value
            }

            AppLabel {
                text: qsTr("Case (mm)")
                Layout.fillWidth: true
                verticalAlignment: Text.AlignVCenter
            }
            AppSpinBox {
                Layout.preferredWidth: 148
                Layout.alignment: Qt.AlignRight
                from: 1
                to: 10000
                value: Math.round(Settings.charucoSquareLengthMm * 10)
                enabled: !blocked
                textFromValue: tenthsText
                valueFromText: tenthsValue
                onValueModified: Settings.charucoSquareLengthMm = value / 10
            }

            AppLabel {
                text: qsTr("Marqueur (mm)")
                Layout.fillWidth: true
                verticalAlignment: Text.AlignVCenter
            }
            AppSpinBox {
                Layout.preferredWidth: 148
                Layout.alignment: Qt.AlignRight
                from: 1
                to: 10000
                value: Math.round(Settings.charucoMarkerLengthMm * 10)
                enabled: !blocked
                textFromValue: tenthsText
                valueFromText: tenthsValue
                onValueModified: Settings.charucoMarkerLengthMm = value / 10
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.s2
                AppLabel {
                    text: qsTr("Famille de marqueurs")
                    verticalAlignment: Text.AlignVCenter
                }
                InfoDot {
                    diameter: 14
                    text: qsTr("Le type de petits motifs imprimés dans les cases, écrit sur le fichier de la mire (par exemple DICT_5X5_100). Terme technique : dictionnaire ArUco.")
                }
                Item { Layout.fillWidth: true }
            }
            AppComboBox {
                // « DICT_5X5_100 » en entier (il était coupé à 148 px).
                Layout.preferredWidth: 188
                Layout.alignment: Qt.AlignRight
                Layout.fillWidth: false
                model: Settings.arucoDictNames
                currentIndex: Math.max(0, model.indexOf(Settings.charucoDictName))
                enabled: !blocked
                onActivated: Settings.charucoDictName = model[currentIndex]
            }
        }

        AppLabel {
            Layout.fillWidth: true
            muted: true
            wrapMode: Text.WordWrap
            font.pixelSize: Theme.fontCaption
            visible: Settings.charucoMarkerLengthMm >= Settings.charucoSquareLengthMm
            text: qsTr("Le marqueur doit être plus petit que la case.")
            color: Theme.warning
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: Theme.spaceSm
            spacing: Theme.spaceSm

            // Chaque réglage s'enregistre dès qu'il change : la croix ferme.
            AppButton {
                text: qsTr("Défauts")
                enabled: !blocked
                onClicked: Settings.resetCharucoToDefaults()
            }
            Item { Layout.fillWidth: true }
        }
    }
}
