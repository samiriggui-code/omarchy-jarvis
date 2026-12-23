"""Missions : le travail long confié par la conversation vocale (cahier des charges §5.9).

La conversation de Jarvis COORDONNE : elle écoute, répond vite et confie ce qui est long (recherche en plusieurs étapes,
lecture de beaucoup de fichiers, synthèse). Une mission est une session Agent SDK À PART (son propre `ClaudeSDKClient`,
jamais celle de la conversation), avec sa consigne, ses outils et ses permissions ; elle travaille en fond, note sa
progression sur disque et se reprend après un redémarrage du Core (option `resume` avec le `session_id` noté).

  - État : ~/.local/state/jarvis/missions/<id>.json (JARVIS_MISSIONS_DIR pour les tests), un fichier par mission.
  - Plafond : JARVIS_MISSIONS_MAX missions en cours à la fois (défaut 2, coût en jetons) ; les suivantes attendent.
  - Un propriétaire par dossier : une mission est refusée si une autre mission active travaille déjà dans ce dossier
    (le même, un parent ou un sous-dossier).
  - Permissions (§5.3) : les outils « lecture » du registre (`modules.py`) sauf ceux qui prennent la scène (interface,
    voix, caméra, écran : ils appartiennent à la conversation), plus les actions SANS effet extérieur listées dans
    `ACTIONS_SANS_EFFET`, plus Read, Glob, Grep, WebSearch, WebFetch. JAMAIS d'outil critique, ni Bash, ni écriture de
    fichier par Claude Code, ni push, déploiement, envoi de message ou suppression. Les fichiers de secrets sont refusés
    à la lecture (`lectures_interdites()`).
  - Fin : `notifier(mission)` : annonce courte à voix haute si le bureau est là (`ui_hook.announce`), résultat affiché
    (outil `display`), trace dans la mémoire (aile « decisions » du palais, `memory_feed.remember`, garde mémoire
    appliquée). ntfy n'existe pas encore : `_ntfy()` est le point d'entrée réservé (aujourd'hui : notification de bureau).

  - Limite d'usage du compte (2/11, `brain/limite_usage.py`) : une mission qui bute sur la limite se met en pause
    (« en attente », `reprendre_a` noté), le dit (évènement), et reprend SA session (`resume`) seule à l'heure de remise
    à zéro, une seule fois ; « annule la reprise » (outil `limite_usage`) l'arrête.

Variables : JARVIS_MISSIONS_DIR, JARVIS_MISSIONS_MAX (2), JARVIS_MISSIONS_MAX_TURNS (30, plafonné à 60),
JARVIS_MISSIONS_TIMEOUT (secondes, 3600), JARVIS_MISSIONS_MODEL (défaut JARVIS_AGENT_MODEL), JARVIS_MISSIONS_EFFORT
(medium), JARVIS_MISSIONS_DELAI_S (délai avant la reprise au démarrage du Core, 20).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Awaitable, Callable
from jarvis_core.socle.util.env import lire_entier as _env_int

logger = logging.getLogger("jarvis.missions")

EN_ATTENTE, EN_COURS, TERMINEE, ECHOUEE, ARRETEE = "en attente", "en cours", "terminée", "échouée", "arrêtée"
ETATS = (EN_ATTENTE, EN_COURS, TERMINEE, ECHOUEE, ARRETEE)
ACTIFS = (EN_ATTENTE, EN_COURS)
REPRISES_MAX = 2                  # au-delà, une mission coupée par des redémarrages n'est plus relancée (pas de boucle)
TOURS_PLAFOND = 60

# ── Permissions ──────────────────────────────────────────────────────────────────────────────────────────────────────
# Outils « lecture » du registre qui PRENNENT LA SCÈNE : ils affichent dans l'interface, parlent, regardent par la
# caméra ou l'écran. Ils appartiennent à la conversation, pas à un travail de fond (et la caméra est privée).
SCENE = frozenset({
    "display", "ambiance", "documentary", "diagram", "youtube_play", "player", "flight_map", "sentinelle",   # interface
    "camera_look", "camera_live", "object_focus", "camera_scan", "scan_boxes", "camera_memory",  # caméra
    "screen_look", "notify", "notifications_read", "parametres",                       # écran du PC, notifications du propriétaire
    "self_overview", "capabilities", "system_monitor", "docker_view", "security_check",
    "home_overview", "plex_library", "weather", "agenda", "project_brief", "project_diagrams", "vps_health", "app_tour",
    "ichivol", "persona_cards", "recette", "seance", "revision", "quiz", "satellite",
    "journee", "brief", "diagnostic",                                    # fenêtres des briefs (14/10)
    "monde",                                                             # fenêtres du monde extérieur (14/10)
    "actus",                                                             # actualités du brief (19/10)
})
# Actions sans effet hors de la maison : une mission peut y laisser son travail. Liste FERMÉE, à étendre à la main.
ACTIONS_SANS_EFFET = frozenset({
    "note_write",       # une note Obsidian (garde mémoire appliquée) : le compte rendu détaillé d'une longue recherche
})
# Lectures RÉSERVÉES à un expert (priorité 1, phase 2) : outil → les experts qui y ont droit, liste FERMÉE. Une mission
# confiée à l'un d'eux est PRIVÉE (`privee`) : jamais relayée à un autre fournisseur, sans web ni note (un mail piégé ne
# peut rien faire sortir), et son contenu ne va ni en mémoire, ni dans les évènements, ni au téléphone.
RESERVES: dict[str, frozenset[str]] = {
    "mails_lire": frozenset({"assistant"}),
    "agenda_lire": frozenset({"assistant"}),
}
SORTIES_INTERDITES_PRIVEE = frozenset({"WebSearch", "WebFetch", "note_write"})
# Outils de Claude Code permis : lecture des fichiers et du web, rien d'autre.
CLAUDE_CODE = ("Read", "Glob", "Grep", "WebSearch", "WebFetch")
# Refusés explicitement (en plus de ne pas être chargés) : exécuter, écrire, déléguer.
CLAUDE_CODE_INTERDITS = ("Bash", "BashOutput", "KillShell", "Write", "Edit", "MultiEdit", "NotebookEdit", "Task", "Agent",
                         "Skill", "ToolSearch")
# Fichiers de secrets : jamais lus par une mission (les règles Read valent aussi pour Grep et Glob).
# Fichiers de secrets : jamais lus par une mission (les règles Read valent aussi pour Grep et Glob). La liste est une
# donnée (`socle/securite/fichiers_sensibles.toml`, brique B8) : les 14 règles d'avant, plus celles du réglage
# `securite.fichiers_sensibles` quand il est allumé.
def lectures_interdites() -> tuple[str, ...]:
    from jarvis_core.socle.securite import fichiers_sensibles

    return fichiers_sensibles.regles_sdk()


SERVEUR = "mission"


def outils_mission(expert: str = "") -> list[str]:
    """Les outils de Jarvis permis à une mission, décidés par le registre (`modules.decision`, canal « mission ») :
    lecture hors scène, plus les actions sans effet extérieur listées. Jamais un outil critique, jamais `mission` (pas
    de mission dans une mission), jamais un outil d'un module coupé dans les Paramètres, jamais un outil réservé à un
    autre expert que `expert` (`RESERVES`)."""
    from jarvis_core.socle.registre import modules as M
    from .omarchy_tools import TOOLS

    code = {t.name for t in TOOLS}
    ctx = {"canal": "mission", "coupes": M.coupes()}
    return [o.nom for m in M.modules() for o in m.outils if o.nom in code
            and expert in RESERVES.get(o.nom, (expert,)) and M.decision(o.nom, contexte=ctx).permis]


def _palace() -> dict[str, Any]:
    """La mémoire partagée (MemPalace), comme pour la conversation, si elle est installée."""
    try:
        from jarvis_core.socle.moteur.agent_sdk import _palace_servers

        return _palace_servers()
    except Exception:  # noqa: BLE001
        return {}


def outils_autorises(palais: bool = False) -> list[str]:
    """La liste `allowed_tools` d'une mission (noms complets, tels que Claude Code les voit)."""
    return [*CLAUDE_CODE, *(f"mcp__{SERVEUR}__{n}" for n in outils_mission())] + (
        ["mcp__mempalace__palace_query"] if palais else [])


