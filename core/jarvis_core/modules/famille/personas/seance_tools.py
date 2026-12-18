"""Victoria, la coach, mène une séance de sport guidée à l'écran (13/10, fiche `core/data/personas/coach/`).

Même patron que la recette de Gaston (`recette_tools.py`) :

  1. la présentation : la séance du jour (durée estimée, nombre d'exercices) ;
  2. l'échauffement, exercice par exercice ;
  3. le corps de séance : chaque exercice, série par série, avec un repos entre les séries ;
  4. le retour au calme ;
  5. la fin : le ressenti de 1 à 10, retenu dans la mémoire de la personne.

Chaque étape a un MINUTEUR : la durée de l'exercice (gainage, repos, étirement), ou, pour un exercice compté, une
estimation (3 s par répétition). Victoria commente l'étape ; quand elle a fini de parler, le bureau démarre le minuteur
(`armer`), et quand il est écoulé, le bureau lance l'étape suivante (`prochaine`), comme la recette enchaîne ses phases.
« Fini » passe tout de suite à la suite (suivant). Quelqu'un parle, l'orbe est cliquée, « pause » → pause : le
minuteur se fige et repart de là où il en était à la reprise.

Affichage : la scène `display` existante (aucun composant nouveau), quatre fenêtres aux titres FIXES, donc mises à jour
sur place : l'exercice en cours, le minuteur, le programme (étapes faites cochées), l'avancement de la séance.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

logger = logging.getLogger("jarvis.seance")
COULEUR = "#ff7a45"
S_PAR_REPETITION = 3            # estimation du minuteur d'un exercice compté
_MIN_COMPTE_S = 20

horloge: Callable[[], float] = time.monotonic     # remplacée par les tests

_S: dict[str, Any] = {"actif": False, "pause": False, "seance": None, "etapes": [], "i": -1,
                      "arme": False, "fin": None, "restant": None, "t": 0.0}

# Titres FIXES : l'identifiant d'une fenêtre display est « dp-<rang>-<type>-<titre> » (Scenes.tsx), donc des titres
# stables = les mêmes fenêtres mises à jour à chaque étape, et fermées à l'arrêt.
_FENETRES = [("stats", "Exercice en cours"), ("gauge", "Minuteur"), ("list", "Programme"), ("progress", "Séance")]


def _ids() -> list[str]:
    return [f"dp-{i}-{t}-{titre[:20]}" for i, (t, titre) in enumerate(_FENETRES)]


# ── la séance ───────────────────────────────────────────────────────────────────
def _exo(e: Any) -> dict[str, Any] | None:
    if not isinstance(e, dict) or not str(e.get("nom") or "").strip():
        return None
    def entier(k: str, hi: int) -> int:
        try:
            return max(0, min(int(e.get(k) or 0), hi))
        except (TypeError, ValueError):
            return 0
    return {"nom": str(e["nom"]).strip()[:60], "repetitions": entier("repetitions", 200), "duree_s": entier("duree_s", 1800),
            "series": max(1, entier("series", 10)), "repos_s": entier("repos_s", 600),
            "consigne": str(e.get("consigne") or "").strip()[:200]}


def _norm(a: dict[str, Any]) -> dict[str, Any] | str:
    blocs = {k: [x for x in map(_exo, a.get(k) or []) if x][:12] for k in ("echauffement", "exercices", "retour_au_calme")}
    if not blocs["exercices"]:
        return "il faut au moins un exercice (nom, et repetitions ou duree_s)"
    if not blocs["echauffement"]:
        return "il faut un échauffement : on ne commence jamais une séance à froid"
    for e in (*blocs["echauffement"], *blocs["exercices"], *blocs["retour_au_calme"]):
        if not e["repetitions"] and not e["duree_s"]:
            return f"« {e['nom']} » : donne repetitions ou duree_s"
    return {"titre": str(a.get("titre") or "Séance du jour").strip()[:80], "semaine": a.get("semaine"),
            "niveau": str(a.get("niveau") or "").strip()[:30], **blocs}


def duree_exo(e: dict[str, Any]) -> int:
    """Secondes du minuteur d'un exercice : sa durée, sinon 3 s par répétition (20 s au moins)."""
    return e["duree_s"] or max(_MIN_COMPTE_S, e["repetitions"] * S_PAR_REPETITION)


