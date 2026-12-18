import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

// Mini-orbe dans la barre : simple témoin d'état. On parle à Jarvis au mot
// de réveil uniquement ; l'orbe flottante (FloatingOrb.qml) suit l'échange.
Panel {
  id: root
  moduleName: "io.github.jarvis-os.jarvis"
  ipcTarget: "jarvis"
  manageIpc: false

  readonly property color foreground: bar ? bar.foreground : Color.foreground
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  property var service: null
  function lookupService() {
    var sh = root.bar && root.bar.shell ? root.bar.shell : null
    var s = sh && typeof sh.serviceFor === "function" ? sh.serviceFor(root.moduleName) : null
    if (s !== service) service = s
  }
  Timer {
    interval: 400
    repeat: true
    running: !root.service
    triggeredOnStart: true
    onTriggered: root.lookupService()
  }
  onBarChanged: lookupService()

  readonly property bool online: !!service && service.connected
  readonly property string orbState: service ? service.orbState : "idle"
  readonly property real level: service ? service.level : 0
  readonly property string stateLabel: !online ? "Core hors ligne"
    : orbState === "listening" ? "J'écoute…"
    : orbState === "followup" ? "Je vous écoute — parlez sans « Hey Jarvis »"
    : orbState === "dictating" ? "Dictée en cours…"
    : orbState === "thinking" ? "Je réfléchis…"
    : orbState === "speaking" ? "Je parle"
    : (service.micOk ? (service.wakeOn ? "Dites « Hey Jarvis »" : "Réveil coupé") : "Pas de micro")

  implicitWidth: button.implicitWidth
  implicitHeight: Style.bar.iconSlot

  IpcHandler {
    target: root.ipcTarget
    function stop(): void { if (root.service) root.service.stop() }
    function say(text: string): void { if (root.service) root.service.say(text) }
  }

  // ── Bouton de barre : mini-orbe ──────────────────────────────────────
  Item {
    id: button
    anchors.fill: parent
    implicitWidth: Style.bar.iconSlot + Style.space(6)
    implicitHeight: Style.bar.iconSlot

    Orb {
      anchors.centerIn: parent
      width: Math.min(parent.height, parent.width) * 1.15
      height: width
      detail: 0
      idleFps: 8
      state_: root.orbState
      level: root.level
      opacity: root.online ? 1 : 0.35
    }

    MouseArea {
      anchors.fill: parent
      acceptedButtons: Qt.NoButton
      hoverEnabled: true
      onEntered: if (root.bar) root.bar.showTooltip(button, "Jarvis · " + root.stateLabel)
      onExited: if (root.bar) root.bar.hideTooltip(button)
    }
  }
}
