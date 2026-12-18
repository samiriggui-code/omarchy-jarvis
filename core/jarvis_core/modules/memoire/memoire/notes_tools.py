"""Outils notes exposés à l'agent : le coffre Obsidian de l'utilisateur.

Tout reste confiné au coffre (chemins résolus puis vérifiés) et ne touche
que des fichiers .md — jamais .obsidian/ ni les canvas. Rien n'est supprimé.

Coffre : JARVIS_OBSIDIAN_VAULT, sinon le coffre ouvert dans Obsidian
(~/.config/obsidian/obsidian.json).
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

logger = logging.getLogger("jarvis.brain.notes")


def _text(msg: str, *, error: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"content": [{"type": "text", "text": msg}]}
    if error:
        out["is_error"] = True
    return out


def _vault() -> Path | None:
    if env := os.environ.get("JARVIS_OBSIDIAN_VAULT"):
        return Path(env).expanduser()
    try:
        cfg = json.loads((Path.home() / ".config/obsidian/obsidian.json").read_text())
    except Exception:  # noqa: BLE001
        return None
    vaults = sorted(cfg.get("vaults", {}).values(), key=lambda v: (not v.get("open"), -v.get("ts", 0)))
    return Path(vaults[0]["path"]) if vaults else None


def _note_path(vault: Path, title: str) -> Path:
    """Titre → chemin .md dans le coffre ; refuse toute sortie du coffre."""
    name = re.sub(r'[\\:*?"<>|]', "", title.strip()).strip("/ ") or "Sans titre"
    path = (vault / (name if name.endswith(".md") else f"{name}.md")).resolve()
    if vault.resolve() not in path.parents or ".obsidian" in path.parts:
        raise ValueError("chemin hors du coffre")
    return path


def _notes(vault: Path) -> list[Path]:
    return [p for p in vault.rglob("*.md") if ".obsidian" not in p.parts]


@tool(
    "note_write",
    "Écrit dans les notes Obsidian de l'utilisateur. Sans `title` : ajoute une ligne "
    "horodatée à la note du jour. Avec `title` : ajoute à cette note (créée si besoin), "
    "par ex. « Courses », « Idées ». `replace`=true réécrit la note entière.",
    {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "title": {"type": "string"},
            "replace": {"type": "boolean"},
        },
        "required": ["text"],
        "additionalProperties": False,
    },
)
async def note_write(a: dict[str, Any]) -> dict[str, Any]:
    vault = _vault()
    if vault is None or not vault.is_dir():
        return _text("aucun coffre Obsidian trouvé", error=True)
    now = datetime.now()
    title = (a.get("title") or "").strip()
    from jarvis_core.socle.securite.memory_guard import sanitize

    text = sanitize(str(a["text"]).strip(), "note")          # secrets masqués, lignes d'injection retirées
    try:
        path = _note_path(vault, title or now.strftime("%Y-%m-%d"))
    except ValueError as exc:
        return _text(str(exc), error=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    if a.get("replace"):
        path.write_text(text + "\n", encoding="utf-8")
    else:
        line = f"- {now.strftime('%H:%M')} {text}" if not title else f"- {text}"
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        sep = "" if not existing or existing.endswith("\n") else "\n"
        path.write_text(existing + sep + line + "\n", encoding="utf-8")
    rel = path.relative_to(vault.resolve())
    logger.info("note · %s", rel)
    return _text(f"noté dans « {rel.with_suffix('')} »")


@tool(
    "note_read",
    "Lit une note Obsidian par son titre (sans `title` : la note du jour).",
    {"type": "object", "properties": {"title": {"type": "string"}}, "additionalProperties": False},
)
async def note_read(a: dict[str, Any]) -> dict[str, Any]:
    vault = _vault()
    if vault is None:
        return _text("aucun coffre Obsidian trouvé", error=True)
    title = (a.get("title") or "").strip() or datetime.now().strftime("%Y-%m-%d")
    try:
        path = _note_path(vault, title)
    except ValueError as exc:
        return _text(str(exc), error=True)
    if not path.exists():
        # Titre approximatif : première note dont le nom le contient.
        hits = [p for p in _notes(vault) if title.lower() in p.stem.lower()]
        if not hits:
            return _text(f"aucune note « {title} »", error=True)
        path = hits[0]
    return _text(f"# {path.stem}\n{path.read_text(encoding='utf-8')[:6000]}")


@tool(
    "note_search",
    "Cherche un mot ou une phrase dans toutes les notes Obsidian ; rend les titres et les lignes trouvées.",
    {"query": str},
)
async def note_search(a: dict[str, Any]) -> dict[str, Any]:
    vault = _vault()
    if vault is None:
        return _text("aucun coffre Obsidian trouvé", error=True)
    q = str(a.get("query") or "").strip().lower()
    out: list[str] = []
    for p in sorted(_notes(vault), key=lambda p: p.stat().st_mtime, reverse=True):
        lines = [ln.strip() for ln in p.read_text(encoding="utf-8", errors="replace").splitlines() if q in ln.lower()]
        if lines or q in p.stem.lower():
            out.append(f"{p.stem} : " + " | ".join(lines[:3]))
        if len(out) >= 15:
            break
    return _text("\n".join(out) or "rien trouvé")


@tool(
    "claude_prompt",
    "Prompt préparé pour Claude Code (« prépare / rédige-moi un prompt pour Claude Code… ») : `prompt` = le texte COMPLET, "
    "prêt à coller (contexte, objectif, fichiers concernés, contraintes, critères de fin), `title` = 3 à 6 mots. "
    "Il s'affiche dans sa propre fenêtre Obsidian (orange, toujours au premier plan), est rangé dans le coffre "
    "(Jarvis/Prompts Claude Code) et copié dans le presse-papiers. À l'oral, résume-le en une phrase, ne le lis pas.",
    {
        "type": "object",
        "properties": {"title": {"type": "string"}, "prompt": {"type": "string"}},
        "required": ["prompt"],
        "additionalProperties": False,
    },
)
async def claude_prompt(a: dict[str, Any]) -> dict[str, Any]:
    import shutil
    import subprocess

    from jarvis_core.socle.securite.privacy import scrub_text
    from jarvis_core.socle.util import ui_hook

    text = scrub_text(str(a.get("prompt") or "").strip(), hide_family=False)   # jamais de clé ni de mot de passe dans le prompt
    if not text:
        return _text("prompt vide", error=True)
    title = " ".join(str(a.get("title") or "").split())[:60] or "Prompt"
    now = datetime.now()
    rel = ""
    vault = _vault()
    if vault is not None and vault.is_dir():
        try:
            path = _note_path(vault, f"Jarvis/Prompts Claude Code/{now:%Y-%m-%d %Hh%M} {' '.join(re.sub(r'[/#^\[\]]', ' ', title).split())}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"# {title}\n\n{text}\n", encoding="utf-8")
            rel = str(path.relative_to(vault.resolve()).with_suffix(""))
        except (OSError, ValueError) as exc:
            logger.warning("prompt Claude Code non rangé : %s", exc)
    copied = False
    if wl := shutil.which("wl-copy"):
        try:
            subprocess.run([wl], input=text.encode(), timeout=3, check=True)
            copied = True
        except Exception:  # noqa: BLE001
            pass
    ui_hook.show("claude_prompt", title=title, text=text, file=rel, copied=copied)
    logger.info("prompt Claude Code · %s", rel or title)
    return _text("prompt affiché dans sa fenêtre" + (f", rangé dans « {rel} »" if rel else "")
                 + (", copié dans le presse-papiers" if copied else ""))


NOTES_TOOLS = [note_write, note_read, note_search, claude_prompt]

__all__ = ["NOTES_TOOLS"]
