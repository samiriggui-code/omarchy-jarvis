"""L'orchestrateur : Jarvis mène un projet de développement avec deux sous-agents, un BACKEND et un FRONT.

Stratégie de samir (core/data/methode/equipe-trois-agents.md) :
  adopter  → Jarvis découpe le projet (cahier des charges, contrat d'API, lots) dans <projet>/.agents/coordination
             et prépare un dossier par sous-agent : <projet>/.agents/backend et .agents/front (worktrees du dépôt,
             ignorés par git en local) ;
  lancer   → les deux sous-agents (Claude Code) prennent chacun leur lot suivant, en parallèle ;
  à chaque livrable, Jarvis relance LUI-MÊME les contrôles (tests, typecheck, build), puis :
             intègre le lot dans le projet original, ou le renvoie à l'agent avec les erreurs (deux fois au plus), ou
             prévient samir que le lot est bloqué ; après une intégration, il vérifie le rendu du front sur le serveur
             de dev (qui tourne en permanence) et renvoie le front corriger une erreur Next.js/React ;
             il prévient samir à la voix et par notification, et note tout dans la mémoire du projet ;
  pousser  → vers GitHub, seulement avec l'accord de samir (vérifié par le Core, owner_gate) ;
  le déploiement sur le VPS reste l'outil `deploy`, lui aussi sous accord.

Aucun sous-agent ne pousse ni n'ouvre de PR : leurs branches sont visibles dans le dossier original sans push.
Projet protégé (304, IchiVol, GSMS, clients) : intégration sur une branche jarvis/<sujet>, jamais sur main.
"""
from __future__ import annotations

import asyncio
import json
import os
import shlex
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.config.foyer import fill
from jarvis_core.socle.moteur import orchestrateur_regles as R
from jarvis_core.socle.securite import project_policy
from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.moteur import claude_code
from jarvis_core.socle.moteur._claude import claude_bin, claude_env
from jarvis_core.socle.util._proc import _child, _run, _spawn, _text
from jarvis_core.modules.dev.sessions import studio_tools as studio

logger = __import__("logging").getLogger("jarvis.orchestrateur")
METHODE = Path(__file__).resolve().parents[4] / "data" / "methode" / "equipe-trois-agents.md"
MISSIONS = Path(__file__).resolve().parents[4] / "data" / "missions"     # briefs de samir : <projet>.md
_CONTROLE_S = float(os.environ.get("JARVIS_ORCHESTRATEUR_CONTROLE_S", "1500"))   # tests + build d'un lot, au plus
_DECOUPE_TOOLS = "Read Glob Grep Write Edit"


class Equipe:
    """Un projet mené par Jarvis : lots, avancement, sous-agents au travail. L'état survit dans coordination/etat.json."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.folder = studio.PROJECTS / name
        self.cible = "main"                       # branche d'intégration dans le dossier original
        self.sujet = ""
        self.taches: dict[str, list[dict[str, Any]]] = {}
        self.faits: set[str] = set()
        self.bloques: set[str] = set()
        self.essais: dict[str, int] = {}
        self.jobs: dict[str, asyncio.Task] = {}
        self.en_cours: dict[str, dict[str, Any]] = {}
        self.url_front = ""
        self.chromium = False
        self.actif = False                        # lancé et pas fini : repris tout seul après un redémarrage du Core
        self.a_reprendre: dict[str, str] = {}     # rôle → lot qui était en cours au dernier arrêt

    @property
    def coord(self) -> Path:
        return R.coordination(self.folder)

    def branche(self, role: str) -> str:
        return R.branche_agent(self.cible, role)

    def sauver(self) -> None:
        self.coord.mkdir(parents=True, exist_ok=True)
        (self.coord / "etat.json").write_text(json.dumps(
            {"cible": self.cible, "sujet": self.sujet, "faits": sorted(self.faits), "bloques": sorted(self.bloques),
             "essais": self.essais, "url_front": self.url_front, "actif": self.actif,
             "en_cours": {r: l["id"] for r, l in self.en_cours.items()}}, ensure_ascii=False, indent=1), encoding="utf-8")

    def charger(self) -> bool:
        try:
            e = json.loads((self.coord / "etat.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        self.cible, self.sujet = e.get("cible") or "main", e.get("sujet") or ""
        self.faits, self.bloques = set(e.get("faits") or []), set(e.get("bloques") or [])
        self.essais, self.url_front = dict(e.get("essais") or {}), e.get("url_front") or ""
        self.actif, self.a_reprendre = bool(e.get("actif")), dict(e.get("en_cours") or {})
        try:
            self.taches = R.lire_taches((self.coord / "TACHES.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.taches = {}
        return True


_equipes: dict[str, Equipe] = {}


def _equipe(name: str) -> Equipe | None:
    eq = _equipes.get(name)
    if eq is None:
        eq = Equipe(name)
        if not eq.charger():
            return None
        _equipes[name] = eq
    return eq


# ── Utilitaires ────────────────────────────────────────────────────────────

async def _git(cwd: Path, *args: str, timeout: float = 120) -> tuple[int, str]:
    return await _run("git", "-C", str(cwd), *args, timeout=timeout, limit=200_000)


async def _shell(cwd: Path, cmd: str, timeout: float = _CONTROLE_S) -> tuple[int, str]:
    """Contrôle d'un lot : jamais les secrets de Jarvis (claude_env), groupe de processus tué au délai."""
    proc = await asyncio.create_subprocess_shell(cmd, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                 stdin=asyncio.subprocess.DEVNULL, env=claude_env(), start_new_session=True)
    proc._jarvis_group = True
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        studio._kill(proc)
        return 124, f"délai de {int(timeout // 60)} min dépassé : {cmd[:80]}"
    return proc.returncode or 0, out.decode(errors="replace")


