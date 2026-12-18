"""Page shell, injection du SDK et politiques CSP.

  /a/<id>            shell : page de confiance, iframe sandbox="allow-scripts"
                     (sans allow-same-origin) qui charge /raw/<id>/v<n>
  /raw/<id>/v<n>     HTML de l'artefact + SDK injecté, servi avec un CSP
                     ``sandbox allow-scripts`` et ``connect-src 'none'`` : même
                     ouverte seule, la page reste en bac à sable et sans réseau.

Le shell vérifie la capacité avant de relayer (liste reprise de meta.json),
puis POST /api/<id>/call avec un jeton propre à ce chargement de page.
"""
from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path
from typing import Any

CDNS = ("https://cdnjs.cloudflare.com", "https://cdn.jsdelivr.net", "https://unpkg.com")
FONTS = ("https://fonts.googleapis.com", "https://fonts.gstatic.com")
_SDK = (Path(__file__).with_name("sdk.js")).read_text(encoding="utf-8")


def artifact_csp(shell_origins: list[str]) -> str:
    cdn = " ".join(CDNS)
    own = " ".join(shell_origins)
    return "; ".join([
        "sandbox allow-scripts",
        "default-src 'none'",
        # Le code des artefacts est inline par construction ; eval pour Babel/Vue en navigateur.
        f"script-src 'unsafe-inline' 'unsafe-eval' {cdn}",
        f"style-src 'unsafe-inline' {cdn} {FONTS[0]}",
        f"font-src data: {cdn} {FONTS[1]}",
        f"img-src data: blob: {cdn} {own}",
        f"media-src data: blob: {own}",
        "connect-src 'none'",
        "worker-src blob:",
        "frame-src 'none'",
        "object-src 'none'",
        "form-action 'none'",
        "base-uri 'none'",
        f"frame-ancestors {own}",
    ])


def shell_csp(nonce: str) -> str:
    return "; ".join([
        "default-src 'none'",
        f"script-src 'nonce-{nonce}'",
        "style-src 'unsafe-inline'",
        "frame-src 'self'",
        "connect-src 'self'",
        "img-src 'self' data:",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ])


_HEAD_RE = re.compile(r"<head(\s[^>]*)?>", re.I)
_HTML_RE = re.compile(r"<html(\s[^>]*)?>", re.I)
_DOCTYPE_RE = re.compile(r"<!doctype[^>]*>", re.I)


def inject_sdk(page: str, shell_origin: str) -> str:
    """Place le SDK avant tout autre script de la page."""
    tag = "<script>" + _SDK.replace("__JARVIS_SHELL_ORIGIN__", shell_origin) + "</script>"
    for rx in (_HEAD_RE, _HTML_RE, _DOCTYPE_RE):
        m = rx.search(page)
        if m:
            return page[: m.end()] + tag + page[m.end():]
    return tag + page


_SHELL = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<style>
html,body{margin:0;height:100%%;background:#0b0d10}
@media (prefers-color-scheme: light){html,body{background:#fff}}
iframe{border:0;width:100%%;height:100%%;display:block}
</style></head>
<body>
<iframe id="f" sandbox="allow-scripts" src="%(src)s" title="%(title)s" allow="clipboard-write"></iframe>
<script nonce="%(nonce)s">
(function () {
  "use strict";
  var CFG = %(cfg)s;
  var caps = new Set(CFG.capabilities);
  var frame = document.getElementById("f");
  function need(m) {
    if (m.cap === "data") return "data:" + String((m.args || {}).source);
    return String(m.cap);
  }
  var port = null, left = false;
  function reply(id, body) {
    if (port) port.postMessage(Object.assign({ __jarvis: 1, kind: "reply", id: id }, body));
  }
  function post(path, body) {
    return fetch(CFG.api + path, {
      method: "POST", credentials: "omit", cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Jarvis-Token": CFG.token },
      body: JSON.stringify(body)
    });
  }

  function leave() {
    // Une page sandbox peut encore se naviguer elle-même (lien, location, reload) : le
    // nouveau document n'a pas le canal, et l'artefact perd ses capacités.
    left = true;
    if (port) { port.close(); port = null; }
    var bar = document.createElement("div");
    bar.textContent = "La page a quitté l'artefact : capacités coupées. Rechargez la fenêtre (Ctrl+R).";
    bar.setAttribute("style", "position:fixed;top:0;left:0;right:0;padding:8px 12px;font:14px system-ui;background:#b42318;color:#fff");
    document.body.appendChild(bar);
  }

  function onCall(ev) {
    var m = ev.data;
    if (left || !m || m.__jarvis !== 1 || m.kind !== "call" || typeof m.id !== "number") return;
    if (!caps.has(need(m))) {                               // capacité non déclarée : refus sans relais
      reply(m.id, { ok: false, error: "capability_not_declared", message: "capacité « " + need(m) + " » non déclarée" });
      post("/denied", { cap: m.cap, method: m.method }).catch(function () {});
      return;
    }
    post("/call", { cap: m.cap, method: m.method, args: m.args || {} })
      .then(function (r) { return r.json(); })
      .then(function (res) { reply(m.id, res); })
      .catch(function () { reply(m.id, { ok: false, error: "unreachable", message: "Jarvis injoignable" }); });
  }

  // Poignée de main : un seul « hello » par chargement du shell. Le SDK l'envoie avant
  // tout script de la page ; un second hello = la page s'est rechargée ou naviguée.
  window.addEventListener("message", function (ev) {
    if (ev.source !== frame.contentWindow) return;          // seulement l'artefact
    var m = ev.data;
    if (!m || m.__jarvis !== 1 || m.kind !== "hello") return;
    if (port || left) {
      if (!left) leave();
      frame.contentWindow.postMessage({ __jarvis: 1, kind: "closed" }, "*");
      return;
    }
    var ch = new MessageChannel();
    port = ch.port1;
    port.onmessage = onCall;
    // L'iframe a une origine opaque : "*" est la seule cible possible ; on vise sa fenêtre.
    frame.contentWindow.postMessage({ __jarvis: 1, kind: "port" }, "*", [ch.port2]);
  });
})();
</script>
</body></html>
"""


def render_shell(meta: dict[str, Any], *, src: str, api: str, token: str, nonce: str) -> str:
    cfg = {"capabilities": meta.get("capabilities") or [], "api": api, "token": token}
    # JSON dans un <script> : on neutralise « </ » pour qu'aucune valeur ne ferme la balise.
    cfg_js = json.dumps(cfg, ensure_ascii=True).replace("</", "<\\/")
    return _SHELL % {"title": html_lib.escape(meta.get("title") or "Artefact"), "src": html_lib.escape(src),
                     "nonce": nonce, "cfg": cfg_js}
