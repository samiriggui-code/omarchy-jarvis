"""La relecture de code par l'atelier (greffons, 21/12 ; docs/superpowers/specs/2026-12-21-greffons-design.md §5.5).

« Relis le code de X » : Claude Code relit EN LECTURE SEULE (`Read Glob Grep`, l'écriture et les commandes interdites)
ce qui a changé depuis main sur la branche en cours — ou tout le projet —, avec la compétence de relecture si elle est
allumée. Il finit par un bloc JSON entre `DEBUT` et `FIN` ; le rapport devient un fichier Markdown
(`~/.local/share/jarvis/relectures/<projet>/`) et une carte du graphe, et Jarvis dit le bilan.

« Corrige » (à son oui, après une relecture) : les remarques sérieuses seulement, sur une branche fille
`jarvis/correction-<horodatage>` créée depuis la branche relue ; jamais sur des modifications non commitées.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_core.socle.config.foyer import fill

logger = logging.getLogger(__name__)

DOSSIER = Path.home() / ".local/share/jarvis/relectures"
OUTILS = "Read Glob Grep"
INTERDITS = "Write Edit NotebookEdit Bash WebFetch WebSearch"
PERMISSION = "default"
GRAVITES = ("blocking", "important", "nit", "suggestion")
SERIEUSES = ("blocking", "important")
DEBUT, FIN = "<<<RAPPORT", "RAPPORT>>>"
GREFFON = "relecture-code"
_BLOC = re.compile(re.escape(DEBUT) + r"(.*?)" + re.escape(FIN), re.S)
_PREPAREES: dict[str, tuple[str, str]] = {}   # projet → (branche relue, base) de la relecture lancée
_DERNIERES: dict[str, dict[str, Any]] = {}    # projet → la dernière relecture finie
_NOTE_DITE: set[str] = set()                  # « compétence coupée » : une fois par démarrage du Core


@dataclass
class Remarque:
    gravite: str
    fichier: str
    ligne: int
    probleme: str
    correction: str


def _horodatage() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


async def _git(folder: Path, *args: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec("git", "-C", str(folder), *args, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    sortie = (await proc.communicate())[0].decode(errors="replace")
    return proc.returncode or 0, sortie


async def _base(folder: Path) -> str:
    """Le point de départ de la branche : le merge-base avec origin/HEAD, sinon main, sinon master."""
    code, ref = await _git(folder, "rev-parse", "--abbrev-ref", "origin/HEAD")
    for cible in ([ref.strip()] if code == 0 and ref.strip() else []) + ["main", "master"]:
        code, base = await _git(folder, "merge-base", "HEAD", cible)
        if code == 0 and base.strip():
            return base.strip()
    return ""


async def preparer(folder: Path, portee: str) -> tuple[str, Path | None, str]:
    """(refus ou « », fichier .diff, branche relue). Portée « branche » : le diff depuis la base ; « tout » : sans diff."""
    nom = folder.name
    if not (folder / ".git").exists():
        return f"{nom} n'est pas un dépôt git : je ne sais pas ce qui a changé.", None, ""
    code, branche = await _git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    branche = branche.strip() if code == 0 else ""
    if not branche:
        return f"je ne trouve pas la branche en cours de {nom}.", None, ""
    base = await _base(folder)
    if portee == "tout":
        _PREPAREES[nom] = (branche, base)
        return "", None, branche
    if not base:
        return f"je ne trouve ni main ni master dans {nom} : dis « relis tout le projet ».", None, branche
    code, diff = await _git(folder, "diff", base)
    if code != 0:
        return f"git diff a échoué dans {nom} : {diff.strip()[:160]}", None, branche
    if not diff.strip():
        return f"rien n'a changé depuis main sur {branche}.", None, branche
    chemin = DOSSIER / nom / f"{_horodatage()}.diff"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(diff, encoding="utf-8")
    _PREPAREES[nom] = (branche, base)
    return "", chemin, branche


def consigne(name: str, diff: Path | None, portee: str) -> str:
    """Ce que Claude Code reçoit : relire, sans rien modifier, et finir par le bloc JSON."""
    quoi = (f"Lis le fichier {diff} : ce sont les changements de la branche (git diff depuis sa base) ; ouvre les "
            "fichiers du projet autant qu'il le faut pour comprendre le contexte."
            if diff is not None else "Relis tout le projet.")
    return fill(
        f"Relecture de code du projet « {name} » pour %OWNER%. Tu ne modifies rien : tu lis et tu juges.\n"
        f"Si la compétence de relecture ({GREFFON}) est disponible, suis sa méthode.\n{quoi}\n"
        "Cherche d'abord ce qui casse (bogues, sécurité, données perdues), puis ce qui gêne, puis les détails.\n"
        f"Termine OBLIGATOIREMENT ta réponse par un bloc qui commence par la ligne {DEBUT} et finit par la ligne {FIN}, "
        "avec entre les deux un tableau JSON d'objets {\"gravite\", \"fichier\", \"ligne\", \"probleme\", \"correction\"} : "
        f"gravite parmi {', '.join(GRAVITES)} ; fichier relatif à la racine du projet ; ligne entière (0 si sans objet) ; "
        "probleme et correction en français, une ou deux phrases chacun. Un tableau vide [] si tout va bien."
        + (" (portée : tout le projet)" if portee == "tout" else "")
    )


def lire_rapport(resultat: str) -> tuple[list[Remarque] | None, str]:
    """(remarques, texte brut) ; None si le bloc manque ou ne se lit pas."""
    blocs = _BLOC.findall(resultat or "")
    if not blocs:
        return None, resultat
    try:
        brut = json.loads(blocs[-1].strip())
    except ValueError:
        return None, resultat
    if not isinstance(brut, list):
        return None, resultat
    remarques: list[Remarque] = []
    for r in brut:
        if not isinstance(r, dict) or str(r.get("gravite")) not in GRAVITES:
            return None, resultat
        try:
            ligne = int(r.get("ligne") or 0)
        except (TypeError, ValueError):
            ligne = 0
        remarques.append(Remarque(str(r["gravite"]), str(r.get("fichier") or ""), max(ligne, 0),
                                  str(r.get("probleme") or ""), str(r.get("correction") or "")))
    return remarques, resultat


def _lien(folder: Path, r: Remarque) -> str:
    cible = (folder / r.fichier).resolve()
    if not cible.is_relative_to(folder.resolve()):    # un chemin qui sort du projet n'est pas un lien
        return f"`{r.fichier}:{r.ligne}`"
    return f"[{r.fichier}:{r.ligne}]({cible}#L{r.ligne})"


def ecrire_rapport(name: str, folder: Path, branche: str, remarques: list[Remarque] | None, brut: str) -> Path:
    chemin = DOSSIER / name / f"{_horodatage()}.md"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    lignes = [f"# Relecture de {name} · {branche}", "", f"Bilan : {bilan(remarques)}.", ""]
    if remarques is None:
        lignes += ["Le rapport n'a pas le format attendu : voici le texte de Claude Code tel quel.", "", brut]
    for g in GRAVITES:
        du_genre = [r for r in remarques or [] if r.gravite == g]
        if du_genre:
            lignes += [f"## {g} · {len(du_genre)}", ""]
            lignes += [f"- {_lien(folder, r)} — {r.probleme}" + (f" Correction : {r.correction}" if r.correction else "")
                       for r in du_genre]
            lignes.append("")
    chemin.write_text("\n".join(lignes), encoding="utf-8")
    return chemin


def ident_carte(name: str, rapport: Path) -> str:
    return f"doc:relecture-{name}-{rapport.stem}"


def poser_carte(name: str, rapport: Path, remarques: list[Remarque] | None, branche: str = "") -> str:
    from jarvis_core.modules.memoire.graphe import stockage

    ident = ident_carte(name, rapport)
    stockage.ecrire([{"id": ident, "titre": f"Relecture · {name}", "sous_titre": branche, "resume": bilan(remarques)}], [])
    return ident


def rapport_de_carte(cle: str) -> Path | None:
    """Le rapport d'une carte `doc:relecture-…`, retrouvé dans DOSSIER (jamais un chemin reçu)."""
    for f in sorted(DOSSIER.glob("*/*.md")) if DOSSIER.is_dir() else []:
        if f"relecture-{f.parent.name}-{f.stem}" == cle:
            return f
    return None


