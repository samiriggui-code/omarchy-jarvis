"""Les évènements des modules (13/10, §5.2 du cahier des charges) : un module signale, Jarvis prend la parole.

Un module (le veilleur du réseau, Plex, une mission, demain Frigate, l'imprimante 3D, la voiture) PUBLIE un évènement :
source, type, texte à dire, priorité de 1 à 5. Il ne parle jamais lui-même. L'abonné du bureau (`desktop/proactive.py`)
décide : annonce à voix haute quand Jarvis est libre, gardé pour le retour du propriétaire s'il est absent, et, s'il est
absent et que la priorité est haute (4 ou 5), notification sur son téléphone par ntfy quand ntfy est en place.

- Le même évènement (même `cle`) n'est publié qu'une fois par fenêtre de `JARVIS_EVENEMENTS_REPOS` secondes (300).
- Le texte passe par la garde mémoire et le masquage du mode tournage avant d'être gardé ou dit.
- Les derniers évènements restent en mémoire (`historique`) et dans `~/.local/state/jarvis/evenements.jsonl`, pour
  l'outil `evenements` (« qu'est-ce qui s'est passé ? »).
- Un module hors du Core publie par `POST /v1/events` (port local 8766 du Core, non relayé par nginx ; jeton du salon
  exigé, route fermée sans jeton, comme la passerelle) : {"source", "type", "texte", "priorite", "cle"}.
- `publier` se rappelle de n'importe quel fil (thread) : les abonnés sont appelés dans la boucle du Core.
- Ce module n'importe pas le SDK de Claude (le veilleur le charge au démarrage : 3 s de boucle bloquée le 14/10) ;
  l'outil `evenements` est dans `evenements_tools.py`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

logger = logging.getLogger("jarvis.evenements")

JOURNAL = Path.home() / ".local/state/jarvis/evenements.jsonl"
_GARDES = 200                               # évènements gardés en mémoire
_HISTO: deque["Evenement"] = deque(maxlen=_GARDES)
_DERNIERS: dict[str, float] = {}            # cle → instant de la dernière publication
_VERROU = threading.Lock()
_ABONNES: list[Callable[["Evenement"], Awaitable[None] | None]] = []
_boucle: asyncio.AbstractEventLoop | None = None


@dataclass
class Evenement:
    source: str                             # le module : reseau, plex, mission, frigate, imprimante…
    type: str                               # nouvel_appareil, hors_ligne, de_retour, terminee…
    texte: str                              # la phrase à dire, déjà en français
    priorite: int = 3                       # 1 note silencieuse · 3 annonce · 4-5 alerte (téléphone si absent)
    cle: str = ""                           # anti-répétition (défaut : source + type + texte)
    quand: float = field(default_factory=time.time)
    donnees: dict[str, Any] = field(default_factory=dict)


def _filtrer(texte: str) -> str:
    texte = str(texte or "")
    try:
        from jarvis_core.socle.securite.memory_guard import sanitize

        texte = sanitize(texte, source="evenement")
    except Exception:  # noqa: BLE001
        pass
    try:
        from jarvis_core.socle.securite.privacy import scrub_text

        texte = scrub_text(texte) or texte
    except Exception:  # noqa: BLE001
        pass
    return texte.strip()


def repos_s() -> float:
    try:
        return float(os.environ.get("JARVIS_EVENEMENTS_REPOS", "300"))
    except ValueError:
        return 300.0


def abonner(fn: Callable[[Evenement], Awaitable[None] | None], boucle: asyncio.AbstractEventLoop | None = None) -> None:
    """Un abonné reçoit chaque évènement publié, dans la boucle du Core (celle de l'appel, ou `boucle`)."""
    global _boucle
    if boucle is None:
        try:
            boucle = asyncio.get_running_loop()
        except RuntimeError:
            boucle = None
    _boucle = boucle or _boucle
    if fn not in _ABONNES:
        _ABONNES.append(fn)


def desabonner(fn: Callable[[Evenement], Awaitable[None] | None]) -> None:
    if fn in _ABONNES:
        _ABONNES.remove(fn)


def _livrer(ev: Evenement) -> None:
    for fn in list(_ABONNES):
        try:
            r = fn(ev)
            if asyncio.iscoroutine(r):
                asyncio.ensure_future(r)
        except Exception as exc:  # noqa: BLE001 — un abonné en panne ne coupe pas les autres
            logger.warning("évènement : abonné en échec (%s)", type(exc).__name__)


def publier(source: str, type_: str, texte: str, priorite: int = 3, cle: str = "", **donnees: Any) -> Evenement | None:
    """Publie un évènement. Rend None s'il est vide ou répété dans la fenêtre de repos. Ne lève jamais."""
    texte = _filtrer(texte)[:600]
    if not texte:
        return None
    try:
        priorite = max(1, min(5, int(priorite)))
    except (TypeError, ValueError):
        priorite = 3
    ev = Evenement(source=str(source or "inconnu")[:40], type=str(type_ or "info")[:40], texte=texte,
                   priorite=priorite, cle=str(cle or f"{source}|{type_}|{texte}")[:200], donnees=donnees)
    with _VERROU:
        avant = _DERNIERS.get(ev.cle)
        if avant is not None and ev.quand - avant < repos_s():
            return None
        _DERNIERS[ev.cle] = ev.quand
        if len(_DERNIERS) > 2000:           # les vieilles clés partent
            for k in sorted(_DERNIERS, key=_DERNIERS.get)[:1000]:
                _DERNIERS.pop(k, None)
        _HISTO.append(ev)
    logger.info("évènement · %s/%s · p%d · « %s »", ev.source, ev.type, ev.priorite, ev.texte[:80])
    try:
        JOURNAL.parent.mkdir(parents=True, exist_ok=True)
        ligne = asdict(ev)
        ligne.pop("donnees", None)          # les données brutes d'un module ne vont pas sur le disque
        with JOURNAL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        os.chmod(JOURNAL, 0o600)
    except OSError:
        pass
    boucle = _boucle
    if boucle is not None and boucle.is_running():
        try:
            if asyncio.get_running_loop() is boucle:
                _livrer(ev)
                return ev
        except RuntimeError:
            pass
        boucle.call_soon_threadsafe(_livrer, ev)
    else:
        _livrer(ev)
    return ev


def historique(n: int = 20, depuis_s: float | None = None) -> list[Evenement]:
    """Les derniers évènements, du plus récent au plus ancien."""
    limite = time.time() - depuis_s if depuis_s else 0
    with _VERROU:
        evs = [e for e in _HISTO if e.quand >= limite]
    return list(reversed(evs))[:n]


def http(data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """`POST /v1/events` : un module hors du Core publie. (code HTTP, réponse)."""
    if not isinstance(data, dict) or not str(data.get("texte") or "").strip():
        return 400, {"ok": False, "error": "texte manquant"}
    ev = publier(str(data.get("source") or "externe"), str(data.get("type") or "info"), str(data["texte"]),
                 priorite=data.get("priorite", 3), cle=str(data.get("cle") or ""))
    return 200, {"ok": True, "publie": ev is not None, "raison": "" if ev else "répété ou vide"}


__all__ = ["Evenement", "abonner", "desabonner", "historique", "http", "publier"]
