"""Une seule file d'accords, quel que soit le canal (2/11, passation « discipline de Cindy » §1.7).

Une demande d'accord peut arriver au propriétaire par plusieurs canaux : sa voix ou le clavier devant Jarvis
(`owner_gate`), l'interface, WhatsApp (approbations d'Autark, `desktop/wa_approvals.py`), les boutons Oui / Non d'une
notification ntfy (lien `?dire=` à jeton unique, `telephone.py`), un message tapé sur le téléphone, les boutons Oui / Non
des bots Telegram et Discord (`messageries/`). Il n'existe qu'UNE décision :

  - chaque demande a un identifiant (`acc-…`), son type (`kind` d'owner_gate), l'empreinte de ses paramètres et ce
    qu'elle fera, dit en clair ;
  - le PREMIER canal qui répond tranche ; les autres sont prévenus (abonnés de `abonner`) et ne peuvent plus trancher :
    un « oui » reçu sur un canal ferme la demande partout, un « non » aussi ;
  - une demande expire (`JARVIS_ACCORDS_TTL_S`, 15 minutes par défaut ; 2 minutes restent la fenêtre de la parole
    sur place, dans owner_gate) ;
  - un accord donné est consommé UNE fois (usage unique, comme le jeton d'owner_gate) ; un refus est lu une fois par
    l'outil qui l'attendait, puis une nouvelle demande peut être posée.

Règle forte, inchangée : une action CRITIQUE (`critique.exiger`) ne s'accorde que sur place, voix + visage. Un « oui »
venu de WhatsApp, de ntfy, du téléphone, de Telegram, de Discord ou de l'interface ne vaut JAMAIS pour elle (refusé ici, et `critique.distant()`
le refuse déjà en amont) ; un « non » venu de n'importe où la referme.

Ce module n'importe ni le SDK de Claude ni aucun canal : chaque canal s'y branche (owner_gate, ntfy_tools, telephone,
wa_approvals, messageries). L'état vit en mémoire, comme les jetons d'owner_gate : un redémarrage du Core ferme les demandes.
"""
from __future__ import annotations

import itertools
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger("jarvis.accords")

EN_ATTENTE, ACCORDEE, REFUSEE, EXPIREE, ANNULEE = "en attente", "accordée", "refusée", "expirée", "annulée"
FINALES = (ACCORDEE, REFUSEE, EXPIREE, ANNULEE)

SUR_PLACE = "voix"                  # parole ou clavier devant Jarvis (owner_gate.heard) : le seul canal du critique
CANAUX = ("voix", "interface", "whatsapp", "ntfy", "telephone", "telegram", "discord")
NOMS = {"voix": "de vive voix", "interface": "dans l'interface", "whatsapp": "sur WhatsApp", "ntfy": "par la notification",
        "telephone": "sur le téléphone", "telegram": "sur Telegram", "discord": "sur Discord"}
TTL_S = 15 * 60.0
_GARDEES = 200                      # demandes gardées en mémoire (les plus anciennes, tranchées, partent)


def ttl_s() -> float:
    try:
        return max(30.0, float(os.environ.get("JARVIS_ACCORDS_TTL_S", TTL_S)))
    except ValueError:
        return TTL_S


@dataclass
class Demande:
    id: str
    kind: str                       # le type d'action (celui d'owner_gate.require : « gmail », « whatsapp »…)
    empreinte: str                  # empreinte des paramètres (owner_gate.fingerprint)
    quoi: str                       # ce qui va se passer, en clair (« l'envoi de ce message à Bob »)
    critique: bool = False          # action critique : voix + visage sur place, jamais un autre canal
    source: str = "owner_gate"      # qui l'a posée (owner_gate, autark…)
    cree: float = field(default_factory=time.time)
    expire: float = 0.0
    etat: str = EN_ATTENTE
    canal: str = ""                 # le canal qui a tranché
    decide: float = 0.0
    motif: str = ""                 # motif d'un refus (« pas maintenant »…)
    consommee: bool = False         # l'accord (ou le refus) a été lu par l'outil qui l'attendait
    canaux: list[str] = field(default_factory=list)   # canaux où la demande a été présentée (ntfy, whatsapp…)

    def ouverte(self) -> bool:
        return self.etat == EN_ATTENTE

    def resume(self) -> dict[str, Any]:
        return {"id": self.id, "quoi": self.quoi, "etat": self.etat, "canal": self.canal, "critique": self.critique,
                "source": self.source, "depuis_s": int(time.time() - self.cree),
                "reste_s": max(0, int(self.expire - time.time())) if self.ouverte() else 0}


