"""Le client MCP générique (étape 7 du chantier « Jarvis structuré ») : les serveurs MCP EXTÉRIEURS que le cerveau peut
utiliser, déclarés dans `jarvis.toml`. À ne pas confondre avec `mcp_acces.py` (port 8771) : là, c'est Jarvis qui se
montre aux autres IA ; ici, c'est Jarvis qui se sert d'outils d'ailleurs.

Idée reprise de l'audit d'Octop (section MCP), pas de son code : une liste d'outils permis par serveur, les secrets à
part (trousseau), les serveurs choisis par agent, la panne d'un serveur rendue comme une erreur sans casser le tour.

    [[mcp.serveur]]
    nom = "notes"                        # minuscules ; les outils s'appellent mcp__notes__<outil>
    description = "Mes notes"            # facultatif, pour la page Paramètres
    transport = "stdio"                  # « stdio » (un programme de la machine) ou « http » (une adresse)
    commande = "/usr/bin/mon-serveur"    # stdio : le programme (cherché dans le PATH s'il n'a pas de /)
    arguments = ["--lecture"]            # stdio, facultatif
    # url = "https://exemple.fr/mcp"     # http : l'adresse
    secret = "MCP_NOTES_CLE"             # facultatif : son NOM dans le trousseau, jamais la valeur
    variable = "NOTES_JETON"             # stdio : la variable d'environnement qui le reçoit (défaut : le nom du secret)
    # entete = "Authorization"           # http : l'en-tête qui le reçoit (« Bearer … » pour Authorization)
    # auth = "basic"                     # http, facultatif : « bearer » (défaut) ou « basic » (WordPress : mot de
    # utilisateur = "samir"              #   passe d'application en secret, l'identifiant ici ; jamais le mot de passe)
    outils = ["chercher", "lire"]        # les SEULS outils permis (liste vide : aucun)

Aucun serveur n'est déclaré par défaut : tant que samir n'en écrit pas, rien ne change.

OAuth (`oauth.py`) : `jarvis mcp connecter <nom>` range un jeton OAuth dans le trousseau (`MCP_<NOM>_OAUTH`) ; s'il
existe, le client l'envoie (« Authorization: Bearer … », rafraîchi tout seul) à la place du secret.

  `serveurs_mcp(noms)`   la configuration du Claude Agent SDK (`mcp_servers`) des serveurs demandés (tous si None),
                         sans ceux qui ne peuvent pas marcher (déclaration invalide, programme absent, secret absent) ;
  `outils_permis(noms)`  les noms complets permis (`allowed_tools` du SDK) : `mcp__<serveur>__<outil>` ;
  `sonder(nom)`          démarre le serveur, liste ses outils, s'arrête (page Paramètres, tests) ;
  `catalogue()`          les fiches de référence de `catalogue.toml` (serveurs conseillés aux experts, jamais actifs).

Rien ici ne lève : une déclaration fausse est écartée et journalisée, un serveur en panne est rendu comme une erreur
par le SDK (outil en échec), le tour continue. Chaque appel d'un outil extérieur passe par la garde unique
(`socle/securite/garde.py`, crochet PreToolUse) comme tous les autres.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_core.connexions.mcp import adresses

logger = logging.getLogger("jarvis.connexions.mcp")

STDIO, HTTP = "stdio", "http"
TRANSPORTS = (STDIO, HTTP)
CLES = frozenset(
    {
        "nom",
        "description",
        "transport",
        "commande",
        "arguments",
        "url",
        "secret",
        "variable",
        "entete",
        "outils",
        "auth",
        "utilisateur",
    }
)
BEARER, BASIC = "bearer", "basic"
AUTHS = (BEARER, BASIC)
DELAI_SONDE_S = 15.0
_NOM = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
_OUTIL = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_SECRET = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_ENTETE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_URL = re.compile(r"^https?://[^\s]+$")


@dataclass(frozen=True)
class Serveur:
    nom: str
    transport: str
    commande: str = ""
    arguments: tuple[str, ...] = ()
    url: str = ""
    secret: str = ""
    variable: str = ""
    entete: str = "Authorization"
    outils: tuple[str, ...] = ()
    description: str = ""
    auth: str = BEARER
    utilisateur: str = ""


# ── Les noms réservés : ceux des serveurs de Jarvis lui-même ─────────────────────────────────────────────────────────
def noms_reserves() -> frozenset[str]:
    """Un serveur extérieur ne prend jamais le nom d'un serveur de Jarvis (ses outils seraient pris pour les siens)."""
    from jarvis_core.socle.securite import garde

    return garde.serveurs_jarvis()


