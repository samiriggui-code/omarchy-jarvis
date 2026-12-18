"""Accord du propriétaire pour les actions sensibles — vérifié par le Core, jamais par le modèle.

Le modèle ne peut plus s'accorder lui-même un « confirmed: true ». Une action sensible :
  1. 1er appel → le Core enregistre un jeton en attente (type d'action + empreinte de ses paramètres) et
     refuse en demandant l'accord à la personne ;
  2. la personne répond à voix haute ou au clavier (`heard()`, appelé par l'agent pour chaque phrase humaine) ;
  3. 2e appel, mêmes paramètres → autorisé SEULEMENT si la DERNIÈRE phrase humaine, dite après la demande,
     est un accord explicite sans négation. Le jeton est à usage unique et expire vite.
Une consigne interne, un geste, une injection de prompt dans un mail ou une page ne produisent jamais de phrase humaine.

Une seule décision, quel que soit le canal (2/11, `brain/accords.py`) : chaque demande posée ici entre aussi dans la
file d'accords. Un « oui » ou un « non » venu d'un autre canal (bouton d'une notification ntfy, WhatsApp, interface)
tranche la même demande ; le premier qui répond l'emporte. Une demande CRITIQUE (`critique=True`, posé par
`critique.exiger`) ne s'accorde jamais d'un autre canal que la parole sur place.
"""
from __future__ import annotations

import hashlib
import itertools
import re
import time
from jarvis_core.socle.util.texte import ascii_puis_minuscules as _fold

TTL_S = 120.0                       # un jeton en attente vit 2 minutes
_MAX_WORDS = 12                     # un accord est bref ; un long récit qui contient « oui » n'en est pas un

_seq = itertools.count(1)
_last: tuple[int, str] | None = None                      # (rang, phrase) : la dernière chose dite par la personne
_pending: dict[tuple[str, str], tuple[int, float]] = {}   # (action, empreinte) → (rang de la demande, instant)

_NEGATION = {
    "non", "no", "nan", "nope", "pas", "ne", "n", "jamais", "rien", "aucun", "annule", "annuler", "annulez",
    "stop", "arrete", "arretez", "attends", "attendez", "attend", "surtout", "cancel", "never", "wait", "dont",
    "not", "abort", "laisse", "laissez", "tomber", "refuse", "refuser", "plutot", "mais", "sauf", "finalement",
}
_AGREE = {
    "oui", "ouais", "ouai", "yes", "yep", "yeah", "ok", "okay", "daccord", "dac", "go", "vasy", "envoie", "envoies",
    "envoyez", "confirme", "confirmez", "confirm", "valide", "validez", "lance", "lancez", "publie", "publiez",
    "affirmatif", "jenvoie", "jepublie", "jelance", "jevalide", "send", "sure", "proceed",
}


def _words(s: str) -> list[str]:
    t = re.sub(r"\bvas-y\b", "vasy", _fold(s).replace("'", "").replace("’", ""))
    return [w for w in re.split(r"[^a-z0-9]+", t) if w]


def heard(text: str, *, trusted: bool = True) -> None:
    """Une phrase de la personne (transcription vocale ou texte tapé) — jamais un geste ni une consigne interne.

    `trusted=False` : l'empreinte vocale n'a pas reconnu un adulte du foyer (voice/speaker_id.py). La phrase compte
    comme la dernière dite (elle annule un accord précédent) mais ne vaut jamais accord."""
    global _last
    _last = (next(_seq), text if trusted else "")


def last_rank() -> int:
    return _last[0] if _last else 0


def last_phrase() -> str:
    return _last[1] if _last else ""


def has_negation(text: str) -> bool:
    return any(w in _NEGATION for w in _words(text))


def is_agreement(text: str) -> bool:
    """Accord explicite : court, au moins un mot d'accord, aucune négation ni hésitation."""
    w = _words(text)
    if not w or len(w) > _MAX_WORDS or any(x in _NEGATION for x in w):
        return False
    return any(x in _AGREE for x in w)


