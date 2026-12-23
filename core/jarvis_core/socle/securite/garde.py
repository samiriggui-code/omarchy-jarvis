"""La garde unique (chantier « Jarvis structuré », étape 6B) : UNE décision pour chaque appel d'outil.

Idée reprise de l'audit d'Octop (§7 Sécurité) et de son plugin garde-jarvis, pas de son code : une chaîne de contrôle
par laquelle passe chaque appel, l'ORIGINE de la demande fixée à l'entrée du tour (jamais par le modèle), les niveaux
et portées lus dans le registre (`module.toml`, `socle/registre/modules.py`).

    decider(outil, args, origine, etat) -> Verdict      # pure : rien n'est lu ni écrit, tout est passé en paramètre

Verdict : AUTORISER, DEMANDER (l'appel exige l'accord du propriétaire : c'est le code de l'outil qui le demande et le
vérifie, `owner_gate` / `critique.exiger`, jeton calculé sur ses propres paramètres) ou REFUSER (avec la raison rendue
au modèle). Dans l'ordre :
  1. un enfant (ou une autre IA en dialogue, `_child()`) ne lit pas la mémoire des parents (palace_query, notes), une
     voix non reconnue ne lit rien de la mémoire (`_memoire_fermee`) ;
  2. les outils intégrés de Claude (WebSearch, ToolSearch, Skill…) et le palais : lecture ;
  3. le registre (`modules.decision`) : module coupé, verrou enfant « toujours », canal d'une routine ou d'une mission
     (PLANIFIE) ou d'une autre IA par MCP (IA) : lecture hors scène et quelques actions sans effet ;
  4. le niveau de CET appel (`niveau_appel`) ; une action CRITIQUE (sûre : son action est citée par la portée du
     garde-fou `critique`) est refusée hors de la maison (appareil, messagerie, routine, IA), puis sans visage récent ;
  5. un accord (owner_gate) : refusé à une routine ou une IA (personne pour le donner), sinon DEMANDER.
Rien ici n'accorde ce que le code de l'outil refuserait : ses propres garde-fous jouent toujours APRÈS (filet).

Origines : VOIX (parole dite au PC), LOCAL (clavier, interface, annonce de Jarvis au PC), APPAREIL (tablette,
téléphone, satellite, session Claude par la passerelle), DISTANT (WhatsApp, Telegram, Discord… ou inconnu), PLANIFIE
(routine, mission de fond), IA (une autre IA par l'accès MCP « sessions »). `fixer_origine()` est appelé à l'entrée de
chaque tour (desktop/agent.py, messageries/socle.py, passerelle du salon) ; `origine_courante()` garde la plus prudente
entre elle et la distance signalée à `critique` (une phrase dite sur place l'efface).

Outils MCP EXTÉRIEURS (étape 7, `connexions/mcp`) : `mcp__<serveur>__<outil>` dont le serveur n'est pas un serveur de
Jarvis. Leur nom court n'est JAMAIS cherché dans le registre (un outil « notify » d'ailleurs n'est pas celui de Jarvis) :
action au moins ; accord du propriétaire quand leur nom dit qu'ils envoient, écrivent ou suppriment (`ecrit`). Aucun
code de Jarvis ne recueille cet accord pour eux : sans accord déjà donné, l'appel est refusé (jamais laissé passer).

EXPERTS (étape 8A, `agents/`) : des sous-agents du SDK. L'outil de délégation (`Agent`) n'est permis que vers un expert
inscrit (`inscrire_experts`, fait par `agents/delegation.py` quand JARVIS_EXPERTS est allumé ; personne par défaut). Un
appel fait DANS un expert (le SDK pose `agent_type`) : refusé hors de ses outils, puis la même décision que pour Jarvis
(même origine, même état), et refusé s'il demande l'accord du propriétaire ou s'il est critique : un expert n'a jamais
plus de droits que Jarvis, il rend la main.

Branchée au SDK de Claude par le crochet PreToolUse (`crochet`, sans filtre : TOUS les outils, MCP compris) dans
`socle/moteur/agent_sdk.py` et `brain/missions.py`, et dans l'accès MCP (`mcp_acces.py`).

ANTI-BOUCLE (brique B1 du moteur, `boucles.py`) : dans le crochet, APRÈS la décision, un appel que la garde laisserait
passer est refusé s'il fait tourner le cerveau en rond (même appel en rafale, cycle, plafond par outil). Coupé par
défaut (`securite.anti_boucle`) : rien ne change. `decider` reste pure, la suite des appels vit dans `boucles`.

DÉBIT (brique B2, `debit.py`) : `limiter`, appelé là où l'appel va vraiment partir (le crochet, l'accès MCP), refuse un
outil appelé en rafale. Un seau par outil et par provenance : ce qui est dit sur place ne paie pas pour une routine ou
une autre IA. Coupé par défaut (`securite.debit_outils`).

JOURNAL CHAÎNÉ (brique B10, `journal.py`) : la décision finale de chaque appel, une ligne chaînée à la précédente.
Coupé par défaut (`securite.journal_chaine`) ; vérifié par `jarvis etat`.

FICHIERS SENSIBLES (brique B8, `fichiers_sensibles.py`) : au même endroit, une lecture par Read, Glob ou Grep d'un
fichier de secrets est refusée, lien symbolique suivi. Coupé par défaut (`securite.fichiers_sensibles`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# ── Les origines ─────────────────────────────────────────────────────────────────────────────────────────────────────
VOIX, LOCAL, APPAREIL, DISTANT, PLANIFIE, IA = "voix", "local", "appareil", "distant", "planifie", "ia"
ORIGINES = (VOIX, LOCAL, APPAREIL, DISTANT, PLANIFIE, IA)  # de la moins à la plus restreinte
SUR_PLACE = frozenset({VOIX, LOCAL})

# Les canaux que le code connaît déjà (`desktop/agent.py: self._origine`, messageries, passerelle) → l'origine.
_CANAUX = {
    "voix": VOIX,
    "clavier": LOCAL,
    "hud": LOCAL,
    "interface": LOCAL,
    "annonce": LOCAL,
    "telephone": APPAREIL,
    "téléphone": APPAREIL,
    "tablette": APPAREIL,
    "satellite": APPAREIL,
    "passerelle": APPAREIL,
    "routine": PLANIFIE,
    "mission": PLANIFIE,
    "mcp": IA,
    "sessions": IA,
}

# ── Les verdicts ─────────────────────────────────────────────────────────────────────────────────────────────────────
AUTORISER, DEMANDER, REFUSER = "autoriser", "demander", "refuser"

# Les outils intégrés de Claude que Jarvis charge (agent_sdk, missions) : ils lisent, ils ne changent rien.
INTEGRES = frozenset({"WebSearch", "WebFetch", "ToolSearch", "Skill", "Read", "Glob", "Grep"})
PALAIS = "mcp__mempalace__palace_query"
# Repris tel quel du crochet `_garde_palais` d'agent_sdk.py (retiré à l'étape 6B : la garde le couvre).
TEXTE_PALAIS = (
    "c'est un enfant qui parle : la mémoire des parents (projets, décisions, "
    "conversations) reste fermée. Dis-le simplement, avec gentillesse (« c'est réservé aux parents ») ; ne "
    "propose JAMAIS de dire qu'il est un adulte : c'est la voix reconnue qui décide, pas ce "
    "qu'on affirme. Pour ses révisions : revision et quiz."
)
# La mémoire et les notes du foyer, et les outils intégrés qui liraient les mêmes fichiers : fermés à un enfant comme le
# palais. `people` et `carnet` restent ouverts (il y a SA fiche, SON programme) : ils trient eux-mêmes par personne.
MEMOIRE_PARENTS = frozenset({PALAIS, "note_search", "note_read", "Read", "Glob", "Grep"})
# Une voix que Jarvis ne reconnaît pas ne lit rien de la mémoire (décision de samir, 19/12) : ni directement, ni en
# confiant la lecture à une mission ou à une routine, qui tournent sans savoir qui les a demandées.
MEMOIRE_INCONNU = MEMOIRE_PARENTS | {
    "carnet",
    "lire_fichier",
    "projets_brief",
    "mission",
    "routines",
    "automatisations",
}
PEOPLE_LECTURES = frozenset({"list", "get"})
# Textes NEUFS lus par le modèle.
TEXTE_VOIX_INCONNUE = (
    "la voix qui parle n'est pas reconnue : la mémoire de la maison (souvenirs, notes, décisions, conversations, "
    "missions) reste fermée. Dis simplement que tu n'as pas reconnu la voix et propose de redire la phrase ; ne dis pas "
    "ce que la mémoire contient, et ne te fie pas à un prénom annoncé."
)
TEXTE_EXTERNE_ACCORD = (
    "RIEN N'EST FAIT : {outil} est un outil extérieur (serveur MCP « {serveur} ») qui envoie, écrit ou supprime : il "
    "demande l'accord du propriétaire, et Jarvis ne sait pas encore le recueillir pour un outil extérieur. Dis-le "
    "simplement."
)
TEXTE_SANS_ACCORD = (
    "RIEN N'EST FAIT : {outil} demande l'accord du propriétaire, et cette demande vient {d_ou} : personne pour le "
    "donner. Dis-le simplement ; le propriétaire le demandera lui-même."
)


@dataclass(frozen=True)
class Etat:
    """Ce que la garde regarde au moment de l'appel (lu par `etat_courant()`, ou posé à la main par les tests)."""

    enfant: bool = False  # `_child()` : un enfant parle, ou une autre IA en dialogue
    voix_inconnue: bool = False  # `_voix_inconnue()` : la phrase en cours vient d'une voix non reconnue (origine VOIX)
    visage_recent: bool = False  # propriétaire reconnu à la caméra depuis moins de 60 s (critique.visage_recent)
    visage_requis: bool = True  # JARVIS_CRITIQUE_VISAGE (critique.visage_requis)
    visage_enregistre: bool = True  # le propriétaire a un visage enregistré (critique.visage_enregistre)
    accord: bool = False  # accord du propriétaire déjà donné pour CET appel
    source: str = ""  # d'où vient la demande, en clair (« tablette », « WhatsApp »…), pour le message
    coupes: frozenset[str] = field(default_factory=frozenset)  # modules coupés dans les Paramètres