# ── Lecture et validation ────────────────────────────────────────────────────────────────────────────────────────────
def _liste(v: Any) -> tuple[str, ...] | None:
    if v is None:
        return ()
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        return None
    return tuple(v)


def valider(table: dict[str, Any], reserves: frozenset[str] = frozenset()) -> tuple[Serveur | None, str]:
    """(serveur, « ») si la table est bien écrite ; sinon (None, ce qui ne va pas)."""
    nom = str(table.get("nom") or "")
    qui = f"serveur MCP « {nom[:40] or '?'} »"
    if inconnues := sorted(set(table) - CLES):
        return None, f"{qui} : clés inconnues {', '.join(inconnues)}"
    if not _NOM.match(nom):
        return None, f"{qui} : nom invalide (minuscules, chiffres, - et _)"
    if nom in reserves:
        return None, f"{qui} : nom réservé à un serveur de Jarvis"
    transport = str(table.get("transport") or "")
    if transport not in TRANSPORTS:
        return None, f"{qui} : transport « {transport} » inconnu ({', '.join(TRANSPORTS)})"
    arguments, outils = _liste(table.get("arguments")), _liste(table.get("outils"))
    if arguments is None or outils is None:
        return None, f"{qui} : arguments et outils sont des listes de textes"
    if bad := [o for o in outils if not _OUTIL.match(o)]:
        return None, f"{qui} : outil invalide « {bad[0][:64]} »"
    secret, variable = str(table.get("secret") or ""), str(table.get("variable") or "")
    entete = str(table.get("entete") or "Authorization")
    if secret and not _SECRET.match(secret):
        return None, f"{qui} : secret = le NOM d'un secret du trousseau (majuscules), jamais sa valeur"
    if variable and not _SECRET.match(variable):
        return None, f"{qui} : variable invalide"
    if not _ENTETE.match(entete):
        return None, f"{qui} : en-tête invalide"
    commande, url = str(table.get("commande") or ""), str(table.get("url") or "")
    if transport == STDIO and (not commande or url):
        return None, f"{qui} : stdio demande une commande (et pas d'url)"
    if transport == HTTP and (not _URL.match(url) or commande or arguments):
        return None, f"{qui} : http demande une url http(s) (et ni commande ni arguments)"
    if transport == HTTP and (raison := adresses.schema_permis(url)):
        return None, f"{qui} : {raison}"
    auth, utilisateur = str(table.get("auth") or BEARER), str(table.get("utilisateur") or "")
    if auth not in AUTHS:
        return None, f"{qui} : auth « {auth[:20]} » inconnue ({', '.join(AUTHS)})"
    if auth == BASIC and (transport != HTTP or not secret or not utilisateur or ":" in utilisateur):
        return None, f"{qui} : auth basic demande http, un secret (le mot de passe) et un utilisateur (sans « : »)"
    if utilisateur and auth != BASIC:
        return None, f"{qui} : utilisateur seulement avec auth = « basic »"
    return Serveur(
        nom,
        transport,
        commande,
        arguments,
        url,
        secret,
        variable,
        entete,
        outils,
        str(table.get("description") or "")[:200],
        auth,
        utilisateur[:120],
    ), ""


def declares(tables: list[dict[str, Any]] | None = None) -> tuple[list[Serveur], list[str]]:
    """(serveurs bien écrits, erreurs) ; `tables` : celles de jarvis.toml par défaut."""
    if tables is None:
        try:
            from jarvis_core.socle.config import config

            tables = config.serveurs_mcp_ecrits()
        except Exception as exc:  # noqa: BLE001 — une configuration illisible ne casse rien : aucun serveur
            return [], [f"configuration illisible ({type(exc).__name__})"]
    reserves = noms_reserves()
    serveurs: list[Serveur] = []
    erreurs: list[str] = []
    for t in tables:
        s, e = valider(t, reserves)
        if s is None:
            erreurs.append(e)
        elif any(x.nom == s.nom for x in serveurs):
            erreurs.append(f"serveur MCP « {s.nom} » déclaré deux fois : le premier est gardé")
        else:
            serveurs.append(s)
    return serveurs, erreurs


# ── Ce que le SDK reçoit ─────────────────────────────────────────────────────────────────────────────────────────────
def _secret(nom: str) -> str | None:
    """La valeur d'un secret par son nom : un secret connu de Jarvis (`secrets.secret`), sinon le trousseau, sinon
    l'environnement. Jamais journalisée."""
    from jarvis_core.socle.config import secrets

    try:
        if nom in secrets.NOMS:
            return secrets.secret(nom)
        return secrets.coffre().lire(nom) or os.environ.get(nom) or None
    except Exception as exc:  # noqa: BLE001 — trousseau verrouillé : le serveur est écarté, jamais la valeur au journal
        logger.warning("serveur MCP : secret %s illisible (%s)", nom, type(exc).__name__)
        return None