def _compte(n: int, un: str, plusieurs: str) -> str:
    return f"{n} {un if n == 1 else plusieurs}"


def bilan(remarques: list[Remarque] | None) -> str:
    if remarques is None:
        return "rapport illisible"
    if not remarques:
        return "aucune remarque"
    serieuses = sum(r.gravite in SERIEUSES for r in remarques)
    autres = len(remarques) - serieuses
    morceaux = [_compte(serieuses, "problème sérieux", "problèmes sérieux") if serieuses else "aucun problème sérieux"]
    if autres:
        morceaux.append(_compte(autres, "détail", "détails"))
    return ", ".join(morceaux)


def consigne_fin(name: str, branche: str, remarques: list[Remarque] | None) -> str:
    """La consigne interne de fin de relecture (texte lu par le modèle, validé avec le plan du 21/12)."""
    n = sum(r.gravite in SERIEUSES for r in remarques or [])
    suite = (f"Puis demande-lui s'il veut que tu corriges les {n} problèmes sérieux ; à son oui, appelle studio avec "
             f"action corriger et name {name}." if n else "Ne propose rien d'autre.")
    return fill(f"[Consigne interne — relecture, ne la lis pas. La relecture de {name} sur la branche {branche} est finie : "
                f"{bilan(remarques)}. Le rapport est dans une carte du graphe. Dis le bilan à %OWNER% en une ou deux "
                f"phrases naturelles, sans lire la liste. {suite}]")


