"""Session du cerveau (13/10) : reprise au redémarrage, consigne changée sans nouvelle session.

Le client de l'Agent SDK est simulé ; la session notée va dans un dossier temporaire. Aucun appel à Claude, rien
n'est écrit dans la mémoire de Jarvis (les demandes portent « Consigne interne », comme les étapes du brief).

    cd core && .venv/bin/python -m jarvis_core._smoke_session_cerveau
"""
from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class FauxClient:
    """Le strict nécessaire de ClaudeSDKClient : une reprise d'une session inconnue échoue à la connexion."""

    instances: list["FauxClient"] = []

    def __init__(self, options) -> None:
        self.options = options
        self.queries: list[str] = []
        FauxClient.instances.append(self)
        self.sid = options.resume or f"neuve-{len(FauxClient.instances)}"

    async def connect(self) -> None:
        if self.options.resume == "perdue":
            raise RuntimeError("No conversation found with session ID: perdue")

    async def query(self, prompt: str) -> None:
        self.queries.append(prompt)

    async def receive_response(self):
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

        yield AssistantMessage(content=[TextBlock(text="Bien noté.")], model="faux")
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                            session_id=self.sid)

    async def set_model(self, _model: str) -> None:
        pass

    async def interrupt(self) -> None:
        pass

    async def disconnect(self) -> None:
        pass


DEMANDE = "Consigne interne de test. L'utilisateur dit : bonjour"


async def _scenarios(tmp: Path) -> None:
    import claude_agent_sdk

    from jarvis_core.brain import palace
    from jarvis_core.socle.moteur import agent_sdk

    async def _pas_de_palais(**_k) -> None:                # l'oubli de 30 min verse au vrai palais : pas dans un test
        return None

    palace.mine_async = _pas_de_palais
    claude_agent_sdk.ClaudeSDKClient = FauxClient          # importé dans _ensure au moment de l'appel
    agent_sdk.SESSION_FILE = tmp / "agent-session.json"
    agent_sdk.USAGE_LOG = tmp / "usage.jsonl"
    agent_sdk._reveil = lambda: "\n\nREVEIL"
    agent_sdk._palace_servers = lambda: {}
    note = lambda: json.loads(agent_sdk.SESSION_FILE.read_text(encoding="utf-8"))  # noqa: E731

    print("1. Premier démarrage, aucune session notée")
    b = agent_sdk.AgentBrain()
    await b.reply(DEMANDE, system="consigne A")
    c1 = FauxClient.instances[-1]
    check("session neuve (pas de resume)", c1.options.resume is None)
    check("la session neuve reçoit le réveil", "REVEIL" in c1.options.system_prompt)
    check("la session est notée sur le disque", note().get("id") == "neuve-1", str(note()))

    print("2. Redémarrage du Core (nouvelle instance) peu après")
    b = agent_sdk.AgentBrain()
    await b.reply(DEMANDE, system="consigne A")
    c2 = FauxClient.instances[-1]
    check("la session notée est reprise (resume)", c2.options.resume == "neuve-1", str(c2.options.resume))
    check("pas de réveil dans une session reprise", "REVEIL" not in c2.options.system_prompt)
    check("la reprise garde la consigne", c2.options.system_prompt.startswith("consigne A"))

    print("3. La consigne change en cours de session")
    n = len(FauxClient.instances)
    await b.reply(DEMANDE, system="consigne B")
    check("même session (aucun nouveau client)", len(FauxClient.instances) == n, str(len(FauxClient.instances)))
    q = c2.queries[-1]
    check("la nouvelle consigne part en tête de la demande", q.startswith("[Consigne système mise à jour") and "consigne B" in q, q[:80])
    await b.reply(DEMANDE, system="consigne B")
    check("une seule fois : la demande suivante n'en reparle pas", "Consigne système mise à jour" not in c2.queries[-1])
    await b.reply(DEMANDE, system="consigne A")
    check("retour à l'ancienne consigne : renvoyée aussi", "consigne A" in c2.queries[-1].split("[Fin de la consigne", 1)[0])

    print("4. Redémarrage après un long silence")
    agent_sdk.SESSION_FILE.write_text(json.dumps({"id": "ancienne", "t": time.time() - agent_sdk._idle_s() - 5}), encoding="utf-8")
    b = agent_sdk.AgentBrain()
    await b.reply(DEMANDE, system="consigne A")
    c4 = FauxClient.instances[-1]
    check("session trop vieille : nouvelle session", c4.options.resume is None, str(c4.options.resume))
    check("avec le réveil", "REVEIL" in c4.options.system_prompt)

    print("5. La session notée n'existe plus chez Claude")
    agent_sdk.SESSION_FILE.write_text(json.dumps({"id": "perdue", "t": time.time()}), encoding="utf-8")
    b = agent_sdk.AgentBrain()
    rep = await b.reply(DEMANDE, system="consigne A")
    c5 = FauxClient.instances[-1]
    check("repli sur une session neuve", c5.options.resume is None and rep == "Bien noté.", f"{c5.options.resume} / {rep}")
    check("la nouvelle session remplace la perdue sur le disque", note().get("id") == c5.sid, str(note()))

    print("6. Silence de 30 min sans redémarrage (comportement inchangé)")
    b._last_turn = time.monotonic() - agent_sdk._idle_s() - 5
    n = len(FauxClient.instances)
    await b.reply(DEMANDE, system="consigne A")
    c6 = FauxClient.instances[-1]
    check("nouvelle session", len(FauxClient.instances) == n + 1 and c6.options.resume is None)
    check("avec le réveil", "REVEIL" in c6.options.system_prompt)

    print("7. Fichier de session illisible")
    agent_sdk.SESSION_FILE.write_text("pas du json", encoding="utf-8")
    b = agent_sdk.AgentBrain()
    await b.reply(DEMANDE, system="consigne A")
    check("session neuve, sans erreur", FauxClient.instances[-1].options.resume is None)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="jarvis-reprise-") as d:
        asyncio.run(_scenarios(Path(d)))
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
