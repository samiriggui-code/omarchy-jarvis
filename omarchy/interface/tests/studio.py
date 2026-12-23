"""Un studio pour filmer la vraie page image par image : horloge tenue, main visible, sons de la page montés dans la vidéo."""
from __future__ import annotations

import base64
import functools
import http.server
import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from banc import OUT, FauxCore  # noqa: E402
from banc_maison import Service  # noqa: E402
from banc_mondes import espion  # noqa: E402
from banc_orbe import Chromium  # noqa: E402
from film_controle import HORLOGE  # noqa: E402
from film_traitement import MINUTEURS  # noqa: E402

IPS = 30


class Studio:
    def __init__(self, sortie: Path, page: str, taille: tuple[int, int], preparer: Callable[[Chromium], None], pret: str) -> None:
        self.sortie, self.muet, self.core = sortie, sortie.with_suffix(".muet.mp4"), FauxCore()
        h = functools.partial(Service, directory=str(OUT))
        self.web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.c, self.n, self.main, self.geste = Chromium(), 0, [taille[0] * 0.9, taille[1] * 0.85], []
        self.c.appel("Page.enable")
        self.c.appel("Emulation.setDeviceMetricsOverride", {"width": taille[0], "height": taille[1], "deviceScaleFactor": 1, "mobile": False})
        self.c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": HORLOGE + ";" + MINUTEURS})
        espion(self.c)
        preparer(self.c)
        self.c.appel("Page.navigate", {"url": f"http://127.0.0.1:{self.web.server_address[1]}/?ws={self.core.port}&{page}"})
        t = time.time()
        while (not self.core.client or not self.c.js(pret)) and time.time() - t < 20:
            time.sleep(0.05)
        self.c.js("window.__tenir()")
        self.t0 = self.c.js("performance.now()")
        self.c.js("window.__jarvisSons = []")
        self.ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(IPS), "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-crf", "26", "-g", "30", "-pix_fmt", "yuv420p", str(self.muet)], stdin=subprocess.PIPE)

    def _souris(self, genre: str, bas: bool) -> None:
        x, y = self.main
        self.c.appel("Input.dispatchMouseEvent", {"type": genre, "x": x, "y": y, "button": "left" if genre != "mouseMoved" or bas else "none", "buttons": int(bas), "clickCount": 1})
        self.c.js(f"window.__main({x},{y},{str(bas).lower()})")

    def image(self) -> None:
        if self.geste:
            g = self.geste[0]
            p = self.c.js(f"(() => {{ const e = document.querySelector({json.dumps(g['c'])}); if (!e) return null; const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()") if isinstance(g["c"], str) else g["c"]
            if g["i"] >= g["n"] or not p:
                self.geste.clear()
                if p and g["clic"]:
                    self._souris("mousePressed", True)
                    self._souris("mouseReleased", False)
            else:
                g["i"] += 1
                k = g["i"] / g["n"]
                k = k * k * (3 - 2 * k)
                self.main[:] = [g["de"][i] + (p[i] - g["de"][i]) * k for i in (0, 1)]
                self._souris("mouseMoved", False)
        self.c.js(f"window.__pas({1000 / IPS})")
        self.ff.stdin.write(base64.b64decode(self.c.appel("Page.captureScreenshot", {"format": "jpeg", "quality": 92}).get("data") or ""))   # type: ignore[union-attr]
        self.n += 1

    def tourner(self, secondes: float) -> None:
        for _ in range(round(secondes * IPS)):
            self.image()

    def toucher(self, cible: str | tuple[float, float], secondes: float = 0.6, clic: bool = True) -> None:
        self.geste[:] = [{"c": cible, "n": max(1, round(secondes * IPS)), "i": 0, "de": list(self.main), "clic": clic}]
        self.tourner(secondes + 2 / IPS)

    def glisser(self, vers: tuple[float, float], secondes: float) -> None:
        """Le doigt appuie là où il est, traîne, et lâche."""
        de, n = list(self.main), round(secondes * IPS)
        self._souris("mousePressed", True)
        for i in range(n):
            k = (i + 1) / n
            k = k * k * (3 - 2 * k)
            self.main[:] = [de[j] + (vers[j] - de[j]) * k for j in (0, 1)]
            self._souris("mouseMoved", True)
            self.image()
        self._souris("mouseReleased", False)

    def dire(self, m: dict) -> None:
        self.core.send(m)
        time.sleep(0.05)

    def finir(self) -> float:
        self.ff.stdin.close()   # type: ignore[union-attr]
        self.ff.wait()
        d = self.n / IPS
        self.c.js(f"""(() => {{ const s = (window.__jarvisSons || []).map((x) => ({{ ...x, t: (x.t - {self.t0}) / 1000 }})); window.__son = null; window.__bandeSon(s, {d}).then(([g, e]) => {{ const p = new Int16Array(g.length * 2); for (let i = 0; i < g.length; i++) {{ p[2 * i] = Math.max(-1, Math.min(1, g[i])) * 32767; p[2 * i + 1] = Math.max(-1, Math.min(1, e[i])) * 32767; }} window.__o = new Uint8Array(p.buffer); window.__son = window.__o.length; }}); }})()""")
        t = time.time()
        while not self.c.js("!!window.__son") and time.time() - t < 60:
            time.sleep(0.3)
        brut = self.sortie.with_suffix(".pcm")
        with brut.open("wb") as f:
            for a in range(0, self.c.js("window.__son"), 3_000_000):   # type: ignore[arg-type]
                f.write(base64.b64decode(self.c.js(f"(() => {{ let t = ''; const o = window.__o.subarray({a}, {a + 3_000_000}); for (let i = 0; i < o.length; i += 32768) t += String.fromCharCode(...o.subarray(i, i + 32768)); return btoa(t); }})()")))   # type: ignore[arg-type]
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(self.muet), "-f", "s16le", "-ar", "44100", "-ac", "2", "-i", str(brut), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-af", f"afade=t=out:st={d - 1:.2f}:d=1", "-t", f"{d:.2f}", "-movflags", "+faststart", str(self.sortie)], check=True)
        return d

    def fermer(self) -> None:
        self.c.fermer()
        self.web.shutdown()
