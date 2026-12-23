"""Banc du visage : l'orbe devient visage, il parle, il redevient l'orbe ; et le film, avec une vraie voix.

    /usr/bin/python3 tests/banc_visage.py <dossier>                     les contrôles, en temps réel
    /usr/bin/python3 tests/banc_visage.py <sortie.mp4> <voix.wav> [début] [durée]    le film
La forme de la bouche est calculée par le Core (jarvis_core/boucle/bouche.py), comme en vrai.
"""
from __future__ import annotations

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
from banc_constellation import ORBE  # noqa: E402
from banc_orbe import Chromium, capture  # noqa: E402

CORE = ICI.parents[2] / "core"


def film(sortie: Path, voix: Path, debut: float, duree: float) -> None:
    from studio import IPS, Studio

    code = "import sys, wave, json, numpy as np; from jarvis_core.boucle.bouche import suivre; w = wave.open(sys.argv[1]); r = w.getframerate(); w.setpos(int(float(sys.argv[2]) * r)); x = np.frombuffer(w.readframes(int(float(sys.argv[3]) * r)), np.int16)[::w.getnchannels()]; print(json.dumps(suivre(x, r, int(sys.argv[4]))))"
    f = json.loads(subprocess.run([str(CORE / ".venv/bin/python"), "-c", code, str(voix), str(debut), str(duree), str(IPS)], cwd=CORE, capture_output=True, text=True, check=True).stdout)
    s = Studio(sortie.with_name("muet-" + sortie.name), "scene=vivante", (1600, 1000), lambda c: None, "!!document.querySelector('[data-orbe-boite] canvas')")
    try:
        s.tourner(1.6)
        s.toucher("[data-visage-bouton]", 0.7)
        s.tourner(3)
        s.dire({"t": "state", "state": "listening"})
        s.tourner(1.4)
        s.dire({"t": "state", "state": "thinking"})
        s.tourner(1.6)
        s.dire({"t": "state", "state": "speaking"})
        t0 = s.n / IPS
        for b in f:
            s.dire({"t": "bouche", "f": b})
            s.image()
        s.dire({"t": "bouche", "f": [0, 0, 0, 0]})
        s.dire({"t": "state", "state": "idle"})
        s.tourner(2.6)
        s.toucher("[data-visage-bouton]", 0.6)
        s.tourner(2.4)
        s.finir()
    finally:
        s.fermer()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(s.sortie), "-ss", str(debut), "-t", str(duree), "-i", str(voix), "-filter_complex", f"[1:a]adelay={int(t0 * 1000)}:all=1,apad[v];[0:a]volume=0.5[s];[s][v]amix=inputs=2:duration=first:normalize=0[a]", "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(sortie)], check=True)
    print("FINI", sortie)


def main() -> None:
    if len(sys.argv) > 2:
        film(Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 0.0, float(sys.argv[4]) if len(sys.argv) > 4 else 12.0)
        return
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    core, erreurs = FauxCore(), []
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()

    def verifier(cond: object, msg: str, detail: object = "") -> None:
        print("  OK   " if cond else "  ÉCHEC", msg, "" if cond else detail, flush=True)
        if not cond:
            erreurs.append(msg)

    bouche = lambda: float(c.js("document.querySelector('[data-visage]')?.dataset.bouche || -1"))  # noqa: E731
    try:
        c.appel("Page.enable")
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__e = []; addEventListener('error', (e) => __e.push(e.message)); const ce = console.error; console.error = (...a) => { __e.push(a.map(String).join(' ').slice(0, 900)); ce(...a); };"})
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        time.sleep(5)
        o0 = c.js(ORBE)
        verifier(not c.js("!!document.querySelector('[data-visage]')"), "au départ, l'orbe seule")
        core.send({"t": "media", "kind": "visage", "montrer": True})
        for i, d in enumerate((0.7, 0.6, 0.7)):
            time.sleep(d)
            capture(c, None, sortie / f"1-naissance-{i}.png")
        time.sleep(1.6)
        capture(c, None, sortie / "2-visage.png")
        verifier(c.js("document.querySelector('[data-visage]')?.dataset.plein") == "1.00", "Jarvis le demande : le visage est là")
        verifier(bouche() < 0.03, "il se tait : bouche fermée", bouche())
        core.send({"t": "state", "state": "speaking"})
        for _ in range(12):
            core.send({"t": "bouche", "f": [0.9, 0, 0.1, 0]})
            time.sleep(1 / 30)
        verifier(bouche() > 0.6, "il dit « a » : la bouche s'ouvre", bouche())
        capture(c, None, sortie / "3-a.png")
        time.sleep(0.6)
        verifier(bouche() < 0.06, "le son s'arrête, la bouche se ferme", bouche())
        ips = c.js("new Promise(r => { let n = 0, t = performance.now(); const f = () => { n++; performance.now() - t < 1500 ? requestAnimationFrame(f) : r(Math.round(n / 1.5)); }; f(); })")
        verifier(ips >= 50, f"fluide : {ips} images par seconde", ips)
        core.send({"t": "state", "state": "idle"})
        core.send({"t": "media", "kind": "visage", "montrer": False})
        time.sleep(2.6)
        capture(c, None, sortie / "4-orbe.png")
        verifier(not c.js("!!document.querySelector('[data-visage]')") and c.js(ORBE) == o0, "il redevient l'orbe, à la même place et à la même taille", (o0, c.js(ORBE)))
        c.js("document.querySelector('[data-visage-bouton]').click()")
        time.sleep(0.5)
        c.js("document.querySelector('[data-visage-bouton]').click()")
        time.sleep(2)
        verifier(not c.js("!!document.querySelector('[data-visage]')"), "changer d'avis en route : il revient à l'orbe sans rester à moitié")
        verifier(not c.js("window.__e.length"), "aucune erreur dans la page", c.js("window.__e"))
    finally:
        c.fermer()
        web.shutdown()
    print("tout est bon" if not erreurs else f"{len(erreurs)} échec(s)")
    sys.exit(bool(erreurs))


if __name__ == "__main__":
    main()
