"""Le catalogue des greffons (`catalogue.toml`) : les compétences et serveurs MCP qu'on peut installer.

Chaque fiche est validée ; une fiche fautive est écartée et l'erreur rendue, sans lever d'exception (comme
`modules.charger`). Une compétence est épinglée à un commit complet et ne garde que du texte (jamais `scripts/`) ;
un greffon MCP ne recopie pas son bloc : il renvoie à la fiche du catalogue MCP (`connexions/mcp/catalogue.toml`).
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_core.socle.config import config

COMPETENCE, MCP = "competence", "mcp"
CATALOGUE = Path(__file__).resolve().parent / "catalogue.toml"
_CLES = {"nom", "sorte", "titre", "description", "depot", "commit", "licence", "garder", "mcp"}
_SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Greffon:
    nom: str
    sorte: str
    titre: str
    description: str
    depot: str = ""
    commit: str = ""
    licence: str = ""
    garder: tuple[str, ...] = ()
    mcp: str = ""


def _fautes_competence(f: dict[str, Any]) -> list[str]:
    fautes = []
    depot = str(f.get("depot") or "")
    if not depot.startswith(("https://", "file://")):
        fautes.append("depot : https:// ou file:// attendu")
    if not _SHA.fullmatch(str(f.get("commit") or "")):
        fautes.append("commit : un SHA complet (40 caractères) attendu")
    garder = f.get("garder")
    if not isinstance(garder, list) or not garder or not all(isinstance(g, str) and g for g in garder):
        fautes.append("garder : une liste de chemins non vide attendue")
    else:
        for g in garder:
            morceaux = Path(g).parts
            if g.startswith("/") or ".." in morceaux:
                fautes.append(f"garder : « {g} » sort du dépôt")
            elif morceaux and morceaux[0] == "scripts":
                fautes.append("garder : scripts/ n'est jamais copié (du texte seulement)")
    return fautes


def _fautes(f: dict[str, Any], mcp_connus: set[str]) -> list[str]:
    fautes = [f"clé inconnue « {k} »" for k in sorted(set(f) - _CLES)]
    for k in ("nom", "sorte", "titre", "description"):
        if not isinstance(f.get(k), str) or not f.get(k):
            fautes.append(f"{k} manquant")
    if not re.fullmatch(config._ID_GREFFON, str(f.get("nom") or "")):
        fautes.append("nom : minuscules, chiffres et tirets")
    sorte = f.get("sorte")
    if sorte == COMPETENCE:
        fautes += _fautes_competence(f)
    elif sorte == MCP:
        if str(f.get("mcp") or "") not in mcp_connus:
            fautes.append(f"mcp : « {f.get('mcp')} » absent du catalogue MCP")
    else:
        fautes.append(f"sorte : {COMPETENCE} ou {MCP} attendu")
    return fautes


def charger(chemin: Path | None = None) -> tuple[list[Greffon], list[str]]:
    """(fiches valides, erreurs). Ne lève pas : un catalogue illisible rend ([], [l'erreur]). `chemin` : CATALOGUE,
    lu à l'appel."""
    from jarvis_core.connexions.mcp import client

    chemin = chemin or CATALOGUE
    try:
        brut = tomllib.loads(chemin.read_text(encoding="utf-8")).get("greffon", [])
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [], [f"{chemin.name} illisible : {exc}"]
    mcp_connus = {s.nom for s in client.catalogue()[0]}
    noms = [str(f.get("nom")) for f in brut if isinstance(f, dict)]
    fiches: list[Greffon] = []
    erreurs: list[str] = []
    for i, f in enumerate(brut):
        if not isinstance(f, dict):
            erreurs.append(f"fiche {i + 1} : une table attendue")
            continue
        qui = f"greffon « {str(f.get('nom') or '?')[:40]} »"
        fautes = _fautes(f, mcp_connus)
        if noms.count(str(f.get("nom"))) > 1:
            fautes.append("nom en double")
        if fautes:
            erreurs.append(f"{qui} : {' ; '.join(fautes)}")
            continue
        fiches.append(Greffon(nom=f["nom"], sorte=f["sorte"], titre=f["titre"], description=f["description"],
                              depot=str(f.get("depot", "")), commit=str(f.get("commit", "")),
                              licence=str(f.get("licence", "")), garder=tuple(f.get("garder", ())),
                              mcp=str(f.get("mcp", ""))))
    return fiches, erreurs


def fiche(nom: str, chemin: Path | None = None) -> Greffon | None:
    return next((g for g in charger(chemin)[0] if g.nom == nom), None)


__all__ = ["CATALOGUE", "COMPETENCE", "MCP", "Greffon", "charger", "fiche"]
