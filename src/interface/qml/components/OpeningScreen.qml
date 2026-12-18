import QtQuick
import QtQuick.Layouts
import AquaMeasure

// Le chargement d'une page, le même par tous les chemins (onglet, bouton
// d'étape, pastille de prise, poisson du Bilan) : fond uni, logo centré, la
// ligne d'attente commune (R-ATTENTE) et une seule phrase (« Ouverture de la
// prise 2 · 08:52 »). Il couvre toute la page : aucun écran intermédiaire.
Rectangle {
    id: root
    // Ce qui s'ouvre, en mots.
    property string text: ""
    color: Theme.bg

    // Rien de ce qui est dessous ne reçoit de clic pendant le chargement.
    MouseArea {
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.AllButtons
        onWheel: (wheel) => { wheel.accepted = true }
    }

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(Theme.sz(360), parent.width - Theme.s6 * 2)
        spacing: Theme.s5

        Image {
            objectName: "openingLogo"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredHeight: Theme.sz(64)
            Layout.preferredWidth: Theme.sz(64) * (sourceSize.width / Math.max(1, sourceSize.height))
            visible: status === Image.Ready
            source: typeof AppLogoUrl !== "undefined" ? AppLogoUrl : ""
            fillMode: Image.PreserveAspectFit
            smooth: true
            mipmap: true
        }
        ProgressLine {
            Layout.fillWidth: true
            text: root.text
        }
    }
}
