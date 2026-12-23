"""L'atelier : Jarvis crée et fait avancer des projets de code, façon Tony Stark.

Le propriétaire énonce une idée, Jarvis en discute et la note dans la mémoire du projet
(Obsidian : Jarvis/Projets/<nom>.md). Quand il dit « vas-y », Jarvis crée
~/Projects/<nom>, lance Claude Code (ou Grok si Claude est en limite) pour poser la base (dépendances installées,
premier code, README, HANDOFF, premier commit) en montrant la progression dans
l'interface, ouvre VS Code et annonce que le projet est prêt. Chaque consigne
suivante est confiée de la même façon à Claude Code dans le projet, puis
racontée et notée dans la mémoire.
"""
from __future__ import annotations

import asyncio
import json
import time
import os
import signal
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util.env import dossier_etat
from jarvis_core.socle.config.foyer import fill
from jarvis_core.socle.securite import project_policy
from jarvis_core.socle.moteur import claude_code
from jarvis_core.modules.dev.sessions import relecture
from jarvis_core.socle.moteur._claude import claude_bin, claude_env
from jarvis_core.socle.util._proc import _child, _text

logger = __import__('logging').getLogger('jarvis.studio')
PROJECTS = Path(os.environ.get("JARVIS_PROJECTS_ROOT", str(Path.home() / "Projects"))).expanduser()
_ready: set[str] = set()          # projets créés, en attente du « lance-le »
_pending_launch: set[str] = set()   # « lance-le » demandé pendant un travail
_jobs: dict[str, asyncio.Task] = {}


async def _remplacer_job(name: str, tache: asyncio.Task) -> None:
    """Un seul travail par projet : l'ancien est annulé avant de lancer le nouveau."""
    ancien = _jobs.get(name)
    _jobs[name] = tache
    if ancien is not None and not ancien.done():
        ancien.cancel()
        try:
            await ancien
        except (asyncio.CancelledError, Exception):
            pass

# Tâches de Claude Code EN COURS, notées sur disque : un redémarrage du Core les tue, mais Jarvis sait au retour
# lesquelles ont été interrompues (sinon il les oubliait, et proposait de « reprendre » un projet en plein travail).
_EN_COURS = dossier_etat() / "studio-en-cours.json"


def _en_cours() -> dict[str, dict[str, str]]:
    try:
        return json.loads(_EN_COURS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _noter_en_cours(name: str, consigne: str | None, reprises: int = 0) -> None:
    d = _en_cours()
    if consigne is None:
        d.pop(name, None)
    else:
        d[name] = {"consigne": consigne[:4000], "debut": time.strftime("%d/%m %H:%M"), "reprises": reprises}
    try:
        _EN_COURS.parent.mkdir(parents=True, exist_ok=True)
        _EN_COURS.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


REPRISE_MAX = 2
_REPRISE_TXT = ("[REPRISE APRÈS UN REDÉMARRAGE — tu avais commencé cette consigne quand Jarvis a redémarré. Regarde d'abord ce "
                "qui est déjà fait (git status, git diff) : garde-le, ne repars PAS de zéro, termine.] ")


async def reprendre(name: str, info: dict[str, Any]) -> bool:
    """Relance une tâche interrompue par un redémarrage, sur le travail déjà fait. False si trop de reprises."""
    n = int(info.get("reprises") or 0)
    consigne = str(info.get("consigne") or "")
    if n >= REPRISE_MAX or not consigne:
        _noter_en_cours(name, None)
        return False
    r = await studio.handler({"action": "task", "name": name, "text": _REPRISE_TXT + consigne})
    if r.get("is_error"):
        _noter_en_cours(name, None)
        return False
    _noter_en_cours(name, consigne, reprises=n + 1)   # la consigne d'origine, pas le préfixe de reprise empilé
    return True


def interrompues() -> dict[str, dict[str, str]]:
    """Au démarrage du Core : les tâches notées en cours qui ne tournent plus = interrompues par l'arrêt."""
    return {k: v for k, v in _en_cours().items() if k not in _jobs}
# Au-delà, Claude Code est arrêté (processus tué) : aucun travail de l'atelier ne tourne sans fin.
_TIMEOUT = float(os.environ.get("JARVIS_STUDIO_TIMEOUT", "3600"))
# Porte « premier octet » : Claude Code qui n'écrit RIEN dans ce délai (quota, réseau, blocage) est arrêté (0 = pas de porte).
_FIRST_OUTPUT_S = float(os.environ.get("JARVIS_STUDIO_FIRST_OUTPUT_S", "120"))
# Limite d'usage atteinte : on n'en relance pas d'autre avant ce délai (0 = pas de pause).
_LIMIT_PAUSE_S = float(os.environ.get("JARVIS_STUDIO_LIMIT_PAUSE_S", "1200"))
_TERM_GRACE_S = 5.0              # entre SIGTERM et SIGKILL sur le groupe de processus de Claude Code
_USAGE_LIMIT = re.compile(r"usage limit|rate[_ ]limit|limit reached|limite d'usage", re.I)
_limited_until = 0.0
_ALLOWED = ("Read Write Edit Glob Grep Bash(npm:*) Bash(npx:*) Bash(pnpm:*) Bash(yarn:*) Bash(bun:*) Bash(node:*) "
            "Bash(uv:*) Bash(pip:*) Bash(python:*) Bash(python3:*) Bash(mise:*) Bash(git:*) Bash(mkdir:*) Bash(ls:*) "
            "Bash(cat:*) Bash(cp:*) Bash(mv:*) Bash(touch:*) Bash(cargo:*) Bash(go:*) Bash(rails:*) Bash(bundle:*) "
            "Bash(composer:*) Bash(php:*) Bash(java:*) Bash(mvn:*) Bash(gradle:*) Bash(docker:*)")


# Projet protégé (304, IchiVol, clients) : ni git (donc ni commit ni push), ni docker pour Claude Code.
_ALLOWED_PROTECTED = " ".join(t for t in _ALLOWED.split() if not t.startswith(("Bash(git:", "Bash(docker:")))
# Ceinture et bretelles : même lancé par un script, un push vers GitHub échoue (adresse de push invalide).
_NO_PUSH_ENV = {"GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "url.jarvis-no-push://.pushInsteadOf", "GIT_CONFIG_VALUE_0": "https://github.com/",
                "GIT_CONFIG_KEY_1": "url.jarvis-no-push://.pushInsteadOf", "GIT_CONFIG_VALUE_1": "git@github.com:"}


PREFS = Path.home() / ".config/jarvis/dev_preferences.md"


def _prefs() -> str:
    try:
        return PREFS.read_text(encoding="utf-8")
    except OSError:
        return "Core Python d'abord, puis front React / Next.js."


def _gh_search(query: str, n: int = 5) -> list[dict[str, Any]]:
    from urllib import parse, request

    url = "https://api.github.com/search/repositories?" + parse.urlencode({"q": query, "sort": "stars", "per_page": n})
    d = json.loads(request.urlopen(request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "jarvis-os"}),
                                   timeout=15).read())
    return [{"nom": r["full_name"], "url": r["html_url"], "etoiles": r["stargazers_count"], "langage": r.get("language"),
             "description": (r.get("description") or "")[:200], "maj": r["pushed_at"][:10], "licence": (r.get("license") or {}).get("spdx_id")}
            for r in d.get("items", [])]


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()).strip("-")
    return s[:60] or "projet"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def existing_project(name: str) -> str:
    """Le dossier de ~/Projects qui EST ce projet, même dit autrement : « global-it-ss » → GlobalITSS (casse, tirets,
    espaces), ou le nom du dépôt GitHub de son origin. Sinon le nom tel quel. Sans ça, Jarvis reclonait un doublon."""
    if (PROJECTS / name).is_dir():
        return name
    want = _norm(name)
    if not want or not PROJECTS.is_dir():
        return name
    dirs = [d for d in PROJECTS.iterdir() if d.is_dir() and not d.name.startswith(".")]
    for d in dirs:
        if _norm(d.name) == want:
            return d.name
    for d in dirs:
        cfg = d / ".git" / "config"
        try:
            url = cfg.read_text(encoding="utf-8", errors="replace") if cfg.is_file() else ""
        except OSError:
            continue
        m = re.search(r"url\s*=\s*\S+[/:][^/\s]+/([^/\s]+?)(?:\.git)?\s*$", url, re.M)
        if m and _norm(m.group(1)) == want:
            return d.name
    return name