def _maintenant() -> str:
    return datetime.now().strftime("%d/%m %H:%M")


async def _journal(eq: Equipe, titre: str, texte: str, *, annoncer: bool = True, urgent: bool = False) -> None:
    """Mémoire du projet (Obsidian), journal de coordination, carte à l'écran, notification et voix."""
    studio._remember(eq.name, f"Orchestrateur · {titre}", texte)
    try:
        eq.coord.mkdir(parents=True, exist_ok=True)
        with (eq.coord / "JOURNAL.md").open("a", encoding="utf-8") as f:
            f.write(f"\n## {_maintenant()} — {titre}\n\n{texte.strip()}\n")
    except OSError:
        pass
    try:
        from jarvis_core.modules.corps.soi.presentation import topic

        topic(eq.name, "projet", f"{titre} : {texte.splitlines()[0][:160]}")
    except Exception:  # noqa: BLE001 — la carte à l'écran est un plus, jamais un blocage
        pass
    if annoncer:
        _spawn("notify-send", "-a", "Jarvis", *(["-u", "critical"] if urgent else []), f"{eq.name} · {titre}",
               texte.splitlines()[0][:300])
        from jarvis_core.socle.util import ui_hook

        if ui_hook.announce is not None:
            await ui_hook.announce(f"{eq.name} : {texte.splitlines()[0][:280]}")


async def _claude(eq: Equipe, role: str, cwd: Path, prompt: str, allowed: str, titre: str,
                  etapes: list[str]) -> tuple[bool, str]:
    """Un sous-agent Claude Code au travail dans `cwd`, suivi dans une fenêtre chantier. → (ok, résumé)."""
    from jarvis_core.brain.voix import cue

    cue("mission_dev_agent_start")         # « Délégation à l'agent de développement. »
    ch = studio.Chantier(eq.name, "task", titre)
    ch.id = f"orchestrateur-{eq.name}-{role}"
    ch.steps = [{"label": l, "state": "todo"} for l in etapes]
    ch.push(start=True)
    ch.step(etapes[0], "doing")
    # Le lanceur unique (étape 8c) ; un sous-agent ne pousse JAMAIS.
    proc = ch._proc = await claude_code.lancer_flux(claude_bin(), prompt, allowed, cwd, extra_env=studio._NO_PUSH_ENV)
    loop = asyncio.get_running_loop()
    expire = {"v": False}

    def _delai() -> None:
        expire["v"] = True
        ch.log.append(f"✗ arrêté au bout de {int(studio._TIMEOUT // 60)} min")
        studio._kill(proc)

    timer = loop.call_later(studio._TIMEOUT, _delai)
    result, model = "", ""
    try:
        assert proc.stdout
        async for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if ev.get("type") == "system" and ev.get("subtype") == "init":
                model = str(ev.get("model") or "")
            elif ev.get("type") == "assistant":
                for c in ev.get("message", {}).get("content", []):
                    if c.get("type") == "text" and c.get("text", "").strip():
                        ch.log.append("· " + c["text"].strip().splitlines()[0][:140])
                    elif c.get("type") == "tool_use":
                        i = c.get("input") or {}
                        if c.get("name") == "Bash":
                            ch.log.append("$ " + str(i.get("command", ""))[:140])
                            if "git commit" in str(i.get("command", "")) and len(etapes) > 2:
                                ch.step(etapes[-1], "doing")
                        elif c.get("name") in ("Write", "Edit"):
                            f = str(i.get("file_path", "")).replace(str(cwd) + "/", "")
                            if f and f not in ch.files:
                                ch.files.append(f)
            elif ev.get("type") == "result":
                result = str(ev.get("result") or "")
                studio._log_usage(eq.name, model, ev)
            ch.push()
        ok = (await proc.wait()) == 0 and not expire["v"]
    finally:
        timer.cancel()
        studio._kill(proc)
    for st in ch.steps:
        st["state"] = "done" if ok else ("fail" if st["state"] in ("doing", "retry") else st["state"])
    ch.log.append("✓ livré" if ok else "✗ interrompu")
    ch.push(done=True, ok=ok)
    return ok, result.strip()


# ── Adoption : découpe et dossiers des sous-agents ─────────────────────────

