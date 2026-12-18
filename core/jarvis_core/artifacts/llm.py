"""Un appel Claude sans outils, pour ``jarvis.ask`` et la génération d'artefacts.

Jarvis tourne sur le compte Max via le Claude Agent SDK (login de la CLI
Claude Code), sans clé API : on passe par le même mécanisme que le cerveau,
mais en appel ponctuel, sans aucun outil, sans compétence ni réglage du
poste, un seul tour.

Variables :
  JARVIS_ARTIFACT_MODEL       génération (défaut : JARVIS_AGENT_MODEL, sinon claude-opus-5-5)
  JARVIS_ARTIFACT_ASK_MODEL   jarvis.ask (défaut : JARVIS_AGENT_FAST_MODEL, sinon claude-sonnet-5-5)
"""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile

logger = logging.getLogger("jarvis.artefacts")


def generation_model() -> str:
    return (os.environ.get("JARVIS_ARTIFACT_MODEL") or os.environ.get("JARVIS_AGENT_MODEL") or "claude-opus-5-5").strip()


def ask_model() -> str:
    return (os.environ.get("JARVIS_ARTIFACT_ASK_MODEL") or os.environ.get("JARVIS_AGENT_FAST_MODEL")
            or "claude-sonnet-5-5").strip()


async def complete(prompt: str, *, system: str, model: str, timeout: float = 300, effort: str | None = None) -> str:
    from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock, query

    from jarvis_core.socle.moteur._claude import cle_ou_compte

    opts = ClaudeAgentOptions(
        model=model,
        env=cle_ou_compte(),
        system_prompt=system,
        tools=[],                    # aucun outil intégré
        allowed_tools=[],
        mcp_servers={},
        skills=[],
        setting_sources=[],          # ni réglages ni CLAUDE.md du poste
        permission_mode="dontAsk",
        max_turns=1,
        cwd=tempfile.gettempdir(),
        **({"effort": effort} if effort else {}),
    )

    async def _run() -> str:
        texts: list[str] = []
        result: str | None = None
        async for msg in query(prompt=prompt, options=opts):
            if isinstance(msg, AssistantMessage):
                texts += [b.text for b in msg.content if isinstance(b, TextBlock)]
            elif isinstance(msg, ResultMessage):
                from jarvis_core.socle.moteur.agent_sdk import _log_usage

                _log_usage(model, msg)
                if msg.is_error:
                    raise RuntimeError(f"réponse en erreur ({msg.subtype})")
                result = msg.result
        return "".join(texts) or (result or "")

    try:
        return await asyncio.wait_for(_run(), timeout)
    except Exception as exc:  # noqa: BLE001 — limite, crédit, clé, CLI : la relève écrit à la place de Claude
        from jarvis_core.socle.moteur import releve

        if not releve.fournisseurs():
            raise
        logger.warning("artefact · Claude indisponible (%s) : relève", exc)
        return await asyncio.to_thread(releve.completer, prompt, system=system, delai=timeout)
