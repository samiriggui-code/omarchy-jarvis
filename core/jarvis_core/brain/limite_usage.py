"""La limite d'usage du compte Claude : la noter, le dire, garder la demande, la relancer seule à l'heure (2/11).

Repris de Cindy (« usage-limit-auto-continue », passation du 2/11 §1.6), en plus simple. Quand le cerveau (la session
Agent SDK de la conversation, `agent_sdk.py`) ou une mission (`missions.py`) bute sur la limite d'usage du compte (fenêtre
de 5 heures ou de la semaine) :

  1. l'heure de remise à zéro est notée si elle est donnée — dans l'ordre : l'évènement structuré du SDK
     (`RateLimitEvent`, `resets_at`), puis le texte de l'erreur (« resets 2pm (Europe/Paris) », « |1761919200 »,
     « try again in 20 min », « reprend à 14 h ») ; sinon `JARVIS_LIMITE_REPRISE_S` (30 min ; 0 = pas de reprise
     automatique sans heure connue) ;
  2. Jarvis le dit en une phrase courte (« j'ai atteint ma limite d'usage, je reprends à 14 h, votre demande est
     gardée ») ;
  3. la demande est gardée (fichier d'état, elle survit à un redémarrage du Core) et relancée SEULE à l'heure, plus une
     marge d'une minute, UNE seule fois ; « annule la reprise » (outil `limite_usage`) l'annule ;
  4. une mission coupée par la limite reprend sa session (`resume`) à l'heure dite (`missions.Gestionnaire`).

Une nouvelle demande du propriétaire qui aboutit avant l'heure vaut reprise en main : la reprise du cerveau en attente
est annulée (comme Cindy : « l'utilisateur a pris la main »). Une consigne interne (brief, routine, veilleur) n'est
jamais gardée : seules les demandes du propriétaire le sont.

Ce module n'importe pas le SDK de Claude (le veilleur et les tests le chargent sans lui).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import time
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable

logger = logging.getLogger("jarvis.limite_usage")

MARGE_S = 60.0                              # après la remise à zéro, on attend encore une minute (comme Cindy)
MARQUE = "[Reprise après la limite d'usage"  # en tête de la consigne de relance : jamais regardée elle-même
_RX = re.compile(r"usage limit|rate[_ ]limit|limit reached|hit your (?:\w+[- ])*limit|(?:weekly|session|5-hour|five[_ ]hour)"
                 r" limit|limite d'usage|limite d'utilisation|quota (?:atteint|épuisé)", re.I)
_SANS_CREDIT = re.compile(r"credit balance|insufficient (?:credit|funds)|billing|sans crédit|payment required", re.I)

ATTENTE, RELANCEE, ANNULEE = "en attente", "relancée", "annulée"


def fichier() -> Path:
    return Path(os.environ.get("JARVIS_LIMITE_FICHIER") or Path.home() / ".local/state/jarvis/limite_usage.json")


def defaut_s() -> float:
    try:
        return max(0.0, float(os.environ.get("JARVIS_LIMITE_REPRISE_S", "1800")))
    except ValueError:
        return 1800.0


# ── Reconnaître la limite et son heure ───────────────────────────────────────────────────────────────────────────────
def est_limite(texte: str = "", status: int | None = None, erreur: str | None = None) -> bool:
    """Une erreur de LIMITE D'USAGE (pas un crédit épuisé, pas une clé absente, pas une panne)."""
    t = str(texte or "")
    if _SANS_CREDIT.search(t):
        return False
    return status == 429 or erreur == "rate_limit" or bool(_RX.search(t))


def _prochaine(h: int, mi: int, maintenant: datetime) -> datetime:
    t = maintenant.replace(hour=h % 24, minute=mi, second=0, microsecond=0)
    return t if t > maintenant else t + timedelta(days=1)


