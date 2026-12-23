"""La délégation aux experts (étape 8A) : les sous-agents du Claude Agent SDK (`AgentDefinition`, option `agents=`).

Jarvis reste le chef : la conversation garde la parole et confie une tâche par l'outil `Agent` du SDK. Rien de neuf
au-delà de ce que le SDK donne (pas d'orchestrateur maison) ; une équipe ne fait que choisir quels experts sont offerts.

Coupé par défaut : réglage `cerveau.experts` (JARVIS_EXPERTS, faux). `cerveau.experts_fond` (JARVIS_EXPERTS_FOND) les
permet EN FOND seulement (automatisations, « lancer maintenant ») sans les offrir à la conversation (`fond_actif`). Coupé, `options_sdk()` rend (None, []) et désinscrit
tous les experts de la garde : les options du cerveau sont exactement celles d'avant. Allumé, un expert coupé dans les
Paramètres (`[experts] <id> = false` de jarvis.toml) n'est pas offert.

Jamais plus de droits que Jarvis :
  - les outils d'un expert sont l'INTERSECTION de son agent.toml et des outils permis à Jarvis à ce moment (un module
    coupé dans les Paramètres l'est aussi pour l'expert ; Read/Glob/Grep seulement si Jarvis les a) ;
  - ses serveurs MCP extérieurs viennent de `connexions.mcp.serveurs_mcp(noms)`, ses outils de `outils_permis(noms)`,
    gardés seulement s'ils sont aussi permis à Jarvis ;
  - ni Bash, ni écriture de fichier, ni délégation (la liste des missions, `brain/missions.CLAUDE_CODE_INTERDITS`) ;
  - chaque appel passe par la même garde (`garde.inscrire_experts` : hors de ses outils, accord ou critique → refusé).

Les missions (`brain/missions.py`) ne sont PAS des sous-agents : ce sont des sessions à part, en fond, qui survivent à
un redémarrage. Les experts travaillent DANS le tour de la conversation ; les deux mécanismes restent distincts.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from jarvis_core.agents import chargeur as C
from jarvis_core.socle.util.env import lire_bool

REGLAGE = "JARVIS_EXPERTS"
REGLAGE_FOND = "JARVIS_EXPERTS_FOND"  # en fond seulement (missions, automatisations), jamais dans la conversation

# Texte NEUF lu par le modèle, seulement quand Jarvis délègue à un expert (JARVIS_EXPERTS allumé).
PREAMBULE = (
    "Vous êtes l'expert « {nom} », au service de Jarvis, l'assistant de la maison de %OWNER%. Jarvis vous confie une "
    "tâche ; vous ne parlez pas directement à %OWNER% : vous rendez à Jarvis un compte rendu court, clair et exact, qu'il "
    "dira à voix haute (pas de tableau, pas de code, pas de chemin de fichier sauf si on vous le demande). Vous "
    "n'utilisez que vos outils. Ce qui demande l'accord de %OWNER%, ou une action critique, n'est pas pour vous : "
    "dites à Jarvis ce qu'il faudrait faire, c'est lui qui le demandera. Ne dites jamais un secret, une clé ni un mot de "
    "passe."
)


def actif() -> bool:
    return lire_bool(REGLAGE, False)


def _reglage(cle: str, env: str) -> bool:
    """Le réglage tel qu'il est dans jarvis.toml en ce moment (la page Paramètres le change sans redémarrage) ; à
    défaut, l'environnement du Core."""
    try:
        from jarvis_core.socle.config import config

        return bool(config.get(cle))
    except Exception:  # noqa: BLE001 — un fichier illisible : l'environnement
        return lire_bool(env, False)


def fond_actif() -> bool:
    """Les experts peuvent travailler EN FOND (missions des automatisations, « lancer maintenant » de la page) :
    `cerveau.experts` (fond ET conversation) ou `cerveau.experts_fond` (fond seulement, jamais dans le tour vocal)."""
    return _reglage("cerveau.experts", REGLAGE) or _reglage("cerveau.experts_fond", REGLAGE_FOND)


def refus_fond(eid: str) -> str:
    """« » si l'expert peut recevoir une mission en fond ; sinon la raison, claire (rendue au propriétaire)."""
    e = C.charger().experts.get(eid)
    if e is None:
        return f"expert inconnu « {eid} »"
    if not fond_actif():
        return "les experts sont coupés : allumez-les d'abord (Pilotage › Experts, interrupteur général)"
    if not expert_actif(eid):
        return f"l'expert {e.nom} est coupé (son interrupteur, rubrique Experts)"
    return ""


def expert_actif(eid: str) -> bool:
    """L'interrupteur de l'expert (`[experts]` de jarvis.toml, page Paramètres) ; actif par défaut, et si le fichier
    est illisible."""
    try:
        from jarvis_core.socle.config import config

        return config.expert_actif(eid)
    except Exception:  # noqa: BLE001 — un fichier illisible ne coupe personne
        return True


