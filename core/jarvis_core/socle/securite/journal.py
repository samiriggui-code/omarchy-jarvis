"""Le journal chaîné de la garde (brique B10 de docs/FEUILLE-DE-ROUTE-MOTEUR.md) : une ligne par décision.

Chaque appel d'outil qui passe par la garde laisse une ligne dans `~/.local/state/jarvis/garde.jsonl` : l'heure,
l'outil, le niveau, la décision, l'origine, le tour, la raison d'un refus, et une empreinte des paramètres (jamais les
paramètres eux-mêmes : ils peuvent contenir un message, une adresse ou un secret). Chaque ligne porte l'empreinte de
la précédente (`avant`) et la sienne (`empreinte`, SHA-256 de la ligne sans ce champ) : retirer, modifier ou
intercaler une ligne casse la chaîne, et `verifier()` dit où.

    noter(outil, verdict, origine)       # appelé par la garde ; ne lève jamais
    verifier(chemin) -> Bilan            # lu par `jarvis etat`

Limite assumée : la chaîne montre une ligne retirée ou changée, pas un fichier entièrement réécrit avec de nouvelles
empreintes par quelqu'un qui a les droits sur le dossier. Elle sert à se fier au journal, pas à se défendre de soi.
Le fichier tourne à 5 Mo (`garde.jsonl.1`) : la chaîne continue d'un fichier à l'autre.

Idée reprise de `security/audit.py` d'OpenJarvis (chaîne d'empreintes), en fichier JSONL comme les autres journaux de
Jarvis plutôt qu'en base. Coupé par défaut (`securite.journal_chaine`, JARVIS_JOURNAL_CHAINE).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_core.socle.util.env import lire_bool

logger = logging.getLogger("jarvis.garde")

TAILLE_MAX = 5 * 1024 * 1024
DEPART = "0" * 64  # l'empreinte « précédente » de la toute première ligne
RAISON_MAX = 200

_verrou = threading.Lock()
_derniere: dict[Path, str] = {}  # chemin → empreinte de sa dernière ligne (lue une fois, puis tenue à jour)


def chemin_par_defaut() -> Path:
    p = os.environ.get("JARVIS_JOURNAL_CHAINE_CHEMIN", "").strip()
    return Path(p) if p else Path.home() / ".local/state/jarvis/garde.jsonl"


def actif() -> bool:
    return lire_bool("JARVIS_JOURNAL_CHAINE", False)


def empreinte(ligne: dict[str, Any]) -> str:
    """SHA-256 de la ligne sans son champ `empreinte`, clés triées : ce qui est écrit est ce qui est vérifié."""
    corps = {k: v for k, v in ligne.items() if k != "empreinte"}
    return hashlib.sha256(json.dumps(corps, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def empreinte_args(args: dict[str, Any] | None) -> str:
    """Une empreinte courte des paramètres : deux appels identiques se reconnaissent, leur contenu ne se lit pas."""
    corps = json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(corps.encode()).hexdigest()[:16]


def _derniere_empreinte(chemin: Path) -> str:
    """L'empreinte de la dernière ligne écrite : celle du fichier, sinon celle du fichier tourné, sinon le départ."""
    for f in (chemin, chemin.with_name(chemin.name + ".1")):
        try:
            with f.open("rb") as h:
                h.seek(0, os.SEEK_END)
                taille = h.tell()
                h.seek(max(0, taille - 8192))
                lignes = h.read().decode("utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for brute in reversed(lignes):
            try:
                return str(json.loads(brute)["empreinte"])
            except (ValueError, KeyError, TypeError):
                continue
    return DEPART


def ecrire(entree: dict[str, Any], chemin: Path | None = None) -> dict[str, Any]:
    """Ajoute une ligne chaînée et la rend. Le fichier est créé lisible par son propriétaire seulement."""
    chemin = chemin or chemin_par_defaut()
    with _verrou:
        avant = _derniere.get(chemin) or _derniere_empreinte(chemin)
        ligne = {**entree, "avant": avant}
        ligne["empreinte"] = empreinte(ligne)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        try:
            if chemin.stat().st_size > TAILLE_MAX:
                os.replace(chemin, chemin.with_name(chemin.name + ".1"))
        except OSError:
            pass
        fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        _derniere[chemin] = ligne["empreinte"]
    return ligne


def noter(
    outil: str, decision: str, niveau: str, origine: str, args: dict[str, Any] | None = None, raison: str = ""
) -> None:
    """Une décision de la garde. Coupé : ne fait rien. Ne lève jamais : un journal en panne n'arrête pas un outil."""
    if not actif():
        return
    try:
        from jarvis_core.socle.util import tour

        ecrire(
            {
                "t": round(time.time(), 3),
                "tour": tour.courant(),
                "outil": outil,
                "niveau": niveau,
                "decision": decision,
                "origine": origine,
                "args": empreinte_args(args),
                **({"raison": raison[:RAISON_MAX]} if raison else {}),
            }
        )
    except Exception:  # un journal en panne ne bloque jamais la garde : il le dit
        logger.exception("journal de la garde : écriture impossible")


@dataclass(frozen=True)
class Bilan:
    lignes: int
    intacte: bool
    rupture: int | None = None  # numéro (à partir de 1) de la première ligne qui ne tient pas
    raison: str = ""


def verifier(chemin: Path | None = None) -> Bilan:
    """Relit le journal ligne à ligne : chaque empreinte doit être juste, et chaque `avant` égal à l'empreinte
    précédente (celle du fichier tourné pour la première ligne). Un fichier absent est un journal vide, intact."""
    chemin = chemin or chemin_par_defaut()
    tourne = chemin.with_name(chemin.name + ".1")
    attendue = _derniere_empreinte(tourne) if tourne.exists() else DEPART
    try:
        lignes = chemin.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return Bilan(0, True)
    except OSError as exc:
        return Bilan(0, False, None, f"illisible ({type(exc).__name__})")
    for n, brute in enumerate(lignes, 1):
        try:
            ligne = json.loads(brute)
            if not isinstance(ligne, dict):
                raise ValueError("pas un objet")
        except ValueError:
            return Bilan(len(lignes), False, n, "ligne illisible")
        if ligne.get("avant") != attendue:
            return Bilan(len(lignes), False, n, "une ligne manque ou a été déplacée avant celle-ci")
        if ligne.get("empreinte") != empreinte(ligne):
            return Bilan(len(lignes), False, n, "ligne modifiée")
        attendue = ligne["empreinte"]
    return Bilan(len(lignes), True)


def reset() -> None:
    """Oublie les empreintes tenues en mémoire (tests)."""
    with _verrou:
        _derniere.clear()
