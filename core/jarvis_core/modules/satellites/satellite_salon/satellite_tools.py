"""Le satellite du salon (Raspberry Pi) : son état réel, sa caméra, son journal, dans une fenêtre de l'interface.

Les données viennent du Pi à l'instant (jarvis_core/satellite.py) ; la fenêtre se met ensuite à jour seule tant
qu'elle est ouverte (relais uiproxy `/satellite/etat.json` et `/satellite/camera.jpg`). Satellite injoignable : la
fenêtre le dit (hors ligne) et le cerveau aussi, sans inventer de valeur. Jamais d'adresse, d'URL ni de jeton.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text


@tool(
    "satellite",
    "Le satellite du salon (Raspberry Pi : micro, enceintes, caméra, passerelle des sessions Claude), état RÉEL lu "
    "à l'instant, affiché dans sa fenêtre en direct. « montre-moi le satellite », « état du satellite », « le Pi du "
    "salon va bien ? » → status ; « la caméra du satellite », « montre le salon » → camera ; « journal du satellite », "
    "« qui est branché sur le satellite », « ses derniers appels » → journal. Hors ligne : dis-le simplement.",
    {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": ["status", "camera", "journal"]}},
        "additionalProperties": False,
    },
)
async def satellite(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.satellites.satellite_salon import satellite as S
    from jarvis_core.socle.util import ui_hook

    action = str(a.get("action") or "status")
    vue = await asyncio.to_thread(S.lire, journal=20 if action == "journal" else 12)
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})       # l'interface s'affiche, la fenêtre apparaît
    ui_hook.show("satellite", focus=action, **vue)
    out = S.resume(vue)
    if action == "camera":
        out["apercu_camera"] = "en direct dans la fenêtre" if (vue["camera"] or {}).get("etat") == "pret" else \
            "indisponible : la caméra du satellite ne répond pas"
    elif action == "journal":
        out["evenements"] = [f"{e['type']} · {e['message']}" for e in vue["evenements"][:10]]
        out["sessions"] = [{k: s.get(k) for k in ("nom", "type", "branche", "appels_total", "dernier_outil")}
                           for s in vue["sessions"]]
        if not vue["evenements"] and vue["api"] != "ok":
            out["journal"] = "indisponible : " + (vue["raison"] or "API du satellite injoignable")
    return _text(json.dumps(out, ensure_ascii=False))


@tool(
    "pieces",
    "Les PIÈCES de la maison et leurs appareils (routage des capacités, 14/10) : action etat (« qu'est-ce qu'il y a "
    "dans chaque pièce », « quels satellites sont en ligne ») → par pièce, les appareils en ligne et ce qu'ils savent "
    "faire (son, caméra, micro…) ; action dire (« dis-le dans le salon », « annonce dans la chambre que le dîner est "
    "prêt ») → texte + piece : la phrase sort sur l'enceinte de CETTE pièce (bureau = le PC). La pièce d'un satellite "
    "est son étiquette : un Pi déplacé change de pièce sans rien toucher ici. Jamais d'adresse dans ta réponse.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["etat", "dire"]}, "piece": {"type": "string"}, "texte": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def pieces(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.satellites.registre import routage
    from jarvis_core.socle.util._proc import _child

    if a.get("action") == "dire":
        if _child():
            return _text("c'est un enfant qui parle : les annonces dans les pièces passent par papa ou maman", error=True)
        piece, texte = str(a.get("piece") or "").strip(), " ".join(str(a.get("texte") or "").split())[:400]
        if not piece or not texte:
            return _text("il me faut la pièce et le texte", error=True)
        dev = routage.sortie_son(piece)
        if dev is None:
            connues = ", ".join(sorted(routage.vue()["pieces"])) or "aucune"
            return _text(f"aucune enceinte en ligne dans « {piece} » (pièces connues : {connues})", error=True)
        if routage.parler is None:
            return _text("le Core n'est pas prêt à parler dans les pièces", error=True)
        ok = await routage.parler(texte, dev)
        return _text(f"dit dans « {piece} »" if ok else f"la voix n'a pas pu partir vers « {piece} »", error=not ok)
    return _text(json.dumps(routage.vue(), ensure_ascii=False))


SATELLITE_TOOLS = [satellite, pieces]

__all__ = ["SATELLITE_TOOLS"]
