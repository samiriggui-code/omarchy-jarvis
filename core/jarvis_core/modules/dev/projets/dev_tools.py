"""Outils développeur exposés à l'agent : GitHub, projets locaux, VPS.

Calés sur le travail de l'utilisateur (suite GSMS, IchiVol, RestaurantOS… :
GitHub Actions, images GHCR, Docker Compose derrière Traefik sur un VPS).

  - GitHub : PR ouvertes, état des derniers runs CI — via `gh` (il faut
    `gh auth login` une fois sur le poste).
  - Projets : ouvre un dépôt dans VS Code + terminal (le clone s'il manque).
  - VPS : conteneurs, logs, redémarrage d'UN service — via SSH
    (JARVIS_VPS_SSH_HOST, et éventuellement _USER / _KEY dans core/.env).

Commandes bornées : noms de dépôt et de service validés, aucune chaîne
libre passée à un shell distant.
"""
from __future__ import annotations

import asyncio
import subprocess
import json
import os
import re
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.securite import project_policy
from jarvis_core.socle.securite import critique
from jarvis_core.socle.securite import owner_gate  # noqa: F401
from jarvis_core.socle.util._proc import _child, _run, _spawn, _text

OWNER = os.environ.get("JARVIS_GITHUB_OWNER") or __import__("jarvis_core.socle.config.foyer", fromlist=["github_owner"]).github_owner()
PROJECTS = Path(os.environ.get("JARVIS_PROJECTS_ROOT", str(Path.home() / "Projects"))).expanduser()
_bg: set[asyncio.Task] = set()
_NAME = re.compile(r"[A-Za-z0-9._-]{1,80}")


def _repo(name: str) -> str | None:
    name = name.strip().removeprefix(f"{OWNER}/")
    return f"{OWNER}/{name}" if _NAME.fullmatch(name) else None


async def _gh(*args: str) -> tuple[bool, str]:
    code, out = await _run("gh", *args, timeout=30, limit=20_000)
    if code != 0 and ("auth login" in out or "not logged" in out.lower()):
        return False, "GitHub n'est pas connecté sur ce PC : il faut lancer « gh auth login » une fois."
    return code == 0, out


@tool(
    "github_status",
    "GitHub de l'utilisateur : sans `repo`, ses PR ouvertes et les derniers runs CI de ses "
    "dépôts actifs ; avec `repo` (ex. IchiVol, gsms-platform), le détail de ce dépôt "
    "(PR ouvertes, 5 derniers runs Actions avec statut).",
    {"type": "object", "properties": {"repo": {"type": "string"}}, "additionalProperties": False},
)
async def github_status(a: dict[str, Any]) -> dict[str, Any]:
    repo = str(a.get("repo") or "").strip()
    if repo:
        full = _repo(repo)
        if full is None:
            return _text("nom de dépôt invalide", error=True)
        ok, prs = await _gh("pr", "list", "-R", full, "--json", "number,title,headRefName,isDraft", "-L", "10")
        if not ok:
            return _text(prs, error=True)
        _, runs = await _gh("run", "list", "-R", full, "-L", "5", "--json",
                            "workflowName,status,conclusion,headBranch,createdAt")
        return _text(json.dumps({"dépôt": full, "pr": json.loads(prs or "[]"),
                                 "runs": json.loads(runs or "[]")}, ensure_ascii=False))
    ok, prs = await _gh("search", "prs", "--author", "@me", "--state", "open", "--json",
                        "repository,number,title", "-L", "20")
    if not ok:
        return _text(prs, error=True)
    _, repos = await _gh("repo", "list", OWNER, "-L", "6", "--json", "name,pushedAt")
    runs: dict[str, Any] = {}
    for r in json.loads(repos or "[]"):
        _, out = await _gh("run", "list", "-R", f"{OWNER}/{r['name']}", "-L", "1", "--json",
                           "workflowName,status,conclusion,headBranch")
        latest = json.loads(out or "[]")
        if latest:
            runs[r["name"]] = latest[0]
    return _text(json.dumps({"pr_ouvertes": json.loads(prs or "[]"), "dernier_run_ci": runs},
                            ensure_ascii=False))


