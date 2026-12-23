"""La mémoire de Jarvis, PARTIE DU CORE : ce qu'il sait de tes projets, de GitHub, de tes décisions, de Plex et de la famille.

Chaque source est transformée en fichiers lisibles dans ~/.local/share/jarvis/journal/ (la vérité, sauvegardée avec tout
~/.local/share/jarvis), puis indexée dans le palais MemPalace (recherche par le sens, en français, 100 % local) :

  aile « projets »      : git (branches, commits, dépôt GitHub : branches distantes et PR), docs et HANDOFF de chaque dépôt
  aile « decisions »    : ce que Samir décide (outil `memoire_retenir`) — daté, jamais perdu
  aile « plex »         : bibliothèque, séries en cours, ce qui a été regardé
  aile « famille »      : fiches des proches et séances de révision (local seulement)
  aile « conversations » : chaque échange réel avec Jarvis
  aile « notes »        : briefs et notes Obsidian de Jarvis

Rien n'est jamais supprimé ; les secrets (clés, jetons, mots de passe) sont masqués avant d'être écrits.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.memory")
HOME = Path.home()
JOURNAL = HOME / ".local/share/jarvis/journal"
PROJECTS = HOME / "Projects"
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build", ".cache", "target", ".archify",
              "docs/research", "research", "out", "coverage", ".pytest_cache"}
_DOC_EXT = {".md", ".txt", ".rst"}


def _clean(text: str) -> str:
    from jarvis_core.socle.securite.memory_guard import sanitize

    return sanitize(text, "journal")      # secrets masqués, caractères invisibles et lignes d'injection retirés


def _write(path: Path, text: str) -> bool:
    """Écrit seulement si le contenu a changé (rend True si c'est le cas : il faudra ré-indexer)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = _clean(text)
    if path.exists() and path.read_text(encoding="utf-8", errors="ignore") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def _run(cmd: list[str], cwd: Path | None = None, timeout: int = 25) -> str:
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


# ── projets : git local + GitHub ────────────────────────────────────────────────
def _github_slug(repo: Path) -> str:
    url = _run(["git", "remote", "get-url", "origin"], repo)
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?$", url)
    return m.group(1) if m else ""


def _project_note(repo: Path) -> str:
    name = repo.name
    lines = [f"# Projet {name}", "", f"_Dossier : ~/Projects/{name} · état relevé le {datetime.now():%d/%m/%Y %H:%M}_", ""]
    branch = _run(["git", "branch", "--show-current"], repo)
    lines += [f"Branche actuelle : {branch or '(détachée)'}"]
    dirty = len([x for x in _run(["git", "status", "--short"], repo).splitlines() if x.strip()])
    lines += [f"Fichiers modifiés non enregistrés : {dirty}", ""]
    br = _run(["git", "for-each-ref", "--sort=-committerdate", "--format=%(refname:short) | %(committerdate:short) | %(subject)",
               "refs/heads", "refs/remotes"], repo)
    lines += ["## Branches (local et distantes), les plus récentes d'abord", *[f"- {b}" for b in br.splitlines()[:40]], ""]
    log = _run(["git", "log", "--all", "-n", "40", "--date=short", "--format=%h | %ad | %an | %s"], repo)
    lines += ["## Derniers commits (toutes branches)", *[f"- {c}" for c in log.splitlines()], ""]
    slug = _github_slug(repo)
    if slug:
        prs = _run(["gh", "pr", "list", "--repo", slug, "--state", "all", "--limit", "15", "--json",
                    "number,title,state,headRefName,updatedAt"], timeout=25)
        try:
            lines += ["## Pull requests GitHub", *[f"- #{p['number']} [{p['state']}] {p['title']} ({p['headRefName']}, {p['updatedAt'][:10]})"
                                                  for p in json.loads(prs or "[]")], ""]
        except ValueError:
            pass
        rb = _run(["gh", "api", f"repos/{slug}/branches?per_page=100", "-q", ".[].name"], timeout=25)
        if rb:
            lines += [f"## Branches sur GitHub ({slug})", *[f"- {b}" for b in rb.splitlines()[:60]], ""]
    return "\n".join(lines)


def _stage_docs(repo: Path, dest: Path) -> bool:
    """Copie les documents (md / txt / rst) du dépôt — pas le code, pas les dépendances — dans le journal."""
    changed, n = False, 0
    for f in sorted(repo.rglob("*")):
        if n >= 250:
            break
        rel = f.relative_to(repo)
        if any(part in _SKIP_DIRS or part.startswith(".") and part not in (".jarvis",) for part in rel.parts[:-1]):
            continue
        if f.suffix.lower() not in _DOC_EXT or not f.is_file() or f.stat().st_size > 150_000:
            continue
        if re.search(r"(^|/)(\.env|secrets?)", str(rel), re.I):
            continue
        try:
            changed |= _write(dest / rel, f.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        n += 1
    return changed


def collect_projects() -> dict[str, bool]:
    changed = {"projets": False}
    if not PROJECTS.is_dir():
        return changed
    for repo in sorted(PROJECTS.iterdir()):
        if not (repo / ".git").exists():
            continue
        try:
            changed["projets"] |= _write(JOURNAL / "projets" / f"{repo.name}.md", _project_note(repo))
            changed["projets"] |= _stage_docs(repo, JOURNAL / "projets-docs" / repo.name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("projet %s : %s", repo.name, exc)
    return changed


# ── Plex ────────────────────────────────────────────────────────────────────────
async def collect_plex() -> dict[str, bool]:
    try:
        from jarvis_core.modules.maison.cinema.plex import PlexAdapter

        px = PlexAdapter()
        if not getattr(px, "configured", True):
            return {"plex": False}
        sections = (await px._fetch("/library/sections")).get("Directory", [])
        out = [f"# Plex — relevé du {datetime.now():%d/%m/%Y %H:%M}", ""]
        for sec in sections:
            kind = sec.get("type")
            if kind not in ("movie", "show"):
                continue
            items = (await px._fetch(f"/library/sections/{sec['key']}/all", sort="addedAt:desc")).get("Metadata", [])
            out += [f"## {sec.get('title')} ({len(items)})", "Derniers ajouts : " + ", ".join(f"{m.get('title')} ({m.get('year')})" for m in items[:12]), ""]
            if kind == "show":
                prog = [m for m in items if m.get("viewedLeafCount") and m.get("leafCount", 0) > m.get("viewedLeafCount", 0)]
                out += ["Séries en cours : " + (", ".join(f"{m['title']} ({m['viewedLeafCount']}/{m['leafCount']} épisodes vus)" for m in prog[:20]) or "aucune"), ""]
            else:
                seen = [m for m in items if m.get("viewCount")]
                out += [f"Films déjà vus : {len(seen)} sur {len(items)}", ""]
        hist = (await px._fetch("/status/sessions/history/all", sort="viewedAt:desc")).get("Metadata", [])[:40]
        if hist:
            out += ["## Regardé récemment", *[f"- {datetime.fromtimestamp(int(h.get('viewedAt', 0))):%d/%m %H:%M} · "
                                              f"{(h.get('grandparentTitle') + ' — ') if h.get('grandparentTitle') else ''}{h.get('title')}" for h in hist if h.get("viewedAt")]]
        return {"plex": _write(JOURNAL / "plex" / "plex.md", "\n".join(out))}
    except Exception as exc:  # noqa: BLE001
        logger.debug("plex : %s", exc)
        return {"plex": False}


# ── famille : fiches des proches et séances de révision (local seulement) ────────
def collect_family() -> dict[str, bool]:
    changed = False
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        v = _vault()
        base = (v / "Jarvis") if v else None
        if base and base.is_dir():
            for sub in ("Proches", "Séances"):
                for f in (base / sub).glob("*.md") if (base / sub).is_dir() else []:
                    changed |= _write(JOURNAL / "famille" / sub / f.name, f.read_text(encoding="utf-8", errors="ignore"))
    except Exception as exc:  # noqa: BLE001
        logger.debug("famille : %s", exc)
    return {"famille": changed}


# ── décisions retenues par Samir ────────────────────────────────────────────────
def remember(kind: str, text: str, project: str = "") -> Path:
    """Consigne une décision / un fait / une idée, datée, dans l'aile « decisions »."""
    now = datetime.now()
    from jarvis_core.socle.util.texte import plier_ascii

    folded = plier_ascii(text)     # « dépôt » → « depot »
    slug = re.sub(r"[^a-z0-9]+", "-", folded)[:48].strip("-") or "note"
    head = f"# {kind.capitalize()} du {now:%d/%m/%Y à %H:%M}" + (f" — projet {project}" if project else "")
    contenu = _clean(f"{head}\n\n{text.strip()}\n")
    # Deux décisions de la même minute qui commencent pareil : deux fichiers, jamais l'une à la place de l'autre.
    for n in itertools.count(1):
        f = JOURNAL / "decisions" / f"{now:%Y-%m-%d_%H%M}-{slug}{'' if n == 1 else f'-{n}'}.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            with f.open("x", encoding="utf-8") as fh:
                fh.write(contenu)
            return f
        except FileExistsError:
            if f.read_text(encoding="utf-8", errors="ignore") == contenu:
                return f
    raise AssertionError("inatteignable")


# ── indexation ──────────────────────────────────────────────────────────────────
_state = {"mined": {}}      # aile → empreinte (nombre de fichiers, date la plus récente) déjà indexée
_WINGS = {   # aile → (dossier, mode)
    "projets": (JOURNAL / "projets", "projects"),
    "projets-docs": (JOURNAL / "projets-docs", "projects"),
    "decisions": (JOURNAL / "decisions", "projects"),
    "plex": (JOURNAL / "plex", "projects"),
    "famille": (JOURNAL / "famille", "projects"),
}


def _stamp(d: Path) -> tuple[int, float]:
    fs = [f for f in d.rglob("*") if f.is_file()] if d.is_dir() else []
    return len(fs), max((f.stat().st_mtime for f in fs), default=0.0)


_index_lock = asyncio.Lock()      # une seule indexation à la fois (l'outil memoire_retenir et le relevé périodique)


async def _index(force: bool = False) -> None:
    from . import palace

    if not palace.available():
        return
    async with _index_lock:
        for wing, (d, mode) in _WINGS.items():
            st = _stamp(d)
            if st[0] and (force or _state["mined"].get(wing) != st):
                _state["mined"][wing] = st
                await palace._mine(d, mode, wing)
        await palace.mine_async(force=force)           # conversations + notes Obsidian


async def run_once(force: bool = False) -> None:
    await asyncio.to_thread(collect_projects)
    await asyncio.to_thread(collect_family)
    await collect_plex()
    await _index(force)


async def keeper() -> None:
    """Tâche permanente du Core : relevé et indexation 1 min après le démarrage, puis toutes les 20 minutes."""
    await asyncio.sleep(60)
    while True:
        try:
            await run_once()
        except Exception as exc:  # noqa: BLE001
            logger.warning("mémoire : %s", exc)
        await asyncio.sleep(1200)
