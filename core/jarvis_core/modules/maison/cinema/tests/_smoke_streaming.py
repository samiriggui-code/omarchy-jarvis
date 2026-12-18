"""Netflix / Prime / Disney+ / HBO Max dans l'interface (12/10) : services, pilotage par le canal de débogage de Chromium
(état réel, pause, reprise) sur un VRAI Chromium sans fenêtre lisant une vidéo locale, aiguillage de « pause / reprends »,
fenêtre reconnue comme celle de Jarvis, HBO Max sur la télé. Rien ne s'affiche à l'écran.

    cd core && .venv/bin/python -m jarvis_core.tests streaming
"""
from __future__ import annotations

import asyncio
import functools
import http.server
import json
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from jarvis_core.socle.util import ui_hook
from jarvis_core.socle.util import workspaces
from jarvis_core.modules.bureau.systeme import apps_tools
from jarvis_core.modules.maison.cinema import streaming_tools as S
from jarvis_core.modules.maison.cinema import tv_tools

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def txt(r: dict) -> str:
    return r["content"][0]["text"]


def main() -> int:
    # Services et adresses
    check("« hbo max », « amazon », « disney+ » reconnus", (S.service_de("hbo max"), S.service_de("amazon"), S.service_de("Disney+"))
          == ("max", "prime", "disney"))
    check("un titre ouvre la recherche du service", S.url_de("netflix", "La Casa de Papel") == "https://www.netflix.com/search?q=La%20Casa%20de%20Papel")
    check("sans titre : l'accueil", S.url_de("max") == "https://play.hbomax.com")
    check("HBO Max sur la télé du salon", (tv_tools.find_app("mets hbo max sur la télé") or ("",))[0] == "HBO Max")
    check("un Chromium ordinaire reste au propriétaire (seul le profil streaming est à Jarvis)",
          workspaces.owner_of({"address": "0x1", "class": "chromium", "title": "Netflix", "pid": 0})[0] == "inconnu")

    # Pilotage réel : Chromium sans fenêtre, une page avec une vidéo
    mp4 = sorted((Path.home() / ".cache/jarvis/youtube").glob("*.mp4"), key=lambda f: f.stat().st_size)
    if not mp4 or not shutil.which("chromium"):
        print("  (pas de vidéo en cache ou pas de Chromium : pilotage réel non testé)")
    else:
        d = Path(tempfile.mkdtemp(prefix="jarvis-stream-test-"))
        shutil.copy(mp4[0], d / "v.mp4")
        (d / "index.html").write_text('<title>Film test</title><video src="v.mp4" autoplay muted playsinline></video>')
        h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(d))
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        S.PORT = 19339
        proc = subprocess.Popen(["chromium", "--headless=new", f"--user-data-dir={d / 'profil'}", f"--remote-debugging-port={S.PORT}",
                                 "--autoplay-policy=no-user-gesture-required", "--no-first-run",
                                 f"http://127.0.0.1:{srv.server_address[1]}/index.html"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            t0 = time.time()
            e = None
            while time.time() - t0 < 20:
                e = asyncio.run(S.etat())
                if e and e.get("lecture"):
                    break
                time.sleep(0.5)
            check("état réel lu dans la page : en lecture, titre", bool(e) and e.get("lecture") is True and e.get("titre") == "Film test", str(e))
            e = asyncio.run(S.commande("pause"))
            check("pause → la vidéo est réellement en pause", bool(e) and e.get("lecture") is False, str(e))
            e = asyncio.run(S.commande("resume"))
            check("reprise → la vidéo rejoue", bool(e) and e.get("lecture") is True, str(e))

            # « pause » dite pendant que la fenêtre de streaming est dans l'interface → aiguillée vers elle
            ui_hook.etat_interface, ui_hook.interface_visible = {}, True
            ui_hook.maj_etat({"fenetres": [{"id": "md-streaming", "type": "streaming", "titre": "Netflix", "zone": "R", "lecture": None, "age_s": 5}]})
            r = asyncio.run(apps_tools.player.handler({"action": "pause"}))
            check("« pause » (outil player) → pause RÉELLE de Netflix & co, état en retour", not r.get("is_error") and txt(r).startswith("en pause"), txt(r))
            r = asyncio.run(apps_tools.player.handler({"action": "resume"}))
            check("« reprends » → en lecture", not r.get("is_error") and txt(r).startswith("en lecture"), txt(r))
        finally:
            proc.terminate(); proc.wait(10); srv.shutdown()
            ui_hook.etat_interface = {}
            shutil.rmtree(d, ignore_errors=True)
    S.PORT = 19340   # aucun Chromium : pas de fenêtre
    check("sans fenêtre de streaming : état « aucune »", asyncio.run(S.etat()) is None)
    r = asyncio.run(S.streaming.handler({"action": "pause"}))
    check("pause sans fenêtre → erreur claire", r.get("is_error") and "aucune" in txt(r), txt(r))

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
