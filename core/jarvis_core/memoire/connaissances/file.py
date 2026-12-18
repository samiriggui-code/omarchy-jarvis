"""La file d'indexation (porté d'Octop, `jobs.py`) : UN fil à part, un document à la fois.

Octop gardait un seul document en vol (la lecture et l'OCR prennent de la mémoire) ; ici de même, avec une pause entre
deux documents pour laisser souffler le processeur (le calcul des vecteurs est lourd sur ce PC). Le Core n'attend
jamais : `soumettre` range la demande et rend la main. Au premier usage, les documents restés « en attente » ou « en
cours » (Core arrêté pendant l'indexation) sont repris.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any

logger = logging.getLogger("jarvis.connaissances")

PAUSE_S = 0.5
_FILE: queue.Queue[tuple[str, str]] = queue.Queue()
_PREVUS: set[tuple[str, str]] = set()
_ETAT: dict[str, Any] = {"fil": None, "en_cours": "", "repris": False}
_VERROU = threading.Lock()


def soumettre(base: str, doc_id: str) -> None:
    with _VERROU:
        if (base, doc_id) in _PREVUS:
            return
        _PREVUS.add((base, doc_id))
    _FILE.put((base, doc_id))
    demarrer()


def _travailler() -> None:
    from . import bases

    while True:
        base, doc_id = _FILE.get()
        with _VERROU:
            _PREVUS.discard((base, doc_id))
        _ETAT["en_cours"] = f"{base}/{doc_id}"
        try:
            d = bases.indexer(base, doc_id)
            logger.info(
                "connaissances · %s/%s (%s) : %s, %s passages",
                base,
                doc_id,
                d.get("titre"),
                d.get("etat"),
                d.get("passages"),
            )
        except Exception:
            logger.exception("connaissances · %s/%s : la file continue", base, doc_id)
        finally:
            _ETAT["en_cours"] = ""
            _FILE.task_done()
        time.sleep(PAUSE_S)


def demarrer() -> None:
    with _VERROU:
        fil = _ETAT["fil"]
        if fil is None or not fil.is_alive():
            fil = threading.Thread(target=_travailler, name="jarvis-connaissances", daemon=True)
            _ETAT["fil"] = fil
            fil.start()
        reprendre = not _ETAT["repris"]
        _ETAT["repris"] = True
    if reprendre:
        _reprendre()


def _reprendre() -> None:
    from .index import ATTENTE, COURS, Index, existantes

    for base in existantes():
        try:
            for d in Index(base).documents():
                if d["etat"] in (ATTENTE, COURS):
                    soumettre(base, d["id"])
        except Exception:
            logger.exception("connaissances · reprise de la base %s", base)


def etat() -> dict[str, Any]:
    return {"attente": _FILE.qsize(), "en_cours": _ETAT["en_cours"]}


def attendre(delai: float) -> bool:
    """Vrai quand la file est vide et rien n'est en cours (tests, import) ; faux au-delà du délai."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if _FILE.unfinished_tasks == 0:
            return True
        time.sleep(0.02)
    return False
