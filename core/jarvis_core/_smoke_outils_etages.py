"""Chargement des outils par étages (13/10, §5.6) : un socle toujours chargé, le reste différé derrière ToolSearch.

Sans appel à Claude : on vérifie la configuration donnée au cerveau. L'essai réel (contexte divisé par deux, un outil
différé chargé une seule fois par session) est décrit dans docs/mesures/outils-par-etages-2026-10-13.md.

    cd core && .venv/bin/python -m jarvis_core._smoke_outils_etages
"""
from __future__ import annotations

import logging
import os

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.socle.moteur import agent_sdk
    from jarvis_core.brain import omarchy_tools as O

    agent_sdk._palace_servers = lambda: {}
    agent_sdk._reveil = lambda: ""
    noms = [t.name for t in O.TOOLS]

    from jarvis_core.socle.registre import modules as Mo

    print("1. Par étages et par modules (défaut)")
    os.environ.pop("JARVIS_TOOL_SEARCH", None)
    os.environ.pop("JARVIS_MCP_MODULES", None)
    serveurs = O.build_servers()
    destinations = {Mo.module_de(n).destination for n in noms if n not in O.SOCLE}
    check("un serveur par destination du registre, plus le socle", set(serveurs) == {O.SOCLE_NAME, *destinations}
          and destinations <= set(Mo.DESTINATIONS), str(list(serveurs)))
    check("le socle est toujours chargé (alwaysLoad)", serveurs[O.SOCLE_NAME].get("alwaysLoad") is True)
    check("les destinations sont différées (pas d'alwaysLoad)", not any(serveurs[d].get("alwaysLoad") for d in destinations))
    check("tous les outils du socle existent", O.SOCLE <= set(noms), str(O.SOCLE - set(noms)))
    permis = O.allowed_tool_names()
    check("chaque outil autorisé une seule fois", len(permis) == len(set(permis)) == len(noms), f"{len(permis)} / {len(noms)}")
    check("socle sous mcp__socle__", all(f"mcp__socle__{n}" in permis for n in O.SOCLE))
    check("le reste sous sa destination (mcp__maison__tv_app…)", all(f"mcp__{Mo.module_de(n).destination}__{n}" in permis
                                                                    for n in noms if n not in O.SOCLE))
    opts = agent_sdk.AgentBrain()._options("consigne")
    check("ToolSearch disponible et autorisé", "ToolSearch" in opts.tools and "ToolSearch" in opts.allowed_tools)
    check("ENABLE_TOOL_SEARCH=true pour la CLI", opts.env.get("ENABLE_TOOL_SEARCH") == "true", str(opts.env))
    check("tous les serveurs passent au SDK", {O.SOCLE_NAME, *destinations} <= set(opts.mcp_servers))

    print("1 bis. Retour au serveur unique : JARVIS_MCP_MODULES=0")
    os.environ["JARVIS_MCP_MODULES"] = "0"
    serveurs = O.build_servers()
    check("deux serveurs : socle et desktop", set(serveurs) == {O.SOCLE_NAME, O.SERVER_NAME}, str(list(serveurs)))
    check("le reste sous mcp__desktop__", all(f"mcp__desktop__{n}" in O.allowed_tool_names() for n in noms if n not in O.SOCLE))
    os.environ.pop("JARVIS_MCP_MODULES", None)

    print("2. Retour : JARVIS_TOOL_SEARCH=0")
    os.environ["JARVIS_TOOL_SEARCH"] = "0"
    serveurs = O.build_servers()
    check("un seul serveur, desktop", list(serveurs) == [O.SERVER_NAME], str(list(serveurs)))
    check("tous les outils sous mcp__desktop__", O.allowed_tool_names() == [f"mcp__desktop__{n}" for n in noms])
    opts = agent_sdk.AgentBrain()._options("consigne")
    check("pas de ToolSearch", "ToolSearch" not in opts.tools)
    check("ENABLE_TOOL_SEARCH=false", opts.env.get("ENABLE_TOOL_SEARCH") == "false")
    os.environ.pop("JARVIS_TOOL_SEARCH", None)

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
