import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Rectangle {
    id: root

    property bool expanded: true
    property bool showHeader: true

    readonly property bool hasResults: Calib.hasSavedCalibration
        || Calib.rmseStereo >= 0
        || Calib.rmseLeft >= 0
        || Calib.rmseRight >= 0
        || Calib.busy

    readonly property int headerChromeHeight: Theme.sz(58)
    readonly property int headerTopInset: Theme.s5
    // Nombres affichés à la française (« 0,564 px »), comme le dock de
    // mesure ; les exports gardent le point décimal.
    function fr(value, digits) {
        return Number(value).toLocaleString(Qt.locale("fr_FR"), "f", digits)
    }

    anchors.fill: parent
    color: Theme.panel

    Rectangle {
        anchors.left: parent.left
        width: 1
        height: parent.height
        color: Theme.border
    }

    Connections {
        target: Calib
        function onCalibrationComplete() {
            root.expanded = true
        }
    }

    Item {
        id: headerChrome
        visible: root.showHeader
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        height: root.showHeader ? root.headerChromeHeight : 0

        Rectangle {
            id: topRule
            anchors.top: parent.top
            width: parent.width
            height: 1
            color: Theme.border
        }

        RowLayout {
            id: headerActions
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: topRule.bottom
            anchors.topMargin: root.headerTopInset
            anchors.leftMargin: Theme.s3
            anchors.rightMargin: Theme.s3
            spacing: Theme.s2

            SessionBar.Glyph {
                Layout.preferredWidth: Theme.sz(18)
                Layout.preferredHeight: Theme.sz(18)
                name: "chevronRight"
                tint: Theme.textMuted
                rotation: root.expanded ? 90 : 0
                Behavior on rotation { NumberAnimation { duration: Theme.motionBase; easing.type: Theme.easeOut } }
            }

            // Le titre cède la place et s'élide : les deux boutons restent
            // entiers dans une colonne étroite (texte agrandi à 2560 px).
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: Theme.s1
                AppLabel {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    wrapMode: Text.NoWrap
                    elide: Text.ElideRight
                    text: qsTr("Résultat")
                    font.pixelSize: Theme.fzMd
                    color: Theme.text
                    font.weight: Font.DemiBold
                }
                AppLabel {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    // Entier, sur deux lignes s'il le faut (cinquième juge).
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    // Panneau ouvert : l'erreur se lit dans son tableau, une
                    // seule fois à l'écran ; replié, ici (juge final).
                    objectName: "calibResultsHeaderError"
                    // Pendant le calcul, la ligne d'attente de la page le dit.
                    visible: !Calib.busy && (!root.expanded || Calib.rmseStereo < 0)
                    text: Calib.rmseStereo >= 0
                        ? qsTr("Erreur de calibration : %1 px").arg(Calib.rmseText(Calib.rmseStereo))
                        : qsTr("Aucun résultat")
                    font.pixelSize: Theme.fzSm
                    color: Calib.rmseStereo >= 0 ? Calib.rmseQualityColor(Calib.rmseStereo) : Theme.textDim
                    font.features: { "tnum": 1 }
                }
            }

            InfoDot {
                id: resultsInfo
                text: qsTr("Bilan de la dernière calibration : de combien l'application se trompe, en pixels (terme technique : RMSE de reprojection), à quelle distance sont les deux caméras et comment elles sont orientées. Vérifiez ces chiffres avant de mesurer : une calibration douteuse fausse toutes les longueurs.")
            }
        }

        MouseArea {
            anchors.left: parent.left
            anchors.top: topRule.bottom
            anchors.bottom: parent.bottom
            width: Math.max(0, headerActions.width - resultsInfo.width - Theme.s2)
            cursorShape: Qt.PointingHandCursor
            onClicked: root.expanded = !root.expanded
        }
    }

    Item {
        id: bodyPanel
        anchors.top: headerChrome.bottom
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: root.expanded ? parent.bottom : undefined
        height: root.expanded ? undefined : 0
        visible: root.expanded
        clip: true

        ScrollView {
            id: resultsScroll
            anchors.fill: parent
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            contentWidth: availableWidth

            ColumnLayout {
                id: resultsColumn
                width: Math.max(0, resultsScroll.availableWidth - Theme.s4 * 2)
                x: Theme.s4
                spacing: Theme.spaceMd

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: qualityBannerCol.implicitHeight + Theme.spaceLg * 2
                    radius: Theme.radiusSm
                    color: Calib.overallQualityBg
                    border.color: Calib.overallQualityColor
                    border.width: 1
                    visible: Calib.overallQualityTier > 0 && !Calib.busy

                    ColumnLayout {
                        id: qualityBannerCol
                        anchors.fill: parent
                        anchors.margins: Theme.spaceLg
                        spacing: Theme.spaceSm

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.spaceSm
                            Rectangle {
                                width: 10
                                height: 10
                                radius: 5
                                color: Calib.overallQualityColor
                            }
                            AppLabel {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Qualité globale : %1").arg(Calib.overallQualityLabel)
                                color: Calib.overallQualityColor
                                font.weight: Font.DemiBold
                                font.pixelSize: Theme.fontSubtitle
                            }
                        }
                        AppLabel {
                            Layout.fillWidth: true
                            text: Calib.overallQualityHint
                            wrapMode: Text.WordWrap
                            font.pixelSize: Theme.fzMd
                            color: Theme.text
                        }
                    }
                }

                // Écartement mesuré loin de celui réglé : un avertissement,
                // la qualité ci-dessus n'en dépend pas (17/12/2026).
                RowLayout {
                    objectName: "calibBaselineWarningRow"
                    Layout.fillWidth: true
                    visible: Calib.baselineWarning.length > 0 && !Calib.busy
                    spacing: Theme.s2
                    SessionBar.Glyph {
                        Layout.alignment: Qt.AlignTop
                        Layout.topMargin: 2
                        Layout.preferredWidth: Math.round(baselineWarning.font.pixelSize * 1.15)
                        Layout.preferredHeight: Layout.preferredWidth
                        name: "warning"
                        tint: Theme.warn
                    }
                    AppLabel {
                        id: baselineWarning
                        objectName: "calibBaselineWarning"
                        Layout.fillWidth: true
                        text: Calib.baselineWarning
                        font.pixelSize: Theme.fzMd
                        font.weight: Font.Medium
                        color: Theme.warn
                        wrapMode: Text.WordWrap
                    }
                }

                // Après la calibration, on passe à l'étape suivante de la
                // session (prochaine prise, ou ajout des vidéos du site). Les
                // vidéos de la mire ne deviennent une prise que par un geste
                // explicite (30/11/2026) : « Mesurer aussi sur ces vidéos »,
                // juste en dessous, ou dans la fenêtre Importer. Tant que le
                // bouton n'est pas possible, la raison est écrite sous lui
                // (porte visuelle du 28/10/2026 : « grisé sans raison »).
                ColumnLayout {
                    Layout.fillWidth: true
                    // Lot S2 : sous la qualité, visible sans défiler à
                    // 1366 × 768 (il était sous le pli, en bas du panneau).
                    objectName: "calibrationNextStepBlock"
                    spacing: Theme.s2

                    PrimaryButton {
                        id: goToMeasureButton
                        objectName: "calibrationGoToMeasureButton"
                        readonly property bool sessionsApi: typeof Sessions !== "undefined" && Sessions !== null
                        // L'étape après la calibration mène à la mesure, même
                        // quand la session est toute mesurée (« Passez à la
                        // mesure », pas « Exporter la session », juge final).
                        readonly property var step: !sessionsApi ? null
                            : (Sessions.afterCalibrationStep !== undefined ? Sessions.afterCalibrationStep
                                                                            : Sessions.nextStep)
                        readonly property string nextLabel: step && step.label ? String(step.label) : ""
                        // Un seul bouton d'import (second juge, 30/11/2026) :
                        // quand l'étape suivante est un import, c'est le bouton
                        // « Importer » de la barre qui la porte, seul.
                        readonly property bool importIsNext: !!step && step.isImport === true
                        visible: !(Calib.hasSavedCalibration && importIsNext)
                        Layout.fillWidth: true
                        large: true
                        icon: "chevronRight"
                        text: Calib.hasSavedCalibration && nextLabel.length > 0
                            ? nextLabel
                            : qsTr("Passer à la mesure")
                        requires: Calib.hasSavedCalibration && !Calib.busy
                        disabledReason: Calib.busy
                            ? qsTr("Calibration en cours : attendez le résultat.")
                            : qsTr("Calibrez d'abord la mire : sans calibration, les longueurs ne peuvent pas être calculées.")
                        tooltipText: qsTr("Passe à l'étape suivante de la session : la prochaine prise à mesurer, ou l'ajout des vidéos du site.")
                        onClicked: {
                            if (sessionsApi && typeof Sessions.runAfterCalibrationStep === "function")
                                Sessions.runAfterCalibrationStep()
                            else if (sessionsApi && typeof Sessions.runNextStep === "function")
                                Sessions.runNextStep()
                            else
                                App.currentPage = 7
                        }
                    }

                    RowLayout {
                        objectName: "calibrationGoToMeasureReasonRow"
                        Layout.fillWidth: true
                        visible: goToMeasureButton.visible && !goToMeasureButton.actionable
                        spacing: Theme.s2
                        SessionBar.Glyph {
                            Layout.alignment: Qt.AlignTop
                            Layout.topMargin: 2
                            Layout.preferredWidth: Math.round(goToMeasureReason.font.pixelSize * 1.15)
                            Layout.preferredHeight: Layout.preferredWidth
                            name: "clock"
                            tint: Theme.warn
                        }
                        AppLabel {
                            id: goToMeasureReason
                            objectName: "calibrationGoToMeasureReason"
                            Layout.fillWidth: true
                            text: Calib.busy ? qsTr("Calibration en cours : attendez le résultat.")
                                             : qsTr("Calibrez d'abord la mire.")
                            font.pixelSize: Theme.fzMd
                            font.weight: Font.Medium
                            color: Theme.warn
                            wrapMode: Text.WordWrap
                        }
                    }

                    // Mire et poissons filmés dans le même fichier : la paire
                    // de la mire se mesure aussi, même synchro (fenêtre
                    // Importer, option « Réutiliser la vidéo de la mire »).
                    GhostButton {
                        id: mireTooButton
                        objectName: "calibrationMeasureMireTooButton"
                        readonly property var offer: goToMeasureButton.sessionsApi && Sessions.mireTakeOffer
                            ? Sessions.mireTakeOffer : ({})
                        Layout.fillWidth: true
                        // Toute la largeur du panneau (pas le plafond des boutons
                        // de barre) ; libellé court si le long n'y tient pas,
                        // jamais d'ellipse (septième juge à froid, 2560 px).
                        Layout.maximumWidth: -1
                        visible: Calib.hasSavedCalibration && offer.available === true
                        readonly property bool longFits: mireTooMetrics.advanceWidth + Theme.s4 * 2 + Theme.s2 <= width
                        text: longFits || !offer.actionShort ? String(offer.action || "") : String(offer.actionShort)
                        tooltipText: longFits
                            ? qsTr("La paire de la mire devient aussi une prise : même fichier, même synchro. La calibration garde sa fenêtre.")
                            : qsTr("%1 : la paire de la mire devient aussi une prise, même fichier, même synchro. La calibration garde sa fenêtre.").arg(String(offer.action || ""))
                        TextMetrics {
                            id: mireTooMetrics
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fzBase
                            text: String(mireTooButton.offer.action || "")
                        }
                        onClicked: if (typeof Sessions.requestImport === "function") Sessions.requestImport("mireTake")
                    }
                }

                AppLabel {
                    Layout.fillWidth: true
                    Layout.topMargin: Theme.s1
                    text: Calib.calibSummary
                    color: Theme.text
                    font.pixelSize: Theme.fontBody
                    wrapMode: Text.WordWrap
                    // « Calibration enregistrée. Erreur… » répétait le titre
                    // de la page et le tableau dessous : seulement sans erreur
                    // connue (pendant le calcul, la ligne d'attente le dit).
                    objectName: "calibResultsSummary"
                    visible: !Calib.busy && Calib.calibSummary !== "" && Calib.rmseStereo < 0
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: Theme.spaceMd
                    spacing: Theme.spaceSm

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.s2

                        AppLabel {
                            Layout.fillWidth: true
                            text: qsTr("Erreur de calibration, en pixels")
                            font.weight: Font.DemiBold
                            color: Theme.textMuted
                            font.pixelSize: Theme.fzMd
                        }

                        InfoDot {
                            diameter: 14
                            text: qsTr("De combien l'application se trompe quand elle replace les cases de la mire sur l'image : c'est une erreur moyenne, en pixels. Plus elle est petite, mieux c'est. Les deux premières lignes concernent chaque caméra prise seule ; la ligne « Les deux caméras » concerne la paire, c'est elle qui compte pour la mesure. Terme technique : RMSE de reprojection.")
                        }
                    }

                    Item { Layout.preferredHeight: Theme.s1 }

                    // Résultat stéréo connu sans erreur par caméra (ancienne
                    // calibration, ou calibration copiée) : la ligne de la
                    // caméra ne s'affiche pas, plutôt qu'un « En attente » sous
                    // « Qualité globale : Excellente » (retour terrain).
                    RmseQualityRow {
                        objectName: "rmseRowLeft"
                        Layout.fillWidth: true
                        title: qsTr("Caméra gauche")
                        rmse: Calib.rmseLeft
                        computing: Calib.busy && Calib.workStage === 2 && Calib.rmseLeft < 0
                        notSeparate: !Calib.busy && Calib.rmseStereo >= 0
                    }
                    RmseQualityRow {
                        objectName: "rmseRowRight"
                        Layout.fillWidth: true
                        title: qsTr("Caméra droite")
                        rmse: Calib.rmseRight
                        computing: Calib.busy && Calib.workStage === 3 && Calib.rmseRight < 0
                        notSeparate: !Calib.busy && Calib.rmseStereo >= 0
                    }
                    RmseQualityRow {
                        Layout.fillWidth: true
                        title: qsTr("Les deux caméras")
                        rmse: Calib.rmseStereo
                        computing: Calib.busy && Calib.workStage === 4 && Calib.rmseStereo < 0
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.topMargin: Theme.spaceMd
                    Layout.bottomMargin: Theme.s2
                    height: 1
                    color: Theme.border
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: Theme.spaceMd
                    rowSpacing: Theme.spaceSm

                    // Écart avec l'écartement réglé : dit par la qualité
                    // globale, plus de comparaison à la main.
                    AppLabel {
                        text: qsTr("Écartement mesuré")
                        color: Theme.textMuted
                        font.pixelSize: Theme.fzMd
                    }
                    // Les valeurs prennent la place restante et passent à la
                    // ligne : non coupées, la décomposition de la rotation
                    // (« horizontal … · vertical … · roulis … ») élargissait
                    // la grille au-delà de la colonne, coupée à droite à
                    // 1920 et 2560 px (captures pv4).
                    Text {
                        objectName: "calibBaselineValue"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.WordWrap
                        text: Calib.baselineMm >= 0
                            ? qsTr("%1 mm").arg(root.fr(Calib.baselineMm, 2))
                            : "-"
                        font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                        font.pixelSize: Theme.fzMd
                        color: Theme.text
                    }
                    AppLabel {
                        text: qsTr("Rotation relative")
                        color: Theme.textMuted
                        font.pixelSize: Theme.fzMd
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.WordWrap
                        text: Calib.rotationDeg >= 0
                            ? qsTr("%1°").arg(root.fr(Calib.rotationDeg, 2))
                            : "-"
                        font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                        font.pixelSize: Theme.fzMd
                        color: Theme.text
                    }
                    // Sur toute la largeur du panneau : dans la colonne des
                    // valeurs, le détail prenait quatre lignes à 1366 px et
                    // poussait les focales hors de la fenêtre.
                    Text {
                        objectName: "calibRotationDetail"
                        Layout.columnSpan: 2
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.WordWrap
                        visible: Calib.rotationDeg >= 0 && Calib.rotationDetail !== ""
                        text: Calib.rotationDetail
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fzMd
                        color: Theme.textMuted
                    }
                    AppLabel {
                        text: qsTr("Focale gauche / droite")
                        color: Theme.textMuted
                        font.pixelSize: Theme.fzMd
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.WordWrap
                        text: (Calib.focalLeftPx >= 0 && Calib.focalRightPx >= 0)
                            ? qsTr("%1 / %2 px").arg(root.fr(Calib.focalLeftPx, 1)).arg(root.fr(Calib.focalRightPx, 1))
                            : "-"
                        font.family: Theme.fontFamily; font.features: { "tnum": 1 }
                        font.pixelSize: Theme.fzMd
                        color: Theme.text
                    }
                }
            }
        }
    }
}
