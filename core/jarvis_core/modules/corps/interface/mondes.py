"""Les mondes de la constellation (22/12) : une source prend la place de l'orbe et tend ses fils vers ce qu'elle contient.

La page du PC demande (« graphe:monde … », par sa prise privée orb.sock) ; ici, on LIT et on répond par « monde_etat ». Rien n'est commandé :
  agents, personas  les experts (prêts ou coupés) et les personnages ;
  maison, agenda, mails…   la vue propre à chaque grande famille (mondes_familles.py) ;
  apercu <url>    la carte d'une page trouvée par une recherche : titre, site, image, page ou vidéo (https et adresses publiques seulement) ;
  ouvrir <url>    la vraie page, dans une fenêtre posée dans l'interface, sur un clic du propriétaire.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
from collections.abc import AsyncIterator
from typing import Any
from urllib import parse

logger = logging.getLogger("jarvis.mondes")
Message = tuple[str, dict[str, Any]]
_VIDEO = re.compile(r"(youtube\.com/watch|youtu\.be/|vimeo\.com/\d|dailymotion\.com/video)")


def agents() -> list[dict[str, Any]]:
    """Les experts de Jarvis : ceux qu'il peut appeler (réglage [experts]), les premiers ; les autres sont dits au repos."""
    from jarvis_core.agents import chargeur, delegation

    marche, out = delegation.actif() or delegation.fond_actif(), []
    for e in chargeur.lister():
        pret = marche and delegation.expert_actif(e["id"])
        out.append({"cle": e["id"], "genre": "personne", "nom": e["nom"], "etat": "prêt" if pret else "coupé", "actif": pret, "image": f"/experts/{e['id']}.png"})
    return sorted(out, key=lambda o: not o["actif"])[:12]


def personas() -> list[dict[str, Any]]:
    from jarvis_core.modules.famille.personas import personas as p
    from jarvis_core.modules.famille.personas.persona_tools import _CARDS

    connus = p.personas()
    return [{"cle": c, "genre": "personne", "nom": connus[c]["name"], "texte": fr, "image": f"/personas/{c}.png", "action": f"dire:Passe-moi {connus[c]['name']}."} for c, fr, _en in _CARDS if c in connus][:12]


def _meta(page: str, *noms: str) -> str:
    for n in noms:
        for motif in (rf'<meta[^>]+(?:property|name)=["\']{n}["\'][^>]*?content=["\']([^"\']+)', rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]*?(?:property|name)=["\']{n}["\']'):
            m = re.search(motif, page, re.I)
            if m:
                return html.unescape(m.group(1)).strip()
    return ""


def lire_apercu(url: str, page: str) -> dict[str, Any]:
    """La carte d'une page déjà lue : ce qu'elle dit d'elle-même (Open Graph), sinon son titre."""
    site = (parse.urlparse(url).hostname or "").removeprefix("www.")
    t = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    image = parse.urljoin(url, _meta(page, "og:image", "twitter:image")) if _meta(page, "og:image", "twitter:image") else ""
    return {"titre": (_meta(page, "og:title") or html.unescape(t.group(1)).strip() if t or _meta(page, "og:title") else "")[:160], "site": _meta(page, "og:site_name")[:40] or site,
            "texte": _meta(page, "og:description", "description")[:220], "image": image if image.startswith("https://") else "",
            "genre": "video" if _VIDEO.search(url) or _meta(page, "og:type").startswith("video") else "page"}


async def apercu(url: str) -> dict[str, Any]:
    if re.search(r"\.(jpe?g|png|webp|gif|avif)(\?|$)", url, re.I):
        return {"genre": "image", "image": url, "site": parse.urlparse(url).hostname or ""}
    from jarvis_core.modules.dev.sessions.web import safe_fetch

    finale, page = await asyncio.wait_for(asyncio.to_thread(safe_fetch, url), 12)
    return lire_apercu(finale, page[:400_000])


async def flux(arg: str) -> AsyncIterator[Message]:
    """Les réponses à la page. Une lecture ratée se dit ; elle n'invente rien."""
    quoi, _, reste = arg.strip().partition(" ")
    if quoi in ("agents", "personas"):
        try:
            yield "monde_etat", {"source": quoi, "objets": await asyncio.to_thread(agents if quoi == "agents" else personas)}
        except Exception as exc:  # noqa: BLE001
            logger.warning("monde %s illisible (%s)", quoi, type(exc).__name__)
            yield "monde_etat", {"source": quoi, "objets": [], "erreur": "Je n'arrive pas à lire cette liste pour l'instant."}
        return
    from jarvis_core.modules.corps.interface import mondes_familles as fam

    if quoi in fam.LECTEURS:
        try:
            yield "monde_etat", {"source": quoi, "objets": [], "vue": await fam.lire(quoi)}
        except fam.PasPourToi:
            yield "monde_etat", {"source": quoi, "objets": [], "erreur": "Cette partie est réservée aux adultes de la maison."}
        except Exception as exc:  # noqa: BLE001
            logger.warning("monde %s illisible (%s)", quoi, type(exc).__name__)
            yield "monde_etat", {"source": quoi, "objets": [], "erreur": "Je n'arrive pas à lire cette partie pour l'instant."}
        return
    if parse.urlparse(reste).scheme != "https":
        return
    if quoi == "apercu":
        try:
            yield "monde_etat", {"source": "web", "url": reste, "apercu": await apercu(reste)}
        except Exception as exc:  # noqa: BLE001 — la carte garde son titre et son site
            logger.info("aperçu impossible (%s)", type(exc).__name__)
    elif quoi == "ouvrir":
        from jarvis_core.agents import roles

        if roles.role_courant() != roles.PROPRIETAIRE:
            return
        from jarvis_core.modules.bureau.omarchy import applis_tools

        await applis_tools._ouvrir("chromium", reste, True)


__all__ = ["apercu", "flux", "lire_apercu"]
