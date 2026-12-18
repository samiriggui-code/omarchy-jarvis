"""Documentaire : un récit (persona historien, astronaute, conteur…) mis en scène.

L'interface révèle les chapitres un par un pendant que Jarvis parle : une
fenêtre par chapitre (photo + titre + texte court), empilées comme Time
Machine autour de l'orbe. Images : photo principale de l'article Wikipédia
(choisie par les rédacteurs, filtrée côté interface) — jamais une recherche libre.
"""
from __future__ import annotations

from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text


@tool(
    "documentary",
    "Met en scène un RÉCIT dans l'interface, comme un documentaire : `title` (le thème, ex. "
    "« L'Égypte des pharaons »), `background` (mots-clés anglais du décor, ex. « Giza pyramids »), "
    "`chapters` : 3 à 6 chapitres dans l'ordre du récit, chacun {title, text (1 à 2 phrases), "
    "image (titre d'article Wikipédia anglais, ex. « Tutankhamun », « Great Sphinx of Giza »)}. "
    "Appelle-le AVANT de raconter, puis raconte dans le même ordre que les chapitres.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "background": {"type": "string"},
            "chapters": {"type": "array", "minItems": 1, "maxItems": 8, "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "text": {"type": "string"}, "image": {"type": "string"}},
                "required": ["title", "text"],
            }},
        },
        "required": ["title", "chapters"],
    },
)
async def documentary(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    chapters = [{"title": str(c.get("title", ""))[:80], "text": str(c.get("text", ""))[:320], "image": str(c.get("image", ""))[:80]}
                for c in (a.get("chapters") or [])[:8]]
    if a.get("background"):
        ui_hook.show("ambiance", query=str(a["background"])[:80])
    shown = ui_hook.show("documentary", title=str(a.get("title", ""))[:80], chapters=chapters)
    return _text(f"documentaire « {a.get('title')} » : {len(chapters)} chapitres {'à l’écran' if shown else '(pas d’interface)'}. Raconte-les dans l'ordre.")


DOCUMENTARY_TOOLS = [documentary]

__all__ = ["DOCUMENTARY_TOOLS"]
