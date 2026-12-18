"""Gaston présente une recette, dans l'ordre des cuisiniers et des applis de cuisine guidée (12/10).

  1. l'accroche   : la photo du plat fini, pour combien, en combien de temps, quelle difficulté ;
  2. la mise en place : les ingrédients en photos avec leurs quantités, et le matériel (avant d'allumer le feu) ;
  3. les étapes, UNE à la fois : photo, texte, durée, astuce ; les ingrédients de l'étape s'allument dans la mise en
     place, ceux déjà utilisés sont cochés ;
  4. la vidéo à la fin, pour revoir les gestes (jamais lancée d'emblée), et bon appétit.

Deux fenêtres FIXES, mises à jour sur place (scène « recette » : rc-principal à droite, rc-ingredients à gauche à partir
de la mise en place) : rien ne se superpose ni ne se cache. Photos : TheMealDB (ingrédients détourés, plats), sinon
Wikipédia, sinon Wikimedia Commons ; chaque adresse est vérifiée (une vraie image) avant d'être affichée, sinon la
fenêtre montre un pictogramme, jamais un cadre blanc.

L'enchaînement suit le brief : Gaston commente la phase affichée ; quand il a fini de parler, le bureau lance la phase
suivante (consigne interne). Quelqu'un parle, l'orbe est cliquée, « attends » → pause ; « continue la recette » →
reprise ; « étape précédente », « répète », « va à l'étape 3 » se font à la voix (outil recette).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any
from urllib import parse, request

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

logger = logging.getLogger("jarvis.recette")
COULEUR = "#ffb35c"
_UA = "JarvisMaison/1.0 (assistant domestique, usage personnel)"

_R: dict[str, Any] = {"actif": False, "pause": False, "recette": None, "phases": [], "i": -1, "video": None,
                      "t": 0.0}


# ── photos (Wikimedia Commons) ───────────────────────────────────────────────────
def _verifier(url: str) -> bool:
    try:
        req = request.Request(url, method="HEAD", headers={"User-Agent": _UA})
        with request.urlopen(req, timeout=8) as r:
            return r.status == 200 and str(r.headers.get("Content-Type", "")).startswith("image/")
    except Exception:  # noqa: BLE001
        return False


def _plie(t: str) -> str:
    from jarvis_core.socle.util.texte import plier_ascii

    return plier_ascii(t or "")


def _racines(t: str) -> set[str]:
    """Mots significatifs, réduits à leurs 5 premières lettres (« épinards » ≈ « épinard », « tomates » ≈ « tomate »)."""
    vides = {"de", "du", "des", "la", "le", "les", "en", "au", "aux", "et", "frais", "fraiche", "fraiches", "with", "and", "the"}
    return {m[:5] for m in re.findall(r"[a-z]{3,}", _plie(t)) if m not in vides}


def _wikipedia(langue: str, recherche: str) -> str:
    """Image principale de l'article le plus proche, seulement si son titre reprend un mot de la recherche
    (« tomates concassées » ne doit pas donner la page d'un chef cuisinier)."""
    q = parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrlimit": 3, "gsrsearch": recherche,
                         "prop": "pageimages", "piprop": "thumbnail", "pithumbsize": 480, "redirects": 1})
    try:
        with request.urlopen(request.Request(f"https://{langue}.wikipedia.org/w/api.php?{q}", headers={"User-Agent": _UA}),
                             timeout=12) as r:
            pages = sorted(json.loads(r.read().decode()).get("query", {}).get("pages", {}).values(),
                           key=lambda p: p.get("index", 99))
    except Exception:  # noqa: BLE001
        return ""
    voulu = _racines(recherche)
    for p in pages:
        url = (p.get("thumbnail") or {}).get("source", "")
        if url and voulu & _racines(p.get("title", "")) and _verifier(url):
            return url
    return ""


def _commons(recherche: str) -> str:
    q = parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 8,
                         "gsrsearch": f"{recherche} filetype:bitmap", "prop": "imageinfo", "iiprop": "url|mime",
                         "iiurlwidth": 480})
    try:
        with request.urlopen(request.Request(f"https://commons.wikimedia.org/w/api.php?{q}", headers={"User-Agent": _UA}),
                             timeout=12) as r:
            pages = sorted(json.loads(r.read().decode()).get("query", {}).get("pages", {}).values(),
                           key=lambda p: p.get("index", 99))
    except Exception:  # noqa: BLE001
        return ""
    voulu = _racines(recherche)
    # Le titre du fichier doit contenir les mots cherchés (« chickpeas » ne doit pas donner des petits pois).
    pages.sort(key=lambda p: -len(voulu & _racines(p.get("title", ""))))
    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or ""
        if url and voulu & _racines(p.get("title", "")) and str(info.get("mime", "")).startswith("image/") and _verifier(url):
            return url
    return ""


