"""Faire une automatisation, et rendre son résultat là où elle l'a demandé (étape 8B).

1. le crochet avant exécution des routines (`routines.avant_execution` : présentation, tournage, appel, veille,
   conversation) : on attend au plus JARVIS_ROUTINES_ATTENTE_S, puis l'automatisation est notée « reportée » ;
2. l'action :
     - « outil » : LA GARDE d'abord (`garde.verdict_appel`, origine PLANIFIE : lecture hors scène et actions sans
       effet seulement ; jamais critique, jamais d'accord du propriétaire puisqu'il n'est pas là pour le donner), puis
       l'outil du registre, enveloppé comme pour le cerveau (`garde_module` : module coupé = refus) ;
     - « phrase » : une MISSION en lecture seule (`brain/missions.py`, origine « automatisation:<id> », même garde
       PLANIFIE par son crochet), avec la consigne des routines (`routines.consigne`, texte déjà lu par le modèle),
       précédée de celle de l'expert s'il y en a un (`agents/delegation.consigne`), ou de celle du persona que Jarvis
       incarne pour la faire (`personas.bloc_persona` ; un persona coupé : l'automatisation est refusée) ;
3. le rendu (`rendre`) : voix (si le propriétaire est devant le PC et que rien ne l'empêche), notification
   (téléphone par ntfy, sinon notification du bureau), écran (un panneau dans le HUD), ou aucune ; ce qui n'a pu être
   rendu nulle part est gardé pour son retour (bus `evenements.py`, que le veilleur lui dira). Toujours l'historique.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

from jarvis_core.automatisation import declencheurs as D
from jarvis_core.automatisation import modele as Mo

logger = logging.getLogger("jarvis.automatisation")

_TICK_S = 30.0
_en_cours: set[str] = set()


def _notification_bureau(titre: str, texte: str) -> bool:
    from jarvis_core.socle.util._proc import _spawn

    try:
        _spawn("notify-send", "-a", "Jarvis", titre, texte[:280])
        return True
    except Exception:  # noqa: BLE001
        return False


# Remplaçables par les tests : jamais de vraie notification ni de vraie mission dans un test.
notification_bureau: Callable[[str, str], bool] = _notification_bureau


def _court(texte: str, n: int) -> str:
    texte = " ".join(str(texte or "").split())
    return texte if len(texte) <= n else texte[: n - 1] + "…"


# ── Le rendu ─────────────────────────────────────────────────────────────────────────────────────────────────────────
async def _voix_possible() -> bool:
    """Comme `routines.rendre` : le propriétaire est devant le PC (ou on ne sait pas dire le contraire) et rien ne
    l'empêche, sauf une conversation (l'annonce attend elle-même un blanc)."""
    from jarvis_core.brain import routines
    from jarvis_core.socle.util import ui_hook

    if ui_hook.announce is None:
        return False
    try:
        la = await routines.presence()
    except Exception:  # noqa: BLE001
        la = None
    bloque = routines.avant_execution()
    return bool(la) and (bloque is None or bloque == "Jarvis est en pleine conversation")


def _ecran(titre: str, texte: str) -> bool:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is None:
        return False
    from jarvis_core.brain import missions
    from jarvis_core.modules.corps.interface.display_tools import display

    panneau = {"type": "text", "title": titre, "zone": "R", "text": _court(texte, 3500) or "(rien à montrer)"}
    missions._garder(display.handler({"title": "Automatisations", "mode": "add", "panels": [panneau]}))
    return True


async def _notification(titre: str, texte: str) -> str:
    from jarvis_core.modules.communication.messages import ntfy_tools

    if ntfy_tools.disponible():
        ok, _ = await asyncio.to_thread(
            ntfy_tools.envoyer, titre, _court(texte, 3000), priorite=3, tags=["alarm_clock"]
        )
        if ok:
            return "téléphone"
    return "notification" if notification_bureau(titre, _court(texte, 280)) else ""


async def rendre(
    destination: str, titre: str, phrase: str, detail: str = "", cle: str = "", discret: str = ""
) -> list[str]:
    """Le résultat, là où l'automatisation l'a demandé ; à défaut, par le canal suivant (voix → notification →
    gardé pour son retour ; écran → notification). → les canaux utilisés (« bus » : gardé pour son retour).
    `discret` : le texte sans contenu à écrire ailleurs qu'à la voix et à l'écran (mission privée)."""
    from jarvis_core.brain import missions
    from jarvis_core.brain.evenements import publier
    from jarvis_core.socle.util import ui_hook

    canaux: list[str] = []
    if destination == Mo.VOIX and await _voix_possible() and ui_hook.announce is not None:
        missions._garder(ui_hook.announce(phrase))
        canaux.append("voix")
    elif destination == Mo.ECRAN and _ecran(titre, detail or phrase):
        canaux.append("écran")
    if (
        destination in (Mo.VOIX, Mo.ECRAN, Mo.NOTIFICATION)
        and not canaux
        and (c := await _notification(titre, discret or detail or phrase))
    ):
        canaux.append(c)
    if destination != Mo.AUCUNE:
        # Gardé pour son retour (le veilleur le dira) si rien ne l'a rendu ; sinon noté seulement (priorité 1).
        publier(
            D.SOURCE_PROPRE,
            "resultat",
            discret or phrase,
            priorite=1 if canaux else 3,
            cle=cle or f"automatisation|{titre}|{time.time()}",
        )
        if not canaux:
            canaux.append("bus")
    return canaux


# ── L'action ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _texte_resultat(r: Any) -> tuple[str, bool]:
    """(texte, erreur ?) d'un résultat d'outil `{"content": [{"type": "text", "text": …}], "is_error": …}`."""
    if not isinstance(r, dict):
        return str(r or ""), False
    morceaux = [
        str(c.get("text") or "") for c in r.get("content") or [] if isinstance(c, dict) and c.get("type") == "text"
    ]
    return "\n".join(m for m in morceaux if m).strip(), bool(r.get("is_error"))


def verdict(a: Mo.Automatisation, origine: str | None = None) -> Any:
    """La garde pour l'outil d'une automatisation : origine PLANIFIE (le planificateur), ou celle d'un lancement manuel
    (LOCAL : la page Paramètres du PC) ; état réel (enfant, modules coupés…)."""
    from jarvis_core.socle.securite import garde

    return garde.verdict_appel(a.action.outil, a.action.arguments, origine=origine or garde.PLANIFIE)


# Rendu au propriétaire (page, notification), jamais lu par le modèle : un accord se donne à la voix, pas d'un clic.
TEXTE_ACCORD = "rien n'est fait : {outil} demande votre accord ; demandez-le à Jarvis de vive voix"

# Les lancements ponctuels (« lancer maintenant » d'un persona ou d'un expert) : jamais rangés dans le fichier ; gardés
# ici le temps de leur mission, pour rendre son résultat à la destination choisie.
_manuelles: dict[str, Mo.Automatisation] = {}


def _outil_du_registre(nom: str) -> Any:
    from jarvis_core.brain.omarchy_tools import actifs, garde_module

    t = next((t for t in actifs() if t.name == nom), None)
    return garde_module(t) if t is not None else None


async def _faire_outil(a: Mo.Automatisation, origine: str | None = None) -> tuple[str, str]:
    from jarvis_core.brain.missions import RESERVES
    from jarvis_core.socle.securite import garde

    if a.action.outil in RESERVES:  # appelé sans expert : son contenu partirait au téléphone et dans l'historique
        experts = ", ".join(sorted(RESERVES[a.action.outil]))
        return Mo.REFUSEE, f"outil {a.action.outil} réservé à un expert ({experts}) : confiez-lui une phrase"
    v = verdict(a, origine)
    if v.refuse:
        return Mo.REFUSEE, v.raison
    if v.decision != garde.AUTORISER:  # DEMANDER : personne ne recueille l'accord ici ; on s'arrête et on le dit
        return Mo.REFUSEE, TEXTE_ACCORD.format(outil=a.action.outil)
    t = _outil_du_registre(a.action.outil)
    if t is None:
        return Mo.REFUSEE, f"outil {a.action.outil} absent (module coupé ou inconnu)"
    try:
        texte, erreur = _texte_resultat(await t.handler(dict(a.action.arguments)))
    except Exception as exc:  # noqa: BLE001 — un outil en panne ne fait pas tomber le planificateur
        return Mo.ECHOUEE, f"{type(exc).__name__} : {exc}"
    return (Mo.ECHOUEE if erreur else Mo.TERMINEE), texte


def consigne(a: Mo.Automatisation) -> str:
    """La consigne de la mission : celle des routines (déjà lue par le modèle), précédée de celle de l'expert."""
    from jarvis_core.brain import routines

    base = routines.consigne(cast(Any, SimpleNamespace(horaire=D.decrire(a.declencheur), texte=a.action.texte)))
    if a.action.persona:
        from jarvis_core.modules.famille.personas import personas as P

        p = P.personas().get(a.action.persona)
        return f"{P.bloc_persona(p)}\n\n{base}" if p is not None else base
    if not a.action.expert:
        return base
    from jarvis_core.agents import chargeur, delegation

    bib = chargeur.charger()
    e = bib.experts.get(a.action.expert)
    return f"{delegation.consigne(e, bib.personnalites)}\n\n{base}" if e is not None else base


