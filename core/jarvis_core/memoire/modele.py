"""Le modèle de la mémoire unique (étape 8b, décision E12) : une portée hiérarchique et un souvenir.

    foyer                 tout ce que Jarvis sait (la racine : elle contient toutes les autres portées)
      personne:<clé>      un proche (people.json) ; avec `expert` : le carnet d'un persona pour ce proche
      projet:<nom>        un projet (décisions du journal, notes de dépôt)
      conversation:<id>   une session du fil (les tours échangés)

Une portée vide de clé (`Portee("projet")`) désigne tout son niveau : tous les projets, tous les proches.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jarvis_core.socle.util.texte import plier

FOYER_N, PERSONNE, PROJET, CONVERSATION = "foyer", "personne", "projet", "conversation"
NIVEAUX: tuple[str, ...] = (FOYER_N, PERSONNE, PROJET, CONVERSATION)


def _pli(t: str) -> str:
    return " ".join(plier(str(t or "")).split())


@dataclass(frozen=True)
class Portee:
    """Où ranger ou chercher : un niveau, une clé (vide = tout le niveau), un expert (persona) facultatif."""

    niveau: str = FOYER_N
    cle: str = ""
    expert: str = ""

    def __post_init__(self) -> None:
        if self.niveau not in NIVEAUX:
            raise ValueError(f"niveau de mémoire inconnu « {self.niveau} » ({', '.join(NIVEAUX)})")

    @classmethod
    def personne(cls, cle: str = "", *, expert: str = "") -> Portee:
        return cls(PERSONNE, str(cle or "").strip(), str(expert or "").strip())

    @classmethod
    def projet(cls, nom: str = "") -> Portee:
        return cls(PROJET, str(nom or "").strip())

    @classmethod
    def conversation(cls, session: str = "") -> Portee:
        return cls(CONVERSATION, str(session or "").strip())

    def contient(self, autre: Portee) -> bool:
        """Le foyer contient tout ; sinon même niveau, et même clé / même expert quand ils sont donnés."""
        if self.niveau == FOYER_N:
            return True
        if autre.niveau != self.niveau:
            return False
        if self.cle and _pli(self.cle) != _pli(autre.cle):
            return False
        return not self.expert or _pli(self.expert) == _pli(autre.expert)

    def __str__(self) -> str:
        return ":".join(x for x in (self.niveau, self.cle, self.expert) if x)


FOYER = Portee()


@dataclass(frozen=True)
class Souvenir:
    """Ce que la mémoire rend : le texte, sa portée, son genre, sa date, l'adaptateur et la référence d'origine.

    `id` est « <adaptateur>:<identifiant local> » : `Memoire.oublier(id)` sait à qui le demander."""

    id: str
    texte: str
    portee: Portee
    genre: str = ""
    date: str = ""
    origine: str = ""
    ref: str = ""
    meta: dict[str, Any] = field(default_factory=dict, compare=False)


def mots(texte: str) -> list[str]:
    """Les mots pliés (sans accents, minuscules) d'une recherche, les mots d'une lettre retirés."""
    return [m for m in _pli(texte).replace("'", " ").split() if len(m) > 1]


def correspond(requete: list[str], *textes: str) -> bool:
    """Vrai si tous les mots de la requête sont dans les textes (pliés)."""
    corps = _pli(" ".join(textes))
    return bool(requete) and all(m in corps for m in requete)