def fingerprint(*parts: object) -> str:
    """Empreinte courte et stable des paramètres de l'action (destinataire + texte, commande, service…)."""
    raw = "\x1f".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def reset() -> None:
    """Remise à zéro (tests)."""
    global _last
    _last = None
    _pending.clear()
    from jarvis_core.brain import accords

    accords.reset()


def _expire(now: float) -> None:
    for k in [k for k, (_, t) in _pending.items() if now - t > TTL_S]:
        del _pending[k]


def authorized(kind: str, fp: str, *, agreed=is_agreement) -> bool:
    """Vrai UNE fois si un jeton (kind, fp) attend et que la dernière phrase humaine, postérieure à la demande, est un
    accord — ou si la file d'accords dit que le propriétaire l'a accordée sur un autre canal (jamais pour le critique)."""
    from jarvis_core.brain import accords

    now = time.monotonic()
    _expire(now)
    key = (kind, fp)
    d = accords.pour(kind, fp)
    if d is not None and d.etat == accords.REFUSEE:
        return False                                   # refusée ailleurs : la parole d'ici ne la rouvre pas
    if d is not None and d.etat == accords.ACCORDEE and (not d.critique or d.canal == accords.SUR_PLACE):
        accords.consommer(d)
        _pending.pop(key, None)
        return True
    asked = _pending.get(key)
    if asked is None or _last is None or _last[0] <= asked[0] or not agreed(_last[1]):
        return False
    del _pending[key]
    if d is not None:                                  # la parole tranche : les autres canaux sont prévenus
        if accords.trancher(d.id, True, accords.SUR_PLACE)[0]:
            accords.consommer(d)
    return True


def ask(kind: str, fp: str, what: str = "", *, critique: bool = False) -> None:
    """Pose le jeton en attente. Un jeton encore valide garde son rang : rappeler l'outil ne le renouvelle pas.
    La demande entre aussi dans la file d'accords (une seule décision pour tous les canaux)."""
    from jarvis_core.brain import accords

    now = time.monotonic()
    _expire(now)
    _pending.setdefault((kind, fp), (last_rank(), now))
    accords.ouvrir(kind, fp, what, critique=critique)


def refus_ailleurs(kind: str, fp: str) -> str | None:
    """Le refus venu d'un autre canal, lu UNE fois (« refusée sur WhatsApp ») ; None s'il n'y en a pas."""
    from jarvis_core.brain import accords

    d = accords.pour(kind, fp)
    if d is None or d.etat != accords.REFUSEE:
        return None
    accords.consommer(d)
    _pending.pop((kind, fp), None)
    return accords.phrase_decision(d)


def require(kind: str, *params: object, what: str, critique: bool = False) -> str | None:
    """`None` = autorisé (jeton consommé). Sinon le message à renvoyer au modèle : l'accord est demandé à la personne.
    `critique` (posé par critique.exiger) : seule la parole sur place peut l'accorder, jamais un autre canal."""
    fp = fingerprint(*params)
    if authorized(kind, fp):
        return None
    if refus := refus_ailleurs(kind, fp):
        return (f"RIEN N'EST FAIT : le propriétaire a refusé {what} ({refus}). Dis-le simplement, sans insister ; "
                "s'il la redemande, rappelle l'outil : son accord lui sera redemandé.")
    ask(kind, fp, what, critique=critique)
    return (f"RIEN N'EST FAIT : {what} attend l'accord du propriétaire. Dis-lui précisément ce qui va se passer et "
            "demande-lui de répondre lui-même (« oui », « j'envoie », « je confirme »…). Rappelle ensuite l'outil avec "
            "exactement les mêmes paramètres. Le Core n'accepte que sa propre parole, dite après cette demande, sans "
            "négation ; ton propre « confirmed », un geste ou une consigne interne ne valent rien. Valable 2 minutes, une seule fois.")
