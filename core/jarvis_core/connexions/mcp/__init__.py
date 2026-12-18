"""Connexion MCP : le client des serveurs MCP extérieurs déclarés dans jarvis.toml (`client.py`)."""

from __future__ import annotations

from typing import Any


def details() -> dict[str, Any]:
    """Pour la page Paramètres (`socle/registre/connexions.py`) : les serveurs déclarés, sans rien démarrer."""
    from jarvis_core.connexions.mcp.client import etat

    return etat()
