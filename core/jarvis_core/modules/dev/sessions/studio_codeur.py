"""Codeur de l'atelier : Claude Code en principal, Grok puis Mistral en relève (socle/moteur/releve.py).

Le codeur de relève n'a que quatre outils. Ses commandes tournent dans un bac à sable (bwrap) : il n'y voit et n'y écrit
que le dossier du projet, sans les clés de Jarvis, sans le dossier personnel. Sans bwrap, aucune commande ne part.

``JARVIS_STUDIO_CODEUR`` = ``auto`` (défaut) | ``claude`` | ``grok``.
En ``auto`` : Grok si la clé xAI est là et que Claude Code est en pause de limite
(ou sans clé Anthropic ni session Claude.ai) ; sinon Claude Code.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from jarvis_core.socle.moteur import moteur as M
from jarvis_core.socle.moteur import releve

logger = __import__("logging").getLogger("jarvis.studio.codeur")

_OUTILS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Lit un fichier du projet (chemin relatif au dossier du projet).",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Écrit ou crée un fichier du projet (chemin relatif). Contenu complet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "Liste les fichiers d'un sous-dossier du projet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Vide = racine du projet."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Exécute une commande shell dans le projet (npm, git, python…), enfermée dans le projet : ni sudo, ni docker, ni push.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
                "additionalProperties": False,
            },
        },
    },
]


def releve_disponible() -> bool:
    return bool(releve.fournisseurs())


def panne_claude(resultat: str) -> bool:
    """Claude Code s'est arrêté faute de crédit ou de clé (et pas sur une erreur du projet)."""
    return bool(M.motif_indisponible(resultat))


def _bac(racine: Path, protege: bool) -> list[str]:
    """La commande bwrap : le projet seul en écriture, le système en lecture, aucun secret dans l'environnement."""
    maison = str(Path.home())
    mise = f"{maison}/.local/share/mise"
    outils = [str(Path(p).parent) for n in ("node", "bun", "uv", "go", "cargo") if (p := shutil.which(n))]
    cmd = ["bwrap", "--unshare-all", "--share-net", "--die-with-parent", "--new-session", "--clearenv",
           "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
           "--symlink", "usr/lib", "/lib64", "--ro-bind", "/etc", "/etc",
           "--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home", "--dir", maison,
           "--ro-bind-try", mise, mise, "--bind", str(racine), str(racine)]
    git = racine / ".git"
    if protege and git.exists():                      # projet protégé : ni commit ni push sans l'accord de samir
        cmd += ["--ro-bind", str(git), str(git)]
    else:                                             # ce que git exécuterait plus tard HORS du bac
        for nom in ("hooks", "config"):
            if (git / nom).exists():
                cmd += ["--ro-bind", str(git / nom), str(git / nom)]
    env = {"HOME": maison, "PATH": ":".join(dict.fromkeys([*outils, "/usr/bin"])), "LANG": "C.UTF-8", "CI": "1",
           "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "Jarvis", "GIT_AUTHOR_EMAIL": "jarvis@localhost",
           "GIT_COMMITTER_NAME": "Jarvis", "GIT_COMMITTER_EMAIL": "jarvis@localhost"}
    for k, v in env.items():
        cmd += ["--setenv", k, v]
    return [*cmd, "--chdir", str(racine)]


def claude_code_joignable() -> bool:
    """Claude Code peut-il coder : sur la clé d'API, sinon sur le compte Claude.ai du poste (`_claude.cle_ou_compte`)."""
    if (Path.home() / ".claude/.credentials.json").is_file():
        return True
    cle = M.cle_anthropic()
    if not cle:
        return False
    from jarvis_core.socle.moteur._claude import _cle_refusee

    return not _cle_refusee(cle)


def codeur_voulu() -> str:
    """``claude`` | ``grok`` selon le réglage et l'état (limite Claude, clé xAI)."""
    voulu = (os.environ.get("JARVIS_STUDIO_CODEUR") or "auto").strip().lower()
    if voulu not in ("auto", "claude", "grok"):
        voulu = "auto"
    if voulu == "claude":
        return "claude"
    if voulu == "grok":
        return "grok" if releve_disponible() else "claude"
    # auto : Grok dès que Claude Code ne peut pas coder (limite, clé refusée, pause atelier)
    # ou que le cerveau principal est déjà Grok (bascule « tout sur Grok »)
    if not releve_disponible():
        return "claude"
    if (os.environ.get("JARVIS_MOTEUR") or "").strip().lower() == "grok":
        return "grok"
    from jarvis_core.modules.dev.sessions import studio_tools as st

    if st._limited_until > time.time():
        return "grok"
    try:
        from jarvis_core.brain import limite_usage as lim

        a = lim.jusqu_a()
        if a and a > time.time():
            return "grok"
    except Exception:  # noqa: BLE001
        pass
    if not claude_code_joignable():
        return "grok"
    return "claude"


