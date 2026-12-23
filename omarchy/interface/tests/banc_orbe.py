"""Mesure et captures de l'orbe de Jarvis, ancienne et nouvelle (21/12, SPEC-ORBE.md §5), sur la VRAIE page compilée
(out/) servie en local, dans un Chromium À PART (profil temporaire, sans fenêtre, GPU Intel par ANGLE) : le moteur du
HUD, sans toucher à celui du HUD. Le faux Core de tests/banc.py donne l'état (repos, écoute, réflexion, parole) et,
en parole, un niveau de voix.

Pour chaque orbe et chaque état : images rendues par seconde (dessins du canevas de l'orbe), intervalle au 95e
centile, images de plus de 33 ms, CPU de Chromium (% d'un cœur, tous ses processus) et occupation du GPU
(1 − part du temps en veille RC6, toute la machine : le bureau et le HUD en service comptent aussi). Puis une capture.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_orbe.py <dossier de sortie> [secondes]
    variantes : JARVIS_BANC_VARIANTES="ancienne,nouvelle,nouvelle&orbe_points=20000" (défaut : ancienne,nouvelle)
"""
from __future__ import annotations

import base64
import functools
import http.server
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
sys.path.insert(0, str(ICI.parent))
from banc import OUT, FauxCore  # noqa: E402
from vue_chromium import _WS  # noqa: E402

GT = next(Path("/sys/class/drm").glob("card*/gt/gt0"), None)
TICK = os.sysconf("SC_CLK_TCK")
ETATS = (("repos", "idle"), ("ecoute", "listening"), ("reflexion", "thinking"), ("parole", "speaking"))
PORT_CDP = int(os.environ.get("JARVIS_BANC_CDP", "9477"))

# Compte les dessins de chaque canevas WebGL (une image de l'orbe = un dessin de ses points).
COMPTEUR = """(() => {
if (!window.__dessins) {
  window.__dessins = new Map();
  for (const P of [WebGLRenderingContext.prototype, window.WebGL2RenderingContext && WebGL2RenderingContext.prototype]) {
    if (!P) continue;
    const vrai = P.drawArrays;
    P.drawArrays = function (...a) {
      const c = this.canvas; let l = window.__dessins.get(c);
      if (!l) { l = []; window.__dessins.set(c, l); }
      l.push(performance.now());
      return vrai.apply(this, a);
    };
  }
}
for (const l of window.__dessins.values()) l.length = 0;
return true; })()"""
RELEVE = """(() => {
let best = null;
for (const [c, l] of window.__dessins) if (c.isConnected && (!best || l.length > best[1].length)) best = [c, l];
if (!best) return null;
const r = best[0].getBoundingClientRect(), t = best[1], iv = [];
for (let i = 1; i < t.length; i++) iv.push(t[i] - t[i - 1]);
return {n: t.length, iv, rect: [r.left, r.top, r.width, r.height]}; })()"""


