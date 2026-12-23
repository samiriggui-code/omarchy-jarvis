"""Mémoire persistante de Jarvis : ce qui alimente l'index plein texte (`memoire_index.py`, SQLite FTS5, 6/11).

Les FICHIERS restent la source de vérité (conversations ~/.local/share/jarvis/conversations/AAAA-MM-JJ.md, notes Obsidian) ;
l'index se reconstruit en les relisant. Aucun modèle, rien ne sort de la machine.

  - `record()` : chaque échange réel est consigné (secrets masqués) ;
  - `mine_async()` : les conversations et les notes qui ont changé entrent dans l'index ;
  - le cerveau interroge par l'outil `palace_query` du serveur MCP « mempalace » (lecture seule). Le nom vient de MemPalace,
    remplacé le 6/11 (170 % de processeur) ; le garder évite de changer les consignes. Son ancien dossier `PALACE` n'est
    plus que lu, une fois, pour reprendre ce qui n'existe plus dans un fichier.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

from . import memoire_index
from jarvis_core.socle.util.env import dossier_etat

logger = logging.getLogger("jarvis.palace")
HOME = Path.home()
PALACE = HOME / ".local/share/jarvis/palace"
CONVOS = HOME / ".local/share/jarvis/conversations"
STAGING = HOME / ".local/share/jarvis/palace-notes"          # copie filtrée des notes (sans les fiches des proches)
_last = {"convos": 0.0, "notes": 0.0}
# 4/11 : l'état de l'indexation survit au redémarrage du Core. Sans lui, chaque démarrage relançait le mineur sur
# TOUTES les conversations et notes (150 % de processeur plusieurs minutes, le ProDesk à 96 °C) alors que rien n'avait
# changé.
ETAT = dossier_etat() / "palace.json"


def _charger_etat() -> None:
    try:
        import json

        d = json.loads(ETAT.read_text(encoding="utf-8"))
        _last["convos"] = float(d.get("convos") or 0.0)
        if isinstance(d.get("notes"), list) and len(d["notes"]) == 2:
            _notes_vues["notes"] = (int(d["notes"][0]), float(d["notes"][1]))
    except (OSError, ValueError, TypeError):
        pass


def _garder_etat() -> None:
    try:
        import json

        ETAT.parent.mkdir(parents=True, exist_ok=True)
        tmp = ETAT.with_suffix(".tmp")
        tmp.write_text(json.dumps({"convos": _last["convos"], "notes": list(_notes_vues.get("notes") or ())}), encoding="utf-8")
        tmp.replace(ETAT)
    except OSError:
        logger.debug("palais : état non gardé", exc_info=True)


def available() -> bool:
    return True


def mcp_server() -> dict:
    """Le serveur MCP du cerveau : la bibliothèque standard seule, quelques Mo, rien ne tourne entre deux questions."""
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "JARVIS_MEMOIRE_INDEX")}
    return {"type": "stdio", "command": sys.executable, "args": ["-I", str(Path(memoire_index.__file__).resolve()), "mcp"], "env": env}


def record(user: str, reply: str, who: str = "") -> None:
    """Ajoute un échange réel (pas une consigne interne) au journal du jour ; secrets masqués."""
    if not available() or not user.strip() or not reply.strip():
        return
    try:
        from jarvis_core.brain import fil
        from jarvis_core.memoire import acces
        from jarvis_core.socle.config.foyer import owner
        from jarvis_core.socle.securite.memory_guard import sanitize

        d = acces.demandeur()
        if acces.auteur(d):  # un autre adulte : sa conversation ne va que dans son fil privé, jamais dans l'index du foyer
            return
        who = who or fil.nom_du_demandeur(d)
        CONVOS.mkdir(parents=True, exist_ok=True)
        now = datetime.now()
        f = CONVOS / f"{now:%Y-%m-%d}.md"
        head = "" if f.exists() else f"# Conversations du {now:%d/%m/%Y}\n"
        with f.open("a", encoding="utf-8") as fh:
            fh.write(f"{head}\n## {now:%H:%M}\n{who or owner()} : {sanitize(user.strip(), "conversation")}\n"
                     f"Jarvis : {sanitize(reply.strip(), "conversation")}\n")
    except Exception as exc:  # noqa: BLE001 — la mémoire ne doit jamais gêner une réponse
        logger.debug("palace.record : %s", exc)


def _stage_notes() -> Path | None:
    """Notes Obsidian de Jarvis (briefs, projets, pense-bête), SANS les fiches des proches ni les inventaires."""
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        v = _vault()
        src = (v / "Jarvis") if v else None
        if not src or not src.is_dir():
            return None
        shutil.rmtree(STAGING, ignore_errors=True)
        shutil.copytree(src, STAGING, ignore=shutil.ignore_patterns("Proches", "Inventaires", "Séances", ".*"))
        return STAGING
    except OSError:
        return None


async def _mine(path: Path, mode: str, wing: str) -> None:
    """Fait entrer `path` dans l'aile `wing` : seuls les fichiers changés sont relus (`mode` : hérité, sans effet)."""
    from jarvis_core.brain import ai_dialogue

    while ai_dialogue.active():  # l'indexation ralentit tout le Core : elle attend la fin du face-à-face
        await asyncio.sleep(15)
    res = await asyncio.to_thread(memoire_index.indexer, path, wing)
    if res["lus"] or res["retires"]:
        logger.info("mémoire : « %s » · %d fichier(s) lu(s), %d retiré(s)", wing, res["lus"], res["retires"])