async def _faire_phrase(a: Mo.Automatisation) -> tuple[str, str]:
    from jarvis_core.brain import missions

    if a.action.persona:
        from jarvis_core.modules.famille.personas import personas as P

        if a.action.persona not in P.personas():
            return Mo.REFUSEE, f"persona « {a.action.persona} » coupé ou inconnu (rubrique Personas)"
    if a.action.expert:
        from jarvis_core.agents import delegation

        if refus := delegation.refus_fond(a.action.expert):
            return Mo.REFUSEE, refus
    g = await missions.pret()
    try:
        m = g.lancer(f"Automatisation · {a.libelle()}", consigne(a), origine=f"automatisation:{a.id}",
                     expert=a.action.expert)
    except missions.MissionRefusee as exc:
        return Mo.ECHOUEE, str(exc)
    return Mo.LANCEE, m.id


async def _attendre_crochet(a: Mo.Automatisation) -> str | None:
    """None : on peut partir. Sinon le motif pour lequel elle a attendu trop longtemps."""
    from jarvis_core.brain import routines

    debut = time.monotonic()
    while (motif := routines.avant_execution()) is not None:
        if time.monotonic() - debut >= routines.attente_max_s():
            return motif
        await asyncio.sleep(min(_TICK_S, max(0.05, routines.attente_max_s() / 30)))
    return None