_VERROU = threading.RLock()
_D: dict[str, Demande] = {}
_seq = itertools.count(1)
Abonne = Callable[[Demande], Any]
_ABONNES: dict[str, list[Abonne]] = {}


def _nouvel_id() -> str:
    return f"acc-{next(_seq):04d}-{secrets.token_hex(2)}"


def _expirer(maintenant: float | None = None) -> None:
    now = time.time() if maintenant is None else maintenant
    for d in _D.values():
        if d.etat == EN_ATTENTE and d.expire and d.expire < now:
            d.etat, d.decide = EXPIREE, now
    if len(_D) > _GARDEES:
        for k in [d.id for d in sorted(_D.values(), key=lambda d: d.cree) if not d.ouverte()][: len(_D) - _GARDEES]:
            _D.pop(k, None)


def ouvrir(kind: str, empreinte: str, quoi: str = "", *, critique: bool = False, source: str = "owner_gate",
           ttl: float | None = None) -> Demande:
    """Pose une demande (ou rend celle qui attend déjà pour la même action et les mêmes paramètres)."""
    with _VERROU:
        _expirer()
        d = pour(kind, empreinte, ouvertes=True)
        if d is not None:
            d.critique = d.critique or critique             # « critique » ne se perd jamais
            if quoi and not d.quoi:
                d.quoi = quoi
            return d
        d = Demande(id=_nouvel_id(), kind=str(kind), empreinte=str(empreinte), quoi=str(quoi or kind)[:300],
                    critique=bool(critique), source=source)
        d.expire = d.cree + (ttl if ttl is not None else ttl_s())
        _D[d.id] = d
        logger.info("accord · %s demandé · %s%s", d.id, d.quoi[:80], " · critique" if d.critique else "")
        return d


def trouver(ident: str) -> Demande | None:
    with _VERROU:
        _expirer()
        return _D.get(str(ident or ""))


def pour(kind: str, empreinte: str, *, ouvertes: bool = False) -> Demande | None:
    """La dernière demande pour cette action (ouverte, ou tranchée et pas encore lue par l'outil)."""
    with _VERROU:
        _expirer()
        for d in sorted(_D.values(), key=lambda d: d.cree, reverse=True):
            if d.kind == kind and d.empreinte == empreinte:
                if d.ouverte() or (not ouvertes and d.etat in (ACCORDEE, REFUSEE) and not d.consommee):
                    return d
                return None
        return None


def derniere(kind: str, empreinte: str) -> Demande | None:
    """La dernière demande pour cette action, quel que soit son état (tranchée, lue, expirée)."""
    with _VERROU:
        _expirer()
        ds = [d for d in _D.values() if d.kind == kind and d.empreinte == empreinte]
        return max(ds, key=lambda d: d.cree) if ds else None


def en_attente() -> list[Demande]:
    with _VERROU:
        _expirer()
        return sorted((d for d in _D.values() if d.ouverte()), key=lambda d: d.cree)


def recentes(n: int = 10) -> list[Demande]:
    with _VERROU:
        _expirer()
        return sorted(_D.values(), key=lambda d: d.cree, reverse=True)[:n]


def derniere_ouverte(*, sauf_critique: bool = True, depuis_s: float | None = None) -> Demande | None:
    """La demande ouverte la plus récente (celle à laquelle une notification « question » répond)."""
    limite = time.time() - depuis_s if depuis_s else 0.0
    for d in reversed(en_attente()):
        if d.cree >= limite and not (sauf_critique and d.critique):
            return d
    return None


