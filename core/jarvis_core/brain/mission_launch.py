"""Mise en scène d'un projet de l'atelier (Mission Dev).

  - Bande-son : pendant le téléchargement et la préparation (création, clonage,
    dépendances), une musique d'Iron Man joue en fond (mpv, audio seul, bien audible).
    Fichier : JARVIS_STUDIO_MUSIC, sinon ~/Music/Jarvis/mission.* ; s'il manque, il
    est récupéré une fois (yt-dlp, audio seul) depuis JARVIS_STUDIO_MUSIC_QUERY.
  - Mise en route : le bureau reprend la main, VS Code s'ouvre, le serveur de dev
    démarre dans un terminal visible ; dès qu'il répond, les tests se lancent dans un
    second terminal et le navigateur ouvre la page du front.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path
from typing import Any
from urllib import request

from jarvis_core.socle.util._proc import _run, _spawn
from . import dev_exec, devservers
from jarvis_core.socle.util import workspaces

logger = logging.getLogger("jarvis.mission")
MUSIC_DIR = Path.home() / "Music" / "Jarvis"
_QUERY = os.environ.get("JARVIS_STUDIO_MUSIC_QUERY", "Iron Man 2 soundtrack AC/DC Shoot to Thrill")
_player: dict[str, Any] = {"p": None, "kind": None}
_bg: set[asyncio.Task] = set()
_SOCK = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "jarvis" / "mission-mpv.sock"
_holds: set[str] = set()          # raisons de pause : « speak » (Jarvis parle), « listen » (on lui parle)


def _ipc(*command: object) -> None:
    import socket

    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(0.5)
            s.connect(str(_SOCK))
            s.sendall((json.dumps({"command": list(command)}) + "\n").encode())
    except OSError:
        pass


def hold(reason: str) -> None:
    """La bande-son se met en pause pendant que Jarvis parle ou qu'on lui parle."""
    if _player["p"] is None or _player["p"].returncode is not None:
        return
    if not _holds:
        _ipc("set_property", "pause", True)
    _holds.add(reason)


def release(reason: str) -> None:
    """…et reprend quand le travail continue."""
    _holds.discard(reason)
    if not _holds and _player["p"] is not None and _player["p"].returncode is None:
        _ipc("set_property", "pause", False)


# ── bande-son ────────────────────────────────────────────────────────────
# Deux pistes : « work » accompagne le travail (en boucle, discrète) ; « launch » est le
# thème d'Iron Man joué une fois à la mise en route du projet.
_TRACKS = {
    "work": ("work", "JARVIS_STUDIO_WORK_MUSIC", os.environ.get(
        "JARVIS_STUDIO_WORK_MUSIC_QUERY", "Iron Man soundtrack Ramin Djawadi instrumental")),
    "launch": ("mission", "JARVIS_STUDIO_MUSIC", _QUERY),
}


def _music_file(kind: str = "work") -> Path | None:
    stem, env_name, _ = _TRACKS[kind]
    if env := os.environ.get(env_name):
        p = Path(env).expanduser()
        return p if p.is_file() else None
    return next(iter(sorted(MUSIC_DIR.glob(f"{stem}.*"))), None)


async def _fetch_music(kind: str = "work") -> Path | None:
    stem, _, query = _TRACKS[kind]
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    code, out = await _run(sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "--no-playlist", "-f", "bestaudio",
                           "-o", str(MUSIC_DIR / f"{stem}.%(ext)s"), f"ytsearch1:{query}", timeout=120, limit=2000)
    if code != 0:
        logger.warning("bande-son introuvable : %s", out[-200:])
    return _music_file(kind)


async def music_start(kind: str = "work") -> bool:
    """Lance la piste ; True si elle joue. Une autre piste en cours est remplacée."""
    p = _player["p"]
    if p is not None and p.returncode is None:
        if _player.get("kind") == kind:
            return True
        await music_stop()
    if not shutil.which("mpv"):
        return False
    f = _music_file(kind)
    if f is None:                      # pas encore de piste : on la récupère pour la prochaine fois, sans bloquer
        _bg.add(t := asyncio.ensure_future(_fetch_music(kind)))
        t.add_done_callback(_bg.discard)
        return False
    vol = os.environ.get("JARVIS_STUDIO_MUSIC_VOLUME", "75")
    loop = ["--loop-file=inf"] if kind == "work" else []
    _player["p"] = await asyncio.create_subprocess_exec(
        "mpv", "--no-video", "--really-quiet", f"--volume={vol}", *loop, "--af=afade=t=in:d=3",
        f"--input-ipc-server={_SOCK}", str(f),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    _player["kind"] = kind
    logger.info("bande-son · %s", f.name)
    return True


async def music_stop() -> None:
    _holds.clear()
    p, _player["p"] = _player["p"], None
    if p is None or p.returncode is not None:
        return
    p.terminate()
    try:
        await asyncio.wait_for(p.wait(), 3)
    except asyncio.TimeoutError:
        p.kill()


# ── mise en route du projet ──────────────────────────────────────────────
_FRONT_DIRS = ("", "frontend", "front", "web", "ui", "client", "app", "apps/web", "apps/front")
_PORTS = (3000, 5173, 4321, 8080, 4200)   # pas 8000 : c'est le Core (API)


def _front(folder: Path) -> tuple[Path, str] | None:
    """(dossier, commande) du serveur de dev du front (package.json avec un script « dev » ou « start »)."""
    for sub in _FRONT_DIRS:
        pkg = folder / sub / "package.json"
        if not pkg.is_file():
            continue
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}
        except (OSError, ValueError):
            continue
        for s in ("dev", "start"):
            if s in scripts:
                pm = "pnpm" if (pkg.parent / "pnpm-lock.yaml").exists() else "npm"
                install = f"[ -d node_modules ] || {pm} install; "
                return pkg.parent, f"{install}{pm} run {s}"
    return None


def _backend(folder: Path) -> tuple[Path, str] | None:
    """(dossier, commande) du Core FastAPI (fichier qui crée `app = FastAPI(...)`)."""
    for sub in ("core", "backend", "api", "server", ""):
        d = folder / sub
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*.py")):
            if any(x in f.parts for x in (".venv", "node_modules", "tests")):
                continue
            try:
                if "app = FastAPI(" not in f.read_text(encoding="utf-8", errors="ignore"):
                    continue
            except OSError:
                continue
            module = ".".join(f.relative_to(d).with_suffix("").parts)
            return d, f"{_pyenv(d, 'uvicorn')}python -m uvicorn {module}:app --reload --port 8000"
    return None