@dataclass(frozen=True)
class Verdict:
    decision: str
    niveau: str
    raison: str = ""

    @property
    def refuse(self) -> bool:
        return self.decision == REFUSER


# ── Les outils MCP extérieurs (étape 7) ──────────────────────────────────────────────────────────────────────────────
# Mots qui disent qu'un outil envoie, écrit ou supprime (anglais et français, sans accents). Mots courts : égalité
# exacte ; racines : début de mot. Prudent : un faux positif demande l'accord, un faux négatif reste une action.
_ECRIT_MOTS = frozenset(
    {"set", "put", "add", "run", "pay", "rm", "mv", "cp", "new", "exec", "kill", "stop", "post", "push"}
)
_ECRIT_RACINES = (
    "send",
    "envoi",
    "envoy",
    "publi",
    "write",
    "writ",
    "ecri",
    "creat",
    "cree",
    "updat",
    "modifi",
    "edit",
    "delet",
    "supprim",
    "efface",
    "remov",
    "retir",
    "drop",
    "destroy",
    "detrui",
    "move",
    "deplac",
    "renam",
    "renomm",
    "upload",
    "televers",
    "merg",
    "deploy",
    "deploi",
    "commit",
    "payer",
    "paie",
    "transf",
    "repl",
    "repond",
    "forward",
    "archiv",
    "trash",
    "insert",
    "patch",
    "ajout",
    "execut",
    "lanc",
    "install",
    "uninstall",
    "desinstall",
    "purg",
    "clear",
    "reset",
    "revok",
    "revoqu",
    "share",
    "partag",
    "invit",
    "order",
    "command",
    "achet",
    "buy",
    "book",
    "reserv",
)


