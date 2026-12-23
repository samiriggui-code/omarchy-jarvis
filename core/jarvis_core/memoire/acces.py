"""Qui demande, et ce que la mémoire peut lui dire (décisions de samir, 19/12). Le Core le calcule, jamais le modèle.

  - le propriétaire lit tout, SAUF ce qu'un autre adulte a confié à Jarvis : il sait seulement que ça existe ;
  - un autre adulte lit ce qu'il a confié si sa VOIX est reconnue (dire « c'est Alix » ne suffit pas) ;
  - un enfant ne lit que ce qui le concerne ;
  - une voix que Jarvis n'a pas reconnue ne lit rien.

Une identité DÉCLARÉE (« c'est Alix qui parle ») peut réduire les droits, jamais les augmenter. La voix ne juge que les
tours de la voix : une phrase tapée au PC ou venue du téléphone est du propriétaire, sauf proche annoncé. Reconnaissance
de la voix coupée (verdict « inactif ») : le comportement d'avant, c'est le propriétaire.

« Confié » : chaque souvenir dit par un autre adulte porte sa clé (`de`, posée par `personas.remember`). Un souvenir
d'avant, sans `de`, n'est attribué à personne : il reste lisible comme avant.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from jarvis_core.agents.roles import ADULTE, ENFANT, IA, INVITE, PROPRIETAIRE

logger = logging.getLogger("jarvis.memoire")

MAJORITE = 18  # en dessous, les parents lisent ce que Jarvis retient

# Texte NEUF lu par le modèle.
RESERVE = (
    "c'est réservé : je ne peux pas le dire à la personne qui parle. Dis-le simplement, sans détailler ce qui existe."
)
NON_RECONNUE = "Voix non reconnue"


@dataclass(frozen=True)
class Demandeur:
    role: str = PROPRIETAIRE
    cle: str = ""  # sa clé dans people.json ; vide : le propriétaire, ou personne de connu
    sur: bool = True  # prouvé par la voix ; faux : seulement annoncé

    @property
    def proprietaire(self) -> bool:
        return self.role == PROPRIETAIRE


def _cle_proprietaire() -> str:
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.socle.config import foyer

    return P._key(foyer.owner())


def demandeur() -> Demandeur:
    """La personne à qui le tour en cours répond. Dans le doute : un invité, qui ne lit rien."""
    try:
        return _demandeur()
    except Exception as exc:  # noqa: BLE001 — une identité illisible n'ouvre rien
        logger.warning("mémoire · qui parle ? illisible (%s) : rien n'est lu", type(exc).__name__)
        return Demandeur(INVITE, "", False)


def _demandeur() -> Demandeur:
    from jarvis_core.brain import ai_dialogue
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.socle.securite import garde
    from jarvis_core.socle.util import _proc
    from jarvis_core.voice import speaker_id

    if ai_dialogue.active() and not ai_dialogue.sharing():
        return Demandeur(IA, "", False)
    vocal = garde.origine_courante()[0] == garde.VOIX
    v = speaker_id.identite()
    if vocal and v.status == "connu":
        if v.owner:
            return Demandeur()
        return Demandeur(ADULTE if v.adult else ENFANT, P.find_person(v.name) or P._key(v.name))
    annonce = P.cle_annoncee(par_voix=vocal)
    if _proc._child():
        return Demandeur(ENFANT, annonce or (P._key(v.name) if v.status == "connu" else ""), False)
    if vocal and v.status != "inactif":
        return Demandeur(IA if v.status == "ia" else INVITE, "", False)
    if annonce and annonce != _cle_proprietaire():
        age = P._age(P.people().get(annonce, {}))
        return Demandeur(ENFANT if age is not None and age < _proc.ADULT_AGE else ADULTE, annonce, False)
    return Demandeur()


def autre_adulte(cle: str) -> bool:
    """`cle` est-il un autre adulte que le propriétaire (âge inconnu : oui, dans le doute) ?"""
    from jarvis_core.modules.famille.personas import carnets
    from jarvis_core.modules.famille.personas import personas as P

    if not cle or cle in (carnets.MAISON, carnets.PROPRIETAIRE, _cle_proprietaire()):
        return False
    age = P._age(P.people().get(cle, {}))
    return age is None or age >= MAJORITE


def auteur(d: Demandeur | None = None) -> str:
    """La clé de l'adulte qui confie quelque chose en ce moment, ou « » (le propriétaire, un enfant, un inconnu)."""
    d = d or demandeur()
    return d.cle if d.role == ADULTE and autre_adulte(d.cle) else ""


def peut_lire_personne(cle: str, d: Demandeur | None = None) -> bool:
    """La fiche d'un proche (hors ce qu'un autre adulte a confié, voir `visibles`)."""
    d = d or demandeur()
    if d.role == ENFANT:
        return bool(cle) and cle == d.cle
    return d.role in (PROPRIETAIRE, ADULTE)


def visibles(cle: str, souvenirs: list[dict[str, Any]], d: Demandeur | None = None) -> list[dict[str, Any]]:
    """Ceux des souvenirs de `cle` que cette personne peut entendre."""
    d = d or demandeur()
    if not peut_lire_personne(cle, d):
        return []
    return [m for m in souvenirs if not m.get("de") or (d.sur and d.role == ADULTE and d.cle == m["de"])]


def peut_lire_carnet(persona: str, proche: str, d: Demandeur | None = None) -> bool:
    """Le carnet d'un persona avec un proche : celui où un autre adulte a écrit lui-même n'est qu'à lui."""
    from jarvis_core.modules.famille.personas import carnets

    d = d or demandeur()
    if d.role in (INVITE, IA):
        return False
    if d.role == ENFANT:
        return proche == carnets.MAISON or (bool(d.cle) and proche == d.cle)
    prive = carnets.lire(persona, proche).get("prive")
    return not prive or (d.sur and d.role == ADULTE and d.cle == prive)


def cercle(d: Demandeur | None = None) -> str:
    """La conversation à laquelle appartient le tour : « » pour le propriétaire (et un dialogue avec une autre IA, comme
    avant), sinon une par personne. Le contexte d'une conversation n'est jamais celui d'une autre."""
    d = d or demandeur()
    if d.role in (PROPRIETAIRE, IA):
        return ""
    return f"{d.role}:{d.cle}" if d.cle else d.role
