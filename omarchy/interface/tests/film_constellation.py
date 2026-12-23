"""Un film de l'interface en constellation (22/12), image par image : l'horloge de la page est arrêtée et avancée d'un trentième de seconde
à chaque photo, donc le film est fluide quel que soit l'ordinateur. Faux Core, données d'essai du banc.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/film_constellation.py <fichier.mp4>
"""
from __future__ import annotations

import base64
import functools
import http.server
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
from film_controle import HORLOGE  # noqa: E402

IPS = 30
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

    def dit(m: dict) -> None:
        core.send(m)
        time.sleep(0.05)

    def tour(question: str, fenetre: dict, reponse: str) -> None:
        dit({"t": "state", "state": "listening"})
        filmer(0.7)
        dit({"t": "text", "role": "user", "text": question, "who": ""})
        dit({"t": "state", "state": "thinking"})
        filmer(1.1)
        dit({"t": "media", **fenetre})
        dit({"t": "text", "role": "jarvis", "text": reponse})
        dit({"t": "state", "state": "speaking"})
        filmer(2.5)

    try:
        c.appel("Page.enable")
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": HORLOGE})
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(1.5)
        c.js("window.__tenir()")
        filmer(1)
        tour("J'ai des mails ?", MAILS, "Deux mails attendent une réponse.")
        tour("Et mon programme ?", AGENDA, "Trois rendez-vous, le premier à dix heures trente.")
        tour("Montre la consommation.", CHIFFRES, "Samedi a été le jour le plus gourmand.")
        dit({"t": "state", "state": "idle"})
        filmer(0.8)
        a = c.js("(() => { const r = document.querySelector('[data-panel^=ag-] .co-tete').getBoundingClientRect(); return [r.left + 90, r.top + 22]; })()")
        aller(*a, 0.7)
        presser(True)
        aller(a[0] - 60, a[1] + 60, 0.8)                       # la poser ailleurs
        presser(False)
        filmer(0.5)
        a = c.js("(() => { const r = document.querySelector('[data-panel^=mail-] .co-tete').getBoundingClientRect(); return [r.left + 90, r.top + 22]; })()")
        o = c.js("(() => { const r = document.querySelector('.co-cible').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        aller(*a, 0.6)
        presser(True)
        aller(o[0], o[1], 1.2)                                 # la ranger dans l'orbe
        filmer(0.3)
        presser(False)
        filmer(0.45)
        time.sleep(0.5)
        filmer(2.2)
    finally:
        ff.stdin.close()   # type: ignore[union-attr]
        ff.wait()
        c.fermer()
        web.shutdown()


if __name__ == "__main__":
    main()
