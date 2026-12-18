import QtQuick
import Quickshell
import Quickshell.Wayland

// Orbe flottante, toujours présente : discrète au repos, pleine dès le réveil
// (« Hey Jarvis ») pendant l'écoute, la réflexion et la parole. Purement
// visuelle : aucune zone cliquable, jamais le focus clavier.
PanelWindow {
  id: win

  property string orbState: "idle"
  property real level: 0
  property bool online: false
  property bool suppressed: false  // l'interface plein écran est là : on s'efface

  visible: !suppressed

  readonly property bool active: online && orbState !== "idle"

  // Marges larges : sur une TV, l'overscan rogne les bords de l'image.
  anchors { bottom: true; right: true }
  margins { bottom: 90; right: 110 }
  implicitWidth: 180
  implicitHeight: 180
  color: "transparent"
  WlrLayershell.namespace: "jarvis-orb"
  WlrLayershell.layer: WlrLayer.Overlay
  WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
  exclusionMode: ExclusionMode.Ignore
  mask: Region {}

  Orb {
    id: orb
    anchors.fill: parent
    detail: 1
    idleFps: 24
    state_: win.orbState
    level: win.level
    opacity: win.active ? 1 : (win.online ? 0.55 : 0.2)
    scale: win.active ? 1 : 0.7
    Behavior on opacity { NumberAnimation { duration: 280; easing.type: Easing.OutCubic } }
    Behavior on scale { NumberAnimation { duration: 320; easing.type: Easing.OutBack } }
  }
}