def _garde_fou(folder: Path) -> None:
    """Le crochet pre-commit qui refuse les fichiers sensibles (.env, clés…) : posé dans chaque dépôt où des agents
    commitent. Un échec ne bloque pas la mission (journal)."""
    try:
        from jarvis_core.modules.dev.projets import chemins_sensibles
        etat = chemins_sensibles.installer(folder)
        if etat not in ("posé", "déjà là"):
            logger.info("garde-fou des commits · %s : %s", folder.name, etat)
    except Exception:  # noqa: BLE001
        logger.debug("garde-fou des commits", exc_info=True)


async def _creer_projet(name: str, brief: str) -> str | None:
    """Projet neuf d'une mission : ~/Projects/<name>, dépôt git sur main, README = le brief, premier commit."""
    folder = studio.PROJECTS / name
    try:
        folder.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        return str(exc)
    (folder / "README.md").write_text(brief, encoding="utf-8")
    (folder / ".gitignore").write_text(".env\n.venv/\n__pycache__/\nnode_modules/\n", encoding="utf-8")
    for args in (("init", "-q", "-b", "main"), ("add", "README.md", ".gitignore"),
                 ("commit", "-q", "-m", f"Mission {name} : le brief de samir")):
        code, out = await _git(folder, *args)
        if code != 0:
            return f"git {args[0]} : {out.strip()[-160:]}"
    _garde_fou(folder)
    studio._remember(name, "Mission", brief[:4000])
    return None

async def _preparer(eq: Equipe, objectif: str) -> str | None:
    """Dossiers .agents/ (worktrees) et branche d'intégration. → message d'erreur, ou None si tout est prêt."""
    folder = eq.folder
    if not (folder / ".git").exists():
        return "ce n'est pas un dépôt git"
    code, out = await _git(folder, "status", "--porcelain", "--untracked-files=no")
    if code != 0 or out.strip():
        return "des modifications non commitées traînent dans le projet : je n'y touche pas"
    exclude = folder / ".git" / "info" / "exclude"
    if exclude.parent.is_dir():
        old = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        exclude.write_text(R.exclure_agents(old), encoding="utf-8")
    _garde_fou(folder)
    _, head = await _git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    eq.cible, eq.sujet = head.strip() or "main", objectif[:120]
    if project_policy.is_protected(eq.name):
        try:
            eq.cible, _ = await studio._protected_branch(folder, objectif or "equipe")   # jarvis/<sujet>, jamais main
        except RuntimeError as exc:
            return f"projet protégé : {exc}"
    for role in R.ROLES:
        wt, br = R.worktree(folder, role), eq.branche(role)
        if wt.exists():
            continue
        exists = (await _git(folder, "rev-parse", "--verify", "--quiet", br))[0] == 0
        args = ("worktree", "add", str(wt), br) if exists else ("worktree", "add", "-b", br, str(wt), eq.cible)
        code, out = await _git(folder, *args)
        if code != 0:
            return f"impossible de créer le dossier du {role} : {out.strip()[-160:]}"
    eq.coord.mkdir(parents=True, exist_ok=True)
    eq.sauver()
    return None