_ILLUSTRATION = re.compile(r"k(?:%C3%B6|o)hler|medizinal|pflanzen|illustration|drawing|botanical|\.svg", re.I)


def _mealdb_ingredient(mots_cles: str) -> str:
    """Photo détourée d'un ingrédient chez TheMealDB (nom anglais : « Coconut Milk », « Chopped Tomatoes »)."""
    if not mots_cles:
        return ""
    nom = " ".join(w.capitalize() for w in mots_cles.split())
    url = f"https://www.themealdb.com/images/ingredients/{parse.quote(nom)}-Small.png"
    return url if _verifier(url) else ""


def _mealdb_plat(mots_cles: str) -> str:
    """Photo d'un plat de TheMealDB dont le nom reprend TOUS les mots significatifs cherchés."""
    voulu = _racines(mots_cles)
    if not voulu:
        return ""
    try:
        q = parse.urlencode({"s": mots_cles})
        with request.urlopen(request.Request(f"https://www.themealdb.com/api/json/v1/1/search.php?{q}",
                                             headers={"User-Agent": _UA}), timeout=12) as r:
            plats = json.loads(r.read().decode()).get("meals") or []
    except Exception:  # noqa: BLE001
        return ""
    for m in plats:
        url = str(m.get("strMealThumb") or "")
        if url and voulu <= _racines(m.get("strMeal", "")) and _verifier(url + "/preview"):
            return url + "/preview"
    return ""


def photo_plat(titre: str, mots_cles: str = "") -> str:
    """Le plat fini : TheMealDB, puis l'article Wikipédia (anglais avec les mots-clés, français avec le titre), Commons."""
    for essai in (lambda: _mealdb_plat(mots_cles), lambda: _wikipedia("en", mots_cles), lambda: _wikipedia("fr", titre),
                  lambda: _commons(mots_cles or titre)):
        if (url := essai()) and not _ILLUSTRATION.search(url):
            return url
    return ""


def photo(nom: str, mots_cles: str = "") -> str:
    """Adresse directe d'une photo vérifiée d'ingrédient : la photo détourée de TheMealDB (mots-clés anglais), sinon
    l'image principale de l'article Wikipédia (français avec le nom, puis anglais), sinon Wikimedia Commons ; jamais une
    planche botanique dessinée. « » si rien de sûr (pictogramme à l'écran)."""
    nom = re.sub(r"\s+", " ", (nom or "").strip())[:80]
    mots_cles = re.sub(r"\s+", " ", (mots_cles or "").strip())[:80]
    for essai in ((lambda: _mealdb_ingredient(mots_cles)) if mots_cles else None,
                  (lambda: _wikipedia("fr", nom)) if nom else None,
                  (lambda: _wikipedia("en", mots_cles)) if mots_cles else None,
                  (lambda: _commons(mots_cles or nom)) if (mots_cles or nom) else None):
        if essai and (url := essai()) and not _ILLUSTRATION.search(url):   # pas de planche botanique dessinée
            return url
    return ""


async def _photos(recette: dict[str, Any]) -> None:
    """Toutes les photos en parallèle : le plat, chaque ingrédient, chaque étape (si un mot-clé est donné)."""
    taches = [asyncio.to_thread(photo_plat, recette["titre"], recette.get("photo_plat") or "")]
    taches += [asyncio.to_thread(photo, i["nom"], i.get("photo") or "") for i in recette["ingredients"]]
    taches += [asyncio.to_thread(photo, "", e["photo"]) if e.get("photo") else asyncio.sleep(0, "") for e in recette["etapes"]]
    res = await asyncio.gather(*taches)
    recette["image_plat"] = res[0]
    n = len(recette["ingredients"])
    for ing, url in zip(recette["ingredients"], res[1:1 + n]):
        ing["image"] = url
    for et, url in zip(recette["etapes"], res[1 + n:]):
        et["image"] = url or ""


async def _video(requete: str) -> None:
    """La vidéo de la préparation, cherchée et mise en cache en fond (elle ne sert qu'à la fin)."""
    try:
        from jarvis_core.modules.bureau.mains.desktop_plus_tools import youtube_source

        _R["video"] = await youtube_source(requete)
    except Exception as exc:  # noqa: BLE001
        logger.info("recette · vidéo indisponible : %s", exc)
        _R["video"] = None


# ── scène ───────────────────────────────────────────────────────────────────────
def _afficher() -> None:
    from jarvis_core.socle.util import ui_hook

    r = _R["recette"]
    if r is None or not (0 <= _R["i"] < len(_R["phases"])):
        return
    genre, k = _R["phases"][_R["i"]]
    video = _R["video"] if genre == "video_fin" else None
    ui_hook.show("recette", phase=genre, etape=k, n_etapes=len(r["etapes"]), recette=r, video=video or None)


