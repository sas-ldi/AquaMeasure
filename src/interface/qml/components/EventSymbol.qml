import QtQuick
import AquaMeasure

// Pastille d'un type d'événement : le SEUL endroit qui dessine un type.
// Image, fiche, registre, frise, Bilan et Préférences passent tous par ici.
//
// Une pastille ronde à la couleur du type, un pictogramme blanc, un léger
// contour sombre (lisible sur l'eau claire comme sur les panneaux). `icon`
// vient du catalogue (annotations/src/annodb/event_types.py, ICONS) : un nom
// de pictogramme intégré ou l'adresse « file: » d'une image importée. Un type
// sans `icon` retombe sur la forme de son ancien caractère (`symbol`).
// « suivi » n'est pas un type : c'est le repère de la piste liée, sans pastille.
Item {
    id: sym
    property string icon: ""
    property string symbol: ""
    property color tint: Theme.accentText
    implicitWidth: 16
    implicitHeight: 16

    // Anciens caractères du catalogue (GLYPH_ICONS côté Python).
    readonly property var glyphNames: ({
        "●": "circle", "◆": "diamond", "■": "square", "▲": "triangle",
        "★": "star", "✚": "cross", "▼": "triangle_down", "◐": "half",
        "❋": "spark", "⬢": "hexagon", "suivi": "suivi"
    })

    // Dessins dans une vue 24 × 24. W = blanc du pictogramme, T = couleur du type.
    readonly property string _mini: ' transform="translate(12 12) scale(.6) translate(-12 -12)"'
    readonly property var shapes: ({
        "bite": '<g transform="translate(12 12) scale(1.14) translate(-11.6 -12)">'
            + '<path fill="W" d="M12.9 12 17.1 9.1A5.1 5.1 0 0 0 8.6 9.3L5.2 7.6V16.4L8.6 14.7A5.1 5.1 0 0 0 17.1 14.9Z"/>'
            + '<circle cx="13.1" cy="9.6" r="1" fill="T"/></g>',
        "graze": '<path fill="W" d="M6.7 17.3C6.2 10.5 10.2 6.5 17.3 6.7 17.8 13.5 13.5 17.8 6.7 17.3Z"/>'
            + '<path d="M8.4 15.6 14.4 9.6" fill="none" stroke="T" stroke-width="1.4" stroke-linecap="round"/>',
        "star": '<path fill="W" d="M12 5.6l1.9 3.9 4.3.6-3.1 3 .8 4.3L12 15.3l-3.9 2.1.8-4.3-3.1-3 4.3-.6z"/>',
        "bolt": '<path fill="W" d="M13.4 5.4 7.4 13.2h3.7l-1 5.4 6.5-8.1h-3.9z"/>',
        "heart": '<path fill="W" d="M12 17.8C4.9 13.3 6 7.2 9.3 7.2c1.2 0 2.2.7 2.7 1.7.5-1 1.5-1.7 2.7-1.7 3.3 0 4.4 6.1-2.7 10.6z"/>',
        "alert": '<path fill="W" stroke="W" stroke-width="1.4" stroke-linejoin="round" d="M12 6.6 17.8 16.6H6.2z"/>'
            + '<path d="M12 10.2v3" fill="none" stroke="T" stroke-width="1.6" stroke-linecap="round"/>'
            + '<circle cx="12" cy="15.1" r=".9" fill="T"/>',
        "eye": '<path fill="W" d="M5.2 12C7 8.9 9.3 7.6 12 7.6s5 1.3 6.8 4.4c-1.8 3.1-4.1 4.4-6.8 4.4S7 15.1 5.2 12z"/>'
            + '<circle cx="12" cy="12" r="2.3" fill="T"/>',
        "arrow": '<path d="M6.6 12h10.2m-4-4.3 4.3 4.3-4.3 4.3" fill="none" stroke="W" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>',
        "flag": '<path fill="W" d="M8.6 6.7h8.6l-2.2 3 2.2 3H8.6z"/>'
            + '<path d="M8.3 6.4v11.4" fill="none" stroke="W" stroke-width="1.8" stroke-linecap="round"/>',
        "circle": '<circle cx="12" cy="12" r="4.2" fill="W"/>',
        "diamond": '<path fill="W"' + sym._mini + ' d="M12 3 21 12 12 21 3 12z"/>',
        "square": '<path fill="W"' + sym._mini + ' d="M5 5h14v14H5z"/>',
        "triangle": '<path fill="W"' + sym._mini + ' d="M12 3.5 21 19.5H3z"/>',
        "cross": '<path fill="W"' + sym._mini + ' d="M9.5 3.5h5v6h6v5h-6v6h-5v-6h-6v-5h6z"/>',
        "triangle_down": '<path fill="W"' + sym._mini + ' d="M3 4.5h18L12 20.5z"/>',
        "half": '<path fill="W"' + sym._mini + ' d="M12 4.5a7.5 7.5 0 0 0 0 15z"/>'
            + '<circle cx="12" cy="12" r="4.5" fill="none" stroke="W" stroke-width="1.2"/>',
        "spark": '<path fill="none" stroke="W" stroke-width="3" stroke-linecap="round"' + sym._mini
            + ' d="M12 3.5v17M4.6 7.750l14.8 8.5M19.4 7.750l-14.8 8.5"/>',
        "hexagon": '<path fill="W"' + sym._mini + ' d="M12 2.8l8 4.6v9.2l-8 4.6-8-4.6V7.4z"/>'
    })

    readonly property bool isImage: sym.icon.indexOf("file:") === 0
    readonly property bool isTrack: sym.icon === "suivi" || (sym.icon.length === 0 && sym.symbol === "suivi")
    readonly property string picto: {
        if (sym.isImage || sym.isTrack)
            return ""
        const name = sym.icon.length > 0 ? sym.icon : (sym.glyphNames[sym.symbol] || "")
        return sym.shapes[name] !== undefined ? name : "circle"
    }

    Image {
        anchors.fill: parent
        smooth: true
        mipmap: true
        sourceSize.width: Math.max(1, Math.round(sym.width * 2))
        sourceSize.height: Math.max(1, Math.round(sym.height * 2))
        source: {
            // SVG ne lit pas « #aarrggbb » : couleur en rgb(), alpha à part.
            const t = sym.tint
            const c = "rgb(" + Math.round(t.r * 255) + "," + Math.round(t.g * 255)
                + "," + Math.round(t.b * 255) + ")"
            let body
            if (sym.isTrack) {
                body = '<path opacity="' + t.a + '" d="M4 12h15m-5-5 5 5-5 5" fill="none" stroke="' + c
                    + '" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>'
            } else {
                body = '<circle cx="12" cy="12" r="10.8" fill="' + c
                    + '" stroke="rgb(2,20,34)" stroke-opacity=".6" stroke-width="1"/>'
                if (!sym.isImage) {
                    // Ombre portée légère : le blanc reste lisible sur un
                    // jaune ou un vert clair.
                    const shape = sym.shapes[sym.picto]
                    body += '<g opacity=".3" transform="translate(0 .7)">'
                        + shape.replace(/"[WT]"/g, '"rgb(2,20,34)"') + '</g>'
                        + shape.replace(/"W"/g, '"#ffffff"').replace(/"T"/g, '"' + c + '"')
                }
                body = '<g opacity="' + t.a + '">' + body + '</g>'
            }
            return "data:image/svg+xml," + encodeURIComponent(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">' + body + '</svg>')
        }
    }

    // Image importée : déjà réduite et découpée en rond à l'import, posée
    // dans la pastille (dont il reste l'anneau à la couleur du type).
    Image {
        anchors.centerIn: parent
        visible: sym.isImage
        width: sym.width * 0.8
        height: sym.height * 0.8
        smooth: true
        mipmap: true
        asynchronous: false
        fillMode: Image.PreserveAspectFit
        sourceSize.width: Math.max(1, Math.round(sym.width * 2))
        sourceSize.height: Math.max(1, Math.round(sym.height * 2))
        source: sym.isImage ? sym.icon : ""
    }
}
