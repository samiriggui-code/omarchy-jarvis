"""Plex par les APPLIS INSTALLÉES (12/10) : salon = appli Plex de la box pilotée écran par écran (ADB), chambre = Infuse.
Sans télé ni réseau : écrans simulés (hiérarchies de vues relevées sur le vrai Freebox Player) et mesures simulées.

    cd core && .venv/bin/python -m jarvis_core.tests plex_applis
"""
from __future__ import annotations

import asyncio
from urllib import parse

from jarvis_core.modules.maison.cinema import plex_android as PA
from jarvis_core.modules.maison.cinema import tv_verif as TV
from jarvis_core.modules.maison.cinema.plex import PLAYERS, Item, PlexAdapter

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def noeud(texte: str, ident: str = "", boite=(100, 100, 300, 300)) -> str:
    return f'<node text="{texte}" resource-id="com.plexapp.android:id/{ident}" class="android.view.View" bounds="[{boite[0]},{boite[1]}][{boite[2]},{boite[3]}]" />'


SERVEUR = "DESKTOP-9ENF5ER"
RECHERCHE = "".join([
    noeud("Farscape", "screen-search-input"),
    noeud("Farscape: The Peacekeeper Wars", "screen-search-suggestion-farscape"),
    noeud(f"Farscape, 1999 • Série, {SERVEUR}", "screen-search-card-farscape", (686, 144, 1239, 426)),
    noeud("Les Intouchables, 1969 • Film", "screen-search-card-les_intouchables"),
    noeud(f"Intouchables, 2011 • Film, {SERVEUR}", "screen-search-card-intouchables", (686, 458, 1239, 740)),
])
SAISON = "".join([
    noeud("Farscape • Saison 1", "", (128, 570, 640, 858)),
    noeud("Farscape - Saison 1 • Épisode 1 - La Voix mystérieuse", "", (672, 570, 1184, 858)),
    noeud("Farscape - Saison 1 • Épisode 2 - Génésie", "", (1216, 570, 1728, 858)),
    noeud("Farscape - Saison 1 • Épisode 3 - La Boucle du Temps", "", (1760, 570, 1824, 858)),
])