def heure_reprise(texte: str, maintenant: float | None = None) -> float | None:
    """L'heure de remise à zéro écrite dans le message d'erreur (epoch), ou None. L'heure locale du PC fait foi : le CLI
    l'écrit dans le fuseau du compte, qui est celui de la maison."""
    t = str(texte or "")
    now = datetime.fromtimestamp(maintenant if maintenant is not None else time.time())
    if m := re.search(r"\|\s*(\d{10})\b", t):                       # ancien format : « usage limit reached|1761919200 »
        return float(m.group(1))
    if m := re.search(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t, re.I):
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
        if ap == "pm" and h < 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
        if h < 24 and mi < 60:
            return _prochaine(h, mi, now).timestamp()
    if m := re.search(r"(?:try again|retry|réessa\w*|reprend\w*)\s+(?:in|dans)\s+~?\s*(\d+)\s*(min|minutes?|h|heures?|hours?)",
                      t, re.I):
        n = int(m.group(1))
        return now.timestamp() + n * (3600 if m.group(2).lower().startswith("h") else 60)
    if m := re.search(r"(?:reprend\w*|remise à zéro|réinitialis\w*)\s+(?:à|a|vers)\s+(\d{1,2})\s*h\s*(\d{2})?", t, re.I):
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        if h < 24 and mi < 60:
            return _prochaine(h, mi, now).timestamp()
    return None


def depuis_evenement(ev: Any) -> tuple[bool, float | None]:
    """Un `RateLimitEvent` du SDK → (limite atteinte ?, heure de remise à zéro)."""
    info = getattr(ev, "rate_limit_info", None)
    if info is None or getattr(info, "status", "") != "rejected":
        return False, None
    a = getattr(info, "resets_at", None)
    return True, (float(a) if a else None)


def heure_fr(ts: float, maintenant: float | None = None) -> str:
    """« 14 h », « 14 h 30 », « demain à 8 h »."""
    d = datetime.fromtimestamp(ts)
    hh = f"{d.hour} h" + (f" {d.minute:02d}" if d.minute else "")
    now = datetime.fromtimestamp(maintenant if maintenant is not None else time.time())
    if d.date() == now.date():
        return hh
    if d.date() == (now + timedelta(days=1)).date():
        return f"demain à {hh}"
    return f"le {d.day:02d}/{d.month:02d} à {hh}"


# ── L'état : la limite vue, les demandes gardées ─────────────────────────────────────────────────────────────────────
@dataclass
class Attente:
    id: str
    quoi: str                       # « cerveau » (une demande de la conversation) ou « mission » (son identifiant)
    cible: str                      # la demande du propriétaire, ou l'identifiant de la mission
    a: float                        # heure de la relance (epoch), 0 = pas de relance automatique
    cree: float = field(default_factory=time.time)
    etat: str = ATTENTE
    titre: str = ""                 # libellé court (titre de la mission, début de la demande)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Attente":
        noms = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in noms})


_limite: dict[str, Any] = {}        # {"source", "jusqu_a", "vu", "texte"} : la dernière limite vue
_attentes: dict[str, Attente] = {}
_minuteurs: dict[str, asyncio.TimerHandle] = {}
_charge = False
# quoi → relance(cible). Branchés ici (cerveau) et par missions.py (mission) ; remplaçables par les tests.
RELANCES: dict[str, Callable[[Attente], Awaitable[None] | None]] = {}


def _charger() -> None:
    global _charge
    if _charge:
        return
    _charge = True
    try:
        brut = json.loads(fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for d in brut.get("attentes", []) if isinstance(brut, dict) else []:
        try:
            a = Attente.from_dict(d)
        except TypeError:
            continue
        _attentes[a.id] = a
    if isinstance(brut, dict) and isinstance(brut.get("limite"), dict):
        _limite.update(brut["limite"])


def _sauver() -> None:
    gardees = sorted(_attentes.values(), key=lambda a: a.cree)[-30:]
    try:
        f = fichier()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"limite": _limite, "attentes": [asdict(a) for a in gardees]}, ensure_ascii=False,
                                  indent=1), encoding="utf-8")
        tmp.replace(f)
        os.chmod(f, 0o600)
    except OSError as exc:
        logger.info("limite d'usage : état non écrit (%s)", exc)


def noter(source: str, jusqu_a: float | None = None, texte: str = "") -> float | None:
    """La limite est atteinte (source : cerveau, mission…). Garde l'heure la plus sûre connue. → heure de reprise."""
    _charger()
    if jusqu_a is None:
        jusqu_a = heure_reprise(texte)
    if jusqu_a is None and _limite.get("jusqu_a", 0) > time.time() and time.time() - _limite.get("vu", 0) < 6 * 3600:
        jusqu_a = _limite["jusqu_a"]                           # même limite, vue il y a peu avec son heure
    _limite.clear()
    _limite.update({"source": source, "jusqu_a": float(jusqu_a or 0), "vu": time.time(), "texte": str(texte or "")[:200]})
    logger.warning("limite d'usage atteinte (%s)%s", source,
                   f" · reprise vers {heure_fr(jusqu_a)}" if jusqu_a else " · heure de reprise inconnue")
    _sauver()
    return jusqu_a or None


