"""Plex sur la box du salon PAR L'APPLI INSTALLÉE (Freebox Player, Android TV) — 2026-10-12.

Pourquoi ce chemin : la nouvelle appli Plex ignore les liens `plex://` (appli ouverte ou démarrée à froid, mesuré le
12/10), et Plex retire le pilotage de ses applis sur le réseau local. Le propriétaire ne veut pas de Cast. Reste à faire
ce que ferait une personne avec la télécommande, mais sans rien deviner :

  recherche dans l'appli → carte de la série (ou du film) DE SON SERVEUR → carte de la saison → carte de l'épisode.

Chaque geste vise un élément LU dans la hiérarchie de vues Android (uiautomator), par son texte ou son identifiant
(`primary-navigation-search`, `screen-search-card-…`, `action-button-watch`…) : si l'élément attendu n'est pas à
l'écran, on s'arrête avec la raison (jamais de geste à l'aveugle). Tout passe par l'intégration « Android TV » (ADB)
de Home Assistant : `androidtv.adb_command`, dont la réponse est lue dans l'attribut `adb_response`.

La preuve que ça joue reste la session Plex (tv_verif) : c'est l'appli Plex qui lit, Plex la voit.
"""
from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Awaitable, Callable
from jarvis_core.socle.util.texte import plier_nfd

logger = logging.getLogger("jarvis.plex_android")

APPLI = "com.plexapp.android"
ACTIVITE = f"{APPLI}/tv.plex.app.MainActivity"


@dataclass(frozen=True)
class Noeud:
    texte: str
    ident: str
    boite: tuple[int, int, int, int]

    @property
    def centre(self) -> tuple[int, int]:
        return (self.boite[0] + self.boite[2]) // 2, (self.boite[1] + self.boite[3]) // 2

    @property
    def visible(self) -> bool:
        return self.boite[2] > self.boite[0] and self.boite[3] > self.boite[1]


class PlexAndroidEchec(RuntimeError):
    """Une étape n'a pas trouvé ce qu'elle attendait à l'écran : la raison est dite telle quelle."""


def plier(t: str) -> str:
    """Minuscule, sans accent ni ponctuation superflue : pour comparer un titre de Plex à un texte d'écran."""
    t = plier_nfd(t or "")
    return re.sub(r"\s+", " ", t).strip()


def texte_saisi(t: str) -> str:
    """Ce que `input text` sait taper (ASCII, espaces en %s) : « Ça s'est passé » → « Ca%ss%sest%spasse »."""
    t = "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^A-Za-z0-9 ]+", " ", t)
    return re.sub(r"\s+", "%s", t.strip())


def noeuds(xml: str) -> list[Noeud]:
    out = []
    for n in re.findall(r"<node[^>]*>", xml or ""):
        b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', n)
        if not b:
            continue
        t = re.search(r'(?:text|content-desc)="([^"]+)"', n)
        i = re.search(r'resource-id="([^"]*)"', n)
        out.append(Noeud((t.group(1) if t else "").replace("&apos;", "'").replace("&amp;", "&").replace("&quot;", '"'),
                         (i.group(1).split("/")[-1] if i else ""), tuple(map(int, b.groups()))))
    return out


# ── Ce qu'on cherche à l'écran (logique pure, testée) ─────────────────────────────────────────────────────────────

def carte_recherche(ns: list[Noeud], titre: str, serveur: str, genre: str, annee: int | None = None) -> Noeud | None:
    """La carte de résultat du BON titre, de SON serveur (la recherche mêle le catalogue en ligne de Plex)."""
    mot = "serie" if genre == "show" else "film"          # texte plié : sans accent
    for n in ns:
        if not (n.ident.startswith("screen-search-card-") and n.visible):
            continue
        t = plier(n.texte)
        if t.startswith(plier(titre) + ",") and mot in t and plier(serveur) in t and (annee is None or str(annee) in t):
            return n
    return None


def carte_saison(ns: list[Noeud], serie: str, saison: int) -> Noeud | None:
    attendu = plier(f"{serie} • Saison {saison}")
    return next((n for n in ns if n.visible and plier(n.texte) == attendu), None)


def carte_episode(ns: list[Noeud], serie: str, saison: int, episode: int) -> Noeud | None:
    debut = plier(f"{serie} - Saison {saison} • Épisode {episode} -")
    return next((n for n in ns if n.visible and plier(n.texte).startswith(debut)), None)


def par_ident(ns: list[Noeud], ident: str) -> Noeud | None:
    return next((n for n in ns if n.ident == ident and n.visible), None)


# ── Le pilote ─────────────────────────────────────────────────────────────────────────────────────────────────────

