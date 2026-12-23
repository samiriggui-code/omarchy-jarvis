"""Un film du check système (22/12), image par image : l'horloge de la page est arrêtée et avancée d'un trentième de seconde
à chaque photo, donc le film est fluide quel que soit l'ordinateur. Faux Core, données d'essai du banc.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/film_controle.py <fichier.mp4>
"""
from __future__ import annotations

import base64
import functools
import http.server
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
from banc import OUT, FauxCore  # noqa: E402
from banc_controle import CHEMIN, CHEMIN_PI, ESPION, SYSTEMES, constat  # noqa: E402
from banc_orbe import Chromium  # noqa: E402

IPS = 30
HORLOGE = """(() => { let t = 0, file = [], n = 0, tenu = false; const vrai = performance.now.bind(performance), raf = window.requestAnimationFrame.bind(window), caf = window.cancelAnimationFrame.bind(window);
performance.now = () => tenu ? t : vrai();
window.requestAnimationFrame = (f) => tenu ? (file.push([++n, f]), n + 1e6) : raf((x) => { if (tenu) file.push([++n, f]); else f(x); });
window.cancelAnimationFrame = (i) => { if (i > 1e6) file = file.filter((x) => x[0] !== i - 1e6); else caf(i); };
window.__tenir = () => { t = vrai(); tenu = true; };
window.__pas = (ms) => { t += ms; const f = file; file = []; for (const [, g] of f) g(t); for (const a of document.getAnimations()) { if (a.playState === 'running') a.pause(); if (a.playState === 'paused') { const fin = a.effect?.getComputedTiming().endTime; a.currentTime = (a.currentTime || 0) + ms; if (fin !== Infinity && a.currentTime >= fin) a.finish(); } } return new Promise((r) => raf(() => r(true))); };
window.__main = (x, y, bas) => { let m = document.getElementById('__main'); if (!m) { m = document.createElement('div'); m.id = '__main'; m.style.cssText = 'position:fixed;left:0;top:0;width:34px;height:34px;margin:-17px;border-radius:50%;z-index:999;pointer-events:none;border:2px solid #fff;background:#ffffff33'; document.body.append(m); } m.style.transform = `translate(${x}px,${y}px) scale(${bas ? .7 : 1})`; m.style.background = bas ? '#ffffff88' : '#ffffff33'; }; })()"""


def main() -> None:
    core = FauxCore()
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(IPS), "-c:v", "mjpeg", "-i", "-", "-vf", "scale=1600:-2", "-c:v", "libx264", "-crf", "21",
                           "-pix_fmt", "yuv420p", "-movflags", "+faststart", sys.argv[1]], stdin=subprocess.PIPE)
    main_ = [1500.0, 860.0]

    def filmer(secondes: float) -> None:
        for _ in range(round(secondes * IPS)):
            c.js(f"window.__pas({1000 / IPS})")
            ff.stdin.write(base64.b64decode(c.appel("Page.captureScreenshot", {"format": "jpeg", "quality": 92}).get("data") or ""))   # type: ignore[union-attr]

    def souris(genre: str, x: float, y: float) -> None:
        c.appel("Input.dispatchMouseEvent", {"type": genre, "x": x, "y": y, "button": "left" if genre != "mouseMoved" or bas[0] else "none", "buttons": int(bas[0]), "clickCount": 1})
        c.js(f"window.__main({x},{y},{str(bas[0]).lower()})")

    bas = [False]

    def aller(x: float, y: float, secondes: float) -> None:
        x0, y0, n = *main_, max(1, round(secondes * IPS))
        for i in range(1, n + 1):
            k = i / n
            k = k * k * (3 - 2 * k)
            souris("mouseMoved", x0 + (x - x0) * k, y0 + (y - y0) * k)
            filmer(1 / IPS)
        main_[:] = [x, y]

    def presser(etat: bool) -> None:
        bas[0] = etat
        souris("mousePressed" if etat else "mouseReleased", *main_)

    def dire(phase: str, **d: object) -> None:
        core.send({"t": "media", "kind": "controle_etat", "phase": phase, **d})
        time.sleep(0.05)

    def chemin(code: str, ch: dict) -> None:
        core.send({"t": "media", "kind": "controle_chemin", "code": code, **ch})
        time.sleep(0.05)

    def ou(sel: str) -> list[float]:
        return c.js(f"(() => {{ const b = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }})()")   # type: ignore[return-value]

    try:
        c.appel("Page.enable")
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": ESPION + HORLOGE})
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(1.5)
        for texte in ("OBSERVATOIRE", "Check"):
            c.js(f"[...document.querySelectorAll('button')].find(b => b.textContent.includes('{texte}')).click()")
            time.sleep(0.8)
        dire("debut", quand=time.time(), systemes=SYSTEMES)
        dire("points", points=[constat(p["code"], p["n"]) for s in SYSTEMES for p in s["p"]])
        dire("fin", erreurs=[8, 5, 33, 7, 5, 3, 1, 3, 2, 2, 3, 6, 7, 15, 8, 7, 2, 2, 2, 2, 2, 3, 2, 4], duree=8.0)
        c.js("window.__tenir()")
        filmer(8.5)                                            # la roue naît et contrôle
        dire("ordre", ordre="resultat")
        filmer(3.4)                                            # ce qui va bien se replie
        aller(1360, 580, 0.7)
        presser(True)
        presser(False)
        filmer(0.3)
        chemin("MAC-1", CHEMIN)
        filmer(4.2)                                            # l'éclatement, puis le détail
        aller(*ou("[data-carte-iso='b-v']"), 0.6)
        presser(True)
        aller(main_[0] + 70, main_[1] - 50, 0.7)
        presser(False)
        filmer(0.4)
        dire("ordre", ordre="ouvrir", code="SAT-2")
        filmer(0.3)
        chemin("SAT-2", CHEMIN_PI)
        filmer(3.6)                                            # le suivant, sans refermer
        aller(1020, 268, 0.7)
        presser(True)
        o = c.js("(() => { const x = document.querySelector('.ro-cible'); return [+x.getAttribute('cx'), +x.getAttribute('cy')]; })()")
        aller(o[0], o[1], 1.3)                                 # la carte est jetée dans l'orbe
        filmer(0.25)
        presser(False)
        core.send({"t": "state", "state": "thinking"})
        filmer(3.6)
    finally:
        ff.stdin.close()   # type: ignore[union-attr]
        ff.wait()
        c.fermer()
        web.shutdown()


if __name__ == "__main__":
    main()
