"""Les bases de connaissances : une par public, chacune avec ses lecteurs (rôles du foyer, `agents/roles.py`).

    famille   papiers et souvenirs de la famille          propriétaire, adulte, enfant
    ecole     programmes scolaires, leçons, devoirs         propriétaire, adulte, enfant
    maison    notices, contrats, garanties                  propriétaire, adulte
    projets   documents des projets de travail              propriétaire, adulte
    + celles qu'on crée (`creer`), lecteurs choisis (le propriétaire lit toujours tout).

Un invité ne lit aucune base (rien de privé) ; une autre IA non plus. Ajouter un document : `ajouter` (un chemin local
sous le dossier personnel, ou un fichier déposé, copié dans le dossier des bases) ; le même fichier (même empreinte)
n'entre qu'une fois, ses étiquettes s'ajoutent. L'indexation part dans la file (`file.py`) : rien n'attend.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import re
from pathlib import Path
from typing import Any

from jarvis_core.agents import roles as R

from . import decoupage, lecture, vecteurs
from .index import ATTENTE, COURS, ECHEC, PRET, REFUSE, Index, chemin, dossier, existantes

logger = logging.getLogger("jarvis.connaissances")

TAILLE_MAX = 60 * 1024 * 1024
LECTEURS = (R.PROPRIETAIRE, R.ADULTE, R.ENFANT, R.INVITE)
FAMILLE = (R.PROPRIETAIRE, R.ADULTE, R.ENFANT)
ADULTES = (R.PROPRIETAIRE, R.ADULTE)
DEFAUT: dict[str, tuple[str, tuple[str, ...]]] = {
    "famille": ("Les papiers et souvenirs de la famille.", FAMILLE),
    "ecole": ("Programmes scolaires officiels, leçons et devoirs.", FAMILLE),
    "maison": ("Notices des appareils, contrats et garanties de la maison.", ADULTES),
    "projets": ("Les documents des projets de travail.", ADULTES),
}


class Invalide(ValueError):
    """Demande refusée (base inconnue, chemin interdit, fichier trop gros…) ; le message est affiché tel quel."""


def maintenant() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _lecteurs(valeurs: Any) -> tuple[str, ...]:
    choisis = [str(x) for x in (valeurs or []) if str(x) in LECTEURS]
    return tuple(r for r in LECTEURS if r == R.PROPRIETAIRE or r in choisis)


def fiche(nom: str) -> dict[str, Any]:
    """Nom, description, lecteurs ; sans créer le fichier d'une base par défaut encore vide."""
    description, lecteurs = DEFAUT.get(nom, ("", ADULTES))
    if chemin(nom).exists():
        r = Index(nom).reglages()
        description = str(r.get("description") or description)
        lecteurs = _lecteurs(r.get("lecteurs", lecteurs))
    return {"nom": nom, "description": description, "lecteurs": list(lecteurs)}


def noms() -> list[str]:
    return list(dict.fromkeys([*DEFAUT, *existantes()]))


def lisibles(role: str) -> list[str]:
    """Les bases que ce rôle peut lire (un invité, une autre IA : aucune)."""
    if role not in LECTEURS:
        return []
    return [n for n in noms() if role in fiche(n)["lecteurs"]]


def etat(nom: str) -> dict[str, Any]:
    vide = {"documents": 0, "etats": {}, "passages": 0, "avec_vecteurs": 0, "taille": 0}
    stats = Index(nom).compter() if chemin(nom).exists() else vide
    return {**fiche(nom), **stats}


def creer(nom: str, description: str = "", lecteurs: Any = ADULTES) -> dict[str, Any]:
    if nom in noms() and chemin(nom).exists():
        raise Invalide(f"la base « {nom} » existe déjà")
    try:
        chemin(nom)
    except ValueError as exc:
        raise Invalide(str(exc)) from exc
    Index(nom).regler(nom=nom, description=" ".join(str(description).split())[:200], lecteurs=list(_lecteurs(lecteurs)))
    return fiche(nom)


def _base(nom: str) -> Index:
    if nom not in noms():
        raise Invalide(f"base inconnue « {nom} » ({', '.join(noms())})")
    ix = Index(nom)
    if not ix.chemin.exists():
        description, lecteurs = DEFAUT[nom]
        ix.regler(nom=nom, description=description, lecteurs=list(lecteurs))
    return ix


def chemin_permis(brut: str | Path) -> Path:
    """Un fichier ordinaire sous le dossier personnel, hors des dossiers cachés (clés, configuration), lisible."""
    p = Path(str(brut)).expanduser()
    try:
        p = p.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise Invalide(f"fichier introuvable : {brut}") from exc
    maison, depots = Path.home().resolve(), dossier().resolve()
    if p.is_relative_to(depots):
        pass
    elif not p.is_relative_to(maison) or any(x.startswith(".") for x in p.relative_to(maison).parts):
        raise Invalide("seuls les fichiers de votre dossier personnel, hors dossiers cachés, peuvent entrer")
    if not p.is_file():
        raise Invalide(f"ce n'est pas un fichier : {p.name}")
    if p.suffix.lower() not in lecture.FORMATS:
        raise Invalide(f"format non pris ({p.suffix or 'sans extension'}) : {', '.join(sorted(lecture.FORMATS))}")
    if p.stat().st_size > TAILLE_MAX:
        raise Invalide(f"fichier trop gros (plus de {TAILLE_MAX // 2**20} Mo)")
    return p


