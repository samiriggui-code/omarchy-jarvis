"""La mémoire unique de Jarvis : retenir, rappeler, chercher, oublier, à une portée (foyer, personne, projet,
conversation). Elle ne stocke rien elle-même : elle aiguille vers les adaptateurs (`adaptateurs.py`).

    retenir(portee, texte, genre=…)   foyer ou projet → journal des décisions ; personne → people.json, ou le carnet du
                                      persona quand la portée nomme un `expert` ; conversation → refusé (le fil est
                                      écrit par la boucle de la voix, tour par tour) ; `vers=` force un adaptateur
    rappeler(portee, limite)          les derniers souvenirs de cette portée et de celles qu'elle contient
    chercher(texte, portee, limite)   par MOTS (pas par le sens), dans tous les stockages de la portée, sans doublon
    oublier(id)                       seulement là où un oubli existe déjà (foyer_v2, pierre tombale) ; ailleurs, refusé :
                                      rien n'est jamais supprimé du journal, des proches ni des carnets

Les gardes restent là où elles sont : chaque stockage passe déjà le texte par `memory_guard` avant de l'écrire.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from jarvis_core.memoire.adaptateurs import Adaptateur, par_defaut
from jarvis_core.memoire.modele import CONVERSATION, FOYER, FOYER_N, PERSONNE, Portee, Souvenir, mots
from jarvis_core.socle.erreurs import CodeErreur, JarvisError

logger = logging.getLogger("jarvis.memoire")


class Memoire:
    def __init__(self, adaptateurs: Sequence[Adaptateur] | None = None) -> None:
        self.adaptateurs: list[Adaptateur] = list(adaptateurs if adaptateurs is not None else par_defaut())

    def adaptateur(self, nom: str) -> Adaptateur:
        for a in self.adaptateurs:
            if a.nom == nom:
                return a
        raise JarvisError(CodeErreur.INTERNE, f"mémoire : aucun stockage « {nom} »")

    def _pour_ecrire(self, portee: Portee, vers: str) -> Adaptateur:
        if vers:
            a = self.adaptateur(vers)
            if not a.ecrit or portee.niveau not in a.niveaux:
                raise JarvisError(CodeErreur.OUTIL, f"mémoire : « {vers} » ne garde pas la portée {portee}")
            return a
        if portee.niveau == CONVERSATION:
            raise JarvisError(CodeErreur.OUTIL, "mémoire : le fil de conversation s'écrit tour par tour, pas ici")
        if portee.niveau == PERSONNE:
            return self.adaptateur("carnets" if portee.expert else "proches")
        return self.adaptateur("decisions")

    def retenir(self, portee: Portee, texte: str, *, genre: str = "fait", vers: str = "", **meta: Any) -> Souvenir:
        """Range `texte` à cette portée. Lève ValueError si le stockage le refuse (texte vide après la garde…)."""
        return self._pour_ecrire(portee, vers).retenir(portee, texte, genre, meta)

    def _servent(self, portee: Portee) -> list[Adaptateur]:
        return [a for a in self.adaptateurs if portee.niveau == FOYER_N or portee.niveau in a.niveaux]

    def rappeler(self, portee: Portee = FOYER, limite: int = 10) -> list[Souvenir]:
        out: list[Souvenir] = []
        for a in self._servent(portee):
            out += _sans_panne(a, "rappeler", lambda a=a: a.rappeler(portee, limite))
        return sorted(out, key=lambda s: s.date, reverse=True)[:limite]

    def chercher(self, texte: str, portee: Portee = FOYER, limite: int = 8) -> list[Souvenir]:
        """Chaque stockage donne ses meilleurs ; on les prend à tour de rôle, sans doublon de texte."""
        if not mots(texte):
            return []
        listes = [
            _sans_panne(a, "chercher", lambda a=a: a.chercher(texte, portee, limite)) for a in self._servent(portee)
        ]
        out: list[Souvenir] = []
        vus: set[str] = set()
        for rang in range(max((len(x) for x in listes), default=0)):
            for liste in listes:
                if rang < len(liste):
                    s = liste[rang]
                    cle = " ".join(s.texte.split())[:300]
                    if cle and cle not in vus:
                        vus.add(cle)
                        out.append(s)
        return out[:limite]

    def oublier(self, ident: str) -> bool:
        nom, _, local = str(ident).partition(":")
        a = self.adaptateur(nom)
        if not a.oublie:
            raise JarvisError(CodeErreur.GARDE, f"mémoire : « {nom} » n'oublie jamais (rien n'y est supprimé)")
        return a.oublier(local)


def _sans_panne(a: Adaptateur, quoi: str, appel: Any) -> list[Souvenir]:
    """Un stockage en panne (fichier illisible, index absent) ne prive pas la réponse des autres."""
    try:
        return list(appel())
    except Exception as exc:  # noqa: BLE001 — journalisé, jamais muet
        logger.warning("mémoire · %s · %s : %s", a.nom, quoi, exc)
        return []


_defaut: list[Memoire] = []


def memoire() -> Memoire:
    """La mémoire de Jarvis, construite au premier appel."""
    if not _defaut:
        _defaut.append(Memoire())
    return _defaut[0]
