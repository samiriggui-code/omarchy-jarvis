"""Limite d'usage du compte (2/11, `brain/limite_usage.py`) : notée, dite, la demande gardée et relancée seule à l'heure.

Faux client SDK seulement (aucun appel à Claude) : `claude_agent_sdk.ClaudeSDKClient` est remplacé pour le cerveau, une
fabrique de faux clients pour les missions. L'état va dans des dossiers temporaires (JARVIS_LIMITE_FICHIER,
JARVIS_MISSIONS_DIR) : rien n'est écrit dans le vrai état de Jarvis.

    cd core && .venv/bin/python -m jarvis_core._smoke_limite_usage
"""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


async def attendre(cond, t: float = 3.0) -> bool:
    fin = time.monotonic() + t
    while time.monotonic() < fin:
        if cond():
            return True
        await asyncio.sleep(0.01)
    return cond()


RESET = int(time.time()) + 3 * 3600          # la remise à zéro annoncée par le faux SDK


def _limite(sid: str):
    from claude_agent_sdk import RateLimitEvent, RateLimitInfo, ResultMessage

    return [RateLimitEvent(rate_limit_info=RateLimitInfo(status="rejected", resets_at=RESET, rate_limit_type="five_hour"),
                           uuid="u1", session_id=sid),
            ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=True, num_turns=1, session_id=sid,
                          result="You've hit your limit · resets 5pm", api_error_status=429)]


class FauxCerveau:
    """Remplace ClaudeSDKClient pour AgentBrain : limite tant que LIMITE est vrai, sinon une vraie réponse."""
    LIMITE = True
    prompts: list[str] = []

    def __init__(self, options=None) -> None:
        self.options = options

    async def connect(self) -> None:
        pass

    async def disconnect(self) -> None:
        pass

    async def set_model(self, _m) -> None:
        pass

    async def interrupt(self) -> None:
        pass

    async def query(self, prompt: str) -> None:
        FauxCerveau.prompts.append(prompt)

    async def receive_response(self):
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

        if FauxCerveau.LIMITE:
            for m in _limite("s-cerveau"):
                yield m
            return
        yield AssistantMessage(content=[TextBlock(text="Voici le point sur IchiVol.")], model="m")
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                            session_id="s-cerveau", result="Voici le point sur IchiVol.")


class FauxMission:
    LIMITE = True
    clients: list["FauxMission"] = []

    def __init__(self, options) -> None:
        self.options, self.prompts = options, []
        FauxMission.clients.append(self)

    async def connect(self) -> None:
        pass

    async def disconnect(self) -> None:
        pass

    async def interrupt(self) -> None:
        pass

    async def query(self, p: str) -> None:
        self.prompts.append(p)

    async def receive_response(self):
        from claude_agent_sdk import AssistantMessage, ResultMessage, SystemMessage, TextBlock, ToolUseBlock

        sid = self.options.resume or "sess-mission"
        yield SystemMessage(subtype="init", data={"session_id": sid})
        yield AssistantMessage(content=[ToolUseBlock(id="t1", name="Read", input={"file_path": "/x/notes.md"})], model="m")
        if FauxMission.LIMITE:
            for m in _limite(sid):
                yield m
            return
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=2,
                            session_id=sid, result="Synthèse finie : trois points.")