def _pyenv(d: Path, module: str) -> str:
    """Préambule shell : .venv du dossier créé et dépendances installées s'il manque `module` (projet tout neuf)."""
    req = "pip install -q -r requirements.txt" if (d / "requirements.txt").is_file() else \
          "pip install -q -e ." if (d / "pyproject.toml").is_file() else f"pip install -q {module}"
    return (f"[ -x .venv/bin/python ] || python -m venv .venv; . .venv/bin/activate; "
            f"python -c 'import {module}' 2>/dev/null || {{ echo '… installation des dépendances'; {req}; }}; ")


def _tests(folder: Path) -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    for sub in _FRONT_DIRS:
        pkg = folder / sub / "package.json"
        if pkg.is_file():
            try:
                t = (json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}).get("test", "")
            except (OSError, ValueError):
                t = ""
            if t and "no test specified" not in t:
                out.append((pkg.parent, "CI=1 npm test"))
                break
    for sub in ("", "core", "backend", "api", "server"):
        d = folder / sub
        if (d / "tests").is_dir() or any(d.glob("test_*.py")):
            if (folder / ".venv/bin/activate").exists() and not (d / ".venv").exists():
                out.append((d, f". {shlex.quote(str(folder / '.venv/bin/activate'))}; python -m pytest -q"))
            else:
                out.append((d, f"{_pyenv(d, 'pytest')}python -m pytest -q"))
            break
    return out


def _terminal(cwd: Path, title: str, cmd: str) -> None:
    _spawn("uwsm-app", "--", "xdg-terminal-exec", f"--dir={cwd}", f"--title={title}", "bash", "-lc",
           f"echo '▶ {title}'; {cmd}; echo; echo 'Terminé — Entrée pour fermer.'; read")


def _answers(url: str) -> bool:
    try:
        with request.urlopen(url, timeout=2):
            return True
    except Exception as exc:  # noqa: BLE001
        return getattr(exc, "code", None) is not None   # une page d'erreur HTTP = le serveur répond


def vscode_activity() -> dict[str, list[str]]:
    """Ce qui occupe déjà VS Code : projets ouverts (titres des fenêtres) et agents Claude au travail."""
    import subprocess

    windows: list[str] = []
    try:
        from jarvis_core.connexions.omarchy import hypr

        _, out = hypr.executer_sync("j/clients", timeout=3)
        for c in json.loads(out or "[]"):
            title = str(c.get("title") or "")
            if "code" in str(c.get("class") or "").lower() and title.endswith("Visual Studio Code"):
                parts = [x.strip() for x in title.split(" - ")]
                if len(parts) >= 2 and parts[-2] not in windows:
                    windows.append(parts[-2])          # « onglet - projet - Visual Studio Code »
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    agents: list[str] = []
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if (proc / "comm").read_text().strip() == "claude":
                cwd = os.readlink(proc / "cwd")
                if cwd.startswith(str(Path.home() / "Projects")) and Path(cwd).name not in agents:
                    agents.append(Path(cwd).name)
        except OSError:
            continue
    return {"vscode": windows, "agents": agents}


async def _hypr(cmd: str) -> str:
    from jarvis_core.connexions.omarchy import hypr

    _, out = await hypr.dispatch(cmd)
    return out.strip()


async def _clients() -> list[dict]:
    from jarvis_core.connexions.omarchy import hypr

    return await hypr.json("j/clients", defaut=[])


async def _free_workspace() -> int:
    from jarvis_core.connexions.omarchy import hypr

    used = {w["id"] for w in await hypr.json("j/workspaces", defaut=[]) if w.get("windows")}
    return next((i for i in range(2, 10) if i not in used), 9)