def _etapes(s: dict[str, Any]) -> list[dict[str, Any]]:
    """La séance à plat, une étape par minuteur."""
    out: list[dict[str, Any]] = [{"genre": "intro", "duree": 0}]
    for k, e in enumerate(s["echauffement"]):
        out.append({"genre": "echauffement", "k": k, "exo": e, "duree": duree_exo(e)})
    for k, e in enumerate(s["exercices"]):
        for serie in range(1, e["series"] + 1):
            out.append({"genre": "exercice", "k": k, "serie": serie, "exo": e, "duree": duree_exo(e)})
            if e["repos_s"] and (serie < e["series"] or k + 1 < len(s["exercices"])):
                out.append({"genre": "repos", "k": k, "serie": serie, "exo": e, "duree": e["repos_s"]})
    for k, e in enumerate(s["retour_au_calme"]):
        out.append({"genre": "calme", "k": k, "exo": e, "duree": duree_exo(e)})
    out.append({"genre": "fin", "duree": 0})
    return out


def _quoi(e: dict[str, Any]) -> str:
    return f"{e['repetitions']} répétitions" if e["repetitions"] and not e["duree_s"] else f"{e['duree_s']} secondes"


def _libelle(et: dict[str, Any]) -> str:
    g = et["genre"]
    if g == "intro":
        return "Présentation"
    if g == "fin":
        return "Bilan"
    e = et["exo"]
    if g == "repos":
        return f"Repos · {et['duree']} s"
    serie = f" · série {et['serie']}/{e['series']}" if g == "exercice" and e["series"] > 1 else ""
    return f"{e['nom']}{serie} · {_quoi(e)}"


# ── minuteur de l'étape (piloté par le bureau) ──────────────────────────────────
def reste() -> float | None:
    """Secondes avant la fin du minuteur de l'étape ; None s'il n'est pas lancé (ou en pause)."""
    if _S["fin"] is None:
        return None
    return max(0.0, _S["fin"] - horloge())


def armer() -> float | None:
    """Victoria a fini de commenter l'étape : son minuteur démarre (ou repart d'où il s'était figé). Renvoie le délai
    avant l'étape suivante (0 : tout de suite), None si la séance ne tourne pas (finie, en pause)."""
    if not en_cours():
        return None
    _S["arme"] = True
    if _S["fin"] is None:
        duree = _S["restant"] if _S["restant"] is not None else _S["etapes"][_S["i"]]["duree"]
        _S["restant"] = None
        _S["fin"] = horloge() + duree
        if duree:
            logger.info("séance · minuteur %d s (étape %d)", duree, _S["i"] + 1)
            _afficher()
    return reste()


def en_cours() -> bool:
    return bool(_S["actif"] and not _S["pause"])


def pause() -> None:
    """Pause (on lui parle, orbe, « pause ») : le minuteur se fige."""
    if _S["actif"] and not _S["pause"]:
        _S["pause"] = True
        if _S["fin"] is not None:
            _S["restant"] = reste()
            _S["fin"] = None
        _S["arme"] = False
        logger.info("séance · en pause (étape %d)", _S["i"] + 1)
        _afficher()


def prochaine() -> str | None:
    """L'étape suivante, si celle-ci est allée au bout (commentée et minuteur écoulé) : la scène se met à jour et la
    consigne part au cerveau. None : pas encore, en pause, ou c'est fini."""
    if not en_cours() or not _S["arme"] or (reste() or 0.0) > 0.25:
        return None
    if _S["i"] + 1 >= len(_S["etapes"]):
        _S.update(actif=False, arme=False, fin=None)
        logger.info("séance · terminée")
        return None
    return _aller(_S["i"] + 1)


def _aller(i: int) -> str:
    _S.update(i=max(0, min(i, len(_S["etapes"]) - 1)), pause=False, actif=True, arme=False, fin=None, restant=None)
    _afficher()
    return consigne(_S["i"])


# ── ce qui est dit et montré ────────────────────────────────────────────────────
_ENTETE = ("[Consigne interne de la séance (tu es Victoria, la coach), étape {n}/{total} — ne la lis pas, ne dis pas "
           "« étape {n} » ni « consigne ». L'écran montre l'exercice et le minuteur ; le minuteur démarre quand tu as fini "
           "de parler et l'étape suivante viendra seule : ne pose pas de question, sauf au bilan.] ")