async def executer(a: Mo.Automatisation, *, manuel: bool = False, origine: str | None = None) -> tuple[str, str]:
    """Le planificateur (ou « lance-la maintenant ») : crochet, action, rendu. → (issue, détail).
    `origine` : celle d'un lancement manuel (garde.LOCAL depuis la page du PC) ; défaut PLANIFIE. Une phrase part
    toujours en mission de fond, en lecture seule, gardée comme toute mission (PLANIFIE)."""
    if not a.actif and not manuel:
        Mo.noter(a.id, Mo.IGNOREE, "en pause")
        return Mo.IGNOREE, "en pause"
    if a.id in _en_cours:
        return Mo.IGNOREE, "déjà en cours"
    _en_cours.add(a.id)
    plus: dict[str, Any] = {"origine": origine} if origine else {}
    try:
        if not manuel and (motif := await _attendre_crochet(a)) is not None:
            Mo.noter(a.id, Mo.REPORTEE, motif)
            return Mo.REPORTEE, motif
        if a.action.type == Mo.PHRASE:
            issue, detail = await _faire_phrase(a)
            if issue == Mo.LANCEE:
                plus["mission"] = detail
            Mo.noter(a.id, issue, "" if issue == Mo.LANCEE else detail, **plus)
            return issue, detail  # le rendu viendra à la fin de la mission (`rendre_mission`)
        issue, detail = await _faire_outil(a, origine)
        tete = next((ligne.strip() for ligne in detail.splitlines() if ligne.strip()), "")
        phrase = _court(
            f"Votre automatisation « {a.libelle()} » : {tete}"
            if issue == Mo.TERMINEE
            else f"Votre automatisation « {a.libelle()} » n'a pas abouti : {tete or issue}.",
            400,
        )
        canaux = await rendre(
            a.destination, f"Automatisation · {a.libelle()}", phrase, detail, cle=f"automatisation|{a.id}|{time.time()}"
        )
        Mo.noter(a.id, issue, detail, canaux=canaux, **plus)
        return issue, detail
    finally:
        _en_cours.discard(a.id)


async def lancer_ponctuelle(a: Mo.Automatisation, origine: str) -> tuple[str, str]:
    """« Lancer maintenant » d'un persona ou d'un expert : une automatisation jamais rangée, faite une fois."""
    _manuelles[a.id] = a
    issue, detail = await executer(a, manuel=True, origine=origine)
    if issue != Mo.LANCEE:
        _manuelles.pop(a.id, None)
    return issue, detail


async def rendre_mission(m: Any) -> list[str]:
    """La mission d'une automatisation « phrase » est finie (`missions.notifier`) : son résultat à sa destination."""
    from jarvis_core.brain import missions

    aid = str(getattr(m, "origine", "")).removeprefix("automatisation:")
    a = Mo.charger().get(aid) or _manuelles.pop(aid, None)
    nom = a.libelle() if a else str(m.titre).removeprefix("Automatisation · ")
    reussi = m.etat == missions.TERMINEE
    tete = next((ligne.strip() for ligne in (m.resultat or "").splitlines() if ligne.strip()), "") if reussi else ""
    phrase = _court(
        f"Votre automatisation « {nom} » : {tete}"
        if reussi
        else f"Votre automatisation « {nom} » n'a pas abouti : {m.erreur or 'erreur inconnue'}.",
        400,
    )
    discret = ""
    if missions.privee(m):
        discret = f"Votre automatisation « {nom} » : " + ("compte rendu prêt." if reussi else "elle n'a pas abouti.")
    canaux = await rendre(
        a.destination if a else Mo.VOIX,
        f"Automatisation · {nom}",
        phrase,
        m.resultat if reussi else phrase,
        cle=f"automatisation|{aid}|{m.id}",
        discret=discret,
    )
    if missions.tracer(m):
        canaux.append("mémoire")
    Mo.noter(aid, Mo.TERMINEE if reussi else Mo.ECHOUEE, discret or tete or m.erreur, mission=m.id, canaux=canaux)
    return canaux
