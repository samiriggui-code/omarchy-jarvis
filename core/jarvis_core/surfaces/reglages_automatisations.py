"""La rubrique Automatisations qui AGIT (17/11) : créer, modifier, mettre en pause, supprimer, lancer tout de suite ; et
« Lancer maintenant » d'un persona ou d'un expert. Servie par `reglages_http.py` (127.0.0.1:8772) : chaque écriture et
chaque lancement passe par son contrôle (connexion locale, hôte, origine de l'interface, jeton de session, JSON) et est
REFUSÉ quand l'appel est relayé depuis un appareil (`X-Jarvis-Tablette`) : lecture seule là-bas.

  GET  /automatisations/apercu?declencheur=…&n=3   les prochaines échéances d'un déclencheur (rien n'est écrit)
  GET  /evenements/connus                          les évènements du bus qu'un déclencheur `evenement:` peut suivre
  POST /automatisations                            {nom?, declencheur, action: {type, texte, persona?, expert?},
                                                    destination, actif?} → créée (fichier, historique, planificateur)
  POST /automatisations/<id>                       les champs à changer ; {"actif": false|true} seul : pause, reprise
  POST /automatisations/<id>/supprimer             supprimée (la page a demandé confirmation)
  POST /automatisations/<id>/lancer                faite tout de suite (une routine : sa mission, comme « lance-la »)
  POST /personas/<clé>/lancer                      {consigne, destination} : Jarvis incarne le persona pour la consigne
  POST /experts/<id>/lancer                        {consigne, destination} : la mission confiée à l'expert

Ce qui ne change pas : la garde. Un lancement depuis le PC a l'origine LOCAL (`garde.verdict_appel`) ; jamais une
action critique, jamais un accord du propriétaire contourné : si l'outil le demande, rien n'est fait et la page le dit
(un accord se donne à la voix). Une phrase part en mission de fond, en lecture seule, gardée comme toute mission ;
l'exécution planifiée garde l'origine PLANIFIE. Le texte de l'outil vocal `automatisations` ne change pas.
Le planificateur vit dans la boucle du Core : la page y passe (`ui_hook.call_soon`) pour le recharger et pour lancer ;
il prend une création ou une modification en compte sans redémarrage. Coupé (JARVIS_AUTOMATISATIONS) : l'automatisation
est enregistrée, la réponse dit qu'elle ne partira pas, et la page propose l'interrupteur.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import datetime as dt
import logging
import re
import secrets
from collections.abc import Callable, Coroutine
from typing import Any
from urllib.parse import parse_qs, urlsplit

logger = logging.getLogger("jarvis.reglages")


_ID = r"([A-Za-z0-9][A-Za-z0-9_.:@-]{0,99})"
_AUTO = re.compile(rf"^/automatisations/{_ID}$")
_AUTO_ACTION = re.compile(rf"^/automatisations/{_ID}/(lancer|supprimer)$")
_PERSONA_LANCER = re.compile(r"^/personas/([a-z0-9][a-z0-9-]{0,39})/lancer$")
_EXPERT_LANCER = re.compile(r"^/experts/([a-z0-9][a-z0-9-]{0,39})/lancer$")
DELAI_LANCER_S = 30.0
DELAI_CORE_S = 10.0
CHAMPS = frozenset({"nom", "declencheur", "action", "destination", "actif"})

# Les évènements que les modules publient sur le bus (`brain/evenements.py`) ; le type vide = tous ceux de la source.
# Libellés pour la page seulement (jamais lus par le modèle). S'y ajoutent ceux déjà vus sur le bus.
CATALOGUE: tuple[tuple[str, str, str], ...] = (
    ("reseau", "nouvel_appareil", "un nouvel appareil sur le réseau"),
    ("plex", "hors_ligne", "Plex ne répond plus"),
    ("plex", "de_retour", "Plex est de retour"),
    ("prodesk", "", "la santé du PC (température, disque, mémoire)"),
    ("ressources", "", "la veille des ressources (programmes lourds)"),
    ("memoire", "a_revoir", "une décision à revoir"),
    ("mission", "", "une mission change d'état"),
    ("mission", "limite_usage", "une mission bute sur la limite d'usage"),
    ("routine", "terminee", "une routine est finie"),
    ("routine", "echouee", "une routine a échoué"),
    ("routine", "reportee", "une routine n'a pas pu partir à l'heure"),
    ("cerveau", "limite_usage", "la limite d'usage du compte"),
    ("securite", "messagerie_inconnu", "un inconnu écrit sur une messagerie"),
    ("tablettes", "temps_ecran", "le temps d'écran des tablettes"),
    ("ameliorations", "rapport", "le rapport des améliorations"),
    ("mcp", "appel", "une session Claude utilise un outil de Jarvis"),
)


class CoreAbsent(RuntimeError):
    """Pas de boucle du Core branchée (`ui_hook.call_soon`) : Jarvis ne tourne pas dans ce processus."""


# ── Passer dans la boucle du Core ────────────────────────────────────────────────────────────────────────────────────
_taches: set[asyncio.Future[Any]] = set()


def dans_le_core[T](fabrique: Callable[[], Coroutine[Any, Any, T]], delai: float) -> T:
    """Fait `fabrique()` dans la boucle du Core et attend son résultat (le serveur des Paramètres est dans un fil à
    part). Lève CoreAbsent sans boucle, TimeoutError au-delà du délai (la tâche continue dans le Core)."""
    from jarvis_core.socle.util import ui_hook

    appeler = ui_hook.call_soon
    if appeler is None:
        raise CoreAbsent
    fut: concurrent.futures.Future[T] = concurrent.futures.Future()

    def fini(t: asyncio.Future[T]) -> None:
        _taches.discard(t)
        if fut.done():
            return
        if t.cancelled():
            fut.cancel()
        elif (e := t.exception()) is not None:
            fut.set_exception(e)
        else:
            fut.set_result(t.result())

    def partir() -> None:
        try:
            t = asyncio.ensure_future(fabrique())
        except Exception as exc:  # noqa: BLE001 — rendu à l'appelant, qui le journalise
            fut.set_exception(exc)
            return
        _taches.add(t)
        t.add_done_callback(fini)

    appeler(partir)
    return fut.result(timeout=delai)


def _dans_le_core_ou_ici[T](fabrique: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """Une écriture qui touche au planificateur : dans le Core s'il tourne, sinon ici (pas de planificateur à recharger)."""
    try:
        return dans_le_core(fabrique, DELAI_CORE_S)
    except CoreAbsent:
        return asyncio.run(fabrique())


