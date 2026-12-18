"""Le garde-fou anti-boucle (brique B1 de docs/FEUILLE-DE-ROUTE-MOTEUR.md) : un cerveau qui tourne en rond est arrêté.

Idée reprise du `loop_guard.py` d'OpenJarvis, pas son code ni ses seuils (voir `boucles.toml`, calibré sur le fil).
Trois signes, cherchés dans la suite des appels d'UNE demande (ou d'une mission de fond) :

  1. la rafale : le même appel (même outil, mêmes paramètres) refait à la suite ;
  2. le cycle : les mêmes 2 ou 3 appels qui reviennent dans le même ordre ;
  3. le plafond : un même outil appelé un très grand nombre de fois, quels que soient ses paramètres.

    juger(suite, appel, seuils) -> raison      # pure : « » quand tout va bien, sinon le texte rendu au modèle

Ce module ne décide de rien seul : la garde (`garde.crochet`) l'appelle APRÈS sa propre décision, pour un appel qu'elle
laisserait passer. Coupé par défaut (`securite.anti_boucle`, JARVIS_ANTI_BOUCLE) : la garde se comporte alors
exactement comme avant. Une demande ordinaire repart de zéro à chaque tour (`garde.fixer_origine` vide `TOUR`) ; une
mission de fond garde sa propre suite, bornée par une fenêtre.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from jarvis_core.socle.util.env import lire_bool

logger = logging.getLogger("jarvis.garde")

SEUILS_FICHIER = Path(__file__).resolve().parent / "boucles.toml"
PERIODES = (2, 3)  # longueurs de cycle cherchées

# Textes rendus au modèle quand un appel est refusé (même forme que ceux de la garde : « RIEN N'EST FAIT : … »).
TEXTE_RAFALE = (
    "RIEN N'EST FAIT : {outil} vient d'être appelé {n} fois de suite avec exactement les mêmes paramètres. Le refaire "
    "ne changera rien : sers-toi du résultat déjà reçu, ou dis simplement ce qui bloque."
)
TEXTE_CYCLE = (
    "RIEN N'EST FAIT : les mêmes appels d'outils reviennent en boucle ({outils}). Arrête la série : réponds avec ce "
    "que tu as déjà, ou dis simplement ce qui bloque."
)
TEXTE_PLAFOND = (
    "RIEN N'EST FAIT : {outil} a déjà été appelé {n} fois pendant cette demande, c'est le plafond. Réponds avec ce que "
    "tu as déjà, ou dis simplement ce qui reste à faire."
)


@dataclass(frozen=True)
class Seuils:
    rafale_max: int = 6
    cycles_max: int = 3
    par_outil_max: int = 30
    fenetre: int = 60
    exceptions: dict[str, dict[str, int]] = field(default_factory=dict)  # nom court de l'outil → seuils propres

    def pour(self, outil: str) -> Seuils:
        """Les seuils de CET outil : ceux de tous, corrigés par son exception s'il en a une."""
        propres = self.exceptions.get(nom_court(outil))
        if not propres:
            return self
        return replace(
            self,
            rafale_max=propres.get("rafale_max", self.rafale_max),
            cycles_max=propres.get("cycles_max", self.cycles_max),
            par_outil_max=propres.get("par_outil_max", self.par_outil_max),
        )


_REGLABLES = ("rafale_max", "cycles_max", "par_outil_max", "fenetre")
_PAR_OUTIL = ("rafale_max", "cycles_max", "par_outil_max")  # ce qu'une exception peut changer (la fenêtre est commune)


def charger_seuils(chemin: Path = SEUILS_FICHIER) -> Seuils:
    """Les seuils du fichier ; lève ValueError s'il est faux (clé inconnue, valeur qui n'est pas un entier ≥ 1)."""
    import tomllib

    doc = tomllib.loads(chemin.read_text(encoding="utf-8"))

    def entiers(table: dict[str, Any], ou: str, permis: tuple[str, ...] = _REGLABLES) -> dict[str, int]:
        for cle, v in table.items():
            if cle not in permis or isinstance(v, bool) or not isinstance(v, int) or v < 1:
                raise ValueError(f"{ou} : « {cle} » doit être l'un de {permis}, entier d'au moins 1")
        return dict(table)

    exceptions: dict[str, dict[str, int]] = {}
    for e in doc.get("exception", []):
        outil = str(e.get("outil") or "")
        if not outil:
            raise ValueError("exception sans outil")
        exceptions[outil] = entiers({k: v for k, v in e.items() if k != "outil"}, f"exception {outil}", _PAR_OUTIL)
    communs = entiers(doc.get("seuils", {}), "seuils")
    defauts = Seuils()
    return Seuils(
        rafale_max=communs.get("rafale_max", defauts.rafale_max),
        cycles_max=communs.get("cycles_max", defauts.cycles_max),
        par_outil_max=communs.get("par_outil_max", defauts.par_outil_max),
        fenetre=communs.get("fenetre", defauts.fenetre),
        exceptions=exceptions,
    )


