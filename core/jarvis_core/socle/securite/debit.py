"""La limite de débit par outil (brique B2 de docs/FEUILLE-DE-ROUTE-MOTEUR.md) : pas de rafale d'envois ni de bascules.

Idée reprise du `rate_limiter.py` d'OpenJarvis (un seau à jetons par outil), pas son code ni ses limites (voir
`debit.toml`, calibré sur le fil). Ce que l'anti-boucle ne voit pas : une routine ou une autre IA qui appelle le même
outil sans arrêt, d'une demande à l'autre.

    Seaux.passer(cle, limite) -> attente       # 0.0 : l'appel passe ; sinon les secondes à attendre

Un seau par outil ET par provenance : ce qui est dit sur place (voix, clavier) ne paie jamais pour une routine, une
mission, un appareil ou une autre IA. Ce module ne décide de rien seul : la garde (`garde.limiter`) l'appelle là où
l'appel va vraiment partir, APRÈS sa décision. Coupé par défaut (`securite.debit_outils`, JARVIS_DEBIT_OUTILS).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis_core.socle.util.env import lire_bool

logger = logging.getLogger("jarvis.garde")

LIMITES_FICHIER = Path(__file__).resolve().parent / "debit.toml"
NIVEAUX = ("lecture", "action", "owner_gate", "critique")  # ceux de `registre.modules.NIVEAUX`

# Texte rendu au modèle quand un appel est refusé (même forme que ceux de la garde).
TEXTE_DEBIT = (
    "RIEN N'EST FAIT : {outil} a été appelé trop de fois en peu de temps. Attends {s} secondes avant de le rappeler, "
    "ou dis simplement où tu en es."
)


@dataclass(frozen=True)
class Limite:
    rafale: int  # appels permis d'un coup
    par_minute: int  # remplissage du seau


_DEFAUTS = {
    "lecture": Limite(60, 120),
    "action": Limite(20, 30),
    "owner_gate": Limite(6, 6),
    "critique": Limite(3, 3),
}


@dataclass(frozen=True)
class Limites:
    niveaux: dict[str, Limite] = field(default_factory=lambda: dict(_DEFAUTS))
    exceptions: dict[str, Limite] = field(default_factory=dict)  # nom court de l'outil → sa limite

    def pour(self, outil: str, niveau: str) -> Limite:
        """La limite de CET appel : celle de l'outil s'il a une exception, sinon celle de son niveau (inconnu : action)."""
        return self.exceptions.get(nom_court(outil)) or self.niveaux.get(niveau) or self.niveaux["action"]


def _limite(table: Any, ou: str) -> Limite:
    if not isinstance(table, dict) or set(table) != {"rafale", "par_minute"}:
        raise ValueError(f"{ou} : « rafale » et « par_minute », rien d'autre")
    for cle, v in table.items():
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ValueError(f"{ou} : « {cle} » doit être un entier d'au moins 1")
    return Limite(table["rafale"], table["par_minute"])


def charger_limites(chemin: Path = LIMITES_FICHIER) -> Limites:
    """Les limites du fichier ; lève ValueError s'il est faux (niveau inconnu, valeur qui n'est pas un entier ≥ 1)."""
    import tomllib

    doc = tomllib.loads(chemin.read_text(encoding="utf-8"))
    niveaux = dict(_DEFAUTS)
    for nom, table in doc.get("niveaux", {}).items():
        if nom not in NIVEAUX:
            raise ValueError(f"niveau inconnu : {nom}")
        niveaux[nom] = _limite(table, f"niveau {nom}")
    exceptions: dict[str, Limite] = {}
    for e in doc.get("exception", []):
        outil = str(e.get("outil") or "") if isinstance(e, dict) else ""
        if not outil:
            raise ValueError("exception sans outil")
        exceptions[outil] = _limite({k: v for k, v in e.items() if k != "outil"}, f"exception {outil}")
    return Limites(niveaux, exceptions)


def limites_ou_defauts(chemin: Path = LIMITES_FICHIER) -> Limites:
    """Les limites du fichier ; illisible ou faux : celles du code, et une ligne au journal (la garde ne se coupe pas)."""
    try:
        return charger_limites(chemin)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("débit · %s illisible (%s) : limites par défaut", chemin.name, exc)
        return Limites()


LIMITES = limites_ou_defauts()


def actif() -> bool:
    return lire_bool("JARVIS_DEBIT_OUTILS", False)


def nom_court(outil: str) -> str:
    return outil.rsplit("__", 1)[-1] if outil.startswith("mcp__") else outil


class Seaux:
    """Un seau à jetons par clé. `horloge` : `time.monotonic`, ou une horloge simulée dans les tests."""

    def __init__(self, horloge: Callable[[], float] = time.monotonic) -> None:
        self._horloge = horloge
        self._seaux: dict[str, tuple[float, float]] = {}  # clé → (jetons restants, instant du dernier compte)
        self._verrou = threading.Lock()  # l'accès MCP et le cerveau n'appellent pas depuis le même fil

    def vider(self) -> None:
        with self._verrou:
            self._seaux.clear()

    def passer(self, cle: str, limite: Limite) -> float:
        """Prend un jeton : 0.0 si l'appel passe, sinon les secondes à attendre pour le prochain jeton."""
        par_seconde = limite.par_minute / 60.0
        with self._verrou:
            maintenant = self._horloge()
            jetons, vu = self._seaux.get(cle, (float(limite.rafale), maintenant))
            jetons = min(float(limite.rafale), jetons + (maintenant - vu) * par_seconde)
            if jetons >= 1.0:
                self._seaux[cle] = (jetons - 1.0, maintenant)
                return 0.0
            self._seaux[cle] = (jetons, maintenant)
            return (1.0 - jetons) / par_seconde


SEAUX = Seaux()


def refus(outil: str, niveau: str, provenance: str, seaux: Seaux | None = None, limites: Limites | None = None) -> str:
    """La raison de refuser cet appel pour son débit ; « » s'il passe, ou si le réglage est coupé (rien n'est compté)."""
    if not actif():
        return ""
    attente = (seaux or SEAUX).passer(f"{provenance}:{nom_court(outil)}", (limites or LIMITES).pour(outil, niveau))
    if attente <= 0.0:
        return ""
    logger.info("garde · %s refusé (débit, %s)", outil, provenance)
    return TEXTE_DEBIT.format(outil=nom_court(outil), s=max(1, round(attente)))
