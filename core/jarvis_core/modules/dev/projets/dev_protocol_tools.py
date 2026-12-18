"""Outils du protocole de développement : `dev_run` (commandes de dev sans mot de passe), `dev_servers` (ce qui tourne, jamais
deux fois le même serveur) et `bureaux` (qui occupe les bureaux d'Omarchy).

Voir `dev_exec.py` (liste fermée, projets du propriétaire), `devservers.py` (scan des ports, réutilisation) et `workspaces.py`
(bureaux, focus, libération).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.brain import dev_exec, devservers
from jarvis_core.socle.util import workspaces
from jarvis_core.socle.util._proc import _child, _text


@tool(
    "dev_run",
    "Exécute TOI-MÊME, SANS mot de passe, une commande de développement dans un projet du propriétaire (~/Projects/<project>) : "
    "git clone <adresse GitHub> | fetch | pull | status | log | diff | switch <branche> ; gh repo clone / pr list ; "
    "npm | pnpm | yarn | bun install | ci | add <paquet> | test | run test|build|lint|typecheck ; "
    "python -m venv .venv ; pip install -r requirements.txt | -e . | <paquet> (dans le .venv du projet) ; pytest ; ruff ; make test. "
    "UNE commande à la fois (pas de ; | & > ni de sudo), `project` = le dossier du projet (pour un clone : n'importe lequel, "
    "le dépôt arrive dans ~/Projects), `subdir` = un sous-dossier (core, front…). Un projet qui n'est pas à lui (dépôt cloné de "
    "quelqu'un d'autre) est refusé : ses scripts peuvent être piégés — dans ce cas dis-le et propose le bac à sable (sandbox) ou le "
    "terminal (mot de passe). Pour les serveurs de dev, utilise dev_servers, jamais npm run dev ici. Tu lis le résultat toi-même.",
    {"type": "object", "properties": {"project": {"type": "string"}, "command": {"type": "string"}, "subdir": {"type": "string"}},
     "required": ["project", "command"], "additionalProperties": False},
)
async def dev_run(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : pas de commande de développement sans papa ou maman.", error=True)
    res = await dev_exec.run(str(a.get("project") or ""), str(a.get("command") or ""), str(a.get("subdir") or ""))
    if res["detail"] and not res["ok"] and res["code"] is None:
        extra = (" Pour cette commande, ouvre le terminal : le propriétaire tape son mot de passe." if res["needs"] == "password" else "")
        return _text(f"refusé par le protocole : {res['detail']}.{extra}", error=True)
    head = f"{'✓' if res['ok'] else '✗'} {res['detail']}"
    body = res["output"].strip()
    return _text(head + (f"\n{body[-3500:]}" if body else ""), error=not res["ok"])


@tool(
    "dev_servers",
    "Les serveurs de développement (front et API) des projets : ils sont tous recensés par port et par projet, qu'ils aient été "
    "lancés par toi ou à la main. action status = ce qui tourne (projet, front ou api, port, adresse) ; ensure = le front et/ou "
    "l'API de `project` (kind = front, api ou both) : s'ils tournent déjà tu les réutilises et tu donnes leur adresse, sinon UN seul "
    "est démarré sur un port libre (dépendances installées au besoin, sans mot de passe pour un projet à lui) ; stop = arrêter ceux "
    "de `project` (kind facultatif). TOUJOURS ensure avant d'afficher ou de montrer le front d'un projet : ne lance JAMAIS un serveur "
    "de dev autrement, ne devine pas de port.",
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["status", "ensure", "stop"]},
                                      "project": {"type": "string"}, "kind": {"type": "string", "enum": ["front", "api", "both"]}},
     "required": ["action"], "additionalProperties": False},
)
async def dev_servers(a: dict[str, Any]) -> dict[str, Any]:
    action, name = a["action"], str(a.get("project") or "").strip()
    if action == "status":
        rows = devservers.report()
        if name:
            rows = [r for r in rows if r["project"].lower() == name.lower()]
        slim = [{"projet": r["project"], "type": r["kind"], "port": r["port"], "adresse": r["url"]} for r in rows]
        return _text(json.dumps(slim, ensure_ascii=False) if slim else "aucun serveur de dev en écoute pour les projets")
    if _child():
        return _text("c'est un enfant qui parle : ça attendra papa ou maman.", error=True)
    if not name:
        return _text("project manquant", error=True)
    try:
        folder = dev_exec.resolve_cwd(name)
    except dev_exec.Refused as exc:
        return _text(str(exc), error=True)
    if not folder.is_dir():
        return _text(f"pas de projet « {name} » dans ~/Projects", error=True)
    kind = str(a.get("kind") or "both")
    if action == "stop":
        ports = await devservers.stop(name, None if kind == "both" else kind)
        return _text(f"arrêté : {', '.join(map(str, ports))}" if ports else f"aucun serveur de {name} n'était en écoute")
    kinds = ["api", "front"] if kind == "both" else [kind]
    lines, ok_all = [], True
    for k in kinds:
        spec = devservers.api_spec(folder) if k == "api" else devservers.front_spec(folder)
        if spec is None and kind == "both":
            continue                                           # un projet sans API ou sans front : on ne le lui reproche pas
        res = await devservers.ensure(folder, name, k)
        ok_all &= res["ok"]
        lines.append(res["detail"] + (f" — {res['url']}" if res.get("url") and res["ok"] else ""))
    if not lines:
        return _text(f"{name} n'a ni front ni API à démarrer", error=True)
    return _text("\n".join(lines), error=not ok_all)


@tool(
    "bureaux",
    "Les 5 bureaux d'Omarchy : ce qui occupe chacun (fenêtres, laquelle est à Jarvis), celui où %OWNER% est, et depuis quand chaque "
    "bureau n'est plus utilisé. Pour répondre à « qu'est-ce qu'il y a sur mes bureaux ? » ou avant d'y poser un affichage : un bureau "
    "VIDE d'abord ; sinon un bureau qu'il n'utilise plus ET qui ne porte que des fenêtres à toi (tu les fermes) ; jamais là où il "
    "travaille, jamais une fenêtre qui n'est pas la tienne (VS Code, ses applis).",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def bureaux(a: dict[str, Any]) -> dict[str, Any]:
    rows = await workspaces.report()
    return _text(json.dumps(rows, ensure_ascii=False))


DEV_PROTOCOL_TOOLS = [dev_run, dev_servers, bureaux]

__all__ = ["DEV_PROTOCOL_TOOLS"]
