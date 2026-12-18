#!/usr/bin/env python3
"""Défilement des fenêtres de l'interface (12/10) : la bibliothèque de films (230 affiches) défile jusqu'au bout, par
Jarvis (ui_layout « defiler », sans souris) comme à la vraie molette ; la position remonte dans l'état envoyé au Core.

    /usr/bin/python3 omarchy/interface/tests/e2e_defilement.py      (après npm run build)
"""
from __future__ import annotations

import json
import sys

from banc import Banc

FAILS: list[str] = []
N = 230


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(label)


def main() -> int:
    b = Banc()
    try:
        items = [{"key": str(1000 + i), "title": f"Film {i}", "year": 2000 + i % 25} for i in range(N)]
        b.core.send({"t": "media", "kind": "library", "section": "Films", "items": items})
        b.pump(3)
        zone = ('const p=document.querySelector(\'[data-panel="lib-all"]\'); if(!p) return null;'
                'const z=[...p.querySelectorAll("*")].filter(e=>/(auto|scroll)/.test(getComputedStyle(e).overflowY)&&e.scrollHeight>e.clientHeight+4)'
                '.sort((a,c)=>(c.scrollHeight-c.clientHeight)-(a.scrollHeight-a.clientHeight))[0];')
        pos = zone + ' return z ? {top: Math.round(z.scrollTop), max: z.scrollHeight - z.clientHeight} : null;'
        p0 = b.js(pos)
        check(f"la grille des {N} affiches défile (contenu plus haut que la fenêtre)", bool(p0) and p0["max"] > 2000, str(p0))

        def ordre(sens: str, fois: int = 1) -> dict:
            b.core.send({"t": "media", "kind": "ui_layout", "op": "defiler", "id": "lib-all", "sens": sens, "fois": fois})
            b.pump(1.4)
            return b.js(pos)

        p1 = ordre("bas")
        check("Jarvis « défile vers le bas » → la grille descend", p1["top"] > 0, str(p1))
        p2 = ordre("page_bas", 2)
        check("« deux pages plus bas » → elle descend encore", p2["top"] > p1["top"], f"{p1} → {p2}")
        p3 = ordre("fin")
        check("« jusqu'à la fin » → tout en bas", p3["top"] >= p3["max"] - 2, str(p3))
        derniere = zone + (' const d=[...z.querySelectorAll("img, [data-k], div")].filter(e=>e.textContent==="Film %d").pop();'
                           ' if(!d) return null; const r=d.getBoundingClientRect(), Z=z.getBoundingClientRect();'
                           ' return r.top>=Z.top-2 && r.bottom<=Z.bottom+40;') % (N - 1)
        check(f"la {N}e affiche (« Film {N-1} ») est visible tout en bas", b.js(derniere) is True)
        b.pump(0.8)
        etats = [json.loads(m[5:]) for m in b.recus if m.startswith("etat:")]
        d = next((f.get("defilement") for f in etats[-1]["fenetres"] if f["id"] == "lib-all"), None) if etats else None
        check("l'état envoyé au Core dit « tout en bas » (Jarvis sait qu'il a fini)", bool(d) and d.get("en_bas") is True and d.get("pct") >= 99, str(d))
        p4 = ordre("debut")
        check("« reviens au début » → tout en haut", p4["top"] <= 2, str(p4))
        r = b.js('const r=document.querySelector(\'[data-panel="lib-all"]\').getBoundingClientRect(); return [r.left+r.width/2, r.top+r.height/2];')
        b.molette(r[0], r[1], 5)
        b.pump(1)
        p5 = b.js(pos)
        check("la vraie molette de la souris fait défiler la grille aussi", p5["top"] > 0, str(p5))
    finally:
        b.fermer()
    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
