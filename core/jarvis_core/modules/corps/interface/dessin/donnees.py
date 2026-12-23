"""Les données neutres du dessin (21/12) : ce qu'un fournisseur produit, sans rien savoir d'Archify.

Un fournisseur remplit un `Donnees` ; un traducteur (`traducteurs.py`) le change en candidat Archify pour un mode. Les
identifiants sont libres ici (clé du fournisseur) : le traducteur les rend sûrs pour Archify.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Ce que les traducteurs comprennent dans `Noeud.genre` (le type de composant ou d'état d'Archify, selon le mode).
GENRES_COMPOSANT = ("frontend", "backend", "database", "cloud", "security", "messagebus", "external")
GENRES_ETAT = ("start", "active", "waiting", "decision", "success", "failure", "neutral", "external")
GENRES_EVENEMENT = ("default", "change", "alert", "action", "recovery")


@dataclass
class Attribut:
    """Une colonne d'une entité (ERD) : nom, type, clés (« pk », « fk », « uk », ou plusieurs : « pk,fk ») et, pour une
    fk, « table.colonne » visée."""
    nom: str
    type: str = ""
    cle: str = ""
    ref: str = ""


@dataclass
class Noeud:
    id: str
    label: str
    sous: str = ""
    detail: str = ""
    parent: str | None = None            # arbre
    genre: str = ""                      # composant (flux, séquence) ou état (cycle de vie)
    etape: int = 0                       # colonne d'un flux de données
    groupe: str = ""                     # étiquette de regroupement
    attributs: list[Attribut] = field(default_factory=list)   # ERD
    replie: bool = False
    fort: bool = False


@dataclass
class Lien:
    de: str
    vers: str
    label: str = ""
    detail: str = ""
    plusieurs: bool = False              # ERD : côté « de » multiple (sinon un seul)
    optionnel: bool = False


@dataclass
class Evenement:
    id: str
    quand: float                         # instant (secondes depuis 1970)
    titre: str
    detail: str = ""
    voie: str = ""
    genre: str = "default"


@dataclass
class Donnees:
    titre: str
    sous_titre: str = ""
    noeuds: list[Noeud] = field(default_factory=list)
    liens: list[Lien] = field(default_factory=list)       # transitions, flux, messages (dans l'ordre), relations
    evenements: list[Evenement] = field(default_factory=list)
    voies: list[tuple[str, str]] = field(default_factory=list)   # chronologie : (id, libellé)
    etapes: list[str] = field(default_factory=list)       # flux de données : les colonnes
    chemin: list[str] = field(default_factory=list)       # cycle de vie : le chemin principal
    cartes: list[dict[str, Any]] = field(default_factory=list)   # encadrés Archify (dot, title, items)


def court(s: Any, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"