def _recharger() -> None:
    from jarvis_core.automatisation import planificateur

    async def recharger() -> list[str]:
        return planificateur.recharger()

    _dans_le_core_ou_ici(recharger)


# ── Lectures ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def apercu(chemin_complet: str) -> tuple[int, dict[str, Any]]:
    """Les prochaines échéances d'un déclencheur, sans rien écrire. 400 avec la raison s'il est invalide."""
    from jarvis_core.automatisation import declencheurs as D

    q = parse_qs(urlsplit(chemin_complet).query)
    chaine = (q.get("declencheur") or [""])[0]
    try:
        n = max(1, min(10, int((q.get("n") or ["3"])[0])))
    except ValueError:
        n = 3
    try:
        d = D.analyser(chaine)
        prochaines = D.prochaines(d.texte, n)
    except D.DeclencheurInvalide as exc:
        return 400, {"erreur": str(exc)}
    return 200, {
        "declencheur": d.texte,
        "quand": D.decrire(d.texte),
        "evenement": d.sorte == D.EVENEMENT,
        "prochaines": [p.isoformat(timespec="minutes") for p in prochaines],
    }


def evenements_connus() -> dict[str, Any]:
    """Le catalogue, plus les (source, type) déjà vus sur le bus ; jamais ceux des automatisations elles-mêmes."""
    from jarvis_core.automatisation import declencheurs as D
    from jarvis_core.brain import evenements

    vus: dict[tuple[str, str], str] = {(s, t): lib for s, t, lib in CATALOGUE}
    try:
        recents = evenements.historique(200)
    except Exception:  # le catalogue suffit
        logger.debug("évènements récents illisibles", exc_info=True)
        recents = []
    for ev in recents:
        cle = (str(ev.source), str(ev.type))
        if cle not in vus and ev.source != D.SOURCE_PROPRE:
            vus[cle] = "vu récemment sur le bus"
    sortie = []
    for (source, type_), libelle in vus.items():
        chaine = f"{D.EVENEMENT}:{source}" + (f"/{type_}" if type_ else "")
        try:
            D.analyser(chaine)
        except D.DeclencheurInvalide:
            continue  # un type accentué (« terminée ») ne s'écrit pas dans un déclencheur
        sortie.append({"declencheur": chaine, "source": source, "type": type_, "libelle": libelle})
    return {"evenements": sortie}


