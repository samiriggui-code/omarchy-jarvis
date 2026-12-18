"""Les fichiers que les outils de lecture intégrés de Claude ne lisent jamais (brique B8 du moteur).

Read, Glob et Grep sont donnés aux missions (toujours) et au cerveau principal (quand `cerveau.lire_fichiers` est
allumé). Avant cette brique : les missions avaient 14 règles de refus, le cerveau principal aucune, et la garde laissait
passer tout outil intégré. Maintenant, UNE liste (`fichiers_sensibles.toml`) sert deux fois :

    regles_sdk()                 # les règles de refus données au SDK (`disallowed_tools`) : elles valent aussi pour
                                 # Grep et Glob, qui lisent des dossiers entiers
    refus_lecture(outil, args)   # dans le crochet de la garde : le chemin demandé ET ce vers quoi il pointe (lien
                                 # symbolique), que les règles du SDK ne suivent pas forcément

`securite.fichiers_sensibles` (JARVIS_FICHIERS_SENSIBLES), coupé par défaut : seules les règles `toujours` du fichier
s'appliquent, aux missions, comme avant. Allumé : les règles `en_plus` s'ajoutent, pour les missions et pour le cerveau
principal, et la garde vérifie chaque lecture. Un fichier de règles illisible ne retire rien : les règles historiques,
écrites ici, restent.
"""

from __future__ import annotations

import contextlib
import fnmatch
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_core.socle.util.env import lire_bool

logger = logging.getLogger("jarvis.garde")

REGLES_FICHIER = Path(__file__).resolve().parent / "fichiers_sensibles.toml"
LECTEURS = frozenset({"Read", "Glob", "Grep"})  # les outils intégrés qui lisent le disque
_CLES_CHEMIN = ("file_path", "path", "notebook_path")  # où ces outils reçoivent un chemin

TEXTE_REFUS = (
    "RIEN N'EST LU : {chemin} fait partie des fichiers de secrets (clés, mots de passe, jetons, sessions), jamais lus. "
    "Dis-le simplement ; ne cherche pas à le lire autrement."
)

# Les règles que les missions appliquaient avant cette brique : le plancher, même si le fichier de données est illisible.
_DOSSIERS = (".ssh", ".gnupg", ".password-store", ".local/share/keyrings", ".config/gh", ".aws", ".kube")
_EXACTS = (".claude/.credentials.json",)
_NOMS = (".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*")


@dataclass(frozen=True)
class Regles:
    dossiers: tuple[str, ...] = _DOSSIERS  # sous le dossier personnel
    exacts: tuple[str, ...] = _EXACTS  # sous le dossier personnel
    noms: tuple[str, ...] = _NOMS  # jokers, comparés au nom du fichier

    def plus(self, autre: Regles) -> Regles:
        def union(a: tuple[str, ...], b: tuple[str, ...]) -> tuple[str, ...]:
            return tuple(dict.fromkeys((*a, *b)))

        return Regles(
            union(self.dossiers, autre.dossiers), union(self.exacts, autre.exacts), union(self.noms, autre.noms)
        )


def charger(chemin: Path = REGLES_FICHIER) -> tuple[Regles, Regles]:
    """(règles de toujours, règles en plus) ; lève ValueError si le fichier est faux."""
    import tomllib

    doc = tomllib.loads(chemin.read_text(encoding="utf-8"))

    def liste(section: str, cle: str) -> tuple[str, ...]:
        v = doc.get(section, {}).get(cle, [])
        if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
            raise ValueError(f"[{section}] {cle} : une liste de textes non vides")
        if section != "noms" and any(x.startswith(("/", "~")) or ".." in Path(x).parts for x in v):
            raise ValueError(f"[{section}] {cle} : des chemins relatifs au dossier personnel, sans « .. »")
        return tuple(x.strip().rstrip("/") for x in v)

    inconnues = set(doc) - {"dossiers", "fichiers_exacts", "noms"}
    if inconnues:
        raise ValueError(f"section inconnue : {sorted(inconnues)}")
    return (
        Regles(liste("dossiers", "toujours"), liste("fichiers_exacts", "toujours"), liste("noms", "toujours")),
        Regles(liste("dossiers", "en_plus"), liste("fichiers_exacts", "en_plus"), liste("noms", "en_plus")),
    )


def _regles_ou_plancher(chemin: Path = REGLES_FICHIER) -> tuple[Regles, Regles]:
    """Les règles du fichier, jamais moins que le plancher ; illisible : le plancher seul, et une ligne au journal."""
    try:
        toujours, en_plus = charger(chemin)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("fichiers sensibles · %s illisible (%s) : règles historiques seules", chemin.name, exc)
        return Regles(), Regles((), (), ())
    return Regles().plus(toujours), en_plus


TOUJOURS, EN_PLUS = _regles_ou_plancher()


def actif() -> bool:
    return lire_bool("JARVIS_FICHIERS_SENSIBLES", False)


def regles() -> Regles:
    """Les règles en vigueur : celles de toujours, plus les autres quand le réglage est allumé."""
    return TOUJOURS.plus(EN_PLUS) if actif() else TOUJOURS


def regles_sdk(r: Regles | None = None) -> tuple[str, ...]:
    """Les règles de refus au format du SDK de Claude (`Read(...)` : elles valent aussi pour Grep et Glob)."""
    r = r or regles()
    return (
        *(f"Read(~/{d}/**)" for d in r.dossiers),
        *(f"Read(~/{f})" for f in r.exacts),
        *(f"Read(**/{n})" for n in r.noms),
    )


def _sous(p: Path, racine: Path) -> bool:
    return p == racine or racine in p.parents


def _sensible_tel_quel(p: Path, r: Regles, maison: Path) -> bool:
    if any(fnmatch.fnmatchcase(p.name.lower(), n.lower()) for n in r.noms):
        return True
    return any(_sous(p, maison / d) for d in r.dossiers) or any(p == maison / f for f in r.exacts)


def sensible(chemin: str, r: Regles | None = None, maison: Path | None = None) -> bool:
    """Ce chemin est-il un fichier de secrets ? Regarde le chemin écrit ET celui vers lequel il pointe (lien symbolique,
    « .. », dossier lié) : un nom anodin qui mène à une clé est refusé comme la clé."""
    r = r or regles()
    maison = maison or Path.home()
    brut = Path(os.path.expanduser(str(chemin or "").strip()))
    if not brut.is_absolute():
        brut = maison / brut  # le cerveau et les missions travaillent depuis le dossier personnel
    candidats = {Path(os.path.normpath(brut))}
    # Un lien en boucle ou un chemin illisible ne se résout pas : on juge alors le chemin tel qu'il est écrit.
    with contextlib.suppress(OSError, RuntimeError):
        candidats.add(brut.resolve())
    reel = maison.resolve()
    return any(_sensible_tel_quel(c, r, m) for c in candidats for m in {maison, reel})


def refus_lecture(outil: str, args: dict[str, Any] | None) -> str:
    """La raison de refuser cet appel de Read, Glob ou Grep ; « » s'il passe, ou si le réglage est coupé."""
    if outil not in LECTEURS or not actif():
        return ""
    for cle in _CLES_CHEMIN:
        chemin = (args or {}).get(cle)
        if isinstance(chemin, str) and chemin.strip() and sensible(chemin):
            logger.info("garde · %s refusé (fichier sensible)", outil)
            return TEXTE_REFUS.format(chemin=Path(chemin).name or chemin)
    return ""
