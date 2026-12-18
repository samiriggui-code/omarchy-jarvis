"""La rubrique Connaissances de la page Paramètres (Pilotage), servie par `reglages_http.py` (127.0.0.1:8772).

  GET  /connaissances                         les bases (documents, passages, taille, lecteurs), la file, les modèles
  GET  /connaissances/<base>/documents        les documents d'une base (titre, date, état d'indexation, raison)
  GET  /connaissances/chercher?q=…&base=…     recherche d'essai, avec ses citations (toutes les bases si pas de base)
  POST /connaissances/bases                   {nom, description?, lecteurs?} → une base de plus
  POST /connaissances/<base>/ajouter          {chemin} (un fichier du PC) ou {nom, contenu (base64)} (déposé) → en file
  POST /connaissances/<base>/reindexer        {document?} → un document, ou toute la base, remis dans la file

Lectures et écritures passent par le contrôle de `reglages_http.py` (connexion locale, hôte, origine de l'interface ;
jeton de session et JSON pour une écriture) ; rien ici n'est dans la liste des lectures d'un appareil : relayé depuis
la tablette ou le téléphone, tout est refusé (ce sont des documents privés). La page est celle du propriétaire, devant
le PC : elle voit toutes les bases. Un dépôt peut peser jusqu'à CORPS_DEPOT (le reste des Paramètres : 64 Ko).
"""

from __future__ import annotations

import base64
import binascii
import re
import shutil
from typing import Any
from urllib.parse import parse_qs, urlsplit

_BASE = r"([a-z][a-z0-9_-]{1,31})"
_DOCUMENTS = re.compile(rf"^/connaissances/{_BASE}/documents$")
_ECRITURE = re.compile(rf"^/connaissances/{_BASE}/(ajouter|reindexer)$")
CORPS_DEPOT = 64 * 1024 * 1024  # base64 d'un fichier de 48 Mo


def corps_max(chemin: str) -> int:
    """La taille de corps admise pour ce chemin (0 : celle des Paramètres)."""
    m = _ECRITURE.match(chemin)
    return CORPS_DEPOT if m and m.group(2) == "ajouter" else 0


def vue() -> dict[str, Any]:
    from jarvis_core.memoire.connaissances import bases, file, vecteurs
    from jarvis_core.socle.config import config

    file.demarrer()
    dispo = vecteurs.disponibles(frais=True)
    liste = [bases.etat(n) for n in bases.noms()]
    return {
        "general": bool(config.get("connaissances.actif")),
        "bases": liste,
        "file": file.etat(),
        "modeles": [{"modele": m, "disponible": m in dispo} for m in vecteurs.chaine()],
        "moteur": moteur(dispo, sum(int(b["passages"]) for b in liste), sum(int(b["avec_vecteurs"]) for b in liste)),
        "lecteurs": list(bases.LECTEURS),
    }


def moteur(dispo: frozenset[str], passages: int, avec_vecteurs: int) -> dict[str, Any]:
    """L'encart « Moteur des vecteurs » : le modèle pris en ce moment (premier joignable de la chaîne) et son rôle,
    l'OCR de Mistral (clé présente, dernier verdict de son test), les passages indexés. Jamais la clé elle-même."""
    from jarvis_core.memoire.connaissances import vecteurs
    from jarvis_core.socle.config import secrets

    actuel = next((m for m in vecteurs.chaine() if m in dispo), "")
    role = next((r for r, m in vecteurs.roles().items() if m == actuel), "")
    nom = "MISTRAL_API_KEY"
    verdict = secrets._VERDICTS.get(nom, "")
    etat_cle = secrets.etat(nom)
    return {
        "actuel": actuel,
        "role": role,
        "passages": passages,
        "avec_vecteurs": avec_vecteurs,
        "ocr": {
            "cle": etat_cle,
            "verdict": verdict,
            "pret": etat_cle != secrets.ABSENTE and verdict in ("", secrets.OK),
        },
        "ocr_local": bool(shutil.which("tesseract")),
    }