def limite_recente(fenetre_s: float = 120.0) -> bool:
    """Une limite vient-elle d'être notée (pendant ce tour) ?"""
    _charger()
    return bool(_limite) and time.time() - float(_limite.get("vu", 0)) <= fenetre_s


def jusqu_a() -> float | None:
    _charger()
    a = float(_limite.get("jusqu_a") or 0)
    return a if a > time.time() else None


def reprise_a(jusqu: float | None = None) -> float:
    """L'heure de la relance : remise à zéro + une minute ; sans heure connue, maintenant + JARVIS_LIMITE_REPRISE_S
    (0 si ce réglage vaut 0 : pas de relance automatique)."""
    if jusqu:
        return max(jusqu, time.time()) + MARGE_S
    d = defaut_s()
    return time.time() + d if d else 0.0


def phrase(a: float, *, mission: str = "") -> str:
    """La phrase dite au propriétaire."""
    quand = f"je reprends {'à ' if not heure_fr(a).startswith(('demain', 'le ')) else ''}{heure_fr(a)}" if a else \
        "je ne sais pas encore quand elle se lève"
    if mission:
        return f"La mission « {mission} » a atteint ma limite d'usage : {quand}, là où elle en était."
    return f"J'ai atteint ma limite d'usage : {quand}, et je garde votre demande." if a else \
        f"J'ai atteint ma limite d'usage et {quand} : votre demande est gardée, redemandez-la-moi plus tard."


# ── Garder, programmer, relancer, annuler ────────────────────────────────────────────────────────────────────────────
def _armer(a: Attente) -> None:
    ancien = _minuteurs.pop(a.id, None)
    if ancien is not None:
        ancien.cancel()
    if a.etat != ATTENTE or not a.a:
        return
    try:
        boucle = asyncio.get_running_loop()
    except RuntimeError:
        return                                       # hors du Core (outil appelé seul) : réarmé au prochain démarrage
    _minuteurs[a.id] = boucle.call_later(max(0.0, a.a - time.time()), lambda: boucle.create_task(relancer(a.id)))


def garder(quoi: str, cible: str, a: float, titre: str = "") -> Attente:
    """Garde une demande (ou une mission) pour la relancer à `a`. Une seule attente par cible : la même demande gardée
    deux fois garde la première. Pour le cerveau, seule la DERNIÈRE demande compte (une nouvelle remplace l'ancienne)."""
    _charger()
    for x in _attentes.values():
        if x.etat == ATTENTE and x.quoi == quoi and (x.cible == cible or quoi == "cerveau"):
            if x.cible != cible:
                x.cible, x.titre = cible, titre
            x.a = a or x.a
            _armer(x)
            _sauver()
            return x
    x = Attente(id=f"rep-{secrets.token_hex(3)}", quoi=quoi, cible=cible, a=a, titre=titre[:120])
    _attentes[x.id] = x
    _armer(x)
    _sauver()
    logger.info("limite d'usage · %s gardée (%s) · relance %s", quoi, x.id, heure_fr(a) if a else "manuelle")
    return x


def en_attente() -> list[Attente]:
    _charger()
    return sorted((a for a in _attentes.values() if a.etat == ATTENTE), key=lambda a: a.a or float("inf"))


async def relancer(ident: str) -> bool:
    """L'heure est venue : la demande repart, une seule fois. → relancée ?"""
    _charger()
    a = _attentes.get(ident)
    _minuteurs.pop(ident, None)
    if a is None or a.etat != ATTENTE:
        return False
    a.etat = RELANCEE
    _sauver()
    fn = RELANCES.get(a.quoi) or (_relancer_cerveau if a.quoi == "cerveau" else None)
    if fn is None:
        logger.info("limite d'usage · %s : rien pour relancer « %s »", a.id, a.quoi)
        return False
    logger.info("limite d'usage · %s relancée (%s)", a.id, a.quoi)
    try:
        r = fn(a)
        if asyncio.iscoroutine(r):
            await r
    except Exception:  # noqa: BLE001 — une relance ratée ne casse rien d'autre
        logger.exception("limite d'usage : relance %s", a.id)
        return False
    return True