async def _decouper(eq: Equipe, objectif: str) -> None:
    from jarvis_core.socle.util import ui_hook

    try:
        mem = studio._recall(eq.name, 2500)
        prompt = fill(
            f"Tu prépares le travail d'une équipe de deux sous-agents (un BACKEND, un FRONT) sur le projet « {eq.name} », "
            f"pour Jarvis, qui sera l'orchestrateur. Lis d'abord la méthode, en entier : {METHODE}\n\n"
            f"Objectif de %OWNER% : {objectif or '(reprendre le projet là où il en est)'}\n\n"
            f"Mémoire du projet :\n{mem}\n\nPréférences de %OWNER% :\n{studio._prefs()}\n\n"
            "Lis le code existant (README, HANDOFF, structure, API, front), SANS rien modifier dans le projet. Écris "
            f"uniquement dans {R.AGENTS_DIR}/coordination/ :\n"
            "1. CDC.md : objectif, périmètre et hors périmètre, modèle de données, droits, écrans, critères d'acceptation ;\n"
            "2. CONTRAT.md : le contrat d'API unique (chemin, méthode, entrée, sortie, droits) que les deux agents suivront ;\n"
            "3. TACHES.json, exactement de cette forme : "
            '{"backend": [{"id": "B1", "titre": "...", "consigne": "...", "criteres": ["..."], "depend": []}], '
            '"front": [{"id": "F1", "titre": "...", "consigne": "...", "criteres": ["..."], "depend": ["B1"]}]}. '
            "Des lots petits et livrables seuls (un écran visible ou un groupe d'endpoints testés par lot). Les écrans "
            "visibles d'abord. Un lot front ne dépend d'un lot backend que si l'endpoint lui est indispensable ; sinon il "
            "travaille sur des données simulées qui respectent le contrat.\n"
            "Termine par un résumé de 3 phrases en français, pour Jarvis qui le dira à voix haute.")
        ok, resume = await _claude(eq, "decoupe", eq.folder, prompt, _DECOUPE_TOOLS, "Découpe du projet",
                                   ["Lecture du projet", "Cahier des charges", "Contrat d'API", "Lots"])
        try:
            eq.taches = R.lire_taches((eq.coord / "TACHES.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            await _journal(eq, "Découpe ratée", f"La découpe n'a pas produit de lots lisibles ({exc}). {resume[:400]}", urgent=True)
            return
        eq.sauver()
        n_b, n_f = len(eq.taches.get("backend", [])), len(eq.taches.get("front", []))
        plan = "\n".join(f"- {l['id']} · {l['titre']}" for role in R.ROLES for l in eq.taches.get(role, []))
        await _journal(eq, "Découpe", f"{n_b} lots backend et {n_f} lots front, intégrés sur {eq.cible}.\n{plan}\n\n{resume}",
                       annoncer=False)
        if ui_hook.prompt is not None:
            ui_hook.prompt(fill(
                f"[Consigne interne — ne la lis pas] La découpe de {eq.name} est prête : {n_b} lots backend, {n_f} lots front "
                f"(intégration sur la branche {eq.cible}). Résumé : {resume[:600]}\nPrésente le plan à %OWNER% en trois "
                f"phrases, puis demande-lui si tu lances les deux agents (à son oui : orchestrateur action lancer name {eq.name})."))
    except Exception as exc:  # noqa: BLE001 — une découpe ratée ne doit jamais bloquer Jarvis
        logger.exception("orchestrateur %s : découpe : %s", eq.name, exc)
        await _journal(eq, "Découpe interrompue", str(exc)[:300], urgent=True)
    finally:
        eq.jobs.pop("decoupe", None)


# ── Sous-agents : un lot, puis la revue de Jarvis ──────────────────────────

_REPRISE = ("\n\nREPRISE APRÈS UN REDÉMARRAGE : tu avais commencé ce lot quand Jarvis a redémarré. Regarde d'abord ce qui est "
            "déjà fait dans ce dossier (git status, git diff, git log) : garde ce qui est bon, ne repars PAS de zéro, termine.")


def _consigne(eq: Equipe, role: str, lot: dict[str, Any], correction: str | None, reprise: bool = False) -> str:
    autre = "front" if role == "backend" else "backend"
    regles = (f"Tu es le sous-agent {role.upper()} du projet « {eq.name} ». Jarvis est l'orchestrateur : il relit, teste et "
              f"intègre ton travail. Méthode : {METHODE}\nCahier des charges : ../coordination/CDC.md ; contrat d'API : "
              f"../coordination/CONTRAT.md (ne le change jamais ; s'il te manque quelque chose, écris-le dans "
              f"../coordination/QUESTIONS-{role.upper()}.md et prends le choix par défaut le plus raisonnable).\n"
              f"Règles : tu travailles SEULEMENT dans ce dossier, sur la partie {role} (jamais sur la partie {autre}). "
              f"Tu commites sur ta branche {eq.branche(role)}. Tu ne pousses JAMAIS, tu n'ouvres JAMAIS de PR. Avant de "
              "finir, tu lances toi-même les tests"
              + (" et le build (typecheck, build)" if role == "front" else " (pytest) et, s'il y en a, les migrations")
              + ", et tu corriges jusqu'à ce qu'ils passent. Mets à jour ../coordination/ETAT-" + role.upper() + ".md.\n\n")
    tache = (f"Lot {lot['id']} · {lot['titre']}\n{lot['consigne']}\nCritères d'acceptation :\n"
             + "\n".join(f"- {c}" for c in lot["criteres"]))
    corr = (f"\n\nCORRECTION DEMANDÉE PAR JARVIS (ton livrable précédent n'est pas accepté) :\n{correction}\n"
            "Corrige, relance les contrôles, commite.") if correction else ""
    return fill(regles + tache + corr + (_REPRISE if reprise else "")
                + "\n\nTermine par un résumé de 2 phrases en français, pour Jarvis.")


def _demarrer(eq: Equipe, role: str, correction: str | None = None, lot: dict[str, Any] | None = None,
              reprise: bool = False) -> bool:
    if role in eq.jobs or (studio._limited_until > __import__("time").time()):
        return False
    lot = lot or (eq.en_cours.get(role) if correction else None) or R.prochain_lot(eq.taches, role, eq.faits, eq.bloques)
    if lot is None:
        return False
    eq.en_cours[role] = lot
    eq.sauver()                                    # le lot en cours est sur disque : un redémarrage sait où reprendre
    eq.jobs[role] = asyncio.create_task(_cycle(eq, role, lot, correction, reprise))
    return True


async def reprendre_apres_redemarrage() -> list[str]:
    """Au démarrage du Core : chaque projet lancé et pas fini repart tout seul, chaque agent sur le lot qu'il faisait
    (avec son travail non commité gardé), les lots déjà intégrés d'après git n'étant jamais refaits."""
    repris: list[str] = []
    if not studio.PROJECTS.is_dir():
        return repris
    for d in sorted(studio.PROJECTS.iterdir()):
        if not (R.coordination(d) / "etat.json").is_file():
            continue
        eq = _equipe(d.name)
        if eq is None or not eq.actif or not eq.taches or eq.jobs:
            continue
        await _reconcilier(eq)
        if R.termine(eq.taches, eq.faits):
            eq.actif = False
            eq.sauver()
            continue
        partis = []
        for role in R.ROLES:
            lid = eq.a_reprendre.get(role)
            lot = next((l for l in eq.taches.get(role, []) if l["id"] == lid), None) if lid else None
            if lot is not None and lid not in eq.faits and lid not in eq.bloques:
                ok = _demarrer(eq, role, lot=lot, reprise=True)
            else:
                ok = _demarrer(eq, role)
            if ok:
                partis.append(f"{role} sur {eq.en_cours[role]['id']}")
        eq.a_reprendre = {}
        if partis:
            repris.append(eq.name)
            await _journal(eq, "Reprise après redémarrage", "Je reprends où on en était : " + ", ".join(partis) + ".",
                           annoncer=False)
    return repris


async def _cycle(eq: Equipe, role: str, lot: dict[str, Any], correction: str | None, reprise: bool = False) -> None:
    try:
        wt = R.worktree(eq.folder, role)
        code, out = await _git(wt, "merge", "--no-edit", "-q", eq.cible)      # l'agent part de la dernière intégration
        if code != 0:
            await _git(wt, "merge", "--abort")
        _, resume = await _claude(eq, role, wt, _consigne(eq, role, lot, correction, reprise), studio._ALLOWED,
                                  f"{role} · {lot['id']} {lot['titre'][:40]}", ["Lecture du lot", "Code", "Contrôles", "Commit"])
        _liberer(eq, role)                       # l'agent a fini : la revue peut le relancer (correction, lot suivant)
        await _revue(eq, role, lot, resume)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("orchestrateur %s/%s : %s", eq.name, role, exc)
        await _journal(eq, f"{lot['id']} interrompu", f"Le travail du {role} sur {lot['id']} s'est interrompu : {str(exc)[:200]}",
                       urgent=True)
    finally:
        _liberer(eq, role)


def _liberer(eq: Equipe, role: str) -> None:
    """Retire la tâche en cours du rôle, mais jamais celle qu'une revue vient de relancer."""
    if eq.jobs.get(role) is asyncio.current_task():
        del eq.jobs[role]


async def _revue(eq: Equipe, role: str, lot: dict[str, Any], resume: str) -> None:
    """Jarvis contrôle le livrable lui-même, puis décide : intégrer, renvoyer à l'agent, ou prévenir samir."""
    wt, br = R.worktree(eq.folder, role), eq.branche(role)
    _, n = await _git(eq.folder, "rev-list", "--count", f"{eq.cible}..{br}")
    commits = int(n.strip() or 0) if n.strip().isdigit() else 0
    sorties, ok_ctrl = [], True
    for d, cmd in R.controles(wt, role):
        code, out = await _shell(d, cmd)
        sorties.append(f"$ {cmd.split('; ')[-1]}\n{R.resume_sortie(out)}")
        ok_ctrl &= code == 0
    ctrl = "contrôles verts" if ok_ctrl and sorties else ("aucun contrôle trouvé" if not sorties else "contrôles en échec")
    essais = eq.essais.get(lot["id"], 0)
    if commits == 0 and ok_ctrl and lot["id"] in await _deja_integres(eq):
        # Rien à refaire : le lot était déjà sur la cible (l'agent a eu raison de ne rien commiter).
        eq.faits.add(lot["id"])
        eq.bloques.discard(lot["id"])
        eq.en_cours.pop(role, None)
        eq.sauver()
        await _journal(eq, f"{lot['id']} déjà intégré", f"Le lot {lot['id']} était déjà intégré sur {eq.cible} ({ctrl}) : "
                                                       "rien à refaire, je passe au suivant.", annoncer=False)
        _demarrer(eq, role)
        return
    dec = R.decision(commits=commits, controles_ok=ok_ctrl, essais=essais)
    if dec == "integrer":
        integre, detail = await _integrer(eq, role, lot)
        if not integre:
            dec = R.decision(commits=0, controles_ok=False, essais=essais)
            sorties.append(detail)
    if dec == "integrer":
        eq.faits.add(lot["id"])
        eq.en_cours.pop(role, None)
        eq.sauver()
        await _journal(eq, f"{lot['id']} intégré", f"Lot {lot['id']} du {role} intégré sur {eq.cible} ({commits} commit(s), {ctrl}). "
                                                  f"Branche {br}. {resume[:300]}")
        rendu = await _verifier_front(eq)
        if rendu:
            await _journal(eq, "Front en erreur", f"Après l'intégration de {lot['id']}, la page du front montre : {rendu}. "
                                                   "Je le renvoie au front.")
            correctif = {**lot, "id": f"{lot['id']}-rendu", "titre": f"Corriger le rendu après {lot['id']}", "depend": [],
                         "consigne": f"La page du serveur de dev affiche : {rendu}. Trouve la cause et corrige-la.",
                         "criteres": ["La page s'affiche sans erreur Next.js ni React"]}
            if not _demarrer(eq, "front", correction=rendu, lot=correctif):
                # Le front est déjà au travail : la page sera revérifiée à l'intégration de son lot, rien n'est écrasé.
                await _journal(eq, "Rendu à revoir", "Le front est occupé : je revérifierai la page à son prochain livrable.",
                               annoncer=False)
        if R.termine(eq.taches, eq.faits):
            eq.actif = False
            eq.sauver()
            await _journal(eq, "Tous les lots intégrés", f"Tout est intégré sur {eq.cible}. Je peux pousser sur GitHub si tu "
                                                         "es d'accord (« orchestrateur pousser »).", urgent=True)
        for r in R.ROLES:                          # un lot intégré peut débloquer l'autre agent
            _demarrer(eq, r)
        return
    detail = "\n\n".join(sorties) or ("aucun commit sur la branche" if commits == 0 else "")
    if dec == "corriger":
        eq.essais[lot["id"]] = essais + 1
        eq.sauver()
        await _journal(eq, f"{lot['id']} renvoyé", f"Je renvoie le lot {lot['id']} au {role} (essai {essais + 1} sur "
                                                  f"{R.MAX_ESSAIS}) : {ctrl if commits else 'rien de commité'}.", annoncer=True)
        _demarrer(eq, role, correction=(detail or "Aucun commit : termine le lot et commite-le.")[:4000], lot=lot)
        return
    eq.bloques.add(lot["id"])
    eq.en_cours.pop(role, None)
    eq.sauver()
    await _journal(eq, f"{lot['id']} bloqué", f"Le lot {lot['id']} du {role} reste en échec après {R.MAX_ESSAIS} renvois : "
                                             f"j'ai besoin de ton avis. Dernières erreurs :\n{detail[-1500:]}", urgent=True)
    _demarrer(eq, role)


async def _integrer(eq: Equipe, role: str, lot: dict[str, Any]) -> tuple[bool, str]:
    """Merge du lot dans le dossier original (branche d'intégration), jamais de push. → (fait, détail)."""
    folder, br = eq.folder, eq.branche(role)
    _, head = await _git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    if head.strip() != eq.cible:
        return False, f"le projet original n'est plus sur {eq.cible} ({head.strip()}) : je n'intègre rien"
    code, out = await _git(folder, "status", "--porcelain", "--untracked-files=no")
    if out.strip():
        return False, "des modifications non commitées traînent dans le projet original : je n'intègre rien"
    if project_policy.is_protected(eq.name):
        _, diff = await _git(folder, "diff", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", f"{eq.cible}...{br}")
        rep = project_policy.check_diff(eq.name, diff)
        if not rep.ok:
            return False, "touche à ce qui est protégé : " + "; ".join(rep.blockers[:3])
    code, out = await _git(folder, "merge", "--no-ff", "-m",
                           f"Orchestrateur : intègre {lot['id']} ({role}) — {lot['titre'][:60]}", br)
    if code != 0:
        await _git(folder, "merge", "--abort")
        return False, f"conflit à l'intégration : intègre d'abord {eq.cible} dans ta branche et résous-le.\n{out[-800:]}"
    return True, ""


async def _deja_integres(eq: Equipe) -> set[str]:
    """Lots DÉJÀ intégrés sur la cible d'après l'historique git (commit « Orchestrateur : intègre <id> (<rôle>) — <titre> »),
    même id ET même titre. L'état en mémoire peut se perdre (redécoupe, redémarrage) ; git, lui, ne ment pas — sans ça un
    lot fini était renvoyé, l'agent ne trouvait rien à faire, et « rien de commité » le faisait passer pour bloqué."""
    import re

    _, out = await _git(eq.folder, "log", eq.cible, "--format=%s", "-n", "500")
    titres: dict[str, set[str]] = {}
    for line in out.splitlines():
        m = re.match(r"Orchestrateur : intègre (\S+) \((?:backend|front)\) — (.+)$", line.strip())
        if m:
            titres.setdefault(m.group(1), set()).add(m.group(2).strip())
    def meme(titre: str, vus: set[str]) -> bool:          # le commit garde 60 caractères du titre (parfois tout)
        t = titre.strip()
        return bool(t) and any(v[:60] == t[:60] for v in vus)

    return {l["id"] for role in R.ROLES for l in eq.taches.get(role, [])
            if meme(str(l.get("titre") or ""), titres.get(l["id"], set()))}


async def _reconcilier(eq: Equipe) -> list[str]:
    """Ajoute aux lots faits ceux que git montre déjà intégrés (et les retire des bloqués). → ids rattrapés."""
    rattrapes = sorted((await _deja_integres(eq)) - eq.faits)
    if rattrapes:
        eq.faits |= set(rattrapes)
        eq.bloques -= set(rattrapes)
        eq.sauver()
    return rattrapes


# ── Serveur de dev et rendu du front ───────────────────────────────────────

def _page(url: str) -> tuple[int | None, str]:
    from urllib import request

    try:
        with request.urlopen(url, timeout=45) as r:                 # Next compile la page au premier appel
            return r.status, r.read(400_000).decode(errors="replace")
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", None)
        body = ""
        try:
            body = exc.read(400_000).decode(errors="replace")      # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
        return code, body


async def _verifier_front(eq: Equipe) -> str | None:
    """Le serveur de dev du front tourne en permanence depuis le projet original ; Jarvis le démarre s'il le faut,
    montre la page dans Chromium sur un bureau, et renvoie ce qui cloche (None si la page est saine)."""
    from jarvis_core.brain.mission_launch import CDP_PORT, SHOW_PROFILE, _PORTS, _answers, _front, _unit

    front = _front(eq.folder)
    if front is None:
        return None
    from jarvis_core.brain import devservers

    if devservers.enabled():
        # Un seul serveur par projet : réutilisé s'il tourne déjà (même lancé à la main), sinon démarré sur un port libre.
        res = await devservers.ensure(eq.folder, eq.name, "front")
        if not res["ok"]:
            return "le serveur de dev ne démarre pas : " + res["detail"]
        eq.url_front = res["url"]
        eq.sauver()
    elif not (eq.url_front and await asyncio.to_thread(_answers, eq.url_front)):
        before = {p for p in _PORTS if await asyncio.to_thread(_answers, f"http://localhost:{p}")}
        await _unit(eq.name, "dev", front[0], front[1])
        eq.url_front = ""
        for _ in range(90):
            await asyncio.sleep(2)
            up = [p for p in _PORTS if p not in before and await asyncio.to_thread(_answers, f"http://localhost:{p}")]
            if up:
                eq.url_front = f"http://localhost:{up[0]}"
                break
        eq.sauver()
        if not eq.url_front:
            return "le serveur de dev ne démarre pas"
    if not eq.chromium:
        SHOW_PROFILE.mkdir(parents=True, exist_ok=True)
        _spawn("chromium", f"--user-data-dir={SHOW_PROFILE}", f"--remote-debugging-port={CDP_PORT}",
               "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check",
               "--new-window", eq.url_front)
        eq.chromium = True
    statut, html = await asyncio.to_thread(_page, eq.url_front)
    return R.erreur_front(statut, html)


# ── L'outil ────────────────────────────────────────────────────────────────

def _etat(eq: Equipe) -> dict[str, Any]:
    lots = []
    for role in R.ROLES:
        for l in eq.taches.get(role, []):
            st = ("intégré" if l["id"] in eq.faits else "bloqué" if l["id"] in eq.bloques else
                  "en cours" if eq.en_cours.get(role, {}).get("id") == l["id"] and role in eq.jobs else "à faire")
            lots.append({"role": role, "id": l["id"], "titre": l["titre"], "etat": st, "essais": eq.essais.get(l["id"], 0)})
    journal = ""
    try:
        journal = (eq.coord / "JOURNAL.md").read_text(encoding="utf-8")[-1500:]
    except OSError:
        pass
    return {"projet": eq.name, "integration": eq.cible, "agents_au_travail": sorted(eq.jobs), "lots": lots,
            "front": eq.url_front, "journal": journal}


@tool(
    "orchestrateur",
    fill(
        "Jarvis ORCHESTRATEUR d'un projet de développement, selon la méthode de %OWNER% : deux sous-agents Claude Code (un "
        "BACKEND, un FRONT), chacun dans son dossier (<projet>/.agents/backend et /front), et toi qui découpes, contrôles, "
        "intègres et préviens. action : "
        "adopter = prendre en charge le projet `name` de ~/Projects (`text` = l'objectif) : prépare les dossiers des agents, "
        "puis découpe ; une MISSION écrite par %OWNER% (core/data/missions/<name>.md, par exemple satellite-salon = le "
        "Raspberry Pi du salon, extension de Jarvis et passerelle des sessions Claude) crée le projet s'il n'existe pas et "
        "sert d'objectif ; la découpe écrit le cahier des charges, le contrat d'API et les lots ; tu présenteras le plan et "
        "demanderas si tu lances ; "
        "lancer = les deux sous-agents prennent leur lot suivant, en parallèle ; à chaque livrable tu relances toi-même les "
        "tests et le build, tu intègres le lot ou tu le renvoies à l'agent, tu vérifies le rendu du front et tu préviens "
        "%OWNER% (voix + notification), tout est noté dans la mémoire du projet ; "
        "etat = où en sont les lots et les agents ; "
        "pousser = envoyer la branche d'intégration sur GitHub (accord de %OWNER% obligatoire, vérifié par le Core) ; "
        "stop = arrêter les sous-agents du projet. Le déploiement sur le VPS passe par l'outil deploy, avec son accord."),
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["adopter", "lancer", "etat", "pousser", "stop"]},
                                      "name": {"type": "string"}, "text": {"type": "string"}},
     "required": ["action", "name"], "additionalProperties": False},
)
async def orchestrateur(a: dict[str, Any]) -> dict[str, Any]:
    action = a["action"]
    if _child() and action not in ("etat",):
        return _text("c'est un enfant qui parle : ça attendra papa ou maman.", error=True)
    name = studio._slug(str(a.get("name") or ""))
    text = str(a.get("text") or "").strip()
    if action == "adopter":
        mission = MISSIONS / f"{name}.md"
        if mission.is_file():                       # mission écrite par samir : son brief fait foi
            brief = mission.read_text(encoding="utf-8")
            text = (f"{text}\n\n" if text else "") + brief
            if not (studio.PROJECTS / name).is_dir() and (err := await _creer_projet(name, brief)) is not None:
                return _text(f"je ne crée pas {name} : {err}", error=True)
        if not (studio.PROJECTS / name).is_dir():
            return _text(f"pas de projet {name} dans ~/Projects", error=True)
        eq = _equipes.get(name) or Equipe(name)
        if eq.jobs:
            return _text(f"{name} est déjà en cours : {', '.join(sorted(eq.jobs))} au travail", error=True)
        if (err := await _preparer(eq, text)) is not None:
            return _text(f"je ne prends pas {name} en charge : {err}", error=True)
        _equipes[name] = eq
        await _journal(eq, "Prise en charge", f"Objectif : {text or 'reprendre le projet'}. Intégration sur {eq.cible} ; "
                                              f"agents dans {R.AGENTS_DIR}/backend et {R.AGENTS_DIR}/front.", annoncer=False)
        eq.jobs["decoupe"] = asyncio.create_task(_decouper(eq, text))
        return _text(f"pris en charge : dossiers des agents prêts, intégration sur {eq.cible}. Je découpe le projet (fenêtre à "
                     "l'écran) ; dis-le en une phrase, tu présenteras le plan quand il sera prêt.")
    eq = _equipe(name)
    if eq is None:
        return _text(f"{name} n'est pas encore pris en charge : action adopter d'abord", error=True)
    if action == "etat":
        return _text(json.dumps(_etat(eq), ensure_ascii=False)[:6000])
    if action == "stop":
        for job in list(eq.jobs.values()):
            job.cancel()
        eq.jobs.clear()
        eq.actif = False                          # arrêt voulu : pas de reprise automatique au redémarrage
        eq.en_cours.clear()
        eq.sauver()
        await _journal(eq, "Arrêt", "Sous-agents arrêtés à la demande ; ce qui était commité reste sur leurs branches.",
                       annoncer=False)
        return _text(f"sous-agents de {name} arrêtés")
    if action == "lancer":
        if not eq.taches:
            return _text("pas encore de lots : la découpe n'est pas finie", error=True)
        if rattrapes := await _reconcilier(eq):
            await _journal(eq, "Déjà intégrés", f"D'après git, {', '.join(rattrapes)} sont déjà intégrés sur {eq.cible} : je ne "
                                                 "les relance pas.", annoncer=False)
        eq.actif = True
        eq.sauver()
        partis = [r for r in R.ROLES if _demarrer(eq, r)]
        if not partis:
            return _text(json.dumps({"rien_a_lancer": True, **_etat(eq)}, ensure_ascii=False)[:3000])
        await _journal(eq, "Lancement", "Au travail : " + ", ".join(f"{r} sur {eq.en_cours[r]['id']}" for r in partis),
                       annoncer=False)
        return _text("au travail : " + ", ".join(f"{r} sur {eq.en_cours[r]['id']} ({eq.en_cours[r]['titre']})" for r in partis)
                     + ". Dis-le en une phrase ; tu annonceras chaque livrable.")
    if action == "pousser":
        folder = eq.folder
        if (await _git(folder, "fetch", "-q", "origin"))[0] != 0:
            return _text("GitHub injoignable : rien n'est poussé", error=True)
        _, ahead = await _git(folder, "rev-list", "--count", f"origin/{eq.cible}..{eq.cible}")
        _, head = await _git(folder, "rev-parse", "--short", eq.cible)
        n = ahead.strip() if ahead.strip().isdigit() else "?"
        if n == "0":
            return _text(f"rien à pousser : GitHub a déjà tout {eq.cible}")
        from jarvis_core.brain.voix import cue

        if refus := owner_gate.require("orchestrateur_pousser", name, eq.cible, head.strip(),
                                       what=f"l'envoi de {n} commit(s) de {name} sur GitHub (branche {eq.cible})"):
            cue("mission_dev_permission_push")   # « Je m'apprête à pousser sur le dépôt distant. Confirmez-vous ? »
            return _text(refus)
        code, out = await _run("git", "-C", str(folder), "push", "origin", eq.cible, timeout=120)
        if code != 0:
            return _text("le push a échoué : " + out.strip()[-200:], error=True)
        await _journal(eq, "Poussé sur GitHub", f"{n} commit(s) de {eq.cible} envoyés sur GitHub (tête {head.strip()}).",
                       annoncer=False)
        return _text(f"poussé : {n} commit(s) de {eq.cible} sur GitHub")
    return _text("action inconnue", error=True)


ORCHESTRATEUR_TOOLS = [orchestrateur]

__all__ = ["ORCHESTRATEUR_TOOLS"]