def chercher(chemin_complet: str) -> tuple[int, dict[str, Any]]:
    from jarvis_core.memoire.connaissances import bases, recherche

    q = parse_qs(urlsplit(chemin_complet).query)
    question = (q.get("q") or [""])[0].strip()
    base = (q.get("base") or [""])[0].strip()
    if not question:
        return 400, {"erreur": "une question, s'il vous plaît"}
    if base and base not in bases.noms():
        return 404, {"erreur": f"base inconnue « {base} »"}
    trouves = recherche.chercher(question, [base] if base else bases.noms(), 6)
    return 200, {"question": question, "resultats": [t.citation() | {"texte": t.texte} for t in trouves]}


def lire(chemin: str, chemin_complet: str) -> tuple[int, dict[str, Any]] | None:
    from jarvis_core.memoire.connaissances import bases
    from jarvis_core.memoire.connaissances.index import Index
    from jarvis_core.memoire.connaissances.index import chemin as fichier

    if chemin == "/connaissances":
        return 200, vue()
    if chemin == "/connaissances/chercher":
        return chercher(chemin_complet)
    if m := _DOCUMENTS.match(chemin):
        if m.group(1) not in bases.noms():
            return 404, {"erreur": "base inconnue"}
        docs = Index(m.group(1)).documents() if fichier(m.group(1)).exists() else []
        return 200, {"base": m.group(1), "documents": docs}
    return None


def _ajouter(base: str, corps: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    from jarvis_core.memoire.connaissances import bases

    titre = str(corps["titre"]) if isinstance(corps.get("titre"), str) else ""
    if isinstance(corps.get("contenu"), str):
        nom = corps.get("nom")
        if not isinstance(nom, str) or not nom.strip():
            return 400, {"erreur": "le nom du fichier déposé manque"}
        try:
            brut = base64.b64decode(corps["contenu"], validate=True)
        except (binascii.Error, ValueError):
            return 400, {"erreur": "contenu illisible (base64 attendu)"}
        p = bases.deposer(base, nom, brut)
    elif isinstance(corps.get("chemin"), str) and corps["chemin"].strip():
        p = corps["chemin"].strip()
    else:
        return 400, {"erreur": "un chemin, ou un fichier déposé"}
    doc, nouveau = bases.ajouter(base, p, titre=titre)
    message = f"« {doc['titre']} » " + (
        "ajouté : indexation en cours" if nouveau else f"déjà dans la base ({doc['etat']})"
    )
    return 200, {"message": message, "document": doc, "nouveau": nouveau}


def ecrire(chemin: str, corps: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
    """(code, corps) d'une écriture de cette rubrique, ou None si le chemin n'est pas d'ici. Appelé APRÈS le contrôle."""
    from jarvis_core.memoire.connaissances import bases

    try:
        if chemin == "/connaissances/bases":
            nom = corps.get("nom")
            if not isinstance(nom, str):
                return 400, {"erreur": "nom attendu"}
            lecteurs = corps.get("lecteurs") if isinstance(corps.get("lecteurs"), list) else bases.ADULTES
            fiche = bases.creer(nom.strip(), str(corps.get("description") or ""), lecteurs)
            return 200, {"message": f"base « {fiche['nom']} » créée", "base": fiche}
        m = _ECRITURE.match(chemin)
        if not m:
            return None
        base, action = m.groups()
        if base not in bases.noms():
            return 404, {"erreur": f"base inconnue « {base} »"}
        if action == "ajouter":
            return _ajouter(base, corps)
        doc = corps.get("document")
        n = bases.reindexer(base, doc if isinstance(doc, str) else "")
        return 200, {"message": f"{n} document{'s' if n > 1 else ''} remis à indexer"}
    except bases.Invalide as exc:
        return 400, {"erreur": str(exc)}
