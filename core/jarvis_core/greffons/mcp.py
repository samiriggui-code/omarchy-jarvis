"""Un serveur MCP greffé : son bloc vient de la fiche du catalogue MCP (`connexions/mcp/catalogue.toml`), recopié
tel quel dans `[[mcp.serveur]]` de jarvis.toml ; le greffon l'allume ou le coupe (`[greffons]`).

- **Installer** écrit le bloc (validé par le client MCP) puis `greffons.<nom> = false`. Un bloc du même nom déjà
  écrit à la main est **adopté** sans être réécrit.
- **Connecter** suit le chemin de `jarvis mcp connecter <nom>` (OAuth, le jeton va au trousseau).
- **Allumer** ne demande pas l'accord de samir : le serveur ne sert que les outils permis par sa fiche, et chaque
  outil passe par la garde (conception §5.2).
- **Désinstaller** retire le bloc ; le jeton reste au trousseau, sauf « oublier le compte ».
"""

from __future__ import annotations

import logging
import tomllib
import webbrowser
from typing import Any

from jarvis_core.connexions.mcp import client, oauth
from jarvis_core.socle.config import config

from .catalogue import Greffon

logger = logging.getLogger(__name__)


def _fiche_mcp(g: Greffon) -> dict[str, Any] | None:
    """La table de la fiche MCP telle qu'écrite dans le catalogue (pas reconstruite depuis le dataclass)."""
    try:
        tables = tomllib.loads(client.CATALOGUE.read_text(encoding="utf-8")).get("mcp", {}).get("serveur", [])
    except (OSError, tomllib.TOMLDecodeError) as exc:
        logger.warning("catalogue MCP illisible (%s)", exc)
        return None
    return next((dict(t) for t in tables if isinstance(t, dict) and t.get("nom") == g.mcp), None)


def _bloc(nom: str) -> dict[str, Any] | None:
    return next((s for s in config.serveurs_mcp_ecrits() if s.get("nom") == nom), None)


def _verifier(table: dict[str, Any]) -> str:
    return client.valider(table)[1]


def installer(g: Greffon) -> tuple[bool, str]:
    """(fait, phrase) : le bloc de la fiche, ou celui qui existe déjà (adopté), puis le greffon coupé."""
    if _bloc(g.mcp) is not None:
        config.ecrire_greffon(g.nom, config.greffons_ecrits().get(g.nom, False), source="greffons")
        return True, f"« {g.titre} » : le bloc déjà écrit dans jarvis.toml est adopté tel quel, coupé."
    table = _fiche_mcp(g)
    if table is None:
        return False, f"la fiche « {g.mcp} » manque au catalogue MCP."
    try:
        config.ecrire_serveur_mcp(table, verifier=_verifier, source="greffons")
    except config.Invalide as exc:
        return False, f"bloc refusé : {exc}"
    config.ecrire_greffon(g.nom, False, source="greffons")
    return True, f"« {g.titre} » installé, coupé."


def a_connecter(g: Greffon) -> bool:
    """Un serveur http qui attend un compte : ni jeton OAuth, ni secret du bloc au trousseau."""
    bloc = _bloc(g.mcp)
    if bloc is None or bloc.get("transport") != client.HTTP:
        return False
    if oauth.present(g.mcp):
        return False
    nom_secret = str(bloc.get("secret") or "")
    return not (nom_secret and client._secret(nom_secret))


def connecter(g: Greffon) -> tuple[bool, str]:
    """L'OAuth du serveur (le navigateur s'ouvre) ; le jeton va au trousseau, jamais dans une réponse."""
    serveurs, _ = client.declares()
    s = next((x for x in serveurs if x.nom == g.mcp), None)
    if s is None:
        return False, "installe d'abord ce greffon."
    if s.transport != client.HTTP or s.auth != client.BEARER:
        return False, "ce serveur ne se connecte pas par un compte."
    try:
        r = oauth.connecter(s.nom, s.url, ouvrir=webbrowser.open)
    except oauth.ErreurOAuth as exc:
        return False, f"connexion impossible : {exc}"
    return True, f"« {g.titre} » connecté ({r['emetteur']})."


async def tester(g: Greffon) -> dict[str, Any]:
    """Ce que le serveur offre vraiment, face à ce que sa fiche permet (`client.sonder`)."""
    return await client.sonder(g.mcp)


def allumer(nom: str) -> tuple[bool, str]:
    if nom not in config.greffons_ecrits():
        return False, "ce greffon n'est pas installé."
    config.ecrire_greffon(nom, True, source="greffons")
    return True, "serveur allumé : ses outils servent au prochain tour."


def couper(nom: str) -> tuple[bool, str]:
    if nom not in config.greffons_ecrits():
        return False, "ce greffon n'est pas installé."
    config.ecrire_greffon(nom, False, source="greffons")
    return True, "serveur coupé : ses outils disparaissent au prochain tour."


def desinstaller(g: Greffon, *, oublier_compte: bool = False) -> tuple[bool, str]:
    config.retirer_serveur_mcp(g.mcp, source="greffons")
    config.ecrire_greffon(g.nom, None, source="greffons")
    if oublier_compte:
        try:
            oauth._coffre().effacer(oauth.nom_secret(g.mcp))
        except Exception as exc:  # noqa: BLE001 — trousseau verrouillé : le dire, jamais la valeur
            logger.warning("greffon %s : jeton non effacé (%s)", g.nom, type(exc).__name__)
            return True, f"« {g.titre} » désinstallé ; le jeton n'a pas pu être effacé du trousseau."
        return True, f"« {g.titre} » désinstallé, compte oublié."
    return True, f"« {g.titre} » désinstallé (le compte reste au trousseau)."


__all__ = ["a_connecter", "allumer", "connecter", "couper", "desinstaller", "installer", "tester"]
