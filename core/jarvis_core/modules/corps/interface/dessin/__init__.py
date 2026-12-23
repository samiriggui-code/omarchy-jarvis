"""Le service dessin (21/12) : Archify est le moteur de dessin du Core, la vue graphe en est l'interface.

    dessiner(sujet, mode, qui) → {nom, titre, noeuds, secondes, sujet, mode}

  - un FOURNISSEUR par sujet (`fournisseurs.py`) lit les données, les filtre selon celui qui demande (`Demandeur`) AVANT
    de produire quoi que ce soit, et dit quels modes il sait remplir ;
  - un TRADUCTEUR par mode (`traducteurs.py`) change ces données en candidat Archify ;
  - le programme d'Archify (`~/.claude/skills/archify`, local, sans clé ni réseau, aucun modèle) rend la page dans le
    dossier des diagrammes (`~/.local/share/jarvis/diagrams/illustration-<sujet>[-<mode>].html`) ; le relais de
    l'interface la sert déjà (`/diagram/<nom>`) et l'outil `diagram` sait la parcourir.

Le mode par défaut d'un sujet garde le nom d'avant (`illustration-<sujet>`) : les pages et les ordres du 21/12 marchent
comme avant. Une page ne contient que ce que celui qui demande a le droit de lire : on ne masque jamais après coup.

VERSION FIGÉE. Jarvis dessine avec Archify `VERSION_ARCHIFY` et refuse toute autre version installée : l'atlas hors code
(`atlas.mjs`) lit le format interne d'Archify, qui peut changer à une mise à jour. Pour changer de version : installer la
nouvelle, mettre son numéro dans `VERSION_ARCHIFY`, lancer `python -m jarvis_core.tests dessin` ; s'il n'est pas vert,
remettre l'ancienne version d'Archify et l'ancien numéro.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .fournisseurs import CORE, FOURNISSEURS, Demandeur, Fournisseur, Vide
from .traducteurs import TRADUCTEURS

logger = logging.getLogger("jarvis.dessin")

HOME = Path.home()
DIAGRAMS = HOME / ".local/share/jarvis/diagrams"
ARCHIFY = Path(os.environ.get("JARVIS_ARCHIFY", HOME / ".claude/skills/archify/bin/archify.mjs"))
VERSION_ARCHIFY = "3.4.0"                              # la version essayée (lots 1 et 2, 21/12) ; voir plus haut
ATLAS = Path(__file__).with_name("atlas.mjs")          # l'atlas pour des données qui ne sont pas du code
_ENV = {"ARCHIFY_UPDATE_CHECK_DISABLED": "1", "ARCHIFY_UPDATE_NOTICE_DISABLED": "1"}
LIBELLES = {mode: libelle for mode, (_, libelle, _) in TRADUCTEURS.items()} | {"atlas": "atlas"}

__all__ = ["ARCHIFY", "DIAGRAMS", "VERSION_ARCHIFY", "Demandeur", "FOURNISSEURS", "LIBELLES", "Vide", "atlas", "dessiner",
           "liste", "modes", "nom", "version_installee"]


def version_installee() -> str:
    """La version de la compétence Archify installée (son `skill-release.json`), vide si elle est illisible."""
    try:
        return str(json.loads((ARCHIFY.parents[1] / "skill-release.json").read_text("utf-8")).get("version") or "")
    except (OSError, ValueError):
        return ""


def _verifier_archify() -> None:
    if not ARCHIFY.is_file():
        raise RuntimeError("Archify n'est pas installé (~/.claude/skills/archify)")
    v = version_installee()
    if v != VERSION_ARCHIFY:
        raise RuntimeError(f"Archify {v or '?'} est installé, Jarvis est figé sur {VERSION_ARCHIFY} "
                           "(changer de version : voir dessin/__init__.py)")


def modes(sujet: str) -> tuple[str, ...]:
    return FOURNISSEURS[sujet].modes if sujet in FOURNISSEURS else ()


def nom(sujet: str, mode: str = "") -> str:
    """Le nom de la page : le mode par défaut garde le nom d'avant le service (« illustration-<sujet> »)."""
    if not mode or mode == next(iter(modes(sujet)), mode):
        return f"illustration-{sujet}"
    return f"illustration-{sujet}-{mode}"


def _node() -> str:
    return "/usr/bin/node" if Path("/usr/bin/node").is_file() else (shutil.which("node") or "node")


def _poser(page: Path, sortie: Path) -> None:
    DIAGRAMS.mkdir(parents=True, exist_ok=True)
    tmp = sortie.with_suffix(".tmp")
    shutil.copyfile(page, tmp)
    tmp.replace(sortie)                                 # jamais une page à moitié écrite devant l'interface


def _rendre(type_archify: str, candidat: dict[str, Any], sortie: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="jarvis-illustration-") as tmp:
        cand, html = Path(tmp) / "candidate.json", Path(tmp) / "page.html"
        candidat["meta"]["output"] = html.name
        cand.write_text(json.dumps(candidat, ensure_ascii=False), encoding="utf-8")
        p = subprocess.run([_node(), str(ARCHIFY), "finalize", type_archify, str(cand), str(html), "--quality",
                            "standard", "--no-update-notice", "--json"], cwd=tmp, capture_output=True, text=True,
                           timeout=180, env={**os.environ, **_ENV})
        if not html.is_file():
            raise RuntimeError(f"Archify a refusé le dessin : {_diagnostics(p.stdout) or (p.stdout or p.stderr)[-400:]}")
        _poser(html, sortie)