@tool(
    "open_project",
    "Ouvre un projet de l'utilisateur pour travailler : VS Code + un terminal dans le dossier "
    "~/Projects/<nom>. Le clone depuis GitHub s'il n'est pas encore sur le PC.",
    {"name": str},
)
async def open_project(a: dict[str, Any]) -> dict[str, Any]:
    name = str(a.get("name") or "").strip()
    local = next((p for p in PROJECTS.iterdir() if p.is_dir() and p.name.lower() == name.lower()), None) \
        if PROJECTS.is_dir() else None
    if local is None:
        full = _repo(name)
        if full is None:
            return _text("nom de projet invalide", error=True)
        PROJECTS.mkdir(parents=True, exist_ok=True)
        ok, out = await _gh("repo", "clone", full, str(PROJECTS / name.split("/")[-1]))
        if not ok:
            return _text(f"impossible de cloner {full} : {out.strip()[-200:]}", error=True)
        local = PROJECTS / name.split("/")[-1]
    _spawn("code", str(local))
    _spawn("uwsm-app", "--", "xdg-terminal-exec", f"--dir={local}")
    return _text(f"projet ouvert : {local}")


# ── VPS ─────────────────────────────────────────────────────────────────────

def _ssh_base() -> list[str] | None:
    host = os.environ.get("JARVIS_VPS_SSH_HOST", "").strip()
    if not host:
        return None
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
    if key := os.environ.get("JARVIS_VPS_SSH_KEY", "").strip():
        argv += ["-i", os.path.expanduser(key)]
    user = os.environ.get("JARVIS_VPS_SSH_USER", "").strip()
    return argv + [f"{user}@{host}" if user else host]


@tool(
    "vps",
    "Le VPS de production (Docker derrière Traefik). action : status (conteneurs, état, "
    "uptime, disque), logs (50 dernières lignes d'un `service` = nom de conteneur), restart "
    "(redémarre UN conteneur — refusé tant que le propriétaire n'a pas dit « oui » à voix haute ; rappelle ensuite).",
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["status", "logs", "restart"]},
            "service": {"type": "string"},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def vps(a: dict[str, Any]) -> dict[str, Any]:
    if _child() and a.get("action") == "restart":
        return _text("c'est un enfant qui parle : ça attendra papa ou maman.", error=True)
    base = _ssh_base()
    if base is None:
        return _text("VPS non configuré : il faut JARVIS_VPS_SSH_HOST (et une clé SSH) dans core/.env.",
                     error=True)
    action, svc = a["action"], str(a.get("service") or "").strip()
    if action == "status":
        remote = "docker ps -a --format '{{.Names}}|{{.Status}}|{{.Image}}'; echo ---; uptime; df -h / | tail -1"
    else:
        if not _NAME.fullmatch(svc):
            return _text("nom de service manquant ou invalide", error=True)
        if action == "restart" and (refus := critique.exiger("vps_restart", svc, what=f"le redémarrage du conteneur {svc}")):
            return _text(refus)
        remote = f"docker logs --tail 50 {svc} 2>&1" if action == "logs" else f"docker restart {svc}"
    code, out = await _run(*base, remote, timeout=40, limit=12_000)
    return _text(out.strip() or f"code {code}", error=code != 0)


# ── Déploiement (fenêtre terminal en direct dans l'interface) ─────────────

_DEPLOY = {
    # projet → (dossier sur le VPS, commande de mise en ligne, URL de santé)
    "ichivol": (os.environ.get("JARVIS_VPS_ICHIVOL_DIR", "/opt/ichivol"),
                "docker compose --env-file deploy/vps/.env up -d --build",
                "https://ichivol.example.com/api/health"),
}
# Jamais un secret à l'écran : lignes suspectes masquées.
_SECRET = re.compile(r"(pass(word)?|secret|token|api[_-]?key|private|bearer|authorization)\s*[:=]", re.I)
_deploying: dict[str, asyncio.Task] = {}


