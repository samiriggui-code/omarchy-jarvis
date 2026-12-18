"""Les destinations qui se referment (§5.6, étage 2, 14/10) : compaction en fond après une pause ou des tours sans
s'en servir. Faux client (aucun appel au modèle).

    cd core && .venv/bin/python -m jarvis_core._smoke_destinations
"""
from __future__ import annotations

import asyncio
import os

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class FauxClient:
    def __init__(self) -> None:
        self.envoye: list[str] = []

    async def query(self, texte: str) -> None:
        self.envoye.append(texte)

    async def receive_response(self):
        from claude_agent_sdk import ResultMessage

        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                            session_id="s-compactee")


async def main_async() -> None:
    from jarvis_core.socle.moteur import agent_sdk as A

    A._noter_session = lambda sid: None

    print("1. Quelles destinations un appel touche")
    check("un outil d'une destination", A.destinations_de("mcp__dev__vps_health", {}) == {"dev"})
    check("ToolSearch qui en charge deux", A.destinations_de("ToolSearch", {"query": "select:mcp__dev__vps,mcp__maison__home_overview"})
          == {"dev", "maison"})
    check("le socle et MemPalace ne se referment jamais",
          A.destinations_de("mcp__socle__display", {}) == set() and A.destinations_de("mcp__mempalace__palace_query", {}) == set())
    check("un outil intégré n'est pas une destination", A.destinations_de("WebSearch", {"query": "mcp__dev__x"}) == set())

    print("2. Après des tours sans s'en servir : refermées en fond")
    os.environ["JARVIS_DESTINATIONS_TOURS"] = "2"
    b = A.AgentBrain()
    c = FauxClient()
    b._client = c
    b._last_turn = 1.0
    b._noter_destinations({"dev"})
    check("ouverte au tour où elle sert", b._ouvertes == {"dev": 0})
    b._last_turn = 2.0
    b._noter_destinations(set())
    check("un tour sans : pas encore", b._ouvertes == {"dev": 1} and not c.envoye)
    b._last_turn = 3.0
    b._noter_destinations(set())
    await asyncio.sleep(1.3)
    check("deux tours sans : compactée en fond", c.envoye == ["/compact"] and b._ouvertes == {}, str(c.envoye))

    print("3. Quelqu'un parle entre-temps : on n'interrompt rien")
    c2 = FauxClient()
    b._client = c2
    b._noter_destinations({"maison"})
    b._last_turn = 9.0
    ok = await b.fermer_destinations(tour=4.0)
    check("un tour plus récent : pas de compaction", not ok and not c2.envoye and b._ouvertes)
    check("à la demande, sans tour imposé : refermée", await b.fermer_destinations() and c2.envoye == ["/compact"])

    print("4. Après une pause")
    os.environ["JARVIS_DESTINATIONS_TOURS"] = "10"
    A._pause_fermeture_s = lambda: 0.2
    c3 = FauxClient()
    b._client = c3
    b._last_turn = 20.0
    b._noter_destinations({"dev"})
    await asyncio.sleep(0.5)
    check("pause sans échange : refermée", c3.envoye == ["/compact"] and not b._ouvertes)
    os.environ["JARVIS_DESTINATIONS_FERMER"] = "0"
    c4 = FauxClient()
    b._client = c4
    b._noter_destinations({"dev"})
    await asyncio.sleep(0.5)
    check("JARVIS_DESTINATIONS_FERMER=0 : rien ne se referme", not c4.envoye and b._ouvertes == {"dev": 0})
    os.environ.pop("JARVIS_DESTINATIONS_FERMER")
    await b.reset()
    check("nouvelle session : plus rien d'ouvert", b._ouvertes == {})
    os.environ.pop("JARVIS_DESTINATIONS_TOURS")


def main() -> int:
    asyncio.run(main_async())
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