async def arrange(name: str, ws: int, timeout: float = 40, browser_pid: int | None = None) -> int:
    """Range les fenêtres du projet sur son bureau : navigateur en grand, VS Code à droite, terminaux en bas."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    placed: set[str] = set()
    while loop.time() < end:
        for c in await _clients():
            addr, title, cls = c.get("address", ""), str(c.get("title") or ""), str(c.get("class") or "").lower()
            if addr in placed:
                continue
            slot = None
            if "vscode" in cls and f"{name} - Visual Studio Code" in title:
                slot = (1150, 34, 762, 1038)
            elif cls in ("chromium", "google-chrome", "firefox", "brave-browser") and (
                    c.get("pid") == browser_pid if browser_pid else c.get("workspace", {}).get("id") == ws):
                slot = (8, 34, 1134, 640)
            elif title.startswith(f"{name} · "):
                i = 0 if "Core" in title else 1 if "serveur" in title else 2
                slot = (8 + i * 380, 682, 374, 390)
            if slot is None:
                continue
            w = f"address:{addr}"
            if c.get("workspace", {}).get("id") != ws:
                await _hypr(f'hl.dsp.window.move({{ window = "{w}", workspace = "{ws}", follow = false }})')
            await _hypr(f'hl.dsp.window.float({{ window = "{w}", action = "enable" }})')
            await _hypr(f'hl.dsp.window.resize({{ window = "{w}", x = {slot[2]}, y = {slot[3]}, exact = true }})')
            await _hypr(f'hl.dsp.window.move({{ window = "{w}", x = {slot[0]}, y = {slot[1]}, exact = true }})')
            placed.add(addr)
        if len(placed) >= 5:
            break
        await asyncio.sleep(1)
    return len(placed)


CDP_PORT = 9333
SHOW_PROFILE = Path.home() / ".local/share/jarvis/showcase-chromium"   # profil à part : jamais celui de Samir

# Défilement doux jusqu'en bas puis retour en haut ; rend les liens internes (pages à visiter).
_JS_TOUR = r"""
(async () => {
  const wait = (ms) => new Promise(r => setTimeout(r, ms));
  await wait(800);
  const max = () => document.documentElement.scrollHeight - innerHeight;
  for (let i = 0; i < 14 && scrollY < max() - 4; i++) {
    scrollBy({ top: Math.max(240, innerHeight * 0.45), behavior: 'smooth' });
    await wait(2000);
  }
  await wait(900);
  scrollTo({ top: 0, behavior: 'smooth' });
  await wait(1400);
  const seen = new Set([location.pathname]), links = [...document.querySelectorAll('a[href]')].map(a => new URL(a.href, location.href));
  const skip = /login|signin|sign-in|auth|register|signup|demande|contact|logout|account|compte|\.(txt|json|xml|pdf)$|\/v\d+\/|\/api\//i;
  const pages = links.filter(u => u.origin === location.origin && !skip.test(u.pathname + u.search) && !seen.has(u.pathname) && seen.add(u.pathname)).map(u => u.href).slice(0, 3);
  const anchors = [...new Set(links.filter(u => u.pathname === location.pathname && u.hash.length > 1).map(u => u.hash))]
    .filter(h => document.getElementById(decodeURIComponent(h.slice(1)))).slice(0, 4);
  return { pages, anchors };
})()
"""


async def _cdp_eval(ws: Any, expr: str, ids: list[int]) -> Any:
    ids[0] += 1
    await ws.send(json.dumps({"id": ids[0], "method": "Runtime.evaluate",
                              "params": {"expression": expr, "awaitPromise": True, "returnByValue": True}}))
    while True:
        m = json.loads(await ws.recv())
        if m.get("id") == ids[0]:
            return ((m.get("result") or {}).get("result") or {}).get("value")


async def showcase(url: str, ws_id: int | None, music: bool = True, win_addr: str | None = None, leave_open: bool = False) -> bool:
    """Le front en plein écran : il défile, visite les pages, sur le thème d'Iron Man ; puis la disposition revient."""
    import websockets

    loop = asyncio.get_running_loop()
    target = None
    for _ in range(20):                                   # la page du projet dans le Chromium de démonstration
        try:
            tabs = json.loads(await asyncio.to_thread(lambda: request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json", timeout=2).read()))
            host = re.sub(r"^https?://([^/]+).*", r"\1", url)          # redirections (connexion…) comprises
            target = next((t for t in tabs if t.get("type") == "page" and host in t.get("url", "")), None)
        except Exception:  # noqa: BLE001
            target = None
        if target:
            break
        await asyncio.sleep(1)
    if not target:
        return False
    win = None
    pid = await _show_pid()
    for c in await _clients():
        if str(c.get("class") or "").lower() == "chromium" and (
                c.get("pid") == pid if ws_id is None else c.get("workspace", {}).get("id") == ws_id):
            win = f"address:{c['address']}"
    if win_addr:
        win = f"address:{win_addr}"              # fenêtre désignée (site déjà posé sur son bureau)
    if win:
        await _hypr(f'hl.dsp.focus({{ window = "{win}" }})')
        if not any(c.get("address") == win[8:] and c.get("fullscreen") for c in await _clients()):
            await _hypr(f'hl.dsp.window.fullscreen({{ window = "{win}", mode = "fullscreen" }})')
    if music:
        await music_start("launch")
    t_end = loop.time() + 120
    try:
        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=2**24) as ws:
            ids = [0]
            found = await _cdp_eval(ws, _JS_TOUR, ids) or {}
            for h in found.get("anchors") or []:            # les sections du menu, une à une
                await _cdp_eval(ws, f"document.getElementById(decodeURIComponent({json.dumps(h[1:])})).scrollIntoView({{behavior: 'smooth'}})", ids)
                await asyncio.sleep(2.8)
            await _cdp_eval(ws, "scrollTo({top: 0, behavior: 'smooth'})", ids)
            await asyncio.sleep(1.5)
            for href in found.get("pages") or []:
                if loop.time() > t_end:
                    break
                await _cdp_eval(ws, f"location.href = {json.dumps(href)}", ids)
                await asyncio.sleep(2.5)
                await _cdp_eval(ws, _JS_TOUR, ids)
            await _cdp_eval(ws, f"location.href = {json.dumps(url)}", ids)
            await asyncio.sleep(1.5)
    except Exception as exc:  # noqa: BLE001
        logger.warning("démonstration du front : %s", exc)
    if win and not leave_open:
        await _hypr(f'hl.dsp.window.fullscreen({{ window = "{win}", mode = "fullscreen" }})')   # bascule : on en sort
    return True


async def launch_project(folder: Path, name: str) -> str:
    """Bureau, VS Code, serveur de dev, tests, navigateur. Rend un court compte rendu."""
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "close"})          # le bureau reprend la main
    busy = vscode_activity()
    others = [w for w in busy["vscode"] if w != name]
    ws = (await workspaces.allocate(["projet"]))["bureaux"]["projet"] if workspaces.enabled() else await _free_workspace()   # un bureau libre rien que pour le projet
    await _hypr(f'hl.dsp.focus({{ workspace = "{ws}" }})')
    layout = asyncio.ensure_future(arrange(name, ws, timeout=200))
    _spawn("code", "--new-window", str(folder))        # jamais par-dessus le travail en cours
    done: list[str] = [f"VS Code ouvert dans une nouvelle fenêtre (sans toucher à {', '.join(others)})" if others
                       else "VS Code ouvert"]
    back = _backend(folder)
    if back:                                                    # le Core d'abord (l'API que la landing interroge)
        _terminal(back[0], f"{name} · Core (API)", back[1])
        done.append("Core lancé sur le port 8000")
    front = _front(folder)
    url = ""
    if front:
        before = {p for p in _PORTS if await asyncio.to_thread(_answers, f"http://localhost:{p}")}
        _terminal(front[0], f"{name} · serveur de dev", front[1])
        for _ in range(90):                                     # jusqu'à 3 minutes (installation comprise)
            await asyncio.sleep(2)
            up = [p for p in _PORTS if p not in before and await asyncio.to_thread(_answers, f"http://localhost:{p}")]
            if up:
                url = f"http://localhost:{up[0]}"
                break
        done.append(f"serveur de dev sur {url}" if url else "serveur de dev lancé (pas encore de réponse)")
    tests = _tests(folder)
    if tests:
        _terminal(tests[0][0], f"{name} · tests", " && ".join(c for _, c in tests[:1]) +
                  "".join(f"; cd {shlex.quote(str(d))} && {c}" for d, c in tests[1:]))
        done.append("tests lancés")
    if url:
        SHOW_PROFILE.mkdir(parents=True, exist_ok=True)
        _spawn("chromium", f"--user-data-dir={SHOW_PROFILE}", f"--remote-debugging-port={CDP_PORT}",
               "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check", "--new-window", url)
        done.append("page du front ouverte")
    try:
        await asyncio.wait_for(layout, 45)
    except asyncio.TimeoutError:
        layout.cancel()
    done.append(f"tout est rangé sur le bureau {ws}")
    if url and await showcase(url, ws):
        done.append("visite du front en plein écran faite")
    return ", ".join(done)


