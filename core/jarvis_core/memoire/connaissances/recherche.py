"""Chercher dans les bases (porté d'Octop : `retrieve.py`, `rerank.py`, `citations.py`, adaptés).

Hybride : les plus proches par le SENS (vecteurs, du modèle qui a indexé chaque passage) et les meilleurs par les MOTS
(FTS5 : tous les mots, puis n'importe lequel avec leur racine, comme `brain/memoire_index.py`), fusionnés par rang
(RRF, k = 60). Reclassement simple, sans service extérieur (Octop appelait un /rerank distant) : la part des mots de la
question présents dans le passage relève son score, et un même document ne prend pas plus de PAR_DOCUMENT places.
Chaque résultat garde sa citation : base, document, page, passage.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from . import vecteurs
from .index import Index, chemin

logger = logging.getLogger("jarvis.connaissances")

CANDIDATS = 30
RRF_K = 60
PAR_DOCUMENT = 2
BUDGET = 6000  # caractères rendus au modèle (comme Octop)
EXTRAIT = 900


@dataclass(frozen=True)
class Trouve:
    base: str
    doc_id: str
    titre: str
    chemin: str
    page: int
    texte: str
    score: float
    etiquettes: tuple[str, ...] = field(default=())

    def citation(self) -> dict[str, object]:
        return {
            "base": self.base,
            "document": self.doc_id,
            "titre": self.titre,
            "page": self.page or None,
            "passage": " ".join(self.texte.split())[:280],
            "chemin": self.chemin,
            "score": round(self.score, 4),
        }


def _plier(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c))


def _mots(question: str) -> list[str]:
    from jarvis_core.brain import memoire_index

    return memoire_index._mots(question)


def requetes_fts(question: str) -> list[str]:
    from jarvis_core.brain import memoire_index

    mots = _mots(question)
    if not mots:
        return []
    return [" AND ".join(f'"{m}"*' for m in mots), " OR ".join(f'"{memoire_index._racine(m)}"*' for m in mots)]


def couverture(question: str, texte: str) -> float:
    """La part des mots de la question (par leur racine) présents dans le passage."""
    from jarvis_core.brain import memoire_index

    mots = _mots(question)
    if not mots:
        return 0.0
    corps = _plier(texte)
    return sum(memoire_index._racine(m) in corps for m in mots) / len(mots)


def _candidats(ix: Index, question: str) -> dict[int, float]:
    """Score RRF de chaque passage candidat de la base : par le sens (chaque modèle joignable) et par les mots."""
    listes: list[list[int]] = []
    dispo = vecteurs.disponibles()
    for modele in ix.modeles():
        if modele not in dispo:
            logger.info("connaissances · %s : %s injoignable, mots seulement", ix.base, modele)
            continue
        try:
            q = vecteurs.avec(modele, [question], vecteurs.REQUETE)[0]
        except vecteurs.Indisponible as exc:
            logger.warning("connaissances · %s", exc)
            continue
        listes.append([i for i, _ in ix.voisins(modele, q, CANDIDATS)])
    listes.append(ix.par_mots(requetes_fts(question), CANDIDATS))
    scores: dict[int, float] = {}
    for liste in listes:
        for rang, i in enumerate(liste):
            scores[i] = scores.get(i, 0.0) + 1.0 / (RRF_K + rang + 1)
    return scores


CLASSES = ("CP", "CE1", "CE2", "CM1", "CM2", "6e", "5e", "4e", "3e")


def _pour_la_classe(t: Trouve, classe: str) -> float:
    """1 pour sa classe ; un document d'une autre classe est écarté ; un passage qui ne parle que d'une autre classe recule."""
    if any(e in CLASSES for e in t.etiquettes) and classe not in t.etiquettes:
        return 0.0
    citees = {c for c in CLASSES if re.search(rf"\b{c}\b", t.texte)}
    return 1.35 if classe in citees else 0.55 if citees else 1.0


def chercher(question: str, bases: Sequence[str], k: int = 6, classe: str = "") -> list[Trouve]:
    question = " ".join(str(question or "").split())
    if not question or k <= 0:
        return []
    tous: list[Trouve] = []
    for base in dict.fromkeys(bases):
        if not chemin(base).exists():
            continue
        ix = Index(base)
        scores = _candidats(ix, question)
        for i, p in ix.passages(list(scores)).items():
            note = scores[i] * (1.0 + couverture(question, f"{p['titre']} {p['texte']}"))
            tous.append(
                Trouve(
                    base, p["doc_id"], p["titre"], p["chemin"], int(p["page"]), p["texte"], note, tuple(p["etiquettes"])
                )
            )
    if classe in CLASSES:
        tous = [replace(t, score=t.score * poids) for t in tous if (poids := _pour_la_classe(t, classe))]
    tous.sort(key=lambda t: t.score, reverse=True)
    garde: list[Trouve] = []
    par_doc: dict[tuple[str, str], int] = {}
    for t in tous:
        cle = (t.base, t.doc_id)
        if par_doc.get(cle, 0) < PAR_DOCUMENT:
            par_doc[cle] = par_doc.get(cle, 0) + 1
            garde.append(t)
        if len(garde) >= k:
            break
    return garde


def rendre(trouves: Sequence[Trouve], budget: int = BUDGET) -> str:
    """Le texte rendu au modèle : chaque passage numéroté avec sa citation, puis la liste des sources."""
    if not trouves:
        return ""
    blocs: list[str] = []
    sources: list[str] = []
    reste = budget
    for n, t in enumerate(trouves, 1):
        page = f", page {t.page}" if t.page else ""
        tete = f"[{n}] « {t.titre} » (base {t.base}{page})"
        corps = " ".join(t.texte.split())[: min(EXTRAIT, max(0, reste - len(tete) - 4))]
        if not corps:
            break
        blocs.append(f"{tete}\n{corps}")
        sources.append(f"[{n}] {t.titre}{page} — {t.base}")
        reste -= len(tete) + len(corps) + 4
    return "\n\n".join(blocs) + "\n\nSources : " + " ; ".join(sources)
