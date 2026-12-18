"""Serveurs de dev : ce qui tourne déjà, sur quel port, pour quel projet — et jamais deux fois le même.

Avant, Jarvis lançait un serveur de dev à chaque demande (« montre-moi le front de X ») sans regarder ce qui tournait : un
deuxième serveur pour le même projet, un port deviné (le 8000 en dur pour l'API), un front qui visait le mauvais back.
Ici :
  - `scan()`    lit les ports en écoute (`ss`), retrouve le dossier de chaque processus et le rattache à un projet de
                ~/Projects (front : node / next / vite ; api : python / uvicorn) — qu'il l'ait lancé ou non ;
  - `ensure()`  réutilise le serveur du projet s'il répond ; sinon en démarre UN (port libre choisi, pas deviné), après
                avoir installé les dépendances s'il le faut (sans mot de passe pour les projets du propriétaire) ;
  - `stop()`    arrête le serveur d'un projet (ce que Jarvis a lancé, ou ce qu'il a trouvé si on le lui demande).
Le port de l'API est passé au front (NEXT_PUBLIC_API_URL, VITE_API_URL…) quand ce n'est pas le 8000 habituel.
JARVIS_DEVSERVERS=0 : ancien comportement (ports devinés), pour revenir en arrière.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib import request

logger = logging.getLogger("jarvis.devservers")

PROJECTS = Path(os.environ.get("JARVIS_PROJECTS_ROOT", str(Path.home() / "Projects"))).expanduser()
STATE = Path.home() / ".local/state/jarvis/devservers.json"
# Ports de l'infrastructure de Jarvis et de la maison : jamais attribués à un projet.
RESERVED = frozenset({22, 53, 631, 8123, 8765, 8766, 8767, 8768, 8769, 9333, 9444, 17600, 18554, 18555, 8787, 8788, 8789})
FRONT_RANGE = (3000, 3099)
API_RANGE = (8000, 8099)
_FRONT_RUNTIMES = {"node", "bun", "deno", "next-server", "next", "vite", "npm", "pnpm", "yarn"}
_API_RUNTIMES = {"python", "python3", "uvicorn", "gunicorn", "flask", "hypercorn", "daphne", "php", "ruby", "go", "java"}


def enabled() -> bool:
    return os.environ.get("JARVIS_DEVSERVERS", "1") != "0"


@dataclass
class Server:
    port: int
    pid: int
    project: str          # nom du dossier dans ~/Projects ("" si inconnu)
    kind: str             # front | api | other
    cwd: str
    cmd: str
    url: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── lecture de ce qui tourne ────────────────────────────────────────────────────────────────────────────────
_SS = re.compile(r"^LISTEN\s+\d+\s+\d+\s+(\S+):(\d+)\s+\S+\s*(.*)$")
_USERS = re.compile(r'\("([^"]+)",pid=(\d+),')


def parse_ss(text: str) -> list[tuple[int, int, str]]:
    """Sortie de `ss -ltnpH` → [(port, pid, nom)] (un port peut avoir plusieurs processus ; on garde le premier)."""
    seen: dict[int, tuple[int, int, str]] = {}
    for line in text.splitlines():
        m = _SS.match(line.strip())
        if not m:
            continue
        port = int(m.group(2))
        u = _USERS.search(m.group(3))
        seen.setdefault(port, (port, int(u.group(2)) if u else 0, u.group(1) if u else ""))
    return sorted(seen.values())


def _proc(pid: int, name: str, default: str = "") -> str:
    try:
        return Path(f"/proc/{pid}/{name}").read_bytes().decode(errors="replace")
    except OSError:
        return default


def _cwd(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return ""


def _ppid(pid: int) -> int:
    try:
        return int(_proc(pid, "stat").rsplit(")", 1)[1].split()[1])
    except (IndexError, ValueError):
        return 0


def project_of(path: str, root: Path | None = None) -> str:
    """Nom du projet (dossier de ~/Projects) qui contient `path`, ou ''."""
    root = root or PROJECTS
    try:
        rel = Path(path).resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return ""
    return rel.parts[0] if rel.parts else ""


def classify(comm: str, cmd: str) -> str:
    low = f"{comm} {cmd}".lower()
    if re.search(r"\b(uvicorn|gunicorn|fastapi|flask|hypercorn|daphne|manage\.py runserver)\b", low) or comm.lower().startswith("python"):
        return "api"
    if re.search(r"\b(next|vite|webpack|react-scripts|astro|nuxt|svelte|ng serve|parcel)\b", low) or comm.lower() in _FRONT_RUNTIMES:
        return "front"
    return "other"


def _scan_text() -> str:
    try:
        return subprocess.run(["ss", "-ltnpH"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def scan(text: str | None = None, root: Path | None = None, include_other: bool = False) -> list[Server]:
    """Les serveurs de dev (front, api) en écoute rattachés à un projet. Bases de données, aides de VS Code… : ignorées."""
    out: list[Server] = []
    for port, pid, comm in parse_ss(text if text is not None else _scan_text()):
        if port in RESERVED or not pid:
            continue
        cmd = _proc(pid, "cmdline").replace("\0", " ").strip()
        project, cwd, p = "", _cwd(pid), pid
        for _ in range(5):                                   # un enfant (next-server) a le dossier du père
            project = project_of(cwd, root) or project_of(cmd.split(" ")[0] if cmd else "", root)
            if project or not p:
                break
            p = _ppid(p)
            cwd = _cwd(p) if p else ""
        if not project:
            m = re.search(rf"{re.escape(str((root or PROJECTS)))}/([^/\s]+)", cmd)
            project = m.group(1) if m else ""
        if not project:
            continue
        kind = classify(comm, cmd)
        if kind == "other" and not include_other:
            continue
        out.append(Server(port, pid, project, kind, cwd, cmd[:200], f"http://127.0.0.1:{port}"))
    return out


def find(project: str, kind: str | None = None, servers: list[Server] | None = None) -> list[Server]:
    low = project.lower()
    return [s for s in (servers if servers is not None else scan())
            if s.project.lower() == low and (kind is None or s.kind == kind)]


def answers(url: str, timeout: float = 2.0) -> bool:
    try:
        with request.urlopen(url, timeout=timeout):
            return True
    except Exception as exc:  # noqa: BLE001
        return getattr(exc, "code", None) is not None            # une page d'erreur HTTP = le serveur répond


# ── choix d'un port libre ────────────────────────────────────────────────────────────────────────────────────
def _bindable(port: int) -> bool:
    for host in ("127.0.0.1", "0.0.0.0"):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            try:
                s.bind((host, port))
            except OSError:
                return False
    return True


def free_port(kind: str, taken: set[int] | None = None, preferred: int | None = None) -> int:
    """Un port libre dans la plage du type (front 3000+, api 8000+), jamais un port réservé ni déjà en écoute."""
    taken = set(taken or ()) | RESERVED | {s.port for s in scan()}
    lo, hi = FRONT_RANGE if kind == "front" else API_RANGE
    candidates = ([preferred] if preferred else []) + list(range(lo, hi + 1))
    for p in candidates:
        if p and p not in taken and _bindable(p):
            return p
    raise RuntimeError(f"aucun port libre entre {lo} et {hi}")


# ── commandes de démarrage ───────────────────────────────────────────────────────────────────────────────────
def _scripts(pkg: Path) -> dict[str, str]:
    try:
        return json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}
    except (OSError, ValueError):
        return {}


def front_spec(folder: Path) -> dict[str, Any] | None:
    """Où et comment démarrer le front : {dir, pm, script, flag} (flag = façon de donner le port à cet outil)."""
    for sub in ("", "frontend", "front", "web", "ui", "client", "app", "apps/web", "apps/front"):
        pkg = folder / sub / "package.json"
        scripts = _scripts(pkg) if pkg.is_file() else {}
        for s in ("dev", "start"):
            if s in scripts:
                body = scripts[s]
                flag = ("-p {port} -H 127.0.0.1" if re.search(r"\bnext\b", body) else
                        "--port {port} --strictPort --host 127.0.0.1" if re.search(r"\bvite\b", body) else
                        "--port {port} --host 127.0.0.1" if re.search(r"\b(astro|nuxt|ng serve)\b", body) else "")
                pm = "pnpm" if (pkg.parent / "pnpm-lock.yaml").exists() else "yarn" if (pkg.parent / "yarn.lock").exists() else "npm"
                return {"dir": pkg.parent, "pm": pm, "script": s, "flag": flag}
    return None


def api_spec(folder: Path) -> dict[str, Any] | None:
    """Où et comment démarrer l'API FastAPI : {dir, module}."""
    for sub in ("core", "backend", "api", "server", ""):
        d = folder / sub
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*.py")):
            if any(x in f.parts for x in (".venv", "node_modules", "tests", ".agents")):
                continue
            try:
                if "app = FastAPI(" not in f.read_text(encoding="utf-8", errors="ignore"):
                    continue
            except OSError:
                continue
            return {"dir": d, "module": ".".join(f.relative_to(d).with_suffix("").parts)}
    return None


