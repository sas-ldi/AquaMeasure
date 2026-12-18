pragma Singleton

import QtQuick

// AquaMeasure - tokens concept E ("Workspace montage", thème sombre pro).
// IBM Plex Sans / IBM Plex Mono. Accent bleu #2563eb.
// Aliases de compatibilité conservés pour les composants existants.
QtObject {

    // ── Surfaces ──────────────────────────────────────────────────────────
    readonly property color bg:       "#0b1015"   // fond canevas
    readonly property color panel:    "#11181f"   // barre de menu, onglets, toolbars
    readonly property color panel2:   "#131c25"   // pistes timeline, champs
    readonly property color elevated: "#161f28"   // menus déroulants, popups
    readonly property color video:    "#0e141b"   // intérieur aperçus vidéo

    // Aliases compat (anciens noms utilisés dans les composants existants)
    readonly property color bgElevated:   "#11181f"   // → panel
    readonly property color surface:      "#131c25"   // → panel2
    readonly property color surfaceHover: "#192435"
    readonly property color surfaceActive:"#1e2d42"

    // ── Bordures ──────────────────────────────────────────────────────────
    readonly property color border:      "#1a232c"
    readonly property color border2:     "#243240"

    // ── Texte ─────────────────────────────────────────────────────────────
    readonly property color text:      "#e6edf3"
    readonly property color textMuted: "#9fb2c0"
    readonly property color textDim:   "#7e909e"

    // ── État désactivé ────────────────────────────────────────────────────
    // textDim servait aussi d'état « grisé » : trop proche de textMuted
    // (#7e909e vs #9fb2c0), un bouton inactif était indiscernable d'un actif.
    readonly property color textDisabled:    "#4a5763"
    readonly property color surfaceDisabled: "#0e151c"
    readonly property color borderDisabled:  "#18202a"

    // ── Accent bleu ───────────────────────────────────────────────────────
    readonly property color accent:      "#2563eb"
    readonly property color accentHover: "#3b73ef"
    readonly property color accentSoft:  "#16233b"
    readonly property color accentText:  "#8db8ff"   // texte accentué sur fond sombre

    // Aliases compat
    readonly property color accentBlueSoft: "#8db8ff"   // → accentText

    // ── Statuts ───────────────────────────────────────────────────────────
    readonly property color ok:        "#4ade80"
    readonly property color okSoft:    "#10301f"
    readonly property color warn:      "#fbbf24"
    readonly property color warnSoft:  "#33280a"
    readonly property color danger:    "#f87171"
    readonly property color dangerSoft:"#3a1414"

    // Aliases compat
    readonly property color success:    "#4ade80"    // → ok
    readonly property color successBg:  "#10301f"   // → okSoft
    readonly property color warning:    "#fbbf24"   // → warn
    readonly property color error:      "#f87171"   // → danger
    readonly property color errorBg:    "#3a1414"   // → dangerSoft
    readonly property color pending:    "#64748B"
    readonly property color pendingBg:  "#1A2030"

    // ── Marqueurs timeline ────────────────────────────────────────────────
    readonly property color markIn:   "#4ade80"   // vert
    readonly property color markOut:  "#f87171"   // rouge
    readonly property color markPin:  "#fbbf24"   // ambre
    readonly property color playhead: "#ffffff"

    // ── Rayons ────────────────────────────────────────────────────────────
    readonly property int radiusSm: 6
    readonly property int radius:   9
    readonly property int radiusLg: 12
    readonly property int radiusMd: 9     // compat → radius
    readonly property int radiusFull: 999 // compat

    // ── Espacements (grille 4 px) ─────────────────────────────────────────
    readonly property int s1: 4
    readonly property int s2: 8
    readonly property int s3: 12
    readonly property int s4: 16
    readonly property int s5: 20
    readonly property int s6: 24

    // Aliases compat
    readonly property int spaceXs:  4    // → s1
    readonly property int spaceSm:  8    // → s2
    readonly property int spaceMd:  16   // → s4
    readonly property int spaceLg:  24   // → s6
    readonly property int spaceXl:  32
    readonly property int space2xl: 48

    // ── Échelle de l'interface ───────────────────────────────────────────
    // Porte visuelle du 28/10/2026 (juge n° 2) : « pattes de mouche sur un
    // 27 pouces » ; retour de Thomas du 07/12/2026 sur un 34 pouces ultra-large
    // (3440 px, 100 %) : « tout est gros, ça ne fait pas interface pro » (×1,4).
    // Une fenêtre plus large montre plus de contenu, pas un texte plus gros :
    // léger ajustement seulement, 1,0 jusqu'à 1600 px (1366 × 768 inchangé),
    // 1,05 à 1920 px, 1,1 à 2560 px et au-delà. La mise à l'échelle de Windows
    // (125 %, 150 %) reste celle que la personne a choisie.
    property real windowWidth: 0
    readonly property int scaleBaseWidth: 1600
    readonly property int scaleMidWidth: 1920
    readonly property real scaleMid: 1.05
    readonly property int scaleWideWidth: 2560
    readonly property real scaleWide: 1.1
    readonly property real scaleMax: 1.1
    readonly property real uiScale: scaleForWidth(windowWidth)

    function scaleForWidth(w) {
        const width = Number(w) || 0
        if (width <= scaleBaseWidth)
            return 1.0
        if (width <= scaleMidWidth)
            return 1.0 + (scaleMid - 1.0) * (width - scaleBaseWidth) / (scaleMidWidth - scaleBaseWidth)
        return Math.min(scaleMax, scaleMid + (scaleWide - scaleMid)
                        * (width - scaleMidWidth) / (scaleWideWidth - scaleMidWidth))
    }
    // Taille de référence (dessinée pour 1366 px) mise à l'échelle, entière.
    function sz(px) { return Math.round(px * uiScale) }

    // ── Typographie ──────────────────────────────────────────────────────
    readonly property string fontFamily:        typeof AppSansFont !== "undefined" ? AppSansFont : "Segoe UI"
    readonly property string monoFamily:        typeof AppMonoFont !== "undefined" ? AppMonoFont : "Consolas"
    readonly property string fontFamilyDisplay: typeof AppSansFont !== "undefined" ? AppSansFont : "Segoe UI"
    readonly property string canvasFontStack: '"' + fontFamily + '", "Segoe UI", sans-serif'

    // Plancher absolu : aucun texte visible sous 12 px, quelle que soit la
    // fenêtre (légendes seulement ; 14 px pour les métadonnées et tableaux
    // denses ; 15 px et plus pour le texte courant).
    readonly property int fzMin:  12
    readonly property int fzXs:   Math.max(fzMin, sz(11))
    readonly property int fzSm:   Math.max(fzMin, sz(12))
    readonly property int fzBase: sz(13)
    readonly property int fzMd:   sz(14)
    readonly property int fzLg:   sz(16)
    readonly property int fzXl:   sz(20)
    readonly property int fzTab:  sz(15)     // onglets du haut

    // Aliases compat (anciens noms de taille)
    readonly property int fontCaption:  fzXs   // → fzXs
    readonly property int fontBody:     fzMd   // → fzMd
    readonly property int fontSubtitle: fzLg   // → fzLg
    readonly property int fontTitle:    fzXl   // → fzXl
    readonly property int fontHero:     sz(32)

    // ── Dimensions chrome ────────────────────────────────────────────────
    // Barre unique du haut (logo, menu, onglets, session, état) : 48 px à
    // toutes les largeurs. Elle remplace la barre de menus, la barre
    // d'onglets et la barre de session empilées (juge visuel n° 4).
    readonly property int topBarH:     48
    readonly property int tabBarH:     topBarH
    readonly property int tabUnderlineH: 3
    readonly property int controlH:    sz(32)
    readonly property int controlSmallH: sz(28)
    readonly property int controlLargeH: sz(44)  // action principale d'une étape
    readonly property int headerHeight: tabBarH   // compat → tabBarH
    readonly property int sidebarWidth: 260
    readonly property int sidePanelWidth: sz(260)

    // ── Mise en page (évite l'étirement plein écran) ─────────────────────
    // R-ÉCRAN (lot T) : une page de lecture ne dépasse pas sa largeur utile
    // et se centre dans la place offerte, jamais collée à gauche.
    readonly property int contentMaxWidth:   860
    readonly property int pageMaxWidth:      960   // pages à tuiles (Données)
    function fitWidth(available, reference) { return Math.min(available, sz(reference)) }
    // Place de la pastille « Enregistré » (`NoticeHost`, message bref) en bas
    // de la fenêtre : une page de réglages qui défile finit au-dessus.
    readonly property int briefNoticeRoom: 72
    function centerX(available, width) { return Math.max(0, Math.round((available - width) / 2)) }
    // Fenêtre de réglages ou de saisie : `reference` est sa largeur dessinée
    // pour `dialogBaseWidth` ; elle suit la fenêtre principale en proportion,
    // sans jamais déborder ni dépasser `dialogMaxGrowth` fois sa référence.
    readonly property int dialogBaseWidth: 1366
    readonly property real dialogMaxGrowth: 1.3
    function dialogWidth(reference, windowWidth) {
        const w = Number(windowWidth) || dialogBaseWidth
        const wanted = Math.max(reference, reference * w / dialogBaseWidth)
        return Math.round(Math.max(0, Math.min(wanted, reference * dialogMaxGrowth, w - spaceXl * 2)))
    }
    // Hauteur au plus d'une fenêtre : elle laisse voir la page derrière.
    readonly property real dialogMaxHeightRatio: 0.86
    readonly property int consoleMaxWidth:  1180
    readonly property real consoleWidthRatio: 0.88
    readonly property int buttonMaxWidth:    320
    // Plancher d'un bouton dans un layout serre. L'ancien plancher valait la
    // largeur du libelle (jusqu'a 320 px) : deux boutons cote a cote imposaient
    // alors 472 px au volet de droite, qui n'en fait que 380 - 300 replie, et
    // tout son contenu partait sous le bord. Le libelle s'elide desormais, le
    // plancher n'a donc plus a le contenir en entier.
    readonly property int buttonMinWidth:    88
    readonly property int panelInnerMaxWidth: 640
    readonly property int formLabelWidth:    132
    readonly property int previewWidth:      255
    readonly property int metricValueWidth:  72

    // ── Animations ───────────────────────────────────────────────────────
    readonly property int motionFast: 120
    readonly property int motionBase: 200
    readonly property int motionSlow: 320
    readonly property var easeOut: Easing.OutCubic
    readonly property var easeIn:  Easing.InCubic

    // ── Espaces vidéo (Mesure, Synchronisation, Calibration) ─────────────
    // Retour terrain : « fenêtres vidéo trop petites ». Les panneaux se
    // replient en rails d'icônes et les vidéos prennent la place libérée.
    readonly property int fzRead: sz(15)        // texte courant des encarts ajoutés
    readonly property int railWidth: 44         // panneau replié
    readonly property int rowH: sz(44)          // ligne interactive
    readonly property int stripH: 40            // bande secondaire sous les vidéos
    readonly property int motionPanel: 240      // repli / dépli d'un panneau
    readonly property int motionOverlay: 180    // fondu d'un contrôle posé sur la vidéo
    readonly property int panelsOpenMinWidth: 1600  // en dessous : panneaux repliés par défaut
    readonly property int measureWorkWidth: 280
    readonly property int measureRegistryWidth: 240
    readonly property int calibPreviewMinWidth: previewWidth * 2 // 2 × l'ancienne largeur

    // Mesure sur grand écran (décision D13) : la fiche du poisson en rail à
    // droite, le registre en tiroir repliable sous les vidéos. Les vues
    // collent à la barre du haut et aux bords, séparées par un filet ; le
    // tiroir occupe la place qu'elles laissent dessous (jamais moins de
    // measureDrawerMinH, jamais à leurs dépens au-delà).
    // Lot S2 : cette disposition vaut dès measureRailMinWidth (1366 × 768
    // compris), avec une fiche resserrée (measureFicheRailNarrowWidth) sous
    // measureFicheWideMinWidth : chaque vue garde au moins 560 px d'image
    // à 1366. Plus étroit ou plus bas : panneaux latéraux repliables.
    readonly property int measureRailMinWidth: 1340
    readonly property int measureRailMinHeight: 640
    readonly property int measureFicheRailWidth: 360
    readonly property int measureFicheRailNarrowWidth: 240
    readonly property int measureFicheWideMinWidth: 1560
    readonly property int measureDrawerHeadH: 44        // tiroir replié : sa barre seule
    readonly property int measureDrawerMinH: 200
    readonly property int measureViewGap: 2             // filet entre les deux vues bord à bord
    readonly property int measureRegistryRowH: 36       // ligne du registre du tiroir
    readonly property int measureRegistryRowMaxW: 760   // au-delà, une ligne ne s'étire plus
    readonly property int measureNoticeClearance: 230   // place gardée aux étiquettes et au zoom d'une vue
    // Poignées de séparation (AppSplitHandle), les mêmes dans toute l'application.
    readonly property int splitHandleLine: 1            // filet, place prise dans la mise en page
    readonly property int splitHandleLineLit: 2         // filet au survol et pendant le glisser
    readonly property int splitHandleGrab: 9            // zone de prise, centrée sur le filet
    readonly property int splitGripThickness: 6         // grip au milieu de la poignée, lisible au repos
    readonly property int splitGripLength: 48
    readonly property color splitHandleColor: border2   // un peu plus clair que les bordures
    readonly property color splitGripColor: textMuted
    readonly property int measureFishStripMinW: 240     // frise du poisson ouvert, au plus étroit
    readonly property int measureTransportMinW: 640     // barre de lecture de Mesure (piste utile comprise)
    readonly property int fzHint: sz(13)                // aide clavier sous la barre de lecture
    readonly property color accentRow: "#1d3766"        // ligne sélectionnée (fond)

    // Lot U : jetons de la page Mesure refaite (prototype validé le
    // 17/12/2026, ses variables CSS font foi). Toute la page tient en trois
    // tailles (fzSm 12, fzMd 14, fzXl 20) et deux couleurs franches : `accent`
    // pour l'action et ce qui est en cours, `warn` pour ce qui demande
    // quelque chose. Dans Mesure, ni `ok`, ni `danger`, ni `speciesTint`.
    readonly property color measureBoxIdle: Qt.rgba(1, 1, 1, 0.72)  // cadre d'un poisson non choisi
    readonly property color measureBoxSelected: "#ffffff"           // cadre du poisson choisi
    readonly property color measureTagBg: Qt.rgba(11 / 255, 16 / 255, 21 / 255, 0.82) // étiquette du numéro
    readonly property color textOnAccent: "#ffffff"                 // texte posé sur `accent`
    readonly property int measureFicheRailMinWidth: 240   // la poignée de la fiche ne descend pas plus bas
    readonly property int measureFicheRailMaxWidth: 520
    readonly property int measureViewMinWidth: 320        // chaque vue garde au moins cette largeur
    readonly property int measureTransportH: sz(60)       // barre de lecture, piste du poisson comprise
    readonly property int measureLaneH: 14                // piste du poisson choisi, au-dessus du curseur
    readonly property int measureEventRowH: sz(30)        // ligne de la liste datée, proposition d'espèce
    readonly property int measureSaveH: sz(40)            // « Enregistrer » de la fiche
    readonly property int measureIconButton: sz(28)       // « … » et croix de l'en-tête de la fiche
    readonly property int measureKeycapRadius: 4          // touche dessinée dans une puce
    readonly property int measureSaveGuardMs: 600         // après « Enregistrer », les puces ignorent le clic

    // État d'interface de la session de l'application (jamais écrit sur
    // disque) : les pages chargées à la demande le retrouvent à leur retour.
    // -1 = pas encore choisi (règle par défaut), 0 = ouvert, 1 = replié.
    property int measureWorkPanelState: -1
    property int measureRegistryPanelState: -1
    // "auto", "side" (côte à côte) ou "stacked" (empilées).
    property string measureViewLayout: "auto"
    // Rail et tiroir masqués par « Vidéos en grand » (Ctrl+Maj+F) sur grand écran.
    property bool measureDockHidden: false
    // Tiroir du registre ouvert (grand écran).
    property bool measureRegistryDrawerOpen: true

    // Couleur stable d'une espèce, tirée des couleurs du thème : la même
    // espèce garde la même couleur d'une séance à l'autre, sur la pastille
    // du registre, celle de la fiche et le cadre du poisson choisi dans la
    // vidéo. `name` : nom latin, ou « nom commun (nom latin) ».
    function speciesTint(name) {
        let key = String(name || "").trim()
        const p = key.indexOf(" (")
        if (p > 0 && key.endsWith(")"))
            key = key.substring(p + 2, key.length - 1)
        key = key.toLowerCase()
        if (key.length === 0)
            return textDim
        let h = 0
        for (let i = 0; i < key.length; ++i)
            h = (h * 31 + key.charCodeAt(i)) % 104729
        const base = [accentText, ok, warn, danger]
        const a = base[h % base.length]
        const b = base[Math.floor(h / base.length) % base.length]
        return Qt.rgba((a.r + b.r) / 2, (a.g + b.g) / 2, (a.b + b.b) / 2, 1)
    }

    // Les deux états d'un poisson sans espèce, nommés pareil sur tous les
    // écrans (bilan, sessions, données) : « Non identifié », à identifier
    // plus tard ; « Non identifiable », choix explicite (NA) de qui a regardé.
    readonly property string unidentifiedLabel: qsTr("Non identifié")
    readonly property string unidentifiableLabel: qsTr("Non identifiable")
    // Taxon retenu au-dessus de l'espèce : mêmes mots que le bilan et les
    // exports (annotations/src/annodb/session_summary.py, RANK_NOTES).
    readonly property string rankGenusOnlyLabel: qsTr("au genre seulement")
    readonly property string rankFamilyOnlyLabel: qsTr("à la famille seulement")

    // Texte comparable d'une recherche : minuscules, sans accents.
    function searchKey(text) {
        return String(text || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim()
    }

    // Temps « 05:02 » (ou « 1:05:02 ») d'une image dans son fichier.
    function clockText(frame, fps) {
        const rate = Number(fps) > 0 ? Number(fps) : 0
        if (rate <= 0)
            return ""
        const total = Math.floor(Math.max(0, Number(frame) || 0) / rate)
        const h = Math.floor(total / 3600)
        const m = Math.floor((total % 3600) / 60)
        const s = total % 60
        const two = function(v) { return (v < 10 ? "0" : "") + v }
        return h > 0 ? h + ":" + two(m) + ":" + two(s) : two(m) + ":" + two(s)
    }

    // Accord d'un nombre affiché : « 0 observation », « 1 observation »,
    // « 3 observations ». Jamais de « (s) » à l'écran.
    function plural(n, one, many) {
        const v = Number(n) || 0
        return v + " " + (Math.abs(v) <= 1 ? one : many)
    }
    function pluralWord(n, one, many) {
        return Math.abs(Number(n) || 0) <= 1 ? one : many
    }
    // Bulle d'un bouton libellé : rien quand elle ne fait que redire son
    // libellé (« Importer » puis « Importer des vidéos : … »).
    function tipFor(label, tip) {
        const plain = function(s) { return String(s || "").replace(/…$/, "").trim().toLowerCase() }
        return plain(label).length > 0 && plain(tip).indexOf(plain(label)) === 0 ? "" : String(tip || "")
    }
}
