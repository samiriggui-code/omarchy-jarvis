"""Smoke test — l'outil `artefact` du cerveau (création d'artefacts à la voix), sans générer de page.

    python -m jarvis_core.tests artifact_tool
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis_core.brain import omarchy_tools
from jarvis_core.socle.moteur import agent_sdk  # noqa: E402
from jarvis_core.modules.corps.interface import artifact_tools  # noqa: E402


def text_of(res: dict) -> str:
    return " ".join(c.get("text", "") for c in res.get("content", []))


async def main() -> None:
    assert "artefact" in [t.name for t in omarchy_tools.TOOLS]
    assert f"mcp__{omarchy_tools.serveur_de('artefact')}__artefact" in omarchy_tools.allowed_tool_names()
    src = Path(agent_sdk.__file__).read_text(encoding="utf-8")
    assert "ARTEFACTS :" in src and "artefact new" in src, "consigne vocale absente"
    print("  ✓ outil enregistré, autorisé, avec sa consigne vocale")

    calls: list[tuple[str, ...]] = []

    async def fake(*args: str) -> tuple[int, str]:
        calls.append(args)
        return 0, "abc123 · v1 · Titre"

    artifact_tools._cli = fake
    h = artifact_tools.artefact.handler
    r = await h({"action": "new", "text": "Un tableau de bord de mes dépenses du mois, mode sombre."})
    assert calls[-1] == ("new", "Un tableau de bord de mes dépenses du mois, mode sombre.", "--open") and "abc123" in text_of(r)
    r = await h({"action": "edit", "id": "abc123", "text": "Ajoute un graphique par catégorie."})
    assert calls[-1][:2] == ("edit", "abc123") and calls[-1][-1] == "--open"
    await h({"action": "list"})
    assert calls[-1] == ("list",)
    await h({"action": "open", "id": "abc123"})
    assert calls[-1] == ("open", "abc123")
    assert (await h({"action": "new", "text": "page"})).get("is_error"), "demande trop courte acceptée"
    assert (await h({"action": "edit", "text": "Ajoute un graphique par catégorie."})).get("is_error"), "edit sans id accepté"
    assert (await h({"action": "open"})).get("is_error"), "open sans id accepté"
    print("  ✓ new / edit / list / open : bons arguments, refus d'une demande trop courte ou d'un id manquant")

    artifact_tools._cli = artifact_tools.__dict__["_cli"]            # (le faux reste : pas de génération réelle)
    print("tout est vert")


if __name__ == "__main__":
    asyncio.run(main())
