"""Découper un document en passages (porté d'Octop, `chunk.py`) : des fenêtres de taille fixe qui se chevauchent.

Adapté : chaque passage garde sa page (pour la citation), et la coupe recule jusqu'au dernier blanc de la fenêtre (fin
de paragraphe d'abord, sinon de phrase, sinon un espace) tant qu'elle reste dans son dernier quart : un mot n'est
jamais coupé en deux. Les blancs répétés sont réduits ; les lignes vides restent (elles séparent les paragraphes).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

TAILLE = 1000  # caractères par passage
CHEVAUCHEMENT = 150


@dataclass(frozen=True)
class Morceau:
    page: int  # 0 : document sans pages
    texte: str


def _propre(texte: str) -> str:
    texte = re.sub(r"[ \t\f\v ]+", " ", texte)
    texte = re.sub(r" *\n *", "\n", texte)
    return re.sub(r"\n{3,}", "\n\n", texte).strip()


def _fin(texte: str, debut: int, taille: int) -> int:
    fin = debut + taille
    if fin >= len(texte):
        return len(texte)
    plancher = debut + (taille * 3) // 4
    for sep in ("\n\n", ". ", "\n", " "):
        i = texte.rfind(sep, plancher, fin)
        if i > plancher:
            return i + len(sep)
    return fin


def decouper(texte: str, *, taille: int = TAILLE, chevauchement: int = CHEVAUCHEMENT) -> list[str]:
    """Des fenêtres qui se chevauchent de `chevauchement` caractères (à peu près : la coupe tombe sur un blanc)."""
    if taille <= 0 or not 0 <= chevauchement < taille:
        raise ValueError("taille positive, chevauchement entre 0 et la taille")
    texte = _propre(texte)
    sortie: list[str] = []
    debut = 0
    while debut < len(texte):
        fin = _fin(texte, debut, taille)
        if morceau := texte[debut:fin].strip():
            sortie.append(morceau)
        if fin >= len(texte):
            break
        suivant = max(fin - chevauchement, debut + 1)
        espace = texte.find(" ", suivant, fin)  # reprendre au début d'un mot
        debut = espace + 1 if espace != -1 else suivant
    return sortie


def morceaux(pages: list[tuple[int, str]], **kw: int) -> list[Morceau]:
    """Les passages de toutes les pages, dans l'ordre, chacun avec sa page."""
    return [Morceau(p, t) for p, texte in pages for t in decouper(texte, **kw)]
