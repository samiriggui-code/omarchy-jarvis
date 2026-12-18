"""Protocole de développement autonome : Jarvis exécute lui-même, SANS mot de passe, ce qu'un développeur lance dix fois par jour.

Avant, chaque commande passait par le terminal et sa fenêtre de mot de passe : installer les dépendances, cloner un dépôt,
lancer les tests… Ici, un orchestrateur de développement exécute une liste FERMÉE de commandes, dans les projets du
propriétaire, sans rien lui demander. Le mot de passe reste la barrière de tout le reste (`terminal`).

Ce qui est permis sans mot de passe (liste fermée, une commande à la fois, jamais de shell) :
  git      clone (GitHub), fetch, pull --ff-only, status, log, diff, show, branch, switch/checkout <branche>
  gh       repo clone / view, pr / issue / run list / view   (lecture)
  npm pnpm yarn bun   install / ci / add <paquet>, run test | build | lint | typecheck | check, test
  python   -m venv .venv, pip install -r … | -e . | <paquet>, pytest, ruff, mypy        (toujours dans le .venv du projet)
  make     test | lint | build | check
Les garde-fous sont dans le code, pas dans une consigne :
  - le dossier est un projet de ~/Projects (jamais de chemin extérieur) ET un projet du PROPRIÉTAIRE (`trusted_repo` : sans
    dépôt distant ou hébergé sur son compte GitHub). Un dépôt étranger cloné peut piéger `npm install` ou un test : il garde le
    mot de passe (ou le bac à sable Docker) ;
  - jamais de sudo, de rm, de curl, de docker, d'écriture hors du projet, de `git push` (l'accord du propriétaire passe par
    owner_gate), de `npx`, d'URL ou de chemin comme paquet, d'index de paquets alternatif ;
  - environnement réduit : aucun secret de Jarvis (ni ANTHROPIC_*), PATH avec le .venv du projet en tête ;
  - délai maximal, groupe de processus tué à l'échéance, une seule installation à la fois par projet ;
  - chaque commande est journalisée (~/.local/state/jarvis/commandes.jsonl), secrets masqués.
JARVIS_DEV_EXEC=0 : désactivé (tout repasse par le terminal et son mot de passe).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
from pathlib import Path
from typing import Any

PROJECTS = Path(os.environ.get("JARVIS_PROJECTS_ROOT", str(Path.home() / "Projects"))).expanduser()
_TIMEOUT_S = float(os.environ.get("JARVIS_DEV_EXEC_TIMEOUT", "900"))
_locks: dict[str, asyncio.Lock] = {}

_META = re.compile(r"[;|&<>`\n\r]|\$\(|\$\{")
_PKG = re.compile(r"^(@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*(@[\w.^~<>=*-]+)?$", re.I)
_PYPKG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,_-]+\])?((==|>=|<=|~=|!=|>|<)[A-Za-z0-9.*+!-]+)?$")
_GITHUB = re.compile(r"^(https://github\.com/|git@github\.com:)([\w.-]+)/([\w.-]+?)(\.git)?/?$")
_NODE_SCRIPTS = {"test", "build", "lint", "typecheck", "type-check", "check", "format:check", "test:unit", "test:ci", "tsc"}
_NODE_FLAGS = {"--silent", "--no-audit", "--no-fund", "--legacy-peer-deps", "--frozen-lockfile", "--prefer-offline", "--ci",
               "--force-exact", "-D", "--save-dev", "-q", "--quiet", "--production", "-E", "--save-exact"}
_PIP_FLAGS = {"-q", "--quiet", "--upgrade", "-U", "--no-cache-dir", "--no-input", "--pre"}
_GIT_READ = {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "ls-files", "describe", "shortlog", "blame"}
_GIT_FLAGS_OK = {"--all", "--prune", "--ff-only", "--depth", "--branch", "-b", "--single-branch", "--oneline", "--stat", "--short",
                 "-n", "-5", "-10", "-20", "--no-tags", "-v", "--verbose", "--porcelain", "-s", "-sb", "--graph", "--decorate", "-c"}
_BAD_FLAGS = re.compile(r"^(--config|-c|--upload-pack|--receive-pack|--exec|--template|--separate-git-dir|--git-dir|--work-tree|"
                        r"--index-url|--extra-index-url|-i|--trusted-host|--find-links|-f|--target|-t|--user|--prefix|--root|"
                        r"--break-system-packages|--registry|--userconfig|--globalconfig|--cache|--script-shell)(=|$)")


def enabled() -> bool:
    return os.environ.get("JARVIS_DEV_EXEC", "1") != "0"


def _unquoted(command: str) -> str:
    """La commande sans le contenu des guillemets : « 'httpx>=0.27' » n'est pas une redirection (aucun shell n'est utilisé,
    les arguments sont passés tels quels), mais « npm test > out » en est une."""
    return re.sub(r"'[^']*'|\"[^\"]*\"", "''", command)


class Refused(Exception):
    """La commande sort du protocole : `.args[0]` dit pourquoi, `.password` si le terminal avec mot de passe peut la faire."""

    def __init__(self, why: str, password: bool = True) -> None:
        super().__init__(why)
        self.password = password


# ── dossier et confiance ───────────────────────────────────────────────────────────────────────────────────────
def resolve_cwd(project: str, sub: str = "") -> Path:
    """~/Projects/<project>[/<sub>], jamais en dehors (liens symboliques et « .. » compris)."""
    name = (project or "").strip()
    if not name or "/" in name or name.startswith("."):
        raise Refused("nom de projet invalide", password=False)
    root = PROJECTS.resolve()
    folder = (PROJECTS / name).resolve()
    if folder.parent != root:
        raise Refused("ce dossier n'est pas un projet de ~/Projects", password=False)
    cwd = (folder / sub).resolve() if sub else folder
    try:
        cwd.relative_to(folder)
    except ValueError:
        raise Refused("le sous-dossier sort du projet", password=False) from None
    return cwd


def _trusted(folder: Path) -> bool:
    from jarvis_core.socle.moteur._claude import trusted_repo

    return trusted_repo(folder)


def _scripts(cwd: Path) -> dict[str, str]:
    try:
        return json.loads((cwd / "package.json").read_text(encoding="utf-8")).get("scripts") or {}
    except (OSError, ValueError):
        return {}


def _venv_bin(cwd: Path, folder: Path, exe: str) -> str | None:
    for base in (cwd, folder):
        p = base / ".venv" / "bin" / exe
        if p.exists():
            return str(p)
    return None


# ── la liste fermée ─────────────────────────────────────────────────────────────────────────────────────────────
def _flags_ok(args: list[str], allowed: set[str]) -> None:
    for a in args:
        if a.startswith("-") and (_BAD_FLAGS.match(a) or (a not in allowed and not re.match(r"^-\d+$", a))):
            raise Refused(f"option « {a} » hors du protocole")


def _git(args: list[str], folder: Path, cwd: Path) -> tuple[list[str], bool]:
    """→ (argv, exécute du code du projet ?)"""
    if not args:
        raise Refused("git : sous-commande manquante", password=False)
    sub, rest = args[0], args[1:]
    if sub == "clone":
        _flags_ok([a for a in rest if a.startswith("-")], _GIT_FLAGS_OK)
        pos = [a for a in rest if not a.startswith("-")]
        # les valeurs des options (--branch X, --depth N) ne sont pas des positionnels
        vals = {rest[i + 1] for i, a in enumerate(rest[:-1]) if a in ("--branch", "-b", "--depth")}
        pos = [a for a in pos if a not in vals]
        if not pos or not _GITHUB.match(pos[0]):
            raise Refused("git clone : seulement une adresse GitHub (https://github.com/<compte>/<dépôt>)")
        if len(pos) > 2:
            raise Refused("git clone : trop d'arguments", password=False)
        repo = _GITHUB.match(pos[0]).group(3)                    # type: ignore[union-attr]
        dest = (PROJECTS / (pos[1] if len(pos) == 2 else repo)).resolve()
        if dest.parent != PROJECTS.resolve():
            raise Refused("git clone : la destination doit être ~/Projects/<nom>", password=False)
        if dest.exists() and any(dest.iterdir()):
            raise Refused(f"{dest.name} existe déjà dans ~/Projects : utilise git pull", password=False)
        _already_cloned(repo)
        return ["git", "clone", "--quiet", *[a for a in rest if a.startswith("-") or a in vals], pos[0], str(dest)], False
    if sub in ("fetch", "pull"):
        _flags_ok(rest, _GIT_FLAGS_OK)
        if sub == "pull" and "--ff-only" not in rest:
            rest = ["--ff-only", *rest]                          # jamais de fusion ni de réécriture sans ton accord
        return ["git", "-C", str(cwd), sub, *rest], False
    if sub in _GIT_READ:
        if sub in ("branch", "remote") and any(a in ("-D", "-d", "-m", "-M", "add", "remove", "rm", "set-url", "rename", "--delete") for a in rest):
            raise Refused(f"git {sub} : modification de branches ou de remotes hors du protocole")
        _flags_ok([a for a in rest if a.startswith("-")], _GIT_FLAGS_OK)
        return ["git", "-C", str(cwd), "--no-pager", sub, *rest], False
    if sub in ("switch", "checkout"):
        names = [a for a in rest if a not in ("-c", "-b")]
        if len(names) != 1 or names[0].startswith("-") or names[0] == ".":
            raise Refused(f"git {sub} : une branche seulement (jamais un chemin, jamais « . »)")
        if not re.fullmatch(r"[\w./-]{1,100}", names[0]):
            raise Refused(f"git {sub} : nom de branche invalide")
        return ["git", "-C", str(cwd), "switch", *([a for a in rest if a in ("-c", "-b")] and ["-c"] or []), names[0]], False
    if sub in ("push", "reset", "clean", "rebase", "merge", "stash", "commit", "tag", "config", "gc", "filter-branch"):
        raise Refused(f"git {sub} : modification du dépôt, il passe par l'accord du propriétaire (owner_gate) ou le terminal")
    raise Refused(f"git {sub} : hors du protocole")


def _already_cloned(repo: str) -> None:
    """Ce dépôt est-il déjà dans ~/Projects sous un autre nom (GlobalITSS = Global-IT-SS) ? Alors pas de doublon."""
    from jarvis_core.modules.dev.sessions.studio_tools import existing_project

    have = existing_project(repo)
    if (PROJECTS / have).is_dir():
        raise Refused(f"ce dépôt est déjà dans ~/Projects/{have} : travaille dans ce dossier (git pull pour le mettre à jour), "
                      "pas de second clone", password=False)


def _gh(args: list[str], cwd: Path) -> tuple[list[str], bool]:
    ok = {("repo", "clone"), ("repo", "view"), ("repo", "list"), ("pr", "list"), ("pr", "view"), ("pr", "status"),
          ("pr", "checks"), ("issue", "list"), ("issue", "view"), ("run", "list"), ("run", "view")}
    if len(args) < 2 or (args[0], args[1]) not in ok:
        raise Refused("gh : seulement clone et lecture (repo, pr, issue, run)")
    if args[:2] == ["repo", "clone"]:
        pos = [a for a in args[2:] if not a.startswith("-")]
        if not pos or not re.fullmatch(r"[\w.-]+/[\w.-]+", pos[0]):
            raise Refused("gh repo clone : <compte>/<dépôt>")
        dest = PROJECTS / (pos[1] if len(pos) > 1 else pos[0].split("/")[1])
        if dest.exists() and any(dest.iterdir()):
            raise Refused(f"{dest.name} existe déjà dans ~/Projects : utilise git pull", password=False)
        _already_cloned(pos[0].split("/")[1])
        return ["gh", "repo", "clone", pos[0], str(dest.resolve())], False
    _flags_ok([a for a in args[2:] if a.startswith("-")], {"--json", "--limit", "-L", "--state", "-s", "--web"})
    if "--web" in args:
        raise Refused("gh --web ouvre un navigateur : hors du protocole", password=False)
    return ["gh", *args], False


def _node(exe: str, args: list[str], cwd: Path, folder: Path) -> tuple[list[str], bool]:
    if not (cwd / "package.json").is_file():
        raise Refused(f"{exe} : pas de package.json dans {cwd.name}", password=False)
    if not args:
        raise Refused(f"{exe} : sous-commande manquante", password=False)
    sub, rest = args[0], args[1:]
    if sub in ("install", "i", "ci") or (sub == "add" and exe in ("pnpm", "yarn", "bun")):
        flags = [a for a in rest if a.startswith("-")]
        _flags_ok(flags, _NODE_FLAGS)
        pkgs = [a for a in rest if not a.startswith("-")]
        for p in pkgs:
            if not _PKG.match(p) or "/" in p.split("@")[0].lstrip("@") and not p.startswith("@"):
                raise Refused(f"paquet « {p} » : seulement un nom du registre (ni URL, ni chemin, ni dépôt git)")
        return [exe, "install" if sub == "i" else sub, *flags, *pkgs], True
    if sub == "test":
        return [exe, "test", *rest[:0]], True
    if sub == "run":
        if not rest or rest[0] not in _NODE_SCRIPTS:
            raise Refused(f"{exe} run {rest[0] if rest else ''} : seulement test, build, lint, typecheck, check "
                          "(les serveurs de dev passent par dev_servers)")
        if rest[0] not in _scripts(cwd):
            raise Refused(f"le script « {rest[0]} » n'existe pas dans package.json", password=False)
        extra = rest[1:]
        if extra:
            raise Refused(f"{exe} run {rest[0]} : pas d'arguments supplémentaires")
        return [exe, "run", rest[0]], True
    raise Refused(f"{exe} {sub} : hors du protocole (install, ci, add, test, run test|build|lint|typecheck|check)")


def _python(exe: str, args: list[str], cwd: Path, folder: Path) -> tuple[list[str], bool]:
    py = _venv_bin(cwd, folder, "python") or ""
    if exe in ("python", "python3"):
        if not args:
            raise Refused("python : sous-commande manquante", password=False)
        if args[:2] == ["-m", "venv"]:
            tgt = args[2:] or [".venv"]
            if tgt != [".venv"]:
                raise Refused("python -m venv : seulement .venv")
            return ["python3", "-m", "venv", ".venv"], False
        if args[:2] == ["-m", "pip"]:
            return _pip(args[2:], cwd, folder)
        if args[:1] == ["-m"] and len(args) >= 2 and args[1] in ("pytest", "ruff", "mypy", "unittest"):
            _flags_ok([a for a in args[2:] if a.startswith("-")], {"-q", "-x", "-v", "-vv", "--tb=short", "-k", "-m", "--maxfail=1", "--quiet", "-s", "--co"})
            return [py or "python3", "-m", args[1], *args[2:]], True
        if len(args) == 2 and args[0] == "-m" and re.fullmatch(r"[a-z_][a-z0-9_]*\._smoke_[a-z0-9_]+", args[1]):
            return [py or "python3", "-m", args[1]], True          # les tests « smoke » du projet (ex. jarvis_core._smoke_endpoint)
        raise Refused("python : seulement -m venv .venv, -m pip, -m pytest | ruff | mypy | unittest | <paquet>._smoke_<nom>")
    if exe in ("pytest", "ruff", "mypy"):
        _flags_ok([a for a in args if a.startswith("-")], {"-q", "-x", "-v", "-vv", "--tb=short", "-k", "-m", "--maxfail=1", "--quiet", "-s", "--co", "check", "--fix"})
        return [_venv_bin(cwd, folder, exe) or exe, *args], True
    if exe == "pip" or exe == "pip3":
        return _pip(args, cwd, folder)
    if exe == "uv":
        if args[:1] == ["sync"] and len(args) == 1:
            return ["uv", "sync"], True
        raise Refused("uv : seulement « uv sync »")
    raise Refused(f"{exe} : hors du protocole")


def _pip(args: list[str], cwd: Path, folder: Path) -> tuple[list[str], bool]:
    py = _venv_bin(cwd, folder, "python")
    if not py:
        raise Refused("pip : pas de .venv dans ce projet (python -m venv .venv d'abord) — jamais d'installation globale", password=False)
    if not args or args[0] != "install":
        raise Refused("pip : seulement « install »")
    rest = args[1:]
    _flags_ok([a for a in rest if a.startswith("-") and a not in ("-r", "-e")], _PIP_FLAGS)
    out: list[str] = []
    i = 0
    while i < len(rest):
        a = rest[i]
        if a in ("-r", "-e"):
            if i + 1 >= len(rest):
                raise Refused(f"pip {a} : valeur manquante", password=False)
            v = rest[i + 1]
            if a == "-r":
                tgt = (cwd / v).resolve()
                try:
                    tgt.relative_to(folder.resolve())
                except ValueError:
                    raise Refused("pip -r : un fichier du projet seulement") from None
                if not tgt.is_file():
                    raise Refused(f"pip -r : {v} n'existe pas", password=False)
            elif v != ".":
                raise Refused("pip -e : seulement « -e . » (le projet lui-même)")
            out += [a, v]
            i += 2
            continue
        if a.startswith("-"):
            out.append(a)
        elif _PYPKG.match(a):
            out.append(a)
        else:
            raise Refused(f"paquet « {a} » : seulement un nom du registre PyPI (ni URL, ni chemin, ni dépôt git)")
        i += 1
    return [py, "-m", "pip", "install", "--disable-pip-version-check", *out], True


def _make(args: list[str], cwd: Path) -> tuple[list[str], bool]:
    if len(args) != 1 or args[0] not in ("test", "lint", "build", "check"):
        raise Refused("make : seulement test, lint, build ou check")
    if not (cwd / "Makefile").is_file():
        raise Refused("make : pas de Makefile", password=False)
    return ["make", args[0]], True


def plan(project: str, command: str, sub: str = "") -> tuple[list[str], Path, Path, bool]:
    """Valide une commande contre le protocole. → (argv, dossier d'exécution, dossier du projet, exécute du code du projet ?).
    Lève Refused(pourquoi)."""
    if not enabled():
        raise Refused("le protocole de développement est désactivé (JARVIS_DEV_EXEC=0)")
    command = (command or "").strip()
    if not command:
        raise Refused("commande vide", password=False)
    if _META.search(_unquoted(command)):
        raise Refused("une seule commande à la fois, sans enchaînement ni redirection (; | & < > $( ) )", password=False)
    try:
        words = shlex.split(command)
    except ValueError:
        raise Refused("guillemets mal fermés", password=False) from None
    exe, args = Path(words[0]).name, words[1:]
    if "/" in words[0]:
        raise Refused("pas de chemin dans le nom de la commande", password=False)
    if exe in ("sudo", "su", "doas", "pkexec", "rm", "dd", "chmod", "chown", "curl", "wget", "docker", "ssh", "scp", "bash", "sh", "zsh",
               "eval", "exec", "xargs", "env", "npx", "bunx", "pnpx", "node", "deno"):
        raise Refused(f"{exe} : hors du protocole (administrateur, destructif, réseau libre ou shell) — le terminal demande le mot de passe")
    if exe == "git" and args[:1] == ["clone"] or exe == "gh" and args[:2] == ["repo", "clone"]:
        folder = cwd = PROJECTS.resolve()                        # un clone se fait dans ~/Projects, pas dans un projet
        argv, runs = (_git(args, folder, cwd) if exe == "git" else _gh(args, cwd))
        return argv, folder, folder, False
    cwd = resolve_cwd(project, sub)
    folder = resolve_cwd(project)
    if not folder.is_dir():
        raise Refused(f"pas de projet « {project} » dans ~/Projects", password=False)
    if exe == "git":
        argv, runs = _git(args, folder, cwd)
    elif exe == "gh":
        argv, runs = _gh(args, cwd)
    elif exe in ("npm", "pnpm", "yarn", "bun"):
        argv, runs = _node(exe, args, cwd, folder)
    elif exe in ("python", "python3", "pip", "pip3", "pytest", "ruff", "mypy", "uv"):
        argv, runs = _python(exe, args, cwd, folder)
    elif exe == "make":
        argv, runs = _make(args, cwd)
    else:
        raise Refused(f"{exe} : hors du protocole — le terminal le fait, avec ton mot de passe")
    if runs and not _trusted(folder):
        raise Refused(f"{folder.name} n'est pas un de tes projets (dépôt étranger) : ses scripts peuvent être piégés. "
                      "Mot de passe (terminal) ou bac à sable Docker (sandbox)")
    return argv, cwd, folder, runs


# ── exécution ──────────────────────────────────────────────────────────────────────────────────────────────────
def _env(cwd: Path, folder: Path) -> dict[str, str]:
    from jarvis_core.socle.moteur._claude import claude_env

    env = {k: v for k, v in claude_env().items() if not k.startswith(("ANTHROPIC_", "CLAUDE_"))}
    venv = _venv_bin(cwd, folder, "python")
    if venv:
        env["PATH"] = f"{Path(venv).parent}:{env.get('PATH', '')}"
        env["VIRTUAL_ENV"] = str(Path(venv).parent.parent)
    env.update({"CI": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1", "NPM_CONFIG_AUDIT": "false", "NPM_CONFIG_FUND": "false",
                "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true", "PYTHONUNBUFFERED": "1"})
    return env


def _clean(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)


async def run(project: str, command: str, sub: str = "", timeout: float | None = None) -> dict[str, Any]:
    """Exécute `command` selon le protocole. → {"ok", "code", "output", "detail", "needs"}.
    `needs` = « password » si seule la voie avec mot de passe peut la faire."""
    from jarvis_core.socle.securite import command_impact
    from jarvis_core.modules.dev.sessions import studio_tools

    try:
        argv, cwd, folder, runs = plan(project, command, sub)
    except Refused as exc:
        command_impact.log("dev_run", f"{project}: {command}", "refusé", [str(exc)])
        return {"ok": False, "code": None, "output": "", "detail": str(exc), "needs": "password" if exc.password else ""}
    level, why = command_impact.classify(" ".join(shlex.quote(a) for a in argv))
    key = folder.name
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:                                              # une installation à la fois par projet
        proc = await asyncio.create_subprocess_exec(*argv, cwd=str(cwd), env=_env(cwd, folder), stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                    start_new_session=True)
        proc._jarvis_group = True                                  # type: ignore[attr-defined]
        try:
            raw, _ = await asyncio.wait_for(proc.communicate(), timeout or _TIMEOUT_S)
            code = proc.returncode or 0
            out = _clean(raw.decode(errors="replace"))
            detail = "terminé" if code == 0 else f"code {code}"
        except asyncio.TimeoutError:
            studio_tools._kill(proc)
            code, out, detail = 124, "", f"délai de {int((timeout or _TIMEOUT_S) // 60)} min dépassé : commande arrêtée"
    command_impact.log("dev_run", f"{folder.name}: {command}", level, why, {"code": code})
    from jarvis_core.socle.securite.privacy import scrub_text

    return {"ok": code == 0, "code": code, "output": scrub_text(out)[-6000:], "detail": detail, "needs": ""}


async def install_for(folder: Path, d: Path, kind: str) -> dict[str, Any]:
    """Dépendances d'un front (npm/pnpm ci|install) ou d'une API (.venv + requirements) — sans mot de passe pour un projet à toi."""
    sub = str(d.relative_to(folder)) if d != folder else ""
    sub = "" if sub == "." else sub
    steps: list[str] = []
    if kind == "front":
        pm = "pnpm" if (d / "pnpm-lock.yaml").exists() else "yarn" if (d / "yarn.lock").exists() else "npm"
        lock = (d / "package-lock.json").exists() or (d / "pnpm-lock.yaml").exists() or (d / "yarn.lock").exists()
        steps = [f"{pm} {'ci' if pm == 'npm' and lock else 'install'}"]
    else:
        if not (d / ".venv").exists() and not (folder / ".venv").exists():
            steps.append("python3 -m venv .venv")
        if (d / "requirements.txt").is_file():
            steps.append("pip install -q -r requirements.txt")
        elif (d / "pyproject.toml").is_file():
            steps.append("pip install -q -e .")
    for st in steps:
        res = await run(folder.name, st, sub)
        if not res["ok"]:
            tail = (res["output"] or res["detail"]).strip().splitlines()[-4:]
            return {"ok": False, "detail": f"installation ({st}) : {res['detail']} {' | '.join(tail)}"[:400]}
    return {"ok": True, "detail": "dépendances installées" if steps else "rien à installer"}