def dernier(name: str) -> dict[str, Any] | None:
    """{rapport, branche, base, remarques} de la dernière relecture finie de `name`."""
    return _DERNIERES.get(name)


def note_greffon() -> str:
    """« (la compétence de relecture est coupée : méthode par défaut) », une fois par démarrage, si elle est coupée."""
    from jarvis_core.socle.config import config

    if config.greffons_ecrits().get(GREFFON) is True or GREFFON in _NOTE_DITE:
        return ""
    _NOTE_DITE.add(GREFFON)
    return " (la compétence de relecture est coupée : méthode par défaut)"


async def branche_correction(folder: Path, branche_relue: str) -> tuple[str, str]:
    """(branche créée, commit de base) : une branche fille `jarvis/correction-<horodatage>` de la branche relue.
    RuntimeError(phrase) si des modifications traînent ou si la branche en cours n'est plus celle relue."""
    code, sortie = await _git(folder, "status", "--porcelain")
    if code != 0 or sortie.strip():
        raise RuntimeError("des modifications non commitées traînent : commitez-les ou mettez-les de côté, puis redemandez")
    code, courante = await _git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    if code != 0 or courante.strip() != branche_relue:
        raise RuntimeError(f"la branche en cours n'est plus {branche_relue}, celle que j'ai relue : je ne corrige pas ailleurs")
    nom = f"jarvis/correction-{_horodatage()}"
    code, sortie = await _git(folder, "switch", "-c", nom)
    if code != 0:
        raise RuntimeError(f"impossible de créer la branche {nom} : {sortie.strip()[:160]}")
    code, base = await _git(folder, "rev-parse", "HEAD")
    return nom, base.strip()


def consigne_correction(name: str, remarques: list[Remarque]) -> str:
    """Ce que Claude Code reçoit pour corriger : les remarques sérieuses de la dernière relecture, rien d'autre."""
    liste = "\n".join(f"- [{r.gravite}] {r.fichier}:{r.ligne} — {r.probleme}"
                      + (f" Correction proposée : {r.correction}" if r.correction else "") for r in remarques)
    return fill(f"Projet « {name} ». Une relecture de code a relevé ces problèmes sérieux ; %OWNER% t'a demandé de "
                f"les corriger :\n{liste}\n\nCorrige ces remarques-là et rien d'autre, sans poser de question, puis "
                "vérifie que ça tourne (les tests du projet s'il y en a). Termine par un résumé en 2 phrases, en "
                "français, pour Jarvis qui le dira à voix haute.")


async def finir(name: str, folder: Path, *, ok: bool, result: str) -> None:
    """La fin d'une relecture : rapport, carte, bilan dit par Jarvis (consigne interne, sinon annonce)."""
    from jarvis_core.socle.util import ui_hook

    branche, base = _PREPAREES.pop(name, ("", ""))
    if not ok:
        if ui_hook.announce is not None:
            await ui_hook.announce(f"La relecture de {name} s'est interrompue. {result.strip()[:200]}".strip())
        return
    remarques, brut = lire_rapport(result)
    rapport = await asyncio.to_thread(ecrire_rapport, name, folder, branche, remarques, brut)
    try:
        await asyncio.to_thread(poser_carte, name, rapport, remarques, branche)
    except Exception as exc:  # noqa: BLE001 — le rapport est écrit ; la carte manque seulement
        logger.warning("relecture %s : carte du graphe impossible : %s", name, exc)
    _DERNIERES[name] = {"rapport": rapport, "branche": branche, "base": base, "remarques": remarques}
    if ui_hook.prompt is not None:
        ui_hook.prompt(consigne_fin(name, branche, remarques))
    elif ui_hook.announce is not None:
        await ui_hook.announce(f"Relecture de {name} finie : {bilan(remarques)}.")


__all__ = ["DEBUT", "DOSSIER", "FIN", "INTERDITS", "OUTILS", "PERMISSION", "SERIEUSES", "Remarque", "bilan",
           "branche_correction", "consigne", "consigne_correction", "consigne_fin", "dernier", "ecrire_rapport", "finir", "lire_rapport", "note_greffon",
           "poser_carte", "preparer", "rapport_de_carte"]