def presenter(ident: str, canal: str) -> None:
    """La demande a été montrée sur ce canal (il sera prévenu de la décision prise ailleurs)."""
    with _VERROU:
        d = _D.get(ident)
        if d is not None and canal not in d.canaux:
            d.canaux.append(canal)


def abonner(canal: str, fn: Abonne) -> None:
    """`fn(demande)` est appelé à chaque décision prise sur un AUTRE canal que `canal`. Ne doit pas lever."""
    with _VERROU:
        lst = _ABONNES.setdefault(canal, [])
        if fn not in lst:
            lst.append(fn)


def desabonner(canal: str, fn: Abonne) -> None:
    with _VERROU:
        if fn in _ABONNES.get(canal, []):
            _ABONNES[canal].remove(fn)


def _prevenir(d: Demande) -> None:
    for canal, fns in list(_ABONNES.items()):
        if canal == d.canal:
            continue
        for fn in list(fns):
            try:
                r = fn(d)
                if hasattr(r, "__await__"):
                    import asyncio

                    try:
                        asyncio.get_running_loop().create_task(r)
                    except RuntimeError:
                        r.close()
            except Exception as exc:  # noqa: BLE001 — un canal en panne ne change pas la décision
                logger.warning("accord · canal %s non prévenu (%s)", canal, type(exc).__name__)


def phrase_decision(d: Demande) -> str:
    """« accordée de vive voix », « refusée sur WhatsApp (pas maintenant) »."""
    t = f"{d.etat} {NOMS.get(d.canal, d.canal)}".strip()
    return t + (f" ({d.motif})" if d.motif else "")


def trancher(ident: str, oui: bool, canal: str, *, motif: str = "") -> tuple[bool, str]:
    """Le propriétaire répond sur `canal`. → (décision prise ?, explication). Le premier qui répond tranche."""
    if canal not in CANAUX:
        return False, f"canal inconnu : {canal}"
    with _VERROU:
        _expirer()
        d = _D.get(str(ident or ""))
        if d is None:
            return False, "demande inconnue (ou oubliée après un redémarrage)"
        if d.etat == EXPIREE:
            return False, f"la demande « {d.quoi} » a expiré : rien n'est fait"
        if not d.ouverte():
            return False, f"déjà tranchée : « {d.quoi} » a été {phrase_decision(d)}"
        if oui and d.critique and canal != SUR_PLACE:
            logger.info("accord · %s · « oui » %s refusé : action critique", d.id, NOMS.get(canal, canal))
            return False, (f"« {d.quoi} » est une action critique : elle ne s'accorde que devant Jarvis, de vive voix et "
                           "face à la caméra. Rien n'est fait ; la demande reste ouverte.")
        d.etat, d.canal, d.decide, d.motif = (ACCORDEE if oui else REFUSEE), canal, time.time(), str(motif or "")[:200]
        logger.info("accord · %s · %s", d.id, phrase_decision(d))
    _prevenir(d)
    return True, f"« {d.quoi} » : {phrase_decision(d)}"


def consommer(d: Demande) -> None:
    with _VERROU:
        d.consommee = True


def annuler(ident: str) -> bool:
    with _VERROU:
        d = _D.get(str(ident or ""))
        if d is None or not d.ouverte():
            return False
        d.etat, d.decide = ANNULEE, time.time()
        return True


def reset() -> None:
    """Remise à zéro (tests). Les abonnés restent."""
    with _VERROU:
        _D.clear()


__all__ = ["Demande", "ouvrir", "trouver", "pour", "en_attente", "recentes", "derniere_ouverte", "presenter", "abonner",
           "desabonner", "derniere", "trancher", "consommer", "annuler", "reset", "phrase_decision", "EN_ATTENTE", "ACCORDEE",
           "REFUSEE", "EXPIREE", "ANNULEE", "CANAUX", "SUR_PLACE"]