# ── lancement dans l'interface : check-list à gauche, fenêtres empilées à droite ────────────
LOGS = Path.home() / ".local/state/jarvis/projets"


def _trusted_project(folder: Path) -> bool:
    from jarvis_core.socle.moteur._claude import trusted_repo

    return trusted_repo(folder)


def _dev_tests(folder: Path) -> list[tuple[str, str]]:
    """Les tests du projet comme commandes du protocole : [(sous-dossier, commande)]."""
    out: list[tuple[str, str]] = []
    spec = devservers.front_spec(folder)
    if spec is not None and "test" in devservers._scripts(spec["dir"] / "package.json") and \
            "no test specified" not in devservers._scripts(spec["dir"] / "package.json")["test"]:
        out.append((str(spec["dir"].relative_to(folder)).replace(".", ""), f"{spec['pm']} test"))
    for sub in ("", "core", "backend", "api", "server"):
        d = folder / sub
        if (d / "tests").is_dir() or any(d.glob("test_*.py")):
            out.append((sub, "python -m pytest -q"))
            break
    return out


async def _run_tests_dev(folder: Path, board: "Board") -> tuple[bool, str]:
    """Les tests d'un projet à lui, par le protocole (sans mot de passe), sortie en direct dans la fenêtre « tests »."""
    ok_all, notes = True, []
    for sub, cmd in _dev_tests(folder):
        board.wins["tests"]["lines"].append(f"$ {cmd}" + (f"   (dans {sub})" if sub else ""))
        board.push(force=True)
        res = await dev_exec.run(folder.name, cmd, sub, timeout=900)
        if not res["ok"] and "No module named pytest" in res["output"]:
            await dev_exec.run(folder.name, "pip install -q pytest", sub, timeout=600)
            res = await dev_exec.run(folder.name, cmd, sub, timeout=900)
        lines = [re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", l)[:160] for l in (res["output"] or res["detail"]).splitlines() if l.strip()]
        board.wins["tests"]["lines"] = (board.wins["tests"]["lines"] + lines)[-120:]
        board.wins["tests"]["exit"] = 0 if res["ok"] else (res["code"] or 1)
        board.push(force=True)
        ok_all &= res["ok"]
        notes += [l for l in lines if re.search(r"\d+ (passed|failed)|# (pass|fail) \d+", l)][-1:]
    return ok_all, "; ".join(notes)


class Board:
    """Tableau de lancement : ce que Jarvis fait (gauche) et les fenêtres (droite), la fenêtre de l'action devant."""

    STEPS = ["Présentation du projet", "Dépendances du Core", "Core (API) en ligne", "Serveur de dev", "Front en direct",
             "Tests", "Démonstration plein écran", "Bureau du projet"]

    # Le lancement par fiche (pile_dev) : la place libérée et la pile Docker avant l'API et le front.
    STEPS_FICHE = ["Présentation du projet", "Place libérée", "Prérequis", "Infrastructure (Docker)", "API en ligne",
                   "Serveur de dev", "Front en direct", "Tests", "Démonstration plein écran", "Bureau du projet"]

    def __init__(self, name: str, steps: list[str] | None = None) -> None:
        self.name = name
        self.steps = [{"label": l, "state": "todo"} for l in (steps or self.STEPS)]
        self.wins: dict[str, dict[str, Any]] = {}
        self.focus, self.now, self._last = "", "", 0.0

    def step(self, i: int, state: str, now: str = "") -> None:
        self.steps[i]["state"] = state
        if state == "doing":
            self.now = now or self.steps[i]["label"]
        self.push(force=True)

    def win(self, wid: str, **data: Any) -> None:
        self.wins.setdefault(wid, {"id": wid, "lines": []}).update(data)
        self.focus = wid
        self.push(force=True)

    def push(self, force: bool = False, done: bool = False, ok: bool | None = None, start: bool = False) -> None:
        from jarvis_core.socle.util import ui_hook

        now = time.monotonic()
        if not (force or done or start) and now - self._last < 0.4:
            return
        self._last = now
        ui_hook.show("launch_board", name=self.name, steps=self.steps, windows=list(self.wins.values()),
                     focus=self.focus, now=self.now, done=done, ok=ok, start=start)


async def _unit(name: str, role: str, cwd: Path, cmd: str) -> Path:
    """Lance `cmd` dans sa propre unité systemd (survit à Jarvis) ; la sortie va dans un journal lu en direct."""
    LOGS.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    unit, log = f"jarvis-projet-{slug}-{role}", LOGS / f"{slug}-{role}.log"
    await _run("systemctl", "--user", "stop", unit, timeout=15)
    await _run("systemctl", "--user", "reset-failed", unit, timeout=5)
    log.write_text("")
    await _run("systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}", f"--working-directory={cwd}",
               f"--property=StandardOutput=append:{log}", "--property=StandardError=append:" + str(log),
               "bash", "-lc", f"{cmd}; echo \"__FIN=$?\"", timeout=15)
    return log


async def _follow(board: Board, wid: str, log: Path, stop: asyncio.Event) -> None:
    """Le journal d'une unité, ligne à ligne, dans sa fenêtre."""
    pos = 0
    while not stop.is_set():
        try:
            data = log.read_bytes()[pos:]
        except OSError:
            data = b""
        if data:
            pos += len(data)
            w = board.wins[wid]
            new = [re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", l)[:160] for l in data.decode(errors="replace").splitlines()]
            w["lines"] = (w["lines"] + [l for l in new if l.strip() and not l.startswith("__FIN=")])[-120:]
            fin = next((l for l in new if l.startswith("__FIN=")), None)
            if fin is not None:
                w["exit"] = int(fin[6:] or 1)
            board.push()
        await asyncio.sleep(0.4)


async def launch_board_run(folder: Path, name: str, extras: list[str] | None = None) -> str:
    """Mise en route montrée dans l'interface, puis démo du front en plein écran, puis le bureau du projet.
    Le projet a une fiche de lancement (pile_dev) : c'est elle qui dit quoi démarrer (`launch_fiche_run`)."""
    from . import pile_dev
    from jarvis_core.socle.util import ui_hook

    try:
        fiche = pile_dev.charger(folder)
    except pile_dev.FicheInvalide as exc:
        logger.warning("fiche de lancement de %s : %s", name, exc)
        return f"la fiche de lancement de {name} est mal écrite : {exc}"
    if fiche is not None and not fiche.vide:
        return await launch_fiche_run(folder, name, fiche, extras or [])

    board, stop, follows = Board(name), asyncio.Event(), []
    board.step(0, "done")
    board.push(start=True)
    done: list[str] = []
    ok_all = True
    lib = await _liberer(name)                   # sans fiche aussi : ce qui traîne est annoncé, arrêté sur son oui
    if lib["proposition"] is not None and not lib["proposition"].vide:
        done.append(lib["detail"])

    def follow(wid: str, log: Path) -> None:
        follows.append(asyncio.ensure_future(_follow(board, wid, log, stop)))

    try:
        back = _backend(folder)
        if back:
            board.step(1, "doing", "Je prépare le Core : environnement et dépendances")
            board.win("core", kind="term", title="Terminal · Core (API)", lines=[f"$ {back[1].split('; ')[-1]}"])
            if devservers.enabled():
                async def start_core(cwd, role, cmd):
                    log = await _unit(name, role, cwd, cmd)
                    follow("core", log)
                    return log

                res = await devservers.ensure(folder, name, "api", start=start_core, timeout=300)
                up = res["ok"]
                if res.get("reused"):
                    board.wins["core"]["lines"] = [res["detail"]]
                board.step(1, "done" if up else "fail")
                board.step(2, "done" if up else "fail")
                board.wins["core"]["ok"] = up
                done.append(res["detail"])
            else:
                follow("core", await _unit(name, "core", back[0], back[1]))
                up = False
                for _ in range(150):                            # jusqu'à 5 min (installation comprise)
                    await asyncio.sleep(2)
                    if await asyncio.to_thread(_answers, "http://127.0.0.1:8000/api/health") or \
                            await asyncio.to_thread(_answers, "http://127.0.0.1:8000/docs"):
                        up = True
                        break
                    if "exit" in board.wins["core"]:
                        break
                board.step(1, "done" if up else "fail")
                board.step(2, "done" if up else "fail")
                board.wins["core"]["ok"] = up
                done.append("Core en ligne sur le port 8000" if up else "le Core ne répond pas")
            ok_all &= up
        tests = _tests(folder)
        if tests and dev_exec.enabled() and _trusted_project(folder):
            board.step(5, "doing", "Je fais passer les tests")
            board.win("tests", kind="term", title="Terminal · tests", lines=["$ tests"])
            t_ok, summary = await _run_tests_dev(folder, board)
            board.wins["tests"]["ok"] = t_ok
            board.step(5, "done" if t_ok else "fail")
            done.append(("tests verts" if t_ok else "des tests échouent") + (f" ({summary})" if summary else ""))
            if "front" in board.wins:
                board.focus = "front"
                board.push(force=True)
            await asyncio.sleep(3)
            tests = []
        if tests:
            from jarvis_core.socle.langue.lang import tr
            from jarvis_core.socle.securite.pwgate import ask

            board.step(5, "doing", tr("J'ai besoin de votre mot de passe pour lancer mes tests", "I need your password to run my tests"))
            try:
                if ui_hook.say is not None:
                    await ui_hook.say(tr("J'ai besoin de votre mot de passe pour lancer mes tests.", "I need your password to run my tests."))
            except Exception:  # noqa: BLE001
                pass
            allowed = await ask(tr(f"Autoriser Jarvis à lancer les tests de {name}", f"Allow Jarvis to run the tests of {name}"),
                                tr("Autorisation", "Authorisation"))
            if not allowed:
                board.step(5, "fail")
                done.append(tr("tests non lancés (autorisation refusée)", "tests not run (authorisation refused)"))
                tests = []
        if tests:
            board.step(5, "doing", "Je fais passer les tests")
            cmd = " && ".join(c for _, c in tests[:1]) + "".join(f"; cd {shlex.quote(str(d))} && {c}" for d, c in tests[1:])
            board.win("tests", kind="term", title="Terminal · tests", lines=[f"$ tests"])
            follow("tests", await _unit(name, "tests", tests[0][0], cmd))
            for _ in range(120):
                await asyncio.sleep(2)
                if "exit" in board.wins["tests"]:
                    break
            t_ok = board.wins["tests"].get("exit") == 0
            board.wins["tests"]["ok"] = t_ok
            board.step(5, "done" if t_ok else "fail")
            summary = [l for l in board.wins["tests"]["lines"] if re.search(r"\d+ (passed|failed)|# (pass|fail) \d+", l)]
            done.append(("tests verts" if t_ok else "des tests échouent") + (f" ({'; '.join(summary[-2:])})" if summary else ""))
            if "front" in board.wins:
                board.focus = "front"
                board.push(force=True)
            await asyncio.sleep(3)
        front = _front(folder)
        url = ""
        if front:
            board.step(3, "doing", "Je démarre le serveur de dev du front")
            board.win("dev", kind="term", title="Terminal · serveur de dev", lines=[f"$ {front[1].split('; ')[-1]}"])
            if devservers.enabled():
                async def start_dev(cwd, role, cmd):
                    log = await _unit(name, role, cwd, cmd)
                    follow("dev", log)
                    return log

                res = await devservers.ensure(folder, name, "front", start=start_dev, timeout=240)
                if res["ok"]:
                    url = res["url"].replace("127.0.0.1", "localhost")
                if res.get("reused"):
                    board.wins["dev"]["lines"] = [res["detail"]]
                done.append(res["detail"])
            else:
                before = {p for p in _PORTS if await asyncio.to_thread(_answers, f"http://localhost:{p}")}
                follow("dev", await _unit(name, "dev", front[0], front[1]))
                for _ in range(90):
                    await asyncio.sleep(2)
                    upp = [p for p in _PORTS if p not in before and await asyncio.to_thread(_answers, f"http://localhost:{p}")]
                    if upp:
                        url = f"http://localhost:{upp[0]}"
                        break
            board.step(3, "done" if url else "fail")
            board.wins["dev"]["ok"] = bool(url)
            ok_all &= bool(url)
            if url:
                board.step(4, "doing", "Le front, en direct")
                board.win("front", kind="front", title=f"Front · {name}", url=url)
                SHOW_PROFILE.mkdir(parents=True, exist_ok=True)   # pour la démo plein écran, ensuite
                _spawn("chromium", f"--user-data-dir={SHOW_PROFILE}", f"--remote-debugging-port={CDP_PORT}",
                       "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check",
                       "--new-window", url)
                await asyncio.sleep(6)
                board.step(4, "done")
                done.append(f"front sur {url}")
        if url:
            board.step(6, "doing", "Démonstration du front en plein écran")
            if ui_hook.emit is not None:
                ui_hook.emit({"t": "ui_cmd", "cmd": "close"})      # l'interface s'efface : le front prend l'écran
            await asyncio.sleep(1)
            shown = await showcase(url, None)
            board.step(6, "done" if shown else "fail")
            if shown:
                done.append("démo du front en plein écran faite")
        board.step(7, "doing", "J'installe le projet sur ses bureaux")
        alloc = await workspaces.allocate(["code", "front", "terms"])
        desks = alloc["bureaux"]
        layout = asyncio.ensure_future(place(name, await _show_pid(), desks=desks))
        _spawn("code", "--new-window", str(folder))
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        for role, title in (("core", "Core (API)"), ("dev", "serveur de dev"), ("tests", "tests")):
            if (LOGS / f"{slug}-{role}.log").exists():
                _terminal(LOGS, f"{name} · {title}", f"tail -n 200 -f {shlex.quote(str(LOGS / f'{slug}-{role}.log'))}")
        try:
            await asyncio.wait_for(layout, 50)
        except asyncio.TimeoutError:
            layout.cancel()
        await _hypr(f'hl.dsp.focus({{ workspace = "{desks["front"]}" }})')   # on termine sur le front
        board.step(7, "done")
        done.append(f"VS Code sur le bureau {desks['code']}, le front sur le {desks['front']}, les terminaux sur le {desks['terms']}")
        done.extend(alloc["detail"])
        board.now = "Tout est en ligne" if ok_all else "Lancé, avec des points à vérifier"
        board.push(done=True, ok=ok_all)
        return ", ".join(done)
    finally:
        stop.set()
        for f in follows:
            f.cancel()


async def _mot_de_passe() -> str:
    """La fenêtre de mot de passe de l'interface : le propriétaire le tape lui-même (« » = refus)."""
    from jarvis_core.socle.langue.lang import tr
    from jarvis_core.socle.securite.pwgate import saisir

    return await saisir(tr("Docker demande vos droits pour arrêter les projets en trop", "Docker needs your rights to stop the extra projects"),
                        tr("Mot de passe", "Password"))


async def _liberer(name: str) -> dict[str, Any]:
    """Ce qui traîne d'autres projets (brain/ressources.py) : Jarvis l'ANNONCE et DEMANDE ; il n'arrête qu'après le oui
    du propriétaire. Jamais bloquant : une erreur, un refus ou un silence laissent tout en marche.
    → {"proposition": Proposition | None, "accepte": bool, "resultat": dict | None, "detail": str}"""
    from . import ressources

    try:
        p = await ressources.proposer(name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("inventaire avant %s : %s", name, exc)
        return {"proposition": None, "accepte": False, "resultat": None, "detail": f"inventaire impossible : {exc}"}
    if p.vide:
        return {"proposition": p, "accepte": False, "resultat": None, "detail": "rien ne traîne"}
    if p.mode != "demander":
        return {"proposition": p, "accepte": False, "resultat": None,
                "detail": f"en marche, à arrêter si besoin : {p.en_clair()}"}
    return await _liberer_accord(p)


async def _liberer_accord(p: Any) -> dict[str, Any]:
    """La question au propriétaire, puis l'arrêt seulement s'il dit oui."""
    from . import ressources

    accepte = await ressources.demander(p)
    if not accepte:
        return {"proposition": p, "accepte": False, "resultat": None, "detail": f"laissés en marche : {p.en_clair()}"}
    res = await ressources.executer(p, mot_de_passe=_mot_de_passe)
    return {"proposition": p, "accepte": True, "resultat": res,
            "detail": "; ".join(res["arretes"]) + f" ({res['rendu_mo']} Mo rendus)"}


async def _attendre(url: str, delai_s: int, board: Board, wid: str) -> bool:
    """`url` répond avant `delai_s` secondes, ou la commande s'est arrêtée (« exit » dans sa fenêtre)."""
    loop = asyncio.get_running_loop()
    fin = loop.time() + delai_s
    while loop.time() < fin:
        if await asyncio.to_thread(_answers, url):
            return True
        if "exit" in board.wins.get(wid, {}):
            return False
        await asyncio.sleep(2)
    return False


async def launch_fiche_run(folder: Path, name: str, fiche: Any, extras: list[str]) -> str:
    """Lancement « en mode Jarvis » d'après la fiche (pile_dev) : place libérée, prérequis, pile Docker légère, API,
    front, tests, démo, bureaux. Chaque étape a sa fenêtre et sa réplique de la banque (mission_dev_*)."""
    from . import ressources
    from .voix import cue

    board, stop, follows = Board(name, Board.STEPS_FICHE), asyncio.Event(), []
    board.step(0, "done")
    board.push(start=True)
    done: list[str] = []
    ok_all = True

    def follow(wid: str, log: Path) -> None:
        follows.append(asyncio.ensure_future(_follow(board, wid, log, stop)))

    try:
        # 1. La place : Jarvis annonce ce qui traîne d'autres projets et DEMANDE ; rien ne s'arrête sans le oui.
        board.step(1, "doing", "Ce qui tourne pour rien : je vous demande avant d'arrêter")
        prop = await ressources.proposer(name)
        disque = await ressources.lire_disque()
        lignes = ([f"? {p.nom} — {len(p.conteneurs)} conteneurs, {round(p.memoire_mo)} Mo" for p in prop.piles]
                  + [f"? serveurs de dev de {s}" for s in sorted(prop.unites)]) or ["rien ne traîne"]
        lignes += [f"· gardée : {g.nom} ({getattr(g, 'raison_gardee', '')})" for g in prop.gardees if g.memoire_mo >= 50]
        lignes.append(f"disque : {disque['libre_go']} Go libres sur {disque['total_go']} Go ({disque['occupe_pct']} %)")
        board.win("place", kind="term", title="Ressources · avant le lancement", lines=lignes, ok=True)
        if prop.vide:
            cue("mission_dev_free_none")
        elif prop.mode == "demander":
            board.wins["place"]["lines"].append("En attente de votre réponse : arrêter ces projets ?")
            board.push(force=True)
            lib = await _liberer_accord(prop)
            board.wins["place"]["lines"].append(lib["detail"])
            if lib["accepte"]:
                cue("mission_dev_free_done")
            done.append(lib["detail"])
        else:
            done.append(f"en marche, à arrêter si besoin : {prop.en_clair()}")
        try:
            seuil = float(os.environ.get("JARVIS_ATELIER_DISQUE_GO", "15") or 0)   # réglage projets.atelier_disque_alerte_go
        except ValueError:
            seuil = 15.0
        if seuil and disque["libre_go"] < seuil:
            cue("mission_dev_disk_low")
            done.append(f"attention : {disque['libre_go']} Go libres seulement")
        board.step(1, "done")

        # 2. Les prérequis : sans eux, rien ne démarre (un .env resté sur un autre ordinateur, par exemple).
        board.step(2, "doing", "Je vérifie les prérequis du projet")
        manque = fiche.manquants(folder)
        if manque:
            board.win("prerequis", kind="term", title="Prérequis", ok=False,
                      lines=[f"✗ manquant : {m}" for m in manque] + ["", "Rien n'est lancé : ajoutez ce fichier au projet, puis relancez."])
            board.step(2, "fail")
            cue("mission_dev_env_missing")
            board.now = "Il manque " + ", ".join(manque)
            board.push(done=True, ok=False)
            return f"rien n'est lancé : il manque {', '.join(manque)} dans {name}" + (f" ; {done[0]}" if done else "")
        board.step(2, "done")

        # 3. La pile Docker légère (services sans profil, plus les extras demandés).
        if fiche.compose:
            complete = os.environ.get("JARVIS_ATELIER_PILE", "legere").strip().lower() == "complete"   # projets.atelier_pile
            argv = fiche.commande_infra("up", extras, complete)
            profils = [e for e in extras if e in fiche.noms_extras] if fiche.services_infra else fiche.profils_pour(extras, complete)
            if complete:
                profils = ["tout"]
            board.step(3, "doing", "Je démarre l'infrastructure du projet" + (f" (avec {', '.join(profils)})" if profils else ""))
            cue("mission_dev_infra_start")
            board.win("infra", kind="term", title="Terminal · infrastructure", lines=["$ " + " ".join(argv)])
            follow("infra", await _unit(name, "infra", folder, " ".join(shlex.quote(a) for a in argv)))
            for _ in range(450):                        # jusqu'à 15 min (téléchargement des images compris)
                await asyncio.sleep(2)
                if "exit" in board.wins["infra"]:
                    break
            up = board.wins["infra"].get("exit") == 0
            board.wins["infra"]["ok"] = up
            board.step(3, "done" if up else "fail")
            cue("mission_dev_infra_done" if up else "mission_dev_infra_failed")
            done.append(("pile légère en ligne" if not profils else f"pile en ligne avec {', '.join(profils)}") if up
                        else "la pile Docker ne démarre pas")
            ok_all &= up
            if not up:
                board.now = "L'infrastructure ne démarre pas"
                board.push(done=True, ok=False)
                return ", ".join(done)
        else:
            board.step(3, "done")

        # 4-5. Les services sur la machine : l'API d'abord, puis le front (unités « core » et « dev » de l'atelier).
        url = ""
        for s in fiche.services:
            role = {"api": "core", "front": "dev"}.get(s.role, f"autre-{fiche.services.index(s)}")
            i = 4 if s.role == "api" else 5
            wid = {"core": "core", "dev": "dev"}.get(role, role)
            board.step(i, "doing", f"Je démarre {s.titre or s.role}")
            board.win(wid, kind="term", title=f"Terminal · {s.titre or s.role}", lines=[f"$ {s.commande}"])
            follow(wid, await _unit(name, role, folder / s.dossier, s.commande))
            cible = s.sante or s.url
            ok = await _attendre(cible, s.delai_s, board, wid) if cible else True
            board.wins[wid]["ok"] = ok
            board.step(i, "done" if ok else "fail")
            if s.role == "api":
                cue("mission_dev_api_done" if ok else "mission_dev_api_failed")
            if s.role == "front" and ok:
                url = s.url or cible
            done.append(f"{s.titre or s.role} " + (f"en ligne ({cible})" if ok and cible else "lancé" if ok else "ne répond pas"))
            ok_all &= ok
        if fiche.url and not url and not any(s.role == "front" for s in fiche.services):
            # Le front est servi par un conteneur de la pile (fiche déduite d'un projet tout en Docker).
            board.step(5, "doing", "J'attends le front de la pile")
            ok = await _attendre(fiche.url, 600, board, "front-pile")   # « infra » est déjà sortie (up -d)
            board.step(5, "done" if ok else "fail")
            if ok:
                url = fiche.url
            done.append(f"front {'en ligne (' + fiche.url + ')' if ok else 'ne répond pas'}")
            ok_all &= ok
        if not any(s.role == "api" for s in fiche.services):
            board.step(4, "done")
        if not any(s.role == "front" for s in fiche.services) and not fiche.url:
            board.step(5, "done")

        # 6. Le front en direct, dans l'interface.
        if url:
            board.step(6, "doing", "Le front, en direct")
            board.win("front", kind="front", title=f"Front · {name}", url=url)
            SHOW_PROFILE.mkdir(parents=True, exist_ok=True)
            _spawn("chromium", f"--user-data-dir={SHOW_PROFILE}", f"--remote-debugging-port={CDP_PORT}",
                   "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check", "--new-window", url)
            await asyncio.sleep(6)
            board.step(6, "done")
        else:
            board.step(6, "done" if not any(s.role == "front" for s in fiche.services) else "fail")

        # 7. Les tests de la fiche (commandes écrites par le propriétaire, ou par un dépôt à lui).
        if fiche.tests:
            board.step(7, "doing", "Je fais passer les tests")
            board.win("tests", kind="term", title="Terminal · tests", lines=[f"$ {c}" for _, c in fiche.tests])
            cmd = " && ".join(f"(cd {shlex.quote(d)} && {c})" for d, c in fiche.tests)
            follow("tests", await _unit(name, "tests", folder, cmd))
            for _ in range(450):
                await asyncio.sleep(2)
                if "exit" in board.wins["tests"]:
                    break
            t_ok = board.wins["tests"].get("exit") == 0
            board.wins["tests"]["ok"] = t_ok
            board.step(7, "done" if t_ok else "fail")
            done.append("tests verts" if t_ok else "des tests échouent")
            if url:
                board.focus = "front"
                board.push(force=True)
        else:
            board.step(7, "done")

        # 8-9. La démo du front en plein écran, puis les bureaux du projet.
        if url:
            board.step(8, "doing", "Démonstration du front en plein écran")
            from jarvis_core.socle.util import ui_hook

            if ui_hook.emit is not None:
                ui_hook.emit({"t": "ui_cmd", "cmd": "close"})
            await asyncio.sleep(1)
            shown = await showcase(url, None)
            board.step(8, "done" if shown else "fail")
        else:
            board.step(8, "done")
        board.step(9, "doing", "J'installe le projet sur ses bureaux")
        alloc = await workspaces.allocate(["code", "front", "terms"])
        desks = alloc["bureaux"]
        layout = asyncio.ensure_future(place(name, await _show_pid(), desks=desks))
        _spawn("code", "--new-window", str(folder))
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        titres = {"infra": "infrastructure", "core": "Core (API)", "dev": "serveur de dev", "tests": "tests"}
        for role, title in titres.items():
            if (LOGS / f"{slug}-{role}.log").exists():
                _terminal(LOGS, f"{name} · {title}", f"tail -n 200 -f {shlex.quote(str(LOGS / f'{slug}-{role}.log'))}")
        try:
            await asyncio.wait_for(layout, 50)
        except asyncio.TimeoutError:
            layout.cancel()
        await _hypr(f'hl.dsp.focus({{ workspace = "{desks["front"]}" }})')
        board.step(9, "done")
        done.append(f"VS Code sur le bureau {desks['code']}, le front sur le {desks['front']}, les terminaux sur le {desks['terms']}")
        board.now = "Tout est en ligne" if ok_all else "Lancé, avec des points à vérifier"
        board.push(done=True, ok=ok_all)
        return ", ".join(done)
    finally:
        stop.set()
        for f in follows:
            f.cancel()


async def stop_fiche(folder: Path, name: str) -> list[str]:
    """Arrête ce que la fiche a démarré : les unités de l'atelier (API, front, tests) et la pile Docker (stop, rien
    n'est supprimé). → ce qui a été arrêté."""
    from . import devservers, pile_dev

    faits = [f"serveur sur le port {p}" for p in await devservers.stop(name)]
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    for role in ("infra", "tests"):
        await _run("systemctl", "--user", "stop", f"jarvis-projet-{slug}-{role}", timeout=20)
    fiche = pile_dev.charger(folder)
    if fiche is not None and fiche.compose:
        proc = await asyncio.create_subprocess_exec(*fiche.commande_infra("stop", complete=True), cwd=str(folder),
                                                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        if await asyncio.wait_for(proc.wait(), 180) == 0:
            faits.append("pile Docker arrêtée")
    return faits


WS_CODE, WS_FRONT, WS_TERMS = 3, 2, 4      # bureaux Omarchy : VS Code du projet, son front, ses terminaux


async def place(name: str, browser_pid: int | None, timeout: float = 45, desks: dict[str, int] | None = None) -> int:
    """Chaque fenêtre du projet sur son bureau, en plein bureau (tuilée) : VS Code, front, terminaux (bureaux choisis par
    workspaces.allocate selon ce qui est occupé ; à défaut les bureaux 3, 2 et 4)."""
    desks = desks or {"code": WS_CODE, "front": WS_FRONT, "terms": WS_TERMS}
    loop = asyncio.get_running_loop()
    end, placed = loop.time() + timeout, set()
    while loop.time() < end:
        for c in await _clients():
            addr, title, cls = c.get("address", ""), str(c.get("title") or ""), str(c.get("class") or "").lower()
            if addr in placed:
                continue
            if "vscode" in cls and f"{name} - Visual Studio Code" in title:
                ws = desks["code"]
            elif browser_pid and c.get("pid") == browser_pid:
                ws = desks["front"]
                workspaces.mark(addr, name, "front")
            elif title.startswith(f"{name} · "):
                ws = desks["terms"]
                workspaces.mark(addr, name, "terms")
            else:
                continue
            w = f"address:{addr}"
            if c.get("floating"):
                await _hypr(f'hl.dsp.window.float({{ window = "{w}", action = "disable" }})')
            if c.get("fullscreen"):
                await _hypr(f'hl.dsp.window.fullscreen({{ window = "{w}", mode = "fullscreen" }})')
            await _hypr(f'hl.dsp.window.move({{ window = "{w}", workspace = "{ws}", follow = false }})')
            placed.add(addr)
        if len(placed) >= 5:
            break
        await asyncio.sleep(1)
    return len(placed)


async def _show_pid() -> int | None:
    proc = await asyncio.create_subprocess_exec("pgrep", "-of", f"user-data-dir={SHOW_PROFILE}", stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate()
    return int(out.split()[0]) if out.strip() else None
