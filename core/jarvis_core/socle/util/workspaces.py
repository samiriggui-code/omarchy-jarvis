"""Les bureaux d'Omarchy : qui occupe quoi, qui s'en sert, où poser un nouvel affichage.

Avant, Jarvis rangeait un projet sur des bureaux numérotés EN DUR (VS Code 3, front 2, terminaux 4) ou sur le premier bureau
vide, sans savoir si tu t'en servais. Ici :
  - `snapshot()`  lit Hyprland (bureaux, fenêtres, bureau actif) et dit, pour chaque fenêtre, si c'est Jarvis qui l'a ouverte
                  (navigateur de démonstration, terminaux « <projet> · … », fenêtres d'artefacts, interface) ou une fenêtre à toi ;
  - `track()`     tâche de fond : note toutes les 3 s quel bureau a le focus, donc depuis combien de temps chacun est « utilisé » ;
  - `allocate()`  choisit des bureaux pour les affichages demandés : un bureau VIDE d'abord ; sinon un bureau que tu n'utilises
                  pas (pas de focus depuis JARVIS_WS_IDLE_S, 300 s) et dont toutes les fenêtres sont à Jarvis — qu'il FERME alors ;
                  jamais un bureau où tu es, jamais une fenêtre qui n'est pas la sienne (VS Code, tes applis : elles comptent comme
                  occupées, même inactives). JARVIS_WS_CLOSE_UNKNOWN=1 l'autorise à fermer aussi les fenêtres inconnues d'un bureau
                  inactif (à tes risques : un document non enregistré).
Les bureaux gérés : 1 à JARVIS_WS_COUNT (5). Les bureaux spéciaux (WhatsApp caché) ne sont jamais touchés.
JARVIS_WORKSPACES=0 : ancien comportement (bureaux 2, 3 et 4 en dur).
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

COUNT = int(os.environ.get("JARVIS_WS_COUNT", "5"))
IDLE_S = float(os.environ.get("JARVIS_WS_IDLE_S", "300"))
SHOW_PROFILE = Path.home() / ".local/share/jarvis/showcase-chromium"
ART_PROFILE = Path.home() / ".local/share/jarvis/artifacts-browser"
LEGACY = {"code": 3, "front": 2, "terms": 4}                    # l'ancien rangement en dur


def enabled() -> bool:
    return os.environ.get("JARVIS_WORKSPACES", "1") != "0"


_last_focus: dict[int, float] = {}                                # bureau → dernier instant où il avait le focus
_marked: dict[str, dict[str, str]] = {}                           # adresse de fenêtre → {"projet", "role"} (fenêtres de Jarvis)


def mark(address: str, project: str, role: str) -> None:
    """Jarvis déclare une fenêtre comme sienne (il peut la refermer quand le bureau est libre)."""
    _marked[address] = {"projet": project, "role": role}


@dataclass
class Win:
    address: str
    cls: str
    title: str
    ws: int
    pid: int
    owner: str                     # "jarvis" | "inconnu"
    why: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"titre": self.title[:60], "classe": self.cls, "a": self.owner}


@dataclass
class Desk:
    id: int
    windows: list[Win] = field(default_factory=list)
    focused: bool = False
    idle_s: float | None = None    # secondes depuis le dernier focus (None = jamais vu depuis le démarrage)

    @property
    def empty(self) -> bool:
        return not self.windows

    def in_use(self, idle_limit: float = IDLE_S) -> bool:
        if self.focused:
            return True
        return self.idle_s is not None and self.idle_s < idle_limit

    @property
    def closable(self) -> bool:
        return bool(self.windows) and all(w.owner == "jarvis" for w in self.windows)

    def as_dict(self) -> dict[str, Any]:
        return {"bureau": self.id, "vide": self.empty, "focus": self.focused,
                "utilise": self.in_use(), "inactif_depuis_s": None if self.idle_s is None else int(self.idle_s),
                "fenetres": [w.as_dict() for w in self.windows]}


# ── lecture de Hyprland ─────────────────────────────────────────────────────────────────────────────────────────
async def _hypr_json(*args: str) -> Any:
    from jarvis_core.connexions.omarchy import hypr

    return await hypr.json("j/" + " ".join(args), timeout=5)


def _cmdline(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace").replace("\0", " ")
    except OSError:
        return ""


def owner_of(c: dict[str, Any]) -> tuple[str, str]:
    """(« jarvis » | « inconnu », pourquoi) pour une fenêtre Hyprland."""
    addr, cls, title, pid = c.get("address", ""), str(c.get("class") or ""), str(c.get("title") or ""), int(c.get("pid") or 0)
    if addr in _marked:
        return "jarvis", "déclarée par Jarvis"
    low = cls.lower()
    if re.search(r"\bjarvis\b|jarvis\.localhost|jarvis-ui|jarvis-orb", low) or title.startswith("Jarvis"):
        return "jarvis", "fenêtre de Jarvis"
    if re.match(r"^[^·]+ · (Core|serveur de dev|tests)", title):
        return "jarvis", "terminal de projet de Jarvis"
    if low in ("chromium", "google-chrome", "chromium-browser") and pid:
        cmd = _cmdline(pid)
        if str(SHOW_PROFILE) in cmd or str(ART_PROFILE) in cmd or "/jarvis/streaming" in cmd:
            return "jarvis", "navigateur de démonstration de Jarvis"
    return "inconnu", ""


async def snapshot(now: float | None = None) -> list[Desk]:
    """Les bureaux 1..COUNT avec leurs fenêtres, le focus et l'inactivité."""
    now = now if now is not None else time.monotonic()
    clients = await _hypr_json("clients") or []
    active = await _hypr_json("activeworkspace") or {}
    desks = {i: Desk(i) for i in range(1, COUNT + 1)}
    for c in clients:
        ws = int((c.get("workspace") or {}).get("id") or 0)
        if ws not in desks or not c.get("mapped", True) or c.get("hidden"):
            continue
        owner, why = owner_of(c)
        desks[ws].windows.append(Win(c.get("address", ""), str(c.get("class") or ""), str(c.get("title") or ""), ws,
                                     int(c.get("pid") or 0), owner, why))
    for i, d in desks.items():
        d.focused = int(active.get("id") or 0) == i
        t = _last_focus.get(i)
        d.idle_s = None if t is None else (0.0 if d.focused else max(0.0, now - t))
    return [desks[i] for i in sorted(desks)]