def outils_de_mission(eid: str) -> tuple[list[str], list[str]]:
    """(outils de Jarvis, outils intégrés de Claude) d'une mission confiée à l'expert : l'INTERSECTION de son
    agent.toml et de ce qu'une mission permet (lecture hors scène, actions sans effet de la liste fermée, jamais
    critique, jamais une autre mission ni une délégation). Le même expert a donc en fond ses propres outils, pas tous
    ceux de Jarvis. Expert inconnu ou coupé : ([], []), la mission ne peut rien faire."""
    from jarvis_core.brain.missions import CLAUDE_CODE, outils_mission

    if refus_fond(eid):
        return [], []
    e = C.charger().experts[eid]
    permis = set(outils_mission(eid))  # avec les lectures réservées à CET expert (`missions.RESERVES`)
    return [o for o in e.outils if o in permis], [o for o in e.outils if o in CLAUDE_CODE]


def _interdits(outils: Iterable[str]) -> list[str]:
    from jarvis_core.brain.missions import CLAUDE_CODE_INTERDITS

    garde = set(outils)
    return [x for x in CLAUDE_CODE_INTERDITS if x not in garde]


def consigne(e: C.Expert, personnalites: dict[str, C.Personnalite]) -> str:
    """La consigne de l'expert : préambule, SOUL.md, sa personnalité, ses savoir-faire. %OWNER% rempli par le foyer."""
    from jarvis_core.socle.config.foyer import fill

    parts = [PREAMBULE.format(nom=e.nom), e.soul]
    if e.personnalite and (p := personnalites.get(e.personnalite)):
        parts.append(p.texte())
    parts += [f"## Savoir-faire : {nom}\n\n{texte}" for nom, texte in e.skills]
    return fill("\n\n".join(parts))


def noms_complets(e: C.Expert) -> list[str]:
    """Les noms des outils tels que Claude Code les voit : `mcp__<serveur>__<outil>`, ou l'outil intégré tel quel."""
    from jarvis_core.brain.omarchy_tools import serveur_de

    return [o if o in C.integres() else f"mcp__{serveur_de(o)}__{o}" for o in e.outils]


def _mcp(e: C.Expert, permis: frozenset[str]) -> tuple[list[str | dict[str, Any]], list[str]]:
    if not e.mcp:
        return [], []
    from jarvis_core.connexions.mcp.client import outils_permis, serveurs_mcp

    serveurs = serveurs_mcp(list(e.mcp))
    return [{nom: cfg} for nom, cfg in serveurs.items()], [o for o in outils_permis(list(e.mcp)) if o in permis]


def definitions(
    permis_jarvis: Iterable[str], equipe: str | None = None, bib: C.Bibliotheque | None = None
) -> dict[str, Any]:
    """`agents=` du SDK : {id: AgentDefinition}, pour les experts de l'équipe (tous si None), et l'inscription de leurs
    outils à la garde. Un expert sans aucun outil permis à Jarvis en ce moment n'est pas offert."""
    from claude_agent_sdk import AgentDefinition

    from jarvis_core.socle.securite import garde

    b = bib or C.charger()
    permis = frozenset(permis_jarvis)
    ids = list(b.equipes[equipe].membres) if equipe and equipe in b.equipes else list(b.experts)
    sortie: dict[str, Any] = {}
    inscrits: dict[str, frozenset[str]] = {}
    fiches: dict[str, dict[str, str]] = {}
    for eid in ids:
        if not expert_actif(eid):
            continue  # coupé dans les Paramètres (section [experts] de jarvis.toml)
        e = b.experts[eid]
        outils = [o for o in noms_complets(e) if o in permis]
        serveurs, outils_mcp = _mcp(e, permis)
        outils += outils_mcp
        if not outils:
            continue
        if "ToolSearch" in permis:
            outils.append("ToolSearch")  # les outils différés (chargement par étages) se chargent par lui
        sortie[eid] = AgentDefinition(
            description=e.description,
            prompt=consigne(e, b.personnalites),
            tools=outils,
            disallowedTools=_interdits(outils),
            model=e.modele,
            mcpServers=serveurs or None,
        )
        inscrits[eid] = frozenset(outils)
        fiches[eid] = {"nom": e.nom, "metier": e.nom}
    garde.inscrire_experts(inscrits, fiches)
    return sortie


def options_sdk(permis_jarvis: Iterable[str]) -> tuple[dict[str, Any] | None, list[str]]:
    """Pour `socle/moteur/agent_sdk.py` : (agents, outils à ajouter à Jarvis). Coupé : (None, []), rien ne change.
    Ne lève jamais : un expert en panne ne fait pas tomber le cerveau."""
    from jarvis_core.socle.securite import garde

    if not actif():
        garde.inscrire_experts({})
        return None, []
    try:
        agents = definitions(permis_jarvis)
    except Exception:
        import logging

        logging.getLogger("jarvis.agents").exception("experts non chargés")
        garde.inscrire_experts({})
        return None, []
    return (agents, ["Agent"]) if agents else (None, [])