# ── Le modèle ────────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Mission:
    id: str
    titre: str
    consigne: str
    dossier: str = ""                 # dossier de travail (propriétaire unique), vide = le dossier personnel
    etat: str = EN_ATTENTE
    etape: str = ""                   # dernière étape lisible (« lit README.md », un bout du dernier texte…)
    dernier_outil: str = ""
    dernier_texte: str = ""
    outils_utilises: int = 0
    tours: int = 0
    tours_max: int = 0
    resultat: str = ""
    erreur: str = ""
    session_id: str = ""              # pour la reprise (option resume) après un redémarrage du Core
    reprises: int = 0
    cree: float = field(default_factory=time.time)
    debut: float = 0.0
    fin: float = 0.0
    maj: float = field(default_factory=time.time)
    notifie: list[str] = field(default_factory=list)   # canaux par lesquels la fin a été rendue (voix, écran, mémoire…)
    reprendre_a: float = 0.0          # en pause après la limite d'usage : heure de la reprise (0 = pas en pause)
    reprises_limite: int = 0          # reprises après la limite d'usage (une seule automatique)
    origine: str = ""                 # qui l'a lancée : "" (la conversation), « routine:<id> » (routines.py) ou « automatisation:<id> »
    expert: str = ""                  # l'expert à qui elle est confiée : ses outils seulement (agents/delegation.outils_de_mission)

    def active(self) -> bool:
        return self.etat in ACTIFS

    def en_pause_limite(self) -> bool:
        return self.etat == EN_ATTENTE and self.reprendre_a > 0

    def etape_avant_limite(self) -> str:
        return self.etape.split(" · avant : ", 1)[1] if " · avant : " in self.etape else self.etape

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Mission":
        noms = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in noms})


def dossier_etat() -> Path:
    return Path(os.environ.get("JARVIS_MISSIONS_DIR") or Path.home() / ".local/state/jarvis/missions")


def plafond() -> int:
    return max(1, _env_int("JARVIS_MISSIONS_MAX", 2))


def tours_max(demande: int | None = None) -> int:
    """Le plafond de tours d'une mission : celui demandé, sinon JARVIS_MISSIONS_MAX_TURNS ; jamais plus de TOURS_PLAFOND."""
    return min(TOURS_PLAFOND, max(1, int(demande) if demande else _env_int("JARVIS_MISSIONS_MAX_TURNS", 30)))


