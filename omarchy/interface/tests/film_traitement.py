"""Les transitions de la constellation, filmées une à une (22/12) : l'horloge ET les minuteurs de la page sont arrêtés, puis avancés d'un
quarantième de seconde à chaque photo ; le film a donc le vrai rythme et se regarde aussi au ralenti. Faux Core, données d'essai.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/film_traitement.py <dossier>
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
from banc_constellation import AGENDA, CHIFFRES, MAILS  # noqa: E402
from banc_orbe import Chromium  # noqa: E402
from banc_mondes import RECHERCHE, apercus, espion, repondre  # noqa: E402
from banc_traitement import DETAILS, REPONSES  # noqa: E402
from film_controle import HORLOGE  # noqa: E402

IPS = 40
MINUTEURS = """(() => { const st = window.setTimeout.bind(window), ct = window.clearTimeout.bind(window), si = window.setInterval.bind(window), ci = window.clearInterval.bind(window); let l = [], n = 1e7, tenu = false;
const mettre = (f, ms, a, tous) => { l.push({ id: ++n, a: performance.now() + (ms || 0), f: () => f(...a), tous }); return n; };
window.setTimeout = (f, ms, ...a) => tenu && typeof f === 'function' ? mettre(f, ms, a, 0) : st(f, ms, ...a); window.setInterval = (f, ms, ...a) => tenu ? mettre(f, ms, a, Math.max(16, ms || 16)) : si(f, ms, ...a);
const oter = (v) => (i) => { if (i > 1e7) l = l.filter((x) => x.id !== i); else v(i); }; window.clearTimeout = oter(ct); window.clearInterval = oter(ci);
const t0 = window.__tenir, p0 = window.__pas; window.__tenir = () => { t0(); tenu = true; };
window.__pas = (ms) => { const t = performance.now() + ms; for (const x of [...l]) if (x.a <= t && l.includes(x)) { if (x.tous) x.a += x.tous; else l = l.filter((y) => y !== x); x.f(); } return p0(ms); }; })();"""


def main() -> None:
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    core = FauxCore()
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()
    ff: list[subprocess.Popen] = []
    main_, bas = [1000.0, 180.0], [False]

    encours = {"nom": "", "t0": 0.0, "n": 0}

    def scene(nom: str) -> None:
        fermer()
        encours.update(nom=nom, t0=c.js("performance.now()"), n=0)
        c.js("window.__jarvisSons = []")
        ff.append(subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(IPS), "-c:v", "mjpeg", "-i", "-", "-vf", "scale=1440:-2", "-c:v", "libx264", "-crf", "24", "-g", "40",
                                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(sortie / f"{nom}.muet.mp4")], stdin=subprocess.PIPE))
        print(nom, flush=True)

    def fermer() -> None:
        """Ferme le film et lui ajoute les sons que la page a vraiment demandés, à leur instant."""
        for f in ff:
            f.stdin.close()   # type: ignore[union-attr]
            f.wait()
        if ff:
            duree = encours["n"] / IPS
            c.js(f"""(() => {{ const s = (window.__jarvisSons || []).map((x) => ({{ ...x, t: (x.t - {encours['t0']}) / 1000 }})); window.__son = null; window.__bandeSon(s, {duree}).then(([g, d]) => {{ const p = new Int16Array(g.length * 2); let m = 0; for (let i = 0; i < g.length; i++) {{ p[2 * i] = Math.max(-1, Math.min(1, g[i])) * 32767; p[2 * i + 1] = Math.max(-1, Math.min(1, d[i])) * 32767; m = Math.max(m, Math.abs(g[i])); }} const o = new Uint8Array(p.buffer); let t = ''; for (let i = 0; i < o.length; i += 32768) t += String.fromCharCode(...o.subarray(i, i + 32768)); window.__son = [m, s.length, btoa(t)]; }}); }})()""")
            t = time.time()
            while not c.js("!!window.__son") and time.time() - t < 30:
                time.sleep(0.2)
            brut = sortie / f"{encours['nom']}.pcm"
            brut.write_bytes(base64.b64decode(c.js("window.__son[2]")))   # type: ignore[arg-type]
            print("  sons :", c.js("window.__son[1]"), "crête :", round(c.js("window.__son[0]"), 2), flush=True)
            muet = sortie / f"{encours['nom']}.muet.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(muet), "-f", "s16le", "-ar", "44100", "-ac", "2", "-i", str(brut), "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(sortie / f"{encours['nom']}.mp4")], check=True)
            muet.unlink()
            brut.unlink()
        ff.clear()

    def pas() -> None:
        c.js(f"window.__pas({1000 / IPS})")

    def filmer(secondes: float) -> None:
        for _ in range(round(secondes * IPS)):
            pas()
            encours["n"] += 1
            ff[0].stdin.write(base64.b64decode(c.appel("Page.captureScreenshot", {"format": "jpeg", "quality": 90}).get("data") or ""))   # type: ignore[union-attr]

    def passer(secondes: float) -> None:
        for _ in range(round(secondes * IPS)):
            pas()

    def souris(genre: str) -> None:
        x, y = main_
        c.appel("Input.dispatchMouseEvent", {"type": genre, "x": x, "y": y, "button": "left" if genre != "mouseMoved" or bas[0] else "none", "buttons": int(bas[0]), "clickCount": 1})
        c.js(f"window.__main({x},{y},{str(bas[0]).lower()})")

    def aller(x: float, y: float, secondes: float) -> None:
        x0, y0, n = *main_, max(1, round(secondes * IPS))
        for i in range(1, n + 1):
            k = i / n
            k = k * k * (3 - 2 * k)
            main_[:] = [x0 + (x - x0) * k, y0 + (y - y0) * k]
            souris("mouseMoved")
            filmer(1 / IPS)

    def presser(etat: bool) -> None:
        bas[0] = etat
        souris("mousePressed" if etat else "mouseReleased")

    def cliquer(sel: str, secondes: float = 0.6) -> None:
        x, y = c.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        aller(x, y, secondes)
        presser(True)
        filmer(0.08)
        presser(False)

    def dit(m: dict) -> None:
        core.send(m)
        time.sleep(0.06)

    def fiche(titre: str) -> str:
        return c.js(f"[...document.querySelectorAll('.co-carte')].find(e => e.querySelector('.co-tete b')?.textContent === {json.dumps(titre)}).dataset.panel")   # type: ignore[return-value]

    try:
        c.appel("Page.enable")
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": HORLOGE + ";" + MINUTEURS})
        espion(c)
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)
        c.js("window.__tenir()")
        passer(0.5)

        scene("1-explorer")
        filmer(0.5)
        cliquer("[data-explorer]", 0.7)
        aller(1500, 200, 0.5)
        filmer(8.0)
        aller(1250, 930, 0.5)
        presser(True)
        aller(700, 930, 1.3)
        presser(False)
        filmer(2.6)

        scene("2-maison")
        filmer(1.2)
        cliquer('[data-corps="maison"] .dp-prise', 0.5)
        repondre(core, "maison")
        filmer(6.4)

        scene("3-web")
        filmer(0.3)
        dit({"t": "text", "role": "user", "text": "Cherche ce qui change en janvier.", "who": ""})
        dit({"t": "state", "state": "thinking"})
        filmer(0.4)
        dit({"t": "tool", "name": "WebSearch", "detail": "nouveautés de janvier"})
        filmer(3.2)
        dit({"t": "result", "name": "WebSearch", "text": RECHERCHE})
        time.sleep(0.2)
        apercus(core)
        dit({"t": "text", "role": "jarvis", "text": "Quatre pages intéressantes. La vidéo résume tout en dix minutes."})
        dit({"t": "state", "state": "speaking"})
        filmer(4.4)
        dit({"t": "state", "state": "idle"})
        filmer(0.4)

        scene("4-avatar")
        filmer(0.2)
        cliquer('[aria-label="Revenir à Jarvis"]', 0.6)
        filmer(4.2)
        cliquer('[data-corps="personas"] .dp-prise', 0.8)
        repondre(core, "personas")
        filmer(7.0)
        fermer()
        if len(sys.argv) > 2:        # la cinématique seule
            return
        c.js("document.querySelector('[data-explorer]').click()")
        passer(5)

        scene("5-chercher")
        filmer(0.5)
        dit({"t": "state", "state": "listening"})
        filmer(0.6)
        dit({"t": "text", "role": "user", "text": "Prépare ma journée : le programme, la maison et les nouvelles.", "who": ""})
        dit({"t": "state", "state": "thinking"})
        filmer(0.4)
        for nom, attente in (("agenda", 1.3), ("house_devices", 0.5), ("web_search", 0.5), ("github_status", 2.4)):
            dit({"t": "tool", "name": f"mcp__jarvis__{nom}", "detail": DETAILS.get(nom, "")})
            filmer(attente)

        scene("6-trouver")
        for nom, attente in (("house_devices", 1.0), ("web_search", 0.6), ("github_status", 0.4), ("agenda", 1.0)):
            dit({"t": "result", "name": f"mcp__jarvis__{nom}", "text": REPONSES[nom]})
            filmer(attente)
        dit({"t": "media", **AGENDA})
        dit({"t": "text", "role": "jarvis", "text": "Trois rendez-vous aujourd'hui. La télé du salon est restée allumée."})
        dit({"t": "state", "state": "speaking"})
        filmer(2.2)
        dit({"t": "state", "state": "idle"})
        filmer(5.4)

        scene("7-orbe-descend")
        filmer(0.3)
        ident = fiche("Rendez-vous")
        cliquer(f'[data-panel="{ident}"] [data-acte="taille"]', 0.8)
        filmer(2.0)
        cliquer(f'[data-panel="{ident}"] [data-acte="taille"]', 0.5)
        filmer(1.9)

        dit({"t": "media", **MAILS})
        dit({"t": "media", **CHIFFRES})
        passer(3)
        scene("8-fiches")
        filmer(0.2)
        autre = fiche("Électricité")
        cliquer(f'[data-panel="{autre}"] [data-acte="plan"]', 0.7)
        filmer(1.0)
        cliquer(f'[data-panel="{autre}"] .co-corps', 0.4)
        filmer(0.9)
        cliquer(f'[data-panel="{autre}"] [data-acte="replier"]', 0.5)
        filmer(0.8)
        cliquer(f'[data-panel="{autre}"] [data-acte="replier"]', 0.2)
        filmer(0.8)
        tete = json.dumps(f'[data-panel="{autre}"] .co-tete')
        x, y = c.js(f"(() => {{ const r = document.querySelector({tete}).getBoundingClientRect(); return [r.x + 60, r.y + 22]; }})()")
        aller(x, y, 0.4)
        presser(True)
        o = c.js("(() => { const r = document.querySelector('[data-orbe-boite]').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        aller(*o, 1.1)
        filmer(0.3)
        presser(False)
        filmer(1.5)

        scene("9-timeline")
        aller(700, 300, 0.2)
        r = c.js("(() => { const r = document.querySelector('[data-timeline]').getBoundingClientRect(); return [r.x + 8, r.bottom - 40]; })()")
        aller(*r, 0.8)
        filmer(0.7)
        sel = f'[data-moment="{autre}"]'
        x, y = c.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.x + 90, r.y + 24]; }})()")
        aller(90, r[1], 0.3)
        aller(x, y, 0.4)
        filmer(0.3)
        presser(True)
        filmer(0.08)
        presser(False)
        filmer(0.6)
        aller(960, 170, 0.6)
        filmer(1.4)
        fermer()
    finally:
        c.fermer()
        web.shutdown()


if __name__ == "__main__":
    main()