def _phases(r: dict[str, Any]) -> list[tuple[str, int]]:
    return [("accroche", -1), ("mise_en_place", -1), *[("etape", k) for k in range(len(r["etapes"]))], ("video_fin", -1)]


_ENTETE = ("[Consigne interne de la recette (tu es Gaston, le chef), phase {n}/{total} — ne la lis pas, ne dis pas "
           "« phase » ni « consigne ». La fenêtre de cette phase est à l'écran : commente ce qu'on y voit, en pédagogue, "
           "sans relire le texte mot pour mot ; ne pose pas de question, la suite s'enchaîne seule.] ")


def consigne(i: int) -> str:
    r = _R["recette"]
    genre, k = _R["phases"][i]
    total = len(_R["phases"])
    tete = _ENTETE.format(n=i + 1, total=total)
    if genre == "accroche":
        return tete + (f"Présente le plat « {r['titre']} » (sa photo est à l'écran) : d'où il vient, ce qui le rend bon, "
                       f"pour {r.get('portions') or '?'} personnes, {r.get('temps') or 'temps non précisé'}, difficulté "
                       f"{r.get('difficulte') or 'facile'}. Deux ou trois phrases gourmandes, sans lister les ingrédients.")
    if genre == "mise_en_place":
        noms = ", ".join(f"{i.get('quantite', '')} {i['nom']}".strip() for i in r["ingredients"])
        mat = ", ".join(r.get("materiel") or []) or "le matériel habituel"
        return tete + (f"La mise en place est à l'écran (photos des ingrédients avec leurs quantités) : {noms}. Matériel : "
                       f"{mat}. Explique ce qu'on sort et ce qu'on prépare AVANT d'allumer le feu (laver, éplucher, "
                       "découper, mesurer), en citant les ingrédients par groupes logiques, pas un par un. Trois ou "
                       "quatre phrases.")
    if genre == "etape":
        e = r["etapes"][k]
        ings = ", ".join(e.get("ingredients") or []) or "—"
        duree = f" Durée : {e['duree']}." if e.get("duree") else ""
        return tete + (f"Étape {k + 1} sur {len(r['etapes'])} à l'écran : « {e['texte']} ». Ingrédients de l'étape : "
                       f"{ings}.{duree} Explique-la : le geste exact, pourquoi on le fait, le repère pour savoir que c'est "
                       "bon (couleur, odeur, texture, bruit), et une astuce de chef. Deux à quatre phrases.")
    return tete + ("La vidéo de la préparation " + ("est lancée à l'écran" if _R["video"] else "n'a pas pu être chargée")
                   + " : dis en une phrase qu'on peut y revoir tous les gestes, résume la recette en une phrase, souhaite "
                   "bon appétit avec ton humour de chef, puis tais-toi.")


# ── enchaînement (appelé par le bureau, comme le brief) ─────────────────────────
def en_cours() -> bool:
    return bool(_R["actif"] and not _R["pause"])


def pause() -> None:
    if _R["actif"] and not _R["pause"]:
        _R["pause"] = True
        logger.info("recette · en pause (phase %d)", _R["i"] + 1)


def prochaine() -> str | None:
    """Phase suivante : la scène se met à jour, la consigne part au cerveau. None : c'est fini (ou en pause)."""
    if not en_cours():
        return None
    if _R["i"] + 1 >= len(_R["phases"]):
        _R["actif"] = False
        logger.info("recette · terminée")
        return None
    _R["i"] += 1
    _afficher()
    return consigne(_R["i"])


def _aller(i: int) -> str:
    _R["i"] = max(0, min(i, len(_R["phases"]) - 1))
    _R["pause"] = False
    _R["actif"] = True
    _afficher()
    return consigne(_R["i"])


def _norm_recette(a: dict[str, Any]) -> dict[str, Any] | str:
    titre = str(a.get("titre") or "").strip()
    ings = [i for i in (a.get("ingredients") or []) if isinstance(i, dict) and str(i.get("nom") or "").strip()]
    etapes = [e for e in (a.get("etapes") or []) if isinstance(e, dict) and str(e.get("texte") or "").strip()]
    if not titre or not ings or not etapes:
        return "il faut le titre, les ingrédients (nom, quantité) et les étapes (texte) de la recette"
    return {"titre": titre[:80], "portions": a.get("portions"), "temps": str(a.get("temps") or "")[:40],
            "difficulte": str(a.get("difficulte") or "")[:20], "photo_plat": str(a.get("photo_plat") or "")[:80],
            "ingredients": [{"nom": str(i["nom"])[:40], "quantite": str(i.get("quantite") or "")[:30],
                             "photo": str(i.get("photo") or "")[:60]} for i in ings[:16]],
            "materiel": [str(m)[:40] for m in (a.get("materiel") or [])][:10],
            "etapes": [{"texte": str(e["texte"])[:400], "duree": str(e.get("duree") or "")[:20],
                        "astuce": str(e.get("astuce") or "")[:200], "photo": str(e.get("photo") or "")[:60],
                        "ingredients": [str(x)[:40] for x in (e.get("ingredients") or [])][:10]} for e in etapes[:12]]}