def sauver(m: Mission) -> None:
    """Écriture atomique : un redémarrage au milieu ne laisse jamais un fichier à moitié écrit."""
    m.maj = time.time()
    d = dossier_etat()
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f".{m.id}.tmp"
        tmp.write_text(json.dumps(m.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(d / f"{m.id}.json")
    except OSError as exc:
        logger.warning("mission %s non sauvée : %s", m.id, exc)


def charger_tout() -> dict[str, Mission]:
    out: dict[str, Mission] = {}
    d = dossier_etat()
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            m = Mission.from_dict(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("mission illisible %s : %s", f.name, exc)
            continue
        out[m.id] = m
    return out


def _nouvel_id(titre: str) -> str:
    from jarvis_core.socle.util.texte import plier_ascii

    plie = plier_ascii(titre)
    slug = re.sub(r"[^a-z0-9]+", "-", plie).strip("-")[:32] or "mission"
    return f"{time.strftime('%Y%m%d-%H%M')}-{slug}-{secrets.token_hex(2)}"


def _court(texte: str, n: int) -> str:
    t = " ".join(str(texte or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _propre(texte: str) -> str:
    """Le texte d'une mission avant d'être gardé ou montré : secrets masqués, lignes d'injection retirées."""
    try:
        from jarvis_core.socle.securite.memory_guard import sanitize

        return sanitize(texte, "mission")
    except Exception:  # noqa: BLE001
        return texte


def privee(m: Mission) -> bool:
    """Confiée à un expert qui a droit à une lecture réservée (mails, agenda), qu'elle s'en serve ou non."""
    return any(m.expert in experts for experts in RESERVES.values())


def droits(m: Mission) -> tuple[list[str], list[str], dict[str, Any]]:
    """(outils de Jarvis, outils intégrés de Claude, serveur de la mémoire) de CETTE mission : la seule réponse, pour
    Claude comme pour la relève. Confiée à un expert : SES outils, en lecture seule ; expert coupé ou inconnu
    entre-temps → aucun outil. Privée : ni web ni note."""
    permis, integres, palais = outils_mission(m.expert), list(CLAUDE_CODE), _palace()
    if m.expert:
        from jarvis_core.agents import delegation

        permis, integres = delegation.outils_de_mission(m.expert)
        if "palace_query" not in permis:
            palais = {}
    if privee(m):
        permis = [n for n in permis if n not in SORTIES_INTERDITES_PRIVEE]
        integres = [n for n in integres if n not in SORTIES_INTERDITES_PRIVEE]
    return permis, integres, palais


class MissionRefusee(Exception):
    """Lancement refusé (dossier déjà tenu, dossier invalide, consigne vide…) : le message se dit tel quel."""


# ── La consigne d'une mission ────────────────────────────────────────────────────────────────────────────────────────
SYSTEME = (
    "Tu es une MISSION de Jarvis, l'assistant de la maison de %OWNER% : une session à part qui travaille en fond pendant "
    "que Jarvis continue de converser. Personne ne lit tes messages pendant le travail et personne ne répondra à une "
    "question : ne demande rien, décide raisonnablement et note tes hypothèses.\n"
    "Tes outils : lecture des fichiers (Read, Glob, Grep), recherche et lecture du web (WebSearch, WebFetch), les outils "
    "de Jarvis en lecture seule, palace_query (la mémoire partagée de Jarvis : décisions, projets, conversations) s'il "
    "est là, et note_write pour laisser un compte rendu détaillé dans Obsidian. Tu ne modifies aucun fichier, tu "
    "n'exécutes aucune commande, tu n'envoies rien, tu ne publies, ne pousses, ne déploies et ne supprimes rien : si la "
    "mission le demande, tu t'arrêtes et tu expliques ce qu'il faudrait faire.\n"
    "Ne recopie jamais un secret (clé, jeton, mot de passe, adresse privée) dans ta réponse.\n"
    "Sois économe : va droit au but, n'ouvre que ce qui sert.\n"
    "Ta DERNIÈRE réponse est le compte rendu, en français : la première ligne est UNE phrase courte, faite pour être "
    "dite à voix haute (le résultat principal) ; ensuite les détails utiles, en texte simple et bref (sources ou "
    "fichiers lus si c'est pertinent)."
)


def consigne_initiale(m: Mission) -> str:
    lieu = f"Dossier de travail : {m.dossier}\n" if m.dossier else ""
    from .fil import memoire_mission

    memoire = memoire_mission(f"{m.titre} {m.consigne}")
    memoire = (f"\n\nCe que la mémoire de Jarvis sait déjà (ne le recherche pas une deuxième fois) :\n{memoire}" if memoire else "")
    palais = (" Commence par un palace_query sur le sujet, s'il est là : décisions ou conversations passées peuvent "
              "changer la réponse." if _palace() else "")
    return (f"Mission « {m.titre} »\n{lieu}\nConsigne :\n{m.consigne}{memoire}\n\nTu as au plus {m.tours_max} tours."
            f"{palais} Au travail.")


def consigne_reprise(m: Mission) -> str:
    return (f"REPRISE APRÈS UN REDÉMARRAGE de Jarvis : la mission « {m.titre} » a été coupée en route (dernière étape "
            f"notée : {m.etape or 'inconnue'}). Ne repars pas de zéro : reprends là où tu en étais, puis rends le "
            "compte rendu final (première ligne : une phrase à dire à voix haute).")


def consigne_reprise_limite(m: Mission) -> str:
    return (f"REPRISE APRÈS LA LIMITE D'USAGE : la mission « {m.titre} » s'est arrêtée parce que la limite d'usage du "
            f"compte était atteinte (dernière étape notée : {m.etape_avant_limite() or 'inconnue'}). La limite est levée. "
            "Ne repars pas de zéro : reprends là où tu en étais, puis rends le compte rendu final (première ligne : une "
            "phrase à dire à voix haute).")


def options_mission(m: Mission, reprise: str | None = None) -> Any:
    """Les options de la session à part : outils et permissions de mission, plafond de tours, jamais de question."""
    from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server

    from jarvis_core.socle.config.foyer import fill
    from jarvis_core.socle.moteur._claude import cle_ou_compte
    from .omarchy_tools import TOOLS, garde_module

    permis, integres, palais = droits(m)
    # Enveloppés : un module coupé PENDANT la mission refuse ses outils (« module coupé dans les Paramètres »).
    serveur = create_sdk_mcp_server(name=SERVEUR, version="1.0.0",
                                    tools=[garde_module(t) for t in TOOLS if t.name in permis])
    opts: dict[str, Any] = {}
    budget = os.environ.get("JARVIS_MISSIONS_BUDGET_USD", "").strip()
    if budget:
        try:
            opts["max_budget_usd"] = float(budget)
        except ValueError:
            pass
    from claude_agent_sdk import HookMatcher

    from jarvis_core.socle.securite import contenu_externe, garde

    return ClaudeAgentOptions(
        # La garde unique (étape 6B) : chaque appel d'une mission ou d'une routine passe par elle, origine « planifiée ».
        # Après un outil qui rapporte du contenu d'ailleurs (web, serveur extérieur) : la note de la brique B6, coupée par défaut.
        hooks={
            "PreToolUse": [HookMatcher(matcher=None, hooks=[garde.crochet(garde.PLANIFIE)])],
            "PostToolUse": [HookMatcher(matcher=None, hooks=[contenu_externe.crochet()])],
        },
        model=os.environ.get("JARVIS_MISSIONS_MODEL") or os.environ.get("JARVIS_AGENT_MODEL", "claude-opus-5-5"),
        effort=(os.environ.get("JARVIS_MISSIONS_EFFORT", "medium").strip() or "medium"),  # type: ignore[arg-type]
        system_prompt=fill(SYSTEME),
        resume=reprise or None,
        tools=integres,                                 # seuls outils intégrés chargés : pas de Bash, pas d'écriture
        mcp_servers={SERVEUR: serveur, **palais},       # un serveur à part, avec SEULEMENT les outils permis
        strict_mcp_config=True,                         # ni les connecteurs claude.ai du compte, ni ceux des réglages
        plugins=[],
        env={"ENABLE_CLAUDEAI_MCP_SERVERS": "false", "ENABLE_TOOL_SEARCH": "false", **cle_ou_compte()},
        allowed_tools=[*integres, *(f"mcp__{SERVEUR}__{n}" for n in permis)]
        + (["mcp__mempalace__palace_query"] if palais else []),
        disallowed_tools=[*CLAUDE_CODE_INTERDITS, *lectures_interdites()],
        permission_mode="dontAsk",                      # tout ce qui n'est pas permis est refusé, sans question
        setting_sources=[],                             # ni hooks ni réglages d'un dépôt (ni de l'utilisateur)
        cwd=m.dossier or str(Path.home()),
        max_turns=m.tours_max or tours_max(),
        **opts,
    )


# ── Le retour ────────────────────────────────────────────────────────────────────────────────────────────────────────
_fond: set[asyncio.Task] = set()


def _garder(coro: Awaitable[Any]) -> None:
    t = asyncio.ensure_future(coro)
    _fond.add(t)
    t.add_done_callback(_fond.discard)


def phrase(m: Mission) -> str:
    """L'annonce courte, à voix haute."""
    if m.etat == TERMINEE:
        tete = next((l.strip() for l in m.resultat.splitlines() if l.strip()), "")
        return _court(f"La mission « {m.titre} » est terminée. {tete}", 300)
    if m.etat == ECHOUEE:
        return _court(f"La mission « {m.titre} » n'a pas abouti : {m.erreur or 'erreur inconnue'}.", 220)
    return f"La mission « {m.titre} » est {m.etat}."


def phrase_discrete(m: Mission) -> str:
    """Ce qu'on peut écrire hors de la voix et de l'écran : `phrase`, ou la fin seule (sans contenu) si elle est privée."""
    if not privee(m):
        return phrase(m)
    return _court(f"La mission « {m.titre} » : " + ("compte rendu prêt." if m.etat == TERMINEE else f"{m.etat}."), 300)


def voix_disponible() -> bool:
    """Le bureau de Jarvis est-il là pour parler (agent de bureau branché) ? Il attend lui-même un blanc et se tait en
    mode « ne pas déranger » (annonce changée en notification)."""
    from jarvis_core.socle.util import ui_hook

    return ui_hook.announce is not None


def afficher(m: Mission) -> bool:
    """Le résultat à l'écran, par l'outil `display` existant (ajouté à la scène en cours, sans la remplacer)."""
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is None:
        return False
    from jarvis_core.modules.corps.interface.display_tools import display

    texte = m.resultat if m.etat == TERMINEE else (m.erreur or m.etape)
    panneaux = [{"type": "text", "title": f"Mission · {m.titre}", "subtitle": m.etat, "zone": "R",
                 "text": _court(texte, 3500) or "(pas de compte rendu)"}]
    _garder(display.handler({"title": "Missions", "mode": "add", "panels": panneaux}))
    return True


def _ntfy(m: Mission) -> bool:
    """Le téléphone par ntfy s'il est en place (brain/ntfy_tools.py, JARVIS_NTFY_URL), sinon une notification de bureau."""
    from jarvis_core.modules.communication.messages import ntfy_tools

    if ntfy_tools.disponible():
        ok, _raison = ntfy_tools.envoyer(f"Mission · {m.titre}", f"{m.etat} — {_court(phrase_discrete(m), 900)}",
                                         priorite=3, tags=["robot"], volet="projets")
        if ok:
            return True
    from jarvis_core.socle.util._proc import _spawn

    try:
        _spawn("notify-send", "-a", "Jarvis", f"Mission · {m.titre} · {m.etat}", _court(phrase_discrete(m), 280))
        return True
    except Exception:  # noqa: BLE001
        return False


def tracer(m: Mission) -> bool:
    """Trace dans la mémoire partagée (aile « decisions » du palais, retrouvable par palace_query) ; garde mémoire
    appliquée par `memory_feed` (secrets masqués). Jamais la consigne entière ni le résultat brut : un résumé. Une
    mission privée n'y laisse que son titre, son état et sa date."""
    try:
        from . import memory_feed

        corps = (f"Mission « {m.titre} » ({m.etat}) le {time.strftime('%d/%m/%Y à %H:%M', time.localtime(m.fin or time.time()))}."
                 + ("" if privee(m) else f"\nConsigne : {_court(m.consigne, 400)}\n"
                 + (f"Résultat : {_court(m.resultat, 1200)}" if m.etat == TERMINEE else f"Raison : {_court(m.erreur, 300)}")))
        projet = Path(m.dossier).name if m.dossier else ""
        memory_feed.remember("fait", corps, projet)
        if os.environ.get("JARVIS_MISSIONS_INDEX", "1") != "0":
            _garder(memory_feed._index())
        return True
    except Exception as exc:  # noqa: BLE001
        logger.info("mission %s : trace mémoire impossible (%s)", m.id, exc)
        return False


async def notifier(m: Mission) -> list[str]:
    """La fin d'une mission rendue au propriétaire : voix si le bureau est là, sinon plus tard (ntfy, aujourd'hui une
    notification) ; résultat à l'écran ; trace en mémoire. → canaux utilisés. Une mission lancée par une routine
    programmée est rendue par `routines.rendre` (voix s'il est là, sinon téléphone, sinon gardée pour son retour)."""
    if m.origine.startswith("routine:"):
        from . import routines

        return await routines.rendre(m)
    if m.origine.startswith("automatisation:"):        # étape 8B : rendue à la destination de l'automatisation
        from jarvis_core.automatisation import execution

        return await execution.rendre_mission(m)
    canaux: list[str] = []
    if afficher(m):
        canaux.append("écran")
    if voix_disponible():
        from jarvis_core.socle.util import ui_hook

        _garder(ui_hook.announce(phrase(m)))
        canaux.append("voix")
    elif _ntfy(m):
        canaux.append("notification")
    if tracer(m):
        canaux.append("mémoire")
    from .evenements import publier          # priorité 1 : noté pour « qu'est-ce qui s'est passé ? », déjà dit ci-dessus

    publier("mission", m.etat, phrase_discrete(m), priorite=1, cle=f"mission|{m.id}|{m.etat}",
            id=m.id, titre=m.titre, dossier=m.dossier, resume="" if privee(m) else _court(m.resultat or m.erreur, 400))
    logger.info("mission %s · %s · rendue par %s", m.id, m.etat, ", ".join(canaux) or "rien")
    return canaux


# ── Le gestionnaire ──────────────────────────────────────────────────────────────────────────────────────────────────
def _client_reel(options: Any) -> Any:
    from claude_agent_sdk import ClaudeSDKClient

    return ClaudeSDKClient(options=options)


def _chevauche(a: str, b: str) -> bool:
    pa, pb = Path(a), Path(b)
    return pa == pb or pa.is_relative_to(pb) or pb.is_relative_to(pa)


class Gestionnaire:
    """Les missions : lancement, suivi, arrêt, reprise. L'état vit sur disque, une mission par fichier."""

    def __init__(self, client_factory: Callable[[Any], Any] | None = None,
                 notifier_fn: Callable[[Mission], Awaitable[list[str]]] | None = None) -> None:
        self._factory = client_factory or _client_reel
        self._notifier = notifier_fn or notifier
        self.missions: dict[str, Mission] = charger_tout()
        self._taches: dict[str, asyncio.Task] = {}
        self._clients: dict[str, Any] = {}
        self._arrets: set[str] = set()
        self._a_reprendre: set[str] = set()
        self._apres_limite: set[str] = set()       # reprises après la limite d'usage (consigne à part)
        self._limite_vue: dict[str, float | None] = {}   # mission → heure de remise à zéro (RateLimitEvent du SDK)
        self.demarre = False

    # ── lecture ──
    def liste(self, toutes: bool = True) -> list[Mission]:
        ms = sorted(self.missions.values(), key=lambda m: m.cree)
        return ms if toutes else [m for m in ms if m.active()]

    def trouver(self, ref: str) -> Mission | None:
        ref = (ref or "").strip()
        if not ref:
            return None
        if ref in self.missions:
            return self.missions[ref]
        bas = ref.lower()
        hits = [m for m in self.liste() if bas in m.titre.lower() or m.id.startswith(ref)]
        actives = [m for m in hits if m.active()]
        return (actives or hits)[-1] if hits else None

    def en_cours(self) -> int:
        return sum(1 for i, t in self._taches.items() if not t.done())

    # ── lancer ──
    def lancer(self, titre: str, consigne: str, dossier: str = "", tours: int | None = None, origine: str = "",
               expert: str = "") -> Mission:
        titre, consigne = " ".join(str(titre or "").split())[:120], str(consigne or "").strip()
        if not consigne:
            raise MissionRefusee("la consigne est vide : dis ce que la mission doit faire")
        expert = str(expert or "").strip()
        if expert:
            from jarvis_core.agents import delegation

            if refus := delegation.refus_fond(expert):
                raise MissionRefusee(refus)
        titre = titre or _court(consigne, 60)
        d = ""
        if str(dossier or "").strip():
            p = Path(str(dossier)).expanduser()
            try:
                p = p.resolve(strict=True)
            except OSError:
                raise MissionRefusee(f"dossier introuvable : {dossier}") from None
            if not p.is_dir():
                raise MissionRefusee(f"ce n'est pas un dossier : {dossier}")
            if not (p == Path.home() or p.is_relative_to(Path.home())):
                raise MissionRefusee(f"dossier hors de l'espace du propriétaire : {p}")
            d = str(p)
            for autre in self.liste(toutes=False):
                if autre.dossier and _chevauche(autre.dossier, d):
                    raise MissionRefusee(f"le dossier {Path(d).name} est déjà tenu par la mission « {autre.titre} » "
                                         f"({autre.etat}) : une seule mission par dossier")
        m = Mission(id=_nouvel_id(titre), titre=titre, consigne=consigne, dossier=d, tours_max=tours_max(tours),
                    origine=str(origine or ""), expert=expert)
        self.missions[m.id] = m
        sauver(m)
        logger.info("mission %s créée : %s", m.id, _court(consigne, 120))
        self._pomper()
        return m

    def _pomper(self) -> None:
        """Démarre ce qui peut l'être, dans la limite du plafond : d'abord les reprises, puis l'attente (la plus ancienne)."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return                                  # pas de boucle (outil appelé hors Core) : rien ne démarre
        file = sorted((m for m in self.missions.values() if (m.id not in self._taches or self._taches[m.id].done())
                       and not m.en_pause_limite()),            # en pause après la limite : son minuteur la reprendra
                      key=lambda m: (m.id not in self._a_reprendre, m.cree))
        for m in file:
            if self.en_cours() >= plafond():
                break
            if m.id in self._a_reprendre:
                self._a_reprendre.discard(m.id)
                limite = m.id in self._apres_limite
                self._apres_limite.discard(m.id)
                self._demarrer(m, reprise=m.session_id or None, relance=True, limite=limite)
            elif m.etat == EN_ATTENTE:
                self._demarrer(m)

    def _demarrer(self, m: Mission, reprise: str | None = None, relance: bool = False, limite: bool = False) -> None:
        m.etat, m.erreur = EN_COURS, ""
        m.debut = m.debut or time.time()
        if limite:
            m.etape = f"reprise après la limite d'usage ({m.etape_avant_limite() or 'début'})"
        elif relance:
            m.etape = f"reprise après redémarrage ({m.etape or 'début'})"
        sauver(m)
        self._taches[m.id] = asyncio.create_task(self._executer(m, reprise, relance, limite), name=f"mission-{m.id}")

    # ── le travail ──
    def _suivre(self, m: Mission, msg: Any, textes: list[str]) -> None:
        from claude_agent_sdk import AssistantMessage, ResultMessage, SystemMessage, TextBlock, ToolUseBlock

        sid = ""
        if isinstance(msg, SystemMessage) and msg.subtype == "init":
            sid = str((msg.data or {}).get("session_id") or "")
        elif isinstance(msg, AssistantMessage):
            sid = getattr(msg, "session_id", None) or ""
            for b in msg.content:
                if isinstance(b, TextBlock) and b.text.strip():
                    textes.append(b.text)
                    m.dernier_texte = _court(b.text, 300)
                    m.etape = _court(b.text, 140)
                elif isinstance(b, ToolUseBlock):
                    nom = b.name.removeprefix(f"mcp__{SERVEUR}__").removeprefix("mcp__mempalace__")
                    m.dernier_outil = nom
                    m.outils_utilises += 1
                    cible = next((str(b.input[k]) for k in ("file_path", "pattern", "query", "url", "title", "path")
                                  if isinstance(b.input, dict) and b.input.get(k)), "")
                    m.etape = _court(f"{nom} {cible}".strip(), 140)
        elif isinstance(msg, ResultMessage):
            sid = msg.session_id or ""
            m.tours = int(msg.num_turns or 0)
        elif type(msg).__name__ == "RateLimitEvent":
            from . import limite_usage

            atteinte, a = limite_usage.depuis_evenement(msg)
            if atteinte:
                self._limite_vue[m.id] = a
            sid = getattr(msg, "session_id", "") or ""
        if sid and sid != m.session_id:
            m.session_id = sid                      # noté AUSSITÔT : un redémarrage juste après sait reprendre
        sauver(m)

    def _pause_limite(self, m: Mission, texte: str) -> bool:
        """La mission a buté sur la limite d'usage : en pause jusqu'à la remise à zéro (une seule reprise automatique).
        → True si elle est en pause, False si elle échoue pour de bon (déjà reprise une fois, ou pas d'heure)."""
        from . import limite_usage as L

        jusqu = L.noter("mission", self._limite_vue.pop(m.id, None), texte)
        a = L.reprise_a(jusqu)
        if m.reprises_limite >= 1 or not a:
            m.etat, m.fin = ECHOUEE, time.time()
            m.erreur = ("limite d'usage atteinte de nouveau après la reprise : pas relancée (reprends-la quand tu veux)"
                        if m.reprises_limite else "limite d'usage atteinte, sans heure de reprise connue")
            return False
        m.etat, m.reprendre_a, m.erreur = EN_ATTENTE, a, ""
        m.reprises_limite += 1
        m.etape = f"en pause : limite d'usage, reprise {L.heure_fr(a)} · avant : {m.etape_avant_limite()}"
        sauver(m)
        L.garder("mission", m.id, a, titre=m.titre)
        from .evenements import publier

        publier("mission", "limite_usage", L.phrase(a, mission=m.titre), priorite=3, cle=f"mission|{m.id}|limite|{m.reprises_limite}")
        logger.info("mission %s · en pause (limite d'usage) · reprise %s", m.id, L.heure_fr(a))
        return True

    def reprendre_apres_limite(self, ref: str) -> bool:
        """Le minuteur de la limite d'usage est arrivé : la mission reprend sa session (resume). → reprise lancée ?"""
        m = self.missions.get(ref) or self.trouver(ref)
        if m is None or not m.en_pause_limite():
            return False
        m.reprendre_a = 0.0
        sauver(m)
        self._a_reprendre.add(m.id)
        self._apres_limite.add(m.id)
        self._pomper()
        return True

    def annuler_reprise_limite(self, ref: str) -> bool:
        m = self.missions.get(ref) or self.trouver(ref)
        if m is None or not m.en_pause_limite():
            return False
        m.etat, m.fin, m.reprendre_a = ARRETEE, time.time(), 0.0
        m.etape = f"arrêtée : reprise après la limite d'usage annulée · avant : {m.etape_avant_limite()}"
        sauver(m)
        return True

    async def _relever(self, m: Mission) -> bool:
        """Claude ne peut pas faire la mission (limite, crédit, clé, CLI) : Grok puis Mistral la font, avec les outils de
        Jarvis permis à CETTE mission (`droits`) et la même garde. → True si le compte rendu est là (la mission est
        terminée). Une mission privée n'est jamais relayée : mails et agenda ne vont pas chez un autre fournisseur."""
        if privee(m):
            logger.info("mission %s : privée, pas de relève", m.id)
            return False
        from jarvis_core.socle.config.foyer import fill
        from jarvis_core.socle.moteur import releve
        from jarvis_core.socle.securite import garde

        from .omarchy_tools import TOOLS, garde_module

        permis = droits(m)[0]
        outils = [garde_module(t) for t in TOOLS if t.name in permis]
        system = fill(SYSTEME) + (
            "\n\nATTENTION : pour cette mission, tu n'as NI Read, Glob, Grep, WebSearch, WebFetch, NI palace_query. Sers-toi "
            "uniquement des outils fournis ; s'il te manque une source (le web, par exemple), dis-le dans le compte rendu "
            "au lieu d'inventer.")

        def suivre(nom: str, args: dict[str, Any]) -> None:
            m.dernier_outil, m.outils_utilises = nom, m.outils_utilises + 1
            m.etape = _court(nom, 140)
            sauver(m)

        for f in releve.fournisseurs():
            m.etape = f"relève par {f.nom}"
            sauver(m)
            try:
                async with asyncio.timeout(float(os.environ.get("JARVIS_MISSIONS_TIMEOUT", "3600"))):
                    texte = await releve.travailler(f, system=system, prompt=consigne_initiale(m), outils=outils,
                                                    garde=garde.crochet(garde.PLANIFIE), tours=m.tours_max or tours_max(),
                                                    suivre=suivre)
            except Exception as exc:  # noqa: BLE001 — le suivant essaie ; à défaut, la pause ou l'échec habituels
                logger.warning("mission %s · relève %s impossible : %s", m.id, f.nom, exc)
                continue
            logger.info("mission %s · faite par %s à la place de Claude", m.id, f.nom)
            self._limite_vue.pop(m.id, None)
            m.etat, m.erreur, m.fin = TERMINEE, "", time.time()
            m.resultat = _propre(texte)[:20000]
            return True
        return False

    async def _executer(self, m: Mission, reprise: str | None, relance: bool, limite: bool = False) -> None:
        from claude_agent_sdk import ResultMessage

        from . import limite_usage as L

        client: Any = None
        fini = False
        en_pause = False
        try:
            client = self._factory(options_mission(m, reprise))
            try:
                await client.connect()
            except Exception as exc:  # noqa: BLE001
                if not reprise:
                    raise
                logger.info("mission %s : reprise de la session impossible (%s), nouvelle session", m.id, type(exc).__name__)
                reprise = None
                client = self._factory(options_mission(m))
                await client.connect()
            self._clients[m.id] = client
            if limite:
                await client.query(consigne_reprise_limite(m) if reprise else consigne_initiale(m))
            else:
                await client.query(consigne_reprise(m) if reprise else
                                   (consigne_initiale(m) + ("\n\n" + consigne_reprise(m) if relance else "")))
            textes: list[str] = []
            fin: Any = None
            async with asyncio.timeout(float(os.environ.get("JARVIS_MISSIONS_TIMEOUT", "3600"))):
                async for msg in client.receive_response():
                    self._suivre(m, msg, textes)
                    if isinstance(msg, ResultMessage):
                        fin = msg
                        from jarvis_core.socle.moteur.agent_sdk import _log_usage

                        _log_usage(os.environ.get("JARVIS_MISSIONS_MODEL") or os.environ.get("JARVIS_AGENT_MODEL", "claude-opus-5-5"), msg)
            m.fin = time.time()
            texte_err = " ".join(textes[-1:] + list(getattr(fin, "errors", None) or []) + [str(getattr(fin, "result", "") or "")])
            panne = (fin is None or fin.is_error) and getattr(fin, "subtype", "") != "error_max_turns"
            if panne and await self._relever(m):
                pass                                # Grok ou Mistral a fini le travail à la place de Claude
            elif (fin is None or fin.is_error) and (m.id in self._limite_vue or L.est_limite(
                    texte_err, getattr(fin, "api_error_status", None))):
                en_pause = self._pause_limite(m, texte_err)
                if en_pause:
                    m.fin = 0.0
                    return
            elif fin is None:
                m.etat, m.erreur = ECHOUEE, "la session s'est coupée sans compte rendu"
            elif fin.is_error:
                m.etat = ECHOUEE
                m.erreur = (f"plafond de {m.tours_max} tours atteint" if fin.subtype == "error_max_turns"
                            else f"erreur de la session ({fin.subtype})")
                m.resultat = _propre(textes[-1]) if textes else ""          # le travail partiel reste lisible
            else:
                m.etat = TERMINEE
                m.resultat = _propre((fin.result or (textes[-1] if textes else "")).strip())[:20000]
            fini = True
        except asyncio.CancelledError:
            if m.id in self._arrets:                # arrêt demandé : la mission s'arrête pour de bon
                m.etat, m.fin, m.etape = ARRETEE, time.time(), f"arrêtée ({m.etape})" if m.etape else "arrêtée"
                fini = True
            # sinon : arrêt du Core, la mission reste « en cours » et sera reprise au prochain démarrage
            raise
        except TimeoutError:
            m.etat, m.fin, m.erreur = ECHOUEE, time.time(), "trop longue (délai dépassé)"
            fini = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("mission %s en échec : %s", m.id, exc)
            if await self._relever(m):
                pass
            elif L.est_limite(str(exc)) and (en_pause := self._pause_limite(m, str(exc))):
                pass
            elif m.etat != ECHOUEE:
                m.etat, m.fin, m.erreur = ECHOUEE, time.time(), _court(f"{type(exc).__name__} : {exc}", 300)
            fini = not en_pause
        finally:
            self._clients.pop(m.id, None)
            self._arrets.discard(m.id)
            if client is not None:
                try:
                    await asyncio.wait_for(asyncio.shield(client.disconnect()), timeout=10)
                except BaseException as exc:  # noqa: BLE001 — une déconnexion ratée ne change pas l'issue
                    logger.debug("mission %s : déconnexion (%s)", m.id, type(exc).__name__)
            sauver(m)
            if fini:
                logger.info("mission %s · %s", m.id, m.etat)
                if m.etat != ARRETEE:
                    try:
                        m.notifie = await self._notifier(m)
                        sauver(m)
                    except Exception:  # noqa: BLE001
                        logger.exception("mission %s : notification", m.id)
                self._taches.pop(m.id, None)
                self._pomper()                      # une place s'est libérée
            elif en_pause:                          # en pause après la limite : la place se libère, rien n'est rendu
                self._taches.pop(m.id, None)
                self._pomper()

    # ── arrêter ──
    async def arreter(self, ref: str) -> Mission | None:
        m = self.trouver(ref)
        if m is None:
            return None
        t = self._taches.get(m.id)
        if t is not None and not t.done():
            self._arrets.add(m.id)
            client = self._clients.get(m.id)
            if client is not None:
                try:
                    await asyncio.wait_for(client.interrupt(), timeout=5)
                except BaseException:  # noqa: BLE001
                    pass
            t.cancel()
            try:
                await t
            except BaseException:  # noqa: BLE001
                pass
            if m.active():                          # annulée avant même d'avoir commencé : rien n'a noté l'arrêt
                m.etat, m.fin = ARRETEE, time.time()
                self._arrets.discard(m.id)
                self._taches.pop(m.id, None)
                sauver(m)
                self._pomper()
        elif m.active():                            # en attente (ou en cours sans tâche) : arrêtée sur place
            if m.en_pause_limite():
                from . import limite_usage as L

                for a in L.en_attente():
                    if a.quoi == "mission" and a.cible == m.id:
                        L.annuler(a.id)
            m.etat, m.fin, m.reprendre_a = ARRETEE, time.time(), 0.0
            self._a_reprendre.discard(m.id)
            sauver(m)
        return m

    # ── reprise ──
    async def demarrer(self) -> list[str]:
        """Au démarrage du Core : les missions « en cours » d'avant reprennent leur session (resume), celles « en attente »
        partent dans la limite du plafond. Idempotent. → titres repris."""
        if self.demarre:
            return []
        self.demarre = True
        self.missions.update({i: m for i, m in charger_tout().items() if i not in self.missions})
        repris: list[str] = []
        for m in self.liste():
            if m.etat != EN_COURS or (m.id in self._taches and not self._taches[m.id].done()):
                continue
            if m.reprises >= REPRISES_MAX:
                m.etat, m.fin = ECHOUEE, time.time()
                m.erreur = f"coupée par {m.reprises + 1} redémarrages : pas relancée (reprends-la si besoin)"
                sauver(m)
                try:
                    m.notifie = await self._notifier(m)
                    sauver(m)
                except Exception:  # noqa: BLE001
                    logger.exception("mission %s : notification", m.id)
                continue
            m.reprises += 1
            sauver(m)
            self._a_reprendre.add(m.id)
            repris.append(m.titre)
        try:                                        # pauses après la limite d'usage : leur minuteur est réarmé
            from . import limite_usage as L

            for m in self.liste():
                if m.en_pause_limite():
                    L.garder("mission", m.id, max(m.reprendre_a, time.time() + L.MARGE_S), titre=m.titre)
            L.rearmer()
        except Exception:  # noqa: BLE001
            logger.exception("missions : réarmement des reprises après la limite")
        self._pomper()
        if repris:
            logger.info("missions reprises après redémarrage : %s", ", ".join(repris))
        return repris

    async def fermer(self) -> None:
        """Arrêt du Core (tests) : les tâches sont coupées SANS marquer les missions arrêtées (elles seront reprises)."""
        for t in list(self._taches.values()):
            t.cancel()
        for t in list(self._taches.values()):
            try:
                await t
            except BaseException:  # noqa: BLE001
                pass
        self._taches.clear()


_G: Gestionnaire | None = None


def _relancer_apres_limite(a: Any) -> None:
    gestionnaire().reprendre_apres_limite(a.cible)


def _annuler_apres_limite(a: Any) -> None:
    gestionnaire().annuler_reprise_limite(a.cible)


try:                                                # le minuteur de la limite d'usage sait reprendre une mission
    from . import limite_usage as _L

    _L.RELANCES.setdefault("mission", _relancer_apres_limite)
    _L.RELANCES.setdefault("mission_annulee", _annuler_apres_limite)
except Exception:  # noqa: BLE001
    pass


def gestionnaire() -> Gestionnaire:
    global _G
    if _G is None:
        _G = Gestionnaire()
    return _G


async def pret() -> Gestionnaire:
    """Le gestionnaire, reprise faite (appelé par l'outil : filet si le démarrage du Core ne l'a pas lancée)."""
    g = gestionnaire()
    if not g.demarre:
        await g.demarrer()
    return g


async def au_demarrage() -> None:
    """Branché sur le démarrage du Core (desktop_core.start_background) : la reprise part après la séquence de démarrage."""
    try:
        await asyncio.sleep(float(os.environ.get("JARVIS_MISSIONS_DELAI_S", "20")))
        await pret()
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 — une reprise ratée ne bloque jamais Jarvis
        logger.exception("reprise des missions")


__all__ = ["Mission", "Gestionnaire", "MissionRefusee", "gestionnaire", "pret", "au_demarrage", "notifier",
           "outils_mission", "outils_autorises", "options_mission", "ETATS", "EN_ATTENTE", "EN_COURS", "TERMINEE",
           "ECHOUEE", "ARRETEE"]
