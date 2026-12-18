"""Outils bureau Omarchy exposés à l'agent (MCP in-process).

Chaque outil est une commande bornée : pas de shell, pas de chaîne libre
interprétée. Ce que l'agent peut faire sur le poste se lit ici en entier.
"""
from __future__ import annotations

import asyncio
import configparser
import logging
import os
from pathlib import Path
from typing import Annotated, Any

from claude_agent_sdk import create_sdk_mcp_server, tool

logger = logging.getLogger("jarvis.brain.tools")

_DESKTOP_DIRS = (
    Path.home() / ".local/share/applications",
    Path("/usr/share/applications"),
    Path("/var/lib/flatpak/exports/share/applications"),
)


from jarvis_core.socle.securite import owner_gate  # noqa: E402
from jarvis_core.socle.util._proc import _child, _run, _spawn, _text  # noqa: E402


def _desktop_entries() -> list[tuple[str, str]]:
    """[(desktop_id, Name)] des applis visibles du lanceur."""
    seen: dict[str, str] = {}
    for d in _DESKTOP_DIRS:
        if not d.is_dir():
            continue
        for f in d.glob("*.desktop"):
            if f.stem in seen:
                continue
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(f, encoding="utf-8")
                e = cp["Desktop Entry"]
            except Exception:  # noqa: BLE001
                continue
            if e.get("NoDisplay", "false").lower() == "true" or e.get("Hidden", "false").lower() == "true":
                continue
            seen[f.stem] = e.get("Name", f.stem)
    return sorted(seen.items(), key=lambda kv: kv[1].lower())


@tool(
    "list_apps",
    "Liste les applications installées (nom affiché). À appeler avant open_app si le nom exact est incertain.",
    {},
)
async def list_apps(_: dict[str, Any]) -> dict[str, Any]:
    names = [name for _, name in _desktop_entries()]
    return _text(", ".join(names))


@tool(
    "open_app",
    "Lance une application installée par son nom, sans plus. Pour les applis d'Omarchy, PRÉFÈRE appli (ouverture avec un "
    "fichier, affichage dans l'interface, pilotage, commandes directes) ; open_app ne sert qu'aux applis hors catalogue.",
    {"name": Annotated[str, "nom de l'application"]},
)
async def open_app(a: dict[str, Any]) -> dict[str, Any]:
    want = str(a.get("name", "")).strip().lower()
    if not want:
        return _text("nom vide", error=True)
    entries = _desktop_entries()
    match = next((i for i, n in entries if n.lower() == want), None) or next(
        (i for i, n in entries if want in n.lower() or want in i.lower()), None
    )
    if match is None:
        return _text(f"aucune application ne correspond à « {want} »", error=True)
    _spawn("uwsm-app", "--", "gtk-launch", match)
    return _text(f"lancé : {match}")


@tool(
    "open_url",
    "Ouvre une URL http(s) dans le navigateur par défaut.",
    {"url": Annotated[str, "URL complète http(s)"]},
)
async def open_url(a: dict[str, Any]) -> dict[str, Any]:
    url = str(a.get("url", "")).strip()
    if not url.startswith(("http://", "https://")):
        return _text("seules les URL http(s) sont permises", error=True)
    _spawn("omarchy", "launch", "browser", url)
    return _text(f"ouvert : {url}")