async def _remote_head(project: str) -> tuple[str, str] | None:
    """(commit, message) que le VPS mettrait en ligne : la tête de la branche suivie, après un fetch."""
    folder = _DEPLOY[project][0]
    code, out = await _run(*_ssh_base(), f"cd {folder} && git fetch -q && git log -1 --format='%H %s' @{{u}}",
                           timeout=40, limit=400)
    m = re.fullmatch(r"([0-9a-f]{40}) (.*)", out.strip().splitlines()[-1] if out.strip() else "")
    return (m.group(1), m.group(2)[:100]) if code == 0 and m else None


async def _deploy_stream(project: str, commit: str | None = None) -> None:
    from jarvis_core.socle.util import ui_hook

    base = _ssh_base()
    folder, up, health = _DEPLOY[project]
    term_id = f"deploy-{project}"
    lines: list[str] = [f"$ ssh vps-{project}", "connecté · mise à jour du dépôt…"]
    remote = (
        f"set -e; cd {folder}; echo \"$ git pull\"; git pull --ff-only 2>&1; "
        # Projet protégé : seul le commit accepté par le propriétaire part en production.
        + (f"[ \"$(git rev-parse HEAD)\" = {commit} ] || {{ echo 'commit différent de celui accepté : arrêt'; exit 3; }}; "
           if commit else "") +
        f"echo; echo \"$ git log -3\"; git log --oneline -3; "
        f"echo; echo \"$ {up}\"; {up} 2>&1; "
        f"echo; echo '$ docker compose ps'; docker compose ps --format '{{{{.Service}}}}  {{{{.State}}}}  {{{{.Status}}}}'; "
        f"echo; printf 'santé : '; curl -s -o /dev/null -w '%{{http_code}}\\n' {health}"
    )
    last = 0.0

    def push(done: bool = False, ok: bool | None = None, start: bool = False) -> None:
        ui_hook.show("terminal", id=term_id, title=f"Déploiement · {project}", lines=lines[-60:], done=done, ok=ok, start=start)

    push(start=True)
    try:
        proc = await asyncio.create_subprocess_exec(*base, remote, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL)
        assert proc.stdout
        async for raw in proc.stdout:
            line = raw.decode(errors="replace").rstrip()
            lines.append("•••• (masqué)" if _SECRET.search(line) else line[:160])
            loop_t = asyncio.get_running_loop().time()
            if loop_t - last > 0.4:
                last = loop_t
                push()
        code = await proc.wait()
        lines.append("✓ déploiement terminé" if code == 0 else f"✗ échec (code {code})")
        push(done=True, ok=code == 0)
    except Exception as exc:  # noqa: BLE001
        lines.append(f"✗ échec : {str(exc)[:120]}")
        push(done=True, ok=False)
    finally:
        _deploying.pop(project, None)      # jamais « déjà en cours » pour toujours