def lire(chemin: str, chemin_complet: str) -> tuple[int, dict[str, Any]] | None:
    if chemin == "/automatisations/apercu":
        return apercu(chemin_complet)
    if chemin == "/evenements/connus":
        return 200, evenements_connus()
    return None


# ── Les règles de la page ────────────────────────────────────────────────────────────────────────────────────────────
def _reglage(id_: str) -> bool:
    from jarvis_core.socle.config import config

    try:
        return bool(config.get(id_))
    except Exception:  # noqa: BLE001 — un réglage illisible : « non »
        return False


def refus_expert(eid: str) -> str:
    """« » si l'expert peut recevoir une mission ; sinon la raison, claire."""
    from jarvis_core.agents import chargeur
    from jarvis_core.socle.config import config

    e = chargeur.charger().experts.get(eid)
    if e is None:
        return f"expert inconnu « {eid} »"
    if not _reglage("cerveau.experts"):
        return "les experts sont coupés : allumez-les d'abord (Pilotage › Experts, interrupteur général)"
    if not config.expert_actif(eid):
        return f"l'expert {e.nom} est coupé (son interrupteur, rubrique Experts)"
    return ""


def etat_planificateur() -> str:
    """« » si le planificateur tourne ; sinon ce qu'il faut savoir (la page propose l'interrupteur)."""
    from jarvis_core.automatisation import planificateur

    if planificateur.en_marche():
        return ""
    if not _reglage("veilleur.automatisations"):
        return "le planificateur est coupé : elle est enregistrée mais ne partira pas tant qu'il est éteint"
    return "le planificateur partira au prochain démarrage de Jarvis : elle partira à partir de là"


def _ligne(a: Any) -> dict[str, Any]:
    from jarvis_core.agents import chargeur

    from .reglages_lecture import ligne_automatisation

    return ligne_automatisation(a, {e.id: e.nom for e in chargeur.charger().experts.values()})


def _saisie(corps: dict[str, Any], base: Any = None) -> Any:
    """L'automatisation décrite par la page (création, ou modification de `base`), validée. Lève AutomatisationInvalide."""
    from jarvis_core.automatisation import modele as Mo

    if inconnus := set(corps) - CHAMPS:
        raise Mo.AutomatisationInvalide(f"champ inconnu : {', '.join(sorted(inconnus))}")
    if base is None:
        a = Mo.Automatisation(id=Mo.nouvel_id(), declencheur="", action=Mo.Action(Mo.PHRASE))
    else:
        a = Mo.Automatisation.depuis(base.en_dict())
    for cle in ("declencheur", "nom", "destination"):
        if cle in corps and not isinstance(corps[cle], str):
            raise Mo.AutomatisationInvalide(f"{cle} : du texte attendu")
    if "declencheur" in corps:
        a.declencheur = corps["declencheur"].strip()
    if "nom" in corps:
        a.nom = " ".join(corps["nom"].split())
    if "destination" in corps:
        a.destination = corps["destination"]
    if "actif" in corps:
        if not isinstance(corps["actif"], bool):
            raise Mo.AutomatisationInvalide("actif : true ou false")
        a.actif = corps["actif"]
    if "action" in corps:
        if not isinstance(corps["action"], dict):
            raise Mo.AutomatisationInvalide("action : un objet {type, texte, persona?, expert?}")
        a.action = Mo.Action.depuis(corps["action"])
        if a.action.expert and (refus := refus_expert(a.action.expert)):
            raise Mo.AutomatisationInvalide(refus)
    Mo.valider(a)
    return a


