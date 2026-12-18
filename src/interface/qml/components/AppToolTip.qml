import QtQuick
import QtQuick.Controls
import AquaMeasure

// La bulle d'aide de toute l'application, une règle et un dessin : fond des
// menus (`Theme.elevated`), filet `Theme.border2`, coins du thème, texte du
// thème ; posée SOUS l'élément décrit, centrée sur lui (au-dessus seulement
// quand la fenêtre manque de place dessous : la bulle se retourne d'elle-même,
// et ses marges la gardent entière dans la fenêtre) ; jamais plus large que
// `maxWidth`, le texte passe à la ligne.
//
// Deux emplois, même bulle :
//   - une bulle déclarée : `AppToolTip { text: …; visible: … }` ;
//   - les bulles attachées (`ToolTip.text:` sur un élément) : Main.qml habille
//     une fois la bulle partagée de Qt avec `dress(ToolTip.toolTip, élément)`.
ToolTip {
    id: tip
    objectName: "appToolTip"

    readonly property int maxWidth: Theme.sz(420)
    readonly property int gap: Theme.s1

    function placeX(t) {
        return t.parent ? Math.round((t.parent.width - t.width) / 2) : 0
    }
    function placeY(t) {
        return t.parent ? t.parent.height + tip.gap : 0
    }
    function fitWidth(t) {
        return Math.min(t.implicitWidth, tip.maxWidth)
    }
    // Même dessin pour une autre bulle (la bulle partagée des `ToolTip.text:`) ;
    // `holder` : un élément de la scène qui porte le fond avant qu'elle ne le prenne.
    function dress(other, holder) {
        other.background = backdrop.createObject(holder)
        other.padding = tip.padding
        other.leftPadding = tip.leftPadding
        other.rightPadding = tip.rightPadding
        other.margins = tip.margins
        other.width = Qt.binding(function() { return tip.fitWidth(other) })
        other.x = Qt.binding(function() { return tip.placeX(other) })
        other.y = Qt.binding(function() { return tip.placeY(other) })
    }

    x: tip.placeX(tip)
    y: tip.placeY(tip)
    width: tip.fitWidth(tip)
    padding: Theme.s2
    leftPadding: Theme.s3
    rightPadding: Theme.s3
    margins: Theme.s2
    background: Loader { sourceComponent: backdrop }

    Component {
        id: backdrop
        Rectangle {
            color: Theme.elevated
            radius: Theme.radiusSm
            border.color: Theme.border2
            border.width: 1
        }
    }
}