def _sous(racine: Path, relatif: str) -> Path:
    """Chemin dans le projet uniquement (refuse ``..`` et les chemins hors racine)."""
    brut = (relatif or ".").strip() or "."
    cible = (racine / brut).resolve()
    racine_r = racine.resolve()
    if cible != racine_r and racine_r not in cible.parents:
        raise ValueError(f"chemin hors projet : {relatif}")
    return cible


def _exec_outil(racine: Path, nom: str, args: dict[str, Any], *, lecture_seule: bool, protege: bool = False) -> str:
    try:
        if nom == "read_file":
            p = _sous(racine, str(args.get("path") or ""))
            if not p.is_file():
                return f"erreur : fichier absent ({args.get('path')})"
            data = p.read_text(encoding="utf-8", errors="replace")
            return data[:80_000] if len(data) > 80_000 else data
        if nom == "list_dir":
            p = _sous(racine, str(args.get("path") or "."))
            if not p.is_dir():
                return f"erreur : dossier absent ({args.get('path')})"
            noms = sorted(x.name + ("/" if x.is_dir() else "") for x in p.iterdir())
            return "\n".join(noms[:400]) or "(vide)"
        if nom == "write_file":
            if lecture_seule:
                return "erreur : lecture seule — écris seulement JARVIS-ANALYSE.md"
            p = _sous(racine, str(args.get("path") or ""))
            if ".git" in p.relative_to(racine.resolve()).parts:
                return "erreur : le dossier .git ne s'écrit pas à la main"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(args.get("content") or ""), encoding="utf-8")
            return f"écrit {args.get('path')} ({len(str(args.get('content') or ''))} car.)"
        if nom == "run_command":
            if lecture_seule:
                return "erreur : lecture seule — aucune commande"
            cmd = str(args.get("command") or "").strip()
            if not cmd:
                return "erreur : commande vide"
            if shutil.which("bwrap") is None:
                return "erreur : bac à sable absent (bwrap), aucune commande possible"
            try:
                proc = subprocess.run([*_bac(racine.resolve(), protege), "bash", "-c", cmd], capture_output=True,
                                      text=True, errors="replace", timeout=600, stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                return "erreur : délai dépassé (600 s)"
            out = ((proc.stdout or "") + (proc.stderr or "")).strip()
            return f"code={proc.returncode}\n{out[:8000] or '(vide)'}"
        return f"erreur : outil inconnu {nom}"
    except Exception as exc:  # noqa: BLE001
        return f"erreur : {type(exc).__name__}: {exc}"


async def releve_job_run(
    name: str,
    prompt: str,
    ch: Any,
    *,
    folder: Path,
    lecture_seule: bool,
    protege: bool = False,
) -> tuple[bool, str]:
    """Grok code, puis Mistral s'il tombe en route (les fichiers déjà écrits restent). Rend (ok, résumé)."""
    result = "aucune relève configurée (clé xAI ou Mistral)"
    demande = prompt
    for f in releve.fournisseurs():
        ok, result = await _coder(f, name, demande, ch, folder=folder, lecture_seule=lecture_seule, protege=protege)
        if ok:
            return True, result
        demande = prompt + "\n\nUn autre codeur a commencé puis s'est arrêté : regarde d'abord ce qui existe, et termine."
    return False, result


async def _coder(
    f: releve.Fournisseur,
    name: str,
    prompt: str,
    ch: Any,
    *,
    folder: Path,
    lecture_seule: bool,
    protege: bool,
    tours: int | None = None,
) -> tuple[bool, str]:
    """Fait coder ``f`` dans ``folder``. Met à jour ``ch``. Rend (ok, résumé)."""
    from jarvis_core.socle.util import ui_hook

    max_tours = tours or 40
    systeme = (
        "Tu es le codeur de l'atelier Jarvis. Tu travailles UNIQUEMENT dans le dossier projet fourni. "
        "Utilise les outils read_file, write_file, list_dir, run_command. "
        "Pose un projet propre (dépendances, code, README, HANDOFF.md, commit git local si autorisé). "
        "Réponds en français dans le résumé final. Pas de secrets, pas de push distant, pas de sudo."
    )
    if lecture_seule:
        systeme += (
            " MODE LECTURE SEULE : analyse seulement ; "
            "le seul fichier autorisé à écrire est JARVIS-ANALYSE.md."
        )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": systeme},
        {"role": "user", "content": prompt},
    ]
    ch.log.append(f"· codeur {f.nom} ({f.modele})")
    ch.push()
    if ui_hook.announce is not None:
        from jarvis_core.socle.langue.lang import english, tr

        msg = (
            f"Claude Code is unavailable: {f.nom.capitalize()} is taking over coding on {name}."
            if english()
            else f"Claude Code est indisponible : {f.nom.capitalize()} prend le code sur {name}."
        )
        await ui_hook.announce(tr(msg, msg))

    texte_final = ""
    tour_fait = 0
    for tour in range(max_tours):
        tour_fait = tour + 1
        try:
            message = await asyncio.to_thread(
                f.message, messages, _OUTILS, 180.0
            )
        except M.MoteurIndisponible as exc:
            ch.log.append(f"✗ {f.nom} indisponible : {exc}")
            return False, str(exc)
        messages.append({
            "role": "assistant",
            "content": message.get("content"),
            "tool_calls": message.get("tool_calls"),
        })
        appels = message.get("tool_calls") or []
        if not appels:
            texte_final = str(message.get("content") or "").strip()
            break
        for appel in appels:
            fn = (appel.get("function") or {}) if isinstance(appel, dict) else {}
            nom = str(fn.get("name") or "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            if not isinstance(args, dict):
                args = {}
            # Clone : seul JARVIS-ANALYSE.md peut être écrit
            if nom == "write_file" and lecture_seule:
                if Path(str(args.get("path") or "")).name == "JARVIS-ANALYSE.md":
                    resultat = await asyncio.to_thread(
                        _exec_outil, folder, nom, args, lecture_seule=False
                    )
                else:
                    resultat = "erreur : lecture seule — seul JARVIS-ANALYSE.md est autorisé"
            else:
                resultat = await asyncio.to_thread(
                    _exec_outil, folder, nom, args, lecture_seule=lecture_seule, protege=protege
                )
            if nom == "write_file" and not resultat.startswith("erreur"):
                fichier = str(args.get("path") or "").removeprefix("./")
                if fichier and fichier not in ch.files:
                    ch.files.append(fichier)
                low = fichier.lower()
                if ch.kind == "create" and low.endswith(".md") and (
                    "readme" in low or "handoff" in low
                ):
                    ch.step("Documentation", "doing")
                elif ch.kind == "create":
                    ch.step("Code du Core", "doing")
                elif ch.kind == "clone" and "analyse" in low:
                    ch.step("Brief et verdict", "doing")
            if nom == "run_command":
                cmd = str(args.get("command") or "")
                ch.log.append("$ " + cmd[:140])
                if any(x in cmd for x in ("npm install", "pnpm install", "pip install", "uv sync")):
                    ch.step("Dépendances", "doing")
                    ch.progress = {"label": "Installation des dépendances", "pct": None}
                elif "git commit" in cmd:
                    ch.step(
                        {"create": "Premier commit", "task": "Commit"}.get(
                            ch.kind, "Brief et verdict"
                        ),
                        "doing",
                    )
                elif "test" in cmd:
                    ch.step("Tests" if ch.kind == "create" else "Vérification", "doing")
            else:
                ch.log.append(
                    "· " + f"{nom} {str(args.get('path') or args.get('command') or '')}"[:140]
                )
            ch.push()
            messages.append({
                "role": "tool",
                "tool_call_id": str(appel.get("id") or nom),
                "content": resultat,
            })
    else:
        return False, f"{f.nom} a atteint le plafond de {max_tours} tours sans finir."

    ok = bool(texte_final) or bool(ch.files)
    if not texte_final:
        texte_final = "terminé" if ok else f"{f.nom} n'a rien rendu"
    try:
        from jarvis_core.socle.moteur.agent_sdk import USAGE_LOG

        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with USAGE_LOG.open("a", encoding="utf-8") as journal:
            journal.write(json.dumps({
                "t": time.time(),
                "source": "studio",
                "projet": name,
                "modele": f.modele,
                "voie": f.nom,
                "tours": tour_fait,
            }, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass
    return ok, texte_final


__all__ = ["claude_code_joignable", "codeur_voulu", "panne_claude", "releve_disponible", "releve_job_run"]