def _memory(name: str) -> Path | None:
    from jarvis_core.modules.memoire.memoire.notes_tools import _vault

    v = _vault()
    if v is None or not v.is_dir():
        return None
    f = v / "Jarvis" / "Projets" / f"{name}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    return f


def _remember(name: str, title: str, text: str) -> None:
    from jarvis_core.socle.securite.memory_guard import sanitize

    title, text = sanitize(title, "projet"), sanitize(text, "projet")     # secrets masqués, lignes d'injection retirées
    f = _memory(name)
    if f is None:
        return
    if not f.exists():
        f.write_text(f"# Projet {name}\n\n_Dossier : ~/Projects/{name}_\n", encoding="utf-8")
    with f.open("a", encoding="utf-8") as fh:
        fh.write(f"\n## {datetime.now():%d/%m/%Y %H:%M} — {title}\n\n{text.strip()}\n")


def _recall(name: str, limit: int = 4000) -> str:
    f = _memory(name)
    return f.read_text(encoding="utf-8")[-limit:] if f and f.exists() else ""


STEPS = {
    "create": ["Mémoire du projet", "Dossier et dépôt Git", "Dépendances", "Code du Core", "Tests", "Documentation", "Premier commit"],
    "clone": ["Mémoire du projet", "Clonage du dépôt", "Analyse de la structure", "Brief et verdict"],
    "task": ["Lecture du contexte", "Modifications", "Vérification", "Commit"],
    "relire": ["Lecture des changements", "Relecture", "Rapport"],
}
_INSTALL = re.compile(r"\b(npm (i|install|ci)|pnpm (i|install|add)|yarn( add| install)?|bun (i|install|add)|pip3? install|uv (add|sync|pip)|"
                      r"poetry (add|install)|cargo (build|add|fetch)|go (get|mod)|bundle install|composer (install|require)|npx create|create-next-app|"
                      r"mvn|gradle)\b")
_TEST = re.compile(r"\b(pytest|npm (run )?test|pnpm test|vitest|jest|go test|cargo test|python3? -m (pytest|unittest))\b")


class Chantier:
    """Fenêtre « chantier » : étapes cochées, fichiers créés, progression, journal — et répliques en direct."""

    def __init__(self, name: str, kind: str, title: str) -> None:
        self.id, self.name, self.kind, self.title = f"studio-{name}", name, kind, title
        self.steps = [{"label": l, "state": "todo"} for l in STEPS[kind]]
        self.files: list[str] = []
        self.progress: dict[str, Any] | None = None
        self.log: list[str] = []
        self.problem = False
        self._last = 0.0

    def push(self, done: bool = False, ok: bool | None = None, start: bool = False, force: bool = False) -> None:
        from jarvis_core.socle.util import ui_hook

        now = asyncio.get_running_loop().time()
        if not (force or start or done) and now - self._last < 0.5:
            return
        self._last = now
        ui_hook.show("workflow", id=self.id, title=f"{self.title} · {self.name}", steps=self.steps, files=self.files[-14:],
                     progress=self.progress, log=self.log[-40:], done=done, ok=ok, start=start)

    def step(self, label: str, state: str) -> None:
        for st in self.steps:
            if st["label"] == label:
                if st["state"] != "done" or state == "done":
                    st["state"] = state
            elif state == "doing" and st["state"] == "doing" and label != st["label"]:
                st["state"] = "done"      # une étape commence : la précédente est finie
        self.push(force=True)

    @staticmethod
    def cue(event: str, **bindings: str) -> None:
        from jarvis_core.brain.voix import cue

        cue(event, **bindings)          # mêmes règles que toutes les répliques (interrupteur de famille)


async def _watchdog(ch: Chantier) -> None:
    """Si ça dure, Jarvis le dit (répliques préenregistrées)."""
    await asyncio.sleep(70)
    ch.cue("mission_dev_wait_long")
    for _ in range(3):
        await asyncio.sleep(90)
        ch.cue("mission_dev_wait_still")


