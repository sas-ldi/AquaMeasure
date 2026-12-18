import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

Item {
    id: root

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme.s2

        DataSubTabBar {
            id: subNav
            Layout.fillWidth: true
            currentIndex: Data.subTab
            onTabClicked: function(i) { Data.subTab = i }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: Data.subTab

            SessionDataTab { Layout.fillWidth: true; Layout.fillHeight: true }
            FishialLibraryTab { Layout.fillWidth: true; Layout.fillHeight: true }
        }

        // L'état d'un export se lit dans son onglet (ligne d'attente, résultat,
        // dossier) : ici, seulement le message de la page.
        AppLabel {
            objectName: "dataPageStatusLine"
            Layout.fillWidth: true
            visible: text.length > 0
            text: Data.statusText
            color: Theme.textDim
            font.pixelSize: Theme.fzXs
            font.family: Theme.monoFamily
            elide: Text.ElideRight
        }
    }

    Connections {
        target: App
        function onCurrentPageChanged() {
            if (App.currentPage === 5) {
                // Repli de la page Mesure : la prise active, ou la paire
                // synchronisée sans session ; jamais la mire (F9).
                if (Measure.frameCount <= 0)
                    App.loadMeasureFallback()
                // La session d'abord : le registre se relit ensuite sur elle,
                // pas sur la session d'avant.
                Data.loadSessionMetadata()
                Data.refreshAll()
            }
        }
    }
}