async def track(period: float = 3.0) -> None:
    """Tâche permanente du Core : mémorise quel bureau a le focus (c'est ce qui dit « tu t'en sers »)."""
    while True:
        try:
            active = await _hypr_json("activeworkspace")
            if active and int(active.get("id") or 0) > 0:
                _last_focus[int(active["id"])] = time.monotonic()
        except Exception:  # noqa: BLE001 — le suivi ne doit jamais gêner Jarvis
            pass
        await asyncio.sleep(period)


# ── choix des bureaux ───────────────────────────────────────────────────────────────────────────────────────────
def choose(desks: list[Desk], wanted: int, *, close_unknown: bool = False, idle_limit: float = IDLE_S,
           avoid: set[int] | None = None) -> list[tuple[int, str]]:
    """`wanted` bureaux, dans l'ordre : [(id, « vide » | « libéré » | « partagé »)].
    1) bureaux vides non utilisés, 2) bureaux inactifs ne portant que des fenêtres de Jarvis (à fermer),
    3) (si autorisé) bureaux inactifs avec des fenêtres inconnues, 4) à défaut, le bureau le moins récemment utilisé
    est PARTAGÉ (rien n'est fermé). Un bureau où tu es n'est jamais choisi, sauf comme dernier recours partagé."""
    avoid = avoid or set()
    free = [d for d in desks if d.id not in avoid and not d.in_use(idle_limit)]
    picks: list[tuple[int, str]] = []
    for d in free:
        if d.empty and len(picks) < wanted:
            picks.append((d.id, "vide"))
    for d in free:
        if len(picks) >= wanted:
            break
        if not d.empty and d.closable and all(p[0] != d.id for p in picks):
            picks.append((d.id, "libéré"))
    for d in free:
        if len(picks) >= wanted:
            break
        if not d.empty and close_unknown and all(p[0] != d.id for p in picks):
            picks.append((d.id, "libéré"))
    if len(picks) < wanted:                                       # pas assez : on partage sans rien fermer
        rest = sorted((d for d in desks if all(p[0] != d.id for p in picks) and d.id not in avoid),
                      key=lambda d: (d.focused, -(d.idle_s if d.idle_s is not None else 1e9)))
        while len(picks) < wanted and rest:
            picks.append((rest.pop(0).id, "partagé"))
        while len(picks) < wanted and picks:
            picks.append((picks[len(picks) % len(picks)][0], "partagé"))
    return picks[:wanted]


async def _hypr(cmd: str) -> str:
    from jarvis_core.connexions.omarchy import hypr

    _, out = await hypr.dispatch(cmd)
    return out.strip()


async def close_windows(wins: list[Win]) -> int:
    n = 0
    for w in wins:
        await _hypr(f'hl.dsp.window.close({{ window = "address:{w.address}" }})')
        _marked.pop(w.address, None)
        n += 1
    return n


async def allocate(roles: list[str]) -> dict[str, Any]:
    """Un bureau par rôle (ex. ["code", "front", "terms"]). Ferme ce que Jarvis avait ouvert sur un bureau libéré.
    → {"bureaux": {rôle: id}, "fermees": n, "detail": [...]}"""
    if not enabled():
        return {"bureaux": {r: LEGACY.get(r, 2) for r in roles}, "fermees": 0, "detail": ["ancien rangement (JARVIS_WORKSPACES=0)"]}
    desks = await snapshot()
    close_unknown = os.environ.get("JARVIS_WS_CLOSE_UNKNOWN", "0") == "1"
    picks = choose(desks, len(roles), close_unknown=close_unknown)
    by_id = {d.id: d for d in desks}
    out: dict[str, int] = {}
    detail: list[str] = []
    closed = 0
    seen: set[int] = set()
    for role, (ws, how) in zip(roles, picks):
        out[role] = ws
        if ws in seen:
            continue
        seen.add(ws)
        if how == "libéré":
            n = await close_windows(by_id[ws].windows)
            closed += n
            detail.append(f"bureau {ws} : {n} fenêtre(s) de Jarvis refermée(s) (tu ne t'en servais pas)")
        elif how == "vide":
            detail.append(f"bureau {ws} : vide")
        else:
            detail.append(f"bureau {ws} : partagé (pas assez de bureaux libres ; rien n'a été fermé)")
    return {"bureaux": out, "fermees": closed, "detail": detail}


async def report() -> list[dict[str, Any]]:
    return [d.as_dict() for d in await snapshot()]
