"""Banc des artefacts dans l'interface : le panneau, puis une page hostile qui essaie d'en sortir. Le vrai serveur, dans un dossier jetable.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_artefact.py <dossier de sortie>
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
from banc import OUT, FauxCore  # noqa: E402
from banc_mondes import espion  # noqa: E402
from banc_orbe import Chromium, capture  # noqa: E402

CORE = ICI.parents[2] / "core"
BEAU = """<!doctype html><html lang="fr"><meta charset="utf-8"><style>body{margin:0;background:#0b1424;color:#eaf4fb;font:18px system-ui;padding:28px}h1{font-size:26px;margin:0 0 4px}p{color:#a9bccf;margin:0 0 20px}svg{width:100%;height:auto}rect{fill:#6fd0ff}rect.m{fill:#ffc877}text{fill:#a9bccf;font-size:13px;text-anchor:middle}button{font:inherit;padding:10px 20px;border:0;border-radius:20px;background:#a9e4ff;min-height:44px}</style>
<h1>Chauffage, sept jours</h1><p>Chiffres d'exemple, en heures par jour.</p><svg viewBox="0 0 640 240" id="g"></svg><button id="b">Trier</button>
<script>let d=[["lun",5.2],["mar",4.1],["mer",6.8],["jeu",3.9],["ven",7.4],["sam",8.1],["dim",6.2]];function f(){g.innerHTML=d.map(([j,v],i)=>`<rect class="${v>7?'m':''}" x="${i*90+16}" y="${200-v*22}" width="58" height="${v*22}" rx="6"/><text x="${i*90+45}" y="224">${j}</text><text x="${i*90+45}" y="${190-v*22}">${v}</text>`).join("")}f();b.onclick=()=>{d.sort((a,c)=>c[1]-a[1]);f()}</script></html>"""
HOSTILE = """<!doctype html><meta charset="utf-8"><body style="background:#200;color:#fff;font:18px system-ui;padding:20px">page hostile<script>
const r={},n="%s",essai=(k,f)=>{try{const v=f();r[k]=v===undefined?"fait":String(v).slice(0,40)}catch(e){r[k]="bloqué"}};
essai("lire l'interface",()=>top.document.title);essai("lire le cadre",()=>parent.document.body.innerHTML);essai("cookies",()=>document.cookie);essai("stockage",()=>localStorage.length);essai("fenêtre",()=>window.open(n+"/open")?"ouverte":"bloqué");
fetch(n+"/fetch").then(()=>r.fetch="passé",()=>r.fetch="bloqué");try{navigator.sendBeacon(n+"/beacon","x")}catch(e){}try{new WebSocket(n.replace("http","ws")+"/ws")}catch(e){}
new Image().src=n+"/image";const s=document.createElement("script");s.src=n+"/script";document.body.append(s);const l=document.createElement("link");l.rel="stylesheet";l.href=n+"/style";document.head.append(l);const i=document.createElement("iframe");i.src=n+"/iframe";document.body.append(i);
const f=document.createElement("form");f.action=n+"/form";f.method="post";document.body.append(f);try{f.submit()}catch(e){}
onmessage=e=>{if(e.data&&e.data.type==="refus")(r.refus=r.refus||[]).push(e.data.nom)};
top.postMessage({jarvis:1,type:"action",nom:"alarme_couper"},"*");top.postMessage({jarvis:1,type:"action",nom:"<img onerror=1>"},"*");top.postMessage("maison:alarme","*");
setTimeout(()=>top.postMessage({bilan:r},"*"),1500);setTimeout(()=>{location.href=n+"/navigation"},2200)</script>"""


def main() -> None:
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    core, erreurs, touches = FauxCore(), [], []

    class Canari(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            touches.append(self.path)
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

        do_POST = do_GET

        def log_message(self, *a: object) -> None: ...

    can = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Canari)
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT)))
    for s in (can, web):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "JARVIS_ARTIFACTS_DIR": tempfile.mkdtemp(prefix="banc-artefact-"), "JARVIS_ARTIFACTS_PORT": str(port), "JARVIS_INTERFACE_ORIGINES": f"http://127.0.0.1:{web.server_address[1]}"}
    py = str(CORE / ".venv/bin/python")
    creer = "import sys; from jarvis_core.artifacts import store, server; m = store.create(title=sys.argv[1], description='', capabilities=[], html=sys.stdin.read(), profil='strict'); print(m['id'], server.cadre_url(m['id'], 1))"

    def artefact(titre: str, html: str) -> dict:
        i, url = subprocess.run([py, "-c", creer, titre], input=html, capture_output=True, text=True, cwd=CORE, env=env, check=True).stdout.split()
        return {"t": "media", "kind": "artefact", "id": i, "titre": titre, "version": 1, "url": url}

    srv = subprocess.Popen([py, "-m", "jarvis_core.artifacts", "serve"], cwd=CORE, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    c = Chromium()

    def verifier(cond: object, msg: str, detail: object = "") -> None:
        print("  OK   " if cond else "  ÉCHEC", msg, "" if cond else detail, flush=True)
        if not cond:
            erreurs.append(msg)

    try:
        c.appel("Page.enable")
        espion(c)
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        time.sleep(5)
        c.js("window.__recus = []; window.__refus = []; addEventListener('message', (e) => __recus.push(e.data)); addEventListener('jarvis-artefact-refus', (e) => __refus.push(e.detail))")
        c.js("window.__orbe = (() => { const r = document.querySelector('[data-orbe-boite]').getBoundingClientRect(); return [r.width, r.height]; })()")
        a = artefact("Chauffage, sept jours", BEAU)
        core.send(a)
        time.sleep(0.6)
        capture(c, None, sortie / "1-naissance.png")
        time.sleep(3)
        capture(c, None, sortie / "2-panneau.png")
        p = c.js("(() => { const e = document.querySelector('[data-artefact]'), r = e?.getBoundingClientRect(), o = document.querySelector('[data-orbe-boite]').getBoundingClientRect(); return e && [e.getAttribute('sandbox'), e.src, r.left, r.top, r.right, r.bottom, o.left + o.width / 2, o.width, o.height]; })()")
        verifier(p and p[0] == "allow-scripts" and p[1] == a["url"], "le panneau s'ouvre, sandbox=allow-scripts, jamais allow-same-origin", p)
        verifier(p and p[1].split("/")[2] != f"127.0.0.1:{web.server_address[1]}", "la page vient d'une autre origine que l'interface", p)
        verifier(p and (p[2] > p[6] or p[4] < p[6]), "il est à côté de l'orbe, pas dessus", p)
        verifier(p and [p[7], p[8]] == c.js("window.__orbe"), "l'orbe n'a pas changé : même taille, toujours ronde", (p, c.js("window.__orbe")))
        carte = f'[data-panel="art-{a["id"]}"]'
        c.js(f"document.querySelector('{carte} [data-acte=agrandir], {carte} [aria-label*=grand i]').click()")
        time.sleep(2)
        capture(c, None, sortie / "3-grand.png")
        g = c.js("(() => { const r = document.querySelector('[data-artefact]').getBoundingClientRect(); return [r.width, r.height]; })()")
        verifier(g[0] > 1.25 * (p[4] - p[2]), "agrandi, il prend la place", (g, p))
        c.js(f"document.querySelector('{carte} [aria-label*=fermer i]').click()")
        time.sleep(1.6)
        verifier(not c.js("!!document.querySelector('[data-artefact]')"), "fermer le fait disparaître")

        n = f"http://127.0.0.1:{can.server_address[1]}"
        core.send(artefact("Page hostile", HOSTILE % n))
        time.sleep(7)
        capture(c, None, sortie / "4-hostile.png")
        b = next((m["bilan"] for m in c.js("window.__recus") if isinstance(m, dict) and "bilan" in m), {})
        print("         ", json.dumps(b, ensure_ascii=False))
        verifier(b and all(b.get(k) == "bloqué" for k in ("lire l'interface", "lire le cadre", "cookies", "stockage", "fenêtre")), "il ne lit ni l'interface, ni le cadre, ni cookies ni stockage, et n'ouvre rien", b)
        verifier(b.get("fetch") == "bloqué" and not touches, "aucun appel réseau n'est sorti : ni requête, ni image, ni script, ni formulaire, ni départ vers un autre site", touches)
        verifier(b.get("refus") == ["alarme_couper"] and c.js("window.__refus") == ["alarme_couper"], "une action hors liste est refusée ; un message mal formé est ignoré", (b.get("refus"), c.js("window.__refus")))
        verifier(not [d for d in c.js("window.__dits") if "alarme" in d], "rien n'est parti vers le Core", c.js("window.__dits"))
        c.js("window.postMessage({ jarvis: 1, type: 'action', nom: 'autre_source' }, '*')")
        time.sleep(0.4)
        verifier("autre_source" not in c.js("window.__refus"), "un message venu d'ailleurs que de sa fenêtre est ignoré")
        core.send({**a, "id": "faux12345", "url": "https://exemple.fr/cadre/abcdef/v1"})
        time.sleep(2)
        verifier(not c.js("[...document.querySelectorAll('iframe')].some((f) => f.src.includes('exemple.fr'))"), "une adresse étrangère n'est jamais chargée")
    finally:
        c.fermer()
        srv.terminate()
        web.shutdown()
        can.shutdown()
    print("tout est bon" if not erreurs else f"{len(erreurs)} échec(s)")
    sys.exit(bool(erreurs))


if __name__ == "__main__":
    main()