def seuils_ou_defauts(chemin: Path = SEUILS_FICHIER) -> Seuils:
    """Les seuils du fichier ; illisible ou faux : ceux du code, et une ligne au journal (la garde ne se coupe pas)."""
    try:
        return charger_seuils(chemin)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("anti-boucle · %s illisible (%s) : seuils par défaut", chemin.name, exc)
        return Seuils()


SEUILS = seuils_ou_defauts()


def actif() -> bool:
    return lire_bool("JARVIS_ANTI_BOUCLE", False)


def nom_court(outil: str) -> str:
    """mcp__satellites__android → android ; un outil intégré garde son nom."""
    return outil.rsplit("__", 1)[-1] if outil.startswith("mcp__") else outil


def empreinte(outil: str, args: dict[str, Any] | None) -> str:
    """Ce qui fait qu'un appel est « le même » : l'outil et ses paramètres, dans un ordre stable."""
    corps = json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{outil}\0{corps}".encode()).hexdigest()[:16]


Appel = tuple[str, str]  # (outil, empreinte)


def _rafale(suite: list[Appel]) -> int:
    """Combien de fois le DERNIER appel de la suite vient d'être fait d'affilée."""
    n = 0
    for a in reversed(suite):
        if a != suite[-1]:
            break
        n += 1
    return n


def _cycle(suite: list[Appel], tours: int) -> tuple[Appel, ...]:
    """Le cycle (2 ou 3 appels différents) que la suite vient de répéter `tours` fois d'affilée, sinon ()."""
    for p in PERIODES:
        if len(suite) < p * tours:
            continue
        queue = suite[-p * tours :]
        motif = tuple(queue[:p])
        if len(set(motif)) > 1 and all(queue[i] == motif[i % p] for i in range(len(queue))):
            return motif
    return ()


def juger(suite: list[Appel], appel: Appel, seuils: Seuils = SEUILS) -> str:
    """La raison de refuser `appel`, qui viendrait après `suite` ; « » s'il n'y a pas de boucle. Pure."""
    outil = appel[0]
    s = seuils.pour(outil)
    apres = [*suite, appel]
    if (n := _rafale(apres)) > s.rafale_max:
        return TEXTE_RAFALE.format(outil=nom_court(outil), n=n - 1)
    if sum(1 for o, _ in apres if o == outil) > s.par_outil_max:
        return TEXTE_PLAFOND.format(outil=nom_court(outil), n=s.par_outil_max)
    # Le cycle complet `cycles_max` fois, PUIS son premier appel qui recommence : c'est celui-là qu'on refuse.
    if (motif := _cycle(suite, s.cycles_max)) and appel == motif[0]:
        return TEXTE_CYCLE.format(outils=", ".join(dict.fromkeys(nom_court(o) for o, _ in motif)))
    return ""


class Suivi:
    """La suite des appels d'une demande, par agent (Jarvis « », ou un expert : chacun sa suite)."""

    def __init__(self, seuils: Seuils | None = None) -> None:
        self._seuils = seuils
        self._suites: dict[str, deque[Appel]] = {}

    def vider(self) -> None:
        self._suites.clear()

    def noter(self, outil: str, args: dict[str, Any] | None, agent: str = "") -> str:
        """Note l'appel et rend la raison de le refuser (« » : il passe). Coupé : ne note rien, ne refuse rien."""
        if not actif():
            return ""
        seuils = self._seuils or SEUILS
        suite = self._suites.setdefault(agent, deque(maxlen=seuils.fenetre))
        appel = (outil, empreinte(outil, args))
        raison = juger(list(suite), appel, seuils)
        if raison:
            logger.info("garde · %s refusé (boucle)", outil)
            return raison  # un appel refusé n'entre pas dans la suite : il n'a pas eu lieu
        suite.append(appel)
        return ""


# La suite de la demande en cours (voix, clavier, messagerie) : vidée à l'entrée de chaque tour par la garde.
TOUR = Suivi()