class Chromium:
    def __init__(self) -> None:
        self.profil = tempfile.mkdtemp(prefix="chromium-banc-orbe-")
        self.proc = subprocess.Popen(
            ["chromium", "--headless=new", "--enable-gpu", "--use-angle=gl", f"--user-data-dir={self.profil}",
             f"--remote-debugging-port={PORT_CDP}", "--window-size=1920,1080", "--no-first-run", "--disable-extensions",
             "--disable-background-timer-throttling", "--autoplay-policy=no-user-gesture-required", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cibles: list = []
        for _ in range(100):
            try:
                cibles = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT_CDP}/json"))
                break
            except OSError:
                time.sleep(0.1)
        self.ws = _WS(next(c["webSocketDebuggerUrl"] for c in cibles if c["type"] == "page"))
        self.n = 0

    def appel(self, methode: str, params: dict | None = None) -> dict:
        self.n += 1
        self.ws.envoyer(json.dumps({"id": self.n, "method": methode, "params": params or {}}))
        while True:
            r = json.loads(self.ws.recevoir())
            if r.get("id") == self.n:
                return r.get("result", {})

    def js(self, code: str) -> object:
        r = self.appel("Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    def pids(self) -> list[int]:
        enfants: dict[int, list[int]] = {}
        for d in Path("/proc").iterdir():
            if d.name.isdigit():
                try:
                    ppid = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
                except (OSError, IndexError, ValueError):
                    continue
                enfants.setdefault(ppid, []).append(int(d.name))
        out, pile = [], [self.proc.pid]
        while pile:
            p = pile.pop()
            out.append(p)
            pile += enfants.get(p, [])
        return out

    def fermer(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(5)
        shutil.rmtree(self.profil, ignore_errors=True)      # 150 Mo par passage : 276 profils ont rempli /tmp le 22/12


def cpu_ticks(pids: list[int]) -> int:
    s = 0
    for p in pids:
        try:
            f = Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()
            s += int(f[11]) + int(f[12])
        except (OSError, IndexError, ValueError):
            pass
    return s


def rc6() -> float:
    return float((GT / "rc6_residency_ms").read_text()) if GT else math.nan


def centile(v: list[float], q: float) -> float:
    return sorted(v)[min(len(v) - 1, int(q * len(v)))] if v else math.nan


def parole(t: float) -> float:
    """Un niveau de voix crédible : syllabes vers 6 Hz, phrases de 2,5 s, souffle entre les deux."""
    phrase = 1.0 if (t % 3.2) < 2.5 else 0.08
    return max(0.0, phrase * (0.35 + 0.35 * abs(math.sin(t * math.pi * 6)) + 0.1 * math.sin(t * 2.3)))


def attendre(core: FauxCore, etat: str, secondes: float) -> None:
    t0 = time.time()
    while time.time() - t0 < secondes:
        if etat == "speaking":
            core.send({"t": "level", "v": parole(time.time())})
        time.sleep(0.033)


def mesurer(c: Chromium, core: FauxCore, etat: str, secondes: float) -> dict:
    core.send({"t": "state", "state": etat})
    attendre(core, etat, 2.0)                    # l'orbe prend l'état
    c.js(COMPTEUR)
    pids = c.pids()
    c0, g0, w0 = cpu_ticks(pids), rc6(), time.time()
    attendre(core, etat, secondes)
    c1, g1, w1 = cpu_ticks(pids), rc6(), time.time()
    r = c.js(RELEVE) or {}
    iv, duree = r.get("iv") or [], w1 - w0
    return {
        "images_s": round(r.get("n", 0) / duree, 1),
        "p95_ms": round(centile(iv, 0.95), 1),
        "plus_de_33ms": sum(1 for x in iv if x > 33.4),
        "cpu_pct": round(100 * (c1 - c0) / TICK / duree, 1),
        "gpu_pct": round(100 * (1 - (g1 - g0) / 1000 / duree), 1) if GT else None,
        "rect": r.get("rect"),
    }


def capture(c: Chromium, rect: list[float] | None, sortie: Path) -> bool:
    params: dict = {"format": "png"}
    if rect:
        m = 30
        params["clip"] = {"x": max(0, rect[0] - m), "y": max(0, rect[1] - m), "width": rect[2] + 2 * m,
                          "height": rect[3] + 2 * m, "scale": 1}
    data = c.appel("Page.captureScreenshot", params).get("data")
    if not data:
        return False
    sortie.write_bytes(base64.b64decode(data))
    return True


def main() -> None:
    sortie = Path(sys.argv[1])
    secondes = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0
    sortie.mkdir(parents=True, exist_ok=True)
    variantes = os.environ.get("JARVIS_BANC_VARIANTES", "ancienne,nouvelle").split(",")
    core = FauxCore()
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}),
                          directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()
    resultats: dict[str, dict] = {}
    try:
        renderer = c.js("(() => { const g = document.createElement('canvas').getContext('webgl'); "
                        "const e = g && g.getExtension('WEBGL_debug_renderer_info'); "
                        "return e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : 'inconnu'; })()")
        print("GPU :", renderer, flush=True)
        for v in variantes:
            core.client = None
            c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&orbe={v}"})
            t = time.time()
            while (not core.client or not c.js("!!document.querySelector('canvas')")) and time.time() - t < 20:
                time.sleep(0.2)
            time.sleep(3.0)
            resultats[v] = {"_gpu": renderer}
            for nom, etat in ETATS:
                m = mesurer(c, core, etat, secondes)
                png = f"{v.replace('&', '_').replace('=', '-')}-{nom}.png"
                m["capture"] = png if capture(c, m.get("rect"), sortie / png) else None
                resultats[v][nom] = m
                print(v, nom, {k: m[k] for k in ("images_s", "p95_ms", "plus_de_33ms", "cpu_pct", "gpu_pct")}, flush=True)
    finally:
        c.fermer()
        web.shutdown()
    (sortie / "mesures.json").write_text(json.dumps(resultats, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
