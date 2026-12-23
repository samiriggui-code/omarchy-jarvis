"""Les écrans vus par la surcouche (Lot 1, 19/12).

`ecrans(moniteurs)` : la liste lue par `hyprctl monitors -j`, ramenée à ce dont l'interface a besoin, en px logiques
(taille divisée par l'échelle, comme la page la voit). `reserve` = [gauche, haut, droite, bas] gardés par les barres
(champ `reserved` de Hyprland).
`ecran_de(adresse)` : l'écran d'une fenêtre (celui du HUD sous Chromium) ; sinon l'écran actif, sinon le premier.
La page reçoit la liste par l'évènement `jarvis-ecrans` (overlay.py) : {"ecrans": [...], "hud": "DP-2"}.
"""
from __future__ import annotations

from typing import Any

import hypr_ipc

# Évènements Hyprland qui changent les écrans (branchement, retrait, rechargement de la configuration).
EVENEMENTS = frozenset({"monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2", "configreloaded"})


def _n(v: Any, defaut: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return defaut


def ecrans(moniteurs: list[dict] | None = None) -> list[dict]:
    mons = moniteurs if moniteurs is not None else (hypr_ipc.json_("monitors", []) or [])
    out = []
    for m in mons:
        if not isinstance(m, dict) or m.get("disabled"):
            continue
        echelle = _n(m.get("scale"), 1.0) or 1.0
        transforme = int(_n(m.get("transform"))) % 2 == 1          # 90° ou 270° : largeur et hauteur s'échangent
        lp, hp = int(_n(m.get("width"))), int(_n(m.get("height")))
        if transforme:
            lp, hp = hp, lp
        res = [int(_n(v)) for v in (m.get("reserved") or [0, 0, 0, 0])][:4]
        out.append({"nom": str(m.get("name") or ""), "id": int(_n(m.get("id"))),
                    "l": round(lp / echelle), "h": round(hp / echelle), "lp": lp, "hp": hp,
                    "x": int(_n(m.get("x"))), "y": int(_n(m.get("y"))), "echelle": echelle,
                    "hz": round(_n(m.get("refreshRate"))), "actif": bool(m.get("focused")),
                    "reserve": res + [0] * (4 - len(res))})
    return out


def ecran_de(adresse: str | None, liste: list[dict] | None = None, clients: list[dict] | None = None) -> dict | None:
    """L'écran de la fenêtre `adresse` ; à défaut l'écran actif ; à défaut le premier ; None sans écran."""
    liste = liste if liste is not None else ecrans()
    if not liste:
        return None
    if adresse:
        cl = clients if clients is not None else (hypr_ipc.json_("clients", []) or [])
        mon = next((c.get("monitor") for c in cl if isinstance(c, dict) and c.get("address") == adresse), None)
        if mon is not None:
            trouve = next((e for e in liste if e["id"] == mon), None)
            if trouve:
                return trouve
    return next((e for e in liste if e["actif"]), liste[0])