def consigne(i: int) -> str:
    s, et = _S["seance"], _S["etapes"][i]
    tete, g = _ENTETE.format(n=i + 1, total=len(_S["etapes"])), et["genre"]
    if g == "intro":
        n = len(s["exercices"])
        minutes = max(1, round(sum(x["duree"] for x in _S["etapes"]) / 60))
        sem = f" (semaine {s['semaine']} du programme)" if s.get("semaine") else ""
        return tete + (f"Présente la séance « {s['titre']} »{sem} : environ {minutes} minutes, {n} exercice(s), "
                       "échauffement d'abord et retour au calme à la fin. Rappelle : de l'eau à portée de main, et si "
                       "quelque chose fait mal, on s'arrête. Deux ou trois phrases énergiques.")
    if g == "fin":
        return tete.replace("ne pose pas de question, sauf au bilan", "pose UNE question") + (
            "La séance est finie : félicite sincèrement, résume en une phrase ce qui a été fait, puis demande le ressenti "
            "de 1 à 10. Quand on te répond, retiens-le avec people remember (avec la séance faite), puis propose la "
            "prochaine séance.")
    e = et["exo"]
    if g == "repos":
        suite = _S["etapes"][i + 1] if i + 1 < len(_S["etapes"]) else None
        apres = f" Ensuite : {_libelle(suite)}." if suite and suite.get("exo") else ""
        return tete + f"Repos de {et['duree']} secondes : on respire, on boit une gorgée.{apres} Une ou deux phrases, calmes."
    quand = {"echauffement": "Échauffement", "exercice": "Exercice", "calme": "Retour au calme"}[g]
    serie = f", série {et['serie']} sur {e['series']}" if g == "exercice" and e["series"] > 1 else ""
    compte = (" C'est un exercice compté : dis qu'on peut dire « fini » dès que les répétitions sont faites."
              if e["repetitions"] and not e["duree_s"] else "")
    detail = f" Consigne : {e['consigne']}." if e["consigne"] else ""
    return tete + (f"{quand} : « {e['nom']} », {_quoi(e)}{serie}.{detail}{compte} Explique le geste sûr (posture, "
                   "respiration, l'erreur à éviter) et encourage. Deux à quatre phrases.")


def _afficher() -> None:
    from jarvis_core.socle.util import ui_hook

    s = _S["seance"]
    if s is None or not (0 <= _S["i"] < len(_S["etapes"])):
        return
    et, total = _S["etapes"][_S["i"]], len(_S["etapes"])
    e = et.get("exo")
    if e and et["genre"] != "repos":
        chiffres = [{"label": e["nom"], "value": e["repetitions"] if e["repetitions"] and not e["duree_s"] else e["duree_s"],
                     "unit": "répétitions" if e["repetitions"] and not e["duree_s"] else "s"}]
        if et["genre"] == "exercice" and e["series"] > 1:
            chiffres.append({"label": "série", "value": f"{et['serie']}/{e['series']}"})
    elif et["genre"] == "repos":
        chiffres = [{"label": "repos", "value": et["duree"], "unit": "s"}]
    else:
        chiffres = [{"label": s["titre"], "value": len(s["exercices"]), "unit": "exercices"}]
    restant = reste() if _S["fin"] is not None else _S["restant"] if _S["restant"] is not None else et["duree"]
    etat = "en pause" if _S["pause"] else "en cours" if _S["fin"] is not None else "prêt"
    programme = [{"label": _libelle(x), "done": k < _S["i"]} for k, x in enumerate(_S["etapes"])
                 if x["genre"] not in ("intro", "fin", "repos")]
    titres = dict((t, titre) for t, titre in _FENETRES)
    panels = [
        {"type": "stats", "title": titres["stats"], "subtitle": _libelle(et), "zone": "R", "color": COULEUR, "items": chiffres},
        {"type": "gauge", "title": titres["gauge"], "subtitle": etat, "zone": "R", "color": COULEUR,
         "value": round(restant or 0), "max": max(1, et["duree"]), "unit": "s", "label": etat},
        {"type": "list", "title": titres["list"], "subtitle": s["titre"], "zone": "L", "items": programme},
        {"type": "progress", "title": titres["progress"], "zone": "B",
         "items": [{"label": f"étape {_S['i'] + 1} sur {total}", "value": round(100 * _S["i"] / max(1, total - 1))}]},
    ]
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    ui_hook.show("display", title=f"Séance · {s['titre']}", subtitle="Victoria, la coach", mode="replace", panels=panels)