def main() -> int:
    # ── Lecture de l'écran ──
    ns = PA.noeuds(RECHERCHE)
    c = PA.carte_recherche(ns, "Farscape", SERVEUR, "show")
    check("la série de SON serveur est choisie (pas le film en ligne)", c is not None and c.ident == "screen-search-card-farscape")
    c = PA.carte_recherche(ns, "Intouchables", SERVEUR, "movie", 2011)
    check("le film de 2011 de son serveur, pas « Les Intouchables » en ligne", c is not None and c.ident == "screen-search-card-intouchables")
    check("un titre absent de son serveur → rien (on s'arrête, pas de geste au hasard)",
          PA.carte_recherche(ns, "Les Intouchables", SERVEUR, "movie") is None)
    ns = PA.noeuds(SAISON)
    e = PA.carte_episode(ns, "Farscape", 1, 2)
    check("l'épisode exact (S1E2), pas S1E1 ni S1E3", e is not None and "Génésie" in e.texte)
    check("un épisode hors de l'écran → rien (il faudra faire défiler)", PA.carte_episode(ns, "Farscape", 1, 15) is None)
    check("la saison par sa carte", PA.carte_saison(ns, "Farscape", 1) is not None and PA.carte_saison(ns, "Farscape", 2) is None)
    check("le texte tapé : ASCII, espaces en %s", PA.texte_saisi("Ça s'est passé à Kaamelott") == "Ca%ss%sest%spasse%sa%sKaamelott")

    # ── Le pilote sur une box simulée : chaque geste vise un élément lu ──
    ecrans = {"accueil": noeud("Search", "primary-navigation-search", (66, 210, 386, 274)), "recherche": RECHERCHE,
              "serie": noeud("Farscape • Saison 1", "", (128, 788, 368, 1080)), "saison": SAISON,
              "menu": noeud("Regarder depuis le début", "menu-action-watchFromStart", (900, 400, 1200, 460)) + noeud("Regarder", "menu-action-watch", (900, 470, 1200, 530))}
    etat = {"ecran": "accueil"}
    gestes: list[str] = []

    async def adb(cmd: str) -> str:
        if cmd.startswith("uiautomator"):
            return ecrans[etat["ecran"]]
        gestes.append(cmd)
        if cmd.startswith("input text"):
            etat["ecran"] = "recherche"
        elif cmd.startswith(("input tap", "input swipe")):
            x, y = (int(v) for v in cmd.split()[2:4])
            long = cmd.startswith("input swipe") and cmd.split()[2] == cmd.split()[4]
            if cmd.startswith("input swipe") and not long:
                return ""                           # défilement d'une rangée : rien n'est touché
            if etat["ecran"] == "accueil":
                etat["ecran"] = "accueil"           # la recherche s'ouvre ; le texte suit
            elif etat["ecran"] == "recherche" and 686 <= x <= 1239 and 144 <= y <= 426:
                etat["ecran"] = "serie"
            elif etat["ecran"] == "serie":
                etat["ecran"] = "saison"
            elif etat["ecran"] == "saison" and long:
                etat["ecran"] = "menu"
            elif etat["ecran"] == "saison":
                etat["ecran"] = "lecture"; gestes.append(f"LECTURE {x},{y}")
            elif etat["ecran"] == "menu":
                gestes.append(f"MENU {x},{y}")
        return ""

    pilote = PA.PlexAndroid(adb, SERVEUR, pause=0)
    PA.asyncio.sleep = _sans_attente
    asyncio.run(pilote.lancer_episode("Farscape", 1, 2, depuis_debut=False))
    check("reprise : recherche « Farscape », série, saison, puis la carte S1E2 touchée",
          "input text 'Farscape'" in gestes and any(g.startswith("LECTURE 1472,") for g in gestes), str(gestes[-4:]))
    gestes.clear(); etat["ecran"] = "accueil"
    asyncio.run(pilote.lancer_episode("Farscape", 1, 2, depuis_debut=True))
    check("depuis le début : appui long puis « Regarder depuis le début »", any(g.startswith("MENU 1050,430") for g in gestes), str(gestes[-3:]))
    gestes.clear(); etat["ecran"] = "accueil"
    try:
        asyncio.run(pilote.lancer_episode("Farscape", 3, 1, depuis_debut=False))
        check("saison absente → erreur claire", False)
    except PA.PlexAndroidEchec as exc:
        check("saison absente → erreur claire, aucune lecture", "saison 3" in str(exc) and not any(g.startswith("LECTURE") for g in gestes), str(exc))

    # ── Les lecteurs et le lien Infuse ──
    check("salon = appli Plex de la box, chambre = Infuse, plus de Cast", PLAYERS["salon"].kind == "android_ui" and PLAYERS["chambre"].kind == "infuse")
    px = PlexAdapter(url="http://serveur:32400", token="JETON")

    async def meta(_rk):
        return {"title": "Génésie", "year": 1999, "Media": [{"Part": [{"key": "/library/parts/9/1/file.mkv", "container": "mkv"}]}]}

    px.metadata = meta
    lien = asyncio.run(px.infuse_link(Item(rating_key="1", kind="episode", title="Génésie", show="Farscape", season=1, episode=2)))
    q = parse.parse_qs(parse.urlsplit(lien).query)
    check("Infuse : nom « Série - S01E02 - Titre », espaces en %20 (pas de « + »)",
          q["filename"] == ["Farscape - S01E02 - Génésie.mkv"] and "+" not in lien, lien[:120])
    check("Infuse : pas de position quand on part du début (position=0 bloquait à 0:00)", "position" not in q)
    lien = asyncio.run(px.infuse_link(Item(rating_key="1", kind="episode", title="Génésie", show="Farscape", season=1, episode=2, offset_ms=100_000)))
    check("Infuse : reprise à la bonne seconde", parse.parse_qs(parse.urlsplit(lien).query)["position"] == ["100"])

    # ── Vérification chambre : Infuse, en lecture, sur le BON titre ──
    def v(*lectures, appli="Infuse", t=4.0):
        ver = TV.Verification(id="t", piece="chambre", genre="infuse", titre="Farscape saison 1 épisode 1", cle="Farscape|s1|e1", applis=("Infuse",))
        ver.mesures = [TV.Mesure(t=t, tv="on", appli=appli, lecture=x) for x in lectures]
        return TV.evaluer(ver)
    bon = {"state": "playing", "title": "Farscape - S1 ∙ E1 - La Voix mystérieuse"}
    check("chambre : deux mesures en lecture du bon épisode → confirmé", v(bon, bon)[0] == "confirme")
    check("chambre : S1E10 n'est pas S1E1", v({"state": "playing", "title": "Farscape - S1 ∙ E10 - x"}, {"state": "playing", "title": "Farscape - S1 ∙ E10 - x"}, t=25)[0] == "non_confirme")
    check("chambre : titre mal décodé (« Farscape+saison… ») → non confirmé, dit tel quel",
          "autre chose" in v({"state": "playing", "title": "Farscape+saison+1"}, {"state": "playing", "title": "Farscape+saison+1"}, t=25)[1])
    check("chambre : en pause → pas confirmé", v({**bon, "state": "paused"}, {**bon, "state": "paused"}, t=25)[0] == "non_confirme")

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


async def _sans_attente(_s: float) -> None:
    return None


if __name__ == "__main__":
    raise SystemExit(main())
