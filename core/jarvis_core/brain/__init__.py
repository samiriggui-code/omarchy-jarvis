"""Cerveau agentique — Claude Agent SDK (opt-in : ``JARVIS_BRAIN=agent``)."""
from __future__ import annotations

import os


def agent_brain_enabled() -> bool:
    return os.environ.get("JARVIS_BRAIN", "").strip().lower() == "agent"
