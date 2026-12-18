import QtQuick
import AquaMeasure

// Le comportement de tableau de l'application, un seul pour le registre de
// Mesure et les « Poissons » du Bilan : tri au clic sur un titre, lignes
// choisies à Ctrl ou Maj + clic, copie pour un tableur, largeur des colonnes
// retenue. Le tableau fournit ses lignes ; les règles sont ici.
Item {
    id: grid
    visible: false
    width: 0
    height: 0

    // ── Tri ──────────────────────────────────────────────────────────────
    // Un clic sur un titre : croissant, décroissant, puis retour à l'ordre
    // d'origine. Une ligne sans valeur dans la colonne triée reste en bas
    // dans les deux sens.
    property string sortKey: ""
    property bool sortDescending: false
    function toggleSort(key) {
        if (grid.sortKey !== key) {
            grid.sortDescending = false
            grid.sortKey = key
        } else if (!grid.sortDescending) {
            grid.sortDescending = true
        } else {
            grid.clearSort()
        }
    }
    function clearSort() {
        grid.sortDescending = false
        grid.sortKey = ""
    }
    // Trie `rows` (rangs des lignes) selon `keys[rang]`, valeur triée ou
    // null. Sans tri : l'ordre reçu. À valeur égale, l'ordre reçu.
    function sortRows(rows, keys) {
        if (grid.sortKey.length === 0)
            return rows
        const way = grid.sortDescending ? -1 : 1
        const rank = {}
        for (let i = 0; i < rows.length; ++i)
            rank[rows[i]] = i
        rows.sort(function(a, b) {
            const ka = keys[a], kb = keys[b]
            const na = ka === null || ka === undefined, nb = kb === null || kb === undefined
            if (na !== nb)
                return na ? 1 : -1
            if (!na && ka !== kb)
                return (ka < kb ? -1 : 1) * way
            return rank[a] - rank[b]
        })
        return rows
    }

    // ── Lignes choisies ──────────────────────────────────────────────────
    // Ctrl + clic ajoute ou retire une ligne, Maj + clic prend tout depuis
    // la dernière ligne cliquée. `ordered` : les identifiants des lignes
    // affichées, de haut en bas ; `current` : la ligne ouverte, s'il y en a.
    property var picked: []
    property string anchor: ""
    function isPicked(id) {
        return grid.picked.indexOf(String(id)) >= 0
    }
    function clearPicked() {
        if (grid.picked.length > 0)
            grid.picked = []
    }
    function pickOnly(id) {
        grid.picked = [String(id)]
        grid.anchor = String(id)
    }
    function pickAll(ordered) {
        grid.picked = ordered.slice()
    }
    // Vrai si le clic a choisi des lignes ; faux pour un clic simple, que le
    // tableau traite (ouvrir la ligne).
    function click(id, ordered, modifiers, current) {
        const key = String(id)
        const ctrl = (modifiers & Qt.ControlModifier) !== 0
        const shift = (modifiers & Qt.ShiftModifier) !== 0
        if (!ctrl && !shift) {
            grid.clearPicked()
            grid.anchor = key
            return false
        }
        const open = String(current || "")
        const base = grid.picked.length > 0 ? grid.picked.slice()
            : (ordered.indexOf(open) >= 0 ? [open] : [])
        if (shift) {
            const start = grid.anchor.length > 0 ? grid.anchor : open
            const to = ordered.indexOf(key)
            const from = ordered.indexOf(start) >= 0 ? ordered.indexOf(start) : to
            const range = ordered.slice(Math.min(from, to), Math.max(from, to) + 1)
            grid.anchor = ordered[from]
            grid.picked = ctrl ? base.filter(function(v) { return range.indexOf(v) < 0 }).concat(range) : range
        } else {
            const at = base.indexOf(key)
            if (at >= 0)
                base.splice(at, 1)
            else
                base.push(key)
            grid.anchor = key
            grid.picked = base
        }
        return true
    }
    // Les lignes visées par une copie : celles choisies, sinon la ligne
    // ouverte, sinon toutes. Toujours dans l'ordre affiché.
    function chosen(ordered, current) {
        const out = ordered.filter(function(id) { return grid.picked.indexOf(id) >= 0 })
        if (out.length > 0)
            return out
        const open = String(current || "")
        return ordered.indexOf(open) >= 0 ? [open] : ordered.slice()
    }

    // ── Copie pour un tableur ────────────────────────────────────────────
    // Texte tabulé, titres en première ligne. Un nombre s'écrit sans unité
    // ni séparateur de milliers, à la virgule : le tableur français le lit
    // comme un nombre.
    function cellText(value) {
        if (value === null || value === undefined)
            return ""
        if (typeof value === "number")
            return Number.isInteger(value) ? String(value) : value.toFixed(1).replace(".", ",")
        return String(value).replace(/[\t\r\n]+/g, " ").trim()
    }
    // Une mesure garde sa décimale (« 92,0 »), comme à l'écran.
    function decimal(value, digits) {
        return Number(value).toFixed(digits).replace(".", ",")
    }
    function tsv(heads, lines) {
        const out = [heads.map(grid.cellText).join("\t")]
        for (let i = 0; i < lines.length; ++i)
            out.push(lines[i].map(grid.cellText).join("\t"))
        return out.join("\n")
    }
    function copy(heads, lines) {
        clip.text = grid.tsv(heads, lines)
        clip.selectAll()
        clip.copy()
        clip.text = ""
    }
    TextEdit {
        id: clip
        visible: false
        textFormat: TextEdit.PlainText
    }

    // ── Largeur des colonnes ─────────────────────────────────────────────
    // Tirée à la poignée de son titre et retenue avec les tailles des
    // panneaux (`Settings.panelWidth`), à l'échelle de référence. Les tailles
    // retenues commencent à `Settings.panelSizeMin` : une colonne, plus
    // étroite qu'un panneau, s'y range décalée d'autant.
    property string sizeKey: ""
    property var live: ({})
    property int widthsEpoch: 0
    readonly property bool keeps: grid.sizeKey.length > 0
        && typeof Settings !== "undefined" && Settings !== null
    function _key(column) {
        return grid.sizeKey + "." + column
    }
    // Largeur demandée pour cette colonne, en pixels ; 0 : la sienne.
    function wantedWidth(column) {
        grid.widthsEpoch
        const drawn = Number(grid.live[column]) || 0
        if (drawn > 0)
            return drawn
        if (!grid.keeps)
            return 0
        const kept = Settings.panelWidth(grid._key(column), 0) - Settings.panelSizeMin
        return kept > 0 ? Theme.sz(kept) : 0
    }
    function dragWidth(column, pixels) {
        const next = Object.assign({}, grid.live)
        next[column] = Math.max(1, Math.round(pixels))
        grid.live = next
        grid.widthsEpoch += 1
    }
    // Poignée lâchée : on retient la largeur affichée.
    function keepWidth(column, shown) {
        if (!grid.keeps) {
            grid.dragWidth(column, shown)
            return
        }
        Settings.setPanelWidth(grid._key(column),
                               Math.round(shown / Theme.uiScale) + Settings.panelSizeMin)
        grid._drop(column)
    }
    // Double-clic sur la poignée : la colonne reprend sa largeur.
    function resetWidth(column) {
        if (grid.keeps)
            Settings.clearPanelWidth(grid._key(column))
        grid._drop(column)
    }
    function _drop(column) {
        const next = Object.assign({}, grid.live)
        delete next[column]
        grid.live = next
        grid.widthsEpoch += 1
    }
}
