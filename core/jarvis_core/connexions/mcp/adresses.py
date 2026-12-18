"""La vérification des adresses des serveurs MCP http (repris d'Octop, `infra/utils/ssrf_guard.py`, adapté).

Règles, sans exception cachée :
  - https obligatoire ; http seulement vers 127.0.0.1, ::1 ou localhost ÉCRITS tels quels dans l'adresse ;
  - jamais une adresse privée, de boucle locale (autre que l'écrite), lien-local, réservée ou multicast, qu'elle soit
    écrite dans l'adresse ou obtenue en résolvant le nom, SAUF dans un réseau listé par samir :
        [mcp]
        reseaux_permis = ["192.168.1.0/24"]
  - pas de redirection vers un autre hôte : l'OAuth (`oauth.py`) ne suit aucune redirection ; la sonde passe par le
    client de la bibliothèque mcp, qui ne suit que les redirections de la même origine.

Adresses déguisées (brique B9 du moteur, vérifiée le 21 nov. 2026 contre la liste du `ssrf.py` d'OpenJarvis) : l'IPv4
écrite en décimal, en hexadécimal, en octal ou en abrégé (« 127.1 ») est convertie ICI (`_ipv4_en_chiffres`), sans
dépendre du résolveur du système, puis jugée ; l'IPv4 cachée dans une IPv6 (mappée, NAT64, 6to4, Teredo) est refusée par les plages réservées. Il manquait la
plage partagée des opérateurs (100.64.0.0/10, celle de Tailscale) : refusée comme tout ce qui n'est pas une adresse
publique, sauf si elle est listée dans `reseaux_permis`.

`verifier(url)` rend « » si l'adresse est permise, sinon la raison (une phrase). Un nom qui ne se résout pas n'est
pas refusé ici (hors ligne, la connexion échouera de toute façon) ; il n'y a donc rien à contourner.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
import urllib.parse
from collections.abc import Callable, Iterable

logger = logging.getLogger("jarvis.connexions.mcp")

BOUCLE_ECRITE = frozenset({"127.0.0.1", "::1", "localhost"})
Resolveur = Callable[[str], list[str]]
Reseau = ipaddress.IPv4Network | ipaddress.IPv6Network


def _resoudre(hote: str) -> list[str]:
    try:
        return sorted({str(i[4][0]) for i in socket.getaddrinfo(hote, None, proto=socket.IPPROTO_TCP)})
    except (OSError, UnicodeError):
        return []


# Un hôte fait seulement de nombres (décimaux, « 0x… » ou octaux), en 1 à 4 morceaux : une IPv4 écrite autrement.
_EN_CHIFFRES = re.compile(r"(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+)){0,3}")


def _ipv4_en_chiffres(hote: str) -> ipaddress.IPv4Address | None:
    """« 2130706433 », « 0x7f000001 », « 0177.0.0.1 », « 127.1 » → 127.0.0.1 ; un vrai nom → None. La conversion est
    celle que fera la machine au moment de se connecter (`inet_aton`), faite ici pour juger l'adresse avant."""
    if not _EN_CHIFFRES.fullmatch(hote):
        return None
    try:
        return ipaddress.IPv4Address(socket.inet_aton(hote))
    except OSError:
        return None


def reseaux(textes: Iterable[str]) -> tuple[list[Reseau], list[str]]:
    """(réseaux lus, erreurs) de `[mcp] reseaux_permis`."""
    lus: list[Reseau] = []
    erreurs: list[str] = []
    for t in textes:
        try:
            lus.append(ipaddress.ip_network(str(t).strip(), strict=False))
        except ValueError:
            erreurs.append(f"réseau permis invalide « {str(t)[:40]} »")
    return lus, erreurs


def reseaux_config() -> list[Reseau]:
    try:
        from jarvis_core.socle.config import config

        lus, erreurs = reseaux(config.reseaux_mcp_permis())
    except Exception as exc:  # noqa: BLE001 — configuration illisible : aucun réseau privé permis (le plus strict)
        logger.warning("[mcp] reseaux_permis illisible (%s) : aucun réseau privé permis", type(exc).__name__)
        return []
    for e in erreurs:
        logger.warning("jarvis.toml : %s, ignoré", e)
    return lus


def _interdite(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Tout ce qui n'est pas une adresse publique. `not ip.is_global` couvre en plus la plage partagée des opérateurs
    (100.64.0.0/10) et les plages de documentation ou d'essai, que les autres tests laissaient passer."""
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or not ip.is_global
    )


def schema_permis(url: str) -> str:
    """La partie qui ne dépend ni du réseau ni de la configuration : « » ou la raison."""
    p = urllib.parse.urlparse(url)
    hote = (p.hostname or "").lower().rstrip(".")
    if not hote:
        return "adresse sans hôte"
    if p.scheme == "https" or (p.scheme == "http" and hote in BOUCLE_ECRITE):
        return ""
    return "https obligatoire (http seulement vers 127.0.0.1 ou localhost)"


def verifier(url: str, permis: Iterable[Reseau] | None = None, resoudre: Resolveur | None = None) -> str:
    """« » si l'adresse est permise, sinon la raison. `permis` : `[mcp] reseaux_permis` par défaut."""
    if raison := schema_permis(url):
        return raison
    hote = (urllib.parse.urlparse(url).hostname or "").lower().rstrip(".")
    if hote in BOUCLE_ECRITE:
        return ""
    nets = reseaux_config() if permis is None else list(permis)
    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address]
    try:
        ips = [ipaddress.ip_address(hote)]
    except ValueError:
        if (chiffree := _ipv4_en_chiffres(hote)) is not None:
            ips = [chiffree]
        else:
            ips = [ipaddress.ip_address(x.split("%", 1)[0]) for x in (resoudre or _resoudre)(hote)]
    for ip in ips:
        if _interdite(ip) and not any(ip in n for n in nets):
            return f"réseau privé ou réservé ({ip}) : à lister dans [mcp] reseaux_permis"
    return ""
