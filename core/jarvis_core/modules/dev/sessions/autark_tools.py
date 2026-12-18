"""Autark (laboratoire d'agents IA, en local) : demandes, requêtes des agents, missions et projets prévus.

Lecture seule sur la Core API d'Autark (127.0.0.1:8787, jeton de lecture). Le jeton vient de
~/.config/jarvis/autark.json ({"api": "...", "token": "..."}) ou, à défaut, du front d'Autark
(web/.env.local) ; il n'est jamais dit ni affiché.
"""
from __future__ import annotations

import asyncio
import json
import urllib.request as urlreq
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

CONF = Path.home() / ".config/jarvis/autark.json"
ENV = Path.home() / "Projects/autark/web/.env.local"


def _conf() -> tuple[str, str]:
    api, token = "http://127.0.0.1:8787", ""
    try:
        c = json.loads(CONF.read_text(encoding="utf-8"))
        return str(c.get("api") or api).rstrip("/"), str(c.get("token") or "")
    except (OSError, ValueError):
        pass
    try:
        for line in ENV.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k == "AUTARK_API_TOKEN_READ":
                token = v.strip().strip("\"'")
            elif k == "AUTARK_API_URL" and v.strip():
                api = v.strip().rstrip("/")
    except OSError:
        pass
    return api, token


def _get(path: str) -> Any:
    api, token = _conf()
    req = urlreq.Request(api + path, headers={"Authorization": f"Bearer {token}"} if token else {})
    with urlreq.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


async def _read() -> dict[str, Any]:
    ov, missions, approvals, usage, events = await asyncio.gather(*(
        asyncio.to_thread(_get, p) for p in
        ("/v1/overview", "/v1/missions", "/v1/approvals?status=pending", "/v1/usage", "/v1/events?limit=15")))
    ev = events.get("items", events) if isinstance(events, dict) else events
    return {
        "agents": ov.get("agents_by_status"), "missions_par_statut": ov.get("missions_by_status"),
        "approbations": ov.get("approvals"), "depense_du_jour": ov.get("daily_spend"),
        "missions": [{k: m.get(k) for k in ("id", "title", "status", "agent_id")} for m in missions][:15],
        "approbations_en_attente": approvals if isinstance(approvals, list) else approvals.get("items", []),
        "requetes_agents": usage[:15] if isinstance(usage, list) else usage,
        "derniers_evenements": [{k: e.get(k) for k in ("type", "agent_id", "mission_id", "occurred_at")} for e in ev],
        "monnaie": "fictive (SIMULÉ)",
    }


@tool(
    "autark",
    "Autark, le laboratoire d'agents IA autonomes de %OWNER% (en local) : lit ses agents, ses missions (les projets "
    "qui vont être réalisés dessus), les approbations en attente, les requêtes des agents IA (usage du modèle, coûts) et "
    "les derniers événements. Lecture seule. L'argent d'Autark est fictif : dis « simulé ». S'il n'y a encore rien, dis-le "
    "simplement (aucun agent, aucune mission). Jamais de jeton ni d'adresse à voix haute.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def autark(a: dict[str, Any]) -> dict[str, Any]:
    try:
        data = await _read()
    except Exception as exc:  # noqa: BLE001
        return _text(f"Autark illisible (est-il lancé ? jeton de lecture ?) : {type(exc).__name__}", error=True)
    return _text(json.dumps(data, ensure_ascii=False, default=str)[:7000])


AUTARK_TOOLS = [autark]

__all__ = ["AUTARK_TOOLS"]