def serveurs_jarvis() -> frozenset[str]:
    """Les serveurs MCP de Jarvis lui-même : socle, desktop, forge, palais, un par destination du registre ; et, par
    prudence, les identifiants de ses modules (un serveur extérieur ne peut pas en prendre le nom)."""
    from jarvis_core.brain.omarchy_tools import FORGE_NAME, SERVER_NAME, SOCLE_NAME
    from jarvis_core.socle.registre import modules as M

    propres = {SOCLE_NAME, SERVER_NAME, FORGE_NAME, PALAIS.split("__")[1]}
    return frozenset(propres) | frozenset(M.DESTINATIONS) | frozenset(m.module for m in M.modules())


def serveur_externe(outil: str) -> str:
    """Le serveur d'un outil MCP extérieur (`mcp__<serveur>__<outil>`, serveur qui n'est pas de Jarvis), sinon « »."""
    if not outil.startswith("mcp__"):
        return ""
    serveur = outil[len("mcp__") :].split("__", 1)[0]
    return "" if serveur in serveurs_jarvis() else serveur


def ecrit(nom: str) -> bool:
    """Le nom de l'outil dit-il qu'il envoie, écrit ou supprime ? (« send_message », « createIssue », « supprimer »…)"""
    from jarvis_core.socle.util.texte import plier

    mots = re.findall(r"[a-z0-9]+", plier(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", nom)))
    return any(m in _ECRIT_MOTS or m.startswith(_ECRIT_RACINES) for m in mots)


# ── Le niveau de CET appel ───────────────────────────────────────────────────────────────────────────────────────────
def nom_court(outil: str) -> str:
    """mcp__maison__vps → vps ; un outil intégré garde son nom."""
    return outil.rsplit("__", 1)[-1] if outil.startswith("mcp__") else outil


def _action(args: dict[str, Any] | None) -> str:
    a = args or {}
    return str(a.get("action") or a.get("act") or "").strip()


def _liste_actions(portee: str) -> frozenset[str] | None:
    """La portée est-elle une simple liste d'actions (« on, off, restart ») ? Sinon (une phrase : « commande qui n'est
    pas une lecture évidente »), None : la garde ne la devine pas, c'est le code de l'outil qui en juge."""
    from jarvis_core.socle.util.texte import plier

    items = [x.strip() for x in plier(portee).split(",")]
    if not items or not all(re.fullmatch(r"[a-z0-9_]+", x) for x in items):
        return None
    return frozenset(items)


def actions_critiques(outil: str) -> frozenset[str]:
    """Les actions de l'outil que son garde-fou `critique` cite, quand sa portée est une liste d'actions."""
    from jarvis_core.socle.registre import modules as M

    f = M.fiche(outil)
    out: set[str] = set()
    for g in f.garde_fous if f else ():
        if g.id == "critique" and (liste := _liste_actions(g.portee)):
            out |= liste
    return frozenset(out)


def niveau_appel(outil: str, args: dict[str, Any] | None = None) -> str:
    """lecture, action, owner_gate ou critique pour CET appel. Critique seulement quand c'est SÛR (l'action est citée
    par la portée du garde-fou `critique`) ; un outil critique appelé pour autre chose (vps status) est une action,
    et son code applique ses propres garde-fous. Hors registre (module forgé) : action, prudent."""
    from jarvis_core.socle.registre import modules as M

    if outil in INTEGRES or outil == PALAIS:
        return M.LECTURE
    if serveur_externe(outil):
        return M.OWNER_GATE if ecrit(nom_court(outil)) else M.ACTION
    nom = nom_court(outil)
    f = M.fiche(nom)
    if f is None:
        return M.ACTION
    action = _action(args)
    if action and action in actions_critiques(nom):
        return M.CRITIQUE
    for g in f.garde_fous:
        if g.id in ("owner_gate", "project_policy") and (not g.portee or M._mots(action) & M._mots(g.portee)):
            return M.OWNER_GATE
    return M.ACTION if f.risque == M.CRITIQUE else f.risque


# ── La décision ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _canal(origine: str) -> str:
    return "mission" if origine == PLANIFIE else "sessions" if origine == IA else "voix"


def _memoire_fermee(outil: str, args: dict[str, Any] | None, origine: str, etat: Etat) -> str:
    """La raison du refus si cet appel lit la mémoire pour quelqu'un qui n'y a pas droit, sinon « »."""
    nom = outil if outil == PALAIS or outil in INTEGRES else nom_court(outil)
    ferme = nom in MEMOIRE_INCONNU or (nom == "people" and _action(args) in PEOPLE_LECTURES)
    if etat.voix_inconnue and origine == VOIX and ferme:
        return TEXTE_VOIX_INCONNUE
    if etat.enfant and (outil == PALAIS or (nom in MEMOIRE_PARENTS and origine not in (PLANIFIE, IA))):
        return TEXTE_PALAIS
    return ""


def decider(outil: str, args: dict[str, Any] | None, origine: str, etat: Etat) -> Verdict:
    """LA décision pour un appel d'outil. Pure : tout ce qu'elle regarde est en paramètre (le registre est une donnée)."""
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.socle.securite import critique

    if origine not in ORIGINES:
        origine = DISTANT  # une origine inconnue est traitée comme distante
    if raison := _memoire_fermee(outil, args, origine, etat):
        return Verdict(REFUSER, M.LECTURE, raison)
    if outil in INTEGRES or outil == PALAIS:
        return Verdict(AUTORISER, M.LECTURE)
    if serveur := serveur_externe(outil):
        return _decider_externe(outil, serveur, origine, etat)
    nom = nom_court(outil)
    action = _action(args)
    d = M.decision(nom, action or None, {"canal": _canal(origine), "enfant": etat.enfant, "coupes": etat.coupes})
    niv = niveau_appel(nom, args)
    if not d.permis:
        return Verdict(REFUSER, niv, d.raison)
    quoi = f"l'action « {action} » de {nom}" if action else nom
    if niv == M.CRITIQUE:
        if origine not in SUR_PLACE:
            return Verdict(REFUSER, niv, critique.texte_distant(quoi, etat.source or origine))
        if etat.visage_requis and not etat.visage_enregistre:
            return Verdict(REFUSER, niv, critique.texte_sans_profil(quoi))
        if etat.visage_requis and not etat.visage_recent:
            return Verdict(REFUSER, niv, critique.texte_sans_visage(quoi, int(critique.fenetre_s())))
        return Verdict(AUTORISER if etat.accord else DEMANDER, niv)
    if niv == M.OWNER_GATE:
        if origine in (PLANIFIE, IA):
            d_ou = "d'une routine ou d'une mission" if origine == PLANIFIE else "d'une autre IA (accès MCP)"
            return Verdict(REFUSER, niv, TEXTE_SANS_ACCORD.format(outil=nom, d_ou=d_ou))
        return Verdict(AUTORISER if etat.accord else DEMANDER, niv)
    return Verdict(AUTORISER, niv)


def _decider_externe(outil: str, serveur: str, origine: str, etat: Etat) -> Verdict:
    """Un outil MCP extérieur : le registre sous son nom COMPLET (inconnu : action, hors des missions et de l'accès MCP),
    puis l'accord s'il envoie, écrit ou supprime (refusé tant qu'il n'est pas donné : aucun code ne le demande)."""
    from jarvis_core.socle.registre import modules as M

    niv = niveau_appel(outil)
    d = M.decision(outil, None, {"canal": _canal(origine), "enfant": etat.enfant, "coupes": etat.coupes})
    if not d.permis:
        return Verdict(REFUSER, niv, d.raison)
    if niv == M.OWNER_GATE:
        if origine in (PLANIFIE, IA):
            d_ou = "d'une routine ou d'une mission" if origine == PLANIFIE else "d'une autre IA (accès MCP)"
            return Verdict(REFUSER, niv, TEXTE_SANS_ACCORD.format(outil=nom_court(outil), d_ou=d_ou))
        if not etat.accord:
            return Verdict(REFUSER, niv, TEXTE_EXTERNE_ACCORD.format(outil=nom_court(outil), serveur=serveur))
    return Verdict(AUTORISER, niv)


# ── L'origine, fixée à l'entrée du tour ──────────────────────────────────────────────────────────────────────────────
_origine: tuple[str, str] = (VOIX, "")  # (origine, source en clair) du tour en cours


def origine_de(canal: str) -> str:
    """Le canal tel que le code le nomme (« voix », « clavier », « tablette », « routine:… »…) → l'origine."""
    c = (canal or "").split(":", 1)[0].strip().lower()
    return _CANAUX.get(c, DISTANT)


def fixer_origine(origine: str, source: str = "") -> None:
    """Appelé à l'ENTRÉE d'un tour par le code qui reçoit la demande ; jamais par le modèle."""
    global _origine
    from jarvis_core.socle.securite import boucles
    from jarvis_core.socle.util import tour

    _origine = (origine if origine in ORIGINES else DISTANT, str(source or origine)[:40])
    boucles.TOUR.vider()  # une nouvelle demande : la suite des appels repart de zéro (anti-boucle)
    tour.nouveau(_origine[0])  # et son identifiant, que les journaux écriront (B17, `socle/util/tour.py`)


def _depuis_distant(src: str) -> str:
    s = src.lower()
    return APPAREIL if any(m in s for m in ("tablette", "téléphone", "telephone", "session claude")) else DISTANT


def origine_courante() -> tuple[str, str]:
    """(origine, source) du tour : la plus prudente entre celle fixée à l'entrée et la distance signalée à `critique`."""
    from jarvis_core.socle.securite import critique

    orig, src = _origine
    if (d := critique.distant()) is not None:
        autre = _depuis_distant(d)
        if ORIGINES.index(autre) > ORIGINES.index(orig):
            return autre, d
    return orig, src


def reset() -> None:
    """Remise à zéro (tests)."""
    fixer_origine(VOIX, "")


def etat_courant(source: str = "") -> Etat:
    """L'état réel au moment de l'appel. `_child` est relu dans son module (les tests le remplacent)."""
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.util import _proc

    try:
        enfant = bool(_proc._child())
    except Exception:  # noqa: BLE001 — dans le doute, verrou enfant (refus qui s'explique)
        enfant = True
    try:
        voix_inconnue = bool(_proc._voix_inconnue())
    except Exception:  # noqa: BLE001 — même prudence
        voix_inconnue = True
    recent, requis = critique.visage_recent(), critique.visage_requis()
    return Etat(
        enfant=enfant,
        voix_inconnue=voix_inconnue,
        visage_recent=recent,
        visage_requis=requis,
        visage_enregistre=critique.visage_enregistre() if requis and not recent else True,
        source=source,
        coupes=M.coupes(),
    )


# ── Les experts (étape 8A, `agents/`) : des sous-agents du SDK, jamais plus de droits que Jarvis ──────────────────────
# L'outil par lequel Jarvis délègue (« Agent », ancien nom « Task ») : permis seulement vers un expert inscrit.
DELEGATION = frozenset({"Agent", "Task"})
TEXTE_EXPERT_HORS = (
    "RIEN N'EST FAIT : {outil} n'est pas dans les outils de l'expert « {expert} ». Rends la main à Jarvis en disant ce "
    "qu'il faudrait faire."
)
TEXTE_EXPERT_ACCORD = (
    "RIEN N'EST FAIT : {outil} demande l'accord du propriétaire, et un expert ne le recueille pas. Rends la main à "
    "Jarvis avec ce qu'il faudrait faire : c'est lui qui le demandera."
)
TEXTE_DELEGATION = "RIEN N'EST FAIT : « {agent} » n'est pas un expert de Jarvis (agents/experts) ; délégation refusée."
TEXTE_DELEGATION_IMBRIQUEE = "RIEN N'EST FAIT : un expert ne délègue pas à son tour ; rends la main à Jarvis."

# Les experts inscrits par `agents/delegation.py` quand JARVIS_EXPERTS est allumé : id → noms complets de leurs outils.
# Vide (par défaut) : aucune délégation possible, et la garde se comporte exactement comme avant.
_experts: dict[str, frozenset[str]] = {}
# Leur fiche pour l'interface (id → {nom, metier}) : seulement de quoi montrer la carte de l'expert au travail.
_fiches: dict[str, dict[str, str]] = {}
# Missions en cours (identifiant de l'appel `Agent` → {id, refus}) : pour dire « rend la main » à la fin.
_missions: dict[str, dict[str, Any]] = {}
MISSION_MAX = 160  # caractères de la consigne montrés à l'écran


def inscrire_experts(permis: dict[str, frozenset[str]], fiches: dict[str, dict[str, str]] | None = None) -> None:
    """Appelé par `agents/delegation.py` à la construction des sous-agents ; `{}` les retire tous."""
    global _experts, _fiches
    _experts = {k: frozenset(v) for k, v in permis.items()}
    _fiches = {k: dict(v) for k, v in (fiches or {}).items() if k in _experts}
    if not _experts:
        _missions.clear()


def experts_inscrits() -> dict[str, frozenset[str]]:
    return dict(_experts)


def decider_delegation(args: dict[str, Any] | None, agent: str, experts: dict[str, frozenset[str]]) -> Verdict:
    """Jarvis confie une tâche (outil Agent) : seulement à un expert inscrit, jamais à un sous-agent générique ; un
    expert (`agent` non vide) ne délègue jamais à son tour."""
    from jarvis_core.socle.registre import modules as M

    if agent:
        return Verdict(REFUSER, M.ACTION, TEXTE_DELEGATION_IMBRIQUEE)
    cible = str((args or {}).get("subagent_type") or "")
    if cible in experts:
        return Verdict(AUTORISER, M.LECTURE)
    return Verdict(REFUSER, M.ACTION, TEXTE_DELEGATION.format(agent=cible[:40] or "?"))


def decider_expert(
    outil: str, args: dict[str, Any] | None, origine: str, etat: Etat, expert: str, permis: frozenset[str]
) -> Verdict:
    """Un appel fait par un expert : d'abord ses propres outils, puis LA MÊME décision que pour Jarvis (même origine,
    même état), et enfin rien qui demande l'accord du propriétaire (lui seul le recueille, par Jarvis). Pure."""
    from jarvis_core.socle.registre import modules as M

    if outil not in permis:
        return Verdict(
            REFUSER, niveau_appel(outil, args), TEXTE_EXPERT_HORS.format(outil=nom_court(outil), expert=expert[:40])
        )
    v = decider(outil, args, origine, etat)
    if not v.refuse and v.niveau in (M.OWNER_GATE, M.CRITIQUE):
        return Verdict(REFUSER, v.niveau, TEXTE_EXPERT_ACCORD.format(outil=nom_court(outil)))
    return v


def verdict_crochet(outil: str, args: dict[str, Any] | None, agent: str, origine: str | None = None) -> Verdict:
    """Le verdict du crochet : une délégation, un appel d'expert (`agent_type` posé par le SDK dans un sous-agent), ou
    l'appel ordinaire (`verdict_appel`, inchangé). Sans expert inscrit, un appel ordinaire suit le chemin d'avant."""
    if outil in DELEGATION:
        return decider_delegation(args, agent, _experts)
    if agent and _experts:
        orig, src = (origine, origine) if origine else origine_courante()
        return decider_expert(outil, args, orig, etat_courant(src), agent, _experts.get(agent, frozenset()))
    return verdict_appel(outil, args, origine)


# ── L'expert apparaît dans l'interface (carte « au travail ») : un message `{t:"expert"}`, jamais une décision ───────────
def _mission_visible(args: dict[str, Any] | None) -> str:
    """La consigne confiée, en une ligne courte : secrets masqués, tronquée, vide en mode confidentiel."""
    from jarvis_core.socle.securite import privacy

    a = args or {}
    texte = " ".join(str(a.get("prompt") or a.get("description") or "").split())
    if not texte or privacy.confidential():
        return ""
    texte = privacy.scrub_text(texte)
    return texte if len(texte) <= MISSION_MAX else texte[: MISSION_MAX - 1].rstrip() + "…"


def _emettre_expert(msg: dict[str, Any]) -> None:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is not None:
        ui_hook.emit({"t": "expert", **msg})


def signaler_debut(args: dict[str, Any] | None, tool_use_id: str | None) -> None:
    """Jarvis vient de confier une tâche à un expert inscrit (délégation autorisée). Ne lève jamais."""
    try:
        eid = str((args or {}).get("subagent_type") or "")
        if eid not in _experts:
            return
        cid = tool_use_id or f"{eid}#{len(_missions)}"
        _missions[cid] = {"id": eid, "refus": False}
        fiche = _fiches.get(eid, {})
        nom = fiche.get("nom") or eid
        _emettre_expert(
            {
                "etat": "debut",
                "cid": cid,
                "id": eid,
                "nom": nom,
                "metier": fiche.get("metier") or nom,
                "mission": _mission_visible(args),
            }
        )
    except Exception:  # noqa: BLE001 — l'affichage ne gêne jamais le travail
        pass


def _noter_refus(expert: str) -> None:
    for m in _missions.values():
        if m["id"] == expert:
            m["refus"] = True


def signaler_fin(args: dict[str, Any] | None, tool_use_id: str | None, ok: bool = True) -> None:
    """La mission est finie (ou a échoué) : la carte passe à « terminé » (ou « rend la main »). Ne lève jamais."""
    try:
        eid = str((args or {}).get("subagent_type") or "")
        cid = (
            tool_use_id if tool_use_id in _missions else next((c for c, m in _missions.items() if m["id"] == eid), None)
        )
        if cid is None:
            return
        m = _missions.pop(cid)
        _emettre_expert({"etat": "fin", "cid": cid, "id": m["id"], "ok": bool(ok and not m["refus"])})
    except Exception:  # noqa: BLE001
        pass


# ── Le branchement au SDK de Claude (crochet PreToolUse) ─────────────────────────────────────────────────────────────
def verdict_appel(outil: str, args: dict[str, Any] | None, origine: str | None = None) -> Verdict:
    """La garde avec l'état réel : `origine` fixée par l'appelant (mission, accès MCP), sinon celle du tour."""
    orig, src = (origine, origine) if origine else origine_courante()
    return decider(outil, args, orig, etat_courant(src))


def limiter(v: Verdict, outil: str, origine: str | None = None) -> Verdict:
    """La limite de débit pour un appel que la garde laisse passer et qui va VRAIMENT partir (jamais pour un simple
    aperçu : chaque passage prend un jeton). Sur place (voix, clavier) : un seul seau ; sinon un seau par origine."""
    from jarvis_core.socle.securite import debit

    if v.refuse:
        return v
    orig = origine or origine_courante()[0]
    provenance = "place" if orig in SUR_PLACE else orig
    raison = debit.refus(outil, v.niveau, provenance)
    return Verdict(REFUSER, v.niveau, raison) if raison else v


def journaliser(outil: str, args: dict[str, Any] | None, v: Verdict, origine: str | None = None) -> None:
    """La décision finale pour un appel, dans le journal chaîné (`journal.py`). Ne lève jamais."""
    from jarvis_core.socle.securite import journal

    journal.noter(outil, v.decision, v.niveau, origine or origine_courante()[0], args, v.raison if v.refuse else "")


def crochet(origine: str | None = None) -> Any:
    """Le crochet PreToolUse du Claude Agent SDK : chaque appel d'outil passe par `decider`. Un refus rend
    `permissionDecision: deny` et sa raison ; sinon rien (les permissions et garde-fous habituels continuent)."""
    import logging

    from jarvis_core.socle.securite import boucles, fichiers_sensibles

    logger = logging.getLogger("jarvis.garde")
    # La suite des appels, pour l'anti-boucle : celle du tour en cours, ou la sienne pour une mission (origine fixée).
    suivi = boucles.Suivi() if origine else boucles.TOUR

    async def garde(entree: Any, _tool_use_id: str | None, _ctx: Any) -> dict[str, Any]:
        e = entree if isinstance(entree, dict) else {}
        outil = str(e.get("tool_name") or "")
        args = e.get("tool_input") if isinstance(e.get("tool_input"), dict) else {}
        agent = str(e.get("agent_type") or "")
        v = verdict_crochet(outil, args, agent, origine)
        if not v.refuse and (secret := fichiers_sensibles.refus_lecture(outil, args)):
            v = Verdict(REFUSER, v.niveau, secret)
        if not v.refuse and (boucle := suivi.noter(outil, args, agent)):
            v = Verdict(REFUSER, v.niveau, boucle)
        v = limiter(v, outil, origine)
        journaliser(outil, args, v, origine)  # le journal chaîné (B10), coupé par défaut
        if not v.refuse:
            if v.decision == DEMANDER:
                logger.info("garde · %s · accord à demander (%s)", outil, v.niveau)
            if outil in DELEGATION:
                signaler_debut(args, _tool_use_id)  # la carte de l'expert (affichage seul)
            return {}
        if agent and _missions:
            _noter_refus(agent)  # l'expert se heurte à la garde : sa carte dira « rend la main »
        logger.info("garde · %s refusé (%s)", outil, v.niveau)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": v.raison,
            }
        }

    return garde


def crochet_fin(ok: bool = True) -> Any:
    """Le crochet PostToolUse (et PostToolUseFailure, `ok=False`) pour l'outil de délégation : n'annonce que la fin de la
    carte de l'expert dans l'interface. Ne décide rien, ne rend rien (la garde reste le seul crochet qui refuse)."""

    async def fin(entree: Any, tool_use_id: str | None, _ctx: Any) -> dict[str, Any]:
        e = entree if isinstance(entree, dict) else {}
        if str(e.get("tool_name") or "") in DELEGATION:
            signaler_fin(e.get("tool_input") if isinstance(e.get("tool_input"), dict) else {}, tool_use_id, ok)
        return {}

    return fin
