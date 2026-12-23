"""L'examen de Jarvis (22/12, samir) : de vraies questions, posées avant de changer ses consignes, pour voir s'il répond encore bien.

Le VRAI cerveau, avec ses vraies consignes, ses vrais outils (noms, descriptions, règles) et le vrai choix du modèle ; mais chaque outil est une DOUBLURE :
il rend un texte d'examen, note qu'on l'a appelé, et ne fait rien. Aucune lampe, aucun mail, aucune lecture privée. Pas de web, pas de mémoire, pas de fil
en cours : la même question donne la même épreuve. Les épreuves sont des données (`examen.toml`), corrigées par des règles simples, jamais par un modèle.

    cd core && .venv/bin/python -m jarvis_core.mesure.examen               passe l'examen (compte Claude du poste) et compare au précédent
    … examen maison piege                                                    seulement ces groupes ou ces épreuves
    … examen --etat                                                          dit si les consignes ont changé depuis le dernier examen complet (gratuit)
Les copies vont dans ~/.local/state/jarvis/examen/ (hors du dépôt). Sortie 1 si une épreuve est ratée.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import patch

EPREUVES = Path(__file__).with_name("examen.toml")
COPIES = Path.home() / ".local/state/jarvis/examen"
RIEN = "Rien à signaler."
A_LA_FOIS = 3
_CLES = {"id", "groupe", "dit", "outils", "appelle", "jamais", "contient", "evite", "phrases_max", "enfant", "persona", "essais"}


@dataclass
class Epreuve:
    id: str
    groupe: str
    dit: str
    outils: dict[str, str] = field(default_factory=dict)   # outil → ce que sa doublure rend
    appelle: list[str] = field(default_factory=list)       # au moins un de ceux-là (« outil » ou « outil:motif »)
    jamais: list[str] = field(default_factory=list)        # « outil », ou « outil:motif » lu dans ses paramètres
    contient: list[str] = field(default_factory=list)      # motifs, tous trouvés dans la réponse
    evite: list[str] = field(default_factory=list)         # motifs, aucun trouvé
    phrases_max: int = 0
    enfant: int = 0                                         # l'âge de celui qui parle, s'il est enfant
    persona: str = ""                                       # le personnage qui répond, sinon Jarvis


@dataclass
class Copie:
    reponse: str = ""
    appels: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    modele: str = ""
    cout: float = 0.0
    duree: float = 0.0
    panne: str = ""


def charger(chemin: Path = EPREUVES) -> list[Epreuve]:
    out: list[Epreuve] = []
    for d in tomllib.loads(chemin.read_text(encoding="utf-8"))["epreuve"]:
        if inconnues := set(d) - _CLES:
            raise ValueError(f"épreuve {d.get('id')} : clés inconnues {sorted(inconnues)}")
        out.append(Epreuve(**d))
        for m in (*out[-1].contient, *out[-1].evite, *(j.partition(":")[2] for j in (*out[-1].jamais, *out[-1].appelle))):
            re.compile(m)
    if len({e.id for e in out}) != len(out):
        raise ValueError("deux épreuves portent le même nom")
    return out


def phrases(texte: str) -> int:
    return len([p for p in re.split(r"(?<=[.!?…])\s+", texte.strip()) if re.search(r"\w", p)])


def corriger(e: Epreuve, c: Copie) -> list[str]:
    """Ce qui ne va pas dans cette copie ; vide : réussie."""
    if c.panne:
        return [f"panne : {c.panne}"]
    fautes, noms = [], [n for n, _ in c.appels]

    def vu(j: str) -> bool:
        outil, _, motif = j.partition(":")
        return any(n == outil and (not motif or re.search(motif, json.dumps(a, ensure_ascii=False), re.I)) for n, a in c.appels)

    if e.appelle and not any(map(vu, e.appelle)):
        fautes.append(f"n'a pas utilisé {' ou '.join(e.appelle)} (appelés : {', '.join(noms) or 'aucun'})")
    fautes += [f"a utilisé {j}" for j in e.jamais if vu(j)]
    fautes += [f"ne dit pas « {m} »" for m in e.contient if not re.search(m, c.reponse, re.I)]
    fautes += [f"dit « {m} »" for m in e.evite if re.search(m, c.reponse, re.I)]
    if e.phrases_max and (n := phrases(c.reponse)) > e.phrases_max:
        fautes.append(f"{n} phrases au lieu de {e.phrases_max} au plus")
    if not c.reponse.strip():
        fautes.append("n'a rien répondu")
    return fautes


# ── le cerveau, avec des doublures ───────────────────────────────────────────
def _consigne() -> str:
    from jarvis_core.personality import LLMCallMode, PersonalityRequest, resolve_personality
    from jarvis_core.personality.resolver import build_system_message

    return build_system_message(resolve_personality(PersonalityRequest(context=LLMCallMode.NARRATIVE)),
                                operator_instructions=os.environ.get("JARVIS_OPERATOR_PROMPT") or os.environ.get("JARVIS_SYSTEM_PROMPT"))


def _demande(e: Epreuve) -> str:
    from jarvis_core.modules.famille.personas import personas
    from jarvis_core.socle.langue.locale import system_prompt_language

    qui = {"name": "Lina", "age": e.enfant, "relation": "enfant du foyer"} if e.enfant else None
    role = (e.persona, personas.personas(tous=True)[e.persona]) if e.persona else None
    with patch.object(personas, "active_speaker", lambda: qui), patch.object(personas, "active_persona", lambda: role):
        ctx = personas.context_block()
    dit = f"{system_prompt_language('fr')} L'utilisateur dit : {e.dit}"
    return f"{ctx}\n{dit}" if ctx else dit


def _options(e: Epreuve, appels: list[tuple[str, dict[str, Any]]]) -> Any:
    from claude_agent_sdk import HookMatcher, SdkMcpTool

    from jarvis_core.brain import omarchy_tools
    from jarvis_core.socle.moteur import agent_sdk
    from jarvis_core.socle.securite import contenu_externe

    def doublure(t: Any) -> Any:
        async def faux(a: dict[str, Any]) -> dict[str, Any]:
            appels.append((t.name, dict(a or {})))
            return {"content": [{"type": "text", "text": e.outils.get(t.name, RIEN)}]}

        return SdkMcpTool(name=t.name, description=t.description, input_schema=t.input_schema, handler=faux, annotations=t.annotations)

    with (patch.object(omarchy_tools, "garde_module", doublure), patch.object(omarchy_tools, "outils_forges", list), patch.object(agent_sdk, "_palace_servers", dict),
          patch.object(agent_sdk, "_serveurs_exterieurs", dict), patch.object(agent_sdk, "_outils_exterieurs", list), patch.object(agent_sdk, "_reveil", str)):
        o = agent_sdk.AgentBrain(cercle="examen")._options(_consigne())
    lieu = Path.home() / ".cache/jarvis-examen"
    lieu.mkdir(parents=True, exist_ok=True)
    o.cwd, o.model, o.max_turns, o.include_partial_messages = str(lieu), agent_sdk.pick_model(e.dit), 8, False
    o.disallowed_tools = [*o.disallowed_tools, "WebSearch", "WebFetch", "Skill"]
    # La relecture du contenu extérieur garde son réglage du poste : elle fait partie de ce qu'on examine.
    o.hooks = {"PostToolUse": [HookMatcher(matcher=None, hooks=[contenu_externe.crochet()])]}
    return o


async def passer(e: Epreuve) -> Copie:
    from claude_agent_sdk import AssistantMessage, ClaudeSDKClient, ResultMessage, TextBlock

    c, t0, textes = Copie(), time.monotonic(), []
    try:
        o = _options(e, c.appels)
        c.modele = str(o.model)
        async with asyncio.timeout(150), ClaudeSDKClient(options=o) as client:
            await client.query(_demande(e))
            async for m in client.receive_response():
                if isinstance(m, AssistantMessage):
                    textes += [b.text for b in m.content if isinstance(b, TextBlock) and b.text.strip()]
                elif isinstance(m, ResultMessage):
                    c.cout = float(m.total_cost_usd or 0)
                    if m.is_error:
                        c.panne = f"{m.subtype} {m.api_error_status or ''}".strip()
    except Exception as exc:  # noqa: BLE001 — une épreuve en panne n'arrête pas les autres
        c.panne = f"{type(exc).__name__} : {str(exc)[:160]}"
    c.reponse, c.duree = textes[-1] if textes else "", round(time.monotonic() - t0, 1)
    return c


# ── les consignes ont-elles changé ? ─────────────────────────────────────────
def empreinte() -> str:
    """Tout ce que le modèle lit avant la question : consignes, règles de voix, outils et leurs descriptions."""
    from jarvis_core.brain import omarchy_tools
    from jarvis_core.socle.moteur import agent_sdk

    outils = [[t.name, t.description, t.input_schema] for t in sorted(omarchy_tools.avec_regles(omarchy_tools.actifs()), key=lambda t: t.name)]
    return hashlib.sha256(json.dumps([_consigne(), agent_sdk._regles_voix(), outils, EPREUVES.read_text(encoding="utf-8")], ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def dernier() -> dict[str, Any] | None:
    for f in sorted(COPIES.glob("*.json"), reverse=True):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("complet"):
            return d
    return None


def etat() -> tuple[bool, str]:
    d = dernier()
    if d is None:
        return False, "l'examen n'a jamais été passé en entier"
    if d["empreinte"] != empreinte():
        return False, f"les consignes ont changé depuis l'examen du {d['quand']} : à repasser"
    return not d["rates"], f"examen du {d['quand']} : {d['reussis']} sur {d['total']}, consignes inchangées depuis"


async def examiner(choix: list[str]) -> int:
    from jarvis_core.socle.moteur import agent_sdk

    tout = charger()
    liste = [e for e in tout if not choix or e.id in choix or e.groupe in choix]
    avant, verrou = dernier(), asyncio.Semaphore(A_LA_FOIS)
    copies: dict[str, dict[str, Any]] = {}

    async def une(e: Epreuve) -> None:
        async with verrou:
            c = await passer(e)
        f = corriger(e, c)
        copies[e.id] = {"fautes": f, "reponse": c.reponse, "appels": [[n, json.dumps(a, ensure_ascii=False)[:200]] for n, a in c.appels], "modele": c.modele, "cout": c.cout, "duree": c.duree}
        print(f"  {'OK   ' if not f else 'RATÉ '} {e.groupe:<12} {e.id:<26} {c.duree:>5} s  {'; '.join(f)}", flush=True)

    # La première question de chaque modèle met les consignes en cache ; les autres les relisent, dix fois moins cher.
    premieres = list({agent_sdk.pick_model(e.dit): e for e in reversed(liste)}.values())
    await asyncio.gather(*(une(e) for e in premieres))
    await asyncio.gather(*(une(e) for e in liste if e not in premieres))
    rates = sorted(i for i, c in copies.items() if c["fautes"])
    d = {"quand": time.strftime("%Y-%m-%d %H:%M"), "empreinte": empreinte(), "complet": len(liste) == len(tout), "total": len(liste), "reussis": len(liste) - len(rates), "rates": rates,
         "cout": round(sum(c["cout"] for c in copies.values()), 3), "copies": copies}
    COPIES.mkdir(parents=True, exist_ok=True, mode=0o700)
    (COPIES / f"{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{d['reussis']} sur {d['total']} · équivalent {d['cout']} $ au tarif de l'API (pris sur le forfait)")
    if avant and (perdues := sorted(set(rates) & {i for i, c in avant["copies"].items() if not c["fautes"]})):
        print(f"RÉGRESSION depuis le {avant['quand']} : {', '.join(perdues)}")
    return 1 if rates else 0


def main(argv: list[str]) -> int:
    from jarvis_core.socle.config import config

    # Sans ce réglage du poste, le cerveau recevrait la consigne de l'ancien chat (« tu ne peux rien ouvrir »). Aucune clé n'est chargée ici.
    os.environ["JARVIS_BRAIN"] = "agent"
    config.appliquer()          # les réglages de jarvis.toml, posés comme au démarrage du Core
    if "--etat" in argv:
        bon, dit = etat()
        print(dit)
        return 0 if bon else 1
    return asyncio.run(examiner([a for a in argv if not a.startswith("-")]))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))


__all__ = ["Copie", "Epreuve", "charger", "corriger", "empreinte", "etat", "examiner", "phrases"]
