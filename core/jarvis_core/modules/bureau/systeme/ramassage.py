"""Ramasser les processus Claude, Codex et opencode ABANDONNÉS (4/11, repris de Cindy : claude-orphan-reaper).

Un orphelin, c'est un agent dont le programme qui l'a lancé est mort (VS Code fermé de force, terminal tué, lanceur
planté) : il est rattaché au gestionnaire de session (`systemd --user`, ou init) et tourne pour rien — mémoire, et
parfois un cœur entier (une piste pour la chauffe du ProDesk).

Est orphelin, et seulement alors :
  - un processus dont le programme est claude, codex ou opencode ;
  - dont le parent est le gestionnaire de session ou init ;
  - rangé dans un PÉRIMÈTRE d'application (`app-….scope`), jamais dans un SERVICE (l'accès à distance de Claude, une
    mission `jarvis-projet-…`, le Core lui-même : un service a son gestionnaire, il n'est pas abandonné) ;
  - orphelin depuis plus de `bureau.orphelin_min` minutes (défaut 20).
Le ramassage envoie SIGTERM, puis SIGKILL 5 s plus tard s'il résiste ; chacun est écrit au journal. Réglage
`bureau.ramasser_orphelins` pour le couper. Rien d'autre n'est jamais touché.
"""
from __future__ import annotations

import logging
import os
import signal
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.systeme.ramassage")

PROGRAMMES = ("claude", "codex", "opencode")
_VUS: dict[int, float] = {}            # pid → depuis quand on le voit orphelin (le Core ne lit pas l'heure du rattachement)
_RAMASSES: list[dict[str, Any]] = []   # les derniers ramassages (Paramètres, journal)


def _lire(p: Path) -> str:
    try:
        return p.read_text(errors="ignore")
    except OSError:
        return ""


def _gestionnaires() -> set[int]:
    """init et le gestionnaire de la session de cet utilisateur (systemd --user) : les « parents d'adoption »."""
    out = {1}
    for proc in Path("/proc").glob("[0-9]*"):
        if _lire(proc / "comm").strip() == "systemd" and proc.stat().st_uid == os.getuid():
            if "--user" in _lire(proc / "cmdline").replace("\0", " "):
                out.add(int(proc.name))
    return out


def _programme(proc: Path) -> str:
    """claude / codex / opencode, d'après l'exécutable ou le premier argument (codex et opencode tournent sous node)."""
    args = [a for a in _lire(proc / "cmdline").split("\0") if a]
    noms = {Path(_lire(proc / "comm").strip()).name}
    noms |= {Path(a).name for a in args[:2]}
    return next((p for p in PROGRAMMES if p in noms), "")


def orphelins(*, depuis_min: float | None = None) -> list[dict[str, Any]]:
    """Les agents abandonnés depuis assez longtemps. Ne touche à rien."""
    if depuis_min is None:
        depuis_min = float(os.environ.get("JARVIS_ORPHELIN_MIN", "20"))
    adoptants = _gestionnaires()
    maintenant = time.monotonic()
    vivants, sortie = set(), []
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            prog = _programme(proc)
            if not prog:
                continue
            ppid = int(_lire(proc / "stat").rsplit(")", 1)[1].split()[1])
            groupe = _lire(proc / "cgroup").strip().rsplit("/", 1)[-1]
        except (OSError, ValueError, IndexError):
            continue
        pid = int(proc.name)
        if ppid not in adoptants or not groupe.endswith(".scope"):
            continue                                       # a un parent vivant, ou c'est un service : pas abandonné
        vivants.add(pid)
        vu = _VUS.setdefault(pid, maintenant)
        if maintenant - vu >= depuis_min * 60:
            rss = 0
            for l in _lire(proc / "status").splitlines():
                if l.startswith("VmRSS:"):
                    rss = int(l.split()[1]) // 1024
            sortie.append({"pid": pid, "programme": prog, "perimetre": groupe, "orphelin_min": round((maintenant - vu) / 60),
                           "memoire_mo": rss})
    for pid in set(_VUS) - vivants:                        # parti de lui-même, ou ramassé
        _VUS.pop(pid, None)
    return sortie


def ramasser(*, depuis_min: float | None = None, attente_s: float = 5.0, seulement: set[int] | None = None) -> list[dict[str, Any]]:
    """Arrête les orphelins : SIGTERM, puis SIGKILL s'il résiste. → ce qui a été ramassé. `seulement` : ces pid-là
    (les tests ne visent que les leurs)."""
    cibles = [o for o in orphelins(depuis_min=depuis_min) if seulement is None or o["pid"] in seulement]
    for o in cibles:
        try:
            os.kill(o["pid"], signal.SIGTERM)
        except ProcessLookupError:
            o["fin"] = "déjà parti"
        except PermissionError:
            o["fin"] = "refusé"
    fin = time.monotonic() + attente_s
    while time.monotonic() < fin and any(Path(f"/proc/{o['pid']}").exists() for o in cibles if "fin" not in o):
        time.sleep(0.2)
    for o in cibles:
        if "fin" in o:
            continue
        if Path(f"/proc/{o['pid']}").exists():
            try:
                os.kill(o["pid"], signal.SIGKILL)
                o["fin"] = "forcé"
            except ProcessLookupError:
                o["fin"] = "arrêté"
        else:
            o["fin"] = "arrêté"
        logger.info("ramassage · %s orphelin (pid %d, %s, %d Mo, %d min) : %s", o["programme"], o["pid"], o["perimetre"],
                    o["memoire_mo"], o["orphelin_min"], o["fin"])
        _RAMASSES.append({**o, "quand": time.time()})
        _VUS.pop(o["pid"], None)
    del _RAMASSES[:-20]
    return cibles


def derniers() -> list[dict[str, Any]]:
    return list(_RAMASSES)


async def veiller(intervalle_s: float = 600.0) -> None:
    """La ronde du Core : toutes les 10 min, les orphelins repérés depuis plus de `bureau.orphelin_min` sont ramassés."""
    import asyncio

    while True:
        await asyncio.sleep(intervalle_s)
        if os.environ.get("JARVIS_RAMASSER_ORPHELINS", "1") == "0":
            continue
        try:
            await asyncio.to_thread(ramasser)
        except Exception:  # noqa: BLE001 — la ronde ne tombe jamais
            logger.debug("ramassage", exc_info=True)
