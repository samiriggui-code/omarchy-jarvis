#!/usr/bin/env python3
"""Vue plein écran (cockpit Maison) et fenêtres de Jarvis, de bout en bout, dans un Chromium sans écran.

  core/.venv/bin/python omarchy/interface/tests/e2e_vues.py [dossier out]     (après npm run build ; sans réseau)

Un faux Core (WebSocket local, ?ws=port) envoie ce que Jarvis enverrait ; on lit la page elle-même. Vérifie : une fenêtre
qui s'ouvre ramène à l'interface Jarvis et se voit ; ce qui n'ouvre rien (réponse lue, mise à jour, rejeu à la
reconnexion) laisse la Maison ; la Maison ouverte par-dessus une appli native la range sans la fermer.
"""
from __future__ import annotations

import asyncio
import base64
import functools
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

import websockets

OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "out"
APPLI = "0xabcdef12"
FAILS: list[str] = []


def check(label: str, ok: object, detail: object = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail != "" and not ok else ""), flush=True)
    if not ok:
        FAILS.append(label)


class Page:
    """Une page de Chromium par CDP : juste de quoi évaluer du JavaScript et prendre une image."""

    def __init__(self, ws) -> None:
        self.ws, self.n = ws, 0

    async def cdp(self, methode: str, **params):
        self.n += 1
        await self.ws.send(json.dumps({"id": self.n, "method": methode, "params": params}))
        while True:
            m = json.loads(await asyncio.wait_for(self.ws.recv(), 20))
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m["result"]

    async def js(self, code: str):
        r = await self.cdp("Runtime.evaluate", expression=f"(()=>{{{code}}})()", returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"])
        return r["result"].get("value")

    async def attendre(self, code: str, max_s: float = 6) -> bool:
        for _ in range(int(max_s / 0.2)):
            if await self.js(code):
                return True
            await asyncio.sleep(0.2)
        return False

    async def image(self, nom: str) -> None:
        if d := os.environ.get("E2E_IMAGES"):
            r = await self.cdp("Page.captureScreenshot", format="png")
            (Path(d) / f"{nom}.png").write_bytes(base64.b64decode(r["data"]))


MAISON = "return [...document.querySelectorAll('button')].some(b=>b.textContent.includes('◉ JARVIS'));"
# Visible = le point au centre de la fenêtre lui appartient (rien ne la recouvre).
VISIBLE = ("const p=document.querySelector('[data-panel=\"%s\"]'); if(!p) return false; const r=p.getBoundingClientRect();"
           "const e=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2); return !!e && p.contains(e);")


async def scenario(page: Page, envoyer) -> None:
    async def media(kind: str, **d) -> None:
        await envoyer({"t": "media", "kind": kind, **d})

    async def maison() -> None:
        await media("maison_cmd", op="ouvrir")
        assert await page.attendre(MAISON), "la Maison ne s'ouvre pas"
        await asyncio.sleep(0.5)

    async def texte(titre: str, **d) -> str:
        await media("display", mode="add", title=titre, panels=[{"type": "text", "title": titre, "text": "contenu", "zone": "L"}], **d)
        return f"dp-0-text-{titre}"

    async def trous() -> list[str]:
        return await page.js("return window.__recus.filter(m=>m.startsWith('trou:'));")

    print("— une fenêtre s'ouvre pendant la Maison", flush=True)
    await maison()
    i = await texte("Note")
    await asyncio.sleep(2)
    await page.image("fenetre-pendant-maison")
    check("une fenêtre ramène à l'interface Jarvis", not await page.js(MAISON))
    check("…et elle se voit", await page.js(VISIBLE % i))

    await maison()
    await media("ui_layout", op="ranger", id=i)
    await asyncio.sleep(0.6)
    check("ranger une fenêtre laisse la Maison", await page.js(MAISON))
    await media("ui_layout", op="rouvrir", id=i)
    check("rouvrir une icône ramène à Jarvis", await page.attendre(VISIBLE % i) and not await page.js(MAISON))

    await maison()
    await media("password_prompt", id="1", reason="test")
    await asyncio.sleep(1.5)
    check("la fenêtre de mot de passe ramène à Jarvis", not await page.js(MAISON))

    print("— ce qui n'ouvre rien laisse la Maison", flush=True)
    await maison()
    await envoyer({"t": "result", "name": "mcp__maison__maison", "text": "12 appareils en marche"})
    await asyncio.sleep(1)
    check("la réponse d'un outil (Jarvis lit le cockpit)", await page.js(MAISON))
    await texte("Note", live="note")
    await asyncio.sleep(1)
    check("une fenêtre déjà là, rafraîchie en direct", await page.js(MAISON))
    await texte("Rejouée", rejeu=True)
    await asyncio.sleep(1)
    check("le rejeu des fenêtres à la reconnexion", await page.js(MAISON))
    await media("ambiance", query="", color="")
    await media("notice", text="bonjour")
    await asyncio.sleep(0.6)
    check("une ambiance, une notice", await page.js(MAISON))

    await texte("Note")
    await asyncio.sleep(1)
    check("mais la même fenêtre redemandée ramène à Jarvis", not await page.js(MAISON) and await page.js(VISIBLE % i))
    await maison()
    check("en Maison, aucune fenêtre ne se voit à travers le cockpit", await page.js(
        "return [...document.querySelectorAll('[data-panel]')].every(p=>getComputedStyle(p).visibility==='hidden');"))

    print("— une appli native et la Maison", flush=True)
    await media("appli", id="calc", nom="Calculatrice", adresse=APPLI)
    await asyncio.sleep(5)
    check("une appli qui s'ouvre ramène à Jarvis", not await page.js(MAISON))
    t = await trous()
    check("…et reçoit sa place", t and t[-1].startswith(f"trou:{APPLI}:") and not t[-1].split(":")[2].startswith("-"), t[-2:])
    await maison()
    await asyncio.sleep(1.5)
    await page.image("maison-avec-appli")
    t = await trous()
    check("la Maison ouverte ensuite range l'appli hors de l'écran", t[-1].startswith(f"trou:{APPLI}:-"), t[-2:])
    check("…sans la fermer", f"trou:{APPLI}:off" not in t)
    check("…et sans trou dans le cockpit", not await page.js("return [...document.querySelectorAll('div')].some(e=>getComputedStyle(e).clipPath.startsWith('path'));"))
    await page.js("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('◉ JARVIS')).click();")
    await asyncio.sleep(3)
    cadre = await page.js("const r=document.querySelector('[data-trou]').getBoundingClientRect();"
                          "return [r.left,r.top,r.width,r.height].map(Math.round).join(',')+','+innerWidth;")
    t = await trous()
    check("de retour à Jarvis, l'appli reprend la place de son cadre", t[-1] == f"trou:{APPLI}:{cadre}", f"{t[-2:]} / {cadre}")
    await media("ui_layout", op="fermer", id="md-appli-calc")
    await asyncio.sleep(1)
    check("fermer le panneau rend l'appli au bureau", (await trous())[-1] == f"trou:{APPLI}:off")


async def main(scenario=scenario) -> int:
    clients: set = set()

    async def pont(ws) -> None:
        clients.add(ws)
        try:
            await ws.wait_closed()
        finally:
            clients.discard(ws)

    async def envoyer(m: dict) -> None:
        for c in list(clients):
            await c.send(json.dumps(m))

    muet = type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(muet, directory=str(OUT)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profil:
        async with websockets.serve(pont, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            nav = subprocess.Popen(["chromium", "--headless=new", "--no-first-run", "--enable-unsafe-swiftshader", "--window-size=1920,1080",
                                    "--remote-debugging-port=0", f"--user-data-dir={profil}", "about:blank"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                f = Path(profil) / "DevToolsActivePort"
                for _ in range(100):
                    if f.exists() and f.read_text().strip():
                        break
                    await asyncio.sleep(0.1)
                cdp = f.read_text().split()[0]
                def onglets():
                    with urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json", timeout=5) as r:
                        return json.load(r)
                cible = next(o for o in await asyncio.to_thread(onglets) if o["type"] == "page")
                async with websockets.connect(cible["webSocketDebuggerUrl"], max_size=None) as ws:
                    page = Page(ws)
                    await page.cdp("Page.enable")
                    await page.cdp("Page.addScriptToEvaluateOnNewDocument", source=(
                        "window.__recus=[];window.webkit={messageHandlers:{jarvis:{postMessage:m=>window.__recus.push(String(m))}}};"))
                    await page.cdp("Page.navigate", url=f"http://127.0.0.1:{web.server_address[1]}/?ws={port}")
                    for _ in range(100):
                        if clients:
                            break
                        await asyncio.sleep(0.2)
                    check("la page se connecte au faux Core", clients)
                    await asyncio.sleep(1)
                    await scenario(page, envoyer)
            finally:
                nav.terminate()
                nav.wait(10)
                web.shutdown()
    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