@tool(
    "deploy",
    "Déploie la dernière version d'un projet sur le VPS de production (git pull + reconstruction "
    "des conteneurs + vérification de santé), avec une fenêtre terminal en direct dans "
    "l'interface. Projets : ichivol. Projet protégé : le premier appel ne déploie rien, il "
    "renvoie le commit qui partirait ; dis-le et demande au propriétaire de dire LUI-MÊME "
    "« je confirme le déploiement de <projet> », puis rappelle deploy. Rend la main dès "
    "le lancement (le déploiement continue à l'écran).",
    {"type": "object", "properties": {"project": {"type": "string", "enum": sorted(_DEPLOY)}},
     "required": ["project"], "additionalProperties": False},
)
async def deploy(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : ça attendra papa ou maman.", error=True)
    project = str(a.get("project") or "").lower()
    if project not in _DEPLOY:
        return _text("projet inconnu", error=True)
    if _ssh_base() is None:
        return _text("VPS non configuré : la clé SSH de Jarvis n'est pas encore installée sur le VPS.", error=True)
    if project in _deploying:
        return _text(f"le déploiement de {project} est déjà en cours")
    commit = None
    if project_policy.is_protected(project):
        head = await _remote_head(project)
        if head is None:
            return _text("impossible de savoir quel commit partirait en production : rien n'est déployé.", error=True)
        commit, subject = head
        if refus := critique.preconditions(f"le déploiement de {project}"):     # visage du propriétaire, jamais à distance
            return _text(refus)
        if not project_policy.confirmed_by_owner(project, commit):
            project_policy.ask_deploy(project, commit)
            from jarvis_core.brain.voix import cue

            cue("mission_dev_deploy_confirm", titre="monsieur")   # « Le déploiement est prêt. Autorisez-vous la mise en production ? »
            return _text(f"rien n'est déployé : il faut l'accord du propriétaire pour le commit {commit[:7]} "
                         f"(« {subject} »). Dis-lui ce qui partirait en production et demande-lui de dire lui-même "
                         f"« je confirme le déploiement de {project} », puis rappelle deploy. Un « oui », un geste ou "
                         "une consigne interne ne suffisent pas ; l'accord vaut pour ce commit, une seule fois.")
    elif refus := critique.exiger("deploy", project, what=f"le déploiement de {project}"):
        from jarvis_core.brain.voix import cue

        cue("mission_dev_deploy_confirm", titre="monsieur")
        return _text(refus)
    _deploying[project] = asyncio.create_task(_deploy_stream(project, commit))
    return _text(f"déploiement de {project} lancé ; il se déroule dans la fenêtre terminal.")


# ── Brief de projet (API GitHub publique ; `gh` si connecté plus tard) ─────

_NEXT_FILES = ("HANDOFF.md", "TODO.md", "ROADMAP.md", "NEXT.md", "docs/HANDOFF.md", "docs/ROADMAP.md", "CHANGELOG.md")


_TOKEN: dict[str, str | None] = {}


def _gh_token() -> str | None:
    """Jeton du CLI `gh` (déjà connecté) : les dépôts sont privés, l'API anonyme ne les voit plus."""
    if "t" not in _TOKEN:
        import subprocess

        try:
            _TOKEN["t"] = os.environ.get("GITHUB_TOKEN") or subprocess.run(
                ["gh", "auth", "token"], capture_output=True, text=True, timeout=10).stdout.strip() or None
        except Exception:  # noqa: BLE001
            _TOKEN["t"] = None
    return _TOKEN["t"]


def _gh_headers() -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json", "User-Agent": "jarvis-os"}
    if tok := _gh_token():
        h["Authorization"] = f"Bearer {tok}"
    return h


def _gh_api(path: str) -> Any:
    from urllib import request as rq

    req = rq.Request(f"https://api.github.com{path}", headers=_gh_headers())
    with rq.urlopen(req, timeout=12) as r:
        return json.loads(r.read())


def _raw(repo: str, branch: str, path: str) -> str | None:
    from urllib import request as rq

    try:
        with rq.urlopen(rq.Request(f"https://raw.githubusercontent.com/{repo}/{branch}/{path}", headers=_gh_headers()), timeout=8) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return None


_ALIASES = {"jarvis": "jarvis-os-linux", "jarvis-os": "jarvis-os-linux", "moi": "jarvis-os-linux"}


def _brief(name: str, exclude: set[str] | None = None) -> dict[str, Any]:
    import re as _re

    name = _ALIASES.get(name.lower(), name)
    if not name:
        repos = sorted(_gh_api("/user/repos?affiliation=owner&per_page=100" if _gh_token() else f"/users/{OWNER}/repos?per_page=100"), key=lambda r: r["pushed_at"], reverse=True)
        repos = [r for r in repos if r["name"].lower() not in (exclude or set())]
        out = []
        for r in repos[:10]:
            try:
                c = _gh_api(f"/repos/{r['full_name']}/commits?per_page=1")[0]["commit"]
                last = {"date": c["author"]["date"][:10], "message": c["message"].splitlines()[0][:110]}
            except Exception:  # noqa: BLE001
                last = None
            out.append({"nom": r["name"], "diagramme": (Path.home() / f".local/share/jarvis/diagrams/{r['name'].lower()}.html").is_file(),
                        "description": r.get("description"), "langage": r.get("language"),
                        "fork": r.get("fork"), "dernier_push": r["pushed_at"][:10], "dernier_commit": last})
        return {"vue": "tous", "projets": out}
    full = _repo(name)
    if full is None:
        raise ValueError("nom de projet invalide")
    r = _gh_api(f"/repos/{full}")
    branch = r.get("default_branch", "main")
    commits = [{"date": c["commit"]["author"]["date"][:10], "message": c["commit"]["message"].splitlines()[0][:120]}
               for c in _gh_api(f"/repos/{full}/commits?per_page=8")]
    readme = _raw(full, branch, "README.md") or ""
    summary = " ".join(l.strip() for l in readme.splitlines() if l.strip() and not l.startswith(("#", "!", "[", "<", "|", "```")))[:500]
    todo, source = [], None
    for f in _NEXT_FILES:
        txt = _raw(full, branch, f)
        if not txt:
            continue
        items = [m.strip() for m in _re.findall(r"^\s*[-*] \[ \]\s*(.+)$", txt, _re.M)]
        if not items:  # pas de cases : premières lignes de la section « suite / next / à faire »
            m = _re.search(r"^#+\s*(?:next|suite|prochaine|à faire|todo|reste)[^\n]*\n((?:.*\n){1,12})", txt, _re.I | _re.M)
            items = [l.strip(" -*") for l in (m.group(1).splitlines() if m else []) if l.strip(" -*")]
        if items:
            todo, source = items[:10], f
            break
    return {"vue": "projet", "nom": r["name"], "repo": full, "description": r.get("description"), "langage": r.get("language"),
            "etoiles": r.get("stargazers_count"), "fork": r.get("fork"), "dernier_push": r["pushed_at"][:10],
            "resume_readme": summary, "derniers_commits": commits, "a_faire": todo, "a_faire_source": source}


@tool(
    "project_brief",
    "Brief d'un projet GitHub de l'utilisateur : description, stack, dernières modifications "
    "(commits), ce qui reste à faire (HANDOFF/TODO/ROADMAP). `name` vide = tour d'horizon de "
    "tous ses projets ; `exclude_jarvis` = true pour présenter ses AUTRES projets (Jarvis lui-même "
    "se présente avec self_overview). Résume ensuite à l'oral : où il en est et la prochaine étape conseillée.",
    {"type": "object", "properties": {"name": {"type": "string"}, "exclude_jarvis": {"type": "boolean"}}, "additionalProperties": False},
)
async def project_brief(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    try:
        excl = {"jarvis-os-linux"} if a.get("exclude_jarvis") else set()
        data = await asyncio.to_thread(_brief, str(a.get("name") or "").strip(), excl)
    except Exception as exc:  # noqa: BLE001
        return _text(f"projet introuvable : {exc}", error=True)
    # Diagramme Archify du projet s'il existe (généré et rangé une fois pour toutes).
    from pathlib import Path

    nom = str(data.get("nom") or "").lower()
    data["diagramme"] = bool(nom) and (Path.home() / f".local/share/jarvis/diagrams/{nom}.html").is_file()
    if nom:                                       # boucle d'amélioration (§4.5) : « 3 propositions en attente »
        from jarvis_core.brain.ameliorations import nb_en_attente

        if n := nb_en_attente(str(data.get("nom"))):
            data["propositions_en_attente"] = f"{n} proposition{'s' if n > 1 else ''} en attente (improve list)"
    ui_hook.show("project", **data)
    return _text(json.dumps(data, ensure_ascii=False)[:6000])


# ── Diagrammes Archify (Claude Code + compétence archify, en arrière-plan) ──

DIAGRAMS = Path.home() / ".local/share/jarvis/diagrams"
IDEES = Path.home() / ".local/share/jarvis/idees"        # une idée sans dépôt : son dossier de travail
# Les types d'Archify 3.1 (la compétence choisit elle-même si « auto »).
DIAGRAM_TYPES = ("auto", "architecture", "workflow", "sequence", "dataflow", "lifecycle", "erd", "class", "tree",
                 "timeline", "waterfall")
_ARCHIFY_PROMPT = (
    "Utilise la compétence archify pour créer UN diagramme {kind} (qualité showcase) de ce dépôt, fondé sur le "
    "code réel (--repo-root .). {focus}Montre les grands composants, les services externes et le parcours "
    "principal ; libellés en français. N'installe rien, ne modifie aucun fichier du projet hors du dossier .archify/."
)
_IDEE_PROMPT = (
    "Utilise la compétence archify pour créer UN diagramme {kind} (qualité showcase) d'une IDÉE de projet : aucun code "
    "n'existe encore. L'idée et ce qui en a été décidé sont dans idee.md (lis-le d'abord). {focus}Montre ce que le "
    "projet ferait : ses acteurs, ses composants ou ses étapes, les services externes et le parcours principal ; "
    "libellés en français. N'invente ni technologie, ni chiffre, ni règle que idee.md ne donne pas : présente-les "
    "comme des hypothèses à décider, dans une carte « À décider ». Pas de --repo-root. N'installe rien ; n'écris que "
    "dans ce dossier."
)
_jobs: dict[str, str] = {}   # projet → état (en cours / prêt / échec)


def _kind(kind: str) -> str:
    return "du type le mieux adapté (architecture par défaut)" if kind in ("", "auto") else f"de type {kind}"


# Les outils permis à Claude Code pour dessiner un diagramme (projet ou idée), les mêmes pour les deux.
_OUTILS_DIAGRAMME = "Skill Read Write Edit Glob Grep Bash(node:*) Bash(mkdir:*) Bash(cp:*) Bash(ls:*) Bash(date:*)"


def _focus(sujet: str) -> str:
    sujet = " ".join(sujet.split())[:600]
    return f"Sujet précis demandé : « {sujet} ». " if sujet else ""


def generate_diagram(name: str, timeout: int = 1800, kind: str = "auto", sujet: str = "") -> bool:
    """Bloquant : lance `claude -p` dans le projet avec la compétence archify."""
    from jarvis_core.socle.moteur import claude_code
    from jarvis_core.socle.moteur._claude import claude_bin, setting_args

    local = next((p for p in PROJECTS.iterdir() if p.is_dir() and p.name.lower() == name.lower()), None)
    claude = claude_bin()
    if local is None:
        return False
    DIAGRAMS.mkdir(parents=True, exist_ok=True)
    cmd = claude_code.commande(claude, _ARCHIFY_PROMPT.format(kind=_kind(kind), focus=_focus(sujet)), _OUTILS_DIAGRAMME,
                               reglages=setting_args(local))
    # .archify/ reste hors de git, quel que soit le projet.
    excl = local / ".git/info/exclude"
    if excl.parent.is_dir() and ".archify/" not in (excl.read_text() if excl.exists() else ""):
        with excl.open("a") as f:
            f.write("\n.archify/\n")
    claude_code.executer(cmd, local, timeout)   # sans les autres secrets de Jarvis
    return collect_diagram(local)


def generate_idea_diagram(name: str, idee: str, timeout: int = 1800, kind: str = "auto", sujet: str = "") -> bool:
    """Bloquant : diagramme d'une idée de projet (pas de dépôt) dans ~/.local/share/jarvis/idees/<nom>/, à partir de
    l'idée dite et de la mémoire du projet tenue par l'atelier (Obsidian, Jarvis/Projets/<nom>.md)."""
    from jarvis_core.socle.moteur import claude_code
    from jarvis_core.socle.moteur._claude import claude_bin
    from jarvis_core.socle.securite.memory_guard import sanitize

    folder = IDEES / name.lower()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        from jarvis_core.modules.dev.sessions.studio_tools import _recall

        memoire = _recall(name)
    except Exception:  # noqa: BLE001 — sans Obsidian, l'idée dite suffit
        memoire = ""
    texte = sanitize(f"# Idée de projet : {name}\n\n{idee.strip()}\n\n## Mémoire de l'atelier\n\n{memoire or '(rien encore)'}\n",
                     "projet")
    (folder / "idee.md").write_text(texte, encoding="utf-8")
    cmd = claude_code.commande(claude_bin(), _IDEE_PROMPT.format(kind=_kind(kind), focus=_focus(sujet)),
                               _OUTILS_DIAGRAMME, reglages=["--setting-sources=user"])
    claude_code.executer(cmd, folder, timeout)
    return collect_diagram(folder, f"idee-{name.lower()}")


def collect_diagram(local: Path, nom: str | None = None) -> bool:
    """Range le dernier diagramme validé (finalize « pass »), quel que soit son type. Claude Code
    ne peut pas écrire hors de son dossier : c'est JARVIS qui copie."""
    import shutil

    summaries = sorted((local / ".archify").glob("*/**/*.finalize-summary.json"), key=lambda f: f.stat().st_mtime,
                       reverse=True)
    for summary in summaries:
        try:
            ok = json.loads(summary.read_text()).get("status") == "pass"
        except Exception:  # noqa: BLE001
            ok = False
        html = summary.with_name(summary.name.replace(".finalize-summary.json", ".html"))
        if ok and html.is_file():
            DIAGRAMS.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(html, DIAGRAMS / f"{nom or local.name.lower()}.html")
            return True
    return False


@tool(
    "project_diagram",
    "Fait préparer par Claude Code (compétence Archify 3.1) un DIAGRAMME : d'un projet local (~/Projects/<name>, fondé "
    "sur son code) ou d'une IDÉE de projet sans code (« fais-moi le diagramme de mon idée de… » : `idee` = ce qu'il a "
    "décrit, la mémoire de l'atelier est ajoutée seule). `type` : auto (défaut), architecture, workflow (étapes), "
    "sequence (échanges), dataflow (où vont les données ou l'argent), lifecycle (états), erd (base de données), class, "
    "tree (arborescence), timeline (frise), waterfall (durées). `sujet` facultatif : la partie précise à montrer "
    "(« le paiement », « la connexion »). Long (plusieurs minutes) : lancé en arrière-plan, JARVIS prévient quand il est "
    "prêt ; ensuite diagram (name = le projet, ou idee-<name> pour une idée) l'affiche.",
    {"type": "object", "properties": {
        "name": {"type": "string"}, "idee": {"type": "string"}, "sujet": {"type": "string"},
        "type": {"type": "string", "enum": list(DIAGRAM_TYPES)}},
     "required": ["name"], "additionalProperties": False},
)
async def project_diagram(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : ça attendra papa ou maman.", error=True)
    from jarvis_core.socle.util import ui_hook

    name = str(a.get("name") or "").strip()
    idee = str(a.get("idee") or "").strip()[:4000]
    kind = str(a.get("type") or "auto")
    sujet = str(a.get("sujet") or "")
    if not _NAME.fullmatch(name):
        return _text("nom de projet invalide", error=True)
    if kind not in DIAGRAM_TYPES:
        return _text("type de diagramme inconnu", error=True)
    existe = PROJECTS.is_dir() and any(p.is_dir() and p.name.lower() == name.lower() for p in PROJECTS.iterdir())
    if not existe and not idee:
        return _text(f"pas de projet {name} dans ~/Projects : si c'est une idée, redonne-moi l'idée en quelques phrases "
                     "(paramètre idee).", error=True)
    cle = name.lower() if existe and not idee else f"idee-{name.lower()}"
    if _jobs.get(cle) == "en cours":
        return _text(f"le diagramme de {name} est déjà en préparation")

    _jobs[cle] = "en cours"         # posé tout de suite : deux appels rapprochés = un seul diagramme

    async def job() -> None:
        try:
            if cle.startswith("idee-"):
                ok = await asyncio.to_thread(generate_idea_diagram, name, idee, 1800, kind, sujet)
            else:
                ok = await asyncio.to_thread(generate_diagram, name, 1800, kind, sujet)
        except Exception:  # noqa: BLE001
            ok = False
        _jobs[cle] = "prêt" if ok else "échec"
        quoi = f"de l'idée {name}" if cle.startswith("idee-") else f"du projet {name}"
        msg = f"Le diagramme {quoi} est prêt." if ok else f"Je n'ai pas réussi le diagramme {quoi}."
        ui_hook.show("notice", text=msg)
        _spawn("notify-send", "-a", "Jarvis", "Diagramme Archify", msg)

    _bg.add(t := asyncio.ensure_future(job()))     # référence gardée : la tâche n'est pas ramassée en route
    t.add_done_callback(_bg.discard)
    return _text(f"préparation du diagramme de {name} lancée (quelques minutes) ; il s'affichera avec diagram, "
                 f"name = {cle}")


@tool(
    "project_diagrams",
    __import__("jarvis_core.socle.config.foyer", fromlist=["fill"]).fill(
    "Montre les diagrammes d'architecture des projets de %OWNER%, UN PAR UN, empilés à l'écran : pour chacun, il dit "
    "lui-même « Voici le diagramme du projet X. ». Toi, ne commente pas pendant ; après, une ou deux phrases suffisent."),
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def project_diagrams(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.socle.langue.lang import tr

    async def speak(text: str) -> None:
        if ui_hook.say is None:
            return
        try:
            await ui_hook.say(text)
        except Exception:  # noqa: BLE001
            await asyncio.sleep(2)

    files = {p.stem: p for p in DIAGRAMS.glob("*.html") if p.stem != "jarvis-os-linux"}
    local = {d.name.lower(): d.name for d in PROJECTS.iterdir() if d.is_dir()} if PROJECTS.is_dir() else {}
    building = bool(subprocess.run(["pgrep", "-f", "compétence archify"], capture_output=True).stdout.strip())
    if not files:
        await speak(tr("Je suis en train de construire les diagrammes des projets pour le brief ; je vous les montre dès qu'ils sont prêts.",
                       "I'm building the project diagrams for the brief right now; I'll show them as soon as they're ready."))
        return _text("aucun diagramme prêt : c'est annoncé, passe à la suite sans rien ajouter.")
    stack: list[dict[str, str]] = []
    for key in sorted(files, key=lambda n: files[n].stat().st_mtime, reverse=True):
        label = local.get(key, key)
        stack.append({"name": key, "title": label})
        ui_hook.show("diagram_stack", items=stack[:], building=building)
        await speak(tr(f"Voici le diagramme du projet {label}.", f"Here is the diagram of the {label} project."))
        await asyncio.sleep(1.2)
    if building:
        await speak(tr("Je suis encore en train de construire les diagrammes des autres projets pour le brief.",
                       "I'm still building the diagrams of the other projects for the brief."))
    return _text(f"{len(stack)} diagrammes montrés et annoncés : {', '.join(x['title'] for x in stack)}."
                 + (" Le reste est en construction, c'est déjà dit." if building else "")
                 + " Ne les commente pas un par un.")


DEV_TOOLS = [github_status, open_project, vps, deploy, project_brief, project_diagram, project_diagrams]

__all__ = ["DEV_TOOLS"]
