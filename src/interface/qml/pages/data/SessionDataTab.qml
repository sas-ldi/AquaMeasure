import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AquaMeasure

// Lot S : Données est l'écran d'export. Le registre éditable vit dans Mesure,
// le bilan dans Sessions ; ici, quatre cartes et un bouton, dans une colonne
// de largeur plafonnée (pas de grand vide à 2560 px).
Item {
    id: root

    DataExportTab {
        objectName: "dataExportTab"
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(root.width, Theme.sz(960))
    }
}