def annuler(ident: str = "", *, quoi: str = "") -> list[Attente]:
    """Annule une reprise (son identifiant), toutes celles d'un genre (`quoi`), ou toutes. → celles annulées."""
    _charger()
    out = []
    for a in en_attente():
        if (ident and a.id != ident) or (quoi and a.quoi != quoi):
            continue
        a.etat = ANNULEE
        if (h := _minuteurs.pop(a.id, None)) is not None:
            h.cancel()
        out.append(a)
    if out:
        _sauver()
        for a in out:
            if a.quoi == "mission" and (fn := RELANCES.get("mission_annulee")):
                try:
                    fn(a)
                except Exception:  # noqa: BLE001
                    pass
    return out


def rearmer() -> int:
    """Au démarrage du Core : les reprises gardées sont réarmées (une heure passée part tout de suite). → combien."""
    _charger()
    n = 0
    for a in en_attente():
        if a.a:
            if a.a < time.time():
                a.a = time.time() + MARGE_S                      # passée pendant l'arrêt : une minute de battement
            _armer(a)
            n += 1
    if n:
        _sauver()
    return n


def reset() -> None:
    """Remise à zéro (tests)."""
    global _charge
    for h in _minuteurs.values():
        h.cancel()
    _minuteurs.clear()
    _attentes.clear()
    _limite.clear()
    _charge = False


# ── Le cerveau de la conversation ────────────────────────────────────────────────────────────────────────────────────
def demande_du_proprietaire(prompt: str) -> str:
    """Le texte dit par le propriétaire dans la demande envoyée au cerveau ("" pour une consigne interne)."""
    p = str(prompt or "")
    if "Consigne interne" in p[:600] or MARQUE in p[:600]:
        return ""
    return p.rsplit("L'utilisateur dit :", 1)[-1].strip()[:1500]


def apres_echec(prompt: str) -> str | None:
    """Le cerveau n'a pas répondu : si c'est la limite d'usage, la demande est gardée et la phrase à dire est rendue ;
    sinon None (la réponse d'échec habituelle reste)."""
    if not limite_recente():
        return None
    a = reprise_a(jusqu_a())
    demande = demande_du_proprietaire(prompt)
    if demande:
        garder("cerveau", demande, a, titre=demande[:60])
        try:
            from . import evenements

            evenements.publier("cerveau", "limite_usage", phrase(a), priorite=1, cle=f"limite|{int(a)}")
        except Exception:  # noqa: BLE001
            pass
    return phrase(a) if demande else None


def apres_reussite(prompt: str) -> None:
    """Le cerveau a répondu à une demande du propriétaire : il a repris la main, la reprise gardée est annulée."""
    if MARQUE in str(prompt or "")[:600] or not demande_du_proprietaire(prompt):
        return
    if annules := annuler(quoi="cerveau"):
        logger.info("limite d'usage · reprise annulée : le propriétaire a repris la main (%s)", annules[0].id)
    if _limite:
        _limite.clear()
        _sauver()


def consigne_relance(a: Attente) -> str:
    quand = time.strftime("%H h %M", time.localtime(a.cree))
    return (f"{MARQUE} — consigne interne, pas une nouvelle phrase du propriétaire.] Ta limite d'usage est levée. À "
            f"{quand}, le propriétaire t'avait demandé : « {a.cible} ». Tu lui avais dit que tu reprendrais : fais-le "
            "maintenant, comme s'il venait de le dire, en commençant par une phrase courte (« Ma limite est levée, je "
            "reprends votre demande. »). Si elle n'a plus de sens, dis-le en une phrase. Une action sensible demande "
            "toujours son accord, comme d'habitude.")


def _relancer_cerveau(a: Attente) -> None:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.prompt is None:
        logger.info("limite d'usage · %s : pas de bureau pour relancer", a.id)
        return
    ui_hook.prompt(consigne_relance(a))


__all__ = ["est_limite", "heure_reprise", "depuis_evenement", "heure_fr", "noter", "limite_recente", "jusqu_a",
           "reprise_a", "phrase", "garder", "en_attente", "relancer", "annuler", "rearmer", "apres_echec",
           "apres_reussite", "consigne_relance", "Attente", "RELANCES", "MARQUE"]
