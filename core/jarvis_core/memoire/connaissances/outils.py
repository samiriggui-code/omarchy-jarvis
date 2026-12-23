"""Les outils des bases de connaissances (porté d'Octop, `tools.py` : `search_knowledge`), offerts au cerveau seulement si
le réglage `connaissances.actif` (JARVIS_CONNAISSANCES) est allumé : leur module
(`modules/memoire/connaissances/module.toml`, `[module] reglage`) est coupé tant qu'il est faux.

  connaissances            lecture : chercher (passages avec leurs sources), lister les bases, lister les documents
  connaissances_ajouter    action : un fichier du PC entre dans une base ; accord du propriétaire (owner_gate), refusé à
                           un enfant ; l'indexation part dans la file, rien n'attend

Les bases lues dépendent de qui parle (`agents.roles.role_courant`) : un enfant ne lit que celles ouvertes aux enfants
(école, famille), un invité ou une autre IA aucune. Deux outils plutôt qu'un : la lecture reste offerte aux experts en
lecture seule et aux personas de l'école ; l'ajout, qui demande un accord, reste à Jarvis.
"""

from __future__ import annotations

import asyncio
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

# Textes NEUFS lus par le modèle (seulement quand JARVIS_CONNAISSANCES est allumé).
DESCRIPTION = (
    "Bases de connaissances : les documents de la maison rangés sur ce PC (école : programmes officiels et leçons ; "
    "famille ; maison : notices, contrats ; projets), cherchés par le sens et par les mots. action chercher : "
    "question = ce qu'on cherche, en mots-clés précis (pas une phrase de réponse), base = une base (facultatif : "
    "sinon toutes celles que la personne qui parle peut lire), k = nombre de passages (6 par défaut), classe = CE2, CM2 ou 6e pour un programme scolaire. Rends les "
    "passages utiles AVEC leur source (document, page) ; n'invente jamais une source ni un passage. action bases : "
    "les bases lisibles et ce qu'elles contiennent ; action documents : les documents d'une base."
)
DESCRIPTION_AJOUTER = (
    "Ajoute un fichier du PC (PDF, Word, texte, page web, photo ou scan) à une base de connaissances : base, chemin "
    "(le fichier, dans le dossier personnel), titre (facultatif). Il faut l'accord du propriétaire ; le document est "
    "lu et indexé ensuite, sans attendre."
)


def _role() -> str:
    from jarvis_core.agents import roles

    return roles.role_courant()


def _classe(a: dict[str, Any]) -> str:
    """La classe demandée, sinon celle de l'enfant qui parle : il ne reçoit pas le programme d'une autre classe."""
    from jarvis_core.modules.famille.ecole import programme

    return programme.niveau_de(a.get("classe")) or programme.niveau_de(programme._fiche(programme._cle_enfant()).get("classe")) or ""


def _chercher(a: dict[str, Any], permises: list[str]) -> dict[str, Any]:
    from . import recherche

    question = str(a.get("question") or "").strip()
    if not question:
        return _text("que faut-il chercher ? (question)", error=True)
    try:
        k = max(1, min(12, int(a.get("k") or 6)))
    except (TypeError, ValueError):
        k = 6
    base = str(a.get("base") or "").strip()
    trouves = recherche.chercher(question, [base] if base else permises, k, _classe(a))
    if not trouves:
        return _text(f"rien trouvé dans {('la base ' + base) if base else 'les bases'} pour « {question} »")
    return _text(recherche.rendre(trouves))


def _bases(permises: list[str]) -> dict[str, Any]:
    from . import bases

    lignes = []
    for nom in permises:
        e = bases.etat(nom)
        lignes.append(f"{nom} : {e['description']} — {e['documents']} documents, {e['passages']} passages")
    return _text("\n".join(lignes))


def _documents(base: str) -> dict[str, Any]:
    from .index import Index, chemin

    docs = Index(base).documents() if chemin(base).exists() else []
    if not docs:
        return _text(f"la base {base} est vide")
    return _text(
        "\n".join(
            f"{d['titre']} · {d['etat']}"
            + (f" · {d['pages']} pages" if d["pages"] else "")
            + f" · {d['passages']} passages"
            + (f" · {', '.join(d['etiquettes'])}" if d["etiquettes"] else "")
            for d in docs[:80]
        )
    )


@tool(
    "connaissances",
    DESCRIPTION,
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["chercher", "bases", "documents"]},
            "question": {"type": "string"},
            "base": {"type": "string"},
            "k": {"type": "integer", "minimum": 1, "maximum": 12},
            "classe": {"type": "string"},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def connaissances(a: dict[str, Any]) -> dict[str, Any]:
    from . import bases, file

    await asyncio.to_thread(file.demarrer)  # reprend ce qui restait à indexer (Core arrêté en cours de route)
    permises = await asyncio.to_thread(bases.lisibles, _role())
    if not permises:
        return _text("aucune base de connaissances n'est ouverte à la personne qui parle", error=True)
    base = str(a.get("base") or "").strip()
    if base and base not in permises:
        return _text(
            f"la base « {base} » n'est pas ouverte à la personne qui parle (lisibles : {', '.join(permises)})",
            error=True,
        )
    action = a.get("action")
    if action == "chercher":
        return await asyncio.to_thread(_chercher, a, permises)
    if action == "bases":
        return await asyncio.to_thread(_bases, permises)
    if action == "documents":
        if not base:
            return _text(f"quelle base ? ({', '.join(permises)})", error=True)
        return await asyncio.to_thread(_documents, base)
    return _text("action : chercher, bases ou documents", error=True)


@tool(
    "connaissances_ajouter",
    DESCRIPTION_AJOUTER,
    {
        "type": "object",
        "properties": {"base": {"type": "string"}, "chemin": {"type": "string"}, "titre": {"type": "string"}},
        "required": ["base", "chemin"],
        "additionalProperties": False,
    },
)
async def connaissances_ajouter(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.securite import owner_gate

    from . import bases

    if _child():
        return _text(
            "c'est un enfant qui parle : seule une grande personne range un document dans les bases", error=True
        )
    base = str(a.get("base") or "").strip()
    if base not in bases.noms():
        return _text(f"base inconnue « {base} » ({', '.join(bases.noms())})", error=True)
    try:
        p = bases.chemin_permis(str(a.get("chemin") or ""))
    except bases.Invalide as exc:
        return _text(str(exc), error=True)
    titre = " ".join(str(a.get("titre") or "").split())
    quoi = f"l'ajout de « {p.name} » à la base {base}"
    if refus := owner_gate.require("connaissances_ajouter", base, str(p), titre, what=quoi):
        return _text(refus)
    try:
        doc, nouveau = await asyncio.to_thread(bases.ajouter, base, p, titre=titre)
    except bases.Invalide as exc:
        return _text(str(exc), error=True)
    if not nouveau:
        return _text(f"« {doc['titre']} » est déjà dans la base {base} ({doc['etat']})")
    return _text(f"« {doc['titre']} » ajouté à la base {base} : lecture et indexation en cours, cherchable d'ici peu")


CONNAISSANCES_TOOLS = [connaissances, connaissances_ajouter]

__all__ = ["CONNAISSANCES_TOOLS"]
