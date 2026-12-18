"""Outil `artefact` : Jarvis crée, modifie, liste et ouvre les artefacts (pages HTML générées par Claude) à la voix.

Un artefact est une page autonome (tableau de bord, mini-application, outil, jeu, rapport) servie en bac à sable par le
serveur local `jarvis-artifacts` (127.0.0.1:8769), avec des capacités contrôlées (voir `jarvis_core/artifacts/`). La
génération passe par `python -m jarvis_core.artifacts` (Agent SDK, compte du propriétaire, aucune clé supplémentaire) et
prend de 15 à 60 secondes. Jamais de secret dans la demande : elle est envoyée au modèle.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

_CORE = Path(__file__).resolve().parents[4]
_TIMEOUT_S = 300.0


async def _cli(*args: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "jarvis_core.artifacts", *args, cwd=str(_CORE),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), _TIMEOUT_S)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "la génération a dépassé 5 minutes : arrêtée"
    return proc.returncode or 0, out.decode(errors="replace").strip()[-1500:]


@tool(
    "artefact",
    "Crée ou retrouve un ARTEFACT : une page autonome générée par Claude (tableau de bord, mini-application, calculateur, "
    "jeu, rapport, fiche interactive) qui s'ouvre dans sa propre fenêtre, en bac à sable. action new = créer à partir de "
    "`text` (la demande COMPLÈTE : ce que la page montre ou fait, le style voulu ; jamais de secret) puis l'ouvrir ; "
    "edit = modifier l'artefact `id` selon `text` (nouvelle version) ; list = les artefacts existants ; open = rouvrir `id`. "
    "La génération prend 15 à 60 secondes : annonce « je le prépare » avant, puis dis ce que tu as fait en une phrase.",
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["new", "edit", "list", "open"]},
                                      "text": {"type": "string"}, "id": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def artefact(a: dict[str, Any]) -> dict[str, Any]:
    action = a["action"]
    text, aid = str(a.get("text") or "").strip(), str(a.get("id") or "").strip()
    if _child() and action in ("new", "edit"):
        return _text("c'est un enfant qui parle : la création d'artefacts attendra papa ou maman.", error=True)
    if action == "list":
        code, out = await _cli("list")
        return _text(out or "aucun artefact pour l'instant", error=code != 0)
    if action == "open":
        if not aid:
            return _text("id manquant : demande d'abord la liste (action list)", error=True)
        code, out = await _cli("open", aid)
        return _text(out or f"artefact {aid} ouvert", error=code != 0)
    if len(text) < 8:
        return _text("la demande est trop courte : décris ce que la page doit montrer ou faire.", error=True)
    if action == "edit":
        if not aid:
            return _text("id manquant : demande d'abord la liste (action list)", error=True)
        code, out = await _cli("edit", aid, text, "--open")
    else:
        code, out = await _cli("new", text, "--open")
    return _text(out or "terminé", error=code != 0)


ARTIFACT_TOOLS = [artefact]

__all__ = ["ARTIFACT_TOOLS"]
