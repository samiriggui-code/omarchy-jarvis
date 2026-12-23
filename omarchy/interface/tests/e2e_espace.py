#!/usr/bin/env python3
"""Lot 1 de bout en bout : la vraie page, dans un Chromium sans écran, à plusieurs tailles d'écran.
  core/.venv/bin/python omarchy/interface/tests/e2e_espace.py [dossier de compilation]
  E2E_PLACES=fichier.json : écrit les places des fenêtres par taille (comparaison avant/après une modification).
  E2E_IMAGES=dossier : une capture par taille.
Vérifie, pour chaque taille : fenêtres dans l'écran, au-dessus de la barre du bas, aucune sur une autre, 2 par colonne au
plus, l'orbe dégagée (rayon protégé de JarvisHolo : 365·k) ; puis l'évènement `jarvis-ecrans` de la surcouche.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_vues as e  # noqa: E402

VIS = ("return [...document.querySelectorAll('[data-panel]')].filter(p=>!p.dataset.cachee).map(p=>{const r=p.getBoundingClientRect();"
       "return [p.dataset.panel,Math.round(r.left),Math.round(r.top),Math.round(r.right),Math.round(r.bottom)]})")
TAILLES = [(1920, 1080), (1280, 720), (1366, 768), (2560, 1440), (3440, 1440), (1024, 768), (1280, 1024)]


async def scenario(page, envoyer) -> None:
    places: dict[str, list] = {}

    async def media(kind, **d):
        await envoyer({"t": "media", "kind": kind, **d})

    for i, (W, H) in enumerate(TAILLES):
        await page.cdp("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=1, mobile=False)
        await asyncio.sleep(0.6)
        await media("display", mode="replace", title=f"Essai {W}×{H}",
                    panels=[{"type": "text", "title": f"F{i}{z}{n}", "text": "contenu de la fenêtre " * 10, "zone": z}
                            for z in "LR" for n in range(2)])
        await asyncio.sleep(4.0)                         # entrées (avec délais) finies : la fenêtre est posée à plat
        v = await page.js(VIS)
        dims = await page.js("return [innerWidth,innerHeight]")
        await page.image(f"espace-{W}x{H}")
        places[f"{W}x{H}"] = sorted(v)
        k = min(W / 1920, H / 1080)
        cx, protege = W / 2, 365 * k
        e.check(f"{W}×{H} : la page a cette taille", dims == [W, H], dims)
        e.check(f"{W}×{H} : des fenêtres visibles", len(v) >= 2, v)
        ch = [(a[0], b[0]) for j, a in enumerate(v) for b in v[j + 1:] if a[1] < b[3] and b[1] < a[3] and a[2] < b[4] and b[2] < a[4]]
        e.check(f"{W}×{H} : aucune fenêtre sur une autre", not ch, ch)
        e.check(f"{W}×{H} : dans l'écran, au-dessus de la barre",
                all(x[1] >= 0 and x[2] >= 0 and x[3] <= W and x[4] <= H - 55 for x in v), v)
        e.check(f"{W}×{H} : l'orbe dégagée", all(x[3] <= cx - protege + 1 or x[1] >= cx + protege - 1 for x in v),
                (round(cx - protege), round(cx + protege), v))
        e.check(f"{W}×{H} : 2 par colonne au plus", sum(x[3] <= cx for x in v) <= 2 and sum(x[1] >= cx for x in v) <= 2, v)

    if f := os.environ.get("E2E_PLACES"):
        Path(f).write_text(json.dumps(places, indent=1))

    det = {"ecrans": [{"nom": "DP-2", "id": 0, "l": 1920, "h": 1080, "lp": 1920, "hp": 1080, "x": 0, "y": 0, "echelle": 1,
                       "hz": 60, "actif": True, "reserve": [0, 26, 0, 0]}], "hud": "DP-2"}
    await page.js(f"window.dispatchEvent(new CustomEvent('jarvis-ecrans',{{detail:{json.dumps(det)}}}))")
    lu = await page.js("return window.__jarvisEcrans ? window.__jarvisEcrans() : null")
    e.check("jarvis-ecrans : la page connaît les écrans", lu and lu["hud"] == "DP-2" and len(lu["ecrans"]) == 1, lu)
    await page.js("window.dispatchEvent(new CustomEvent('jarvis-ecrans',{detail:{rien:1}}))")
    lu2 = await page.js("return window.__jarvisEcrans ? window.__jarvisEcrans() : null")
    e.check("jarvis-ecrans : un message mal formé est ignoré", lu2 == lu, lu2)


if __name__ == "__main__":
    sys.exit(asyncio.run(e.main(scenario)))
