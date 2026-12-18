import QtQuick
import AquaMeasure

// Progression d'un export en cours : la ligne d'attente commune
// (`ProgressLine`), nourrie par `ProTools` ; « Annuler » retire le dossier
// temporaire, aucun paquet à moitié écrit ne reste.
ProgressLine {
    id: prog
    objectName: "exportProgressRow"
    readonly property bool api: typeof ProTools !== "undefined" && ProTools !== null
    readonly property bool running: api && ProTools.busy
        && ProTools.lastExport.status === "running"
    visible: running
    value: api ? (Number(ProTools.exportProgress) || 0) : 0
    text: api && String(ProTools.exportProgressText || "").length > 0
        ? String(ProTools.exportProgressText) : qsTr("Export en cours…")
    cancelable: true
    onCancelRequested: if (api) ProTools.cancelExport()
}