class PlexAndroid:
    """`adb(cmd)` exécute une commande shell sur la box et rend sa sortie (Home Assistant, androidtv.adb_command)."""

    def __init__(self, adb: Callable[[str], Awaitable[str]], serveur: str, pause: float = 1.2) -> None:
        self.adb, self.serveur, self.pause = adb, serveur, pause

    async def ecran(self) -> list[Noeud]:
        return noeuds(await self.adb("uiautomator dump /sdcard/jarvis_ui.xml >/dev/null 2>&1; cat /sdcard/jarvis_ui.xml"))

    async def toucher(self, n: Noeud, long: bool = False) -> None:
        x, y = n.centre
        await self.adb(f"input swipe {x} {y} {x} {y} 1500" if long else f"input tap {x} {y}")
        await asyncio.sleep(self.pause)

    async def trouver(self, chercher: Callable[[list[Noeud]], Noeud | None], etape: str, essais: int = 6,
                      defiler: bool = False) -> Noeud:
        """Lit l'écran jusqu'à trouver l'élément (l'appli met un instant à s'afficher) ; `defiler` : fait glisser la
        rangée vers la gauche entre deux lectures (épisode 15, saison 5…)."""
        for i in range(essais):
            ns = await self.ecran()
            if n := chercher(ns):
                return n
            if defiler and ns:
                y = next((m.centre[1] for m in ns if "Saison" in m.texte and m.boite[1] > 400 and m.visible), 700)
                await self.adb(f"input swipe 1600 {y} 500 {y} 400")
            await asyncio.sleep(self.pause)
        raise PlexAndroidEchec(f"{etape} introuvable à l'écran de l'appli Plex")

    async def rechercher(self, texte: str) -> None:
        """Appli Plex redémarrée (écran d'accueil connu), puis sa recherche ; la barre latérale s'ouvre à la flèche gauche."""
        await self.adb(f"am force-stop {APPLI}")
        await self.adb(f"am start -n {ACTIVITE}")
        await asyncio.sleep(4)
        for _ in range(8):
            if n := par_ident(await self.ecran(), "primary-navigation-search"):
                await self.toucher(n)
                await self.adb(f"input text '{texte_saisi(texte)}'")
                await asyncio.sleep(2.5)
                return
            await self.adb("input keyevent KEYCODE_DPAD_LEFT")
            await asyncio.sleep(0.8)
        raise PlexAndroidEchec("la recherche de l'appli Plex ne s'est pas ouverte")

    async def lancer_episode(self, serie: str, saison: int, episode: int, *, depuis_debut: bool) -> None:
        await self.rechercher(serie)
        await self.toucher(await self.trouver(lambda ns: carte_recherche(ns, serie, self.serveur, "show"), f"la série « {serie} »"))
        await self.toucher(await self.trouver(lambda ns: carte_saison(ns, serie, saison), f"la saison {saison}", essais=8, defiler=True))
        carte = await self.trouver(lambda ns: carte_episode(ns, serie, saison, episode), f"l'épisode {episode}", essais=12, defiler=True)
        if not depuis_debut:
            await self.toucher(carte)                      # toucher la carte : lecture (reprise là où il en était)
            return
        await self.toucher(carte, long=True)               # appui long : le menu, avec « depuis le début » s'il est entamé
        ns = await self.ecran()
        bouton = par_ident(ns, "menu-action-watchFromStart") or par_ident(ns, "menu-action-watch")
        if bouton is None:
            raise PlexAndroidEchec("le menu de l'épisode ne propose pas « Regarder »")
        await self.toucher(bouton)

    async def lancer_film(self, titre: str, annee: int | None, *, depuis_debut: bool) -> None:
        await self.rechercher(titre)
        await self.toucher(await self.trouver(lambda ns: carte_recherche(ns, titre, self.serveur, "movie", annee), f"le film « {titre} »"))
        ident = "action-button-watchFromStart" if depuis_debut else "action-button-watch"
        bouton = await self.trouver(lambda ns: par_ident(ns, ident) or par_ident(ns, "action-button-watch"), "le bouton « Lire »")
        await self.toucher(bouton)


def adb_par_home_assistant(entite: str) -> Callable[[str], Awaitable[str]]:
    """Une commande shell sur la box, par Home Assistant (intégration Android TV / ADB) ; rend `adb_response`.

    Volontairement HORS de `HomeAssistantAdapter.call/_post_service` : `androidtv` n'est pas dans sa liste blanche, et ne
    doit pas y être (le cerveau pourrait sinon envoyer n'importe quelle commande shell à la box). Seul ce module l'emploie,
    avec ses propres commandes.
    """
    import json
    from urllib import request

    from jarvis_core.modules.maison.home_assistant.house_tools import _ha

    def _appel(cmd: str) -> str:
        ha = _ha()
        req = request.Request(f"{ha.url}/api/services/androidtv/adb_command", method="POST",
                              data=json.dumps({"entity_id": entite, "command": cmd}).encode(),
                              headers={"Authorization": f"Bearer {ha.token}", "Content-Type": "application/json"})
        with request.urlopen(req, timeout=40) as r:
            r.read()
        st = ha._get(f"/api/states/{entite}")
        return str((st.get("attributes") or {}).get("adb_response") or "")

    async def adb(cmd: str) -> str:
        return await asyncio.to_thread(_appel, cmd)

    return adb


__all__ = ["PlexAndroid", "PlexAndroidEchec", "adb_par_home_assistant", "carte_recherche", "carte_saison", "carte_episode",
           "noeuds", "plier", "texte_saisi"]
