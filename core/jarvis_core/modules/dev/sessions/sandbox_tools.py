"""Bac à sable Mission Dev : tester un projet récupéré ou cloné SANS qu'il tourne sur la machine.

Docker, conteneur jetable et plafonné (2 cœurs, 3 Go, 512 processus, aucun privilège) :
  1. installation des dépendances (réseau autorisé, le temps de l'installation) ;
  2. tests et build SANS réseau ;
  3. rapport (installation, tests, durée) noté dans la mémoire du projet ; tout est supprimé ensuite.
Le dépôt est monté en LECTURE SEULE et copié dans un volume temporaire : rien n'est écrit chez soi.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

LIMITS = ["--cpus", "2", "--memory", "3g", "--memory-swap", "3g", "--pids-limit", "512",
          "--security-opt", "no-new-privileges", "--cap-drop", "ALL"]
IMAGES = {"python": "python:3.12-slim", "node": "node:22-slim"}


def _plan(folder: Path) -> list[dict[str, str]]:
    """Ce qu'il faut tester : chaque composant Python ou Node trouvé (racine ou sous-dossiers courants)."""
    out = []
    for sub in ("", "core", "backend", "api", "server", "frontend", "front", "web", "client", "app"):
        d = folder / sub
        if not d.is_dir():
            continue
        rel = sub or "."
        if (d / "package.json").is_file() and not any(p["dir"] == rel for p in out):
            out.append({"dir": rel, "kind": "node",
                        "install": "npm ci --no-audit --no-fund || npm install --no-audit --no-fund",
                        "test": "CI=1 npm test --if-present && npm run build --if-present"})
        elif ((d / "requirements.txt").is_file() or (d / "pyproject.toml").is_file()) and not any(p["dir"] == rel for p in out):
            req = "pip install -q -r requirements.txt" if (d / "requirements.txt").is_file() else "pip install -q -e ."
            out.append({"dir": rel, "kind": "python",
                        "install": f"python -m venv /work/.venv && . /work/.venv/bin/activate && {req} && pip install -q pytest",
                        "test": ". /work/.venv/bin/activate && (python -m pytest -q || [ $? -eq 5 ])"})
    return out


async def _run(*argv: str, timeout: float) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "délai dépassé"
    return proc.returncode or 0, out.decode(errors="replace")


async def sandbox_test(folder: Path, name: str, push=None) -> dict[str, Any]:
    plan = _plan(folder)
    if not plan:
        return {"ok": False, "verdict": "aucun composant Python ou Node reconnu à tester"}
    vol = f"jarvis-sbx-{re.sub(r'[^a-z0-9]', '', name.lower())[:30]}-{int(time.time())}"
    report: list[dict[str, Any]] = []
    try:
        for part in plan:
            img, wd = IMAGES[part["kind"]], f"/work/{part['dir']}".rstrip("/.") or "/work"
            base = ["docker", "run", "--rm", *LIMITS, "-v", f"{folder}:/src:ro", "-v", f"{vol}:/work",
                    "-e", "HOME=/work", "-w", wd]
            t0 = time.time()
            if push:
                push(f"{part['dir']} ({part['kind']}) : installation…")
            code_i, out_i = await _run(*base, "--network", "bridge", img, "sh", "-c",
                                       f"cp -a /src/. /work/ 2>/dev/null; cd {wd} && {part['install']}", timeout=900)
            code_t, out_t = (1, "installation échouée : tests non lancés")
            if code_i == 0:
                if push:
                    push(f"{part['dir']} ({part['kind']}) : tests sans réseau…")
                code_t, out_t = await _run(*base, "--network", "none", img, "sh", "-c", part["test"], timeout=900)
            summary = re.findall(r"(\d+ passed|\d+ failed|\d+ errors?|Tests:.*|✓.*|✗.*)", out_t)[-3:]
            report.append({"composant": part["dir"], "type": part["kind"], "installation": "ok" if code_i == 0 else "échec",
                           "tests": "ok" if code_t == 0 else "échec", "resume": summary or [out_t.strip()[-200:]],
                           "duree_s": round(time.time() - t0), "extrait_erreur": "" if code_i == 0 else out_i.strip()[-400:]})
    finally:
        await _run("docker", "volume", "rm", "-f", vol, timeout=60)
    ok = all(r["installation"] == "ok" and r["tests"] == "ok" for r in report)
    return {"ok": ok, "composants": report,
            "verdict": "le projet s'installe et ses tests passent, sans avoir tourné sur la machine" if ok else
                       "le projet ne passe pas encore : voir les composants en échec"}


@tool(
    "sandbox",
    "Bac à sable de Mission Dev : teste un projet de ~/Projects (`name`), récupéré ou cloné, dans un conteneur Docker "
    "jetable et plafonné (2 cœurs, 3 Go) — dépendances installées puis tests et build SANS réseau ; rien ne tourne ni "
    "ne s'écrit sur la machine. À proposer après un clonage (« je le teste dans le bac à sable ? »). Rend un rapport à "
    "résumer en 2 ou 3 phrases.",
    {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False},
)
async def sandbox(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.dev.sessions.studio_tools import PROJECTS, _remember

    if _child():
        return _text("c'est un enfant qui parle : le bac à sable attendra papa ou maman.", error=True)
    name = str(a.get("name") or "").strip()
    folder = next((p for p in PROJECTS.iterdir() if p.is_dir() and p.name.lower() == name.lower()), None)
    if folder is None:
        return _text(f"pas de projet {name} dans ~/Projects", error=True)
    lines: list[str] = [f"$ bac à sable · {folder.name}", "conteneur jetable · 2 cœurs · 3 Go · lecture seule"]

    def push(line: str, done: bool = False, ok: bool | None = None) -> None:
        lines.append(line)
        ui_hook.show("terminal", id=f"sbx-{folder.name}", title=f"Bac à sable · {folder.name}", lines=lines[-40:],
                     done=done, ok=ok, start=len(lines) == 3)

    push("préparation…")
    res = await sandbox_test(folder, folder.name, push)
    for c in res.get("composants", []):
        push(f"{'✓' if c['tests'] == 'ok' else '✗'} {c['composant']} ({c['type']}) · installation {c['installation']} · "
             f"tests {c['tests']} · {c['duree_s']} s")
    push(res["verdict"], done=True, ok=res["ok"])
    _remember(folder.name, "Bac à sable", json.dumps(res, ensure_ascii=False, indent=1)[:3000])
    return _text(json.dumps(res, ensure_ascii=False)[:5000])


SANDBOX_TOOLS = [sandbox]

__all__ = ["SANDBOX_TOOLS", "sandbox_test"]
