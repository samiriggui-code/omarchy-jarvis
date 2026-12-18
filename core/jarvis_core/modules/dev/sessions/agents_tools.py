"""Les agents de code au travail : sessions Claude Code ouvertes dans VS Code (et ailleurs), lues sans y toucher.

Source : le registre des sessions vivantes (~/.claude/sessions/<pid>.json : dossier, occupé ou libre) et la
conversation de chacune (~/.claude/projects/<dossier>/<session>.jsonl) : sa demande de départ, son dernier
message, son dernier outil. Lecture seule ; secrets masqués avant d'être dits ou affichés.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.config.foyer import fill
from jarvis_core.socle.util._proc import _text

CLAUDE = Path.home() / ".claude"
# une demande qui parle d'identifiants ne se répète pas, même masquée
_SECRETISH = re.compile(r"mot de passe|mdp|password|passwd|login|identifiant|root|token|jeton|cl[ée] (api|ssh|priv)|\b\S+/\S+\b", re.I)


def _alive(pid: int) -> bool:
    return Path(f"/proc/{pid}").exists()


def _cmdline(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return ""


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def _transcript(cwd: str, session: str) -> dict[str, Any]:
    f = CLAUDE / "projects" / cwd.replace("/", "-").replace(".", "-") / f"{session}.jsonl"
    out: dict[str, Any] = {"demande": "", "dernier_message": "", "dernier_outil": "", "maj_min": None}
    if not f.is_file():
        return out
    out["maj_min"] = round((time.time() - f.stat().st_mtime) / 60)
    with f.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            msg = e.get("message") or {}
            if e.get("type") == "user" and not e.get("isMeta"):
                t = _text_of(msg.get("content")).strip()
                if t and not t.startswith("<") and "This session is being continued" not in t:
                    out["demande"] = t                     # la dernière vraie demande de l'utilisateur
            elif e.get("type") == "assistant":
                for c in msg.get("content") or []:
                    if c.get("type") == "text" and c.get("text", "").strip():
                        out["dernier_message"] = c["text"].strip()
                    elif c.get("type") == "tool_use":
                        out["dernier_outil"] = c.get("name", "")
    if _SECRETISH.search(out["demande"]):
        out["demande"] = "(demande masquée : elle contient des identifiants)"
    out["demande"] = out["demande"][:300]
    out["dernier_message"] = out["dernier_message"][-400:]
    return out


def coding_agents() -> list[dict[str, Any]]:
    """Sessions Claude Code vivantes, hors Jarvis lui-même (SDK)."""
    agents = []
    for f in sorted((CLAUDE / "sessions").glob("*.json")):
        try:
            s = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        pid = int(s.get("pid") or 0)
        if not pid or not _alive(pid) or s.get("entrypoint") == "sdk-py":
            continue
        cwd = str(s.get("cwd") or "")
        oneshot = " -p " in f" {_cmdline(pid)} "
        if oneshot and "archify" in _cmdline(pid):
            role = "construit le diagramme Archify du projet"
        elif oneshot:
            role = "tâche de fond lancée par Jarvis"
        else:
            role = "agent dans VS Code" if s.get("entrypoint") == "claude-vscode" else "agent dans un terminal"
        agents.append({"projet": Path(cwd).name or cwd, "role": role,
                       "etat": "au travail" if s.get("status") == "busy" else "en attente",
                       "depuis_min": round((time.time() * 1000 - int(s.get("startedAt") or 0)) / 60000),
                       **({} if oneshot else _transcript(cwd, str(s.get("sessionId") or "")))})
    return agents


@tool(
    "coding_agents",
    fill("Ce qui tourne en ce moment dans VS Code : les agents de code (Claude Code) ouverts, leur projet, s'ils "
    "travaillent ou attendent, la dernière demande de %OWNER% et leur dernier message. Pour « qu'est-ce qui tourne "
    "dans VS Code ? », « où en sont les agents ? », avant de lancer un projet, ou pour savoir qui travaille sur quoi. "
    "Résume en une ou deux phrases par agent ; ne lis jamais de code ni de chemins à voix haute."),
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def coding_agents_tool(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.securite.privacy import scrub_data
    from jarvis_core.brain.mission_launch import vscode_activity

    agents = coding_agents()
    data = {"fenetres_vscode": vscode_activity()["vscode"], "agents": agents}
    if not agents:
        return _text(json.dumps({**data, "note": "aucun agent de code ouvert"}, ensure_ascii=False))
    return _text(json.dumps(scrub_data(data), ensure_ascii=False)[:6000])


AGENTS_TOOLS = [coding_agents_tool]

__all__ = ["AGENTS_TOOLS", "coding_agents"]