def _diagnostics(sortie: str) -> str:
    """Les messages d'erreur du rapport JSON d'Archify (sans ses simples avertissements de langue)."""
    try:
        rapport = json.loads(sortie)
    except ValueError:
        return ""
    msgs = [str(d.get("message") or "") for d in rapport.get("diagnostics") or []
            if isinstance(d, dict) and d.get("code") != "i18n/locale-fallback"]
    return " · ".join(m for m in msgs if m)[:400]


def _atlas(sortie: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="jarvis-atlas-") as tmp:
        p = subprocess.run([_node(), str(ARCHIFY), "code-analysis", "prepare", str(CORE.parent), "--out", tmp,
                            "--locale", "en", "--language", "py"], cwd=tmp, capture_output=True, text=True,
                           timeout=900, env={**os.environ, **_ENV})
        pages = sorted(Path(tmp).rglob("*.analysis.html"))
        if not pages:
            raise RuntimeError(f"l'analyse du code a échoué : {(p.stdout or p.stderr)[-400:]}")
        _poser(pages[0], sortie)


def _fournisseur(sujet: str, mode: str) -> tuple[Fournisseur, str]:
    if sujet not in FOURNISSEURS:
        raise ValueError(f"sujet inconnu « {sujet} » (sujets : {', '.join(FOURNISSEURS)})")
    f = FOURNISSEURS[sujet]
    mode = mode or f.modes[0]
    if mode not in f.modes:
        raise ValueError(f"« {sujet} » ne se dessine pas en {LIBELLES.get(mode, mode)} "
                         f"(modes : {', '.join(LIBELLES.get(m, m) for m in f.modes)})")
    return f, mode


def dessiner(sujet: str, mode: str = "", qui: Demandeur | None = None) -> dict[str, Any]:
    """Dessine (ou redessine) le sujet dans le mode (défaut : le premier du fournisseur), pour `qui` (défaut : celui
    qui parle). Lève ValueError (sujet, mode, rien à dessiner), PermissionError (droits) ou RuntimeError (Archify)."""
    f, mode = _fournisseur(sujet, mode)
    qui = qui or Demandeur.courant()
    if qui.role not in f.lecteurs:                      # avant toute lecture : rien n'est produit pour qui n'a pas le droit
        raise PermissionError("les illustrations sont réservées au propriétaire")
    _verifier_archify()
    debut, sortie = time.monotonic(), DIAGRAMS / f"{nom(sujet, mode)}.html"
    if f.donnees is None:
        _atlas(sortie)
        titre, n = "Atlas du code du Core", 0
    else:
        donnees = f.donnees(mode, qui)
        type_archify, _, traduire = TRADUCTEURS[mode]
        _rendre(type_archify, traduire(donnees), sortie)
        titre, n = donnees.titre, len(donnees.noeuds) or len(donnees.evenements)
    s = round(time.monotonic() - debut, 1)
    logger.info("dessin %s en %s : %s éléments en %s s", sujet, mode, n, s)
    return {"nom": nom(sujet, mode), "titre": titre, "noeuds": n, "secondes": s, "sujet": sujet, "mode": mode}


def liste() -> list[dict[str, Any]]:
    """Les sujets, leurs modes et pour chacun la date du dernier dessin (0 = jamais fait). `nom` et `fait` au premier
    niveau sont ceux du mode par défaut (la forme d'avant le service)."""
    out = []
    for sujet, f in FOURNISSEURS.items():
        ms = []
        for m in f.modes:
            page = DIAGRAMS / f"{nom(sujet, m)}.html"
            ms.append({"mode": m, "libelle": LIBELLES.get(m, m), "nom": nom(sujet, m),
                       "fait": page.stat().st_mtime if page.is_file() else 0})
        out.append({"sujet": sujet, "quoi": f.quoi, "nom": ms[0]["nom"], "fait": ms[0]["fait"], "modes": ms})
    return out


def atlas(donnees: dict[str, Any], dossier: Path) -> dict[str, Any]:
    """L'atlas d'Archify pour des données qui ne sont pas du code (`atlas.mjs`) : → {domaines, entites, liens, faits,
    constats, erreurs} et `<dossier>/atlas.html`. Les données doivent déjà être filtrées pour celui qui demande."""
    _verifier_archify()
    dossier.mkdir(parents=True, exist_ok=True)
    entree = dossier / "donnees.json"
    entree.write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    p = subprocess.run([_node(), str(ATLAS), str(ARCHIFY.parents[1]), str(entree), str(dossier)], cwd=dossier,
                       capture_output=True, text=True, timeout=120, env={**os.environ, **_ENV})
    if p.returncode != 0 or not (dossier / "atlas.html").is_file():
        raise RuntimeError(f"atlas impossible : {(p.stderr or p.stdout)[-400:]}")
    return json.loads(p.stdout.strip().splitlines()[-1])