async def _clone(ch: Chantier, url: str, folder: Path) -> bool:
    ch.step("Clonage du dépôt", "doing")
    ch.cue("mission_dev_download_start")
    ch.progress = {"label": "Téléchargement du dépôt", "pct": 0}
    proc = ch._proc = await asyncio.create_subprocess_exec("git", "clone", "--progress", "--depth", "50", url, str(folder),
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    assert proc.stdout
    buf = b""
    t0, relances = asyncio.get_running_loop().time(), 0
    while chunk := await proc.stdout.read(256):
        el = asyncio.get_running_loop().time() - t0
        if (relances == 0 and el > 10) or (relances == 1 and el > 35):   # deux relances au plus, variées
            relances += 1
            ch.cue("mission_dev_wait_download")
        buf += chunk
        *parts, buf = re.split(rb"[\r\n]", buf)
        for part in parts:
            line = part.decode(errors="replace").strip()
            m = re.search(r"(Receiving objects|Réception d'objets|Resolving deltas|Résolution des deltas)\s*:\s*(\d+)%", line)
            if m:
                ch.progress = {"label": "Téléchargement du dépôt" if "ec" in m.group(1)[:4] else "Résolution des deltas", "pct": int(m.group(2))}
                ch.push()
            elif line:
                ch.log.append(line[:140])
    ok = (await proc.wait()) == 0
    ch.progress = None
    ch.step("Clonage du dépôt", "done" if ok else "fail")
    ch.cue("mission_dev_fetch_done" if ok else "mission_dev_fetch_failed")
    return ok


def _recap(folder: Path) -> dict[str, Any]:
    """Ce qui a été construit : étapes, dépendances installées, fichiers, dernier commit, diagramme."""
    import subprocess

    def git(*a: str) -> str:
        try:
            return subprocess.run(["git", *a], cwd=folder, capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    deps: list[str] = []
    for req in list(folder.glob("requirements.txt")) + list(folder.glob("*/requirements.txt")):
        names = [re.split(r"[<>=\[ ;]", l.strip())[0] for l in req.read_text(errors="ignore").splitlines() if l.strip() and not l.startswith("#")]
        deps.append(f"Python ({req.parent.name if req.parent != folder else 'racine'}) : {', '.join(names[:8])}")
    for pkg in list(folder.glob("package.json")) + list(folder.glob("*/package.json")):
        try:
            d = json.loads(pkg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        names = list((d.get("dependencies") or {}).keys())[:8]
        dev = len(d.get("devDependencies") or {})
        deps.append(f"Node ({pkg.parent.name if pkg.parent != folder else 'racine'}) : {', '.join(names)}" + (f" + {dev} outils de dev" if dev else ""))
    files = [f for f in git("ls-files").splitlines() if not f.endswith(("lock.json", ".lock", ".ico", ".svg"))]
    return {"steps": [{"label": l, "state": "done"} for l in STEPS["create"]],
            "deps": deps, "files": files[:16], "nb_fichiers": len(files),
            "commit": git("log", "-1", "--format=%s"),
            "diagram": (Path.home() / f".local/share/jarvis/diagrams/{folder.name.lower()}.html").is_file()}


async def _git(folder: Path, *args: str, timeout: float = 60) -> tuple[int, str]:
    from jarvis_core.socle.util._proc import _run

    return await _run("git", "-C", str(folder), *args, timeout=timeout, limit=20_000_000)


async def _protected_branch(folder: Path, subject: str) -> tuple[str, str]:
    """Prépare la branche jarvis/<sujet> depuis la branche principale à jour → (branche, commit de base).
    Lève RuntimeError si le dossier n'est pas prêt (modifications en cours, pas de dépôt…)."""
    if not (folder / ".git").is_dir():
        raise RuntimeError("ce n'est pas un dépôt git")
    code, out = await _git(folder, "status", "--porcelain")
    if code != 0 or out.strip():
        raise RuntimeError("des modifications non enregistrées traînent dans le dossier : je n'y touche pas")
    if (await _git(folder, "fetch", "-q", "origin"))[0] != 0:
        raise RuntimeError("impossible de mettre le dépôt à jour depuis GitHub")
    code, out = await _git(folder, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    main = out.strip() if code == 0 and out.strip() else "origin/main"
    branch = project_policy.work_branch(subject)
    if (await _git(folder, "switch", "-q", "-c", branch, main))[0] != 0 and (await _git(folder, "switch", "-q", branch))[0] != 0:
        raise RuntimeError(f"impossible de passer sur la branche {branch}")
    code, base = await _git(folder, "merge-base", "HEAD", main)
    if code != 0:
        raise RuntimeError("branche principale introuvable")
    return branch, base.strip()


# Projet protégé : modification vérifiée, en attente du « oui » du propriétaire pour être commitée (CDC §3, point ouvert).
# projet → {branche, base, empreinte du diff, sujet, drapeaux}. Rien n'est commité tant que l'accord n'est pas donné.
_A_COMMITER: dict[str, dict[str, Any]] = {}


def _empreinte(diff: str) -> str:
    import hashlib

    return hashlib.sha256(diff.encode("utf-8", "replace")).hexdigest()


async def _diff_indexe(folder: Path, base: str) -> str:
    await _git(folder, "add", "-A")
    # Préfixes a/ b/ imposés : avec diff.mnemonicPrefix (c/ i/ w/) le contrôle du diff ne voyait plus aucun fichier.
    _, diff = await _git(folder, "diff", "--cached", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", base)
    return diff


async def _protected_finish(name: str, ch: Chantier, subject: str) -> tuple[bool, str]:
    """Après Claude Code, sur un projet protégé : contrôle du diff, vérifications ; le commit attend ensuite le « oui »
    du propriétaire (`studio` action commit), pour exactement ce diff."""
    folder = PROJECTS / name
    branch, base = ch.protected
    code, head = await _git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    if head.strip() != branch:
        return False, f"La branche a changé ({head.strip()}) : je ne commite rien."
    diff = await _diff_indexe(folder, base)
    if not diff.strip():
        return False, "Aucune modification à enregistrer."
    rep = project_policy.check_diff(name, diff)
    if not rep.ok:
        await _git(folder, "reset", "-q")             # rien de commité ; les fichiers restent pour relecture
        _remember(name, "Garde-fou : commit refusé", "\n".join(f"- {b}" for b in rep.blockers))
        return False, ("Je n'ai rien commité : la modification touche à ce qui est protégé ("
                       + "; ".join(rep.blockers[:3]) + "). Il faut ton accord explicite.")
    ch.step("Vérification", "doing")
    for cmd in (project_policy.policy(name) or project_policy.Policy(name)).checks:
        ch.log.append("$ " + cmd)
        ch.push()
        proc = await asyncio.create_subprocess_shell(cmd, cwd=folder, stdout=asyncio.subprocess.PIPE,
                                                     stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL,
                                                     env=claude_env())   # les tests du projet non plus n'ont pas les secrets
        out = (await proc.communicate())[0].decode(errors="replace")
        if proc.returncode != 0:
            ch.log.extend(l[:140] for l in out.strip().splitlines()[-6:])
            await _git(folder, "reset", "-q")
            return False, f"Les vérifications échouent ({cmd.split()[0].split('/')[-1]}) : rien n'est commité, la branche {branch} attend."
    ch.step("Vérification", "done")
    _A_COMMITER[name] = {"branche": branch, "base": base, "empreinte": _empreinte(diff), "sujet": subject[:68],
                         "drapeaux": list(rep.flags), "fichiers": sorted(set(re.findall(r"^\+\+\+ b/(.+)$", diff, re.M)))}
    fichiers = _A_COMMITER[name]["fichiers"]
    from jarvis_core.socle.securite import owner_gate

    # La question part avec l'annonce : le « oui » dit ensuite vaut pour CE diff (studio action commit le consomme).
    owner_gate.ask("studio_commit", owner_gate.fingerprint(name, _A_COMMITER[name]["empreinte"]))
    for st in ch.steps:
        if st["label"] == "Commit":
            st["label"], st["state"] = "Commit : attend ton accord", "todo"
    note = (f"Les vérifications sont passées sur la branche {branch} : {len(fichiers)} fichier(s) modifié(s). "
            "Rien n'est commité tant que vous ne m'avez pas donné votre accord. Je commite ?")
    if rep.flags:
        note += " À signaler en tête de PR : " + ", ".join(rep.flags) + "."
    from jarvis_core.brain.fil import contradictions

    if contre := contradictions(name, diff):              # Jarvis signale, il ne bloque pas
        _A_COMMITER[name]["contradictions"] = contre
        note += " Attention, c'est contraire à une décision : " + " ; ".join(contre[:2]) + ". Volontaire ?"
    _remember(name, "Garde-fous passés, commit en attente d'accord", note)
    return True, note


async def commiter(name: str) -> tuple[bool, str]:
    """Le commit d'une modification vérifiée, APRÈS l'accord du propriétaire, si le diff n'a pas changé depuis."""
    att = _A_COMMITER.get(name)
    if att is None:
        return False, f"aucune modification de {name} n'attend de commit"
    folder = PROJECTS / name
    code, head = await _git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    if head.strip() != att["branche"]:
        _A_COMMITER.pop(name, None)
        return False, f"La branche a changé ({head.strip()}) : je ne commite rien, la demande est annulée."
    diff = await _diff_indexe(folder, att["base"])
    if _empreinte(diff) != att["empreinte"]:
        await _git(folder, "reset", "-q")
        _A_COMMITER.pop(name, None)
        return False, ("La modification a changé depuis les vérifications : je ne commite rien. Il faut relancer la "
                       "consigne pour la revérifier.")
    code, out = await _git(folder, "commit", "-q", "-m", f"jarvis : {att['sujet']}")
    if code != 0:
        return False, "Le commit a échoué : " + out.strip()[-120:]
    _A_COMMITER.pop(name, None)
    note = f"Branche {att['branche']}, commitée localement après ton accord, non poussée."
    if att["drapeaux"]:
        note += " À signaler en tête de PR : " + ", ".join(att["drapeaux"]) + "."
    _remember(name, "Commit fait après accord", note)
    return True, note


async def _claude_job(name: str, prompt: str, ch: Chantier, opening: bool) -> None:
    """Claude Code travaille dans le projet ; la fenêtre chantier suit, Jarvis commente, puis annonce."""
    from jarvis_core.brain.mission_launch import music_start, music_stop

    try:
        if ch.kind == "create":
            await asyncio.sleep(4)               # le cerveau annonce la musique (« à la façon d'Iron Man ») : elle suit
            await music_start("work")
        elif ch.kind == "task":
            await music_start("work")            # on travaille en musique, comme à la création
        elif ch.kind == "clone" and await music_start("work"):
            ch.cue("mission_dev_music_work")   # musique d'accompagnement pendant le travail, il l'annonce
        await _claude_job_run(name, prompt, ch, opening)
        _noter_en_cours(name, None)        # fini (réussi ou non) : plus « en cours ». Annulé (arrêt du Core) : la note reste
    except asyncio.CancelledError:         # studio stop
        ch.log.append("✗ arrêté à la demande")
        ch.push(done=True, ok=False)
        raise
    except Exception as exc:  # noqa: BLE001 — un échec ne doit jamais bloquer le projet
        logger.exception("studio %s : %s", name, exc)
        _noter_en_cours(name, None)        # échec annoncé tout de suite : pas une interruption
        from jarvis_core.socle.util import ui_hook

        if ui_hook.announce is not None:
            from jarvis_core.socle.langue.lang import tr

            await ui_hook.announce(tr(f"Le travail sur {name} s'est interrompu : {str(exc)[:120]}.",
                                      f"The work on {name} was interrupted: {str(exc)[:120]}."))
    finally:
        if getattr(ch, "_timer", None) is not None:
            ch._timer.cancel()
        _kill(getattr(ch, "_proc", None))     # arrêté (studio stop), en échec ou Jarvis qui s'arrête : Claude Code aussi
        await music_stop()
        if getattr(ch, "_dog", None) is not None:
            ch._dog.cancel()
        _jobs.pop(name, None)
        if name in _pending_launch:
            _pending_launch.discard(name)
            from jarvis_core.socle.util import ui_hook as _ui

            if _ui.prompt is not None:          # passe après le compte rendu du travail
                _ui.prompt(f"[Consigne interne — ne la lis pas] Le travail sur {name} est fini et il avait demandé de "
                           f"le lancer : appelle studio avec action launch et name {name}, maintenant.")


def _kill(proc: asyncio.subprocess.Process | None) -> None:
    """Arrête Claude Code ET tout ce qu'il a lancé (npm install, serveurs de test…) : SIGTERM au groupe de processus,
    puis SIGKILL cinq secondes plus tard pour ce qui resterait. Un processus lancé sans groupe à lui : kill simple."""
    if proc is None:
        return
    if getattr(proc, "_jarvis_group", False):
        pgid = proc.pid
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            return                                    # plus personne dans le groupe
        except OSError:
            pass

        def hard() -> None:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except OSError:
                pass

        try:
            asyncio.get_running_loop().call_later(_TERM_GRACE_S, hard)
        except RuntimeError:
            hard()
        return
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass


def _no_output(proc: asyncio.subprocess.Process, ch: Chantier) -> None:
    ch._silent = True
    ch.log.append(f"✗ aucune réponse de Claude Code au bout de {int(_FIRST_OUTPUT_S)} s")
    logger.warning("studio %s : rien reçu de Claude Code en %d s, arrêté", ch.name, _FIRST_OUTPUT_S)
    _kill(proc)


def _log_usage(name: str, model: str, ev: dict[str, Any]) -> None:
    """Coût et consommation du travail de l'atelier, dans le même journal que le cerveau (source = studio)."""
    try:
        from jarvis_core.socle.moteur.agent_sdk import USAGE_LOG
        from jarvis_core.usage import cout_tour

        u = ev.get("usage") or {}
        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with USAGE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": __import__("time").time(), "source": "studio", "projet": name, "modele": model,
                                "duree_ms": ev.get("duration_ms"), "tours": ev.get("num_turns"),
                                "entree": u.get("input_tokens"), "cache_cree": u.get("cache_creation_input_tokens"),
                                "cache_lu": u.get("cache_read_input_tokens"), "sortie": u.get("output_tokens"),
                                "cout_usd": ev.get("total_cost_usd"), "voie": "api", "cout_tour": cout_tour(model, u)}) + "\n")
    except Exception:  # noqa: BLE001 — un journal qui échoue ne doit jamais casser le travail
        pass


def _expire(proc: asyncio.subprocess.Process, ch: Chantier) -> None:
    ch._expired = True
    ch.log.append(f"✗ arrêté au bout de {int(_TIMEOUT // 60)} min")
    logger.warning("studio %s : délai dépassé, Claude Code arrêté", ch.name)
    _kill(proc)



async def _atelier_finir(
    name: str, prompt: str, ch: Chantier, opening: bool, *, ok: bool, result: str, limited: bool,
) -> None:
    """Fin commune Claude Code / Grok : étapes, mémoire, annonce."""
    from jarvis_core.socle.util import ui_hook

    if ch.kind == "relire":                                 # rapport, carte du graphe, bilan dit par Jarvis
        for st in ch.steps:
            if st["state"] != "done":
                st["state"] = "done" if ok else "fail"
        ch.log.append("✓ relu" if ok else "✗ interrompu")
        ch.push(done=True, ok=ok)
        await relecture.finir(name, PROJECTS / name, ok=ok, result=result)
        return
    protected = getattr(ch, "protected", None)
    verdict = ""
    if ok and protected:
        ok, verdict = await _protected_finish(name, ch, ch.title)
        result = f"{result}\n\n{verdict}".strip()
    for st in ch.steps:
        if st["label"].startswith("Commit :"):
            continue                                        # projet protégé : le commit attend l'accord
        if st["state"] in ("doing", "retry") or (ok and st["state"] == "todo" and ch.kind != "create"):
            st["state"] = "done" if ok else "fail"
    if ok and ch.kind == "create":
        for st in ch.steps:
            st["state"] = "done" if st["state"] in ("doing", "done", "retry") or st["label"] in ("Code du Core", "Premier commit", "Documentation") else st["state"]
    ch.progress = None
    ch.log.append("✓ terminé" if ok else "✗ interrompu")
    ch.push(done=True, ok=ok)
    _remember(name, ch.title, result or ("terminé" if ok else "échec"))
    summary = re.sub(r"[#*`]", "", result).strip()[:600]
    if verdict:                                             # la question « je commite ? » n'est jamais coupée
        summary = (re.sub(r"[#*`]", "", result[: -len(verdict)]).strip()[:400] + " " + verdict).strip()
    ask = ""
    if opening and ok and ui_hook.prompt is not None:
        # Avant de demander « je le lance ? » : le diagramme Archify du projet, affiché et expliqué.
        from jarvis_core.modules.dev.projets.dev_tools import generate_diagram
        from jarvis_core.brain.mission_launch import vscode_activity

        ch.step("Diagramme d'architecture", "doing")
        ch.push()
        ch.cue("mission_dev_wait_long")
        drawn = await asyncio.to_thread(generate_diagram, name)
        ch.step("Diagramme d'architecture", "done" if drawn else "fail")
        ch.push(done=True, ok=True)
        _ready.add(name)
        busy = vscode_activity()
        others = [w for w in busy["vscode"] if w != name]
        note = (f" VS Code est déjà ouvert sur {', '.join(others)} : précise que tu n'y toucheras pas (nouvelle fenêtre)."
                if others else "")
        ui_hook.prompt(fill(
            f"[Consigne interne — Mission Dev, ne la lis pas. Le projet {name} est construit. Résumé de Claude Code : "
            f"{re.sub(r'[#*`]', '', result).strip()[:700]}\n"
            + (f"Appelle diagram show name {name}, puis flow et un ou deux focus : explique à %OWNER% ce que tu as "
               "construit — le Core, la base, l'API, le front et sa landing page — en t'appuyant sur les briques et les "
               "connexions, puis reset. " if drawn else "Le diagramme n'a pas pu être généré : explique ce que tu as "
               "construit à partir du résumé. ")
            + f"Enfin demande-lui si ça lui convient et si tu lances le serveur de dev et la page du front "
              f"(à son oui : studio launch name {name}).{note}]"))
        return
    if opening and ok:
        # Checklist terminée : il demande avant de lancer (action launch quand on lui dit oui).
        from jarvis_core.brain.mission_launch import vscode_activity

        _ready.add(name)
        busy = vscode_activity()
        others = [w for w in busy["vscode"] if w != name]
        ask = "Je le lance ?"
        if others:
            ask = (f"VS Code est déjà ouvert sur {', '.join(others)}"
                   + (", où un agent travaille" if set(others) & set(busy["agents"]) else "")
                   + " : je n'y toucherai pas, le projet s'ouvrira dans une fenêtre à part. Je le lance ?")
    msg = (f"La checklist est terminée, le projet {name} est prêt. {summary} {ask}" if opening else
           f"{summary}" if ch.kind == "clone" else f"C'est fait pour {name}. {summary}") if ok else \
        (f"Le travail sur {name} s'est interrompu. {summary}" if (limited or getattr(ch, "_silent", False)) else
         f"Le travail sur {name} s'est interrompu ; tout est noté dans la mémoire du projet.")
    if ui_hook.announce is not None:
        await ui_hook.announce(msg)



async def _claude_job_run(name: str, prompt: str, ch: Chantier, opening: bool) -> None:
    from jarvis_core.modules.dev.sessions import studio_codeur as codeur

    folder = PROJECTS / name
    first = {"create": "Code du Core", "clone": "Analyse de la structure", "task": "Modifications",
             "relire": "Relecture"}[ch.kind]
    if ch.kind == "relire":
        ch.step("Lecture des changements", "done")
    elif ch.kind == "clone":
        ch.cue("mission_dev_analyze")
    elif ch.kind == "task":
        ch.step("Lecture du contexte", "done")
        ch.cue("mission_dev_context_done")
    ch.step(first, "doing")
    dog = ch._dog = asyncio.create_task(_watchdog(ch))
    protected = getattr(ch, "protected", None)
    lecture_seule = ch.kind == "clone"

    # Claude Code indisponible (limite, clé refusée) : Grok puis Mistral codent à sa place — jamais pour une relecture
    if await asyncio.to_thread(codeur.codeur_voulu) == "grok":
        if ch.kind == "relire":
            dog.cancel()
            await _atelier_finir(name, prompt, ch, opening, ok=False, limited=False,
                                 result="Claude Code n'est pas disponible : je relirai plus tard")
            return
        ok, result = await codeur.releve_job_run(
            name, prompt, ch, folder=folder, lecture_seule=lecture_seule, protege=bool(protected),
        )
        dog.cancel()
        await _atelier_finir(name, prompt, ch, opening, ok=ok, result=result, limited=False)
        return

    claude = claude_bin()
    # Dépôt inconnu (clone) : lecture seule + le seul fichier d'analyse — jamais de commande (un README piégé
    # ne peut rien exécuter) ; le tester, c'est le bac à sable (Docker), pas la machine.
    allowed = "Read Glob Grep Write" if ch.kind == "clone" else (_ALLOWED_PROTECTED if protected else _ALLOWED)
    # Le lanceur unique (étape 8c) : jamais les secrets de Jarvis (core/.env) chez Claude Code ni dans ce qu'il lance
    # (npm install, tests…) ; un groupe de processus à lui : l'arrêt emporte aussi ses enfants.
    if ch.kind == "relire":                         # lecture seule : écriture et commandes interdites
        proc = ch._proc = await claude_code.lancer_flux(claude, prompt, relecture.OUTILS, folder,
                                                        permission=relecture.PERMISSION, interdits=relecture.INTERDITS)
    else:
        proc = ch._proc = await claude_code.lancer_flux(claude, prompt, allowed, folder,
                                                        extra_env=_NO_PUSH_ENV if protected else None)

    async def _reap() -> None:
        # Dès que Claude Code a fini, ses enfants (serveur de test resté en arrière-plan…) sont arrêtés : sinon ils gardent
        # le tuyau de sortie ouvert et le travail ne se terminerait jamais.
        while proc.returncode is None:       # (proc.wait() attendrait la fermeture du tuyau, tenu par les enfants)
            await asyncio.sleep(0.5)
        _kill(proc)

    ch._reaper = asyncio.ensure_future(_reap())
    loop = asyncio.get_running_loop()
    timer = ch._timer = loop.call_later(_TIMEOUT, _expire, proc, ch)
    gate = loop.call_later(_FIRST_OUTPUT_S, _no_output, proc, ch) if _FIRST_OUTPUT_S > 0 else None
    result, installing, said_web, errored, model, limited = "", False, False, False, "", False
    assert proc.stdout
    async for raw in proc.stdout:
        if gate is not None:
            gate.cancel()                                   # il parle : la porte « premier octet » est franchie
            gate = None
        try:
            ev = json.loads(raw)
        except ValueError:
            if _USAGE_LIMIT.search(raw.decode(errors="replace")):      # ligne brute du CLI : « usage limit reached »
                limited = True
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            model = str(ev.get("model") or "")
        if ev.get("error") == "rate_limit" or (ev.get("type") == "result" and ev.get("is_error")
                                               and _USAGE_LIMIT.search(str(ev.get("result") or ""))):
            limited = True
        if ev.get("type") == "assistant":
            for c in ev.get("message", {}).get("content", []):
                if c.get("type") == "text" and c.get("text", "").strip():
                    ch.log.append("· " + c["text"].strip().splitlines()[0][:140])
                if c.get("type") != "tool_use":
                    continue
                i, tname = c.get("input") or {}, c["name"]
                if tname == "Bash":
                    cmd = str(i.get("command", ""))
                    ch.log.append("$ " + cmd[:140])
                    if _INSTALL.search(cmd) and ch.kind == "create":
                        if not installing:
                            ch.step("Dépendances", "doing")
                            ch.cue("mission_dev_deps_start")
                        elif not getattr(ch, "_deps_relance", False):
                            ch._deps_relance = True              # une relance variée si l'installation se prolonge
                            ch.cue("mission_dev_wait_deps")
                        installing = True
                        ch.progress = {"label": "Installation des dépendances", "pct": None}
                    elif _TEST.search(cmd):
                        ch.step("Tests" if ch.kind == "create" else "Vérification", "doing")
                    elif "git commit" in cmd:
                        ch.step({"create": "Premier commit", "task": "Commit"}.get(ch.kind, "Brief et verdict"), "doing")
                    if installing and not _INSTALL.search(cmd):
                        installing, ch.progress = False, None
                        ch.step("Dépendances", "done")
                        ch.cue("mission_dev_deps_done")
                elif tname in ("Write", "Edit"):
                    f = str(i.get("file_path", "")).replace(str(folder) + "/", "")
                    if f and f not in ch.files:
                        ch.files.append(f)
                    low = f.lower()
                    if ch.kind == "create" and low.endswith((".md",)) and ("readme" in low or "handoff" in low):
                        ch.step("Documentation", "doing")
                    elif ch.kind == "clone" and "analyse" in low:
                        ch.step("Brief et verdict", "doing")
                    elif ch.kind == "create" and ch.steps[3]["state"] == "todo":
                        ch.step("Code du Core", "doing")
                elif tname in ("WebFetch", "WebSearch") and not said_web:
                    said_web = True
                    ch.cue("mission_dev_panel_web")
        elif ev.get("type") == "user":
            # Résultat d'outil en erreur : Jarvis cherche une autre voie, puis annonce qu'il reprend.
            for c in ev.get("message", {}).get("content", []):
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error"):
                    if not errored:
                        ch.cue("mission_dev_search_start")
                    errored, ch.problem = True, True
                    ch.log.append("⚠ obstacle — je cherche une autre voie")
                    for st in ch.steps:
                        if st["state"] == "doing":
                            st["state"] = "retry"
                elif errored and isinstance(c, dict) and c.get("type") == "tool_result":
                    errored = False
                    ch.cue("mission_dev_search_found")
                    ch.log.append("✓ voie alternative trouvée, je reprends")
                    for st in ch.steps:
                        if st["state"] == "retry":
                            st["state"] = "doing"
        elif ev.get("type") == "result":
            result = str(ev.get("result") or "")
            _log_usage(name, model, ev)
        ch.push()
    if gate is not None:
        gate.cancel()
    dog.cancel()
    timer.cancel()
    ok = (await proc.wait()) == 0 and not getattr(ch, "_expired", False) and not getattr(ch, "_silent", False)
    _kill(proc)                                             # il ne doit rien rester de ses enfants une fois le travail fini
    if getattr(ch, "_silent", False) and not result:
        result = (f"Claude Code n'a rien répondu en {int(_FIRST_OUTPUT_S)} secondes : j'ai arrêté. "
                  "Vérifie la connexion ou le quota de Claude Code.")
    if limited:
        global _limited_until
        _limited_until = __import__("time").time() + _LIMIT_PAUSE_S
        ok = False
        until = __import__("time").strftime("%H:%M", __import__("time").localtime(_limited_until))
        result = (f"Claude Code a atteint sa limite d'usage : je ne relance aucun travail avant {until}. "
                  + result).strip()
        ch.log.append(f"✗ limite d'usage atteinte : pause jusqu'à {until}")
    if (not ok) and ch.kind != "relire" and codeur.releve_disponible() and (limited or getattr(ch, "_silent", False) or codeur.panne_claude(result)):
        ch.log.append("· Claude Code indisponible : relève")
        ch.push()
        ok_g, result_g = await codeur.releve_job_run(
            name, prompt, ch, folder=folder, lecture_seule=lecture_seule, protege=bool(protected),
        )
        if ok_g:
            ok, result, limited = True, result_g, False
        elif result_g:
            result = f"{result}\n\nRelève : {result_g}".strip()
    await _atelier_finir(name, prompt, ch, opening, ok=ok, result=result, limited=limited)



async def _corriger(name: str, folder: Path) -> dict[str, Any]:
    """Après une relecture, à son oui : les remarques sérieuses corrigées sur une branche fille de la branche relue."""
    derniere = relecture.dernier(name)
    if derniere is None or not folder.is_dir():
        return _text(f"je n'ai pas de relecture récente de {name}", error=True)
    serieuses = [r for r in derniere["remarques"] or [] if r.gravite in relecture.SERIEUSES]
    if not serieuses:
        return _text(f"rien de sérieux à corriger dans la dernière relecture de {name}")
    try:
        branche, base = await relecture.branche_correction(folder, derniere["branche"])
    except RuntimeError as exc:
        return _text(f"je ne corrige pas : {exc}", error=True)
    protected = (branche, base) if project_policy.is_protected(name) else None
    fin = (f"{project_policy.task_rules(name, branche)}\n\nNE COMMITE PAS." if protected
           else "Fais un commit sur cette branche, ne pousse pas.")
    ch = Chantier(name, "task", "Correction")
    ch.protected = protected
    ch.push(start=True)
    prompt = f"{relecture.consigne_correction(name, serieuses)}\n\n{fin}"
    await _remplacer_job(name, asyncio.create_task(_claude_job(name, prompt, ch, opening=False)))
    return _text(f"correction lancée sur la branche {branche} ; dis-le en une phrase, tu annonceras le résultat.")


_CLASH_INTERDITS = frozenset({"jarvis-os-linux", "jarvis", "jarvis-core", "omarchy", "jarvis-omarchy"})


def _studio_refuse_enfant(a: dict[str, Any]) -> str:
    """Enfant réel → refus. Clash / dialogue IA → démo atelier OK, sauf le Core Jarvis (il faut autoriser_partage)."""
    if not _child():
        return ""
    from jarvis_core.brain import ai_dialogue

    action = str(a.get("action") or "")
    if action in ("status", "stop"):
        return ""
    if ai_dialogue.active() and not ai_dialogue.sharing():
        name = _slug(str(a.get("name") or ""))
        if name in _CLASH_INTERDITS or name.startswith("jarvis"):
            return ("pendant le clash, le Core Jarvis reste protégé : choisis un autre nom de projet pour la démo "
                    "(ex. clash-demo), ou demande autoriser_partage pour travailler sur jarvis-os-linux.")
        if action in ("idea", "search", "clone", "create", "launch", "task", "research", "commit"):
            return ""   # démo autorisée devant l'autre IA
    return "c'est un enfant qui parle : ça attendra papa ou maman."


@tool(
    "studio",
    fill(
    "L'atelier de projets (comme Jarvis pour Tony Stark). action : "
    "idea = noter dans la mémoire d'un NOUVEAU projet `name` l'idée et ce que vous avez décidé (`text`) — "
    "AVANT, discute : reformule l'idée, propose 2 ou 3 pistes ou améliorations et une techno, demande ce qu'il en pense ; "
    "create = AVANT de créer, demande TOUJOURS à %OWNER% s'il veut que tu appliques ses préférences de développement "
    "enregistrées (le Core en Python d'abord, puis le front en Next.js ou React) ou autre chose pour ce projet ; puis, "
    "quand il dit « vas-y / commence / lance le projet » : crée ~/Projects/<name> et fait poser la base par "
    "Claude Code (`text` = le brief complet : idée, techno, premières fonctionnalités) ; la progression s'affiche avec une "
    "musique d'accompagnement en fond ; checklist finie, tu annonceras « le projet est prêt » et demanderas si tu le lances "
    "— en attendant, dis ce que tu lances ; "
    "launch = quand %OWNER% dit « oui / lance-le / lance le projet » après ta question : thème d'Iron Man, puis VS Code "
    "(nouvelle fenêtre si un autre travail y est ouvert), serveur de dev, tests et page du front ; "
    "task = une consigne sur un projet existant (`text`), réalisée par Claude Code (ou Grok si Claude est en limite) ; "
    "status = où en est un projet (mémoire + derniers commits) ; "
    "research = étudier une page web (`text` = adresse https : doc, dépôt GitHub, article, produit concurrent) et en "
    "extraire l'essentiel en JSON (fonctionnalités, stack, licence, activité…), noté dans la mémoire du projet `name` — "
    "par ScrapeGraphAI isolé, sans aucun envoi de données ; "
    "search = chercher sur GitHub des projets similaires à l'idée (`text` = mots-clés en anglais) — À FAIRE D'ABORD quand "
    "%OWNER% parle d'une idée : présente les 2-3 meilleurs et dis si l'un pourrait servir ; "
    "clone = cloner un dépôt (`text` = URL ou owner/repo) dans ~/Projects/<name> puis l'analyser (brief + verdict : "
    "convient-il à l'idée ?) ; "
    "relire = « relis le code de X » : Claude Code relit en lecture seule ce qui a changé depuis main sur la branche en "
    "cours (`text` = « tout » seulement si %OWNER% dit de relire tout le projet) ; le bilan arrive à la fin ; "
    "corriger = après une relecture, à son oui : corrige les remarques sérieuses sur une branche à part ; "
    "stop = arrêter tout de suite le travail en cours sur `name` (« arrête le travail sur X », « stoppe Claude Code »). "
    "commit = projet PROTÉGÉ seulement : la modification vérifiée attend l'accord de %OWNER% ; dis-lui ce qui serait "
    "commité (branche, fichiers) et appelle commit : l'outil demande son « oui » et ne commite qu'après, jamais avant. "
    "Préférences de %OWNER% : Core Python d'abord, puis front React / Next.js."),
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["idea", "search", "clone", "create", "launch", "task", "status", "research", "stop", "commit", "relire", "corriger"]},
                                      "name": {"type": "string"}, "text": {"type": "string"}},
     "required": ["action", "name"], "additionalProperties": False},
)
async def studio(a: dict[str, Any]) -> dict[str, Any]:
    if motif := _studio_refuse_enfant(a):
        return _text(motif, error=True)
    name = _slug(str(a.get("name") or ""))
    if a.get("action") != "create":
        name = existing_project(name)            # « global-it-ss » = le dossier GlobalITSS déjà là, jamais un doublon
    text = str(a.get("text") or "").strip()
    folder = PROJECTS / name
    action = a["action"]
    if action == "idea":
        _remember(name, "Idée et décisions", text or "(idée à préciser)")
        return _text(f"noté dans la mémoire du projet {name}. Continue la discussion ; quand il dit « vas-y », action create.")
    if action == "search":
        try:
            found = await asyncio.to_thread(_gh_search, text or name)
        except Exception as exc:  # noqa: BLE001
            return _text(f"recherche GitHub impossible : {exc}", error=True)
        from jarvis_core.socle.util import ui_hook

        ui_hook.show("project", vue="tous", projets=[{"nom": r["nom"], "description": r["description"], "langage": r["langage"],
                                                      "dernier_push": r["maj"], "dernier_commit": {"message": f"★ {r['etoiles']}"}}
                                                     for r in found])
        if name.lower() != "brief":     # la démonstration du brief ne crée pas de faux projet
            _remember(name, "Recherche GitHub", "\n".join(f"- {r['nom']} (★{r['etoiles']}, {r['langage']}) — {r['description']}" for r in found))
        return _text(json.dumps({"resultats": found}, ensure_ascii=False))
    if action == "research":
        from jarvis_core.modules.dev.sessions.web import extract
        from jarvis_core.socle.util import ui_hook

        url = text.strip()
        if not url.startswith("https://"):
            return _text("donne l'adresse https de la page à étudier", error=True)
        ui_hook.show("notice", text=f"Recherche : j'étudie {url}…")
        try:
            res = await extract(url, "Extrais en JSON, en français : nom, description en une phrase, à quoi ça sert, "
                                     "fonctionnalités principales, stack technique, licence, activité ou popularité si "
                                     "visibles, points forts et limites pour un projet de %OWNER%.".replace("%OWNER%", fill("%OWNER%")))
        except Exception as exc:  # noqa: BLE001
            return _text(f"recherche impossible : {str(exc)[:200]}", error=True)
        if not res.get("ok"):
            return _text(f"recherche impossible : {res.get('error')}", error=True)
        found = json.dumps(res["result"], ensure_ascii=False, indent=1)
        _remember(name, f"Recherche web · {url}", found[:4000])
        ui_hook.show("notice", text=f"Recherche terminée : {url}")
        return _text(found[:6000] + "\n(noté dans la mémoire du projet ; résume l'essentiel à voix haute en 3 ou 4 phrases)")
    if action in ("clone", "create", "task", "relire", "corriger") and _limited_until > __import__("time").time():
        from jarvis_core.modules.dev.sessions import studio_codeur as codeur

        if not codeur.releve_disponible():
            until = __import__("time").strftime("%H:%M", __import__("time").localtime(_limited_until))
            return _text(f"Claude Code a atteint sa limite d'usage : rien ne repart avant {until}. Préviens-le.", error=True)
        # Grok prend le relais : on continue
    if action == "clone":
        url = text if text.startswith(("http", "git@")) else f"https://github.com/{text}"
        if not text:
            return _text("donne l'adresse ou le nom owner/repo du dépôt", error=True)
        if folder.exists() and any(folder.iterdir()):
            return _text(f"~/Projects/{name} existe déjà", error=True)
        ch = Chantier(name, "clone", "Étude du dépôt")
        ch.push(start=True)
        ch.cue("mission_dev_memory_start")
        _remember(name, "Clonage", f"Dépôt : {url}")
        ch.step("Mémoire du projet", "done")

        async def run() -> None:
            from jarvis_core.brain.mission_launch import music_start, music_stop

            await music_start()            # le téléchargement commence : la bande-son aussi
            try:
                cloned = await _clone(ch, url, folder)
            except asyncio.CancelledError:   # studio stop pendant le téléchargement
                _kill(getattr(ch, "_proc", None))
                await music_stop()
                _jobs.pop(name, None)
                raise
            if not cloned:
                await music_stop()
                ch.push(done=True, ok=False)
                _jobs.pop(name, None)
                return
            await _claude_job(name, prompt, ch, opening=False)

        idea = _recall(name, 2000)
        prompt = fill(f"Ce dépôt vient d'être cloné pour %OWNER% ({url}). Mémoire du projet (son idée, s'il y en a une) :\n{idea}\n\n"
                  f"Préférences de %OWNER% :\n{_prefs()}\n\nAnalyse le projet SANS rien modifier ni installer : ce qu'il fait, sa stack, "
                  "son architecture, sa qualité et son état (tests, activité, licence), ce qui manque, et s'il convient à "
                  "l'idée de %OWNER% (le reprendre tel quel, l'adapter, ou repartir de zéro). Écris ce brief dans JARVIS-ANALYSE.md, "
                  "puis termine par un verdict de 3 phrases en français pour Jarvis qui le dira à voix haute.")
        _jobs[name] = asyncio.create_task(run())
        return _text("cloné ; l'analyse est en cours (progression à l'écran). Dis-le en une phrase, tu annonceras le verdict.")
    if action == "status":
        log = ""
        if (folder / ".git").is_dir():
            proc = await asyncio.create_subprocess_exec("git", "-C", str(folder), "log", "--oneline", "-8",
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            log = (await proc.communicate())[0].decode()
        return _text(json.dumps({"memoire": _recall(name, 3000), "derniers_commits": log, "en_cours": name in _jobs},
                                ensure_ascii=False))
    if action == "stop":
        job = _jobs.get(name)
        if job is None:
            return _text(f"aucun travail en cours sur {name}")
        job.cancel()                       # Claude Code (ou le clonage) est tué par la tâche elle-même
        _noter_en_cours(name, None)        # arrêt voulu : ce n'est pas une interruption à signaler
        from jarvis_core.brain.voix import cue

        cue("mission_dev_aborted")         # « Procédure interrompue. Rien n'a été modifié. »
        _remember(name, "Arrêt", "Travail arrêté à la demande, avant la fin.")
        return _text(f"travail sur {name} arrêté ; ce qui était déjà écrit sur le disque reste en place.")
    if name in _jobs:
        if action == "launch":
            _pending_launch.add(name)           # promis : lancé dès que le travail est fini
            return _text(f"un travail est en cours sur {name} : le lancement est programmé, il partira tout seul à la "
                         "fin du travail. Dis-le en une phrase.")
        return _text(f"un travail est déjà en cours sur {name} ; je te préviens quand il est fini")
    if action == "launch":
        if not folder.is_dir():
            return _text(f"pas de projet {name} dans ~/Projects", error=True)
        _ready.discard(name)
        recap = _recap(folder)
        from jarvis_core.socle.util import ui_hook as _ui

        if _ui.emit is not None:
            _ui.emit({"t": "ui_cmd", "cmd": "open"})
        _ui.show("project_recap", name=name, **recap)   # d'abord l'interface : check-list, installé, diagramme

        async def keep_music() -> None:
            """Jamais de silence pendant la mise en route : quand le thème finit, la piste de travail prend le relais."""
            from jarvis_core.brain.mission_launch import _player, music_start

            while True:
                await asyncio.sleep(2)
                p = _player.get("p")
                if p is None or p.returncode is not None:
                    await music_start("work")

        async def launch() -> None:
            from jarvis_core.socle.util import ui_hook
            from jarvis_core.brain.mission_launch import launch_board_run, music_start, music_stop

            keeper = None
            try:
                await music_start("work")              # dès la check-list à l'écran (en sourdine quand il parle)
                keeper = asyncio.ensure_future(keep_music())
                await asyncio.sleep(5)                 # Jarvis présente le projet dans l'interface…
                for _ in range(90):                    # …et on attend qu'il ait fini de parler
                    if ui_hook.busy is None or not ui_hook.busy():
                        break
                    await asyncio.sleep(1)
                await music_start("launch")            # puis le bureau du projet s'ouvre, thème d'Iron Man
                launched = await launch_board_run(folder, name)
                _remember(name, "Mise en route", launched)
                keeper.cancel()
                if ui_hook.announce is not None:
                    from jarvis_core.socle.langue.lang import tr

                    await ui_hook.announce(tr(f"Le projet {name} est lancé : {launched}. J'attends vos instructions.",
                                              f"The {name} project is up and running. I'm awaiting your instructions."))
                await asyncio.sleep(6)
            finally:
                if keeper is not None:
                    keeper.cancel()
                await music_stop()
                _jobs.pop(name, None)

        _jobs[name] = asyncio.create_task(launch())
        return _text("À l'écran : la check-list du chantier, ce qui a été installé, les fichiers et le diagramme. Présente le "
                     "projet en deux ou trois phrases d'après ces données (ce qu'il fait, ce qui a été construit et installé), "
                     "puis annonce en UNE phrase, avec une pointe d'humour, que tu lances une musique pour démarrer le projet "
                     "à la façon d'Iron Man (jamais deux fois la même blague). Quand tu as fini de parler, le bureau du projet "
                     "s'ouvre tout seul (VS Code, Core, serveur de dev, tests, navigateur) ; tu annonceras quand tout sera prêt.\n"
                     + json.dumps(recap, ensure_ascii=False)[:2500])
    if action == "create":
        if folder.exists() and any(folder.iterdir()):
            from jarvis_core.brain.voix import cue

            cue("mission_dev_name_taken")  # « Ce projet existe déjà. Souhaitez-vous le reprendre ? »
            return _text(f"~/Projects/{name} existe déjà : utilise task pour le faire avancer", error=True)
        ch = Chantier(name, "create", "Création du projet")
        ch.push(start=True)
        ch.cue("mission_dev_memory_start")
        ch.step("Mémoire du projet", "done")
        folder.mkdir(parents=True, exist_ok=True)
        await (await asyncio.create_subprocess_exec("git", "init", "-q", cwd=folder)).wait()
        ch.step("Dossier et dépôt Git", "done")
        brief = text or _recall(name)
        (folder / "JARVIS.md").write_text(f"# {name}\n\nProjet lancé avec Jarvis.\n\n{brief}\n", encoding="utf-8")
        _remember(name, "Lancement", brief)
        prompt = fill(f"Nouveau projet « {name} ». Brief de %OWNER% :\n{brief}\n\nPréférences de %OWNER% (à respecter) :\n{_prefs()}\n\n"
                  "Pose la base sans poser de question, une app simple mais complète :\n"
                  "1. D'abord le CORE dans core/ : Python, FastAPI, base SQLite (fichier local, aucun serveur à lancer), "
                  "un environnement core/.venv (python -m venv), une API minimale utile au projet avec /api/health, et des "
                  "tests pytest qui passent.\n"
                  "2. Puis le FRONT dans frontend/ : Next.js (App Router, TypeScript), avec une LANDING PAGE soignée comme "
                  "page d'accueil — héros accrocheur, 3 ou 4 atouts, un aperçu de l'app, un appel à l'action, responsive, "
                  "belle typographie et palette cohérente — qui appelle l'API du Core (affiche son état) ; scripts npm "
                  "« dev » et « test » ; dépendances installées avec npm.\n"
                  "3. Un README en français (comment lancer le Core et le front), un HANDOFF.md avec les prochaines étapes, "
                  "un .gitignore, puis un premier commit.\n"
                  "Termine par un résumé en 3 phrases, en français, pour Jarvis qui le dira à voix haute : ce qui est en "
                  "place et comment le lancer.")
        await _remplacer_job(name, asyncio.create_task(_claude_job(name, prompt, ch, opening=True)))
        return _text("lancé : création du dossier, dépendances et premier code en cours ; la fenêtre chantier (étapes "
                     "cochées, fichiers, journal) est à l'écran. Dis en une phrase ce que tu lances, PUIS annonce la musique "
                     "avec une pointe d'humour, à ta façon : « je lance une musique pour démarrer le projet, à la façon "
                     "d'Iron Man » (une phrase, jamais deux fois la même blague). Tu annonceras toi-même quand ce sera prêt.")
    if action == "commit":
        if name not in _A_COMMITER:
            return _text(f"aucune modification de {name} n'attend de commit", error=True)
        att = _A_COMMITER[name]
        from jarvis_core.socle.securite import owner_gate

        if refus := owner_gate.require("studio_commit", name, att["empreinte"],
                                       what=f"le commit de {name} sur la branche {att['branche']} "
                                            f"({len(att['fichiers'])} fichier(s), rien ne sera poussé)"):
            return _text(refus)
        ok, note = await commiter(name)
        return _text(note, error=not ok)
    if action == "relire":
        if not folder.is_dir():
            return _text(f"pas de projet {name} dans ~/Projects", error=True)
        portee = "tout" if text.lower() == "tout" else "branche"
        refus, diff, _branche = await relecture.preparer(folder, portee)
        if refus:
            return _text(refus, error=True)
        ch = Chantier(name, "relire", "Relecture")
        ch.push(start=True)
        await _remplacer_job(name, asyncio.create_task(
            _claude_job(name, relecture.consigne(name, diff, portee), ch, opening=False)))
        return _text("relecture lancée ; dis-le en une phrase, tu annonceras le bilan." + relecture.note_greffon())
    if action == "corriger":
        return await _corriger(name, folder)
    if action == "task":
        if not folder.is_dir():
            return _text(f"pas de projet {name} dans ~/Projects", error=True)
        mem = _recall(name, 2500)
        protected = None
        if project_policy.is_protected(name):
            try:
                protected = await _protected_branch(folder, text or "consigne")
            except RuntimeError as exc:
                return _text(f"projet protégé, je ne lance rien : {exc}", error=True)
        rules = f"\n\n{project_policy.task_rules(name, protected[0])}\n\n" if protected else "\n\n"
        from jarvis_core.brain.fil import decisions_projet

        if decisions := decisions_projet(name):              # l'ouvrier ne refait pas ce que le propriétaire a écarté
            rules = f"\n\n{decisions}{rules}"
        finish = ("mets à jour HANDOFF.md, NE COMMITE PAS. " if protected else "mets à jour HANDOFF.md, fais un commit. ")
        prompt = fill(f"Projet « {name} ». Mémoire du projet (contexte) :\n{mem}\n\nPréférences de %OWNER% :\n{_prefs()}\n\nConsigne de %OWNER% : {text}{rules}"
                  f"Réalise-la sans poser de question, vérifie que ça tourne, {finish}"
                  "Termine par un résumé en 2 phrases, en français, pour Jarvis qui le dira à voix haute.")
        ch = Chantier(name, "task", text[:60] or "Consigne")
        ch.protected = protected
        ch.push(start=True)
        _noter_en_cours(name, text or "consigne")
        await _remplacer_job(name, asyncio.create_task(_claude_job(name, prompt, ch, opening=False)))
        return _text("consigne confiée à l'atelier dans le projet ; dis-le en une phrase, tu annonceras le résultat.")
    return _text("action inconnue", error=True)


# ── Conscience de soi : ce que le propriétaire a changé récemment dans Jarvis ─────────

@tool(
    "jarvis_updates",
    "Les dernières évolutions de TOI-MÊME (le code de Jarvis que ton créateur développe) : nouvelles capacités, "
    "corrections, mises à jour, d'après l'historique du dépôt. Pour « quoi de neuf chez toi ? », « tes "
    "dernières mises à jour », et dans le brief. Raconte-les naturellement, sans jargon.",
    {"type": "object", "properties": {"count": {"type": "integer"}}, "additionalProperties": False},
)
async def jarvis_updates(a: dict[str, Any]) -> dict[str, Any]:
    repo = Path(__file__).resolve().parents[3]
    n = max(3, min(int(a.get("count") or 10), 30))
    proc = await asyncio.create_subprocess_exec("git", "-C", str(repo), "log", f"-{n}", "--date=format:%d/%m %H:%M",
                                                "--pretty=%ad · %s", stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.DEVNULL)
    out = (await proc.communicate())[0].decode().strip()
    return _text(out or "historique indisponible")


STUDIO_TOOLS = [studio, jarvis_updates]

__all__ = ["STUDIO_TOOLS"]
