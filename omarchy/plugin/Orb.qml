import QtQuick

// Orbe JARVIS sur GPU (shaders/orb.frag). Ne s'anime que lorsqu'elle est
// visible ; au repos dans la barre, elle tourne à fps réduit.
Item {
  id: root

  property string state_: "idle"   // idle | listening | followup | dictating | thinking | speaking
  property real level: 0           // 0..1, niveau brut reçu du Core
  property real detail: 1          // 0 = trame légère (barre), 1 = pleine
  property int idleFps: 12
  property bool live: visible && width > 0

  // followup (suite sans mot de réveil) et dictating écoutent aussi.
  readonly property real modeValue: (state_ === "listening" || state_ === "followup" || state_ === "dictating") ? 1
    : state_ === "thinking" ? 2 : state_ === "speaking" ? 3 : 0
  readonly property bool active: state_ !== "idle" || smoothLevel > 0.01

  // Attaque rapide, retombée lente — la voix frappe, l'orbe respire.
  property real smoothLevel: 0
  property real t: 0

  function tick(dt) {
    var target = Math.max(0, Math.min(1, level))
    var k = target > smoothLevel ? 0.5 : 0.07
    smoothLevel += (target - smoothLevel) * k
    t += dt
  }

  FrameAnimation {
    running: root.live && root.active
    onTriggered: root.tick(frameTime)
  }
  Timer {
    interval: Math.round(1000 / Math.max(1, root.idleFps))
    repeat: true
    running: root.live && !root.active
    onTriggered: root.tick(interval / 1000)
  }

  ShaderEffect {
    anchors.fill: parent
    blending: true
    property real time: root.t
    property real energy: root.smoothLevel + (root.state_ === "thinking" ? 0.15 : 0)
    property real mode: root.modeValue
    property real detail: root.detail
    fragmentShader: Qt.resolvedUrl("shaders/orb.frag.qsb")
  }
}