_EXO = {"type": "object", "properties": {
    "nom": {"type": "string"}, "repetitions": {"type": "integer"}, "duree_s": {"type": "integer"},
    "series": {"type": "integer"}, "repos_s": {"type": "integer"}, "consigne": {"type": "string"}}, "required": ["nom"]}


@tool(
    "seance",
    "Victoria, la coach, MÈNE une séance de sport guidée À L'ÉCRAN : action presenter avec la séance COMPLÈTE (titre, "
    "semaine 1 à 4 du programme, niveau, echauffement = [{nom, duree_s ou repetitions}], exercices = [{nom, "
    "repetitions OU duree_s, series, repos_s, consigne}], retour_au_calme = [{nom, duree_s}]). Ensuite tout s'enchaîne "
    "seul : chaque étape s'affiche avec son minuteur, tu la commentes quand on te la donne, et la suivante arrive quand "
    "le minuteur est écoulé. Pendant la séance, à la voix : suivant (« fini », « c'est fait »), precedent, repeter, "
    "pause (« attends »), reprendre (« on reprend »), arreter (« stop », et TOUJOURS en cas de douleur : puis "
    "conseille de voir un médecin). N'utilise PAS display ni ambiance pour une séance.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["presenter", "suivant", "precedent", "repeter", "pause", "reprendre", "arreter"]},
        "titre": {"type": "string"}, "semaine": {"type": "integer"}, "niveau": {"type": "string"},
        "echauffement": {"type": "array", "items": _EXO}, "exercices": {"type": "array", "items": _EXO},
        "retour_au_calme": {"type": "array", "items": _EXO}},
     "required": ["action"], "additionalProperties": False},
)
async def seance(a: dict[str, Any]) -> dict[str, Any]:
    action = a["action"]
    if action == "presenter":
        s = _norm(a)
        if isinstance(s, str):
            return _text(s, error=True)
        _S.update(seance=s, etapes=_etapes(s), t=time.time())
        logger.info("séance · %s : %d exercices, %d étapes", s["titre"], len(s["exercices"]), len(_S["etapes"]))
        texte = _aller(0)
        return _text(texte.replace(_ENTETE.format(n=1, total=len(_S["etapes"])), "")
                     + " (Les étapes — échauffement, exercices, repos, retour au calme — s'enchaîneront seules après ta réponse.)")
    if _S["seance"] is None:
        return _text("aucune séance en cours : action presenter d'abord", error=True)
    if action == "arreter":
        fait = sum(1 for x in _S["etapes"][:_S["i"]] if x["genre"] in ("echauffement", "exercice", "calme"))
        _S.update(actif=False, pause=False, arme=False, fin=None, restant=None)
        from jarvis_core.socle.util import ui_hook

        for pid in _ids():
            ui_hook.show("ui_layout", op="fermer", id=pid)
        return _text(f"séance arrêtée ({fait} exercice(s) faits), fenêtres fermées. S'il y a une douleur : pas de "
                     "reprise aujourd'hui, et conseille de voir un médecin.")
    if action == "pause":
        pause()
        return _text("séance en pause, minuteur figé : dis-le en une phrase et attends « on reprend »")
    if action == "reprendre":
        if not _S["actif"]:
            return _text("la séance est finie ou arrêtée : propose-en une nouvelle (presenter)", error=True)
        _S["pause"] = False
        _afficher()
        return _text("la séance reprend (le minuteur repart quand tu as fini de parler) : " + consigne(_S["i"]))
    if action == "repeter":
        return _text(_aller(_S["i"]))
    if action == "suivant":
        if _S["i"] + 1 >= len(_S["etapes"]):
            _S.update(actif=False)
            return _text("c'était la dernière étape : la séance est finie", error=False)
        return _text(_aller(_S["i"] + 1))
    if action == "precedent":
        return _text(_aller(_S["i"] - 1))
    return _text(f"action inconnue : {action}", error=True)


SEANCE_TOOLS = [seance]

__all__ = ["SEANCE_TOOLS", "armer", "consigne", "duree_exo", "en_cours", "pause", "prochaine", "reste"]