async def scenario(tmp: Path) -> None:
    from jarvis_core.brain import limite_usage as L
    from jarvis_core.socle.util import ui_hook

    print("1. Reconnaître la limite et son heure")
    base = datetime(2026, 11, 2, 10, 0).timestamp()
    h = lambda ts: datetime.fromtimestamp(ts).strftime("%H:%M") if ts else None   # noqa: E731
    check("« resets 2pm » → 14:00", h(L.heure_reprise("You've hit your limit · resets 2pm (Europe/Paris)", base)) == "14:00")
    check("« resets 1:20am » → 01:20 (le lendemain)", h(L.heure_reprise("5-hour limit reached ∙ resets 1:20am", base)) == "01:20")
    check("ancien format « |epoch »", L.heure_reprise("Claude AI usage limit reached|1761919200", base) == 1761919200.0)
    check("« try again in 20 min »", L.heure_reprise("rate limit, try again in 20 min", base) == base + 1200)
    check("« je reprends à 14 h 30 »", h(L.heure_reprise("limite d'usage, reprend à 14 h 30", base)) == "14:30")
    check("pas d'heure → None", L.heure_reprise("usage limit reached", base) is None)
    check("429 = limite", L.est_limite("", 429))
    check("« You've hit your weekly limit » = limite", L.est_limite("You've hit your weekly limit"))
    check("crédit épuisé ≠ limite", not L.est_limite("Credit balance is too low", 429))
    check("une panne ordinaire ≠ limite", not L.est_limite("Overloaded", 529))
    from claude_agent_sdk import RateLimitEvent, RateLimitInfo

    ok, a = L.depuis_evenement(RateLimitEvent(RateLimitInfo(status="rejected", resets_at=RESET), "u", "s"))
    check("RateLimitEvent « rejected » → heure exacte", ok and a == RESET)
    check("RateLimitEvent « allowed_warning » ≠ limite", not L.depuis_evenement(
        RateLimitEvent(RateLimitInfo(status="allowed_warning", resets_at=RESET), "u", "s"))[0])
    dans = time.time() + 60
    check("la phrase dit l'heure", L.phrase(dans).startswith("J'ai atteint ma limite d'usage : je reprends ")
          and L.heure_fr(dans) in L.phrase(dans) and "garde votre demande" in L.phrase(dans), L.phrase(dans))
    check("heure_fr : aujourd'hui, demain, plus tard", L.heure_fr(base + 4 * 3600, base) == "14 h"
          and L.heure_fr(base + 86400, base) == "demain à 10 h" and L.heure_fr(base + 3 * 86400, base) == "le 05/11 à 10 h")

    print("2. Le cerveau bute sur la limite : la demande est gardée, la phrase est dite")
    import claude_agent_sdk

    claude_agent_sdk.ClaudeSDKClient = FauxCerveau                       # le vrai client n'est jamais créé
    from jarvis_core.socle.moteur import agent_sdk
    from jarvis_core.socle.moteur import moteur
    from jarvis_core.socle.moteur.providers import AIProviderManager

    os.environ.update({"JARVIS_BASCULE": "0", "JARVIS_MOTEUR": "claude"})
    os.environ.pop("JARVIS_CHAINE", None)
    os.environ.pop("XAI_API_KEY", None)
    moteur._oublier_choix()
    moteur.claude_identifie = lambda: True
    agent_sdk._BRAIN = None
    agent_sdk._session_a_reprendre = lambda: None
    agent_sdk._reveil = lambda: ""
    agent_sdk._palace_servers = lambda: {}
    agent_sdk._noter_session = lambda sid: None                         # rien dans le vrai état de Jarvis
    agent_sdk._log_usage = lambda *a: None
    agent_sdk.AgentBrain._options = lambda self, system, reprise=None: None
    from jarvis_core.brain import fil, palace

    palace.record = lambda *a, **k: None
    fil.noter_tour = lambda *a, **k: None
    relances: list[str] = []
    ui_hook.prompt = relances.append
    out = await AIProviderManager()._agent_structured("L'utilisateur dit : fais-moi le point sur IchiVol")
    dit = out.get("speech", "")
    check("le cerveau a noté la limite et son heure (RateLimitEvent)", L.jusqu_a() == RESET, str(L.jusqu_a()))
    check("Jarvis dit : limite atteinte, je reprends à l'heure, demande gardée",
          dit.startswith("J'ai atteint ma limite d'usage : je reprends") and L.heure_fr(RESET + L.MARGE_S) in dit, dit)
    at = L.en_attente()
    check("la demande est gardée (une seule)", len(at) == 1 and at[0].quoi == "cerveau"
          and at[0].cible == "fais-moi le point sur IchiVol", str(at))
    check("relance programmée à la remise à zéro + 1 min", at and abs(at[0].a - (RESET + L.MARGE_S)) < 2)
    check("un minuteur est armé dans la boucle du Core", at and at[0].id in L._minuteurs)
    check("gardée sur disque", Path(os.environ["JARVIS_LIMITE_FICHIER"]).is_file())
    await AIProviderManager()._agent_structured("L'utilisateur dit : et la météo ?")
    at = L.en_attente()
    check("une deuxième demande remplace la première (une seule reprise)", len(at) == 1 and at[0].cible == "et la météo ?")
    out = await AIProviderManager()._agent_structured("[Consigne interne, pas une phrase du propriétaire : brief]")
    check("une consigne interne n'est jamais gardée", len(L.en_attente()) == 1 and L.en_attente()[0].cible == "et la météo ?")

    print("3. À l'heure : relancée seule, une seule fois ; annulable")
    a = L.en_attente()[0]
    a.a = time.time() + 0.05
    L._armer(a)
    await attendre(lambda: relances)
    check("la demande repart d'elle-même par une consigne au cerveau", len(relances) == 1 and "et la météo ?" in relances[0]
          and relances[0].startswith(L.MARQUE), str(relances)[:200])
    check("… puis plus jamais", not await L.relancer(a.id) and len(relances) == 1 and not L.en_attente())
    FauxCerveau.LIMITE = False
    out = await AIProviderManager()._agent_structured(relances[0])
    check("la relance aboutit quand la limite est levée", out.get("speech") == "Voici le point sur IchiVol.", str(out)[:120])
    FauxCerveau.LIMITE = True
    await AIProviderManager()._agent_structured("L'utilisateur dit : lis mes mails")
    check("nouvelle limite : demande gardée", len(L.en_attente()) == 1)
    annules = L.annuler()
    check("« annule la reprise » : annulée, rien ne repartira", len(annules) == 1 and not L.en_attente()
          and annules[0].id not in L._minuteurs)
    await AIProviderManager()._agent_structured("L'utilisateur dit : lis mes mails")
    FauxCerveau.LIMITE = False
    await AIProviderManager()._agent_structured("L'utilisateur dit : quelle heure est-il ?")
    check("le propriétaire reprend la main (une demande aboutit) : la reprise gardée est annulée", not L.en_attente())

    print("4. Un redémarrage du Core ne perd pas la reprise")
    FauxCerveau.LIMITE = True
    await AIProviderManager()._agent_structured("L'utilisateur dit : fais le point")
    ident = L.en_attente()[0].id
    L.reset()                                                     # le Core redémarre : la mémoire est vide
    check("relue sur disque", [x.id for x in L.en_attente()] == [ident])
    check("réarmée", L.rearmer() == 1 and ident in L._minuteurs)
    L.annuler()

    print("5. Une mission coupée par la limite : en pause, puis reprise par resume")
    from jarvis_core.brain import missions as M

    annonces: list[str] = []
    ui_hook.announce = lambda t: asyncio.sleep(0, annonces.append(t))
    ui_hook.emit = None
    evs: list = []
    from jarvis_core.brain import evenements

    evenements.abonner(lambda e: evs.append(e))
    g = M.Gestionnaire(FauxMission)
    M._G = g
    await g.demarrer()
    m = g.lancer("Synthèse assistants", "fais une synthèse des assistants vocaux")
    await attendre(lambda: m.en_pause_limite())
    check("la mission se met en pause (en attente, heure de reprise notée)", m.en_pause_limite() and m.etat == M.EN_ATTENTE
          and abs(m.reprendre_a - (RESET + L.MARGE_S)) < 2, f"{m.etat} {m.reprendre_a}")
    check("sa session est gardée pour la reprise", m.session_id == "sess-mission")
    check("rien n'est rendu comme « échouée »", not m.notifie and not m.erreur and not annonces, f"{m.notifie} {m.erreur}")
    check("Jarvis le dit (évènement)", any(e.type == "limite_usage" and "Synthèse assistants" in e.texte for e in evs),
          str([e.texte for e in evs]))
    check("la place se libère : elle ne repart pas seule", await attendre(lambda: g.en_cours() == 0) and len(FauxMission.clients) == 1)
    g._pomper()
    check("le pompage ne la relance pas avant l'heure", len(FauxMission.clients) == 1)
    at = [x for x in L.en_attente() if x.quoi == "mission"]
    check("une reprise est gardée pour elle", len(at) == 1 and at[0].cible == m.id)
    FauxMission.LIMITE = False
    at[0].a = time.time() + 0.05
    L._armer(at[0])
    await attendre(lambda: m.etat == M.TERMINEE)
    c = FauxMission.clients[-1]
    check("à l'heure, elle reprend SA session (resume)", len(FauxMission.clients) == 2 and c.options.resume == "sess-mission")
    check("avec la consigne de reprise après la limite", c.prompts and c.prompts[0].startswith("REPRISE APRÈS LA LIMITE D'USAGE"),
          str(c.prompts)[:120])
    check("et elle se termine normalement", m.etat == M.TERMINEE and m.resultat.startswith("Synthèse finie"), m.etat)
    FauxMission.LIMITE = True
    m2 = g.lancer("Deuxième", "autre travail")
    await attendre(lambda: m2.en_pause_limite())
    a2 = [x for x in L.en_attente() if x.cible == m2.id][0]
    a2.a = time.time() + 0.05
    L._armer(a2)
    await attendre(lambda: m2.etat == M.ECHOUEE)
    check("une deuxième limite après la reprise : pas de boucle (échouée, expliqué)", m2.etat == M.ECHOUEE
          and "de nouveau" in m2.erreur, f"{m2.etat} {m2.erreur}")
    m3 = g.lancer("Troisième", "encore")
    await attendre(lambda: m3.en_pause_limite())
    L.annuler(quoi="mission")
    check("reprise annulée : la mission est arrêtée", m3.etat == M.ARRETEE, m3.etat)
    await g.fermer()


def main() -> int:
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        os.environ["JARVIS_LIMITE_FICHIER"] = str(t / "limite.json")
        os.environ["JARVIS_MISSIONS_DIR"] = str(t / "missions")
        os.environ["JARVIS_MISSIONS_INDEX"] = "0"
        os.environ["JARVIS_BASCULE"] = "0"          # ces essais portent sur Claude seul, sans la relève
        os.environ["JARVIS_AGENT_TURN_TIMEOUT"] = "20"
        from jarvis_core.brain import evenements, memory_feed

        evenements.JOURNAL = t / "evenements.jsonl"
        memory_feed.remember = lambda *a, **k: None
        asyncio.run(scenario(t))
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