def front_command(spec: dict[str, Any], port: int, api_port: int | None = None) -> str:
    flag = spec["flag"].format(port=port)
    run = f"{spec['pm']} run {spec['script']}" + (f" -- {flag}" if flag else "")
    env = f"PORT={port} HOST=127.0.0.1 "
    if api_port:
        url = f"http://127.0.0.1:{api_port}"
        env += f"NEXT_PUBLIC_API_URL={url} VITE_API_URL={url} REACT_APP_API_URL={url} "
    return f"{env}{run}"


def api_command(spec: dict[str, Any], port: int) -> str:
    py = ".venv/bin/python" if (spec["dir"] / ".venv/bin/python").exists() else "python3"
    return f"{py} -m uvicorn {shlex.quote(spec['module'])}:app --reload --host 127.0.0.1 --port {port}"


def needs_install(spec: dict[str, Any], kind: str) -> bool:
    d = spec["dir"]
    return not (d / "node_modules").is_dir() if kind == "front" else not (d / ".venv").is_dir() and not (d.parent / ".venv").is_dir()


# ── mémoire de ce que Jarvis a lancé ─────────────────────────────────────────────────────────────────────────
def _load() -> dict[str, Any]:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember(project: str, kind: str, port: int, pid: int) -> None:
    d = _load()
    d.setdefault(project.lower(), {})[kind] = {"port": port, "pid": pid, "t": time.time()}
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass


def known_api_port(project: str) -> int | None:
    """Port de l'API de ce projet si elle tourne (pour que le front la vise)."""
    s = find(project, "api")
    return s[0].port if s else None


# ── démarrer / réutiliser / arrêter ──────────────────────────────────────────────────────────────────────────
async def _wait_port(project: str, kind: str, port: int, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        await asyncio.sleep(1.5)
        if await asyncio.to_thread(answers, f"http://127.0.0.1:{port}"):
            return True
    return False


def ouvert(project: str, titres: list[str]) -> bool:
    """Le projet est-il encore ouvert ? Une fenêtre porte son nom (VS Code, terminal « <projet> · … » de Jarvis), ou un
    agent de Jarvis y travaille (orchestrateur, tâche de Claude Code). Sinon son serveur de dev peut céder la place."""
    low = project.lower()
    if any(low in t.lower() for t in titres):
        return True
    try:
        from jarvis_core.modules.dev.sessions import orchestrateur_tools as O
        from jarvis_core.modules.dev.sessions import studio_tools as S

        eq = O._equipes.get(project)
        if (eq is not None and (eq.jobs or eq.actif)) or project in S._jobs:
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def lance_par_jarvis(pid: int) -> bool:
    """Serveur démarré par Jarvis (unité « jarvis-projet-… » de mission_launch) ? Les services permanents (AUTARK…), les
    serveurs lancés à la main et les serveurs de test des agents ne sont JAMAIS arrêtés par la règle."""
    try:
        unit = Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8").strip().rsplit("/", 1)[-1]
    except OSError:
        return False
    return unit.startswith("jarvis-projet-")


async def a_ceder(nouveau: str) -> list[str]:
    """Les projets FERMÉS dont un serveur de dev, lancé par Jarvis, tourne encore : ceux qui pourraient céder la place
    à `nouveau`. Un projet encore ouvert garde les siens. N'arrête rien."""
    from jarvis_core.socle.util import workspaces

    clients = await workspaces._hypr_json("clients") or []
    titres = [str(c.get("title") or "") for c in clients]
    return [proj for proj in sorted({s.project for s in await asyncio.to_thread(scan) if lance_par_jarvis(s.pid)})
            if proj and proj != nouveau and not ouvert(proj, titres)]


async def ceder_place(nouveau: str, accordes: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """RÈGLE (3/11, samir) : rien ne s'arrête sans le propriétaire. Parmi les projets qui pourraient céder la place
    (`a_ceder`), seuls ceux qu'il a ACCEPTÉS (`accordes`, après sa réponse : brain/ressources.py) s'arrêtent.
    → projets arrêtés."""
    arretes: list[str] = []
    for proj in await a_ceder(nouveau):
        if proj in accordes and await stop(proj):
            arretes.append(proj)
    return arretes


async def ensure(folder: Path, name: str, kind: str, *, start=None, timeout: float = 240.0) -> dict[str, Any]:
    """Le serveur `kind` (front|api) du projet : réutilisé s'il tourne, démarré sinon (jamais deux).
    `start(cwd, role, cmd)` lance la commande (par défaut : l'unité systemd de mission_launch).
    → {"ok", "reused", "port", "url", "detail"}"""
    existing = [s for s in find(name, kind) if await asyncio.to_thread(answers, s.url)]
    if existing:
        s = existing[0]
        return {"ok": True, "reused": True, "port": s.port, "url": s.url, "pid": s.pid,
                "detail": f"{kind} de {name} déjà en ligne sur {s.url} : je le réutilise"}
    spec = front_spec(folder) if kind == "front" else api_spec(folder)
    if spec is None:
        return {"ok": False, "reused": False, "detail": f"aucun {kind} à démarrer dans {name}"}
    en_trop = await a_ceder(name)                    # signalés seulement : l'arrêt se demande au lancement (ressources)
    if en_trop:
        logger.info("serveurs de dev : %s fermé(s), encore en marche (arrêt seulement sur accord)", ", ".join(en_trop))
    if needs_install(spec, kind):
        from . import dev_exec

        res = await dev_exec.install_for(folder, spec["dir"], kind)
        if not res["ok"]:
            return {"ok": False, "reused": False, "detail": res["detail"]}
    api_port = known_api_port(name) if kind == "front" else None
    port = free_port(kind, preferred=8000 if (kind == "api") else None)
    cmd = front_command(spec, port, api_port if api_port and api_port != 8000 else None) if kind == "front" else api_command(spec, port)
    if start is None:
        from . import mission_launch

        async def start(cwd, role, c):          # noqa: E306
            return await mission_launch._unit(name, role, cwd, c)
    await start(spec["dir"], "dev" if kind == "front" else "core", cmd)
    ok = await _wait_port(name, kind, port, timeout)
    found = find(name, kind)
    if found:
        _remember(name, kind, found[0].port, found[0].pid)
    return {"ok": ok, "reused": False, "port": port, "url": f"http://127.0.0.1:{port}",
            "detail": f"{kind} de {name} démarré sur http://127.0.0.1:{port}" if ok else f"le {kind} de {name} ne répond pas (port {port})"}


def _descendants(pid: int) -> list[int]:
    """Le processus et tous ses descendants (next-server est un enfant de npm, par exemple)."""
    kids: dict[int, list[int]] = {}
    for d in Path("/proc").glob("[0-9]*"):
        try:
            kids.setdefault(_ppid(int(d.name)), []).append(int(d.name))
        except ValueError:
            continue
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        out.append(p)
        todo += kids.get(p, [])
    return out


async def stop(name: str, kind: str | None = None) -> list[int]:
    """Arrête les serveurs du projet. Lancé par Jarvis (unité systemd) : l'unité est arrêtée proprement ; sinon le processus
    et ses descendants reçoivent SIGTERM (jamais tout un groupe : ce pourrait être ton terminal), puis SIGKILL 5 s plus tard.
    → ports arrêtés."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    stopped: list[int] = []
    victims = find(name, kind)
    for role in ("dev", "core"):
        if kind in (None, "front" if role == "dev" else "api"):
            subprocess.run(["systemctl", "--user", "stop", f"jarvis-projet-{slug}-{role}"], capture_output=True, timeout=20)
    await asyncio.sleep(1)
    left = [s for s in victims if any(x.pid == s.pid for x in find(name, kind))]
    pids = {p for s in left for p in _descendants(s.pid)}
    for p in pids:
        with __import__("contextlib").suppress(OSError):
            os.kill(p, signal.SIGTERM)
    if pids:
        await asyncio.sleep(5)
        for p in pids:
            with __import__("contextlib").suppress(OSError):
                os.kill(p, signal.SIGKILL)
    stopped = sorted({s.port for s in victims})
    return stopped


def report(servers: list[Server] | None = None) -> list[dict[str, Any]]:
    return [s.as_dict() for s in (servers if servers is not None else scan())]