async def mine_async(force: bool = False) -> None:
    """Indexe les conversations et les notes qui ont changé (jamais bloquant, jamais deux fois en même temps)."""
    if not available():
        return
    if CONVOS.is_dir() and any(CONVOS.glob("*.md")):
        newest = max(f.stat().st_mtime for f in CONVOS.glob("*.md"))
        if force or newest > _last["convos"]:
            _last["convos"] = time.time()
            await _mine(CONVOS, "convos", "conversations")
            _garder_etat()
    await sync_notes(force)


def _notes_source() -> Path | None:
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        v = _vault()
        src = (v / "Jarvis") if v else None
        return src if src and src.is_dir() else None
    except Exception:  # noqa: BLE001
        return None


def _empreinte_notes(src: Path) -> tuple[int, float]:
    """(nombre de notes, date la plus récente) : change dès qu'une note est créée, modifiée, renommée ou supprimée."""
    fs = [f for f in src.rglob("*.md") if not any(p in ("Proches", "Inventaires", "Séances") or p.startswith(".")
                                                    for p in f.relative_to(src).parts[:-1])]
    return len(fs), max((f.stat().st_mtime for f in fs), default=0.0)


_notes_lock = asyncio.Lock()
_notes_vues: dict[str, tuple[int, float]] = {}


async def sync_notes(force: bool = False) -> bool:
    """Notes Obsidian → index, REMPLACÉES et pas empilées (une note modifiée ou disparue y est remplacée ou retirée).
    Rien si aucune note n'a changé."""
    if not available():
        return False
    src = _notes_source()
    if src is None:
        return False
    async with _notes_lock:
        emp = await asyncio.to_thread(_empreinte_notes, src)
        if not force and _notes_vues.get("notes") == emp:
            return False
        notes = await asyncio.to_thread(_stage_notes)
        if notes is None:
            return False
        _last["notes"] = time.time()
        await _mine(notes, "projects", "notes")
        _notes_vues["notes"] = emp
        _garder_etat()
        return True


async def notes_keeper() -> None:
    """Tâche de fond : une note modifiée dans Obsidian est dans le palais en quelques minutes (relevé toutes les 3 min)."""
    _charger_etat()
    await asyncio.sleep(90)
    while True:
        try:
            await sync_notes()
        except Exception as exc:  # noqa: BLE001
            logger.warning("palais · notes : %s", exc)
        await asyncio.sleep(180)


async def keeper() -> None:
    """Tâche de fond : indexation au démarrage (après 60 s) puis toutes les 30 minutes."""
    _charger_etat()
    try:
        repris = await asyncio.to_thread(memoire_index.migrer_palais, PALACE)
        if repris:
            logger.info("mémoire : %d souvenirs repris de MemPalace", repris)
    except Exception as exc:  # noqa: BLE001 — l'ancien dossier illisible ne bloque pas la mémoire
        logger.warning("mémoire : reprise de MemPalace impossible (%s)", exc)
    await asyncio.sleep(60)
    while True:
        try:
            await mine_async()
        except Exception as exc:  # noqa: BLE001
            logger.warning("palais : %s", exc)
        await asyncio.sleep(1800)
