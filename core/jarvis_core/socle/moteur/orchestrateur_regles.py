"""Règles de l'orchestrateur (équipe de trois agents) : rien que du calcul, sans réseau, sans Claude, sans interface.

Jarvis est l'ORCHESTRATEUR d'un projet ; deux sous-agents Claude Code travaillent chacun dans son dossier :
  <projet>/.agents/backend   worktree git, branche jarvis/<sujet>-backend
  <projet>/.agents/front     worktree git, branche jarvis/<sujet>-front
  <projet>/.agents/coordination   CDC.md, TACHES.json, JOURNAL.md, etat.json
Les dossiers des agents partagent le dépôt du projet : une branche commitée par un agent est visible tout de suite
dans le dossier original, sans aucun push. Seul l'orchestrateur intègre (merge) et, avec l'accord du propriétaire, pousse.

Module sans import relatif : `_smoke_orchestrateur` le charge seul, même sans le venv complet du Core.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROLES = ("backend", "front")
AGENTS_DIR = ".agents"
EXCLUDE_LINE = "/.agents/"
MAX_ESSAIS = 2                       # un lot raté est renvoyé deux fois à son agent, puis le propriétaire est prévenu

_FRONT_DIRS = ("frontend", "front", "web", "ui", "client", "app", "apps/web", "apps/front", "")
_BACK_DIRS = ("core", "backend", "moteur", "api", "server", "")


# ── Dossiers ───────────────────────────────────────────────────────────────

def agents_dir(projet: Path) -> Path:
    return projet / AGENTS_DIR


def worktree(projet: Path, role: str) -> Path:
    return agents_dir(projet) / role


def coordination(projet: Path) -> Path:
    return agents_dir(projet) / "coordination"


def branche_agent(cible: str, role: str) -> str:
    """Branche d'un sous-agent, dérivée de la branche d'intégration : main → jarvis/equipe-backend."""
    base = cible if cible.startswith("jarvis/") else "jarvis/equipe"
    return f"{base}-{role}"


def exclure_agents(exclude: str) -> str:
    """Contenu de .git/info/exclude avec l'atelier ignoré (local : rien n'est commité dans le projet)."""
    lignes = exclude.splitlines()
    if EXCLUDE_LINE in (l.strip() for l in lignes):
        return exclude
    return (exclude.rstrip("\n") + "\n" if exclude.strip() else "") + \
        "# Atelier des agents de Jarvis (worktrees, coordination)\n" + EXCLUDE_LINE + "\n"


# ── Lots ───────────────────────────────────────────────────────────────────

def lire_taches(texte: str) -> dict[str, list[dict[str, Any]]]:
    """TACHES.json écrit par la découpe → {"backend": [...], "front": [...]} validé.

    Chaque lot : id, titre, consigne, criteres (liste), depend (liste d'id, facultatif)."""
    brut = texte.strip()
    m = re.search(r"\{.*\}", brut, re.S)               # tolère un bloc ```json autour
    data = json.loads(m.group(0) if m else brut)
    out: dict[str, list[dict[str, Any]]] = {}
    vus: set[str] = set()
    for role in ROLES:
        lots = []
        for lot in data.get(role) or []:
            lid = str(lot.get("id") or "").strip()
            if not lid or lid in vus:
                raise ValueError(f"lot sans id ou en double : {lid!r}")
            vus.add(lid)
            lots.append({"id": lid, "titre": str(lot.get("titre") or lid)[:120],
                         "consigne": str(lot.get("consigne") or "").strip(),
                         "criteres": [str(c) for c in (lot.get("criteres") or [])],
                         "depend": [str(d) for d in (lot.get("depend") or [])]})
        out[role] = lots
    if not any(out.values()):
        raise ValueError("aucun lot")
    for role, lots in out.items():
        for lot in lots:
            inconnus = [d for d in lot["depend"] if d not in vus]
            if inconnus:
                raise ValueError(f"{lot['id']} dépend de lots inconnus : {', '.join(inconnus)}")
    return out


def prochain_lot(taches: dict[str, list[dict[str, Any]]], role: str, faits: set[str],
                 bloques: set[str] | frozenset[str] = frozenset()) -> dict[str, Any] | None:
    """Premier lot du rôle ni fait ni bloqué dont toutes les dépendances sont intégrées."""
    for lot in taches.get(role, []):
        if lot["id"] in faits or lot["id"] in bloques:
            continue
        if all(d in faits for d in lot["depend"]):
            return lot
        return None                                  # l'ordre est respecté : on n'en saute pas un qui attend
    return None


def termine(taches: dict[str, list[dict[str, Any]]], faits: set[str]) -> bool:
    return all(l["id"] in faits for lots in taches.values() for l in lots)


# ── Contrôles de l'orchestrateur (relancés par lui, jamais crus sur parole) ───────

def _pm(pkg_dir: Path) -> str:
    return "pnpm" if (pkg_dir / "pnpm-lock.yaml").exists() else "npm"


def node_tests(d: Path) -> bool:
    """Des tests pour le lanceur intégré de Node (node --test) : *.test.{js,mjs,cjs} ou un dossier test/ avec du JS."""
    pats = ("*.test.js", "*.test.mjs", "*.test.cjs", "*.spec.js", "*.spec.mjs")
    for base in (d, d / "test", d / "tests"):
        if base.is_dir() and any(next(base.glob(p), None) for p in pats):
            return True
    t = d / "test"
    return t.is_dir() and any(next(t.glob(p), None) for p in ("*.js", "*.mjs", "*.cjs"))


def controles(dossier: Path, role: str) -> list[tuple[Path, str]]:
    """(dossier, commande shell) à faire passer dans le worktree de l'agent avant d'intégrer son lot."""
    if role == "front":
        for sub in _FRONT_DIRS:
            pkg = dossier / sub / "package.json"
            if not pkg.is_file():
                continue
            try:
                info = json.loads(pkg.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            scripts = info.get("scripts") or {}
            if not any(s in scripts for s in ("typecheck", "build", "lint", "test")):
                # Front sans outil de build (JS natif) mais avec des tests Node : le lanceur intégré de Node les passe.
                if node_tests(pkg.parent):
                    deps = info.get("dependencies") or info.get("devDependencies")
                    pm = _pm(pkg.parent)
                    install = [f"[ -d node_modules ] || {pm} install --silent"] if deps else []
                    return [(pkg.parent, " && ".join([*install, "node --test"]))]
                continue
            pm = _pm(pkg.parent)
            install = f"[ -d node_modules ] || {pm} install --silent"
            etapes = [f"{pm} run {s}" for s in ("typecheck", "lint", "build") if s in scripts]
            if "test" in scripts and "no test specified" not in scripts["test"]:
                etapes.append(f"CI=1 {pm} test")
            return [(pkg.parent, " && ".join([install, *etapes]))]
        return []
    for sub in _BACK_DIRS:
        d = dossier / sub
        if not d.is_dir():
            continue
        if (d / "tests").is_dir() or any(d.glob("test_*.py")):
            venv = next((v for v in (d / ".venv", dossier / ".venv") if (v / "bin/activate").exists()), None)
            prep = f". {venv}/bin/activate; " if venv else \
                ("[ -x .venv/bin/python ] || python -m venv .venv; . .venv/bin/activate; "
                 + ("pip install -q -r requirements.txt; " if (d / "requirements.txt").is_file() else
                    "pip install -q -e '.[dev]' 2>/dev/null || pip install -q -e .; " if (d / "pyproject.toml").is_file() else "")
                 + "python -c 'import pytest' 2>/dev/null || pip install -q pytest; ")
            return [(d, prep + "python -m pytest -q")]
        if (d / "package.json").is_file() and sub:      # backend Node
            try:
                scripts = json.loads((d / "package.json").read_text(encoding="utf-8")).get("scripts") or {}
            except (OSError, ValueError):
                scripts = {}
            pm = _pm(d)
            etapes = [f"{pm} run {s}" for s in ("typecheck", "build") if s in scripts]
            if "test" in scripts:
                etapes.append(f"CI=1 {pm} test")
            if etapes:
                return [(d, " && ".join([f"[ -d node_modules ] || {pm} install --silent", *etapes]))]
    return []


# ── Rendu du front ─────────────────────────────────────────────────────────

_ERREURS_FRONT = (
    (re.compile(r"Unhandled Runtime Error|Runtime Error", re.I), "erreur d'exécution React/Next.js"),
    (re.compile(r"Build Error|Failed to compile|Module not found", re.I), "erreur de compilation"),
    (re.compile(r"Hydration failed|hydration mismatch", re.I), "erreur d'hydratation React"),
    (re.compile(r"Application error: a (client|server)-side exception", re.I), "exception côté client ou serveur"),
    (re.compile(r"nextjs__container_errors|data-nextjs-dialog", re.I), "fenêtre d'erreur Next.js"),
    (re.compile(r"\[plugin:vite[^\]]*\]|vite-error-overlay", re.I), "erreur Vite"),
)


def erreur_front(statut: int | None, html: str) -> str | None:
    """Ce qui cloche dans la page du serveur de dev, ou None si elle s'affiche sans erreur."""
    if statut is None:
        return "le serveur de dev ne répond pas"
    if statut >= 500:
        return f"le serveur de dev renvoie une erreur {statut}"
    for motif, quoi in _ERREURS_FRONT:
        if motif.search(html or ""):
            return quoi
    return None


# ── Décision ───────────────────────────────────────────────────────────────

def decision(*, commits: int, controles_ok: bool, essais: int, max_essais: int = MAX_ESSAIS) -> str:
    """integrer | corriger (renvoyé à l'agent) | bloque (le propriétaire est prévenu)."""
    if commits > 0 and controles_ok:
        return "integrer"
    return "corriger" if essais < max_essais else "bloque"


def resume_sortie(sortie: str, lignes: int = 25, max_car: int = 3000) -> str:
    """La fin utile d'une sortie de tests ou de build, pour la consigne de correction."""
    garde = [l for l in sortie.strip().splitlines() if l.strip()][-lignes:]
    return "\n".join(garde)[-max_car:]


def ligne_journal(quand: str, role: str, lot: str, quoi: str, detail: str = "") -> str:
    return f"- {quand} · {role} · {lot} · {quoi}" + (f" — {detail}" if detail else "")