def _empreinte(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def deposer(base: str, nom_fichier: str, contenu: bytes) -> Path:
    """Range un fichier déposé dans la page (copie) : <dossier des bases>/<base>/fichiers/<empreinte>-<nom>."""
    _base(base)
    propre = re.sub(r"[^\w.\- ]+", "_", Path(nom_fichier).name).strip(" .") or "document"
    if len(contenu) > TAILLE_MAX:
        raise Invalide(f"fichier trop gros (plus de {TAILLE_MAX // 2**20} Mo)")
    if Path(propre).suffix.lower() not in lecture.FORMATS:
        raise Invalide(f"format non pris : {', '.join(sorted(lecture.FORMATS))}")
    cible = dossier() / base / "fichiers" / f"{hashlib.sha256(contenu).hexdigest()[:12]}-{propre}"
    cible.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not cible.exists():
        cible.write_bytes(contenu)
        cible.chmod(0o600)
    return cible


def ajouter(
    base: str, brut: str | Path, *, titre: str = "", etiquettes: tuple[str, ...] = (), file_attente: bool = True
) -> tuple[dict[str, Any], bool]:
    """(fiche du document, nouveau ?). Un fichier déjà présent (même contenu) n'est pas réindexé : ses étiquettes
    s'ajoutent. Nouveau : rangé « en attente » et confié à la file (sauf `file_attente=False` : l'appelant indexe)."""
    ix = _base(base)
    p = chemin_permis(brut)
    empreinte = _empreinte(p)
    deja = ix.document(empreinte, par="empreinte")
    if deja is not None:
        tout = list(dict.fromkeys([*deja["etiquettes"], *etiquettes]))
        if tout != deja["etiquettes"]:
            ix.maj(deja["id"], etiquettes=tout)
            deja["etiquettes"] = tout
        return deja, False
    doc: dict[str, Any] = {
        "id": empreinte[:16],
        "titre": " ".join((titre or p.name).split())[:160],
        "chemin": str(p),
        "empreinte": empreinte,
        "taille": p.stat().st_size,
        "etiquettes": list(dict.fromkeys(etiquettes)),
        "etat": ATTENTE,
        "erreur": "",
        "modele": "",
        "pages": 0,
        "passages": 0,
        "ajoute": maintenant(),
        "indexe": "",
    }
    ix.ranger(doc)
    if file_attente:
        from . import file

        file.soumettre(base, doc["id"])
    return doc, True


def indexer(base: str, doc_id: str) -> dict[str, Any]:
    """Lit, découpe, calcule les vecteurs et range les passages d'UN document (bloquant : la file l'appelle)."""
    ix = Index(base)
    doc = ix.document(doc_id)
    if doc is None:
        raise Invalide(f"document inconnu « {doc_id} »")
    ix.maj(doc_id, etat=COURS, erreur="")
    try:
        pages = lecture.pages(Path(doc["chemin"]))
        morceaux = decoupage.morceaux(pages)
        if not morceaux:
            raise lecture.Refus("aucun texte lisible dans ce document")
        textes = [m.texte for m in morceaux]
        note = ""
        try:
            modele, v = vecteurs.calculer(textes)
        except vecteurs.Indisponible as exc:
            modele, v, note = "", None, f"cherchable par les mots seulement ({exc})"
        ix.remplacer(doc_id, [(m.page, m.texte) for m in morceaux], modele, v)
        ix.maj(
            doc_id,
            etat=PRET,
            erreur=note[:300],
            modele=modele,
            pages=max(p for p, _ in pages) or 1,
            passages=len(morceaux),
            indexe=maintenant(),
        )
    except (lecture.Refus, OSError) as exc:
        ix.maj(doc_id, etat=REFUSE, erreur=str(exc)[:300], passages=0)
    except Exception as exc:
        logger.exception("connaissances · %s/%s : indexation", base, doc_id)
        ix.maj(doc_id, etat=ECHEC, erreur=f"{type(exc).__name__} : {exc}"[:300], passages=0)
    return ix.document(doc_id) or doc


def reindexer(base: str, doc_id: str = "") -> int:
    """Remet un document (ou tous ceux de la base) dans la file ; le nombre confié."""
    from . import file

    ix = _base(base)
    ids: list[str] = [doc_id] if doc_id else [str(d["id"]) for d in ix.documents()]
    for i in ids:
        if ix.document(i) is None:
            raise Invalide(f"document inconnu « {i} »")
        ix.maj(i, etat=ATTENTE, erreur="")
        file.soumettre(base, i)
    return len(ids)