@tool(
    "notify",
    "Affiche une notification de bureau (pour un texte long, une liste, un lien à garder sous les yeux).",
    {"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}}, "required": ["title"], "additionalProperties": False},
)
async def notify(a: dict[str, Any]) -> dict[str, Any]:
    await _run("notify-send", "-a", "Jarvis", str(a.get("title", "Jarvis")), str(a.get("body", "")))
    return _text("notifié")


# ── Le catalogue : chargé par le registre (étape 6A du chantier « Jarvis structuré ») ──────────────────────────────
# Plus de liste d'imports ici : chaque module donne ses outils par `setup(ctx)` (son `__init__.py`) et le registre
# (`socle/registre/chargeur.py`) importe les modules ACTIFS, dans l'ordre du registre. `TOOLS` reste le nom lu par le
# reste du Core : il est recalculé à chaque lecture (un module rallumé est chargé au tour suivant, un module coupé
# n'est ni importé ni enregistré). `tous()` : le catalogue complet, modules coupés compris (vérification, tests).


def _catalogue(*, tous_: bool = False) -> list:
    from jarvis_core.socle.registre.chargeur import catalogue

    return catalogue(tous=tous_)


def tous() -> list:
    """Tous les outils, modules coupés compris (les importe) : pour la vérification du registre et les tests."""
    return _catalogue(tous_=True)


def __getattr__(nom: str) -> Any:
    if nom == "TOOLS":
        return _catalogue()
    raise AttributeError(f"module {__name__!r} has no attribute {nom!r}")


SERVER_NAME = "desktop"

# ── Chargement par étages (§5.6 du cahier des charges, 13/10) ───────────────────────────────────────────────────────
# Avec la recherche d'outils de Claude Code (ENABLE_TOOL_SEARCH), les outils d'un serveur MCP sont DIFFÉRÉS : le
# modèle ne voit que leur nom et charge leur schéma à la demande (outil ToolSearch), une fois par session. Le SOCLE
# (serveur « socle », alwaysLoad) reste toujours chargé : les outils fréquents des demandes simples, pour qu'elles
# ne paient pas l'aller-retour de la recherche. Mesure du 13/10 : 17 outils ≈ 3 700 tokens toujours là ; les 89
# autres ≈ 20 200 tokens réduits à leurs noms (≈ 600). JARVIS_TOOL_SEARCH=0 remet un seul serveur, tout chargé.
# Depuis la fusion des doublons (13/10, CDC §5.5), 15 outils : volume et lecteur sont des actions de `sound`.
SOCLE_NAME = "socle"
SOCLE = frozenset({
    "screen_look", "display", "affichage", "window",           # voir et afficher
    "persona", "people",                                        # qui parle, quel personnage
    "memoire_retenir", "note_write", "note_search",             # retenir, noter, retrouver
    "weather", "sound", "notify", "remind", "veille", "open_url",   # le quotidien (sound : volume et lecteur compris)
})


def par_etages() -> bool:
    return os.environ.get("JARVIS_TOOL_SEARCH", "1") != "0"


# ── MCP par modules (§5.2 et §5.5, 14/10) ─────────────────────────────────────────────────────────────────────────────
# Les outils différés ne sont plus dans un seul serveur « desktop » : un serveur MCP par DESTINATION du registre
# (socle/registre/modules.py : corps, bureau, maison, communication, dev, memoire, famille, satellites, monde), plus « forge » pour les
# modules signés. Le modèle voit d'où vient un outil (mcp__maison__tv_app) et ToolSearch charge à la demande comme
# avant. JARVIS_MCP_MODULES=0 remet le serveur unique « desktop » ; JARVIS_TOOL_SEARCH=0 remet tout chargé.
FORGE_NAME = "forge"


def par_modules() -> bool:
    return par_etages() and os.environ.get("JARVIS_MCP_MODULES", "1") != "0"


def serveur_de(nom: str) -> str:
    """Le serveur MCP qui porte un outil de TOOLS."""
    if not par_etages():
        return SERVER_NAME
    if nom in SOCLE:
        return SOCLE_NAME
    if not par_modules():
        return SERVER_NAME
    from jarvis_core.socle.registre.modules import module_de

    m = module_de(nom)
    return m.destination if m else SERVER_NAME          # un outil hors registre (ne devrait pas arriver) reste servi


def outils_forges() -> list:
    """Les outils des modules forgés et signés (§5.4, `forge.py`), seulement avec JARVIS_FORGE=1 (désactivé par défaut).
    Toujours DIFFÉRÉS (jamais dans le socle) ; un module défaillant n'empêche pas le cerveau de démarrer."""
    if os.environ.get("JARVIS_FORGE", "0").strip() != "1":
        return []
    try:
        from .forge import charger_signes

        return charger_signes()
    except Exception as exc:  # noqa: BLE001
        logger.warning("forge : modules signés non chargés : %s", exc)
        return []


# ── Interrupteurs des modules (3/11, passation §1.3) ─────────────────────────────────────────────────────────────────
# Un module coupé dans les Paramètres (jarvis.toml, `[modules]`) : ses outils ne sont plus dans les serveurs (le
# cerveau reprend sa session avec les nouveaux serveurs au tour suivant, agent_sdk._ensure). Chaque outil servi est
# aussi enveloppé : un appel resté en vol (outil chargé avant la coupure, tour en cours) répond « module coupé ».


def actifs(outils: list | None = None) -> list:
    """Les outils dont le module n'est pas coupé (registre `modules.py`). Un outil hors registre (forgé) reste."""
    from jarvis_core.socle.registre.modules import outils_coupes

    coupes = outils_coupes()
    return [t for t in (_catalogue() if outils is None else outils) if t.name not in coupes]


def garde_module(t: Any) -> Any:
    """L'outil, dont le gestionnaire vérifie d'abord l'interrupteur de son module (au moment de l'appel)."""
    import dataclasses

    from jarvis_core.socle.registre.modules import refus_coupe

    interne = t.handler

    async def gestionnaire(a: dict[str, Any]) -> dict[str, Any]:
        if refus := refus_coupe(t.name):
            logger.info("outil %s refusé : module coupé dans les Paramètres", t.name)
            return _text(refus, error=True)
        return await interne(a)

    gestionnaire.__wrapped__ = interne          # inspect retrouve le fichier de l'outil (registre, forge)
    return dataclasses.replace(t, handler=gestionnaire)


def build_server():
    return create_sdk_mcp_server(name=SERVER_NAME, version="1.0.0",
                                 tools=[garde_module(t) for t in actifs()] + outils_forges())


def build_servers() -> dict[str, Any]:
    """Les serveurs MCP du cerveau : le socle toujours chargé et le reste différé, ou un seul serveur (retour).
    Sans les outils des modules coupés dans les Paramètres."""
    if not par_etages():
        return {SERVER_NAME: build_server()}
    outils = [garde_module(t) for t in avec_regles(actifs())]
    socle = create_sdk_mcp_server(name=SOCLE_NAME, version="1.0.0", tools=[t for t in outils if t.name in SOCLE])
    if not par_modules():
        reste = create_sdk_mcp_server(name=SERVER_NAME, version="1.0.0",
                                      tools=[*(t for t in outils if t.name not in SOCLE), *outils_forges()])
        return {SOCLE_NAME: {**socle, "alwaysLoad": True}, SERVER_NAME: reste}
    groupes: dict[str, list] = {}
    for t in outils:
        if t.name not in SOCLE:
            groupes.setdefault(serveur_de(t.name), []).append(t)
    if forges := outils_forges():
        groupes[FORGE_NAME] = forges
    serveurs: dict[str, Any] = {SOCLE_NAME: {**socle, "alwaysLoad": True}}
    for nom, liste in groupes.items():
        serveurs[nom] = create_sdk_mcp_server(name=nom, version="1.0.0", tools=liste)
    return serveurs


def avec_regles(outils: list) -> list:
    """Les outils avec, au bout de leur description, les règles de voix qui les concernent (étage 3, regles_outils.py) :
    lues seulement quand le modèle charge l'outil. Les outils sans règle propre restent tels quels."""
    from claude_agent_sdk import SdkMcpTool

    from jarvis_core.socle.config.foyer import fill
    from jarvis_core.socle.moteur.agent_sdk import _VOICE_RULES
    from jarvis_core.socle.moteur.regles_outils import decouper

    regles = decouper(_VOICE_RULES)[1]
    return [SdkMcpTool(name=t.name, description=f"{t.description}\n\nRègles de Jarvis pour cet outil :\n{fill(regles[t.name])}",
                       input_schema=t.input_schema, handler=t.handler, annotations=t.annotations)
            if t.name in regles else t for t in outils]


def allowed_tool_names() -> list[str]:
    forge = FORGE_NAME if par_modules() else SERVER_NAME
    return [f"mcp__{serveur_de(t.name)}__{t.name}" for t in actifs()] + [f"mcp__{forge}__{t.name}" for t in outils_forges()]


def signature_modules() -> frozenset[str]:
    """Les modules coupés en ce moment, et la révision des rechargements (`jarvis module recharger`) : quand elle change,
    les serveurs du cerveau sont reconstruits au tour suivant."""
    from jarvis_core.socle.registre import chargeur
    from jarvis_core.socle.registre.modules import coupes

    try:
        chargeur.appliquer_demandes()
    except Exception:  # noqa: BLE001 — une demande illisible ne casse pas le tour
        logging.getLogger("jarvis.registre").warning("demandes de rechargement illisibles", exc_info=True)
    return coupes() | ({f"révision {r}"} if (r := chargeur.revision()) else frozenset())


__all__ = ["tous", "actifs", "garde_module", "signature_modules", "avec_regles", "outils_forges", "build_server", "build_servers", "allowed_tool_names", "par_etages", "par_modules",
           "serveur_de", "FORGE_NAME", "SERVER_NAME", "SOCLE", "SOCLE_NAME"]
