"""Travailleur ScrapeGraphAI, isolé — lancé avec SON venv (~/.local/share/jarvis/sgai-venv), jamais celui du Core.

Entrée (stdin, JSON) : {"prompt": "...", "content": "texte ou HTML déjà téléchargé par Jarvis", "source": "url d'origine"}
Sortie (stdout, JSON) : {"ok": true, "result": {...}} ou {"ok": false, "error": "..."}

Aucun espion : télémétrie ScrapeGraphAI et LangSmith coupées (variables, fichier de config, fonctions
d'envoi neutralisées) et, surtout, CE PROCESSUS N'A AUCUN ACCÈS RÉSEAU (socket.connect bloqué). Les
pages sont téléchargées par le Core ; le modèle est Claude, appelé par la CLI `claude` (abonnement Max,
sans clé d'API) dans un sous-processus séparé.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

for k, v in {"SCRAPEGRAPHAI_TELEMETRY_ENABLED": "false", "LANGCHAIN_TRACING_V2": "false", "LANGCHAIN_TRACING": "false",
             "LANGSMITH_TRACING": "false", "LANGSMITH_TRACING_V2": "false", "DO_NOT_TRACK": "1",
             "ANONYMIZED_TELEMETRY": "false",
             # dictionnaires de découpage téléchargés une fois hors du travailleur (lui n'a pas de réseau)
             "TIKTOKEN_CACHE_DIR": str(Path.home() / ".local/share/jarvis/tiktoken")}.items():
    os.environ[k] = v


def _no_network(*_a, **_k):
    raise OSError("réseau interdit dans le travailleur ScrapeGraphAI (pas d'envoi de données)")


socket.socket.connect = _no_network          # type: ignore[method-assign]
socket.socket.connect_ex = _no_network       # type: ignore[method-assign]
socket.create_connection = _no_network       # type: ignore[assignment]

import scrapegraphai.telemetry.telemetry as _tele  # noqa: E402

_tele.g_telemetry_enabled = False
_tele.TRACK_URL = ""
_tele._send_telemetry = lambda *_a, **_k: None
_tele._send_telemetry_threaded = lambda *_a, **_k: None
_tele.log_graph_execution = lambda *_a, **_k: None
import scrapegraphai.graphs.base_graph as _bg  # noqa: E402

_bg.log_graph_execution = lambda *_a, **_k: None

from langchain_core.language_models.chat_models import BaseChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from langchain_core.outputs import ChatGeneration, ChatResult  # noqa: E402

CLAUDE = shutil.which("claude") or str(Path.home() / ".local/share/mise/installs/claude/latest/claude")


class ClaudeCLI(BaseChatModel):
    """Modèle LangChain qui répond par la CLI Claude (abonnement Max), sans outils ni connecteurs."""

    model: str = "sonnet"
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "claude-cli"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        prompt = "\n\n".join(f"[{m.type}]\n{m.content}" for m in messages)
        # La clé d'API ou le compte Claude.ai : choisi par le Core (cle_ou_compte, web.extract) et reçu dans
        # l'environnement — ce travailleur n'a ni réseau pour tester la clé, ni jarvis_core dans son venv.
        env = {**os.environ, "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
        env.pop("ELECTRON_RUN_AS_NODE", None)
        out = subprocess.run([CLAUDE, "-p", "--model", self.model, "--output-format", "text",
                              "--strict-mcp-config", "--permission-mode", "dontAsk"],
                             input=prompt, capture_output=True, text=True, timeout=240, env=env)
        self.calls += 1
        if out.returncode != 0:
            raise RuntimeError(f"claude : {out.stderr.strip()[:300]}")
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=out.stdout.strip()))])


def main() -> None:
    req = json.loads(sys.stdin.read() or "{}")
    from scrapegraphai.graphs import SmartScraperGraph

    llm = ClaudeCLI(model=req.get("model") or "sonnet")
    graph = SmartScraperGraph(prompt=str(req["prompt"]), source=str(req["content"]),
                              config={"llm": {"model_instance": llm, "model_tokens": 120000},
                                      "verbose": False, "headless": True})
    try:
        result = graph.run()
        print(json.dumps({"ok": True, "result": result, "appels_llm": llm.calls}, ensure_ascii=False, default=str))
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)[:500], "appels_llm": llm.calls}, ensure_ascii=False))


if __name__ == "__main__":
    main()