def _jeton_oauth(s: Serveur, rafraichir: bool) -> str | None:
    """Le jeton OAuth rangé par `jarvis mcp connecter` (http, auth bearer), rafraîchi s'il expire ; None sinon."""
    if s.transport != HTTP or s.auth != BEARER:
        return None
    from jarvis_core.connexions.mcp import oauth

    try:
        return oauth.jeton(s.nom, rafraichir_si_besoin=rafraichir)
    except Exception as exc:  # noqa: BLE001 — l'OAuth en panne retombe sur le secret, jamais la valeur au journal
        logger.warning("serveur MCP « %s » : jeton OAuth illisible (%s)", s.nom, type(exc).__name__)
        return None


def config_sdk(s: Serveur, *, rafraichir: bool = True) -> tuple[dict[str, Any] | None, str]:
    """(configuration du SDK, « ») ou (None, pourquoi le serveur ne peut pas marcher). Rien ne démarre ici ; seul le
    rafraîchissement d'un jeton OAuth expiré part sur le réseau (`rafraichir=False` : jamais)."""
    if s.transport == HTTP and (raison := adresses.verifier(s.url)):
        return None, f"adresse refusée : {raison}"
    jeton = _jeton_oauth(s, rafraichir)
    if jeton:
        return {"type": HTTP, "url": s.url, "headers": {"Authorization": f"Bearer {jeton}"}}, ""
    valeur = _secret(s.secret) if s.secret else None
    if s.secret and not valeur:
        return None, f"secret {s.secret} absent"
    if s.transport == STDIO:
        if shutil.which(s.commande) is None:
            return None, f"programme introuvable : {s.commande[:80]}"
        cfg: dict[str, Any] = {"type": STDIO, "command": s.commande, "args": list(s.arguments)}
        if valeur:
            cfg["env"] = {s.variable or s.secret: valeur}
        return cfg, ""
    cfg = {"type": HTTP, "url": s.url}
    if valeur and s.auth == BASIC:
        paire = base64.b64encode(f"{s.utilisateur}:{valeur}".encode()).decode("ascii")
        cfg["headers"] = {"Authorization": f"Basic {paire}"}
    elif valeur:
        cfg["headers"] = {s.entete: f"Bearer {valeur}" if s.entete.lower() == "authorization" else valeur}
    return cfg, ""


_ECARTES_SIGNALES: set[str] = set()


def _greffon(nom: str) -> str:
    """« allumé », « coupé », ou « » si aucun greffon ne porte ce nom (bloc écrit à la main : utilisé comme avant)."""
    from jarvis_core.socle.config import config

    v = config.greffons_ecrits().get(nom)
    return "" if v is None else ("allumé" if v else "coupé")


def _choisis(noms: list[str] | None) -> list[Serveur]:
    serveurs, erreurs = declares()
    for e in erreurs:
        logger.warning("jarvis.toml : %s, écarté", e)
    coupes = {s.nom for s in serveurs if _greffon(s.nom) == "coupé"}
    for n in coupes - _ECARTES_SIGNALES:
        logger.debug("serveur MCP « %s » écarté : son greffon est coupé", n)
    _ECARTES_SIGNALES.clear()
    _ECARTES_SIGNALES.update(coupes)
    serveurs = [s for s in serveurs if s.nom not in coupes]
    if noms is None:
        return serveurs
    connus = {s.nom: s for s in serveurs}
    for n in noms:
        if n not in connus:
            logger.warning("serveur MCP « %s » demandé mais pas déclaré (ou mal écrit)", str(n)[:40])
    return [connus[n] for n in dict.fromkeys(noms) if n in connus]


