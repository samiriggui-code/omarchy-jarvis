import QtQuick
import Quickshell
import Quickshell.Io

// Lien unique avec le Core JARVIS (socket $XDG_RUNTIME_DIR/jarvis/orb.sock).
// Chaque orbe (barre, panneau, un par écran) lit cet objet.
Item {
  id: root

  property var shell: null
  property var manifest: null

  readonly property string socketPath: {
    var base = String(Quickshell.env("XDG_RUNTIME_DIR") || "")
    return base ? base + "/jarvis/orb.sock" : ""
  }

  property bool connected: sock.connected
  property string orbState: "idle"
  property real level: 0
  property bool micOk: false
  property bool wakeOn: true
  property bool uiVisible: false  // interface plein écran JARVIS affichée
  property var history: []        // [{role, text}], 20 derniers échanges

  function send(cmd) {
    if (!sock.connected) return false
    sock.write(cmd + "\n")
    sock.flush()
    return true
  }
  function listen() { return send("listen") }
  function stop() { return send("stop") }
  function say(text) {
    var t = String(text || "").replace(/\n/g, " ").trim()
    return t ? send("say " + t) : false
  }
  function setWake(on) { return send(on ? "unmute" : "mute") }

  function handle(line) {
    var m
    try { m = JSON.parse(line) } catch (e) { return }
    if (m.t === "level") level = m.v
    else if (m.t === "state") { orbState = m.state; if (m.state === "idle") level = 0 }
    else if (m.t === "mic") micOk = !!m.ok
    else if (m.t === "wake") wakeOn = !!m.on
    else if (m.t === "ui") uiVisible = !!m.visible
    else if (m.t === "text") {
      var h = history.slice(-19)
      h.push({ role: m.role, text: m.text })
      history = h
    }
  }

  Socket {
    id: sock
    path: root.socketPath
    connected: false
    parser: SplitParser { onRead: function(data) { root.handle(data) } }
    onConnectedChanged: if (!connected) { root.orbState = "idle"; root.level = 0 }
  }

  FloatingOrb {
    suppressed: root.uiVisible
    online: sock.connected
    orbState: root.orbState
    level: root.level
  }

  // Le Core peut démarrer après le shell, ou redémarrer : on se reconnecte.
  // Minuteur permanent : lié à `connected`, il se coupait sur un échec
  // synchrone (ConnectionRefused pendant le redémarrage du Core) et ne
  // reprenait jamais. Repasser par false force une vraie tentative.
  Timer {
    interval: 3000
    repeat: true
    running: root.socketPath !== ""
    triggeredOnStart: true
    onTriggered: if (!sock.connected) { sock.connected = false; sock.connected = true }
  }
}