# ── Écritures ────────────────────────────────────────────────────────────────────────────────────────────────────────
def creer(corps: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    from jarvis_core.automatisation import declencheurs as D
    from jarvis_core.automatisation import modele as Mo

    try:
        a = _saisie(corps)
    except Mo.AutomatisationInvalide as exc:
        return 400, {"erreur": str(exc)}
    resume = f"{D.decrire(a.declencheur)}, {a.action.resume()}, résultat : {a.destination}"
    with Mo.VERROU:
        tout = Mo.charger()
        tout[a.id] = a
        Mo.sauver(tout)
    Mo.noter(a.id, "créée", resume, origine="local")
    _recharger()
    etat = etat_planificateur()
    message = f"automatisation créée : {resume}" + (f" ({etat})" if etat else "")
    return 200, {"message": message, "planificateur": etat, "automatisation": _ligne(a)}


def _rangee(aid: str) -> Any:
    from jarvis_core.automatisation import modele as Mo

    return Mo.charger().get(aid)


def modifier(aid: str, corps: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    from jarvis_core.automatisation import declencheurs as D
    from jarvis_core.automatisation import modele as Mo

    base = _rangee(aid)
    if base is None:
        return 404, {"erreur": _introuvable(aid)}
    if set(corps) == {"actif"}:
        if not isinstance(corps["actif"], bool):
            return 400, {"erreur": "actif : true ou false"}
        from jarvis_core.automatisation import sources

        voulu = corps["actif"]
        ok, detail = _dans_le_core_ou_ici(lambda: sources.basculer(base, voulu))
        if not ok:
            return 400, {"erreur": detail}
        a = _rangee(aid) or base
        return 200, {"message": f"« {a.libelle()} » {'reprise' if voulu else 'en pause'}", "automatisation": _ligne(a)}
    try:
        a = _saisie(corps, base)
    except Mo.AutomatisationInvalide as exc:
        return 400, {"erreur": str(exc)}
    resume = f"{D.decrire(a.declencheur)}, {a.action.resume()}, résultat : {a.destination}"
    with Mo.VERROU:
        tout = Mo.charger()
        if aid not in tout:
            return 404, {"erreur": "automatisation introuvable"}
        tout[aid] = a
        Mo.sauver(tout)
    Mo.noter(aid, "modifiée", resume, origine="local")
    _recharger()
    etat = etat_planificateur()
    message = f"« {a.libelle()} » modifiée : {resume}" + (f" ({etat})" if etat else "")
    return 200, {"message": message, "planificateur": etat, "automatisation": _ligne(a)}


def supprimer(aid: str) -> tuple[int, dict[str, Any]]:
    from jarvis_core.automatisation import sources

    a = _rangee(aid)
    if a is None:
        return 404, {"erreur": _introuvable(aid)}
    ok, detail = _dans_le_core_ou_ici(lambda: sources.supprimer(a))
    return (200, {"message": f"« {a.libelle()} » supprimée"}) if ok else (400, {"erreur": detail})


def _introuvable(aid: str) -> str:
    from jarvis_core.brain import routines

    if aid in routines.charger():
        return "une routine se lance seulement ici ; son horaire, sa pause ou sa suppression se demandent à Jarvis"
    return "automatisation introuvable (un rappel ou un minuteur se lit seulement)"


# ── Lancements ───────────────────────────────────────────────────────────────────────────────────────────────────────
_LIBELLES = {
    "voix": "à voix haute",
    "notification": "en notification",
    "ecran": "à l'écran",
    "aucune": "à l'historique",
}


def _reponse_lancement(issue: str, detail: str, destination: str) -> tuple[int, dict[str, Any]]:
    from jarvis_core.automatisation import modele as Mo

    tete = next((ligne.strip() for ligne in str(detail or "").splitlines() if ligne.strip()), "")
    if issue == Mo.LANCEE:
        rendu = _LIBELLES.get(destination, destination)
        return 200, {"issue": issue, "ok": True, "message": f"lancée : le résultat arrivera {rendu}", "mission": detail}
    if issue == Mo.TERMINEE:
        return 200, {"issue": issue, "ok": True, "message": f"faite : {tete or 'sans réponse'}"}
    if issue == Mo.REFUSEE:
        return 409, {"issue": issue, "ok": False, "erreur": f"refusée : {tete or 'par la garde'}"}
    return 409, {"issue": issue, "ok": False, "erreur": f"{issue} : {tete or 'sans détail'}"}


def _lancer(
    fabrique: Callable[[], Coroutine[Any, Any, tuple[str, str]]], destination: str
) -> tuple[int, dict[str, Any]]:
    try:
        issue, detail = dans_le_core(fabrique, DELAI_LANCER_S)
    except CoreAbsent:
        return 503, {"erreur": "Jarvis ne tourne pas : rien ne peut partir maintenant"}
    except TimeoutError:
        return 202, {"ok": True, "message": "lancée ; le résultat arrivera à sa destination"}
    return _reponse_lancement(issue, detail, destination)


def lancer(aid: str) -> tuple[int, dict[str, Any]]:
    """Une automatisation (origine LOCAL), ou une routine (sa mission, comme « lance-la maintenant »)."""
    from jarvis_core.automatisation import execution
    from jarvis_core.automatisation import modele as Mo
    from jarvis_core.brain import routines
    from jarvis_core.socle.securite import garde

    a = _rangee(aid)
    if a is not None:
        return _lancer(lambda: execution.executer(a, manuel=True, origine=garde.LOCAL), a.destination)
    if aid in routines.charger():
        return _lancer(lambda: routines.declencher(aid, manuel=True), Mo.VOIX)  # mêmes issues (« lancée »…)
    return 404, {
        "erreur": "introuvable (un rappel ou un minuteur part seul à son heure : il ne se lance pas à la main)"
    }


def _consigne(corps: dict[str, Any]) -> tuple[str, str]:
    """(consigne, destination) d'un « lancer maintenant », vérifiées. Lève AutomatisationInvalide."""
    from jarvis_core.automatisation import modele as Mo

    consigne, destination = corps.get("consigne"), corps.get("destination", Mo.VOIX)
    if not isinstance(consigne, str) or not consigne.strip():
        raise Mo.AutomatisationInvalide("il faut une consigne")
    if destination not in Mo.DESTINATIONS:
        raise Mo.AutomatisationInvalide(f"destination : {', '.join(Mo.DESTINATIONS)}")
    return " ".join(consigne.split()), str(destination)


def _ponctuelle(nom: str, action: Any, destination: str) -> Any:
    from jarvis_core.automatisation import modele as Mo

    maintenant = dt.datetime.now().replace(second=0, microsecond=0).isoformat(timespec="minutes")
    a = Mo.Automatisation(
        id=f"manuel-{secrets.token_hex(3)}",
        declencheur=f"date:{maintenant}",
        action=action,
        destination=destination,
        nom=f"{nom} · maintenant"[: Mo.NOM_MAX],
    )
    Mo.valider(a)
    return a


def lancer_persona(cle: str, corps: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    from jarvis_core.automatisation import execution
    from jarvis_core.automatisation import modele as Mo
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.socle.securite import garde

    tous = P.personas(tous=True)
    if cle not in tous:
        return 404, {"erreur": "persona inconnu"}
    if cle not in P.personas():
        return 409, {"erreur": "ce persona est coupé : rallumez-le d'abord (son interrupteur)"}
    try:
        consigne, destination = _consigne(corps)
        nom = str(tous[cle].get("name") or cle).split(",")[0]
        a = _ponctuelle(nom, Mo.Action(Mo.PHRASE, texte=consigne, persona=cle), destination)
    except Mo.AutomatisationInvalide as exc:
        return 400, {"erreur": str(exc)}
    return _lancer(lambda: execution.lancer_ponctuelle(a, garde.LOCAL), destination)


def lancer_expert(eid: str, corps: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    from jarvis_core.agents import chargeur
    from jarvis_core.automatisation import execution
    from jarvis_core.automatisation import modele as Mo
    from jarvis_core.socle.securite import garde

    e = chargeur.charger().experts.get(eid)
    if e is None:
        return 404, {"erreur": "expert inconnu"}
    if refus := refus_expert(eid):
        return 409, {"erreur": refus}
    try:
        consigne, destination = _consigne(corps)
        a = _ponctuelle(e.nom, Mo.Action(Mo.PHRASE, texte=consigne, expert=eid), destination)
    except Mo.AutomatisationInvalide as exc:
        return 400, {"erreur": str(exc)}
    return _lancer(lambda: execution.lancer_ponctuelle(a, garde.LOCAL), destination)


# ── L'aiguillage (appelé par reglages_http.py, APRÈS son contrôle d'écriture) ────────────────────────────────────────
def ecrire(chemin: str, corps: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
    """(code, corps) d'une écriture ou d'un lancement de ce fichier, ou None si le chemin n'est pas d'ici."""
    if chemin == "/automatisations":
        return creer(corps)
    if m := _AUTO_ACTION.match(chemin):
        return lancer(m.group(1)) if m.group(2) == "lancer" else supprimer(m.group(1))
    if m := _PERSONA_LANCER.match(chemin):
        return lancer_persona(m.group(1), corps)
    if m := _EXPERT_LANCER.match(chemin):
        return lancer_expert(m.group(1), corps)
    if (m := _AUTO.match(chemin)) and m.group(1) not in ("apercu",):
        return modifier(m.group(1), corps)
    return None