@tool(
    "recette",
    "Gaston, le chef, présente une recette À L'ÉCRAN, méthodiquement : action presenter avec la recette COMPLÈTE "
    "(titre, portions, temps, difficulte, photo_plat = nom ANGLAIS du plat, ingredients = "
    "[{nom, quantite, photo = nom ANGLAIS simple de l'ingrédient : « Chickpeas », « Coconut Milk », « Olive Oil »}], materiel, etapes = [{texte, duree, astuce, ingredients = noms utilisés, "
    "photo = mot-clé anglais facultatif}], video = recherche YouTube de la préparation). Tout s'enchaîne ensuite seul "
    "dans le bon ordre : le plat, la mise en place (photos des ingrédients), chaque étape une à une, puis la vidéo ; "
    "tu commentes chaque phase quand on te la donne. N'utilise PAS display, youtube_play ni ambiance pour une "
    "recette. Pendant la recette : suivant, precedent, repeter, aller (`etape` numéro), reprendre (après une pause), "
    "arreter.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["presenter", "suivant", "precedent", "repeter", "aller", "reprendre", "arreter"]},
        "titre": {"type": "string"}, "portions": {"type": "integer"}, "temps": {"type": "string"},
        "difficulte": {"type": "string"}, "photo_plat": {"type": "string"}, "video": {"type": "string"},
        "ingredients": {"type": "array", "items": {"type": "object", "properties": {
            "nom": {"type": "string"}, "quantite": {"type": "string"}, "photo": {"type": "string"}}, "required": ["nom"]}},
        "materiel": {"type": "array", "items": {"type": "string"}},
        "etapes": {"type": "array", "items": {"type": "object", "properties": {
            "texte": {"type": "string"}, "duree": {"type": "string"}, "astuce": {"type": "string"},
            "photo": {"type": "string"}, "ingredients": {"type": "array", "items": {"type": "string"}}}, "required": ["texte"]}},
        "etape": {"type": "integer"}},
     "required": ["action"], "additionalProperties": False},
)
async def recette(a: dict[str, Any]) -> dict[str, Any]:
    action = a["action"]
    if action == "presenter":
        r = _norm_recette(a)
        if isinstance(r, str):
            return _text(r, error=True)
        await _photos(r)
        _R.update(actif=True, pause=False, recette=r, phases=_phases(r), i=0, video=None, t=time.time())
        if a.get("video"):
            asyncio.ensure_future(_video(str(a["video"])[:120]))
        _afficher()
        manquantes = sum(1 for i in r["ingredients"] if not i.get("image"))
        logger.info("recette · %s : %d ingrédients (%d sans photo), %d étapes", r["titre"], len(r["ingredients"]),
                    manquantes, len(r["etapes"]))
        return _text(consigne(0).replace(_ENTETE.format(n=1, total=len(_R["phases"])), "")
                     + " (La suite — mise en place, étapes, vidéo — s'enchaînera seule après ta réponse.)")
    if _R["recette"] is None:
        return _text("aucune recette en cours : action presenter d'abord", error=True)
    if action == "arreter":
        _R.update(actif=False, pause=False)
        from jarvis_core.socle.util import ui_hook

        for pid in ("rc-principal", "rc-ingredients"):
            ui_hook.show("ui_layout", op="fermer", id=pid)
        return _text("recette arrêtée, fenêtres fermées")
    if action == "reprendre":
        _R.update(actif=True, pause=False)
        return _text("la recette reprend : " + consigne(_R["i"]))
    if action == "repeter":
        return _text(_aller(_R["i"]))
    if action == "suivant":
        return _text(_aller(_R["i"] + 1))
    if action == "precedent":
        return _text(_aller(_R["i"] - 1))
    if action == "aller":
        k = int(a.get("etape") or 1)
        idx = next((i for i, (g, kk) in enumerate(_R["phases"]) if g == "etape" and kk == k - 1), None)
        return _text(_aller(idx) if idx is not None else f"il n'y a pas d'étape {k}", error=idx is None)
    return _text(f"action inconnue : {action}", error=True)


RECETTE_TOOLS = [recette]

__all__ = ["RECETTE_TOOLS", "consigne", "en_cours", "pause", "photo", "prochaine"]
