"""Montrer un diagramme d'architecture (Archify) et le parcourir en l'expliquant.

Le vrai HTML d'Archify s'affiche en grand dans l'interface (schéma vectoriel cadré) ;
Jarvis le pilote : vue des flux, zoom sur une brique, retour à la vue complète, en
expliquant les connexions — il connaît les briques et les liens (lus dans le HTML).
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

DIAGRAMS = Path.home() / ".local/share/jarvis/diagrams"


def _graph(name: str) -> dict[str, Any] | None:
    f = DIAGRAMS / f"{name.lower()}.html"
    if not f.is_file():
        return None
    s = f.read_text(encoding="utf-8", errors="replace")
    nodes = [{"id": i, "brique": html.unescape(lab), "role": html.unescape(sub)}
             for i, lab, sub in re.findall(r'data-node-id="([^"]+)" data-node-label="([^"]*)"[^>]*?data-node-sublabel="([^"]*)"', s)]
    labels = {n["id"]: n["brique"] for n in nodes}
    edges, seen = [], set()
    for a, b, rest in re.findall(r'data-edge-from="([^"]+)" data-edge-to="([^"]+)"([^>]*)>', s):
        lab = re.search(r'data-edge-label="([^"]*)"', rest)
        key = (a, b)
        if key in seen:
            continue
        seen.add(key)
        edges.append({"de": labels.get(a, a), "vers": labels.get(b, b), "signal": html.unescape(lab.group(1)) if lab else ""})
    title = re.search(r"<title>([^<]+)</title>", s)
    return {"diagramme": name, "titre": html.unescape(title.group(1)) if title else name, "briques": nodes, "connexions": edges}


@tool(
    "diagram",
    "Un diagramme d'architecture Archify, en grand dans l'interface, que tu PARCOURS en l'expliquant. action : "
    "show (`name` = projet, ex. jarvis-os-linux, ichivol) affiche le schéma et te donne ses briques et connexions ; "
    "flow = la vue des flux (les signaux circulent) ; focus (`node` = id ou nom d'une brique) = zoom sur la brique ; "
    "zoom_in / zoom_out ; reset = vue complète. Méthode : show, explique l'ensemble en une phrase, flow, puis 2 ou 3 "
    "focus sur les briques clés en expliquant à chaque fois ce qui entre et ce qui sort (connexions et signaux), puis reset.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["show", "flow", "focus", "zoom_in", "zoom_out", "reset"]},
        "name": {"type": "string"}, "node": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def diagram(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    act = a["action"]
    name = str(a.get("name") or "jarvis-os-linux").strip().lower()
    if act == "show":
        g = _graph(name)
        if g is None:
            have = ", ".join(p.stem for p in sorted(DIAGRAMS.glob("*.html")))
            return _text(f"pas de diagramme « {name} » (disponibles : {have}) — project_diagram peut le créer", error=True)
        ui_hook.show("diagram", name=name, title=g["titre"], briques=len(g["briques"]), connexions=len(g["connexions"]))
        return _text(json.dumps(g, ensure_ascii=False)[:8000])
    if act == "focus" and not a.get("node"):
        return _text("indique la brique (`node`)", error=True)
    ui_hook.show("diagram_cmd", name=name, cmd=act, node=str(a.get("node") or ""))
    if act == "focus":
        g = _graph(name) or {"connexions": []}
        q = str(a["node"]).lower()
        links = [c for c in g["connexions"] if q in c["de"].lower() or q in c["vers"].lower()]
        return _text(json.dumps({"zoom": a["node"], "connexions": links[:12]}, ensure_ascii=False))
    return _text({"flow": "vue des flux affichée", "reset": "vue complète", "zoom_in": "zoom avant",
                  "zoom_out": "zoom arrière"}[act])


DIAGRAM_TOOLS = [diagram]

__all__ = ["DIAGRAM_TOOLS"]