def serveurs_mcp(noms: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """`mcp_servers` du Claude Agent SDK pour les serveurs demandés (tous les déclarés si None). Ne lève jamais : un
    serveur qui ne peut pas marcher est écarté (et journalisé), les autres restent."""
    sortie: dict[str, dict[str, Any]] = {}
    try:
        for s in _choisis(noms):
            cfg, raison = config_sdk(s)
            if cfg is None:
                logger.warning("serveur MCP « %s » écarté : %s", s.nom, raison)
            else:
                sortie[s.nom] = cfg
    except Exception as exc:  # noqa: BLE001 — un serveur extérieur ne fait jamais tomber le cerveau
        logger.warning("serveurs MCP extérieurs ignorés (%s)", type(exc).__name__)
        return {}
    return sortie


def outils_permis(noms: list[str] | None = None) -> list[str]:
    """`allowed_tools` du SDK : les outils permis des serveurs retenus par `serveurs_mcp` (mêmes noms)."""
    try:
        retenus = serveurs_mcp(noms)
        return [f"mcp__{s.nom}__{o}" for s in _choisis(noms) if s.nom in retenus for o in s.outils]
    except Exception:  # noqa: BLE001
        return []


# ── Sonde : démarrer, lister les outils, s'arrêter ───────────────────────────────────────────────────────────────────
async def _lister(s: Serveur, cfg: dict[str, Any]) -> list[str]:
    from mcp import ClientSession

    if s.transport == STDIO:
        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client

        env = {**os.environ, **cfg.get("env", {})}
        params = StdioServerParameters(command=cfg["command"], args=cfg["args"], env=env)
        async with stdio_client(params) as (lire, ecrire), ClientSession(lire, ecrire) as session:
            await session.initialize()
            return [t.name for t in (await session.list_tools()).tools]
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    async with (
        create_mcp_http_client(headers=cfg.get("headers")) as http,
        streamable_http_client(cfg["url"], http_client=http) as (lire, ecrire),
        ClientSession(lire, ecrire) as session,
    ):
        await session.initialize()
        return [t.name for t in (await session.list_tools()).tools]


async def sonder(
    nom: str, *, delai: float = DELAI_SONDE_S, tables: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """{serveur, ok, detail, outils (ceux qu'il offre), permis, absents (permis qu'il n'offre pas)}. Ne lève jamais."""
    serveurs, _ = declares(tables)
    s = next((x for x in serveurs if x.nom == nom), None)
    base: dict[str, Any] = {
        "serveur": nom,
        "ok": False,
        "outils": [],
        "permis": list(s.outils) if s else [],
        "absents": [],
    }
    if s is None:
        return {**base, "detail": "pas déclaré (ou mal écrit)"}
    cfg, raison = config_sdk(s)
    if cfg is None:
        return {**base, "ok": None, "detail": raison}
    try:
        outils = await asyncio.wait_for(_lister(s, cfg), delai)
    except TimeoutError:
        return {**base, "detail": "délai dépassé"}
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
            raise
        return {**base, "detail": f"en panne ({type(exc).__name__})"}
    return {
        **base,
        "ok": True,
        "detail": f"{len(outils)} outils",
        "outils": outils,
        "absents": [o for o in s.outils if o not in outils],
    }


# ── Le catalogue de référence (jamais actif) ─────────────────────────────────────────────────────────────────────────
CATALOGUE = Path(__file__).resolve().parent / "catalogue.toml"


def catalogue(chemin: Path = CATALOGUE) -> tuple[list[Serveur], list[str], list[str]]:
    """(fiches bien écrites, erreurs, serveurs encore à créer) du catalogue de référence. Simple lecture, avec la même
    validation que jarvis.toml : rien n'est démarré ni rendu actif (seul jarvis.toml l'est)."""
    import tomllib

    try:
        data = tomllib.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [], [f"catalogue illisible ({type(exc).__name__})"], []
    tables = (data.get("mcp") or {}).get("serveur") or []
    a_creer = (data.get("catalogue") or {}).get("a_creer") or []
    serveurs, erreurs = declares([t for t in tables if isinstance(t, dict)])
    return serveurs, erreurs, [str(x) for x in a_creer]


def etat() -> dict[str, Any]:
    """Pour la page Paramètres : les serveurs déclarés, s'ils peuvent marcher, leurs outils permis. Rien ne démarre ;
    jamais une valeur de secret (seulement son nom)."""
    from jarvis_core.connexions.mcp import oauth

    serveurs, erreurs = declares()
    liste = []
    for s in serveurs:
        cfg, raison = config_sdk(s, rafraichir=False)
        connecte = s.transport == HTTP and s.auth == BEARER and oauth.present(s.nom)
        liste.append(
            {
                "nom": s.nom,
                "description": s.description,
                "transport": s.transport,
                "secret": s.secret,
                "outils": list(s.outils),
                "auth": "oauth" if connecte else s.auth,
                "utilisable": cfg is not None or connecte,
                "raison": "" if connecte else raison,
                "greffon": _greffon(s.nom),
            }
        )
    return {"serveurs": liste, "erreurs": erreurs}
